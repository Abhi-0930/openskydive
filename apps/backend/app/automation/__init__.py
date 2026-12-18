import sys

# Must run before comtypes/pywinauto are first imported. In the default single-threaded apartment,
# UIA calls from the automation thread wait on the main thread's message pump, which the asyncio
# loop never runs: they deadlock. Multithreaded apartment needs no pump (and is what UIA prefers).
sys.coinit_flags = 0  # type: ignore[attr-defined]  # COINIT_MULTITHREADED
