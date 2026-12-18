import type { ConnectionStatus } from '../../services/ws/client'
import { useApp } from '../../stores/app'

const DOT: Record<ConnectionStatus, string> = {
  connecting: 'bg-amber-400',
  connected: 'bg-emerald-500',
  reconnecting: 'bg-amber-400',
  failed: 'bg-red-500',
  closed: 'bg-zinc-400',
}

/** The frameless window's title bar: drag anywhere on it; buttons are excluded from dragging. */
export function TitleBar({ status }: { status: ConnectionStatus }) {
  const expanded = useApp((s) => s.expanded)
  const setExpanded = useApp((s) => s.setExpanded)
  const noDrag = '[-webkit-app-region:no-drag]'
  const btn = `${noDrag} rounded px-2 py-0.5 text-sm hover:bg-zinc-200 dark:hover:bg-zinc-800`
  return (
    <header className="flex h-9 shrink-0 items-center gap-2 border-b border-zinc-200 px-3 [-webkit-app-region:drag] dark:border-zinc-800">
      <span aria-hidden className={`h-2 w-2 rounded-full ${DOT[status]}`} />
      <span className="text-sm font-semibold">OpenSkydive</span>
      <span className="flex-1" />
      <button type="button" className={btn} onClick={() => setExpanded(!expanded)} aria-label={expanded ? 'Compact view' : 'Expand'}>
        {expanded ? '▭' : '⛶'}
      </button>
      <button type="button" className={btn} onClick={() => window.openskydive.minimizeWindow()} aria-label="Minimize">
        –
      </button>
      <button type="button" className={btn} onClick={() => window.openskydive.hideWindow()} aria-label="Hide to tray">
        ✕
      </button>
    </header>
  )
}
