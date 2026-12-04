import { existsSync } from "node:fs";
import { defineConfig } from "@playwright/test";

const systemChrome = existsSync("/usr/bin/google-chrome") ? "/usr/bin/google-chrome" : undefined;
const externalBaseURL = process.env.WIS_E2E_BASE_URL;

export default defineConfig({
  testDir: "./tests",
  use: {
    baseURL: externalBaseURL ?? "http://127.0.0.1:3100",
    headless: true,
    launchOptions: systemChrome ? { executablePath: systemChrome, args: ["--no-sandbox"] } : undefined,
  },
  webServer: externalBaseURL
    ? undefined
    : {
        command: "npm run dev -- --hostname 127.0.0.1 --port 3100",
        url: "http://127.0.0.1:3100",
        reuseExistingServer: true,
        timeout: 120_000,
      },
});
