import { expect, test } from "@playwright/test";
import { spawn } from "node:child_process";
import { once } from "node:events";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import readline from "node:readline";
import { clearTimeout, setTimeout } from "node:timers";

const serverCode = `
from pathlib import Path
import server
from tests.test_scheduler_transaction import FakeTransport
transport = FakeTransport(Path(server.user_home()))
class Handler(server.ShieldProHandler):
    def _scheduler_transport(self): return transport
httpd = server.ForkingHTTPServer(('127.0.0.1', 0), Handler)
print('READY ' + str(httpd.server_address[1]), flush=True)
httpd.serve_forever()
`;

for (const { width, height } of [
  { width: 1280, height: 800 },
  { width: 1024, height: 420 },
  { width: 390, height: 700 },
]) {
  test(`reviewed live policy and store-only save at ${width}x${height}`, async ({
    page,
  }) => {
    const root = fs.mkdtempSync(path.join(os.tmpdir(), "anisguard-editor-ui-"));
    const state = path.join(root, ".anisguard");
    const profile = path.join(root, ".config/Code/User/settings.json");
    fs.mkdirSync(state);
    fs.mkdirSync(path.dirname(profile), { recursive: true });
    const original =
      '{"owner": "preserve", "github.copilot.advanced": {"authPermissions": "owner"}}\n';
    fs.writeFileSync(profile, original);
    const configPath = path.join(state, "config.json");
    fs.writeFileSync(configPath, JSON.stringify({ "cb-liveenforce": true }));
    const localPython = path.join(
      process.cwd(),
      ".venv",
      process.platform === "win32" ? "Scripts/python.exe" : "bin/python",
    );
    const python =
      process.env.PYTHON ||
      (fs.existsSync(localPython)
        ? localPython
        : process.platform === "win32"
          ? "python"
          : "python3");
    const child = spawn(python, ["-c", serverCode], {
      cwd: process.cwd(),
      env: {
        ...process.env,
        HOME: root,
        ANISGUARD_USER_HOME: root,
        ANISGUARD_STATE_DIR: state,
      },
      stdio: ["ignore", "pipe", "pipe"],
    });
    let stderr = "";
    child.stderr.on("data", (data) => {
      stderr += data.toString();
    });
    const lines = readline.createInterface({ input: child.stdout });
    try {
      const port = await new Promise((resolve, reject) => {
        const timeout = setTimeout(
          () => reject(new Error(stderr || "Backend startup timed out")),
          10000,
        );
        lines.on("line", (line) => {
          if (line.startsWith("READY ")) {
            clearTimeout(timeout);
            resolve(Number(line.slice(6)));
          }
        });
        child.once("error", reject);
        child.once("exit", () => {
          clearTimeout(timeout);
          reject(new Error(stderr));
        });
      });
      await page.setViewportSize({ width, height });
      const errors = [];
      page.on("pageerror", (error) => errors.push(error.message));
      await page.goto(`http://127.0.0.1:${port}/`, {
        waitUntil: "domcontentloaded",
      });
      await page.locator("#view-advanced").click();
      await page.locator("#card-vscode .feature-card-header").click();
      await expect(page.locator("#editor-live-status")).toContainText(
        "stopped",
      );
      await expect(page.locator("#editor-live-status")).toContainText(
        "Saved choice: on.",
      );
      await expect(page.locator("#editor-live-status")).toContainText(
        "After a server restart, review this policy again before starting it.",
      );
      await expect(page.locator("#cb-liveenforce")).toBeChecked();
      await page.locator("#btn-editor-live-apply").click();
      await expect(page.locator("#deployment-review-title")).toHaveText(
        "Review live settings policy",
      );
      await expect(page.locator("#deployment-review-content")).toContainText(
        profile,
      );
      await expect(page.locator("#deployment-review-content")).toContainText(
        "Saving choices alone does not change it",
      );
      expect(fs.readFileSync(profile, "utf8")).toBe(original);
      await page.locator("#deployment-review-cancel").click();
      await expect(page.locator("#btn-editor-live-apply")).toBeEnabled();
      await expect(page.locator("#editor-live-status")).toContainText(
        "stopped",
      );
      await page.locator("#btn-editor-live-apply").click();
      await page.locator("#deployment-review-apply").click();
      await expect(page.locator("#editor-live-status")).toContainText(
        "running",
      );
      expect(fs.readFileSync(profile, "utf8")).toBe(original);

      // A real UI save changes durable intent while the applied worker stays on.
      await page.locator('label[for="cb-liveenforce"]').click();
      const saved = page.waitForResponse((response) =>
        response.url().endsWith("/api/save-config"),
      );
      await page.locator("#btn-apply-features").click();
      expect((await saved).ok()).toBe(true);
      expect(
        JSON.parse(fs.readFileSync(configPath, "utf8"))["cb-liveenforce"],
      ).toBe(false);
      await page.locator("#btn-editor-live-refresh").click();
      await expect(page.locator("#editor-live-status")).toContainText(
        "running",
      );
      expect(fs.readFileSync(profile, "utf8")).toBe(original);
      await page.locator("#btn-editor-live-stop").click();
      await expect(page.locator("#btn-editor-live-stop")).toBeEnabled();
      await page.locator("#btn-editor-live-refresh").click();
      await expect(page.locator("#editor-live-status")).toContainText(
        "stopped",
      );
      await expect(page.locator("#terminal-output")).toContainText(
        "Stop requested",
      );
      await page.locator("#card-vscode").screenshot({
        path: test.info().outputPath("editor-live-controls.png"),
      });
      expect(fs.readFileSync(profile, "utf8")).toBe(original);
      expect(errors).toEqual([]);
      const bounds = await page.locator(".editor-live-actions").boundingBox();
      const controls = await page.locator(".editor-live-actions button").all();
      for (const control of controls) {
        const box = await control.boundingBox();
        expect(box.x + box.width).toBeLessThanOrEqual(
          bounds.x + bounds.width + 1,
        );
      }
    } finally {
      lines.close();
      if (child.exitCode === null && child.signalCode === null) {
        const exited = once(child, "exit");
        child.kill("SIGTERM");
        await exited;
      }
      fs.rmSync(root, { recursive: true, force: true });
    }
  });
}
