'use client';

import { useEffect } from 'react';

export default function SpotifyCallback() {
  useEffect(() => {
    const params = new URLSearchParams(location.search);
    history.replaceState(null, '', location.pathname);
    if (!window.opener || !params.has('state')) return;
    const result = { type: 'spotify-oauth', state: params.get('state'), code: params.get('code') };
    window.opener.postMessage(result, location.origin);
    // Spotify requires a loopback IP even when the local workspace uses localhost.
    if (location.hostname === '127.0.0.1') {
      window.opener.postMessage(result, location.origin.replace('127.0.0.1', 'localhost'));
    }
    window.close();
  }, []);
  return <p>Return to Chrona to finish connecting Spotify. You can close this tab.</p>;
}
