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
}

export type OpenSkydiveApi = typeof api

contextBridge.exposeInMainWorld('openskydive', api)
