"""App-wide permission flags (in memory, never persisted) and their broadcast to all sessions."""

import logging
from typing import Any

from app.schemas.messages import PermissionState, PermissionStatePayload

log = logging.getLogger(__name__)


CLOUD_CONSENT = "Allow sending screenshots to the cloud model (Settings) first"


def cloud_blocked(state: Any) -> bool:
    """True when the selected model runs in the cloud and the user has not consented to that."""
    is_cloud = getattr(state.models, "is_cloud", lambda _model: False)
    return bool(is_cloud(state.vision_model)) and not state.cloud_allowed


def permission_state(state: Any) -> PermissionState:
    return PermissionState(
        payload=PermissionStatePayload(
            screen_capture=state.screen_capture_allowed,
            automation=state.automation_allowed,
            phone=state.phone_allowed,
            cloud=state.cloud_allowed,
        )
    )


async def broadcast(state: Any) -> None:
    """Tell every connected session, so e.g. a stop from the global shortcut unticks the UI."""
    msg = permission_state(state)
    for send in list(state.sessions):
        try:
            await send(msg)
        except Exception:  # socket closing; its session removes itself
            log.debug("Could not deliver permission state to a closing session")
