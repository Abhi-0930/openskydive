import { join, resolve } from 'node:path'
import { app, BrowserWindow, globalShortcut, ipcMain, shell } from 'electron'
import { BackendProcess, type BackendInfo } from './backend'

const isDev = !app.isPackaged
// shortcut: runs the backend from the source tree via uv; Phase 9 packaging replaces this path.
const backend = new BackendProcess({ cwd: resolve(app.getAppPath(), '..', 'backend') })
let backendReady: Promise<BackendInfo> | null = null
const STOP_SHORTCUT = 'Control+Alt+Escape' // shown in the UI as Ctrl+Alt+Esc

function createWindow(): BrowserWindow {
  const win = new BrowserWindow({
    width: 720,
    height: 760,
    title: 'OpenSkydive',
    show: false,
    autoHideMenuBar: true,
    webPreferences: {
      preload: join(__dirname, '../preload/preload.js'),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
    },
  })
  // Keep the assistant out of its own screenshots (WDA_EXCLUDEFROMCAPTURE on Windows 10 2004+).
  win.setContentProtection(true)
  win.once('ready-to-show', () => win.show())

  // Never navigate the app window or open new windows; send http(s) links to the real browser.
  win.webContents.setWindowOpenHandler(({ url }) => {
    if (url.startsWith('https://')) void shell.openExternal(url)
    return { action: 'deny' }
  })
  win.webContents.on('will-navigate', (e) => e.preventDefault())

  const devUrl = process.env['ELECTRON_RENDERER_URL']
  if (isDev && devUrl) void win.loadURL(devUrl)
  else void win.loadFile(join(__dirname, '../renderer/index.html'))
  return win
}

function isTrustedSender(frameUrl: string | undefined): boolean {
  if (!frameUrl) return false
  const devUrl = process.env['ELECTRON_RENDERER_URL']
  return frameUrl.startsWith('file://') || (isDev && !!devUrl && frameUrl.startsWith(devUrl))
}

ipcMain.on('window:attention', (event) => {
  if (!isTrustedSender(event.senderFrame?.url)) return
  const win = BrowserWindow.fromWebContents(event.sender)
  if (!win) return
  if (win.isMinimized()) win.restore()
  win.show()
  win.focus()
  win.flashFrame(true)
})

ipcMain.handle('backend:connection-info', async (event) => {
  if (!isTrustedSender(event.senderFrame?.url)) throw new Error('Untrusted sender')
  if (!backendReady) throw new Error('Backend not started')
  return backendReady
})

void app.whenReady().then(() => {
  backendReady = backend.start()
  backendReady.catch((err: unknown) => console.error(`[backend] failed to start: ${String(err)}`))
  createWindow()
  // Works even when another app has focus: that is exactly when automation is running.
  if (!globalShortcut.register(STOP_SHORTCUT, () => void backend.stopAutomation())) {
    console.error(`Could not register emergency stop shortcut ${STOP_SHORTCUT}`)
  }
  app.on('activate', () => {
    if (BrowserWindow.getAllWindows().length === 0) createWindow()
  })
})

app.on('window-all-closed', () => app.quit())
app.on('will-quit', () => globalShortcut.unregisterAll())

let quitting = false
app.on('before-quit', (e) => {
  if (quitting) return
  quitting = true
  e.preventDefault()
  void backend.stop().finally(() => app.exit(0))
})
