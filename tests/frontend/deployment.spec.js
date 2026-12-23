import { expect, test } from "@playwright/test";
import { spawn } from "node:child_process";
import { once } from "node:events";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import readline from "node:readline";
import { clearTimeout, setTimeout } from "node:timers";

// Only native indexing and the scheduler are inert. Preview rendering, the
// actual receipted writes, HTTP result and UI interaction use product code.
const serverCode = `
import os, sys
import server
from tests.test_scheduler_transaction import FakeTransport
from pathlib import Path
transport = FakeTransport(Path(server.user_home()))
class Handler(server.ShieldProHandler):
    def _scheduler_transport(self):
        return transport
    def _stream_deployment(self, command):
        return super()._stream_deployment([sys.executable, '-c',
            "import sys; print('inert indexer'); print('test diagnostic', file=sys.stderr); sys.exit(" + os.environ['TEST_DEPLOY_EXIT'] + ")"])
httpd = server.ForkingHTTPServer(('127.0.0.1', 0), Handler)
print('READY ' + str(httpd.server_address[1]), flush=True)
httpd.serve_forever()
`;

async function openDeploymentReview(page) {
  const [response] = await Promise.all([
    page.waitForResponse(
      (response) =>
        response.url().endsWith("/api/deployment-plan") &&
        response.request().postDataJSON().action === "preview",
    ),
    page.locator("#btn-deploy").click(),
  ]);
  expect(response.ok()).toBe(true);
  await expect(page.locator("#deployment-review")).toBeVisible();
}

for (const exitCode of [0, 7]) {
  test(`deployment UI follows real HTTP child exit ${exitCode}`, async ({
    page,
  }) => {
    test.setTimeout(90_000);
    const root = fs.mkdtempSync(path.join(os.tmpdir(), "anisguard-deploy-ui-"));
    const project = path.join(root, "projects", "selected");
    const state = path.join(root, "state");
    fs.mkdirSync(path.join(project, ".git"), { recursive: true });
    fs.writeFileSync(
      path.join(project, "owner.txt"),
      "Preserve user content\n",
    );
    const memory = path.join(project, ".agents", "memory");
    fs.mkdirSync(memory, { recursive: true });
    const episodes =
      "Owner memory header\n\n" +
      [1, 2, 3, 4]
        .map((n) => `### Episode ${n}\nUnique decision ${n}\n\n`)
        .join("");
    const archive = "Owner archive header\n";
    fs.writeFileSync(path.join(memory, "episodic_memory.md"), episodes);
    fs.writeFileSync(path.join(memory, "archival_memory.md"), archive);
    fs.mkdirSync(state);
    fs.writeFileSync(
      path.join(state, "config.json"),
      JSON.stringify({
        "cb-autosweep": true,
        "cb-rotate": true,
        "slider-episodes": "2",
      }),
    );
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
        ANISGUARD_USER_HOME: root,
        ANISGUARD_STATE_DIR: state,
        TEST_DEPLOY_EXIT: String(exitCode),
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
          () => reject(new Error(`Test backend startup timed out: ${stderr}`)),
          10000,
        );
        lines.on("line", (line) => {
          if (line.startsWith("READY ")) {
            clearTimeout(timeout);
            resolve(Number(line.slice(6)));
          }
        });
        child.once("error", (error) => {
          clearTimeout(timeout);
          reject(error);
        });
        child.once("exit", () => {
          clearTimeout(timeout);
          reject(new Error(stderr));
        });
      });
      const pageErrors = [];
      page.on("pageerror", (error) => pageErrors.push(error.message));
      await page.goto(
        `http://127.0.0.1:${port}/?dir=${encodeURIComponent(project)}`,
        {
          waitUntil: "domcontentloaded",
        },
      );
      await expect(page.locator("#slider-episodes")).toHaveValue("2");
      await page.locator("#target-dir-input").fill(path.dirname(project));
      await page.locator("#btn-scan").click();
      await expect(page.locator("#runtime-repos label")).toHaveCount(1);
      await page.evaluate(
        "window.__chimes = 0; synth.playSuccessChime = () => { window.__chimes += 1; }",
      );
      if (exitCode === 0) {
        await openDeploymentReview(page);
        await expect(page.locator("#deployment-review")).toContainText(
          "included in the reviewed file changes and recovery receipt",
        );
        expect(
          fs.readFileSync(path.join(memory, "episodic_memory.md"), "utf8"),
        ).toBe(episodes);

        await page.screenshot({
          path: test.info().outputPath("deployment-preview.png"),
        });
        await page.locator("#deployment-review-cancel").click();
        await expect(page.locator("#btn-deploy")).toBeEnabled();
        expect(fs.existsSync(path.join(project, "AGENTS.md"))).toBe(false);
      }
      await openDeploymentReview(page);
      await expect(page.locator("#deployment-review-content")).toContainText(
        project,
      );
      await expect(page.locator("#deployment-review-content")).toContainText(
        "reviewed settings snapshot until another explicit apply",
      );
      expect(fs.existsSync(path.join(project, "AGENTS.md"))).toBe(false);
      const [response] = await Promise.all([
        page.waitForResponse(
          (response) =>
            response.url().endsWith("/api/deployment-plan") &&
            response.request().postDataJSON().action === "apply",
        ),
        page.locator("#deployment-review-apply").click(),
      ]);
      const output = await response.text();
      const result = JSON.parse(
        output.trim().split("\n").at(-1).slice("[DEPLOYMENT_RESULT] ".length),
      );
      expect(result.script_exit_code).toBe(exitCode);
      expect(result.scheduler_applied).toBe(exitCode === 0);
      const log = page.locator("#terminal-output");
      await expect(log).toContainText(
        exitCode === 0
          ? "Deployment completed"
          : "Deployment completion was not confirmed",
      );
      await expect(log).toContainText("test diagnostic");
      expect(await page.evaluate(() => window.__chimes)).toBe(
        exitCode === 0 ? 1 : 0,
      );
      await expect(page.locator("#btn-deploy")).toBeEnabled();
      expect(pageErrors).toEqual([]);
      expect(fs.readFileSync(path.join(project, "owner.txt"), "utf8")).toBe(
        "Preserve user content\n",
      );
      expect(fs.existsSync(path.join(project, "AGENTS.md"))).toBe(true);
      expect(
        fs.readFileSync(path.join(memory, "episodic_memory.md"), "utf8"),
      ).not.toContain("Unique decision 1");
      expect(
        fs.readFileSync(path.join(memory, "archival_memory.md"), "utf8"),
      ).toContain("Unique decision 1");

      await expect(page.locator("#deployment-receipt")).not.toHaveValue("");
      await page.locator(".deployment-recovery summary").click();
      await page.locator("#btn-review-deployment-undo").click();
      await expect(page.locator("#deployment-review")).toBeVisible();
      await page.locator("#deployment-review-apply").click();
      await expect(log).toContainText("Reviewed files restored");
      expect(fs.existsSync(path.join(project, "AGENTS.md"))).toBe(false);
      expect(
        fs.readFileSync(path.join(memory, "episodic_memory.md"), "utf8"),
      ).toBe(episodes);
      expect(
        fs.readFileSync(path.join(memory, "archival_memory.md"), "utf8"),
      ).toBe(archive);
      const timer = path.join(
        root,
        ".config/systemd/user/anisguard-autoshield.timer",
      );
      if (exitCode === 0) {
        // File restoration leaves the separately reviewed schedule applied.
        expect(fs.existsSync(timer)).toBe(true);
        await page.locator("#btn-review-scheduler-undo").click();
        await expect(page.locator("#deployment-review-title")).toHaveText(
          "Review schedule restoration",
        );
        await expect(page.locator("#deployment-review-content")).toContainText(
          '"prior_enabled": false',
        );
        await page.locator("#deployment-review-cancel").click();
        expect(fs.existsSync(timer)).toBe(true);
        await expect(page.locator("#btn-review-scheduler-undo")).toBeEnabled();
        await page.locator("#btn-review-scheduler-undo").click();
        await expect(page.locator("#deployment-review-apply")).toHaveText(
          "Restore reviewed schedule",
        );
        await page.screenshot({
          path: test.info().outputPath("scheduler-restoration.png"),
        });
        await page.locator("#deployment-review-apply").click();
        await expect(log).toContainText("Reviewed schedule restored");
        expect(fs.existsSync(timer)).toBe(false);
        expect(fs.readFileSync(path.join(project, "owner.txt"), "utf8")).toBe(
          "Preserve user content\n",
        );
      } else {
        expect(fs.existsSync(timer)).toBe(false);
      }
    } finally {
      lines.close();
      if (child.exitCode === null && child.signalCode === null) {
        const exited = once(child, "exit");
        child.kill("SIGTERM");
        await exited;
      }
      // The deployed child may still be flushing files into its temp project
      // when it exits; retry instead of failing the test on ENOTEMPTY.
      fs.rmSync(root, {
        recursive: true,
        force: true,
        maxRetries: 10,
        retryDelay: 200,
      });
    }
  });
}
