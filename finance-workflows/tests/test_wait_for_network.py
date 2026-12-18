"""wait_for_network.sh and the launchd drivers that must call it first."""
import os
import shutil
import socket
import subprocess
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "wait_for_network.sh"


class _NotFound(BaseHTTPRequestHandler):
    # The real endpoint's root answers 404 — that still means "online".
    def do_GET(self):
        self.send_response(404)
        self.end_headers()

    def log_message(self, *args):
        pass


def _free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _serve(port):
    srv = HTTPServer(("127.0.0.1", port), _NotFound)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def _env(port, **extra):
    return {**os.environ, "FW_NET_CHECK_URL": f"http://127.0.0.1:{port}/",
            "FW_NET_CHECK_INTERVAL": "1", "no_proxy": "*", **extra}


def test_online_returns_at_once_and_stays_quiet():
    port = _free_port()
    srv = _serve(port)
    try:
        r = subprocess.run(["bash", str(SCRIPT)], env=_env(port),
                           capture_output=True, text=True, timeout=10)
    finally:
        srv.shutdown()
    assert r.returncode == 0
    assert r.stdout == ""


def test_offline_waits_until_network_is_back():
    port = _free_port()
    p = subprocess.Popen(["bash", str(SCRIPT)], env=_env(port),
                         stdout=subprocess.PIPE, text=True)
    try:
        time.sleep(1.5)
        assert p.poll() is None, "must still be waiting while offline"
        srv = _serve(port)
        try:
            out, _ = p.communicate(timeout=10)
        finally:
            srv.shutdown()
    finally:
        p.kill()
    assert p.returncode == 0
    assert "offline" in out and "back online" in out


def test_gives_up_when_the_day_ends(tmp_path):
    fake = tmp_path / "date"
    fake.write_text(
        "#!/bin/sh\n"
        f'if [ -e "{tmp_path}/seen" ]; then echo 2026-01-02; '
        f'else : > "{tmp_path}/seen"; echo 2026-01-01; fi\n')
    fake.chmod(0o755)
    env = _env(_free_port(), PATH=f"{tmp_path}:{os.environ['PATH']}")
    r = subprocess.run(["bash", str(SCRIPT)], env=env,
                       capture_output=True, text=True, timeout=10)
    assert r.returncode == 6
    assert "giving up" in r.stderr


DRIVERS = [("scripts/morning_briefing.sh", []),
           ("scripts/crypto_daily.sh", []),
           ("cron.example.sh", ["us-macro"])]


@pytest.mark.parametrize("driver,args", DRIVERS)
def test_driver_does_nothing_until_network_wait_succeeds(tmp_path, driver, args):
    """Run a copy of each driver with a stub waiter that fails: no Python step
    may run. With a waiter that succeeds, the Python steps run."""
    (tmp_path / "scripts").mkdir()
    shutil.copy(ROOT / driver, tmp_path / driver)
    ran = tmp_path / "python-ran"
    py = tmp_path / "mcp" / ".venv" / "bin" / "python"
    py.parent.mkdir(parents=True)
    # Also create any --output file so the drivers' non-empty check passes.
    py.write_text(
        "#!/bin/sh\n"
        f'echo "$@" >> "{ran}"\n'
        'while [ $# -gt 0 ]; do case "$1" in --output|--out) echo {} > "$2";; '
        'esac; shift; done\n')
    py.chmod(0o755)
    waiter = tmp_path / "scripts" / "wait_for_network.sh"

    waiter.write_text("exit 6\n")
    r = subprocess.run(["bash", str(tmp_path / driver), *args],
                       capture_output=True, text=True, timeout=20)
    assert r.returncode == 6
    assert not ran.exists()

    waiter.write_text("exit 0\n")
    r = subprocess.run(["bash", str(tmp_path / driver), *args],
                       capture_output=True, text=True, timeout=20)
    assert r.returncode == 0, r.stderr
    assert "run-workflow.py" in ran.read_text()
