import { useCallback, useSyncExternalStore } from 'react'
import type { BackendClient, ServerMessage } from '../../services/ws/client'

/** The most recent server message of one type (e.g. permission.state), kept in sync. */
export function useLatest<T extends ServerMessage['type']>(client: BackendClient, type: T) {
  const subscribe = useCallback(
    (onChange: () => void) => client.onMessage((m) => m.type === type && onChange()),
    [client, type],
  )
  return useSyncExternalStore(subscribe, () => client.last(type))
}
