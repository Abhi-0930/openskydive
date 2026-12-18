"""Thin wrapper around Google's `adb` tool. Every call uses a fixed argument list, never a shell
string on the PC side; text that reaches the phone's shell is quoted by the caller (device.py).
"""

import re
import shutil
import subprocess
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

Runner = Callable[..., subprocess.CompletedProcess[bytes]]
INSTALL_HINT = "Install it with: winget install Google.PlatformTools"


class AdbError(Exception):
    """adb is missing, the phone is not reachable, or a command failed (message is user-facing)."""


@dataclass(frozen=True)
class PhoneInfo:
    serial: str
    state: str  # "device" (ready), "unauthorized" (tap Allow on the phone), "offline"
    model: str


class Adb:
    def __init__(self, path: str = "adb", runner: Runner | None = None) -> None:
        self._path = path
        self._runner: Runner = runner or subprocess.run  # injected in tests

    def run(self, args: list[str], serial: str | None = None, timeout: float = 15) -> bytes:
        exe = shutil.which(self._path) if self._runner is subprocess.run else self._path
        if exe is None:
            raise AdbError(f"ADB was not found. {INSTALL_HINT}")
        argv = [exe, *(["-s", serial] if serial else []), *args]
        try:
            res = self._runner(argv, capture_output=True, timeout=timeout, **_no_window())
        except subprocess.TimeoutExpired:
            raise AdbError(f"The phone did not answer within {timeout:.0f} s") from None
        if res.returncode != 0:
            message = (res.stderr or res.stdout).decode(errors="replace").strip()
            raise AdbError(
                message.splitlines()[-1] if message else f"adb failed ({res.returncode})"
            )
        return res.stdout

    def devices(self) -> list[PhoneInfo]:
        out = self.run(["devices", "-l"]).decode(errors="replace")
        phones = []
        for line in out.splitlines()[1:]:
            parts = line.split()
            if len(parts) < 2:
                continue
            model = re.search(r"\bmodel:(\S+)", line)
            phones.append(
                PhoneInfo(parts[0], parts[1], model.group(1).replace("_", " ") if model else "")
            )
        return phones

    def pair(self, host: str, port: int, code: str) -> str:
        return self.run(["pair", f"{host}:{port}", code], timeout=20).decode(errors="replace")

    def connect(self, host: str, port: int) -> str:
        out = self.run(["connect", f"{host}:{port}"], timeout=20).decode(errors="replace")
        if "connected" not in out or "cannot" in out or "failed" in out:
            raise AdbError(out.strip() or "Could not connect")
        return out


def _no_window() -> dict[str, Any]:
    """Keep adb from flashing a console window when the backend runs without one."""
    return {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0)}
