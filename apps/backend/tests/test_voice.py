import os
import threading
import time
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from fastapi.testclient import TestClient

from app.voice.service import (
    SAMPLE_RATE,
    Recorder,
    Speaker,
    Transcriber,
    VoiceError,
    resample,
)
from tests.test_screen import msg
from tests.test_vision import until
from tests.test_ws import connect_authenticated

VOICE_DIR = Path(__file__).resolve().parents[1] / "data" / "voice"
PIPER = VOICE_DIR / "piper" / "en_US-lessac-medium.onnx"
have_models = pytest.mark.skipif(not PIPER.exists(), reason="speech models not downloaded")
REAL_INPUT = os.environ.get("OPENSKYDIVE_TEST_REAL_INPUT") == "1"


def test_resample_keeps_duration() -> None:
    one_second = np.sin(np.linspace(0, 440 * 2 * np.pi, 22050)).astype(np.float32)
    out = resample(one_second, 22050, SAMPLE_RATE)
    assert out.dtype == np.float32 and out.size == SAMPLE_RATE
    assert resample(np.zeros(0, np.float32), 48000, SAMPLE_RATE).size == 0


@pytest.fixture(scope="module")
def spoken_task() -> np.ndarray:
    """A spoken task sentence, made by Piper, at Whisper's 16 kHz."""
    audio, rate = Speaker(PIPER).synthesize("Open the calculator and add twelve and thirty.")
    return resample(audio.astype(np.float32) / 32768, rate, SAMPLE_RATE)


@have_models
def test_speech_round_trip(spoken_task: np.ndarray) -> None:
    t = Transcriber("base.en", VOICE_DIR / "whisper", "en").transcribe(spoken_task)
    words = t.text.lower()
    assert "calculator" in words and ("12" in words or "twelve" in words), t.text
    assert t.language == "en" and 1000 < t.audio_ms < 10000


def test_missing_voice_model_is_a_clear_error(tmp_path: Path) -> None:
    with pytest.raises(VoiceError, match="Voice model not found"):
        Speaker(tmp_path / "nope.onnx", auto_download=False).synthesize("hi")


# --- over the WebSocket, with the microphone and speakers replaced ----------------------------


class FakeRecorder:
    def __init__(self, audio: np.ndarray) -> None:
        self.audio, self.active, self.truncated = audio, False, False

    def start(self, device: int | None) -> None:
        if self.active:
            raise VoiceError("Already listening")
        self.active = True

    def stop(self) -> np.ndarray:
        self.active = False
        return self.audio


class SilentPlayback:
    """Stands in for sounddevice playback: 'plays' until stopped or 5 s pass."""

    def __init__(self, speaker: Speaker) -> None:
        self.speaker, self.stopped = speaker, threading.Event()
        speaker.play = self.play  # type: ignore[method-assign]
        speaker.stop = self.stop  # type: ignore[method-assign]

    def play(self, audio: Any, rate: int, device: int | None) -> None:
        self.stopped.wait(5)
        self.speaker.speaking = False

    def stop(self) -> None:
        self.stopped.set()


def test_devices_list(client: TestClient) -> None:
    with connect_authenticated(client) as ws:
        ws.send_json(msg("voice.devices.list"))
        p = ws.receive_json()["payload"]
        assert set(p) == {"inputs", "outputs", "default_input", "default_output"}


@have_models
def test_push_to_talk_transcribes(client: TestClient, spoken_task: np.ndarray) -> None:
    client.app.state.recorder = FakeRecorder(spoken_task)  # type: ignore[attr-defined]
    with connect_authenticated(client) as ws:
        ws.send_json(msg("voice.listen.stop", id_="early"))
        assert ws.receive_json()["payload"] == {
            "code": "voice_error",
            "message": "Not listening",
            "reply_to": "early",
        }
        ws.send_json(msg("voice.listen.start", {"device": None}))
        assert ws.receive_json()["payload"] == {"listening": True, "speaking": False}
        ws.send_json(msg("voice.listen.stop"))
        assert ws.receive_json()["payload"]["listening"] is False
        t = until(ws, lambda m: m["type"] == "voice.transcript")["payload"]
        assert "calculator" in t["text"].lower() and t["truncated"] is False


@have_models
def test_speaking_and_barge_in(client: TestClient, spoken_task: np.ndarray) -> None:
    state = client.app.state  # type: ignore[attr-defined]
    playback = SilentPlayback(state.speaker)
    state.recorder = FakeRecorder(spoken_task)
    with connect_authenticated(client) as ws:
        ws.send_json(msg("voice.speak", {"text": "Calculator is open.", "device": None}))
        assert until(ws, lambda m: m["type"] == "voice.state")["payload"]["speaking"] is True
        ws.send_json(msg("voice.listen.start", {"device": None}))  # talking interrupts it
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline and not playback.stopped.is_set():
            time.sleep(0.01)
        assert playback.stopped.is_set()
        states: list[dict[str, Any]] = []
        while len(states) < 2:
            states.append(until(ws, lambda m: m["type"] == "voice.state")["payload"])
        assert {"listening": True, "speaking": False} in states


@have_models
def test_stop_speaking(client: TestClient) -> None:
    playback = SilentPlayback(client.app.state.speaker)  # type: ignore[attr-defined]
    with connect_authenticated(client) as ws:
        ws.send_json(msg("voice.speak", {"text": "This is a long reply.", "device": None}))
        assert until(ws, lambda m: m["type"] == "voice.state")["payload"]["speaking"] is True
        ws.send_json(msg("voice.stop_speaking"))
        assert until(ws, lambda m: m["type"] == "voice.state")["payload"]["speaking"] is False
        assert playback.stopped.is_set()


@pytest.mark.skipif(
    not REAL_INPUT, reason="opens the microphone; set OPENSKYDIVE_TEST_REAL_INPUT=1"
)
def test_real_microphone_records() -> None:
    rec = Recorder()
    rec.start(None)
    time.sleep(0.5)
    audio = rec.stop()
    assert audio.dtype == np.float32 and 0.3 * SAMPLE_RATE < audio.size < 1.0 * SAMPLE_RATE
    assert not rec.active
