"""Local speech: microphone capture (sounddevice), speech-to-text (faster-whisper), text-to-speech
(Piper), playback with interruption. Audio stays in memory; nothing is saved or sent anywhere.
"""

import logging
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import sounddevice as sd

log = logging.getLogger(__name__)

SAMPLE_RATE = 16_000  # what Whisper expects
MAX_RECORD_S = 30


class VoiceError(Exception):
    """Shown to the user (missing model, no microphone, device busy...)."""


@dataclass(frozen=True)
class Transcript:
    text: str
    language: str
    audio_ms: int
    transcribe_ms: int
    truncated: bool


def list_devices() -> dict[str, Any]:
    devices = sd.query_devices()
    host_api = sd.default.hostapi  # one host API, otherwise each device appears 3-4 times
    entries = [(i, d) for i, d in enumerate(devices) if d["hostapi"] == host_api]
    default_in, default_out = sd.default.device
    return {
        "inputs": [{"index": i, "name": d["name"]} for i, d in entries if d["max_input_channels"]],
        "outputs": [
            {"index": i, "name": d["name"]} for i, d in entries if d["max_output_channels"]
        ],
        "default_input": default_in if default_in >= 0 else None,
        "default_output": default_out if default_out >= 0 else None,
    }


class Recorder:
    """Push-to-talk capture: start() on press, stop() on release returns 16 kHz mono float32."""

    def __init__(self) -> None:
        self._stream: sd.InputStream | None = None
        self._chunks: list[np.ndarray] = []
        self._frames = 0
        self._rate = SAMPLE_RATE
        self._lock = threading.Lock()
        self.truncated = False

    @property
    def active(self) -> bool:
        return self._stream is not None

    def start(self, device: int | None) -> None:
        if self._stream is not None:
            raise VoiceError("Already listening")
        self._chunks, self._frames, self.truncated = [], 0, False
        try:
            self._stream = self._open(device, SAMPLE_RATE)
        except sd.PortAudioError:
            # Some devices only run at their native rate; record at that and resample on stop.
            rate = int(sd.query_devices(device, "input")["default_samplerate"])
            try:
                self._stream = self._open(device, rate)
            except sd.PortAudioError as e:
                raise VoiceError(f"Could not open the microphone: {e}") from e
        self._stream.start()

    def _open(self, device: int | None, rate: int) -> sd.InputStream:
        self._rate = rate
        return sd.InputStream(
            samplerate=rate, channels=1, dtype="float32", device=device, callback=self._on_audio
        )

    def _on_audio(self, indata: np.ndarray, frames: int, _time: Any, _status: Any) -> None:
        with self._lock:  # runs on PortAudio's thread
            if self._frames >= MAX_RECORD_S * self._rate:
                self.truncated = True
                return
            self._chunks.append(indata[:, 0].copy())
            self._frames += frames

    def stop(self) -> np.ndarray:
        stream, self._stream = self._stream, None
        if stream is None:
            raise VoiceError("Not listening")
        stream.stop()
        stream.close()
        with self._lock:
            audio = np.concatenate(self._chunks) if self._chunks else np.zeros(0, np.float32)
            self._chunks = []
        return resample(audio, self._rate, SAMPLE_RATE)


def resample(audio: np.ndarray, src: int, dst: int) -> np.ndarray:
    if src == dst or audio.size == 0:
        return audio.astype(np.float32)
    n = round(audio.size * dst / src)
    resampled: np.ndarray = np.interp(
        np.linspace(0, audio.size - 1, n), np.arange(audio.size), audio
    )
    return resampled.astype(np.float32)


class Transcriber:
    def __init__(self, model_name: str, model_dir: Path, language: str | None) -> None:
        self._name, self._dir, self._language = model_name, model_dir, language
        self._model: Any = None
        self._lock = threading.Lock()

    def transcribe(self, audio: np.ndarray, truncated: bool = False) -> Transcript:
        t0 = time.monotonic()
        with self._lock:
            if self._model is None:  # loaded on first use, not at startup
                from faster_whisper import WhisperModel

                try:
                    self._model = WhisperModel(
                        self._name, device="cpu", compute_type="int8", download_root=str(self._dir)
                    )
                except Exception as e:
                    raise VoiceError(f"Could not load speech model {self._name!r}: {e}") from e
            segments, info = self._model.transcribe(
                audio, language=self._language, beam_size=1, vad_filter=True
            )
            text = " ".join(s.text.strip() for s in segments).strip()
        return Transcript(
            text=text,
            language=info.language,
            audio_ms=round(audio.size / SAMPLE_RATE * 1000),
            transcribe_ms=round((time.monotonic() - t0) * 1000),
            truncated=truncated,
        )


class Speaker:
    def __init__(self, voice_path: Path, auto_download: bool = True) -> None:
        self._path = voice_path
        self.auto_download = auto_download
        self._voice: Any = None
        self._lock = threading.Lock()
        self._cancelled = threading.Event()
        self.speaking = False

    def begin(self) -> None:
        """Call before play(): reports speaking at once, and forgets earlier stop() calls."""
        self._cancelled.clear()
        self.speaking = True

    def synthesize(self, text: str) -> tuple[np.ndarray, int]:
        with self._lock:
            if self._voice is None:
                if not self._path.exists():
                    self._download()
                from piper_tts import PiperVoice

                self._voice = PiperVoice.load(str(self._path))
            chunks = list(self._voice.synthesize(text))
        if not chunks:
            return np.zeros(0, np.int16), 22050
        return np.concatenate([c.audio_int16_array for c in chunks]), chunks[0].sample_rate

    def _download(self) -> None:
        """First use: fetch the voice (~60 MB) from the Piper voices repository."""
        if not self.auto_download:
            raise VoiceError(
                f"Voice model not found at {self._path}. See the README to download it."
            )
        from piper_tts.download_voices import download_voice

        log.info("Downloading speech voice %s (first use)", self._path.stem)
        self._path.parent.mkdir(parents=True, exist_ok=True)
        try:
            download_voice(self._path.stem, self._path.parent)
        except Exception as e:
            raise VoiceError(f"Could not download the voice {self._path.stem}: {e}") from e

    def play(self, audio: np.ndarray, rate: int, device: int | None) -> None:
        """Blocks until playback ends or stop() is called."""
        try:
            if self._cancelled.is_set():  # stopped between begin() and here
                return
            sd.play(audio, rate, device=device)
            sd.wait()
        finally:
            self.speaking = False

    def stop(self) -> None:
        self._cancelled.set()
        if self.speaking:
            sd.stop()  # interrupts play(); the input stream is separate and unaffected
