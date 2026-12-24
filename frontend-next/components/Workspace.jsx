'use client';

import { useEffect, useRef, useState } from 'react';
import { remote } from './remote';
import GmailSettings from './GmailSettings';
import DesktopAssistant, { stopAssistant } from './DesktopAssistant';
import TaskDialogs from './TaskDialogs';
import SpotifyAddon, { SpotifyInline, spotifyCommand, useSpotifyPlayer } from './SpotifyAddon';
import { AmazonProvider, AmazonSettings, AmazonMessage, ShoppingProgress } from './AmazonShopping';

const agentList = [
  ['Master chatbot', 'Provider: Groq\nModel: openai/gpt-oss-20b\nUnderstands each request, answers normal questions, and routes specialist work.'],
  ['Prompt safety check', 'Provider: Groq\nModel: meta-llama/llama-prompt-guard-2-22m\nChecks inputs for unsafe prompt-injection attempts before they reach Chrona.'],
  ['Resume analyst', 'Provider: Google Gemini\nModel: gemini-2.5-flash\nCompares resumes with job descriptions and finds strengths, gaps, and match score.'],
  ['Email drafter', 'Provider: Groq\nModel: qwen/qwen3.8-27b\nWrites tailored professional emails from user context.'],
  ['YouTube study notes', 'Provider: Groq\nModels: whisper-large-v3-turbo + openai/gpt-oss-120b\nTranscribes videos and turns them into structured study notes.'],
];

export default function Workspace({ name, token, theme, setTheme, onLogout }) {
  const [messages, setMessages] = useState([]), [prompt, setPrompt] = useState(''), [voiceDraft, setVoiceDraft] = useState(false), [attachment, setAttachment] = useState(null), [resumeText, setResumeText] = useState(''), [busy, setBusy] = useState(false), [chats, setChats] = useState([]), [chatId, setChatId] = useState(''), [view, setView] = useState('chat');
  const resume = useRef(), email = useRef(), youtube = useRef(), agents = useRef(), image = useRef(), openAgents = useRef(), fileInput = useRef();
  const dialogs = { resume, email, youtube, agents, image, openAgents };
  const addons = useRef();
  const sending = useRef(false);
  const chatVersion = useRef(0);
  const revision = useRef(0);
  const headers = { Authorization: `Bearer ${token}` };
  const api = async (url, options = {}) => fetch(remote(url,options), { ...options, headers: { ...headers, ...(options.headers || {}) } });
  const spotify = useSpotifyPlayer(api, view === 'chat');
  const executeDesktopTask = async taskId => { const response = await api('/api/desktop/tasks/execute', { method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({ taskId, confirmed:true }) }); const result = await response.json(); if (!response.ok) throw new Error(result.detail || result.error || 'Desktop task could not run.'); return result; };
  const transcribeVoice = async audio => { const form = new FormData(); form.set('audio', audio, audio.type.includes('mp4') ? 'voice.mp4' : 'voice.webm'); const response = await api('/api/voice/transcribe', { method:'POST', body:form }); const result = await response.json(); if (!response.ok) throw new Error(result.detail || 'Voice transcription failed. Try again.'); return result.text; };
  const loadChats = async () => { const r = await api('/api/conversations'); if (r.ok) setChats((await r.json()).conversations || []); };
  useEffect(() => { loadChats(); }, []);
  useEffect(() => {
    const textarea = document.querySelector('.composer textarea');
    const onKeyDown = event => { if (event.key === 'Enter' && !event.shiftKey) { event.preventDefault(); textarea?.form?.requestSubmit(); } };
    textarea?.addEventListener('keydown', onKeyDown);
    return () => textarea?.removeEventListener('keydown', onKeyDown);
  }, [messages.length, view]);
  useEffect(() => {
    const header = document.querySelector('.chat-area header');
    let mark = header?.querySelector('.corner-chrona');
    if (messages.length && header && !mark) { mark = document.createElement('img'); mark.className = 'corner-chrona'; mark.src = '/CHRONA.png'; mark.alt = 'Chrona'; header.appendChild(mark); }
    if (!messages.length && mark) mark.remove();
  }, [messages.length]);
  const newChat = async () => { chatVersion.current++; const r = await api('/api/conversations', { method:'POST' }); if (!r.ok) return; const item = await r.json(); revision.current=0; setChatId(item.id); setMessages([]); setAttachment(null); setResumeText(''); setView('chat'); loadChats(); };
  const openChat = async (id, background = false) => {
    const version = ++chatVersion.current;
    const response = await api('/api/conversations/' + id);
    if (!response.ok || chatVersion.current !== version || (background && sending.current)) return false;
    const data = await response.json();
    if (chatVersion.current !== version || (background && sending.current)) return false;
    revision.current = data.revision || 0;
    setChatId(data.id);
    setMessages((data.messages || []).map(x => ({ role:x.role, text:x.content, amazon:x.amazon, taskResult:x.taskResult })));
    if (!background) {
      setResumeText('');
      setAttachment(null);
      setView('chat');
    }
    return true;
  };
  const syncTurn = async update => {
    if (sending.current || (chatId && chatId !== update.chat) || revision.current >= update.revision) return;
    if (await openChat(update.chat,true)) loadChats();
  };
  useEffect(() => {
    async function handoff() {
      const pair = location.hash.match(/^#pair\/([A-F0-9]{10})$/);
      if (pair || sessionStorage.getItem('pairCode')) {
        if (pair) {
          sessionStorage.setItem('pairCode',pair[1]);
          history.replaceState(null,'',location.pathname);
        }
        setView('settings');
        window.dispatchEvent(new Event('chrona-pair'));
        return;
      }
      const match = location.hash.match(/^#assistant\/([0-9a-f]{24})\/(chat|image|resume|email|gmail|youtube|addons|profile|settings|agents|attach)$/);
      if (!match || !localStorage.getItem('chronaAssistantDevice') || sending.current) return;
      const [, id, target] = match;
      if (!await openChat(id)) return;
      history.replaceState(null,'',location.pathname+location.search);
      if (target === 'gmail') {
        const response = await api('/api/email/gmail/connect');
        const result = await response.json();
        if (response.ok && result.url?.startsWith('https://accounts.google.com/o/oauth2/v2/auth?')) {
          location.replace(result.url);
        } else {
          window.alert(result.detail || 'Gmail connection is unavailable.');
        }
        return;
      }
      if (['profile','agents','settings','addons'].includes(target)) setView(target);
      else if (['image','resume','email','youtube'].includes(target)) dialogs[target].current?.showModal();
      else if (target==='attach') requestAnimationFrame(() => document.querySelector('.composer textarea')?.focus());
    }
    handoff();
    window.addEventListener('hashchange',handoff);
    return () => window.removeEventListener('hashchange',handoff);
  }, [token]);
  const send = async (event, submitted) => {
    event?.preventDefault();
    const text = (submitted ?? prompt).trim();
    const file = submitted ? null : attachment;
    if (sending.current) return;
    if ((!text && !file) || busy) return;
    const command = !submitted && !file && !voiceDraft &&
      spotifyCommand(text, spotify.result?.kind === 'player');
    // An explicit command never goes to the chat model. Keep chat usable
    // while Spotify Connect wakes up or moves to another track.
    if (command && !command.titleOnly) {
      if (!spotify.busy && !spotify.wait) setPrompt('');
      await spotify.playTyped(command);
      return;
    }
    const voiceRequest = !submitted && voiceDraft;
    if (!submitted) setVoiceDraft(false);
    sending.current = true;
    const version = chatVersion.current;
    const baseRevision = revision.current;
    setBusy(true);
    try {
      if (command?.titleOnly) {
        const handled = await spotify.playTyped(command);
        if (chatVersion.current !== version) return;
        if (handled) setPrompt(value => value.trim() === text ? '' : value);
        if (handled !== false) return;
      }
      let id = chatId;
      if (!id) {
        const created = await api('/api/conversations', { method: 'POST' });
        if (!created.ok) throw new Error('Could not create this chat.');
        id = (await created.json()).id;
        if (chatVersion.current !== version) return;
        setChatId(id);
      }
      const userText = text || (file?.type?.startsWith('image/') ? 'Solve the questions in this image.' : 'Please review the attached file.');
      const question = { role: 'user', text: file ? userText + ' | Attached file: ' + file.name : userText };
      const next = [...messages, question];
      setMessages(next);
      if (!submitted) setPrompt(value => value.trim() === text ? '' : value);
      const form = new FormData();
      form.set('conversationId', id);
      form.set('requestId', crypto.randomUUID());
      form.set('messages', JSON.stringify(next.filter(m => !m.amazon).map(m => ({ role:m.role, content:m.text }))));
      if (resumeText) form.set('resumeText', resumeText);
      if (file) form.set('attachment', file);
      const r = await api('/api/chat', { method:'POST', body:form });
      const result = await r.json();
      if (!r.ok) throw new Error(result.detail || result.error);
      const amazon = result.intent === 'amazon' ? result.taskResult.requestId || result.taskResult.action || 'shopping' : undefined;
      const complete = [...messages, { ...question, amazon }, { role:'assistant', text:result.reply, model:result.model,
        taskResult:result.taskResult, speak:voiceRequest, amazon }];
      if (chatVersion.current === version) {
        setMessages(complete);
        if (result.resumeText) setResumeText(result.resumeText);
        if (file) setAttachment(null);
      }
      // Persist the reference only. Provider data stays in the live render tree.
      const history = complete.map(m => m.amazon ? { role:m.role, text:m.text, amazon:m.amazon } : m);
      const saved = await api('/api/conversations/' + id, { method:'PUT', headers:{'Content-Type':'application/json'},
        body:JSON.stringify({ revision:baseRevision, messages:history, title:userText, resumeText:result.resumeText || resumeText }) });
      if (!saved.ok) throw new Error('Could not save chat history.');
      const persisted = await saved.json().catch(() => ({}));
      if (chatVersion.current === version) {
        if (persisted.reload) await openChat(id);
        else revision.current = persisted.revision ?? baseRevision+1;
      }
      loadChats();
    } catch (error) {
      if (chatVersion.current === version) setMessages(current => [...current, { role:'assistant', text:error.message || 'Could not reach Chrona.' }]);
    } finally {
      sending.current = false;
      setBusy(false);
    }
  };
  const updateDraft = (index, draft) => setMessages(current => current.map((message, messageIndex) => {
    if (messageIndex !== index || message.taskResult?.type !== 'email_draft') return message;
    const suffix = message.taskResult.requiresSendApproval ? `\n\n${message.taskResult.approvalText}` : '';
    const receiver = message.taskResult.requiresSendApproval ? `Receiver: ${message.taskResult.recipient}\n\n` : '';
    return { ...message, text: `${receiver}${draft}${suffix}`, taskResult:{ ...message.taskResult, email:draft } };
  }));
  const nav = (key, label) => <button className={view === key ? 'active' : ''} type="button" onClick={() => { setView(key); if (key === 'chat' && !chatId) newChat(); }}>{label}</button>;
  return <AmazonProvider api={api} dialog={addons} chatId={chatId} busy={busy} submit={text => text && send(null, text)}>
    <main className="workspace">
      <aside className="sidebar">
        <div className="brand"><img src="/CHRONA.png" alt="" /><span>CHRONA <i>ATC</i></span></div>
        <button className="new-chat" type="button" onClick={newChat}>+ New chat</button>
        <div className="side-links">{nav('chat', 'New chat')}{nav('agents', 'Agents')}{nav('addons', 'Add-ons')}{nav('profile', 'Profile')}{nav('settings', 'Settings')}<button type="button" onClick={() => image.current?.showModal()}>Image check</button></div>
        <div className="history"><div className="history-label">RECENT CHATS</div>{chats.slice(0, 8).map(chat => <button type="button" title={chat.title} key={chat.id} onClick={() => openChat(chat.id)}>{chat.title}</button>)}</div>
        <div className="profile-row"><button className="profile" type="button" onClick={() => setView('profile')}><span className="avatar">{name.slice(0,2).toUpperCase()}</span><span><b>{name}</b><small>Personal workspace</small></span></button><button className="logout" type="button" onClick={() => { stopAssistant(token); onLogout(); }} title="Log out">Log out</button></div>
      </aside>
      <section className="chat-area">
        <DesktopAssistant token={token} chatId={chatId} sending={busy} onTurn={syncTurn} visible={view === 'settings'} />
        {view === 'chat' && <Chat spotify={spotify} addons={addons} openAddons={() => setView('addons')} messages={messages} prompt={prompt} setPrompt={setPrompt} setVoiceDraft={setVoiceDraft} updateDraft={updateDraft} attachment={attachment} setAttachment={setAttachment} fileInput={fileInput} busy={busy} send={send} transcribeVoice={transcribeVoice} executeDesktopTask={executeDesktopTask} />}
        {view === 'agents' && <Page title="Agents" subtitle="Chrona specialist AI team"><div className="agent-page-grid">{agentList.map(([title, text]) => <article className="agent-model-card" key={title}><h3>{title}</h3><p>{text}</p></article>)}</div></Page>}
        <SpotifyAddon page={view === 'addons'} onClose={() => setView('chat')} player={spotify} dialog={addons} api={api}><AmazonSettings /></SpotifyAddon>
        {view === 'profile' && <Page title="Your profile" subtitle={`Everything saved under ${name}'s private workspace.`}><h3>Chat history</h3><div className="profile-history">{chats.length ? chats.map(chat => <button key={chat.id} type="button" onClick={() => openChat(chat.id)}><b>{chat.title}</b><small>{chat.updatedAt ? new Date(chat.updatedAt).toLocaleString() : ''}</small></button>) : <p>No conversations yet.</p>}</div></Page>}
        {view === 'settings' && <Page title="Settings" subtitle="Personalize how Chrona looks."><GmailSettings api={api} /><div className="settings-row"><div><h3>Appearance</h3><p>Switch between the dark workspace and a light workspace.</p></div><button className="primary" type="button" onClick={() => setTheme(theme === 'dark' ? 'light' : 'dark')}>Use {theme === 'dark' ? 'light' : 'dark'} theme</button></div></Page>}
      </section>
      <TaskDialogs dialogs={dialogs} emailApi={api} />
    </main>
  </AmazonProvider>;
}

function Page({ title, subtitle, children }) { return <div className="workspace-page"><p className="eyebrow">CHRONA ATC</p><h1>{title}</h1><p className="page-subtitle">{subtitle}</p>{children}</div>; }
function Chat({ spotify, addons, openAddons, messages, prompt, setPrompt, setVoiceDraft, updateDraft, attachment, setAttachment, fileInput, busy, send, transcribeVoice, executeDesktopTask }) {
  const [listening, setListening] = useState(false);
  const [voiceStatus, setVoiceStatus] = useState('');
  const [speakingIndex, setSpeakingIndex] = useState(null);
  const seenCount = useRef(messages.length);
  const transcript = useRef(null);
  useEffect(() => {
    if (messages.at(-1)?.amazon) {
      const latestPrompt = transcript.current?.lastElementChild?.previousElementSibling;
      latestPrompt?.scrollIntoView({ block: 'start', behavior: 'smooth' });
    }
  }, [messages]);
  const recorder = useRef(null);
  const mediaStream = useRef(null);
  const speechSession = useRef(0);

  const stopSpeech = () => {
    speechSession.current += 1;
    window.speechSynthesis?.cancel();
    setSpeakingIndex(null);
  };
  const startSpeech = (index, text) => {
    const session = ++speechSession.current;
    setSpeakingIndex(index);
    speakText(text, () => {
      if (speechSession.current === session) setSpeakingIndex(null);
    });
  };

  useEffect(() => {
    const latest = messages.at(-1);
    if (messages.length > seenCount.current && latest?.role === 'assistant' && latest.speak && window.speechSynthesis) {
      startSpeech(messages.length - 1, latest.taskResult?.type === 'email_draft' ? latest.taskResult.email : latest.text);
    }
    seenCount.current = messages.length;
  }, [messages]);

  useEffect(() => () => {
    recorder.current?.stop();
    mediaStream.current?.getTracks().forEach(track => track.stop());
    speechSession.current += 1;
    window.speechSynthesis?.cancel();
  }, []);

  const toggleMic = async () => {
    if (listening) { recorder.current?.stop(); setVoiceStatus('Finishing recording...'); return; }
    if (!navigator.mediaDevices?.getUserMedia || !window.MediaRecorder) {
      setVoiceStatus('Audio recording is not supported here. Try Chrome or Edge over HTTPS or localhost.');
      return;
    }
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio:true });
      mediaStream.current = stream;
      const mimeType = ['audio/webm;codecs=opus','audio/webm','audio/mp4'].find(type => MediaRecorder.isTypeSupported(type));
      const capture = new MediaRecorder(stream, mimeType ? { mimeType } : undefined);
      const chunks = [];
      recorder.current = capture;
      capture.ondataavailable = event => { if (event.data.size) chunks.push(event.data); };
      capture.onerror = () => {
        setVoiceStatus('Recording failed. Please try again.');
        setListening(false);
        stream.getTracks().forEach(track => track.stop());
      };
      capture.onstop = async () => {
        stream.getTracks().forEach(track => track.stop());
        setListening(false);
        const audio = new Blob(chunks, { type:capture.mimeType || 'audio/webm' });
        if (!audio.size) { setVoiceStatus('No audio was recorded. Please try again.'); return; }
        setVoiceStatus('Transcribing your voice...');
        try {
          const transcript = await transcribeVoice(audio);
          setPrompt(current => `${current}${current ? ' ' : ''}${transcript}`);
          setVoiceDraft(true);
          setVoiceStatus(`Transcript added: ${transcript}`);
        } catch (error) {
          setVoiceStatus(error.message || 'Could not transcribe that audio. Try again.');
        }
      };
      capture.start();
      setListening(true);
      setVoiceStatus('Recording... tap Mic again when finished.');
    } catch (error) {
      setVoiceStatus(error.name === 'NotAllowedError' ? 'Allow microphone access in your browser to record.' : 'Could not start the microphone. Check browser permissions.');
    }
  };

  return <>
    <header><div className="crumb"><span className="status-dot" /> Chrona ATC <small>Personal</small></div>
      <button className="spotify-launch" type="button" onClick={openAddons}>Add-ons</button>
    </header>
    {!messages.length && !spotify.inline && <div className="welcome"><div className="chrona-mark"><img src="/CHRONA.png" alt="Chrona" /></div><p className="eyebrow">CHRONA ATC / READY</p><h1>What can I help<br />you <i>think through?</i></h1></div>}
    <div className="conversation" ref={transcript}>
      {messages.map((message, index) => message.taskResult?.type?.startsWith('amazon_')
        ? <AmazonMessage key={message.amazon + index} message={message} previous={messages[index - 1]} />
        : <Message key={index} {...message} isSpeaking={speakingIndex === index} onSpeak={() => startSpeech(index, message.taskResult?.type === 'email_draft' ? message.taskResult.email : message.text)} onStopSpeech={stopSpeech} executeDesktopTask={executeDesktopTask} updateDraft={value => updateDraft(index, value)} />)}
      {busy && !spotify.busy && <ShoppingProgress text={messages.at(-1)?.text || ''} />}
    </div>
    <SpotifyInline player={spotify} dialog={addons} />
    <div className="composer-wrap">
      {attachment && <div className="chat-file"><span>{attachment.name}</span><button type="button" onClick={() => setAttachment(null)}>Remove</button></div>}
      <input ref={fileInput} type="file" accept=".pdf,.docx,.txt,.jpg,.jpeg,.png,.webp" hidden onChange={event => setAttachment(event.target.files?.[0] || null)} />
      <form className="composer" onSubmit={send}>
        <button className="attach" type="button" onClick={() => fileInput.current?.click()} aria-label="Attach a file">+</button>
        <textarea rows="1" value={prompt} onChange={event => { setPrompt(event.target.value); setVoiceDraft(false); }} placeholder="Message Chrona ATC..." />
        <button className={`voice-input${listening ? ' is-listening' : ''}`} type="button" onClick={toggleMic} disabled={busy} title={listening ? 'Stop recording' : 'Speak to Chrona'} aria-label={listening ? 'Stop recording' : 'Speak to Chrona'}>{listening ? 'Stop' : 'Mic'}</button>
        <button className="send" type="submit" disabled={busy}>Send</button>
      </form>
      <p className="voice-status" aria-live="polite">{voiceStatus || 'Mic input gets a spoken reply. Typed input stays written; use Speak when you want audio.'}</p>
    </div>
  </>;
}
function speakText(text, onEnd) { const utterance = new SpeechSynthesisUtterance(String(text).replace(/[#*_`>]/g, '').replace(/\n+/g, '. ')); const voices = window.speechSynthesis.getVoices(); const voice = voices.find(item => item.lang.toLowerCase() === 'en-in') || voices.find(item => item.lang.toLowerCase().startsWith('en')); utterance.voice = voice || null; utterance.lang = voice?.lang || 'en-IN'; utterance.rate = 1.4; utterance.onend = onEnd; utterance.onerror = onEnd; window.speechSynthesis.cancel(); window.speechSynthesis.speak(utterance); }
function Message({ role, text, model, taskResult, isSpeaking, onSpeak, onStopSpeech, executeDesktopTask, updateDraft }) { const [desktopStatus, setDesktopStatus] = useState(''); const connectGmail = async () => { try { const session = JSON.parse(localStorage.getItem('chronaSession') || '{}'); const response = await fetch('/api/email/gmail/connect', { headers:{ Authorization:`Bearer ${session.token || ''}` } }); const result = await response.json(); if (!response.ok) throw new Error(result.detail || result.error); if (!window.open(result.url, 'chrona-gmail-connect', 'width=540,height=700')) throw new Error('Allow pop-ups, then click Connect Gmail again.'); } catch (error) { window.alert(error.message || 'Could not open Gmail connection.'); } }; const runDesktop = async () => { if (!taskResult?.taskId) return; const description = (taskResult.plan || []).map(step => step.summary).join('\n'); if (!window.confirm(`Approve Chrona to run:\n\n${description}`)) return; try { setDesktopStatus('Running and verifying...'); const result = await executeDesktopTask(taskResult.taskId); const failed = result.results?.find(step => !step.ok); setDesktopStatus(failed ? failed.error : result.results?.at(-1)?.result?.message || 'Completed.'); } catch (error) { setDesktopStatus(error.message || 'Desktop task failed.'); } }; const needsGmail = role === 'assistant' && String(text).includes('Connect your Gmail account'); const desktopApproval = role === 'assistant' && taskResult?.type === 'desktop_task' && taskResult.requiresConfirmation; return <div className={`message ${role}`}>{model && <small>{model}</small>}{taskResult?.type !== 'email_draft' && <div className="message-body">{String(text).split('\n').map((line, i) => line ? <p key={i}>{line}</p> : <br key={i} />)}</div>}{taskResult?.type === 'email_draft' && <EmailDraftPanel taskResult={taskResult} updateDraft={updateDraft} />}{desktopApproval && <><button type="button" className="secondary-button" onClick={runDesktop}>Approve &amp; run desktop task</button>{desktopStatus && <p className="voice-status">{desktopStatus}</p>}</>}{needsGmail && <button type="button" className="secondary-button" onClick={connectGmail}>Connect Gmail to send</button>}{role === 'assistant' && text && <button type="button" className="speak-reply" onClick={isSpeaking ? onStopSpeech : onSpeak} aria-label={isSpeaking ? 'Stop spoken reply' : 'Speak this reply aloud'} title={isSpeaking ? 'Stop spoken reply' : 'Speak this reply aloud'}>{isSpeaking ? 'Stop' : 'Speak'}</button>}</div>; }

function EmailDraftPanel({ taskResult, updateDraft }) { const [copied, setCopied] = useState(false), [draft, setDraft] = useState(taskResult.email || ''); const copyDraft = async () => { try { await navigator.clipboard.writeText(draft); setCopied(true); setTimeout(() => setCopied(false), 1800); } catch { setCopied(false); } }; return <section className="chat-email-draft"><div className="chat-email-draft-head"><strong>{taskResult.requiresSendApproval ? 'Draft for ' + taskResult.recipient : 'Email draft'}</strong><button type="button" onClick={copyDraft}>{copied ? 'Copied' : 'Copy email'}</button></div><textarea className="chat-email-editor" rows={Math.min(18, Math.max(7, draft.split('\n').length))} value={draft} onChange={event => { setDraft(event.target.value); updateDraft?.(event.target.value); }} aria-label="Edit email draft" />{taskResult.requiresSendApproval && <p>{taskResult.approvalText}</p>}</section>; }
