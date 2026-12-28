import subprocess
import sys
from pathlib import Path

_BACKEND = Path(__file__).resolve().parents[2]
_TEST_THAT_HIDES_ITS_CONNECTION = """
import asyncio

import httpx


async def fetch():
    async with httpx.AsyncClient() as client:
        await client.get("http://127.0.0.1:9/")


async def scrape():
    await asyncio.gather(fetch(), return_exceptions=True)


def test_scrape():
    asyncio.run(scrape())
"""


def test_a_connection_fails_the_test_even_when_the_code_hides_the_error(tmp_path):
    test_file = tmp_path / "test_hidden_connection.py"
    test_file.write_text(_TEST_THAT_HIDES_ITS_CONNECTION, encoding="utf-8")

    run = subprocess.run(
        [sys.executable, "-m", "pytest", "-p", "tests.conftest", str(test_file)],
        cwd=_BACKEND,
        capture_output=True,
        text=True,
    )

    assert "tried to reach ('127.0.0.1', 9)" in run.stdout, run.stdout + run.stderr
