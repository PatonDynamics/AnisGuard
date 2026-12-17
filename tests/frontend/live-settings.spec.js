import { expect, test as base } from "@playwright/test";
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

const test = base.extend({
  isolated: async ({ page }, use) => {
    const root = fs.mkdtempSync(path.join(os.tmpdir(), "anisguard-live-ui-"));
    const state = path.join(root, "state");
    const projects = ["first", "second"].map((name) =>
      path.join(root, "projects", name),
    );
    fs.mkdirSync(state);
    const config = path.join(state, "config.json");
    fs.writeFileSync(
      config,
      JSON.stringify({ "cb-rotate": false, workflow: { depth: 50 } }),
    );
    for (const project of projects) {
      fs.mkdirSync(path.join(project, ".git"), { recursive: true });
      fs.mkdirSync(path.join(project, ".agents", "memory"), {
        recursive: true,
      });
      fs.writeFileSync(
        path.join(project, ".agents", "shield_config.json"),
        '{"owner":"preserve","memory_enabled":true}\n',
      );
      fs.writeFileSync(
        path.join(project, ".agents", "memory", "episodic_memory.md"),
        "Owner memory stays unchanged\n",
      );
    }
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
          () => reject(new Error(`Backend startup timed out: ${stderr}`)),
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
      const errors = [];
      page.on("pageerror", (error) => errors.push(error.message));
      await page.route("**/api/hela-status?**", (route) =>
        route.fulfill({
          status: 501,
          json: {
            success: false,
            error: "Native status is covered by the independent flow fixture.",
          },
        }),
      );
      await page.route("**/api/live-pulse*", (route) =>
        route.fulfill({
          status: 501,
          json: {
            success: false,
            verdict: "OFF_OR_BROKEN",
            verdict_label: "OFF / BROKEN",
            headline: "Live pulse is covered by its own test suite.",
            gates: {},
          },
        }),
      );
      await page.goto(`http://127.0.0.1:${port}/`, {
        waitUntil: "domcontentloaded",
      });
      await page.locator("#target-dir-input").fill(path.dirname(projects[0]));
      await page.locator("#btn-scan").click();
      await expect(page.locator("#runtime-repos input")).toHaveCount(2);
      await page
        .locator(`#runtime-repos input[value="${projects[1]}"]`)
        .uncheck();
      await page.locator("#active-project-select").selectOption(projects[0]);
      await page.locator("#card-workflow .feature-card-header").click();
      await expect(page.locator("#workflow-card-status")).toHaveText(
        "CONTRACT LOADED",
      );
      await expect(page.locator("#live-settings-enabled")).toBeEnabled();
      await use({ projects, config, errors });
      expect(errors).toEqual([]);
    } finally {
      lines.close();
      if (child.exitCode === null && child.signalCode === null) {
        const exited = once(child, "exit");
        child.kill("SIGTERM");
        await exited;
      }
      fs.rmSync(root, { recursive: true, force: true });
    }
  },
});

test.setTimeout(60_000);

async function changeDepth(page, depth) {
  await page.locator("#slider-workflow-depth").evaluate((slider, value) => {
    slider.value = String(value);
    slider.dispatchEvent(
      new slider.ownerDocument.defaultView.Event("input", { bubbles: true }),
    );
    slider.dispatchEvent(
      new slider.ownerDocument.defaultView.Event("change", { bubbles: true }),
    );
  }, depth);
}

test("live opt-in applies saved choices and serializes rapid saves to one project", async ({
  page,
  isolated,
}) => {
  const [project, other] = isolated.projects;
  const shield = path.join(project, ".agents", "shield_config.json");
  const otherBefore = fs.readFileSync(
    path.join(other, ".agents", "shield_config.json"),
    "utf8",
  );
  await expect(page.locator("#live-settings-enabled")).not.toBeChecked();
  await changeDepth(page, 70);
  await expect
    .poll(
      () => JSON.parse(fs.readFileSync(isolated.config, "utf8")).workflow.depth,
    )
    .toBe(70);
  expect(
    JSON.parse(fs.readFileSync(shield, "utf8")).workflow_depth,
  ).toBeUndefined();
  await page.locator("#live-settings-enabled").check();
  await expect(page.locator("#live-settings-status")).toContainText(
    "Project .agents/shield_config.json updated",
  );
  await expect(page.locator("#workflow-config-status")).toHaveText(
    "MATCHES SAVED PREFERENCE",
  );
  await expect(page.locator("#workflow-hook-status")).toContainText(
    "MISSING MANAGED HOOK",
  );
  expect(JSON.parse(fs.readFileSync(shield, "utf8")).workflow_depth).toBe(70);
  const requests = [];
  page.on("request", (request) => {
    if (
      request.method() === "POST" &&
      /\/api\/(save-workflow-preference|live-settings\/preview|live-settings\/apply)$/.test(
        request.url(),
      )
    )
      requests.push(new URL(request.url()).pathname);
  });
  let release;
  let reached;
  const hold = new Promise((resolve) => {
    release = resolve;
  });
  const previewReached = new Promise((resolve) => {
    reached = resolve;
  });
  let held = false;
  await page.route("**/api/live-settings/preview", async (route) => {
    if (!held) {
      held = true;
      const response = await route.fetch();
      reached();
      await hold;
      await route.fulfill({ response });
    } else await route.continue();
  });
  await changeDepth(page, 30);
  await previewReached;
  await changeDepth(page, 70);
  await changeDepth(page, 90);
  expect(
    JSON.parse(fs.readFileSync(isolated.config, "utf8")).workflow.depth,
  ).toBe(30);
  release();
  await expect
    .poll(() => JSON.parse(fs.readFileSync(shield, "utf8")).workflow_depth)
    .toBe(90);
  expect(requests).toEqual(
    Array(3)
      .fill([
        "/api/save-workflow-preference",
        "/api/live-settings/preview",
        "/api/live-settings/apply",
      ])
      .flat(),
  );
  expect(
    fs.readFileSync(path.join(other, ".agents", "shield_config.json"), "utf8"),
  ).toBe(otherBefore);
  expect(JSON.parse(fs.readFileSync(shield, "utf8"))).toMatchObject({
    owner: "preserve",
    memory_enabled: true,
  });
  expect(
    fs.readFileSync(
      path.join(project, ".agents", "memory", "episodic_memory.md"),
      "utf8",
    ),
  ).toBe("Owner memory stays unchanged\n");
  await page.locator("#live-settings-details summary").click();
  await expect(page.locator("#live-settings-consumers")).toContainText(
    "No recent project consumer acknowledgement",
  );
  await expect(
    page.locator('[data-live-setting="hela_process_mode"]'),
  ).toContainText("startup binding unchanged");
  await page
    .locator("#live-settings-panel")
    .screenshot({ path: test.info().outputPath("live-settings.png") });
});

test("live settings previews and restores only the selected project's receipt", async ({
  page,
  isolated,
}) => {
  const [project, other] = isolated.projects;
  const shieldPath = path.join(project, ".agents", "shield_config.json");
  const otherPath = path.join(other, ".agents", "shield_config.json");
  const before = fs.readFileSync(shieldPath);
  const otherBefore = fs.readFileSync(otherPath);

  await page.locator("#live-settings-enabled").check();
  await expect(page.locator("#live-settings-status")).toContainText(
    "Project .agents/shield_config.json updated",
  );
  const receiptSelect = page.locator("#live-settings-receipt-select");
  await expect(receiptSelect.locator("option")).toHaveCount(2);
  await receiptSelect.selectOption({ index: 1 });
  await page.locator("#btn-preview-live-settings-reverse").click();
  await expect(page.locator("#live-settings-status")).toContainText(
    "Preview ready for receipt",
  );
  page.once("dialog", (dialog) => dialog.accept());
  await page.locator("#btn-reverse-live-settings").click();
  await expect(page.locator("#live-settings-status")).toContainText(
    "reversed and verified",
  );
  expect(fs.readFileSync(shieldPath)).toEqual(before);
  expect(fs.readFileSync(otherPath)).toEqual(otherBefore);
});

test("live settings restore refuses a project file changed after apply", async ({
  page,
  isolated,
}) => {
  const [project, other] = isolated.projects;
  const shieldPath = path.join(project, ".agents", "shield_config.json");
  const otherPath = path.join(other, ".agents", "shield_config.json");
  const otherBefore = fs.readFileSync(otherPath);

  await page.locator("#live-settings-enabled").check();
  await expect(page.locator("#live-settings-status")).toContainText(
    "Project .agents/shield_config.json updated",
  );
  const drifted = `${fs.readFileSync(shieldPath, "utf8")}\n`;
  fs.writeFileSync(shieldPath, drifted);
  const receiptSelect = page.locator("#live-settings-receipt-select");
  await expect(receiptSelect.locator("option")).toHaveCount(2);
  await receiptSelect.selectOption({ index: 1 });
  await page.locator("#btn-preview-live-settings-reverse").click();
  await expect(page.locator("#live-settings-status")).toContainText(
    "Changed after apply; reverse refused",
  );
  await expect(page.locator("#btn-reverse-live-settings")).toBeDisabled();
  expect(fs.readFileSync(shieldPath, "utf8")).toBe(drifted);
  expect(fs.readFileSync(otherPath)).toEqual(otherBefore);
});

test("global-context preference follows the exact-project live apply path", async ({
  page,
  isolated,
}) => {
  const [project, other] = isolated.projects;
  const otherBefore = fs.readFileSync(
    path.join(other, ".agents", "shield_config.json"),
  );
  await page.locator("#live-settings-enabled").check();
  await expect(page.locator("#live-settings-status")).toContainText(
    "Project .agents/shield_config.json updated",
  );
  await page.locator("#card-memory .feature-card-header").click();
  await page.locator("#global-context-settings summary").click();
  const mode = page.locator("#global-context-mode");
  await expect(mode).toBeEnabled();
  await mode.selectOption("session_bootstrap");
  await expect
    .poll(
      () =>
        JSON.parse(
          fs.readFileSync(
            path.join(project, ".agents", "shield_config.json"),
            "utf8",
          ),
        ).global_context_mode,
    )
    .toBe("session_bootstrap");
  await expect
    .poll(
      () =>
        JSON.parse(fs.readFileSync(isolated.config, "utf8")).global_context
          .mode,
    )
    .toBe("session_bootstrap");
  await expect(page.locator("#global-context-save-status")).toContainText(
    "written to this project's .agents/shield_config.json",
  );
  expect(
    fs.readFileSync(path.join(other, ".agents", "shield_config.json")),
  ).toEqual(otherBefore);
  await page.locator("#global-context-settings").screenshot({
    path: test.info().outputPath("global-context-live-apply.png"),
  });
});

test("saving workflow preference does not claim untouched project consumers", async ({
  page,
  isolated,
}) => {
  const [project] = isolated.projects;
  const shield = path.join(project, ".agents", "shield_config.json");
  const shieldBefore = fs.readFileSync(shield, "utf8");
  const instruction = path.join(project, "AGENTS.md");
  const hook = path.join(project, ".agents", "hooks.json");
  const instructionBefore = "# Owner instructions stay unchanged\n";
  const hookBefore = '{"owner_hook":{"preserve":true}}\n';
  fs.writeFileSync(instruction, instructionBefore);
  fs.writeFileSync(hook, hookBefore);

  await changeDepth(page, 70);
  await expect(page.locator("#guided-preference-status")).toContainText(
    "Working style saved in the starting template only.",
  );
  await expect
    .poll(
      () => JSON.parse(fs.readFileSync(isolated.config, "utf8")).workflow.depth,
    )
    .toBe(70);
  await expect(page.locator("#workflow-config-status")).toHaveText(
    "LEGACY WITHOUT WORKFLOW CONTRACT",
  );
  await expect(page.locator("#workflow-instruction-status")).toHaveText(
    "MISSING MANAGED BLOCK",
  );
  await expect(page.locator("#workflow-hook-status")).toContainText(
    "MISSING MANAGED HOOK",
  );
  expect(fs.readFileSync(shield, "utf8")).toBe(shieldBefore);
  expect(fs.readFileSync(instruction, "utf8")).toBe(instructionBefore);
  expect(fs.readFileSync(hook, "utf8")).toBe(hookBefore);
});

test("live settings readback requires a selected applicable consumer", async ({
  page,
  isolated,
}) => {
  const [project] = isolated.projects;
  const response = await page.request.get(
    new URL(
      `/api/live-settings?dir=${encodeURIComponent(project)}`,
      page.url(),
    ).toString(),
  );
  const report = await response.json();
  expect(report.success).toBe(true);
  const acknowledgementDir = path.join(
    project,
    ".agents",
    "working",
    "live-settings-consumers",
  );
  fs.mkdirSync(acknowledgementDir, { recursive: true });
  const acknowledgement = {
    schema_version: 1,
    repo_scope: project,
    source_hash: report.saved.project.source_hash,
    live_settings_revision: report.saved.project.live_settings_revision,
    config_valid: true,
    operation_success: true,
    observed_at: "2026-10-20T12:00:00Z",
  };
  fs.writeFileSync(
    path.join(acknowledgementDir, "native-101-owner.json"),
    JSON.stringify({
      ...acknowledgement,
      consumer: "owner-codex",
      client_name: "owner-codex",
      session_id: "owner-conversation-1",
      pid: process.pid,
      operation: "query_memory",
      effective: { workflow_depth: 25 },
    }),
  );
  fs.writeFileSync(
    path.join(acknowledgementDir, "native-202-inspector.json"),
    JSON.stringify({
      ...acknowledgement,
      consumer: "diagnostic-inspector",
      client_name: "anisguard-ui",
      session_id: "inspection-session-1",
      pid: 2147483647,
      operation: "get_memory_status",
      observed_at: "2026-10-20T12:01:00Z",
      effective: { workflow_depth: 75 },
    }),
  );
  fs.writeFileSync(
    path.join(acknowledgementDir, "native-303-failed.json"),
    JSON.stringify({
      ...acknowledgement,
      consumer: "failed-codex",
      client_name: "codex",
      session_id: "failed-operation-session",
      pid: process.pid,
      operation: "query_memory",
      config_valid: false,
      operation_success: true,
      operation_state: "failed",
      observed_at: "2026-10-20T12:02:00Z",
      effective: { workflow_depth: 99 },
    }),
  );

  await page.locator("#btn-refresh-live-settings").click();
  await expect(
    page.locator("#live-settings-consumer-select option"),
  ).toHaveCount(4);
  await page.locator("#live-settings-details summary").click();
  await expect(page.locator("#live-settings-consumers")).toContainText(
    "Select one to inspect",
  );
  const selector = page.locator("#live-settings-consumer-select");
  const options = await selector.locator("option").allTextContents();
  const diagnosticIndex = options.findIndex((option) =>
    option.includes("diagnostic-inspector"),
  );
  const ownerIndex = options.findIndex((option) =>
    option.includes("owner-codex"),
  );
  expect(diagnosticIndex).toBeGreaterThan(0);
  expect(ownerIndex).toBeGreaterThan(0);
  const failedIndex = options.findIndex((option) =>
    option.includes("failed-codex"),
  );
  expect(failedIndex).toBeGreaterThan(0);
  expect(options[failedIndex]).toContain("source current");
  expect(options[failedIndex]).toContain("operation failed");

  await selector.selectOption({ label: options[diagnosticIndex] });
  const workflowValue = page.locator(
    '[data-live-setting="workflow_depth"] td:nth-child(4)',
  );
  await expect(workflowValue).toContainText(
    "Not applicable: diagnostic UI inspection is not a consuming operation",
  );
  await expect(selector).toContainText("inspection-session-1");
  await expect(workflowValue).not.toContainText("75");
  await expect(page.locator("#live-settings-consumers")).toContainText(
    "1 diagnostic",
  );

  await selector.selectOption({ label: options[failedIndex] });
  await expect(workflowValue).toContainText(
    "Not applicable: operation success was not confirmed",
  );
  await expect(workflowValue).not.toContainText("99");
  await expect(page.locator("#live-settings-consumers")).toContainText(
    "source current",
  );
  await expect(page.locator("#live-settings-consumers")).toContainText(
    "operation failed",
  );

  await selector.selectOption({ label: options[ownerIndex] });
  await expect(workflowValue).toHaveText("25");
  await expect(page.locator("#live-settings-consumers")).toContainText(
    "query_memory",
  );
  await expect(page.locator("#live-settings-consumers")).toContainText(
    /PID \d+ present; identity unverified|process state unavailable/,
  );
  await expect(page.locator("#live-settings-consumers")).toContainText(
    "owner-conversation-1",
  );
  await expect(page.locator("#live-settings-consumers")).toContainText(
    "Host loading and behavior acceptance remain unverified",
  );
});

test("changing selection cancels delayed preview and turns scoped opt-in off", async ({
  page,
  isolated,
}) => {
  const [first, second] = isolated.projects;
  const firstBefore = fs.readFileSync(
    path.join(first, ".agents", "shield_config.json"),
    "utf8",
  );
  const secondBefore = fs.readFileSync(
    path.join(second, ".agents", "shield_config.json"),
    "utf8",
  );
  let release;
  let reached;
  const hold = new Promise((resolve) => {
    release = resolve;
  });
  const previewReached = new Promise((resolve) => {
    reached = resolve;
  });
  let applyCount = 0;
  await page.route("**/api/live-settings/preview", async (route) => {
    const response = await route.fetch();
    reached();
    await hold;
    await route.fulfill({ response });
  });
  page.on("request", (request) => {
    if (request.url().endsWith("/api/live-settings/apply")) applyCount++;
  });
  await page.locator("#live-settings-enabled").check();
  await previewReached;
  await page.locator(`#runtime-repos input[value="${second}"]`).check();
  await expect(page.locator("#live-settings-enabled")).toBeChecked();
  await page.locator(`#runtime-repos input[value="${first}"]`).uncheck();
  await page.locator("#active-project-select").selectOption(second);
  await expect(page.locator("#live-settings-enabled")).toBeEnabled();
  await expect(page.locator("#live-settings-enabled")).not.toBeChecked();
  release();
  await page.locator("#btn-refresh-live-settings").click();
  await expect(page.locator("#live-settings-scope")).toContainText(second);
  await changeDepth(page, 30);
  await expect
    .poll(
      () => JSON.parse(fs.readFileSync(isolated.config, "utf8")).workflow.depth,
    )
    .toBe(30);
  expect(applyCount).toBe(0);
  expect(
    fs.readFileSync(path.join(first, ".agents", "shield_config.json"), "utf8"),
  ).toBe(firstBefore);
  expect(
    fs.readFileSync(path.join(second, ".agents", "shield_config.json"), "utf8"),
  ).toBe(secondBefore);
});

test("delayed apply reports its original project after the selection changes", async ({
  page,
  isolated,
}) => {
  const [first, second] = isolated.projects;
  const firstPath = path.join(first, ".agents", "shield_config.json");
  const secondPath = path.join(second, ".agents", "shield_config.json");
  const secondBefore = fs.readFileSync(secondPath, "utf8");
  await page.locator("#live-settings-enabled").check();
  await expect(page.locator("#live-settings-status")).toContainText(
    "Project .agents/shield_config.json updated",
  );

  let release;
  let intercepted;
  const reached = new Promise((resolve) => {
    intercepted = resolve;
  });
  const hold = new Promise((resolve) => {
    release = resolve;
  });
  await page.route("**/api/live-settings/apply", async (route) => {
    const response = await route.fetch();
    intercepted();
    await hold;
    await route.fulfill({ response });
  });
  await changeDepth(page, 30);
  await reached;
  await page.locator(`#runtime-repos input[value="${second}"]`).check();
  await page.locator(`#runtime-repos input[value="${first}"]`).uncheck();
  await page.locator("#active-project-select").selectOption(second);
  release();

  await expect(page.locator("#guided-preference-status")).toContainText(
    `${first}/.agents/shield_config.json`,
  );
  await expect(page.locator("#guided-preference-status")).not.toContainText(
    "No project file was changed",
  );
  await expect
    .poll(() => JSON.parse(fs.readFileSync(firstPath, "utf8")).workflow_depth)
    .toBe(30);
  expect(fs.readFileSync(secondPath, "utf8")).toBe(secondBefore);
});

test("settings controls remain scrollable and keyboard reachable across viewports", async ({
  page,
  isolated,
}) => {
  void isolated;
  const toggle = page.locator("#live-settings-enabled");
  if (!(await toggle.isVisible()))
    await page.locator("#card-workflow .feature-card-header").click();
  await expect(toggle).toBeVisible();
  await toggle.scrollIntoViewIfNeeded();
  await page.setViewportSize({ width: 1280, height: 800 });
  await page.locator("#live-settings-panel").screenshot({
    path: test.info().outputPath("live-settings-normal.png"),
  });

  const beforeWheel = await page.evaluate(() => window.scrollY);
  await page.mouse.move(800, 600);
  await page.mouse.wheel(0, 600);
  await expect
    .poll(() => page.evaluate(() => window.scrollY))
    .toBeGreaterThan(beforeWheel);
  await toggle.focus();
  await expect(toggle).toBeFocused();
  await page.keyboard.press("Tab");
  await expect(page.locator(":focus")).not.toHaveCount(0);

  await page.setViewportSize({ width: 1280, height: 560 });
  await toggle.scrollIntoViewIfNeeded();
  await page.locator("#live-settings-panel").screenshot({
    path: test.info().outputPath("live-settings-short.png"),
  });
  let bounds = await toggle.boundingBox();
  expect(bounds).not.toBeNull();
  expect(bounds.y).toBeGreaterThanOrEqual(0);
  expect(bounds.y + bounds.height).toBeLessThanOrEqual(560);

  await page.setViewportSize({ width: 390, height: 844 });
  await toggle.scrollIntoViewIfNeeded();
  await page.locator("#live-settings-panel").screenshot({
    path: test.info().outputPath("live-settings-narrow.png"),
  });
  bounds = await toggle.boundingBox();
  expect(bounds).not.toBeNull();
  expect(bounds.x).toBeGreaterThanOrEqual(0);
  expect(bounds.x + bounds.width).toBeLessThanOrEqual(390);
  expect(bounds.y).toBeGreaterThanOrEqual(0);
  expect(bounds.y + bounds.height).toBeLessThanOrEqual(844);
  await expect(toggle).toBeEnabled();
});

test("apply refusal stays visible while saved choices and later retries survive", async ({
  page,
  isolated,
}) => {
  await page.locator("#live-settings-enabled").check();
  await expect(page.locator("#live-settings-status")).toContainText(
    "Project .agents/shield_config.json updated",
  );
  await page.route("**/api/live-settings/apply", (route) =>
    route.fulfill({
      status: 409,
      json: { success: false, error: "Project changed during preview" },
    }),
  );
  await changeDepth(page, 30);
  await expect(page.locator("#live-settings-status")).toContainText(
    "Live apply was not confirmed",
  );
  expect(
    JSON.parse(fs.readFileSync(isolated.config, "utf8")).workflow.depth,
  ).toBe(30);
  expect(
    JSON.parse(
      fs.readFileSync(
        path.join(isolated.projects[0], ".agents", "shield_config.json"),
        "utf8",
      ),
    ).workflow_depth,
  ).toBe(50);
  await expect(page.locator("#workflow-preference-status")).toHaveText("SAVED");
  await page.unroute("**/api/live-settings/apply");
  await changeDepth(page, 70);
  await expect
    .poll(
      () =>
        JSON.parse(
          fs.readFileSync(
            path.join(isolated.projects[0], ".agents", "shield_config.json"),
            "utf8",
          ),
        ).workflow_depth,
    )
    .toBe(70);
  await expect(page.locator("#live-settings-status")).toContainText(
    "Project .agents/shield_config.json updated",
  );
});
