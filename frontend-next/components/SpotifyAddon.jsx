'use client';

import { useEffect, useRef, useState } from 'react';

const labels = { previous: 'Previous', play: 'Play', pause: 'Pause', next: 'Next' };
const reconnect = ['expired', 'permissions'];

function MusicCard({ result, busy, run, retry, wait, selectDevice }) {
  const { track, kind, message, controls = [] } = result;
  const [volume, setVolume] = useState(result.volume);
  useEffect(() => { setVolume(result.volume); }, [result.volume]);
  const link = result.url || 'https://open.spotify.com/';
  return <section className="spotify-card">
    {track && <a className="spotify-track" href={track.url} target="_blank" rel="noopener noreferrer">
      {track.artwork && <img src={track.artwork} width="80" height="80" alt="" />}
      <span><strong>{track.name}</strong>{track.explicit && <small>Explicit · </small>}{track.artist}
        {kind === 'player' && <small>{result.playing ? 'Playing' : 'Paused'}</small>}
      </span>
    </a>}
    {message && <p role="status">{message}</p>}
    {kind === 'player' && <div className="spotify-actions">
      {Object.entries(labels).filter(([action]) => controls.includes(action)).map(([action, label]) =>
        <button type="button" disabled={busy} key={action} onClick={() => run({ action })}>{label}</button>)}
      {controls.includes('volume') && <form onSubmit={event => {
        event.preventDefault();
        run({ action: 'volume', volume });
      }}>
        <label>Volume <input type="range" min="0" max="100" value={volume ?? 0} disabled={busy}
          onChange={event => setVolume(Number(event.target.value))} /> {volume}%</label>
        <button type="submit" disabled={busy || volume === result.volume}>Set</button>
      </form>}
    </div>}
    {kind === 'choose_device' && <div className="spotify-actions">
      {result.devices.map(device => <button key={device.id} disabled={busy} type="button"
        onClick={() => selectDevice(device.id)}>{device.name}</button>)}
    </div>}
    {(['free', 'restricted', 'unmatched'].includes(kind) || (result.url && ['no_device', 'device'].includes(kind))) && <a className="spotify-primary" href={link}
      target="_blank" rel="noopener noreferrer">Open in Spotify</a>}
    {['no_device', 'not_ready', 'device', 'temporary', 'limited', 'unsupported', 'pending'].includes(kind) &&
      <button disabled={busy || wait > 0} type="button" onClick={retry}>
        {wait ? `Retry in ${wait}s` : 'Retry'}</button>}
  </section>;
}

// Only literal typed shortcuts are routed here. Never inspect model output or history.
export function isSpotifyShortcut(text) {
  return text.length <= 200 && !/[\r\n]/.test(text) &&
    /^play\s+.+?(?:\s+by\s+.+|\s+on\s+spotify[.!]?)?[.!]?$/i.test(text);
}

export function useSpotifyPlayer(api, chatVisible) {
  const [result, setResult] = useState(null);
  const [busy, setBusy] = useState(false);
  const [wait, setWait] = useState(0);
  const [inline, setInline] = useState(false);
  const [dialogOpen, setDialogOpen] = useState(false);
  const start = useRef(null);
  const startTab = useRef(null);
  const sequence = useRef(0);
  const pending = useRef(false);

  function reset() {
    sequence.current++;
    pending.current = false;
    start.current = null;
    setResult(null);
    setInline(false);
    setWait(0);
    setBusy(false);
  }

  async function run(command, passive = false) {
    if (pending.current || wait) return;
    const id = ++sequence.current;
    if (!passive) {
      pending.current = true;
      setBusy(true);
    }
    if (command.action === 'start') {
      start.current = command;
      setResult(null);
    }
    try {
      const response = await api('/api/spotify/player', {
        method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(command)
      });
      const next = await response.json();
      if (id !== sequence.current) return;
      if (!response.ok) throw new Error();
      if (command.action === 'start' && next.url && startTab.current) {
        if (!startTab.current.closed) startTab.current.location.replace(next.url);
        startTab.current = null;
      }
      if (command.action !== 'start' && !next.url && ['free', 'restricted', 'no_device', 'device'].includes(next.kind)) {
        next.url = result?.url;
        next.track = result?.track;
      }
      setResult(next);
      setWait(next.retryAfter || 0);
      // A refresh or failed control must never restart an earlier song.
      if (!['no_device', 'not_ready', 'device', 'limited', 'choose_device'].includes(next.kind) || command.action !== 'start') {
        start.current = null;
      }
    } catch {
      if (id !== sequence.current) return;
      if (command.action === 'start' && startTab.current) {
        const searchUrl = 'https://open.spotify.com/search/' + encodeURIComponent(command.query.replace(/^play\s+/i, ''));
        if (!startTab.current.closed) startTab.current.location.replace(searchUrl);
        startTab.current = null;
      }
      start.current = null;
      setResult({ kind: 'temporary', message: 'Couldn’t reach Spotify. Please try again.' });
    } finally {
      if (id === sequence.current) {
        pending.current = false;
        setBusy(false);
      }
    }
  }

  useEffect(() => {
    if (!wait) return;
    const timer = setTimeout(() => setWait(wait - 1), 1000);
    return () => clearTimeout(timer);
  }, [wait]);

  useEffect(() => {
    if ((!dialogOpen && !(inline && chatVisible)) || busy || result?.kind !== 'player') return;
    const timer = setInterval(() => {
      if (!document.hidden) run({ action: 'state' }, true);
    }, 10000);
    return () => clearInterval(timer);
  }, [dialogOpen, inline, chatVisible, busy, result]);

  return {
    result, busy, wait, inline, run, reset, setDialogOpen,
    dismiss: () => setInline(false),
    startTyped(query) {
      startTab.current = window.open('about:blank', '_blank');
      if (startTab.current) startTab.current.opener = null;
      run({ action: 'start', query });
    },
    playTyped(query) {
      setInline(true);
      if (pending.current || wait) return false;
      startTab.current = window.open('about:blank', '_blank');
      if (startTab.current) startTab.current.opener = null;
      run({ action: 'start', query });
      return true;
    },
    selectDevice: deviceId => run({ ...start.current, deviceId }),
    retry: () => run(start.current ? { action: 'start', query: start.current.query } : { action: 'state' })
  };
}

export function SpotifyInline({ player, dialog }) {
  if (!player.inline) return null;
  return <aside className="spotify-addon spotify-inline" aria-label="Spotify player">
    <div className="spotify-heading">
      <a href={player.result?.url || 'https://open.spotify.com/'} target="_blank" rel="noopener noreferrer">
        <img src="/spotify-white.svg" alt="Spotify" width="104" /></a>
      <button type="button" aria-label="Hide Spotify player" onClick={player.dismiss}>×</button>
    </div>
    {player.busy && <p role="status">Waiting for Spotify…</p>}
    {player.result && !['free', 'restricted'].includes(player.result.kind) && <MusicCard {...player} />}
    {['disconnected', 'disabled', 'expired', 'permissions', 'setup'].includes(player.result?.kind) &&
      <button type="button" onClick={() => dialog.current.showModal()}>Open Add-ons</button>}
  </aside>;
}

export default function SpotifyAddon({ dialog, api, player, children }) {
  const { result, wait, run, setDialogOpen } = player;
  const [account, setAccount] = useState(null);
  const [query, setQuery] = useState('');
  const [notice, setNotice] = useState('');
  const [updating, setBusy] = useState(false);
  const busy = updating || player.busy;
  const oauth = useRef(null);
  const sequence = useRef(0);

  async function request(path, payload, method = 'POST') {
    const response = await api('/api/spotify/' + path, { method, cache: 'no-store',
      headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload) });
    const data = await response.json();
    if (!response.ok) throw new Error('Spotify request failed');
    return data;
  }

  async function accountAction(path, payload, method) {
    const id = ++sequence.current;
    setBusy(true);
    setNotice('');
    try {
      if (path) {
        await request(path, payload, method);
        player.reset();
        if (path === 'disconnect') setQuery('');
      }
      const value = await request('status', undefined, 'GET');
      if (id !== sequence.current) return;
      setAccount(value);
      if (!value.enabled) player.reset();
    } catch {
      setNotice('Couldn’t update your Spotify connection. Please try again.');
    } finally {
      if (id === sequence.current) setBusy(false);
    }
  }

  useEffect(() => {
    const node = dialog.current;
    const observer = new MutationObserver(() => {
      setDialogOpen(node.open);
      if (node.open) accountAction();
      else {
        oauth.current?.popup.close();
        oauth.current = null;
      }
    });
    observer.observe(node, { attributes: true, attributeFilter: ['open'] });
    const receive = event => {
      const pending = oauth.current;
      if (!pending || event.origin !== pending.origin || event.source !== pending.popup ||
          event.data?.type !== 'spotify-oauth' || event.data.state !== pending.state) return;
      oauth.current = null;
      if (!event.data.code) {
        setNotice('Spotify connection cancelled.');
        setBusy(false);
        return;
      }
      accountAction('complete', { code: event.data.code, state: pending.state });
    };
    window.addEventListener('message', receive);
    const closed = setInterval(() => {
      if (oauth.current?.popup.closed) {
        oauth.current = null;
        setBusy(false);
      }
    }, 1000);
    return () => {
      clearInterval(closed);
      observer.disconnect();
      window.removeEventListener('message', receive);
      oauth.current?.popup.close();
    };
  }, [dialog]);

  async function connect() {
    const popup = window.open('about:blank', '_blank', 'popup,width=520,height=700');
    if (!popup) return setNotice('Allow the Spotify sign-in window and try again.');
    setBusy(true);
    setNotice('');
    try {
      const auth = new URL((await request('connect')).url);
      if (auth.origin !== 'https://accounts.spotify.com' || !dialog.current.open) throw new Error();
      oauth.current = { popup, state: auth.searchParams.get('state'),
        origin: new URL(auth.searchParams.get('redirect_uri')).origin };
      popup.location.replace(auth.href);
    } catch {
      popup.close();
      setBusy(false);
      setNotice('Couldn’t start Spotify sign-in. Please try again.');
    }
  }

  const active = account?.configured && account.enabled && !reconnect.includes(result?.kind);
  return <dialog className="spotify-addon" ref={dialog} aria-labelledby="spotify-title">
    <div className="spotify-heading"><h2 id="spotify-title">Add-ons</h2>
      <button aria-label="Close add-ons" onClick={() => dialog.current.close()}>×</button></div>
    <div className="spotify-heading">
      <a href={result?.url || 'https://open.spotify.com/'} target="_blank" rel="noopener noreferrer">
        <img src="/spotify-white.svg" alt="Spotify" width="104" /></a>
      {account?.connected && <button disabled={busy} onClick={() => accountAction('disconnect', undefined, 'DELETE')}>Disconnect</button>}
    </div>
    {account && !account.configured && <p>Spotify isn’t set up on this server yet.</p>}
    {account?.configured && <>
      {(!account.connected || reconnect.includes(result?.kind)) ? <>
        <p>Connect your own account to search for music and control playback on your Spotify devices.</p>
        <button className="spotify-primary" disabled={busy} onClick={connect}>{account.connected ? 'Reconnect' : 'Connect Spotify'}</button>
      </> : <label className="spotify-enable"><input type="checkbox" checked={account.enabled} disabled={busy}
        onChange={event => accountAction('enable', { enabled: event.target.checked })} /> Enable Spotify</label>}
      {active && <form className="spotify-input" onSubmit={event => {
        event.preventDefault();
        const title = query.trim();
        if (title) player.startTyped(title);
      }}>
        <label htmlFor="spotify-query">Song name</label>
        <div><input id="spotify-query" maxLength={200} placeholder="Tum Hi Ho"
          value={query} onChange={event => setQuery(event.target.value)} required />
          <button className="spotify-primary" disabled={!query.trim() || busy || !!wait}>Go</button></div>
      </form>}
      {result && !['free', 'restricted'].includes(result.kind) && <MusicCard {...player} busy={busy} />}
      <small>Spotify handles playback. Your encrypted connection stays on this server until you disconnect.
        You can also type “Play Tum Hi Ho” in the chat box. Music requests stay out of chat history.</small>
    </>}
    {busy && <p role="status">Waiting for Spotify…</p>}
    {notice && <p role="alert">{notice}</p>}
    {!account && !busy && <button onClick={() => accountAction()}>Retry</button>}
    {children}
  </dialog>;
}
