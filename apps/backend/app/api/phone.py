"""Phone connection, screenshots and the phone action console for one WebSocket session."""

import asyncio
import base64
import logging
from typing import Any

from app.agent.targets import _downscale
from app.android.adb import Adb, AdbError
from app.android.device import AndroidPhone, PhoneUnavailable
from app.android.executor import PhoneExecutor
from app.api.screen import Send
from app.automation.actions import ActionStatus
from app.schemas.messages import (
    ActionDone,
    ActionDonePayload,
    ActionResult,
    ActionResultPayload,
    ErrorCode,
    ErrorPayload,
    PhoneActionRun,
    PhoneDevice,
    PhoneDevices,
    PhoneDevicesPayload,
    PhoneElement,
    PhoneFrame,
    PhoneFramePayload,
    PhonePairPayload,
    ServerError,
)

log = logging.getLogger(__name__)


def phone_executor(state: Any, serial: str) -> PhoneExecutor:
    """One executor per phone, app-wide, sharing the desktop's emergency stop."""
    executors: dict[str, PhoneExecutor] = state.phone_executors
    if serial not in executors:
        executors[serial] = PhoneExecutor(
            AndroidPhone(state.adb, serial),
            state.executor.stop_event,
            allowed=lambda: bool(state.phone_allowed),
        )
    return executors[serial]


async def ready_phone(state: Any, serial: str) -> tuple[str, PhoneExecutor]:
    """Return (display name, executor) for a connected, authorized phone, or raise AdbError."""
    adb: Adb = state.adb
    phones = {p.serial: p for p in await asyncio.to_thread(adb.devices)}
    info = phones.get(serial)
    if info is None:
        raise AdbError(f"Phone {serial} is not connected")
    if info.state == "unauthorized":
        raise AdbError("Tap 'Allow USB debugging' on the phone, then try again")
    if info.state != "device":
        raise AdbError(f"Phone {serial} is {info.state}")
    return info.model or serial, phone_executor(state, serial)


class PhoneSession:
    def __init__(self, send: Send, app_state: Any) -> None:
        self._send = send
        self._state = app_state

    async def send_devices(self) -> None:
        try:
            phones = await asyncio.to_thread(self._state.adb.devices)
        except AdbError as e:
            payload = PhoneDevicesPayload(available=False, error=str(e), devices=[])
        else:
            devices = [PhoneDevice(serial=p.serial, state=p.state, model=p.model) for p in phones]
            payload = PhoneDevicesPayload(available=True, devices=devices)
        await self._send(PhoneDevices(payload=payload))

    async def pair(self, p: PhonePairPayload, reply_to: str) -> None:
        adb: Adb = self._state.adb
        try:
            await asyncio.to_thread(adb.pair, p.host, p.pair_port, p.code)
            await asyncio.to_thread(adb.connect, p.host, p.connect_port)
        except AdbError as e:
            await self._error("phone_error", f"Pairing failed: {e}", reply_to)
        log.info("Wireless pairing attempted")  # host and code are not logged
        await self.send_devices()

    async def capture(self, serial: str, reply_to: str) -> None:
        if not self._state.phone_allowed:
            await self._error("permission_denied", "Phone control is not allowed", reply_to)
            return
        try:
            _, executor = await ready_phone(self._state, serial)
            phone = executor.phone
            await asyncio.to_thread(phone.check_usable)
            png = await asyncio.to_thread(phone.screenshot_png)
            elements = await asyncio.to_thread(phone.elements_or_none) or []
            front = await asyncio.to_thread(phone.front_app)
        except (AdbError, PhoneUnavailable) as e:
            await self._error("phone_error", str(e), reply_to)
            return
        executor.elements = elements  # the console can tap {"element_id": n} from this list
        jpeg, (w, h) = _downscale(png, 1280)
        await self._send(
            PhoneFrame(
                payload=PhoneFramePayload(
                    serial=serial,
                    width=w,
                    height=h,
                    data=base64.b64encode(jpeg).decode("ascii"),
                    front_app=front,
                    elements=[PhoneElement(**e.summary()) for e in elements],
                )
            )
        )

    async def run_batch(self, msg: PhoneActionRun) -> None:
        if not self._state.phone_allowed:
            await self._error("permission_denied", "Phone control is not allowed", msg.id)
            return
        try:
            _, executor = await ready_phone(self._state, msg.payload.serial)
        except AdbError as e:
            await self._error("phone_error", str(e), msg.id)
            return
        status: ActionStatus = "succeeded"
        for i, action in enumerate(msg.payload.actions):
            record = await executor.run(action, f"{msg.id}:{i}")
            await self._send(
                ActionResult(payload=ActionResultPayload(batch_id=msg.id, record=record))
            )
            if record.status != "succeeded":
                status = record.status
                break
        await self._send(ActionDone(payload=ActionDonePayload(batch_id=msg.id, status=status)))

    async def _error(self, code: ErrorCode, message: str, reply_to: str) -> None:
        await self._send(
            ServerError(payload=ErrorPayload(code=code, message=message, reply_to=reply_to))
        )
