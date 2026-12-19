import { Component, type ErrorInfo, type ReactNode } from 'react'

/** Shows the error and a way back instead of a blank window if anything below crashes. */
export class ErrorBoundary extends Component<{ children: ReactNode }, { error: Error | null }> {
  state = { error: null as Error | null }

  static getDerivedStateFromError(error: Error) {
    return { error }
  }

  componentDidCatch(error: Error, info: ErrorInfo) {
    console.error('OpenSkydive UI crashed', error, info.componentStack)
  }

  render() {
    const { error } = this.state
    if (!error) return this.props.children
    return (
      <main role="alert" className="flex h-screen flex-col gap-4 bg-base p-6 text-fg">
        <h1 className="text-[18px] font-medium">Something went wrong in this window</h1>
        <p className="text-[13px] text-fg-2">
          The backend and any running task are unaffected. Try again to reload the view; this session’s conversation is kept.
        </p>
        <pre className="max-h-48 overflow-auto rounded-lg border border-fg/8 bg-card p-3 font-mono text-[12px] text-fg-3">
          {error.message}
        </pre>
        <div>
          <button type="button" className="btn-primary" onClick={() => this.setState({ error: null })}>
            Try again
          </button>
        </div>
      </main>
    )
  }
}
