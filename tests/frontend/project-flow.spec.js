import { expect, test } from "@playwright/test";
import fs from "node:fs/promises";
import path from "node:path";

const ROOT = "/home/developer/workspace-shield";
const SHA = "a".repeat(64);
const malicious = '<img src=x onerror="window.flowInjected=true">';
const graph = {
  status: "ready",
  repo_scope: ROOT,
  selection: ".",
  graph_id: "snapshot-0123456789abcdef",
  generated_at: "2026-10-18T00:00:00Z",
  analysis: {
    engine: "Source Lens",
    runtime_verified: false,
    limits: { files: 100 },
    coverage: { files_analyzed: 2 },
    limitations: ["Dynamic dispatch is unresolved."],
  },
  nodes: [
    {
      id: "front",
      kind: "module",
      label: "Frontend",
      path: "ui",
      grouping: "directory",
    },
    { id: "back", kind: "module", label: "Backend", path: "." },
    {
      id: "file-ui",
      parent: "front",
      kind: "file",
      label: "app.js",
      path: "ui/app.js",
      sha256: SHA,
      line: 1,
    },
    {
      id: "file-api",
      parent: "back",
      kind: "file",
      label: "project_flow.py",
      path: "project_flow.py",
      sha256: SHA,
      line: 1,
    },
    {
      id: "load",
      parent: "file-ui",
      file_id: "file-ui",
      kind: "symbol",
      label: "loadGraph",
      path: "ui/app.js",
      sha256: SHA,
      line: 10,
      end_line: 22,
      symbol_kind: "function",
    },
    {
      id: "render",
      parent: "file-ui",
      file_id: "file-ui",
      kind: "symbol",
      label: "renderGraph",
      path: "ui/app.js",
      sha256: SHA,
      line: 25,
      end_line: 40,
      symbol_kind: "function",
    },
    {
      id: "class",
      parent: "file-api",
      file_id: "file-api",
      kind: "symbol",
      label: "FlowController",
      path: "project_flow.py",
      sha256: SHA,
      line: 5,
      end_line: 50,
      symbol_kind: "class",
    },
    {
      id: "handler",
      parent: "class",
      file_id: "file-api",
      kind: "symbol",
      label: "handle_request",
      path: "project_flow.py",
      sha256: SHA,
      line: 10,
      end_line: 30,
      symbol_kind: "method",
    },
    {
      id: "unsafe",
      parent: "class",
      file_id: "file-api",
      kind: "symbol",
      label: malicious,
      path: "project_flow.py",
      sha256: SHA,
      line: 31,
      end_line: 32,
    },
  ],
  edges: [
    {
      id: "import",
      source: "file-ui",
      target: "file-api",
      kind: "imports",
      confidence: "static",
      label: "static import",
      evidence: [{ path: "ui/app.js", sha256: SHA, line: 1 }],
    },
    {
      id: "call",
      source: "load",
      target: "render",
      kind: "calls",
      confidence: "static",
      label: "direct call",
      evidence: [{ path: "ui/app.js", sha256: SHA, line: 12 }],
    },
    {
      id: "http",
      source: "load",
      target: "handler",
      kind: "http",
      confidence: "candidate",
      label: "GET /api/flow",
      evidence: [{ path: "ui/app.js", sha256: SHA, line: 15 }],
    },
    {
      id: "ref",
      source: "render",
      target: "handler",
      kind: "http",
      confidence: "candidate",
      label: "GET /api/flow",
      evidence: [{ path: "ui/app.js", sha256: SHA, line: 29 }],
    },
  ],
  unresolved: [{ path: "ui/app.js", name: "dynamicTarget", line: 19 }],
};

async function install(page, options = {}) {
  const observations = {
    vendor: 0,
    viewerBundle: 0,
    viewerStyles: 0,
    analyzed: 0,
    source: [],
    selections: [],
  };
  await page.route("http://flow.test/**", async (route) => {
    const url = new globalThis.URL(route.request().url());
    if (url.pathname === "/") {
      return route.fulfill({
        contentType: "text/html",
        body: '<!doctype html><html><head><title>Flow Map test</title></head><body style="margin:0;background:#121e2f"><button id="open">Open Flow Map</button></body></html>',
      });
    }
    if (url.pathname === "/project-flow.css")
      return route.fulfill({
        contentType: "text/css",
        path: path.join(process.cwd(), "ui/project-flow.css"),
      });
    if (url.pathname === "/source-map-viewer.css") {
      observations.viewerStyles += 1;
      if (options.viewerUnavailable)
        return route.fulfill({
          status: 404,
          body: "viewer styles unavailable",
        });
      return route.fulfill({
        contentType: "text/css",
        path: path.join(process.cwd(), "ui/source-map-viewer.css"),
      });
    }
    if (url.pathname === "/vendor/gitdiagram/source-map-viewer.js") {
      observations.viewerBundle += 1;
      if (options.viewerUnavailable)
        return route.fulfill({
          status: 404,
          body: "viewer bundle unavailable",
        });
      return route.fulfill({
        contentType: "text/javascript",
        path: path.join(
          process.cwd(),
          "ui/vendor/gitdiagram/source-map-viewer.js",
        ),
      });
    }
    if (url.pathname.startsWith("/vendor/xyflow/")) {
      const asset = path.basename(url.pathname);
      return route.fulfill({
        contentType: asset.endsWith(".json") ? "application/json" : "text/css",
        path: path.join(process.cwd(), "ui/vendor/xyflow", asset),
      });
    }
    if (
      ["init.css", "style.css", "devtools.css"].some(
        (name) => url.pathname === `/vendor/xyflow/${name}`,
      )
    ) {
      return route.fulfill({
        contentType: "text/css",
        path: path.join(
          process.cwd(),
          "ui/vendor/xyflow",
          path.basename(url.pathname),
        ),
      });
    }
    if (url.pathname === "/vendor/cytoscape/cytoscape.min.js") {
      observations.vendor += 1;
      return route.fulfill({
        contentType: "text/javascript",
        path: path.join(process.cwd(), "ui/vendor/cytoscape/cytoscape.min.js"),
      });
    }
    if (url.pathname === "/api/project-flow/source") {
      observations.source.push(Object.fromEntries(url.searchParams));
      if (options.staleSource)
        return route.fulfill({
          status: 409,
          json: { error: "source_changed" },
        });
      return route.fulfill({
        json: {
          repo_scope: ROOT,
          selection: url.searchParams.get("selection") || ".",
          path: url.searchParams.get("path"),
          sha256: SHA,
          start_line: 10,
          end_line: 13,
          text: `function loadGraph() {\n  // ${malicious}\n  renderGraph();\n}`,
        },
      });
    }
    if (url.pathname === "/api/project-flow/analyze") {
      expect(route.request().headers()["x-anisguard-token"]).toBe(
        "flow-test-session-token",
      );
      observations.analyzed += 1;
      const selection = route.request().postDataJSON().selection;
      expect(route.request().postDataJSON()).toEqual({ dir: ROOT, selection });
      expect(typeof selection).toBe("string");
      observations.selections.push({ method: "POST", selection });
      return route.fulfill({
        json: {
          ...(options.scopes?.[selection] || options.graph || graph),
          selection,
        },
      });
    }
    if (url.pathname === "/api/project-flow") {
      if (options.reply) return options.reply(route, url);
      const selection = url.searchParams.get("selection") || ".";
      observations.selections.push({ method: "GET", selection });
      return route.fulfill({
        json: options.notAnalyzed
          ? { status: "not_analyzed", repo_scope: ROOT, selection }
          : {
              ...(options.scopes?.[selection] || options.graph || graph),
              selection,
            },
      });
    }
    return route.abort();
  });
  await page.addInitScript(() => {
    window.__ANISGUARD_TOKEN__ = "flow-test-session-token";
  });
  await page.goto("http://flow.test/");
  await page.addScriptTag({
    path: path.join(process.cwd(), "ui/project-flow.js"),
  });
  await page.evaluate(
    (repo) =>
      document
        .querySelector("#open")
        .addEventListener("click", () => window.AnisGuardFlowMap.open(repo)),
    ROOT,
  );
  return observations;
}

async function open(page) {
  await page
    .getByRole("button", { name: "Open Flow Map", exact: true })
    .click();
  await expect(page.getByRole("dialog")).toBeVisible();
}

test("module → file → function, exact source proof, filters, exports and keyboard return", async ({
  page,
}) => {
  await page.setViewportSize({ width: 1440, height: 920 });
  const errors = [];
  const consoleErrors = [];
  page.on("pageerror", (error) => errors.push(error.message));
  page.on("console", (event) => {
    if (event.type() === "error") consoleErrors.push(event.text());
  });
  const observed = await install(page);
  expect(observed.vendor).toBe(0);
  await open(page);
  await expect(page.locator(".pf-canvas canvas").first()).toBeVisible();
  expect(observed.vendor).toBe(1);
  await expect(page.locator(".pf-scope")).toHaveText(ROOT);
  await expect(page.locator(".pf-summary")).toContainText("2 visible links");
  await expect(
    page.getByText("Runtime behaviour has not been verified"),
  ).toBeVisible();
  await page
    .getByRole("button", { name: "Select Frontend", exact: true })
    .click();
  await page
    .getByRole("button", {
      name: "→ Backend · http ×2 · candidate",
      exact: true,
    })
    .click();
  await expect(page.locator(".pf-inspector")).toContainText(
    "2 backing source relations",
  );
  await expect(page.locator(".pf-inspector")).toContainText(
    "Candidate — review required",
  );
  await page.screenshot({ path: "/tmp/anisguard-flow-map-overview.png" });
  await page.getByLabel("Candidates", { exact: true }).uncheck();
  await expect(page.locator(".pf-summary")).toContainText("1 visible links");
  await page.getByLabel("Imports", { exact: true }).uncheck();
  await expect(page.locator(".pf-summary")).toContainText("0 visible links");
  await page.getByLabel("Imports", { exact: true }).check();
  await page.getByLabel("Candidates", { exact: true }).check();
  await page
    .getByRole("button", { name: "Open Frontend", exact: true })
    .click();
  await expect(
    page.getByRole("button", { name: "Select app.js", exact: true }),
  ).toBeVisible();
  await page.getByRole("button", { name: "Open app.js", exact: true }).click();
  await expect(
    page.getByRole("button", { name: "Select loadGraph", exact: true }),
  ).toBeVisible();
  await page
    .getByRole("button", { name: "Select loadGraph", exact: true })
    .click();
  await page.getByRole("button", { name: "Read source", exact: true }).click();
  await expect(page.getByLabel("Source excerpt")).toContainText(
    "renderGraph();",
  );
  expect(observed.source[0]).toEqual({
    dir: ROOT,
    selection: ".",
    path: "ui/app.js",
    sha256: SHA,
    line: "10",
  });
  expect(await page.evaluate(() => window.flowInjected)).toBeUndefined();
  await page
    .getByRole("button", { name: "→ renderGraph · calls", exact: true })
    .click();
  await expect(page.locator(".pf-inspector")).toContainText(
    "1 backing source relation",
  );
  await page.getByRole("button", { name: "ui/app.js:12", exact: true }).click();
  await expect(page.locator(".pf-code-focus")).toContainText("renderGraph();");
  await page
    .getByRole("button", { name: "Trace neighbours", exact: true })
    .click();
  await expect(
    page.getByRole("button", { name: "Trace neighbours", exact: true }),
  ).toHaveAttribute("aria-pressed", "true");
  await page.getByLabel("Trace direction").selectOption("outgoing");
  await page.getByRole("button", { name: "Fit", exact: true }).click();
  await page.getByRole("button", { name: "Zoom in", exact: true }).click();
  await page.screenshot({ path: "/tmp/anisguard-flow-map-desktop.png" });

  const jsonDownload = page.waitForEvent("download");
  await page.getByRole("button", { name: "Export JSON", exact: true }).click();
  const json = await jsonDownload;
  expect(json.suggestedFilename()).toBe("workspace-shield-flow.json");
  expect(
    JSON.parse(await fs.readFile(await json.path(), "utf8")).graph_id,
  ).toBe(graph.graph_id);
  const pngDownload = page.waitForEvent("download");
  await page.getByRole("button", { name: "Export PNG", exact: true }).click();
  const png = await pngDownload;
  expect(
    (await fs.readFile(await png.path())).subarray(0, 8).toString("hex"),
  ).toBe("89504e470d0a1a0a");

  await page
    .getByRole("button", { name: "Close Flow Map", exact: true })
    .focus();
  await page.keyboard.press("Tab");
  await expect(page.locator(".pf-dialog :focus")).toHaveCount(1);
  await page.keyboard.press("Escape");
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await expect(
    page.getByRole("button", { name: "Open Flow Map", exact: true }),
  ).toBeFocused();
  await open(page);
  await expect(
    page.getByRole("button", { name: "Select Frontend", exact: true }),
  ).toBeVisible();
  expect(observed.vendor).toBe(1);
  expect(errors).toEqual([]);
  expect(consoleErrors).toEqual([]);
});

test("search exposes lexical context safely and source changes require explicit refresh", async ({
  page,
}) => {
  await install(page, { staleSource: true });
  await open(page);
  await page.getByRole("searchbox").fill("handle_request");
  await expect(
    page.getByRole("button", { name: "Select handle_request", exact: true }),
  ).toBeVisible();
  await page
    .getByRole("button", { name: "Select handle_request", exact: true })
    .click();
  await expect(page.locator(".pf-inspector")).toContainText("project_flow.py");
  await expect(page.locator(".pf-inspector")).toContainText(
    "Within Backend / project_flow.py / FlowController",
  );
  await page.getByRole("button", { name: "Read source", exact: true }).click();
  await expect(page.getByLabel("Source excerpt")).toContainText(
    "Source changed since this map was built",
  );
  await expect(page.locator(".pf-build")).toContainText("SOURCE CHANGED");
  await page.getByRole("searchbox").fill("<img");
  await page
    .getByRole("button", { name: `Select ${malicious}`, exact: true })
    .click();
  await expect(page.locator(".pf-inspector h3")).toHaveText(malicious);
  await expect(page.locator(".pf-dialog img")).toHaveCount(0);
  expect(await page.evaluate(() => window.flowInjected)).toBeUndefined();
  await page
    .getByRole("button", { name: "Project overview", exact: true })
    .click();
  await page.getByRole("button", { name: "Open Backend", exact: true }).click();
  await page
    .getByRole("button", { name: "Open project_flow.py", exact: true })
    .click();
  await page
    .getByRole("button", { name: "Open FlowController", exact: true })
    .click();
  await expect(page.locator(".pf-breadcrumb")).toContainText(
    "Backend/project_flow.py/FlowController",
  );
  await expect(
    page.getByRole("button", { name: "Select handle_request", exact: true }),
  ).toBeVisible();
});

test("a stale saved map is marked and rebuilding is explicit; empty search stays usable", async ({
  page,
}) => {
  const observed = await install(page, {
    graph: { ...graph, status: "stale", freshness: "source_changed" },
  });
  await open(page);
  await expect(page.getByRole("status")).toContainText(
    "The old snapshot is shown below",
  );
  await expect(page.locator(".pf-build")).toContainText("SOURCE CHANGED");
  await expect(
    page.getByRole("button", { name: "Select Frontend", exact: true }),
  ).toBeVisible();
  expect(observed.analyzed).toBe(0);
  await page.getByRole("searchbox").fill("not-a-source-name");
  await expect(page.locator(".pf-node-row")).toHaveCount(0);
  await expect(page.locator(".pf-node-list")).toContainText(
    "No source names match",
  );
  await page.getByRole("searchbox").fill("loadGraph");
  const select = page.getByRole("button", {
    name: "Select loadGraph",
    exact: true,
  });
  await select.focus();
  await page.keyboard.press("Enter");
  await expect(page.locator(".pf-inspector h3")).toHaveText("loadGraph");
});

test("partial graphs keep coverage visible and a missing renderer preserves the keyboard list", async ({
  page,
}) => {
  await install(page, { graph: { ...graph, status: "partial" } });
  await page.route(
    "http://flow.test/vendor/cytoscape/cytoscape.min.js",
    (route) => route.fulfill({ status: 404, body: "unavailable" }),
  );
  await open(page);
  await expect(page.locator(".pf-build")).toContainText("PARTIAL MAP");
  await expect(page.getByRole("status")).toContainText(
    "Review Coverage and limits",
  );
  await expect(page.locator(".pf-canvas-notice")).toContainText(
    "The source list still works",
  );
  await page.getByText("Coverage and limits", { exact: true }).click();
  await expect(page.locator(".pf-inspector")).toContainText(
    "Dynamic dispatch is unresolved",
  );
  await page
    .getByRole("button", { name: "Open Frontend", exact: true })
    .focus();
  await page.keyboard.press("Enter");
  await expect(
    page.getByRole("button", { name: "Select app.js", exact: true }),
  ).toBeVisible();
  await expect(
    page.getByRole("button", { name: "Export PNG", exact: true }),
  ).toBeDisabled();
});

test("does not analyse until requested, rejects wrong-scope packets, ignores late previous-repository replies", async ({
  page,
}) => {
  const observed = await install(page, { notAnalyzed: true });
  await open(page);
  await expect(page.getByRole("status")).toContainText("No source map yet");
  expect(observed.analyzed).toBe(0);
  await page
    .getByRole("button", { name: "Analyse source", exact: true })
    .click();
  await expect(
    page.getByRole("button", { name: "Select Frontend", exact: true }),
  ).toBeVisible();
  expect(observed.analyzed).toBe(1);
  await page.evaluate(() => window.AnisGuardFlowMap.close());
  await page.unroute("http://flow.test/api/project-flow?*");
  await page.route("http://flow.test/api/project-flow?*", (route) =>
    route.fulfill({ json: { ...graph, repo_scope: "/different" } }),
  );
  await open(page);
  await expect(page.getByRole("status")).toContainText("Repository mismatch");
  await expect(page.locator(".pf-node-row")).toHaveCount(0);

  await page.unroute("http://flow.test/api/project-flow?*");
  let release;
  const gate = new Promise((resolve) => {
    release = resolve;
  });
  await page.route("http://flow.test/api/project-flow?*", async (route) => {
    const repo = new globalThis.URL(route.request().url()).searchParams.get(
      "dir",
    );
    if (repo === ROOT) await gate;
    await route
      .fulfill({
        json: {
          ...graph,
          repo_scope: repo,
          nodes:
            repo === ROOT
              ? graph.nodes
              : [{ id: "B", kind: "module", label: "Repository B only" }],
          edges: [],
        },
      })
      .catch(() => {});
  });
  await page.evaluate((repo) => {
    window.AnisGuardFlowMap.open(repo);
  }, ROOT);
  await page.evaluate(() => {
    window.AnisGuardFlowMap.open("/repository-B");
  });
  await expect(
    page.getByRole("button", { name: "Select Repository B only", exact: true }),
  ).toBeVisible();
  release();
  await expect(page.locator(".pf-scope")).toHaveText("/repository-B");
  await expect(
    page.getByRole("button", { name: "Select Frontend", exact: true }),
  ).toHaveCount(0);
});

test("large search is bounded, responsive list remains usable on a narrow screen", async ({
  page,
}) => {
  const large = {
    ...graph,
    nodes: [
      ...graph.nodes,
      ...Array.from({ length: 800 }, (_, i) => ({
        id: `many-${i}`,
        parent: "file-ui",
        kind: "symbol",
        label: `helper_${String(i).padStart(3, "0")}`,
        path: "ui/app.js",
        sha256: SHA,
        line: i + 50,
      })),
    ],
  };
  await page.setViewportSize({ width: 390, height: 844 });
  await install(page, { graph: large });
  await open(page);
  await page.getByRole("searchbox").fill("helper_");
  await expect(page.locator(".pf-node-row")).toHaveCount(180);
  await expect(page.locator(".pf-summary")).toContainText(
    "620 nodes / 0 links omitted",
  );
  await page.getByRole("searchbox").fill("helper_799");
  await expect(page.locator(".pf-node-row")).toHaveCount(1);
  await page
    .getByRole("button", { name: "Select helper_799", exact: true })
    .click();
  await expect(page.locator(".pf-inspector h3")).toHaveText("helper_799");
  const overflow = await page.evaluate(
    () =>
      document.querySelector(".pf-dialog").scrollWidth >
      document.querySelector(".pf-dialog").clientWidth + 1,
  );
  expect(overflow).toBe(false);
  await page.screenshot({ path: "/tmp/anisguard-flow-map-mobile.png" });
});

test("analysing a file from Spatial Clusters groups the new source scope", async ({
  page,
}) => {
  const initial = { ...graph, graph_id: "b".repeat(64) };
  const focused = {
    ...initial,
    graph_id: "c".repeat(64),
    nodes: initial.nodes.filter((node) =>
      ["front", "file-ui", "load", "render"].includes(node.id),
    ),
    edges: initial.edges.filter((edge) => edge.id === "call"),
  };
  await install(page, { graph: initial, scopes: { "ui/app.js": focused } });
  const groupedScopes = [];
  await page.route("http://flow.test/api/project-flow/spatial", (route) => {
    const { dir, selection, graph_id, node_ids } = route
      .request()
      .postDataJSON();
    groupedScopes.push({ selection, graph_id, node_ids });
    return route.fulfill({
      json: {
        repo_scope: dir,
        selection,
        graph_id,
        dimensions: 64,
        status: "available",
        grouped_nodes: 1,
        clusters: [
          {
            id: 1,
            label: "UI source",
            members: [
              {
                node_id: node_ids[0],
                similarity: 1,
                sample_count: 1,
                x: 0,
                y: 0,
              },
            ],
          },
        ],
        edges: [],
      },
    });
  });
  await open(page);
  await page
    .getByRole("button", { name: "Open Frontend", exact: true })
    .click();
  await page.getByRole("button", { name: "Spatial Clusters (64-D)" }).click();
  await page
    .locator(".ag-source-spatial-member")
    .filter({ hasText: "app.js" })
    .click();
  await page
    .getByRole("button", { name: "Analyse this file", exact: true })
    .click();

  await expect(page.locator(".pf-build")).toContainText(
    "Source: ui/app.js · Built",
  );
  await expect(page.locator(".ag-source-spatial-member")).toContainText(
    "Frontend",
  );
  expect(groupedScopes).toEqual([
    { selection: ".", graph_id: initial.graph_id, node_ids: ["file-ui"] },
    { selection: "ui/app.js", graph_id: focused.graph_id, node_ids: ["front"] },
  ]);
});

test("focused file analysis carries exact selection through graph and source reads, then returns to all source", async ({
  page,
}) => {
  const focused = {
    ...graph,
    nodes: graph.nodes.filter((node) =>
      ["front", "file-ui", "load", "render"].includes(node.id),
    ),
    edges: graph.edges.filter((edge) => edge.id === "call"),
  };
  const observed = await install(page, { scopes: { "ui/app.js": focused } });
  await open(page);
  await page
    .getByRole("button", { name: "Open Frontend", exact: true })
    .click();
  await page
    .getByRole("button", { name: "Select app.js", exact: true })
    .click();
  await page
    .getByRole("button", { name: "Analyse this file", exact: true })
    .click();
  await expect(page.getByLabel("Source scope", { exact: true })).toHaveValue(
    "ui/app.js",
  );
  await expect(page.locator(".pf-build")).toContainText(
    "Source: ui/app.js · Built",
  );
  expect(observed.selections.at(-1)).toEqual({
    method: "POST",
    selection: "ui/app.js",
  });
  await page.getByRole("searchbox").fill("loadGraph");
  await page
    .getByRole("button", { name: "Select loadGraph", exact: true })
    .click();
  await page.getByRole("button", { name: "Read source", exact: true }).click();
  await expect(page.getByLabel("Source excerpt")).toContainText(
    "renderGraph();",
  );
  expect(observed.source.at(-1).selection).toBe("ui/app.js");
  await page.getByRole("button", { name: "All source", exact: true }).click();
  await expect(page.getByLabel("Source scope", { exact: true })).toHaveValue(
    ".",
  );
  await expect(
    page.getByRole("button", { name: "Select Backend", exact: true }),
  ).toBeVisible();
  expect(observed.selections.at(-1)).toEqual({ method: "GET", selection: "." });
  await page.getByLabel("Source scope", { exact: true }).fill("./ui/app.js/");
  await page.getByRole("button", { name: "Load scope", exact: true }).click();
  await expect(page.locator(".pf-build")).toContainText("Source: ui/app.js");
  expect(observed.selections.at(-1)).toEqual({
    method: "GET",
    selection: "ui/app.js",
  });
  await page.getByRole("button", { name: "All source", exact: true }).click();
  await page
    .getByRole("button", { name: "Select Frontend", exact: true })
    .click();
  await page
    .getByRole("button", { name: "Analyse this folder", exact: true })
    .click();
  await expect(page.locator(".pf-build")).toContainText("Source: ui");
  expect(observed.selections.at(-1)).toEqual({
    method: "POST",
    selection: "ui",
  });
  await page.route("http://flow.test/api/project-flow?*", (route) =>
    route.fulfill({ json: graph }),
  );
  await page.getByLabel("Source scope", { exact: true }).fill("other-folder");
  await page.getByRole("button", { name: "Load scope", exact: true }).click();
  await expect(page.getByRole("status")).toContainText("Source scope mismatch");
  await expect(page.locator(".pf-node-row")).toHaveCount(0);
});

test("relation target navigation locates the target in its lexical parent", async ({
  page,
}) => {
  await install(page);
  await open(page);
  await page.getByRole("searchbox").fill("loadGraph");
  await page
    .getByRole("button", { name: "Select loadGraph", exact: true })
    .click();
  await page
    .getByRole("button", {
      name: "→ handle_request · http · candidate",
      exact: true,
    })
    .click();
  await page
    .getByRole("button", { name: "Locate handle_request", exact: true })
    .click();
  await expect(page.locator(".pf-breadcrumb")).toContainText(
    "Backend/project_flow.py/FlowController",
  );
  await expect(page.locator(".pf-inspector h3")).toHaveText("handle_request");
  await expect(page.locator(".pf-node-row.pf-is-selected")).toContainText(
    "handle_request",
  );
});

test("unparsed inventory is visible, cannot claim source proof and offers focused analysis", async ({
  page,
}) => {
  const inventory = {
    ...graph,
    status: "partial",
    nodes: [
      ...graph.nodes,
      {
        id: "unparsed",
        kind: "file",
        parent: "back",
        label: "unparsed.py",
        path: "later/unparsed.py",
        sha256: "",
        parsed: false,
        analysis_status: "file-limit",
      },
    ],
  };
  const observed = await install(page, { graph: inventory });
  await open(page);
  await page.getByRole("searchbox").fill("unparsed.py");
  await expect(page.locator(".pf-node-row")).toContainText(
    "Unparsed inventory",
  );
  await page
    .getByRole("button", { name: "Select unparsed.py", exact: true })
    .click();
  await expect(page.locator(".pf-inspector")).toContainText(
    "source was not parsed (file-limit)",
  );
  await expect(
    page.getByRole("button", { name: "Read source", exact: true }),
  ).toHaveCount(0);
  await page
    .getByRole("button", { name: "Analyse this file", exact: true })
    .click();
  await expect(page.locator(".pf-build")).toContainText(
    "Source: later/unparsed.py",
  );
  expect(observed.selections.at(-1)).toEqual({
    method: "POST",
    selection: "later/unparsed.py",
  });
  expect(observed.source).toHaveLength(0);
});

test("overview labels stay readable without module overlap at desktop, short-window and mobile sizes", async ({
  page,
}) => {
  const labels = [
    "Agent workflow / liaison",
    "HTTP / API",
    "Installation / recovery",
    "Interface",
    "Memory / continuity",
    "Remaining code",
    "Retrieval / MCP",
  ];
  const nodes = labels.map((label, i) => ({
    id: `overview-${i}`,
    kind: "module",
    label,
    path: `module-${i}`,
  }));
  const edges = nodes
    .flatMap((source) =>
      nodes
        .filter((target) => target !== source)
        .map((target) => ({
          id: `${source.id}-${target.id}`,
          source: source.id,
          target: target.id,
          kind: "imports",
          confidence: "static",
          evidence: [],
        })),
    )
    .slice(0, 32);
  await install(page, { graph: { ...graph, nodes, edges } });
  for (const viewport of [
    { width: 1366, height: 768 },
    { width: 1024, height: 600 },
    { width: 390, height: 844 },
  ]) {
    await page.setViewportSize(viewport);
    await open(page);
    await expect(page.locator(".pf-canvas canvas").first()).toBeVisible();
    const geometry = await page.locator(".pf-canvas").evaluate((el) => {
      const cy = el._cyreg.cy;
      const nodes = cy.nodes().map((node) => ({
        font: parseFloat(node.style("font-size")) * cy.zoom(),
        box: node.renderedBoundingBox({ includeLabels: true }),
      }));
      let overlaps = 0;
      for (let i = 0; i < nodes.length; i += 1)
        for (let j = i + 1; j < nodes.length; j += 1) {
          const a = nodes[i].box,
            b = nodes[j].box;
          if (a.x1 < b.x2 && a.x2 > b.x1 && a.y1 < b.y2 && a.y2 > b.y1)
            overlaps += 1;
        }
      return {
        count: nodes.length,
        minFont: Math.min(...nodes.map((node) => node.font)),
        overlaps,
      };
    });
    expect(geometry.count).toBe(7);
    expect(geometry.minFont).toBeGreaterThanOrEqual(12);
    expect(geometry.overlaps).toBe(0);
    await page
      .getByRole("button", { name: "Close Flow Map", exact: true })
      .click();
  }
});

test("outer dialog, source list, and long inspector scroll to both ends by wheel and keyboard across 1366x768, 1024x600, and 390x844 while keeping header/back reachable", async ({
  page,
}) => {
  test.setTimeout(90_000);
  const richGraph = {
    ...graph,
    nodes: [
      ...graph.nodes,
      ...Array.from({ length: 28 }, (_, i) => ({
        id: `mod-${i}`,
        kind: "module",
        label: `module_${String(i).padStart(2, "0")}`,
        path: `modules/mod_${i}`,
        grouping: "directory",
      })),
    ],
    edges: [
      ...graph.edges,
      ...Array.from({ length: 24 }, (_, i) => ({
        id: `edge-mod-${i}`,
        source: "front",
        target: `mod-${i}`,
        kind: i % 2 === 0 ? "imports" : "calls",
        confidence: i % 3 === 0 ? "candidate" : "static",
        label: `link ${i}`,
        evidence: [{ path: "ui/app.js", sha256: SHA, line: 10 + i }],
      })),
    ],
  };

  await install(page, { graph: richGraph });
  await page.evaluate(() => {
    const openBtn = document.querySelector("#open");
    openBtn.style.position = "sticky";
    openBtn.style.top = "8px";
    const filler = document.createElement("div");
    filler.style.height = "2600px";
    filler.textContent = "Underlying AnisGuard console scroll surface";
    document.body.appendChild(filler);
  });

  for (const viewport of [
    { width: 1366, height: 768 },
    { width: 1024, height: 600 },
    { width: 390, height: 844 },
  ]) {
    await page.setViewportSize(viewport);
    await page.evaluate(() => window.scrollTo(0, 420));
    expect(await page.evaluate(() => Math.round(window.scrollY))).toBe(420);

    await open(page);
    await expect(page.locator(".pf-canvas canvas").first()).toBeVisible();
    await page.evaluate(() => window.AnisGuardFlowMap.close());
    expect(await page.evaluate(() => Math.round(window.scrollY))).toBe(420);

    await open(page);
    await expect(page.locator(".pf-canvas canvas").first()).toBeVisible();
    await page
      .getByRole("button", { name: "Select Frontend", exact: true })
      .click();

    for (const selector of [".pf-dialog", ".pf-node-list", ".pf-inspector"]) {
      const loc = page.locator(selector);
      await loc.evaluate((el) => {
        el.scrollTop = 0;
      });
      const metrics0 = await loc.evaluate((el) => ({
        scrollTop: Math.round(el.scrollTop),
        maxScroll: Math.max(0, el.scrollHeight - el.clientHeight),
      }));
      expect(metrics0.scrollTop).toBe(0);
      expect(metrics0.maxScroll).toBeGreaterThan(20);

      // Wheel scroll to bottom and back to top
      if (selector !== ".pf-dialog") {
        await loc.scrollIntoViewIfNeeded();
      }
      const box = await loc.boundingBox();
      await page.mouse.move(
        box.x + box.width / 2,
        Math.max(
          10,
          Math.min(viewport.height - 10, box.y + Math.min(80, box.height / 2)),
        ),
      );
      for (let step = 0; step < 8; step += 1) {
        await page.mouse.wheel(0, 600);
      }
      const wheelBottom = await loc.evaluate((el) => ({
        scrollTop: Math.round(el.scrollTop),
        maxScroll: Math.round(el.scrollHeight - el.clientHeight),
      }));
      expect(wheelBottom.scrollTop).toBeGreaterThanOrEqual(
        Math.max(1, wheelBottom.maxScroll - 2),
      );

      if (selector === ".pf-dialog") {
        // Header, Close, and Back must remain reachable in viewport while dialog is scrolled to max
        const reach = await page.evaluate(() => {
          const closeRect = document
            .querySelector(".pf-close")
            .getBoundingClientRect();
          const backRect = document
            .querySelector(".pf-navigation .pf-button")
            .getBoundingClientRect();
          return {
            closeVisible:
              closeRect.top >= 0 && closeRect.bottom <= window.innerHeight,
            backVisible:
              backRect.top >= 0 && backRect.bottom <= window.innerHeight,
          };
        });
        expect(reach).toEqual({ closeVisible: true, backVisible: true });
      }

      for (let step = 0; step < 8; step += 1) {
        await page.mouse.wheel(0, -600);
      }
      expect(await loc.evaluate((el) => Math.round(el.scrollTop))).toBe(0);

      // Keyboard scroll: ArrowDown, PageDown, End -> maxScroll; ArrowUp, PageUp, Home -> 0
      await loc.focus();
      await page.keyboard.press("ArrowDown");
      expect(
        await loc.evaluate((el) => Math.round(el.scrollTop)),
      ).toBeGreaterThan(0);
      await page.keyboard.press("PageDown");
      await page.keyboard.press("End");
      const keyBottom = await loc.evaluate((el) => ({
        scrollTop: Math.round(el.scrollTop),
        maxScroll: Math.round(el.scrollHeight - el.clientHeight),
      }));
      expect(keyBottom.scrollTop).toBeGreaterThanOrEqual(
        Math.max(1, keyBottom.maxScroll - 2),
      );
      await page.keyboard.press("ArrowUp");
      expect(await loc.evaluate((el) => Math.round(el.scrollTop))).toBeLessThan(
        keyBottom.maxScroll,
      );
      await page.keyboard.press("PageUp");
      await page.keyboard.press("Home");
      expect(await loc.evaluate((el) => Math.round(el.scrollTop))).toBe(0);
    }

    // Verify wheel over canvas scrolls .pf-dialog instead of trapping when wheel zoom is locked
    await page.locator(".pf-dialog").evaluate((el) => {
      el.scrollTop = 0;
    });
    await page.locator(".pf-canvas").scrollIntoViewIfNeeded();
    const beforeCanvasWheel = await page
      .locator(".pf-dialog")
      .evaluate((el) => Math.round(el.scrollTop));
    const canvasBox = await page.locator(".pf-canvas").boundingBox();
    await page.mouse.move(
      canvasBox.x + canvasBox.width / 2,
      Math.max(
        20,
        Math.min(viewport.height - 20, canvasBox.y + canvasBox.height / 2),
      ),
    );
    await page.mouse.wheel(0, 120);
    const afterCanvasWheelDown = await page
      .locator(".pf-dialog")
      .evaluate((el) => Math.round(el.scrollTop));
    expect(afterCanvasWheelDown).toBeGreaterThan(beforeCanvasWheel);
    const canvasBoxAfter = await page.locator(".pf-canvas").boundingBox();
    await page.mouse.move(
      canvasBoxAfter.x + canvasBoxAfter.width / 2,
      Math.max(
        20,
        Math.min(
          viewport.height - 20,
          canvasBoxAfter.y + canvasBoxAfter.height / 2,
        ),
      ),
    );
    await page.mouse.wheel(0, -120);
    expect(
      await page
        .locator(".pf-dialog")
        .evaluate((el) => Math.round(el.scrollTop)),
    ).toBeLessThanOrEqual(beforeCanvasWheel);

    // Toggle wheel zoom button unlocks and relocks interactive zoom
    const toggle = page.getByRole("button", {
      name: "Toggle wheel zoom",
      exact: true,
    });
    await expect(toggle).toHaveAttribute("aria-pressed", "false");
    const canvas = page.locator(".pf-canvas");
    // Read the pinned renderer's zoom level after wheel input.
    const zoomLevel = () =>
      canvas.evaluate((element) => element._cyreg.cy.zoom());
    await canvas.hover();
    const beforeModifierZoom = await zoomLevel();
    await page.keyboard.down("Control");
    await page.mouse.wheel(0, -120);
    await page.keyboard.up("Control");
    await expect.poll(zoomLevel).toBeGreaterThan(beforeModifierZoom);
    await toggle.click();
    await expect(toggle).toHaveAttribute("aria-pressed", "true");
    await canvas.hover();
    const beforeUnlockedZoom = await zoomLevel();
    await expect
      .poll(async () => {
        await page.mouse.wheel(0, 120);
        return zoomLevel();
      })
      .toBeLessThan(beforeUnlockedZoom);
    await toggle.click();
    await expect(toggle).toHaveAttribute("aria-pressed", "false");

    await page
      .getByRole("button", { name: "Close Flow Map", exact: true })
      .click();
  }
});

test("Diagram view routes exact-scope node selection into the source inspector", async ({
  page,
}) => {
  const observations = await install(page);
  await open(page);
  await page
    .getByRole("button", { name: "Open Frontend", exact: true })
    .click();
  await expect(
    page.getByRole("button", { name: "Select app.js", exact: true }),
  ).toBeVisible();

  await page.getByRole("button", { name: "Diagram view", exact: true }).click();
  const diagram = page.locator(".gd");
  await expect(diagram).toBeVisible();
  await expect(diagram.getByText("STATIC SOURCE MAP")).toBeVisible();
  await expect(page.locator(".pf-canvas")).toBeHidden();
  await expect(page.locator(".pf-node-list")).toBeVisible();
  await expect(page.locator(".pf-inspector")).toBeVisible();
  expect(observations.viewerBundle).toBe(1);
  expect(observations.viewerStyles).toBe(1);

  await diagram
    .getByRole("button", { name: "Inspect app.js", exact: true })
    .click();
  await page.getByRole("button", { name: "Read source", exact: true }).click();
  await expect(page.getByLabel("Source excerpt")).toContainText(
    "renderGraph();",
  );
  expect(observations.source).toHaveLength(1);
  expect(observations.source[0].path).toBe("ui/app.js");
  expect(observations.source[0].sha256).toBe(SHA);

  await diagram
    .getByRole("button", { name: "Source graph", exact: true })
    .click();
  await expect(page.locator(".gd")).toHaveCount(0);
  await expect(page.locator(".pf-canvas canvas").first()).toBeVisible();
  await expect(
    page.getByRole("button", { name: "Select app.js", exact: true }),
  ).toBeVisible();
});

test("unavailable local diagram assets leave the existing source graph usable", async ({
  page,
}) => {
  await install(page, { viewerUnavailable: true });
  await open(page);
  await page.getByRole("button", { name: "Diagram view", exact: true }).click();

  await expect(page.locator(".gd")).toHaveCount(0);
  await expect(page.locator(".pf-canvas canvas").first()).toBeVisible();
  await expect(page.locator(".pf-node-list")).toBeVisible();
  await expect(page.locator(".pf-status")).toContainText(
    "The existing source graph and list are still available.",
  );
  await expect(
    page.getByRole("button", { name: "Diagram view", exact: true }),
  ).toBeEnabled();
});
