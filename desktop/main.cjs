// Nexus desktop shell.
// It opens the hosted Nexus site in a locked-down window. Login, accounts and
// data stay on the hosted backend. Each friend signs in to their own account.
// No shared passwords or tokens are stored in this app.

const { app, BrowserWindow, Menu, shell, session } = require('electron')
const path = require('node:path')

const NEXUS_URL = (process.env.NEXUS_DESKTOP_URL || 'https://nexuscore-2-0.hilalinventions.workers.dev/').trim()
const ALLOWED_ORIGIN = new URL(NEXUS_URL).origin

function isAllowed(url) {
  try {
    return new URL(url).origin === ALLOWED_ORIGIN
  } catch {
    return false
  }
}

let mainWindow = null

function createWindow() {
  mainWindow = new BrowserWindow({
    width: 1360,
    height: 880,
    minWidth: 980,
    minHeight: 640,
    title: 'Nexus',
    backgroundColor: '#050b0c',
    autoHideMenuBar: process.platform !== 'darwin',
    webPreferences: {
      preload: path.join(__dirname, 'preload.cjs'),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
      spellcheck: true,
    },
  })

  const contents = mainWindow.webContents
  contents.setWindowOpenHandler(({ url }) => {
    if (isAllowed(url)) {
      return { action: 'allow', overrideBrowserWindowOptions: { backgroundColor: '#050b0c' } }
    }
    if (/^https?:\/\//i.test(url)) {
      void shell.openExternal(url)
    }
    return { action: 'deny' }
  })
  contents.on('will-navigate', (event, url) => {
    if (isAllowed(url)) return
    event.preventDefault()
    if (/^https?:\/\//i.test(url)) void shell.openExternal(url)
  })

  // The hosted site does not need camera, mic or location access for login.
  session.defaultSession.setPermissionRequestHandler((_wc, _permission, callback) => callback(false))

  void mainWindow.loadURL(NEXUS_URL)
  mainWindow.on('closed', () => {
    mainWindow = null
  })
}

function buildMenu() {
  const template = [
    ...(process.platform === 'darwin'
      ? [{ role: 'appMenu' }]
      : []),
    { role: 'fileMenu' },
    { role: 'editMenu' },
    {
      label: 'View',
      submenu: [
        { role: 'reload' },
        { role: 'forceReload' },
        { role: 'toggleDevTools' },
        { type: 'separator' },
        { role: 'resetZoom' },
        { role: 'zoomIn' },
        { role: 'zoomOut' },
        { type: 'separator' },
        { role: 'togglefullscreen' },
      ],
    },
    {
      label: 'Help',
      submenu: [
        {
          label: 'Open Nexus in browser',
          click: () => void shell.openExternal(NEXUS_URL),
        },
      ],
    },
  ]
  Menu.setApplicationMenu(Menu.buildFromTemplate(template))
}

const gotLock = app.requestSingleInstanceLock()
if (!gotLock) {
  app.quit()
} else {
  app.on('second-instance', () => {
    if (mainWindow) {
      if (mainWindow.isMinimized()) mainWindow.restore()
      mainWindow.focus()
    }
  })
  app.whenReady().then(() => {
    buildMenu()
    createWindow()
    app.on('activate', () => {
      if (BrowserWindow.getAllWindows().length === 0) createWindow()
    })
  })
  app.on('window-all-closed', () => {
    if (process.platform !== 'darwin') app.quit()
  })
}
