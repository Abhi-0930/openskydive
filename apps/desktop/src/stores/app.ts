import { create } from 'zustand'
import { persist } from 'zustand/middleware'
import type { ServerMessage } from '../services/ws/client'

export type View = 'assistant' | 'activity' | 'settings' | 'tools'

export interface Prefs {
  speakReplies: boolean
  voiceStartsTasks: boolean
  micDevice: number | null
}

export interface Entry {
  id: string
  at: number
  role: 'user' | 'assistant'
  text: string
  failed?: boolean
}

export interface Activity {
  id: string
  at: number
  text: string
  ok: boolean | null // null = neutral (e.g. a permission change)
}

export interface Current {
  taskId: string
  text: string
}

const MAX_ITEMS = 200 // bounded: a long session must not grow memory without limit

interface AppState {
  prefs: Prefs
  setPref: <K extends keyof Prefs>(key: K, value: Prefs[K]) => void
  view: View
  setView: (view: View) => void
  expanded: boolean
  setExpanded: (expanded: boolean) => void
  conversation: Entry[]
  activity: Activity[]
  current: Current | null
  say: (role: Entry['role'], text: string, failed?: boolean) => void
  log: (text: string, ok: boolean | null) => void
  record: (msg: ServerMessage) => void
  clearHistory: () => void
}

let seq = 0
const nextId = () => `${Date.now()}-${seq++}`
const bounded = <T,>(items: T[], item: T) => [...items, item].slice(-MAX_ITEMS)

export const useApp = create<AppState>()(
  persist(
    (set, get) => ({
      prefs: { speakReplies: true, voiceStartsTasks: true, micDevice: null },
      setPref: (key, value) => set((s) => ({ prefs: { ...s.prefs, [key]: value } })),
      view: 'assistant',
      setView: (view) => set({ view }),
      expanded: true,
      setExpanded: (expanded) => set({ expanded }),
      conversation: [],
      activity: [],
      current: null,
      say: (role, text, failed) =>
        set((s) => ({ conversation: bounded(s.conversation, { id: nextId(), at: Date.now(), role, text, failed }) })),
      log: (text, ok) => set((s) => ({ activity: bounded(s.activity, { id: nextId(), at: Date.now(), text, ok }) })),
      record: (msg) => recordServerMessage(msg, get, set),
      clearHistory: () => set({ conversation: [], activity: [] }),
    }),
    {
      name: 'openskydive-ui',
      // Only preferences are saved. History can contain screen-derived text: memory only.
      partialize: (s) => ({ prefs: s.prefs, expanded: s.expanded }),
    },
  ),
)

type Get = () => AppState
type Set = (partial: Partial<AppState>) => void

/** Turn server events into conversation entries, timeline items and the current task status. */
function recordServerMessage(msg: ServerMessage, get: Get, set: Set) {
  const { say, log } = get()
  switch (msg.type) {
    case 'vision.answer':
      say('assistant', msg.payload.answer)
      break
    case 'task.progress': {
      const { task_id, status, message } = msg.payload
      if (status === 'running') {
        set({ current: { taskId: task_id, text: message } })
      } else {
        set({ current: null })
        say('assistant', message, status !== 'succeeded')
        log(`Task ${status}: ${message}`, status === 'succeeded')
      }
      break
    }
    case 'task.step':
      for (const r of msg.payload.step.actions) {
        log(`Step ${msg.payload.step.index}: ${r.type}${r.error ? ` — ${r.error}` : ''}`, r.status === 'succeeded')
      }
      if (msg.payload.step.previous_step_succeeded === false) {
        log(`Step ${msg.payload.step.index}: previous step did not work`, false)
      }
      break
    case 'task.confirm':
      log(`Asked to confirm: ${msg.payload.actions.map((a) => a.type).join(', ')}`, null)
      break
    case 'action.result': {
      const r = msg.payload.record
      log(`${r.type}${r.error ? ` — ${r.error}` : ''}`, r.status === 'succeeded')
      break
    }
    case 'permission.state':
      log(
        `Screen capture ${msg.payload.screen_capture ? 'allowed' : 'off'} · computer control ${msg.payload.automation ? 'allowed' : 'off'}`,
        null,
      )
      break
    case 'error':
      log(msg.payload.message, false)
      break
  }
}
