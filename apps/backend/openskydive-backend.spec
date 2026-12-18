# PyInstaller build for the standalone backend (no Python or uv needed on the user's machine).
# Build: uv run pyinstaller openskydive-backend.spec --noconfirm   -> dist/openskydive-backend/
from PyInstaller.utils.hooks import collect_all

datas, binaries, hiddenimports = [], [], []
# Packages that load code, DLLs or data files dynamically (models, drivers, COM, lazy imports).
for package in (
    "uvicorn",  # protocol/loop implementations are imported by name
    "anthropic",  # optional cloud model (lazy-loaded resources)
    "faster_whisper",  # bundled Silero VAD model
    "ctranslate2",  # native inference DLLs
    "onnxruntime",
    "piper_tts",  # espeak-ng data + native bridge
    "playwright",  # Node driver (it drives the installed Edge; no browsers are bundled)
    "pywinauto",
    "comtypes",
    "sounddevice",
    "_sounddevice_data",  # PortAudio DLL
):
    d, b, h = collect_all(package)
    datas += d
    binaries += b
    hiddenimports += h

a = Analysis(
    ["app/main.py"],
    pathex=["."],
    datas=datas,
    binaries=binaries,
    hiddenimports=hiddenimports,
    excludes=["tkinter", "pytest", "mypy", "ruff"],
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="openskydive-backend",
    console=True,  # the desktop app talks to it over stdin/stdout and hides the console
    upx=False,
)
coll = COLLECT(exe, a.binaries, a.datas, name="openskydive-backend", upx=False)
