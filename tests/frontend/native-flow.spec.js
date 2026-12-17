import { expect, test } from "@playwright/test";
import fs from "node:fs/promises";
import path from "node:path";

const ROOT = "/projects/anisguard";
const A = "/projects/alpha";
const B = "/projects/beta";
const inspectors = [
  "/api/hela-status",
  "/api/workflow-contract",
  "/api/global-context/contract",
  "/api/settings-state",
  "/api/live-settings",
  "/api/live-pulse",
  "/api/telemetry",
];

async function install(
  page,
  { savedProject = null, editorAttempt = null } = {},
) {
  const contracts = Object.fromEntries(
    await Promise.all(
      ["workflow", "global_context", "agent_launch", "working_set"].map(
        async (name) => [
          name,
          JSON.parse(await fs.readFile(`${name}_contract.json`, "utf8")),
        ],
      ),
    ),
  );
  const uiRoot = path.resolve(process.cwd(), "ui");
  await page.route("http://native-flow.test/**", async (route) => {
    const url = new globalThis.URL(route.request().url());
    const asset = url.pathname === "/" ? "index.html" : url.pathname.slice(1);
    const filePath = path.resolve(uiRoot, asset);
    if (filePath !== uiRoot && !filePath.startsWith(uiRoot + path.sep))
      return route.abort();
    try {
      const stat = await fs.stat(filePath);
      if (!stat.isFile()) return route.abort();
    } catch {
      return route.abort();
    }
    const contentType = asset.endsWith(".html")
      ? "text/html; charset=utf-8"
      : asset.endsWith(".js") || asset.endsWith(".mjs")
        ? "text/javascript; charset=utf-8"
        : asset.endsWith(".css")
          ? "text/css; charset=utf-8"
          : asset.endsWith(".png")
            ? "image/png"
            : asset.endsWith(".svg")
              ? "image/svg+xml"
              : asset.endsWith(".woff2")
                ? "font/woff2"
                : asset.endsWith(".json")
                  ? "application/json; charset=utf-8"
                  : "application/octet-stream";
    return route.fulfill({ path: filePath, contentType });
  });
  await page.route("https://fonts.googleapis.com/**", (route) => route.abort());
  await page.addInitScript(
    ({ contracts, savedProject, editorAttempt, ROOT, A, B }) => {
      if (savedProject && !window.localStorage.getItem("native-flow-seeded")) {
        window.localStorage.setItem("anisguard_active_project", savedProject);
        window.localStorage.setItem("native-flow-seeded", "1");
      }
      window.localStorage.setItem("anisguard_sound", "off");
      window.__reads = [];
      window.__holds = [];
      window.__holdScope = null;
      window.__failHeLa = false;
      window.__missingHeLaStatus = false;
      window.__helaAssociation = null;
      window.__valueOffset = 0;
      window.__openedMaps = [];
      window.AnisGuardFlowMap = {
        open: async (scope) => window.__openedMaps.push(scope),
        close: () => {},
      };
      window.AnisGuardSourceMap = {
        open: async (scope) => window.__openedMaps.push(scope),
        close: () => {},
      };
      window.fetch = async (input, init = {}) => {
        const url = new window.URL(String(input), window.location.href);
        const scope = url.searchParams.get("dir") || ROOT;
        const endpoint = url.pathname;
        window.__reads.push({ endpoint, scope, method: init.method || "GET" });
        const value =
          (scope === A ? 11 : scope === B ? 22 : 33) + window.__valueOffset;
        // Ignore AbortSignal deliberately: generation checks must still reject
        // an already-produced response, including an A -> B -> A transition.
        if (scope === window.__holdScope && endpoint !== "/api/scan")
          await new Promise((resolve) => {
            window.__holds.push({ endpoint, scope, resolve });
          });
        let status = 200;
        let body = { success: true, state: "stopped" };
        if (endpoint === "/api/identity")
          body = { product: "anisguard", runtime_root: ROOT };
        if (endpoint === "/api/get-config") body = { config: {} };
        if (endpoint === "/api/status" || endpoint === "/api/scan")
          body = {
            host_system: "linux",
            repos:
              endpoint === "/api/scan"
                ? [
                    { name: "Alpha", path: A },
                    { name: "Beta", path: B },
                  ]
                : [],
          };
        if (endpoint === "/api/hela-status") {
          body = window.__failHeLa
            ? { success: false, error: "Native fixture unavailable" }
            : {
                success: true,
                repo_scope: scope,
                process_mode:
                  window.__helaAssociation?.learning_configured === false
                    ? "read_only"
                    : "learn",
                memory: {
                  active_episodes: value,
                  max_active_episodes: 12,
                  episodic_bytes: value * 1024,
                  max_episodic_bytes: 24576,
                  association_memory: window.__missingHeLaStatus
                    ? undefined
                    : {
                        retrievals: value,
                        nodes: value,
                        edges: value,
                        ...window.__helaAssociation,
                      },
                },
                retrieval_paths: {
                  associated: {
                    available: !window.__missingHeLaStatus,
                    learning:
                      window.__helaAssociation?.learning_enabled === true,
                  },
                },
                native: { server: { version: `scope-${value}` } },
              };
          if (window.__failHeLa) status = 503;
        }
        if (endpoint === "/api/workflow-contract")
          body = {
            contract: contracts.workflow,
            preference: { depth: value, overrides: {} },
            evidence_states: {},
          };
        if (endpoint === "/api/global-context/contract")
          body = {
            contract: contracts.global_context,
            preference: { mode: scope === A ? "off" : "on_demand" },
            effective: { label: scope, description: "Fixture policy" },
            evidence_states: {},
          };
        if (endpoint === "/api/agent-launch/contract")
          body = { contract: contracts.agent_launch, enforcement_states: {} };
        if (endpoint === "/api/working-set/contract")
          body = {
            contract: contracts.working_set,
            scope: {
              state: "canonical_repository_resolved",
              repo_scope: scope,
            },
            inspection: {
              success: true,
              state: `fixture_${value}`,
              state_hash: String(value).repeat(32),
            },
            backend_states: {
              working_set_transactions: { state: "available" },
            },
          };
        if (endpoint === "/api/settings-state")
          body = {
            success: true,
            repo_scope: scope,
            checked_at: "2026-10-18T00:00:00Z",
            rows: [],
            bindings: [],
            guidance: [],
            running: { state: "not_observed", workers: [] },
            saved: { state: "missing" },
            applied: { state: "missing" },
          };
        if (endpoint === "/api/live-settings")
          body = { success: true, repo_scope: scope, clients: [] };
        if (endpoint === "/api/live-pulse")
          body = {
            success: true,
            repo_scope: scope,
            verdict: "WORKING",
            verdict_label: "WORKING",
            headline: `Fixture pulse for ${scope} (${value})`,
            gates: {},
          };
        if (endpoint === "/api/controller-packet-profile")
          body = {
            success: true,
            repo_scope: scope,
            profile: "standard",
          };
        if (endpoint === "/api/editor-live")
          body = {
            success: true,
            state: "running",
            last_attempt: editorAttempt,
          };
        if (endpoint === "/api/context-health")
          body = {
            workspace: { canonical_path: scope },
            generated_at: "2026-10-18T00:00:00Z",
            memory: {
              repository: {
                core: { state: "observed", bytes: value * 10 },
                episodic: { state: "observed", bytes: value * 20 },
                archival: { state: "missing" },
              },
              shared_global: {
                core: { state: "observed", bytes: 512 },
                episodic: { state: "missing" },
                archival: { state: "missing" },
              },
              foundation: { state: "observed", bytes: 256 },
            },
            health_metrics: {},
          };
        if (endpoint === "/api/transparency")
          body = {
            success: true,
            repo_scope: scope,
            generated_at: "2026-10-18T00:00:00Z",
            pdgd: {
              pdgd_updates: value,
              global_pdgd_prior: { global_updates: 1 },
              active_path_boosts: 2,
              effective_pdgd_weights: { lexical: 1.0 },
              memory_factors: {
                episodic_actr_decay: 0.5,
                pdgd_prior_strength: 2.0,
                hela_coedit_fallback: 1.0,
              },
            },
          };
        if (endpoint === "/api/doctor")
          body = {
            success: true,
            status: "healthy",
            summary: { passed: 4, total: 4, warnings: 0 },
          };
        if (endpoint === "/api/memory-factors") {
          window.__lastMemoryFactorsBody = JSON.parse(init.body || "{}");
          body = { success: true, status: "saved" };
        }
        return new window.Response(JSON.stringify(body), {
          status,
          headers: { "Content-Type": "application/json" },
        });
      };
    },
    { contracts, savedProject, editorAttempt, ROOT, A, B },
  );
}

async function scan(page) {
  await page.locator("#target-dir-input").fill("/projects");
  await page.locator("#btn-scan").click();
  await expect(page.locator("#runtime-repos input")).toHaveCount(2);
  await expect(page.locator("#terminal-output")).toContainText(
    "Scan complete.",
  );
}

test("batch selection makes no inspections and keeps all single-project consumers on the active project", async ({
  page,
}) => {
  const errors = [];
  page.on("pageerror", (error) => errors.push(error.message));
  await install(page);
  await page.goto("http://native-flow.test/");
  await expect(page.locator("#active-project-select")).toHaveValue(ROOT);
  await scan(page);
  await page.locator("#active-project-select").selectOption(B);
  await expect(page.locator("#hela-coactivation")).toHaveText("22 retrievals");
  await expect(page.locator("#hela-repository")).toHaveText(B);
  await expect(page.locator("#global-context-summary")).toContainText(B);
  await expect(page.locator("#live-settings-scope")).toContainText(B);
  await expect(page.locator("#settings-state-scope")).toContainText(B);
  await expect(page.locator("#live-pulse-headline")).toContainText(B);
  await page.evaluate(() => {
    window.__reads = [];
  });
  await page.locator(`#runtime-repos input[value="${B}"]`).uncheck();
  await page.locator(`#runtime-repos input[value="${A}"]`).uncheck();
  await page.waitForTimeout(50);
  expect(await page.evaluate(() => window.__reads)).toEqual([]);
  await expect(page.locator("#active-project-select")).toHaveValue(B);
  await page.locator("#header-source-map").click();
  await expect
    .poll(() => page.evaluate(() => window.__openedMaps))
    .toEqual([B]);
  expect(errors).toEqual([]);
  expect(
    await page.evaluate(() => window.__ANISGUARD_RUNTIME_ERRORS__),
  ).toEqual([]);
});

test("Source Map launch failures stay independent of Project Map", async ({
  page,
}) => {
  await install(page);
  await page.goto("http://native-flow.test/");
  await expect(page.locator("#active-project-select")).toHaveValue(ROOT);
  const previousSummary = await page
    .locator("#project-map-summary")
    .textContent();
  await page.evaluate(() => {
    window.AnisGuardSourceMap.open = async () => {
      throw new Error("Standalone viewer unavailable");
    };
  });
  await page.locator("#header-source-map").click();
  await expect(page.locator("#source-map-launch-status")).toHaveText(
    "Source Map could not open — Standalone viewer unavailable",
  );
  await expect(page.locator("#card-repo-tools")).not.toHaveClass(/\bopen\b/);
  await expect(page.locator("#project-map-summary")).toHaveText(
    previousSummary,
  );
});

test("URL, last-used project and runtime-root fallback survive scanning and reload", async ({
  page,
}) => {
  await install(page, { savedProject: A });
  await page.goto(`http://native-flow.test/?dir=${encodeURIComponent(B)}`);
  await expect(page.locator("#active-project-select")).toHaveValue(B);
  await scan(page);
  await page.locator("#active-project-select").selectOption(A);
  expect(new globalThis.URL(page.url()).searchParams.get("dir")).toBe(A);
  await page.reload();
  await expect(page.locator("#active-project-select")).toHaveValue(A);
  await page.goto("http://native-flow.test/");
  await expect(page.locator("#active-project-select")).toHaveValue(A);
  await page.evaluate(() =>
    window.localStorage.removeItem("anisguard_active_project"),
  );
  await page.reload();
  await expect(page.locator("#active-project-select")).toHaveValue(ROOT);
  await page.goto("http://native-flow.test/?view=source-map");
  await expect
    .poll(() => page.evaluate(() => window.__openedMaps))
    .toEqual([ROOT]);
});

test("late A replies cannot replace B evidence; explicit refresh reloads once and reports native failure", async ({
  page,
}) => {
  await install(page);
  await page.goto("http://native-flow.test/");
  await scan(page);
  await page.evaluate((scope) => {
    window.__holdScope = scope;
  }, A);
  await page.locator("#active-project-select").selectOption(A);
  await expect.poll(() => page.evaluate(() => window.__holds.length)).toBe(8);
  await page.locator("#active-project-select").selectOption(B);
  await expect(page.locator("#hela-coactivation")).toHaveText("22 retrievals");
  await page.evaluate(() => {
    window.__holdScope = null;
    for (const held of window.__holds.splice(0)) held.resolve();
  });
  await expect(page.locator("#hela-repository")).toHaveText(B);
  await expect(page.locator("#hela-coactivation")).toHaveText("22 retrievals");
  await expect(page.locator("#slider-workflow-depth")).toHaveValue("22");
  await expect(page.locator("#global-context-summary")).toContainText(B);
  await expect(page.locator("#live-settings-scope")).toContainText(B);
  await expect(page.locator("#settings-state-scope")).toContainText(B);
  await expect(page.locator("#live-pulse-headline")).toContainText(`${B} (22)`);
  await page.evaluate(() => {
    window.__reads = [];
    window.__failHeLa = true;
  });
  await page.locator("#btn-active-project-refresh").click();
  await expect(page.locator("#hela-native-line")).toHaveText(
    "Native fixture unavailable",
  );
  const calls = await page.evaluate(() => window.__reads);
  for (const endpoint of inspectors) {
    expect(calls.filter((call) => call.endpoint === endpoint)).toEqual([
      { endpoint, scope: B, method: "GET" },
    ]);
  }
  await expect(page.locator("#hela-direct-status")).toHaveText("UNAVAILABLE");
  await expect(page.locator("#hela-coactivation")).toHaveText("—");
  // An earlier A request must also stay stale after returning to A later.
  await page.evaluate((scope) => {
    window.__failHeLa = false;
    window.__holdScope = scope;
  }, A);
  await page.locator("#active-project-select").selectOption(A);
  await expect.poll(() => page.evaluate(() => window.__holds.length)).toBe(8);
  await page.locator("#active-project-select").selectOption(B);
  await expect(page.locator("#hela-coactivation")).toHaveText("22 retrievals");
  await page.evaluate(() => {
    window.__holdScope = null;
    window.__valueOffset = 100;
  });
  await page.locator("#active-project-select").selectOption(A);
  await expect(page.locator("#hela-coactivation")).toHaveText("111 retrievals");
  await page.evaluate(() => {
    for (const held of window.__holds.splice(0)) held.resolve();
  });
  await expect(page.locator("#hela-coactivation")).toHaveText("111 retrievals");
  await expect(page.locator("#slider-workflow-depth")).toHaveValue("100");
});

test("HeLa keeps graph reads available while learning is paused", async ({
  page,
}) => {
  await install(page);
  await page.goto("http://native-flow.test/");
  await page.locator("#card-rag .feature-card-header").click();
  const refresh = page.locator("#btn-hela-refresh");
  const associatedStatus = page.locator("#hela-associated-status");
  const nativeDetail = page.locator("#hela-native-line");
  for (const [state, reason] of [
    ["busy", "Another process is updating the association graph."],
    ["legacy_directory", "An old lock directory is blocking graph updates."],
    ["unsafe", "The graph's write lock failed a safety check."],
    ["unavailable", "The graph's write lock is unavailable."],
  ]) {
    await page.evaluate((lockState) => {
      window.__helaAssociation = {
        state: "ready",
        learning_configured: true,
        learning_enabled: false,
        write_lock_state: lockState,
      };
    }, state);
    await refresh.click();
    await expect(associatedStatus).toHaveText("LEARNING PAUSED");
    await expect(nativeDetail).toContainText(reason);
    await expect(page.locator("#hela-direct-status")).toHaveText("AVAILABLE");
    await expect(page.locator("#hela-graph")).toHaveText("33 nodes · 33 links");
  }
  for (const [state, reason, message] of [
    [
      "recovery_required",
      "state_unavailable",
      "The association graph could not be read.",
    ],
    [
      "ready",
      "graph_write_unsafe",
      "The association graph cannot be safely updated.",
    ],
  ]) {
    await page.evaluate(
      ({ state, reason }) => {
        window.__helaAssociation = {
          state,
          learning_configured: true,
          learning_enabled: false,
          learning_reason: reason,
          write_lock_state: "busy",
        };
      },
      { state, reason },
    );
    await refresh.click();
    await expect(associatedStatus).toHaveText("LEARNING PAUSED");
    await expect(nativeDetail).toContainText(message);
    await expect(nativeDetail).not.toContainText("Another process is updating");
  }
  await page.evaluate(() => {
    window.__missingHeLaStatus = true;
  });
  await refresh.click();
  await expect(associatedStatus).toHaveText("UNAVAILABLE");
  await expect(nativeDetail).toContainText(
    "Native association status is unavailable.",
  );
  await expect(page.locator("#hela-graph")).toHaveText("—");
  await expect(page.locator("#hela-direct-status")).toHaveText("AVAILABLE");
  await page.evaluate(() => {
    window.__missingHeLaStatus = false;
  });
  for (const [learning, status] of [
    [true, "LEARN MODE"],
    [false, "READ ONLY"],
  ]) {
    await page.evaluate((enabled) => {
      window.__helaAssociation = {
        state: "ready",
        learning_configured: enabled,
        learning_enabled: enabled,
        write_lock_state: "available",
      };
    }, learning);
    await refresh.click();
    await expect(associatedStatus).toHaveText(status);
    await expect(nativeDetail).not.toContainText("write lock");
  }
});

test("project controls stay reachable with keyboard and scrolling at short and narrow sizes", async ({
  page,
}) => {
  await install(page, {
    editorAttempt: {
      observed_at: "2026-10-18T00:00:00Z",
      success: false,
      outcome: "failed",
      error: "Fixture reapply refused",
    },
  });
  await page.goto("http://native-flow.test/");
  await expect(page.locator("#active-project-select")).toHaveValue(ROOT);
  await expect(page.locator("#editor-live-status")).toContainText(
    "Running policy: running. Last reapply: failed — Fixture reapply refused",
  );
  for (const viewport of [
    { width: 1280, height: 800 },
    { width: 1024, height: 420 },
    { width: 390, height: 700 },
  ]) {
    await page.setViewportSize(viewport);
    const selector = page.locator("#active-project-select");
    await selector.scrollIntoViewIfNeeded();
    await selector.focus();
    await expect(selector).toBeFocused();
    await expect(selector).toBeInViewport();
    await page.keyboard.press("Tab");
    await expect(page.locator("#btn-active-project-refresh")).toBeFocused();
    const box = await selector.boundingBox();
    expect(box.x).toBeGreaterThanOrEqual(0);
    expect(box.x + box.width).toBeLessThanOrEqual(viewport.width);
    await page.mouse.move(200, 200);
    await page.mouse.wheel(0, 500);
    await expect
      .poll(() => page.evaluate(() => window.scrollY))
      .toBeGreaterThan(0);
    await page.locator("#btn-active-project-refresh").scrollIntoViewIfNeeded();
    await page.locator("#btn-active-project-refresh").focus();
    const beforeKeyboard = await page.evaluate(() => window.scrollY);
    await page.keyboard.press("PageDown");
    await expect
      .poll(() => page.evaluate(() => window.scrollY))
      .toBeGreaterThan(beforeKeyboard);
    await selector.scrollIntoViewIfNeeded();
  }
  await page.screenshot({
    path: "/tmp/anisguard-active-project-narrow.png",
  });
});

test("recent folders cycle to top, home root persists, Previous Folder reverts, and manual path switches cleanly", async ({
  page,
}) => {
  await install(page, { savedProject: "/path/to/your/home" });
  await page.goto("http://native-flow.test/");
  await expect(page.locator("#active-project-select")).toHaveValue(
    "/path/to/your/home",
  );
  await expect(page.locator("#active-project-input")).toHaveValue("/path/to/your/home");
  await scan(page);
  await page.locator("#active-project-select").selectOption(B);
  await expect(page.locator("#active-project-select")).toHaveValue(B);
  await expect(page.locator("#active-project-input")).toHaveValue(B);

  // Previous folder (/path/to/your/home cycles right to the top behind the current selection
  const topValues = await page
    .locator("#active-project-select option")
    .evaluateAll((nodes) => nodes.slice(0, 3).map((node) => node.value));
  expect(topValues[0]).toBe(B);
  expect(topValues[1]).toBe("/path/to/your/home");

  // One-click PREVIOUS FOLDER jumps straight back
  const backButton = page.locator("#btn-active-project-back");
  await expect(backButton).toBeEnabled();
  await backButton.click();
  await expect(page.locator("#active-project-select")).toHaveValue(
    "/path/to/your/home",
  );

  // Manual path typing + Enter switches directly and remembers previous folder
  await page.locator("#active-project-input").fill(A);
  await page.locator("#active-project-input").press("Enter");
  await expect(page.locator("#active-project-select")).toHaveValue(A);
  await expect(page.locator("#active-project-input")).toHaveValue(A);
  const afterManual = await page
    .locator("#active-project-select option")
    .evaluateAll((nodes) => nodes.slice(0, 2).map((node) => node.value));
  expect(afterManual).toEqual([A, "/path/to/your/home"]);
});

test("Memory Health auto-refreshes on expand/switch and Transparency targets active project instead of scan root", async ({
  page,
}) => {
  await install(page);
  await page.goto("http://native-flow.test/");
  await scan(page);
  await page.locator("#target-dir-input").fill("/scan-parent-only");
  await page.locator("#active-project-select").selectOption(A);

  // Expanding Memory Health auto-loads active project without clicking Refresh Health
  await page.locator("#card-context-health .feature-card-header").click();
  await expect(page.locator("#context-health-summary")).toContainText(A);

  // Switching active project while Memory Health is open auto-refreshes the new project
  await page.locator("#active-project-select").selectOption(B);
  await expect(page.locator("#context-health-summary")).toContainText(B);

  // Opening BM25 & HeLa RAG loads Transparency for active project B (not /scan-parent-only)
  await page.locator("#card-rag .feature-card-header").click();
  await expect(page.locator("#transparency-repo-scope")).toHaveText(B);

  // Saving Memory Factors sends active project B, not #target-dir-input
  await page
    .locator('#transparency-factors-form button[type="submit"]')
    .click();
  await expect
    .poll(() => page.evaluate(() => window.__lastMemoryFactorsBody?.dir))
    .toBe(B);

  // Real workflow_contract.json renders all 10 override floaters including HeLa restart-required tag
  await page.locator("#card-workflow .feature-card-header").click();
  await page.locator("#workflow-profile-overrides > summary").click();
  await expect(
    page.locator(
      '#workflow-advanced-controls .info-icon[data-help^="Workflow Override:"]',
    ),
  ).toHaveCount(10);
  await expect(
    page.locator("#workflow-control-evidence-hela_process_mode"),
  ).toHaveText("Engine (restart required)");
});
