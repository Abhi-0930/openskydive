import { defineConfig } from '@playwright/test'

export default defineConfig({
  testDir: 'e2e',
  timeout: 180_000, // first launch may sync the backend's Python environment
  workers: 1,
  reporter: 'list',
})
