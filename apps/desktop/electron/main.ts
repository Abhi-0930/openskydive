import { join, resolve } from 'node:path'
import { app, BrowserWindow, globalShortcut, ipcMain, Menu, nativeImage, screen, shell, Tray } from 'electron'
import { BackendProcess, type BackendInfo } from './backend'

const isDev = !app.isPackaged
// Packaged: the PyInstaller-built backend in resources/backend, writing logs and downloaded speech
// models to the per-user app data folder (Program Files is read-only). Development: uv from source.
const userData = app.getPath('userData')
const backend = new BackendProcess(
  app.isPackaged
    ? {
        command: join(process.resourcesPath, 'backend', 'openskydive-backend.exe'),
        args: [],
        cwd: join(process.resourcesPath, 'backend'),
        env: {
          OPENSKYDIVE_LOG_DIR: join(userData, 'logs'),
          OPENSKYDIVE_VOICE_DATA_DIR: join(userData, 'voice'),
        },
      }
    : {
        command: 'uv',
        args: ['run', '--frozen', 'python', '-m', 'app.main'],
        cwd: resolve(app.getAppPath(), '..', 'backend'),
      },
)
let backendReady: Promise<BackendInfo> | null = null
const STOP_SHORTCUT = 'Control+Alt+Escape' // shown in the UI as Ctrl+Alt+Esc
// The backend's own-window guard finds the app by this exact title: never change one without the other.
const WINDOW_TITLE = 'OpenSkydive'

type Mode = 'compact' | 'expanded'
const SIZES: Record<Mode, { width: number; height: number }> = {
  compact: { width: 440, height: 148 },
  expanded: { width: 780, height: 840 },
}

let win: BrowserWindow | null = null
let tray: Tray | null = null
let quitting = false

const resource = (name: string) =>
  app.isPackaged ? join(process.resourcesPath, name) : join(app.getAppPath(), 'resources', name)

function createWindow(): BrowserWindow {
  const w = new BrowserWindow({
    ...SIZES.expanded,
    minWidth: 400,
    minHeight: 140,
    title: WINDOW_TITLE,
    icon: resource('icon.png'),
    frame: false, // the app draws its own draggable title bar
    show: false,
    backgroundColor: '#ffffff',
    webPreferences: {
      preload: join(__dirname, '../preload/preload.js'),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
    },
  })
  // Keep the assistant out of its own screenshots (WDA_EXCLUDEFROMCAPTURE on Windows 10 2004+).
  w.setContentProtection(true)
  w.once('ready-to-show', () => w.show())
  w.on('page-title-updated', (e) => e.preventDefault()) // keep WINDOW_TITLE whatever the page says
  // Closing hides to the tray; quitting happens from the tray menu (or app.quit()).
  w.on('close', (e) => {
    if (!quitting) {
      e.preventDefault()
      w.hide()
    }
  })

  // Never navigate the app window or open new windows; send http(s) links to the real browser.
  w.webContents.setWindowOpenHandler(({ url }) => {
    if (url.startsWith('https://')) void shell.openExternal(url)
    return { action: 'deny' }
  })
  w.webContents.on('will-navigate', (e) => e.preventDefault())

  const devUrl = process.env['ELECTRON_RENDERER_URL']
  if (isDev && devUrl) void w.loadURL(devUrl)
  else void w.loadFile(join(__dirname, '../renderer/index.html'))
  return w
}

function showWindow(): void {
  if (!win) return
  if (win.isMinimized()) win.restore()
  win.show()
  win.focus()
}

function setMode(mode: Mode): void {
  if (!win) return
  const { width, height } = SIZES[mode]
  win.setAlwaysOnTop(mode === 'compact', 'floating') // the floating bar stays above other apps
  win.setResizable(mode === 'expanded')
  const bounds = win.getBounds()
  // Keep the window on screen when it grows: anchor to its display's work area.
  const area = screen.getDisplayMatching(bounds).workArea
  const x = Math.min(Math.max(bounds.x, area.x), area.x + area.width - width)
  const y = Math.min(Math.max(bounds.y, area.y), area.y + area.height - height)
  win.setBounds({ x, y, width, height })
}

function createTray(): void {
  tray = new Tray(nativeImage.createFromPath(resource('tray.png')))
  tray.setToolTip(WINDOW_TITLE)
  tray.setContextMenu(
    Menu.buildFromTemplate([
      { label: 'Show OpenSkydive', click: showWindow },
      { label: 'Emergency stop (Ctrl+Alt+Esc)', click: () => void backend.stopAutomation() },
      { type: 'separator' },
      { label: 'Quit OpenSkydive', click: () => app.quit() },
    ]),
  )
  tray.on('click', showWindow)
}

function isTrustedSender(frameUrl: string | undefined): boolean {
  if (!frameUrl) return false
  const devUrl = process.env['ELECTRON_RENDERER_URL']
  return frameUrl.startsWith('file://') || (isDev && !!devUrl && frameUrl.startsWith(devUrl))
}

ipcMain.on('window:attention', (event) => {
  if (!isTrustedSender(event.senderFrame?.url)) return
  showWindow()
  win?.flashFrame(true)
})
ipcMain.on('window:mode', (event, mode: unknown) => {
  if (isTrustedSender(event.senderFrame?.url) && (mode === 'compact' || mode === 'expanded')) setMode(mode)
})
ipcMain.on('window:hide', (event) => {
  if (isTrustedSender(event.senderFrame?.url)) win?.hide()
})
ipcMain.on('window:minimize', (event) => {
  if (isTrustedSender(event.senderFrame?.url)) win?.minimize()
})

ipcMain.handle('backend:connection-info', async (event) => {
  if (!isTrustedSender(event.senderFrame?.url)) throw new Error('Untrusted sender')
  if (!backendReady) throw new Error('Backend not started')
  return backendReady
})

// One OpenSkydive at a time: a second launch just brings the existing window forward.
if (!app.requestSingleInstanceLock()) {
  app.quit()
} else {
  app.on('second-instance', showWindow)
  void app.whenReady().then(() => {
    backendReady = backend.start()
    backendReady.catch((err: unknown) => console.error(`[backend] failed to start: ${String(err)}`))
    win = createWindow()
    createTray()
    // Works even when another app has focus: that is exactly when automation is running.
    if (!globalShortcut.register(STOP_SHORTCUT, () => void backend.stopAutomation())) {
      console.error(`Could not register emergency stop shortcut ${STOP_SHORTCUT}`)
    }
  })
}

app.on('will-quit', () => globalShortcut.unregisterAll())

let stopping = false
app.on('before-quit', (e) => {
  quitting = true // lets the window really close
  if (stopping) return
  stopping = true
  e.preventDefault()
  tray?.destroy()
  void backend.stop().finally(() => app.exit(0))
})
