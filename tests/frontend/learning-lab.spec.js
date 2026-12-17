// Browser plugin not available: repository Playwright exercises the real backend.
import { expect, test } from "@playwright/test";
import { spawn, spawnSync } from "node:child_process";
import fs from "node:fs/promises";
import os from "node:os";
import path from "node:path";
import readline from "node:readline";
import { setTimeout, clearTimeout } from "node:timers";

const ROOT = process.cwd();
let backend;
let origin;
let corpus;
let coreBuildDirectory;
let serverErrors = "";

test.describe.configure({ mode: "serial" });
test.setTimeout(90000);

test.beforeAll(async () => {
  test.setTimeout(120000);
  corpus = await fs.mkdtemp(path.join(os.tmpdir(), "anisguard-learning-lab-"));
  await fs.mkdir(path.join(corpus, "records"));
  await fs.mkdir(path.join(corpus, ".git"));
  await fs.mkdir(path.join(corpus, ".agents"));
  await fs.mkdir(path.join(corpus, ".test-app-state"));
  await fs.writeFile(
    path.join(corpus, ".test-app-state", "config.json"),
    JSON.stringify({ "repository-library-mode": "auto" }),
  );
  await fs.writeFile(
    path.join(corpus, ".agents", "shield_config.json"),
    JSON.stringify({ repository_library_mode: "auto" }),
  );
  await fs.writeFile(
    path.join(corpus, "engine.py"),
    "def exploration_limit():\n    return 4  # current gap ceiling\n",
  );
  await fs.writeFile(
    path.join(corpus, "records", "project.md"),
    "Project purpose: useful personal context with narrow edits and retained exceptions.\nSaved exploration depth is 70.\n",
  );
  let binary = process.env.ANISGUARD_EXPERIMENTAL_CORE;
  if (binary) {
    binary = path.resolve(ROOT, binary);
    await fs.access(binary);
  } else {
    coreBuildDirectory = await fs.mkdtemp(
      path.join(os.tmpdir(), "anisguard-learning-lab-core-"),
    );
    binary = path.join(coreBuildDirectory, "gem-core-controller");
    const compilation = spawnSync(
      process.env.CXX || "g++",
      ["-std=c++17", "-O2", path.join(ROOT, "gem-core.cpp"), "-o", binary],
      { cwd: ROOT, encoding: "utf8" },
    );
    if (compilation.error || compilation.status !== 0) {
      await fs.rm(coreBuildDirectory, { recursive: true, force: true });
      coreBuildDirectory = undefined;
      throw new Error(
        `Current-source test engine build failed: ${compilation.error?.message || compilation.stderr}`,
      );
    }
  }
  backend = spawn(
    "python3",
    [
      "context_controller_lab.py",
      "--repo",
      corpus,
      "--native",
      binary,
      "--port",
      "0",
    ],
    {
      cwd: ROOT,
      stdio: ["ignore", "pipe", "pipe"],
      env: {
        ...process.env,
        ANISGUARD_STATE_DIR: path.join(corpus, ".test-app-state"),
        ANISGUARD_USER_HOME: path.join(corpus, ".test-home"),
      },
    },
  );
  backend.stderr.on("data", (chunk) => {
    serverErrors += chunk.toString();
  });
  origin = await new Promise((resolve, reject) => {
    const lines = readline.createInterface({ input: backend.stdout });
    const timeout = setTimeout(
      () => reject(new Error(`Lab startup timeout: ${serverErrors}`)),
      10000,
    );
    lines.once("line", (line) => {
      clearTimeout(timeout);
      resolve(JSON.parse(line).url);
    });
    backend.once("exit", (code) => {
      clearTimeout(timeout);
      reject(new Error(`Lab exited ${code}: ${serverErrors}`));
    });
  });
});

test.afterAll(async () => {
  if (backend && backend.exitCode === null) {
    backend.kill("SIGINT");
    await new Promise((resolve) => backend.once("exit", resolve));
  }
  if (coreBuildDirectory) {
    await fs.rm(coreBuildDirectory, { recursive: true, force: true });
  }
  // Keep the isolated corpus as a bounded review artifact until test cleanup.
});

async function connected(page) {
  const errors = [];
  page.on("pageerror", (error) => errors.push(error.message));
  await page.goto(`${origin}/learning-lab.html`);
  await expect(page).toHaveTitle("Learning Lab · AnisGuard");
  const theme = await page.request.get(`${origin}/theme-tokens.css`);
  expect(theme.status()).toBe(200);
  expect(theme.headers()["content-type"]).toContain("text/css");
  await expect(page.locator("#connection")).toHaveText(
    "Persistent engine connected",
    { timeout: 30000 },
  );
  await expect(page.locator("#scope")).toHaveText(corpus);
  await expect(page.locator("#profile")).toHaveValue("baseline");
  return errors;
}

test("actual observe, inspect, correct, fit, replay, new situation, reverse and forget", async ({
  page,
}) => {
  const errors = await connected(page);
  await page
    .locator("#request-text")
    .fill(
      "Investigate thoroughly the current exploration_limit gap ceiling in engine.py; change narrowly and propose the repair.",
    );
  await page.locator("#run").click();
  await expect(page.locator("#notice")).toContainText(
    "Prediction captured before learning",
    { timeout: 30000 },
  );
  await expect(page.locator("#packet")).toContainText("engine.py");
  await expect(page.locator("#run-provenance")).not.toContainText(
    "capture unavailable",
  );
  await expect(page.locator("#axis-investigation_depth")).toHaveValue(
    "thorough",
  );
  await expect(page.locator("#axis-edit_breadth")).toHaveValue("narrow");
  await page.locator("#axis-response_detail").selectOption("brief");
  await page.locator("#feedback-scope").selectOption("repository");
  await page.locator("#change-kind").selectOption("both");
  await page
    .locator("#correction-reason")
    .fill(
      "Authored fixture: thorough investigation still needs narrow edits and a brief explanation.",
    );
  await page.locator("#preview").click();
  await expect(page.locator("#preview-panel")).toBeVisible();
  await expect(page.locator("#activate")).toBeDisabled();
  await expect(page.locator("#before-learning")).not.toHaveText(
    "No prior score reported for this operation.",
  );
  await page.locator("#reviewer-kind").selectOption("fixture");
  await page.locator("#reviewer").fill("Playwright authored fixture");
  await page.locator("#review-ack").check();
  await page.locator("#activate").click();
  await expect(page.locator("#notice")).toContainText(
    "Reviewed update activated",
  );
  await page.locator("#replay").click();
  await expect(page.locator("#verification-result")).toContainText(
    "Corrected-example replay · not transfer evidence",
  );
  await page
    .locator("#transfer-text")
    .fill(
      "Examine the exploration_limit implementation carefully, suggest a small repair and keep the answer short.",
    );
  await page.locator("#transfer").click();
  await expect(page.locator("#verification-result")).toContainText(
    "New situation · independent quality still requires review",
  );
  await expect(page.locator("#notice")).toContainText(
    "New input tested after the update",
  );
  await page.locator("#compare").click();
  await expect(page.locator(".comparison-card")).toHaveCount(2, {
    timeout: 30000,
  });
  const comparedProfiles = [];
  for (const card of await page.locator(".comparison-card").all()) {
    await expect(card.locator("p")).toHaveText(/\d+\.\d+s · \d+ selected ·/);
    const comparison = JSON.parse(await card.locator("pre").textContent());
    comparedProfiles.push(comparison.profile);
    expect(comparison.result.module_execution.policy.calls).toBeGreaterThan(0);
  }
  expect(comparedProfiles.sort()).toEqual(["baseline", "token_saver"]);
  await expect(page.locator("#notice")).toContainText(
    "No configuration was promoted",
  );
  await page.locator("#reverse").click();
  await expect(page.locator("#notice")).toContainText(
    "Previous reviewed state restored",
  );
  // Activate a second explicit review, then preview a genuine forget/refit.
  await page.locator("#preview").click();
  await page.locator("#review-ack").check();
  await page.locator("#activate").click();
  await expect(page.locator("#notice")).toContainText(
    "Reviewed update activated",
  );
  await page
    .locator("#verification > details")
    .last()
    .locator("summary")
    .click();
  const example = await page
    .locator("#forget-example option")
    .nth(1)
    .getAttribute("value");
  await page.locator("#forget-example").selectOption(example);
  await page.locator("#forget-preview").click();
  await expect(page.locator("#preview-panel")).toBeVisible();
  await page.locator("#review-ack").check();
  await page.locator("#activate").click();
  await expect(page.locator("#verification-result")).toContainText(
    "Reviewed activation",
  );
  expect(errors).toEqual([]);
  await page.locator("#page-title").scrollIntoViewIfNeeded();
  await page.screenshot({ path: "/tmp/anisguard-learning-lab-desktop.png" });
});

for (const viewport of [
  { width: 1440, height: 900 },
  { width: 1024, height: 480 },
  { width: 390, height: 844 },
]) {
  test(`wheel, keyboard and reachable controls ${viewport.width}×${viewport.height}`, async ({
    page,
  }) => {
    await page.setViewportSize(viewport);
    const errors = await connected(page);
    await expect(page.locator("h1")).toBeVisible();
    const before = await page.evaluate(() => window.scrollY);
    await page.mouse.move(viewport.width - 20, viewport.height / 2);
    await page.mouse.wheel(0, 650);
    await expect
      .poll(() => page.evaluate(() => window.scrollY))
      .toBeGreaterThan(before);
    await page.keyboard.press("Control+End");
    await expect(page.locator("footer a")).toBeInViewport({ timeout: 15000 });
    await expect
      .poll(
        () =>
          page.evaluate(
            () =>
              window.scrollY + window.innerHeight >=
              document.documentElement.scrollHeight - 4,
          ),
        { timeout: 15000 },
      )
      .toBe(true);
    await page.locator("footer a").focus();
    await page.keyboard.press("Enter");
    await expect(page.locator("h1")).toBeInViewport({ timeout: 15000 });
    await page
      .locator("#request-text")
      .fill("Inspect exploration_limit current gap ceiling in engine.py.");
    await page.locator("#run").click();
    await expect(page.locator("#notice")).toContainText(
      "Prediction captured before learning",
      { timeout: 30000 },
    );
    await page.locator("#correction-reason").scrollIntoViewIfNeeded();
    await expect(page.locator("#preview")).toBeEnabled();
    const overflow = await page.evaluate(
      () => document.documentElement.scrollWidth > window.innerWidth + 2,
    );
    expect(overflow).toBe(false);
    expect(errors).toEqual([]);
    await page.locator("#page-title").scrollIntoViewIfNeeded();
    await page.screenshot({
      path: `/tmp/anisguard-learning-lab-${viewport.width}x${viewport.height}.png`,
    });
  });
}

test("live v3 module controls execute real source selection with retired controls stripped", async ({
  page,
}) => {
  const errors = await connected(page);
  await page.locator("#profile").selectOption("baseline");
  await page.locator("#run-form > details > summary").click();
  await expect(page.locator("#max-bytes")).toHaveAttribute("step", "1024");
  await page.locator('.lab-preset-btn[data-max-bytes="32768"]').click();
  await expect(page.locator("#max-bytes")).toHaveValue("32768");
  await page.locator('.lab-preset-btn[data-max-bytes="16384"]').click();
  await expect(page.locator("#max-bytes")).toHaveValue("16384");
  await page.locator(".lab-goal-preset-btn").first().click();
  await expect(page.locator("#project-purpose")).toHaveValue(
    /Keep fixes minimal and surgical/,
  );
  await page.locator("#inspect-controls").click();
  await expect(page.locator("#configuration-summary")).toContainText("16 KB");
  await expect(
    page.getByRole("combobox", { name: "graph mode", exact: true }),
  ).toHaveCount(0);
  await expect(
    page.getByRole("combobox", { name: "recall mode", exact: true }),
  ).toHaveCount(0);
  await expect(
    page.getByRole("combobox", { name: "categories mode", exact: true }),
  ).toHaveCount(0);
  await expect(
    page.getByRole("combobox", { name: "source_selection mode", exact: true }),
  ).toBeVisible();
  await page
    .getByRole("combobox", { name: "source_selection mode", exact: true })
    .selectOption("active");
  await page
    .getByRole("combobox", {
      name: "source_selection implementation",
      exact: true,
    })
    .selectOption("dense_spatial");
  await page
    .locator("#request-text")
    .fill(
      "Inspect the current exploration_limit gap ceiling source in engine.py. Do not implement.",
    );
  await page.locator("#run").click();
  await expect(page.locator("#notice")).toContainText(
    "Prediction captured before learning",
    { timeout: 30000 },
  );
  await expect(page.locator("#graph-details")).toBeHidden();
  await page
    .getByText("Module contributions & measured costs", { exact: true })
    .click();
  await expect(page.locator("#module-costs")).toContainText(
    "active · dense_spatial",
  );
  await expect(page.locator("#module-costs")).toContainText("source queries");
  const modulesSnapshot = JSON.parse(
    await page.locator("#modules").textContent(),
  );
  expect(modulesSnapshot.execution.source_selection.calls).toBeGreaterThan(0);
  expect(
    modulesSnapshot.outputs.source_selection.native_source_queries,
  ).toBeGreaterThan(0);
  const previousHandle = JSON.parse(
    await page.locator("#configuration").textContent(),
  ).context_handle;
  await page.locator("#new-conversation").click();
  await expect(page.locator("#notice")).toContainText(
    "New separate Lab conversation opened",
  );
  const reopened = JSON.parse(
    await page.locator("#configuration").textContent(),
  );
  expect(reopened.context_handle).not.toBe(previousHandle);
  expect(reopened.effective_configuration.modules.source_selection.mode).toBe(
    "disabled",
  );
  expect(errors).toEqual([]);
});

test("execution order is acknowledged for conversation and one-turn runs", async ({
  page,
}) => {
  const errors = await connected(page);
  await page.locator("#profile").selectOption("baseline");
  await page.locator("#run-form > details > summary").click();
  await page.locator("#control-scope").selectOption("conversation");
  await page.locator("#order").selectOption("recall_first");
  await page
    .locator("#request-text")
    .fill("Inspect the exploration_limit gap ceiling in engine.py.");
  await page.locator("#run").click();
  await expect(page.locator("#notice")).toContainText(
    "Prediction captured before learning",
    { timeout: 30000 },
  );

  const conversationAck = JSON.parse(
    await page.locator("#configuration").textContent(),
  );
  expect(conversationAck.effective_configuration.order).toBe("recall_first");
  expect(conversationAck.turn_override_expires_after_request).toBe(false);
  await expect(page.locator("#order-effective")).toContainText(
    "Acknowledged effective order: recall first · this Lab conversation",
  );
  const conversationTrace = JSON.parse(
    await page.locator("#modules").textContent(),
  ).trace;
  const conversationStages = conversationTrace.map((entry) => entry.stage);
  expect(conversationStages.indexOf("scoped_retrieval")).toBeLessThan(
    conversationStages.indexOf("grounded_situation"),
  );

  await page.locator("#new-conversation").click();
  await expect(page.locator("#notice")).toContainText(
    "New separate Lab conversation opened",
  );
  await page.locator("#control-scope").selectOption("turn");
  await page.locator("#order").selectOption("recall_first");
  await page
    .locator("#request-text")
    .fill(
      "For this run, inspect the exploration_limit gap ceiling in engine.py.",
    );
  await page.locator("#run").click();
  await expect(page.locator("#notice")).toContainText(
    "Prediction captured before learning",
    { timeout: 30000 },
  );

  const turnAck = JSON.parse(
    await page.locator("#configuration").textContent(),
  );
  expect(turnAck.effective_configuration.order).toBe("recall_first");
  expect(turnAck.turn_override_expires_after_request).toBe(true);
  await expect(page.locator("#order-effective")).toContainText(
    "Acknowledged effective order: recall first · this turn only; it expires after this request",
  );
  const turnTrace = JSON.parse(
    await page.locator("#modules").textContent(),
  ).trace;
  const turnStages = turnTrace.map((entry) => entry.stage);
  expect(turnStages.indexOf("scoped_retrieval")).toBeLessThan(
    turnStages.indexOf("grounded_situation"),
  );

  await page.locator("#inspect-controls").click();
  await expect(page.locator("#notice")).toHaveText(
    "Effective configuration read back for this conversation.",
  );
  const conversationReadback = JSON.parse(
    await page.locator("#configuration").textContent(),
  );
  expect(conversationReadback.effective_configuration.order).toBe(
    "interpret_first",
  );
  expect(conversationReadback.turn_override_expires_after_request).toBe(false);
  expect(errors).toEqual([]);
});

test("unavailable backend is explicit and keeps mutations disabled", async ({
  page,
}) => {
  await page.route("**/api/experimental-controller", (route) =>
    route.fulfill({
      status: 503,
      contentType: "application/json",
      body: JSON.stringify({
        state: "unavailable",
        reason: "The Lab backend is not included in this package.",
      }),
    }),
  );
  await page.goto(`${origin}/learning-lab.html`);
  await expect(page.locator("#notice")).toContainText(
    "Experimental route unavailable",
  );
  await expect(page.locator("#notice")).toContainText(
    "not included in this package",
  );
  await expect(page.locator("#run")).toBeDisabled();
  await expect(page.locator("#activate")).toBeDisabled();
});

test("Learning Lab forwards ?dir= to backend and shows explicit refusal for non-project folders", async ({
  page,
}) => {
  const requestedUrls = [];
  await page.route("**/api/experimental-controller*", (route) => {
    requestedUrls.push(route.request().url());
    return route.fulfill({
      status: 400,
      contentType: "application/json",
      body: JSON.stringify({
        state: "refused",
        repo_scope: "/home/demo",
        reason:
          "Learning Lab requires a project repository folder, not your home or root directory.",
      }),
    });
  });
  await page.goto(
    `${origin}/learning-lab.html?dir=${encodeURIComponent("/home/demo")}`,
  );
  await expect(page.locator("#scope")).toHaveText("/home/demo");
  await expect(page.locator("#connection")).toHaveText(
    "Project folder required",
  );
  await expect(page.locator("#notice")).toContainText(
    "project repository folder",
  );
  await expect(page.locator("#run")).toBeDisabled();
  expect(requestedUrls.some((url) => url.includes("dir=%2Fhome%2Fdemo"))).toBe(
    true,
  );
});

test("source selection executes cleanly with retired bandit removed, unified ? popovers, and task-scoped review", async ({
  page,
}, testInfo) => {
  const errors = await connected(page);
  await expect(page.locator("#source-feedback-panel")).toHaveCount(0);
  const workingHelp = page.locator(
    '.lab-info-icon[data-lab-help="Working Record"]',
  );
  await workingHelp.click();
  await expect(page.locator("#lab-help-popout")).toBeVisible();
  await expect(page.locator("#lab-help-popout-body")).toContainText(
    "active repository",
  );
  await page.keyboard.press("Escape");
  await expect(page.locator("#lab-help-popout")).toBeHidden();

  await page.locator("#profile").selectOption("baseline");
  await page.locator("#run-form > details > summary").click();
  await page.locator("#inspect-controls").click();
  await expect(
    page.getByLabel("source_selection mode", { exact: true }),
  ).toBeVisible();
  await expect(
    page.locator(
      'select[aria-label="source_selection implementation"] option[value="adaptive"]',
    ),
  ).toHaveCount(0);
  await page
    .getByLabel("source_selection mode", { exact: true })
    .selectOption("active");
  await page
    .getByLabel("source_selection implementation", { exact: true })
    .selectOption("bm25");
  await page.locator("#control-scope").selectOption("conversation");
  await page.locator("#task-id").fill("T716-source-review-fixture");
  await page
    .locator("#request-text")
    .fill(
      "Explain exploration_limit in engine.py and its actual return value.",
    );
  await page.locator("#run").click();
  await expect(page.locator("#notice")).toContainText(
    "Prediction captured before learning",
    { timeout: 30000 },
  );
  await page.locator("#axis-response_detail").selectOption("brief");
  await page.locator("#feedback-scope").selectOption("task");
  await page.locator("#change-kind").selectOption("both");
  await page
    .locator("#correction-reason")
    .fill(
      "Authored fixture: task-scoped review remains previewed, acknowledged, applied, and reversible.",
    );
  await page.locator("#preview").click();
  await expect(page.locator("#preview-panel")).toBeVisible();
  await expect(page.locator("#preview-detail")).toContainText(
    '"scope": "task"',
  );
  await expect(page.locator("#activate")).toBeDisabled();
  await page.locator("#reviewer-kind").selectOption("owner");
  await page
    .locator("#reviewer")
    .fill("Playwright synthetic owner-review fixture");
  await page.locator("#review-ack").check();
  await page.locator("#activate").click();
  await expect(page.locator("#notice")).toContainText(
    "Reviewed update activated",
  );
  await page.locator("#reverse").click();
  await expect(page.locator("#notice")).toContainText(
    "Previous reviewed state restored",
  );
  await page.locator("#correction").scrollIntoViewIfNeeded();
  await page.screenshot({
    path: testInfo.outputPath("source-review-desktop.png"),
  });
  await page.setViewportSize({ width: 360, height: 640 });
  const overflow = await page.evaluate(
    () => document.documentElement.scrollWidth > window.innerWidth + 2,
  );
  expect(overflow).toBe(false);
  await page.screenshot({
    path: testInfo.outputPath("source-review-narrow.png"),
    fullPage: true,
  });
  expect(errors).toEqual([]);
});
