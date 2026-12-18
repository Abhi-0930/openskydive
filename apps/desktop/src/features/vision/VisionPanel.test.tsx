import { act, fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import type { BackendClient, ServerMessage } from '../../services/ws/client'
import { VisionPanel } from './VisionPanel'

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

const vlm = { name: 'vlm:3b', size_bytes: 3e9, vision: true, tools: false, context_length: 32768 }
const textOnly = { ...vlm, name: 'text:8b', vision: false }

function ready() {
  const f = fakeClient()
  render(<VisionPanel client={f.client} />)
  f.push('permission.state', { screen_capture: true })
  f.push('models', { available: true, error: null, models: [vlm, textOnly], selected: 'vlm:3b' })
  fireEvent.change(screen.getByRole('textbox', { name: 'Question' }), { target: { value: 'What is open?' } })
  return f
}

describe('VisionPanel', () => {
  it('lists only vision-capable models and selects one', () => {
    const { client, sent, push } = fakeClient()
    render(<VisionPanel client={client} />)
    expect(sent[0]?.type).toBe('models.list')
    push('models', { available: true, error: null, models: [vlm, textOnly], selected: null })
    expect(screen.queryByRole('option', { name: /text:8b/ })).toBeNull()
    fireEvent.change(screen.getByRole('combobox'), { target: { value: 'vlm:3b' } })
    expect(sent.at(-1)).toMatchObject({ type: 'model.select', payload: { name: 'vlm:3b' } })
  })

  it('explains when Ollama is not running', () => {
    const { client, push } = fakeClient()
    render(<VisionPanel client={client} />)
    push('models', { available: false, error: 'connection refused', models: [], selected: null })
    expect(screen.getByText(/Ollama is not running \(connection refused\)/)).toBeInTheDocument()
  })

  it('keeps Ask disabled without screen permission', () => {
    const { client, push } = fakeClient()
    render(<VisionPanel client={client} />)
    push('models', { available: true, error: null, models: [vlm], selected: 'vlm:3b' })
    fireEvent.change(screen.getByRole('textbox'), { target: { value: 'hi' } })
    expect(screen.getByRole('button', { name: 'Ask' })).toBeDisabled()
  })

  it('asks, streams progress, and shows the structured answer', () => {
    const { sent, push } = ready()
    fireEvent.click(screen.getByRole('button', { name: 'Ask' }))
    const ask = sent.at(-1)!
    expect(ask).toMatchObject({ type: 'vision.ask', payload: { question: 'What is open?' } })

    push('vision.delta', { request_id: ask.id, text: '{"answer":' })
    expect(screen.getByRole('status')).toHaveTextContent('10 characters')
    push('vision.answer', {
      request_id: ask.id,
      model: 'vlm:3b',
      answer: 'A code editor.',
      observations: ['dark theme'],
      duration_ms: 4200,
      image_width: 1024,
      image_height: 640,
    })
    expect(screen.getByText('A code editor.')).toBeInTheDocument()
    expect(screen.getByText('dark theme')).toBeInTheDocument()
    expect(screen.getByText(/4\.2 s/)).toBeInTheDocument()
  })

  it('cancels a pending question', () => {
    const { sent, push } = ready()
    fireEvent.click(screen.getByRole('button', { name: 'Ask' }))
    const ask = sent.at(-1)!
    fireEvent.click(screen.getByRole('button', { name: 'Cancel' }))
    expect(sent.at(-1)).toMatchObject({ type: 'task.cancel', payload: { task_id: ask.id } })
    push('task.progress', { task_id: ask.id, status: 'cancelled', message: '' })
    expect(screen.getByRole('button', { name: 'Ask' })).toBeEnabled()
  })

  it('shows a model error for the pending question', () => {
    const { sent, push } = ready()
    fireEvent.click(screen.getByRole('button', { name: 'Ask' }))
    push('error', { code: 'model_error', message: 'model ran out of memory', reply_to: sent.at(-1)!.id })
    expect(screen.getByText('model ran out of memory')).toBeInTheDocument()
  })
})
