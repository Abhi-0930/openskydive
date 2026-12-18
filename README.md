# OpenSkydive

An open-source, Windows-first AI desktop assistant that will observe the screen, take voice and
text instructions, control the computer through an allowlisted set of actions, and verify the
result of each step. Local models first (Ollama); cloud providers optional.

> **Install:** download the Windows installer from [Releases](https://github.com/Abhi-0930/openskydive/releases)
> and follow [docs/INSTALL.md](docs/INSTALL.md). The sections below are for building from source.
>
> **New: optional cloud model.** Pick Claude (Anthropic) in Settings for much faster, more capable
> questions and tasks. It needs your explicit consent, which resets each launch. Local models stay the default.
>
> **Status: Phase 10 (Android phone control).** Connect an Android phone over USB or Wi-Fi
> (ADB) and give it tasks: "On my phone, open the calculator". The phone uses the same agent loop and safety rules as the desktop.
> Phase 9 (packaging) complete.
> Phase 8 (desktop experience): A frameless window with Assistant, Activity, Settings and
> Tools views, a compact always-on-top floating bar, and a system tray icon. Closing hides to the tray;
> quit from the tray menu.
> Phase 7 (real-time): Follow-up questions keep context, the model stays loaded, the
> agent waits for the screen to settle and shows live progress, and saying "stop" cancels a task.
> Phase 6 (voice): Hold **Hold to talk** and say a task, or type it.
> Speech is recognised and spoken locally (faster-whisper, Piper). Give OpenSkydive a task in plain words. It looks at the screen,
> plans, asks before doing anything risky, acts with allowlisted mouse, keyboard, UI Automation
> and browser actions, and checks the screen after every step. It stops on its own after repeated
> failures or a step limit. Everything runs locally (Ollama). No voice yet.
>
> **Known limitation:** with the small `qwen2.5vl:3b` model on a CPU-only laptop, the agent loop and
> its safety gates work, but the model doesn't reliably finish even simple tasks, and each step
> takes 60–100 s. A larger vision model is recommended for real use.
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

**For voice (optional):** download the speech models (about 200 MB) into `apps/backend/data/voice`:

```powershell
uv run --directory apps/backend python -m piper.download_voices en_US-lessac-medium --data-dir data/voice/piper
```
```powershell
uv run --directory apps/backend python -c "from faster_whisper import WhisperModel; WhisperModel('base.en', device='cpu', compute_type='int8', download_root='data/voice/whisper')"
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

## Build the installer

```powershell
npm run package --prefix apps/desktop
```

This builds the standalone backend with PyInstaller (`apps/backend/dist/openskydive-backend`),
the app, and `apps/desktop/release/OpenSkydive Setup <version>.exe`. To test the packaged app
without installing it:

```powershell
npm run package:dir --prefix apps/desktop
```
```powershell
$env:E2E_EXECUTABLE = "release/win-unpacked/OpenSkydive.exe"; npx --prefix apps/desktop playwright test
```

**Releases:** pushing a tag such as `v0.1.0` (matching `apps/desktop/package.json`) runs
`.github/workflows/release.yml`. It runs the tests, builds and self-checks the backend, builds the
installer, tests the packaged app end to end, and attaches the installer to a **draft** GitHub
release for you to review and publish.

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
5. **Agent orchestration**: task sessions, planning, confirmation, observation, verification, bounded retries, cancellation. ✅
6. **Voice**: push-to-talk, microphone selection, faster-whisper, Piper, spoken replies, interruption. ✅
7. **Real-time**: event-driven perception, streaming progress, lower latency, voice interruption. ✅
8. **Desktop experience**: floating assistant, system tray, settings, conversation history, activity timeline, permission controls. ✅
9. **Packaging**: standalone backend, Windows installer, first-run model download, self-check, release workflow. ✅
10. **Android phone control**: ADB connection (USB or wireless pairing), phone screenshots and elements, allowlisted phone actions, the same agent loop, a separate permission. ✅

## License

[MIT](LICENSE)
