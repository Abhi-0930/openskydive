import { beforeEach, describe, expect, it } from 'vitest'
import type { ServerMessage } from '../services/ws/client'
import { useApp } from './app'

const msg = (type: string, payload: object) => ({ type, id: 'x', ts: 0, payload }) as ServerMessage
const record = (type: string, payload: object) => useApp.getState().record(msg(type, payload))

beforeEach(() => {
  useApp.setState({ conversation: [], activity: [], current: null })
  localStorage.clear()
})

describe('app store', () => {
  it('tracks the running task and records its outcome in the conversation', () => {
    record('task.progress', { task_id: 't', status: 'running', message: 'Step 1: thinking' })
    expect(useApp.getState().current).toEqual({ taskId: 't', text: 'Step 1: thinking' })
    record('task.progress', { task_id: 't', status: 'failed', message: 'Gave up.' })
    const s = useApp.getState()
    expect(s.current).toBeNull()
    expect(s.conversation.at(-1)).toMatchObject({ role: 'assistant', text: 'Gave up.', failed: true })
    expect(s.activity.at(-1)).toMatchObject({ text: 'Task failed: Gave up.', ok: false })
  })

  it('puts each agent action and console action on the timeline', () => {
    const rec = { id: 'a', type: 'click', risk: 'input', status: 'failed', started_at: 0, duration_ms: 1, result: null, error: 'covered' }
    record('task.step', { task_id: 't', step: { index: 2, previous_step_succeeded: false, actions: [rec] } })
    record('action.result', { batch_id: 'b', record: { ...rec, type: 'list_windows', status: 'succeeded', error: null } })
    expect(useApp.getState().activity.map((a) => [a.text, a.ok])).toEqual([
      ['Step 2: click — covered', false],
      ['Step 2: previous step did not work', false],
      ['list_windows', true],
    ])
  })

  it('records vision answers and keeps history bounded', () => {
    for (let i = 0; i < 250; i++) useApp.getState().say('user', `q${i}`)
    record('vision.answer', { request_id: 'q', model: 'm', answer: 'A code editor.', observations: [], duration_ms: 1, image_width: 1, image_height: 1 })
    const c = useApp.getState().conversation
    expect(c).toHaveLength(200)
    expect(c.at(-1)).toMatchObject({ role: 'assistant', text: 'A code editor.' })
  })

  it('persists preferences but never history', () => {
    useApp.getState().setPref('speakReplies', false)
    useApp.getState().say('user', 'private question about my screen')
    const saved = localStorage.getItem('openskydive-ui') ?? ''
    expect(JSON.parse(saved).state.prefs.speakReplies).toBe(false)
    expect(saved).not.toContain('private question')
  })
})
