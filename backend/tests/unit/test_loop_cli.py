import shutil
import subprocess
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[3]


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
