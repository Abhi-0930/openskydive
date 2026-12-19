import { Trash2 } from 'lucide-react'
import { useApp } from '../../stores/app'

/** Everything that happened this session: actions, steps, confirmations, permission changes. */
export function ActivityView() {
  const activity = useApp((s) => s.activity)
  const clear = useApp((s) => s.clearHistory)
  return (
    <section aria-label="Activity timeline" className="flex flex-col gap-4">
      <div className="flex items-center justify-between">
        <p className="text-[13px] text-fg-3">This session only. The full record is in the backend audit log.</p>
        <button type="button" onClick={clear} className="btn" disabled={activity.length === 0}>
          <Trash2 aria-hidden size={16} strokeWidth={1.5} />
          Clear history
        </button>
      </div>
      {activity.length === 0 ? (
        <p className="text-[13px] text-fg-3">Nothing yet</p>
      ) : (
        <ol className="rail flex-col-reverse">
          {activity.map((a) => (
            <li key={a.id} className="rail-item flex gap-4 py-1 text-[13px]">
              <span aria-hidden className="rail-tick">
                <span className={`h-2 w-2 rounded-full ${a.ok === null ? 'bg-fg-3/50' : a.ok ? 'bg-ok' : 'bg-bad'}`} />
              </span>
              <span className="meta w-20 shrink-0 pt-0.5">{new Date(a.at).toLocaleTimeString()}</span>
              <span className="break-words text-fg-2">
                {a.ok !== null && <span className="sr-only">{a.ok ? '✓' : '✗'}</span>}
                {a.text}
              </span>
            </li>
          ))}
        </ol>
      )}
    </section>
  )
}
