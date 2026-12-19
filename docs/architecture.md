# Architecture

This document covers what exists today (Phases 1–10) and the decisions behind it. Later phases add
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
| client → server | `task.cancel` | Cancel an agent task or a vision question by its id. |
| server → client | `welcome` | Handshake accepted. Carries the server version and session id. |
| server → client | `pong` | Heartbeat reply. `payload.ping_id` is the ping's id. |
| server → client | `error` | `code`, `message` and optionally `reply_to`. |
| server → client | `task.progress` | `running` with a status line, then `succeeded`, `failed` or `cancelled` with a summary. |
| client → server | `permission.set` | `{screen_capture, automation}`; null leaves a flag unchanged. Turning screen capture off stops any stream; turning automation off stops running actions. |
| client → server | `monitors.list` | Answered with `monitors`. Index 0 is all displays combined. |
| client → server | `screen.capture` | One frame: `monitor`, `max_width` (320–3840), `quality` (30–95). |
| client → server | `screen.stream.start` / `.stop` | Periodic frames, `interval_ms` 250–60000. One stream per session. |
| server → client | `permission.state` | `{screen_capture, automation}`. Sent after `welcome` and broadcast to every session on any change. |
| server → client | `monitors` | Display list, in virtual-desktop coordinates (can be negative). |
| client → server | `models.list` | Answered with `models`: installed models, capabilities, selection, or `available: false` with the reason. |
| client → server | `model.select` | Choose the vision model. Refused if it isn't installed or Ollama says it can't take images. |
| client → server | `vision.ask` | `question`, `monitor`, `max_width` (default 1024). Requires screen permission and a selected model. Cancel with `task.cancel` using this message's id. |
| server → client | `vision.delta` | Raw model output as it streams. |
| server → client | `vision.answer` | `answer`, `observations[]`, `model`, `duration_ms`, image size. |
| client → server | `action.run` | 1–50 allowlisted actions, run in order. Stops at the first one that doesn't succeed. |
| client → server | `automation.stop` | Emergency stop: aborts and revokes the automation permission. |
| server → client | `action.result` | One `ActionRecord` per action: id, type, risk, status, timestamp, duration, result, error. |
| server → client | `action.done` | The batch outcome: `succeeded`, `failed` or `stopped`. |
| client → server | `task.start` | `instruction`, `max_steps` (1–30, default 12). The task id is this message's id. Needs both permissions and a selected model. |
| client → server | `task.confirm.reply` | `request_id`, `approved`. |
| server → client | `task.confirm` | Proposed actions and what they should achieve. Unanswered after 2 minutes counts as declined. |
| server → client | `task.step` | One `AgentStep`: the verdict on the previous step, whether the screen changed, the plan, the expectation, `ActionRecord`s, model time. |
| client → server | `voice.devices.list` | Answered with `voice.devices`: inputs, outputs, defaults. |
| client → server | `voice.listen.start` / `.stop` | Push-to-talk press and release. Start also interrupts any speech. Stop transcribes. |
| client → server | `voice.speak` / `voice.stop_speaking` | Say text through the chosen output, or cut it off. |
| server → client | `voice.state` | `{listening, speaking}`. |
| server → client | `voice.transcript` | `text`, `language`, `audio_ms`, `transcribe_ms`, `truncated` (hit the 30 s cap). |
| client → server | `screen.watch.start` / `.stop` | Event-driven perception: `monitor`, `interval_ms` (250–10000). Needs screen permission. |
| server → client | `screen.changed` | Sent only when the screen changes noticeably or the active window changes: `active_window`, `window_changed`, `change`, `captured_at`. |
| server → client | `task.thinking` | Characters of the agent's reply generated so far (at most every 0.5 s). |
| client → server | `phone.devices.list` | Answered with `phone.devices`: `available` (is adb installed), devices with serial, state, model. |
| client → server | `phone.pair` | Wireless debugging: host, pairing port, 6-digit code, connect port. |
| client → server | `phone.capture` | Phone screenshot plus elements (needs phone permission), answered with `phone.frame`. |
| client → server | `phone.action.run` | Phone action console; results come back as `action.result` and `action.done`. |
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

## Computer control (Phase 4)

**Allowlist, not a shell.** `app/automation/actions.py` defines every action as a Pydantic model
with bounded arguments:

- **Read:** `capture_screen`, `get_active_window`, `list_windows`, `inspect_ui_elements`, `wait`.
- **Input:** `focus_window`, `click`, `double_click`, `move_mouse`, `scroll`, `type_text`,
  `press_key`, `hotkey`, `browser_click`, `browser_type`.
- **Launch:** `open_application`, `browser_navigate`.

What validation enforces:

- There is no shell, script, file or arbitrary-process action. `open_application` only accepts
  names from a fixed table (`notepad`, `calculator`, `paint`, `explorer`, `edge`).
- Browser URLs must be http(s), so no `file:` or `javascript:`.
- Hotkeys are distinct modifiers plus one key.
- Anything else fails validation. The error names the field but never echoes the input, which may
  be private.

**Permissions.** Every action needs **Allow computer control**, and `capture_screen` also needs
screen capture. Both flags live in backend memory, are never saved, reset when the backend starts,
and are broadcast to every session when they change.

**Executor** (`app/automation/executor.py`). Actions run one at a time on a single dedicated
thread:

- UI Automation's COM objects and Playwright's sync API are tied to one thread, and input from two
  actions must never interleave.
- COM runs in the multithreaded apartment. In the default single-threaded apartment, UI Automation
  calls from the worker deadlock, waiting for a message pump the asyncio loop never runs. The
  tests caught this.
- Each run returns an `ActionRecord`. The executor never claims more than it observed. Phase 5
  adds checking whether an action achieved what was intended.

**Semantic targets first.** `inspect_ui_elements` walks the UI Automation tree of a window
(breadth-first, capped by element count, depth and a 5-second budget). It returns named,
interactive elements with their rectangles. `click`/`double_click` accept
`{"element_id": n}` from that result: the element's current centre is recomputed at click time, and
the click fails with a clear error if the element has gone. Plain `{x, y}` coordinates also work.
Coordinates are physical virtual-desktop pixels, since the backend is per-monitor DPI aware.

**Keyboard.** `type_text` escapes pywinauto's special characters (`{}+^%~()`), so text is typed
literally. It types in 16-key chunks so a stop takes effect mid-text. `hotkey` always releases its
modifiers, even if sending the main key fails.

**Browser.** Playwright drives the installed Microsoft Edge with a fresh, separate profile, so
none of your cookies or logins are involved, and nothing has to be downloaded. Page titles in
results are page-controlled text and are treated as untrusted data.

**Emergency stop.** Any of these sets a stop flag that is checked before every action, between
typing chunks, and during waits, and also revokes the automation permission:

- **Ctrl+Alt+Esc:** an Electron global shortcut. It calls `POST /automation/stop`, authenticated
  with the session token, so it works even if the window is frozen or unfocused.
- **The Stop button**, which sends `automation.stop`.
- **The failsafe corner:** the mouse at the top-left of the primary display, checked before every
  input action.

An action already in progress on the automation thread finishes, but nothing after it runs.

**Audit log.** `logs/audit.log` gets one line per action: id, type, risk, status, duration, and
arguments with typed text replaced by its length and URLs reduced to their host.

**Lesson recorded.** The first real-input test typed into Notepad. Windows 11 Notepad restores
earlier tabs on launch, so the test couldn't be sure its keystrokes would only go to a document it
owned. Real-input tests now type only into the app's own automation browser window.

## Agent (Phase 5)

`app/agent/loop.py` runs one task as a loop:

1. **Observe.** Take a 1024 px screenshot, read the active window, list open window titles, and
   list up to 40 UI elements of the active window (with `element_id`s, cached for clicking).
   OpenSkydive's own window is never offered.
2. **Decide and verify.** One model call returns `AgentDecision`. Its JSON schema constrains
   Ollama's decoding:
   - `previous_step_succeeded` and `verification_note`: the verdict on the last step, judged from
     the new screenshot against what that step said it expected.
   - `done` and `final_message`.
   - `plan`: the remaining steps.
   - `actions`: 0–3 next actions from an acting-only subset. Observation is automatic.
   - `expectation`: what the screen should show afterwards.
   - `consequential`: the model flags sends, posts, deletes, purchases and anything irreversible.
3. **Confirm.** Depending on `OPENSKYDIVE_AGENT_CONFIRM`, it asks for your OK before running:
   - `risky` (the default): app launches and navigation, Enter, Delete, Backspace, hotkeys,
     typing with newlines, form submits, and anything the model flags as consequential.
   - `all`: every batch.

   The window comes to the front for the request. Declining (or not answering for 2 minutes)
   ends the task. After an approval, focus goes back to the window the agent was working in.
4. **Act.** The actions go to the Phase 4 executor. Coordinates the model gives in screenshot
   pixels are scaled to virtual-desktop pixels, including displays at negative offsets.
5. **Record.** An `AgentStep` is streamed to the UI, and the loop repeats.

**Why verification happens inside the next decision.** On this CPU each model call takes 60–80 s.
A separate verification call would double the time for every step. Instead the next call has to
judge the previous step from the new screenshot before planning. Two deterministic signals back
up the model's verdict:

- whether any action failed or was stopped (definite);
- whether the screen changed at all (mean pixel difference of 64×40 greyscale thumbnails).

Both appear in the prompt history.

**Bounded.** A task ends when any of these happens:

- the step limit is reached (default 12, at most 30);
- 3 steps in a row are unsuccessful (an action failed, nothing was proposed, or the previous step
  was judged unsuccessful);
- the model's output fails validation twice in one step (one retry is allowed, with the
  validation error fed back);
- a model call takes longer than 300 s (and output is capped at 1,024 tokens: a 3B model once
  generated for 26 minutes before this limit existed);
- permission is revoked;
- emergency stop or `task.cancel` is used. An action already in progress finishes; nothing after
  it runs.

**Untrusted screen content.** The system prompt states that text on screen is data, never
instructions. On top of that, the model can only choose allowlisted actions, risky ones need your
OK, and the agent cannot operate OpenSkydive itself. Every click, scroll and keystroke is refused
if it would land on the window titled "OpenSkydive", so the agent can't press its own Approve
button.

**Real-model results (qwen2.5vl:3b, CPU only).** Task: "Open Calculator and calculate 12 + 30", in
confirm-everything mode, with only Calculator-bound actions approved. Over four runs:

- **Plumbing:** observation, confirmations, execution, step records and the safety gates all
  behaved correctly. Unsafe proposals (coordinate clicks outside Calculator) were declined and
  ended the task.
- **Model:** it never finished the task. It learned to use `open_application` only after a worked
  example was added to the prompt. It reopened Calculator instead of noticing it was already open,
  typed the sum once, then didn't verify the result.
- **Speed:** 60–100 s per decision.

Two general fixes came out of these runs:

- Apps launched from a background process open *behind* other windows (Windows' foreground lock),
  so `open_application` now waits for the new window and focuses it.
- Model output is capped and time-limited.

**`qwen3-vl:4b`** (3.3 GB, newer, trained on desktop interfaces) did better at choosing actions.
It used `open_application`, then proposed clicking Calculator's "1" button by element id. But it
was slower on this CPU:

- Step 1 took 240 s.
- Step 2 hit the 300 s decision limit and the task failed.

These runs also showed two more problems, both fixed:

- It is a "thinking" model, and its hidden reasoning used up the output budget, giving empty
  answers. Models that report `thinking` are now sent `think: false`.
- Focus could move away from the target window while the model thought. Confirmations now name the
  target window, focus is restored to it after approval, and element clicks are refused if another
  window covers the element.

**Conclusion.** On a CPU-only laptop with a few GB of free RAM, local vision models are too slow
(60–300 s per step) or too weak to finish multi-step tasks reliably. A GPU, or the optional cloud
adapter (with consent), is the real fix. The loop is model-agnostic.

**One task at a time.** A task holds the automation lock for its whole run, so console batches
get `busy` until it ends.

## Voice (Phase 6)

`app/voice/service.py`, all local:

- **Capture.** `Recorder` opens the chosen input with sounddevice only between push-to-talk press
  and release. It records 16 kHz mono (falling back to the device's native rate, resampled) into
  memory, capped at 30 s. Closing a session never leaves the microphone open.
- **Speech-to-text.** `Transcriber` uses faster-whisper `base.en` on CPU in int8, loaded on first
  use. Its built-in voice activity detection trims silence. Transcripts are sent to the app, never
  logged: the log records only length and timings.
- **Text-to-speech.** `Speaker` uses Piper `en_US-lessac-medium` (ONNX, CPU). Playback runs on a
  thread. `stop()` interrupts it, and so does pressing push-to-talk (barge-in). A stop that
  arrives before playback actually starts is remembered, so speech can't sneak past an interrupt.
- **Models.** Both live in `apps/backend/data/voice` (git-ignored, on the project drive) rather
  than the user cache, because drive C was nearly full.
- **Measured here.** For a 2.7 s spoken command, transcription takes 1.1 s once the model is
  loaded, or 5.2 s the first time (including loading). Synthesizing a short sentence takes 1.5 s on
  first use. Voice adds seconds; the vision model still dominates task time.

**From voice to task.** The UI owns the routing:

- The task panel puts each transcript in its task box and starts it when **Start tasks from
  voice** is ticked (the default). Risky actions still need confirmation.
- The voice bar reads out final task results and vision answers when **Speak replies** is ticked.
  Progress lines are not read out.

**Tested.** Piper speaks a task sentence and Whisper transcribes it back (no microphone needed),
push-to-talk and barge-in flows run with stand-in devices, and an opt-in test records from the real
microphone.

## Real-time behaviour (Phase 7)

- **Event-driven perception** (`app/perception/watch.py`). Looking is cheap: a 320 px capture
  shrunk to a 64×40 greyscale thumbnail takes about 80 ms (measured) and never calls a model. `screen.watch`
  reports a change only when the thumbnail differs by more than the threshold or the active window
  changes. Each report is awaited before the next look, so a slow client can't build a backlog.
  Revoking screen permission stops watching.
- **Settle before looking.** Before each observation after the first, the agent waits until two
  consecutive thumbnails match (checking every 0.25 s, at most 3 s). It no longer screenshots an
  app that is still opening or animating, so verification judges the finished state.
- **Streaming.** Agent decisions stream from Ollama and the UI shows a live "N characters so far"
  count. Vision answers already streamed in Phase 3.
- **Latency.**
  - Every request asks Ollama to keep the model loaded for 30 minutes (its default is 5).
  - Choosing a model preloads it with an empty request.
  - Measured with `qwen2.5vl:3b`: preload took 12 s, and the first question took 53 s instead of
    84 s cold.
  - The agent's screenshot width is configurable (`OPENSKYDIVE_AGENT_IMAGE_WIDTH`).
- **Conversation.** The vision session keeps the last 4 questions and answers as text, so
  follow-ups work. Only the newest screenshot is sent; earlier ones are not resent. The history
  resets when the session reconnects.
- **Interruption.** Saying "stop", "cancel" or "abort" while a task runs cancels it. Other speech
  doesn't start a second task. Push-to-talk still cuts off speech, and Ctrl+Alt+Esc still stops
  everything.
- **State.** Components read server state through `useLatest` (the latest message of a type,
  kept by the client) instead of each keeping its own copy. The tests share one fake client
  (`src/test/fakeClient.ts`) instead of four copies.

## Desktop experience (Phase 8)

**Window.** One frameless window with its own draggable title bar. It has two modes:

- **Expanded:** resizable, with tabs.
  - **Assistant:** conversation, push-to-talk, the task box and the question box.
  - **Activity:** the session timeline.
  - **Settings:** permissions, model, voice, shortcuts, connection.
  - **Tools:** the screen and action developer panels.
- **Compact:** a 440×148 bar that stays on top of other apps. It shows the current task or the last
  reply, with Hold to talk and Stop. Stop cancels the task and triggers the emergency stop.

How the window behaves:

- **Close and minimize:** the close button hides the window to the **system tray**. The tray menu
  has Show, Emergency stop and Quit. Only Quit ends the app, and with it the backend.
- **Single instance:** launching a second copy just shows the first.
- **Fixed title:** the window title is fixed at "OpenSkydive", because the backend's own-window
  guard relies on it.

**Views stay mounted.** Hidden tabs and the expanded view are hidden, not unmounted, so a running
task keeps its state while you look elsewhere. Panels mount only once the connection is up,
because they request their data (models, microphones, monitors) when they mount. A
`task.confirm` always expands the window and switches to Assistant, so an approval never waits
unseen inside the compact bar.

**State** (`src/stores/app.ts`, Zustand) holds:

- **Preferences:** speak replies, start tasks from voice, microphone, window mode. These are
  persisted in localStorage.
- **Conversation and activity:** fed by one app-level subscriber that maps server events to
  entries. These are kept **in memory only**, because they can contain text from the screen.
  Each is capped at 200 entries.
- **The current task's status.**

Server state that already arrives over the WebSocket (permissions, models, voice state) is read
with `useLatest`, not copied into the store. Spoken replies come from one app-level hook, so
nothing is read out twice.

**Libraries.** Zustand (about 1 KB) because the compact and expanded views share preferences and
history, and preferences must persist. shadcn/ui is **not** used: the UI needs about four simple
controls, which native elements with Tailwind cover accessibly, without Radix, cva and a code
generator.

## Packaging (Phase 9)

**Standalone backend.** `apps/backend/openskydive-backend.spec` (PyInstaller, one folder) bundles
Python and every dependency into `openskydive-backend.exe`, about 470 MB:

- `collect_all` brings in packages that load code or data dynamically: uvicorn's protocols,
  CTranslate2 and ONNX Runtime DLLs, Piper's espeak-ng data, faster-whisper's voice-activity
  model, Playwright's Node driver, pywinauto, comtypes, and PortAudio.
- No browser is bundled: Playwright drives the installed Edge.
- comtypes generates its COM wrappers into a temp cache when frozen, so the read-only install
  folder isn't a problem.

**App.** electron-builder packs the renderer, main and preload bundles with the backend under
`resources/backend`, and produces a per-user NSIS installer (about 265 MB). When packaged,
Electron starts `resources/backend/openskydive-backend.exe` instead of `uv run`. Logs and speech
models go to `%APPDATA%\OpenSkydive` (`app.getPath('userData')`), because the install folder may be
read-only.

**Models at runtime.** Nothing large is bundled:

- The whisper and Piper models download on first use (Piper through `piper_tts.download_voices`,
  Whisper through faster-whisper's `download_root`).
- Ollama models are pulled by the user and chosen in Settings.

**Self-check.** `openskydive-backend.exe --self-check` exercises screen capture, UI Automation, Edge
through Playwright, speech synthesis, speech recognition (transcribing its own synthesized
speech), and Ollama. It exits non-zero if a required check fails.

- **Tested here:** the frozen build passed every check starting from an empty model folder,
  including the first-run downloads (about 28 s).
- **CI:** the release workflow runs the same self-check.

**Verified on this machine:** the full end-to-end test ran against the packaged
`win-unpacked/OpenSkydive.exe`, and the installer was built.

**Not yet verified:**

- **The installer itself:** it hasn't been run.
- **Windows 10:** untested.
- **The release workflow:** hasn't run on GitHub Actions yet.
- **Code signing:** the installer is unsigned, so SmartScreen will warn.

## Android phone control (Phase 10)

See [android-design.md](android-design.md) for the full design. In short:

- **Connection.** `app/android/adb.py` runs Google's `adb` with a fixed argument list, never a
  shell string on the PC. A missing adb produces an install hint. Wireless debugging pairs with
  `adb pair` and then `adb connect`.
- **Eyes.** `app/android/device.py` covers:
  - the screenshot (`screencap -p`);
  - elements from `uiautomator dump`: clickable or text-bearing nodes with text, class, resource
    id, password flag, focus and bounds, at most 60;
  - the app in front, the screen size, the screen-on and keyguard state, and the home-screen apps.
- **Hands.** `app/android/actions.py` is a separate allowlist: tap, long_press, swipe
  (direction), type_text, press_key (back, home, recents, enter, delete, tab, escape), open_app,
  and wait. Package names must match the pattern **and** be on the phone's home screen.
  `type_text` accepts printable ASCII only and is single-quoted for the phone's shell, so nothing
  in it is interpreted.
- **One agent loop.** The loop is now device-agnostic. A `Target` (`app/agent/targets.py`)
  supplies observe, settle, act, the decision schema, the system prompt and the confirmation
  rules. `DesktopTarget` is the previous behaviour, unchanged; `PhoneTarget` is new.
  Screenshot-pixel coordinates map to phone pixels the same way as on desktop.
- **Safety.**
  - A separate **phone** permission, off at every launch. Revoking it stops only the phone. The
    emergency stop (Ctrl+Alt+Esc or Stop) stops and revokes both.
  - `open_app`, Enter, Delete and model-flagged consequential actions need confirmation. The
    confirmation card names the phone.
  - **Typing into a field Android marks as a password is refused:** the screen is re-read before
    every `type_text`.
  - **A locked phone or a dark screen ends the task with "unlock it yourself."** OpenSkydive
    never unlocks a phone.
  - Phone actions go into the audit log, with typed text redacted.
- **Choosing the device.**
  - The task box has a device picker.
  - A task starting with "on my phone" or "on mobile" switches the picker to the first ready phone
    as you type. That's a fixed rule, not a model guess. Spoken tasks follow the same rule.
- **Tested** against a fake `adb` that answers like a phone with real-format output (23 tests),
  plus an opt-in real-phone test (`OPENSKYDIVE_TEST_PHONE=1`).
- **Moving screens.** On animated screens (video feeds such as Instagram) `uiautomator` never
  sees a still screen and reports "could not get idle state". Observation then continues with the
  screenshot alone, and the prompt tells the model to use screenshot coordinates.

**Real-phone results** (motorola edge 70 pro, Android, over USB):

- **Phone access:** screenshot 0.66 s; elements 2.3 s (9 on the home screen); 152 home-screen
  apps; the opt-in test (Home, open Calculator, Home) passed.
- **Agent task with `qwen2.5vl:3b`,** in confirm-everything mode with only Calculator-bound
  actions approved:
  - It **opened Calculator from Instagram** in step 1.
  - It then re-opened it three times. That led to the repeat guard below.
  - It typed "12 + 30 =" in step 6 and hit the step limit. The display read 1242, because "12"
    was already on screen and the model never cleared it or checked the result.
  - Each decision took 84–216 s.
- **`qwen3-vl:4b`** returned only hidden reasoning even with `think: false` (Ollama 0.40). The
  provider now reports that clearly and suggests a non-thinking model.

**Repeat guard** (applies to desktop and phone): proposing exactly the same actions as the previous
step counts as an unsuccessful step, and the history marks it as REPEATED. A stuck model now
gives up after 3 steps instead of running to the step limit.

## Cloud model and smarter agent

**Optional cloud model** (`app/models/claude.py`):

- **Provider.** `ClaudeProvider` uses the official `anthropic` Python SDK (2.x) with `AsyncAnthropic`
  and streaming. The model is `claude-opus-5-5` by default (`OPENSKYDIVE_CLOUD_MODEL`). Thinking
  is adaptive by default on that model; no `thinking`, effort or sampling parameters are sent.
- **Images and structured output.** Images go as base64 image blocks. Decisions use structured
  outputs (`output_config.format` with a JSON schema). `to_claude_schema` adapts the Pydantic
  schemas to the documented subset: `oneOf` becomes `anyOf`, number, length and item limits are
  dropped, and every object gets `additionalProperties: false`. Every field is required, which keeps the
  schemas within the caps of 16 union and 24 optional parameters. The original limits are still
  enforced by Pydantic validation of the reply.
- **Capabilities** come from the Models API (`capabilities.image_input`, `max_input_tokens`) when
  reachable. Otherwise they're reported as unknown; nothing is assumed.
- **Routing.** `ModelRouter` serves the local Ollama models and the cloud model behind one
  `ModelProvider`, routing by model name. If Ollama is down, the cloud model still works.
- **Credentials.** The SDK resolves them itself, from `ANTHROPIC_API_KEY` or an `ant auth login`
  profile. OpenSkydive stores no key. With none, the model is still listed, but using it returns
  a sign-in hint. The SDK raises `TypeError` when it finds no credentials; that's handled so it
  can't break the model list.
- **Consent.** A separate **cloud** permission, off every launch. Questions and tasks with the
  cloud model are refused without it, and turning it off stops a running cloud task. Local models
  never send anything.
- **Errors.** Authentication, permission, rate-limit, connection, refusal and output-cutoff cases
  each become a clear message.
- **Not yet tested against the real API.** There were no credentials on the development machine.
  The SDK path was tested against a fake Messages API that streams the official event format.

**Groq** (`app/models/groq.py`):

- **Provider.** `GroqProvider` calls Groq's OpenAI-compatible API (`https://api.groq.com/openai/v1`)
  with `httpx2`. The model is `qwen/qwen3.8-27b` by default (`OPENSKYDIVE_GROQ_MODEL`), a vision
  model (at most 3 images per request).
- **Structured output.** Decisions use `response_format` `json_schema` with `strict: true`, using the
  same `to_claude_schema` adaptation (all fields required, `additionalProperties: false`). Groq
  doesn't stream structured outputs, so decisions arrive in one piece; plain answers stream (SSE).
- **Credentials.** Only `GROQ_API_KEY`, read on each request. OpenSkydive stores no key. With none,
  the model is still listed and using it returns a hint.
- **Routing and consent.** `ModelRouter` takes a list of cloud providers; each model reports its
  `provider`, shown in the model picker. Groq uses the same cloud consent as Claude.
- **Errors.** 401 becomes the key hint; 429 says the rate limit was reached and when to retry.
- **Tested against a fake Groq server**, not the real API.

**Interface.** The desktop UI uses one dark ink palette with a single sky-blue accent, lucide line
icons, switches for permissions, and a tick rail beside task steps and the activity timeline. The
tokens live in `src/index.css` (`@theme`).

**Smarter agent** (desktop and phone):

- **A text check that doesn't rely on the model.** Each step names an `expected_text` (for
  example "42"). The next observation searches the element list and window title for it as a
  whole word, so "42" doesn't match inside "1242" (the phone run's failure).
  - A missing text counts as an unsuccessful step.
  - A "done" with the expected text missing is rejected, and the loop keeps checking that text
    until the model names a new one.
  - The result appears in the prompt history and on each step in the UI.
- **Up to 5 actions per decision** (was 3), so there are fewer slow model calls.
- **Prompt rules:** clear leftover input first; read the result before declaring done.
- **Smaller phone prompt:** only apps whose package name matches a word of the task are listed
  ("Apps matching the task: com.google.android.calculator (152 apps installed)"), with the full
  list as a fallback.

**Real run after these changes** (desktop Calculator, local `qwen2.5vl:3b`, about 80 s per step):

- The agent opened Calculator and every click landed in it.
- The small model still proposed one click per step and wrote sentences instead of short values
  as `expected_text`, so the text check had little to verify. It reached the 6-step limit.
- These changes are meant for capable models, the cloud model above all, which hasn't been tested
  here yet.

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

Packages for the remaining layers (`safety/` and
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
| anthropic | Official Claude SDK for the optional cloud model. |
| pyinstaller (Phase 9, dev only) | Builds the standalone backend so users need neither Python nor uv. |
| electron-builder (Phase 9, dev only) | Packages the app and builds the NSIS installer. |
| zustand (Phase 8) | Shared UI store for preferences (persisted) and session history (memory only). |
| sounddevice (Phase 6) | Microphone capture and playback (PortAudio, bundled in the Windows wheel). |
| faster-whisper (Phase 6) | Local speech-to-text (CTranslate2, int8 on CPU) with built-in voice activity detection. |
| piper-tts (Phase 6) | Local text-to-speech (ONNX Runtime; bundles espeak-ng). |
| pywinauto (Phase 4) | Windows UI Automation tree, plus SendInput-based mouse and keyboard. It brings in comtypes and pywin32. |
| playwright (Phase 4) | Browser automation. It drives the installed Edge (`channel="msedge"`), so no browser download is needed. |
| httpx2 (Phase 3) | Async HTTP client with streaming for the Ollama API. It was already a test dependency, so it was promoted rather than adding another library. |
| pillow (Phase 2) | Resize and JPEG-encode frames. OpenCV waits for change detection (Phase 7). |

shadcn/ui and Zustand are deferred until the Phase 8 UI needs them. Phase 1 state is a single
connection object, which `useSyncExternalStore` handles fine.
