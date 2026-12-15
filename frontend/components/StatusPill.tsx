"use client";

import { useCallback, useSyncExternalStore } from "react";

import { InfoTip } from "@/components/InfoTip";
import {
  LOCAL_POLL_MS,
  LOCAL_TIP,
  LocalBar,
  localPillState,
  useLocalRun,
} from "@/components/LocalRunControls";
import {
  BETR,
  type Board,
  type LatestRun,
  type FailedSource,
  failedSources,
  formatPacificTime,
  refreshGaps,
  sourceBookName,
} from "@/lib/board";

type Tone = "ok" | "warn" | "danger" | "running" | "off";

const STALE_AFTER_MS = 18 * 60 * 60 * 1000;

// Mirrors the external cron that triggers .github/workflows/live-board.yml; keep in step.
const SCHEDULE_TIP =
  "Updates 4x daily at 9:35, 12:35, 3:35 and 6:35 PT. A fixed schedule keeps request " +
  "volume low so the sportsbooks don't rate-limit the scraper.";

/**
 * One label per distinct failure, named by book so leagues fold together: "Betr login",
 * "DraftKings blocked", "theScore Bet unavailable".
 */
function failureLabels(run: LatestRun): string[] {
  const labels: string[] = [];
  for (const [key, health] of Object.entries(run.sources)) {
    if (health.status !== "failed") continue;
    const book = sourceBookName(key);
    let label = `${book} unavailable`;
    if (health.reason === "auth") label = "Betr login";
    else if (health.reason === "blocked") label = `${book} blocked`;
    if (!labels.includes(label)) labels.push(label);
  }
  return labels;
}

function formatAge(ms: number): string {
  const minutes = Math.floor(ms / 60_000);
  if (minutes < 1) return "just now";
  if (minutes < 60) return `${minutes}m ago`;
  const hours = Math.floor(minutes / 60);
  if (hours < 48) return `${hours}h ago`;
  return `${Math.floor(hours / 24)}d ago`;
}

export function pillState(
  run: LatestRun | null,
  board: Board | null,
  nowMs: number | null,
  local = false,
): { tone: Tone; text: string } {
  const time = (iso: string) => formatPacificTime(iso, { seconds: local });
  const showing = board ? ` · showing board from ${time(board.generated_at)}` : "";
  if (!run) {
    return { tone: "warn", text: "No scrape runs yet" };
  }
  if (run.outcome === "failed") {
    if (!local) return { tone: "danger", text: `Couldn't refresh${showing}` };
    const failures = failureLabels(run);
    const why = failures.length ? `: ${failures[0]}` : "";
    return { tone: "danger", text: `Last scrape failed${why}${showing}` };
  }
  const scrapedTone = run.outcome === "empty" ? "warn" : "ok";
  const scrapedAt = Date.parse(run.generated_at);
  const at = time(run.generated_at);
  if (nowMs === null) {
    return { tone: scrapedTone, text: `Scraped ${at}` };
  }
  const age = formatAge(nowMs - scrapedAt);
  if (nowMs - scrapedAt > STALE_AFTER_MS) {
    return { tone: "warn", text: `Board is ${age.replace(" ago", "")} old · ${at}` };
  }
  return { tone: scrapedTone, text: `Scraped ${age} · ${at}` };
}

/**
 * The time, floored to `everyMs` so it holds still between ticks; null on the server and in
 * the hydrating render, so the first client render matches the cached HTML.
 */
function useNow(everyMs: number): number | null {
  const subscribe = useCallback(
    (tick: () => void) => {
      const timer = setInterval(tick, everyMs);
      return () => clearInterval(timer);
    },
    [everyMs],
  );
  return useSyncExternalStore(
    subscribe,
    () => Math.floor(Date.now() / everyMs) * everyMs,
    () => null,
  );
}

function RefreshGaps({ failed }: { failed: FailedSource[] }) {
  const { label, tip } = refreshGaps(failed);
  return (
    <button type="button" className="gaps-btn" data-tip={tip}>
      {label}
    </button>
  );
}

/**
 * Client component so the relative age stays current inside cached HTML. The server
 * render (and the first client render, to match it) shows the absolute time only. `local`
 * (the page's `isLocalBoard()`) puts the pill in the local board's row of run controls and
 * adds seconds; the live board has neither and never polls.
 */
export function StatusPill({
  run,
  board,
  local: isLocal,
}: {
  run: LatestRun | null;
  board: Board | null;
  local: boolean;
}) {
  // The local board re-checks its auto-refresh end as often as it polls.
  const nowMs = useNow(isLocal ? LOCAL_POLL_MS : 60_000);
  const local = useLocalRun(isLocal);
  const { tone, text } =
    (local && nowMs !== null ? localPillState(local, board, nowMs) : null) ??
    pillState(run, board, nowMs, isLocal);
  const pill = (
    <p className={`pill pill-${tone}`} role="status">
      <span className="pill-dot" aria-hidden="true" />
      {text}
      <InfoTip
        label={local ? "About the local board" : "Refresh schedule"}
        tip={local ? LOCAL_TIP : SCHEDULE_TIP}
      />
    </p>
  );
  if (!local) return pill;
  const failed = failedSources(run, BETR);
  return (
    <LocalBar local={local}>
      {pill}
      {failed.length > 0 && <RefreshGaps failed={failed} />}
    </LocalBar>
  );
}
