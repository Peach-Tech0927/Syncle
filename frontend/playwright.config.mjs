import { fileURLToPath } from "node:url";
import { defineConfig } from "@playwright/test";

const baseURL = "http://127.0.0.1:8788";
const state = ".wrangler/integration-tests";
const d1 = "uv run --locked pywrangler d1";

export default defineConfig({
  testDir: "./tests",
  reporter: "list",
  use: { baseURL, browserName: "chromium" },
  webServer: {
    cwd: fileURLToPath(new URL("../backend/", import.meta.url)),
    // 毎回空の D1 にマイグレーションとテストデータを適用してから起動する。
    command: [
      `rm -rf ${state}`,
      `${d1} migrations apply DB --local --persist-to ${state}`,
      `${d1} execute DB --local --persist-to ${state} --file tests/seed.sql`,
      `uv run --locked pywrangler dev --local --ip 127.0.0.1 --port 8788 --persist-to ${state}`,
    ].join(" && "),
    url: `${baseURL}/health`,
    timeout: 180_000,
    stdout: "pipe",
    stderr: "pipe",
  },
});
