# Installing OpenSkydive (Windows)

## Requirements

- Windows 10 (version 2004 or later) or Windows 11, 64-bit. Only Windows 11 has been tested so far.
- About 1 GB of free disk space for the app, plus about 200 MB for speech models (downloaded on
  first use).
- 8 GB of RAM or more. Vision models need several GB of free memory.
- Microsoft Edge (included with Windows), used for browser automation.
- **Optional, but needed to ask about the screen and run tasks:** [Ollama](https://ollama.com/download)
  with a vision model.

## 1. Install the app

1. Download `OpenSkydive Setup <version>.exe` from the
   [Releases page](https://github.com/Abhi-0930/openskydive/releases).
2. Run it. The installer is not code-signed yet, so Windows SmartScreen may say *"Windows
   protected your PC"*. Click **More info**, then **Run anyway**, but only if you downloaded it from
   the Releases page above.
3. Choose where to install. Installation is per-user and doesn't need administrator rights.

OpenSkydive then starts. Its icon sits in the system tray. Closing the window hides it there, and
you quit from the tray icon's menu.

## 2. Install a vision model (for questions and tasks)

Install Ollama, then pull a small vision model:

```powershell
ollama pull qwen2.5vl:3b
```

In OpenSkydive, open **Settings → Model** and pick it.

On a laptop without a supported GPU, expect about 1 minute per question and 1–4 minutes per agent
step. A larger model (for example `qwen3-vl:4b`) chooses actions better but is slower without a GPU.

### Optional: the cloud model (Claude)

Without a GPU, local models take minutes per step. Claude from Anthropic answers in seconds and
handles multi-step tasks much better. It's paid per use on your Anthropic account, and
screenshots are sent to Anthropic when you use it.

1. Sign in once. The easiest way is Anthropic's `ant` CLI: run `ant auth login`. It opens a browser
   to sign in to the Claude Console (a separate account from claude.ai) and doesn't need an API
   key. Alternatively, create an API key in the Console and set it as the `ANTHROPIC_API_KEY`
   environment variable.
2. Restart OpenSkydive. In **Settings → Model**, pick `claude-opus-5-5 (cloud · Anthropic)` and
   turn on **Allow sending screenshots to the cloud model**. That consent resets every launch.

### Optional: Groq

Groq runs open models in the cloud, very fast, with a free plan (about 10 requests a minute and
100 a day, enough to try it; a task uses one request per step).

1. Create a key at [console.groq.com/keys](https://console.groq.com/keys). Never paste it into
   chats, issues or files.
2. Set it for your user in PowerShell, then restart OpenSkydive:

   ```powershell
   setx GROQ_API_KEY "your-key"
   ```

3. In **Settings → Model**, pick `qwen/qwen3.8-27b (cloud · Groq)` and turn on **Allow sending
   screenshots to the cloud model**.

## 3. First run

- **Permissions:** in **Settings**, turn on **Allow screen capture** and, if you want the agent to
  act, **Allow computer control**. They reset every time the app starts, on purpose.
- **Voice:** the first time you hold **Hold to talk** or a reply is spoken, the speech models
  (about 200 MB) download from Hugging Face. That needs an internet connection once. After that,
  speech is processed entirely on your computer.
- **Emergency stop:** **Ctrl+Alt+Esc** from anywhere, the **Stop** button, or moving the mouse into
  the top-left corner of the screen.

## 4. Connect an Android phone (optional)

1. Install Google's platform-tools once:
   ```powershell
   winget install Google.PlatformTools
   ```
2. On the phone, go to *Settings → About phone* and tap **Build number** 7 times. Then go to
   *Settings → System → Developer options* and turn on **USB debugging**.
3. Connect the USB cable and tap **Allow** on the phone. In OpenSkydive, open **Settings → Phone**
   and click **Refresh**.
4. Turn on **Allow phone control**. In the task box, pick the phone, or start the task with
   *"On my phone, …"*.

To connect over Wi-Fi (Android 11+), use **Settings → Phone → Connect over Wi-Fi** with the
details from *Developer options → Wireless debugging → Pair device with pairing code*.

The agent asks before opening apps or pressing Enter or Delete. It never types into password
fields and never unlocks the phone. Some apps (banking, DRM) block screenshots.

## Where things are stored

| What | Where |
|---|---|
| App | the folder you chose (default `%LOCALAPPDATA%\Programs\OpenSkydive`) |
| Logs, including the action audit log | `%APPDATA%\OpenSkydive\logs` |
| Speech models | `%APPDATA%\OpenSkydive\voice` |
| Preferences | Electron local storage under `%APPDATA%\OpenSkydive` |

Screenshots, recordings, conversation history and transcripts are never written to disk.

## Troubleshooting

Run the built-in self-check from the install folder:

```powershell
& "$env:LOCALAPPDATA\Programs\OpenSkydive\resources\backend\openskydive-backend.exe" --self-check
```

It tests screen capture, UI Automation, browser automation, speech synthesis, speech recognition
and Ollama, and prints `OK` or `FAIL` with the reason for each.

- **Ollama is not running:** start Ollama from the Start menu, then click **retry** in the app.
- **No microphone listed:** check *Settings → Privacy & security → Microphone* in Windows, and
  allow desktop apps to use it.
- **Clicks or typing do nothing in an app running as administrator:** Windows blocks input from
  normal apps into elevated ones. Run that app normally.

## Uninstall

Use *Settings → Apps → Installed apps → OpenSkydive → Uninstall*. Your logs and speech models in
`%APPDATA%\OpenSkydive` are kept. Delete that folder to remove them too.
