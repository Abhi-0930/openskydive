import { type FormEvent, useEffect, useState } from 'react'
import { type BackendClient, envelope } from '../../services/ws/client'
import type { AgentStep, TaskConfirmPayload } from '../../services/ws/messages.gen'
import { useApp } from '../../stores/app'
import { useLatest } from '../connection/useLatest'

type Outcome = { status: string; message: string }

// Said while a task runs, these interrupt it (the rest of the transcript is ignored).
const STOP_WORDS = /^\s*(stop|cancel|abort)\b/i
// "On my phone, open WhatsApp…" picks the phone (a fixed rule, not a model guess).
const PHONE_PHRASE = /^\s*on (my )?(phone|mobile)\b/i

/** Give the agent a task, watch each step, and approve or decline risky actions. */
export function TaskPanel({ client }: { client: BackendClient }) {
  const permissions = useLatest(client, 'permission.state')?.payload
  const modelsPayload = useLatest(client, 'models')?.payload
  const model = modelsPayload?.selected
  const isCloud = !!modelsPayload?.models.find((m) => m.name === model)?.cloud
  const [instruction, setInstruction] = useState('')
  const [taskId, setTaskId] = useState<string | null>(null)
  const [progress, setProgress] = useState('')
  const [steps, setSteps] = useState<AgentStep[]>([])
  const [confirm, setConfirm] = useState<TaskConfirmPayload | null>(null)
  const [outcome, setOutcome] = useState<Outcome | null>(null)
  const voiceStarts = useApp((s) => s.prefs.voiceStartsTasks)
  const setPref = useApp((s) => s.setPref)
  const [thinkingChars, setThinkingChars] = useState(0)
  const [device, setDevice] = useState('desktop')
  const phones = useLatest(client, 'phone.devices')?.payload.devices.filter((d) => d.state === 'device') ?? []

  useEffect(() => {
    if (!client.last('phone.devices')) client.send({ ...envelope('phone.devices.list'), payload: {} })
  }, [client])

  const missingFor = (dev: string) => {
    if (dev !== 'desktop' && !permissions?.phone) return 'Allow phone control first'
    if (dev === 'desktop' && !permissions?.screen_capture) return 'Allow screen capture first'
    if (dev === 'desktop' && !permissions?.automation) return 'Allow computer control first'
    if (!model) return 'Choose a vision model first'
    return isCloud && !permissions?.cloud ? 'Allow sending screenshots to the cloud model in Settings first' : null
  }
  const missing = missingFor(device)

  useEffect(
    () =>
      client.onMessage((msg) => {
        if (msg.type === 'task.step' && msg.payload.task_id === taskId) {
          setSteps((s) => [...s, msg.payload.step])
          setConfirm(null)
        } else if (msg.type === 'task.confirm' && msg.payload.task_id === taskId) {
          setConfirm(msg.payload)
          window.openskydive.requestAttention()
        } else if (msg.type === 'task.progress' && msg.payload.task_id === taskId) {
          if (msg.payload.status === 'running') {
            setProgress(msg.payload.message)
            setThinkingChars(0)
          }
          else {
            setOutcome({ status: msg.payload.status, message: msg.payload.message })
            setTaskId(null)
            setConfirm(null)
          }
        } else if (msg.type === 'task.thinking' && msg.payload.task_id === taskId) {
          setThinkingChars(msg.payload.chars)
        } else if (msg.type === 'voice.transcript' && taskId) {
          if (STOP_WORDS.test(msg.payload.text)) client.send({ ...envelope('task.cancel'), payload: { task_id: taskId } })
          else setProgress('A task is running — say “stop” to cancel it.')
        } else if (msg.type === 'voice.transcript' && msg.payload.text && !taskId) {
          onInstruction(msg.payload.text)
          if (voiceStarts && !missingFor(deviceFor(msg.payload.text))) start(undefined, msg.payload.text)
        } else if (msg.type === 'error' && msg.payload.reply_to === taskId) {
          setOutcome({ status: 'failed', message: msg.payload.message })
          setTaskId(null)
        }
      }),
    // start and missing are recomputed each render from these values
    [client, taskId, voiceStarts, permissions, model, device, phones.length],
  )

  /** The device a task text implies: the first ready phone for "on my phone…", else the picker. */
  const deviceFor = (text: string) => (PHONE_PHRASE.test(text) && phones[0] ? phones[0].serial : device)
  const onInstruction = (text: string) => {
    setInstruction(text)
    if (PHONE_PHRASE.test(text) && phones[0]) setDevice(phones[0].serial) // shown before it runs
  }
  const start = (e?: FormEvent, text = instruction) => {
    e?.preventDefault()
    const target = deviceFor(text)
    setDevice(target)
    const msg = { ...envelope('task.start'), payload: { instruction: text.trim(), max_steps: 12, device: target } }
    if (!client.send(msg)) return
    useApp.getState().say('user', msg.payload.instruction)
    setTaskId(msg.id)
    setSteps([])
    setOutcome(null)
    setProgress('Starting…')
  }
  const cancel = () => taskId && client.send({ ...envelope('task.cancel'), payload: { task_id: taskId } })
  const answer = (approved: boolean) => {
    if (!confirm) return
    client.send({ ...envelope('task.confirm.reply'), payload: { request_id: confirm.request_id, approved } })
    setConfirm(null)
  }


  return (
    <section aria-label="Agent task" className="flex flex-col gap-3 rounded-lg border border-zinc-200 p-4 dark:border-zinc-800">
      <div className="flex items-center gap-2">
        <h2 className="text-sm font-medium">Do a task on</h2>
        <select
          aria-label="Device"
          value={device}
          disabled={!!taskId}
          onChange={(e) => setDevice(e.target.value)}
          className="rounded border border-zinc-300 bg-transparent px-1 text-sm dark:border-zinc-700"
        >
          <option value="desktop">this computer</option>
          {phones.map((p) => (
            <option key={p.serial} value={p.serial}>
              phone: {p.model || p.serial}
            </option>
          ))}
        </select>
      </div>
      <form onSubmit={start} className="flex gap-2">
        <input
          aria-label="Task"
          value={instruction}
          onChange={(e) => onInstruction(e.target.value)}
          maxLength={2000}
          placeholder={missing ?? 'e.g. Open Calculator and work out 12 + 30'}
          className="flex-1 rounded border border-zinc-300 bg-transparent px-2 py-1 dark:border-zinc-700"
        />
        {taskId ? (
          <button type="button" onClick={cancel} className="btn">
            Cancel task
          </button>
        ) : (
          <button type="submit" disabled={!!missing || !instruction.trim()} className="btn">
            Start task
          </button>
        )}
      </form>

      <label className="flex items-center gap-1 text-xs text-zinc-500">
        <input type="checkbox" checked={voiceStarts} onChange={(e) => setPref('voiceStartsTasks', e.target.checked)} />
        Start tasks from voice (risky actions still ask first)
      </label>

      {confirm && (
        <div role="alertdialog" aria-label="Confirm action" className="rounded border-2 border-amber-500 p-3">
          <p className="font-medium">
            The agent wants to{confirm.window ? <> act in <q>{confirm.window}</q></> : null}:
          </p>
          <ul className="list-disc pl-5 text-sm">
            {confirm.actions.map((a, i) => (
              <li key={i}>
                <code>{describe(a)}</code>
              </li>
            ))}
          </ul>
          {confirm.reason && <p className="mt-1 text-sm text-zinc-600 dark:text-zinc-400">Expected: {confirm.reason}</p>}
          <div className="mt-2 flex gap-2">
            <button type="button" onClick={() => answer(true)} className="btn">
              Approve
            </button>
            <button type="button" onClick={() => answer(false)} className="btn">
              Decline
            </button>
          </div>
        </div>
      )}

      {taskId && !confirm && (
        <p className="text-sm text-zinc-500">
          {progress}
          {thinkingChars > 0 && ` (${thinkingChars} characters so far)`}
        </p>
      )}
      {steps.length > 0 && (
        <ol aria-label="Task steps" className="flex flex-col gap-1 text-sm">
          {steps.map((s) => (
            <li key={s.index} className="rounded border border-zinc-200 p-2 dark:border-zinc-800">
              <span className="font-medium">Step {s.index}</span>
              {s.previous_step_succeeded !== null && (
                <span className={s.previous_step_succeeded ? 'text-emerald-600' : 'text-red-600'}>
                  {' '}
                  · previous step {s.previous_step_succeeded ? 'verified' : 'did not work'}
                </span>
              )}
              {s.text_verified !== null && (
                <span className={s.text_verified ? 'text-emerald-600' : 'text-red-600'}>
                  {' '}
                  · result {s.text_verified ? 'seen on screen' : 'not on screen'}
                </span>
              )}{' '}
              · {(s.model_ms / 1000).toFixed(0)} s
              {s.actions.map((r) => (
                <div key={r.id} className="text-xs">
                  {r.status === 'succeeded' ? '✓' : '✗'} {r.type}
                  {r.error && ` · ${r.error}`}
                </div>
              ))}
              {s.expectation && <div className="text-xs text-zinc-500">Expecting: {s.expectation}</div>}
            </li>
          ))}
        </ol>
      )}
      {outcome && (
        <p aria-live="polite" className={outcome.status === 'succeeded' ? 'text-emerald-700' : 'text-red-600'}>
          Task {outcome.status}: {outcome.message}
        </p>
      )}
    </section>
  )
}

function describe(a: TaskConfirmPayload['actions'][number]): string {
  const { type, ...args } = a
  return `${type} ${JSON.stringify(args)}`
}
