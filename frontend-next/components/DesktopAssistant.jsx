'use client';

import { useEffect, useRef, useState } from 'react';

import { remote } from './remote';
const download=process.env.NEXT_PUBLIC_COMPANION_DOWNLOAD_URL;
const version=process.env.NEXT_PUBLIC_COMPANION_VERSION;
function newer(installed) {
  if (![version,installed].every(v=>/^\d+\.\d+\.\d+$/.test(v))) return false;
  return version.localeCompare(installed,undefined,{numeric:true})>0;
}
const storageKey = 'chronaAssistantDevice';

async function request(token, grant, method, data, options = {}) {
  const response = await fetch(remote('/api/assistant/' + method), {
    method: 'POST', cache: 'no-store', headers: {Authorization: 'Bearer ' + token,
      'X-Chrona-Device': grant, 'Content-Type': 'application/json'},
    body: JSON.stringify(data), ...options
  });
  if (!response.ok) {
    if (response.status === 403 && method !== 'pair') throw new Error('revoked');
    const error = await response.json().catch(() => ({}));
    throw new Error(typeof error.detail === 'string' ? error.detail : 'Check your connection and try again.');
  }
  return response;
}

export function stopAssistant(token) {
  const grant = localStorage.getItem(storageKey);
  if (grant) request(token, grant, 'settings', {logout:true}, {keepalive:true}).catch(() => {});
}

// Remains mounted across the entire signed-in workspace. Renew on stream
// completion as well as pageshow/resume. Visibility alone never disarms.
export default function DesktopAssistant({ token, visible, chatId, sending, onTurn }) {
  const client = useRef('');
  const latest = useRef(onTurn);
  latest.current = onTurn;
  const [rank,setRank] = useState(0);
  useEffect(() => {
    client.current ||= crypto.randomUUID();
    const select = () => setRank(Date.now());
    if (document.hasFocus()) select();
    window.addEventListener('focus',select);
    return () => window.removeEventListener('focus',select);
  }, []);
  const [grant, setGrant] = useState('');
  const [status, setStatus] = useState(null);
  const [code, setCode] = useState('');
  const [note, setNote] = useState('');
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    function prefill() {
      const value=sessionStorage.getItem('pairCode');
      if (value) {setCode(value);sessionStorage.removeItem('pairCode');}
    }
    prefill();
    window.addEventListener('chrona-pair',prefill);
    return () => window.removeEventListener('chrona-pair',prefill);
  },[]);
  useEffect(() => {
    function sync(event) {
      if (event?.key === 'chronaSession' && JSON.parse(event.newValue || 'null')?.token !== token) {
        setGrant('');
        return;
      }
      if (!event || event.key === storageKey) setGrant(localStorage.getItem(storageKey) || '');
    }
    sync();
    window.addEventListener('storage', sync);
    return () => window.removeEventListener('storage', sync);
  }, [token]);

  useEffect(() => {
    if (!grant) return;
    let controller, timer, stopped = false, delay=1200;
    function pause() {
      clearTimeout(timer);
      controller?.abort();
    }
    async function connect() {
      pause();
      controller = new AbortController();
      const signal = controller.signal;
      try {
        const response = await request(token, grant, 'presence', {client:client.current,chat:chatId,rank,busy:sending}, {signal});
        const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
        let buffer = '';
        for (;;) {
          const {value, done} = await reader.read();
          if (done || signal.aborted) break;
          delay=1200;
          const lines = (buffer + value).split('\n');
          buffer = lines.pop();
          for (const line of lines) if (line) setStatus(JSON.parse(line));
        }
      } catch (error) {
        if (signal.aborted) return;
        setStatus(null);
        if (error.message === 'revoked') {
          setNote('This device is unavailable for your account. Pair again from the tray.');
          setGrant('');
          return;
        }
      }
      if (!stopped && !signal.aborted) { timer=setTimeout(connect, delay); delay=Math.min(delay*2,30000); }
    }
    connect();
    window.addEventListener('pagehide', pause);
    window.addEventListener('pageshow', connect);
    document.addEventListener('resume', connect);
    return () => {
      stopped = true;
      pause();
      window.removeEventListener('pagehide', pause);
      window.removeEventListener('pageshow', connect);
      document.removeEventListener('resume', connect);
    };
  }, [grant, token, rank, chatId, sending]);

  useEffect(() => {
    const update = status?.desktopTurn;
    if (grant && !sending && update?.turn && (update.chat === chatId || (!chatId && update.client === client.current))) {
      latest.current(update);
    }
  }, [status?.desktopTurn?.turn, sending, grant, chatId]);

  async function update(data) {
    setBusy(true);
    setNote(data.code ? 'Approve this account in the Chrona tray window within 50 seconds.' : '');
    try {
      const result = await (await request(token, grant, data.code ? 'pair' : 'settings', data)).json();
      if (data.code) {
        localStorage.setItem(storageKey, result.grant);
        setGrant(result.grant);
        setCode('');
      } else if (data.unpair) {
        localStorage.removeItem(storageKey);
        setGrant('');
        setStatus(null);
      } else setStatus(s => ({...s, ...data}));
      setNote('');
    } catch (error) { setNote(error.message); }
    finally { setBusy(false); }
  }

  const [others,setOthers]=useState([]);
  useEffect(() => {
    if (!visible) return;
    let active=true;
    fetch(remote('/api/assistant/devices'),{headers:{Authorization:'Bearer '+token,'X-Chrona-Device':grant}})
      .then(r=>r.ok?r.json():[]).then(items=>{if(active)setOthers(items.filter(d=>!d.current));}).catch(()=>{});
    return ()=>{active=false;};
  },[visible,token,grant]);
  async function revoke(device) {
    if (!confirm('Unpair '+device.name+' from your account?')) return;
    try {
      const response=await fetch(remote('/api/assistant/devices/'+device.id),{method:'DELETE',headers:{Authorization:'Bearer '+token}});
      if (!response.ok) throw new Error();
      setOthers(items=>items.filter(d=>d.id!==device.id));
    } catch {setNote('Could not unpair. Please retry.');}
  }

  if (!visible) return null;
  return <section className="desktop-settings">
    <h3>Desktop Assistant</h3>
    <p>Windows 10 / 11 · x64 {version && ' · Latest '+version}
      {status?.version && ' · Installed '+status.version}
      {newer(status?.version) && <strong> · Update available</strong>}</p>
    {download && /^https:\/\/github\.com\/[\w.-]+\/[\w.-]+\/releases\/latest\/download\/Chrona-ATC-Setup\.exe$/.test(download)
      ? <a className="windows-download" href={download}>Download for Windows ↓</a>
      : <small>Windows download pending publication.</small>}
    <p>Run the installer, then allow 504 MB for voice models. Select Connect in browser on this PC, check the account and approve in the tray.</p>
    <p role="status">{status?.online ? status.name + ' · ' + (status.state || 'Connected') :
      grant ? 'Companion offline · Start Chrona from the Windows tray or Start menu.' : 'No paired companion on this browser.'}</p>
    {!grant ? <>
      <p>Run the Windows companion, then select Pair browser in its tray menu. Enter the 10-character code here.</p>
      <form onSubmit={e => {e.preventDefault(); update({code});}}>
        <input aria-label="Pairing code" autoComplete="off" placeholder="Pairing code" value={code}
          maxLength={10} onChange={e => setCode(e.target.value.toUpperCase().replace(/[^A-F0-9]/g,''))} />
        <button disabled={busy || code.length !== 10}>Connect this device</button>
      </form>
      {!download && <details><summary>Developer setup</summary><p>In PowerShell at the Chrona project root, run <code>.\Setup-Assistant.ps1</code> once, then <code>.\Start-Chrona.ps1</code>. Allow desktop microphone access in Windows Privacy settings.</p></details>}
    </> : <>
      <label><input type="checkbox" disabled={busy || !status} checked={!!status?.enabled}
        onChange={e => update({enabled:e.target.checked})}/> Enable on this PC</label>
      <label><input type="checkbox" disabled={busy || !status?.enabled} checked={!!status?.wake}
        onChange={e => update({wake:e.target.checked})}/> Listen locally for “Hey Chrona” and “Hey ATC”</label>
      <p>{status?.wakeStatus}</p>
      <p>Microphone · {status?.mic || 'Unavailable'}<br/>Speech · {status?.speech || 'Unavailable'}<br/>Shortcut · {status?.shortcut || 'Ctrl+F3'}</p>
      <p>{status?.provider}<br/>{status?.engine}<br/>Mic level · {status?.level || '—'}<br/>Last activation · {status?.lastTrigger || '—'}</p>
      <p>Spoken requests use the signed-in chat and its configured providers. Audio stays local. Focus a chat before switching apps.</p>
      <p>To test, switch to another app, press the shortcut and ask a question. Use the tray for a visual test, microphone calibration, wake consent, music and login preferences.</p>
      <button disabled={busy} onClick={() => update({unpair:true})}>Unpair this PC</button>
    </>}
    {others.length>0 && <details><summary>Other paired computers</summary>
      {others.map(d=><p key={d.id}>{d.name} · {d.id.slice(-6)} <button onClick={()=>revoke(d)}>Unpair</button></p>)}
    </details>}
    <small>Keep a signed-in tab open. Minimizing is fine. Browser sleep or connection loss can pause listening. Spotify stays manual.</small>
    {note && <p role="status">{note}</p>}
  </section>;
}
