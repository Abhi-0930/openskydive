import platform
import time

from fastapi import APIRouter, Request
from pydantic import BaseModel

from app import __version__
from app.schemas.messages import PROTOCOL_VERSION

router = APIRouter()


class Health(BaseModel):
    status: str
    version: str
    protocol_version: int
    uptime_s: float
    python: str


@router.get("/health")
def health(request: Request) -> Health:
    return Health(
        status="ok",
        version=__version__,
        protocol_version=PROTOCOL_VERSION,
        uptime_s=round(time.monotonic() - request.app.state.started_at, 3),
        python=platform.python_version(),
    )
