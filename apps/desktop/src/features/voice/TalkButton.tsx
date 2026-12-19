import { Mic } from 'lucide-react'
import { useRef } from 'react'
import { type BackendClient, envelope } from '../../services/ws/client'
import { useApp } from '../../stores/app'
import { useLatest } from '../connection/useLatest'

/** Hold to record (mouse, touch, or Space/Enter while focused); release to transcribe. */
export function TalkButton({ client, compact = false }: { client: BackendClient; compact?: boolean }) {
  const listening = useLatest(client, 'voice.state')?.payload.listening ?? false
  const device = useApp((s) => s.prefs.micDevice)
  const holding = useRef(false)

  const press = () => {
    if (holding.current) return // key repeat / double events
    holding.current = true
    client.send({ ...envelope('voice.listen.start'), payload: { device } })
  }
  const release = () => {
    if (!holding.current) return
    holding.current = false
    client.send({ ...envelope('voice.listen.stop'), payload: {} })
  }
  const key = (e: React.KeyboardEvent, down: boolean) => {
    if (e.key !== ' ' && e.key !== 'Enter') return
    e.preventDefault()
    if (down) press()
    else release()
  }

  return (
    <button
      type="button"
      aria-pressed={listening}
      onPointerDown={press}
      onPointerUp={release}
      onPointerLeave={release}
      onKeyDown={(e) => key(e, true)}
      onKeyUp={(e) => key(e, false)}
      className={`inline-flex select-none items-center justify-center gap-2 rounded-lg border font-medium transition-[background-color,border-color,transform] duration-150 ease-out active:scale-[0.98] ${
        compact ? 'h-8 px-3 text-[13px]' : 'h-11 px-5 text-[14px]'
      } ${listening ? 'border-accent bg-accent text-accent-ink' : 'border-fg/8 bg-raised text-fg hover:bg-hover'}`}
    >
      <Mic aria-hidden size={16} strokeWidth={1.5} />
      {listening ? 'Listening… release to send' : 'Hold to talk'}
    </button>
  )
}
