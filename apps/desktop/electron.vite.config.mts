import { resolve } from 'node:path'
import tailwindcss from '@tailwindcss/vite'
import react from '@vitejs/plugin-react'
import { defineConfig } from 'electron-vite'

export default defineConfig({
  main: {
    build: { rollupOptions: { input: { main: resolve('electron/main.ts') } } },
  },
  preload: {
    // Sandboxed preloads must be CommonJS.
    build: { rollupOptions: { input: { preload: resolve('electron/preload.ts') }, output: { format: 'cjs' } } },
  },
  renderer: {
    root: '.',
    build: { rollupOptions: { input: resolve('index.html') } },
    plugins: [react(), tailwindcss()],
  },
})
