import { act } from '@testing-library/react'
import type { BackendClient, ServerMessage } from '../services/ws/client'

type Sent = { type: string; id: string; payload: Record<string, unknown> }

/** A BackendClient stand-in: records what components send and lets tests push server messages. */
export function fakeClient() {
  const sent: Sent[] = []
  const listeners = new Set<(m: ServerMessage) => void>()
  const latest = new Map<string, ServerMessage>()
  const client = {
    send: (m: Sent) => (sent.push(m), true),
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
