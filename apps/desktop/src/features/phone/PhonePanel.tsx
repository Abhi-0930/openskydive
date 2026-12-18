import { useEffect, useState } from 'react'
import { type BackendClient, type ClientMessage, envelope } from '../../services/ws/client'
import type { ActionRecord, PhoneFramePayload } from '../../services/ws/messages.gen'
import { useLatest } from '../connection/useLatest'

type PhoneActions = Extract<ClientMessage, { type: 'phone.action.run' }>['payload']['actions']

/** Developer view of a phone: screenshot, element list, and allowlisted actions by hand. */
export function PhonePanel({ client }: { client: BackendClient }) {
  const phones = useLatest(client, 'phone.devices')?.payload.devices.filter((d) => d.state === 'device') ?? []
  const allowed = useLatest(client, 'permission.state')?.payload.phone ?? false
  const [serial, setSerial] = useState<string | null>(null)
  const [frame, setFrame] = useState<PhoneFramePayload | null>(null)
  const [script, setScript] = useState('[{ "type": "press_key", "key": "home" }]')
  const [batch, setBatch] = useState<string | null>(null)
  const [records, setRecords] = useState<ActionRecord[]>([])
  const [error, setError] = useState<string | null>(null)
  const chosen = serial ?? phones[0]?.serial ?? null

  useEffect(
    () =>
      client.onMessage((msg) => {
        if (msg.type === 'phone.frame') {
          setFrame(msg.payload)
          setError(null)
        } else if (msg.type === 'action.result' && msg.payload.batch_id === batch) {
          setRecords((r) => [...r, msg.payload.record])
        } else if (msg.type === 'action.done' && msg.payload.batch_id === batch) {
          setBatch(null)
        } else if (msg.type === 'error' && (msg.payload.code === 'phone_error' || msg.payload.reply_to === batch)) {
          setError(msg.payload.message)
          setBatch(null)
        }
      }),
    [client, batch],
  )

  const capture = () => chosen && client.send({ ...envelope('phone.capture'), payload: { serial: chosen } })
  const run = () => {
    if (!chosen) return
    let actions: PhoneActions
    try {
      const parsed: unknown = JSON.parse(script)
      if (!Array.isArray(parsed)) throw new Error('Expected a JSON array of phone actions')
      actions = parsed as PhoneActions // the backend validates every field
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e))
      return
    }
    const msg = { ...envelope('phone.action.run'), payload: { serial: chosen, actions } }
    if (!client.send(msg)) return
    setBatch(msg.id)
    setRecords([])
    setError(null)
  }

  return (
    <section aria-label="Phone tools" className="flex flex-col gap-3 rounded-lg border border-zinc-200 p-4 dark:border-zinc-800">
      <div className="flex flex-wrap items-center gap-2 text-sm">
        <span className="font-medium">Phone</span>
        <select
          aria-label="Phone"
          value={chosen ?? ''}
          onChange={(e) => setSerial(e.target.value)}
          className="rounded border border-zinc-300 bg-transparent px-1 dark:border-zinc-700"
        >
          {phones.length === 0 && <option value="">No phone connected</option>}
          {phones.map((p) => (
            <option key={p.serial} value={p.serial}>
              {p.model || p.serial}
            </option>
          ))}
        </select>
        <button type="button" className="btn" disabled={!allowed || !chosen} onClick={capture}>
          Capture phone screen
        </button>
        {!allowed && <span className="text-xs text-zinc-500">Allow phone control in Settings first.</span>}
      </div>

      {error && <p className="text-sm text-red-600 dark:text-red-400">{error}</p>}
      {frame && (
        <div className="flex gap-3">
          <img
            src={`data:image/jpeg;base64,${frame.data}`}
            alt="Phone screen"
            className="max-h-96 rounded border border-zinc-200 dark:border-zinc-800"
          />
          <div className="flex min-w-0 flex-col gap-1 text-xs">
            <p className="text-zinc-500">In front: {frame.front_app ?? 'unknown'}</p>
            <ol aria-label="Phone elements" className="max-h-80 overflow-y-auto">
              {frame.elements.map((e) => (
                <li key={e.element_id}>
                  {e.element_id}: {e.control_type} “{e.name}”{e.password && ' 🔒'}
                </li>
              ))}
            </ol>
          </div>
        </div>
      )}

      <textarea
        aria-label="Phone actions (JSON)"
        value={script}
        onChange={(e) => setScript(e.target.value)}
        rows={3}
        spellCheck={false}
        className="rounded border border-zinc-300 bg-transparent p-2 font-mono text-xs dark:border-zinc-700"
      />
      <div>
        <button type="button" className="btn" disabled={!allowed || !chosen || !!batch} onClick={run}>
          {batch ? 'Running…' : 'Run on phone'}
        </button>
      </div>
      {records.length > 0 && (
        <ol aria-label="Phone action results" className="text-sm">
          {records.map((r) => (
            <li key={r.id}>
              {r.status === 'succeeded' ? '✓' : '✗'} {r.type} · {r.duration_ms} ms{r.error && ` · ${r.error}`}
            </li>
          ))}
        </ol>
      )}
    </section>
  )
}
