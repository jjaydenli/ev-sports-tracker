"""Format EV opportunity rows for pipeline / CLI output."""

from __future__ import annotations

import re
import unicodedata
from collections import defaultdict
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace

from config.pipeline_sources import BOOK_SOURCES, SOURCE_LABELS

# Soft-price milestone glyph in odds / Src cells. Character only; ANSI is applied by the
# per-cell styling pass (substring grey), never by value-formatters. Text-presentation ◆ takes
# foreground colour; the previous emoji 🔶 ignored ANSI on most terminals.
_MILESTONE_GLYPH = "◆"
_CONFIDENCE_MUTE_GREY = 245

_TEAM_CLUSTER_MARKER = "▊▎"
_TEAM_CLUSTER_COLOR_BANK: tuple[int, ...] = (33, 208, 51, 201, 99, 30)


def _draw_marker(cell: str) -> str:
    return f"\033[7m{cell[0]}\033[27m{cell[1:]}"


_RESET = "\033[0m"

_ANSI_ESCAPE = re.compile(r"\033\[[0-9;]*m")

# Src taxonomy: two roots (a real quote, or an inferred one) — never a raw method string.
# Book identity and main-vs-alt are trust-neutral and stay in board.json's sharp_by_book.
_SRC_EXACT_METHODS: frozenset[str] = frozenset(
    {"exact", "dk_alt", "fd_exact", "fd_alt", "espn_exact", "espn_alt"}
)
# Adjusted lines keep their full adjustment_method in JSON; the terminal shows one quiet
# umbrella, never the verbose interp string. Only dk_interpolated can actually reach
# the board (is_ev_eligible_quote, line_adjustment.py:78); milestone_interpolated is defensive
# (display-only, never EV-eligible).
_SRC_ADJ_METHODS: frozenset[str] = frozenset(
    {
        "dk_interpolated",
        "milestone_interpolated",
    }
)
_SRC_UNKNOWN = "?"

# Betting-idiomatic market abbreviations, keyed on canonical markets (config/market_maps.py).
# Extend alongside any new canonical market; unmapped markets fall through to the raw name.
# Bare single letters and team-code collisions are spelled out; established multi-letter
# notation is kept as-is.
MARKET_ABBREV: dict[str, str] = {
    # MLB — batting (explicit "batting_" prefix where DK offers both sides of a stat,
    # e.g. strikeouts/walks; box scores reuse K/BB for both because batting and pitching
    # live in separate tables — ours do not, so the collision needs a name, not a table).
    "hits": "HITS",
    # "TB" is standard notation but collides with the Tampa Bay Rays team code, which
    # renders a few columns away in Game (e.g. "[TB]@NYY | ▲ | TB").
    "total_bases": "BASES",
    "home_runs": "HR",
    "h+r+rbi": "H+R+RBI",
    "rbi": "RBI",
    "runs": "RUNS",
    "singles": "1B",
    "doubles": "2B",
    "triples": "3B",
    "stolen_bases": "SB",
    "batting_walks": "BB",
    "batting_strikeouts": "SO",
    # MLB — pitching ("_A" = allowed, matching the pre-existing hits_allowed/pitching_walks
    # style)
    "pitching_strikeouts": "K",
    "earned_runs": "ER",
    "total_outs": "OUTS",
    "hits_allowed": "HITS_A",
    "pitching_walks": "BB_A",
    "h+bb+er": "H+BB+ER",
    "xbh": "XBH",
    "h+r+sb": "H+R+SB",
    "h+sb": "H+SB",
    "h+bb+sb": "H+BB+SB",
    "r+rbi": "R+RBI",
    # NBA / WNBA — official NBA/WNBA glossary notation
    "points": "PTS",
    "rebounds": "REB",
    "assists": "AST",
    "threes": "3PM",
    "steals": "STL",
    "blocks": "BLK",
    "turnovers": "TOV",
    "fouls": "PF",
    "fg_made": "FGM",
    "fg_attempted": "FGA",
    "ft_made": "FTM",
    "ft_attempted": "FTA",
    "3pt_att": "3PA",
    "fantasy_pts": "FPTS",
    "stl+blk": "STL+BLK",
    "pra": "PRA",
    "pts+reb": "PTS+REB",
    "pts+ast": "PTS+AST",
    "reb+ast": "REB+AST",
    "double-double": "DD",
    "triple-double": "TD",
}

_SIDE_GLYPH: dict[str, str] = {"over": "▲", "under": "▼"}


@dataclass(frozen=True)
class _Column:
    """One EV table column. Style roles are declarative so the styler composes, never selects.

    - ``credibility`` → colour-substitute Hit%/EV%/Src with mute grey on ms rows.
    - ``ev_tier`` + ``credibility`` on EV% → grey wins over the tier ramp (mutually exclusive).
    - ``soft_glyph`` → substring-level grey on the milestone glyph only.
    Stack's dim exemption lives here, not as an ``if index ==`` branch in the styler.
    """

    key: str
    header: str
    width: int
    centered: bool = True
    exempt_dim: bool = False
    cluster_swatch: bool = False
    ev_tier: bool = False
    credibility: bool = False
    soft_glyph: bool = False


# Ordered column registry: single source for headers, widths, render order, and style roles.
_COLUMNS: tuple[_Column, ...] = (
    _Column("player", "Player", 16, centered=False),
    _Column("league", "Lg", 4, centered=False),
    _Column(
        "stack",
        _TEAM_CLUSTER_MARKER,
        2,
        exempt_dim=True,
        cluster_swatch=True,
    ),
    _Column("game", "Game", 9),
    _Column("side", "O/U", 3),
    _Column("stat", "Stat", 7, centered=False),
    _Column("line", "Line", 4),
    _Column("hit", "Hit%", 5, credibility=True),
    _Column("ev", "EV%", 4, ev_tier=True, credibility=True),
    *(_Column(book, SOURCE_LABELS[book], 11, soft_glyph=True) for book in BOOK_SOURCES),
    _Column("src", "Src", 7, credibility=True),
    _Column("live", "Live", 5),
)

EV_TABLE_HEADERS: tuple[str, ...] = tuple(col.header for col in _COLUMNS)
EV_TABLE_WIDTHS: tuple[int, ...] = tuple(col.width for col in _COLUMNS)

_COLUMN_BY_KEY: dict[str, int] = {col.key: index for index, col in enumerate(_COLUMNS)}


def column_index(key: str) -> int:
    """Registry accessor for tests and callers that address a column by key."""
    try:
        return _COLUMN_BY_KEY[key]
    except KeyError as exc:
        raise KeyError(f"unknown EV table column {key!r}") from exc


@dataclass(frozen=True)
class RowStyle:
    """Per-row display annotations produced by one annotate pass."""

    highlight: bool = False
    dimmed: bool = False
    cluster_marker: str = ""
    cluster_color: int | None = None
    ev_tier_code: int | None = None
    confidence_mute: bool = False


def format_american_odds(value: int | None) -> str:
    """Format American odds with explicit sign (+110, -140)."""
    if value is None:
        return "—"
    return f"+{value}" if value > 0 else str(value)


def format_ou_odds(
    over: int | None,
    under: int | None,
    *,
    milestone_one_sided: bool = False,
) -> str:
    """Format paired O/U American odds (+110/-140); milestone one-sided uses the soft glyph."""
    if over is None and under is None:
        return "—"
    under_text = (
        _MILESTONE_GLYPH
        if milestone_one_sided and under is None
        else format_american_odds(under)
    )
    return f"{format_american_odds(over)}/{under_text}"


def _format_src(row: dict) -> str:
    """Src label for a row: a real quote (exact / exact·N), or an inferred one (ms… / adj)."""
    method = str(row.get("line_source", ""))
    if method == "multi_book_consensus":
        books = row.get("sharp_books") or ()
        return f"exact·{len(books)}" if len(books) > 1 else "exact"
    if method in _SRC_EXACT_METHODS:
        return "exact"
    if method == "milestone_exact":
        return f"ms{_MILESTONE_GLYPH}"
    if method in _SRC_ADJ_METHODS:
        return "adj"
    return _SRC_UNKNOWN


def format_market(value: str | None) -> str:
    """Betting-idiomatic abbreviation; unmapped markets fall through to the raw name."""
    market = str(value or "")
    return MARKET_ABBREV.get(market, market)


def format_side(value: str | None) -> str:
    """▲/▼ for over/under; any other side (e.g. an O/U collapse) renders as its own label."""
    side = str(value or "").strip().lower()
    return _SIDE_GLYPH.get(side, str(value or "").upper())


def _strip_ansi(text: str) -> str:
    return _ANSI_ESCAPE.sub("", text)


def format_line(line: float | None) -> str | None:
    return None if line is None else f"{float(line):g}"


def format_ev_pct(ev_pct: float | None) -> str | None:
    return None if ev_pct is None else f"{ev_pct:+z.1f}"


def _display_width(text: str) -> int:
    """Terminal column count (wide chars such as emoji count as 2)."""
    width = 0
    for ch in _strip_ansi(text):
        if unicodedata.east_asian_width(ch) in ("F", "W"):
            width += 2
        else:
            width += 1
    return width


def _cell(text: str, width: int, *, centered: bool) -> str:
    if _display_width(text) > width:
        trimmed = ""
        budget = width - 1
        for ch in text:
            ch_width = 2 if unicodedata.east_asian_width(ch) in ("F", "W") else 1
            if _display_width(trimmed) + ch_width > budget:
                break
            trimmed += ch
        return trimmed + "…"
    slack = width - _display_width(text)
    left = slack // 2 if centered else 0
    return " " * left + text + " " * (slack - left)


def format_columns(rows: Sequence[tuple[str, ...]], align: str) -> list[str]:
    """Pad each cell to its column's widest, 3 spaces apart.

    ``align`` holds one ``<`` (left) or ``>`` (right) per column.
    """
    widths = [max(len(row[col]) for row in rows) for col in range(len(align))]
    return [
        "   ".join(
            f"{cell:{side}{width}}" for cell, side, width in zip(row, align, widths, strict=True)
        ).rstrip()
        for row in rows
    ]


def _join_cells(cells: list[str], columns: Sequence[_Column]) -> str:
    line = cells[0]
    for left, right, cell in zip(columns, columns[1:], cells[1:], strict=False):
        line += ("|" if right.cluster_swatch else "| " if left.cluster_swatch else " | ") + cell
    return line


def _header_cells(columns: Sequence[_Column]) -> list[str]:
    return [_cell(col.header, col.width, centered=col.centered) for col in columns]


def _align_decimals(texts: Sequence[str | None]) -> list[str]:
    parts = [text.partition(".") for text in texts if text is not None]
    whole = max((len(head) for head, _, _ in parts), default=0)
    fraction = max((len(dot + tail) for _, dot, tail in parts), default=0)
    aligned = (f"{head:>{whole}}{dot + tail:<{fraction}}" for head, dot, tail in parts)
    return ["—" if text is None else next(aligned) for text in texts]


def _numeric_texts(rows: Sequence[dict]) -> dict[str, list[str]]:
    return {
        "line": _align_decimals([format_line(row.get("line")) for row in rows]),
        "ev": _align_decimals([format_ev_pct(row.get("ev_pct")) for row in rows]),
    }


def _fit_columns(numeric: dict[str, list[str]]) -> tuple[_Column, ...]:
    return tuple(
        replace(col, width=max([col.width, *map(len, numeric.get(col.key, ()))]))
        for col in _COLUMNS
    )


def _format_league(value: str | None) -> str:
    if not value:
        return "—"
    return str(value).upper()


def _format_game(game: str | None, team: str | None) -> str:
    """Matchup (AWAY@HOME) with the player's team in brackets."""
    if not game:
        return "—"
    game_text = str(game).strip()
    if not team or "@" not in game_text:
        return game_text
    away, home = game_text.split("@", 1)
    team_key = str(team).strip().upper()
    away_key = away.strip().upper()
    home_key = home.strip().upper()
    if team_key == away_key:
        return f"[{away}]@{home}"
    if team_key == home_key:
        return f"{away}@[{home}]"
    return game_text


def _ev_row_cell_values(
    row: dict, numeric: dict[str, list[str]], index: int, *, marker: str = ""
) -> tuple[str, ...]:
    """Raw cell text before padding (one per registry column)."""
    hit_pct = row.get("side_hit_pct")
    hit_text = f"{hit_pct:.1f}%" if hit_pct is not None else "—"
    live_text = "L" if row.get("is_live") else "—"

    by_key = {
        "player": str(row.get("player", "")),
        "league": _format_league(row.get("league")),
        "stack": marker,
        "game": _format_game(row.get("game"), row.get("team")),
        "side": format_side(row.get("side")),
        "stat": format_market(row.get("market")),
        "hit": hit_text,
        **{key: texts[index] for key, texts in numeric.items()},
        **{
            book: format_ou_odds(
                row.get(f"{book}_over_odds"),
                row.get(f"{book}_under_odds"),
                milestone_one_sided=bool(row.get(f"{book}_milestone_one_sided")),
            )
            for book in BOOK_SOURCES
        },
        "src": _format_src(row),
        "live": live_text,
    }
    return tuple(by_key[col.key] for col in _COLUMNS)


def _compute_team_cluster_markers(rows: list[dict]) -> list[str]:
    """Mark every row in a (league, team) group with ≥2 distinct players."""
    markers = [""] * len(rows)
    groups: dict[tuple[str, str], list[int]] = defaultdict(list)
    for index, row in enumerate(rows):
        team = row.get("team")
        if not team:
            continue
        league = row.get("league") or ""
        groups[(str(league), str(team))].append(index)

    for indices in groups.values():
        players = {rows[i].get("player") for i in indices}
        if len(players) < 2:
            continue
        for i in indices:
            markers[i] = _TEAM_CLUSTER_MARKER
    return markers


def _best_index_by_ev(rows: list[dict], indices: list[int]) -> int:
    """Highest-ev index; ties break first-row-wins."""
    best_index = indices[0]
    best_ev = rows[best_index].get("ev")
    for i in indices[1:]:
        ev = rows[i].get("ev")
        if ev is not None and (best_ev is None or ev > best_ev):
            best_index = i
            best_ev = ev
    return best_index


def _compute_dimmed_flags(rows: list[dict]) -> list[bool]:
    """Dim each player's non-best rows per trust tier over the whole table.

    Grouping key is ``player`` alone (not re-scoped to league/team). Up to two rows
    stay bright per player: best-EV exact (if any) and best-EV ms (if any).
    ``is_exact = line_source != "milestone_exact"``, so adj shares the exact bucket.
    """
    dimmed = [False] * len(rows)
    by_player: dict[object, list[int]] = defaultdict(list)
    for index, row in enumerate(rows):
        by_player[row.get("player")].append(index)

    for indices in by_player.values():
        if len(indices) < 2:
            continue
        exact_indices = [
            i for i in indices if rows[i].get("line_source") != "milestone_exact"
        ]
        ms_indices = [
            i for i in indices if rows[i].get("line_source") == "milestone_exact"
        ]
        champions: set[int] = set()
        if exact_indices:
            champions.add(_best_index_by_ev(rows, exact_indices))
        if ms_indices:
            champions.add(_best_index_by_ev(rows, ms_indices))
        for i in indices:
            if i not in champions:
                dimmed[i] = True
    return dimmed


def _compute_team_cluster_colors(
    rows: list[dict],
    markers: list[str],
) -> list[int | None]:
    """xterm color per marked stack row; bank assigned on first cluster appearance, cycling."""
    colors: list[int | None] = [None] * len(rows)
    clustered_keys = {
        (str(rows[i].get("league") or ""), str(rows[i].get("team") or ""))
        for i, marker in enumerate(markers)
        if marker == _TEAM_CLUSTER_MARKER
    }
    cluster_color: dict[tuple[str, str], int] = {}
    bank_index = 0
    bank = _TEAM_CLUSTER_COLOR_BANK

    for index, row in enumerate(rows):
        key = (str(row.get("league") or ""), str(row.get("team") or ""))
        if key not in clustered_keys:
            continue
        if key not in cluster_color:
            cluster_color[key] = bank[bank_index % len(bank)]
            bank_index += 1
        if markers[index] == _TEAM_CLUSTER_MARKER:
            colors[index] = cluster_color[key]
    return colors


def _ev_tier_color_code(ev_pct: float) -> int:
    """xterm-256 color code for an EV% profitability tier."""
    if ev_pct >= 5.0:
        return 46
    if ev_pct >= 3.0:
        return 40
    if ev_pct >= 1.5:
        return 34
    if ev_pct >= 0.0:
        return 28
    if ev_pct >= -1.0:
        return 217
    if ev_pct >= -2.0:
        return 210
    return 196


def _sgr(codes: list[str]) -> str:
    return f"\033[{';'.join(codes)}m" if codes else ""


def _compose_soft_glyph_cell(cell: str, base_codes: list[str]) -> str:
    """Grey only the milestone glyph; rest of the cell keeps ``base_codes``. One reset at end."""
    before, glyph, after = cell.partition(_MILESTONE_GLYPH)
    if not glyph:
        if base_codes:
            return f"{_sgr(base_codes)}{cell}{_RESET}"
        return cell
    glyph_codes = [*base_codes, f"38;5;{_CONFIDENCE_MUTE_GREY}"]
    parts: list[str] = []
    if base_codes:
        parts.append(_sgr(base_codes))
    parts.append(before)
    parts.append(_sgr(glyph_codes))
    parts.append(glyph)
    # SGR is additive: re-applying the base codes alone would leave the glyph's grey
    # foreground in effect for the rest of the cell. Reset first, then re-open the base.
    parts.append(f"{_RESET}{_sgr(base_codes)}" if base_codes else _RESET)
    parts.append(after)
    if base_codes:
        parts.append(_RESET)
    return "".join(parts)


def _apply_cell_styles(
    padded_cells: list[str],
    style: RowStyle,
    *,
    color_ev: bool,
) -> list[str]:
    """Compose per-cell SGR codes from RowStyle + column registry roles (not if/elif select)."""
    if not style.highlight and not color_ev and not style.dimmed:
        return padded_cells

    styled: list[str] = []
    for col, cell in zip(_COLUMNS, padded_cells, strict=True):
        # Layer 0, cluster swatch: full colour, never highlight/dim.
        if col.cluster_swatch and style.cluster_color is not None and color_ev:
            styled.append(f"\033[38;5;{style.cluster_color}m{_draw_marker(cell)}{_RESET}")
            continue

        codes: list[str] = []
        # Intensity codes compose independently. Highlight-beats-dim is resolved in
        # _annotate_row (dimmed cleared) so the styler never receives both; if it did,
        # both would appear here. That is intentional: it keeps the annotate guard sensitive.
        if style.highlight:
            codes.append("1")
        if style.dimmed and not col.exempt_dim:
            codes.append("2")

        # Foreground: confidence-mute grey and EV tier are mutually exclusive (grey wins).
        if color_ev and style.confidence_mute and col.credibility:
            codes.append(f"38;5;{_CONFIDENCE_MUTE_GREY}")
        elif color_ev and col.ev_tier and style.ev_tier_code is not None:
            codes.append(f"38;5;{style.ev_tier_code}")
        elif style.highlight:
            codes.append("33")

        if color_ev and col.soft_glyph and _MILESTONE_GLYPH in cell:
            styled.append(_compose_soft_glyph_cell(cell, codes))
            continue

        if codes:
            styled.append(f"{_sgr(codes)}{cell}{_RESET}")
        else:
            styled.append(cell)
    return styled


def _annotate_row(
    row: dict,
    *,
    highlight: bool,
    color_ev: bool,
    cluster_marker: str = "",
    cluster_color: int | None = None,
    dimmed: bool = False,
) -> RowStyle:
    """Build RowStyle for one row. Highlight beats dim (resolved here, not in the styler)."""
    if highlight:
        dimmed = False
    ev_pct = row.get("ev_pct")
    ev_tier_code = (
        _ev_tier_color_code(ev_pct) if color_ev and ev_pct is not None else None
    )
    confidence_mute = color_ev and row.get("line_source") == "milestone_exact"
    return RowStyle(
        highlight=highlight,
        dimmed=dimmed,
        cluster_marker=cluster_marker,
        cluster_color=cluster_color,
        ev_tier_code=ev_tier_code,
        confidence_mute=confidence_mute,
    )


def _format_ev_row_cells(
    row: dict,
    style: RowStyle,
    columns: Sequence[_Column],
    numeric: dict[str, list[str]],
    index: int,
    *,
    color_ev: bool = False,
) -> list[str]:
    values = _ev_row_cell_values(row, numeric, index, marker=style.cluster_marker)
    padded = [
        _cell(value, col.width, centered=col.centered)
        for value, col in zip(values, columns, strict=True)
    ]
    return _apply_cell_styles(padded, style, color_ev=color_ev)


def format_ev_opportunity_row(row: dict, *, color_ev: bool = False) -> str:
    """One pipeline table row with optional EV coloring (no cluster; table path owns that)."""
    style = _annotate_row(row, highlight=False, color_ev=color_ev)
    numeric = _numeric_texts([row])
    columns = _fit_columns(numeric)
    cells = _format_ev_row_cells(row, style, columns, numeric, 0, color_ev=color_ev)
    return _join_cells(cells, columns)


def format_ev_opportunities_table(
    rows: list[dict],
    *,
    highlight: Callable[[dict], bool] | None = None,
    color_ev: bool = False,
) -> str:
    """Header + body lines for ranked EV opportunities."""
    cluster_markers = _compute_team_cluster_markers(rows)
    cluster_colors = _compute_team_cluster_colors(rows, cluster_markers)
    # Dim is ANSI; gate on color_ev like cluster colour so the plain path stays escape-free.
    dim_flags = _compute_dimmed_flags(rows) if color_ev else [False] * len(rows)
    shown = [index for index, col in enumerate(_COLUMNS) if color_ev or not col.cluster_swatch]

    def join(cells: list[str]) -> str:
        return _join_cells([cells[index] for index in shown], [_COLUMNS[index] for index in shown])

    numeric = _numeric_texts(rows)
    columns = _fit_columns(numeric)
    header_cells = _header_cells(columns)
    if color_ev:
        stack = column_index("stack")
        header_cells[stack] = _draw_marker(header_cells[stack])
    header = join(header_cells)
    lines = [header, "-" * _display_width(header)]
    for index, row in enumerate(rows):
        is_highlighted = highlight(row) if highlight is not None else False
        style = _annotate_row(
            row,
            highlight=is_highlighted,
            color_ev=color_ev,
            cluster_marker=cluster_markers[index],
            cluster_color=cluster_colors[index],
            dimmed=dim_flags[index],
        )
        lines.append(
            join(_format_ev_row_cells(row, style, columns, numeric, index, color_ev=color_ev))
        )
    return "\n".join(lines)


def format_ranked_plays(
    rows: list[dict],
    *,
    color: bool,
    is_new: Callable[[dict], bool] | None = None,
) -> str:
    """The ``ranked plays`` block, or "" for an empty board; ``is_new`` rows light up in color."""
    if not rows:
        return ""
    return "ranked plays\n" + format_ev_opportunities_table(
        rows, highlight=is_new if color else None, color_ev=color
    )
