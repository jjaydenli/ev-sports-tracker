import { defineConfig } from "@playwright/test";

import ports from "./page-tests/ports.json";

export default defineConfig({
  testDir: "page-tests",
  testMatch: "*.page.ts",
  fullyParallel: true,
  forbidOnly: !!process.env.CI,
  retries: 0,
  timeout: 120_000,
  workers: process.env.CI ? 1 : undefined,
  reporter: "list",
  use: { baseURL: `http://127.0.0.1:${ports.board}`, trace: "retain-on-failure" },
  projects: [
    { name: "chrome", use: { browserName: "chromium" } },
    { name: "safari", use: { browserName: "webkit" } },
  ],
  webServer: {
    command: "node page-tests/serve.mjs",
    url: `http://127.0.0.1:${ports.emptyBoard}`,
    timeout: 180_000,
  },
});
