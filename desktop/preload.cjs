// Minimal preload. The desktop shell exposes the app version as read-only text
// and nothing else, so web pages cannot reach Node or the file system.

const { contextBridge } = require('electron')

const versionArg = process.argv.find((arg) => arg.startsWith('--nexus-version='))
const version = versionArg ? versionArg.slice('--nexus-version='.length) : '0.0.0'

contextBridge.exposeInMainWorld('nexusDesktop', {
  version,
  platform: process.platform,
})
