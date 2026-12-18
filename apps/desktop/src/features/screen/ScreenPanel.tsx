import { useEffect, useState } from 'react'
import { type BackendClient, envelope } from '../../services/ws/client'
import type { Monitor, ScreenFramePayload } from '../../services/ws/messages.gen'

const MAX_WIDTH = 1280
const INTERVALS = [1000, 2000, 5000]
const CAPTURE_ERRORS: string[] = ['permission_denied', 'invalid_monitor', 'capture_failed']

/** Screen-capture permission, one-shot capture, live preview. Mounted only while connected. */
export function ScreenPanel({ client }: { client: BackendClient }) {
  const [allowed, setAllowed] = useState(() => client.last('permission.state')?.payload.screen_capture ?? false)
  const [monitors, setMonitors] = useState<Monitor[]>([])
  const [monitor, setMonitor] = useState(1)
  const [intervalMs, setIntervalMs] = useState(2000)
  const [live, setLive] = useState(false)
  const [frame, setFrame] = useState<ScreenFramePayload | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [watching, setWatching] = useState(false)
  const [lastChange, setLastChange] = useState<{ window: string | null; at: number } | null>(null)

  useEffect(() => {
    const off = client.onMessage((msg) => {
      if (msg.type === 'permission.state') {
        setAllowed(msg.payload.screen_capture)
        if (!msg.payload.screen_capture) {
          setLive(false)
          setWatching(false)
        }
      } else if (msg.type === 'monitors') setMonitors(msg.payload.monitors)
      else if (msg.type === 'screen.changed') setLastChange({ window: msg.payload.active_window, at: msg.payload.captured_at })
      else if (msg.type === 'screen.frame') {
        setFrame(msg.payload)
        setError(null)
      } else if (msg.type === 'error' && CAPTURE_ERRORS.includes(msg.payload.code)) {
        setError(msg.payload.message)
        setLive(false) // the backend ends a stream on any capture error
      }
    })
    client.send({ ...envelope('monitors.list'), payload: {} })
    return off
  }, [client])

  const setPermission = (screen_capture: boolean) =>
    client.send({ ...envelope('permission.set'), payload: { screen_capture, automation: null, phone: null, cloud: null } })
  const captureOnce = () =>
    client.send({ ...envelope('screen.capture'), payload: { monitor, max_width: MAX_WIDTH, quality: 70 } })
  const toggleLive = () => {
    if (live) client.send({ ...envelope('screen.stream.stop'), payload: {} })
    else
      client.send({
        ...envelope('screen.stream.start'),
        payload: { monitor, max_width: MAX_WIDTH, quality: 70, interval_ms: intervalMs },
      })
    setLive(!live)
  }

  return (
    <section aria-label="Screen" className="flex flex-col gap-3 rounded-lg border border-zinc-200 p-4 dark:border-zinc-800">
      <label className="flex items-center gap-2">
        <input type="checkbox" checked={allowed} onChange={(e) => setPermission(e.target.checked)} />
        Allow screen capture
      </label>
      <p className="text-xs text-zinc-500">Screenshots stay on this computer and are not saved to disk.</p>

      <div className="flex flex-wrap items-center gap-2 text-sm">
        <label className="flex items-center gap-1">
          Display
          <select
            value={monitor}
            disabled={live}
            onChange={(e) => setMonitor(Number(e.target.value))}
            className="rounded border border-zinc-300 bg-transparent px-1 dark:border-zinc-700"
          >
            {monitors.map((m) => (
              <option key={m.index} value={m.index}>
                {m.index === 0 ? 'All displays' : `Display ${m.index}`} ({m.width}×{m.height})
              </option>
            ))}
          </select>
        </label>
        <button type="button" disabled={!allowed || live} onClick={captureOnce} className="btn">
          Capture
        </button>
        <label className="flex items-center gap-1">
          Every
          <select
            value={intervalMs}
            disabled={live}
            onChange={(e) => setIntervalMs(Number(e.target.value))}
            className="rounded border border-zinc-300 bg-transparent px-1 dark:border-zinc-700"
          >
            {INTERVALS.map((ms) => (
              <option key={ms} value={ms}>
                {ms / 1000}s
              </option>
            ))}
          </select>
        </label>
        <button type="button" disabled={!allowed} onClick={toggleLive} aria-pressed={live} className="btn">
          {live ? 'Stop live' : 'Start live'}
        </button>
      </div>

      <label className="flex items-center gap-2 text-sm">
        <input
          type="checkbox"
          checked={watching}
          disabled={!allowed}
          onChange={(e) => {
            setWatching(e.target.checked)
            client.send(
              e.target.checked
                ? { ...envelope('screen.watch.start'), payload: { monitor, interval_ms: 1000 } }
                : { ...envelope('screen.watch.stop'), payload: {} },
            )
          }}
        />
        Watch for changes (no images or model calls)
      </label>
      {watching && lastChange && (
        <p className="text-xs text-zinc-500">
          Changed at {new Date(lastChange.at).toLocaleTimeString()} · Active: {lastChange.window ?? 'none'}
        </p>
      )}

      {error && <p className="text-sm text-red-600 dark:text-red-400">{error}</p>}
      {frame && (
        <figure className="flex flex-col gap-1">
          <img
            src={`data:${frame.mime};base64,${frame.data}`}
            alt={`Screenshot of display ${frame.monitor.index}`}
            className="w-full rounded border border-zinc-200 dark:border-zinc-800"
          />
          <figcaption className="text-xs text-zinc-500">
            {frame.width}×{frame.height} · {new Date(frame.captured_at).toLocaleTimeString()}
            {frame.active_window && ` · Active: ${frame.active_window.title || frame.active_window.process_name}`}
          </figcaption>
        </figure>
      )}
    </section>
  )
}
