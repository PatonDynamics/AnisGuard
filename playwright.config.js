import { defineConfig } from "@playwright/test";
import fs from "node:fs";

const configuredBrowser = process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH;
const localChrome = "/usr/bin/google-chrome";
const executablePath =
  configuredBrowser || (fs.existsSync(localChrome) ? localChrome : undefined);

export default defineConfig({
  testDir: "./tests/frontend",
  fullyParallel: true,
  // Hosted machines differ in size. One worker keeps test timing the same on all.
  workers: process.env.CI ? 1 : undefined,
  reporter: "line",
  use: {
    viewport: { width: 1024, height: 728 },
    launchOptions: executablePath ? { executablePath } : {},
    screenshot: "only-on-failure",
    trace: "retain-on-failure",
  },
});
