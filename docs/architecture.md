# Architecture

This document covers what exists today (Phase 1) and the decisions behind it. Later phases add
sections as they land.

## Processes

```
┌──────────────────────── Electron ────────────────────────┐
│ main process (electron/main.ts, backend.ts)              │
│   • picks a free port + random 256-bit token             │
│   • spawns: uv run python -m app.main  (stdin = pipe)    │
│   • waits for GET /health, restarts the backend ≤3×      │
│   • on quit: closes stdin, then taskkill /T /F after 3 s │
│        │ IPC: backend:connection-info → {url, token}     │
│ preload (sandboxed, CJS) ── contextBridge ──┐            │
│ renderer (React, no Node, strict CSP) ◄─────┘            │
│   BackendClient ──── ws://127.0.0.1:<port>/ws ───────┐   │
└──────────────────────────────────────────────────────┼───┘
                                                       ▼
┌──────────────────── Python backend ─────────────────────┐
│ FastAPI + uvicorn, bound to 127.0.0.1                    │
│   GET /health          status, version, uptime           │
│   WS  /ws              hello → welcome, ping → pong      │
│ stdin watchdog: EOF ⇒ graceful shutdown (no orphans)     │
└──────────────────────────────────────────────────────────┘
```

## WebSocket protocol

Every message is a JSON envelope:

```json
{ "type": "ping", "id": "3f2a…", "ts": 1766068800000, "payload": {} }
```

| Direction | Type | Purpose |
|---|---|---|
| client → server | `hello` | First message. Carries the token and protocol version. |
| client → server | `ping` | Heartbeat. |
| client → server | `task.cancel` | Cancel a task. Phase 1 has no tasks, so the server replies `unknown_task`. |
| server → client | `welcome` | Handshake accepted. Carries the server version and session id. |
| server → client | `pong` | Heartbeat reply. `payload.ping_id` is the ping's id. |
| server → client | `error` | `code`, `message` and optionally `reply_to`. |
| server → client | `task.progress` | Defined for Phase 5; not sent yet. |

**One source of truth.** The Pydantic models in `apps/backend/app/schemas/messages.py` define the
protocol. `npm run gen:schemas` exports them to `shared/schemas/messages.schema.json` and generates
`apps/desktop/src/services/ws/messages.gen.ts` from that file. A pytest test and a Vitest test each
fail if their generated file is stale. We use generation instead of hand-mirrored types so the two
sides can't drift.

### Authentication

- The token is sent in the first message, not in the URL. URLs end up in access logs, and browsers
  can't set custom headers on a WebSocket.
- The server compares tokens with `hmac.compare_digest`. A wrong token, a wrong protocol version, or
  a first message other than `hello` gets an `error` reply and close code **4401**.
- If no `hello` arrives within 5 seconds, the server closes with **4408**.
- Connections sending an `Origin` other than `file://` (the packaged renderer, verified in the e2e
  run) or `http://localhost|127.0.0.1[:port]` (the Vite dev server) are refused before the handshake.
  A real client sees an HTTP 403 on the upgrade (close code 1006 in the browser). Only the test
  client reports this as 4403. `null` is refused because any web page can send it from a sandboxed
  iframe. This check is defense in depth: other local dev servers still pass it, so the token is
  what actually authenticates.
- The token is generated fresh each time the app launches and only ever lives in memory. It is never
  logged.

### Heartbeat and reconnection

- The client pings every 5 seconds. If it hears nothing from the server for 15 seconds, it abandons
  the socket and reconnects immediately rather than waiting for a TCP close that could take minutes.
- uvicorn's protocol-level pings (every 20 seconds) let the server drop dead clients.
- Reconnect delays follow exponential backoff with 50–100% jitter: 0.5 s, 1 s, 2 s, and so on, capped
  at 10 s. A successful `welcome` resets the backoff.
- A 4401 close stops retrying, because the same token can never succeed.

## Electron security

- `contextIsolation: true`, `nodeIntegration: false`, `sandbox: true`. The e2e test checks that
  `require` is undefined in the renderer.
- The preload script exposes exactly one function. The IPC handler checks that the calling frame is
  the app's own page.
- The CSP allows only the app's own scripts and connections to `ws://127.0.0.1:*`.
- Navigation and new windows are blocked. `https` links open in the system browser.

## Backend lifecycle on Windows

Orphaned Python processes are the classic failure mode for Electron apps with a Python backend, so
there are two layers of protection:

1. **Normal quit:** Electron closes the backend's stdin. The backend's watchdog thread sees EOF and
   asks uvicorn to shut down cleanly. If the process is still alive after 3 seconds, Electron runs
   `taskkill /pid <pid> /T /F` to kill the whole tree (uv and python).
2. **Electron crashes or is killed:** the operating system closes the pipe, so the backend sees EOF
   and exits on its own. `tests/test_process.py` covers this case.

The backend binds to `127.0.0.1`, which also means Windows Firewall shows no prompt. Electron picks
the port at random, which avoids port ranges that Hyper-V or WSL reserve.

## Backend layout

```
app/
  main.py           entry point, app factory, stdin watchdog
  config.py         Settings (OPENSKYDIVE_* env vars / .env)
  logging_setup.py  stderr + rotating file; uvicorn routed through it
  api/health.py     GET /health
  api/ws.py         WS /ws: origin check, handshake, dispatch
  schemas/          protocol models + JSON Schema export
```

The layer packages from the plan (`perception/`, `agent/`, `automation/`, `voice/`, `safety/`, and
so on) are added in the phase that first puts code in them, so there are no empty placeholders.
The module is named `logging_setup` rather than `logging` to avoid confusion with the standard
library module.

## Dependencies (Phase 1)

| Package | Why |
|---|---|
| fastapi, uvicorn[standard] | HTTP and WebSocket server; `[standard]` adds the WebSocket implementation. |
| pydantic, pydantic-settings | Typed messages and settings, with JSON Schema export. |
| pytest, pytest-asyncio, httpx2 | Tests; httpx2 is what Starlette's TestClient now uses. |
| ruff, mypy | Lint, formatting, and strict type checks. |
| electron, electron-vite, vite | Desktop shell, and one build config for main, preload and renderer. electron-vite also supports electron-builder packaging later. |
| react, react-dom, @vitejs/plugin-react | UI. |
| tailwindcss, @tailwindcss/vite | Styling, as specified. |
| vitest, jsdom, @testing-library/* | Unit and component tests. |
| @playwright/test | End-to-end tests against the real Electron app. |
| json-schema-to-typescript | Generates the TS protocol types from the shared schema. |

shadcn/ui and Zustand are deferred until the Phase 8 UI needs them. Phase 1 state is a single
connection object, which `useSyncExternalStore` handles fine.
