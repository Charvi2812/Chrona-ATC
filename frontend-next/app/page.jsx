'use client';

import { useEffect, useState } from 'react';
import Intro from '../components/Intro';
import AuthScreen from '../components/AuthScreen';
import Workspace from '../components/Workspace';
import Onboarding from '../components/Onboarding';

export default function Home() {
  const [user, setUser] = useState(null), [toast, setToast] = useState(''), [theme, setTheme] = useState('dark'), [authNotice, setAuthNotice] = useState('');
  useEffect(() => { try { const session = JSON.parse(localStorage.getItem('chronaSession')); if (session?.token && session?.user) setUser(session); setTheme(localStorage.getItem('chronaTheme') || 'dark'); } catch {} }, []);
  useEffect(() => { localStorage.setItem('chronaTheme', theme); }, [theme]);
  const enter = session => { localStorage.setItem('chronaSession', JSON.stringify(session)); setUser(session); setAuthNotice(''); setToast(`Welcome to Chrona, ${session.user.name.split(' ')[0]}!`); setTimeout(() => setToast(''), 2800); };
  const logout = (expired = false) => { localStorage.removeItem('chronaSession'); setUser(null); setAuthNotice(expired ? 'Your local demo session expired after the backend restarted. Create your account again to continue.' : ''); };
  return <div className={`app-shell ${theme === 'light' ? 'light-theme' : ''}`} id="appShell"><Intro />{user ? (user.user.onboardingCompleted ? <Workspace name={user.user.name} token={user.token} theme={theme} setTheme={setTheme} onLogout={() => logout()} onSessionExpired={() => logout(true)} /> : <Onboarding session={user} onComplete={setUser} />) : <AuthScreen onEnter={enter} notice={authNotice} />}<div className={`toast ${toast ? 'show' : ''}`}>{toast}</div></div>;
}
