'use client';

import { useState } from 'react';

function PasswordField({ placeholder }) {
  const [shown, setShown] = useState(false);
  return <span className="password-wrap"><input type={shown ? 'text' : 'password'} placeholder={placeholder} required /><button type="button" className="peek" onClick={() => setShown(!shown)}>{shown ? 'Hide' : 'Show'}</button></span>;
}

export default function AuthScreen({ onEnter }) {
  const [mode, setMode] = useState('login');
  const submitLogin = (event) => { event.preventDefault(); onEnter('Aditya Kumar'); };
  const submitSignup = (event) => { event.preventDefault(); const name = new FormData(event.currentTarget).get('name')?.trim() || 'Aditya Kumar'; localStorage.setItem('chronaUser', name); onEnter(name); };
  return <section className={`auth ${mode === 'signup' ? 'signup' : ''}`}>
    <div className="auth-side">
      <nav className="auth-nav"><span>CHRONA <i>ATC</i></span></nav>
      <div className="auth-logo-orbit" aria-hidden="true"><img src="/CHRONA.png" alt="" /></div>
      <div className="auth-copy"><p className="eyebrow">YOUR THINKING, AMPLIFIED</p><h2>Start a sharper<br />conversation.</h2><p>Chrona ATC is your private intelligence workspace for turning complex questions into clear next moves.</p></div>
      <div className="auth-mesh" /><small>© 2026 CHRONA ATC</small>
    </div>
    <div className="form-panel">
      <div className="form-card login-card"><p className="eyebrow">WELCOME BACK</p><h2>Sign in to Chrona</h2><p className="form-sub">Pick up exactly where your thinking left off.</p>
        <form onSubmit={submitLogin}><label>Email<input type="email" placeholder="you@company.com" required /></label><label>Password<PasswordField placeholder="••••••••" /></label><a href="#" className="forgot">Forgot password?</a><button className="primary" type="submit">Continue <span>→</span></button></form>
        <p className="switch-copy">New to Chrona? <button className="text-button" type="button" onClick={() => setMode('signup')}>Create an account</button></p>
      </div>
      <div className="form-card signup-card"><p className="eyebrow">CREATE YOUR SPACE</p><h2>Join Chrona ATC</h2><p className="form-sub">Your private workspace is one step away.</p>
        <form onSubmit={submitSignup}><label>Full name<input name="name" type="text" placeholder="Your name" required /></label><label>Work email<input type="email" placeholder="you@company.com" required /></label><label>Password<PasswordField placeholder="Create a password" /></label><button className="primary" type="submit">Create account <span>→</span></button></form>
        <p className="switch-copy">Already have an account? <button className="text-button" type="button" onClick={() => setMode('login')}>Sign in</button></p>
      </div>
    </div>
  </section>;
}
