const { contextBridge, ipcRenderer } = require('electron');
contextBridge.exposeInMainWorld('chronaDesktop', {
  plan: instruction => ipcRenderer.invoke('agent:plan', instruction),
  execute: (taskId, confirmed) => ipcRenderer.invoke('agent:execute', taskId, confirmed),
  transcribe: (audio, mimeType) => ipcRenderer.invoke('agent:transcribe', audio, mimeType),
  setToken: token => ipcRenderer.invoke('agent:set-token', token),
  login: (email, password) => ipcRenderer.invoke('agent:login', email, password),
  hide: () => ipcRenderer.invoke('overlay:hide'),
  onWakeWord: callback => ipcRenderer.on('wake-word', callback)
});
