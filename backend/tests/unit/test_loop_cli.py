import os
import shutil
import signal
import subprocess
import time
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[3]
_EXIT_ON_SIGINT = 130


def test_bare_loop_reaches_ev(tmp_path):
    shutil.copy(_REPO_ROOT / "loop", tmp_path / "loop")
    stub_ev = tmp_path / "ev"
    stub_ev.write_text("#!/usr/bin/env bash\necho 'stub ev ran' >&2\nexit 3\n")
    stub_ev.chmod(0o755)
    (tmp_path / "backend").mkdir()

    result = subprocess.run(
        ["bash", str(tmp_path / "loop")],
        capture_output=True,
        text=True,
        timeout=30,
    )

    assert "unbound variable" not in result.stderr, result.stderr
    assert "stub ev ran" in result.stderr, result.stderr
    assert result.returncode == 1


def test_ctrl_c_stops_loop_with_exit_130_naming_the_run(tmp_path):
    shutil.copy(_REPO_ROOT / "loop", tmp_path / "loop")
    ev_started = tmp_path / "ev-started"
    stub_ev = tmp_path / "ev"
    stub_ev.write_text(f"#!/usr/bin/env bash\ntouch '{ev_started}'\nsleep 30\n")
    stub_ev.chmod(0o755)
    (tmp_path / "backend").mkdir()

    loop = subprocess.Popen(
        ["bash", str(tmp_path / "loop")],
        stderr=subprocess.PIPE,
        text=True,
        start_new_session=True,
    )
    deadline = time.monotonic() + 10
    while not ev_started.exists():
        assert time.monotonic() < deadline, "stub ev never started"
        time.sleep(0.05)
    os.killpg(loop.pid, signal.SIGINT)
    _, stderr = loop.communicate(timeout=10)

    assert loop.returncode == _EXIT_ON_SIGINT, stderr
    assert "loop: stopped on run #1" in stderr, stderr
