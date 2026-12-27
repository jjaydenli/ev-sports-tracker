import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize("entrypoint", ["core.pipeline_runner", "web.publish"])
def test_entrypoint_loads_both_env_files(entrypoint: str, tmp_path: Path) -> None:
    config_copy = tmp_path / "config"
    shutil.copytree(
        BACKEND / "config", config_copy, ignore=shutil.ignore_patterns(".env*", "__pycache__")
    )
    (config_copy / ".env").write_text("BOARD_API_URL=http://from-config-env\n")
    (tmp_path / ".env").write_text("BOARD_PUSH_TOKEN=from-backend-env\n")

    names = ("BOARD_API_URL", "BOARD_PUSH_TOKEN")
    result = subprocess.run(
        [sys.executable, "-c", f"import os, {entrypoint}; print(*map(os.getenv, {names}))"],
        cwd=tmp_path,
        env={"PYTHONPATH": os.pathsep.join([str(tmp_path), str(BACKEND)])},
        capture_output=True,
        text=True,
        check=True,
    )

    assert result.stdout.split() == ["http://from-config-env", "from-backend-env"]
