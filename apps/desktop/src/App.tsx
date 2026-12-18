import { AutomationPanel } from './features/automation/AutomationPanel'
import { ConnectionStatus } from './features/connection/ConnectionStatus'
import { useBackendConnection } from './features/connection/useBackendConnection'
import { ScreenPanel } from './features/screen/ScreenPanel'
import { TaskPanel } from './features/tasks/TaskPanel'
import { VoiceBar } from './features/voice/VoiceBar'
import { VisionPanel } from './features/vision/VisionPanel'

export function App() {
  const { state, client } = useBackendConnection()
  return (
    <main className="mx-auto flex max-w-2xl flex-col gap-4 p-6">
      <h1 className="text-xl font-semibold">OpenSkydive</h1>
      <ConnectionStatus state={state} />
      {client && state.status === 'connected' && (
        <>
          <VoiceBar client={client} />
          <TaskPanel client={client} />
          <ScreenPanel client={client} />
          <VisionPanel client={client} />
          <AutomationPanel client={client} />
        </>
      )}
    </main>
  )
}
