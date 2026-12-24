'use client';

import { useEffect, useState } from 'react';

function PasswordField({ placeholder }) {
  const [shown, setShown] = useState(false);
  return <span className="password-wrap"><input name="password" type={shown ? 'text' : 'password'} placeholder={placeholder} required minLength="8" /><button type="button" className="peek" onClick={() => setShown(!shown)}>{shown ? 'Hide' : 'Show'}</button></span>;
}

export default function AuthScreen({ onEnter }) {
  const [mode, setMode] = useState('login');
  const [error, setError] = useState('');
  const [pending,setPending] = useState(false);
  async function google(step,body) {
    const res = await fetch('/api/auth/google/'+step,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || data.error || 'Google sign-in failed.');
    return data;
  }
  async function start() {
    setPending(true);
    setError('');
    try {
      const hex = bytes => Array.from(bytes,b => b.toString(16).padStart(2,'0')).join('');
      const proof = hex(crypto.getRandomValues(new Uint8Array(32)));
      const challenge = hex(new Uint8Array(await crypto.subtle.digest('SHA-256',new TextEncoder().encode(proof))));
      const {url} = await google('start',{challenge,origin:location.origin});
      if (!url.startsWith('https://accounts.google.com/o/oauth2/v2/auth?')) throw new Error('Invalid Google sign-in URL.');
      sessionStorage.setItem('googleProof',proof);
      location.assign(url);
    } catch(e) { setPending(false); setError(e.message); }
  }
  useEffect(() => {
    const ticket = location.hash.match(/^#google\/([\w-]+)$/)?.[1];
    if (!ticket) return;
    history.replaceState(null,'',location.pathname);
    const proof = sessionStorage.getItem('googleProof');
    sessionStorage.removeItem('googleProof');
    if (!proof || ticket==='cancel') return setError('Google sign-in cancelled or expired. Try again.');
    setPending(true);
    google('finish',{ticket,proof}).then(data => {
      localStorage.setItem('chronaSession',JSON.stringify(data));
      onEnter(data);
    }).catch(e => {setPending(false); setError(e.message);});
  },[]);
  const googleOption = <>
    <button className="google-login" type="button" onClick={start} disabled={pending}>{pending ? 'Connecting…' : 'Continue with Google'}</button>
    <small className="google-info">Allow Gmail sending to use this account for approved emails. Chrona cannot read your inbox.</small>
    {error && <p role="alert" className="auth-error">{error}</p>}
  </>;
  const submit = async (event) => { event.preventDefault(); setError(''); const form = new FormData(event.currentTarget); try { const response = await fetch(`/api/auth/${mode === 'login' ? 'login' : 'register'}`, { method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({ name:form.get('name') || '', email:form.get('email') || event.currentTarget.querySelector('input[type="email"]')?.value, password:form.get('password') }) }); const data = await response.json(); if (!response.ok) throw new Error(data.detail || 'Could not sign you in.'); localStorage.setItem('chronaSession', JSON.stringify(data)); onEnter(data); } catch (e) { setError(e.message); } };
  const submitLogin = submit, submitSignup = submit;
  return <section className={`auth ${mode === 'signup' ? 'signup' : ''}`}>
    <div className="auth-side">
      <nav className="auth-nav"><span>CHRONA <i>ATC</i></span></nav>
      <div className="auth-logo-orbit" aria-hidden="true"><img src="/CHRONA.png" alt="" /></div>
      <div className="auth-copy"><p className="eyebrow">YOUR THINKING, AMPLIFIED</p><h2>Start a sharper<br />conversation.</h2><p>Chrona ATC is your private intelligence workspace for turning complex questions into clear next moves.</p></div>
      <div className="auth-mesh" /><small>© 2026 CHRONA ATC</small>
    </div>
    <div className="form-panel">
      <div className="form-card login-card" inert={mode!=='login'}><p className="eyebrow">WELCOME BACK</p><h2>Sign in to Chrona</h2><p className="form-sub">Pick up exactly where your thinking left off.</p>
        {googleOption}
        <form onSubmit={submitLogin}><label>Email<input type="email" placeholder="you@company.com" required /></label><label>Password<PasswordField placeholder="••••••••" /></label><a href="#" className="forgot">Forgot password?</a><button className="primary" type="submit">Continue <span>→</span></button></form>
        <p className="switch-copy">New to Chrona? <button className="text-button" type="button" onClick={() => setMode('signup')}>Create an account</button></p>
      </div>
      <div className="form-card signup-card" inert={mode!=='signup'}><p className="eyebrow">CREATE YOUR SPACE</p><h2>Join Chrona ATC</h2><p className="form-sub">Your private workspace is one step away.</p>
        {googleOption}
        <form onSubmit={submitSignup}><label>Full name<input name="name" type="text" placeholder="Your name" required /></label><label>Work email<input type="email" placeholder="you@company.com" required /></label><label>Password<PasswordField placeholder="Create a password" /></label><button className="primary" type="submit">Create account <span>→</span></button></form>
        <p className="switch-copy">Already have an account? <button className="text-button" type="button" onClick={() => setMode('login')}>Sign in</button></p>
      </div>
    </div>
  </section>;
}
