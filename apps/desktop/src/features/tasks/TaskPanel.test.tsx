import { fireEvent, render, screen } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { fakeClient } from '../../test/fakeClient'
import { TaskPanel } from './TaskPanel'


const requestAttention = vi.fn()
beforeEach(() => {
  requestAttention.mockClear()
  window.openskydive = { getConnectionInfo: vi.fn(), requestAttention }
})

function ready() {
  const f = fakeClient()
  render(<TaskPanel client={f.client} />)
  f.push('permission.state', { screen_capture: true, automation: true })
  f.push('models', { available: true, error: null, models: [], selected: 'vlm:3b' })
  fireEvent.change(screen.getByRole('textbox', { name: 'Task' }), { target: { value: 'Open Calculator' } })
  fireEvent.click(screen.getByRole('button', { name: 'Start task' }))
  return { ...f, taskId: f.sent.at(-1)!.id }
}

const step = {
  index: 1,
  active_window: 'Calculator',
  screen_changed: null,
  previous_step_succeeded: null,
  verification_note: '',
  plan: [],
  expectation: 'Calculator is open',
  actions: [
    { id: 'a', type: 'open_application', risk: 'launch', status: 'succeeded', started_at: 0, duration_ms: 5, result: null, error: null },
  ],
  confirmed: true,
  model_ms: 61000,
}

describe('TaskPanel', () => {
  it('explains what is missing before a task can start', () => {
    const { client, push } = fakeClient()
    render(<TaskPanel client={client} />)
    expect(screen.getByPlaceholderText('Allow screen capture first')).toBeInTheDocument()
    push('permission.state', { screen_capture: true, automation: false })
    expect(screen.getByPlaceholderText('Allow computer control first')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Start task' })).toBeDisabled()
  })

  it('starts a task, asks for confirmation, and sends the answer', () => {
    const { sent, push, taskId } = ready()
    expect(sent.at(-1)).toMatchObject({ type: 'task.start', payload: { instruction: 'Open Calculator' } })

    push('task.confirm', {
      task_id: taskId,
      request_id: 'r1',
      actions: [{ type: 'open_application', name: 'calculator' }],
      reason: 'Calculator opens',
      window: 'Calculator',
    })
    expect(requestAttention).toHaveBeenCalledOnce()
    const card = screen.getByRole('alertdialog', { name: 'Confirm action' })
    expect(card).toHaveTextContent('open_application {"name":"calculator"}')
    expect(card).toHaveTextContent('Expected: Calculator opens')
    expect(card).toHaveTextContent('act in Calculator')
    fireEvent.click(screen.getByRole('button', { name: 'Approve' }))
    expect(sent.at(-1)).toMatchObject({ type: 'task.confirm.reply', payload: { request_id: 'r1', approved: true } })
    expect(screen.queryByRole('alertdialog')).toBeNull()
  })

  it('shows steps and the final outcome', () => {
    const { push, taskId } = ready()
    push('task.progress', { task_id: taskId, status: 'running', message: 'Step 1: thinking' })
    expect(screen.getByText('Step 1: thinking')).toBeInTheDocument()
    push('task.step', { task_id: taskId, step })
    expect(screen.getByRole('list', { name: 'Task steps' })).toHaveTextContent('✓ open_application')
    expect(screen.getByText('Expecting: Calculator is open')).toBeInTheDocument()
    push('task.step', { task_id: taskId, step: { ...step, index: 2, previous_step_succeeded: true, actions: [] } })
    expect(screen.getByText(/previous step verified/)).toBeInTheDocument()
    push('task.progress', { task_id: taskId, status: 'succeeded', message: 'The result is 42.' })
    expect(screen.getByText('Task succeeded: The result is 42.')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Start task' })).toBeEnabled()
  })

  it('starts a task from a voice transcript, or only fills the box when turned off', () => {
    const { client, sent, push } = fakeClient()
    render(<TaskPanel client={client} />)
    push('permission.state', { screen_capture: true, automation: true })
    push('models', { available: true, error: null, models: [], selected: 'vlm:3b' })
    push('voice.transcript', { text: 'Open Calculator', language: 'en', audio_ms: 1, transcribe_ms: 1, truncated: false })
    expect(sent.at(-1)).toMatchObject({ type: 'task.start', payload: { instruction: 'Open Calculator' } })
    push('task.progress', { task_id: sent.at(-1)!.id, status: 'cancelled', message: 'Cancelled.' })

    fireEvent.click(screen.getByRole('checkbox', { name: /Start tasks from voice/ }))
    const count = sent.length
    push('voice.transcript', { text: 'Open Paint', language: 'en', audio_ms: 1, transcribe_ms: 1, truncated: false })
    expect(sent.length).toBe(count)
    expect(screen.getByRole('textbox', { name: 'Task' })).toHaveValue('Open Paint')
  })

  it('shows thinking progress while the model generates', () => {
    const { push, taskId } = ready()
    push('task.progress', { task_id: taskId, status: 'running', message: 'Step 1: thinking' })
    push('task.thinking', { task_id: taskId, chars: 240 })
    expect(screen.getByText('Step 1: thinking (240 characters so far)')).toBeInTheDocument()
  })

  it('saying "stop" cancels the running task; other speech does not start another', () => {
    const { sent, push, taskId } = ready()
    const count = sent.length
    push('voice.transcript', { text: 'open paint', language: 'en', audio_ms: 1, transcribe_ms: 1, truncated: false })
    expect(sent.length).toBe(count)
    expect(screen.getByText(/say “stop” to cancel/)).toBeInTheDocument()
    push('voice.transcript', { text: 'Stop.', language: 'en', audio_ms: 1, transcribe_ms: 1, truncated: false })
    expect(sent.at(-1)).toMatchObject({ type: 'task.cancel', payload: { task_id: taskId } })
  })

  it('cancels a running task', () => {
    const { sent, taskId } = ready()
    fireEvent.click(screen.getByRole('button', { name: 'Cancel task' }))
    expect(sent.at(-1)).toMatchObject({ type: 'task.cancel', payload: { task_id: taskId } })
  })
})
