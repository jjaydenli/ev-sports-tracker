/**
 * Builds and serves the page twice against saved API replies: a board of 110 props, and a run
 * that found none. Usage: node page-tests/serve.mjs, from frontend/ (Playwright starts it).
 */
import { spawn } from "node:child_process";
import { once } from "node:events";
import { rmSync } from "node:fs";
import { createServer } from "node:http";

import savedProps from "./board.json" with { type: "json" };
import ports from "./ports.json" with { type: "json" };

const scrapedAt = new Date(Date.now() - 10 * 60_000).toISOString();

function apiReply(outcome, props) {
  const run = { run_id: outcome, generated_at: scrapedAt };
  return JSON.stringify({
    board: { ...run, props },
    latest_run: { ...run, outcome, exit_code: 0, sources: {} },
  });
}

const REPLIES = {
  "/ok/api/board": apiReply("ok", savedProps),
  "/empty/api/board": apiReply("empty", []),
};

const api = createServer((request, response) => {
  const reply = REPLIES[request.url];
  response.writeHead(reply ? 200 : 404, { "content-type": "application/json" });
  response.end(reply);
});
api.listen(ports.api, "127.0.0.1");
await once(api, "listening");

const running = new Set();
function next(args, env) {
  const child = spawn(process.execPath, ["node_modules/next/dist/bin/next", ...args], {
    env: { ...process.env, ...env },
    stdio: "inherit",
  });
  running.add(child);
  return child;
}
function stop() {
  for (const child of running) child.kill();
  process.exit();
}
process.on("SIGTERM", stop);
process.on("SIGINT", stop);

const SITES = [
  { outcome: "ok", port: ports.board, distDir: ".next" },
  { outcome: "empty", port: ports.emptyBoard, distDir: ".next/empty" },
];
const envFor = ({ outcome, distDir }) => ({
  BOARD_API_URL: `http://127.0.0.1:${ports.api}/${outcome}`,
  NEXT_DIST_DIR: distDir,
});
for (const site of SITES) {
  rmSync(`${site.distDir}/cache/fetch-cache`, { recursive: true, force: true });
  const [exitCode] = await once(next(["build"], envFor(site)), "exit");
  if (exitCode !== 0) process.exit(1);
}
for (const site of SITES) {
  next(["start", "-H", "127.0.0.1", "-p", String(site.port)], envFor(site));
}
