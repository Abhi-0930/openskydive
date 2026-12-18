import '@testing-library/jest-dom/vitest'
import { cleanup } from '@testing-library/react'
import { afterEach, beforeEach, vi } from 'vitest'

// The preload bridge (window.openskydive) does not exist in jsdom; give every test a fresh mock.
beforeEach(() => {
  if (typeof window === 'undefined') return // node-environment tests
  window.openskydive = {
    getConnectionInfo: vi.fn(),
    requestAttention: vi.fn(),
    setWindowMode: vi.fn(),
    hideWindow: vi.fn(),
    minimizeWindow: vi.fn(),
  }
})

afterEach(() => cleanup())
