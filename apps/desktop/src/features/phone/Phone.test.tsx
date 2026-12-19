import { fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { fakeClient } from '../../test/fakeClient'
import { TaskPanel } from '../tasks/TaskPanel'
import { PhonePanel } from './PhonePanel'
import { PhoneSettings } from './PhoneSettings'

const pixel = { serial: 'R58N', state: 'device', model: 'Pixel 7' }
const ready = { available: true, error: null, devices: [pixel, { serial: 'E1', state: 'unauthorized', model: '' }] }
const allPermissions = { screen_capture: true, automation: true, phone: true }
const models = { available: true, error: null, models: [], selected: 'vlm:3b' }

describe('task device picker', () => {
  it('offers ready phones and switches to the phone for "on my phone…"', () => {
    const { client, sent, push } = fakeClient()
    render(<TaskPanel client={client} />)
    expect(sent.map((m) => m.type)).toContain('phone.devices.list')
    push('phone.devices', ready)
    push('permission.state', allPermissions)
    push('models', models)
    const picker = screen.getByRole('combobox', { name: 'Device' })
    expect(screen.getAllByRole('option').map((o) => o.textContent)).toEqual(['this computer', 'phone: Pixel 7'])

    fireEvent.change(screen.getByRole('textbox', { name: 'Task' }), { target: { value: 'On my phone, open the calculator' } })
    expect(picker).toHaveValue('R58N') // visible before anything runs
    fireEvent.click(screen.getByRole('button', { name: 'Start task' }))
    expect(sent.at(-1)).toMatchObject({ type: 'task.start', payload: { device: 'R58N' } })
  })

  it('needs phone permission for phone tasks, and routes spoken phone tasks', () => {
    const { client, sent, push } = fakeClient()
    render(<TaskPanel client={client} />)
    push('phone.devices', ready)
    push('permission.state', { ...allPermissions, phone: false })
    push('models', models)
    fireEvent.change(screen.getByRole('combobox', { name: 'Device' }), { target: { value: 'R58N' } })
    expect(screen.getByPlaceholderText('Allow phone control first')).toBeInTheDocument()

    push('permission.state', allPermissions)
    push('voice.transcript', { text: 'on mobile open WhatsApp', language: 'en', audio_ms: 1, transcribe_ms: 1, truncated: false })
    expect(sent.at(-1)).toMatchObject({ type: 'task.start', payload: { device: 'R58N', instruction: 'on mobile open WhatsApp' } })
  })
})

describe('PhoneSettings', () => {
  it('shows connection states, toggles phone control and sends pairing details', () => {
    const { client, sent, push } = fakeClient()
    render(<PhoneSettings client={client} />)
    push('phone.devices', ready)
    expect(screen.getByText(/Pixel 7 — connected/)).toBeInTheDocument()
    expect(screen.getByText(/tap “Allow USB debugging”/)).toBeInTheDocument()
    fireEvent.click(screen.getByRole('checkbox', { name: /Allow phone control/ }))
    expect(sent.at(-1)).toMatchObject({ type: 'permission.set', payload: { phone: true, automation: null, screen_capture: null } })

    for (const [label, value] of [['Phone IP address', '192.168.1.5'], ['Pairing port', '41000'], ['Pairing code', '123456'], ['Connect port', '37000']]) {
      fireEvent.change(screen.getByRole('textbox', { name: label }), { target: { value } })
    }
    fireEvent.click(screen.getByRole('button', { name: 'Pair' }))
    expect(sent.at(-1)).toMatchObject({
      type: 'phone.pair',
      payload: { host: '192.168.1.5', pair_port: 41000, code: '123456', connect_port: 37000 },
    })
  })

  it('explains when adb is missing', () => {
    const { client, push } = fakeClient()
    render(<PhoneSettings client={client} />)
    push('phone.devices', { available: false, error: 'ADB was not found. Install it with: winget install Google.PlatformTools', devices: [] })
    expect(screen.getByText(/winget install Google.PlatformTools/)).toBeInTheDocument()
  })
})

describe('PhonePanel', () => {
  it('captures the phone screen with its elements and runs phone actions', () => {
    const { client, sent, push } = fakeClient()
    render(<PhonePanel client={client} />)
    push('phone.devices', ready)
    push('permission.state', allPermissions)
    fireEvent.click(screen.getByRole('button', { name: 'Capture phone screen' }))
    expect(sent.at(-1)).toMatchObject({ type: 'phone.capture', payload: { serial: 'R58N' } })
    push('phone.frame', {
      serial: 'R58N',
      width: 576,
      height: 1280,
      data: 'AAAA',
      front_app: 'com.android.launcher',
      elements: [{ element_id: 0, control_type: 'EditText', name: 'PIN', resource_id: 'pin', password: true }],
    })
    expect(screen.getByRole('img', { name: 'Phone screen' })).toBeInTheDocument()
    expect(screen.getByRole('list', { name: 'Phone elements' })).toHaveTextContent('0: EditText “PIN” · password')

    fireEvent.click(screen.getByRole('button', { name: 'Run on phone' }))
    const run = sent.at(-1)!
    expect(run).toMatchObject({ type: 'phone.action.run', payload: { serial: 'R58N', actions: [{ type: 'press_key', key: 'home' }] } })
    push('action.result', {
      batch_id: run.id,
      record: { id: 'a', type: 'phone.press_key', risk: 'input', status: 'succeeded', started_at: 0, duration_ms: 90, result: null, error: null },
    })
    expect(screen.getByRole('list', { name: 'Phone action results' })).toHaveTextContent('✓ phone.press_key')
  })
})
