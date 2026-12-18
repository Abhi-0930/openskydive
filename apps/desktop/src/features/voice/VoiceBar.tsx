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
      <div className="flex flex-wrap items-center gap-2">
        <TalkButton client={client} />
        {speaking && (
          <button type="button" onClick={() => client.send({ ...envelope('voice.stop_speaking'), payload: {} })} className="btn">
            Stop speaking
          </button>
        )}
        <span className="text-xs text-zinc-500">Recorded only while held · processed on this computer · not saved</span>
      </div>
      {heard && <p className="text-sm">Heard: “{heard}”</p>}
      {error && <p className="text-sm text-red-600 dark:text-red-400">{error}</p>}
    </section>
  )
}
