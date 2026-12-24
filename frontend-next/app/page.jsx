'use client';

import { useEffect, useState } from 'react';
import Intro from '../components/Intro';
import AuthScreen from '../components/AuthScreen';
import Workspace from '../components/Workspace';
import Onboarding from '../components/Onboarding';

export default function Home() {
  const [user, setUser] = useState(null), [toast, setToast] = useState(''), [theme, setTheme] = useState('dark');
  useEffect(() => { try { const session = JSON.parse(localStorage.getItem('chronaSession')); if (session?.token && session?.user) setUser(session); setTheme(localStorage.getItem('chronaTheme') || 'dark'); } catch {} }, []);
  useEffect(() => { localStorage.setItem('chronaTheme', theme); }, [theme]);
  const enter = session => { setUser(session); setToast(`Welcome to Chrona, ${session.user.name.split(' ')[0]}!`); setTimeout(() => setToast(''), 2800); };
  useEffect(() => {
    function sync(e) {
      if (e.key==='chronaSession') setUser(JSON.parse(e.newValue || 'null'));
    }
    window.addEventListener('storage',sync);
    return () => window.removeEventListener('storage',sync);
  },[]);
  useEffect(() => {
    if (!user) return;
    let active=true;
    async function refresh() {
      const {token}=user;
      let claims;
      try { claims=JSON.parse(atob(token.split('.')[1].replace(/-/g,'+').replace(/_/g,'/'))); } catch {return;}
      if (claims.sid && claims.exp*1000>Date.now()+86400000) return;
      try {
        const r=await fetch('/api/auth/refresh',{method:'POST',headers:{Authorization:'Bearer '+token}});
        const next=await r.json();
        if (!active || JSON.parse(localStorage.getItem('chronaSession'))?.token!==token) return;
        if (r.status===401) { localStorage.removeItem('chronaSession'); setUser(null); }
        else if (r.ok && next.token!==token) { localStorage.setItem('chronaSession',JSON.stringify(next)); setUser(next); }
      } catch {}
    }
    refresh();
    const timer=setInterval(refresh,1800000);
    return () => {active=false;clearInterval(timer);};
  },[user]);
  const logout = () => {
    fetch('/api/auth/logout',{method:'POST',headers:{Authorization:'Bearer '+user.token},keepalive:true}).catch(()=>{});
    localStorage.removeItem('chronaSession'); setUser(null); };
  return <div className={`app-shell ${theme === 'light' ? 'light-theme' : ''}`} id="appShell"><Intro />{user ? (user.user.onboardingCompleted ? <Workspace key={user.user.id} name={user.user.name} token={user.token} theme={theme} setTheme={setTheme} onLogout={logout} /> : <Onboarding session={user} onComplete={setUser} />) : <AuthScreen onEnter={enter} />}<div className={`toast ${toast ? 'show' : ''}`}>{toast}</div></div>;
}
