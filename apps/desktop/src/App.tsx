import { ConnectionStatus } from './features/connection/ConnectionStatus'
import { useBackendConnection } from './features/connection/useBackendConnection'

export function App() {
  const state = useBackendConnection()
  return (
    <main className="mx-auto flex max-w-md flex-col gap-4 p-6">
      <h1 className="text-xl font-semibold">OpenSkydive</h1>
      <ConnectionStatus state={state} />
    </main>
  )
}
