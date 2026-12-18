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
      className={`rounded font-medium text-white ${compact ? 'px-3 py-1.5 text-sm' : 'px-4 py-2'} ${
        listening ? 'bg-red-600' : 'bg-zinc-800 hover:bg-zinc-700 dark:bg-zinc-700 dark:hover:bg-zinc-600'
      }`}
    >
      {listening ? 'Listening… release to send' : 'Hold to talk'}
    </button>
  )
}
