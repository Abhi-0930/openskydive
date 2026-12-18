# OpenSkydive

An open-source, Windows-first AI desktop assistant that will observe the screen, take voice and
text instructions, control the computer through an allowlisted set of actions, and verify the
result of each step. Local models first (Ollama); cloud providers optional.

> **Status: Phase 4 (computer control).** The desktop app starts the Python backend, captures the
> screen once you allow it, answers questions about it with a local vision model (Ollama), and,
> once you tick **Allow computer control**, runs allowlisted actions: mouse, keyboard, windows,
> UI Automation and a separate automation browser. No agent planning or voice yet.
> See the [roadmap](#roadmap).

## Requirements

| Tool | Version | Notes |
|---|---|---|
| Windows | 10 or 11, 64-bit | Only Windows 11 has been tested so far. |
| [uv](https://docs.astral.sh/uv/) | 0.9+ | Installs and manages Python 3.12 for the backend. |
| Node.js | 22.12+ (tested on 24) | Includes npm. Vite and Vitest require 22.12 or later. |
| Git | any recent version | |

You don't need to install Python yourself: uv downloads 3.12 if it isn't already present.

**For asking about the screen (optional):** install [Ollama](https://ollama.com/download), then pull
a model that accepts images. On a laptop without a GPU, use a small one:

```powershell
ollama pull qwen2.5vl:3b
```

Pick it under **Model** in the app. The app only lists models that Ollama reports as
vision-capable. On CPU, expect slow answers: about 75–85 s per question with this model on a Ryzen 7 5800HS (first answer includes loading the model).

## Setup

```powershell
git clone <repo-url> openskydive
cd openskydive
```
```powershell
uv sync --directory apps/backend
```
```powershell
npm ci --prefix apps/desktop
```

## Run

```powershell
npm run dev --prefix apps/desktop
```

The window shows **Connected** once the backend is up. Electron starts the backend itself:
it picks a free port and a random per-launch token, runs `uv run python -m app.main` in
`apps/backend`, and stops it when the app quits.

To run the backend alone (for API work), set a token first:

```powershell
$env:OPENSKYDIVE_AUTH_TOKEN = "any-long-random-string"; uv run --directory apps/backend python -m app.main
```

Settings are listed in [.env.example](.env.example). Logs are written to `apps/backend/logs/backend.log`.
Every automation action is also recorded in `apps/backend/logs/audit.log`, with typed text and
full URLs redacted.

**Emergency stop:** press **Ctrl+Alt+Esc** anywhere, click **Stop** in the app, or push the mouse
into the top-left corner of the main screen. Any of these aborts running actions and turns off
computer control until you allow it again.

## Test

```powershell
uv run --directory apps/backend pytest
```
```powershell
npm test --prefix apps/desktop
```
```powershell
npm run test:e2e --prefix apps/desktop
```

The last command builds the app, launches the real Electron app with Playwright, and checks that
it connects, captures the screen, lists models, runs an allowlisted action, stops on request, and
shuts the backend down when it closes.

Tests that really move the mouse and type are skipped unless you opt in. They type only into the
app's own automation browser window:

```powershell
$env:OPENSKYDIVE_TEST_REAL_INPUT = "1"; uv run --directory apps/backend pytest tests/test_automation.py
```

Lint and type checks:

```powershell
uv run --directory apps/backend ruff check .
```
```powershell
uv run --directory apps/backend mypy app tests
```
```powershell
npm run typecheck --prefix apps/desktop
```

## Changing the message protocol

The WebSocket message types are defined once, as Pydantic models in
[apps/backend/app/schemas/messages.py](apps/backend/app/schemas/messages.py). After editing them, regenerate the
JSON Schema and TypeScript types:

```powershell
npm run gen:schemas --prefix apps/desktop
```

Tests on both sides fail if the generated files are out of date.

## Layout

```
apps/backend/    Python 3.12 FastAPI backend (uv project)
apps/desktop/    Electron + React + TypeScript app (electron-vite)
shared/schemas/  Generated JSON Schema for the WebSocket protocol
docs/            Architecture and design notes
```

See [docs/architecture.md](docs/architecture.md) for how the pieces fit together and why.

## Roadmap

1. **Foundation**: Electron app, FastAPI backend, authenticated WebSocket, health checks, logging, tests. ✅
2. **Screen capture**: screenshots, monitor selection, resizing, active window, capture interval. ✅
3. **Vision model**: model abstraction, Ollama, capability checks, streaming screen Q&A. ✅
4. **Computer control**: mouse, keyboard, UI Automation, browser automation, action validation, emergency stop. ✅
5. Agent orchestration: task sessions, planning, verification, retries, cancellation.
6. Voice: push-to-talk, faster-whisper, Piper.
7. Real-time: event-driven perception, streaming, interruption.
8. Desktop experience: floating assistant, tray, settings, history, permissions.
9. Packaging: Windows installer, release workflow.

## License

[MIT](LICENSE)
