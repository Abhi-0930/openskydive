import { act, fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import type { BackendClient, ServerMessage } from '../../services/ws/client'
import { AutomationPanel } from './AutomationPanel'

function fakeClient() {
  const sent: { type: string; id: string; payload: Record<string, unknown> }[] = []
  const listeners = new Set<(m: ServerMessage) => void>()
  const latest = new Map<string, ServerMessage>()
  const client = {
    send: (m: (typeof sent)[number]) => (sent.push(m), true),
    onMessage: (l: (m: ServerMessage) => void) => (listeners.add(l), () => listeners.delete(l)),
    last: (type: string) => latest.get(type),
  }
  const push = (type: string, payload: object) =>
    act(() => {
      const m = { type, id: 'x', ts: 0, payload } as ServerMessage
      latest.set(type, m)
      listeners.forEach((l) => l(m))
    })
  return { client: client as unknown as BackendClient, sent, push }
}

const record = (over: object) => ({
  id: 'b:0',
  type: 'list_windows',
  risk: 'read',
  status: 'succeeded',
  started_at: 0,
  duration_ms: 12,
  result: { windows: [] },
  error: null,
  ...over,
})

describe('AutomationPanel', () => {
  it('is disabled until computer control is allowed, and sends the grant', () => {
    const { client, sent } = fakeClient()
    render(<AutomationPanel client={client} />)
    expect(screen.getByRole('button', { name: 'Run actions' })).toBeDisabled()
    fireEvent.click(screen.getByRole('checkbox', { name: 'Allow computer control' }))
    expect(sent.at(-1)).toMatchObject({ type: 'permission.set', payload: { automation: true, screen_capture: null } })
  })

  it('runs the script and lists each result, then the outcome', () => {
    const { client, sent, push } = fakeClient()
    render(<AutomationPanel client={client} />)
    push('permission.state', { screen_capture: false, automation: true })
    fireEvent.change(screen.getByRole('textbox', { name: 'Actions (JSON)' }), {
      target: { value: '[{"type":"list_windows"},{"type":"click","target":{"element_id":0}}]' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Run actions' }))
    const run = sent.at(-1)!
    expect(run).toMatchObject({ type: 'action.run', payload: { actions: [{ type: 'list_windows' }, { type: 'click' }] } })

    push('action.result', { batch_id: run.id, record: record({}) })
    push('action.result', {
      batch_id: run.id,
      record: record({ id: 'b:1', type: 'click', status: 'failed', result: null, error: 'No element 0' }),
    })
    push('action.done', { batch_id: run.id, status: 'failed' })
    const items = screen.getAllByRole('listitem')
    expect(items).toHaveLength(2)
    expect(items[1]).toHaveTextContent('failed click')
    expect(items[1]).toHaveTextContent('No element 0')
    expect(screen.getByText('Batch failed.')).toBeInTheDocument()
  })

  it('reports malformed JSON without sending', () => {
    const { client, sent, push } = fakeClient()
    render(<AutomationPanel client={client} />)
    push('permission.state', { screen_capture: false, automation: true })
    fireEvent.change(screen.getByRole('textbox', { name: 'Actions (JSON)' }), { target: { value: '{"type":' } })
    const before = sent.length
    fireEvent.click(screen.getByRole('button', { name: 'Run actions' }))
    expect(sent.length).toBe(before)
    expect(screen.getByText(/JSON/)).toBeInTheDocument()
  })

  it('stop button sends automation.stop', () => {
    const { client, sent } = fakeClient()
    render(<AutomationPanel client={client} />)
    fireEvent.click(screen.getByRole('button', { name: /Stop/ }))
    expect(sent.at(-1)?.type).toBe('automation.stop')
  })
})
