import { type ReactNode, useEffect } from 'react'
import { type BackendClient, envelope } from '../../services/ws/client'
import { useApp } from '../../stores/app'
import { useLatest } from '../connection/useLatest'
import { PhoneSettings } from '../phone/PhoneSettings'
import { ModelPicker } from './ModelPicker'

function Group({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section aria-label={title} className="flex flex-col gap-3 rounded-lg border border-zinc-200 p-4 dark:border-zinc-800">
      <h2 className="font-medium">{title}</h2>
      {children}
    </section>
  )
}

function Toggle({ label, hint, checked, onChange }: { label: string; hint: string; checked: boolean; onChange: (v: boolean) => void }) {
  return (
    <label className="flex items-start gap-2">
      <input type="checkbox" className="mt-1" checked={checked} onChange={(e) => onChange(e.target.checked)} />
      <span>
        {label}
        <span className="block text-xs text-zinc-500">{hint}</span>
      </span>
    </label>
  )
}

/** Permissions, model and voice settings. Permissions are never saved: they reset each launch. */
export function SettingsView({ client }: { client: BackendClient }) {
  const permissions = useLatest(client, 'permission.state')?.payload
  const devices = useLatest(client, 'voice.devices')?.payload
  const prefs = useApp((s) => s.prefs)
  const setPref = useApp((s) => s.setPref)
  useEffect(() => {
    client.send({ ...envelope('voice.devices.list'), payload: {} })
  }, [client])
  const setPermission = (change: { screen_capture?: boolean; automation?: boolean; phone?: boolean }) =>
    client.send({
      ...envelope('permission.set'),
      payload: {
        screen_capture: change.screen_capture ?? null,
        automation: change.automation ?? null,
        phone: change.phone ?? null,
      },
    })

  return (
    <div className="flex flex-col gap-4">
      <Group title="Permissions">
        <Toggle
          label="Allow screen capture"
          hint="OpenSkydive may take screenshots to answer questions and run tasks. They stay on this computer and are not saved."
          checked={permissions?.screen_capture ?? false}
          onChange={(v) => setPermission({ screen_capture: v })}
        />
        <Toggle
          label="Allow computer control"
          hint="The agent may use the mouse and keyboard through allowlisted actions. Risky actions still ask you first. Ctrl+Alt+Esc stops everything."
          checked={permissions?.automation ?? false}
          onChange={(v) => setPermission({ automation: v })}
        />
        <p className="text-xs text-zinc-500">For your safety these reset every time OpenSkydive starts.</p>
      </Group>

      <Group title="Model">
        <ModelPicker client={client} />
        <p className="text-xs text-zinc-500">Runs locally in Ollama. Larger models are smarter but slower without a GPU.</p>
      </Group>

      <Group title="Voice">
        <label className="flex items-center gap-2 text-sm">
          Microphone
          <select
            value={prefs.micDevice ?? ''}
            onChange={(e) => setPref('micDevice', e.target.value === '' ? null : Number(e.target.value))}
            className="max-w-72 rounded border border-zinc-300 bg-transparent px-1 dark:border-zinc-700"
          >
            <option value="">Default</option>
            {devices?.inputs.map((d) => (
              <option key={d.index} value={d.index}>
                {d.name}
              </option>
            ))}
          </select>
        </label>
        <Toggle
          label="Speak replies"
          hint="Read answers and task results aloud. Talking cuts it off."
          checked={prefs.speakReplies}
          onChange={(v) => setPref('speakReplies', v)}
        />
        <Toggle
          label="Start tasks from voice"
          hint="Say a task and it starts right away. Off: what you say only fills the task box. Saying “stop” cancels a running task."
          checked={prefs.voiceStartsTasks}
          onChange={(v) => setPref('voiceStartsTasks', v)}
        />
      </Group>

      <PhoneSettings client={client} />

      <Group title="Shortcuts">
        <p className="text-sm">
          <kbd className="rounded border px-1">Ctrl</kbd>+<kbd className="rounded border px-1">Alt</kbd>+
          <kbd className="rounded border px-1">Esc</kbd> — emergency stop, from anywhere. Moving the mouse into the top-left
          screen corner also stops automation.
        </p>
      </Group>
    </div>
  )
}
