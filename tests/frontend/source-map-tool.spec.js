import { expect, test } from "@playwright/test";
import { createHash } from "node:crypto";
import { Buffer } from "node:buffer";
import { readFile } from "node:fs/promises";
import path from "node:path";

const ROOT = process.cwd();
const SCOPE = "/fixture/project";
const SHA = "a".repeat(64);
const graph = {
  repo_scope: SCOPE,
  selection: ".",
  status: "stale",
  nodes: [
    { id: "front", kind: "module", label: "Frontend", path: "ui" },
    { id: "back", kind: "module", label: "Backend", path: "." },
    {
      id: "entry",
      parent: "front",
      kind: "file",
      label: "entry.js",
      path: "ui/entry.js",
      sha256: SHA,
    },
    {
      id: "server",
      parent: "back",
      kind: "file",
      label: "server.py",
      path: "server.py",
      sha256: SHA,
    },
    {
      id: "run",
      parent: "entry",
      kind: "symbol",
      label: "run",
      path: "ui/entry.js",
      sha256: SHA,
      line: 3,
    },
    ...Array.from({ length: 45 }, (_, i) => ({
      id: `extra${i}`,
      parent: "front",
      kind: "file",
      label: `extra${i}.js`,
      path: `ui/extra${i}.js`,
      sha256: SHA,
    })),
  ],
  edges: [
    { source: "entry", target: "server", kind: "http", confidence: "static" },
  ],
};

async function install(
  page,
  packet = graph,
  origin = "http://source-tool.test",
) {
  const calls = [];
  await page.route("**/*", async (route) => {
    const url = new globalThis.URL(route.request().url());
    calls.push({
      path: url.pathname,
      method: route.request().method(),
      query: url.search,
    });
    if (url.origin !== origin) return route.abort();
    if (url.pathname === "/")
      return route.fulfill({
        contentType: "text/html",
        body: '<button id="open">Open standalone Source Map</button><div id="old-project-map">Preserved</div>',
      });
    if (
      url.pathname === "/api/project-flow" ||
      url.pathname === "/api/project-flow/analyze"
    )
      return route.fulfill({ json: packet });
    if (url.pathname === "/api/project-flow/source")
      return route.fulfill({
        json: {
          repo_scope: SCOPE,
          selection: ".",
          path: url.searchParams.get("path"),
          sha256: url.searchParams.get("sha256"),
          text: "function run() { return 1; }",
          start_line: 1,
          end_line: 1,
        },
      });
    if (url.pathname === "/source-lens-console.html") {
      const html = await readFile(path.join(ROOT, "ui", url.pathname), "utf8");
      return route.fulfill({
        contentType: "text/html",
        body: html.replace(
          "</head>",
          '<script>window.__ANISGUARD_TOKEN__ = "test-scope-token";</script></head>',
        ),
      });
    }
    if (url.pathname === "/api/source-lens-workbench") {
      const request = route.request().postDataJSON();
      const session = {
        session_id: "fixture",
        generation: 1,
        status: "queued",
        message: "Analysis queued",
      };
      return route.fulfill({
        json: {
          success: true,
          repo_scope: request.repo_scope,
          result:
            request.operation === "availability"
              ? { available: true, message: "Local binary engine ready" }
              : request.operation === "current"
                ? { session }
                : session,
        },
      });
    }
    if (
      [
        "/source-lens-console.js",
        "/source-lens-console.css",
        "/theme-tokens.css",
        "/vendor/decomp-anything/console-components.css",
        "/vendor/cytoscape/cytoscape.min.js",
      ].includes(url.pathname)
    )
      return route.fulfill({ path: path.join(ROOT, "ui", url.pathname) });
    return route.abort();
  });
  await page.goto(origin);
  await page.addStyleTag({ path: path.join(ROOT, "ui/theme-tokens.css") });
  await page.addStyleTag({ path: path.join(ROOT, "ui/source-map-viewer.css") });
  await page.addStyleTag({ path: path.join(ROOT, "ui/source-map-tool.css") });
  await page.addScriptTag({
    path: path.join(ROOT, "ui/vendor/gitdiagram/source-map-viewer.js"),
  });
  await page.evaluate((repo) => {
    document
      .querySelector("#open")
      .addEventListener("click", () => window.AnisGuardSourceMap.open(repo));
  }, SCOPE);
  await page
    .getByRole("button", { name: "Open standalone Source Map" })
    .click();
  return calls;
}

const tab = (page, name) =>
  page.locator(".sm-tabs").getByRole("button", { name, exact: true });

test("Source Lens opens verified public text and the scoped local workbench inside Source Map", async ({
  page,
}) => {
  const calls = await install(page, graph, "https://source-tool.test");
  const publicRequests = [];
  const commit = "c".repeat(40);
  const source = Buffer.from(
    "<script>window.fixtureExecuted = true;</script>\n",
  );
  const blob = createHash("sha1")
    .update(`blob ${source.length}\0`)
    .update(source)
    .digest("hex");
  await page.route("https://api.github.com/**", async (route) => {
    const request = route.request();
    const url = new globalThis.URL(request.url());
    publicRequests.push(url.pathname);
    expect(request.headers()).not.toHaveProperty("x-anisguard-token");
    expect(request.headers()).not.toHaveProperty("authorization");
    expect(request.headers()).not.toHaveProperty("referer");
    const headers = { "Access-Control-Allow-Origin": "*" };
    if (url.pathname.endsWith("/commits/HEAD"))
      return route.fulfill({ body: commit, headers });
    if (url.pathname.endsWith(`/git/trees/${commit}`))
      return route.fulfill({
        headers,
        json: {
          truncated: true,
          tree: [
            {
              type: "blob",
              mode: "100644",
              path: "src/index.html",
              sha: blob,
              size: source.length,
            },
            {
              type: "blob",
              mode: "120000",
              path: "symlink",
              sha: blob,
              size: source.length,
            },
          ],
        },
      });
    if (url.pathname.endsWith(`/git/blobs/${blob}`))
      return route.fulfill({
        headers,
        json: {
          sha: blob,
          size: source.length,
          encoding: "base64",
          content: source.toString("base64"),
        },
      });
    return route.abort();
  });

  await tab(page, "Source Lens").click();
  const url = page.getByLabel("Public GitHub repository URL");
  const browse = page.getByRole("button", { name: "Browse source" });
  await url.fill("https://github.com@private.example/owner/repo");
  await browse.click();
  await expect(
    page.getByRole("status").filter({ hasText: "Paste a public GitHub" }),
  ).toBeVisible();
  expect(publicRequests).toEqual([]);
  await url.fill("https://github.com/owner/repo.git");
  await browse.click();
  await expect(page.getByText("Partial file list")).toBeVisible();
  await expect(page.getByRole("button", { name: "symlink" })).toHaveCount(0);
  await page.getByRole("button", { name: "src/index.html" }).click();
  await expect(page.getByLabel("Repository source text")).toContainText(
    source.toString().trim(),
  );
  expect(await page.evaluate(() => window.fixtureExecuted)).toBeUndefined();
  expect(publicRequests).toEqual([
    "/repos/owner/repo/commits/HEAD",
    `/repos/owner/repo/git/trees/${commit}`,
    `/repos/owner/repo/git/blobs/${blob}`,
  ]);

  await page.getByRole("button", { name: "Local binary", exact: true }).click();
  const frame = page.frameLocator('iframe[title="Local binary workbench"]');
  await expect(frame.locator("#rcScope")).toHaveText(SCOPE);
  const field = frame.getByRole("textbox", {
    name: "Artifact path in this workspace",
  });
  await expect(field).toHaveAttribute("placeholder", /build\/example\.dll/);
  await expect(frame.getByRole("button", { name: "Functions" })).toHaveCSS(
    "border-bottom-color",
    "rgb(74, 222, 128)",
  );
  expect(
    await frame.locator("#consolePage").evaluate((element) => {
      const colors = getComputedStyle(element);
      return (
        colors.getPropertyValue("--c-cyan").trim() ===
        colors.getPropertyValue("--accent").trim()
      );
    }),
  ).toBe(true);
  await expect(
    frame.getByRole("button", { name: "Cancel analysis" }),
  ).toBeEnabled();
  await expect(frame.getByRole("link", { name: "Source Map" })).toBeHidden();
  await frame.getByRole("list", { name: "Analysis log" }).press("Tab");
  await expect(
    page.getByRole("button", { name: "Close", exact: true }),
  ).toBeFocused();
  await frame.getByRole("button", { name: "Cancel analysis" }).press("Escape");
  await expect(page.locator(".sm-tool")).toHaveCount(0);
  await page
    .getByRole("button", { name: "Open standalone Source Map" })
    .click();
  await tab(page, "Source Lens").click();
  await page.getByRole("button", { name: "Local binary", exact: true }).click();
  await expect(
    frame.getByRole("button", { name: "Cancel analysis" }),
  ).toBeEnabled();
  expect(
    calls.filter((call) => call.path === "/api/source-lens-workbench").length,
  ).toBeGreaterThanOrEqual(4);
});

test("standalone diagram keeps source selection, multi-character search, draft exports and reopen", async ({
  page,
}) => {
  const calls = await install(page);
  await expect(page.locator(".gd-canvas svg")).toBeVisible();
  await expect(page.locator(".gd-canvas g.node[role=button]")).toHaveCount(2);
  await expect(page.locator(".sm-status")).toHaveText("SOURCE CHANGED");
  await page
    .getByRole("button", { name: "Inspect Frontend", exact: true })
    .click();
  await expect(page.locator(".sm-side")).toContainText("Frontend");
  await tab(page, "Source graph").click();
  const front = page.locator('.sm-node[aria-label="module: Frontend"]');
  await front.getByRole("button", { name: /Open/ }).click();
  const search = page.getByRole("searchbox", {
    name: "Filter source items at this level",
  });
  await search.pressSequentially("entry");
  await expect(search).toHaveValue("entry");
  await expect(search).toBeFocused();
  await expect(page.locator(".sm-node")).toHaveCount(1);
  await page.locator(".sm-node").click();
  await page
    .locator(".sm-side")
    .getByRole("button", { name: /source/i })
    .filter({ hasText: /source/i })
    .first()
    .click();
  await expect(page.getByLabel("Hash-verified source excerpt")).toContainText(
    "function run",
  );
  await tab(page, "Mermaid code").click();
  const editor = page.getByRole("textbox", {
    name: "Editable Mermaid diagram source",
  });
  await expect(editor).not.toHaveValue(/Source item/);
  await editor.fill("sequenceDiagram\n Alice->>Bob: local draft");
  await page.getByRole("button", { name: "Render draft", exact: true }).click();
  await expect(page.locator(".gd-canvas svg")).toContainText("Alice");
  await expect(page.locator(".gd-status-tag")).toContainText("NO SOURCE PROOF");
  await page.getByRole("button", { name: "Close", exact: true }).click();
  await expect(
    page.getByRole("button", { name: "Open standalone Source Map" }),
  ).toBeFocused();
  await page
    .getByRole("button", { name: "Open standalone Source Map" })
    .click();
  await tab(page, "Mermaid code").click();
  await expect(editor).toHaveValue(
    "sequenceDiagram\n Alice->>Bob: local draft",
  );
  await expect(page.locator(".sm-draft-note")).toContainText(
    "Edited Mermaid draft",
  );
  const download = page.waitForEvent("download");
  await page.getByRole("button", { name: "Export .mmd", exact: true }).click();
  expect((await download).suggestedFilename()).toBe("project.mmd");
  expect(calls.filter((c) => c.path.endsWith("/analyze"))).toEqual([]);
  await expect(page.locator("#old-project-map")).toHaveText("Preserved");
});

test("Mermaid authoring works without any analyzed source map", async ({
  page,
}) => {
  const calls = await install(page, {
    repo_scope: SCOPE,
    selection: ".",
    status: "not_analyzed",
  });
  await tab(page, "Mermaid code").click();
  const editor = page.getByRole("textbox", {
    name: "Editable Mermaid diagram source",
  });
  await editor.fill("flowchart LR\n Start-->Done");
  await page.getByRole("button", { name: "Render draft", exact: true }).click();
  await expect(page.locator(".gd-canvas svg")).toContainText("Done");
  await expect(page.locator(".gd-status-tag")).toContainText("NO SOURCE PROOF");
  expect(calls.filter((c) => c.path.endsWith("/analyze"))).toEqual([]);
  await tab(page, "Mermaid code").click();
  await editor.fill("not-a-diagram");
  await page.getByRole("button", { name: "Render draft", exact: true }).click();
  await expect(page.locator(".gd-message")).toContainText("could not render");
  await expect(page.locator(".sm-message")).toContainText(
    "could not be rendered",
  );
});

test("source lists scroll by wheel and keyboard with reachable controls at three sizes", async ({
  page,
}) => {
  await install(page);
  for (const size of [
    { width: 1180, height: 680 },
    { width: 1024, height: 500 },
    { width: 390, height: 720 },
  ]) {
    await page.setViewportSize(size);
    await tab(page, "Source graph").click();
    if (await page.locator('.sm-node[aria-label="module: Frontend"]').count())
      await page
        .locator('.sm-node[aria-label="module: Frontend"]')
        .getByRole("button", { name: /Open/ })
        .click();
    const main = page.locator(".sm-main");
    await main.hover();
    await page.mouse.wheel(0, 450);
    await expect
      .poll(() => main.evaluate((n) => n.scrollTop))
      .toBeGreaterThan(0);
    await main.locator(".sm-node").first().focus();
    await page.keyboard.press("End");
    await expect(
      page.getByRole("button", { name: "Close", exact: true }),
    ).toBeInViewport();
    expect(
      await page
        .locator(".sm-dialog")
        .evaluate((n) => n.scrollWidth <= n.clientWidth + 1),
    ).toBe(true);
    await page.keyboard.press("Escape");
    await expect(page.locator(".sm-tool")).toHaveCount(0);
    await page
      .getByRole("button", { name: "Open standalone Source Map" })
      .click();
  }
});

test("a late source excerpt cannot overwrite a different selection and mismatched hashes refuse", async ({
  page,
}) => {
  await install(page);
  await tab(page, "Source graph").click();
  await page
    .locator('.sm-node[aria-label="module: Frontend"]')
    .getByRole("button", { name: /Open/ })
    .click();
  await page.getByRole("searchbox").fill("entry");
  await page.locator('.sm-node[aria-label="file: entry.js"]').click();
  await page.evaluate(
    ({ scope, sha }) => {
      const original = window.fetch;
      window.fetch = async (input, init) => {
        const url = String(input);
        if (!url.startsWith("/api/project-flow/source?"))
          return original(input, init);
        return new Promise((resolve) => {
          window.__releaseExcerpt = (wrongHash) =>
            resolve(
              new window.Response(
                JSON.stringify({
                  repo_scope: scope,
                  selection: ".",
                  path: "ui/entry.js",
                  sha256: wrongHash ? "b".repeat(64) : sha,
                  text: "OLD SELECTION SOURCE",
                  start_line: 1,
                  end_line: 1,
                }),
                {
                  status: 200,
                  headers: { "Content-Type": "application/json" },
                },
              ),
            );
        });
      };
    },
    { scope: SCOPE, sha: SHA },
  );
  await page
    .getByRole("button", { name: "Read verified source", exact: true })
    .click();
  await expect(page.locator(".sm-side")).toContainText("Checking");
  await page
    .getByRole("button", { name: "Whole project", exact: true })
    .click();
  await page.locator('.sm-node[aria-label="module: Backend"]').click();
  await page.evaluate(() => window.__releaseExcerpt(false));
  await expect(page.locator(".sm-side")).toContainText("Backend");
  await expect(page.locator(".sm-side")).not.toContainText(
    "OLD SELECTION SOURCE",
  );
  await page
    .getByRole("button", { name: "Whole project", exact: true })
    .click();
  await page
    .locator('.sm-node[aria-label="module: Frontend"]')
    .getByRole("button", { name: /Open/ })
    .click();
  await page.getByRole("searchbox").fill("entry");
  await page.locator('.sm-node[aria-label="file: entry.js"]').click();
  await page
    .getByRole("button", { name: "Read verified source", exact: true })
    .click();
  await page.evaluate(() => window.__releaseExcerpt(true));
  await expect(page.locator(".sm-side")).toContainText("hash did not match");
  await expect(page.locator(".sm-side")).not.toContainText(
    "OLD SELECTION SOURCE",
  );
});

const richGraph = {
  repo_scope: SCOPE,
  selection: ".",
  status: "ready",
  freshness: "current",
  graph_id: "d".repeat(64),
  nodes: [
    { id: "mod_ui", kind: "module", label: "Frontend UI", path: "ui" },
    { id: "mod_api", kind: "module", label: "Backend Server", path: "server" },
    {
      id: "mod_mem",
      kind: "module",
      label: "Memory Store",
      path: "memory",
    },
    { id: "mod_test", kind: "module", label: "Test Suite", path: "tests" },
    {
      id: "file_ui",
      parent: "mod_ui",
      kind: "file",
      label: "app.js",
      path: "ui/app.js",
      language: "javascript",
      sha256: SHA,
    },
    {
      id: "file_api",
      parent: "mod_api",
      kind: "file",
      label: "server.py",
      path: "server.py",
      language: "python",
      sha256: SHA,
    },
    {
      id: "file_mem",
      parent: "mod_mem",
      kind: "file",
      label: "memory_store.py",
      path: "memory_store.py",
      language: "python",
      sha256: SHA,
    },
    {
      id: "file_test",
      parent: "mod_test",
      kind: "file",
      label: "test_app.py",
      path: "tests/test_app.py",
      language: "python",
      sha256: SHA,
    },
    {
      id: "sym_ui",
      parent: "file_ui",
      kind: "symbol",
      symbol_kind: "function",
      label: "renderApp",
      path: "ui/app.js",
      sha256: SHA,
      line: 12,
      end_line: 34,
    },
    {
      id: "sym_api",
      parent: "file_api",
      kind: "symbol",
      symbol_kind: "function",
      label: "handleApi",
      path: "server.py",
      sha256: SHA,
      line: 20,
      end_line: 48,
    },
  ],
  edges: [
    {
      source: "file_ui",
      target: "file_api",
      kind: "http",
      confidence: "static",
    },
    {
      source: "file_api",
      target: "file_mem",
      kind: "calls",
      confidence: "static",
    },
    {
      source: "file_test",
      target: "file_api",
      kind: "calls",
      confidence: "static",
    },
  ],
};

test("Linear Flow organizes Start -> Middle -> Finish, syncs Inspector & Diagram, collapses Stage 4, and shows floating explainers", async ({
  page,
}) => {
  await page.emulateMedia({ reducedMotion: "reduce" });
  await install(page, richGraph);
  await tab(page, "Linear Flow").click();

  const stage1 = page.locator('.sm-linear-stage[data-stage="1"]');
  const stage2 = page.locator('.sm-linear-stage[data-stage="2"]');
  const stage3 = page.locator('.sm-linear-stage[data-stage="3"]');
  const stage4 = page.locator('.sm-linear-stage[data-stage="4"]');

  await expect(stage1).toContainText("Stage 1 · Entrypoints & User Interface");
  await expect(stage1).toContainText("Frontend UI");
  await expect(stage2).toContainText(
    "Stage 2 · Core Orchestration & API Handlers",
  );
  await expect(stage2).toContainText("Backend Server");
  await expect(stage3).toContainText(
    "Stage 3 · Storage, Memory & Native Engine",
  );
  await expect(stage3).toContainText("Memory Store");
  await expect(stage4).toContainText("Stage 4 · Tests & Support Scripts");
  await expect(page.locator("#sm-linear-stage-4-body")).toBeHidden();

  await stage4.getByRole("button", { name: /Show 1 support items/i }).click();
  await expect(page.locator("#sm-linear-stage-4-body")).toBeVisible();
  await expect(stage4).toContainText("Test Suite");

  // Selecting a module highlights upstream callers and downstream callees & syncs Inspector
  await stage2
    .locator(".sm-linear-node", { hasText: "Backend Server" })
    .click();
  const spotlight = page.locator(".sm-linear-spotlight");
  await expect(spotlight).toContainText("What calls this (2)");
  await expect(spotlight).toContainText("Frontend UI");
  await expect(spotlight).toContainText("What this calls next (1)");
  await expect(spotlight).toContainText("Memory Store");
  await expect(
    stage1.locator(".sm-linear-node", { hasText: "Frontend UI" }),
  ).toContainText("What calls this");
  await expect(
    stage3.locator(".sm-linear-node", { hasText: "Memory Store" }),
  ).toContainText("What this calls next");
  await expect(page.locator(".sm-side")).toContainText("Backend Server");
  await expect(page.locator(".sm-side")).toContainText("HTTP Backend Server");
  await expect(page.locator(".sm-side")).toContainText("handleApi");

  // Hover/focus floating explainer card and Escape dismissal
  const uiCard = stage1.locator(".sm-linear-node", { hasText: "Frontend UI" });
  await uiCard.focus();
  const explainer = page.getByRole("tooltip");
  await expect(explainer).toBeVisible();
  await expect(explainer).toContainText("Console User Interface");
  await expect(explainer).toContainText("Sends work to 1");
  await expect(explainer).toContainText("renderApp");
  await page.keyboard.press("Escape");
  await expect(explainer).toBeHidden();
  await expect(page.locator(".sm-tool")).toBeVisible();

  // Selection syncs to Diagram
  await tab(page, "Diagram").click();
  await expect(
    page.getByRole("button", { name: "Inspect Backend Server", exact: true }),
  ).toHaveAttribute("aria-pressed", "true");

  // Mobile layout check with Linear Flow open
  await page.setViewportSize({ width: 390, height: 844 });
  await tab(page, "Linear Flow").click();
  expect(
    await page
      .locator(".sm-dialog")
      .evaluate((n) => n.scrollWidth <= n.clientWidth + 1),
  ).toBe(true);
});

test("Spatial Clusters (64-D) never shows a blank box, caches snapshot results, and renders floating explainers on 2D dots & buttons", async ({
  page,
}) => {
  // 1. Not-analyzed state shows plain-English guidance + 1-click Analyze & Linear Flow buttons
  await install(page, {
    repo_scope: SCOPE,
    selection: ".",
    status: "not_analyzed",
  });
  await tab(page, "Spatial Clusters (64-D)").click();
  const emptyBox = page.locator(".ag-source-spatial-empty");
  await expect(emptyBox).toBeVisible();
  await expect(emptyBox).toContainText("No current saved source map");
  await expect(
    emptyBox.getByRole("button", { name: "Analyze active project" }),
  ).toBeVisible();
  await expect(
    emptyBox.getByRole("button", { name: "Switch to Linear Flow" }),
  ).toBeVisible();

  // Switch to Linear Flow from Spatial guidance card
  await emptyBox.getByRole("button", { name: "Switch to Linear Flow" }).click();
  await expect(page.locator(".sm-empty-card")).toContainText(
    "Analyze the active project",
  );

  // 2. Network/backend failure on project-flow shows explicit retryable state (never blank)
  await page.route("**/api/project-flow*", (route) =>
    route.fulfill({
      status: 500,
      json: { error: "Backend offline for test" },
    }),
  );
  await page.getByRole("button", { name: "Close", exact: true }).click();
  await page
    .getByRole("button", { name: "Open standalone Source Map" })
    .click();
  await expect(page.locator(".sm-status")).toHaveText("SOURCE MAP UNAVAILABLE");
  await expect(page.locator(".sm-message")).toContainText(
    "Backend offline for test",
  );
  await tab(page, "Source graph").click();
  await expect(page.locator(".sm-empty-card")).toContainText(
    "Backend offline for test",
  );
  await expect(
    page.getByRole("button", { name: "Retry loading", exact: true }),
  ).toBeVisible();

  // 3. Ready snapshot with real Cytoscape 2D dot plot, floating explainers, and snapshot caching
  await page.unroute("**/api/project-flow*");
  let spatialCalls = 0;
  let failSpatial = false;
  await page.route("**/api/project-flow*", (route) =>
    route.fulfill({ json: richGraph }),
  );
  await page.route("**/api/project-flow/spatial", (route) => {
    spatialCalls += 1;
    if (failSpatial) {
      return route.fulfill({
        json: {
          schema_version: 1,
          repo_scope: SCOPE,
          selection: ".",
          graph_id: richGraph.graph_id,
          dimensions: 64,
          status: "unavailable",
          reason: "No 64-D vectors available in fixture.",
        },
      });
    }
    return route.fulfill({
      json: {
        schema_version: 1,
        repo_scope: SCOPE,
        selection: ".",
        graph_id: richGraph.graph_id,
        dimensions: 64,
        status: "available",
        grouped_nodes: 3,
        unplaced_nodes: 0,
        clusters: [
          {
            id: 1,
            label: "Interface & API Flow",
            members: [
              {
                node_id: "mod_ui",
                similarity: 0.92,
                sample_count: 2,
                x: 120,
                y: 120,
              },
              {
                node_id: "mod_api",
                similarity: 0.89,
                sample_count: 2,
                x: 240,
                y: 130,
              },
            ],
          },
          {
            id: 2,
            label: "Storage Layer",
            members: [
              {
                node_id: "mod_mem",
                similarity: 0.94,
                sample_count: 1,
                x: 420,
                y: 160,
              },
            ],
          },
        ],
        edges: [
          { source: "mod_ui", target: "mod_api", kind: "spatial_cosine" },
          { source: "mod_api", target: "mod_mem", kind: "topological" },
        ],
      },
    });
  });

  await page
    .getByRole("button", { name: "Retry loading", exact: true })
    .click();
  await expect(page.locator(".sm-status")).toHaveText("STATIC SOURCE MAP");

  await tab(page, "Spatial Clusters (64-D)").click();
  await expect(
    page.locator(".ag-source-spatial-plot canvas").first(),
  ).toBeVisible();
  await expect(page.locator(".ag-source-spatial-member")).toHaveCount(3);
  expect(spatialCalls).toBe(1);

  // Keyboard focus on 2D Spatial member button opens floating plain-English explainer card
  const uiMember = page
    .locator(".ag-source-spatial-member")
    .filter({ hasText: "Frontend UI" });
  await uiMember.focus();
  const explainer = page.getByRole("tooltip");
  await expect(explainer).toBeVisible();
  await expect(explainer).toContainText("Console User Interface");
  await expect(explainer).toContainText("64-D cluster: Interface & API Flow");
  await expect(explainer).toContainText("similarity 0.92");
  await page.keyboard.press("Escape");
  await expect(explainer).toBeHidden();

  // Direct mouse hover over the 2D dot on Cytoscape canvas also triggers floating explainer
  const dotCoords = await page
    .locator(".ag-source-spatial-plot")
    .evaluate((el) => {
      const rect = el.getBoundingClientRect();
      const pos = el._agCy.getElementById("mod_mem").renderedPosition();
      return { x: rect.left + pos.x, y: rect.top + pos.y };
    });
  await page.mouse.move(dotCoords.x, dotCoords.y);
  await expect(explainer).toBeVisible();
  await expect(explainer).toContainText("Storage & Memory Layer");
  await expect(explainer).toContainText("64-D cluster: Storage Layer");
  await page.keyboard.press("Escape");
  await expect(explainer).toBeHidden();

  // Switch away and back -> uses snapshot cache without re-running /api/project-flow/spatial
  await tab(page, "Linear Flow").click();
  await tab(page, "Spatial Clusters (64-D)").click();
  await expect(page.locator(".ag-source-spatial-status")).toContainText(
    "loaded from snapshot cache",
  );
  await expect(page.locator(".ag-source-spatial-member")).toHaveCount(3);
  expect(spatialCalls).toBe(1);

  // Explicit re-group when backend reports unavailable never leaves a blank panel
  failSpatial = true;
  await page.getByRole("button", { name: "Group visible items" }).click();
  await expect(page.locator(".ag-source-spatial-empty")).toContainText(
    "No 64-D vectors available in fixture.",
  );
  await expect(
    page
      .locator(".ag-source-spatial-empty")
      .getByRole("button", { name: "Switch to Linear Flow" }),
  ).toBeVisible();
});

test("visibleEdges prioritizes HTTP edges past MAX_EDGES and stale Spatial refresh auto-clusters", async ({
  page,
}) => {
  const nodes = [
    {
      id: "mod_ui",
      kind: "module",
      label: "Interface",
      path: "ui",
      parent: null,
    },
    {
      id: "mod_api",
      kind: "module",
      label: "HTTP / API",
      path: "server.py",
      parent: null,
    },
    ...Array.from({ length: 12 }, (_, idx) => ({
      id: `mod_extra_${idx}`,
      kind: "module",
      label: `Module ${idx}`,
      path: `mod_${idx}`,
      parent: null,
    })),
  ];
  const edges = [];
  for (let i = 0; i < 12; i += 1) {
    for (let j = 0; j < 12; j += 1) {
      if (i !== j && edges.length < 55) {
        edges.push({
          id: `e_imp_${i}_${j}`,
          source: `mod_extra_${i}`,
          target: `mod_extra_${j}`,
          kind: "imports",
          confidence: "static",
        });
      }
    }
  }
  edges.push({
    id: "e_http_ui_api",
    source: "mod_ui",
    target: "mod_api",
    kind: "http",
    confidence: "static",
    label: "GET /api/status",
  });
  const staleGraph = {
    schema_version: 1,
    repo_scope: SCOPE,
    selection: ".",
    graph_id: "b".repeat(64),
    status: "stale",
    freshness: "engine_changed",
    nodes,
    edges,
  };
  const freshGraph = {
    ...staleGraph,
    graph_id: "c".repeat(64),
    status: "ready",
    freshness: "current",
  };
  await install(page, staleGraph);
  await page.unroute("**/api/project-flow*");
  await page.route("**/api/project-flow/analyze", (route) =>
    route.fulfill({ json: freshGraph }),
  );
  await page.route("**/api/project-flow/spatial", (route) =>
    route.fulfill({
      json: {
        schema_version: 1,
        repo_scope: SCOPE,
        selection: ".",
        graph_id: freshGraph.graph_id,
        dimensions: 64,
        status: "available",
        grouped_nodes: 2,
        clusters: [
          {
            id: 0,
            label: "Interface & API",
            members: [
              {
                node_id: "mod_ui",
                similarity: 0.91,
                sample_count: 1,
                x: 120,
                y: 120,
              },
              {
                node_id: "mod_api",
                similarity: 0.91,
                sample_count: 1,
                x: 260,
                y: 120,
              },
            ],
          },
        ],
        edges: [
          { source: "mod_ui", target: "mod_api", kind: "spatial_cosine" },
        ],
      },
    }),
  );

  await tab(page, "Mermaid code").click();
  await expect(
    page.getByRole("textbox", { name: "Editable Mermaid diagram source" }),
  ).toHaveValue(/-->\|http\|/);

  await tab(page, "Spatial Clusters (64-D)").click();
  await page
    .getByRole("button", { name: "Refresh analysis & group (64-D)" })
    .click();
  await expect(
    page.locator(".ag-source-spatial-plot canvas").first(),
  ).toBeVisible();
  await expect(page.locator(".ag-source-spatial-member")).toHaveCount(2);
});

test("Public repository tab supports reviewed sandbox clone into Source Map", async ({
  page,
}) => {
  const sandboxDir = "/tmp/anisguard-sandboxes/octocat__Hello-World";
  await install(page, richGraph);
  await page.route("**/api/project-flow/analyze", async (route) => {
    const body = route.request().postDataJSON();
    if (body?.sandbox_action === "preview") {
      return route.fulfill({
        json: {
          success: true,
          action: "sandbox_preview",
          repo_slug: "octocat/Hello-World",
          https_url: "https://github.com/octocat/Hello-World.git",
          sandbox_dir: sandboxDir,
          exists: false,
          safeguards: [
            "Shallow read-only clone (--depth=1 --single-branch --no-tags)",
            "Git hooks disabled (core.hooksPath=/dev/null)",
          ],
        },
      });
    }
    if (body?.sandbox_action === "clone_analyze") {
      return route.fulfill({
        json: {
          ...richGraph,
          repo_scope: sandboxDir,
          sandbox_dir: sandboxDir,
          repo_slug: "octocat/Hello-World",
          status: "ready",
        },
      });
    }
    return route.fallback();
  });

  await tab(page, "Source Lens").click();
  await page
    .locator("#sm-remote-url")
    .fill("https://github.com/octocat/Hello-World");
  await page.locator("#sm-sandbox-preview-btn").click();
  await expect(page.locator("#sm-sandbox-review")).toBeVisible();
  await expect(page.locator("#sm-sandbox-review")).toContainText(
    "core.hooksPath=/dev/null",
  );
  await page.locator("#sm-sandbox-confirm-btn").click();
  await expect(page.locator(".sm-message")).toContainText(
    "Opened isolated GitHub sandbox (octocat/Hello-World)",
  );
  await expect(page.locator(".sm-status")).toHaveText("STATIC SOURCE MAP");
});

test("Spatial Clusters (64-D) supports wheel zoom, drag resizing, and expanding above controls", async ({
  page,
}) => {
  await install(page, richGraph);
  await page.route("**/api/project-flow/spatial", (route) =>
    route.fulfill({
      json: {
        schema_version: 1,
        repo_scope: SCOPE,
        selection: ".",
        graph_id: richGraph.graph_id,
        dimensions: 64,
        status: "available",
        grouped_nodes: 3,
        unplaced_nodes: 0,
        clusters: [
          {
            id: 1,
            label: "Interface & API Flow",
            members: [
              {
                node_id: "mod_ui",
                similarity: 0.92,
                sample_count: 2,
                x: 120,
                y: 120,
              },
              {
                node_id: "mod_api",
                similarity: 0.89,
                sample_count: 2,
                x: 240,
                y: 130,
              },
            ],
          },
          {
            id: 2,
            label: "Storage Layer",
            members: [
              {
                node_id: "mod_mem",
                similarity: 0.94,
                sample_count: 1,
                x: 420,
                y: 160,
              },
            ],
          },
        ],
        edges: [
          { source: "mod_ui", target: "mod_api", kind: "spatial_cosine" },
          { source: "mod_api", target: "mod_mem", kind: "topological" },
        ],
      },
    }),
  );

  await tab(page, "Spatial Clusters (64-D)").click();
  const plot = page.locator(".ag-source-spatial-plot");
  await expect(plot.locator("canvas").first()).toBeVisible();

  const zoom = () => plot.evaluate((el) => el._agCy.zoom());
  const box = async (loc) => {
    const rect = await loc.boundingBox();
    expect(rect).not.toBeNull();
    return rect;
  };

  // 1. Wheel zoom in & out without scrolling .sm-main
  const initialZoom = await zoom();
  const plotRect = await box(plot);
  const initialScrollTop = await page
    .locator(".sm-main")
    .evaluate((el) => el.scrollTop);
  await page.mouse.move(
    plotRect.x + plotRect.width / 2,
    plotRect.y + plotRect.height / 2,
  );
  await page.mouse.wheel(0, -120);
  await expect.poll(zoom).toBeGreaterThan(initialZoom);
  const zoomedIn = await zoom();
  expect(await page.locator(".sm-main").evaluate((el) => el.scrollTop)).toBe(
    initialScrollTop,
  );

  await page.mouse.wheel(0, 120);
  await expect.poll(zoom).toBeLessThan(zoomedIn);

  // Toolbar Zoom in / Fit buttons work too
  await page.getByRole("button", { name: "Zoom in spatial clusters" }).click();
  await expect.poll(zoom).toBeGreaterThan(initialZoom);
  await page
    .getByRole("button", { name: "Fit spatial clusters to view" })
    .click();

  // 2. Drag bottom resize bar to increase canvas height
  const resizer = page.locator(".ag-source-spatial-resizer");
  const beforeResize = await box(plot);
  const resizerRect = await box(resizer);
  await page.mouse.move(
    resizerRect.x + resizerRect.width / 2,
    resizerRect.y + resizerRect.height / 2,
  );
  await page.mouse.down();
  await page.mouse.move(
    resizerRect.x + resizerRect.width / 2,
    resizerRect.y + resizerRect.height / 2 + 120,
  );
  await page.mouse.up();
  const afterResize = await box(plot);
  expect(afterResize.height).toBeGreaterThan(beforeResize.height + 80);

  // 3. Expand canvas moves plot UP above Group visible items and hides clutter
  const groupBtnRect = await box(
    page.getByRole("button", { name: "Group visible items" }),
  );
  await page
    .getByRole("button", { name: "Expand spatial canvas over controls" })
    .click();
  await expect(page.locator(".ag-source-spatial-controls")).toBeHidden();
  await expect(page.locator(".ag-source-spatial-groups")).toBeHidden();
  const expandedRect = await box(plot);
  expect(expandedRect.y).toBeLessThanOrEqual(groupBtnRect.y);
  expect(expandedRect.height).toBeGreaterThan(beforeResize.height + 100);

  // Restore brings controls, status, and cards back cleanly
  await page
    .getByRole("button", { name: "Restore controls and cluster list" })
    .click();
  await expect(page.locator(".ag-source-spatial-controls")).toBeVisible();
  await expect(page.locator(".ag-source-spatial-groups")).toBeVisible();

  // Pressing Escape while expanded restores first without closing the Source Map dialog
  await page
    .getByRole("button", { name: "Expand spatial canvas over controls" })
    .click();
  await expect(page.locator(".ag-source-spatial-controls")).toBeHidden();
  await page.keyboard.press("Escape");
  await expect(page.locator(".sm-dialog")).toBeVisible();
  await expect(page.locator(".ag-source-spatial-controls")).toBeVisible();
});
