# Design: Android phone control (Phase 10)

**Status:** built (Phase 10). It is tested against a fake phone and on a real motorola edge 70 pro.
For what shipped, see "Android phone control" in [architecture.md](architecture.md); this page
records the design.
**Goal:** say "on my phone, open WhatsApp and …" (or pick *Phone* in the task box), and the same
agent loop sees, plans, confirms, acts and verifies on an Android phone connected to this PC.

## 1. How it connects

OpenSkydive uses **ADB (Android Debug Bridge)**, Google's official developer channel. It needs no
root and installs nothing on the phone.

| | |
|---|---|
| PC side | Google platform-tools (`adb.exe`). Already installed on this PC (v37). New users run `winget install Google.PlatformTools` once. |
| Phone side | Turn on *Developer options*, then *USB debugging* (or *Wireless debugging*, Android 11+). |
| First connection | The phone asks *"Allow USB debugging from this computer?"*. The owner must tap **Allow** on the phone itself. Nothing can control a phone without that. |
| Wireless | Android 11+: *Wireless debugging → Pair with code*. OpenSkydive offers a pairing form (IP, port, code), which runs `adb pair` and then `adb connect`. |

**Why the adb command line, not a Python library.** Every phone operation is one `adb` command,
run with a fixed argument list (never a shell string), so the PC needs no extra dependency.
- **uiautomator2** (faster element reading) was rejected for now: it installs a helper app on the
  phone, which is more intrusive. It can be revisited if reading elements turns out too slow.
- **scrcpy** (live video) isn't needed for the agent; screenshots are enough.

## 2. Eyes: what the agent sees on the phone

| Need | ADB command | Notes |
|---|---|---|
| Screenshot | `adb exec-out screencap -p` | PNG at full phone resolution, about 0.5–1 s. Downscaled to 720 px tall for the model. |
| UI elements | `adb exec-out uiautomator dump /dev/tty` | XML of every on-screen element: text, content description, resource id, class, clickable, **password**, bounds. About 1–3 s. |
| Front app | `adb shell dumpsys activity activities` (resumed activity) | Shows the package that's in front, e.g. `com.whatsapp`. |
| Screen size | `adb shell wm size` | Used to map screenshot pixels to phone pixels. |
| Locked? | `adb shell dumpsys window` (keyguard state) | If the phone is locked, the task stops with *"Unlock your phone"*. **OpenSkydive never types a PIN or pattern.** |
| Installed apps | `adb shell cmd package query-activities -a android.intent.action.MAIN -c android.intent.category.LAUNCHER` | The apps on the home screen; the model picks from these for `open_app`. |

Elements become a numbered list just like Windows UI Automation: `12: Button 'Send'`,
`7: EditText 'Type a message'`. Only elements that are clickable or have text are listed, at most
60. Settling before each look reuses Phase 7's change detection on phone screenshots.

## 3. Hands: phone actions (a separate allowlist)

| Action | ADB command | Risk |
|---|---|---|
| `tap` | `input tap x y` (from an element or a screenshot point) | input |
| `long_press` | `input swipe x y x y 600` | input |
| `swipe` / `scroll` | `input swipe x1 y1 x2 y2 300` | input |
| `type_text` | `input text …` with spaces and specials escaped | input (see §5) |
| `press_key` | `input keyevent` with BACK, HOME, APP_SWITCH, ENTER, DEL, TAB, or ESCAPE only | ENTER and DEL need confirmation |
| `open_app` | `monkey -p <package> -c android.intent.category.LAUNCHER 1` | launch: always confirmed |
| `wait` | — | read |

There is **no** `adb shell <anything>`, no installing apps, no file transfer, and no settings or
intent commands. Arguments are validated: package names against the installed launcher list,
coordinates against the screen size, and keys against the short list above.

**Known limit:** `input text` only types plain ASCII. Hindi, emoji and other non-ASCII text will
fail with a clear error. A later option is the open-source *ADB Keyboard* input method, installed
only if the user agrees.

## 4. Where it fits in the code

```
app/android/adb.py        run adb with fixed argv + timeouts; list devices; pair/connect
app/android/device.py     screenshot, elements (uiautomator XML → elements), front app, lock state
app/android/actions.py    the phone action models (Pydantic, allowlisted) + risk table
app/agent/loop.py         unchanged loop; gets a "target" that provides observe() and run(action)
                          → DesktopTarget (today's executor) or AndroidTarget(serial)
app/api/phone.py          WebSocket: device list, pairing, phone screenshot, phone action console
```

The agent loop already takes injectable `observe` and actions. A small `Target` interface keeps it
model-agnostic and device-agnostic, so it doesn't fork into a desktop copy and a phone copy.

## 5. Safety (same principles as desktop, plus phone-specific ones)

- **Separate permission:** **Allow phone control**, in Settings. Off by default, never saved, reset
  every launch, and broadcast to all views.
- **Confirmation before:**
  - opening any app;
  - Enter or Delete;
  - typing text that contains a newline;
  - anything the model flags as consequential (send, post, delete, buy, call).

  The confirmation card shows *which phone* and *which app*.
- **Passwords:** the agent **refuses to type into fields Android marks as password fields**. You
  enter those yourself.
- **Locked phone:** the task stops. OpenSkydive never unlocks a phone.
- **Stopping:** Ctrl+Alt+Esc, the Stop button and `task.cancel` also stop the phone. Each phone
  action is short, so stopping takes effect within about a second.
- **Privacy:** phone screenshots and element text stay on the PC (local model). The audit log
  records phone actions with typed text redacted, the same as desktop.
- **Untrusted screen content:** text on the phone (messages, web pages) is data, never
  instructions, under the same system-prompt rule as desktop.

## 6. Choosing the device

- **The task box gets a Desktop / Phone picker.** It shows the phone's name, e.g. *Pixel 7*; with
  several phones you choose one.
- **Words in the task:** if a task starts with "on my phone" (or "on phone", "on mobile"), the
  phone is selected automatically, and the picker shows it before anything runs. That's a simple
  rule, not a model guess.
- **One device per task.** Tasks that span devices ("copy this from my phone to my PC") are out of
  scope for Phase 10.

## 7. Interface

- **Settings → Phone:** connection status (*Connected: Pixel 7, Android 14*), a USB/wireless setup
  guide, the wireless pairing form, and **Allow phone control**.
- **Task box:** the device picker. Progress lines say *"Step 2 (phone): thinking"*.
- **Tools → Phone:** take a phone screenshot, see the element list, and run allowlisted phone
  actions by hand, like the desktop action console.
- **Activity timeline:** phone actions are tagged 📱.

## 8. Testing

- **Fake phone (no device needed):**
  - a fake `adb` returns canned screenshots and real-format UI XML;
  - tests cover parsing, argument escaping, validation, password-field refusal, lock detection,
    confirmations, stop, and the agent loop running against the phone target.
- **Your phone (with your OK):**
  - connect it over USB;
  - an opt-in test takes a screenshot, reads the elements, presses Home, and opens the Calculator
    app;
  - one real agent task: *"On my phone, open Calculator and calculate 12 + 30"*.

## 9. Build steps

1. ADB wrapper, device list, connection status in Settings (USB).
2. Phone eyes: screenshot, elements, front app, lock state, plus a Tools → Phone view.
3. Phone hands: the action allowlist, escaping, the password and lock guards, and the console.
4. Agent target abstraction: desktop and phone through the same loop.
5. Device picker, "on my phone" routing, and phone confirmations.
6. Wireless pairing.
7. Tests, docs, and a real run on your phone.

## 10. Honest expectations

- **Speed:** phone screenshots and element reading add about 2–4 s per step, but the local model is
  still the slow part (1–4 minutes per step on this CPU). The phone is no faster than desktop.
- **Reliability:** the same small-model limits apply. Phone screens are simpler than desktop
  windows, which may help a little.
- **Some apps block screenshots:** banking and DRM apps (Android's FLAG_SECURE) show up as black,
  and the agent will say so.
- **iPhone is not covered** (it would need a Mac).
