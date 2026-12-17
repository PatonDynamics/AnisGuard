import { expect, test } from "@playwright/test";
import { spawn } from "node:child_process";
import { once } from "node:events";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import readline from "node:readline";
import { clearTimeout, setTimeout } from "node:timers";
import { URL } from "node:url";

const serverCode = `
import server
httpd = server.ForkingHTTPServer(('127.0.0.1', 0), server.ShieldProHandler)
print('READY ' + str(httpd.server_address[1]), flush=True)
httpd.serve_forever()
`;

test("settings readback follows the selected project and ignores delayed responses", async ({
  page,
}) => {
  test.setTimeout(90_000);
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
    await page.route("**/api/hela-status?**", (route) =>
      route.fulfill({
        status: 501,
        json: {
          success: false,
          error: "Native status is covered by the independent flow fixture.",
        },
      }),
    );
    await page.goto(`http://127.0.0.1:${port}/`, {
      waitUntil: "domcontentloaded",
    });
    await page.locator("#target-dir-input").fill(path.dirname(project));
    await page.locator("#btn-scan").click();
    await expect(page.locator("#runtime-repos label")).toHaveCount(1);
    await page.locator("#active-project-select").selectOption(project);
    await page.locator("#card-workflow .feature-card-header").click();
    const details = page.locator("#settings-state-details");
    await details.locator("summary").click();
    await expect(page.locator("#settings-state-scope")).toContainText(project);
    const row = page.locator('[data-setting="workflow_depth"]');
    await expect(row).toContainText("not written");
    const second = path.join(path.dirname(project), "second");
    fs.mkdirSync(path.join(second, ".git"), { recursive: true });
    fs.mkdirSync(path.join(second, ".agents"));
    fs.mkdirSync(path.join(second, ".codex"));
    fs.writeFileSync(
      path.join(second, ".agents", "shield_config.json"),
      JSON.stringify({ workflow_depth: 30 }),
    );
    fs.writeFileSync(
      path.join(second, ".codex", "config.toml"),
      `[mcp_servers.anisguard]\ncommand = "/wrong/gem-core"\nargs = ["mcp", "--old"]\ncwd = ${JSON.stringify(second)}\nenabled = false\n[mcp_servers.anisguard.env]\nANISGUARD_REPO_ROOT = ${JSON.stringify(second)}\nANISGUARD_HELA_MODE = "learn"\n`,
    );
    fs.writeFileSync(
      path.join(state, "config.json"),
      JSON.stringify({ workflow: { depth: 70 }, "slider-context": "50" }),
    );
    await page.locator("#btn-scan").click();
    await expect(page.locator("#runtime-repos input")).toHaveCount(2);
    // A same-folder refresh preserves the explicit selection; new projects
    // are not silently added to an existing selected set.
    const firstBox = page.locator("#runtime-repos input");
    expect(
      await firstBox.evaluateAll((nodes) =>
        nodes.filter((n) => n.checked).map((n) => n.value),
      ),
    ).toEqual([project]);
    await page.locator(`#runtime-repos input[value="${second}"]`).check();
    await page.locator(`#runtime-repos input[value="${project}"]`).uncheck();
    await page.locator("#active-project-select").selectOption(second);
    await expect(page.locator("#settings-state-scope")).toContainText(second);
    await expect(row).toContainText("70");
    await expect(row).toContainText("30");
    await expect(row).toContainText("differs");
    await expect(page.locator("#settings-state-bindings")).toContainText(
      "server command differs",
    );
    await expect(page.locator("#settings-state-bindings")).toContainText(
      "startup arguments differ",
    );
    await expect(page.locator("#settings-state-bindings")).toContainText(
      "server is disabled",
    );
    await details.screenshot({
      path: test.info().outputPath("settings-state.png"),
    });
    await page.locator("#btn-scan").click();
    await expect(
      page.locator(`#runtime-repos input[value="${project}"]`),
    ).not.toBeChecked();
    await expect(
      page.locator(`#runtime-repos input[value="${second}"]`),
    ).toBeChecked();
    const original = fs.readFileSync(
      path.join(second, ".agents", "shield_config.json"),
      "utf8",
    );
    let release;
    let intercepted;
    const reached = new Promise((resolve) => {
      intercepted = resolve;
    });
    const hold = new Promise((resolve) => {
      release = resolve;
    });
    await page.route("**/api/settings-state?**", async (route) => {
      if (new URL(route.request().url()).searchParams.get("dir") === second) {
        const response = await route.fetch();
        intercepted();
        await hold;
        await route.fulfill({ response });
      } else await route.continue();
    });
    await page.locator("#btn-refresh-settings-state").click();
    await reached;
    await page.locator(`#runtime-repos input[value="${project}"]`).check();
    await page.locator(`#runtime-repos input[value="${second}"]`).uncheck();
    await page.locator("#active-project-select").selectOption(project);
    await expect(page.locator("#settings-state-scope")).toContainText(project);
    release();
    await expect(page.locator("#settings-state-scope")).not.toContainText(
      second,
    );
    await page.unroute("**/api/settings-state?**");
    expect(
      fs.readFileSync(
        path.join(second, ".agents", "shield_config.json"),
        "utf8",
      ),
    ).toBe(original);
    await page.reload({ waitUntil: "domcontentloaded" });
    await page.locator("#target-dir-input").fill(second);
    await page.locator("#btn-scan").click();
    await page.locator("#active-project-select").selectOption(second);
    await page.locator("#card-workflow .feature-card-header").click();
    await page.locator("#settings-state-details summary").click();
    await expect(page.locator("#settings-state-scope")).toContainText(second);
    await expect(row).toContainText("30");
    await expect(page.locator("#settings-state-running")).toContainText(
      "No exact-project running settings verified",
    );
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
