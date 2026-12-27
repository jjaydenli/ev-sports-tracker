import os
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

from core.pipeline_artifacts import PRICED_BOARD_FILENAME, save_wrapped_board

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


def test_loop_prints_the_board_ev_wrote(tmp_path, s1_ev_rows):
    shutil.copy(_REPO_ROOT / "loop", tmp_path / "loop")
    stub_ev = tmp_path / "ev"
    stub_ev.write_text("#!/usr/bin/env bash\n")
    stub_ev.chmod(0o755)
    board_path = tmp_path / "backend/data/processed" / PRICED_BOARD_FILENAME
    save_wrapped_board(board_path, run_id="run-1", props=s1_ev_rows)

    min_ev_that_fires_no_toast = "9"
    result = subprocess.run(
        ["bash", str(tmp_path / "loop"), "--timeout", "2", "--min-ev", min_ev_that_fires_no_toast],
        env={
            **os.environ,
            "PATH": f"{Path(sys.executable).parent}{os.pathsep}{os.environ['PATH']}",
            "PYTHONPATH": str(_REPO_ROOT / "backend"),
        },
        capture_output=True,
        text=True,
        timeout=30,
    )

    assert result.returncode == 0, result.stderr
    assert s1_ev_rows[0]["player"] in result.stdout, result.stdout
