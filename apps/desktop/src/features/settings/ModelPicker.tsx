import { useEffect } from 'react'
import { type BackendClient, envelope } from '../../services/ws/client'
import { useLatest } from '../connection/useLatest'

/** Vision model choice, plus a clear notice when Ollama is not running. */
export function ModelPicker({ client, disabled = false }: { client: BackendClient; disabled?: boolean }) {
  const models = useLatest(client, 'models')?.payload
  const refresh = () => client.send({ ...envelope('models.list'), payload: {} })

  useEffect(() => {
    if (!client.last('models')) client.send({ ...envelope('models.list'), payload: {} })
  }, [client])

  const visionModels = models?.models.filter((m) => m.vision !== false) ?? []
  return (
    <div className="flex flex-col gap-2">
      {models && !models.available && (
        <p className="text-sm text-amber-700 dark:text-amber-400">
          Ollama is not running ({models.error}). Install it from ollama.com, pull a vision model, then{' '}
          <button type="button" className="underline" onClick={refresh}>
            retry
          </button>
          .
        </p>
      )}
      <label className="flex items-center gap-2 text-sm">
        Model
        <select
          value={models?.selected ?? ''}
          onChange={(e) => client.send({ ...envelope('model.select'), payload: { name: e.target.value } })}
          disabled={!models?.available || disabled}
          className="rounded border border-zinc-300 bg-transparent px-1 dark:border-zinc-700"
        >
          <option value="" disabled>
            {visionModels.length ? 'Choose a vision model' : 'No vision models installed'}
          </option>
          {visionModels.map((m) => (
            <option key={m.name} value={m.name}>
              {m.name} ({m.cloud ? 'cloud · Anthropic' : `${(m.size_bytes / 1e9).toFixed(1)} GB`}{m.vision === null ? ', vision unknown' : ''})
            </option>
          ))}
        </select>
      </label>
    </div>
  )
}
