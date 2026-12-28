"""The hosted board page reads only row keys the engine emits.

``frontend/lib/board-fields.json`` maps each field the page renders to its engine row
key. The page renders a missing key as a dash, so a renamed engine key would blank a
column with no error; this guard turns that drift into a failing test.

Oracle: a real row from ``find_ev_opportunities`` over the S1 scenario (the
``s1_ev_rows`` fixture), not the frontend list under test. Presence only: FD keys are
``None`` in S1, which is still a key the engine emits.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from config.market_maps import PLATFORM_MARKET_MAPPINGS
from config.pipeline_sources import BOOK_SOURCES, DFS_SOURCES
from config.sharp_books import SHARP_BOOK_BY_NAME
from core.ev_display import MARKET_ABBREV
from core.line_adjustment import EV_ELIGIBLE_ADJUSTMENT_METHODS

BOARD_FIELDS = Path(__file__).resolve().parents[3] / "frontend" / "lib" / "board-fields.json"


def test_every_frontend_board_field_is_an_engine_row_key(s1_ev_rows: list[dict]) -> None:
    fields: dict[str, str] = json.loads(BOARD_FIELDS.read_text(encoding="utf-8"))
    assert fields, "board-fields.json lists no fields"
    (row,) = s1_ev_rows

    missing = {name: key for name, key in fields.items() if key not in row}
    assert not missing, f"frontend fields with no engine row key: {missing}"


FRONTEND = BOARD_FIELDS.parents[1]
BOOKS = FRONTEND / "lib" / "books.json"
# Every book a run's ``sources`` map can name (``<book>:<league>``); the status pill
# names each one through the registry.
PILL_SOURCE_BOOKS = (*DFS_SOURCES, *BOOK_SOURCES)
GLOBALS_CSS = FRONTEND / "app" / "globals.css"
SHARPEST_PHONE_PIXEL_RATIO = 3


def _min_logo_px() -> int:
    css = GLOBALS_CSS.read_text(encoding="utf-8")
    widths = re.findall(r"\.logo img \{[^}]*?\bwidth: (\d+)px", css)
    assert widths, "globals.css sets no .logo img width in px"
    return max(map(int, widths)) * SHARPEST_PHONE_PIXEL_RATIO


def _logo_problem(path: Path, min_px: int) -> str | None:
    if not path.is_file():
        return f"{path.name}: missing from frontend/public/books/"
    data = path.read_bytes()
    if data[8:16] != b"WEBPVP8L":
        return f"{path.name}: not a lossless WebP"
    header = int.from_bytes(data[21:25], "little")
    width = (header & 0x3FFF) + 1
    height = (header >> 14 & 0x3FFF) + 1
    has_transparency = bool(header >> 28 & 1)
    if width != height or width < min_px:
        return f"{path.name}: {width}x{height}, needs a square of at least {min_px} px"
    if has_transparency:
        return f"{path.name}: needs a filled background"
    return None


def test_every_registry_book_resolves(s1_ev_rows: list[dict]) -> None:
    fields: dict[str, str] = json.loads(BOARD_FIELDS.read_text(encoding="utf-8"))
    books: list[dict] = json.loads(BOOKS.read_text(encoding="utf-8"))
    (row,) = s1_ev_rows

    min_logo_px = _min_logo_px()
    problems: list[str] = []
    for book in books:
        for side in ("over", "under"):
            name = book.get(side)
            if name is None:
                continue
            if name not in fields:
                problems.append(f"{book['key']}.{side}: {name!r} is not in board-fields.json")
            elif fields[name] not in row:
                problems.append(f"{book['key']}.{side}: {fields[name]!r} is not an engine row key")
        if "over" in book and book["name"] not in SHARP_BOOK_BY_NAME:
            problems.append(f"{book['key']}.name: {book['name']!r} is not a sharp book")
        if problem := _logo_problem(FRONTEND / "public" / "books" / f"{book['key']}.webp", min_logo_px):
            problems.append(problem)
    assert not problems, problems

    missing = set(PILL_SOURCE_BOOKS) - {book["key"] for book in books}
    assert not missing, f"source keys with no registry entry: {sorted(missing)}"


MARKET_WORDS = FRONTEND / "lib" / "market-words.json"


def test_every_canonical_market_has_a_web_label() -> None:
    """The board shows an unlabelled market as its raw key, and search can't find it by words.

    Oracle: ``PLATFORM_MARKET_MAPPINGS``, the registry upstream of both label tables, not
    ``market-words.json``. A registry walk proving one property, so one loop.
    """
    labels: dict[str, str] = json.loads(MARKET_WORDS.read_text(encoding="utf-8"))
    canonical = {m for mapping in PLATFORM_MARKET_MAPPINGS.values() for m in mapping.values()}
    missing = sorted(canonical - set(labels))
    assert not missing, f"canonical markets with no market-words.json label: {missing}"


def test_market_web_labels_are_unique() -> None:
    """Two markets sharing a label are indistinguishable in the Market column and menu."""
    labels: dict[str, str] = json.loads(MARKET_WORDS.read_text(encoding="utf-8"))
    seen: dict[str, str] = {}
    for market, label in labels.items():
        assert label not in seen, f"{market} and {seen[label]} both read {label!r}"
        seen[label] = market


def test_cli_and_web_label_tables_list_the_same_markets() -> None:
    """A market renamed or dropped in one label table but not the other leaves a stale key.
    """
    web = set(json.loads(MARKET_WORDS.read_text(encoding="utf-8")))
    cli = set(MARKET_ABBREV)
    assert web == cli, (
        f"only in market-words.json: {sorted(web - cli)}; "
        f"only in MARKET_ABBREV: {sorted(cli - web)}"
    )


LINE_SOURCE_WORDS = FRONTEND / "lib" / "line-source-words.json"


def test_every_line_source_has_web_words() -> None:
    words: dict[str, str] = json.loads(LINE_SOURCE_WORDS.read_text(encoding="utf-8"))
    missing = sorted(EV_ELIGIBLE_ADJUSTMENT_METHODS - set(words))
    assert not missing, f"the opened row would show these raw keys: {missing}"
