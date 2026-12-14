'use client';

import { useState } from 'react';
import Intro from '../components/Intro';
import AuthScreen from '../components/AuthScreen';
import Workspace from '../components/Workspace';

export default function Home() {
  const [user, setUser] = useState(null), [toast, setToast] = useState('');
  const enter = (name) => { setUser(name); setToast(`Welcome to Chrona, ${name.split(' ')[0]}!`); setTimeout(() => setToast(''), 2800); };
  return <div className="app-shell" id="appShell"><Intro />{user ? <Workspace name={user} notify={setToast} /> : <AuthScreen onEnter={enter} />}<div className={`toast ${toast ? 'show' : ''}`}>{toast}</div></div>;
}
