import { fireEvent, render, renderHook, screen } from '@testing-library/react'
import { beforeEach, describe, expect, it } from 'vitest'
import { useApp } from '../../stores/app'
import { fakeClient } from '../../test/fakeClient'
import { useSpokenReplies } from './useSpokenReplies'
import { VoiceBar } from './VoiceBar'

beforeEach(() => useApp.setState({ prefs: { speakReplies: true, voiceStartsTasks: true, micDevice: null } }))

describe('VoiceBar', () => {
  it('records only while held, from the microphone chosen in Settings', () => {
    useApp.getState().setPref('micDevice', 1)
    const { client, sent, push, types } = fakeClient()
    render(<VoiceBar client={client} />)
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

  it('shows what was heard, voice errors, and can stop speaking', () => {
    const { client, sent, push } = fakeClient()
    render(<VoiceBar client={client} />)
    push('voice.transcript', { text: 'open calculator', language: 'en', audio_ms: 900, transcribe_ms: 400, truncated: false })
    expect(screen.getByText('Heard: “open calculator”')).toBeInTheDocument()
    push('error', { code: 'voice_error', message: 'Could not open the microphone', reply_to: 'x' })
    expect(screen.getByText('Could not open the microphone')).toBeInTheDocument()
    push('voice.state', { listening: false, speaking: true })
    fireEvent.click(screen.getByRole('button', { name: 'Stop speaking' }))
    expect(sent.at(-1)?.type).toBe('voice.stop_speaking')
  })
})

describe('useSpokenReplies', () => {
  it('speaks final results and answers, not progress, and stops when turned off', () => {
    const { client, sent, push } = fakeClient()
    const { rerender } = renderHook(() => useSpokenReplies(client))
    push('task.progress', { task_id: 't', status: 'running', message: 'Step 1: thinking' })
    expect(sent).toHaveLength(0)
    push('task.progress', { task_id: 't', status: 'succeeded', message: 'The result is 42.' })
    expect(sent.at(-1)).toMatchObject({ type: 'voice.speak', payload: { text: 'The result is 42.' } })

    useApp.getState().setPref('speakReplies', false)
    rerender()
    push('vision.answer', { request_id: 'q', model: 'm', answer: 'A code editor.', observations: [], duration_ms: 1, image_width: 1, image_height: 1 })
    expect(sent).toHaveLength(1)
  })
})
