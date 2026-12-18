import { useEffect, useRef, useState } from 'react'
import { type BackendClient, envelope } from '../../services/ws/client'
import { useLatest } from '../connection/useLatest'

/** Push-to-talk, microphone choice, and spoken replies. Audio never leaves this computer. */
export function VoiceBar({ client }: { client: BackendClient }) {
  const devices = useLatest(client, 'voice.devices')?.payload
  const voice = useLatest(client, 'voice.state')?.payload
  const [device, setDevice] = useState<number | null>(null)
  const [speakReplies, setSpeakReplies] = useState(true)
  const [heard, setHeard] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const holding = useRef(false)

  useEffect(() => {
    client.send({ ...envelope('voice.devices.list'), payload: {} })
  }, [client])

  useEffect(
    () =>
      client.onMessage((msg) => {
        if (msg.type === 'voice.transcript') {
          setHeard(msg.payload.text || '(nothing recognised)')
          setError(null)
        } else if (msg.type === 'error' && msg.payload.code === 'voice_error') {
          setError(msg.payload.message)
        } else if (!speakReplies) {
          return
        } else if (msg.type === 'vision.answer') {
          speak(msg.payload.answer)
        } else if (msg.type === 'task.progress' && msg.payload.status !== 'running') {
          speak(msg.payload.message)
        }
      }),
    [client, speakReplies],
  )

  function speak(text: string) {
    if (text) client.send({ ...envelope('voice.speak'), payload: { text: text.slice(0, 2000), device: null } })
  }
  const press = () => {
    if (holding.current) return // key repeat / double events
    holding.current = true
    setError(null)
    client.send({ ...envelope('voice.listen.start'), payload: { device } })
  }
  const release = () => {
    if (!holding.current) return
    holding.current = false
    client.send({ ...envelope('voice.listen.stop'), payload: {} })
  }

  const listening = voice?.listening ?? false
  return (
    <section aria-label="Voice" className="flex flex-col gap-2 rounded-lg border border-zinc-200 p-4 dark:border-zinc-800">
      <div className="flex flex-wrap items-center gap-2">
        <button
          type="button"
          aria-pressed={listening}
          onPointerDown={press}
          onPointerUp={release}
          onPointerLeave={release}
          onKeyDown={(e) => (e.key === ' ' || e.key === 'Enter') && (e.preventDefault(), press())}
          onKeyUp={(e) => (e.key === ' ' || e.key === 'Enter') && (e.preventDefault(), release())}
          className={`rounded px-4 py-2 font-medium text-white ${listening ? 'bg-red-600' : 'bg-zinc-800 hover:bg-zinc-700'}`}
        >
          {listening ? 'Listening… release to send' : 'Hold to talk'}
        </button>
        {voice?.speaking && (
          <button type="button" onClick={() => client.send({ ...envelope('voice.stop_speaking'), payload: {} })} className="btn">
            Stop speaking
          </button>
        )}
        <label className="flex items-center gap-1 text-sm">
          <input type="checkbox" checked={speakReplies} onChange={(e) => setSpeakReplies(e.target.checked)} />
          Speak replies
        </label>
        <label className="flex items-center gap-1 text-sm">
          Microphone
          <select
            value={device ?? ''}
            onChange={(e) => setDevice(e.target.value === '' ? null : Number(e.target.value))}
            className="max-w-48 rounded border border-zinc-300 bg-transparent px-1 dark:border-zinc-700"
          >
            <option value="">Default</option>
            {devices?.inputs.map((d) => (
              <option key={d.index} value={d.index}>
                {d.name}
              </option>
            ))}
          </select>
        </label>
      </div>
      <p className="text-xs text-zinc-500">Recorded only while you hold the button. Speech is processed on this computer and not saved.</p>
      {heard && <p className="text-sm">Heard: “{heard}”</p>}
      {error && <p className="text-sm text-red-600 dark:text-red-400">{error}</p>}
    </section>
  )
}
