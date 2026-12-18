import os
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def test_backend_serves_health_and_exits_when_stdin_closes(tmp_path: Path) -> None:
    port = _free_port()
    env = {
        **os.environ,
        "OPENSKYDIVE_PORT": str(port),
        "OPENSKYDIVE_AUTH_TOKEN": "process-test-token-123456",
        "OPENSKYDIVE_EXIT_ON_STDIN_EOF": "1",
        "OPENSKYDIVE_LOG_DIR": str(tmp_path),
    }
    proc = subprocess.Popen(
        [sys.executable, "-m", "app.main"],
        cwd=BACKEND_DIR,
        env=env,
        stdin=subprocess.PIPE,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        deadline = time.monotonic() + 20
        while True:
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=1) as r:
                    assert r.status == 200
                    break
            except OSError:
                assert proc.poll() is None, "backend exited during startup"
                assert time.monotonic() < deadline, "backend never became healthy"
                time.sleep(0.2)

        assert proc.stdin is not None
        proc.stdin.close()  # simulates the desktop app dying
        assert proc.wait(timeout=10) == 0
        assert (tmp_path / "backend.log").exists()
    finally:
        if proc.poll() is None:
            proc.kill()
