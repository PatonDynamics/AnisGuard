import { expect, test } from "@playwright/test";
import http from "node:http";
import fs from "node:fs";
import path from "node:path";
import { URL } from "node:url";

const UI_ROOT = path.join(process.cwd(), "ui");
const mime = {
  ".html": "text/html; charset=utf-8",
  ".js": "text/javascript; charset=utf-8",
  ".css": "text/css; charset=utf-8",
  ".png": "image/png",
};

function startStaticServer() {
  const server = http.createServer((request, response) => {
    const url = new URL(request.url, "http://localhost");
    let relative = decodeURIComponent(
      url.pathname === "/" ? "/index.html" : url.pathname,
    );
    const filename = path.resolve(UI_ROOT, `.${relative}`);
    if (!filename.startsWith(`${UI_ROOT}${path.sep}`)) {
      response.writeHead(403).end();
      return;
    }
    if (url.pathname.startsWith("/api/")) {
      response.writeHead(404, { "content-type": "application/json" });
      response.end(
        JSON.stringify({
          success: false,
          error: "Unhandled test-only API route",
        }),
      );
      return;
    }
    try {
      const bytes = fs.readFileSync(filename);
      response.writeHead(200, {
        "content-type":
          mime[path.extname(filename)] || "application/octet-stream",
      });
      response.end(bytes);
    } catch {
      response.writeHead(404).end();
    }
  });
  return new Promise((resolve, reject) => {
    server.once("error", reject);
    server.listen(0, "127.0.0.1", () => {
      const { port } = server.address();
      resolve({ server, url: `http://127.0.0.1:${port}` });
    });
  });
}

test("Repository Library reviews database restore and reversal for the active project", async ({
  page,
}) => {
  test.setTimeout(120_000);
  const { server, url } = await startStaticServer();
  const scope = "/test/library";
  const otherScope = "/test/other-library";
  const buildOperation = "rebuild_repository_library_database";
  const restoreOperation = "restore_repository_library_database";
  const oldHash = "a".repeat(64);
  const newHash = "b".repeat(64);
  const buildReceipt = {
    receipt_id: "build-receipt",
    operation: buildOperation,
    created_at: "2026-11-14T00:00:00Z",
    preimage_sha256: oldHash,
    postimage_sha256: newHash,
    format: "zstd",
    bytes: 1200,
  };
  const restoreReceipt = {
    ...buildReceipt,
    receipt_id: "restore-receipt",
    operation: restoreOperation,
    preimage_sha256: newHash,
    postimage_sha256: oldHash,
    format: "sqlite",
    bytes: 4096,
  };
  const backups = [buildReceipt];
  const previews = [];
  const applies = [];
  const pageErrors = [];
  let mode = "manual";
  let liveHash = newHash;
  let queryIsTemporary = true;
  let wrongPreviewScope = true;
  let holdPreview = false;
  let releasePreview;
  const heldPreview = new Promise((resolve) => {
    releasePreview = resolve;
  });

  page.on("pageerror", (error) => pageErrors.push(error.message));
  await page.route("https://fonts.googleapis.com/**", (route) => route.abort());
  await page.route("https://fonts.gstatic.com/**", (route) => route.abort());
  await page.route("**/api/repository-library**", async (route) => {
    const request = route.request();
    const endpoint = new URL(request.url());
    const dir = endpoint.searchParams.get("dir");
    if (endpoint.pathname === "/api/repository-library") {
      return route.fulfill({
        json: {
          repo_scope: dir,
          effective_mode: mode,
          supported: true,
          core_available: true,
          actions: {
            can_query: mode !== "off",
            can_list_database_backups: true,
            can_restore_database: mode !== "off",
          },
        },
      });
    }
    if (endpoint.pathname.endsWith("/query")) {
      expect(request.method()).toBe("POST");
      expect(request.postDataJSON().dir).toBe(scope);
      return route.fulfill({
        json: {
          success: true,
          result: {
            packet_id: "query-packet",
            items: [{ path: "src/file.py", sha256: oldHash }],
            ...(queryIsTemporary && {
              side_effects: { packet_lineage_persisted: false },
            }),
          },
        },
      });
    }
    if (endpoint.pathname.endsWith("/database-backups")) {
      expect(request.method()).toBe("GET");
      return route.fulfill({
        json: {
          success: true,
          repo_scope: dir,
          backups,
          pending: [
            {
              receipt_id: "interrupted-restore",
              operation: restoreOperation,
              status: "ready_to_publish",
              source_receipt_id: buildReceipt.receipt_id,
            },
          ],
          unavailable: [
            { receipt_id: "first-build", reason: "No previous database" },
          ],
          budget: {
            stored_bytes: 4096,
            max_bytes: 2147483648,
            snapshot_count: 1,
            max_snapshots: 64,
          },
        },
      });
    }
    if (endpoint.pathname.endsWith("/database-restore/preview")) {
      expect(request.method()).toBe("POST");
      const body = request.postDataJSON();
      const selected = backups.find(
        ({ receipt_id }) => receipt_id === body.receipt_id,
      );
      expect(body).toEqual({ dir, receipt_id: selected.receipt_id });
      const preview = {
        repo_scope: wrongPreviewScope ? otherScope : dir,
        receipt_id: selected.receipt_id,
        preview_id: String(previews.length + 1).repeat(64),
        source_kind:
          selected.operation === restoreOperation ? "restore" : "build",
        format: selected.format,
        live_sha256: liveHash,
        preimage_sha256: selected.preimage_sha256,
        postimage_sha256: selected.postimage_sha256,
        source_bytes: 4096,
        destination: ".agents/library/repository.sqlite3",
      };
      wrongPreviewScope = false;
      previews.push(preview);
      if (holdPreview) await heldPreview;
      return route.fulfill({ json: { success: true, preview } });
    }
    if (endpoint.pathname.endsWith("/database-restore/apply")) {
      expect(request.method()).toBe("POST");
      const body = request.postDataJSON();
      const preview = previews.at(-1);
      expect(body).toEqual({
        dir: scope,
        preview,
        preview_ack: preview.preview_id,
      });
      expect(dir).toBe(scope);
      applies.push(body);
      liveHash = preview.preimage_sha256;
      if (applies.length === 1) backups.unshift(restoreReceipt);
      return route.fulfill({
        json: {
          success: true,
          result: {
            repo_scope: scope,
            status: "applied",
            receipt_id:
              applies.length === 1
                ? restoreReceipt.receipt_id
                : "reversal-receipt",
            receipt_path: ".agents/library/restore.receipt.json",
            preimage_sha256: preview.live_sha256,
            postimage_sha256: liveHash,
          },
        },
      });
    }
    return route.fallback();
  });

  try {
    await page.goto(`${url}/?dir=${encodeURIComponent(scope)}`);
    await page.locator("#card-repo-tools .feature-card-header").click();
    await page.getByRole("button", { name: "OPEN REPOSITORY LIBRARY" }).click();
    await expect(page.locator("#repository-library-status")).toContainText(
      `Status read for ${scope}`,
    );
    await page
      .getByText("Advanced library maintenance & backups", { exact: true })
      .click();
    const panel = page.locator("#repository-library-database-recovery");
    await panel.locator("summary").click();
    const picker = panel.getByLabel("Database backup or restore receipt");
    const blocked = panel.getByRole("list", {
      name: "Pending and unavailable backups",
    });
    await expect(blocked).toContainText("Recovery only · interrupted-restore");
    await expect(blocked).toContainText(
      "Preview original receipt build-receipt to resume",
    );
    await expect(blocked).toContainText("Unavailable · first-build");
    await expect(picker.locator("option")).toHaveCount(2);
    const preview = panel.getByRole("button", {
      name: "PREVIEW DATABASE RESTORE",
    });
    const apply = panel.getByRole("button", {
      name: "RESTORE DATABASE",
      exact: true,
    });
    const ack = panel.getByRole("checkbox");
    const previewDetails = panel.locator(
      "#repository-library-database-restore-preview",
    );
    const message = panel.locator(
      "#repository-library-database-restore-message",
    );
    await expect(preview).toBeDisabled();
    await picker.selectOption(buildReceipt.receipt_id);
    await preview.click();
    await expect(message).toContainText("preview does not match");
    await expect(ack).toBeHidden();
    await expect(apply).toBeDisabled();
    await preview.click();
    await expect(previewDetails).toContainText(
      ".agents/library/repository.sqlite3",
    );
    await expect(previewDetails).toContainText(oldHash);
    await expect(previewDetails).toContainText(newHash);
    await expect(previewDetails).toContainText("zstd");
    await expect(previewDetails).toContainText(previews.at(-1).preview_id);
    await expect(apply).toBeDisabled();
    await ack.check();
    const restored = page.waitForResponse((response) =>
      response
        .url()
        .endsWith(`/database-restore/apply?dir=${encodeURIComponent(scope)}`),
    );
    await apply.click();
    expect((await restored).ok()).toBe(true);
    const receiptDetails = panel.locator(
      "#repository-library-database-restore-result",
    );
    await expect(receiptDetails).toContainText(restoreReceipt.receipt_id);
    await expect(message).toHaveText("Database backup restored.");
    await expect(picker.locator("option")).toHaveCount(3);
    await picker.selectOption(restoreReceipt.receipt_id);
    const previewReversal = panel.getByRole("button", {
      name: "PREVIEW REVERSAL",
    });
    const applyReversal = panel.getByRole("button", {
      name: "REVERSE DATABASE RESTORE",
    });
    await previewReversal.click();
    await expect(previewDetails).toContainText("Reverse database restore");
    await expect(applyReversal).toBeDisabled();
    await ack.check();
    const reversed = page.waitForResponse((response) =>
      response
        .url()
        .endsWith(`/database-restore/apply?dir=${encodeURIComponent(scope)}`),
    );
    await applyReversal.click();
    expect((await reversed).ok()).toBe(true);
    await expect(receiptDetails).toContainText("reversal-receipt");
    await expect(message).toHaveText("Database restore reversed.");
    await expect(page.locator("#repository-library-query-message")).toHaveText(
      "Run a fresh query for the restored database.",
    );

    await page.locator("#repository-library-query-text").fill("test query");
    const search = page.getByRole("button", { name: "SEARCH", exact: true });
    await search.click();
    await expect(
      page.locator("#repository-library-query-message"),
    ).toContainText("This page is temporary. Recording use is unavailable.");
    const useChoice = page.getByRole("checkbox", { name: "I used this" });
    const recordUse = page.getByRole("button", {
      name: "Mark selected as helpful",
    });
    await expect(useChoice).toBeDisabled();
    await expect(recordUse).toBeDisabled();
    queryIsTemporary = false;
    await search.click();
    await expect(useChoice).toBeEnabled();
    await useChoice.check();
    await expect(recordUse).toBeEnabled();

    await picker.selectOption(buildReceipt.receipt_id);
    holdPreview = true;
    const sent = page.waitForRequest((request) =>
      request.url().includes("/database-restore/preview"),
    );
    await preview.click();
    await sent;
    await expect.poll(() => previews.length).toBe(4);
    const projectSelect = page.locator("#active-project-select");
    await projectSelect.evaluate((select, project) => {
      select.add(new window.Option("Other project", project));
    }, otherScope);
    await projectSelect.selectOption(otherScope);
    await expect(page.locator("#repository-library-status")).toContainText(
      `Status read for ${otherScope}`,
    );
    await expect(picker.locator("option")).toHaveCount(3);
    await picker.selectOption(buildReceipt.receipt_id);
    const delivered = page.waitForResponse((response) =>
      response.url().includes("/database-restore/preview"),
    );
    releasePreview();
    await (await delivered).finished();
    await page.evaluate(
      () => new Promise((resolve) => window.requestAnimationFrame(resolve)),
    );
    await expect(previewDetails).toBeEmpty();
    await expect(apply).toBeDisabled();
    expect(applies).toHaveLength(2);

    mode = "off";
    await page.locator("#repository-library-refresh").click();
    await expect(blocked).toContainText("interrupted-restore");
    await picker.selectOption(buildReceipt.receipt_id);
    await expect(preview).toBeDisabled();
    await expect(apply).toBeDisabled();
    await expect(
      panel.getByRole("button", { name: "REFRESH BACKUPS" }),
    ).toBeEnabled();
    expect(pageErrors).toEqual([]);
  } finally {
    releasePreview();
    await new Promise((resolve, reject) =>
      server.close((error) => (error ? reject(error) : resolve())),
    );
  }
});

async function readThemeParity(page) {
  return page.evaluate(() => {
    const color = (selector, property) =>
      getComputedStyle(document.querySelector(selector))[property];
    const status = document.querySelector("#repository-library-query-message");
    const originalState = status.dataset.state;
    const backendReference = document.createElement("span");
    backendReference.className = "feature-card-status status-backend";
    const warningReference = document.createElement("span");
    warningReference.className = "feature-card-status status-warning";
    const cyanReference = document.createElement("span");
    cyanReference.style.color = "var(--cyan)";
    const accentBackgroundReference = document.createElement("span");
    accentBackgroundReference.style.backgroundColor = "var(--accent-soft)";
    document.body.append(
      backendReference,
      warningReference,
      cyanReference,
      accentBackgroundReference,
    );
    const states = {};
    for (const [state, name] of [
      ["ok", "success"],
      ["warning", "warning"],
      ["error", "error"],
    ]) {
      status.dataset.state = state;
      states[name] = getComputedStyle(status).color;
    }
    status.dataset.state = "working";
    states.working = getComputedStyle(status).color;
    const references = {
      success: color(".feature-card-status.status-active", "color"),
      successBackground: getComputedStyle(accentBackgroundReference)
        .backgroundColor,
      warning: getComputedStyle(warningReference).color,
      error: getComputedStyle(backendReference).color,
      working: getComputedStyle(cyanReference).color,
    };
    status.dataset.state = originalState;
    backendReference.remove();
    warningReference.remove();
    cyanReference.remove();
    accentBackgroundReference.remove();
    return {
      pageBackground: color("body", "backgroundColor"),
      panelBackground: color("#repository-library-panel", "backgroundColor"),
      consoleBackground: color(".hardware-console", "backgroundColor"),
      fieldBackground: color(
        "#repository-library-panel .rl-field",
        "backgroundColor",
      ),
      featureCardBackground: color("#card-repo-tools", "backgroundColor"),
      primaryBackground: color(
        "#repository-library-panel .rl-primary",
        "backgroundColor",
      ),
      mapControlBackground: color(
        "#repository-library-open",
        "backgroundColor",
      ),
      primaryColor: color("#repository-library-panel .rl-primary", "color"),
      mapControlColor: color("#repository-library-open", "color"),
      states,
      references,
      tokens: Object.fromEntries(
        [
          "--bg-0",
          "--bg-1",
          "--page-bg",
          "--glass-bg",
          "--glass-soft",
          "--glass-sink",
          "--glass-brd",
          "--glass-hi",
          "--accent",
          "--accent-dim",
          "--accent-soft",
          "--accent-glow",
          "--cyan",
          "--cyan-soft",
          "--amber",
          "--amber-soft",
          "--red",
          "--red-soft",
          "--text-1",
          "--text-2",
          "--text-3",
        ].map((name) => [
          name,
          getComputedStyle(document.documentElement)
            .getPropertyValue(name)
            .trim(),
        ]),
      ),
    };
  });
}

async function readLearningLabThemeParity(page) {
  return page.evaluate(() => {
    const color = (selector, property) =>
      getComputedStyle(document.querySelector(selector))[property];
    const notice = document.querySelector("#notice");
    const hadError = notice.classList.contains("error");
    notice.classList.add("error");
    const panel = document.querySelector(".panel");
    const bounds = panel.getBoundingClientRect();
    const result = {
      pageBackground: color("body", "backgroundColor"),
      panelBackgroundImage: color(".panel", "backgroundImage"),
      fieldBackground: color(".metrics > div", "backgroundColor"),
      inputBackground: color("textarea", "backgroundColor"),
      primaryBackground: color("button.primary", "backgroundColor"),
      primaryColor: color("button.primary", "color"),
      errorColor: color("#notice", "color"),
      accentColor: color(".accent", "color"),
      cyanColor: color(".eyebrow", "color"),
      borderColor: color(".panel", "borderTopColor"),
      layout: { width: bounds.width, height: bounds.height },
      tokens: Object.fromEntries(
        [
          "--bg-0",
          "--bg-1",
          "--page-bg",
          "--glass-bg",
          "--glass-soft",
          "--glass-sink",
          "--glass-brd",
          "--glass-hi",
          "--accent",
          "--accent-dim",
          "--accent-soft",
          "--accent-glow",
          "--cyan",
          "--cyan-soft",
          "--amber",
          "--amber-soft",
          "--red",
          "--red-soft",
          "--text-1",
          "--text-2",
          "--text-3",
        ].map((name) => [
          name,
          getComputedStyle(document.documentElement)
            .getPropertyValue(name)
            .trim(),
        ]),
      ),
    };
    notice.classList.toggle("error", hadError);
    return result;
  });
}

test("Repository Library uses scoped API results, bounded paging and reviewed receipts", async ({
  page,
}) => {
  test.setTimeout(120_000);
  // Response keys and empty-graph states mirror the latest bounded core output
  // preserved in core-api-shapes-current.json. Non-zero omission values and
  // the positive graph_member dossier below exercise bound/rendering branches
  // separately; they are explicit test-only values, not production evidence.
  const { server, url } = await startStaticServer();
  const calls = [];
  let queryCount = 0;
  const usageBodies = [];
  let repoMode = "manual";
  page.on("pageerror", (error) => calls.push({ pageerror: error.message }));
  await page.route("https://fonts.googleapis.com/**", (route) => route.abort());
  await page.route("https://fonts.gstatic.com/**", (route) => route.abort());
  await page.route("**/api/repository-library**", async (route) => {
    const request = route.request();
    const requestUrl = new URL(request.url());
    const pathname = requestUrl.pathname;
    const method = request.method();
    let payload;
    if (pathname === "/api/repository-library" && method === "GET") {
      payload = {
        success: true,
        status: {
          global_mode: "manual",
          repo_mode: repoMode,
          effective_mode: repoMode,
          mode_source: "same value at both scopes",
          actions: {
            can_query: repoMode !== "off",
            can_dossier: repoMode !== "off",
            can_preview_build: repoMode !== "off",
            can_apply_build: repoMode !== "off",
            can_configure: true,
          },
          repo_scope: "/test/library",
          status: "partial",
          database_state: "recognized",
          library_path: ".agents/library/repository.sqlite3",
          current_build_id: "fixture-build-only",
          built_at: "fixture timestamp",
          source_count: 6,
          markdown_count: 1,
          graph: {
            state: "not_analyzed",
            freshness: "not_analyzed",
            graph_id: null,
            edge_count: 0,
            derived_count: 0,
            unknown_reason: "graph_not_analyzed_not_analyzed",
          },
          freshness: "unknown",
          inventory_fingerprint: "fixture-fingerprint",
          skipped: { dependency_or_environment: 1, generated_file: 1 },
        },
      };
    } else if (pathname.endsWith("/query") && method === "POST") {
      const body = request.postDataJSON();
      calls.push({ method, pathname, body });
      queryCount += 1;
      if (queryCount === 1) {
        payload = {
          success: true,
          status: "ready",
          packet_id: "fixture-budget-packet",
          active_path: null,
          dependency_manifest: {
            incoming_edge_count: 0,
            outgoing_edge_count: 0,
            static_edge_count: 0,
            candidate_edge_count: 0,
            eligible_path_count: 1,
            page_paths: [],
            unknown_reason: null,
            expansion_basis: "lexical",
          },
          total_eligible: 1,
          normal_limit: 5,
          effective_limit: 5,
          offset: 0,
          next_offset: 0,
          omitted_count: 1,
          max_bytes: body.max_bytes,
          freshness: "current",
          boundary_labels: [
            "static_edges_are_not_runtime_use",
            "packet_delivery_is_not_actual_use",
            "source_documents_are_not_memory_tiers",
          ],
          side_effects: {
            packet_lineage_persisted: true,
            query_text_persisted: false,
            storage: ".agents/library/repository.sqlite3",
          },
          items: [],
        };
      } else {
        const paths =
          body.offset === 0
            ? [
                "docs/decision.md",
                "src/module_0.py",
                "src/module_1.py",
                "src/module_2.py",
                "src/module_3.py",
              ]
            : ["src/module_4.py", "src/module_5.py"];
        payload = {
          success: true,
          status: "ready",
          packet_id: `fixture-packet-${queryCount}`,
          active_path: null,
          dependency_manifest: {
            incoming_edge_count: 0,
            outgoing_edge_count: 0,
            static_edge_count: 0,
            candidate_edge_count: 0,
            eligible_path_count: 7,
            page_paths: paths,
            unknown_reason: null,
            expansion_basis: "lexical",
          },
          total_eligible: 7,
          normal_limit: 5,
          effective_limit: 5,
          offset: body.offset,
          next_offset: body.offset === 0 ? 5 : null,
          omitted_count: body.offset === 0 ? 2 : 0,
          max_bytes: body.max_bytes,
          freshness: "current",
          boundary_labels: [
            "static_edges_are_not_runtime_use",
            "packet_delivery_is_not_actual_use",
            "source_documents_are_not_memory_tiers",
          ],
          side_effects: {
            packet_lineage_persisted: true,
            query_text_persisted: false,
            storage: ".agents/library/repository.sqlite3",
          },
          items: paths.map((path) => ({
            path,
            sha256:
              path === "src/module_0.py"
                ? "e".repeat(64)
                : path === "src/module_1.py"
                  ? "a".repeat(64)
                  : "f".repeat(64),
            kind: path.endsWith(".md") ? "markdown" : "source",
            content_state: "stored",
            summary: path.endsWith(".md")
              ? "Headings: Semantic query decision · Opening text: The query interface is documented."
              : "Source file; static graph structure is unknown because no current Source Lens graph is available.",
            source_locators: path.endsWith(".md")
              ? [
                  {
                    end_line: 1,
                    kind: "heading",
                    line: 1,
                    path,
                    sha256: "f".repeat(64),
                    text: "Semantic query decision",
                  },
                ]
              : [],
            module: null,
            graph_member: false,
            relation_evidence: [],
            relation_evidence_omitted_count: 0,
            derived_packets: [],
            derived_packet_total: 0,
            derived_packet_omitted_count: 0,
            derived_packet_coverage: {
              state: "unknown",
              reason: "no_bound_packet_for_path",
              engine_pins: [],
              application_status: "unknown",
              application_engine: null,
              application_pin: null,
            },
            application_analysis: null,
            document_classification: path.endsWith(".md")
              ? {
                  role: "current",
                  currentness: "current",
                  register_line: 42,
                  register_path: "docs/ANISGUARD_DOCUMENT_REGISTER.md",
                  register_sha256: "a".repeat(64),
                  boundary:
                    "document_classification_only_not_task_or_instruction_authority",
                }
              : null,
            historical_packet_evidence: {
              items: [],
              total: 0,
              omitted_count: 0,
            },
            evidence_boundary:
              "source_or_static_packet_evidence; not proof of runtime behavior",
          })),
        };
      }
    } else if (pathname.endsWith("/dossier") && method === "GET") {
      const dossierPath = requestUrl.searchParams.get("path");
      const graphMember = dossierPath === "src/module_0.py";
      payload = {
        graph_member: graphMember,
        repo_scope: "/test/library",
        path: dossierPath,
        kind: graphMember ? "source" : "markdown",
        sha256: graphMember ? "e".repeat(64) : "f".repeat(64),
        bytes: 80,
        content_state: "stored",
        summary:
          "Headings: Semantic query decision · Opening text: The query interface is documented.",
        source_locators: graphMember
          ? [
              {
                path: dossierPath,
                sha256: "e".repeat(64),
                line: 12,
                end_line: 18,
                kind: "function",
              },
            ]
          : [
              {
                end_line: 1,
                kind: "heading",
                line: 1,
                path: dossierPath,
                sha256: "f".repeat(64),
                text: "Semantic query decision",
              },
            ],
        source_locators_omitted_count: 0,
        source_excerpts: [
          {
            path: dossierPath,
            sha256: graphMember ? "e".repeat(64) : "f".repeat(64),
            line: graphMember ? 12 : 1,
            end_line: graphMember ? 14 : 1,
            kind: graphMember ? "bounded_opening_excerpt" : "heading",
            text: graphMember
              ? "def render():\n    return 7\n"
              : "<img src=x onerror=window.fixtureInjected=true>",
            truncated: false,
          },
        ],
        excerpted_source_bytes: graphMember ? 27 : 49,
        omitted_source_bytes: graphMember ? 0 : 12,
        omitted_source_lines: graphMember ? 0 : 1,
        document_classification: graphMember
          ? null
          : {
              role: "current",
              currentness: "current",
              register_line: 42,
              register_path: "docs/ANISGUARD_DOCUMENT_REGISTER.md",
              register_sha256: "a".repeat(64),
              boundary:
                "document_classification_only_not_task_or_instruction_authority",
            },
        module: null,
        relations: graphMember
          ? {
              incoming: [
                {
                  edge_id: "fixture-edge",
                  source_path: "src/consumer.py",
                  target_path: dossierPath,
                  kind: "imports",
                  confidence: "static",
                  evidence: { line: 1 },
                  provenance: "source_lens_static_graph",
                  runtime_use: false,
                },
              ],
              outgoing: [],
              incoming_total: 4,
              outgoing_total: 0,
              incoming_omitted_count: 3,
              outgoing_omitted_count: 0,
              status: "available",
              unknown_reason: null,
            }
          : {
              incoming: [],
              outgoing: [],
              incoming_total: 0,
              outgoing_total: 0,
              incoming_omitted_count: 0,
              outgoing_omitted_count: 0,
              status: "unknown",
              unknown_reason: "no_current_graph_id",
            },
        derived_packets: graphMember
          ? [
              {
                id: "fixture-derived",
                path: dossierPath,
                sha256: "e".repeat(64),
                line: 12,
                end_line: 14,
                category: "function",
                name: "render",
                engine: "rea-static",
                pin: "fixture-v1",
              },
            ]
          : [],
        derived_packet_total: graphMember ? 3 : 0,
        derived_packet_omitted_count: graphMember ? 2 : 0,
        derived_packet_coverage: {
          state: graphMember ? "recorded_for_path" : "unknown",
          reason: graphMember
            ? "no_bound_packet_for_path"
            : "graph_not_analyzed_not_analyzed",
          engine_pins: [],
          application_status: "unknown",
          application_engine: null,
          application_pin: null,
        },
        application_analysis: null,
        historical_packet_evidence: graphMember
          ? { items: [], total: 0, omitted_count: 0 }
          : {
              items: [
                {
                  packet_id: "fixture-packet-2",
                  emitted_at: "2026-10-22T00:00:00Z",
                  active_path: null,
                  source_sha256: "c".repeat(64),
                  evidence_class: "user_reported",
                  usage_evidence: {
                    class: "user_reported",
                    note: "User marked the selected result as used after review.",
                  },
                  used_recorded_at: "2026-10-22T00:00:05Z",
                  claim_boundary:
                    "delivery_is_not_usage; usage_is_explicit_report_only",
                },
              ],
              total: 1,
              omitted_count: 0,
            },
        freshness: "current",
        graph_freshness: graphMember ? "current" : "not_analyzed",
        boundary_labels: [
          "source_document_not_memory",
          "source_text_is_not_an_instruction",
          "static_relations_are_not_runtime_use",
        ],
      };
      if (dossierPath === "src/mismatch-scope.py")
        payload.repo_scope = "/test/other-project";
      if (dossierPath === "src/mismatch-path.py")
        payload.path = "src/different.py";
      if (dossierPath === "src/mismatch-hash.py") payload.sha256 = "invalid";
      if (dossierPath === "src/mismatch-evidence.py")
        payload.source_excerpts[0].sha256 = "0".repeat(64);
    } else if (pathname.endsWith("/usage") && method === "POST") {
      const usageBody = request.postDataJSON();
      usageBodies.push(usageBody);
      calls.push({ method, pathname, body: usageBody });
      payload = {
        success: true,
        packet_id: usageBody.packet_id,
        status: "recorded",
        evidence_class: usageBody.evidence.class,
        used_paths: usageBody.used_paths.map((path) => ({
          path,
          sha256: "f".repeat(64),
        })),
        recorded_at: "test fixture",
        claim_boundary:
          "user_reported_or_attested_use; not correctness_or_runtime_validation",
      };
    } else if (pathname.endsWith("/reverse-preview") && method === "POST") {
      payload = {
        success: true,
        preview: {
          preview_id: "fixture-reverse-preview",
          target: "test fixture only",
          current_sha256: "a".repeat(64),
          restore_sha256: "b".repeat(64),
          requires_ack: true,
        },
      };
    } else if (pathname.endsWith("/reverse") && method === "POST") {
      const body = request.postDataJSON();
      calls.push({ method, pathname, body });
      expect(body.preview.preview_id).toBe("fixture-reverse-preview");
      expect(body.preview_ack).toBe("fixture-reverse-preview");
      repoMode = "manual";
      payload = {
        success: true,
        result: {
          repo_mode: "manual",
          receipt_id: "fixture-reverse-receipt",
          receipt_path: ".test/receipts/reverse.json",
          config_sha256: "e".repeat(64),
        },
      };
    } else if (pathname.endsWith("/apply") && method === "POST") {
      const body = request.postDataJSON();
      calls.push({ method, pathname, body });
      expect(body.preview.preview_id).toBe("fixture-mode-preview");
      expect(body.preview_ack).toBe("fixture-mode-preview");
      repoMode = "off";
      payload = {
        success: true,
        result: {
          repo_mode: "off",
          receipt_id: "fixture-mode-receipt",
          receipt_path: ".test/receipts/mode.json",
          config_sha256: "f".repeat(64),
        },
      };
    } else if (pathname.endsWith("/preview") && method === "POST") {
      const isMode =
        pathname.endsWith("/global/preview") ||
        pathname.endsWith("/config/preview");
      payload = isMode
        ? {
            success: true,
            preview: {
              preview_id: "fixture-mode-preview",
              target: "test fixture only",
              before_mode: "manual",
              after_mode: "off",
              before_sha256: "a".repeat(64),
              after_sha256: "b".repeat(64),
              requires_ack: true,
            },
          }
        : {
            success: true,
            preview: {
              preview_id: "fixture-build-preview",
              action: "create",
              source_count: 6,
              markdown_count: 1,
              graph: {
                state: "not_analyzed",
                freshness: "not_analyzed",
                graph_id: null,
                edge_count: 0,
                derived_count: 0,
                unknown_reason: "graph_not_analyzed_not_analyzed",
              },
              relationship_count: 0,
              derived_packet_count: 0,
              application_analysis_count: 0,
              skipped: {
                dependency_or_environment: 1,
                generated_file: 1,
              },
              skip_examples: {
                dependency_or_environment: ["vendor"],
                generated_file: ["docs/ANISGUARD_MASTER_TODO.md"],
              },
              database: {
                state: "absent",
                bytes: 0,
                sha256: null,
              },
              inventory_fingerprint: "fixture-fingerprint",
              examples: [
                {
                  path: "docs/decision.md",
                  kind: "markdown",
                  sha256: "f".repeat(64),
                },
              ],
              requires_ack: true,
              side_effects: "none_preview_is_read_only",
            },
          };
    } else if (pathname.endsWith("/build") && method === "POST") {
      const body = request.postDataJSON();
      calls.push({ method, pathname, body });
      expect(body.preview).toMatchObject({
        preview_id: "fixture-build-preview",
      });
      expect(body.preview_ack).toBe("fixture-build-preview");
      payload = {
        success: true,
        result: {
          status: "applied",
          build_id: "fixture-build-result",
          receipt_id: "fixture-build-receipt",
          receipt_path: ".test/receipts/build.json",
          preimage_path: ".test/preimages/library.sqlite",
          database_sha256: "d".repeat(64),
          source_count: 6,
          markdown_count: 1,
          graph: {
            state: "not_analyzed",
            freshness: "not_analyzed",
            graph_id: null,
            edge_count: 0,
            derived_count: 0,
            unknown_reason: "graph_not_analyzed_not_analyzed",
          },
          skipped: {
            dependency_or_environment: 1,
            generated_file: 1,
          },
          side_effects: "database_atomically_published_and_receipt_written",
        },
      };
    } else {
      payload = {
        success: false,
        error: "Unhandled test-only repository-library API",
      };
    }
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify(payload),
    });
  });

  try {
    await page.goto(`${url}/?dir=${encodeURIComponent("/test/library")}`, {
      waitUntil: "domcontentloaded",
    });
    await page.locator("#card-repo-tools .feature-card-header").click();
    await page.getByRole("button", { name: "OPEN REPOSITORY LIBRARY" }).click();
    await expect(page.locator("#repository-library-status")).toContainText(
      "Status read for /test/library",
    );
    await expect(page.locator("#repository-library-status-grid")).toContainText(
      "6",
    );
    const defaultTheme = await readThemeParity(page);
    const labPage = await page.context().newPage();
    await labPage.route("**/learning-lab.js", (route) => route.abort());
    await labPage.setViewportSize({ width: 1366, height: 768 });
    await labPage.goto(`${url}/learning-lab.html`, {
      waitUntil: "domcontentloaded",
    });
    const defaultLabTheme = await readLearningLabThemeParity(labPage);
    expect(defaultTheme.panelBackground).toBe(defaultTheme.consoleBackground);
    expect(defaultTheme.fieldBackground).toBe(
      defaultTheme.featureCardBackground,
    );
    expect(defaultTheme.primaryBackground).toBe(
      defaultTheme.mapControlBackground,
    );
    expect(defaultTheme.primaryColor).toBe(defaultTheme.mapControlColor);
    expect(defaultTheme.states).toEqual({
      success: defaultTheme.references.success,
      warning: defaultTheme.references.warning,
      error: defaultTheme.references.error,
      working: defaultTheme.references.working,
    });
    expect(defaultLabTheme.pageBackground).toBe(defaultTheme.pageBackground);
    expect(defaultLabTheme.panelBackgroundImage).toContain(
      defaultTheme.tokens["--glass-soft"],
    );
    expect(defaultLabTheme.panelBackgroundImage).toContain(
      defaultTheme.tokens["--glass-bg"],
    );
    expect(defaultLabTheme.fieldBackground).toBe(
      defaultTheme.featureCardBackground,
    );
    expect(defaultLabTheme.inputBackground).toBe(
      await page
        .locator("#repository-library-query-text")
        .evaluate((node) => getComputedStyle(node).backgroundColor),
    );
    expect(defaultLabTheme.primaryBackground).toBe(
      defaultTheme.mapControlBackground,
    );
    expect(defaultLabTheme.primaryColor).toBe(defaultTheme.mapControlColor);
    expect(defaultLabTheme.errorColor).toBe(defaultTheme.references.error);
    expect(defaultLabTheme.accentColor).toBe(defaultTheme.references.success);
    expect(defaultLabTheme.cyanColor).toBe(defaultTheme.states.working);
    expect(defaultLabTheme.borderColor).toBe(
      await page
        .locator(".hardware-console")
        .evaluate((node) => getComputedStyle(node).borderTopColor),
    );
    expect(defaultLabTheme.tokens).toEqual(defaultTheme.tokens);

    const originalRootStyle = await page.evaluate(() =>
      document.documentElement.getAttribute("style"),
    );
    await page.evaluate(() => {
      const alternateTokens = {
        "--bg-0": "rgb(5, 9, 17)",
        "--bg-1": "rgb(9, 17, 31)",
        "--page-bg": "rgb(2, 4, 9)",
        "--glass-bg": "rgb(13, 25, 41)",
        "--glass-soft": "rgb(25, 40, 61)",
        "--glass-sink": "rgb(7, 16, 27)",
        "--glass-brd": "rgba(226, 235, 248, 0.22)",
        "--glass-hi": "rgba(245, 248, 255, 0.4)",
        "--accent": "#d39aff",
        "--accent-dim": "#9c61c5",
        "--accent-soft": "rgba(211, 154, 255, 0.2)",
        "--accent-glow": "rgba(211, 154, 255, 0.4)",
        "--cyan": "#77e5ff",
        "--cyan-soft": "rgba(119, 229, 255, 0.2)",
        "--amber": "#ffd166",
        "--amber-soft": "rgba(255, 209, 102, 0.2)",
        "--red": "#ff718b",
        "--red-soft": "rgba(255, 113, 139, 0.2)",
        "--text-1": "#f8f1ff",
        "--text-2": "#c8bdd8",
        "--text-3": "#90839f",
      };
      for (const [name, value] of Object.entries(alternateTokens))
        document.documentElement.style.setProperty(name, value);
    });
    await labPage.evaluate(() => {
      const alternateTokens = {
        "--bg-0": "rgb(5, 9, 17)",
        "--bg-1": "rgb(9, 17, 31)",
        "--page-bg": "rgb(2, 4, 9)",
        "--glass-bg": "rgb(13, 25, 41)",
        "--glass-soft": "rgb(25, 40, 61)",
        "--glass-sink": "rgb(7, 16, 27)",
        "--glass-brd": "rgba(226, 235, 248, 0.22)",
        "--glass-hi": "rgba(245, 248, 255, 0.4)",
        "--accent": "#d39aff",
        "--accent-dim": "#9c61c5",
        "--accent-soft": "rgba(211, 154, 255, 0.2)",
        "--accent-glow": "rgba(211, 154, 255, 0.4)",
        "--cyan": "#77e5ff",
        "--cyan-soft": "rgba(119, 229, 255, 0.2)",
        "--amber": "#ffd166",
        "--amber-soft": "rgba(255, 209, 102, 0.2)",
        "--red": "#ff718b",
        "--red-soft": "rgba(255, 113, 139, 0.2)",
        "--text-1": "#f8f1ff",
        "--text-2": "#c8bdd8",
        "--text-3": "#90839f",
      };
      for (const [name, value] of Object.entries(alternateTokens))
        document.documentElement.style.setProperty(name, value);
    });
    await page.addStyleTag({
      content:
        "*, *::before, *::after { transition: none !important; animation: none !important; }",
    });
    await labPage.addStyleTag({
      content:
        "*, *::before, *::after { transition: none !important; animation: none !important; }",
    });
    const alternateTheme = await readThemeParity(page);
    const alternateLabTheme = await readLearningLabThemeParity(labPage);
    expect(alternateTheme.panelBackground).toBe(
      alternateTheme.consoleBackground,
    );
    expect(alternateTheme.fieldBackground).toBe(
      alternateTheme.featureCardBackground,
    );
    expect(alternateTheme.primaryBackground).toBe(
      alternateTheme.references.successBackground,
    );
    expect(alternateTheme.primaryColor).toBe(alternateTheme.references.success);
    expect(alternateTheme.states).toEqual({
      success: alternateTheme.references.success,
      warning: alternateTheme.references.warning,
      error: alternateTheme.references.error,
      working: alternateTheme.references.working,
    });
    expect(alternateTheme.primaryColor).not.toBe(defaultTheme.primaryColor);
    expect(alternateLabTheme.pageBackground).toBe(
      alternateTheme.pageBackground,
    );
    expect(alternateLabTheme.panelBackgroundImage).toContain(
      alternateTheme.tokens["--glass-soft"],
    );
    expect(alternateLabTheme.panelBackgroundImage).toContain(
      alternateTheme.tokens["--glass-bg"],
    );
    expect(alternateLabTheme.fieldBackground).toBe(
      alternateTheme.featureCardBackground,
    );
    expect(alternateLabTheme.inputBackground).toBe(
      await page
        .locator("#repository-library-query-text")
        .evaluate((node) => getComputedStyle(node).backgroundColor),
    );
    expect(alternateLabTheme.primaryBackground).toBe(
      alternateTheme.references.successBackground,
    );
    expect(alternateLabTheme.primaryColor).toBe(
      alternateTheme.references.success,
    );
    expect(alternateLabTheme.errorColor).toBe(alternateTheme.references.error);
    expect(alternateLabTheme.accentColor).toBe(
      alternateTheme.references.success,
    );
    expect(alternateLabTheme.cyanColor).toBe(alternateTheme.states.working);
    expect(alternateLabTheme.borderColor).toBe(
      await page
        .locator(".hardware-console")
        .evaluate((node) => getComputedStyle(node).borderTopColor),
    );
    expect(alternateLabTheme.tokens).toEqual(alternateTheme.tokens);
    expect(alternateLabTheme.layout).toEqual(defaultLabTheme.layout);
    await page.evaluate((style) => {
      if (style === null) document.documentElement.removeAttribute("style");
      else document.documentElement.setAttribute("style", style);
    }, originalRootStyle);
    await labPage.evaluate(() =>
      document.documentElement.removeAttribute("style"),
    );
    await labPage.close();

    await expect(page.locator("#repository-library-coverage")).toContainText(
      "2 skip reason categories were reported",
    );
    await expect(page.locator("#repository-library-skipped")).toContainText(
      "dependency_or_environment · 1 item",
    );
    await expect(page.locator("#repository-library-skipped")).toContainText(
      "generated_file · 1 item",
    );

    await page.locator("#repository-library-query-text").fill("no-such-words");
    await page.locator("#repository-library-query-bytes").fill("512");
    await expect(
      page.locator("#repository-library-query-bytes"),
    ).toHaveAttribute("min", "1024");
    await page.getByRole("button", { name: "SEARCH", exact: true }).click();
    await expect(
      page.locator("#repository-library-query-results"),
    ).toContainText("fixture-budget-packet");
    await expect(
      page.locator("#repository-library-query-results"),
    ).toContainText("omitted 1");
    await expect(
      page.getByRole("button", { name: "LOAD NEXT PAGE" }),
    ).toBeHidden();

    await page
      .locator("#repository-library-query-text")
      .fill("semantic module query");
    await page.locator("#repository-library-query-bytes").fill("16384");
    await page.getByRole("button", { name: "SEARCH", exact: true }).click();
    await expect(
      page.locator("#repository-library-query-results"),
    ).toContainText("Normal limit 5 · effective limit 5");
    await expect(
      page.locator("#repository-library-query-results"),
    ).toContainText("fixture-packet-2");
    await expect(
      page.locator("#repository-library-query-results"),
    ).toContainText("Document register role: current · currentness current");
    await expect(
      page.locator("#repository-library-query-results .rl-result-card"),
    ).toHaveCount(5);
    expect(
      calls.filter((call) => call.pathname.endsWith("/query"))[0].body
        .max_bytes,
    ).toBe(1024);
    expect(
      calls.filter((call) => call.pathname.endsWith("/query"))[1].body
        .max_bytes,
    ).toBe(16384);
    await page
      .locator("#repository-library-query-results .rl-use-choice input")
      .first()
      .check();
    await page
      .getByRole("button", { name: "Mark selected as helpful" })
      .click();
    await expect
      .poll(() => usageBodies[0]?.evidence?.class)
      .toBe("user_reported");
    await expect(
      page.locator("#repository-library-query-message"),
    ).toContainText("for 1 selected paths");
    expect(usageBodies[0].evidence.note).toContain(
      "marked the selected results as used",
    );
    expect(usageBodies[0].used_paths).toEqual(["docs/decision.md"]);
    expect(usageBodies[0].packet_id).toBe("fixture-packet-2");

    await page.getByRole("button", { name: "LOAD NEXT PAGE" }).click();
    await expect(
      page.locator("#repository-library-query-results"),
    ).toContainText("src/module_4.py");
    await expect(
      page.locator("#repository-library-query-message"),
    ).toContainText("This page has its own packet");
    await expect(
      page
        .locator("#repository-library-query-results .rl-result-card")
        .first()
        .locator(".rl-source-locator"),
    ).toContainText("not in the current Source Map");
    expect(
      calls
        .filter((call) => call.pathname.endsWith("/query"))
        .map((call) => call.body.offset),
    ).toEqual([0, 0, 5]);
    await page
      .locator("#repository-library-query-results .rl-use-choice input")
      .nth(5)
      .check();
    await page
      .getByRole("button", { name: "Mark selected as helpful" })
      .click();
    await expect.poll(() => usageBodies.length).toBe(2);
    expect(usageBodies[1].packet_id).toBe("fixture-packet-3");
    expect(usageBodies[1].used_paths).toEqual(["src/module_4.py"]);

    await page
      .locator("#repository-library-query-results .rl-result-card")
      .nth(2)
      .locator(".rl-inline-action")
      .click();
    await expect(
      page.locator("#repository-library-dossier-message"),
    ).toContainText("source hash does not match the selected query result");
    await expect(
      page.locator("#repository-library-dossier .rl-section"),
    ).toHaveCount(0);

    await page
      .locator("#repository-library-query-results .rl-inline-action")
      .first()
      .click();
    await expect(page.locator("#repository-library-dossier")).toContainText(
      "Static REA findings · not runtime usage",
    );
    await expect(page.locator("#repository-library-dossier")).toContainText(
      "1 shown / 1 total",
    );
    await expect(page.locator("#repository-library-dossier")).toContainText(
      "reported user_reported use",
    );
    await expect(page.locator("#repository-library-dossier")).toContainText(
      "fixture-packet-2",
    );
    await expect(page.locator("#repository-library-dossier")).toContainText(
      "source SHA-256 " + "c".repeat(64),
    );
    await expect(page.locator("#repository-library-dossier")).toContainText(
      "graph not analyzed not analyzed",
    );
    await expect(page.locator("#repository-library-dossier img")).toHaveCount(
      0,
    );
    await expect(page.locator("#repository-library-dossier")).toContainText(
      "<img src=x onerror=window.fixtureInjected=true>",
    );
    await expect(page.locator("#repository-library-dossier")).toContainText(
      "Hash-checked source excerpts",
    );
    await expect(page.locator("#repository-library-dossier")).toContainText(
      "12 bytes and 1 lines omitted",
    );
    await expect(page.locator("#repository-library-dossier")).toContainText(
      "Document role",
    );
    await expect(
      page.locator("#repository-library-dossier .rl-source-locator"),
    ).toContainText("not in the current Source Map");
    await expect(
      page.locator("#repository-library-dossier .rl-source-link"),
    ).toHaveCount(0);
    await page.evaluate(() => {
      window.__openedProof = null;
      window.AnisGuardFlowMap = {
        openSource: async (proof) => {
          window.__openedProof = proof;
          return {
            repo_scope: proof.repo_scope,
            path: proof.path,
            sha256: proof.sha256,
            start_line: proof.line,
            end_line: proof.end_line,
            text: "Test-only verified source",
          };
        },
      };
    });
    await page
      .locator("#repository-library-dossier-path")
      .fill("src/module_0.py");
    await page
      .getByRole("button", { name: "Open summary", exact: true })
      .click();
    await expect(page.locator("#repository-library-dossier")).toContainText(
      "4 total · 3 omitted",
    );
    await expect(page.locator("#repository-library-dossier")).toContainText(
      "3 total · 2 omitted",
    );
    await expect(
      page.locator("#repository-library-dossier .rl-source-link").first(),
    ).toBeVisible();
    await page
      .locator("#repository-library-dossier .rl-source-link")
      .first()
      .click();
    await expect(
      page.locator("#repository-library-dossier-message"),
    ).toContainText("Source verified");
    expect(await page.evaluate(() => window.__openedProof.path)).toBe(
      "src/module_0.py",
    );
    expect(await page.evaluate(() => window.fixtureInjected)).toBeUndefined();

    for (const [path, message] of [
      ["src/mismatch-scope.py", "repository scope does not match"],
      ["src/mismatch-path.py", "path does not match"],
      ["src/mismatch-hash.py", "no valid source SHA-256"],
      [
        "src/mismatch-evidence.py",
        "source excerpt does not match the dossier path and source hash",
      ],
    ]) {
      await page.locator("#repository-library-dossier-path").fill(path);
      await page
        .getByRole("button", { name: "Open summary", exact: true })
        .click();
      await expect(
        page.locator("#repository-library-dossier-message"),
      ).toContainText(message);
      await expect(
        page.locator("#repository-library-dossier .rl-section"),
      ).toHaveCount(0);
    }

    await page
      .getByText("Advanced library maintenance & backups", { exact: true })
      .click();
    await page
      .locator("#repository-library-panel details > summary")
      .filter({ hasText: "Build or refresh" })
      .click();
    await page.getByRole("button", { name: "PREVIEW BUILD" }).click();
    await expect(
      page.locator("#repository-library-build-preview"),
    ).toContainText("fixture-build-preview");
    await expect(
      page.locator("#repository-library-build-preview"),
    ).toContainText("dependency_or_environment · 1 item · examples: vendor");
    await expect(
      page.locator("#repository-library-build-preview"),
    ).toContainText("docs/ANISGUARD_MASTER_TODO.md");
    await page
      .getByLabel(
        "I reviewed this build preview, including exclusions and database identity.",
      )
      .check();
    await page.getByRole("button", { name: "APPLY REVIEWED BUILD" }).click();
    await expect(
      page.locator("#repository-library-build-result"),
    ).toContainText("fixture-build-receipt");
    await expect(
      page.locator("#repository-library-build-result"),
    ).toContainText("Source files");
    await expect(
      page.locator("#repository-library-build-result"),
    ).toContainText("Markdown files");
    expect(
      calls.find((call) => call.pathname.endsWith("/build")).body,
    ).toMatchObject({
      dir: "/test/library",
      preview: { preview_id: "fixture-build-preview" },
      preview_ack: "fixture-build-preview",
    });

    await page
      .locator("#repository-library-panel details > summary")
      .filter({ hasText: "Mode and recovery" })
      .click();
    await page
      .locator("#repository-library-mode-target")
      .selectOption("project");
    await page.locator("#repository-library-mode-value").selectOption("off");
    await page.getByRole("button", { name: "PREVIEW MODE CHANGE" }).click();
    await expect(
      page.locator("#repository-library-mode-preview"),
    ).toContainText("fixture-mode-preview");
    await expect(
      page.locator("#repository-library-mode-preview"),
    ).toContainText("Before SHA-256");
    await expect(
      page.getByRole("button", { name: "APPLY MODE CHANGE" }),
    ).toBeDisabled();
    await page
      .getByLabel("I reviewed the exact target and before/after hashes.")
      .check();
    await expect(
      page.getByRole("button", { name: "APPLY MODE CHANGE" }),
    ).toBeEnabled();
    await page.getByRole("button", { name: "APPLY MODE CHANGE" }).click();
    await expect(
      page.locator("#repository-library-mode-receipt"),
    ).toContainText("fixture-mode-receipt");
    await expect(
      page.locator("#repository-library-mode-summary"),
    ).toContainText("project OFF");
    await page
      .locator("#repository-library-receipt-id")
      .fill("fixture-mode-receipt");
    await page.getByRole("button", { name: "PREVIEW RESTORE" }).click();
    await expect(
      page.locator("#repository-library-reverse-preview"),
    ).toContainText("fixture-reverse-preview");
    await page
      .getByLabel(
        "I reviewed the current and restore hashes for this exact receipt.",
      )
      .check();
    await page.getByRole("button", { name: "RESTORE THIS RECEIPT" }).click();
    await expect(
      page.locator("#repository-library-mode-receipt"),
    ).toContainText("fixture-reverse-receipt");
    await expect(
      page.locator("#repository-library-mode-summary"),
    ).toContainText("project MANUAL");

    for (const viewport of [
      { width: 1366, height: 768 },
      { width: 1024, height: 600 },
      { width: 390, height: 650 },
    ]) {
      await page.setViewportSize(viewport);
      await expect(
        page.getByRole("button", { name: "SEARCH", exact: true }),
      ).toBeVisible();
      const bounds = await page
        .locator("#repository-library-panel")
        .evaluate((node) => {
          const rect = node.getBoundingClientRect();
          return { left: rect.left, right: rect.right };
        });
      expect(bounds.left).toBeGreaterThanOrEqual(0);
      expect(bounds.right).toBeLessThanOrEqual(viewport.width + 1);
    }
    await page.evaluate(() => {
      document.activeElement?.blur();
      window.scrollTo(0, 0);
    });
    await page.keyboard.press("PageDown");
    await expect
      .poll(() => page.evaluate(() => window.scrollY))
      .toBeGreaterThan(0);
  } finally {
    await new Promise((resolve, reject) =>
      server.close((error) => (error ? reject(error) : resolve())),
    );
  }
});

test("Repository Library Coverage Summary Banner surfaces real SQLite/Markdown coverage, non-mutating inspect, scope isolation, and error/reduced-motion states", async ({
  page,
}) => {
  test.setTimeout(120_000);
  const { server, url } = await startStaticServer();
  const primaryScope = "/test/populated-repo";
  const secondaryScope = "/test/second-repo";
  const inspectRequests = [];
  const mutatingRequests = [];
  const pageErrors = [];

  let scenario = "populated_stale";

  page.on("pageerror", (error) => pageErrors.push(error.message));
  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.route("https://fonts.googleapis.com/**", (route) => route.abort());
  await page.route("https://fonts.gstatic.com/**", (route) => route.abort());
  await page.route("**/api/repository-library**", async (route) => {
    const request = route.request();
    const requestUrl = new URL(request.url());
    const dir = requestUrl.searchParams.get("dir");
    if (request.method() !== "GET") {
      mutatingRequests.push({
        method: request.method(),
        pathname: requestUrl.pathname,
      });
      return route.fulfill({
        status: 500,
        json: { success: false, error: "Inspect must stay read-only" },
      });
    }
    if (requestUrl.pathname === "/api/repository-library") {
      inspectRequests.push(dir);
      if (scenario === "network_error") {
        return route.fulfill({
          status: 500,
          json: {
            success: false,
            error:
              "Backend inspect error <img src=x onerror=window.libBannerInjected=true>",
          },
        });
      }
      if (scenario === "not_built") {
        return route.fulfill({
          json: {
            schema_version: 2,
            repo_scope: dir,
            status: "not_built",
            database_state: "absent",
            library_path: ".agents/library/repository.sqlite3",
            current_build_id: null,
            built_at: null,
            source_count: 0,
            markdown_count: 0,
            freshness: "not_built",
            can_build: true,
            needs_build: true,
            core_available: true,
            global_mode: "manual",
            repo_mode: "manual",
            effective_mode: "manual",
            mode_source: "global_and_repository",
            supported: true,
            actions: {
              can_query: false,
              can_dossier: false,
              can_preview_build: true,
              can_apply_build: true,
              can_configure: true,
            },
          },
        });
      }
      if (scenario === "mode_off_ready") {
        return route.fulfill({
          json: {
            schema_version: 2,
            repo_scope: dir,
            status: "ready",
            database_state: "recognized",
            library_path: ".agents/library/repository.sqlite3",
            current_build_id: "build-ready-1",
            built_at: "2026-11-30T08:15:00Z",
            source_count: 10,
            markdown_count: 3,
            freshness: "current",
            can_build: true,
            needs_build: false,
            core_available: true,
            global_mode: "auto",
            repo_mode: "off",
            effective_mode: "off",
            mode_source: "repository",
            supported: true,
            actions: {
              can_query: false,
              can_dossier: false,
              can_preview_build: false,
              can_apply_build: false,
              can_configure: true,
            },
          },
        });
      }
      if (scenario === "omitted_counts") {
        return route.fulfill({
          json: {
            repo_scope: dir,
            effective_mode: "manual",
            supported: true,
            core_available: true,
            actions: {
              can_query: true,
              can_configure: true,
            },
          },
        });
      }
      if (scenario === "second_repo") {
        return route.fulfill({
          json: {
            schema_version: 2,
            repo_scope: dir,
            status: "ready",
            database_state: "recognized",
            library_path: ".agents/library/repository.sqlite3",
            current_build_id: "build-second",
            built_at: "2026-11-29T12:00:00Z",
            source_count: 25,
            markdown_count: 4,
            freshness: "current",
            can_build: true,
            needs_build: false,
            core_available: true,
            global_mode: "auto",
            repo_mode: "auto",
            effective_mode: "auto",
            mode_source: "global_and_repository",
            supported: true,
            actions: {
              can_query: true,
              can_dossier: true,
              can_preview_build: true,
              can_apply_build: true,
              can_configure: true,
            },
          },
        });
      }
      return route.fulfill({
        json: {
          schema_version: 2,
          repo_scope: dir,
          status: "stale",
          database_state: "recognized",
          library_path: ".agents/library/repository.sqlite3",
          current_build_id: "330a8d57-7868-49f1-97e2-41134e26c055",
          built_at: "2026-11-27T23:12:40.159347Z",
          source_count: 1291,
          markdown_count: 139,
          freshness: "stale",
          can_build: true,
          needs_build: true,
          reason: "Repository inventory exceeds the aggregate content budget.",
          core_available: true,
          global_mode: "auto",
          repo_mode: "auto",
          effective_mode: "auto",
          mode_source: "global_and_repository",
          supported: true,
          actions: {
            can_query: true,
            can_dossier: true,
            can_preview_build: true,
            can_apply_build: true,
            can_list_database_backups: true,
            can_restore_database: true,
            can_configure: true,
          },
        },
      });
    }
    return route.fallback();
  });

  try {
    await page.goto(`${url}/?dir=${encodeURIComponent(primaryScope)}`, {
      waitUntil: "domcontentloaded",
    });
    await page.locator("#card-repo-tools .feature-card-header").click();
    await page.getByRole("button", { name: "OPEN REPOSITORY LIBRARY" }).click();

    const banner = page.locator("#repository-library-coverage-banner");
    await expect(banner).toBeVisible();
    await expect(banner).toHaveAttribute("data-state", "warning");
    await expect(banner).toContainText("! POPULATED · STALE");
    await expect(banner).toContainText(
      "SQLite library is populated with 1,430 current files (139 Markdown docs + 1,291 source files).",
    );
    await expect(banner).toContainText(
      "Repository inventory exceeds the aggregate content budget.",
    );
    await expect(banner).toContainText("139 .md docs · 1,291 source");
    await expect(banner).toContainText("stale · built 2026-11-27 23:12 UTC");
    await expect(banner).toContainText("SEARCH");
    await expect(banner).toContainText("PREVIEW BUILD");
    expect(inspectRequests).toEqual([primaryScope]);
    expect(mutatingRequests).toEqual([]);

    // Reduced motion disables working animation
    await expect(
      banner.evaluate((el) => {
        const badge = el.querySelector(".rl-banner-badge");
        const prev = el.dataset.state;
        el.dataset.state = "working";
        const anim = getComputedStyle(badge).animationName;
        el.dataset.state = prev;
        return anim;
      }),
    ).resolves.toBe("none");

    // Not yet built state
    scenario = "not_built";
    await page.locator("#repository-library-refresh").click();
    await expect(banner).toHaveAttribute("data-state", "warning");
    await expect(banner).toContainText("! NOT BUILT YET");
    await expect(banner).toContainText(
      "The SQLite library has not been built for this project yet.",
    );
    await expect(banner).toContainText("PREVIEW BUILD");

    // Populated but mode OFF
    scenario = "mode_off_ready";
    await page.locator("#repository-library-refresh").click();
    await expect(banner).toHaveAttribute("data-state", "ok");
    await expect(banner).toContainText("✓ POPULATED · CURRENT");
    await expect(banner).toContainText(
      "13 current files (3 Markdown docs + 10 source files)",
    );
    await expect(banner).toContainText(
      "Query and rebuild are paused while Library mode is OFF",
    );

    // Backend omits counts: never fabricate numbers
    scenario = "omitted_counts";
    await page.locator("#repository-library-refresh").click();
    await expect(banner).toHaveAttribute("data-state", "unknown");
    await expect(banner).toContainText("? COVERAGE NOT REPORTED");
    await expect(banner).toContainText("Not reported");
    await expect(banner).not.toContainText("1,430");

    // Failed backend inspect: error state, escapes mixed content safely
    scenario = "network_error";
    await page.locator("#repository-library-refresh").click();
    await expect(banner).toHaveAttribute("data-state", "error");
    await expect(banner).toContainText("✕ STATUS UNAVAILABLE");
    await expect(banner).toContainText(
      "Backend inspect error <img src=x onerror=window.libBannerInjected=true>",
    );
    await expect(banner.locator("img")).toHaveCount(0);
    expect(await page.evaluate(() => window.libBannerInjected)).toBeUndefined();

    // Switching active project isolates scope and refreshes with new project counts
    scenario = "second_repo";
    const projectSelect = page.locator("#active-project-select");
    await projectSelect.evaluate((select, project) => {
      select.add(new window.Option("Second project", project));
    }, secondaryScope);
    await projectSelect.selectOption(secondaryScope);
    await expect(banner).toHaveAttribute("data-state", "ok");
    await expect(banner).toContainText(secondaryScope);
    await expect(banner).toContainText(
      "29 current files (4 Markdown docs + 25 source files)",
    );
    await expect(banner).not.toContainText("1,430");
    expect(mutatingRequests).toEqual([]);
    expect(pageErrors).toEqual([]);
  } finally {
    await new Promise((resolve, reject) =>
      server.close((error) => (error ? reject(error) : resolve())),
    );
  }
});
