import { VolumeX } from 'lucide-react'
import { useEffect, useState } from 'react'
import { type BackendClient, envelope } from '../../services/ws/client'
import { useLatest } from '../connection/useLatest'
import { TalkButton } from './TalkButton'

/** Push-to-talk with what was heard. Microphone and spoken replies are set in Settings. */
export function VoiceBar({ client }: { client: BackendClient }) {
  const speaking = useLatest(client, 'voice.state')?.payload.speaking ?? false
  const [heard, setHeard] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(
    () =>
      client.onMessage((msg) => {
        if (msg.type === 'voice.transcript') {
          setHeard(msg.payload.text || '(nothing recognised)')
          setError(null)
        } else if (msg.type === 'error' && msg.payload.code === 'voice_error') {
          setError(msg.payload.message)
        }
      }),
    [client],
  )

  return (
    <section aria-label="Voice" className="flex flex-col gap-2">
      <div className="flex flex-wrap items-center gap-3">
        <TalkButton client={client} />
        {speaking && (
          <button type="button" onClick={() => client.send({ ...envelope('voice.stop_speaking'), payload: {} })} className="btn h-11">
            <VolumeX aria-hidden size={16} strokeWidth={1.5} />
            Stop speaking
          </button>
        )}
        <span className="text-[12px] text-fg-3">Recorded only while held · processed on this computer · not saved</span>
      </div>
      {heard && <p className="text-[13px] text-fg-2">Heard: “{heard}”</p>}
      {error && <p className="text-[13px] text-[#ff8a8d]">{error}</p>}
    </section>
  )
}
