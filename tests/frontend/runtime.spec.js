import { expect, test } from "@playwright/test";
import { spawn } from "node:child_process";
import { once } from "node:events";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import readline from "node:readline";
import { clearTimeout, setTimeout } from "node:timers";

const serverCode = `
import server
httpd = server.ForkingHTTPServer(('127.0.0.1', 0), server.ShieldProHandler)
print('READY ' + str(httpd.server_address[1]), flush=True)
httpd.serve_forever()
`;

test("client review refuses drift and restores exact prior files", async ({
  page,
}) => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), "anisguard-deploy-ui-"));
  const project = path.join(root, "projects", "selected");
  const state = path.join(root, "state");
  fs.mkdirSync(path.join(project, ".git"), { recursive: true });
  fs.writeFileSync(path.join(project, "owner.txt"), "Preserve user content\n");
  fs.mkdirSync(state);
  fs.writeFileSync(
    path.join(state, "config.json"),
    JSON.stringify({ "cb-rotate": false }),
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
    await page.goto(`http://127.0.0.1:${port}/`, {
      waitUntil: "domcontentloaded",
    });
    await page.locator("#target-dir-input").fill(path.dirname(project));
    await page.locator("#btn-scan").click();
    await expect(page.locator("#runtime-repos label")).toHaveCount(1);
    const log = page.locator("#terminal-output");
    const config = path.join(project, ".codex", "config.toml");
    const mcp = path.join(project, ".agents", "mcp_config.json");
    const original = '# owner settings\r\n[profile]\r\nname="keep"\r\n';
    fs.mkdirSync(path.dirname(config), { recursive: true });
    fs.writeFileSync(config, original);
    // Claude Code is opt-in because it adds a file at the repository root.
    const claude = path.join(project, ".mcp.json");
    await expect(page.locator("#runtime-claude")).not.toBeChecked();
    // Client choices must stay easy to hit for people with limited dexterity.
    for (const label of await page
      .locator(".runtime-client-options label")
      .all())
      expect((await label.boundingBox()).height).toBeGreaterThanOrEqual(36);
    await page.locator("#runtime-claude").check();
    await page.locator("#btn-runtime-preview").click();
    await expect(page.locator("#deployment-review-content")).toContainText(
      claude,
    );
    await page.locator("#deployment-review-cancel").click();
    expect(fs.existsSync(claude)).toBe(false);
    await page.locator("#runtime-claude").uncheck();
    await page.locator("#btn-runtime-preview").click();
    await expect(page.locator("#deployment-review-title")).toHaveText(
      "Review client connections",
    );
    await expect(page.locator("#deployment-review-content")).toContainText(
      config,
    );
    await page.screenshot({
      path: test.info().outputPath("runtime-review.png"),
    });
    await page.locator("#deployment-review-cancel").click();
    await expect(log).toContainText("Review cancelled");
    expect(fs.existsSync(mcp)).toBe(false);
    expect(fs.readFileSync(config, "utf8")).toBe(original);
    await page.locator("#btn-runtime-apply").click();
    await expect(page.locator("#deployment-review")).toBeVisible();
    fs.appendFileSync(config, "# external edit\n");
    await page.locator("#deployment-review-apply").click();
    await expect(log).toContainText("review again");
    expect(fs.existsSync(mcp)).toBe(false);
    fs.writeFileSync(config, original);
    await page.locator("#btn-runtime-apply").click();
    await expect(page.locator("#deployment-review")).toBeVisible();
    await page.locator("#deployment-review-apply").click();
    await expect(log).toContainText("Reviewed client files applied");
    await expect(page.locator("#runtime-receipt")).not.toHaveValue("");
    expect(fs.readFileSync(config, "utf8")).toContain(
      "BEGIN ANISGUARD MANAGED MCP",
    );
    await page.locator("#btn-runtime-reverse").click();
    await expect(page.locator("#deployment-review-title")).toHaveText(
      "Review client restoration",
    );
    await page.locator("#deployment-review-apply").click();
    await expect(log).toContainText("Prior client files restored");
    await expect(log).toContainText("running state is not yet verified");
    expect(fs.readFileSync(config, "utf8")).toBe(original);
    expect(fs.existsSync(mcp)).toBe(false);
    expect(pageErrors).toEqual([]);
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
