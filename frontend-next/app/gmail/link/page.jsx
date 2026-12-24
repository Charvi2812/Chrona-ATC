'use client';

import {useEffect,useState} from 'react';

export default function GmailLink() {
  const [message,setMessage]=useState('Checking your Chrona account…');
  useEffect(()=>{
    const ticket=location.hash.slice(1);
    if (!ticket) return;
    history.replaceState(null,'',location.pathname);
    async function finish() {
      const session=JSON.parse(localStorage.getItem('chronaSession') || 'null');
      if (!session?.token) throw new Error();
      const r=await fetch('/api/email/gmail/complete',{
        method:'POST',headers:{Authorization:'Bearer '+session.token,'Content-Type':'application/json'},
        body:JSON.stringify({ticket})
      });
      if (!r.ok) throw new Error();
      setMessage('Gmail connected. You can close this tab.');
      if (window.opener) window.close();
    }
    finish().catch(()=>setMessage('Gmail was not connected. Try again from your signed-in Chrona account.'));
  },[]);
  return <main style={{padding:'3rem',color:'white',background:'#101312',minHeight:'100vh'}}>
    <h1>Chrona ATC</h1>
    <p role="status">{message}</p>
    <a href="/">Return to Chrona</a>
  </main>;
}
