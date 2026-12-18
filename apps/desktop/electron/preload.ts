import { contextBridge, ipcRenderer } from 'electron'

export interface ConnectionInfo {
  url: string
  token: string
}

const api = {
  /** Resolves once the backend is healthy; rejects if it failed to start. */
  getConnectionInfo: (): Promise<ConnectionInfo> => ipcRenderer.invoke('backend:connection-info'),
  /** Bring the window forward, e.g. when the agent needs a confirmation. */
  requestAttention: (): void => ipcRenderer.send('window:attention'),
  /** Compact floating bar (always on top) or the full window. */
  setWindowMode: (mode: 'compact' | 'expanded'): void => ipcRenderer.send('window:mode', mode),
  /** Hide to the system tray (the app keeps running). */
  hideWindow: (): void => ipcRenderer.send('window:hide'),
  minimizeWindow: (): void => ipcRenderer.send('window:minimize'),
}

export type OpenSkydiveApi = typeof api

contextBridge.exposeInMainWorld('openskydive', api)
