import { ScanEye } from 'lucide-react'
import { type FormEvent, useEffect, useState } from 'react'
import { type BackendClient, envelope } from '../../services/ws/client'
import type { VisionAnswerPayload } from '../../services/ws/messages.gen'
import { useApp } from '../../stores/app'
import { useLatest } from '../connection/useLatest'
import { ModelPicker } from '../settings/ModelPicker'

/** Pick a vision model and ask questions about the current screen. Mounted only while connected. */
export function VisionPanel({ client }: { client: BackendClient }) {
  const models = useLatest(client, 'models')?.payload
  const allowed = useLatest(client, 'permission.state')?.payload.screen_capture ?? false
  const [question, setQuestion] = useState('')
  const [pending, setPending] = useState<string | null>(null)
  const [streamed, setStreamed] = useState('')
  const [answer, setAnswer] = useState<VisionAnswerPayload | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(
    () =>
      client.onMessage((msg) => {
        if (msg.type === 'vision.delta' && msg.payload.request_id === pending) {
          setStreamed((s) => s + msg.payload.text)
        } else if (msg.type === 'vision.answer' && msg.payload.request_id === pending) {
          setAnswer(msg.payload)
          setPending(null)
        } else if (msg.type === 'task.progress' && msg.payload.task_id === pending) {
          setPending(null)
        } else if (msg.type === 'error' && msg.payload.reply_to && msg.payload.reply_to === pending) {
          setError(msg.payload.message)
          setPending(null)
        } else if (msg.type === 'error' && msg.payload.code.startsWith('model_')) {
          setError(msg.payload.message) // e.g. rejected model.select
        }
      }),
    [client, pending],
  )

  const ask = (e: FormEvent) => {
    e.preventDefault()
    const msg = { ...envelope('vision.ask'), payload: { question: question.trim(), monitor: 1, max_width: 1024 } }
    if (!client.send(msg)) return
    useApp.getState().say('user', msg.payload.question)
    setPending(msg.id)
    setStreamed('')
    setAnswer(null)
    setError(null)
  }
  const cancel = () => pending && client.send({ ...envelope('task.cancel'), payload: { task_id: pending } })


  const canAsk = allowed && !!models?.selected && !pending && question.trim().length > 0

  return (
    <section aria-label="Ask about the screen" className="panel flex flex-col gap-4">
      <h2 className="panel-title">
        <ScanEye aria-hidden size={16} strokeWidth={1.5} />
        Ask about the screen
      </h2>
      <ModelPicker client={client} disabled={!!pending} />

      <form onSubmit={ask} className="flex gap-2">
        <input
          aria-label="Question"
          value={question}
          onChange={(e) => setQuestion(e.target.value)}
          maxLength={2000}
          placeholder={allowed ? 'What is on my screen?' : 'Allow screen capture first'}
          className="field flex-1"
        />
        {pending ? (
          <button type="button" onClick={cancel} className="btn h-9">
            Cancel
          </button>
        ) : (
          <button type="submit" disabled={!canAsk} className="btn h-9">
            Ask
          </button>
        )}
      </form>

      {pending && (
        <p role="status" className="text-[13px] text-fg-3">
          {streamed ? `Thinking… ${streamed.length} characters` : 'Looking at the screen…'}
        </p>
      )}
      {error && <p className="text-[13px] text-[#ff8a8d]">{error}</p>}
      {answer && (
        <div className="flex flex-col gap-2 border-l border-fg/12 pl-4">
          <p className="text-[15px] leading-6">{answer.answer}</p>
          {answer.observations.length > 0 && (
            <ul className="list-disc pl-5 text-[13px] text-fg-2 marker:text-fg-3">
              {answer.observations.map((o, i) => (
                <li key={i}>{o}</li>
              ))}
            </ul>
          )}
          <p className="meta">
            {answer.model} · {(answer.duration_ms / 1000).toFixed(1)} s · {answer.image_width}×{answer.image_height}
          </p>
        </div>
      )}
    </section>
  )
}
