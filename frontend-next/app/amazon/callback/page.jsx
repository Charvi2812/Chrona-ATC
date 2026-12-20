'use client';

import { useEffect } from 'react';

export default function AmazonCallback() {
  useEffect(() => {
    const params = new URLSearchParams(location.search);
    history.replaceState(null, '', location.pathname);
    if (!params.has('state') || !window.opener) return;
    window.opener.postMessage({ type: 'amazon-oauth', code: params.get('code'), state: params.get('state') }, location.origin);
    window.close();
  }, []);
  return <p>Return to Chrona to finish linking your account.</p>;
}
