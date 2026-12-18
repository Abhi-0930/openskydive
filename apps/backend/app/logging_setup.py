import logging
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path

_FORMAT = "%(asctime)s %(levelname)-7s %(name)s: %(message)s"


def configure_logging(level: str, log_dir: Path) -> Path:
    """Send all logs (ours and uvicorn's) to stderr and a rotating file. Returns the file path."""
    log_dir.mkdir(parents=True, exist_ok=True)
    log_file = log_dir / "backend.log"

    formatter = logging.Formatter(_FORMAT)
    console = logging.StreamHandler(sys.stderr)
    console.setFormatter(formatter)
    file = RotatingFileHandler(log_file, maxBytes=1_000_000, backupCount=3, encoding="utf-8")
    file.setFormatter(formatter)

    root = logging.getLogger()
    root.handlers[:] = [console, file]
    root.setLevel(level)
    # Every automation action, also in its own file. Typed text and full URLs are redacted upstream.
    audit_file = RotatingFileHandler(
        log_dir / "audit.log", maxBytes=1_000_000, backupCount=5, encoding="utf-8"
    )
    audit_file.setFormatter(formatter)
    audit = logging.getLogger("openskydive.audit")
    audit.handlers[:] = [audit_file]
    audit.setLevel(logging.INFO)
    for name in ("uvicorn", "uvicorn.error", "uvicorn.access"):
        uv_logger = logging.getLogger(name)
        uv_logger.handlers.clear()
        uv_logger.propagate = True
    return log_file
