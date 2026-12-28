"""theScore Bet auth offline unit tests — cache/expiry/id paths only; no network calls."""

from __future__ import annotations

import json
import string
from pathlib import Path

import httpx
import pytest

from config.api_headers import tsb_client_headers
from scrapers.sportsbooks.tsb.tsb_auth import (
    TOKEN_CACHE_FILENAME,
    TSBAuthError,
    ensure_install_id,
    ensure_tsb_token,
    load_token_cache,
    mint_anonymous_token,
)


def test_new_install_ids_are_lowercase_alphanumeric_and_differ(tmp_path, monkeypatch) -> None:
    monkeypatch.delenv("TSB_INSTALL_ID", raising=False)
    ids = [ensure_install_id(tmp_path / machine) for machine in ("laptop", "runner")]
    assert ids[0] != ids[1]
    assert set("".join(ids)) <= set(string.ascii_lowercase + string.digits)


def test_load_token_cache_returns_none_on_corrupt_json(tmp_path) -> None:
    (tmp_path / TOKEN_CACHE_FILENAME).write_text("not-json", encoding="utf-8")
    assert load_token_cache(tmp_path) is None


def test_load_token_cache_returns_none_when_file_is_list(tmp_path) -> None:
    (tmp_path / TOKEN_CACHE_FILENAME).write_text("[1, 2, 3]", encoding="utf-8")
    assert load_token_cache(tmp_path) is None


def test_ensure_install_id_reuses_cached_id(tmp_path, monkeypatch) -> None:
    monkeypatch.delenv("TSB_INSTALL_ID", raising=False)
    first = ensure_install_id(tmp_path)
    second = ensure_install_id(tmp_path)
    assert first == second


def test_ensure_install_id_prefers_env_var(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("TSB_INSTALL_ID", "env-override-id")
    result = ensure_install_id(tmp_path)
    assert result == "env-override-id"


_BELOW_MINIMUM_VERSION = "26.1.0"
_CHALLENGE_PAGE = (Path("tests/fixtures") / "tsb_startup_challenge.html").read_text(
    encoding="utf-8"
)


async def test_mint_names_minimum_app_version_when_challenged() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            403,
            headers={"cf-mitigated": "challenge", "content-type": "text/html"},
            text=_CHALLENGE_PAGE,
        )

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(
        headers=tsb_client_headers(_BELOW_MINIMUM_VERSION), transport=transport
    ) as client:
        with pytest.raises(TSBAuthError) as excinfo:
            await mint_anonymous_token("installid", client=client)

    message = str(excinfo.value)
    assert f"app version {_BELOW_MINIMUM_VERSION} " in message
    assert "Rotation recipe" in message
    assert "Just a moment" not in message


_STARTUP_RESPONSE = Path("tests/fixtures/tsb_startup_anonymous_token.json")


async def test_startup_reply_without_a_token_raises() -> None:
    body = json.loads(_STARTUP_RESPONSE.read_text(encoding="utf-8"))
    body["data"]["startup"]["anonymousToken"] = None
    transport = httpx.MockTransport(lambda request: httpx.Response(200, json=body))

    async with httpx.AsyncClient(transport=transport) as client:
        with pytest.raises(TSBAuthError, match="anonymousToken"):
            await mint_anonymous_token("installid", client=client)


async def test_token_is_reused_across_runs_until_a_refresh_is_forced(tmp_path, monkeypatch) -> None:
    monkeypatch.delenv("TSB_INSTALL_ID", raising=False)
    data_dir = tmp_path / "processed"
    tokens = iter(("token-1", "token-2"))
    startups: list[tuple[str, dict]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        variables = json.loads(request.url.params["variables"])
        startups.append((request.headers["x-install-id"], variables.get("latLongParams")))
        body = json.loads(_STARTUP_RESPONSE.read_text(encoding="utf-8"))
        body["data"]["startup"]["anonymousToken"] = next(tokens)
        return httpx.Response(200, json=body)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        first_run = await ensure_tsb_token(client=client, data_dir=data_dir)
        next_run = await ensure_tsb_token(client=client, data_dir=data_dir)
        refreshed = await ensure_tsb_token(client=client, force_refresh=True, data_dir=data_dir)
        run_after_refresh = await ensure_tsb_token(client=client, data_dir=data_dir)

    install_id = ensure_install_id(data_dir)
    assert first_run == next_run == (install_id, "token-1")
    assert refreshed == run_after_refresh == (install_id, "token-2")
    location_every_startup_must_send = {"accuracy": 0.0, "latitude": 0.0, "longitude": 0.0}
    assert startups == [(install_id, location_every_startup_must_send)] * 2
