"""Runs phone actions one at a time per phone, with stop, password guard and audit log."""

import asyncio
import logging
import threading
import time
from collections.abc import Callable
from typing import Any

from app.android.actions import (
    PhoneAction,
    PhoneLongPress,
    PhoneOpenApp,
    PhonePressKey,
    PhoneSwipe,
    PhoneTap,
    PhoneTypeText,
)
from app.android.adb import AdbError
from app.android.device import AndroidPhone, Element, PhoneUnavailable
from app.automation.actions import ActionRecord, ElementTarget, Point, Risk, Wait
from app.automation.executor import audit_args

log = logging.getLogger(__name__)
audit = logging.getLogger("openskydive.audit")

RISK: dict[str, Risk] = {"open_app": "launch", "wait": "read"}


class PhoneExecutor:
    def __init__(
        self,
        phone: AndroidPhone,
        stop_event: threading.Event,
        allowed: Callable[[], bool] = lambda: True,
    ) -> None:
        self.phone = phone
        self.stop_event = stop_event  # shared with the desktop executor: one Stop stops all
        self._allowed = allowed  # phone permission; revoking it stops only the phone
        self.elements: list[Element] = []  # from the latest observation, for element_id targets
        self._lock = asyncio.Lock()

    def _stop_requested(self) -> bool:
        return self.stop_event.is_set() or not self._allowed()

    async def run(self, action: PhoneAction, action_id: str) -> ActionRecord:
        started_ms, t0 = int(time.time() * 1000), time.monotonic()
        result: dict[str, Any] | None = None
        error: str | None = None
        status = "succeeded"
        async with self._lock:
            try:
                if self._stop_requested():
                    status, error = "stopped", "Stopped by the user"
                elif isinstance(action, Wait):
                    await self._wait(action.seconds)
                    result = {"waited_s": action.seconds}
                else:
                    result = await asyncio.to_thread(self._dispatch, action)
            except _Stopped:
                status, error = "stopped", "Stopped by the user"
            except (AdbError, PhoneUnavailable) as e:
                status, error = "failed", str(e)
            except Exception as e:
                log.exception("Phone action %s crashed", action.type)
                status, error = "failed", f"{type(e).__name__}: {e}"[:300]
        record = ActionRecord(
            id=action_id,
            type=f"phone.{action.type}",
            risk=RISK.get(action.type, "input"),
            status=status,
            started_at=started_ms,
            duration_ms=round((time.monotonic() - t0) * 1000),
            result=result,
            error=error,
        )
        audit.info(
            "phone action id=%s device=%s type=%s risk=%s status=%s ms=%d args=%s error=%s",
            record.id, self.phone.serial, action.type, record.risk, record.status,
            record.duration_ms, audit_args(action), error,  # type: ignore[arg-type]
        )  # fmt: skip
        return record

    async def _wait(self, seconds: float) -> None:
        deadline = time.monotonic() + seconds
        while (left := deadline - time.monotonic()) > 0:
            if self._stop_requested():
                raise _Stopped
            await asyncio.sleep(min(left, 0.1))

    def _point(self, target: Point | ElementTarget) -> tuple[int, int]:
        if isinstance(target, Point):
            return target.x, target.y
        if target.element_id >= len(self.elements):
            raise AdbError(f"No element {target.element_id}; look at the phone screen first")
        return self.elements[target.element_id].center

    def _dispatch(self, a: PhoneAction) -> dict[str, Any]:
        p = self.phone
        match a:
            case PhoneTap():
                x, y = self._point(a.target)
                p.tap(x, y)
                return {"tapped": [x, y]}
            case PhoneLongPress():
                x, y = self._point(a.target)
                p.long_press(x, y)
                return {"pressed": [x, y]}
            case PhoneSwipe():
                w, h = p.screen_size()
                cx, cy, dx, dy = w // 2, h // 2, w * 3 // 10, h * 3 // 10
                start, end = {
                    "up": ((cx, cy + dy), (cx, cy - dy)),
                    "down": ((cx, cy - dy), (cx, cy + dy)),
                    "left": ((cx + dx, cy), (cx - dx, cy)),
                    "right": ((cx - dx, cy), (cx + dx, cy)),
                }[a.direction]
                p.swipe(*start, *end)
                return {"swiped": a.direction}
            case PhoneTypeText():
                # Never type into a password field: read the screen fresh, check the focused field.
                if any(e.focused and e.password for e in p.elements()):
                    raise AdbError("That is a password field: please type it yourself")
                p.type_text(a.text)
                return {"typed_chars": len(a.text)}
            case PhonePressKey():
                p.press_key(a.key)
                return {"key": a.key}
            case PhoneOpenApp():
                p.open_app(a.package)
                return {"opened": a.package}
        raise AdbError(f"Unsupported phone action {a.type}")


class _Stopped(Exception):
    pass
