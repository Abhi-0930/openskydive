import { Maximize2, Minimize2, Minus, Navigation2, X } from 'lucide-react'
import type { ConnectionStatus } from '../../services/ws/client'
import { useApp } from '../../stores/app'

const DOT: Record<ConnectionStatus, string> = {
  connecting: 'bg-fg-3',
  connected: 'bg-ok',
  reconnecting: 'bg-fg-3',
  failed: 'bg-bad',
  closed: 'bg-fg-3',
}

/** The frameless window's title bar: drag anywhere on it; buttons are excluded from dragging. */
export function TitleBar({ status }: { status: ConnectionStatus }) {
  const expanded = useApp((s) => s.expanded)
  const setExpanded = useApp((s) => s.setExpanded)
  const btn =
    '[-webkit-app-region:no-drag] flex h-8 w-8 items-center justify-center rounded-lg text-fg-3 transition-colors duration-150 hover:bg-raised hover:text-fg'
  const icon = { size: 16, strokeWidth: 1.5, 'aria-hidden': true } as const
  return (
    <header className="flex h-11 shrink-0 items-center gap-2 bg-deep pr-2 pl-4 [-webkit-app-region:drag]">
      <Navigation2 size={16} strokeWidth={1.5} className="fill-accent text-accent" aria-hidden />
      <span className="text-[14px] font-medium">OpenSkydive</span>
      <span aria-hidden className={`ml-1 h-1.5 w-1.5 rounded-full ${DOT[status]}`} title={status} />
      <span className="flex-1" />
      <button type="button" className={btn} onClick={() => setExpanded(!expanded)} aria-label={expanded ? 'Compact view' : 'Expand'}>
        {expanded ? <Minimize2 {...icon} /> : <Maximize2 {...icon} />}
      </button>
      <button type="button" className={btn} onClick={() => window.openskydive.minimizeWindow()} aria-label="Minimize">
        <Minus {...icon} />
      </button>
      <button type="button" className={`${btn} hover:bg-bad/20 hover:text-[#ff8a8d]`} onClick={() => window.openskydive.hideWindow()} aria-label="Hide to tray">
        <X {...icon} />
      </button>
    </header>
  )
}
