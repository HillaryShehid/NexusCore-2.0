// Minimal preload. The desktop shell exposes the app version as read-only text
// and nothing else, so web pages cannot reach Node or the file system.

const { contextBridge } = require('electron')

contextBridge.exposeInMainWorld('nexusDesktop', {
  version: '1.0.0',
  platform: process.platform,
})
