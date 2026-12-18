import { useEffect, useState, useSyncExternalStore } from 'react'
import { BackendClient, type ConnectionState } from '../../services/ws/client'

const STARTING: ConnectionState = { status: 'connecting', session: null, lastError: null, latencyMs: null }
const noopSubscribe = () => () => {}

/** Starts the backend connection for the lifetime of the component and exposes its state. */
export function useBackendConnection(): { state: ConnectionState; client: BackendClient | null } {
  const [client, setClient] = useState<BackendClient | null>(null)
  const [startError, setStartError] = useState<string | null>(null)

  useEffect(() => {
    let c: BackendClient | null = null
    let cancelled = false
    window.openskydive
      .getConnectionInfo()
      .then((info) => {
        if (cancelled) return
        c = new BackendClient(info)
        c.connect()
        setClient(c)
      })
      .catch((err: unknown) => setStartError(err instanceof Error ? err.message : String(err)))
    return () => {
      cancelled = true
      c?.close()
    }
  }, [])

  const state = useSyncExternalStore(client?.subscribe ?? noopSubscribe, client?.getState ?? (() => STARTING))
  return { state: startError ? { ...STARTING, status: 'failed', lastError: startError } : state, client }
}
