'use client';

import { useEffect, useRef, useState } from 'react';
import TaskDialogs from './TaskDialogs';

const agentList = [
  ['Master chatbot', 'Provider: Groq\nModel: openai/gpt-oss-20b\nUnderstands each request, answers normal questions, and routes specialist work.'],
  ['Prompt safety check', 'Provider: Groq\nModel: meta-llama/llama-prompt-guard-2-22m\nChecks inputs for unsafe prompt-injection attempts before they reach Chrona.'],
  ['Resume analyst', 'Provider: Google Gemini\nModel: gemini-2.5-flash\nCompares resumes with job descriptions and finds strengths, gaps, and match score.'],
  ['Email drafter', 'Provider: Groq\nModel: qwen/qwen3.8-27b\nWrites tailored professional emails from the user’s context.'],
  ['YouTube study notes', 'Provider: Groq\nModels: whisper-large-v3-turbo + openai/gpt-oss-120b\nTranscribes videos and turns them into structured study notes.'],
];

export default function Workspace({ name, token, theme, setTheme, onLogout, onSessionExpired }) {
  const [messages, setMessages] = useState([]), [prompt, setPrompt] = useState(''), [attachment, setAttachment] = useState(null), [resumeText, setResumeText] = useState(''), [busy, setBusy] = useState(false), [chats, setChats] = useState([]), [chatId, setChatId] = useState(''), [view, setView] = useState('chat');
  const resume = useRef(), email = useRef(), youtube = useRef(), agents = useRef(), openAgents = useRef(), fileInput = useRef();
  const dialogs = { resume, email, youtube, agents, openAgents };
  const headers = { Authorization: `Bearer ${token}` };
  const api = async (url, options = {}) => {
    const response = await fetch(url, { ...options, headers: { ...headers, ...(options.headers || {}) } });
    // The local demo database resets when the backend restarts. Expire stale
    // browser sessions instead of leaving chat actions silently stuck on 401s.
    if (response.status === 401) onSessionExpired();
    return response;
  };
  const transcribeVoice = async audio => { const form = new FormData(); form.set('audio', audio, audio.type.includes('mp4') ? 'voice.mp4' : 'voice.webm'); const response = await api('/api/voice/transcribe', { method:'POST', body:form }); const result = await response.json(); if (!response.ok) throw new Error(result.detail || 'Voice transcription failed. Try again.'); return result.text; };
  const loadChats = async () => { const r = await api('/api/conversations'); if (r.ok) setChats((await r.json()).conversations || []); };
  useEffect(() => { loadChats(); }, []);
  useEffect(() => {
    const textarea = document.querySelector('.composer textarea');
    const onKeyDown = event => { if (event.key === 'Enter' && !event.shiftKey) { event.preventDefault(); textarea?.form?.requestSubmit(); } };
    textarea?.addEventListener('keydown', onKeyDown);
    return () => textarea?.removeEventListener('keydown', onKeyDown);
  }, [messages.length]);
  useEffect(() => {
    const header = document.querySelector('.chat-area header');
    let mark = header?.querySelector('.corner-chrona');
    if (messages.length && header && !mark) { mark = document.createElement('img'); mark.className = 'corner-chrona'; mark.src = '/CHRONA.png'; mark.alt = 'Chrona'; header.appendChild(mark); }
    if (!messages.length && mark) mark.remove();
  }, [messages.length]);
  useEffect(() => {
    const profile = document.querySelector('.sidebar .profile');
    if (!profile || profile.querySelector('.logout')) return undefined;
    const button = document.createElement('button'); button.className = 'logout'; button.type = 'button'; button.title = 'Log out'; button.setAttribute('aria-label', 'Log out'); button.textContent = '⇥';
    const logout = event => { event.stopPropagation(); onLogout(); };
    button.addEventListener('click', logout); profile.insertAdjacentElement('afterend', button);
    return () => { button.removeEventListener('click', logout); button.remove(); };
  }, [onLogout]);
  const newChat = async () => { const r = await api('/api/conversations', { method:'POST' }); if (!r.ok) return; const item = await r.json(); setChatId(item.id); setMessages([]); setAttachment(null); setResumeText(''); setView('chat'); loadChats(); };
  const openChat = async id => { const r = await api(`/api/conversations/${id}`); if (!r.ok) return; const data = await r.json(); setChatId(data.id); setMessages((data.messages || []).map(x => ({ role:x.role, text:x.content }))); setResumeText(data.resumeText || ''); setAttachment(null); setView('chat'); };
  const send = async event => { event.preventDefault(); const text = prompt.trim(); if ((!text && !attachment) || busy) return; let id = chatId; if (!id) { const r = await api('/api/conversations', { method:'POST' }); if (!r.ok) return; id = (await r.json()).id; setChatId(id); } const userText = text || 'Please review the attached file.'; const next = [...messages, { role:'user', text:attachment ? `${userText} | Attached file: ${attachment.name}` : userText }]; setMessages(next); setPrompt(''); setBusy(true); const form = new FormData(); form.set('messages', JSON.stringify(next.map(x => ({ role:x.role, content:x.text })))); form.set('conversationId', id); if (resumeText) form.set('resumeText', resumeText); if (attachment) form.set('attachment', attachment); try { const r = await api('/api/chat', { method:'POST', body:form }); const result = await r.json(); if (!r.ok) throw new Error(result.detail || result.error); const complete = [...next, { role:'assistant', text:result.reply, model:result.model }]; setMessages(complete); const savedResume = result.resumeText || resumeText; if (result.resumeText) setResumeText(result.resumeText); await api(`/api/conversations/${id}`, { method:'PUT', headers:{'Content-Type':'application/json'}, body:JSON.stringify({ messages:complete, title:userText, resumeText:savedResume }) }); setAttachment(null); loadChats(); } catch (error) { setMessages(current => [...current, { role:'assistant', text:error.message || 'Could not reach Chrona.' }]); } finally { setBusy(false); } };
  const nav = (key, label) => <button className={view === key ? 'active' : ''} type="button" onClick={() => { setView(key); if (key === 'chat' && !chatId) newChat(); }}>{label}</button>;
  return <main className="workspace"><aside className="sidebar"><div className="brand"><img src="/CHRONA.png" alt="" /><span>CHRONA <i>ATC</i></span></div><button className="new-chat" type="button" onClick={newChat}>＋ New chat</button><div className="side-links">{nav('chat', '◈ New chat')}{nav('agents', '◎ Agents')}{nav('profile', '◌ Profile')}{nav('settings', '⚙ Settings')}</div><div className="history"><div className="history-label">RECENT CHATS</div>{chats.slice(0, 8).map(chat => <button type="button" title={chat.title} key={chat.id} onClick={() => openChat(chat.id)}>{chat.title}</button>)}</div><button className="profile" type="button" onClick={() => setView('profile')}><span className="avatar">{name.slice(0,2).toUpperCase()}</span><span><b>{name}</b><small>Personal workspace</small></span></button></aside><section className="chat-area">{view === 'chat' && <Chat messages={messages} prompt={prompt} setPrompt={setPrompt} attachment={attachment} setAttachment={setAttachment} fileInput={fileInput} busy={busy} send={send} transcribeVoice={transcribeVoice} />}{view === 'agents' && <Page title="Agents" subtitle="Chrona’s specialist AI team"><div className="agent-page-grid">{agentList.map(([title, text]) => <article className="agent-model-card" key={title}><h3>{title}</h3><p>{text}</p></article>)}</div></Page>}{view === 'profile' && <Page title="Your profile" subtitle={`Everything saved under ${name}'s private workspace.`}><h3>Chat history</h3><div className="profile-history">{chats.length ? chats.map(chat => <button key={chat.id} type="button" onClick={() => openChat(chat.id)}><b>{chat.title}</b><small>{chat.updatedAt ? new Date(chat.updatedAt).toLocaleString() : ''}</small></button>) : <p>No conversations yet.</p>}</div></Page>}{view === 'settings' && <Page title="Settings" subtitle="Personalize how Chrona looks."><div className="settings-row"><div><h3>Appearance</h3><p>Switch between the dark workspace and a light workspace.</p></div><button className="primary" type="button" onClick={() => setTheme(theme === 'dark' ? 'light' : 'dark')}>Use {theme === 'dark' ? 'light' : 'dark'} theme</button></div></Page>}</section><TaskDialogs dialogs={dialogs} /></main>;
}

function Page({ title, subtitle, children }) { return <div className="workspace-page"><p className="eyebrow">CHRONA ATC</p><h1>{title}</h1><p className="page-subtitle">{subtitle}</p>{children}</div>; }
function Chat({ messages, prompt, setPrompt, attachment, setAttachment, fileInput, busy, send, transcribeVoice }) {
  const [listening, setListening] = useState(false), [voiceStatus, setVoiceStatus] = useState('');
  const seenCount = useRef(messages.length);
  const recorder = useRef(null), mediaStream = useRef(null);
  useEffect(() => {
    if (messages.length > seenCount.current && messages.at(-1)?.role === 'assistant' && window.speechSynthesis) speakText(messages.at(-1).text);
    seenCount.current = messages.length;
  }, [messages]);
  useEffect(() => () => { recorder.current?.stop(); mediaStream.current?.getTracks().forEach(track => track.stop()); window.speechSynthesis?.cancel(); }, []);
  const toggleMic = async () => {
    if (listening) { recorder.current?.stop(); setVoiceStatus('Finishing recording…'); return; }
    if (!navigator.mediaDevices?.getUserMedia || !window.MediaRecorder) { setVoiceStatus('Audio recording is not supported here. Try Chrome or Edge over localhost.'); return; }
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio:true }); mediaStream.current = stream;
      const mimeType = ['audio/webm;codecs=opus','audio/webm','audio/mp4'].find(type => MediaRecorder.isTypeSupported(type));
      const capture = new MediaRecorder(stream, mimeType ? { mimeType } : undefined), chunks = []; recorder.current = capture;
      capture.ondataavailable = event => { if (event.data.size) chunks.push(event.data); };
      capture.onerror = () => { setVoiceStatus('Recording failed. Please try again.'); setListening(false); stream.getTracks().forEach(track => track.stop()); };
      capture.onstop = async () => {
        stream.getTracks().forEach(track => track.stop()); setListening(false);
        const audio = new Blob(chunks, { type:capture.mimeType || 'audio/webm' });
        if (!audio.size) { setVoiceStatus('No audio was recorded. Hold the mic while speaking, then tap again.'); return; }
        setVoiceStatus('Transcribing your voice…');
        try { const transcript = await transcribeVoice(audio); setPrompt(current => `${current}${current ? ' ' : ''}${transcript}`); setVoiceStatus(`Transcript added: ${transcript}`); }
        catch (error) { setVoiceStatus(error.message || 'Could not transcribe that audio. Try again.'); }
      };
      capture.start(); setListening(true); setVoiceStatus('Recording… tap the mic again when you’re done.');
    } catch (error) { setVoiceStatus(error.name === 'NotAllowedError' ? 'Allow microphone access in your browser to record your voice.' : 'Could not start the microphone. Check browser permissions and try again.'); }
  };
  return <><header><div className="crumb"><span className="status-dot" /> Chrona ATC <small>Personal</small></div></header>{!messages.length && <div className="welcome"><div className="chrona-mark"><img src="/CHRONA.png" alt="Chrona" /></div><p className="eyebrow">CHRONA ATC / READY</p><h1>What can I help<br />you <i>think through?</i></h1></div>}<div className="conversation">{messages.map((m, i) => <Message key={i} {...m} />)}{busy && <Message role="assistant" text="Thinking..." />}</div><div className="composer-wrap">{attachment && <div className="chat-file"><span>{attachment.name}</span><button type="button" onClick={() => setAttachment(null)}>×</button></div>}<input ref={fileInput} type="file" accept=".pdf,.docx,.txt" hidden onChange={e => setAttachment(e.target.files?.[0] || null)} /><form className="composer" onSubmit={send}><button className="attach" type="button" onClick={() => fileInput.current?.click()}>＋</button><textarea rows="1" value={prompt} onChange={e => setPrompt(e.target.value)} placeholder="Message Chrona ATC…" /><button className={`voice-input${listening ? ' is-listening' : ''}`} type="button" onClick={toggleMic} disabled={busy} title={listening ? 'Stop voice input' : 'Speak to Chrona'} aria-label={listening ? 'Stop voice input' : 'Speak to Chrona'}>{listening ? '◼' : '🎙'}</button><button className="send" type="submit" disabled={busy}>↑</button></form><p className="voice-status" aria-live="polite">{voiceStatus || 'Voice input adds a transcript to your message. Master replies are read aloud.'}</p></div></>;
}
function speakText(text) { const utterance = new SpeechSynthesisUtterance(String(text).replace(/[#*_`>]/g, '').replace(/\n+/g, '. ')); const voices = window.speechSynthesis.getVoices(); const voice = voices.find(item => item.lang.toLowerCase() === 'en-in') || voices.find(item => item.lang.toLowerCase().startsWith('en')); utterance.voice = voice || null; utterance.lang = voice?.lang || 'en-IN'; utterance.rate = 1.4; window.speechSynthesis.cancel(); window.speechSynthesis.speak(utterance); }
function Message({ role, text, model }) { return <div className={`message ${role}`}>{model && <small>{model}</small>}<div className="message-body">{String(text).split('\n').map((line, i) => line ? <p key={i}>{line}</p> : <br key={i} />)}</div>{role === 'assistant' && text && <button type="button" className="speak-reply" onClick={() => speakText(text)} aria-label="Read this reply aloud" title="Read this reply aloud">🔊 Listen</button>}</div>; }
