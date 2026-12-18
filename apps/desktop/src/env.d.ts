/// <reference types="vite/client" />
import type { OpenSkydiveApi } from '../electron/preload'

declare global {
  interface Window {
    openskydive: OpenSkydiveApi
  }
}
