import { fireEvent, render, screen } from '@testing-library/react'
import { useState } from 'react'
import { describe, expect, it, vi } from 'vitest'
import { ErrorBoundary } from './ErrorBoundary'

let crash = true
function Flaky() {
  const [n] = useState(0)
  if (crash) throw new Error('boom')
  return <p>ok {n}</p>
}

describe('ErrorBoundary', () => {
  it('shows the error instead of a blank window, and recovers on Try again', () => {
    vi.spyOn(console, 'error').mockImplementation(() => {})
    render(
      <ErrorBoundary>
        <Flaky />
      </ErrorBoundary>,
    )
    expect(screen.getByRole('alert')).toHaveTextContent('boom')
    crash = false
    fireEvent.click(screen.getByRole('button', { name: 'Try again' }))
    expect(screen.getByText('ok 0')).toBeInTheDocument()
  })
})
