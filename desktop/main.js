const { app, BrowserWindow, ipcMain, safeStorage, screen, Tray, Menu } = require('electron');
const { spawn } = require('child_process');
const fs = require('fs');
const path = require('path');

let overlay, tray, wakeProcess;
const credentialPath = () => path.join(app.getPath('userData'), 'desktop-token.bin');
const loadToken = () => {
  try { const value = fs.readFileSync(credentialPath()); return safeStorage.isEncryptionAvailable() ? safeStorage.decryptString(value) : ''; } catch { return ''; }
};
const saveToken = token => {
  if (!safeStorage.isEncryptionAvailable()) throw new Error('Secure credential storage is not available on this computer.');
  fs.writeFileSync(credentialPath(), safeStorage.encryptString(token), { mode: 0o600 });
};
function createOverlay() {
  const { workArea } = screen.getPrimaryDisplay();
  overlay = new BrowserWindow({ width: 330, height: 430, x: workArea.x + workArea.width - 350, y: workArea.y + 22,
    frame: false, transparent: true, resizable: false, alwaysOnTop: true, skipTaskbar: true, show: false,
    webPreferences: { preload: path.join(__dirname, 'preload.js'), contextIsolation: true, nodeIntegration: false, sandbox: true } });
  overlay.setAlwaysOnTop(true, 'floating'); overlay.loadFile(path.join(__dirname, 'overlay', 'index.html'));
  overlay.once('ready-to-show', () => overlay.showInactive());
}
function launchWakeWord() {
  if (process.env.CHRONA_WAKE_WORD !== '1') return;
  const python = process.env.CHRONA_PYTHON || 'python';
  const backend = path.resolve(__dirname, '..', 'backend-python');
  wakeProcess = spawn(python, ['-m', 'desktop_agent.voice_service'], { cwd: backend, windowsHide: true, env: { ...process.env, PYTHONPATH: backend } });
  wakeProcess.stdout.on('data', data => { if (data.toString().includes('WAKE_WORD')) { overlay.showInactive(); overlay.webContents.send('wake-word'); } });
  wakeProcess.stderr.on('data', data => console.warn(`Chrona wake word: ${data}`));
}
async function backend(pathname, options = {}) {
  const token = loadToken(); if (!token) throw new Error('Sign in to Chrona in Settings before using desktop controls.');
  const response = await fetch(`http://127.0.0.1:${process.env.CHRONA_API_PORT || 8000}${pathname}`, { ...options, headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${token}`, ...(options.headers || {}) } });
  const data = await response.json().catch(() => ({})); if (!response.ok) throw new Error(data.detail || data.error || 'Chrona backend request failed.'); return data;
}
async function transcribe(audio, mimeType) {
  const token = loadToken(); if (!token) throw new Error('Sign in to Chrona in Settings before using voice controls.');
  const form = new FormData();
  form.set('audio', new Blob([audio], { type: mimeType || 'audio/webm' }), 'chrona-command.webm');
  const response = await fetch(`http://127.0.0.1:${process.env.CHRONA_API_PORT || 8000}/api/voice/transcribe`, { method: 'POST', headers: { Authorization: `Bearer ${token}` }, body: form });
  const data = await response.json().catch(() => ({})); if (!response.ok) throw new Error(data.detail || 'Voice transcription failed.'); return data.text;
}
async function desktopLogin(email, password) {
  const response = await fetch(`http://127.0.0.1:${process.env.CHRONA_API_PORT || 8000}/api/auth/login`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ email, password }) });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(data.detail || 'Could not sign in to Chrona.');
  saveToken(data.token); return { name: data.user?.name || 'Chrona user' };
}
app.whenReady().then(() => { createOverlay(); launchWakeWord(); tray = new Tray(path.join(__dirname, '..', 'frontend-next', 'public', 'CHRONA.png'));
  tray.setContextMenu(Menu.buildFromTemplate([{ label: 'Show Chrona', click: () => overlay.showInactive() }, { label: 'Quit', click: () => app.quit() }])); });
app.on('window-all-closed', event => event.preventDefault());
app.on('before-quit', () => wakeProcess?.kill());
ipcMain.handle('agent:plan', (_, instruction) => backend('/api/desktop/tasks/plan', { method: 'POST', body: JSON.stringify({ instruction }) }));
ipcMain.handle('agent:execute', (_, taskId, confirmed) => backend('/api/desktop/tasks/execute', { method: 'POST', body: JSON.stringify({ taskId, confirmed }) }));
ipcMain.handle('agent:transcribe', (_, audio, mimeType) => transcribe(audio, mimeType));
ipcMain.handle('agent:set-token', (_, token) => { if (!/^[-._~+/=A-Za-z0-9]+$/.test(token) || token.length < 20) throw new Error('Enter a valid Chrona session token.'); saveToken(token); return true; });
ipcMain.handle('agent:login', (_, email, password) => desktopLogin(String(email || '').trim(), String(password || '')));
ipcMain.handle('overlay:hide', () => overlay.hide());
