"""ESPN auth offline unit tests — cache/expiry/id paths only; no network calls."""

from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest

from config.api_headers import ESPN_CLIENT_HEADERS, ESPN_ORIGIN
from config.espn_queries import ESPN_APP_VERSION
from scrapers.sportsbooks.espn_auth import (
    TOKEN_CACHE_FILENAME,
    ESPNAuthError,
    _random_id,
    discover_app_version,
    ensure_install_id,
    load_token_cache,
    mint_anonymous_token,
    save_token_cache,
    token_cache_path,
)

# ---------------------------------------------------------------------------
# _random_id
# ---------------------------------------------------------------------------


def test_random_id_correct_length() -> None:
    rid = _random_id(23)
    assert len(rid) == 23


def test_random_id_uses_lowercase_alphanumeric() -> None:
    allowed = set("abcdefghijklmnopqrstuvwxyz0123456789")
    rid = _random_id(50)
    assert set(rid).issubset(allowed)


def test_random_id_varies() -> None:
    assert _random_id() != _random_id()


# ---------------------------------------------------------------------------
# token_cache_path
# ---------------------------------------------------------------------------


def test_token_cache_path_uses_correct_filename(tmp_path) -> None:
    path = token_cache_path(tmp_path)
    assert path.name == TOKEN_CACHE_FILENAME
    assert path.parent == tmp_path


# ---------------------------------------------------------------------------
# load_token_cache
# ---------------------------------------------------------------------------


def test_load_token_cache_returns_none_when_missing(tmp_path) -> None:
    assert load_token_cache(tmp_path) is None


def test_load_token_cache_returns_dict_when_valid(tmp_path) -> None:
    payload = {"install_id": "abc123", "anonymous_token": "tok"}
    (tmp_path / TOKEN_CACHE_FILENAME).write_text(json.dumps(payload), encoding="utf-8")
    result = load_token_cache(tmp_path)
    assert result == payload


def test_load_token_cache_returns_none_on_corrupt_json(tmp_path) -> None:
    (tmp_path / TOKEN_CACHE_FILENAME).write_text("not-json", encoding="utf-8")
    assert load_token_cache(tmp_path) is None


def test_load_token_cache_returns_none_when_file_is_list(tmp_path) -> None:
    (tmp_path / TOKEN_CACHE_FILENAME).write_text("[1, 2, 3]", encoding="utf-8")
    assert load_token_cache(tmp_path) is None


# ---------------------------------------------------------------------------
# save_token_cache
# ---------------------------------------------------------------------------


def test_save_token_cache_persists_install_id_and_token(tmp_path) -> None:
    save_token_cache("myid", "mytoken", data_dir=tmp_path)
    data = json.loads((tmp_path / TOKEN_CACHE_FILENAME).read_text())
    assert data["install_id"] == "myid"
    assert data["anonymous_token"] == "mytoken"


def test_save_token_cache_omits_token_when_none(tmp_path) -> None:
    save_token_cache("myid", None, data_dir=tmp_path)
    data = json.loads((tmp_path / TOKEN_CACHE_FILENAME).read_text())
    assert data["install_id"] == "myid"
    assert "anonymous_token" not in data


def test_save_token_cache_creates_parent_dir(tmp_path) -> None:
    nested = tmp_path / "nested" / "dir"
    save_token_cache("id1", "tok1", data_dir=nested)
    assert (nested / TOKEN_CACHE_FILENAME).exists()


# ---------------------------------------------------------------------------
# ensure_install_id
# ---------------------------------------------------------------------------


def test_ensure_install_id_generates_and_persists_on_first_use(tmp_path, monkeypatch) -> None:
    monkeypatch.delenv("ESPN_INSTALL_ID", raising=False)
    install_id = ensure_install_id(tmp_path)
    assert isinstance(install_id, str)
    assert len(install_id) == 23
    cached = load_token_cache(tmp_path)
    assert cached is not None
    assert cached["install_id"] == install_id


def test_ensure_install_id_reuses_cached_id(tmp_path, monkeypatch) -> None:
    monkeypatch.delenv("ESPN_INSTALL_ID", raising=False)
    first = ensure_install_id(tmp_path)
    second = ensure_install_id(tmp_path)
    assert first == second


def test_ensure_install_id_prefers_env_var(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("ESPN_INSTALL_ID", "env-override-id")
    result = ensure_install_id(tmp_path)
    assert result == "env-override-id"


_CHALLENGE_PAGE = (Path("tests/fixtures") / "espn_startup_challenge.html").read_text(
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
    async with httpx.AsyncClient(headers=ESPN_CLIENT_HEADERS, transport=transport) as client:
        with pytest.raises(ESPNAuthError) as excinfo:
            await mint_anonymous_token("installid", client=client)

    message = str(excinfo.value)
    assert f"app version {ESPN_APP_VERSION} " in message
    assert "Rotation recipe" in message
    assert "Just a moment" not in message


async def test_discover_app_version_reads_the_index_chunk(monkeypatch) -> None:
    home = (Path("tests/fixtures") / "espn_web_home.html").read_text(encoding="utf-8")
    chunk = (Path("tests/fixtures") / "espn_web_index_chunk.js").read_text(encoding="utf-8")
    index_path = "/_next/static/chunks/pages/index-09ddec00f2e02697.js"

    def handler(request: httpx.Request) -> httpx.Response:
        if str(request.url) == f"{ESPN_ORIGIN}/":
            return httpx.Response(200, text=home)
        if request.url.path == index_path:
            return httpx.Response(200, text=chunk)
        return httpx.Response(200, text="window.__next_chunk=1;")

    real_client = httpx.AsyncClient
    monkeypatch.setattr(
        "scrapers.sportsbooks.espn_auth.httpx.AsyncClient",
        lambda **kwargs: real_client(transport=httpx.MockTransport(handler), **kwargs),
    )

    assert await discover_app_version() == "26.24.0"
