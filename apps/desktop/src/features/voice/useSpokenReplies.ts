import { useEffect } from 'react'
import { type BackendClient, envelope } from '../../services/ws/client'
import { useApp } from '../../stores/app'

/** Read out final task results and vision answers (not progress lines) when the user wants it.
 * Mounted once at the app root, so nothing is ever spoken twice. */
export function useSpokenReplies(client: BackendClient | null) {
  const speakReplies = useApp((s) => s.prefs.speakReplies)
  useEffect(() => {
    if (!client || !speakReplies) return
    const speak = (text: string) =>
      text && client.send({ ...envelope('voice.speak'), payload: { text: text.slice(0, 2000), device: null } })
    return client.onMessage((msg) => {
      if (msg.type === 'vision.answer') speak(msg.payload.answer)
      else if (msg.type === 'task.progress' && msg.payload.status !== 'running') speak(msg.payload.message)
    })
  }, [client, speakReplies])
}
