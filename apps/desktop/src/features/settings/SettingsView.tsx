import { type ReactNode, useEffect } from 'react'
import { type BackendClient, envelope } from '../../services/ws/client'
import { useApp } from '../../stores/app'
import { useLatest } from '../connection/useLatest'
import { PhoneSettings } from '../phone/PhoneSettings'
import { ModelPicker } from './ModelPicker'

function Group({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section aria-label={title} className="panel flex flex-col gap-4">
      <h2 className="text-[15px] font-medium">{title}</h2>
      {children}
    </section>
  )
}

function Toggle({ label, hint, checked, onChange }: { label: string; hint: string; checked: boolean; onChange: (v: boolean) => void }) {
  return (
    <label className="flex items-start gap-3">
      <input type="checkbox" className="switch" checked={checked} onChange={(e) => onChange(e.target.checked)} />
      <span>
        {label}
        <span className="mt-1 block max-w-[60ch] text-[13px] text-fg-3">{hint}</span>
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
  const setPermission = (change: { screen_capture?: boolean; automation?: boolean; phone?: boolean; cloud?: boolean }) =>
    client.send({
      ...envelope('permission.set'),
      payload: {
        screen_capture: change.screen_capture ?? null,
        automation: change.automation ?? null,
        phone: change.phone ?? null,
        cloud: change.cloud ?? null,
      },
    })

  return (
    <div className="flex flex-col gap-6">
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
        <p className="text-[12px] text-fg-3">For your safety these reset every time OpenSkydive starts.</p>
      </Group>

      <Group title="Model">
        <ModelPicker client={client} />
        <p className="max-w-[68ch] text-[13px] text-fg-3">
          Local models run in Ollama on this computer (slow without a GPU). Cloud models (Claude from Anthropic, or Groq) are much
          faster, and are used only if you pick one and allow it below.
        </p>
        <Toggle
          label="Allow sending screenshots to the cloud model (Anthropic or Groq)"
          hint="When a cloud model is selected, each question or task step sends a screenshot and the on-screen text to that provider’s API, billed to your account there. Local models never send anything. Resets every launch."
          checked={permissions?.cloud ?? false}
          onChange={(v) => setPermission({ cloud: v })}
        />
        <p className="max-w-[68ch] text-[13px] text-fg-3">
          To use Claude, sign in once with Anthropic’s <code className="kbd">ant</code> CLI (<code className="kbd">ant auth login</code>) or
          set <code className="kbd">ANTHROPIC_API_KEY</code>. To use Groq, set <code className="kbd">GROQ_API_KEY</code>. Then restart
          OpenSkydive.
        </p>
      </Group>

      <Group title="Voice">
        <label className="flex items-center gap-3 text-[14px]">
          Microphone
          <select
            value={prefs.micDevice ?? ''}
            onChange={(e) => setPref('micDevice', e.target.value === '' ? null : Number(e.target.value))}
            className="select max-w-72"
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
        <p className="text-[14px] leading-7 text-fg-2">
          <kbd className="kbd">Ctrl</kbd> <kbd className="kbd">Alt</kbd> <kbd className="kbd">Esc</kbd> — emergency stop, from anywhere. Moving the mouse into the top-left
          screen corner also stops automation.
        </p>
      </Group>
    </div>
  )
}
