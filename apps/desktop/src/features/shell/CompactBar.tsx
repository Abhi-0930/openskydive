import { Square } from 'lucide-react'
import { type BackendClient, type ConnectionState, envelope } from '../../services/ws/client'
import { useApp } from '../../stores/app'
import { useLatest } from '../connection/useLatest'
import { TalkButton } from '../voice/TalkButton'

/** The floating assistant: status, push-to-talk and stop, always on top. */
export function CompactBar({ client, state }: { client: BackendClient; state: ConnectionState }) {
  const current = useApp((s) => s.current)
  const lastReply = useApp((s) => s.conversation.findLast((e) => e.role === 'assistant'))
  const voice = useLatest(client, 'voice.state')?.payload

  const status =
    state.status !== 'connected'
      ? state.status === 'failed'
        ? `Connection failed${state.lastError ? `: ${state.lastError}` : ''}`
        : 'Connecting to the backend…'
      : voice?.listening
        ? 'Listening…'
        : current
          ? current.text
          : voice?.speaking
            ? 'Speaking…'
            : (lastReply?.text ?? 'Ready · hold to talk, or expand to type')

  const stop = () => {
    if (current) client.send({ ...envelope('task.cancel'), payload: { task_id: current.taskId } })
    client.send({ ...envelope('automation.stop'), payload: {} })
  }

  return (
    <div className="flex flex-1 items-center gap-2 px-4 py-2">
      <p role="status" aria-label="Assistant status" className="line-clamp-2 flex-1 text-[13px] text-fg-2">
        {status}
      </p>
      {state.status === 'connected' && <TalkButton client={client} compact />}
      <button
        type="button"
        onClick={stop}
        className="btn-danger"
      >
        <Square aria-hidden size={14} strokeWidth={1.5} />
        Stop
      </button>
    </div>
  )
}
