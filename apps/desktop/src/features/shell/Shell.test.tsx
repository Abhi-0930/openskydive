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
    expect(screen.getByText('Nothing yet.')).toBeInTheDocument()
  })
})
