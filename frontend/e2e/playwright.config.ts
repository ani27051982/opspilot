// Author: Animesh Kumar Dubey
import { defineConfig } from "@playwright/test";

/** Needs the running platform (docker compose with docker-compose.test.yml). */
export default defineConfig({
  testDir: ".",
  outputDir: "./artifacts/results",
  workers: 1,
  timeout: 120_000,
  expect: { timeout: 30_000 },
  reporter: [["list"]],
  use: { baseURL: "http://localhost:3000", browserName: "chromium", viewport: { width: 1360, height: 900 }, trace: "retain-on-failure" },
});
