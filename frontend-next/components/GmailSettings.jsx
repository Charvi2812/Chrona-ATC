'use client';
import {useEffect,useState} from 'react';

export default function GmailSettings({api}) {
  const [gmail,setGmail]=useState({});
  const [message,setMessage]=useState('');
  async function refresh() {
    try {
      const response=await api('/api/email/gmail/status');
      if (response.ok) setGmail(await response.json());
    } catch { setMessage('Check your connection.'); }
  }
  useEffect(()=>{
    refresh();
    window.addEventListener('focus',refresh);
    return ()=>window.removeEventListener('focus',refresh);
  },[]);
  async function change() {
    setMessage('');
    try {
      if (gmail.connected) {
        const r=await api('/api/email/gmail',{method:'DELETE'});
        if (!r.ok) throw new Error('Could not disconnect Gmail.');
        window.dispatchEvent(new Event('gmail-changed'));
        await refresh();
      } else {
        const r=await api('/api/email/gmail/connect');
        const result=await r.json();
        if (!r.ok || !result.url?.startsWith('https://accounts.google.com/o/oauth2/v2/auth?')) throw new Error(result.detail || 'Google connection unavailable.');
        if (!window.open(result.url,'chrona-gmail-connect','width=540,height=700')) location.assign(result.url);
      }
    } catch(e) {setMessage(e.message);}
  }
  return <div className="settings-row">
    <div><h3>Gmail</h3><p role="status">{message || (gmail.connected ? 'Sending enabled for '+gmail.email : 'Connect your matching Google account for sign-in and approved sends.')}</p></div>
    <button className="primary" type="button" onClick={change}>{gmail.connected?'Disconnect Gmail':'Connect Google'}</button>
  </div>;
}
