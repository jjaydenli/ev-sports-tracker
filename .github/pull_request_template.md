<!--
Title: Conventional Commits, e.g. `fix(pricing): drop single-anchor extrapolation`.
Aim for 50 characters, 72 at most. It becomes the squash commit subject on main.
Keep the body short: the reader is deciding what to review. Reasoning goes in commit bodies.
-->

## Summary

<!-- One bullet per independent change, about two lines each. Lead with the decision
("Consensus EV now uses ..."), not the file touched. -->

## Test plan

<!-- One line per check, with its evidence: counts, the smoke step run, any mutation check.
Delete the lines that don't apply. -->

- [ ] `cd backend && pytest -q`
- [ ] `cd frontend && npm test && npx tsc --noEmit && npm run lint`
- [ ] Smoke: `./ev` if CLI or display output changed; `npm run dev` if the board page changed

## Design

<!-- Link `docs/design/<adr>.md` for a structural, hard-to-reverse decision. Delete this
section otherwise; most PRs have none. -->
