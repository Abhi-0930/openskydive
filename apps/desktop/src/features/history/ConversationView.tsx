import { useEffect, useRef } from 'react'
import { useApp } from '../../stores/app'

const time = (at: number) => new Date(at).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })

/** What you asked and what OpenSkydive answered, this session (kept in memory only). */
export function ConversationView() {
  const conversation = useApp((s) => s.conversation)
  const end = useRef<HTMLLIElement>(null)
  // Braces matter: newer Chromium's scrollIntoView returns a Promise, which React would treat as a cleanup.
  useEffect(() => {
    end.current?.scrollIntoView?.({ block: 'nearest' })
  }, [conversation.length])

  if (conversation.length === 0) {
    return <p className="text-[13px] text-fg-3">Ask about your screen or give a task, by typing or with Hold to talk</p>
  }
  return (
    <ol aria-label="Conversation" className="flex max-h-80 flex-col gap-2 overflow-y-auto">
      {conversation.map((e) => (
        <li key={e.id} className={`flex ${e.role === 'user' ? 'justify-end' : 'justify-start'}`}>
          <div
            className={`max-w-[80%] rounded-xl px-4 py-2 text-[14px] ${
              e.role === 'user'
                ? 'bg-raised text-fg'
                : e.failed
                  ? 'border border-bad/30 bg-bad/10 text-[#ff8a8d]'
                  : 'border border-fg/8 bg-card text-fg'
            }`}
          >
            {e.text}
            <span className="meta ml-2">{time(e.at)}</span>
          </div>
        </li>
      ))}
      <li ref={end} aria-hidden />
    </ol>
  )
}
