"""Push-to-talk and spoken replies for one WebSocket session. Audio devices are app-wide."""

import asyncio
import logging
from typing import Any

from app.api.screen import Send
from app.schemas.messages import (
    ErrorCode,
    ErrorPayload,
    ServerError,
    VoiceDevices,
    VoiceDevicesPayload,
    VoiceListenStart,
    VoiceSpeak,
    VoiceState,
    VoiceStatePayload,
    VoiceTranscript,
    VoiceTranscriptPayload,
)
from app.voice.service import Recorder, Speaker, Transcriber, VoiceError, list_devices

log = logging.getLogger(__name__)


class VoiceSession:
    def __init__(self, send: Send, app_state: Any) -> None:
        self._send = send
        self._recorder: Recorder = app_state.recorder
        self._transcriber: Transcriber = app_state.transcriber
        self._speaker: Speaker = app_state.speaker
        self._listening_here = False  # this session holds the microphone
        self._speech: asyncio.Task[None] | None = None

    async def send_devices(self) -> None:
        devices = await asyncio.to_thread(list_devices)
        await self._send(VoiceDevices(payload=VoiceDevicesPayload(**devices)))

    async def listen_start(self, msg: VoiceListenStart) -> None:
        self._speaker.stop()  # talking over the assistant interrupts it
        try:
            await asyncio.to_thread(self._recorder.start, msg.payload.device)
        except VoiceError as e:
            await self._error(str(e), msg.id)
            return
        self._listening_here = True
        log.info("Listening (push-to-talk)")
        await self._state()

    async def listen_stop(self, msg_id: str) -> None:
        if not self._listening_here:
            await self._error("Not listening", msg_id)
            return
        self._listening_here = False
        try:
            audio = await asyncio.to_thread(self._recorder.stop)
            await self._state()
            result = await asyncio.to_thread(
                self._transcriber.transcribe, audio, self._recorder.truncated
            )
        except VoiceError as e:
            await self._error(str(e), msg_id)
            return
        # Never log what was said; length and timings only.
        log.info(
            "Transcribed %d ms of audio in %d ms (%d chars)",
            result.audio_ms, result.transcribe_ms, len(result.text),
        )  # fmt: skip
        await self._send(
            VoiceTranscript(
                payload=VoiceTranscriptPayload(
                    text=result.text,
                    language=result.language,
                    audio_ms=result.audio_ms,
                    transcribe_ms=result.transcribe_ms,
                    truncated=result.truncated,
                )
            )
        )

    async def speak(self, msg: VoiceSpeak) -> None:
        self.stop_speaking()
        self._speech = asyncio.create_task(self._speak(msg))

    async def _speak(self, msg: VoiceSpeak) -> None:
        try:
            audio, rate = await asyncio.to_thread(self._speaker.synthesize, msg.payload.text)
            self._speaker.begin()
            await self._state()
            await asyncio.to_thread(self._speaker.play, audio, rate, msg.payload.device)
        except VoiceError as e:
            await self._error(str(e), msg.id)
        except Exception as e:  # PortAudio errors (device unplugged...)
            log.exception("Speech playback failed")
            await self._error(f"Playback failed: {e}", msg.id)
        await self._state()

    def stop_speaking(self) -> None:
        self._speaker.stop()

    def close(self) -> None:
        if self._listening_here:  # never leave the microphone open
            self._recorder.stop()
        self._speaker.stop()
        if self._speech:
            self._speech.cancel()

    async def _state(self) -> None:
        await self._send(
            VoiceState(
                payload=VoiceStatePayload(
                    listening=self._recorder.active, speaking=self._speaker.speaking
                )
            )
        )

    async def _error(self, message: str, reply_to: str) -> None:
        code: ErrorCode = "voice_error"
        await self._send(
            ServerError(payload=ErrorPayload(code=code, message=message, reply_to=reply_to))
        )
