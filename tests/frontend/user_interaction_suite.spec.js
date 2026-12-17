import { test, expect } from "./support/backend.js";
import fs from "node:fs";
import path from "node:path";
import { URL } from "node:url";

function makeProject(backend) {
  const project = path.join(backend.root, "project");
  fs.mkdirSync(path.join(project, ".git"), { recursive: true });
  fs.writeFileSync(path.join(project, "README.md"), "# Test project\n");
  return project;
}

async function openProject(page, backend, project) {
  await page.goto(`${backend.url}?dir=${encodeURIComponent(project)}`);
  await expect(page.locator("#active-project-select")).toHaveValue(project);
  await expect(page.locator("#workflow-depth-display")).toContainText(
    "EXPLORATORY",
  );
}

function readConfig(backend) {
  return JSON.parse(fs.readFileSync(backend.configPath, "utf8"));
}

test("Guided and Advanced navigation remains usable", async ({
  page,
  backend,
}) => {
  await openProject(page, backend, makeProject(backend));
  await page.locator("#view-guided").click();
  await expect(page.locator("#guided-journey")).toBeVisible();
  await expect(page.locator("#advanced-console")).toBeHidden();
  await page.locator("#view-advanced").click();
  await expect(page.locator("#advanced-console")).toBeVisible();
  await expect(page.locator("#guided-journey")).toBeHidden();
});

test("combined Browse navigates real folders, shows literal filenames and uses a file's containing folder", async ({
  page,
  backend,
}) => {
  const project = makeProject(backend);
  const nested = path.join(project, "<em project>");
  fs.mkdirSync(nested);
  fs.writeFileSync(path.join(nested, "<img src=x>"), "literal filename");
  await openProject(page, backend, project);
  await page.locator("#manual-dir-input").fill(project);
  await page.locator("#btn-browse-manual").click();
  const dialog = page.locator("#folder-browser-dialog");
  await expect(dialog).toBeVisible();
  await expect(page.locator("#folder-browser-title")).toHaveText(
    "Choose Folder or File",
  );
  await page
    .getByRole("option", { name: "Open folder <em project>", exact: true })
    .click();
  await expect(page.locator("#folder-browser-breadcrumbs")).toHaveText(nested);
  const file = page.getByRole("option", {
    name: "Choose file <img src=x>",
    exact: true,
  });
  await expect(file).toBeVisible();
  await expect(dialog.locator("img, em")).toHaveCount(0);
  await file.focus();
  await file.press("Enter");
  await expect(dialog).toBeHidden();
  await expect(page.locator("#manual-dir-input")).toHaveValue(nested);
  await page.locator("#target-dir-input").fill(project);
  await page.locator("#btn-browse-target").click();
  await page
    .getByRole("option", { name: "Open folder <em project>", exact: true })
    .click();
  await page.locator("#folder-browser-select").click();
  await expect(page.locator("#target-dir-input")).toHaveValue(nested);
});

test("failed navigation clears stale selection and renders backend errors as text", async ({
  page,
  backend,
}) => {
  const project = makeProject(backend);
  fs.mkdirSync(path.join(project, "blocked"));
  await page.route("**/api/fs-browse?**", async (route) => {
    if (
      new URL(route.request().url()).searchParams
        .get("path")
        ?.endsWith("/blocked")
    ) {
      await route.fulfill({
        status: 400,
        json: { error: "Access denied <img src=x>" },
      });
    } else await route.continue();
  });
  await openProject(page, backend, project);
  await page.locator("#target-dir-input").fill(project);
  await page.locator("#btn-browse-target").click();
  await page
    .getByRole("option", { name: "Open folder blocked", exact: true })
    .click();
  await expect(page.locator("#folder-browser-list")).toContainText(
    "Access denied <img src=x>",
  );
  await expect(page.locator("#folder-browser-list img")).toHaveCount(0);
  await expect(page.locator("#folder-browser-select")).toBeDisabled();
  await expect(page.locator("#folder-browser-up")).toBeDisabled();
  await page.locator("#folder-browser-home").click();
  await expect(page.locator("#folder-browser-select")).toBeEnabled();
});

for (const viewport of [
  { width: 1280, height: 800 },
  { width: 900, height: 420 },
  { width: 360, height: 640 },
]) {
  test(`chooser controls, wheel and keyboard remain reachable at ${viewport.width}x${viewport.height}`, async ({
    page,
    backend,
  }, testInfo) => {
    test.setTimeout(90_000);
    const project = makeProject(backend);
    for (let i = 0; i < 65; i++)
      fs.mkdirSync(path.join(project, `folder-${String(i).padStart(2, "0")}`));
    await page.setViewportSize(viewport);
    await openProject(page, backend, project);
    await page.locator("#target-dir-input").fill(project);
    await page.locator("#btn-browse-target").click();
    const dialog = page.locator("#folder-browser-dialog");
    const list = page.locator("#folder-browser-list");
    await expect(list.getByRole("option").last()).toHaveText(/folder-64/);
    const bounds = await dialog.boundingBox();
    expect(bounds.x).toBeGreaterThanOrEqual(0);
    expect(bounds.y).toBeGreaterThanOrEqual(0);
    expect(bounds.x + bounds.width).toBeLessThanOrEqual(viewport.width + 1);
    expect(bounds.y + bounds.height).toBeLessThanOrEqual(viewport.height + 1);
    await list.hover();
    await page.mouse.wheel(0, 700);
    await expect
      .poll(() => list.evaluate((el) => el.scrollTop))
      .toBeGreaterThan(0);
    await list.focus();
    await list.press("End");
    await expect(list.getByRole("option").last()).toBeFocused();
    await list.getByRole("option").last().press("Home");
    await expect(list.getByRole("option").first()).toBeFocused();
    await page.locator("#folder-browser-maximize").click();
    await expect(dialog).toHaveClass(/is-maximized/);
    await page.locator("#folder-browser-maximize").click();
    await expect(dialog).not.toHaveClass(/is-maximized/);
    if (viewport.width === 1280) {
      const before = await dialog.boundingBox();
      await page.mouse.move(
        before.x + before.width - 4,
        before.y + before.height - 4,
      );
      await page.mouse.down();
      await page.mouse.move(
        before.x + before.width - 104,
        before.y + before.height - 74,
        { steps: 6 },
      );
      await page.mouse.up();
      await expect
        .poll(async () => (await dialog.boundingBox()).width)
        .toBeLessThan(before.width - 20);
      await expect
        .poll(async () => (await dialog.boundingBox()).height)
        .toBeLessThan(before.height - 20);
    }
    await page.locator("#folder-browser-minimize").click();
    await expect(dialog).toHaveClass(/is-minimized/);
    await page.locator("#target-dir-input").fill(project);
    await page.locator("#folder-browser-minimize").click();
    await expect(dialog).not.toHaveClass(/is-minimized/);
    await expect(page.locator("#folder-browser-select")).toBeInViewport();
    await dialog.screenshot({ path: testInfo.outputPath("chooser.png") });
    await page.keyboard.press("Escape");
    await expect(dialog).toBeHidden();
  });
}

for (const offline of [false, true]) {
  test(`explicit repository-memory Off survives ${offline ? "offline cached settings" : "server settings and reload"}`, async ({
    page,
    backend,
  }) => {
    const config = {
      ...readConfig(backend),
      "cb-repomemory": false,
      "cb-globalhook": false,
    };
    fs.writeFileSync(backend.configPath, JSON.stringify(config));
    await page.addInitScript(
      (value) =>
        window.localStorage.setItem(
          "anisguard_feature_config",
          JSON.stringify(value),
        ),
      config,
    );
    if (offline)
      await page.route("**/api/get-config", (route) =>
        route.fulfill({ status: 503, json: { error: "offline" } }),
      );
    await openProject(page, backend, makeProject(backend));
    await expect(page.locator("#cb-repomemory")).not.toBeChecked();
    await page.reload();
    await expect(page.locator("#cb-repomemory")).not.toBeChecked();
  });
}

test("Source Lens header uses selected project rather than the scan parent", async ({
  page,
  backend,
}) => {
  const project = makeProject(backend);
  await openProject(page, backend, project);
  await page.locator("#target-dir-input").fill(backend.root);
  const opened = page.waitForEvent("popup");
  await page.locator("#header-source-lens").click();
  const popup = await opened;
  await popup.waitForLoadState("domcontentloaded");
  expect(new URL(popup.url()).searchParams.get("dir")).toBe(project);
  await popup.close();
});

test("Source Lens header opens in-app Binary Decompiler directly in pywebview desktop mode", async ({
  page,
  backend,
}) => {
  const project = makeProject(backend);
  await page.addInitScript(() => {
    window.pywebview = { api: {} };
  });
  await openProject(page, backend, project);
  await page.locator("#header-source-lens").click();
  const dialog = page.locator('[data-source-map-tool="true"]');
  await expect(dialog).toBeVisible();
  await expect(
    dialog.getByRole("button", { name: "Local binary", exact: true }),
  ).toHaveAttribute("aria-pressed", "true");
  const frame = dialog.locator('iframe[title="Local binary workbench"]');
  await expect(frame).toBeVisible();
  const frameSrc = await frame.getAttribute("src");
  expect(new URL(frameSrc).searchParams.get("dir")).toBe(project);
});

test("shared workstation context mode saves and reloads with honest consumer status", async ({
  page,
  backend,
}) => {
  await openProject(page, backend, makeProject(backend));
  await page.locator("#card-memory .feature-card-header").click();
  await page.locator("#global-context-settings summary").click();
  const mode = page.locator("#global-context-mode");
  await expect(mode).toBeEnabled();
  await mode.selectOption("off");
  await expect.poll(() => readConfig(backend).global_context?.mode).toBe("off");
  await expect(page.locator("#global-context-save-status")).toContainText(
    "saved",
  );
  await page.reload();
  await expect(mode).toHaveValue("off");
  await expect(page.locator("#global-context-client-status")).toContainText(
    "NOT TESTED",
  );
});

test("Initialize Context has a real visible entry and memory budget presets", async ({
  page,
  backend,
}) => {
  await openProject(page, backend, makeProject(backend));
  await page.locator("#btn-open-onboarding").click();
  await expect(page.locator("#onboarding-modal-backdrop")).toBeVisible();
  await expect(page.locator(".onb-step-pill").nth(0)).toContainText(
    "Project Basics",
  );
  await expect(page.locator("#onb-input-name")).toHaveValue("Test project");
  await page.locator("#btn-onb-next").click();
  await page.locator("#btn-onb-next").click();
  const presets = page.locator("#onb-budget-presets button");
  await expect(presets).toHaveCount(4);
  await presets.filter({ hasText: "16 KB" }).click();
  await expect(presets.filter({ hasText: "16 KB" })).toHaveClass(/active/);
  await page.locator("#btn-onboarding-close").click();
  await expect(page.locator("#onboarding-modal-backdrop")).toBeHidden();
});

test("continuity controls obey the backend maximum without inventing larger presets", async ({
  page,
  backend,
}) => {
  await page.route("**/api/workflow-contract?**", async (route) => {
    const response = await route.fetch();
    const payload = await response.json();
    payload.contract.evidence_packet.continuity.maximum_bytes = 16384;
    await route.fulfill({ response, json: payload });
  });
  await openProject(page, backend, makeProject(backend));
  await expect(page.locator("#continuity-packet-bytes")).toHaveAttribute(
    "max",
    "16384",
  );
  for (const bytes of [32768, 65536])
    await expect(
      page.locator(`#card-context [data-bytes="${bytes}"]`),
    ).toBeDisabled();
  await expect(
    page.locator('#card-context [data-bytes="16384"]'),
  ).toBeEnabled();
});

for (const budget of [32768, 65536]) {
  test(`saved ${budget / 1024}KB continuity budget reopens and reaches the real sampler`, async ({
    page,
    backend,
  }, testInfo) => {
    test.setTimeout(90_000);
    const project = makeProject(backend);
    const sessions = path.join(
      backend.root,
      ".codex",
      "sessions",
      "2026",
      "11",
      "17",
    );
    fs.mkdirSync(sessions, { recursive: true });
    for (let i = 0; i < 12; i++) {
      const records = [
        {
          type: "session_meta",
          timestamp: "2026-11-17T00:00:00Z",
          payload: { id: `ui-budget-fixture-${i}`, cwd: project },
        },
        {
          type: "response_item",
          timestamp: "2026-11-17T00:00:01Z",
          payload: {
            type: "message",
            role: "assistant",
            phase: "final_answer",
            content: [
              {
                text: `Preserve historical engine condition ${i} in engine.py and tests/test_engine.py, read-only source explanation. ${"🌿".repeat(1800)}`,
              },
            ],
          },
        },
      ];
      fs.writeFileSync(
        path.join(sessions, `rollout-ui-budget-${i}.jsonl`),
        records.map((row) => JSON.stringify(row)).join("\n") + "\n",
      );
    }
    await openProject(page, backend, project);
    await page.locator("#card-context .feature-card-header").click();
    const preset = page.locator(`#card-context [data-bytes="${budget}"]`);
    await expect(preset).toBeEnabled();
    await preset.click();
    await expect
      .poll(() => String(readConfig(backend)["continuity-packet-bytes"]))
      .toBe(String(budget));
    await page.reload();
    await expect(page.locator("#continuity-packet-bytes")).toHaveValue(
      String(budget),
    );
    await page.locator("#card-context .feature-card-header").click();
    await page.locator("#conversation-context-details summary").click();
    await page
      .locator("#conversation-context-query")
      .fill("Explain engine.py:2 and tests/test_engine.py; read-only.");
    const sampling = page.waitForResponse((response) =>
      response.url().endsWith("/api/conversation-context/sample"),
    );
    await page.locator("#btn-conversation-context-sample").click();
    const response = await sampling;
    expect(response.ok()).toBe(true);
    const packet = await response.json();
    fs.writeFileSync(
      testInfo.outputPath("sample.json"),
      JSON.stringify(packet, null, 2),
    );
    expect(packet.repo_scope).toBe(project);
    expect(packet.selection_policy.maximum_packet_bytes).toBe(budget);
    expect(packet.packet_bytes).toBeLessThanOrEqual(budget);
    expect(packet.packet_bytes).toBeGreaterThan(
      budget === 65536 ? 32768 : 16384,
    );
    expect(packet.sampling_preferences.native_applied_state_observed).toBe(
      false,
    );
    await expect(page.locator("#conversation-context-packet")).toContainText(
      `${budget.toLocaleString()} BYTES`,
    );
    await expect(page.locator("#conversation-context-client")).toHaveText(
      "PENDING ACCEPTANCE",
    );
  });
}

test("a superseded directory response cannot replace the current folder", async ({
  page,
  backend,
}) => {
  const project = makeProject(backend);
  const slow = path.join(project, "slow");
  fs.mkdirSync(slow);
  let release;
  let entered;
  let finished;
  const waiting = new Promise((resolve) => {
    entered = resolve;
  });
  const held = new Promise((resolve) => {
    release = resolve;
  });
  const done = new Promise((resolve) => {
    finished = resolve;
  });
  await page.route("**/api/fs-browse?**", async (route) => {
    const requested = new URL(route.request().url()).searchParams.get("path");
    if (requested !== slow) return route.continue();
    entered();
    await held;
    await route.fulfill({
      json: { current: slow, parent: project, directories: [], files: [] },
    });
    finished();
  });
  await openProject(page, backend, project);
  await page.locator("#target-dir-input").fill(project);
  await page.locator("#btn-browse-target").click();
  await page
    .getByRole("option", { name: "Open folder slow", exact: true })
    .click();
  await waiting;
  await page.locator("#folder-browser-home").click();
  await expect(page.locator("#folder-browser-breadcrumbs")).toHaveText(
    backend.root,
  );
  release();
  await done;
  await page.locator("#folder-browser-select").click();
  await expect(page.locator("#target-dir-input")).toHaveValue(backend.root);
});

test("Browse can reach folders and files beyond the first 150 entries", async ({
  page,
  backend,
}) => {
  const project = makeProject(backend);
  for (let i = 0; i < 170; i++) {
    const suffix = String(i).padStart(3, "0");
    fs.mkdirSync(path.join(project, `paged-folder-${suffix}`));
    fs.writeFileSync(
      path.join(project, `paged-file-${suffix}.txt`),
      "fixture\n",
    );
  }
  await openProject(page, backend, project);
  await page.locator("#manual-dir-input").fill(project);
  await page.locator("#btn-browse-manual").click();
  const list = page.locator("#folder-browser-list");
  const more = list.getByRole("option", {
    name: "Show more items",
    exact: true,
  });
  await expect(more).toBeVisible();
  const firstPageCount = await list.getByRole("option").count();
  expect(firstPageCount).toBeGreaterThan(150);
  await more.focus();
  const nextPage = page.waitForResponse(
    (response) =>
      response.url().includes("/api/fs-browse?") &&
      response.url().includes("offset=150"),
  );
  await more.press("Enter");
  const response = await nextPage;
  expect(response.ok()).toBe(true);
  const listed = await response.json();
  const lastFolder = list.getByRole("option", {
    name: "Open folder paged-folder-169",
    exact: true,
  });
  const lastFile = list.getByRole("option", {
    name: "Choose file paged-file-169.txt",
    exact: true,
  });
  await expect(lastFolder).toBeAttached();
  await expect(lastFile).toBeAttached();
  await expect(more).toHaveCount(0);
  await expect(list.getByRole("option")).toHaveCount(
    listed.total_directories + listed.total_files + (listed.parent ? 1 : 0),
  );
  await expect(page.locator("#folder-browser-select")).toBeEnabled();
  await lastFile.click();
  await expect(page.locator("#manual-dir-input")).toHaveValue(project);
});

test("a failed additional page preserves the folder, retries safely and resets on navigation", async ({
  page,
  backend,
}) => {
  const project = makeProject(backend);
  for (let i = 0; i < 170; i++)
    fs.mkdirSync(
      path.join(project, `retry-folder-${String(i).padStart(3, "0")}`),
    );
  let attempts = 0;
  await page.route("**/api/fs-browse?**", async (route) => {
    if (
      new URL(route.request().url()).searchParams.get("offset") === "150" &&
      ++attempts === 1
    )
      return route.fulfill({
        status: 503,
        json: { error: "Temporary page failure <img src=x>" },
      });
    return route.continue();
  });
  await openProject(page, backend, project);
  await page.locator("#target-dir-input").fill(project);
  await page.locator("#btn-browse-target").click();
  const list = page.locator("#folder-browser-list");
  const more = list.getByRole("option", {
    name: "Show more items",
    exact: true,
  });
  await more.click();
  await expect(list).toContainText(
    "Could not load more items: Temporary page failure <img src=x>",
  );
  await expect(list.locator("img")).toHaveCount(0);
  await expect(page.locator("#folder-browser-breadcrumbs")).toHaveText(project);
  await expect(page.locator("#folder-browser-select")).toBeEnabled();
  await expect(more).toBeEnabled();
  await expect(
    list.getByRole("option", {
      name: "Open folder retry-folder-000",
      exact: true,
    }),
  ).toBeAttached();
  await more.focus();
  await more.press("Enter");
  const last = list.getByRole("option", {
    name: "Open folder retry-folder-169",
    exact: true,
  });
  await expect(last).toBeAttached();
  await expect(list).not.toContainText("Temporary page failure");
  await last.click();
  const chosen = path.join(project, "retry-folder-169");
  await expect(page.locator("#folder-browser-breadcrumbs")).toHaveText(chosen);
  await expect(more).toHaveCount(0);
  await page.locator("#folder-browser-select").click();
  await expect(page.locator("#target-dir-input")).toHaveValue(chosen);
});
