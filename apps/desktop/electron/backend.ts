import { type ChildProcess, execFile, spawn } from 'node:child_process'
import { randomBytes } from 'node:crypto'
import { createServer } from 'node:net'

export interface BackendInfo {
  url: string
  token: string
}

export interface BackendOptions {
  /** Executable and arguments: `uv run ...` in development, the bundled exe when packaged. */
  command: string
  args: string[]
  cwd: string
  /** Extra environment, e.g. where logs and downloaded models go. */
  env?: Record<string, string>
  /** Max time to wait for /health on first start (first run may sync Python deps). */
  startTimeoutMs?: number
  log?: (line: string) => void
}

const MAX_RESTARTS = 3

// shortcut: the port can in theory be taken between close() and the backend binding it;
// upgrade to letting the backend bind port 0 and report it if this ever bites.
export function findFreePort(): Promise<number> {
  return new Promise((resolve, reject) => {
    const srv = createServer()
    srv.unref()
    srv.on('error', reject)
    srv.listen(0, '127.0.0.1', () => {
      const addr = srv.address()
      srv.close(() => (typeof addr === 'object' && addr ? resolve(addr.port) : reject(new Error('no port'))))
    })
  })
}

async function waitForHealth(port: number, timeoutMs: number, child: ChildProcess): Promise<void> {
  // pid is undefined when spawn itself failed (e.g. uv not on PATH); no exit event will come.
  if (child.pid === undefined) throw new Error('Could not start the backend (in development: is uv installed and on PATH?)')
  const deadline = Date.now() + timeoutMs
  while (Date.now() < deadline) {
    if (child.exitCode !== null) throw new Error(`Backend exited with code ${child.exitCode}`)
    try {
      const res = await fetch(`http://127.0.0.1:${port}/health`)
      if (res.ok) return
    } catch {
      // not listening yet
    }
    await new Promise((r) => setTimeout(r, 250))
  }
  throw new Error(`Backend did not become healthy within ${timeoutMs} ms`)
}

/** Kill the process and all its children (uv -> python). */
function killTree(child: ChildProcess): Promise<void> {
  return new Promise((resolve) => {
    if (child.pid === undefined || child.exitCode !== null) return resolve()
    if (process.platform === 'win32') {
      execFile('taskkill', ['/pid', String(child.pid), '/T', '/F'], () => resolve())
    } else {
      child.kill('SIGKILL')
      resolve()
    }
  })
}

/**
 * Owns the Python backend process: picks a port and token, starts it, restarts it a few times if it
 * crashes, and makes sure it dies with the app.
 */
export class BackendProcess {
  private child: ChildProcess | null = null
  private stopping = false
  private restarts = 0
  private readonly token = randomBytes(32).toString('hex')
  private port = 0
  private readonly log: (line: string) => void

  constructor(private readonly opts: BackendOptions) {
    this.log = opts.log ?? ((line) => console.log(line))
  }

  async start(): Promise<BackendInfo> {
    this.port = await findFreePort()
    await this.launch(this.opts.startTimeoutMs ?? 120_000)
    return { url: `ws://127.0.0.1:${this.port}/ws`, token: this.token }
  }

  private async launch(timeoutMs: number): Promise<void> {
    const child = spawn(this.opts.command, this.opts.args, {
      cwd: this.opts.cwd,
      env: {
        ...process.env,
        ...this.opts.env,
        OPENSKYDIVE_PORT: String(this.port),
        OPENSKYDIVE_AUTH_TOKEN: this.token,
        OPENSKYDIVE_EXIT_ON_STDIN_EOF: '1',
        PYTHONUNBUFFERED: '1',
      },
      stdio: ['pipe', 'pipe', 'pipe'],
      windowsHide: true,
    })
    this.child = child
    const forward = (chunk: Buffer) =>
      chunk.toString().trimEnd().split(/\r?\n/).forEach((l) => this.log(`[backend] ${l}`))
    child.stdout?.on('data', forward)
    child.stderr?.on('data', forward)
    child.on('error', (err) => this.log(`[backend] failed to spawn: ${err.message}`))
    child.on('exit', (code) => this.onExit(child, code))
    await waitForHealth(this.port, timeoutMs, child)
    this.log(`[backend] healthy on port ${this.port}`)
  }

  private onExit(child: ChildProcess, code: number | null): void {
    if (this.stopping || child !== this.child) return
    this.log(`[backend] exited unexpectedly (code ${code})`)
    if (this.restarts >= MAX_RESTARTS) {
      this.log('[backend] giving up after repeated crashes')
      return
    }
    this.restarts += 1
    // Same port and token, so the renderer's reconnect logic picks it back up.
    setTimeout(() => {
      this.launch(30_000).catch((err: unknown) => this.log(`[backend] restart failed: ${String(err)}`))
    }, 1000)
  }

  /** Emergency stop for automation, independent of the renderer (used by the global shortcut). */
  async stopAutomation(): Promise<void> {
    if (!this.port) return
    try {
      const res = await fetch(`http://127.0.0.1:${this.port}/automation/stop`, {
        method: 'POST',
        headers: { Authorization: `Bearer ${this.token}` },
      })
      this.log(`[backend] emergency stop: HTTP ${res.status}`)
    } catch (err) {
      this.log(`[backend] emergency stop failed: ${String(err)}`)
    }
  }

  /** Ask the backend to exit (stdin EOF), then force-kill the tree if it lingers. */
  async stop(graceMs = 3000): Promise<void> {
    this.stopping = true
    const child = this.child
    if (!child || child.exitCode !== null) return
    const exited = new Promise<void>((r) => child.once('exit', () => r()))
    child.stdin?.end()
    const timedOut = await Promise.race([
      exited.then(() => false),
      new Promise<boolean>((r) => setTimeout(() => r(true), graceMs)),
    ])
    if (timedOut) await killTree(child)
  }
}
