import { expect, test } from "@playwright/test";
import { spawn } from "node:child_process";
import { once } from "node:events";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import readline from "node:readline";
import { URL } from "node:url";
import { setTimeout, clearTimeout } from "node:timers";

test("optional CLI stays off, verifies offline, persists and disables", async ({
  page,
}, testInfo) => {
  test.setTimeout(90_000);
  const folder = fs.mkdtempSync(path.join(os.tmpdir(), "anisguard-cli-ui-"));
  const child = spawn(
    "python3",
    [
      "-u",
      "-c",
      `
import os, server
from pathlib import Path
candidate_ui = os.environ.get("ANISGUARD_TEST_UI_CANDIDATE")
if candidate_ui:
    original_serve = server.ShieldProHandler.serve_file
    def serve_candidate(handler, filename):
        relative = Path(filename).relative_to(server.UI_DIR)
        candidate = Path(candidate_ui) / relative
        return original_serve(handler, str(candidate) if candidate.is_file() else filename)
    server.ShieldProHandler.serve_file = serve_candidate
# The default fixture exercises actual HTTP option state without downloading
# a provider binary in CI. The local qualified run selects the real CLI probe.
if os.environ.get('ANISGUARD_TEST_REAL_CLI') != '1':
    original = server.antigravity_cli.status
    server.antigravity_cli.status = lambda root, enabled=False: {**original(root, enabled), 'installed': True, 'supported': True, 'probe_available': True}
    server.antigravity_cli.probe = lambda root, enabled: {**server.antigravity_cli.status(root, enabled), 'offline_probe': 'passed', 'version_observed': 'fixture'}
# Metadata rendering always uses a fixture, including an opted-in real offline
# version probe. This UI check must never contact a provider.
server.antigravity_cli.connection_probe = lambda root, enabled: {**server.antigravity_cli.status(root, enabled), 'connection_metadata': 'observed', 'models': [{'id': 'fixture-model', 'label': '<img src=x onerror=alert(1)> Fixture advertised model'}], 'quotas': [{'group': 'Fixture group ' + str(n), 'period': 'Weekly Limit Remaining', 'remaining_percent': 70, 'resets_at': '2026-11-20T00:00:00Z'} for n in range(18)]}
httpd = server.ForkingHTTPServer(('127.0.0.1', 0), server.ShieldProHandler)
print('READY ' + str(httpd.server_address[1]), flush=True)
httpd.serve_forever()
`,
    ],
    {
      cwd: process.cwd(),
      env: {
        ...process.env,
        PYTHONDONTWRITEBYTECODE: "1",
        ANISGUARD_USER_HOME: folder,
        ANISGUARD_STATE_DIR: path.join(folder, "state"),
      },
      stdio: ["ignore", "pipe", "pipe"],
    },
  );
  const lines = readline.createInterface({ input: child.stdout });
  let errors = "";
  child.stderr.on("data", (data) => {
    errors += data.toString();
  });
  try {
    const port = await new Promise((resolve, reject) => {
      const timer = setTimeout(
        () => reject(new Error(errors || "Startup timeout")),
        10000,
      );
      lines.on("line", (line) => {
        if (line.startsWith("READY ")) {
          clearTimeout(timer);
          resolve(Number(line.slice(6)));
        }
      });
      child.once("error", reject);
    });
    const pageErrors = [];
    page.on("pageerror", (error) => pageErrors.push(error.message));
    await page.route("**/*", (route) =>
      new URL(route.request().url()).hostname === "127.0.0.1"
        ? route.continue()
        : route.abort(),
    );
    await page.setViewportSize({ width: 1280, height: 800 });
    await page.goto(`http://127.0.0.1:${port}/`, {
      waitUntil: "domcontentloaded",
    });
    const toggle = page.locator("#antigravity-cli-enabled");
    const status = page.locator("#antigravity-cli-status");
    const check = page.locator("#antigravity-cli-check");
    const inspector = page.locator("#antigravity-cli-telemetry");
    const summary = inspector.locator("summary");
    const brief = page.locator("#antigravity-cli-brief");
    const metadata = page.locator("#antigravity-cli-connection");
    const connectionCheck = page.locator("#antigravity-cli-connection-check");
    const body = page.locator("#antigravity-cli-telemetry-body");
    await toggle.scrollIntoViewIfNeeded();
    await expect(status).toContainText("Off");
    await expect(check).toBeDisabled();
    await expect(connectionCheck).toBeDisabled();
    await expect(inspector).not.toHaveAttribute("open", "");
    await expect(status).not.toBeVisible();
    await expect(brief).toHaveText("Off");
    await summary.focus();
    await page.keyboard.press("Enter");
    await expect(status).toBeVisible();
    await expect(metadata).toContainText("not checked");
    await page.keyboard.press("Space");
    await expect(status).not.toBeVisible();
    await toggle.check();
    await expect(status).toContainText("Enabled");
    await check.click();
    await expect(status).toContainText("offline check passed", {
      timeout: 15000,
    });
    await expect(status).toContainText("Login not checked");
    await expect(status).toContainText("Task dispatch not connected");
    await expect(brief).toHaveText("CLI verified");
    await expect(inspector).not.toHaveAttribute("open", "");
    await connectionCheck.click();
    await expect(status).toContainText(
      "Quota response observed; model execution unverified",
    );
    await expect(brief).toHaveText("Quota read");
    await expect(inspector).toHaveAttribute("open", "");
    await expect(metadata).toContainText(
      "<img src=x onerror=alert(1)> Fixture advertised model",
    );
    await expect(metadata.locator("img")).toHaveCount(0);
    await expect(metadata).toContainText("Fixture group 17");
    for (const viewport of [
      { width: 1280, height: 800 },
      { width: 900, height: 420 },
      { width: 360, height: 640 },
    ]) {
      await page.setViewportSize(viewport);
      await body.scrollIntoViewIfNeeded();
      await body.evaluate((node) => {
        node.scrollTop = 0;
      });
      await body.hover();
      await page.mouse.wheel(0, 900);
      await expect
        .poll(() => body.evaluate((node) => node.scrollTop))
        .toBeGreaterThan(0);
      await body.focus();
      await page.keyboard.press("Home");
      await expect.poll(() => body.evaluate((node) => node.scrollTop)).toBe(0);
      await page.keyboard.press("End");
      await expect
        .poll(() => body.evaluate((node) => node.scrollTop))
        .toBeGreaterThan(0);
      const bodyBox = await body.boundingBox();
      expect(bodyBox.height).toBeLessThanOrEqual(viewport.height * 0.45 + 2);
      const panelBox = await page
        .locator("#antigravity-cli-panel")
        .boundingBox();
      expect(panelBox.x).toBeGreaterThanOrEqual(0);
      expect(panelBox.x + panelBox.width).toBeLessThanOrEqual(
        viewport.width + 1,
      );
      await summary.scrollIntoViewIfNeeded();
      await summary.focus();
      await page.keyboard.press("Space");
      await expect(status).not.toBeVisible();
      await connectionCheck.focus();
      await expect(connectionCheck).toBeFocused();
      await expect(connectionCheck).toBeEnabled();
      await page.screenshot({
        path: testInfo.outputPath(
          `telemetry-closed-${viewport.width}x${viewport.height}.png`,
        ),
      });
      await summary.focus();
      await page.keyboard.press("Enter");
      await expect(status).toBeVisible();
    }
    await page.route("**/api/antigravity-cli/probe", (route) =>
      route.fulfill({
        status: 400,
        contentType: "application/json",
        body: JSON.stringify({
          success: false,
          error: "Fixture offline check failed <b>honestly</b>",
        }),
      }),
    );
    await summary.click();
    await check.click();
    await expect(brief).toHaveText("Check failed");
    await expect(inspector).toHaveAttribute("open", "");
    await expect(status).toHaveText(
      "Fixture offline check failed <b>honestly</b>",
    );
    await expect(status.locator("b")).toHaveCount(0);
    await expect(check).toBeEnabled();
    await page.unroute("**/api/antigravity-cli/probe");
    await page.setViewportSize({ width: 1280, height: 800 });
    const desktopPanel = await page
      .locator("#antigravity-cli-panel")
      .boundingBox();
    expect(desktopPanel.width).toBeGreaterThan(250);
    await page.screenshot({
      path: testInfo.outputPath("telemetry-open-feedback.png"),
    });
    await page.reload({ waitUntil: "domcontentloaded" });
    await toggle.scrollIntoViewIfNeeded();
    await expect(toggle).toBeChecked();
    await toggle.focus();
    await page.keyboard.press("Space");
    await expect(status).toContainText("Off");
    await expect(check).toBeDisabled();
    await page.setViewportSize({ width: 1024, height: 600 });
    await toggle.scrollIntoViewIfNeeded();
    await expect(toggle).toBeVisible();
    await page.setViewportSize({ width: 390, height: 844 });
    await toggle.scrollIntoViewIfNeeded();
    const panel = page.locator("#antigravity-cli-panel");
    await expect(panel).toBeVisible();
    const box = await panel.boundingBox();
    expect(box.x + box.width).toBeLessThanOrEqual(391);
    await page.screenshot({
      path: testInfo.outputPath("telemetry-mobile.png"),
    });
    expect(pageErrors).toEqual([]);
  } finally {
    lines.close();
    if (child.exitCode === null) {
      const exited = once(child, "exit");
      child.kill("SIGTERM");
      await exited;
    }
    fs.rmSync(folder, { recursive: true, force: true });
  }
});
