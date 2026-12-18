import { act, fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import type { BackendClient, ServerMessage } from '../../services/ws/client'
import { VoiceBar } from './VoiceBar'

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
  const types = () => sent.map((m) => m.type)
  return { client: client as unknown as BackendClient, sent, push, types }
}

describe('VoiceBar', () => {
  it('lists microphones and records only while held', () => {
    const { client, sent, push, types } = fakeClient()
    render(<VoiceBar client={client} />)
    expect(types()).toEqual(['voice.devices.list'])
    push('voice.devices', { inputs: [{ index: 1, name: 'Mic Array' }], outputs: [], default_input: 1, default_output: null })
    fireEvent.change(screen.getByRole('combobox', { name: 'Microphone' }), { target: { value: '1' } })

    const talk = screen.getByRole('button', { name: 'Hold to talk' })
    fireEvent.pointerDown(talk)
    fireEvent.pointerDown(talk) // repeats are ignored
    expect(sent.at(-1)).toMatchObject({ type: 'voice.listen.start', payload: { device: 1 } })
    push('voice.state', { listening: true, speaking: false })
    expect(screen.getByRole('button', { name: /Listening/ })).toHaveAttribute('aria-pressed', 'true')
    fireEvent.pointerUp(talk)
    fireEvent.pointerLeave(talk)
    expect(types().filter((t) => t.startsWith('voice.listen'))).toEqual(['voice.listen.start', 'voice.listen.stop'])
  })

  it('supports holding Space on the button', () => {
    const { client, types } = fakeClient()
    render(<VoiceBar client={client} />)
    const talk = screen.getByRole('button', { name: 'Hold to talk' })
    fireEvent.keyDown(talk, { key: ' ' })
    fireEvent.keyUp(talk, { key: ' ' })
    expect(types().slice(-2)).toEqual(['voice.listen.start', 'voice.listen.stop'])
  })

  it('shows what was heard and voice errors', () => {
    const { client, push } = fakeClient()
    render(<VoiceBar client={client} />)
    push('voice.transcript', { text: 'open calculator', language: 'en', audio_ms: 900, transcribe_ms: 400, truncated: false })
    expect(screen.getByText('Heard: “open calculator”')).toBeInTheDocument()
    push('error', { code: 'voice_error', message: 'Could not open the microphone', reply_to: 'x' })
    expect(screen.getByText('Could not open the microphone')).toBeInTheDocument()
  })

  it('speaks task outcomes and vision answers unless turned off, and can stop', () => {
    const { client, sent, push } = fakeClient()
    render(<VoiceBar client={client} />)
    push('task.progress', { task_id: 't', status: 'running', message: 'Step 1: thinking' })
    expect(sent.some((m) => m.type === 'voice.speak')).toBe(false) // progress is not read out
    push('task.progress', { task_id: 't', status: 'succeeded', message: 'The result is 42.' })
    expect(sent.at(-1)).toMatchObject({ type: 'voice.speak', payload: { text: 'The result is 42.' } })

    push('voice.state', { listening: false, speaking: true })
    fireEvent.click(screen.getByRole('button', { name: 'Stop speaking' }))
    expect(sent.at(-1)?.type).toBe('voice.stop_speaking')

    fireEvent.click(screen.getByRole('checkbox', { name: 'Speak replies' }))
    const count = sent.length
    push('vision.answer', { request_id: 'q', model: 'm', answer: 'A code editor.', observations: [], duration_ms: 1, image_width: 1, image_height: 1 })
    expect(sent.length).toBe(count)
  })
})
