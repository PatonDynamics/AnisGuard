// The Browser tool is absent in this session. Use repository-local Playwright.
import { expect, test } from "@playwright/test";
import fs from "node:fs/promises";
import path from "node:path";
import { URL } from "node:url";

const ORIGIN = "http://127.0.0.1:47128";
const FIRST = "/workspace/fixture alpha";
const SECOND = "/workspace/fixture beta";
const TOKEN = "mini-companion-test-token";

async function fixture(
  context,
  {
    foreign = false,
    recovery = false,
    livePulseByScope = null,
    observationsByScope = null,
    pulseStatus = 200,
  } = {},
) {
  const requests = [];
  await context.route("**/*", async (route) => {
    const url = new URL(route.request().url());
    if (url.origin !== ORIGIN) return route.fulfill({ body: "" });
    if (url.pathname === "/api/mini-companion") {
      const scope = url.searchParams.get("dir");
      requests.push({
        scope,
        token: route.request().headers()["x-anisguard-token"],
      });
      const observed_at = new Date(Date.now() - 1000).toISOString();
      const recentStale = new Date(Date.now() - 121_000).toISOString();
      const expired = new Date(Date.now() - 25 * 60 * 60 * 1000).toISOString();
      const defaultObservations =
        scope === FIRST
          ? [
              {
                client: "codex",
                status: "context_ready",
                observed_at,
                latency_ms: 42,
                context_bytes: 8214,
                context_limit_bytes: 49152,
              },
              {
                client: "antigravity",
                status: "context_unavailable",
                observed_at,
                context_bytes: null,
                context_limit_bytes: null,
              },
              {
                client: "claude_code",
                status: "context_ready",
                observed_at,
                latency_ms: 61,
                context_bytes: null,
                context_limit_bytes: null,
              },
            ]
          : [
              {
                client: "codex",
                status: "context_ready",
                observed_at: expired,
                context_bytes: 8214,
                context_limit_bytes: 49152,
              },
              {
                client: "antigravity",
                status: "context_ready",
                observed_at: recentStale,
                latency_ms: 88,
                context_bytes: 5791,
                context_limit_bytes: 10240,
              },
            ];
      const observations =
        observationsByScope && Object.hasOwn(observationsByScope, scope)
          ? observationsByScope[scope]
          : defaultObservations;
      return route.fulfill({
        json: {
          success: true,
          repo_scope: foreign ? "/foreign" : scope,
          observations,
          ...(recovery
            ? {
                liaison: {
                  available: true,
                  station_active: false,
                  working_objective_count: 0,
                  workers: [
                    {
                      provider: "peerworkstation",
                      objective: "obj-local-recovery",
                      state: "uncertain",
                      recovery_required: true,
                    },
                  ],
                  events: [
                    {
                      objective: "obj-local-recovery",
                      event: "stop-unconfirmed",
                    },
                  ],
                  native_view_available: false,
                },
              }
            : {}),
        },
      });
    }
    if (url.pathname === "/api/live-pulse") {
      const scope = url.searchParams.get("dir");
      if (pulseStatus >= 400) {
        return route.fulfill({ status: pulseStatus, json: { success: false } });
      }
      if (livePulseByScope && Object.hasOwn(livePulseByScope, scope)) {
        return route.fulfill({ json: livePulseByScope[scope] });
      }
      return route.fulfill({ json: { success: false } });
    }
    if (url.pathname === "/api/liaison-station" && recovery) {
      if (route.request().method() === "POST") {
        requests.push(route.request().postDataJSON());
      }
      return route.fulfill({
        json: {
          success: true,
          station: {
            repo_scope: FIRST,
            worker_active: false,
            objectives: [
              {
                objective_id: "obj-local-recovery",
                title: "Check local recovery",
                state: "stop-unconfirmed",
                trigger: { kind: "manual" },
                available_actions: ["reconcile"],
                workers: [],
              },
            ],
            events: [
              { objective_id: "obj-local-recovery", event: "stop-unconfirmed" },
            ],
          },
        },
      });
    }
    if (url.pathname === "/api/identity") {
      return route.fulfill({
        json: { product: "anisguard", runtime_root: SECOND },
      });
    }
    if (url.pathname.startsWith("/api/")) {
      return route.fulfill({ json: { success: false } });
    }
    const name = url.pathname === "/" ? "index.html" : url.pathname.slice(1);
    const folder = path.join(process.cwd(), "ui");
    const asset = path.resolve(folder, name);
    if (!asset.startsWith(folder + path.sep)) return route.abort();
    if (["index.html", "mini-companion.html"].includes(name)) {
      const html = await fs.readFile(asset, "utf8");
      return route.fulfill({
        contentType: "text/html",
        body: html.replace(
          "</head>",
          '<script>window.__ANISGUARD_TOKEN__="' + TOKEN + '";</script></head>',
        ),
      });
    }
    try {
      await fs.access(asset);
    } catch {
      return route.fulfill({ status: 404, body: "" });
    }
    return route.fulfill({ path: asset });
  });
  return requests;
}

test("docks, detaches and follows the exact active project", async ({
  page,
  context,
}, testInfo) => {
  const requests = await fixture(context);
  const errors = [];
  page.on("pageerror", (error) => errors.push(error.message));
  await page.goto(ORIGIN + "/?dir=" + encodeURIComponent(FIRST), {
    waitUntil: "domcontentloaded",
  });
  const launch = page.getByRole("button", { name: "Mini companion" });
  const dock = page.locator("#mini-companion-dock");
  await expect(dock).toBeHidden();
  expect(requests).toEqual([]);

  await launch.press("Enter");
  await expect(launch).toHaveAttribute("aria-expanded", "true");
  await expect(dock.getByRole("button", { name: "Minimize" })).toBeFocused();
  await expect(dock.locator("[data-bubble-map]")).toHaveCount(0);
  await expect(
    dock.getByRole("button", { name: "Memory Bubble Map" }),
  ).toHaveCount(0);
  await expect(dock.locator("[data-scope]")).toHaveText(FIRST);
  await expect(dock.locator('[data-client="codex"]')).toHaveAttribute(
    "data-state",
    "context_ready",
  );
  await expect(dock.locator('[data-client="codex"]')).toContainText(
    "Active · Context ready (just now)",
  );
  await expect(dock.locator('[data-client="codex"]')).toContainText("42 ms");
  await expect(dock.locator('[data-client="claude_code"]')).toContainText(
    "61 ms",
  );
  await expect(dock.locator('[data-client="antigravity"]')).toContainText(
    "Context unavailable",
  );
  await expect(dock.locator("[data-telemetry-status]")).toHaveText(
    "Unavailable",
  );
  await expect(dock.locator("meter").first()).toHaveAttribute("value", "8214");
  await expect(dock.locator("meter").first()).toHaveAttribute("max", "49152");
  expect(requests[0]).toEqual({ scope: FIRST, token: TOKEN });
  await dock.screenshot({ path: testInfo.outputPath("companion-docked.png") });
  await page.screenshot({
    path: testInfo.outputPath("companion-in-console.png"),
  });

  await dock.getByRole("button", { name: "Minimize" }).press("Space");
  await expect(dock.locator(".mini-companion-body")).toBeHidden();
  await dock.getByRole("button", { name: "Restore" }).press("Enter");
  await expect(dock.locator('[data-client="codex"]')).toContainText(
    "Active · Context ready (just now)",
  );

  const [popup] = await Promise.all([
    page.waitForEvent("popup"),
    dock.getByRole("button", { name: "Detach" }).click(),
  ]);
  popup.on("pageerror", (error) => errors.push(error.message));
  await expect(dock).toBeHidden();
  await expect(popup).toHaveTitle("Mini companion · AnisGuard");
  await expect(popup.locator("[data-bubble-map]")).toHaveCount(0);
  await expect(popup.locator("[data-scope]")).toHaveText(FIRST);
  await expect(popup.locator('[data-client="codex"]')).toContainText(
    "Active · Context ready (just now)",
  );
  await popup.screenshot({
    path: testInfo.outputPath("companion-detached.png"),
  });
  expect(new URL(popup.url()).searchParams.has("token")).toBe(false);

  await page.locator("#active-project-select").selectOption(SECOND);
  await expect(popup.locator("[data-scope]")).toHaveText(SECOND);
  await expect(popup.locator('[data-client="codex"]')).toHaveAttribute(
    "data-state",
    "",
  );
  await expect(popup.locator('[data-client="codex"]')).toContainText(
    "No recent observation",
  );
  await expect(popup.locator('[data-client="antigravity"]')).toHaveAttribute(
    "data-state",
    "stale_observed",
  );
  await expect(popup.locator('[data-client="antigravity"]')).toContainText(
    "Last seen 2m ago · Context ready",
  );
  await expect(popup.locator('[data-client="antigravity"]')).toContainText(
    "5,791 / 10,240 bytes",
  );
  await expect(popup.locator("meter:visible")).toHaveCount(1);
  expect(requests).toContainEqual({ scope: SECOND, token: TOKEN });
  expect(new URL(popup.url()).searchParams.get("dir")).toBe(SECOND);
  const beforeReload = requests.length;
  await popup.reload({ waitUntil: "domcontentloaded" });
  await expect(popup.locator('[data-client="codex"]')).toContainText(
    "No recent observation",
  );
  expect(
    requests.slice(beforeReload).every(({ scope }) => scope === SECOND),
  ).toBe(true);
  await popup.getByRole("button", { name: "Return to dock" }).press("Enter");
  await expect.poll(() => popup.isClosed()).toBe(true);
  await expect(dock.locator("[data-scope]")).toHaveText(SECOND);
  await expect(dock.getByRole("button", { name: "Minimize" })).toBeFocused();
  await page.keyboard.press("Escape");
  await expect(dock).toBeHidden();
  await expect(launch).toBeFocused();

  await launch.press("Enter");
  const [reloadPopup] = await Promise.all([
    page.waitForEvent("popup"),
    dock.getByRole("button", { name: "Detach" }).click(),
  ]);
  await expect(reloadPopup.locator("[data-scope]")).toHaveText(SECOND);
  await page.reload({ waitUntil: "domcontentloaded" });
  await expect(dock).toBeHidden();
  await reloadPopup
    .getByRole("button", { name: "Return to dock" })
    .press("Enter");
  await expect.poll(() => reloadPopup.isClosed()).toBe(true);
  await expect(dock.locator("[data-scope]")).toHaveText(SECOND);
  expect(errors).toEqual([]);
});

test("keeps short-window controls reachable and rejects foreign feed data", async ({
  page,
  context,
}, testInfo) => {
  await fixture(context, { foreign: true });
  await page.setViewportSize({ width: 310, height: 132 });
  await page.goto(ORIGIN + "/?dir=" + encodeURIComponent(FIRST), {
    waitUntil: "domcontentloaded",
  });
  const launch = page.getByRole("button", { name: "Mini companion" });
  await launch.press("Enter");
  const dock = page.locator("#mini-companion-dock");
  await expect(
    dock.getByText("Could not read hook observations for this project."),
  ).toBeAttached();
  await expect(dock.getByText("Context ready")).toHaveCount(0);
  const box = await dock.boundingBox();
  expect(box.x).toBeGreaterThanOrEqual(0);
  expect(box.y).toBeGreaterThanOrEqual(0);
  expect(box.x + box.width).toBeLessThanOrEqual(310);
  expect(box.y + box.height).toBeLessThanOrEqual(132);
  await page.mouse.move(box.x + 20, box.y + 65);
  await page.mouse.wheel(0, 160);
  await expect
    .poll(() => dock.evaluate((element) => element.scrollTop))
    .toBeGreaterThan(0);
  await dock.getByRole("button", { name: "Minimize" }).press("Space");
  await expect(dock.getByRole("button", { name: "Restore" })).toBeInViewport();
  await dock.getByRole("button", { name: "Restore" }).press("Space");
  await dock
    .getByText("Could not read hook observations for this project.")
    .scrollIntoViewIfNeeded();
  await dock.screenshot({
    path: testInfo.outputPath("companion-short-window.png"),
  });
});

test("the mini shows an interrupted local fixture and reopens the scoped station", async ({
  page,
  context,
}, testInfo) => {
  const requests = await fixture(context, { recovery: true });
  const errors = [];
  context.on("page", (window) =>
    window.on("pageerror", (error) => errors.push(error.message)),
  );
  await page.setViewportSize({ width: 1024, height: 480 });
  await page.goto(ORIGIN + "/?dir=" + encodeURIComponent(FIRST));
  await page.getByRole("button", { name: "Mini companion" }).click();
  const dock = page.locator("#mini-companion-dock");
  const row = dock.getByRole("region", {
    name: "Liaison Station",
    exact: true,
  });
  await expect(row).toContainText("Check interrupted work");
  await expect(row).toContainText("needs your attention");
  await expect(row).toContainText("stop unconfirmed");
  await page.screenshot({
    path: testInfo.outputPath("mini-recovery-docked.png"),
  });
  const popupOpened = page.waitForEvent("popup");
  await dock.getByRole("button", { name: "Detach" }).click();
  const popup = await popupOpened;
  await popup.getByRole("button", { name: "Review in station" }).click();
  const station = popup.getByRole("dialog", { name: "Liaison station" });
  await expect(station).toContainText(FIRST);
  await expect(station).toContainText("Check local recovery");
  const reconcile = station.getByRole("button", {
    name: "Check interrupted work",
  });
  await reconcile.scrollIntoViewIfNeeded();
  await expect(reconcile).toBeInViewport();
  await popup.screenshot({
    path: testInfo.outputPath("station-recovery-control.png"),
  });
  await reconcile.click();
  await expect
    .poll(() => requests)
    .toContainEqual({
      operation: "control",
      action: "reconcile",
      objective_id: "obj-local-recovery",
      repo_scope: FIRST,
    });
  expect(errors).toEqual([]);
});

test("displays live Engine & Brain telemetry strip and preserves 2m-24h hook observations", async ({
  page,
  context,
}) => {
  const tenMinutesAgo = new Date(Date.now() - 10 * 60 * 1000).toISOString();
  await fixture(context, {
    observationsByScope: {
      [FIRST]: [],
      [SECOND]: [],
    },
    livePulseByScope: {
      [FIRST]: {
        success: true,
        repo_scope: FIRST,
        verdict: "WORKING",
        verdict_label: "WORKING",
        gates: {
          engine: {
            status: "ok",
            protocol_responsive: true,
            native_version: "1.11.2",
            elapsed_ms: 514.8,
            active_episodes: 8,
            archived_episodes: 30,
            hela_nodes: 2296,
            hela_edges: 11162,
          },
          clients: {
            status: "ok",
            aligned_runtime_root:
              "/home/developer/workspace-shield/runtime/releases/anisguard-v3.3.4-20261130",
            distinct_runtimes: [
              "/home/developer/workspace-shield/runtime/releases/anisguard-v3.3.4-20261130",
            ],
            recovery_clients: [],
          },
          runtime: {
            status: "ok",
            manifest_checked: true,
            manifest_hashes_verified: true,
            uses_recovery_path: false,
          },
          hook: {
            status: "ok",
            clients: [
              {
                client: "antigravity",
                status: "context_ready",
                observed_at: tenMinutesAgo,
                context_bytes: 5791,
                context_limit_bytes: 10240,
              },
            ],
          },
        },
      },
      [SECOND]: {
        success: true,
        repo_scope: "/foreign-pulse",
        verdict: "WORKING",
        gates: {
          engine: {
            protocol_responsive: true,
            elapsed_ms: 99,
            active_episodes: 99,
            hela_nodes: 999,
            hela_edges: 999,
          },
        },
      },
    },
  });
  const errors = [];
  page.on("pageerror", (error) => errors.push(error.message));
  await page.goto(ORIGIN + "/?dir=" + encodeURIComponent(FIRST), {
    waitUntil: "domcontentloaded",
  });
  await page.getByRole("button", { name: "Mini companion" }).click();
  const dock = page.locator("#mini-companion-dock");
  const telemetry = dock.locator("[data-telemetry]");
  await expect(telemetry).toHaveAttribute("data-state", "ready");
  await expect(telemetry.locator("[data-telemetry-status]")).toHaveText(
    "Verified live",
  );
  await expect(telemetry.locator('[data-metric="latency"]')).toHaveText(
    "515 ms · v1.11.2",
  );
  await expect(telemetry.locator('[data-metric="episodes"]')).toHaveText(
    "8 active / 30 arch",
  );
  await expect(telemetry.locator('[data-metric="hela"]')).toHaveText(
    "2,296 nodes · 11,162 edges",
  );
  await expect(telemetry.locator('[data-metric="runtime"]')).toHaveText(
    "anisguard-v3.3.4-20261130",
  );
  await expect(dock.locator('[data-client="antigravity"]')).toHaveAttribute(
    "data-state",
    "stale_observed",
  );
  await expect(dock.locator('[data-client="antigravity"]')).toContainText(
    "Last seen 10m ago · Context ready",
  );
  await expect(dock.locator('[data-client="antigravity"]')).toContainText(
    "5,791 / 10,240 bytes",
  );

  const [popup] = await Promise.all([
    page.waitForEvent("popup"),
    dock.getByRole("button", { name: "Detach" }).click(),
  ]);
  await expect(popup.locator('[data-metric="latency"]')).toHaveText(
    "515 ms · v1.11.2",
  );
  await expect(popup.locator('[data-metric="runtime"]')).toHaveText(
    "anisguard-v3.3.4-20261130",
  );

  await page.locator("#active-project-select").selectOption(SECOND);
  await expect(popup.locator("[data-telemetry-status]")).toHaveText(
    "Unavailable",
  );
  await expect(popup.locator('[data-metric="episodes"]')).toHaveText("—");
  expect(errors).toEqual([]);
});
