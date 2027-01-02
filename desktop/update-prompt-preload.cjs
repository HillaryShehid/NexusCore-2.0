// Preload for the small in-app update prompt. It exposes only two calls:
// listen for the prompt content and send the user's choice back.

const { contextBridge, ipcRenderer } = require('electron')

contextBridge.exposeInMainWorld('nexusUpdatePrompt', {
  onShow: (callback) => {
    ipcRenderer.on('update-prompt:show', (_event, payload) => callback(payload))
  },
  send: (action) => {
    ipcRenderer.send('update-prompt:action', String(action))
  },
})
