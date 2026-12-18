import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { BackendClient, backoffDelay, PROTOCOL_VERSION } from './client'

class FakeWebSocket {
  static readonly OPEN = 1
  static instances: FakeWebSocket[] = []
  readyState = 0
  sent: Record<string, unknown>[] = []
  closedWith: number | undefined
  onopen: (() => void) | null = null
  onmessage: ((ev: { data: string }) => void) | null = null
  onclose: ((ev: { code: number }) => void) | null = null
  onerror: (() => void) | null = null

  constructor(readonly url: string) {
    FakeWebSocket.instances.push(this)
  }
  send(data: string) {
    this.sent.push(JSON.parse(data) as Record<string, unknown>)
  }
  close(code?: number) {
    this.closedWith = code ?? 1000
  }
  // test helpers
  serverOpen() {
    this.readyState = 1
    this.onopen?.()
  }
  serverSend(msg: object) {
    this.onmessage?.({ data: JSON.stringify(msg) })
  }
  serverClose(code: number) {
    this.readyState = 3
    this.onclose?.({ code })
  }
  welcome() {
    this.serverSend({
      type: 'welcome',
      id: 'w',
      ts: 0,
      payload: { server_version: '0.1.0', protocol_version: PROTOCOL_VERSION, session_id: 'abcdef1234' },
    })
  }
}

const latest = () => FakeWebSocket.instances.at(-1)!

function makeClient() {
  const client = new BackendClient({
    url: 'ws://127.0.0.1:1/ws',
    token: 'secret-token',
    WebSocketImpl: FakeWebSocket as unknown as typeof WebSocket,
    random: () => 1, // no jitter: delay = full ceiling
    heartbeatIntervalMs: 5000,
    heartbeatTimeoutMs: 15000,
    backoffBaseMs: 500,
    backoffMaxMs: 10000,
  })
  client.connect()
  return client
}

beforeEach(() => {
  vi.useFakeTimers()
  FakeWebSocket.instances = []
})
afterEach(() => vi.useRealTimers())

describe('backoffDelay', () => {
  it('grows exponentially, caps, and applies 50-100% jitter', () => {
    expect(backoffDelay(0, 500, 10000, () => 1)).toBe(500)
    expect(backoffDelay(3, 500, 10000, () => 1)).toBe(4000)
    expect(backoffDelay(10, 500, 10000, () => 1)).toBe(10000)
    expect(backoffDelay(10, 500, 10000, () => 0)).toBe(5000)
  })
})

describe('BackendClient', () => {
  it('sends hello with the token on open and becomes connected on welcome', () => {
    const client = makeClient()
    expect(client.getState().status).toBe('connecting')
    latest().serverOpen()
    expect(latest().sent[0]).toMatchObject({
      type: 'hello',
      payload: { token: 'secret-token', protocol_version: PROTOCOL_VERSION },
    })
    latest().welcome()
    expect(client.getState()).toMatchObject({ status: 'connected', session: { session_id: 'abcdef1234' } })
  })

  it('pings on an interval and records latency from pong', () => {
    const client = makeClient()
    latest().serverOpen()
    latest().welcome()
    vi.advanceTimersByTime(5000)
    const ping = latest().sent.at(-1)!
    expect(ping.type).toBe('ping')
    vi.advanceTimersByTime(40)
    latest().serverSend({ type: 'pong', id: 'x', ts: 0, payload: { ping_id: ping.id } })
    expect(client.getState().latencyMs).toBe(40)
  })

  it('reconnects with backoff after the connection drops', () => {
    const client = makeClient()
    latest().serverOpen()
    latest().welcome()
    latest().serverClose(1006)
    expect(client.getState().status).toBe('reconnecting')
    expect(FakeWebSocket.instances).toHaveLength(1)
    vi.advanceTimersByTime(499)
    expect(FakeWebSocket.instances).toHaveLength(1)
    vi.advanceTimersByTime(1)
    expect(FakeWebSocket.instances).toHaveLength(2)

    // A second failure before welcome doubles the delay.
    latest().serverClose(1006)
    vi.advanceTimersByTime(999)
    expect(FakeWebSocket.instances).toHaveLength(2)
    vi.advanceTimersByTime(1)
    expect(FakeWebSocket.instances).toHaveLength(3)

    // Welcome resets the attempt counter.
    latest().serverOpen()
    latest().welcome()
    latest().serverClose(1006)
    vi.advanceTimersByTime(500)
    expect(FakeWebSocket.instances).toHaveLength(4)
  })

  it('drops a silent connection after the heartbeat timeout and reconnects', () => {
    const client = makeClient()
    const first = latest()
    first.serverOpen()
    first.welcome()
    vi.advanceTimersByTime(20000) // pings go unanswered
    expect(first.closedWith).toBeDefined()
    expect(client.getState()).toMatchObject({ status: 'reconnecting', lastError: 'Heartbeat timed out' })
    vi.advanceTimersByTime(500)
    expect(FakeWebSocket.instances).toHaveLength(2)
    first.serverClose(1006) // late close event from the abandoned socket must not double-reconnect
    vi.advanceTimersByTime(20000)
    expect(FakeWebSocket.instances).toHaveLength(2)
  })

  it('stops retrying when the token is rejected', () => {
    const client = makeClient()
    latest().serverOpen()
    latest().serverSend({
      type: 'error',
      id: 'e',
      ts: 0,
      payload: { code: 'unauthorized', message: 'Invalid token', reply_to: null },
    })
    latest().serverClose(4401)
    expect(client.getState()).toMatchObject({ status: 'failed', lastError: 'unauthorized: Invalid token' })
    vi.advanceTimersByTime(60000)
    expect(FakeWebSocket.instances).toHaveLength(1)
  })

  it('close() stops everything and does not reconnect', () => {
    const client = makeClient()
    latest().serverOpen()
    latest().welcome()
    client.close()
    expect(client.getState().status).toBe('closed')
    expect(latest().closedWith).toBe(1000)
    vi.advanceTimersByTime(60000)
    expect(FakeWebSocket.instances).toHaveLength(1)
  })

  it('send() refuses while not connected', () => {
    const client = makeClient()
    expect(client.send({ type: 'ping', id: '1', ts: 0, payload: {} })).toBe(false)
  })
})
