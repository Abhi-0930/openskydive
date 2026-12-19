"""Backend entry point. Run: uv run python -m app.main"""

import asyncio
import logging
import sys
import threading
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import uvicorn
from fastapi import FastAPI

from app import __version__
from app.android.adb import Adb
from app.api import automation, health, ws
from app.automation.executor import Executor
from app.config import Settings, _is_loopback
from app.logging_setup import configure_logging
from app.models.base import ModelProvider
from app.models.claude import ClaudeProvider, ModelRouter
from app.models.groq import GroqProvider
from app.models.ollama import OllamaProvider
from app.perception.windows import enable_dpi_awareness
from app.voice.service import Recorder, Speaker, Transcriber

log = logging.getLogger("openskydive")


def create_app(settings: Settings, models: ModelProvider | None = None) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        yield
        if hasattr(app.state.models, "aclose"):
            await app.state.models.aclose()
        await app.state.executor.close()

    app = FastAPI(
        title="OpenSkydive", version=__version__, docs_url=None, redoc_url=None, lifespan=lifespan
    )
    app.state.settings = settings
    app.state.started_at = time.monotonic()
    app.state.screen_capture_allowed = False  # explicit user grant required, never persisted
    app.state.models = models or ModelRouter(
        OllamaProvider(settings.ollama_url),
        [
            *([ClaudeProvider(settings.cloud_model)] if settings.cloud_model else []),
            *([GroqProvider(settings.groq_model)] if settings.groq_model else []),
        ],
    )
    app.state.cloud_allowed = False  # explicit user grant required, never persisted
    app.state.vision_model = settings.vision_model
    app.state.automation_allowed = False  # explicit user grant required, never persisted
    app.state.executor = Executor(settings.browser_headless)
    app.state.automation_lock = asyncio.Lock()
    app.state.sessions = set()
    app.state.phone_allowed = False  # explicit user grant required, never persisted
    app.state.adb = Adb(settings.adb_path)
    app.state.phone_executors = {}
    voice_dir = settings.voice_data_dir
    app.state.recorder = Recorder()
    app.state.transcriber = Transcriber(
        settings.whisper_model, voice_dir / "whisper", settings.whisper_language
    )
    app.state.speaker = Speaker(voice_dir / "piper" / f"{settings.piper_voice}.onnx")
    app.include_router(health.router)
    app.include_router(ws.router)
    app.include_router(automation.router)
    return app


def _exit_when_stdin_closes(server: uvicorn.Server) -> None:
    """The desktop app holds our stdin pipe; EOF means it died, so shut down (no orphan)."""

    def watch() -> None:
        while sys.stdin.buffer.read(1024):
            pass
        log.info("Parent process gone (stdin closed); shutting down")
        server.should_exit = True

    threading.Thread(target=watch, name="stdin-watchdog", daemon=True).start()


def main() -> None:
    settings = Settings()
    enable_dpi_awareness()
    log_file = configure_logging(settings.log_level, settings.log_dir)
    if not _is_loopback(settings.host):
        log.warning(
            "Binding to non-loopback address %s: backend is reachable from the network",
            settings.host,
        )
    log.info(
        "OpenSkydive backend %s starting on %s:%d (logs: %s)",
        __version__,
        settings.host,
        settings.port,
        log_file,
    )

    config = uvicorn.Config(
        create_app(settings),
        host=settings.host,
        port=settings.port,
        log_config=None,  # keep our logging setup
        ws_ping_interval=20,  # protocol-level pings drop dead clients server-side
        ws_ping_timeout=20,
    )
    server = uvicorn.Server(config)
    if settings.exit_on_stdin_eof:
        _exit_when_stdin_closes(server)
    server.run()


if __name__ == "__main__":
    if "--self-check" in sys.argv:
        from app.selfcheck import main as self_check

        sys.exit(self_check())
    main()
