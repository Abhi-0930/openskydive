import { useEffect } from 'react'
import { AutomationPanel } from './features/automation/AutomationPanel'
import { ConnectionStatus } from './features/connection/ConnectionStatus'
import { useBackendConnection } from './features/connection/useBackendConnection'
import { ActivityView } from './features/history/ActivityView'
import { ConversationView } from './features/history/ConversationView'
import { PhonePanel } from './features/phone/PhonePanel'
import { ScreenPanel } from './features/screen/ScreenPanel'
import { SettingsView } from './features/settings/SettingsView'
import { CompactBar } from './features/shell/CompactBar'
import { TitleBar } from './features/shell/TitleBar'
import { TaskPanel } from './features/tasks/TaskPanel'
import { VisionPanel } from './features/vision/VisionPanel'
import { useSpokenReplies } from './features/voice/useSpokenReplies'
import { VoiceBar } from './features/voice/VoiceBar'
import { useLatest } from './features/connection/useLatest'
import type { BackendClient } from './services/ws/client'
import { type View, useApp } from './stores/app'

/** Points to Settings while a permission the assistant needs is off. */
function PermissionsHint({ client, onOpen }: { client: BackendClient; onOpen: () => void }) {
  const p = useLatest(client, 'permission.state')?.payload
  if (p?.screen_capture && p.automation) return null
  return (
    <p className="flex items-center gap-2 rounded bg-amber-50 px-3 py-2 text-sm text-amber-900 dark:bg-amber-950 dark:text-amber-200">
      {!p?.screen_capture ? 'Screen capture is off, so OpenSkydive cannot see your screen.' : 'Computer control is off, so tasks cannot run.'}
      <button type="button" onClick={onOpen} className="ml-auto underline">
        Open Settings
      </button>
    </p>
  )
}

const TABS: { id: View; label: string }[] = [
  { id: 'assistant', label: 'Assistant' },
  { id: 'activity', label: 'Activity' },
  { id: 'settings', label: 'Settings' },
  { id: 'tools', label: 'Tools' },
]

export function App() {
  const { state, client } = useBackendConnection()
  const expanded = useApp((s) => s.expanded)
  const setExpanded = useApp((s) => s.setExpanded)
  const view = useApp((s) => s.view)
  const setView = useApp((s) => s.setView)
  const connected = !!client && state.status === 'connected'

  useSpokenReplies(client)
  // Every server event feeds the conversation, the timeline and the current task status.
  useEffect(() => client?.onMessage((msg) => useApp.getState().record(msg)), [client])
  // A confirmation must never wait unseen inside the compact bar.
  useEffect(
    () =>
      client?.onMessage((msg) => {
        if (msg.type === 'task.confirm') {
          setExpanded(true)
          setView('assistant')
        }
      }),
    [client, setExpanded, setView],
  )
  useEffect(() => window.openskydive.setWindowMode(expanded ? 'expanded' : 'compact'), [expanded])

  return (
    <div className="flex h-screen flex-col">
      <TitleBar status={state.status} />
      {!expanded &&
        (client ? (
          <CompactBar client={client} state={state} />
        ) : (
          <p className="flex-1 px-3 py-2 text-sm">{state.lastError ?? 'Starting…'}</p>
        ))}

      {/* Views stay mounted while hidden so running tasks keep their state and listeners. */}
      <div hidden={!expanded} className="min-h-0 flex-1 flex-col [&:not([hidden])]:flex">
        <nav role="tablist" aria-label="Views" className="flex gap-1 border-b border-zinc-200 px-3 dark:border-zinc-800">
          {TABS.map((t) => (
            <button
              key={t.id}
              type="button"
              role="tab"
              aria-selected={view === t.id}
              onClick={() => setView(t.id)}
              className={`px-3 py-2 text-sm ${view === t.id ? 'border-b-2 border-cyan-700 font-medium' : 'text-zinc-500'}`}
            >
              {t.label}
            </button>
          ))}
        </nav>
        <main className="min-h-0 flex-1 overflow-y-auto p-4">
          {!connected && <ConnectionStatus state={state} />}
          {/* Panels request their data on mount, so they mount only once connected. */}
          {client && connected && (
            <>
              <div role="tabpanel" aria-label="Assistant" hidden={view !== 'assistant'} className="flex-col gap-4 [&:not([hidden])]:flex">
                <PermissionsHint client={client} onOpen={() => setView('settings')} />
                <ConversationView />
                <VoiceBar client={client} />
                <TaskPanel client={client} />
                <VisionPanel client={client} />
              </div>
              <div role="tabpanel" aria-label="Activity" hidden={view !== 'activity'}>
                <ActivityView />
              </div>
              <div role="tabpanel" aria-label="Settings" hidden={view !== 'settings'} className="flex-col gap-4 [&:not([hidden])]:flex">
                <SettingsView client={client} />
                <ConnectionStatus state={state} />
              </div>
              <div role="tabpanel" aria-label="Tools" hidden={view !== 'tools'} className="flex-col gap-4 [&:not([hidden])]:flex">
                <p className="text-xs text-zinc-500">Developer tools: capture the screen and run allowlisted actions directly.</p>
                <ScreenPanel client={client} />
                <AutomationPanel client={client} />
                <PhonePanel client={client} />
              </div>
            </>
          )}
        </main>
      </div>
    </div>
  )
}
