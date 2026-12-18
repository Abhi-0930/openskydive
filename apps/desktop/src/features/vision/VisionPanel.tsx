import { type FormEvent, useEffect, useState } from 'react'
import { type BackendClient, envelope } from '../../services/ws/client'
import type { VisionAnswerPayload } from '../../services/ws/messages.gen'
import { useLatest } from '../connection/useLatest'

/** Pick a vision model and ask questions about the current screen. Mounted only while connected. */
export function VisionPanel({ client }: { client: BackendClient }) {
  const models = useLatest(client, 'models')?.payload
  const allowed = useLatest(client, 'permission.state')?.payload.screen_capture ?? false
  const [question, setQuestion] = useState('')
  const [pending, setPending] = useState<string | null>(null)
  const [streamed, setStreamed] = useState('')
  const [answer, setAnswer] = useState<VisionAnswerPayload | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    client.send({ ...envelope('models.list'), payload: {} })
  }, [client])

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
    setPending(msg.id)
    setStreamed('')
    setAnswer(null)
    setError(null)
  }
  const cancel = () => pending && client.send({ ...envelope('task.cancel'), payload: { task_id: pending } })
  const select = (name: string) => {
    setError(null)
    client.send({ ...envelope('model.select'), payload: { name } })
  }

  const visionModels = models?.models.filter((m) => m.vision !== false) ?? []
  const canAsk = allowed && !!models?.selected && !pending && question.trim().length > 0

  return (
    <section aria-label="Ask about the screen" className="flex flex-col gap-3 rounded-lg border border-zinc-200 p-4 dark:border-zinc-800">
      {models && !models.available && (
        <p className="text-sm text-amber-700 dark:text-amber-400">
          Ollama is not running ({models.error}). Install it from ollama.com, pull a vision model, then{' '}
          <button type="button" className="underline" onClick={() => client.send({ ...envelope('models.list'), payload: {} })}>
            retry
          </button>
          .
        </p>
      )}
      <label className="flex items-center gap-2 text-sm">
        Model
        <select
          value={models?.selected ?? ''}
          onChange={(e) => select(e.target.value)}
          disabled={!models?.available || !!pending}
          className="rounded border border-zinc-300 bg-transparent px-1 dark:border-zinc-700"
        >
          <option value="" disabled>
            {visionModels.length ? 'Choose a vision model' : 'No vision models installed'}
          </option>
          {visionModels.map((m) => (
            <option key={m.name} value={m.name}>
              {m.name} ({(m.size_bytes / 1e9).toFixed(1)} GB{m.vision === null ? ', vision unknown' : ''})
            </option>
          ))}
        </select>
      </label>

      <form onSubmit={ask} className="flex gap-2">
        <input
          aria-label="Question"
          value={question}
          onChange={(e) => setQuestion(e.target.value)}
          maxLength={2000}
          placeholder={allowed ? 'What is on my screen?' : 'Allow screen capture first'}
          className="flex-1 rounded border border-zinc-300 bg-transparent px-2 py-1 dark:border-zinc-700"
        />
        {pending ? (
          <button type="button" onClick={cancel} className="btn">
            Cancel
          </button>
        ) : (
          <button type="submit" disabled={!canAsk} className="btn">
            Ask
          </button>
        )}
      </form>

      {pending && (
        <p role="status" className="text-sm text-zinc-500">
          {streamed ? `Thinking… ${streamed.length} characters` : 'Looking at the screen…'}
        </p>
      )}
      {error && <p className="text-sm text-red-600 dark:text-red-400">{error}</p>}
      {answer && (
        <div className="flex flex-col gap-1">
          <p>{answer.answer}</p>
          {answer.observations.length > 0 && (
            <ul className="list-disc pl-5 text-sm text-zinc-600 dark:text-zinc-400">
              {answer.observations.map((o, i) => (
                <li key={i}>{o}</li>
              ))}
            </ul>
          )}
          <p className="text-xs text-zinc-500">
            {answer.model} · {(answer.duration_ms / 1000).toFixed(1)} s · {answer.image_width}×{answer.image_height}
          </p>
        </div>
      )}
    </section>
  )
}
