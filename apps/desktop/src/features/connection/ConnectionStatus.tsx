import type { ConnectionState, ConnectionStatus as Status } from '../../services/ws/client'

const LABELS: Record<Status, string> = {
  connecting: 'Connecting',
  connected: 'Connected',
  reconnecting: 'Reconnecting',
  failed: 'Connection failed',
  closed: 'Disconnected',
}

const DOT: Record<Status, string> = {
  connecting: 'bg-amber-400',
  connected: 'bg-emerald-500',
  reconnecting: 'bg-amber-400',
  failed: 'bg-red-500',
  closed: 'bg-zinc-400',
}

export function ConnectionStatus({ state }: { state: ConnectionState }) {
  const { status, session, lastError, latencyMs } = state
  return (
    <section aria-label="Backend connection" className="rounded-lg border border-zinc-200 p-4 dark:border-zinc-800">
      <div className="flex items-center gap-2">
        <span aria-hidden className={`h-2.5 w-2.5 rounded-full ${DOT[status]}`} />
        <span role="status" className="font-medium">
          {LABELS[status]}
        </span>
      </div>
      {session && (
        <dl className="mt-3 grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 text-sm text-zinc-600 dark:text-zinc-400">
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
        <p className="mt-3 text-sm text-red-600 dark:text-red-400">{lastError}</p>
      )}
    </section>
  )
}
