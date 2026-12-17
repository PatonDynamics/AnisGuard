import { expect, test } from "@playwright/test";
import path from "node:path";
import { pathToFileURL } from "node:url";

const pageUrl =
  pathToFileURL(path.join(process.cwd(), "ui", "index.html")).href +
  "?dir=" +
  encodeURIComponent(process.cwd());

const sourceHash = "a".repeat(64);
const spatialFixture = {
  success: true,
  repo_scope: process.cwd(),
  spatial: {
    status: "available",
    dimensions: 64,
    qualified_nodes: 2,
    unplaced_nodes: 1,
  },
  clusters: [{ id: "cluster-1", label: "Source indexing", size: 2 }],
  nodes: [
    {
      data: {
        id: "source-a",
        label: "index.py:12",
        path: "src/index.py",
        tier: "source",
        line: 12,
        size: 42,
        retrievals: 9,
        coactivations: 4,
        observed_at: "2026-11-28T10:00:00Z",
        source_sha256: sourceHash,
        cluster_id: "cluster-1",
        cluster_label: "Source indexing",
        cluster_similarity: 0.9,
        spatial_x: 40,
        spatial_y: 50,
        tree_distance_neighbor_count: 1,
      },
    },
    {
      data: {
        id: "source-b",
        label: "tokens.py:2",
        path: "src/tokens.py",
        tier: "source",
        line: 2,
        size: 36,
        retrievals: 5,
        coactivations: 2,
        observed_at: "2026-11-29T10:00:00Z",
        cluster_id: "cluster-1",
        cluster_label: "Source indexing",
        spatial_x: 160,
        spatial_y: 110,
      },
    },
    {
      data: {
        id: "memory-c",
        label: "core_memory.md:3",
        path: ".agents/memory/core_memory.md",
        tier: "core",
        line: 3,
        size: 40,
        retrievals: 14,
        coactivations: 6,
        observed_at: "2026-11-27T10:00:00Z",
        placement_reason: "stale_memory_anchor",
      },
    },
  ],
  edges: [
    {
      data: {
        id: "near-content",
        source: "source-a",
        target: "source-b",
        edge_kind: "spatial_cosine",
        similarity: 0.82,
        width: 2,
      },
    },
    {
      data: {
        id: "near-tree",
        source: "source-a",
        target: "source-b",
        edge_kind: "topological",
        tree_distance: 2,
        width: 1,
      },
    },
    {
      data: {
        id: "learned",
        source: "source-a",
        target: "memory-c",
        edge_kind: "hebbian",
        weight: 0.0825,
        coactivations: 4,
        width: 3,
      },
    },
  ],
  stats: {
    rendered_nodes: 3,
    rendered_edges: 1,
    total_retrievals: 10,
    source: ".agents/anisguard-hela-state-v2.txt",
  },
};

test.describe("Memory Bubble Map Visualizer", () => {
  test.beforeEach(async ({ page }) => {
    await page.route("**/api/hela-graph*", async (route) => {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          success: true,
          repo_scope: process.cwd(),
          nodes: [
            {
              data: {
                id: "node-core-1",
                label: "core_memory.md:1",
                path: ".agents/memory/core_memory.md",
                line: 1,
                tier: "core",
                kind: "core",
                retrievals: 15,
                coactivations: 8,
                size: 45,
                everyday_title: "Core Memory Invariant",
                everyday_desc: "Bedrock facts and permanent safety rules.",
              },
            },
            {
              data: {
                id: "node-ep-1",
                label: "episodic_memory.md:44",
                path: ".agents/memory/episodic_memory.md",
                line: 44,
                tier: "episodic",
                kind: "episodic",
                retrievals: 23,
                coactivations: 12,
                size: 55,
                everyday_title: "Recent Episodic Memory",
                everyday_desc: "Recent verified outcome.",
              },
            },
          ],
          edges: [
            {
              data: {
                id: "e-1",
                source: "node-core-1",
                target: "node-ep-1",
                weight: 0.0825,
                coactivations: 4,
                width: 3.5,
              },
            },
          ],
          stats: {
            total_nodes: 2027,
            total_edges: 9901,
            rendered_nodes: 2,
            rendered_edges: 1,
            total_retrievals: 364,
            source: ".agents/anisguard-hela-state-v2.txt",
          },
        }),
      });
    });
  });

  test("opens bubble map, verifies stats, toggles view mode, filters tiers, and closes", async ({
    page,
  }) => {
    await page.goto(pageUrl);

    const openBtn = page.locator("#btn-open-bubble-map");
    await expect(openBtn).toBeVisible();

    const backdrop = page.locator("#bubble-map-modal-backdrop");
    await expect(backdrop).toBeHidden();

    await openBtn.click();
    await expect(backdrop).toBeVisible();
    await expect(page.getByLabel("Map view")).toHaveValue("hebbian");
    await expect(page.locator("#bubble-layout-status")).toContainText(
      "Shows which memories and files the AI retrieved together in the saved history. Topic grouping is unavailable for this graph.",
    );
    await expect(
      page.getByLabel("Map view").locator("option[value=spatial]"),
    ).toBeDisabled();

    await expect(page.locator("#bubble-stat-nodes")).toHaveText("2");
    await expect(page.locator("#bubble-stat-edges")).toHaveText("1");
    await expect(page.locator("#bubble-stat-retrievals")).toHaveText("364");
    await expect(page.locator("#bubble-growth-readout")).toHaveText(
      "Showing 2/2 nodes · 1/1 HeLa links",
    );

    const modeBtn = page.locator("#btn-bubble-mode-toggle");
    await expect(modeBtn).toHaveText("MODE: EVERYDAY");

    await modeBtn.click();
    await expect(modeBtn).toHaveText("MODE: TECHNICAL");

    await modeBtn.click();
    await expect(modeBtn).toHaveText("MODE: EVERYDAY");

    const coreFilter = page.locator('.bubble-filter-btn[data-tier="core"]');
    await coreFilter.click();
    await expect(coreFilter).toHaveClass(/is-active/);

    const allFilter = page.locator('.bubble-filter-btn[data-tier="all"]');
    await allFilter.click();
    await expect(allFilter).toHaveClass(/is-active/);

    const closeBtn = page.locator("#btn-bubble-map-close");
    await closeBtn.click();
    await expect(backdrop).toBeHidden();
  });

  test("Escape key closes the bubble map modal", async ({ page }) => {
    await page.goto(pageUrl);
    const openBtn = page.locator("#btn-open-bubble-map");
    await openBtn.click();

    const backdrop = page.locator("#bubble-map-modal-backdrop");
    await expect(backdrop).toBeVisible();

    await page.keyboard.press("Escape");
    await expect(backdrop).toBeHidden();
    await expect(openBtn).toBeFocused();
  });

  test("restores the Technical map after closing and after reload", async ({
    page,
  }) => {
    await page.goto(pageUrl);
    const open = page.locator("#btn-open-bubble-map");
    const close = page.locator("#btn-bubble-map-close");
    const mode = page.locator("#btn-bubble-mode-toggle");
    const graph = page.locator("#bubble-map-graph canvas");
    await open.click();
    await expect(graph.first()).toBeVisible();
    await mode.click();
    await expect(mode).toHaveText("MODE: TECHNICAL");
    await close.click();
    await open.click();
    await expect(graph.first()).toBeVisible();
    await expect(mode).toHaveText("MODE: TECHNICAL");
    await page.reload();
    await open.click();
    await expect(graph.first()).toBeVisible();
    await expect(mode).toHaveText("MODE: TECHNICAL");
  });

  test("labels the synthesized baseline and withholds sample history", async ({
    page,
  }) => {
    await page.route("**/api/hela-graph*", (route) =>
      route.fulfill({
        json: {
          ...spatialFixture,
          spatial: { status: "unavailable", dimensions: 64 },
          stats: {
            ...spatialFixture.stats,
            source: "memory_baseline_synthesis",
          },
        },
      }),
    );
    await page.goto(pageUrl);
    await page.locator("#btn-open-bubble-map").click();
    await expect(page.getByLabel("Map view")).toBeDisabled();
    await expect(page.locator("#bubble-layout-status")).toContainText(
      "Sample preview.",
    );
    await expect(page.locator("#bubble-map-legend")).toBeHidden();
    await expect(page.locator("#bubble-stat-edges")).toHaveText("—");
    await expect(page.locator("#bubble-stat-retrievals")).toHaveText("—");
    await expect(page.locator("#bubble-growth-readout")).toContainText(
      "Sample preview",
    );
    await expect(page.locator("#btn-bubble-pulses")).toBeDisabled();
    const graph = page.locator("#bubble-map-graph");
    await expect(graph.locator("canvas").first()).toBeVisible();
    expect(
      await graph.evaluate(
        (element) => element.__anisguardBubbleGraph.getState().totalEdgeCount,
      ),
    ).toBe(0);
    await page.getByLabel("Inspect record").selectOption("source-a");
    await expect(page.locator("#inspector-node-path")).toHaveText(
      "Example path src/index.py:12",
    );
    await expect(page.locator("#inspector-everyday-connections")).toHaveText(
      "This preview has no recorded connections.",
    );
    await expect(
      page.getByRole("button", { name: "Open in Source Lens" }),
    ).toBeHidden();
    await page.locator("#btn-bubble-mode-toggle").click();
    await expect(page.locator("#inspector-stat-retrievals")).toHaveText("—");
    await expect(page.locator("#inspector-stat-coacts")).toHaveText("—");
    await expect(page.locator("#inspector-edge-list")).toHaveText(
      "No recorded links.",
    );
  });
});

test.describe("Spatial Memory Bubble Map", () => {
  test.beforeEach(async ({ page }) => {
    await page.route("**/api/hela-graph*", (route) =>
      route.fulfill({ json: spatialFixture }),
    );
    await page.addInitScript(() => {
      window.__ANISGUARD_TOKEN__ = "test-token";
    });
  });

  test("renders 2D canvas, native positions, and switches relationship layers", async ({
    page,
  }) => {
    await page.goto(pageUrl);
    const launcher = page.locator("#btn-open-bubble-map");
    const request = page.waitForRequest("**/api/hela-graph*");
    await launcher.click();
    const graphRequest = await request;
    expect(graphRequest.url()).toContain("view=spatial");
    expect(graphRequest.headers()["x-anisguard-token"]).toBe("test-token");
    const layout = page.getByLabel("Map view");
    await expect(layout).toHaveValue("spatial");
    await expect(page.locator("#bubble-layout-status")).toContainText(
      "Groups files and memories that talk about the same subject, even when they were retrieved separately. 2 of 3 records placed.",
    );
    await expect(page.locator("#bubble-stat-nodes")).toHaveText("3");
    await expect(page.locator("#bubble-stat-edges")).toHaveText("2");

    const graph = page.locator("#bubble-map-graph");
    const canvas = graph.locator("canvas");
    await expect(canvas).toBeVisible();

    const model = await graph.evaluate((element) => {
      const state = element.__anisguardBubbleGraph.getState();
      const source = state.nodes.find((n) => n.id === "source-a");
      const unplaced = state.nodes.find((n) => n.id === "memory-c");
      const canvasEl = element.querySelector("canvas");
      return {
        renderer: state.renderer,
        rafActive: state.rafActive,
        canvasWidth: canvasEl.width,
        canvasHeight: canvasEl.height,
        position: source.position,
        category: source.parentLabel,
        unplaced: unplaced.parentLabel,
        unplacedSimilarity: unplaced.clusterSimilarity,
        edgeKinds: [...state.edgeKinds].sort(),
      };
    });
    expect(model.renderer).toBe("canvas-2d");
    expect(model.rafActive).toBe(false);
    expect(model.canvasWidth).toBeGreaterThan(0);
    expect(model.canvasHeight).toBeGreaterThan(0);
    expect({
      position: model.position,
      category: model.category,
      unplaced: model.unplaced,
      unplacedSimilarity: model.unplacedSimilarity,
      edgeKinds: model.edgeKinds,
    }).toEqual({
      position: { x: 40, y: 50 },
      category: "Source indexing",
      unplaced: "No source placement",
      unplacedSimilarity: null,
      edgeKinds: ["spatial_cosine", "topological"],
    });

    // Verify the 2D canvas painted visible non-transparent pixels at source-a.
    const point = await graph.evaluate((element) =>
      element.__anisguardBubbleGraph.getNodeScreenPoint("source-a"),
    );
    const hasInk = await graph.evaluate((element, pt) => {
      const canvasEl = element.querySelector("canvas");
      const rect = canvasEl.getBoundingClientRect();
      const scaleX = canvasEl.width / rect.width;
      const scaleY = canvasEl.height / rect.height;
      const ctx = canvasEl.getContext("2d");
      const px = Math.round(pt.x * scaleX);
      const py = Math.round(pt.y * scaleY);
      const data = ctx.getImageData(px, py, 1, 1).data;
      return data[3] > 0;
    }, point);
    expect(hasInk).toBe(true);

    const record = page.getByLabel("Inspect record");
    await canvas.click({ position: point });
    await expect(record).toHaveValue("source-a");
    await expect(page.locator("#inspector-everyday-spatial")).toContainText(
      "Placed by comparing the text of current records.",
    );
    await page.locator("#btn-bubble-mode-toggle").click();
    await expect(page.locator("#bubble-layout-status")).toContainText(
      "2 of 3 records placed using 64-D content comparisons.",
    );
    await expect(page.locator("#inspector-spatial-cluster")).toHaveText(
      "Source indexing",
    );
    await expect(page.locator("#inspector-spatial-details")).toContainText(
      "Map position (40.0, 50.0)",
    );
    await expect(page.locator("#inspector-spatial-details")).toContainText(
      "Cluster similarity 0.900",
    );
    const edges = page.locator("#inspector-edge-list");
    await expect(edges).toContainText("Cosine 0.820");
    await expect(edges).toContainText("Tree distance 2");
    await expect(edges).not.toContainText("Hebbian");

    await record.selectOption("memory-c");
    await expect(page.locator("#inspector-spatial-details")).toHaveText(
      "The original memory record could not be verified in its current files.",
    );
    await page.locator("#btn-bubble-fit").click();
    await expect
      .poll(() =>
        graph.evaluate(
          (element) => element.__anisguardBubbleGraph.getState().rafActive,
        ),
      )
      .toBe(false);

    const group = await graph.evaluate((element) => ({
      position:
        element.__anisguardBubbleGraph.getClusterScreenPoint("Source indexing"),
      zoom: element.__anisguardBubbleGraph.getState().zoom,
    }));
    await canvas.click({ position: group.position });
    await expect
      .poll(() =>
        graph.evaluate(
          (element) => element.__anisguardBubbleGraph.getState().zoom,
        ),
      )
      .toBeGreaterThan(group.zoom);
    await record.selectOption("source-a");

    await layout.selectOption("hybrid");
    await expect(record).toHaveValue("source-a");
    await expect(edges).toContainText("Hebbian w=0.0825 (×4)");
    await expect(page.locator("#bubble-stat-nodes")).toHaveText("3");
    await expect(page.locator("#bubble-stat-edges")).toHaveText("3");
    const hybrid = await graph.evaluate((element) => {
      const state = element.__anisguardBubbleGraph.getState();
      return {
        position: state.nodes.find((n) => n.id === "source-a").position,
        unplaced: state.nodes.find((n) => n.id === "memory-c").parentLabel,
      };
    });
    expect(hybrid).toEqual({
      position: { x: 40, y: 50 },
      unplaced: "No source placement",
    });
    await record.selectOption("memory-c");
    await expect(
      page.getByRole("button", { name: "Open in Source Lens" }),
    ).toBeHidden();
    await expect(page.locator("#inspector-spatial-cluster")).toHaveText(
      "This record has no source placement.",
    );

    await layout.selectOption("hebbian");
    await expect(page.locator("#bubble-stat-edges")).toHaveText("1");
    await expect(edges).toContainText("Hebbian w=0.0825 (×4)");
    await expect(edges).not.toContainText("Cosine");

    await page.evaluate(() => {
      window.AnisGuardFlowMap = {
        openSource(proof) {
          window.openedSourceProof = proof;
          return new Promise((resolve) => {
            window.completeSourceOpen = resolve;
          });
        },
      };
    });
    await record.selectOption("source-a");
    await page.getByRole("button", { name: "Open in Source Lens" }).click();
    await expect(
      page.getByRole("dialog", { name: "Memory Association Bubble Map" }),
    ).toBeHidden();
    expect(await page.evaluate(() => window.openedSourceProof)).toEqual({
      repo_scope: process.cwd(),
      path: "src/index.py",
      line: 12,
      sha256: sourceHash,
      from_work_tree: true,
      require_anchor: true,
    });
    await expect(launcher).toBeFocused();
    await launcher.click();
    await expect(page.locator("#bubble-map-modal")).toBeHidden();
    await page.evaluate(() => window.completeSourceOpen());
    await launcher.click();
    await expect(page.locator("#bubble-map-modal")).toBeVisible();
  });

  test("scrubs chronological growth timeline, toggles Play/Pause Growth, and runs signal pulses", async ({
    page,
  }) => {
    await page.goto(pageUrl);
    await page.locator("#btn-open-bubble-map").click();

    const graph = page.locator("#bubble-map-graph");
    const playBtn = page.locator("#btn-bubble-growth-play");
    const scrubber = page.locator("#bubble-growth-scrubber");
    const readout = page.locator("#bubble-growth-readout");
    const pulseBtn = page.locator("#btn-bubble-pulses");

    await expect(playBtn).toHaveText("Play Growth");
    expect(await playBtn.getAttribute("aria-pressed")).toBeNull();
    await expect(scrubber).toHaveValue("100");
    await expect(readout).toHaveText("Showing 3/3 nodes · 2/2 links");

    // Scrub to 0 -> 0 nodes visible chronologically.
    await scrubber.fill("0");
    await expect(readout).toHaveText("Showing 0/3 nodes · 0/2 links");

    // Scrub to 50 -> oldest 2 nodes (memory-c 2026-11-27, source-a 2026-11-28) visible.
    await scrubber.fill("50");
    await expect(readout).toHaveText("Showing 2/3 nodes · 0/2 links");
    const partialIds = await graph.evaluate((element) =>
      element.__anisguardBubbleGraph
        .getState()
        .nodes.filter((n) => n.visible)
        .map((n) => n.id)
        .sort(),
    );
    expect(partialIds).toEqual(["memory-c", "source-a"]);

    // Switch to hybrid view so Hebbian links + spatial links appear together.
    await page.getByLabel("Map view").selectOption("hybrid");
    await expect(readout).toHaveText(
      "Showing 3/3 nodes · 3/3 links · 1/1 HeLa",
    );

    // At 50% in hybrid view, memory-c and source-a have the learned Hebbian link.
    await scrubber.fill("50");
    await expect(readout).toHaveText(
      "Showing 2/3 nodes · 1/3 links · 1/1 HeLa",
    );

    // Click Play Growth from 100 -> restarts from 0, progresses, and toggles Pause/Play.
    await scrubber.fill("100");
    await playBtn.click();
    await expect(playBtn).toHaveText("Pause Growth");
    expect(await playBtn.getAttribute("aria-pressed")).toBeNull();
    await expect
      .poll(() =>
        graph.evaluate(
          (element) =>
            element.__anisguardBubbleGraph.getState().timelinePercent,
        ),
      )
      .toBeGreaterThan(2);

    // Pause mid-playback and verify RAF settles to 0 idle CPU.
    await playBtn.click();
    await expect(playBtn).toHaveText("Play Growth");
    await expect
      .poll(() =>
        graph.evaluate(
          (element) => element.__anisguardBubbleGraph.getState().rafActive,
        ),
      )
      .toBe(false);

    // Scrub back to 100, toggle Signal Pulses on, and verify contentvisibilityautostatechange pauses RAF.
    await scrubber.fill("100");
    await expect(pulseBtn).toBeEnabled();
    await expect(pulseBtn).toHaveAttribute("aria-pressed", "false");
    await pulseBtn.click();
    await expect(pulseBtn).toHaveAttribute("aria-pressed", "true");
    await expect
      .poll(() =>
        graph.evaluate(
          (element) => element.__anisguardBubbleGraph.getState().rafActive,
        ),
      )
      .toBe(true);

    await graph.evaluate((element) => {
      const event = new CustomEvent("contentvisibilityautostatechange");
      event.skipped = true;
      element.dispatchEvent(event);
    });
    await expect
      .poll(() =>
        graph.evaluate(
          (element) => element.__anisguardBubbleGraph.getState().rafActive,
        ),
      )
      .toBe(false);
    await graph.evaluate((element) => {
      const event = new CustomEvent("contentvisibilityautostatechange");
      event.skipped = false;
      element.dispatchEvent(event);
    });
    await expect
      .poll(() =>
        graph.evaluate(
          (element) => element.__anisguardBubbleGraph.getState().rafActive,
        ),
      )
      .toBe(true);

    // Mouse wheel zoom & drag-to-pan on canvas work cleanly.
    const canvas = graph.locator("canvas");
    const box = await canvas.boundingBox();
    const beforeCam = await graph.evaluate((element) => {
      const st = element.__anisguardBubbleGraph.getState();
      return { zoom: st.zoom, pan: st.pan };
    });
    await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
    await page.mouse.wheel(0, -120);
    await page.mouse.down();
    await page.mouse.move(
      box.x + box.width / 2 + 40,
      box.y + box.height / 2 + 25,
    );
    await page.mouse.up();
    const afterCam = await graph.evaluate((element) => {
      const st = element.__anisguardBubbleGraph.getState();
      return { zoom: st.zoom, pan: st.pan };
    });
    expect(afterCam.zoom).toBeGreaterThan(beforeCam.zoom);
    expect(afterCam.pan.x).not.toBe(beforeCam.pan.x);

    // Closing the modal immediately stops background RAF loops.
    await page.locator("#btn-bubble-map-close").click();
    await expect(page.locator("#bubble-map-modal-backdrop")).toBeHidden();
  });

  test("handles backend failure gracefully without enabling active timeline controls", async ({
    page,
  }) => {
    await page.route("**/api/hela-graph*", (route) =>
      route.fulfill({
        status: 500,
        contentType: "application/json",
        body: JSON.stringify({ success: false, error: "Graph store offline" }),
      }),
    );
    await page.goto(pageUrl);
    await page.locator("#btn-open-bubble-map").click();
    await expect(page.locator("#bubble-state-summary")).toHaveText(
      "Saved brain state unavailable",
    );
    await expect(page.locator("#bubble-map-loading")).toContainText(
      "Could not load the memory map. Graph store offline",
    );
    await expect(page.locator("#btn-bubble-growth-play")).toBeDisabled();
    await expect(page.locator("#bubble-growth-scrubber")).toBeDisabled();
    await expect(page.locator("#btn-bubble-pulses")).toBeDisabled();
  });

  test("respects prefers-reduced-motion while preserving manual timeline scrubbing", async ({
    page,
  }) => {
    await page.emulateMedia({ reducedMotion: "reduce" });
    await page.goto(pageUrl);
    await page.locator("#btn-open-bubble-map").click();
    await page.getByLabel("Map view").selectOption("hybrid");

    const graph = page.locator("#bubble-map-graph");
    const state = await graph.evaluate((element) =>
      element.__anisguardBubbleGraph.getState(),
    );
    expect(state.reducedMotion).toBe(true);
    expect(state.rafActive).toBe(false);
    await expect(page.locator("#btn-bubble-pulses")).toBeDisabled();

    const scrubber = page.locator("#bubble-growth-scrubber");
    await scrubber.fill("34");
    await expect(page.locator("#bubble-growth-readout")).toHaveText(
      "Showing 1/3 nodes · 0/3 links · 0/1 HeLa",
    );
    expect(
      await graph.evaluate(
        (element) => element.__anisguardBubbleGraph.getState().rafActive,
      ),
    ).toBe(false);
  });

  test("reviews exact anchor moves before applying them", async ({ page }) => {
    const previewId = "b".repeat(64);
    const scope = process.cwd();
    const from = { path: ".agents/memory/episodic_memory.md", line: 87 };
    const to = { path: ".agents/memory/archival_memory.md", line: 42 };
    const requests = [];
    await page.route("**/api/hela-graph?*", (route) =>
      route.fulfill({ json: { ...spatialFixture, anchor_maintenance: true } }),
    );
    await page.route("**/api/hela-graph/reanchor-stale", (route) => {
      const request = route.request().postDataJSON();
      requests.push(request);
      if (request.action === "preview") {
        return route.fulfill({
          json: {
            success: true,
            repo_scope: scope,
            preview_id: previewId,
            target: ".agents/anisguard-hela-state-v2.txt",
            moves: [{ from, to }],
            held: [],
            unresolved: { stale_memory_anchor: 1 },
          },
        });
      }
      return route.fulfill({
        json: {
          success: true,
          applied_count: 1,
          receipt: `.codex/recovery/hela-reanchor/${previewId}/receipt.json`,
        },
      });
    });
    await page.goto(pageUrl);
    await page.locator("#btn-open-bubble-map").click();
    await page.getByRole("button", { name: "Refresh Stale Anchors" }).click();
    const review = page.getByRole("region", { name: "Review anchor changes" });
    await expect(review.getByRole("list")).toHaveText(
      `${from.path}:87 → ${to.path}:42`,
    );
    expect(requests).toEqual([{ repo_scope: scope, action: "preview" }]);
    await review
      .getByRole("button", { name: "Apply reviewed changes" })
      .click();
    await expect(review.getByRole("status")).toContainText(
      "1 anchor changes saved. Recovery receipt",
    );
    expect(requests).toEqual([
      { repo_scope: scope, action: "preview" },
      { repo_scope: scope, action: "apply", preview_id: previewId },
    ]);
  });

  for (const viewport of [
    { width: 1024, height: 370 },
    { width: 375, height: 575 },
  ]) {
    test(`keeps controls reachable at ${viewport.width}×${viewport.height}`, async ({
      page,
    }) => {
      await page.setViewportSize(viewport);
      await page.goto(pageUrl);
      const launcher = page.locator("#btn-open-bubble-map");
      await launcher.click();
      const dialog = page.getByRole("dialog", {
        name: "Memory Association Bubble Map",
      });
      const record = page.getByLabel("Inspect record");
      await expect(record).toBeEnabled();
      await expect(
        page.getByRole("button", { name: "Close memory map" }),
      ).toBeFocused();
      await dialog.locator(".bubble-map-header").hover();
      await page.mouse.wheel(0, 330);
      await expect
        .poll(() => dialog.evaluate((element) => element.scrollTop))
        .toBeGreaterThan(0);
      expect(await dialog.evaluate((element) => element.scrollWidth)).toBe(
        await dialog.evaluate((element) => element.clientWidth),
      );
      await record.focus();
      await page.keyboard.press("ArrowDown");
      await page.keyboard.press("Enter");
      await expect(page.locator("#bubble-node-inspector")).toBeVisible();
      await expect(page.locator("#inspector-node-title")).toHaveText(
        "index.py:12",
      );
      await page.getByRole("button", { name: "Open in Source Lens" }).focus();
      await page.keyboard.press("Tab");
      await expect(page.locator("#btn-bubble-mode-toggle")).toBeFocused();
      await page.keyboard.press("Escape");
      await expect(dialog).toBeHidden();
      await expect(launcher).toBeFocused();
    });
  }

  test("halves outer border and expands neural network canvas across desktop viewports", async ({
    page,
  }) => {
    for (const viewport of [
      { width: 1366, height: 768 },
      { width: 1920, height: 1080 },
    ]) {
      await page.setViewportSize(viewport);
      await page.goto(pageUrl);
      await page.locator("#btn-open-bubble-map").click();
      const dialog = page.getByRole("dialog", {
        name: "Memory Association Bubble Map",
      });
      await expect(dialog).toBeVisible();
      const canvas = page.locator("#bubble-map-canvas");
      const boxNormal = await dialog.boundingBox();
      const canvasNormal = await canvas.boundingBox();
      expect(boxNormal.width).toBeGreaterThanOrEqual(
        Math.min(1680, viewport.width - 16) - 4,
      );
      expect(boxNormal.height).toBeGreaterThanOrEqual(viewport.height - 20);
      expect(canvasNormal.height).toBeGreaterThan(320);

      const expandBtn = page.locator("#btn-bubble-canvas-expand");
      await expect(expandBtn).toHaveAttribute("aria-pressed", "false");
      await expandBtn.click();
      await expect(expandBtn).toHaveAttribute("aria-pressed", "true");
      await expect(expandBtn).toHaveText("SHOW CONTROLS");
      await expect(page.locator("#bubble-growth-bar")).toBeVisible();
      const canvasExpanded = await canvas.boundingBox();
      expect(canvasExpanded.height).toBeGreaterThan(canvasNormal.height + 80);
      expect(await dialog.evaluate((el) => el.scrollWidth)).toBe(
        await dialog.evaluate((el) => el.clientWidth),
      );

      await expandBtn.click();
      await expect(expandBtn).toHaveAttribute("aria-pressed", "false");
      await expect(page.locator("#bubble-search-input")).toBeVisible();
      await page.keyboard.press("Escape");
      await expect(dialog).toBeHidden();
    }
  });
});
