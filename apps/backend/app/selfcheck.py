"""`openskydive-backend --self-check`: exercise every native dependency and report.

Used to verify a packaged build and to troubleshoot an installation. Reads the screen once and
lists windows (nothing is saved), launches Edge headless, synthesizes and transcribes a phrase.
"""

import time
from collections.abc import Callable
from typing import Any

from app.config import Settings

Check = tuple[str, bool, str, int]


def _run(name: str, fn: Callable[[], str]) -> Check:
    t0 = time.monotonic()
    try:
        detail, ok = fn(), True
    except Exception as e:  # report every failure, keep checking the rest
        detail, ok = f"{type(e).__name__}: {e}"[:200], False
    return name, ok, detail, round((time.monotonic() - t0) * 1000)


def run_checks(settings: Settings) -> list[Check]:
    import numpy as np

    from app.automation import desktop
    from app.perception.capture import capture
    from app.voice.service import SAMPLE_RATE, Speaker, Transcriber, resample

    spoken: dict[str, Any] = {}

    def screen() -> str:
        f = capture(1, 320, 60)
        return f"{f.monitor.width}x{f.monitor.height} display"

    def windows() -> str:
        return f"{len(desktop.list_windows()['windows'])} windows via UI Automation"

    def browser() -> str:
        from playwright.sync_api import sync_playwright

        with sync_playwright() as p:
            b = p.chromium.launch(channel="msedge", headless=True)
            version = b.version
            b.close()
        return f"Edge {version}"

    def speech() -> str:
        voice = settings.voice_data_dir / "piper" / f"{settings.piper_voice}.onnx"
        audio, rate = Speaker(voice).synthesize("Open the calculator.")
        spoken["audio"] = resample(audio.astype(np.float32) / 32768, rate, SAMPLE_RATE)
        return f"{audio.size / rate:.1f} s of speech"

    def transcription() -> str:
        t = Transcriber(
            settings.whisper_model, settings.voice_data_dir / "whisper", settings.whisper_language
        )
        text = t.transcribe(spoken["audio"]).text
        if "calculator" not in text.lower():
            raise RuntimeError(f"unexpected transcript {text!r}")
        return f"heard {text!r}"

    def ollama() -> str:
        import httpx2

        tags = httpx2.get(f"{settings.ollama_url}/api/tags", timeout=3).json()
        return f"{len(tags.get('models', []))} models installed"

    return [
        _run("screen capture", screen),
        _run("UI Automation", windows),
        _run("browser automation", browser),
        _run("speech synthesis", speech),
        _run("speech recognition", transcription),
        _run("Ollama (optional)", ollama),
    ]


def main() -> int:
    settings = Settings(auth_token="self-check-only-not-a-real-token")  # never served
    checks = run_checks(settings)
    for name, ok, detail, ms in checks:
        print(f"{'OK  ' if ok else 'FAIL'} {name:<20} {ms:>6} ms  {detail}")
    required_failed = [c for c in checks if not c[1] and "optional" not in c[0]]
    return 1 if required_failed else 0
