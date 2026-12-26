# Stack column: unconditional team marker, per-player dim, confidence mute

## Context

The Stack column answers one question: is this player part of a same-team cluster? That is a
property of the player, not of the row. The original implementation made it row-conditional.
Within a `(league, team)` group holding at least two distinct players, only each player's
best-EV row got the marker and the cluster colour; every other row of that team rendered blank.

That cost two things:

1. **The column did not mean what its header implied.** Reading a one-glyph column required
   learning a second rule (`marker = same team AND best prop for this player`), and a team
   fragmented into a scatter of marks instead of one bar.
2. **The dedup signal was destroyed rather than de-emphasised.** A blank Stack cell was
   indistinguishable from "not in a cluster at all".

Splitting the two concerns gives each channel exactly one fact: marker means team membership,
dim means per-player redundancy.

A related credibility problem shared the same surface. Rows priced from a one-sided milestone
carry an EV that is estimated rather than observed, because no two-sided quote existed from any
sharp book, and there is no cross-book de-vig consensus even when a second book corroborates.
The EV tier colour presented those rows with exactly the same confidence as a real exact quote.

## Design decisions

1. **The marker is unconditional within a cluster.** Every row whose `(league, team)` group
   holds at least two distinct players gets the marker at full cluster colour. The
   two-distinct-players qualification is unchanged: a lone player with many props still gets
   no marker.

2. **Dim marks each player's non-best rows, independent of clusters.** The grouping key is
   `player` alone over the whole row list, not re-scoped to `(league, team)`, because a lone
   player's rows sit outside any team grouping. This is the same identity assumption the
   cluster grouping already relies on; no player ID exists anywhere in the pipeline to key on
   instead.

3. **One bright row per player: the best EV, whatever its price type.** Ties break by first row.
   The first version kept two, the best exact row and the best milestone row, so that a weak
   exact could not dim a stronger milestone or the reverse. Ranking by EV alone already keeps a
   weak exact from dimming a stronger row. The accepted consequence: an estimated prop can dim a
   player's best exact one. `Src` still shows which is which.

4. **Adjusted lines are inferred, not exact.** An averaged row takes the label of its weakest
   price, so a row with any interpolated price reads `adj`. The first version treated
   interpolated rows as exact because they rested on a two-sided quote. Matching Betr lines
   between book lines brought in estimates from one-sided rungs, so that no longer holds.

5. **The confidence mute covers Src only, and a dimmed row has no EV colour.** Src turns grey
   on an inferred row; Hit% and EV% keep their styling. The mute originally covered all three
   cells, when only single-book milestone rows triggered it. Once averaged and adjusted rows
   counted as inferred, it greyed 70 of the 75 top-15 rows on five saved boards, so it hid the
   EV colour and told rows apart no longer. Greying only rows with no two-sided price at the
   Betr line was rejected: it still hid the colour on 32 of those 75.

   A dimmed row drops the EV tier colour because the ramp encodes magnitude in luminance: a
   dimmed bright green could read as a lower tier. The whole row then reads as muted.

6. **The milestone glyph is a text-presentation diamond, not the emoji.** The emoji ignored
   foreground colour on most terminals, which made the mute unrenderable on the one cell that
   most needed it. Only the character changed; no escape codes are embedded in the
   value-formatting functions.

7. **A column registry replaces positional layout knowledge.** One ordered tuple owns column
   order, headers, widths, and declarative style roles (cluster swatch, EV tier, credibility,
   soft glyph, and the Stack column's exemption from dim). Cell values are built
   once by key and arranged through the registry, so a mismatch raises rather than silently
   shifting a column. Callers and tests address columns through a `column_index()` accessor
   instead of re-declaring index constants.

8. **Styling composes rather than selects.** A single annotate pass produces one `RowStyle` per
   row, replacing the parallel marker and colour lists indexed by row position. A single styling
   pass builds every escape sequence. Highlight and dim combine:
   yellow means new, dim means not the player's best, so a new weaker row is dim yellow and only
   a new best row is bold yellow.

9. **Glyph grey is scoped to the glyph.** In an odds cell, only the diamond takes the mute grey;
   the odds value beside it keeps the row's own styling. Because SGR attributes accumulate,
   restoring the surrounding style requires an explicit reset before re-opening the base codes.
   Re-applying the base codes alone leaves the grey foreground in effect for the rest of the
   cell.

## Non-goals

- Per-book display tiers. Milestone rows are greyed uniformly. If per-book milestone pricing
  proves to differ in quality, that belongs in the pricing math, not in a display tier.
- A desaturated tier bank as an alternative to the dim escape. Held in reserve; it returns only
  if the dim proves illegible on a real terminal.
- Pipeline-level collapse of both legs of a two-way market. That is a separate layer with no
  shared surface.

## Files / modules

- `backend/core/ev_display.py`: column registry, `RowStyle`, marker and dim computation, the
  SGR styling pass, glyph swap.
- `backend/tests/unit/test_ev_display.py`: rewritten cluster and dedup guards, new layer
  interaction matrix.
- `backend/tests/unit/test_milestone_ev_board.py`: updated for the removed `marker=` argument
  on `format_ev_opportunity_row`.

The sole production caller, `backend/core/ev_pipeline.py`, is unchanged. The public signature of
`format_ev_opportunities_table` is unchanged. `format_ev_opportunity_row` drops its `marker=`
argument, which predated the cluster pass and is superseded by the registry.

## Test plan

- Guards for each layer: unconditional marker, per-player dim outside a cluster, one bright
  row per player across price types, a new weaker row dim yellow, Stack exemption from dim, a clustered
  Stack cell keeping its swatch colour under highlight, mute firing only on milestone rows, mute
  remaining independently detectable from dim, bold plus grey never becoming bold plus tier,
  glyph substitution, and glyph grey not bleeding past the glyph.
- A parametrized matrix over dim, highlight, cluster, and milestone so a failure names the
  offending combination.
- The milestone Src label and the soft-odds sample are derived from the formatters under test
  rather than restated, so a future glyph change cannot leave an assertion silently checking the
  old character.
- The plain path and the table header stay free of escape sequences.
- Column positions are addressed through `column_index()` or by header name, never by literal
  index.
