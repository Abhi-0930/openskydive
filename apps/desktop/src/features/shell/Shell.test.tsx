import { act, fireEvent, render, screen } from '@testing-library/react'
import { beforeEach, describe, expect, it } from 'vitest'
import type { ConnectionState } from '../../services/ws/client'
import { useApp } from '../../stores/app'
import { fakeClient } from '../../test/fakeClient'
import { ActivityView } from '../history/ActivityView'
import { ConversationView } from '../history/ConversationView'
import { SettingsView } from '../settings/SettingsView'
import { CompactBar } from './CompactBar'
import { TitleBar } from './TitleBar'
import { TaskPanel } from '../tasks/TaskPanel'

const connected: ConnectionState = { status: 'connected', session: null, lastError: null, latencyMs: null }

beforeEach(() =>
  useApp.setState({
    conversation: [],
    activity: [],
    current: null,
    expanded: true,
    prefs: { speakReplies: true, voiceStartsTasks: true, micDevice: null },
  }),
)

describe('TitleBar', () => {
  it('switches between compact and expanded, minimizes, and hides to the tray', () => {
    render(<TitleBar status="connected" />)
    fireEvent.click(screen.getByRole('button', { name: 'Compact view' }))
    expect(useApp.getState().expanded).toBe(false)
    fireEvent.click(screen.getByRole('button', { name: 'Expand' }))
    expect(useApp.getState().expanded).toBe(true)
    fireEvent.click(screen.getByRole('button', { name: 'Minimize' }))
    fireEvent.click(screen.getByRole('button', { name: 'Hide to tray' }))
    expect(window.openskydive.minimizeWindow).toHaveBeenCalledOnce()
    expect(window.openskydive.hideWindow).toHaveBeenCalledOnce()
  })
})

describe('CompactBar', () => {
  it('shows the running task, then the last reply; Stop cancels the task and automation', () => {
    const { client, types, push } = fakeClient()
    render(<CompactBar client={client} state={connected} />)
    expect(screen.getByRole('status')).toHaveTextContent('Ready')
    act(() => useApp.getState().record({ type: 'task.progress', id: 'x', ts: 0, payload: { task_id: 't1', status: 'running', message: 'Step 2: thinking' } }))
    expect(screen.getByRole('status')).toHaveTextContent('Step 2: thinking')
    fireEvent.click(screen.getByRole('button', { name: 'Stop' }))
    expect(types().slice(-2)).toEqual(['task.cancel', 'automation.stop'])
    act(() => useApp.getState().record({ type: 'task.progress', id: 'x', ts: 0, payload: { task_id: 't1', status: 'cancelled', message: 'Cancelled.' } }))
    expect(screen.getByRole('status')).toHaveTextContent('Cancelled.')
    push('voice.state', { listening: true, speaking: false })
    expect(screen.getByRole('status')).toHaveTextContent('Listening…')
  })
})

describe('SettingsView', () => {
  it('sets permissions (only the changed one) and voice preferences', () => {
    const { client, sent, push } = fakeClient()
    render(<SettingsView client={client} />)
    expect(sent.map((m) => m.type)).toContain('voice.devices.list') // asks for microphones itself
    fireEvent.click(screen.getByRole('checkbox', { name: /Allow computer control/ }))
    expect(sent.at(-1)).toMatchObject({ type: 'permission.set', payload: { automation: true, screen_capture: null } })
    push('voice.devices', { inputs: [{ index: 2, name: 'Headset' }], outputs: [], default_input: 2, default_output: null })
    fireEvent.change(screen.getByRole('combobox', { name: 'Microphone' }), { target: { value: '2' } })
    fireEvent.click(screen.getByRole('checkbox', { name: /Speak replies/ }))
    expect(useApp.getState().prefs).toMatchObject({ micDevice: 2, speakReplies: false })
  })
})

describe('history views', () => {
  it('show the conversation and the activity timeline, and clear them', () => {
    useApp.getState().say('user', 'Open Calculator')
    useApp.getState().say('assistant', 'Gave up.', true)
    useApp.getState().log('open_application', true)
    render(
      <>
        <ConversationView />
        <ActivityView />
      </>,
    )
    expect(screen.getByRole('list', { name: 'Conversation' })).toHaveTextContent('Open Calculator')
    expect(screen.getByRole('region', { name: 'Activity timeline' })).toHaveTextContent('✓open_application')
    fireEvent.click(screen.getByRole('button', { name: 'Clear history' }))
    expect(screen.getByText('Nothing yet')).toBeInTheDocument()
  })
})

describe('cloud model', () => {
  const models = {
    available: true,
    error: null,
    models: [
      { name: 'qwen2.5vl:3b', size_bytes: 3.2e9, vision: true, tools: false, context_length: 4096, cloud: false },
      { name: 'claude-opus-5-5', size_bytes: 0, vision: true, tools: true, context_length: 1000000, cloud: true, provider: 'Anthropic' },
    ],
    selected: 'claude-opus-5-5',
  }

  it('is labelled as cloud and needs explicit consent in Settings', () => {
    const { client, sent, push } = fakeClient()
    render(<SettingsView client={client} />)
    push('models', models)
    expect(screen.getAllByRole('option', { name: /claude-opus-5-5 \(cloud · Anthropic\)/ }).length).toBeGreaterThan(0)
    const consent = screen.getByRole('checkbox', { name: /Allow sending screenshots to the cloud model/ })
    expect(consent).not.toBeChecked()
    fireEvent.click(consent)
    expect(sent.at(-1)).toMatchObject({ type: 'permission.set', payload: { cloud: true, phone: null, automation: null } })
  })

  it('blocks cloud tasks until consent, and shows each step’s on-screen result check', () => {
    const { client, sent, push } = fakeClient()
    render(<TaskPanel client={client} />)
    push('permission.state', { screen_capture: true, automation: true, phone: false, cloud: false })
    push('models', models)
    expect(screen.getByPlaceholderText(/Allow sending screenshots to the cloud model/)).toBeInTheDocument()

    push('permission.state', { screen_capture: true, automation: true, phone: false, cloud: true })
    fireEvent.change(screen.getByRole('textbox', { name: 'Task' }), { target: { value: 'Add 12 and 30' } })
    fireEvent.click(screen.getByRole('button', { name: 'Start task' }))
    const taskId = sent.at(-1)!.id
    push('task.step', {
      task_id: taskId,
      step: {
        index: 2, active_window: 'Calculator', screen_changed: true, previous_step_succeeded: true,
        text_verified: false, verification_note: '', plan: [], expectation: '42 shown', actions: [], confirmed: null, model_ms: 4000,
      },
    })
    expect(screen.getByText(/result not on screen/)).toBeInTheDocument()
  })
})
