import { act, fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import type { BackendClient, ServerMessage } from '../../services/ws/client'
import { ScreenPanel } from './ScreenPanel'

function fakeClient(initialAllowed = false) {
  const sent: { type: string; payload: unknown }[] = []
  let listener: ((m: ServerMessage) => void) | null = null
  const client = {
    send: (m: { type: string; payload: unknown }) => (sent.push(m), true),
    onMessage: (l: (m: ServerMessage) => void) => ((listener = l), () => (listener = null)),
    last: () => ({ type: 'permission.state', id: 'x', ts: 0, payload: { screen_capture: initialAllowed } }),
  }
  const push = (type: string, payload: object) =>
    act(() => listener?.({ type, id: 'x', ts: 0, payload } as ServerMessage))
  return { client: client as unknown as BackendClient, sent, push }
}

const monitor = { index: 1, left: 0, top: 0, width: 1920, height: 1080 }

describe('ScreenPanel', () => {
  it('requests monitors and keeps capture disabled until permission is granted', () => {
    const { client, sent, push } = fakeClient()
    render(<ScreenPanel client={client} />)
    expect(sent[0]?.type).toBe('monitors.list')
    expect(screen.getByRole('button', { name: 'Capture' })).toBeDisabled()

    fireEvent.click(screen.getByRole('checkbox', { name: 'Allow screen capture' }))
    expect(sent.at(-1)).toMatchObject({ type: 'permission.set', payload: { screen_capture: true } })

    push('permission.state', { screen_capture: true })
    fireEvent.click(screen.getByRole('button', { name: 'Capture' }))
    expect(sent.at(-1)).toMatchObject({ type: 'screen.capture', payload: { monitor: 1 } })
  })

  it('uses permission state received before mount', () => {
    const { client } = fakeClient(true)
    render(<ScreenPanel client={client} />)
    expect(screen.getByRole('checkbox', { name: 'Allow screen capture' })).toBeChecked()
  })

  it('renders a received frame with the active window', () => {
    const { client, push } = fakeClient(true)
    render(<ScreenPanel client={client} />)
    push('screen.frame', {
      monitor,
      width: 2,
      height: 1,
      mime: 'image/jpeg',
      data: 'AAAA',
      captured_at: 0,
      active_window: { title: 'Notepad', process_id: 1, process_name: 'notepad.exe', left: 0, top: 0, width: 1, height: 1 },
      reply_to: null,
    })
    expect(screen.getByRole('img')).toHaveAttribute('src', 'data:image/jpeg;base64,AAAA')
    expect(screen.getByText(/Active: Notepad/)).toBeInTheDocument()
  })

  it('watches for changes without images and shows the active window', () => {
    const { client, sent, push } = fakeClient(true)
    render(<ScreenPanel client={client} />)
    const watch = screen.getByRole('checkbox', { name: /Watch for changes/ })
    fireEvent.click(watch)
    expect(sent.at(-1)).toMatchObject({ type: 'screen.watch.start', payload: { monitor: 1, interval_ms: 1000 } })
    push('screen.changed', { active_window: 'Calculator', window_changed: true, change: 12, captured_at: 0 })
    expect(screen.getByText(/Active: Calculator/)).toBeInTheDocument()
    fireEvent.click(watch)
    expect(sent.at(-1)?.type).toBe('screen.watch.stop')
  })

  it('stops live mode when the backend reports an error', () => {
    const { client, sent, push } = fakeClient(true)
    render(<ScreenPanel client={client} />)
    fireEvent.click(screen.getByRole('button', { name: 'Start live' }))
    expect(sent.at(-1)).toMatchObject({ type: 'screen.stream.start', payload: { interval_ms: 2000 } })
    push('error', { code: 'capture_failed', message: 'Screen capture failed', reply_to: null })
    expect(screen.getByRole('button', { name: 'Start live' })).toBeInTheDocument()
    expect(screen.getByText('Screen capture failed')).toBeInTheDocument()
  })
})
