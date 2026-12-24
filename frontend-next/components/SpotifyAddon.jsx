'use client';

import { useEffect, useRef, useState } from 'react';

const labels = { previous: 'Previous', play: 'Play', pause: 'Pause', next: 'Next' };
const icons = {
  previous: 'M5 5h2v14H5zM19 5v14L8 12z',
  play: 'M7 4v16l13-8z',
  pause: 'M5 5h5v14H5zm9 0h5v14h-5z',
  next: 'M17 5h2v14h-2zM5 5v14l11-7z'
};
const reconnect = ['expired', 'permissions'];

function MusicCard({ result, busy, run, retry, wait, selectDevice }) {
  const { track, kind, message, controls = [] } = result;
  const [volume, setVolume] = useState(result.volume);
  const volumeTimer = useRef(null);
  useEffect(() => {
    setVolume(result.volume);
    return () => clearTimeout(volumeTimer.current);
  }, [result.volume, track?.id, kind, busy]);
  const link = result.url || 'https://open.spotify.com/';
  return <section className="spotify-card">
    {track && <a className="spotify-track" href={track.url} target="_blank" rel="noopener noreferrer">
      {track.artwork && <img src={track.artwork} width="80" height="80" alt="" />}
      <span><strong>{track.name}</strong>{track.explicit && <small>Explicit · </small>}{track.artist}
        {kind === 'player' && <small>{result.stale && 'Last known · '}{result.playing ? 'Playing' : 'Paused'}</small>}
      </span>
    </a>}
    {message && !(kind === 'player' && message.startsWith('Now playing ')) && <p role="status">{message}</p>}
    {kind === 'player' && <div className="spotify-actions">
      {Object.entries(labels).filter(([action]) => controls.includes(action)).map(([action, label]) =>
        <button type="button" disabled={busy || wait > 0} key={action} title={label} aria-label={label}
          className={'spotify-transport ' + action} onClick={() => run({ action })}>
          <svg width="20" height="20" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><path d={icons[action]} /></svg>
          <span className="sr-only">{label}</span>
        </button>)}
      {controls.includes('volume') && <div className="spotify-volume">
        <label>Volume <input type="range" min="0" max="100" value={volume ?? 0} disabled={busy || wait > 0}
          onChange={event => {
            const value = Number(event.target.value);
            setVolume(value);
            clearTimeout(volumeTimer.current);
            if (value !== result.volume) {
              volumeTimer.current = setTimeout(() => run({ action: 'volume', volume: value }), 350);
            }
          }} /> {volume}%</label>
      </div>}
    </div>}
    {kind === 'choose_device' && <div className="spotify-actions">
      {result.devices.map(device => <button key={device.id} disabled={busy} type="button"
        onClick={() => selectDevice(device.id)}>{device.name}</button>)}
    </div>}
    {(['free', 'restricted', 'unmatched'].includes(kind) || (result.url && ['no_device', 'not_ready', 'device'].includes(kind))) && <a className="spotify-primary" href={link}
      target="_blank" rel="noopener noreferrer">Open in Spotify</a>}
    {['no_device', 'not_ready', 'device', 'temporary', 'limited', 'unsupported', 'pending'].includes(kind) &&
      <button disabled={busy || wait > 0} type="button" onClick={retry}>
        {wait ? `Retry in ${wait}s` : 'Retry'}</button>}
  </section>;
}

// Only literal typed shortcuts are routed here. Never inspect model output or history.
export function spotifyCommand(text, hasPlayer) {
  text = text?.normalize('NFKC').replace(/[\u200B\uFEFF]/g, '').trim();
  if (!text || text.length > 200 || /[\r\n]/.test(text)) return null;
  text = text.replace(/^(?:please\s+)?(?:spotify\s+(?:(?:pe|par)\s+)?)?(?=play\s+)/i, '');
  const control = text.match(/^(?:spotify\s+)?(pause|resume|play|previous|next)(?:\s+(?:song|track|music))?(?:\s+on spotify)?[.!]?$/i);
  const volume = text.match(/^(?:spotify\s+)?(?:set\s+)?volume\s+(?:to\s+)?(100|\d{1,2})%?[.!]?$/i);
  if (control || volume) {
    if (!hasPlayer && !/spotify|song|track|music/i.test(text)) return null;
    if (volume) return { action: 'volume', volume: Number(volume[1]) };
    const action = control[1].toLowerCase();
    return { action: action === 'resume' ? 'play' : action };
  }
  if (/^play\s+\S/i.test(text) && !/^play\s+(?:chess|a game|games?|a role|youtube|video|football|cricket)\b/i.test(text)) {
    return { action: 'start', query: text };
  }
  const music = text.match(/^(?:spotify (?:pe |par )?(?:play )?)?(.+?)\s+(?:on spotify|(?:gaana |song )?(?:bajao|chala do|play karo))[.!]?$/i);
  if (music) return { action: 'start', query: music[1] };
  // Only short title-like input is eligible for exact lookup. Leave requests,
  // greetings, links, numbers resembling credentials and multiline text in chat.
  text = text.replace(/^["“]|["”!.]+$/gu, '').trim();
  if (text.length > 72 || /\S{24}/.test(text) || text.split(/\s+/).length > 7 || !/^\p{L}[\p{L}\p{M}\d &'’,-]*$/u.test(text) ||
      /\d{5}|\b(?:hi there|hello|hey|help|thanks|thank you|good morning|amazon|google|youtube|chatgpt|chrona|email|password|secret|token|phone|otp|account|resume|code|python|javascript|html|weather|news|price|budget|under|buy|compare|dikhao|batao|likho|samjhao|karo|kaise|kya|please)\b/i.test(text) ||
      /^(?:hi|ok|yes|no|next|previous|play|stop|pause|test|search|find|tell|show|open|explain|write|create|make|give|how|what|when|where|why|who|which|can|could|do|does|is|are|my|i need|i want|mujhe|mere|bhai)(?:\s|$)/i.test(text)) return null;
  return { action: 'start', query: text, titleOnly: true };
}

export function useSpotifyPlayer(api, chatVisible) {
  const [result, setResult] = useState(null);
  const [busy, setBusy] = useState(false);
  const [wait, setWait] = useState(0);
  const [inline, setInline] = useState(false);
  const [dialogOpen, setDialogOpen] = useState(false);
  const [misses, setMisses] = useState(0);
  const start = useRef(null);
  const sequence = useRef(0);
  const pending = useRef(false);

  function reset() {
    sequence.current++;
    pending.current = false;
    start.current = null;
    setResult(null);
    setInline(false);
    setWait(0);
    setMisses(0);
    setBusy(false);
  }

  async function playerRequest(command) {
    const response = await api('/api/spotify/player', {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(command),
      signal: AbortSignal.timeout(command.action === 'start' ? 65000 : 30000)
    });
    if (!response.ok) throw new Error();
    return response.json();
  }

  async function run(command, passive = false, typed = false) {
    if (pending.current || wait) {
      if (typed && !command.titleOnly) setInline(true);
      return;
    }
    const id = ++sequence.current;
    if (!passive) {
      pending.current = true;
      setBusy(true);
      if (typed && !command.titleOnly) setInline(true);
    }
    let matched = !command.titleOnly;
    try {
      let next = await playerRequest(command);
      if (id !== sequence.current) return;
      if (next.kind === 'not_music') {
        if (command.titleOnly) return false;
        next = { kind: 'unmatched', message: 'No matching song found. Try adding the artist.' };
      }
      matched = true;
      if (typed) setInline(true);
      if (command.action === 'start' && next.url && ['free', 'restricted', 'no_device'].includes(next.kind)) {
        window.open(next.url, '_blank', 'noopener,noreferrer');
        if (next.waitForWeb) {
          setBusy(true);
          pending.current = true;
          next = await playerRequest({ ...command, waitForWeb: true });
          if (id !== sequence.current) return;
        }
      }
      setWait(next.retryAfter || 0);
      if (command.action !== 'start' && ['player', 'pending'].includes(result?.kind) &&
          ['temporary', 'limited', 'pending', 'no_device', 'unsupported'].includes(next.kind) &&
          (misses < 2 || !['no_device', 'unsupported'].includes(next.kind))) {
        // Keep the last confirmed controls while Connect catches up. Only retry reads.
        setMisses(n => n + 1);
        setResult({ ...result, stale: misses >= 2, message: ['limited', 'unsupported', 'pending'].includes(next.kind) ? next.message :
          misses >= 2 ? 'Reconnecting to Spotify…' : '' });
        return true;
      }
      setMisses(0);
      if (command.action !== 'start' && !next.url && ['free', 'restricted', 'no_device', 'device'].includes(next.kind)) {
        next.url = result?.url;
        next.track = result?.track;
      }
      setResult(next);
      // A refresh or failed control must never restart an earlier song.
      start.current = command.action === 'start' &&
        ['no_device', 'not_ready', 'device', 'limited', 'choose_device'].includes(next.kind) ? command : null;
      return true;
    } catch {
      if (id !== sequence.current) return;
      if (!matched) return false;
      start.current = null;
      if (['player', 'pending'].includes(result?.kind)) {
        setMisses(n => n + 1);
        setResult({ ...result, stale: misses >= 2, message: misses >= 2 ? 'Reconnecting to Spotify…' : '' });
      } else setResult({ kind: 'temporary', message: 'Couldn’t reach Spotify. Please try again.' });
      return true;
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
    if ((!dialogOpen && !(inline && chatVisible)) || busy || wait ||
        !['player', 'pending'].includes(result?.kind)) return;
    let timer;
    function schedule() {
      clearTimeout(timer);
      if (document.hidden) return;
      const delay = misses ? Math.min(15000, 1000 * 2 ** Math.min(misses - 1, 4)) :
        result.kind === 'pending' ? 900 : 10000;
      timer = setTimeout(() => run({ action: 'state' }, true), delay);
    }
    schedule();
    document.addEventListener('visibilitychange', schedule);
    return () => {
      clearTimeout(timer);
      document.removeEventListener('visibilitychange', schedule);
    };
  }, [dialogOpen, inline, chatVisible, busy, wait, misses, result]);

  return {
    result, busy, wait, inline, run, reset, setDialogOpen,
    dismiss: () => setInline(false),
    playTyped: command => run(command, false, true),
    selectDevice: deviceId => run({ ...start.current, deviceId }),
    retry: () => run(start.current ? { ...start.current, deviceId: undefined } : { action: 'state' })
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
    {player.busy && player.result?.kind !== 'player' && <p role="status">Waiting for Spotify…</p>}
    {player.result && <MusicCard {...player} />}
    {['disconnected', 'disabled', 'expired', 'permissions', 'setup'].includes(player.result?.kind) &&
      <button type="button" onClick={() => dialog.current.showModal()}>Open Add-ons</button>}
  </aside>;
}

export default function SpotifyAddon({ dialog, api, player, children, page = false, onClose }) {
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

  useEffect(() => {
    if (page && dialog.current) dialog.current.scrollTop = 0;
  }, [page]);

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
  return <dialog className={`spotify-addon${page ? ' addons-page' : ''}`} ref={dialog} open={page || undefined} aria-labelledby="spotify-title">
    <div className="spotify-heading"><h2 id="spotify-title">Add-ons</h2>
      <button aria-label={page ? 'Return to chat' : 'Close add-ons'} onClick={() => page ? onClose?.() : dialog.current.close()}>{page ? 'Back to chat' : '×'}</button></div>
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
        if (query.trim()) run({ action: 'start', query: query.trim() });
      }}>
        <label htmlFor="spotify-query">Song and artist</label>
        <div><input id="spotify-query" maxLength={200} placeholder="Play Tum Hi Ho by Arijit Singh"
          value={query} onChange={event => setQuery(event.target.value)} required />
          <button className="spotify-primary" disabled={!query.trim() || busy || !!wait}>Go</button></div>
      </form>}
      {result && <MusicCard {...player} busy={busy} />}
      <small>Spotify handles playback. Your encrypted connection stays on this server until you disconnect.
        With Spotify enabled, short title-like chat entries such as “Tum Hi Ho” are checked on Spotify.
        Type “Play Tum Hi Ho” or add the artist for a specific version. Music requests stay out of chat history.</small>
    </>}
    {busy && result?.kind !== 'player' && <p role="status">Waiting for Spotify…</p>}
    {notice && <p role="alert">{notice}</p>}
    {!account && !busy && <button onClick={() => accountAction()}>Retry</button>}
    {children}
  </dialog>;
}
