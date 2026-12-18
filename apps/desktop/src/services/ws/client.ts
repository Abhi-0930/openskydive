import type { Protocol, WelcomePayload } from './messages.gen'

export type ClientMessage = Protocol['client']
export type ServerMessage = Protocol['server']

export const PROTOCOL_VERSION = 1
const CLOSE_UNAUTHORIZED = 4401

export type ConnectionStatus = 'connecting' | 'connected' | 'reconnecting' | 'failed' | 'closed'

export interface ConnectionState {
  status: ConnectionStatus
  session: WelcomePayload | null
  lastError: string | null
  /** Round-trip time of the last heartbeat, in ms. */
  latencyMs: number | null
}

export interface ClientOptions {
  url: string
  token: string
  heartbeatIntervalMs?: number
  heartbeatTimeoutMs?: number
  backoffBaseMs?: number
  backoffMaxMs?: number
  /** Injected for tests. */
  WebSocketImpl?: typeof WebSocket
  random?: () => number
}

/** Exponential backoff with jitter: 50-100% of min(max, base * 2^attempt). */
export function backoffDelay(attempt: number, baseMs: number, maxMs: number, random: () => number): number {
  const ceiling = Math.min(maxMs, baseMs * 2 ** attempt)
  return Math.round(ceiling * (0.5 + random() * 0.5))
}

export function envelope<T extends ClientMessage['type']>(type: T) {
  return { type, id: crypto.randomUUID().replaceAll('-', ''), ts: Date.now() }
}

/**
 * Authenticated WebSocket connection to the backend: sends hello, keeps a heartbeat, and
 * reconnects with backoff until close() is called or the token is rejected.
 */
export class BackendClient {
  private ws: WebSocket | null = null
  private attempt = 0
  private heartbeat: ReturnType<typeof setInterval> | null = null
  private reconnectTimer: ReturnType<typeof setTimeout> | null = null
  private lastSeen = 0
  private pendingPings = new Map<string, number>()
  private closedByUser = false
  private state: ConnectionState = { status: 'connecting', session: null, lastError: null, latencyMs: null }
  private readonly listeners = new Set<() => void>()
  private readonly messageListeners = new Set<(msg: ServerMessage) => void>()
  private readonly latest = new Map<ServerMessage['type'], ServerMessage>()
  private readonly opts: Required<Omit<ClientOptions, 'WebSocketImpl'>> & { WebSocketImpl: typeof WebSocket }

  constructor(options: ClientOptions) {
    this.opts = {
      heartbeatIntervalMs: 5000,
      heartbeatTimeoutMs: 15000,
      backoffBaseMs: 500,
      backoffMaxMs: 10000,
      WebSocketImpl: WebSocket,
      random: Math.random,
      ...options,
    }
  }

  getState = (): ConnectionState => this.state

  subscribe = (listener: () => void): (() => void) => {
    this.listeners.add(listener)
    return () => this.listeners.delete(listener)
  }

  /** Last message of a type, for state sent before a component subscribed (e.g. permission.state). */
  last<T extends ServerMessage['type']>(type: T): Extract<ServerMessage, { type: T }> | undefined {
    return this.latest.get(type) as Extract<ServerMessage, { type: T }> | undefined
  }

  onMessage(listener: (msg: ServerMessage) => void): () => void {
    this.messageListeners.add(listener)
    return () => this.messageListeners.delete(listener)
  }

  connect(): void {
    this.closedByUser = false
    this.open()
  }

  close(): void {
    this.closedByUser = true
    this.clearTimers()
    this.detach()?.close(1000)
    this.setState({ status: 'closed' })
  }

  /** Send a message; returns false if not connected. */
  send(msg: ClientMessage): boolean {
    if (this.state.status !== 'connected' || this.ws?.readyState !== this.opts.WebSocketImpl.OPEN) return false
    this.ws.send(JSON.stringify(msg))
    return true
  }

  private setState(patch: Partial<ConnectionState>): void {
    this.state = { ...this.state, ...patch }
    this.listeners.forEach((l) => l())
  }

  private open(): void {
    this.setState({ status: this.attempt === 0 ? 'connecting' : 'reconnecting' })
    const ws = new this.opts.WebSocketImpl(this.opts.url)
    this.ws = ws
    ws.onopen = () => {
      ws.send(
        JSON.stringify({
          ...envelope('hello'),
          payload: { token: this.opts.token, protocol_version: PROTOCOL_VERSION, client: 'openskydive-desktop' },
        } satisfies ClientMessage),
      )
    }
    ws.onmessage = (ev: MessageEvent) => this.handleMessage(ev.data)
    ws.onclose = (ev: CloseEvent) => this.handleClose(ev.code)
    ws.onerror = () => {
      // A close event always follows; reconnect logic lives there.
    }
  }

  private handleMessage(data: unknown): void {
    this.lastSeen = Date.now()
    let msg: ServerMessage
    try {
      msg = JSON.parse(String(data)) as ServerMessage
    } catch {
      this.setState({ lastError: 'Received malformed message from backend' })
      return
    }
    switch (msg.type) {
      case 'welcome':
        this.attempt = 0
        this.setState({ status: 'connected', session: msg.payload, lastError: null })
        this.startHeartbeat()
        break
      case 'pong': {
        const sentAt = this.pendingPings.get(msg.payload.ping_id)
        this.pendingPings.delete(msg.payload.ping_id)
        if (sentAt !== undefined) this.setState({ latencyMs: Date.now() - sentAt })
        break
      }
      case 'error':
        this.setState({ lastError: `${msg.payload.code}: ${msg.payload.message}` })
        break
    }
    this.latest.set(msg.type, msg)
    this.messageListeners.forEach((l) => l(msg))
  }

  private handleClose(code: number): void {
    this.clearTimers()
    this.ws = null
    if (this.closedByUser) return
    if (code === CLOSE_UNAUTHORIZED) {
      // Retrying with the same token cannot succeed.
      this.setState({ status: 'failed', session: null })
      return
    }
    this.scheduleReconnect()
  }

  private scheduleReconnect(): void {
    const delay = backoffDelay(this.attempt, this.opts.backoffBaseMs, this.opts.backoffMaxMs, this.opts.random)
    this.attempt += 1
    this.setState({ status: 'reconnecting', session: null, latencyMs: null })
    this.reconnectTimer = setTimeout(() => this.open(), delay)
  }

  private startHeartbeat(): void {
    this.stopHeartbeat()
    this.heartbeat = setInterval(() => {
      if (Date.now() - this.lastSeen > this.opts.heartbeatTimeoutMs) {
        // Dead connection: a close event may take minutes, so drop it and reconnect now.
        this.setState({ lastError: 'Heartbeat timed out' })
        this.detach()?.close()
        this.clearTimers()
        this.scheduleReconnect()
        return
      }
      const ping = { ...envelope('ping'), payload: {} } satisfies ClientMessage
      this.pendingPings.set(ping.id, Date.now())
      this.send(ping)
    }, this.opts.heartbeatIntervalMs)
  }

  private stopHeartbeat(): void {
    if (this.heartbeat) clearInterval(this.heartbeat)
    this.heartbeat = null
    this.pendingPings.clear()
  }

  private clearTimers(): void {
    this.stopHeartbeat()
    if (this.reconnectTimer) clearTimeout(this.reconnectTimer)
    this.reconnectTimer = null
  }

  /** Remove handlers so a socket we abandon cannot trigger reconnects; returns it for closing. */
  private detach(): WebSocket | null {
    const ws = this.ws
    if (ws) ws.onopen = ws.onmessage = ws.onclose = ws.onerror = null
    this.ws = null
    return ws
  }
}
