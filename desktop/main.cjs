// Nexus desktop shell.
// It opens the hosted Nexus site in a locked-down window. Login, accounts and
// data stay on the hosted backend. Each friend signs in to their own account.
// No shared passwords or tokens are stored in this app.
//
// The shell updates itself in the background via electron-updater. The update
// feed is the public downloads branch (see build.publish in package.json), so
// it works without code signing and without any login.

const { app, BrowserWindow, Menu, ipcMain, screen, session, shell } = require('electron')
const fs = require('node:fs')
const path = require('node:path')
const { autoUpdater } = require('electron-updater')

const NEXUS_URL = (process.env.NEXUS_DESKTOP_URL || 'https://nexuscore-2.0.hilalinventions.workers.dev/').trim()
const ALLOWED_ORIGIN = new URL(NEXUS_URL).origin

const APP_TITLE = 'Nexus'
const DEFAULT_WIDTH = 1480
const DEFAULT_HEIGHT = 940
const MIN_WIDTH = 980
const MIN_HEIGHT = 640
const FIRST_UPDATE_CHECK_DELAY_MS = 8 * 1000
const UPDATE_CHECK_INTERVAL_MS = 4 * 60 * 60 * 1000

let mainWindow = null
let promptWindow = null
let updateTimer = null
let promptedVersion = null
let downloadedUpdate = null
let manualCheck = false
let logFile = null
let lastProgressBucket = -1

function isAllowed(url) {
  try {
    return new URL(url).origin === ALLOWED_ORIGIN
  } catch {
    return false
  }
}

// ---------------------------------------------------------------------------
// Update logging. Console output is lost in a packaged Windows app, so every
// check result and failure also goes to updater.log in the app's logs folder.
// ---------------------------------------------------------------------------

function getLogFile() {
  if (logFile !== null) return logFile
  try {
    const dir = app.getPath('logs')
    fs.mkdirSync(dir, { recursive: true })
    logFile = path.join(dir, 'updater.log')
  } catch {
    logFile = ''
  }
  return logFile
}

function logUpdate(level, message) {
  const line = `${new Date().toISOString()} [${level}] ${message}`
  if (level === 'error') console.error(line)
  else console.log(line)
  try {
    const file = getLogFile()
    if (file) fs.appendFileSync(file, `${line}\n`)
  } catch {
    // Logging must never break the app.
  }
}

function errorText(err) {
  if (err instanceof Error) return err.stack || `${err.name}: ${err.message}`
  return String(err)
}

// ---------------------------------------------------------------------------
// Window size and position memory.
// ---------------------------------------------------------------------------

function stateFilePath() {
  return path.join(app.getPath('userData'), 'window-state.json')
}

function readSavedState() {
  try {
    const raw = fs.readFileSync(stateFilePath(), 'utf8')
    const state = JSON.parse(raw)
    const width = Number(state.width)
    const height = Number(state.height)
    const x = Number(state.x)
    const y = Number(state.y)
    if (![width, height, x, y].every(Number.isFinite)) return null
    if (width < MIN_WIDTH || height < MIN_HEIGHT) return null
    const bounds = { x: Math.round(x), y: Math.round(y), width: Math.round(width), height: Math.round(height) }
    const visible = screen.getAllDisplays().some(({ workArea }) => {
      const overlapX = Math.min(bounds.x + bounds.width, workArea.x + workArea.width) - Math.max(bounds.x, workArea.x)
      const overlapY = Math.min(bounds.y + bounds.height, workArea.y + workArea.height) - Math.max(bounds.y, workArea.y)
      return overlapX >= 120 && overlapY >= 80
    })
    if (!visible) return null
    return { ...bounds, isMaximized: Boolean(state.isMaximized) }
  } catch {
    return null
  }
}

function defaultWindowBounds() {
  const { workAreaSize } = screen.getPrimaryDisplay()
  const width = Math.min(DEFAULT_WIDTH, Math.max(MIN_WIDTH, workAreaSize.width - 64))
  const height = Math.min(DEFAULT_HEIGHT, Math.max(MIN_HEIGHT, workAreaSize.height - 64))
  return { width, height }
}

function saveWindowState(win) {
  if (!win || win.isDestroyed() || win.isMinimized()) return
  try {
    const bounds = win.getNormalBounds()
    const state = { ...bounds, isMaximized: win.isMaximized() }
    fs.writeFileSync(stateFilePath(), `${JSON.stringify(state, null, 2)}\n`, 'utf8')
  } catch {
    // Remembering the window is optional.
  }
}

function createWindow() {
  const saved = readSavedState()
  const bounds = saved ? { x: saved.x, y: saved.y, width: saved.width, height: saved.height } : defaultWindowBounds()

  mainWindow = new BrowserWindow({
    ...bounds,
    minWidth: MIN_WIDTH,
    minHeight: MIN_HEIGHT,
    title: APP_TITLE,
    backgroundColor: '#050b0c',
    show: false,
    autoHideMenuBar: process.platform !== 'darwin',
    webPreferences: {
      preload: path.join(__dirname, 'preload.cjs'),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
      spellcheck: true,
      additionalArguments: [`--nexus-version=${app.getVersion()}`],
    },
  })

  if (saved && saved.isMaximized) mainWindow.maximize()

  mainWindow.once('ready-to-show', () => {
    if (mainWindow && !mainWindow.isDestroyed()) mainWindow.show()
  })
  // Never leave a hidden window behind if the remote page is slow to paint.
  setTimeout(() => {
    if (mainWindow && !mainWindow.isDestroyed() && !mainWindow.isVisible()) mainWindow.show()
  }, 2500)

  const contents = mainWindow.webContents
  // Keep the window title stable and friendly even if the site changes it.
  contents.on('page-title-updated', (event) => event.preventDefault())
  mainWindow.on('page-title-updated', (event) => event.preventDefault())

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

  let saveTimer = null
  const scheduleSave = () => {
    clearTimeout(saveTimer)
    saveTimer = setTimeout(() => saveWindowState(mainWindow), 400)
  }
  mainWindow.on('resize', scheduleSave)
  mainWindow.on('move', scheduleSave)
  mainWindow.on('close', () => {
    clearTimeout(saveTimer)
    saveWindowState(mainWindow)
  })

  // The hosted site does not need camera, mic or location access for login.
  session.defaultSession.setPermissionRequestHandler((_wc, _permission, callback) => callback(false))

  void mainWindow.loadURL(NEXUS_URL)
  mainWindow.on('closed', () => {
    if (promptWindow && !promptWindow.isDestroyed()) promptWindow.close()
    mainWindow = null
  })
}

// ---------------------------------------------------------------------------
// In-app update prompt (small frameless window, never a blocking dialog).
// ---------------------------------------------------------------------------

function closeUpdatePrompt(action) {
  if (promptWindow && !promptWindow.isDestroyed()) promptWindow.close()
  if (action === 'restart') installUpdateNow()
}

function showUpdatePrompt(payload) {
  if (!mainWindow || mainWindow.isDestroyed()) return
  if (promptWindow && !promptWindow.isDestroyed()) {
    promptWindow.webContents.send('update-prompt:show', payload)
    promptWindow.show()
    promptWindow.focus()
    return
  }

  promptWindow = new BrowserWindow({
    width: 420,
    height: 232,
    parent: mainWindow,
    modal: false,
    resizable: false,
    minimizable: false,
    maximizable: false,
    fullscreenable: false,
    frame: false,
    transparent: true,
    backgroundColor: '#00000000',
    show: false,
    skipTaskbar: true,
    title: 'Nexus update',
    webPreferences: {
      preload: path.join(__dirname, 'update-prompt-preload.cjs'),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
    },
  })
  promptWindow.setMenuBarVisibility(false)
  promptWindow.once('ready-to-show', () => {
    if (promptWindow && !promptWindow.isDestroyed()) promptWindow.show()
  })
  promptWindow.webContents.on('did-finish-load', () => {
    if (promptWindow && !promptWindow.isDestroyed()) promptWindow.webContents.send('update-prompt:show', payload)
  })
  promptWindow.on('closed', () => {
    promptWindow = null
  })
  void promptWindow.loadFile(path.join(__dirname, 'update-prompt.html'))
}

function showReadyPrompt(version) {
  promptedVersion = version
  showUpdatePrompt({
    mode: 'ready',
    eyebrow: 'Nexus update',
    title: 'A new Nexus is ready',
    message: `Version ${version} is downloaded. Restart to use it now, or keep working. It will install the next time you quit Nexus.`,
    primaryLabel: 'Restart now',
    primaryAction: 'restart',
    secondaryLabel: 'Later',
    secondaryAction: 'later',
  })
}

function showInfoPrompt(title, message) {
  showUpdatePrompt({
    mode: 'info',
    eyebrow: 'Nexus update',
    title,
    message,
    primaryLabel: 'OK',
    primaryAction: 'later',
    secondaryLabel: '',
    secondaryAction: 'later',
  })
}

function installUpdateNow() {
  if (!downloadedUpdate) return
  logUpdate('info', `restarting to install ${downloadedUpdate.version}`)
  setImmediate(() => {
    autoUpdater.quitAndInstall(false, true)
  })
}

ipcMain.on('update-prompt:action', (_event, action) => {
  const value = String(action || 'later')
  if (value === 'restart') logUpdate('info', 'user chose Restart now')
  else logUpdate('info', 'user chose Later; update will install on quit')
  closeUpdatePrompt(value === 'restart' ? 'restart' : 'later')
})

// ---------------------------------------------------------------------------
// Auto-updates. Quiet background check at startup, then every few hours.
// Download happens in the background; install happens on quit or on restart.
// ---------------------------------------------------------------------------

function setupAutoUpdater() {
  autoUpdater.autoDownload = true
  autoUpdater.autoInstallOnAppQuit = true
  autoUpdater.allowPrerelease = false
  autoUpdater.logger = {
    info: (m) => logUpdate('info', String(m)),
    warn: (m) => logUpdate('warn', String(m)),
    error: (m) => logUpdate('error', String(m)),
    debug: (m) => logUpdate('debug', String(m)),
  }

  autoUpdater.on('checking-for-update', () => {
    logUpdate('info', `checking for update (current ${app.getVersion()})`)
  })

  autoUpdater.on('update-available', (info) => {
    logUpdate('info', `update available: ${info.version}; downloading in background`)
  })

  autoUpdater.on('update-not-available', (info) => {
    logUpdate('info', `no update available (current ${app.getVersion()}, latest ${info.version || app.getVersion()})`)
    if (manualCheck) showInfoPrompt('Nexus is up to date', `You are on the newest version (${app.getVersion()}).`)
  })

  autoUpdater.on('download-progress', (progress) => {
    const bucket = Math.floor(Number(progress.percent || 0) / 25) * 25
    if (bucket > lastProgressBucket) {
      lastProgressBucket = bucket
      logUpdate('info', `download ${Math.round(progress.percent || 0)}% (${Math.round(progress.transferred || 0)}/${Math.round(progress.total || 0)} bytes)`)
    }
  })

  autoUpdater.on('update-downloaded', (info) => {
    downloadedUpdate = info
    logUpdate('info', `update downloaded: ${info.version}`)
    if (manualCheck || promptedVersion !== info.version) showReadyPrompt(info.version)
  })

  autoUpdater.on('error', (err) => {
    logUpdate('error', `update error: ${errorText(err)}`)
    if (manualCheck) {
      showInfoPrompt('Could not check for updates', 'Nexus will try again later. Details are saved in the updater log.')
    }
  })
}

async function checkForUpdates({ manual = false } = {}) {
  if (!app.isPackaged || process.env.NEXUS_DISABLE_UPDATES === '1') {
    const reason = !app.isPackaged ? 'app is not packaged' : 'NEXUS_DISABLE_UPDATES=1'
    logUpdate('info', `skipping update check: ${reason}`)
    if (manual) showInfoPrompt('Updates are off', 'This copy of Nexus does not check for updates.')
    return
  }
  manualCheck = manual
  lastProgressBucket = -1
  if (manual) promptedVersion = null
  if (manual && downloadedUpdate) {
    manualCheck = false
    showReadyPrompt(downloadedUpdate.version)
    return
  }
  try {
    const result = await autoUpdater.checkForUpdates()
    if (result && result.updateInfo) {
      logUpdate('info', `check finished: feed version ${result.updateInfo.version}`)
    }
  } catch (err) {
    logUpdate('error', `check failed: ${errorText(err)}`)
    if (manual) {
      showInfoPrompt('Could not check for updates', 'Nexus will try again later. Details are saved in the updater log.')
    }
  } finally {
    manualCheck = false
  }
}

function scheduleUpdateChecks() {
  if (!app.isPackaged) {
    logUpdate('info', 'running from source; automatic update checks are off')
    return
  }
  setTimeout(() => {
    void checkForUpdates()
  }, FIRST_UPDATE_CHECK_DELAY_MS)
  if (updateTimer) clearInterval(updateTimer)
  updateTimer = setInterval(() => {
    void checkForUpdates()
  }, UPDATE_CHECK_INTERVAL_MS)
}

// ---------------------------------------------------------------------------
// Menu
// ---------------------------------------------------------------------------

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
        { label: 'Reload', role: 'reload' },
        { label: 'Force Reload', role: 'forceReload' },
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
          label: 'Check for updates',
          click: () => void checkForUpdates({ manual: true }),
        },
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
    setupAutoUpdater()
    createWindow()
    scheduleUpdateChecks()
    app.on('activate', () => {
      if (BrowserWindow.getAllWindows().length === 0) createWindow()
    })
  })
  app.on('window-all-closed', () => {
    if (process.platform !== 'darwin') app.quit()
  })
}
