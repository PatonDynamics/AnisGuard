import { expect, test } from "@playwright/test";
import { execFileSync, spawn } from "node:child_process";
import { once } from "node:events";
import crypto from "node:crypto";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import readline from "node:readline";
import { setTimeout, clearTimeout } from "node:timers";

test("whole programme stays visible, searchable and scrollable; CLI metadata uses its explicit gate", async ({
  page,
}) => {
  test.setTimeout(90000);
  const folder = fs.mkdtempSync(path.join(os.tmpdir(), "anisguard-programme-"));
  const workspace = path.join(folder, "workspace");
  fs.mkdirSync(workspace);
  const runtime = path.join(folder, "programme-runtime");
  execFileSync(
    "python3",
    ["-m", "tests.programme_fixture", "--root", runtime],
    {
      cwd: process.cwd(),
      stdio: "pipe",
    },
  );
  // Real, finite checker inputs; these are test source files, not mocked status.
  const verificationPaths = [
    "anisguard/controller/context_controller_intent.py",
    "scripts/export_public_source.py",
    "scripts/generate_capability_docs.py",
    "tests/programme_fixture.py",
    "tests/test_native_runtime_boundaries.py",
    "tests/test_source_export.py",
  ];
  for (const relative of verificationPaths) {
    const target = path.join(runtime, relative);
    fs.mkdirSync(path.dirname(target), { recursive: true });
    fs.writeFileSync(target, "VALUE = 1\n");
  }
  fs.writeFileSync(
    path.join(runtime, "pyproject.toml"),
    "[tool.ruff]\nline-length = 79\n",
  );
  const fixtureLedgerPath = path.join(runtime, "capability_ledger.json");
  const ledger = JSON.parse(fs.readFileSync(fixtureLedgerPath, "utf8"));
  const catalogue = JSON.parse(
    fs.readFileSync("capability_ledger.json", "utf8"),
  );
  const sourceCommit =
    catalogue.source_export?.source_commit ??
    execFileSync("git", ["rev-parse", "HEAD"], { encoding: "utf8" }).trim();
  const ledgerHash = crypto
    .createHash("sha256")
    .update(fs.readFileSync(fixtureLedgerPath))
    .digest("hex");
  const open = ledger.tasks.filter((task) => task.state !== "done").length;
  const done = ledger.tasks.length - open;
  const stateCount = (state) =>
    ledger.tasks.filter((task) => task.state === state).length;
  const progress = ledger.completion_programme.progress_tracking;
  const expectedOutcomeIds = ["T707", "T708", "T709", "T710"];
  expect(progress.outcomes.map((outcome) => outcome.task_id)).toEqual(
    expectedOutcomeIds,
  );
  const accepted = progress.outcomes.filter(
    (outcome) => outcome.accepted === true,
  ).length;
  const total = expectedOutcomeIds.length;
  const percent = Math.round((accepted / total) * 100);
  expect(progress.metric).toMatchObject({ accepted, total, percent });
  // The validated ledger is chronological; its last appended record is newest,
  // including when several real milestones share one date.
  const latest = progress.work_log.at(-1);
  const latestSnapshot = progress.snapshots.at(-1);
  const comparison = progress.comparison;
  const fromSnapshot = progress.snapshots.find(
    (snapshot) => snapshot.date === comparison.from,
  );
  const toSnapshot = progress.snapshots.find(
    (snapshot) => snapshot.date === comparison.to,
  );
  const child = spawn(
    fs.existsSync(".venv/bin/python")
      ? path.resolve(".venv/bin/python")
      : "python3",
    [
      "-u",
      "-c",
      `
import os
import server
server.BASE_DIR = os.environ['ANISGUARD_TASK_GUIDANCE_ROOT']
server._base_dir = lambda: os.environ['ANISGUARD_PROGRAMME_RUNTIME_ROOT']
server.antigravity_cli.status = lambda root, enabled=False: {'success': True, 'enabled': enabled, 'installed': True, 'supported': True, 'probe_available': True, 'version_observed': '1.4.2', 'offline_probe': 'passed', 'models': [], 'quotas': []}
server.antigravity_cli.connection_probe = lambda root, enabled: {**server.antigravity_cli.status(root, enabled), 'connection_metadata':'observed', 'models':[{'id':'gemini-4-argon-medium','label':'Argon'}], 'quotas':[{'group':'Gemini 4 Argon','period':'Weekly','remaining_percent':71,'resets_at':'2026-10-25T00:44:47Z'}]}
httpd = server.ForkingHTTPServer(('127.0.0.1', 0), server.ShieldProHandler)
print('READY ' + str(httpd.server_address[1]), flush=True)
httpd.serve_forever()
`,
    ],
    {
      cwd: process.cwd(),
      env: {
        ...process.env,
        ANISGUARD_USER_HOME: folder,
        ANISGUARD_STATE_DIR: path.join(folder, "state"),
        ANISGUARD_TASK_GUIDANCE_ROOT: workspace,
        ANISGUARD_PROGRAMME_RUNTIME_ROOT: runtime,
      },
      stdio: ["ignore", "pipe", "pipe"],
    },
  );
  const lines = readline.createInterface({ input: child.stdout });
  let stderr = "";
  child.stderr.on("data", (data) => {
    stderr += data.toString();
  });
  try {
    const port = await new Promise((resolve, reject) => {
      const timer = setTimeout(
        () => reject(new Error(stderr || "Startup timeout")),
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
    const errors = [];
    const warnings = [];
    page.on("pageerror", (error) => errors.push(error.message));
    page.on("console", (message) => {
      if (message.type() === "warning") warnings.push(message.text());
      if (message.type() === "error")
        errors.push(`${message.location().url} ${message.text()}`);
    });
    await page.addInitScript((scope) => {
      window.localStorage.setItem("anisguard_active_project", scope);
      window.localStorage.setItem("anisguard_target_dir", scope);
    }, workspace);
    await page.goto(`http://127.0.0.1:${port}/?view=work-plan`, {
      waitUntil: "domcontentloaded",
    });
    await page
      .context()
      .grantPermissions(["clipboard-read", "clipboard-write"], {
        origin: `http://127.0.0.1:${port}`,
      });
    await expect(page).toHaveTitle("AnisGuard // Full Memory Brain Suite");
    const dialog = page.getByRole("dialog", { name: "Work plan" });
    await expect(dialog).toBeVisible();
    const guidance = dialog.getByRole("region", { name: "Task guidance" });
    await expect(guidance).toBeVisible();
    const guidanceResponse = await page.request.get(
      `http://127.0.0.1:${port}/api/task-guidance`,
    );
    const initialGuidance = await guidanceResponse.json();
    expect(guidanceResponse.ok()).toBeTruthy();
    expect(initialGuidance).toMatchObject({
      supported: true,
      repo_scope: workspace,
      scope: "repository_default",
    });
    expect(["off", "context", "linear"]).toContain(initialGuidance.mode);
    await expect(guidance).toContainText(workspace);
    await expect(guidance).toContainText("Current host loading: unverified");
    await expect(guidance).toContainText("Built-in default: Linear guidance");
    await expect(guidance).toContainText(
      "Turn task guidance off for this conversation",
    );
    await guidance.getByRole("button", { name: "Copy: Off" }).click();
    await expect(guidance.locator(".wp-guidance-copy-status")).toContainText(
      "Copied. Send that sentence",
    );
    expect(
      await page.evaluate(() => window.navigator.clipboard.readText()),
    ).toBe("Turn task guidance off for this conversation");
    const nextGuidanceMode = initialGuidance.mode === "off" ? "context" : "off";
    await guidance
      .getByLabel("Saved repository task-guidance mode")
      .selectOption(nextGuidanceMode);
    const applyGuidance = guidance.getByRole("button", {
      name: "Apply reviewed choice",
    });
    await expect(applyGuidance).toBeDisabled();
    await guidance.getByRole("button", { name: "Review choice" }).click();
    await expect(guidance.locator(".wp-guidance-status")).toContainText(
      "Review the returned scope and changes",
    );
    await expect(guidance.locator(".wp-guidance-changes")).toContainText(
      workspace,
    );
    await expect(applyGuidance).toBeEnabled();
    await applyGuidance.click();
    await expect(guidance.locator(".wp-guidance-status")).toContainText(
      "Saved and read back",
    );
    const changedGuidanceResponse = await page.request.get(
      `http://127.0.0.1:${port}/api/task-guidance`,
    );
    const changedGuidance = await changedGuidanceResponse.json();
    expect(changedGuidanceResponse.ok()).toBeTruthy();
    expect(changedGuidance).toMatchObject({
      supported: true,
      repo_scope: workspace,
      scope: "repository_default",
      mode: nextGuidanceMode,
    });
    await guidance.getByRole("button", { name: "Undo exact change" }).click();
    await expect(guidance.locator(".wp-guidance-status")).toContainText(
      "Reversed and read back",
    );
    const restoredGuidanceResponse = await page.request.get(
      `http://127.0.0.1:${port}/api/task-guidance`,
    );
    const restoredGuidance = await restoredGuidanceResponse.json();
    expect(restoredGuidanceResponse.ok()).toBeTruthy();
    expect(restoredGuidance).toMatchObject({
      supported: true,
      repo_scope: workspace,
      scope: "repository_default",
      mode: initialGuidance.mode,
    });
    const apiResponse = await page.request.get(
      `http://127.0.0.1:${port}/api/programme`,
    );
    const apiReport = await apiResponse.json();
    const artifactDir = process.env.ANISGUARD_WORKPLAN_ARTIFACT_DIR;
    if (artifactDir) {
      fs.mkdirSync(artifactDir, { recursive: true });
      fs.writeFileSync(
        path.join(artifactDir, "workplan-api.json"),
        JSON.stringify(apiReport, null, 2) + "\n",
      );
    }
    expect(apiReport.source_sha256).toBe(ledgerHash);
    expect(apiReport.current_verification.scope).toBe(
      "engineering_checks_only",
    );
    expect(
      apiReport.current_verification.gates.map((gate) => gate.status),
    ).toEqual(["passed", "passed"]);
    const verification = dialog.getByRole("region", {
      name: "Current engineering verification",
    });
    await expect(verification).toBeVisible();
    const formatCheck = verification.locator(
      '[data-verification-id="step3_format"]',
    );
    await expect(formatCheck).toContainText("passed");
    if (artifactDir) {
      await verification.scrollIntoViewIfNeeded();
      await page.screenshot({
        path: path.join(artifactDir, "verification-passed.png"),
      });
    }
    const changedSource = path.join(runtime, "tests/programme_fixture.py");
    fs.writeFileSync(changedSource, "VALUE=  2\n");
    await dialog.getByRole("button", { name: "Refresh" }).click();
    await expect(formatCheck).toContainText("failed");
    if (artifactDir) {
      await verification.scrollIntoViewIfNeeded();
      await page.screenshot({
        path: path.join(artifactDir, "verification-failed.png"),
      });
    }
    fs.writeFileSync(changedSource, "VALUE = 2\n");
    await dialog.getByRole("button", { name: "Refresh" }).click();
    await expect(formatCheck).toContainText("passed");
    expect(
      crypto
        .createHash("sha256")
        .update(fs.readFileSync(fixtureLedgerPath))
        .digest("hex"),
    ).toBe(ledgerHash);

    const currentTask = apiReport.tasks.find(
      (task) => task.id === ledger.completion_programme.current_task,
    );
    const currentLedgerTask = ledger.tasks.find(
      (task) => task.id === ledger.completion_programme.current_task,
    );
    expect(currentTask.acceptance).toBe(currentLedgerTask.acceptance);
    expect(apiReport.progress).not.toBeNull();
    expect(apiReport.progress.metric).not.toBeNull();
    const { private_note: privateMetricSentinel, ...publicMetric } =
      progress.metric;
    expect(privateMetricSentinel).toBe("must not be projected");
    expect(apiReport.progress.metric).toEqual(publicMetric);
    expect(apiReport.progress.metric).not.toHaveProperty("private_note");
    expect(apiReport.progress).not.toHaveProperty("private_note");
    expect(apiReport.progress.outcomes).toEqual(progress.outcomes);
    expect(apiReport.progress.comparison).toEqual(progress.comparison);
    expect(apiReport.progress.work_log).toEqual(progress.work_log);
    const workEvidence = apiReport.progress.work_evidence;
    expect(workEvidence.classification_status).toBe("complete");
    expect(workEvidence.record_count).toBe(progress.work_log.length);
    expect(workEvidence.delivery_count).toBe(
      progress.delivery_catalogue.length,
    );
    expect(
      new Set(apiReport.progress.delivery_catalogue.map((item) => item.id))
        .size,
    ).toBe(workEvidence.delivery_count);
    for (const family of progress.delivery_catalogue) {
      const observed = apiReport.progress.delivery_catalogue.find(
        (item) => item.id === family.id,
      );
      expect(observed).toMatchObject(family);
      expect(observed.entry_ids).toEqual(
        progress.work_log
          .filter((item) => item.delivery_ids.includes(family.id))
          .map((item) => item.entry_id),
      );
    }
    await expect(
      dialog
        .getByText("Distinct behavior groups", { exact: true })
        .locator(".."),
    ).toContainText(String(workEvidence.delivery_count));
    await expect(dialog.locator(".wp-deliveries .wp-record")).toHaveCount(
      workEvidence.delivery_count,
    );
    for (const family of progress.delivery_catalogue)
      await expect(dialog.locator(".wp-deliveries")).toContainText(
        family.boundary,
      );
    const changesFilter = dialog.getByLabel("Filter changes by category");
    await changesFilter.selectOption("runtime");
    await expect(dialog.locator(".wp-deliveries .wp-record")).toHaveCount(
      workEvidence.delivery_counts.runtime,
    );
    await changesFilter.focus();
    await page.keyboard.press("Home");
    await expect(changesFilter).toHaveValue("all");
    const workFilter = dialog.getByLabel("Filter work log by type");
    await workFilter.selectOption("review");
    await expect(dialog.locator(".wp-work-log .wp-record")).toHaveCount(
      workEvidence.record_counts.review,
    );
    await workFilter.selectOption("all");
    expect(apiReport.progress.metric.accepted).toBe(accepted);
    expect(apiReport.progress.metric.total).toBe(total);
    expect(apiReport.progress.metric.percent).toBe(percent);
    expect(apiReport.progress.metric.as_of).toBe(progress.metric.as_of);
    expect(apiReport.progress.comparison.delta_percentage_points).toBe(
      comparison.percent_to - comparison.percent_from,
    );
    expect(comparison.accepted_from).toBe(fromSnapshot.accepted);
    expect(comparison.accepted_to).toBe(toSnapshot.accepted);
    expect(comparison.percent_from).toBe(fromSnapshot.percent);
    expect(comparison.percent_to).toBe(toSnapshot.percent);
    await expect(dialog.locator(".wp-percent")).toHaveText(`${percent}%`);
    await expect(dialog.locator(".wp-metric")).toContainText(
      progress.metric.scope_note,
    );
    await expect(dialog.locator(".wp-metric")).toContainText(
      progress.metric.formula,
    );
    await expect(dialog.locator(".wp-metric")).toContainText(
      progress.metric.as_of,
    );
    await expect(dialog.locator(".wp-metric .wp-counting-note")).toContainText(
      "task-card register below is bookkeeping, not build completion",
    );
    const comparisonPanel = dialog.locator(".wp-comparison");
    await expect(comparisonPanel).toContainText(
      `${comparison.from} → ${comparison.to} · ${comparison.delta_percentage_points} percentage points`,
    );
    await expect(comparisonPanel).toContainText(`${comparison.percent_from}%`);
    await expect(comparisonPanel).toContainText(`${comparison.percent_to}%`);
    for (const outcome of progress.outcomes) {
      await expect(dialog.locator(".wp-outcomes")).toContainText(outcome.title);
      await expect(dialog.locator(".wp-outcomes")).toContainText(
        outcome.next_proof,
      );
      await expect(dialog.locator(".wp-outcomes")).toContainText(
        outcome.accepted ? "Accepted" : "Not yet accepted",
      );
    }
    for (const snapshot of progress.snapshots) {
      await expect(dialog.locator(".wp-snapshots")).toContainText(
        snapshot.date,
      );
      await expect(dialog.locator(".wp-snapshots")).toContainText(
        snapshot.note,
      );
    }
    await expect(
      dialog.locator(".wp-snapshots .wp-record").first(),
    ).toContainText(latestSnapshot.date);
    await expect(dialog.locator(".wp-work-log")).toBeVisible();
    await expect(
      dialog.locator(".wp-work-log .wp-record").first(),
    ).toContainText(latest.summary);
    await expect(
      dialog.locator(".wp-work-log .wp-record").first(),
    ).toContainText(latest.date);
    expect(latest.remaining_acceptance).toBeTruthy();
    await expect(
      dialog.locator(".wp-work-log .wp-record").first(),
    ).toContainText(latest.remaining_acceptance);
    await expect(dialog.locator(".wp-interjections")).toContainText(
      progress.scope_interjections[0].denominator_effect,
    );
    await expect(dialog.locator(".wp-separate-gates")).toContainText(
      "Separate gates · not included in the percentage",
    );
    for (const gate of progress.separate_gates)
      await expect(dialog.locator(".wp-separate-gates")).toContainText(
        gate.next_proof,
      );
    await expect(dialog.locator(".wp-toolbar [role='status']")).toContainText(
      `Owner acceptance: ${accepted}/${total} (${percent}%) as of ${progress.metric.as_of}`,
    );
    await expect(dialog.locator(".wp-task-inventory")).toContainText(
      `${done} done · ${stateCount("in_progress")} in progress`,
    );
    await expect(dialog.locator(".wp-task-inventory")).toContainText(
      "Task-card bookkeeping only; these counts are not build completion.",
    );
    await expect(dialog.locator(".wp-current")).toContainText(
      `Next action: ${ledger.completion_programme.owner_next_action}`,
    );
    await expect(dialog.getByLabel("Task status")).toContainText("Not done");
    await expect(dialog.locator(".wp-list [role='listitem']")).toHaveCount(
      open,
    );
    await expect(
      dialog.locator(".wp-list [role='listitem']").first(),
    ).toContainText(ledger.completion_programme.current_task);
    const currentTaskCard = dialog
      .locator(".wp-list [role='listitem']")
      .first();
    await currentTaskCard.getByText("Requirements and dependencies").click();
    await expect(
      currentTaskCard
        .locator(".wp-field")
        .filter({ hasText: "Required acceptance" })
        .locator("p"),
    ).toHaveText(currentTask.acceptance);
    await dialog.getByLabel("Task status").selectOption("all");
    await expect(dialog.locator(".wp-list [role='listitem']")).toHaveCount(
      ledger.tasks.length,
    );
    await dialog.getByLabel("Find a task or theme").fill("T712");
    await expect(dialog.locator(".wp-list [role='listitem']")).toHaveCount(1);
    await expect(dialog.locator(".wp-list [role='listitem']")).toContainText(
      ledger.tasks.find((task) => task.id === "T712").title,
    );
    await dialog.getByLabel("Find a task or theme").fill("");
    await dialog.getByLabel("Task status").selectOption("open");
    const unknownHistory = JSON.parse(JSON.stringify(apiReport));
    const baseline = unknownHistory.progress.snapshots[0];
    baseline.accepted = null;
    baseline.percent = null;
    Object.assign(unknownHistory.progress.comparison, {
      accepted_from: null,
      percent_from: null,
      delta_percentage_points: null,
    });
    const programmeRoute = /\/api\/programme(?:\?.*)?$/;
    await page.route(programmeRoute, (route) =>
      route.fulfill({ json: unknownHistory }),
    );
    await dialog.getByRole("button", { name: "Refresh", exact: true }).click();
    await expect(dialog.locator(".wp-percent")).toHaveText(`${percent}%`);
    await expect(dialog.locator(".wp-comparison")).toContainText("—");
    await page.unroute(programmeRoute);
    const legacyWork = JSON.parse(JSON.stringify(apiReport));
    delete legacyWork.progress.work_evidence;
    delete legacyWork.progress.delivery_catalogue;
    await page.route(programmeRoute, (route) =>
      route.fulfill({ json: legacyWork }),
    );
    await dialog.getByRole("button", { name: "Refresh", exact: true }).click();
    await expect(dialog.locator(".wp-work-evidence-unavailable")).toContainText(
      "unclassified",
    );
    await expect(dialog.locator(".wp-deliveries")).toHaveCount(0);
    await expect(dialog.locator(".wp-percent")).toHaveText(`${percent}%`);
    await page.unroute(programmeRoute);
    const invalidWork = JSON.parse(JSON.stringify(apiReport));
    invalidWork.progress.work_evidence.delivery_count = 999;
    await page.route(programmeRoute, (route) =>
      route.fulfill({ json: invalidWork }),
    );
    await dialog.getByRole("button", { name: "Refresh", exact: true }).click();
    await expect(dialog.locator(".wp-work-evidence-unavailable")).toContainText(
      "inconsistent",
    );
    await expect(dialog.locator(".wp-deliveries")).toHaveCount(0);
    await page.unroute(programmeRoute);
    await page.route(programmeRoute, (route) =>
      route.fulfill({ json: { ...apiReport, progress: null } }),
    );
    await dialog.getByRole("button", { name: "Refresh" }).click();
    await expect(dialog.locator(".wp-progress-unavailable")).toContainText(
      "Acceptance tracking is not available from the programme API.",
    );
    await expect(dialog.locator(".wp-toolbar [role='status']")).toContainText(
      "Task plan loaded; owner-acceptance tracking is unavailable",
    );
    await expect(dialog.locator(".wp-list [role='listitem']")).toHaveCount(
      open,
    );
    await page.unroute(programmeRoute);
    await page.route(programmeRoute, (route) =>
      route.fulfill({
        json: {
          ...apiReport,
          progress: { ...apiReport.progress, outcomes: [] },
        },
      }),
    );
    await dialog.getByRole("button", { name: "Refresh" }).click();
    await expect(dialog.locator(".wp-progress-unavailable")).toHaveAttribute(
      "role",
      "alert",
    );
    await expect(dialog.locator(".wp-progress-unavailable")).toContainText(
      "Saved owner-acceptance metrics are missing or inconsistent.",
    );
    await page.unroute(programmeRoute);
    await dialog.getByRole("button", { name: "Refresh" }).click();
    await expect(dialog.locator(".wp-toolbar [role='status']")).toContainText(
      `Owner acceptance: ${accepted}/${total} (${percent}%) as of ${progress.metric.as_of}`,
    );
    for (const viewport of [
      { name: "normal", width: 1366, height: 768 },
      { name: "short", width: 1024, height: 600 },
      { name: "narrow", width: 390, height: 844 },
    ]) {
      await page.setViewportSize(viewport);
      const scroll = dialog.getByLabel("Programme tasks");
      await scroll.evaluate((node) => {
        node.scrollTop = 0;
        node.blur();
      });
      if (artifactDir) {
        await page.screenshot({
          path: path.join(artifactDir, `workplan-${viewport.name}.png`),
        });
        await verification.scrollIntoViewIfNeeded();
        await page.screenshot({
          path: path.join(artifactDir, `verification-${viewport.name}.png`),
        });
        fs.writeFileSync(
          path.join(artifactDir, "console-health.json"),
          JSON.stringify({ errors, warnings }, null, 2) + "\n",
        );
      }
      await expect(
        dialog.getByRole("button", { name: "Refresh" }),
      ).toBeInViewport();
      await expect(
        dialog.getByRole("button", { name: "Close" }),
      ).toBeInViewport();
      await guidance
        .getByLabel("Saved repository task-guidance mode")
        .scrollIntoViewIfNeeded();
      await expect(
        guidance.getByLabel("Saved repository task-guidance mode"),
      ).toBeInViewport();
      await guidance
        .getByRole("button", { name: "Review choice" })
        .scrollIntoViewIfNeeded();
      await expect(
        guidance.getByRole("button", { name: "Review choice" }),
      ).toBeInViewport();
      await scroll.focus();
      await page.keyboard.press("Home");
      await expect
        .poll(() => scroll.evaluate((node) => node.scrollTop))
        .toBe(0);
      const box = await scroll.boundingBox();
      await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
      await page.mouse.wheel(0, 700);
      await expect
        .poll(() => scroll.evaluate((node) => node.scrollTop))
        .toBeGreaterThan(0);
      const wheelPosition = await scroll.evaluate((node) => node.scrollTop);
      await page.keyboard.press("PageDown");
      await expect
        .poll(() => scroll.evaluate((node) => node.scrollTop))
        .toBeGreaterThan(wheelPosition);
      await expect(
        dialog.getByRole("button", { name: "Close", exact: true }),
      ).toBeInViewport();
      const bounds = await dialog.boundingBox();
      expect(bounds.x).toBeGreaterThanOrEqual(-1);
      expect(bounds.x + bounds.width).toBeLessThanOrEqual(viewport.width + 1);
      expect(
        await page.evaluate(() => document.documentElement.scrollWidth),
      ).toBeLessThanOrEqual(viewport.width);
    }
    await page.keyboard.press("Escape");
    await expect(dialog).not.toBeVisible();
    const connection = page.locator("#antigravity-cli-connection-check");
    await expect(connection).toBeDisabled();
    await page.locator("#antigravity-cli-enabled").check();
    await connection.click();
    await expect(page.locator("#antigravity-cli-connection")).toContainText(
      "71%",
    );
    await expect(page.locator("#antigravity-cli-status")).toContainText(
      "model execution unverified",
    );
    await page.route(programmeRoute, (route) =>
      route.fulfill({
        json: { success: false, error: "Programme service unavailable" },
      }),
    );
    await page.locator("#header-work-plan").click();
    await expect(dialog.locator(".wp-toolbar [role='status']")).toContainText(
      "Could not load the saved programme",
    );
    await expect(dialog.locator(".wp-progress-unavailable")).toContainText(
      "Dated work evidence is unavailable until the programme loads.",
    );
    await expect(dialog.locator(".wp-work-log .wp-record")).toHaveCount(0);
    await page.unroute(programmeRoute);
    // Exercise the actual backend's unavailable export response after the full
    // canonical fixture journey; no programme assertion is bypassed for exports.
    fs.writeFileSync(
      fixtureLedgerPath,
      JSON.stringify({
        source_export: {
          schema_version: 1,
          kind: "developer_source",
          owner_programme: "omitted_private",
          acceptance_evidence: "not_distributed",
          source_commit: sourceCommit,
        },
        tasks: ledger.tasks,
      }) + "\n",
    );
    const exportedResponse = await page.request.get(
      `http://127.0.0.1:${port}/api/programme`,
    );
    const exportedReport = await exportedResponse.json();
    expect(exportedResponse.ok()).toBeTruthy();
    expect(exportedReport).toMatchObject({
      success: false,
      status: "unavailable_private_owner_programme",
      source_commit: sourceCommit,
      error: expect.stringContaining(
        "omitted from this developer-source export",
      ),
    });
    expect(exportedReport).not.toHaveProperty("counts");
    expect(exportedReport).not.toHaveProperty("progress");
    await dialog.getByRole("button", { name: "Refresh", exact: true }).click();
    await expect(dialog.locator(".wp-toolbar [role='status']")).toContainText(
      "omitted from this developer-source export",
    );
    await expect(dialog.locator(".wp-progress-unavailable")).toContainText(
      "Dated work evidence is unavailable until the programme loads.",
    );
    await expect(dialog.locator(".wp-list [role='listitem']")).toHaveCount(0);
    // WK-02: Per-project non-git Work Plan stays enabled & interactive even on public exports
    await expect(dialog.locator("#wp-project-task-title")).toBeEnabled();
    await dialog
      .locator("#wp-project-task-title")
      .fill("Ship cross-platform smoke test");
    await dialog.locator("#wp-project-task-priority").selectOption("high");
    await dialog
      .locator("#wp-project-task-notes")
      .fill("Verify Linux and Windows parity");
    await dialog.locator("#btn-wp-project-add").click();
    await expect(dialog.locator(".wp-project-item")).toHaveCount(1);
    await expect(dialog.locator(".wp-project-item")).toContainText(
      "Ship cross-platform smoke test",
    );
    await dialog.locator(".wp-project-status-select").selectOption("done");
    await expect(dialog.locator(".wp-project-plan-status")).toContainText(
      "1 done",
    );
    await dialog.locator(".wp-project-remove-btn").click();
    await expect(dialog.locator(".wp-project-item")).toHaveCount(0);
    if (artifactDir)
      await page.screenshot({
        path: path.join(artifactDir, "workplan-source-unavailable.png"),
      });
    expect(errors).toEqual([]);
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
