import type { ConnectionState, ConnectionStatus as Status } from '../../services/ws/client'

const LABELS: Record<Status, string> = {
  connecting: 'Connecting',
  connected: 'Connected',
  reconnecting: 'Reconnecting',
  failed: 'Connection failed',
  closed: 'Disconnected',
}

const DOT: Record<Status, string> = {
  connecting: 'bg-fg-3 animate-pulse',
  connected: 'bg-ok',
  reconnecting: 'bg-fg-3 animate-pulse',
  failed: 'bg-bad',
  closed: 'bg-fg-3',
}

export function ConnectionStatus({ state }: { state: ConnectionState }) {
  const { status, session, lastError, latencyMs } = state
  return (
    <section aria-label="Backend connection" className="panel">
      <div className="flex items-center gap-2">
        <span aria-hidden className={`h-2 w-2 rounded-full ${DOT[status]}`} />
        <span role="status" className="font-medium">
          {LABELS[status]}
        </span>
      </div>
      {session && (
        <dl className="mt-4 grid grid-cols-[auto_1fr] gap-x-6 gap-y-1 text-[13px] text-fg-3 [&_dd]:font-mono [&_dd]:text-fg-2 [&_dd]:tabular-nums">
          <dt>Backend</dt>
          <dd>v{session.server_version}</dd>
          <dt>Session</dt>
          <dd className="font-mono">{session.session_id.slice(0, 8)}</dd>
          {latencyMs !== null && (
            <>
              <dt>Latency</dt>
              <dd>{latencyMs} ms</dd>
            </>
          )}
        </dl>
      )}
      {lastError && status !== 'connected' && (
        <p className="mt-4 text-[13px] text-[#ff8a8d]">{lastError}</p>
      )}
    </section>
  )
}
