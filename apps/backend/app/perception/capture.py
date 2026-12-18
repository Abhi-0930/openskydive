"""Screen capture with mss. Frames stay in memory; nothing is written to disk."""

import io
import time
from dataclasses import dataclass

import mss
from PIL import Image


@dataclass(frozen=True)
class Monitor:
    index: int  # mss numbering: 0 = all monitors combined, 1.. = individual displays
    left: int  # virtual-desktop coordinates; can be negative on multi-monitor setups
    top: int
    width: int
    height: int


@dataclass(frozen=True)
class Frame:
    monitor: Monitor
    width: int  # encoded image size (after downscaling)
    height: int
    jpeg: bytes
    captured_at_ms: int


def list_monitors() -> list[Monitor]:
    with mss.MSS() as sct:
        return [
            Monitor(i, m["left"], m["top"], m["width"], m["height"])
            for i, m in enumerate(sct.monitors)
        ]


def capture(monitor_index: int, max_width: int, quality: int) -> Frame:
    """Grab one monitor, downscale to max_width (keeping aspect ratio), encode as JPEG."""
    with mss.MSS() as sct:  # mss handles are not thread-safe; one per call
        if not 0 <= monitor_index < len(sct.monitors):
            raise IndexError(f"No monitor {monitor_index}")
        m = sct.monitors[monitor_index]
        shot = sct.grab(m)
    captured_at_ms = int(time.time() * 1000)
    img = Image.frombytes("RGB", shot.size, shot.rgb)
    if img.width > max_width:
        img = img.resize(
            (max_width, round(img.height * max_width / img.width)), Image.Resampling.BILINEAR
        )
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=quality)
    monitor = Monitor(monitor_index, m["left"], m["top"], m["width"], m["height"])
    return Frame(monitor, img.width, img.height, buf.getvalue(), captured_at_ms)
