import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { App } from './App'
import { ErrorBoundary } from './features/shell/ErrorBoundary'
import './index.css'

const root = document.getElementById('root')
if (!root) throw new Error('#root missing from index.html')

// The bridge (preload) exists only in OpenSkydive's own window, e.g. not when the dev server's
// http://localhost:5173 is opened in a web browser: say so instead of crashing.
const inApp = typeof window.openskydive !== 'undefined'

createRoot(root).render(
  <StrictMode>
    {inApp ? (
      <ErrorBoundary>
        <App />
      </ErrorBoundary>
    ) : (
      <main className="mx-auto max-w-md p-6 text-[13px]">
        <h1 className="mb-2 text-[18px] font-medium">Open OpenSkydive in its own window</h1>
        <p>
          This page only works inside the OpenSkydive app window, not in a web browser. Close this tab and use the window
          that <code>npm run dev</code> opens. If no window appears, OpenSkydive is already running: click its tray icon
          and choose <strong>Show OpenSkydive</strong> (or <strong>Quit</strong>, then start it again).
        </p>
      </main>
    )}
  </StrictMode>,
)
