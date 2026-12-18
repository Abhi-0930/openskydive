# Architecture

This document covers what exists today (Phases 1–3) and the decisions behind it. Later phases add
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
| client → server | `permission.set` | `{screen_capture: bool}`. Turning it off also stops any stream. |
| client → server | `monitors.list` | Answered with `monitors`. Index 0 is all displays combined. |
| client → server | `screen.capture` | One frame: `monitor`, `max_width` (320–3840), `quality` (30–95). |
| client → server | `screen.stream.start` / `.stop` | Periodic frames, `interval_ms` 250–60000. One stream per session. |
| server → client | `permission.state` | Sent after `welcome` and after each `permission.set`. |
| server → client | `monitors` | Display list, in virtual-desktop coordinates (can be negative). |
| client → server | `models.list` | Answered with `models`: installed models, capabilities, selection, or `available: false` with the reason. |
| client → server | `model.select` | Choose the vision model. Refused if it isn't installed or Ollama says it can't take images. |
| client → server | `vision.ask` | `question`, `monitor`, `max_width` (default 1024). Requires screen permission and a selected model. Cancel with `task.cancel` using this message's id. |
| server → client | `vision.delta` | Raw model output as it streams. |
| server → client | `vision.answer` | `answer`, `observations[]`, `model`, `duration_ms`, image size. |
| server → client | `screen.frame` | Base64 JPEG, size, `captured_at`, `active_window`, and `reply_to` (null for streams). |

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

## Screen capture (Phase 2)

- **Permission first.** Nothing is captured until the user ticks **Allow screen capture**. Every
  request without it gets `permission_denied`. The flag lives in backend memory and applies
  app-wide: it survives a reconnect but resets on every backend start. It is never written to disk.
- **In memory only.** `app/perception/capture.py` uses mss to grab a display, Pillow to downscale
  it (default 1280 px wide) and encode a JPEG. Nothing is written to disk.
- **Off the event loop.** Capture runs in `asyncio.to_thread`, with one mss handle per call
  because mss handles are not thread-safe.
- **Backpressure.** A stream awaits each send before sleeping for the interval. A slow client
  therefore slows the stream down instead of building a queue. A send lock stops stream frames from
  interleaving with replies. A capture error ends the stream.
- **Active window.** `app/perception/windows.py` uses ctypes to get the foreground window's title,
  process name and rectangle, so there's no pywin32 dependency.
- **DPI.** The backend calls `SetProcessDpiAwareness(2)` (per-monitor) at startup, so sizes are
  physical pixels on scaled displays. That matters for Phase 4 input.
- **Self-capture.** The app window uses `setContentProtection(true)`
  (`WDA_EXCLUDEFROMCAPTURE`, Windows 10 2004+), so it is left out of its own screenshots. It is
  also hidden from other screen recorders.

## Vision model (Phase 3)

- **Provider interface.** `app/models/base.py` defines a small `ModelProvider` protocol
  (`list_models`, `chat_stream`) and `ModelInfo`. `OllamaProvider` (`app/models/ollama.py`) is the
  only implementation; a cloud adapter would implement the same two methods.
- **Capabilities are read, not assumed.** `/api/show` reports `capabilities` (`vision`, `tools`) and
  the context length for each model. If an older Ollama omits them, they're reported as unknown
  (`null`), not as "no". Text-only models can't be selected for vision.
- **Structured output.** The model gets a system prompt, the question, and the screenshot. Its
  output is constrained to the JSON schema `{answer, observations[]}` through Ollama's `format`. If
  the output doesn't parse anyway, the raw text is shown as the answer and a warning is logged.
- **Prompt injection.** The system prompt marks text inside the screenshot as untrusted data, never
  instructions. Phase 3 has no actions to hijack, but the rule is in place before Phase 4 adds them.
- **Streaming and cancel.** Output streams back as `vision.delta` messages. Each session can have
  one question in flight; a second gets `busy`. `task.cancel` with the question's id stops it and
  replies `task.progress` with status `cancelled`.
- **Never blocks the connection.** Model listing and selection run as background tasks, so a slow
  or missing Ollama (refused connections take about 2 s on Windows) never delays heartbeats.
- **Privacy.** `ollama_url` must be on this machine unless `OPENSKYDIVE_ALLOW_REMOTE_MODELS=1` is
  set. The backend refuses to start otherwise, because screenshots would leave the computer.
- **Memory.** Ollama loads a model on first use and unloads it after its keep-alive (5 minutes by
  default). The app keeps no model in memory itself.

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

The remaining layer packages (`agent/`, `automation/`, `voice/`, `safety/`, and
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
| mss (Phase 2) | Fast, dependency-free multi-monitor capture on Windows (GDI BitBlt). |
| httpx2 (Phase 3) | Async HTTP client with streaming for the Ollama API. It was already a test dependency, so it was promoted rather than adding another library. |
| pillow (Phase 2) | Resize and JPEG-encode frames. OpenCV waits for change detection (Phase 7). |

shadcn/ui and Zustand are deferred until the Phase 8 UI needs them. Phase 1 state is a single
connection object, which `useSyncExternalStore` handles fine.
