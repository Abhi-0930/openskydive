import { useApp } from '../../stores/app'

/** Everything that happened this session: actions, steps, confirmations, permission changes. */
export function ActivityView() {
  const activity = useApp((s) => s.activity)
  const clear = useApp((s) => s.clearHistory)
  return (
    <section aria-label="Activity timeline" className="flex flex-col gap-2">
      <div className="flex items-center justify-between">
        <p className="text-xs text-zinc-500">This session only. The full record is in the backend audit log.</p>
        <button type="button" onClick={clear} className="btn text-sm" disabled={activity.length === 0}>
          Clear history
        </button>
      </div>
      {activity.length === 0 ? (
        <p className="text-sm text-zinc-500">Nothing yet.</p>
      ) : (
        <ol className="flex flex-col-reverse gap-1 text-sm">
          {activity.map((a) => (
            <li key={a.id} className="flex gap-2 border-b border-zinc-100 py-1 dark:border-zinc-800">
              <span className="w-16 shrink-0 text-xs text-zinc-500">{new Date(a.at).toLocaleTimeString()}</span>
              <span aria-hidden className={a.ok === null ? 'text-zinc-400' : a.ok ? 'text-emerald-600' : 'text-red-600'}>
                {a.ok === null ? '•' : a.ok ? '✓' : '✗'}
              </span>
              <span className="break-words">{a.text}</span>
            </li>
          ))}
        </ol>
      )}
    </section>
  )
}
