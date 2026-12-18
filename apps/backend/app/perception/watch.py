"""Cheap screen-change detection: tiny greyscale thumbnails compared frame to frame.

Keeps perception independent of model inference: watching costs ~80 ms per look and never calls
the model. Used to tell the user when the screen changes, and by the agent to wait for the screen
to settle after acting instead of looking mid-animation.
"""

import asyncio
import io
import time

from PIL import Image, ImageChops, ImageStat

from app.perception.capture import capture

CHANGE_THRESHOLD = 2.0  # mean grey-level difference (0-255) on a 64x40 thumbnail


def thumbnail_of(jpeg: bytes) -> Image.Image:
    return Image.open(io.BytesIO(jpeg)).convert("L").resize((64, 40))


def grab_thumbnail(monitor: int = 1) -> Image.Image:
    return thumbnail_of(capture(monitor, 320, 60).jpeg)


def difference(a: Image.Image, b: Image.Image) -> float:
    return float(ImageStat.Stat(ImageChops.difference(a, b)).mean[0])


def changed(a: Image.Image, b: Image.Image) -> bool:
    return difference(a, b) > CHANGE_THRESHOLD


async def wait_until_settled(
    timeout_s: float = 3.0, interval_s: float = 0.25, monitor: int = 1
) -> float:
    """Return once two consecutive looks match (or at the timeout). Returns seconds waited."""
    t0 = time.monotonic()
    previous = await asyncio.to_thread(grab_thumbnail, monitor)
    while (elapsed := time.monotonic() - t0) < timeout_s:
        await asyncio.sleep(interval_s)
        current = await asyncio.to_thread(grab_thumbnail, monitor)
        if not changed(previous, current):
            return elapsed
        previous = current
    return timeout_s
