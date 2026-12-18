import { useEffect, useState } from 'react'
import { type BackendClient, type ClientMessage, envelope } from '../../services/ws/client'
import type { ActionRecord } from '../../services/ws/messages.gen'
import { useLatest } from '../connection/useLatest'

type Actions = Extract<ClientMessage, { type: 'action.run' }>['payload']['actions']

export const STOP_SHORTCUT = 'Ctrl+Alt+Esc'

const PRESETS: Record<string, unknown[]> = {
  // Calculator holds no user data, so a mistyped target cannot damage documents.
  'Open Calculator and add': [
    { type: 'open_application', name: 'calculator' },
    { type: 'wait', seconds: 2 },
    { type: 'focus_window', title_contains: 'Calculator' },
    { type: 'type_text', text: '12+30=' },
  ],
  'List windows': [{ type: 'list_windows' }],
  'Inspect the window in front': [{ type: 'wait', seconds: 3 }, { type: 'inspect_ui_elements', max_elements: 50 }],
  'Open example.com in the automation browser': [{ type: 'browser_navigate', url: 'https://example.com' }],
}
const FIRST_PRESET = Object.keys(PRESETS)[0]!

// Keeps e.g. capture_screen's base64 image from flooding the result view.
const shorten = (_key: string, v: unknown) =>
  typeof v === 'string' && v.length > 200 ? `${v.slice(0, 60)}… (${v.length} chars)` : v

/** Developer console for the allowlisted actions (the agent drives the same API in Phase 5). */
export function AutomationPanel({ client }: { client: BackendClient }) {
  const allowed = useLatest(client, 'permission.state')?.payload.automation ?? false
  const [script, setScript] = useState(() => JSON.stringify(PRESETS[FIRST_PRESET], null, 2))
  const [batch, setBatch] = useState<string | null>(null)
  const [records, setRecords] = useState<ActionRecord[]>([])
  const [outcome, setOutcome] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(
    () =>
      client.onMessage((msg) => {
        if (msg.type === 'action.result' && msg.payload.batch_id === batch) {
          setRecords((r) => [...r, msg.payload.record])
        } else if (msg.type === 'action.done' && msg.payload.batch_id === batch) {
          setOutcome(msg.payload.status)
          setBatch(null)
        } else if (msg.type === 'error' && msg.payload.reply_to === batch) {
          setError(msg.payload.message)
          setBatch(null)
        }
      }),
    [client, batch],
  )

  const setPermission = (automation: boolean) =>
    client.send({ ...envelope('permission.set'), payload: { screen_capture: null, automation, phone: null, cloud: null } })
  const stop = () => client.send({ ...envelope('automation.stop'), payload: {} })
  const run = () => {
    let actions: Actions
    try {
      const parsed: unknown = JSON.parse(script)
      if (!Array.isArray(parsed)) throw new Error('Expected a JSON array of actions')
      actions = parsed as Actions // the backend validates every field
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e))
      return
    }
    const msg = { ...envelope('action.run'), payload: { actions } }
    if (!client.send(msg)) return
    setBatch(msg.id)
    setRecords([])
    setOutcome(null)
    setError(null)
  }

  return (
    <section aria-label="Computer control" className="flex flex-col gap-3 rounded-lg border border-zinc-200 p-4 dark:border-zinc-800">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <label className="flex items-center gap-2">
          <input type="checkbox" checked={allowed} onChange={(e) => setPermission(e.target.checked)} />
          Allow computer control
        </label>
        <button
          type="button"
          onClick={stop}
          className="rounded bg-red-600 px-3 py-1 font-medium text-white hover:bg-red-700"
          title={`Also: ${STOP_SHORTCUT} anywhere, or push the mouse into the top-left screen corner`}
        >
          Stop ({STOP_SHORTCUT})
        </button>
      </div>
      <p className="text-xs text-zinc-500">
        Actions really move the mouse and type. Only allowlisted actions run; there is no shell access.
      </p>

      <label className="flex items-center gap-2 text-sm">
        Preset
        <select
          defaultValue={FIRST_PRESET}
          onChange={(e) => setScript(JSON.stringify(PRESETS[e.target.value], null, 2))}
          className="rounded border border-zinc-300 bg-transparent px-1 dark:border-zinc-700"
        >
          {Object.keys(PRESETS).map((name) => (
            <option key={name}>{name}</option>
          ))}
        </select>
      </label>
      <textarea
        aria-label="Actions (JSON)"
        value={script}
        onChange={(e) => setScript(e.target.value)}
        rows={8}
        spellCheck={false}
        className="rounded border border-zinc-300 bg-transparent p-2 font-mono text-xs dark:border-zinc-700"
      />
      <div>
        <button type="button" disabled={!allowed || !!batch} onClick={run} className="btn">
          {batch ? 'Running…' : 'Run actions'}
        </button>
      </div>

      {error && <p className="text-sm text-red-600 dark:text-red-400">{error}</p>}
      {records.length > 0 && (
        <ol aria-label="Action results" className="flex flex-col gap-1 text-sm">
          {records.map((r) => (
            <li key={r.id} className="rounded border border-zinc-200 p-2 dark:border-zinc-800">
              <span className={r.status === 'succeeded' ? 'text-emerald-600' : 'text-red-600'}>{r.status}</span>{' '}
              <code>{r.type}</code> · {r.duration_ms} ms{r.error && ` · ${r.error}`}
              {r.result && (
                <details>
                  <summary className="cursor-pointer text-xs text-zinc-500">Result</summary>
                  <pre className="max-h-48 overflow-auto text-xs">{JSON.stringify(r.result, shorten, 2)}</pre>
                </details>
              )}
            </li>
          ))}
        </ol>
      )}
      {outcome && <p aria-live="polite" className="text-sm">Batch {outcome}.</p>}
    </section>
  )
}
