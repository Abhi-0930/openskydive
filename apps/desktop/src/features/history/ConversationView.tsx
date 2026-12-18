import { useEffect, useRef } from 'react'
import { useApp } from '../../stores/app'

const time = (at: number) => new Date(at).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })

/** What you asked and what OpenSkydive answered, this session (kept in memory only). */
export function ConversationView() {
  const conversation = useApp((s) => s.conversation)
  const end = useRef<HTMLLIElement>(null)
  useEffect(() => end.current?.scrollIntoView?.({ block: 'nearest' }), [conversation.length])

  if (conversation.length === 0) {
    return <p className="text-sm text-zinc-500">Ask about your screen or give a task, by typing or holding Hold to talk.</p>
  }
  return (
    <ol aria-label="Conversation" className="flex max-h-72 flex-col gap-2 overflow-y-auto">
      {conversation.map((e) => (
        <li key={e.id} className={`flex ${e.role === 'user' ? 'justify-end' : 'justify-start'}`}>
          <div
            className={`max-w-[80%] rounded-lg px-3 py-2 text-sm ${
              e.role === 'user'
                ? 'bg-cyan-700 text-white'
                : e.failed
                  ? 'bg-red-50 text-red-800 dark:bg-red-950 dark:text-red-200'
                  : 'bg-zinc-100 dark:bg-zinc-800'
            }`}
          >
            {e.text}
            <span className="ml-2 text-[10px] opacity-60">{time(e.at)}</span>
          </div>
        </li>
      ))}
      <li ref={end} aria-hidden />
    </ol>
  )
}
