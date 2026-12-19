import { ListTree, type LucideIcon, MessageSquare, ShieldOff, SlidersHorizontal, Wrench } from 'lucide-react'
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
    <div className="flex items-center gap-3 rounded-xl border border-fg/8 bg-card px-4 py-3 text-[13px] text-fg-2">
      <ShieldOff aria-hidden size={16} strokeWidth={1.5} className="shrink-0 text-fg-3" />
      {!p?.screen_capture ? 'Screen capture is off, so OpenSkydive cannot see your screen' : 'Computer control is off, so tasks cannot run'}
      <button type="button" onClick={onOpen} className="btn ml-auto">
        Open Settings
      </button>
    </div>
  )
}

const TABS: { id: View; label: string; icon: LucideIcon }[] = [
  { id: 'assistant', label: 'Assistant', icon: MessageSquare },
  { id: 'activity', label: 'Activity', icon: ListTree },
  { id: 'settings', label: 'Settings', icon: SlidersHorizontal },
  { id: 'tools', label: 'Tools', icon: Wrench },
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
  useEffect(() => {
    window.openskydive.setWindowMode(expanded ? 'expanded' : 'compact')
  }, [expanded])

  return (
    <div className="flex h-screen flex-col bg-base">
      <TitleBar status={state.status} />
      {!expanded &&
        (client ? (
          <CompactBar client={client} state={state} />
        ) : (
          <p className="flex-1 px-4 py-3 text-[13px] text-fg-2">{state.lastError ?? 'Starting…'}</p>
        ))}

      {/* Views stay mounted while hidden so running tasks keep their state and listeners. */}
      <div hidden={!expanded} className="min-h-0 flex-1 flex-col [&:not([hidden])]:flex">
        <nav role="tablist" aria-label="Views" className="flex gap-1 border-b border-fg/8 bg-deep px-4 pb-2">
          {TABS.map(({ id, label, icon: Icon }) => (
            <button
              key={id}
              type="button"
              role="tab"
              aria-selected={view === id}
              onClick={() => setView(id)}
              className={`flex h-8 items-center gap-2 rounded-lg px-3 text-[13px] transition-colors duration-150 ${
                view === id ? 'bg-raised text-fg shadow-[inset_0_1px_0_rgba(255,255,255,0.06)]' : 'text-fg-3 hover:text-fg-2'
              }`}
            >
              <Icon aria-hidden size={16} strokeWidth={1.5} />
              {label}
            </button>
          ))}
        </nav>
        <main className="min-h-0 flex-1 overflow-y-auto px-6 py-6">
          {!connected && <ConnectionStatus state={state} />}
          {/* Panels request their data on mount, so they mount only once connected. */}
          {client && connected && (
            <>
              <div role="tabpanel" aria-label="Assistant" hidden={view !== 'assistant'} className="flex-col gap-6 [&:not([hidden])]:flex">
                <PermissionsHint client={client} onOpen={() => setView('settings')} />
                <TaskPanel client={client} />
                <VoiceBar client={client} />
                <ConversationView />
                <VisionPanel client={client} />
              </div>
              <div role="tabpanel" aria-label="Activity" hidden={view !== 'activity'}>
                <ActivityView />
              </div>
              <div role="tabpanel" aria-label="Settings" hidden={view !== 'settings'} className="flex-col gap-6 [&:not([hidden])]:flex">
                <SettingsView client={client} />
                <ConnectionStatus state={state} />
              </div>
              <div role="tabpanel" aria-label="Tools" hidden={view !== 'tools'} className="flex-col gap-6 [&:not([hidden])]:flex">
                <p className="text-[13px] text-fg-3">Developer tools: capture the screen and run allowlisted actions directly</p>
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
