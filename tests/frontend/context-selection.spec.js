import { test, expect } from "./support/backend.js";
import fs from "node:fs";
import path from "node:path";

function readConfig(backend) {
  return JSON.parse(fs.readFileSync(backend.configPath, "utf8"));
}

async function openEvidenceCard(page, backend) {
  await page.goto(backend.url, { waitUntil: "domcontentloaded" });
  await expect(page.locator("#workflow-depth-display")).toContainText(
    "EXPLORATORY",
  );
  await expect(page.locator("#slider-context")).toHaveValue("0");
  await page.locator("#card-context .feature-card-header").click();
  await expect(page.locator("#evidence-contract-summary")).toContainText(
    "Forensic",
  );
}

async function setSlider(page, selector, value) {
  await page.locator(selector).evaluate((input, next) => {
    input.value = String(next);
    input.dispatchEvent(new window.Event("input", { bubbles: true }));
    input.dispatchEvent(new window.Event("change", { bubbles: true }));
  }, value);
}

test("evidence choices save and reload independently, and full clear removes stale cached caps", async ({
  page,
  backend,
}) => {
  const pageErrors = [];
  page.on("pageerror", (error) => pageErrors.push(error.message));
  await page.addInitScript(() => {
    window.localStorage.setItem(
      "anisguard_feature_config",
      JSON.stringify({
        "evidence-selection-mode": "auto",
        "continuity-packet-bytes": "8192",
      }),
    );
  });
  await openEvidenceCard(page, backend);
  const mode = page.locator("#evidence-selection-mode");
  const cap = page.locator("#continuity-packet-bytes");
  await expect(mode).toHaveValue("pinned");
  await expect(cap).toHaveValue("");
  await expect(page.locator("#slider-val-display")).toContainText("Saver");
  await expect(page.locator("#continuity-budget-summary")).toContainText(
    "4,096 bytes",
  );
  await expect(page.locator("#evidence-policy-summary")).toContainText(
    "Query selection is not observed",
  );

  await mode.selectOption("auto");
  await expect
    .poll(() => readConfig(backend)["evidence-selection-mode"])
    .toBe("auto");
  await expect(page.locator("#evidence-allowance-label")).toHaveText(
    "Auto evidence ceiling",
  );
  await cap.fill("8192");
  await cap.press("Tab");
  await expect
    .poll(() => readConfig(backend)["continuity-packet-bytes"])
    .toBe("8192");
  await expect(page.locator("#continuity-budget-summary")).toContainText(
    "independent of the evidence slider",
  );
  expect(readConfig(backend).workflow.depth).toBe(70);
  await page.reload({ waitUntil: "domcontentloaded" });
  await expect(mode).toHaveValue("auto");
  await expect(cap).toHaveValue("8192");
  await expect(page.locator("#slider-context")).toHaveValue("0");
  await expect(page.locator("#slider-workflow-depth")).toHaveValue("70");
  await page.locator("#card-context .feature-card-header").click();

  await setSlider(page, "#slider-workflow-depth", 90);
  await expect.poll(() => readConfig(backend).workflow.depth).toBe(90);
  expect(readConfig(backend)["slider-context"]).toBe("0");
  expect(readConfig(backend)["continuity-packet-bytes"]).toBe("8192");
  await setSlider(page, "#slider-context", 50);
  await expect.poll(() => readConfig(backend)["slider-context"]).toBe("50");
  expect(readConfig(backend).workflow.depth).toBe(90);
  await expect(page.locator("#evidence-policy-summary")).toContainText(
    "Deep ceiling",
  );

  const fullSave = page.waitForRequest((request) =>
    request.url().endsWith("/api/save-config"),
  );
  await page.locator("#btn-apply-features").click();
  const fullRequest = await fullSave;
  expect(fullRequest.postDataJSON()["evidence-selection-mode"]).toBe("auto");
  expect(fullRequest.postDataJSON()["continuity-packet-bytes"]).toBe(8192);
  await expect(page.locator("#evidence-preference-status")).toContainText(
    "Choices saved in the starting template",
  );
  expect(readConfig(backend).owner_custom).toBe("preserve");
  await page
    .locator("#card-context")
    .screenshot({ path: "/tmp/anisguard-t708-context-desktop.png" });

  // A blank edited draft must send a deliberate removal in the full save too.
  await cap.evaluate((input) => {
    input.value = "";
    input.dispatchEvent(new window.Event("input", { bubbles: true }));
  });
  const clearSave = page.waitForRequest((request) =>
    request.url().endsWith("/api/save-config"),
  );
  await page.locator("#btn-apply-features").click();
  expect(
    (await clearSave).postDataJSON()["continuity-packet-bytes"],
  ).toBeNull();
  await expect
    .poll(() => Object.hasOwn(readConfig(backend), "continuity-packet-bytes"))
    .toBe(false);
  await expect(page.locator("#continuity-budget-summary")).toContainText(
    "Legacy continuity budget",
  );
  await page.reload({ waitUntil: "domcontentloaded" });
  await expect(mode).toHaveValue("auto");
  await expect(cap).toHaveValue("");
  expect(
    await page.evaluate(() =>
      Object.hasOwn(
        JSON.parse(window.localStorage.getItem("anisguard_feature_config")),
        "continuity-packet-bytes",
      ),
    ),
  ).toBe(false);
  expect(readConfig(backend).workflow.depth).toBe(90);
  expect(pageErrors).toEqual([]);
  expect(
    await page.evaluate(() => window.__ANISGUARD_RUNTIME_ERRORS__),
  ).toEqual([]);
});

test("narrow controls reject invalid budgets, clear explicitly, and keep zero as Saver", async ({
  page,
  backend,
}) => {
  await page.setViewportSize({ width: 375, height: 812 });
  const pageErrors = [];
  page.on("pageerror", (error) => pageErrors.push(error.message));
  await openEvidenceCard(page, backend);
  const cap = page.locator("#continuity-packet-bytes");
  await expect(cap).toHaveAttribute("min", "1024");
  await expect(cap).toHaveAttribute("max", "65536");
  const original = fs.readFileSync(backend.configPath, "utf8");
  const fullSaves = [];
  page.on("request", (request) => {
    if (request.url().endsWith("/api/save-config"))
      fullSaves.push(request.postDataJSON());
  });
  for (const invalid of ["1023", "65537", "1024.5"]) {
    await cap.fill(invalid);
    await cap.dispatchEvent("change");
    await page.locator("#btn-apply-features").click();
    await expect(page.locator("#evidence-preference-status")).toContainText(
      "Continuity budget was not saved",
    );
    expect(await cap.evaluate((input) => input.checkValidity())).toBe(false);
    expect(fs.readFileSync(backend.configPath, "utf8")).toBe(original);
  }
  expect(fullSaves).toEqual([]);
  await cap.fill("1024");
  await cap.press("Tab");
  await expect
    .poll(() => readConfig(backend)["continuity-packet-bytes"])
    .toBe("1024");
  await page.locator("#btn-clear-continuity-budget").click();
  await expect
    .poll(() => Object.hasOwn(readConfig(backend), "continuity-packet-bytes"))
    .toBe(false);
  await expect(cap).toHaveValue("");
  await expect(page.locator("#continuity-budget-summary")).toContainText(
    "4,096 bytes",
  );
  await expect(page.locator("#evidence-preference-status")).toContainText(
    "saved in the starting template",
  );
  await expect(page.locator("#live-settings-enabled")).not.toBeChecked();
  await page.reload({ waitUntil: "domcontentloaded" });
  await expect(cap).toHaveValue("");
  await expect(page.locator("#slider-context")).toHaveValue("0");
  await expect(page.locator("#slider-val-display")).toContainText("Saver");
  await page.locator("#card-context .feature-card-header").click();
  const inputBox = await cap.boundingBox();
  expect(inputBox.x).toBeGreaterThanOrEqual(0);
  expect(inputBox.x + inputBox.width).toBeLessThanOrEqual(375);
  await page
    .locator("#card-context")
    .screenshot({ path: "/tmp/anisguard-t708-context-narrow.png" });
  expect(readConfig(backend).workflow.depth).toBe(70);
  expect(pageErrors).toEqual([]);
  expect(
    await page.evaluate(() => window.__ANISGUARD_RUNTIME_ERRORS__),
  ).toEqual([]);
});

test("coordination refresh is scoped and read-only, ignores an old response, and reports unavailable backends", async ({
  page,
  backend,
}) => {
  const projects = path.join(backend.root, "projects");
  const first = path.join(projects, "first");
  const second = path.join(projects, "second");
  for (const project of [first, second]) {
    fs.mkdirSync(path.join(project, ".git"), { recursive: true });
    fs.writeFileSync(
      path.join(project, "owner.txt"),
      "Preserve this content\n",
    );
  }
  const stationRequests = [];
  await page.route("**/api/hela-status?**", (route) =>
    route.fulfill({
      status: 501,
      json: {
        success: false,
        error: "Native status not exercised by this station UI test",
      },
    }),
  );
  page.on("request", (request) => {
    if (request.url().includes("/api/liaison-station"))
      stationRequests.push({ url: request.url(), method: request.method() });
  });
  await page.goto(backend.url);
  await page.locator("#target-dir-input").fill(projects);
  await page.locator("#btn-scan").click();
  await expect(page.locator("#runtime-repos input")).toHaveCount(2);
  await page.locator("#active-project-select").selectOption(first);
  expect(stationRequests).toEqual([]);
  const open = page.locator("#btn-liaison-station");
  const dialog = page.locator("#liaison-station-dialog");
  await open.click();
  await expect(dialog).toBeVisible();
  await expect(page.locator("#liaison-station-project")).toHaveText(first);
  await expect(page.locator("#liaison-station-status")).toContainText(
    "background worker is offline",
  );
  await expect(page.locator("#liaison-station-objectives")).toContainText(
    "No objectives have been authorized",
  );
  await expect(page.locator("#liaison-station-arm")).toBeHidden();
  expect(fs.readFileSync(path.join(first, "owner.txt"), "utf8")).toBe(
    "Preserve this content\n",
  );
  expect(
    fs.existsSync(
      path.join(first, ".agents", "working", "liaison-station-v1.json"),
    ),
  ).toBe(false);

  let release;
  let reached;
  let finished;
  const intercepted = new Promise((resolve) => {
    reached = resolve;
  });
  const hold = new Promise((resolve) => {
    release = resolve;
  });
  const done = new Promise((resolve) => {
    finished = resolve;
  });
  await page.route("**/api/liaison-station?**", async (route) => {
    const response = await route.fetch();
    reached();
    await hold;
    await route.fulfill({ response });
    finished();
  });
  await page.locator("#liaison-station-refresh").click();
  await intercepted;
  await page.locator("#liaison-station-close").click();
  await page.locator("#active-project-select").selectOption(second);
  await page.unroute("**/api/liaison-station?**");
  await open.click();
  await expect(page.locator("#liaison-station-project")).toHaveText(second);
  await expect(page.locator("#liaison-station-status")).toContainText(
    "background worker is offline",
  );
  release();
  await done;
  await expect(page.locator("#liaison-station-project")).toHaveText(second);
  await expect(page.locator("#liaison-station-status")).not.toContainText(
    "different repository",
  );
  expect(stationRequests.every((request) => request.method === "GET")).toBe(
    true,
  );
  expect(stationRequests.at(-1).url).toContain(encodeURIComponent(second));
  expect(fs.readFileSync(path.join(second, "owner.txt"), "utf8")).toBe(
    "Preserve this content\n",
  );
  expect(
    fs.existsSync(
      path.join(second, ".agents", "working", "liaison-station-v1.json"),
    ),
  ).toBe(false);

  await page.route("**/api/liaison-station?**", (route) =>
    route.fulfill({
      status: 501,
      json: {
        success: false,
        error: "Python backend is required for the Liaison station.",
      },
    }),
  );
  await page.locator("#liaison-station-refresh").click();
  await expect(page.locator("#liaison-station-status")).toContainText(
    "Station unavailable. Python backend is required",
  );
  await expect(page.locator("#liaison-station-arm")).toBeHidden();
  await page.locator("#liaison-station-close").click();
  await expect(dialog).toBeHidden();
  expect(
    await page.evaluate(() => window.__ANISGUARD_RUNTIME_ERRORS__),
  ).toEqual([]);
});

test("explicit UI context sampling labels the saved continuity budget without native application claims", async ({
  page,
  backend,
}) => {
  fs.writeFileSync(
    backend.configPath,
    JSON.stringify({
      ...readConfig(backend),
      "evidence-selection-mode": "auto",
      "continuity-packet-bytes": "16384",
    }),
  );
  const project = path.join(path.dirname(backend.configPath), "sample-project");
  fs.mkdirSync(path.join(project, ".git"), { recursive: true });
  await page.route("**/api/hela-status?**", async (route) =>
    route.fulfill({
      status: 501,
      contentType: "application/json",
      body: JSON.stringify({
        success: false,
        error: "Native snapshot not exercised by this UI test",
      }),
    }),
  );
  await page.goto(backend.url, { waitUntil: "domcontentloaded" });
  await page.locator("#target-dir-input").fill(project);
  await page.locator("#btn-scan").click();
  await expect(page.locator("#runtime-repos input")).toHaveCount(1);
  await page.locator("#active-project-select").selectOption(project);
  await page.locator("#card-context .feature-card-header").click();
  await page.locator("#conversation-context-details summary").click();
  await page
    .locator("#conversation-context-query")
    .fill("current decisions and corrections");
  const sampling = page.waitForResponse((response) =>
    response.url().endsWith("/api/conversation-context/sample"),
  );
  await page.locator("#btn-conversation-context-sample").click();
  const result = await (await sampling).json();
  expect(result.sampling_preferences.scope).toBe(
    "saved_choice_for_explicit_ui_sample",
  );
  expect(result.sampling_preferences.query_selection_observed).toBe(false);
  expect(result.sampling_preferences.native_applied_state_observed).toBe(false);
  await expect(page.locator("#conversation-context-packet")).toContainText(
    "UI SAMPLE 16,384 BYTES (separate saved budget)",
  );
  await expect(page.locator("#conversation-context-client")).toHaveText(
    "PENDING ACCEPTANCE",
  );
  expect(readConfig(backend)["slider-context"]).toBe("0");
  expect(
    await page.evaluate(() => window.__ANISGUARD_RUNTIME_ERRORS__),
  ).toEqual([]);
});
