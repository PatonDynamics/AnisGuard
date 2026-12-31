import { expect, test } from "@playwright/test";
import path from "node:path";

const ROOT = process.cwd();
const bundle = path.join(ROOT, "ui/vendor/gitdiagram/source-map-viewer.js");
const stylesheet = path.join(ROOT, "ui/source-map-viewer.css");
const hostileLabel =
  'Worker "]\nclick n0 "https://evil.example/" %%{init: {"securityLevel":"loose"}}%% <img src=x onerror="window.viewerInjected=true">';

test("bounded source labels stay text and keyboard selection updates the inspector callback", async ({
  page,
}) => {
  const externalRequests = [];
  await page.route("**/*", async (route) => {
    const url = new globalThis.URL(route.request().url());
    if (url.origin !== "http://source-map.test") {
      externalRequests.push(url.href);
      return route.abort();
    }
    if (url.pathname === "/")
      return route.fulfill({
        contentType: "text/html",
        body: "<!doctype html><html><head></head><body><div id=viewer></div></body></html>",
      });
    return route.abort();
  });
  await page.goto("http://source-map.test/");
  await page.addStyleTag({ path: stylesheet });
  await page.addScriptTag({ path: bundle });
  await page.evaluate(async (label) => {
    document.body.style.cssText = "margin:0;background:#0d0f14";
    document.querySelector("#viewer").style.cssText =
      "width:100vw;height:calc(100vh - 12px)";
    const nodes = [
      { id: "safe", kind: "module", label: "Local module" },
      { id: "hostile", kind: "file", label, path: "src/worker.js" },
    ];
    const edges = [
      {
        id: "edge",
        source: "safe",
        target: "hostile",
        kind: "imports",
        confidence: "static",
      },
    ];
    window.__selectedSources = [];
    window.__backCount = 0;
    window.__sourceMapViewer =
      await window.AnisGuardGitDiagramView.mountSourceMapViewer(
        document.querySelector("#viewer"),
        {
          repository: "/exact/local/project",
          status: "partial",
          nodes,
          edges,
          selectedId: "safe",
          onSelectNode: (id) => {
            window.__selectedSources.push(id);
            window.__sourceMapViewer.update({ selectedId: id });
          },
          onBack: () => (window.__backCount += 1),
        },
      );
  }, hostileLabel);

  await expect(page.locator(".gd-status-tag")).toHaveText("PARTIAL SOURCE MAP");
  await expect(page.locator(".gd-status-tag")).toHaveClass(/is-warning/u);
  await expect(page.locator(".gd-canvas svg")).toBeVisible();
  const exportedSource = await page.evaluate(() =>
    window.__sourceMapViewer.getSource(),
  );
  expect(exportedSource).toContain('n0["Local module"]');
  expect(exportedSource).not.toContain('click n0 "https://');
  const renderedNodes = page.locator(".gd-canvas g.node[role=button]");
  await expect(renderedNodes).toHaveCount(2);
  expect(await renderedNodes.nth(1).getAttribute("aria-label")).toContain(
    'Worker "] click n0',
  );
  expect(await page.locator(".gd-canvas").locator("script, img").count()).toBe(
    0,
  );
  expect(await page.evaluate(() => window.viewerInjected)).toBeUndefined();

  await renderedNodes.nth(0).click();
  await expect(renderedNodes.nth(0)).toHaveAttribute("aria-pressed", "true");
  await renderedNodes.nth(1).focus();
  await page.keyboard.press("Enter");
  await expect(renderedNodes.nth(1)).toHaveAttribute("aria-pressed", "true");
  expect(await page.evaluate(() => window.__selectedSources)).toEqual([
    "safe",
    "hostile",
  ]);

  await page.evaluate(() =>
    window.__sourceMapViewer.update({ status: "stale" }),
  );
  await expect(page.locator(".gd-status-tag")).toHaveText("SOURCE CHANGED");
  await expect(page.locator(".gd-status-tag")).toHaveClass(/is-warning/u);

  for (const viewport of [
    { width: 1366, height: 768 },
    { width: 1024, height: 600 },
    { width: 390, height: 844 },
  ]) {
    await page.setViewportSize(viewport);
    await expect(
      page.getByRole("button", { name: "Open the diagram full screen" }),
    ).toBeVisible();
    await expect(
      page.getByRole("button", { name: "Source graph", exact: true }),
    ).toBeVisible();
    const bounds = await page.locator(".gd").evaluate((node) => {
      const rect = node.getBoundingClientRect();
      return { left: rect.left, right: rect.right, width: rect.width };
    });
    expect(bounds.left).toBeGreaterThanOrEqual(0);
    expect(bounds.right).toBeLessThanOrEqual(viewport.width + 1);
  }

  await page.getByRole("button", { name: "Source graph", exact: true }).click();
  expect(await page.evaluate(() => window.__backCount)).toBe(1);
  expect(externalRequests).toEqual([]);
  await page.evaluate(() => window.__sourceMapViewer.destroy());
});

test("local Mermaid drafts render independently and refuse external resources", async ({
  page,
}) => {
  const externalRequests = [];
  await page.route("**/*", (route) => {
    const url = new globalThis.URL(route.request().url());
    if (url.origin !== "http://source-map.test")
      externalRequests.push(url.href);
    return url.href === "http://source-map.test/"
      ? route.fulfill({
          contentType: "text/html",
          body: "<div id=viewer style='height:600px'></div>",
        })
      : route.abort();
  });
  await page.goto("http://source-map.test/");
  await page.addStyleTag({ path: stylesheet });
  await page.addScriptTag({ path: bundle });
  await page.evaluate(async () => {
    window.__draft = await window.AnisGuardGitDiagramView.mountSourceMapViewer(
      document.querySelector("#viewer"),
      {
        repository: "Local sketch",
        status: "draft",
        nodes: [],
        edges: [],
        mermaidSource: "sequenceDiagram\n Alice->>Bob: Hello",
      },
    );
  });
  await expect(page.locator(".gd-canvas svg")).toBeVisible();
  await expect(page.locator(".gd-status-tag")).toContainText("NO SOURCE PROOF");
  await expect(
    page.getByRole("button", { name: "Source graph", exact: true }),
  ).toBeHidden();
  expect(
    await page.evaluate(async () =>
      (await window.__draft.exportSVG().text()).includes("Alice"),
    ),
  ).toBe(true);
  await page.evaluate(() =>
    window.__draft.update({
      mermaidSource: 'flowchart LR\n A["<img src=https://evil.example/x>"]',
    }),
  );
  await expect(page.locator(".gd-message")).toContainText(
    "without front matter, URLs or external images",
  );
  expect(await page.evaluate(() => window.__draft.exportSVG())).toBeNull();
  expect(externalRequests).toEqual([]);
  for (const source of [
    'flowchart LR\n A@{ img: "//evil.example/pixel", label: "x", h: 50, w: 50 }',
    'flowchart LR\n A@{ "img": "//evil.example/pixel", label: "x", h: 50, w: 50 }',
    "flowchart LR\n A@{ 'img': '/review-pixel', label: 'x', h: 50, w: 50 }",
  ]) {
    await page.evaluate(
      (text) => window.__draft.update({ mermaidSource: text }),
      source,
    );
    await expect(page.locator(".gd-message")).toContainText("Node metadata");
    expect(await page.evaluate(() => window.__draft.exportSVG())).toBeNull();
  }
  expect(externalRequests).toEqual([]);
  await page.evaluate(() =>
    window.__draft.update({ mermaidSource: "flowchart LR\n A-->B" }),
  );
  await expect(page.locator(".gd-canvas svg")).toBeVisible();
});

test("floating plain-English explainer cards appear on hover and focus, stay escaped and viewport-clamped, and dismiss on Escape", async ({
  page,
}) => {
  await page.route("**/*", (route) => {
    const url = new globalThis.URL(route.request().url());
    return url.href === "http://source-map.test/"
      ? route.fulfill({
          contentType: "text/html",
          body: "<!doctype html><html><head></head><body><div id=viewer></div></body></html>",
        })
      : route.abort();
  });
  await page.goto("http://source-map.test/");
  await page.addStyleTag({ path: stylesheet });
  await page.addScriptTag({ path: bundle });
  await page.evaluate(async (badLabel) => {
    document.body.style.cssText = "margin:0;background:#0d0f14";
    document.querySelector("#viewer").style.cssText =
      "width:100vw;height:calc(100vh - 12px)";
    const nodes = [
      { id: "ui_mod", kind: "module", label: "Interface", path: "ui" },
      {
        id: "api_file",
        kind: "file",
        label: "server.py",
        path: "server.py",
        language: "python",
      },
      { id: "hostile", kind: "file", label: badLabel, path: "src/worker.js" },
    ];
    const allNodes = [
      ...nodes,
      {
        id: "sym_handler",
        parent: "api_file",
        kind: "symbol",
        symbol_kind: "function",
        label: "handle_api",
        path: "server.py",
        line: 10,
        end_line: 30,
      },
    ];
    const edges = [
      {
        id: "e1",
        source: "ui_mod",
        target: "api_file",
        kind: "http",
        confidence: "static",
      },
      {
        id: "e2",
        source: "api_file",
        target: "hostile",
        kind: "calls",
        confidence: "static",
      },
    ];
    window.__viewer = await window.AnisGuardGitDiagramView.mountSourceMapViewer(
      document.querySelector("#viewer"),
      {
        repository: "/exact/local/project",
        snapshotId: "snap-explainer-1",
        status: "ready",
        nodes,
        edges,
        allNodes,
        allEdges: edges,
      },
    );
  }, hostileLabel);

  const serverNode = page.getByRole("button", {
    name: "Inspect server.py",
    exact: true,
  });
  const uiNode = page.getByRole("button", {
    name: "Inspect Interface",
    exact: true,
  });
  const explainer = page.getByRole("tooltip");

  await serverNode.hover();
  await expect(explainer).toBeVisible();
  await expect(explainer).toContainText("HTTP Backend Server");
  await expect(explainer).toContainText("Receives calls from 1");
  await expect(explainer).toContainText("Interface");
  await expect(explainer).toContainText("Sends work to 1");
  await expect(explainer).toContainText("handle_api");

  // WCAG 1.4.13 Hoverable: moving pointer onto the card keeps it open
  await explainer.hover();
  await expect(explainer).toBeVisible();

  // Keyboard focus & viewport clamping across desktop, laptop, and mobile
  for (const viewport of [
    { width: 1366, height: 768 },
    { width: 1024, height: 600 },
    { width: 390, height: 844 },
  ]) {
    await page.setViewportSize(viewport);
    await uiNode.focus();
    await expect(explainer).toBeVisible();
    await expect(explainer).toContainText("Console User Interface");
    await expect(explainer).toContainText("Sends work to 1");
    await expect
      .poll(async () => {
        const box = await explainer.boundingBox();
        return Boolean(
          box &&
          box.x >= 0 &&
          box.y >= 0 &&
          box.x + box.width <= viewport.width + 1 &&
          box.y + box.height <= viewport.height + 1,
        );
      })
      .toBe(true);
  }

  // WCAG 1.4.13 Dismissible: Escape closes card without losing focus
  await page.keyboard.press("Escape");
  await expect(explainer).toBeHidden();
  await expect(uiNode).toBeFocused();

  // Hostile label stays strictly escaped text inside explainer card
  const hostileNode = page.locator(".gd-canvas g.node[role=button]").nth(2);
  await hostileNode.focus();
  await expect(explainer).toBeVisible();
  await expect(explainer).toContainText("<img src=x");
  expect(await explainer.locator("img, script").count()).toBe(0);
  expect(await page.evaluate(() => window.viewerInjected)).toBeUndefined();

  // Cached re-mount renders cleanly
  await page.evaluate(async () => {
    window.__viewer.destroy();
    window.__viewer = await window.AnisGuardGitDiagramView.mountSourceMapViewer(
      document.querySelector("#viewer"),
      {
        repository: "/exact/local/project",
        snapshotId: "snap-explainer-1",
        status: "ready",
        nodes: [
          { id: "ui_mod", kind: "module", label: "Interface", path: "ui" },
          {
            id: "api_file",
            kind: "file",
            label: "server.py",
            path: "server.py",
            language: "python",
          },
          {
            id: "hostile",
            kind: "file",
            label: "worker.js",
            path: "src/worker.js",
          },
        ],
        edges: [
          {
            id: "e1",
            source: "ui_mod",
            target: "api_file",
            kind: "http",
            confidence: "static",
          },
          {
            id: "e2",
            source: "api_file",
            target: "hostile",
            kind: "calls",
            confidence: "static",
          },
        ],
      },
    );
  });
  await expect(page.locator(".gd-canvas svg")).toBeVisible();
  expect(await page.evaluate(() => window.__viewer.isRendered())).toBe(true);
});
