import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import type { ConnectionState } from '../../services/ws/client'
import { ConnectionStatus } from './ConnectionStatus'

const base: ConnectionState = { status: 'connecting', session: null, lastError: null, latencyMs: null }

describe('ConnectionStatus', () => {
  it('shows connected session details', () => {
    render(
      <ConnectionStatus
        state={{
          ...base,
          status: 'connected',
          session: { server_version: '0.1.0', protocol_version: 1, session_id: 'abcdef1234567890' },
          latencyMs: 3,
        }}
      />,
    )
    expect(screen.getByRole('status')).toHaveTextContent('Connected')
    expect(screen.getByText('v0.1.0')).toBeInTheDocument()
    expect(screen.getByText('abcdef12')).toBeInTheDocument()
    expect(screen.getByText('3 ms')).toBeInTheDocument()
  })

  it('shows the error while not connected', () => {
    render(<ConnectionStatus state={{ ...base, status: 'reconnecting', lastError: 'Heartbeat timed out' }} />)
    expect(screen.getByRole('status')).toHaveTextContent('Reconnecting')
    expect(screen.getByText('Heartbeat timed out')).toBeInTheDocument()
  })

  it('shows failure', () => {
    render(<ConnectionStatus state={{ ...base, status: 'failed', lastError: 'Backend exited with code 1' }} />)
    expect(screen.getByRole('status')).toHaveTextContent('Connection failed')
  })
})
