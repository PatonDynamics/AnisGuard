const API_ROOT = "/api/repository-library";
const JSON_HEADERS = () => ({
  "Content-Type": "application/json",
  "X-AnisGuard-Token": window.__ANISGUARD_TOKEN__ || "",
});

const byId = (id) => document.getElementById(`repository-library-${id}`);
const text = (value, fallback = "Not reported") =>
  value === null || value === undefined || value === ""
    ? fallback
    : String(value);
const pretty = (value) => {
  if (typeof value === "string") return value.replaceAll("_", " ");
  if (value && typeof value === "object") {
    return (
      [value.state, value.reason, value.unknown_reason]
        .filter(Boolean)
        .map((part) => String(part).replaceAll("_", " "))
        .join(" · ") || JSON.stringify(value)
    );
  }
  return text(value);
};
const asArray = (value) => (Array.isArray(value) ? value : []);
const escapePath = (value) => String(value).replaceAll("\\", "/");
const databaseBackupKinds = new Map([
  ["rebuild_repository_library_database", "build"],
  ["restore_repository_library_database", "restore"],
]);
const isSha256 = (value) =>
  typeof value === "string" && /^[a-f0-9]{64}$/i.test(value);

function skipReasonRows(skipped, examples = {}) {
  if (Array.isArray(skipped))
    return skipped.map((item) => ({
      reason:
        item && typeof item === "object"
          ? text(item.reason || item.path || JSON.stringify(item))
          : text(item),
      count: item && typeof item === "object" ? (item.count ?? null) : null,
      paths: asArray(item?.paths || item?.examples),
    }));
  if (!skipped || typeof skipped !== "object") return [];
  return Object.entries(skipped)
    .sort(([left], [right]) => left.localeCompare(right))
    .map(([reason, count]) => ({
      reason,
      count,
      paths: asArray(examples?.[reason]),
    }));
}

function historyDetails(value) {
  if (Array.isArray(value))
    return { items: value, total: value.length, omitted_count: 0 };
  if (!value || typeof value !== "object")
    return { items: [], total: 0, omitted_count: 0 };
  return {
    items: asArray(value.items),
    total: Number.isFinite(value.total)
      ? value.total
      : asArray(value.items).length,
    omitted_count: Number.isFinite(value.omitted_count)
      ? value.omitted_count
      : 0,
  };
}

function validateDossier(dossier, expectedScope, expectedPath, expectedHash) {
  if (!dossier || typeof dossier !== "object" || Array.isArray(dossier))
    throw new Error("The backend returned no dossier object.");
  if (dossier.repo_scope !== expectedScope)
    throw new Error(
      "The dossier repository scope does not match the selected project.",
    );
  if (dossier.path !== expectedPath)
    throw new Error("The dossier path does not match the requested file.");
  if (!/^[a-f0-9]{64}$/i.test(dossier.sha256 || ""))
    throw new Error("The dossier has no valid source SHA-256.");
  if (expectedHash && dossier.sha256 !== expectedHash)
    throw new Error(
      "The dossier source hash does not match the selected query result.",
    );

  for (const [label, rows] of [
    ["source locator", dossier.source_locators],
    ["source excerpt", dossier.source_excerpts],
    ["derived finding", dossier.derived_packets],
  ]) {
    for (const row of asArray(rows)) {
      if (row.path !== expectedPath || row.sha256 !== dossier.sha256)
        throw new Error(
          `A ${label} does not match the dossier path and source hash.`,
        );
    }
  }
  return dossier;
}

function hasNextPage(query) {
  return (
    Number.isInteger(query?.next_offset) &&
    query.next_offset > Number(query.offset || 0)
  );
}

function syncUsageCheckboxes() {
  for (const input of document.querySelectorAll(
    "#repository-library-query-results .rl-use-choice input[data-use-path]",
  ))
    input.checked =
      !input.disabled && selectedUsagePaths.has(input.dataset.usePath);
}

function historyLine(row) {
  const use = row.usage_evidence;
  return [
    row.packet_id && `Packet ${row.packet_id}`,
    row.emitted_at && `emitted ${row.emitted_at}`,
    row.active_path ? `active ${row.active_path}` : "no active path",
    row.source_sha256 && `source SHA-256 ${row.source_sha256}`,
    row.evidence_class
      ? `reported ${row.evidence_class} use${use?.note ? `: ${use.note}` : ""}`
      : "delivery recorded; use not reported",
    row.used_recorded_at && `use recorded ${row.used_recorded_at}`,
    row.claim_boundary && row.claim_boundary.replaceAll("_", " "),
  ]
    .filter(Boolean)
    .join(" · ");
}

function skipReasonText(row) {
  const count =
    row.count === null || row.count === undefined
      ? "count not reported"
      : `${row.count} item${row.count === 1 ? "" : "s"}`;
  const examples = row.paths.length
    ? ` · examples: ${row.paths.join(", ")}`
    : "";
  return `${row.reason} · ${count}${examples}`;
}

let activeScope = "";
let opened = false;
let generation = 0;
let querySeq = 0;
let dossierSeq = 0;
let previewSeq = 0;
let frozenQueryInputs = null;
let readController = null;
let statusData = null;
let pendingBuild = null;
let pendingMode = null;
let pendingReverse = null;
const databaseBackups = new Map();
let databaseInventorySeq = 0;
let databasePreviewSeq = 0;
let pendingDatabaseRestore = null;
const applyingDatabaseRestores = new Set();
let latestQuery = null;
let selectedUsagePaths = new Map();

function setMessage(id, message, kind = "") {
  const node = byId(id);
  if (!node) return;
  node.textContent = message;
  node.dataset.state = kind;
}

function element(tag, className, value) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (value !== undefined) node.textContent = value;
  return node;
}

function field(label, value) {
  const node = element("div", "rl-field");
  node.append(element("span", "rl-field-label", label));
  node.append(element("strong", "rl-field-value", text(value)));
  return node;
}

function section(title, count) {
  const node = element("section", "rl-section");
  const heading = element("h4", "rl-section-title", title);
  if (count !== undefined)
    heading.append(element("span", "rl-count", String(count)));
  node.append(heading);
  return node;
}

function selectedScope() {
  return (
    document.getElementById("active-project-select")?.value?.trim() ||
    activeScope ||
    new window.URLSearchParams(window.location.search).get("dir")?.trim() ||
    ""
  );
}

function apiUrl(path, scope = activeScope) {
  const url = new window.URL(`${API_ROOT}${path}`, window.location.origin);
  if (scope) url.searchParams.set("dir", scope);
  return url;
}

async function request(
  path,
  { method = "GET", body, signal, scope = activeScope } = {},
) {
  const response = await fetch(apiUrl(path, scope), {
    method,
    headers: JSON_HEADERS(),
    ...(body === undefined ? {} : { body: JSON.stringify(body) }),
    ...(signal ? { signal } : {}),
    credentials: "same-origin",
  });
  let payload;
  try {
    payload = await response.json();
  } catch {
    payload = {};
  }
  if (!response.ok || payload.success === false) {
    throw new Error(
      text(
        payload.error || payload.message,
        `Request failed (${response.status})`,
      ),
    );
  }
  return payload;
}

function openPanel() {
  const panel = byId("panel");
  if (!panel) return;
  opened = true;
  panel.hidden = false;
  document
    .getElementById("repository-library-open")
    ?.setAttribute("aria-expanded", "true");
  panel.scrollIntoView({ block: "nearest", behavior: "smooth" });
  void refreshStatus();
}

function closePanel() {
  opened = false;
  if (byId("panel")) byId("panel").hidden = true;
  document
    .getElementById("repository-library-open")
    ?.setAttribute("aria-expanded", "false");
  clearDatabaseReview();
  if (!applyingDatabaseRestores.has(activeScope))
    setMessage("database-restore-message", "");
  updateActionAvailability();
}

function formatBuildTimestamp(value) {
  if (!value) return "";
  const raw = String(value);
  const parsed = Date.parse(raw);
  if (!Number.isFinite(parsed)) return raw;
  return `${new Date(parsed).toISOString().replace("T", " ").slice(0, 16)} UTC`;
}

function ensureCoverageBanner() {
  const existing = byId("coverage-banner");
  if (existing) return existing;
  const panel = byId("panel");
  if (!panel) return null;
  const banner = element("div", "rl-coverage-banner");
  banner.id = "repository-library-coverage-banner";
  banner.dataset.state = "unknown";
  const header = panel.querySelector(".rl-header");
  if (header) header.insertAdjacentElement("afterend", banner);
  else panel.prepend(banner);
  return banner;
}

function renderCoverageBanner(model) {
  const banner = ensureCoverageBanner();
  if (!banner) return;
  banner.dataset.state = model.state || "unknown";
  const nodes = [];

  const top = element("div", "rl-banner-top");
  top.append(element("span", "rl-banner-badge", model.badge || "? STATUS"));
  top.append(
    element(
      "span",
      "rl-banner-scope",
      model.scope || "No active project selected",
    ),
  );
  nodes.push(top);

  const headline = element(
    "p",
    "rl-banner-headline",
    model.headline || "Library status has not been read.",
  );
  headline.id = "repository-library-banner-headline";
  nodes.push(headline);

  if (model.detail) {
    nodes.push(element("p", "rl-banner-detail", model.detail));
  }

  if (Array.isArray(model.metrics) && model.metrics.length) {
    const stats = element("div", "rl-banner-stats");
    for (const [label, value] of model.metrics) {
      const card = element("div", "rl-banner-stat");
      card.append(element("span", "rl-banner-stat-label", label));
      card.append(element("strong", "rl-banner-stat-value", text(value)));
      stats.append(card);
    }
    nodes.push(stats);
  }

  if (model.guide) {
    nodes.push(element("p", "rl-banner-guide", model.guide));
  }

  banner.replaceChildren(...nodes);
}

function bannerGuideText(actions, effectiveMode, isStale) {
  if (
    effectiveMode === "off" ||
    (actions.can_query !== true && actions.can_preview_build !== true)
  ) {
    return 'Query and rebuild are paused while Library mode is OFF (your SQLite index stays preserved). Change mode under "Advanced library maintenance & backups" to search or rebuild.';
  }
  const queryTip =
    actions.can_query === true
      ? 'Search indexed files above via SEARCH (or look up a path under "Look up a file or module summary")'
      : "Search is unavailable from the backend right now";
  if (actions.can_preview_build === true) {
    const verb = isStale ? "refresh stale entries" : "rebuild the index";
    return `${queryTip}; open "Advanced library maintenance & backups" → "Build or refresh" → PREVIEW BUILD to ${verb}.`;
  }
  return `${queryTip}; rebuild preview is currently unavailable.`;
}

function buildCoverageBannerModel(status, library, scope) {
  const actions = status.actions || {};
  const effectiveMode = status.effective_mode;
  const dbState = library.database_state;
  const libraryPath = text(
    library.library_path,
    ".agents/library/repository.sqlite3",
  );
  const hasSourceCount =
    Number.isSafeInteger(library.source_count) && library.source_count >= 0;
  const hasMarkdownCount =
    Number.isSafeInteger(library.markdown_count) && library.markdown_count >= 0;
  const totalIndexed =
    hasSourceCount && hasMarkdownCount
      ? library.source_count + library.markdown_count
      : null;

  if (
    status.supported === false ||
    status.core_available === false ||
    dbState === "unavailable"
  ) {
    return {
      state: "error",
      badge: "✕ UNAVAILABLE",
      scope,
      headline:
        "Repository Library indexing is unavailable in this environment.",
      detail: text(
        status.reason || library.reason || library.graph?.unknown_reason,
        "The backend reported that SQLite library indexing is unsupported or unavailable.",
      ),
      metrics: [
        ["SQLite database", pretty(dbState || "unavailable")],
        ["Effective mode", modeLabel(effectiveMode)],
      ],
      guide:
        "Search and rebuild actions stay disabled while the backend reports unavailable.",
    };
  }

  if (dbState === "absent" || library.status === "not_built") {
    return {
      state: "warning",
      badge: "! NOT BUILT YET",
      scope,
      headline: "The SQLite library has not been built for this project yet.",
      detail:
        "Code and Markdown files are not indexed in SQLite until you preview and apply a build.",
      metrics: [
        ["SQLite database", `Not built yet (${libraryPath})`],
        [
          "Total indexed files",
          totalIndexed !== null
            ? totalIndexed.toLocaleString()
            : "Not reported",
        ],
        [
          "Markdown / docs",
          hasMarkdownCount
            ? `${library.markdown_count.toLocaleString()} .md docs`
            : "Not reported",
        ],
        ["Last build status", "Not built yet"],
      ],
      guide:
        actions.can_preview_build === true
          ? 'Open "Advanced library maintenance & backups" → "Build or refresh" below and click PREVIEW BUILD to index this repo.'
          : effectiveMode === "off"
            ? 'Library mode is currently OFF. Switch mode to Manual or Auto under "Advanced library maintenance & backups" before building.'
            : "Build preview is currently unavailable from the backend.",
    };
  }

  if (dbState === "unrecognized") {
    return {
      state: "error",
      badge: "✕ UNRECOGNIZED",
      scope,
      headline:
        "An existing SQLite file was found, but its schema was not recognized.",
      detail: `${pretty(library.graph?.unknown_reason || library.reason || dbState)} — AnisGuard preserved it without overwriting.`,
      metrics: [
        ["SQLite database", libraryPath],
        ["Database state", pretty(dbState)],
        ["Effective mode", modeLabel(effectiveMode)],
      ],
      guide:
        'Open "Advanced library maintenance & backups" → "Database backups and restore" to inspect or restore a verified backup.',
    };
  }

  const isPopulated =
    dbState === "recognized" || (totalIndexed !== null && totalIndexed > 0);
  if (!isPopulated) {
    return {
      state: "unknown",
      badge: "? COVERAGE NOT REPORTED",
      scope,
      headline:
        "The backend returned Library permissions, without SQLite index counts.",
      detail: `Effective mode is ${modeLabel(effectiveMode)}; indexed file and Markdown counts were omitted by this response.`,
      metrics: [
        ["SQLite database", dbState ? pretty(dbState) : "Not reported"],
        ["Total indexed files", "Not reported"],
        ["Markdown / docs", "Not reported"],
        ["Effective mode", modeLabel(effectiveMode)],
      ],
      guide:
        actions.can_query === true
          ? 'You can search above via SEARCH, or check backups under "Advanced library maintenance & backups".'
          : effectiveMode === "off"
            ? 'Library mode is OFF. Enable Manual or Auto mode under "Advanced library maintenance & backups" to search or build.'
            : "Click REFRESH STATUS to re-read backend counts.",
    };
  }

  const isStale =
    library.status === "stale" ||
    library.freshness === "stale" ||
    library.needs_build === true;
  const isPartial = !isStale && library.status === "partial";
  const state = isStale || isPartial ? "warning" : "ok";
  const badge = isStale
    ? "! POPULATED · STALE"
    : isPartial
      ? "! POPULATED · PARTIAL"
      : library.status === "ready"
        ? "✓ POPULATED · CURRENT"
        : "✓ POPULATED";

  let headline;
  if (totalIndexed !== null && totalIndexed > 0) {
    headline = `SQLite library is populated with ${totalIndexed.toLocaleString()} current files (${library.markdown_count.toLocaleString()} Markdown ${library.markdown_count === 1 ? "doc" : "docs"} + ${library.source_count.toLocaleString()} source ${library.source_count === 1 ? "file" : "files"}).`;
  } else if (totalIndexed === 0) {
    headline = `SQLite database exists at ${libraryPath} with 0 current files indexed (0 Markdown docs + 0 source files).`;
  } else if (hasMarkdownCount) {
    headline = `SQLite library is populated (${library.markdown_count.toLocaleString()} Markdown ${library.markdown_count === 1 ? "doc" : "docs"} indexed; source count not reported).`;
  } else if (hasSourceCount) {
    headline = `SQLite library is populated (${library.source_count.toLocaleString()} source ${library.source_count === 1 ? "file" : "files"} indexed; Markdown count not reported).`;
  } else {
    headline = `SQLite library is populated at ${libraryPath}; file counts were not reported.`;
  }

  const detail = library.reason
    ? String(library.reason)
    : isStale
      ? "Files in this project changed since the last build, so an updated build is available."
      : isPartial
        ? "Indexed files are searchable; some paths or static graph details were excluded or not analyzed."
        : "Indexed files match the current repository inventory.";

  const buildParts = [
    library.status ? pretty(library.status) : null,
    library.built_at ? `built ${formatBuildTimestamp(library.built_at)}` : null,
  ].filter(Boolean);

  const markdownMetric = hasMarkdownCount
    ? `${library.markdown_count.toLocaleString()} .md ${library.markdown_count === 1 ? "doc" : "docs"}${hasSourceCount ? ` · ${library.source_count.toLocaleString()} source` : ""}`
    : hasSourceCount
      ? `Not reported (${library.source_count.toLocaleString()} source)`
      : "Not reported";

  return {
    state,
    badge,
    scope,
    headline,
    detail,
    metrics: [
      ["SQLite database", `Populated · ${libraryPath}`],
      [
        "Total indexed files",
        totalIndexed !== null ? totalIndexed.toLocaleString() : "Not reported",
      ],
      ["Markdown / docs", markdownMetric],
      [
        "Last build status",
        buildParts.length ? buildParts.join(" · ") : "Not reported",
      ],
    ],
    guide: bannerGuideText(actions, effectiveMode, isStale),
  };
}

function clearPanel(message) {
  statusData = null;
  pendingBuild = pendingMode = pendingReverse = latestQuery = null;
  frozenQueryInputs = null;
  querySeq += 1;
  dossierSeq += 1;
  previewSeq += 1;
  selectedUsagePaths.clear();
  for (const id of ["build-ack", "mode-ack", "reverse-ack"]) {
    if (byId(id)) byId(id).checked = false;
  }
  for (const id of ["build-ack-row", "mode-ack-row", "reverse-ack-row"]) {
    if (byId(id)) byId(id).hidden = true;
  }
  byId("status-grid")?.replaceChildren();
  byId("build-preview")?.replaceChildren();
  byId("build-result")?.replaceChildren();
  byId("query-results")?.replaceChildren();
  byId("dossier")?.replaceChildren();
  byId("mode-preview")?.replaceChildren();
  byId("mode-receipt")?.replaceChildren();
  byId("reverse-preview")?.replaceChildren();
  databaseInventorySeq += 1;
  clearDatabaseInventory();
  byId("database-restore-result").replaceChildren();
  setMessage("database-inventory-message", "");
  setMessage("database-restore-message", "");
  setMessage("status", message, "unknown");
  setMessage("scope", activeScope || "Choose a project", "unknown");
  renderCoverageBanner(
    activeScope
      ? {
          state: "unknown",
          badge: "? NOT READ YET",
          scope: activeScope,
          headline:
            "Project changed — Library status has not been read for this project yet.",
          detail: message,
          guide:
            "Click REFRESH STATUS to read this project's SQLite index and Markdown coverage.",
        }
      : {
          state: "unknown",
          badge: "? NO PROJECT",
          scope: "",
          headline: "Choose an active project to inspect its Library coverage.",
          detail:
            "No repository is currently selected, so no local SQLite index has been read.",
          guide:
            "Pick a project above, then click REFRESH STATUS to inspect its indexed files and Markdown docs.",
        },
  );
  updateActionAvailability();
}

function updateActionAvailability() {
  const actions = statusData?.actions || {};
  const configured = actions.can_configure === true;
  const previewBuild = actions.can_preview_build === true;
  const applyBuild = actions.can_apply_build === true && pendingBuild;
  const query = actions.can_query === true;
  const dossier = actions.can_dossier === true;
  const setDisabled = (id, disabled) => {
    const node = byId(id);
    if (node) node.disabled = Boolean(disabled);
  };
  setDisabled("refresh", !activeScope);
  setDisabled("preview-build", !previewBuild);
  setDisabled("apply-build", !applyBuild || !byId("build-ack")?.checked);
  setDisabled("run-query", !query || !activeScope);
  setDisabled("load-dossier", !dossier || !activeScope);
  setDisabled("preview-mode", !configured || !activeScope);
  setDisabled(
    "apply-mode",
    !configured || !pendingMode || !byId("mode-ack")?.checked,
  );
  setDisabled(
    "preview-reverse",
    !configured || !activeScope || !byId("receipt-id")?.value.trim(),
  );
  setDisabled(
    "apply-reverse",
    !configured || !pendingReverse || !byId("reverse-ack")?.checked,
  );
  setDisabled(
    "record-use",
    !latestQuery?.packet_id ||
      latestQuery.side_effects?.packet_lineage_persisted === false ||
      selectedUsagePaths.size === 0,
  );
  setDisabled("load-more", !hasNextPage(latestQuery));
  const recoveryToggle = byId("database-recovery");
  const canReadBackups = canReadDatabaseBackups();
  const canRestore =
    opened &&
    recoveryToggle?.open === true &&
    canReadBackups &&
    actions.can_restore_database === true;
  const applyingRestore = applyingDatabaseRestores.has(activeScope);
  const selectedBackup = selectedDatabaseBackup();
  const isReverse =
    databaseBackupKinds.get(selectedBackup?.operation) === "restore";
  const canPreviewRestore = canRestore && !applyingRestore && selectedBackup;
  setDisabled("refresh-backups", !canReadBackups || applyingRestore);
  setDisabled(
    "database-receipt",
    !canReadBackups || applyingRestore || !databaseBackups.size,
  );
  setDisabled("preview-database-restore", !canPreviewRestore);
  setDisabled(
    "apply-database-restore",
    !canPreviewRestore ||
      pendingDatabaseRestore?.preview.receipt_id !==
        selectedBackup.receipt_id ||
      byId("database-restore-ack")?.checked !== true,
  );
  const previewRestoreButton = byId("preview-database-restore");
  if (previewRestoreButton) {
    previewRestoreButton.textContent = isReverse
      ? "PREVIEW REVERSAL"
      : "PREVIEW DATABASE RESTORE";
  }
  const applyRestoreButton = byId("apply-database-restore");
  if (applyRestoreButton) {
    applyRestoreButton.textContent = isReverse
      ? "REVERSE DATABASE RESTORE"
      : "RESTORE DATABASE";
  }
}

function modeLabel(value) {
  return ["off", "manual", "auto"].includes(value)
    ? value.toUpperCase()
    : text(value).toUpperCase();
}

function renderStatus(payload) {
  const status =
    payload.status && typeof payload.status === "object"
      ? payload.status
      : payload;
  const library = status.library || payload.library || status;
  statusData = {
    ...status,
    repo_scope: library.repo_scope ?? status.repo_scope ?? payload.repo_scope,
    actions: status.actions || payload.actions || {},
    global_mode: status.global_mode ?? payload.global_mode,
    repo_mode: status.repo_mode ?? payload.repo_mode,
    effective_mode: status.effective_mode ?? payload.effective_mode,
    mode_source: status.mode_source ?? payload.mode_source,
  };
  const graph = library.graph || {};
  const freshness = library.freshness || {};
  const actions = statusData.actions;
  const modeFields = [
    ["App-wide mode", modeLabel(statusData.global_mode)],
    ["This project", modeLabel(statusData.repo_mode)],
    ["Effective mode", modeLabel(statusData.effective_mode)],
    ["Mode source", statusData.mode_source],
  ];
  const stats = [
    ["Library status", pretty(library.status)],
    ["Database", pretty(library.database_state)],
    ["Build ID", library.current_build_id],
    ["Built at", library.built_at],
    ["Source files", library.source_count],
    ["Markdown files", library.markdown_count],
    ["Graph", pretty(graph.state)],
    ["Graph freshness", pretty(graph.freshness)],
    ["Known graph edges", graph.edge_count],
    ["Derived graph findings", graph.derived_count],
    ["Skip reason categories", skipReasonRows(library.skipped).length],
    [
      "Source freshness",
      typeof freshness === "object" ? freshness.state : freshness,
    ],
    ["Inventory fingerprint", library.inventory_fingerprint],
    ["Library path", library.library_path],
  ];
  const grid = byId("status-grid");
  grid?.replaceChildren(
    ...[...modeFields, ...stats].map(([label, value]) => field(label, value)),
  );
  const skipped = skipReasonRows(library.skipped);
  const coverage = [];
  if (graph.unknown_reason)
    coverage.push(`Graph coverage: ${graph.unknown_reason}`);
  if (library.status === "partial")
    coverage.push(
      "The library is partial; inspect the excluded-source list before relying on coverage.",
    );
  if (library.status === "unknown" || library.status === "not_built")
    coverage.push("No current library coverage is established.");
  if (skipped.length)
    coverage.push(
      `${skipped.length} skip reason categories were reported; reason counts may overlap. See the exclusion list for exact counts.`,
    );
  setMessage(
    "coverage",
    coverage.join(" ") ||
      "Coverage follows the reported build and graph state; no additional parser coverage is assumed.",
    coverage.length ? "warning" : "ok",
  );
  setMessage("scope", text(library.repo_scope || activeScope), "");
  const effective = statusData.effective_mode;
  setMessage(
    "mode-summary",
    `Global ${modeLabel(statusData.global_mode)} · project ${modeLabel(statusData.repo_mode)} · effective ${modeLabel(effective)}. Off keeps the existing library and receipts.`,
    effective === "off" ? "warning" : "ok",
  );
  byId("skipped")?.replaceChildren(
    ...skipped.map((item) => {
      const row = element("li", "rl-list-item");
      row.textContent = skipReasonText(item);
      return row;
    }),
    ...(skipped.length
      ? []
      : [element("li", "rl-list-item", "No skipped entries were reported.")]),
  );
  setMessage(
    "action-summary",
    `Query ${actions.can_query ? "available" : "unavailable"} · dossier ${actions.can_dossier ? "available" : "unavailable"} · build preview ${actions.can_preview_build ? "available" : "unavailable"} · configuration ${actions.can_configure ? "available" : "unavailable"}.`,
    "",
  );
  renderCoverageBanner(
    buildCoverageBannerModel(
      statusData,
      library,
      library.repo_scope || activeScope,
    ),
  );
  updateActionAvailability();
}

async function refreshStatus() {
  if (!activeScope) {
    clearPanel("Choose an active project to inspect its repository library.");
    return;
  }
  readController?.abort();
  const controller = new window.AbortController();
  readController = controller;
  const requestGeneration = generation;
  databaseInventorySeq += 1;
  clearDatabaseInventory();
  updateActionAvailability();
  setMessage("status", "Reading repository library status…", "working");
  renderCoverageBanner({
    state: "working",
    badge: "↻ INSPECTING",
    scope: activeScope,
    headline: `Inspecting Library coverage for ${activeScope}…`,
    detail:
      "Checking the local SQLite database and repository inventory (read-only; no files are modified).",
    guide: "Search and build controls update once backend status arrives.",
  });
  try {
    const payload = await request("", { signal: controller.signal });
    if (
      controller.signal.aborted ||
      requestGeneration !== generation ||
      selectedScope() !== activeScope
    )
      return;
    const returnedScope =
      payload.status?.repo_scope ??
      payload.library?.repo_scope ??
      payload.repo_scope;
    if (returnedScope && returnedScope !== activeScope) {
      throw new Error("Returned status belongs to a different project scope.");
    }
    renderStatus(payload);
    setMessage("status", `Status read for ${activeScope}`, "ok");
    if (opened && byId("database-recovery")?.open)
      void refreshDatabaseBackups();
  } catch (error) {
    if (controller.signal.aborted) return;
    setMessage("status", `Status unavailable: ${error.message}`, "error");
    statusData = null;
    databaseInventorySeq += 1;
    clearDatabaseInventory();
    renderCoverageBanner({
      state: "error",
      badge: "✕ STATUS UNAVAILABLE",
      scope: activeScope,
      headline: "Could not read Repository Library status.",
      detail: error.message,
      guide:
        "Verify the local AnisGuard backend is running for this project, then click REFRESH STATUS.",
    });
    setMessage(
      "database-inventory-message",
      "Read Library status to list backups.",
      "warning",
    );
    updateActionAvailability();
  }
}

function renderPreview(target, data, fields, title) {
  const root = byId(target);
  if (!root) return;
  const sectionNode = title
    ? section(title)
    : section("Reviewed preview", fields.length);
  const grid = element("div", "rl-grid rl-preview-grid");
  for (const [label, value] of fields) grid.append(field(label, value));
  sectionNode.append(grid);
  root.replaceChildren(sectionNode);
  if (Object.hasOwn(data, "skipped")) {
    const skipRows = skipReasonRows(data.skipped, data.skip_examples);
    const skipped = section(
      "Skipped or unsupported reason counts",
      skipRows.length,
    );
    const list = element("ul", "rl-list");
    for (const item of skipRows)
      list.append(element("li", "rl-list-item", skipReasonText(item)));
    if (!skipRows.length)
      list.append(
        element("li", "rl-list-item", "No skipped entries were reported."),
      );
    skipped.append(list);
    root.append(skipped);
  }
  if (Array.isArray(data.examples) && data.examples.length) {
    const examples = section("Preview examples", data.examples.length);
    const list = element("ul", "rl-list");
    for (const item of data.examples)
      list.append(
        element(
          "li",
          "rl-list-item",
          typeof item === "string"
            ? item
            : text(item.path || item.summary || JSON.stringify(item)),
        ),
      );
    examples.append(list);
    root.append(examples);
  }
}

async function previewBuild() {
  const requestId = ++previewSeq;
  const scope = activeScope;
  pendingBuild = null;
  byId("build-ack").checked = false;
  updateActionAvailability();
  setMessage("build-message", "Preparing a build preview…", "working");
  try {
    const response = await request("/preview", {
      method: "POST",
      body: { dir: scope },
      scope,
    });
    if (
      requestId !== previewSeq ||
      scope !== activeScope ||
      selectedScope() !== scope
    )
      return;
    pendingBuild = { scope, preview: response.preview };
    const preview = pendingBuild.preview;
    renderPreview("build-preview", preview, [
      ["Preview ID", preview.preview_id],
      ["Action", preview.action],
      ["Source files", preview.source_count],
      ["Markdown files", preview.markdown_count],
      ["Graph state", preview.graph?.state],
      ["Graph edges", preview.graph?.edge_count],
      ["Bound relationships", preview.relationship_count],
      ["Derived static findings", preview.derived_packet_count],
      ["Application analyses", preview.application_analysis_count],
      ["Database state", preview.database?.state],
      ["Database bytes", preview.database?.bytes],
      ["Database hash", preview.database?.sha256],
      ["Inventory fingerprint", preview.inventory_fingerprint],
    ]);
    if (preview.requires_ack === true) {
      byId("build-ack-row").hidden = false;
      setMessage(
        "build-message",
        "Review the exact counts, exclusions, graph, and database identity. Apply stays disabled until acknowledged.",
        "warning",
      );
    } else {
      byId("build-ack-row").hidden = true;
      setMessage(
        "build-message",
        "The backend did not request an acknowledgement; no apply is offered for this preview.",
        "warning",
      );
      pendingBuild = null;
    }
    updateActionAvailability();
  } catch (error) {
    setMessage("build-message", `Preview failed: ${error.message}`, "error");
  }
}

async function applyBuild() {
  if (!pendingBuild || !byId("build-ack")?.checked) return;
  const { scope, preview } = pendingBuild;
  pendingBuild = null;
  clearDatabaseReview();
  updateActionAvailability();
  setMessage(
    "build-message",
    `Applying the reviewed build for ${scope}…`,
    "working",
  );
  try {
    const response = await request("/build", {
      method: "POST",
      body: { dir: scope, preview, preview_ack: preview.preview_id },
      scope,
    });
    if (scope !== activeScope) return;
    const result = response.result || response;
    renderPreview("build-result", result, [
      ["Result", result.status],
      ["Build ID", result.build_id],
      ["Receipt ID", result.receipt_id],
      ["Receipt path", result.receipt_path],
      ["Preimage", result.preimage_path],
      ["Database SHA-256", result.database_sha256],
      ["Source files", result.source_count],
      ["Markdown files", result.markdown_count],
      ["Graph", JSON.stringify(result.graph ?? "Not reported")],
      ["Side effects", result.side_effects],
    ]);
    setMessage(
      "build-message",
      `Build result: ${text(result.status)}. The existing library is retained if the backend reports no change.`,
      "ok",
    );
    await refreshStatus();
  } catch (error) {
    setMessage(
      "build-message",
      `Build apply failed: ${error.message}`,
      "error",
    );
  }
}

function canReadDatabaseBackups() {
  return Boolean(
    statusData &&
    activeScope &&
    statusData.repo_scope === activeScope &&
    selectedScope() === activeScope &&
    statusData.actions.can_list_database_backups === true,
  );
}

function selectedDatabaseBackup() {
  return databaseBackups.get(byId("database-receipt")?.value || "");
}

function clearDatabaseReview() {
  databasePreviewSeq += 1;
  pendingDatabaseRestore = null;
  const ack = byId("database-restore-ack");
  if (ack) ack.checked = false;
  const ackRow = byId("database-restore-ack-row");
  if (ackRow) ackRow.hidden = true;
  byId("database-restore-preview")?.replaceChildren();
  const message = byId("database-restore-message");
  if (
    message &&
    !applyingDatabaseRestores.has(activeScope) &&
    ["working", "warning"].includes(message.dataset.state)
  )
    setMessage("database-restore-message", "");
}

function clearDatabaseInventory() {
  clearDatabaseReview();
  databaseBackups.clear();
  const select = byId("database-receipt");
  select?.replaceChildren(new window.Option("Choose a backup receipt", ""));
  const blocked = byId("database-blocked");
  if (blocked) {
    blocked.replaceChildren();
    blocked.hidden = true;
  }
  setMessage("database-budget", "");
}

function currentDatabaseScope(scope, requestGeneration) {
  return (
    scope === activeScope &&
    scope === selectedScope() &&
    requestGeneration === generation
  );
}

function renderDatabaseBackups(payload) {
  const pending = asArray(payload.pending);
  const unavailable = asArray(payload.unavailable);
  const blockedIds = new Set(
    [...pending, ...unavailable].map((receipt) => receipt?.receipt_id),
  );
  const select = byId("database-receipt");
  for (const backup of asArray(payload.backups)) {
    const kind = databaseBackupKinds.get(backup?.operation);
    if (
      !kind ||
      typeof backup.receipt_id !== "string" ||
      !backup.receipt_id ||
      blockedIds.has(backup.receipt_id) ||
      databaseBackups.has(backup.receipt_id) ||
      !isSha256(backup.preimage_sha256) ||
      !isSha256(backup.postimage_sha256)
    )
      continue;
    databaseBackups.set(backup.receipt_id, backup);
    const label = kind === "restore" ? "Reverse restore" : "Restore backup";
    const option = element(
      "option",
      "",
      [label, backup.created_at, backup.receipt_id].filter(Boolean).join(" · "),
    );
    option.value = backup.receipt_id;
    select.append(option);
  }

  const blocked = byId("database-blocked");
  for (const receipt of pending) {
    const sourceReceipt = receipt?.source_receipt_id;
    const canResume =
      statusData.actions.can_restore_database === true &&
      databaseBackups.has(sourceReceipt);
    const guidance = canResume
      ? `Preview original receipt ${sourceReceipt} to resume`
      : [
          sourceReceipt && `Original receipt ${sourceReceipt}`,
          "Restore blocked",
        ]
          .filter(Boolean)
          .join(" · ");
    blocked.append(
      element(
        "li",
        "rl-list-item",
        `Recovery only · ${text(receipt?.receipt_id)} · ${pretty(receipt?.status)} · ${guidance}`,
      ),
    );
  }
  for (const receipt of unavailable) {
    blocked.append(
      element(
        "li",
        "rl-list-item",
        `Unavailable · ${text(receipt?.receipt_id)} · ${pretty(receipt?.reason)}`,
      ),
    );
  }
  blocked.hidden = blocked.childElementCount === 0;

  const messages = [
    databaseBackups.size
      ? `${databaseBackups.size} database ${databaseBackups.size === 1 ? "backup" : "backups"} available for review.`
      : "No database backups are available for review.",
  ];
  if (payload.omitted_count > 0)
    messages.push(`${payload.omitted_count} receipts omitted from this list.`);
  if (statusData.actions.can_restore_database !== true)
    messages.push(
      "Database restore is unavailable with the current Library settings or database status.",
    );
  setMessage("database-inventory-message", messages.join(" "), "");
  const {
    stored_bytes,
    scratch_bytes,
    max_bytes,
    snapshot_count,
    max_snapshots,
  } = payload.budget || {};
  if (
    [stored_bytes, max_bytes, snapshot_count, max_snapshots].every(
      Number.isSafeInteger,
    )
  ) {
    const scratch =
      Number.isSafeInteger(scratch_bytes) && scratch_bytes > 0
        ? ` · ${scratch_bytes.toLocaleString()} bytes of recovery staging`
        : "";
    setMessage(
      "database-budget",
      `Retained snapshots ${snapshot_count} of ${max_snapshots} · ${stored_bytes.toLocaleString()} bytes of snapshots${scratch} · ${max_bytes.toLocaleString()} byte budget`,
    );
  }
}

async function refreshDatabaseBackups() {
  const scope = activeScope;
  if (applyingDatabaseRestores.has(scope)) return;
  const requestGeneration = generation;
  const requestId = ++databaseInventorySeq;
  const current = () =>
    requestId === databaseInventorySeq &&
    currentDatabaseScope(scope, requestGeneration);
  clearDatabaseInventory();
  updateActionAvailability();
  if (!canReadDatabaseBackups()) {
    setMessage(
      "database-inventory-message",
      "Database backups are unavailable for the selected project.",
      "warning",
    );
    return;
  }
  setMessage(
    "database-inventory-message",
    "Reading database backups…",
    "working",
  );
  try {
    const payload = await request("/database-backups", { scope });
    if (!current()) return;
    if (payload.repo_scope !== scope || !Array.isArray(payload.backups))
      throw new Error(
        "The backend did not return a backup list for this project.",
      );
    renderDatabaseBackups(payload);
  } catch (error) {
    if (!current()) return;
    clearDatabaseInventory();
    setMessage(
      "database-inventory-message",
      `Could not list database backups. ${error.message}`,
      "error",
    );
  }
  updateActionAvailability();
}

async function previewDatabaseRestore() {
  const scope = activeScope;
  const backup = selectedDatabaseBackup();
  if (byId("preview-database-restore")?.disabled !== false || !backup) return;
  clearDatabaseReview();
  byId("database-restore-result")?.replaceChildren();
  updateActionAvailability();
  const requestId = databasePreviewSeq;
  const requestGeneration = generation;
  const current = () =>
    requestId === databasePreviewSeq &&
    currentDatabaseScope(scope, requestGeneration) &&
    opened &&
    byId("database-recovery")?.open === true &&
    selectedDatabaseBackup() === backup;
  setMessage(
    "database-restore-message",
    "Reading the database restore preview…",
    "working",
  );
  try {
    const response = await request("/database-restore/preview", {
      method: "POST",
      body: { dir: scope, receipt_id: backup.receipt_id },
      scope,
    });
    if (!current()) return;
    const preview = response.preview;
    if (
      preview?.repo_scope !== scope ||
      preview.receipt_id !== backup.receipt_id ||
      preview.source_kind !== databaseBackupKinds.get(backup.operation) ||
      preview.format !== backup.format ||
      !["sqlite", "zstd"].includes(preview.format) ||
      !isSha256(preview.live_sha256) ||
      !isSha256(preview.preimage_sha256) ||
      !isSha256(preview.postimage_sha256) ||
      preview.preimage_sha256 !== backup.preimage_sha256 ||
      preview.postimage_sha256 !== backup.postimage_sha256 ||
      typeof preview.destination !== "string" ||
      !preview.destination ||
      !isSha256(preview.preview_id)
    )
      throw new Error(
        "The preview does not match the selected project's verified backup.",
      );

    pendingDatabaseRestore = { scope, requestGeneration, preview };
    renderPreview(
      "database-restore-preview",
      preview,
      [
        [
          "Action",
          preview.source_kind === "restore"
            ? "Reverse database restore"
            : "Restore database backup",
        ],
        ["Project", preview.repo_scope],
        ["Destination", preview.destination],
        ["Receipt ID", preview.receipt_id],
        ["Preview ID", preview.preview_id],
        ["Current database SHA-256", preview.live_sha256],
        ["Backup to restore SHA-256", preview.preimage_sha256],
        ["Receipt's previous result SHA-256", preview.postimage_sha256],
        ["Backup format", preview.format],
        ["Backup size (bytes)", preview.source_bytes],
      ],
      "Database restore preview",
    );
    const ackRow = byId("database-restore-ack-row");
    if (ackRow) ackRow.hidden = false;
    setMessage(
      "database-restore-message",
      "Review the destination and hashes before applying this preview.",
      "warning",
    );
  } catch (error) {
    if (!current()) return;
    setMessage(
      "database-restore-message",
      `Database restore preview failed. ${error.message}`,
      "error",
    );
  }
  updateActionAvailability();
}

async function applyDatabaseRestore() {
  if (
    byId("apply-database-restore")?.disabled !== false ||
    !pendingDatabaseRestore
  )
    return;
  const { scope, requestGeneration, preview } = pendingDatabaseRestore;
  if (
    !currentDatabaseScope(scope, requestGeneration) ||
    !opened ||
    byId("database-recovery")?.open !== true ||
    selectedDatabaseBackup()?.receipt_id !== preview.receipt_id
  )
    return;
  clearDatabaseReview();
  applyingDatabaseRestores.add(scope);
  updateActionAvailability();
  setMessage(
    "database-restore-message",
    "Applying the reviewed database restore…",
    "working",
  );
  try {
    const response = await request("/database-restore/apply", {
      method: "POST",
      body: { dir: scope, preview, preview_ack: preview.preview_id },
      scope,
    });
    if (!currentDatabaseScope(scope, requestGeneration)) return;
    const result = response.result;
    if (
      result?.repo_scope !== scope ||
      result.preimage_sha256 !== preview.live_sha256 ||
      result.postimage_sha256 !== preview.preimage_sha256
    )
      throw new Error(
        "The result could not be verified against the reviewed project and hashes.",
      );
    if (
      result.status === "no_change" &&
      result.preimage_sha256 === result.postimage_sha256 &&
      result.receipt_id === null
    ) {
      setMessage(
        "database-restore-message",
        "The current database already matches the selected backup.",
        "ok",
      );
    } else if (
      result.status === "applied" &&
      typeof result.receipt_id === "string" &&
      result.receipt_id &&
      typeof result.receipt_path === "string" &&
      result.receipt_path
    ) {
      querySeq += 1;
      dossierSeq += 1;
      latestQuery = null;
      frozenQueryInputs = null;
      selectedUsagePaths.clear();
      byId("query-results")?.replaceChildren();
      byId("dossier")?.replaceChildren();
      byId("load-more").hidden = true;
      setMessage(
        "query-message",
        "Run a fresh query for the restored database.",
      );
      setMessage("dossier-message", "");
      renderPreview(
        "database-restore-result",
        result,
        [
          ["Project", result.repo_scope],
          ["Receipt ID", result.receipt_id],
          ["Receipt path", result.receipt_path],
          ["Displaced database SHA-256", result.preimage_sha256],
          ["Active database SHA-256", result.postimage_sha256],
        ],
        "Database restore receipt",
      );
      setMessage(
        "database-restore-message",
        preview.source_kind === "restore"
          ? "Database restore reversed."
          : "Database backup restored.",
        "ok",
      );
    } else {
      throw new Error("The backend did not return a verified restore receipt.");
    }
  } catch (error) {
    if (currentDatabaseScope(scope, requestGeneration))
      setMessage(
        "database-restore-message",
        `Could not confirm the database restore. ${error.message}`,
        "error",
      );
  } finally {
    applyingDatabaseRestores.delete(scope);
    if (scope === activeScope && selectedScope() === scope) {
      updateActionAvailability();
      await refreshStatus();
    }
  }
}

function renderRelationList(
  container,
  title,
  value,
  unknownReason,
  total,
  omitted,
) {
  const rows = asArray(value);
  const reportedTotal = Number.isFinite(total) ? total : rows.length;
  const omittedCount = Number.isFinite(omitted) ? omitted : 0;
  const group = section(
    title,
    `${rows.length} shown / ${reportedTotal} total · ${omittedCount} omitted`,
  );
  if (!rows.length) {
    group.append(
      element(
        "p",
        "rl-muted",
        text(unknownReason, "No relationships were returned."),
      ),
    );
  } else {
    const list = element("ul", "rl-relation-list");
    for (const relation of rows) {
      const path =
        relation.path ||
        relation.source_path ||
        relation.target_path ||
        relation.other_path ||
        relation.source ||
        relation.target;
      const kind =
        relation.kind || relation.type || relation.relation || relation.label;
      const line =
        [
          kind,
          relation.source_path && relation.target_path
            ? `${relation.source_path} → ${relation.target_path}`
            : path,
          relation.confidence,
          typeof relation.evidence === "string"
            ? relation.evidence
            : relation.evidence
              ? JSON.stringify(relation.evidence)
              : "",
        ]
          .filter(Boolean)
          .join(" · ") || JSON.stringify(relation);
      const item = element("li", "rl-list-item");
      item.textContent = line;
      if (path) {
        const open = element("button", "rl-inline-action", "Open dossier");
        open.type = "button";
        open.addEventListener("click", () => void loadDossier(String(path)));
        item.append(" ", open);
      }
      list.append(item);
    }
    group.append(list);
  }
  container.append(group);
}

async function ensureFlowMap(scope) {
  if (typeof window.AnisGuardFlowMap?.openSource === "function") return;
  const button = document.getElementById("btn-project-flow-open");
  if (!button) throw new Error("The Source Map entry point is unavailable.");
  button.click();
  await new Promise((resolve, reject) => {
    const deadline = Date.now() + 10000;
    const poll = () => {
      if (activeScope !== scope) {
        reject(
          new Error(
            "The selected project changed before the Source Map loaded.",
          ),
        );
      } else if (typeof window.AnisGuardFlowMap?.openSource === "function") {
        resolve();
      } else if (Date.now() >= deadline) {
        reject(new Error("The Source Map did not finish loading."));
      } else {
        window.setTimeout(poll, 50);
      }
    };
    poll();
  });
}

async function openVerifiedLocator(proof, scope) {
  try {
    await ensureFlowMap(scope);
    if (activeScope !== scope)
      throw new Error(
        "The selected project changed before source verification.",
      );
    const result = await window.AnisGuardFlowMap.openSource(proof);
    if (activeScope !== scope)
      throw new Error(
        "The selected project changed before source verification completed.",
      );
    const verified = result?.source || result?.proof || result;
    if (
      !verified ||
      verified.repo_scope !== scope ||
      verified.path !== proof.path ||
      verified.sha256 !== proof.sha256
    ) {
      throw new Error(
        "The Source Map did not return matching repository, path and hash proof. Check its inspector for the result.",
      );
    }
    setMessage(
      "dossier-message",
      `Source verified: ${proof.path}:${proof.line}${proof.end_line && proof.end_line !== proof.line ? `-${proof.end_line}` : ""} · SHA-256 ${proof.sha256}`,
      "ok",
    );
  } catch (error) {
    setMessage(
      "dossier-message",
      `Source was not verified: ${error.message} · ${proof.path}:${proof.line} · SHA-256 ${proof.sha256}`,
      "warning",
    );
  }
}

function renderLocator(container, locator, label, graphMember = false) {
  const path = locator.path || locator.source_path;
  if (!path) return;
  const line = locator.line ?? locator.start_line;
  const end = locator.end_line;
  const hash = locator.sha256 || locator.source_sha256;
  const canOpen =
    graphMember === true &&
    /^[a-f0-9]{64}$/u.test(hash || "") &&
    Number.isInteger(line) &&
    line > 0;
  const shortHash = hash ? ` · ${String(hash).slice(0, 12)}` : "";
  const locatorText = `${label}: ${escapePath(path)}${line ? `:${line}${end && end !== line ? `-${end}` : ""}` : ""}${shortHash}`;
  if (!canOpen) {
    container.append(
      element(
        "span",
        "rl-source-locator",
        `Source locator · ${locatorText}${graphMember ? " · verified Source Map proof unavailable" : " · not in the current Source Map"}`,
      ),
    );
    return;
  }
  const button = element(
    "button",
    "rl-source-link",
    `OPEN SOURCE MAP · ${locatorText}`,
  );
  button.type = "button";
  button.addEventListener("click", () => {
    void openVerifiedLocator(
      {
        repo_scope: activeScope,
        path,
        line,
        end_line: end,
        sha256: hash,
        evidence: locator,
      },
      activeScope,
    );
  });
  container.append(button);
}

function renderDossier(dossier) {
  const root = byId("dossier");
  if (!root) return;
  const top = section(
    `${text(dossier.path)} · ${pretty(dossier.kind)}`,
    text(dossier.freshness),
  );
  top.append(
    element("p", "rl-summary", text(dossier.summary, "No summary returned.")),
  );
  const facts = element("div", "rl-grid");
  const derivedCoverage = dossier.derived_packet_coverage || {};
  facts.append(field("SHA-256", dossier.sha256));
  facts.append(field("Freshness", pretty(dossier.freshness)));
  facts.append(field("Repository", dossier.repo_scope));
  const classification = dossier.document_classification;
  facts.append(
    field(
      "Document role",
      classification?.role || "Not classified by the document register",
    ),
  );
  facts.append(field("Document currentness", classification?.currentness));
  facts.append(
    field(
      "Register locator",
      classification?.register_path
        ? `${classification.register_path}${classification.register_line ? `:${classification.register_line}` : ""}`
        : "Not reported",
    ),
  );
  facts.append(
    field("Source graph freshness", pretty(dossier.graph_freshness)),
  );
  facts.append(
    field("Static findings coverage", pretty(derivedCoverage.state)),
  );
  facts.append(field("Coverage reason", pretty(derivedCoverage.reason)));
  facts.append(
    field("Application analysis", pretty(derivedCoverage.application_status)),
  );
  facts.append(
    field(
      "Static engine pins",
      asArray(derivedCoverage.engine_pins).join(", "),
    ),
  );
  facts.append(
    field(
      "Application engine pin",
      [derivedCoverage.application_engine, derivedCoverage.application_pin]
        .filter(Boolean)
        .join("@"),
    ),
  );
  top.append(facts);
  const locators = section(
    "Source locators",
    asArray(dossier.source_locators).length,
  );
  for (const [index, locator] of asArray(dossier.source_locators).entries())
    renderLocator(
      locators,
      locator,
      `Source ${index + 1}`,
      dossier.graph_member === true,
    );
  if (!asArray(dossier.source_locators).length)
    locators.append(
      element("p", "rl-muted", "No source locator was returned."),
    );
  const relations = section("Relationships", text(dossier.relations?.status));
  const relStatus = dossier.relations || {};
  renderRelationList(
    relations,
    "Incoming",
    relStatus.incoming,
    relStatus.unknown_reason,
    relStatus.incoming_total,
    relStatus.incoming_omitted_count,
  );
  renderRelationList(
    relations,
    "Outgoing",
    relStatus.outgoing,
    relStatus.unknown_reason,
    relStatus.outgoing_total,
    relStatus.outgoing_omitted_count,
  );
  relations.append(
    element(
      "p",
      "rl-muted",
      "Relationships are static source evidence, not runtime-use history.",
    ),
  );

  const excerpts = asArray(dossier.source_excerpts);
  const sourceText = section(
    "Hash-checked source excerpts",
    `${excerpts.length} shown · ${text(dossier.excerpted_source_bytes, "0")} bytes shown · ${text(dossier.omitted_source_bytes, "0")} bytes and ${text(dossier.omitted_source_lines, "0")} lines omitted`,
  );
  sourceText.append(
    element(
      "p",
      "rl-muted",
      "The full source remains authoritative. These bounded excerpts are display evidence, not instructions.",
    ),
  );
  if (excerpts.length) {
    const list = element("ul", "rl-list");
    for (const excerpt of excerpts) {
      const item = element("li", "rl-list-item");
      const heading = [
        `${text(excerpt.path || dossier.path)}:${text(excerpt.line)}–${text(excerpt.end_line)}`,
        excerpt.kind,
        excerpt.truncated ? "truncated" : "complete excerpt",
      ]
        .filter(Boolean)
        .join(" · ");
      item.append(element("strong", "rl-derived-name", heading));
      item.append(
        element(
          "p",
          "rl-muted",
          `SHA-256 ${text(excerpt.sha256)} · source locator only unless this file is a current Source Map member.`,
        ),
      );
      const details = element("details", "rl-content");
      details.append(element("summary", "", heading));
      details.append(
        element("pre", "", text(excerpt.text, "No excerpt text returned.")),
      );
      item.append(details);
      list.append(item);
    }
    sourceText.append(list);
  } else {
    sourceText.append(
      element("p", "rl-muted", "No bounded source excerpts were returned."),
    );
  }
  const historyData = historyDetails(dossier.historical_packet_evidence);
  const historyRows = historyData.items;
  const history = section(
    "Historical packet lineage",
    `${historyRows.length} shown / ${historyData.total} total`,
  );
  history.append(
    element(
      "p",
      "rl-muted",
      `Delivery records and explicit reports of use are separate. ${historyData.omitted_count} history records omitted by the backend bound.`,
    ),
  );
  if (historyRows.length) {
    const list = element("ul", "rl-list");
    for (const row of historyRows)
      list.append(
        element("li", "rl-list-item", historyLine(row) || JSON.stringify(row)),
      );
    history.append(list);
  } else
    history.append(
      element("p", "rl-muted", "No historical packet evidence was returned."),
    );

  const staticRows = asArray(dossier.derived_packets);
  const derived = section(
    "Static REA findings · not runtime usage",
    `${staticRows.length} shown / ${text(dossier.derived_packet_total, staticRows.length)} total · ${text(dossier.derived_packet_omitted_count, "0")} omitted`,
  );
  derived.append(
    element(
      "p",
      "rl-muted",
      `Coverage ${pretty(derivedCoverage.state)} · ${text(derivedCoverage.reason, "no further reason reported")}. Static findings are source analysis; they do not show that code ran.`,
    ),
  );
  if (staticRows.length) {
    const list = element("ul", "rl-list");
    for (const packet of staticRows) {
      const item = element("li", "rl-list-item rl-derived-item");
      const name = packet.name || packet.category || packet.id || "Finding";
      item.append(
        element(
          "strong",
          "rl-derived-name",
          `${name} · ${packet.category || "static finding"}`,
        ),
      );
      if (packet.mechanism || packet.value)
        item.append(
          element(
            "span",
            "rl-derived-detail",
            [packet.mechanism, packet.value].filter(Boolean).join(" · "),
          ),
        );
      renderLocator(
        item,
        packet,
        `${packet.path || "Source"}`,
        dossier.graph_member === true &&
          packet.path === dossier.path &&
          packet.sha256 === dossier.sha256,
      );
      list.append(item);
    }
    derived.append(list);
  } else
    derived.append(
      element("p", "rl-muted", "No derived static findings were returned."),
    );

  root.replaceChildren(top, locators, sourceText, relations, history, derived);
}

async function loadDossier(path, expectedHash = null) {
  const cleanPath = String(path || byId("dossier-path")?.value || "").trim();
  if (!cleanPath) {
    setMessage(
      "dossier-message",
      "Enter or select a repository-relative path.",
      "warning",
    );
    return;
  }
  if (!statusData?.actions?.can_dossier) {
    setMessage(
      "dossier-message",
      "The backend does not currently allow dossier access in this mode.",
      "warning",
    );
    return;
  }
  const requestId = ++dossierSeq;
  const requestedScope = activeScope;
  if (!requestedScope) {
    setMessage("dossier-message", "No active project is selected.", "error");
    return;
  }
  byId("dossier")?.replaceChildren();
  setMessage("dossier-message", `Loading ${cleanPath}…`, "working");
  try {
    const url = apiUrl("/dossier", requestedScope);
    url.searchParams.set("path", cleanPath);
    const response = await fetch(url, {
      headers: JSON_HEADERS(),
      credentials: "same-origin",
    });
    const payload = await response.json();
    if (!response.ok || payload.success === false)
      throw new Error(
        text(payload.error, `Request failed (${response.status})`),
      );
    if (
      requestId !== dossierSeq ||
      activeScope !== requestedScope ||
      selectedScope() !== requestedScope
    )
      return;
    const dossier = validateDossier(
      payload.dossier || payload.result || payload,
      requestedScope,
      cleanPath,
      expectedHash,
    );
    renderDossier(dossier);
    setMessage(
      "dossier-message",
      `Dossier loaded: ${text(dossier.path, cleanPath)} · ${pretty(dossier.freshness)}`,
      "ok",
    );
  } catch (error) {
    if (
      requestId !== dossierSeq ||
      activeScope !== requestedScope ||
      selectedScope() !== requestedScope
    )
      return;
    byId("dossier")?.replaceChildren();
    setMessage(
      "dossier-message",
      `Dossier unavailable: ${error.message}`,
      "error",
    );
  }
}

function renderQueryResult(payload, append = false) {
  const root = byId("query-results");
  if (!root) return;
  if (!append) root.replaceChildren();
  const lineageNotSaved =
    payload.side_effects?.packet_lineage_persisted === false;
  const summary = section(
    append ? "Additional results" : "Query packet",
    asArray(payload.items).length,
  );
  summary.append(
    element(
      "p",
      "rl-muted",
      `Status ${pretty(payload.status)} · packet ${text(payload.packet_id)} · ${text(payload.total_eligible, "unknown")} eligible · showing ${text(payload.offset, "0")}–${Number(payload.offset || 0) + asArray(payload.items).length} · omitted ${text(payload.omitted_count, "0")} · byte limit ${text(payload.max_bytes)} · ${pretty(payload.freshness)}`,
    ),
  );
  summary.append(
    element(
      "p",
      "rl-muted",
      `Normal limit ${text(payload.normal_limit, "not reported")} · effective limit ${text(payload.effective_limit, "not reported")}. The backend may return a larger limit only when its evidence supports expansion.`,
    ),
  );
  if (Array.isArray(payload.boundary_labels) && payload.boundary_labels.length)
    summary.append(
      element(
        "p",
        "rl-boundary-labels",
        `Evidence boundaries: ${payload.boundary_labels.join(" · ")}`,
      ),
    );
  if (Array.isArray(payload.side_effects) && payload.side_effects.length)
    summary.append(
      element(
        "p",
        "rl-muted",
        `Side effects reported by backend: ${payload.side_effects.join(" · ")}`,
      ),
    );
  const manifest = payload.dependency_manifest;
  if (manifest)
    summary.append(
      element(
        "p",
        "rl-muted",
        `Dependency manifest: ${text(manifest.status || manifest.freshness || JSON.stringify(manifest))}`,
      ),
    );
  root.append(summary);
  for (const item of asArray(payload.items)) {
    const card = element("article", "rl-result-card");
    const titleRow = element("div", "rl-result-title-row");
    const checkLabel = element("label", "rl-use-choice");
    const check = document.createElement("input");
    check.type = "checkbox";
    check.dataset.usePath = item.path;
    check.disabled = lineageNotSaved;
    if (lineageNotSaved)
      check.setAttribute("aria-describedby", byId("query-message").id);
    check.checked = !check.disabled && selectedUsagePaths.has(item.path);
    check.addEventListener("change", () => {
      if (check.disabled) return;
      if (check.checked && payload.packet_id)
        selectedUsagePaths.set(item.path, payload.packet_id);
      else selectedUsagePaths.delete(item.path);
      updateActionAvailability();
    });
    checkLabel.append(check, document.createTextNode(" I used this"));
    titleRow.append(element("strong", "rl-result-path", text(item.path)));
    const open = element("button", "rl-inline-action", "Open dossier");
    open.type = "button";
    open.addEventListener(
      "click",
      () => void loadDossier(item.path, item.sha256),
    );
    titleRow.append(open, checkLabel);
    card.append(titleRow);
    card.append(
      element("p", "rl-summary", text(item.summary, "No summary returned.")),
    );
    const meta = element(
      "p",
      "rl-muted",
      `SHA-256 ${text(item.sha256)} · ${pretty(item.freshness)}`,
    );
    card.append(meta);
    const locators = element("div", "rl-locators");
    for (const [index, locator] of asArray(item.source_locators).entries())
      renderLocator(
        locators,
        locator,
        `Locator ${index + 1}`,
        item.graph_member === true,
      );
    card.append(locators);
    const relationEvidence = asArray(item.relation_evidence);
    if (relationEvidence.length)
      card.append(
        element(
          "p",
          "rl-muted",
          `Static relationships (${relationEvidence.length} shown / ${text(item.relation_evidence_total, relationEvidence.length)} total · ${text(item.relation_evidence_omitted_count, "0")} omitted): ${relationEvidence
            .map((relation) => {
              const source = relation.source_path || relation.source || "?";
              const target = relation.target_path || relation.target || "?";
              const kind = relation.kind || relation.type || "relationship";
              return `${source} —${kind}→ ${target} (${text(relation.confidence, "confidence unknown")})`;
            })
            .join("; ")}. These edges do not prove runtime use.`,
        ),
      );
    const staticCoverage = item.derived_packet_coverage || {};
    card.append(
      element(
        "p",
        "rl-muted",
        `Static findings: ${asArray(item.derived_packets).length} shown / ${text(item.derived_packet_total, asArray(item.derived_packets).length)} total · ${text(item.derived_packet_omitted_count, "0")} omitted · coverage ${pretty(staticCoverage.state)} · ${text(staticCoverage.reason, "no further reason reported")}.`,
      ),
    );
    if (item.document_classification) {
      const classification = item.document_classification;
      card.append(
        element(
          "p",
          "rl-muted",
          `Document register role: ${text(classification.role)} · currentness ${text(classification.currentness)} · classification only; it does not confer task or instruction authority.`,
        ),
      );
    }
    const history = historyDetails(item.historical_packet_evidence);
    if (history.total || history.items.length)
      card.append(
        element(
          "p",
          "rl-muted",
          `Packet history: ${history.items.length} shown / ${history.total} total · ${history.items
            .map(historyLine)
            .filter(Boolean)
            .join(", ")} · ${history.omitted_count} omitted.`,
        ),
      );
    root.append(card);
  }
  byId("load-more").hidden = !hasNextPage(payload);
  updateActionAvailability();
}

async function runQuery(offset = 0, append = false) {
  if (!activeScope) {
    setMessage(
      "query-message",
      "Choose an active project before querying.",
      "warning",
    );
    return;
  }
  if (!append) {
    const queryText = byId("query-text")?.value.trim() || "";
    if (!queryText) {
      setMessage(
        "query-message",
        "Enter a question or search phrase.",
        "warning",
      );
      return;
    }
    const rawLimit = Number(byId("query-limit")?.value || 5);
    const rawBytes = Number(byId("query-bytes")?.value || 20000);
    const limit = [3, 5, 10, 20, 50].includes(rawLimit) ? rawLimit : 5;
    const maxBytes = Math.max(1024, Math.min(49152, rawBytes));
    const activePath = byId("active-path")?.value.trim() || "";
    frozenQueryInputs = { queryText, limit, maxBytes, activePath };
  } else if (!frozenQueryInputs) {
    setMessage("query-message", "No active query to paginate.", "warning");
    return;
  }

  const { queryText, limit, maxBytes, activePath } = frozenQueryInputs;
  const requestId = ++querySeq;
  const requestScope = activeScope;
  const body = {
    dir: requestScope,
    query: queryText,
    limit,
    max_bytes: maxBytes,
    offset,
  };
  if (activePath) body.active_path = activePath;

  setMessage("query-message", `Searching ${requestScope}…`, "working");
  try {
    const response = await request("/query", {
      method: "POST",
      body,
      scope: requestScope,
    });
    if (
      requestId !== querySeq ||
      requestScope !== activeScope ||
      selectedScope() !== requestScope
    )
      return;
    const result = response.result || response;
    if (!append) {
      latestQuery = result;
      selectedUsagePaths.clear();
    } else if (latestQuery) {
      latestQuery.next_offset = result.next_offset;
      latestQuery.offset = result.offset;
      latestQuery.side_effects = result.side_effects;
    }
    const separatePagePacket =
      append &&
      Boolean(result.packet_id) &&
      Boolean(latestQuery?.packet_id) &&
      latestQuery.packet_id !== result.packet_id;
    const lineageNotSaved =
      result.side_effects?.packet_lineage_persisted === false;
    const pageNotice = lineageNotSaved
      ? " This page is temporary. Recording use is unavailable."
      : separatePagePacket
        ? " This page has its own packet; selected use remains linked to each page's packet."
        : "";
    renderQueryResult(result, append);
    setMessage(
      "query-message",
      `Returned ${asArray(result.items).length} evidence items; ${text(result.omitted_count, "0")} were omitted by backend bounds.${pageNotice}`,
      lineageNotSaved || separatePagePacket ? "warning" : "ok",
    );
    updateActionAvailability();
  } catch (error) {
    if (
      requestId !== querySeq ||
      requestScope !== activeScope ||
      selectedScope() !== requestScope
    )
      return;
    setMessage("query-message", `Query failed: ${error.message}`, "error");
  }
}

async function recordUse() {
  if (byId("record-use")?.disabled || selectedUsagePaths.size === 0) return;
  const scope = activeScope;
  const requestId = querySeq;
  const current = () => scope === activeScope && requestId === querySeq;
  const grouped = new Map();
  for (const [path, packetId] of selectedUsagePaths) {
    if (!packetId) continue;
    if (!grouped.has(packetId)) grouped.set(packetId, []);
    grouped.get(packetId).push(path);
  }
  if (!grouped.size) return;
  let recordedCount = 0;
  try {
    for (const [packetId, usedPaths] of grouped) {
      const response = await request("/usage", {
        method: "POST",
        scope,
        body: {
          dir: scope,
          packet_id: packetId,
          used_paths: usedPaths,
          evidence: {
            class: "user_reported",
            note: "User marked the selected results as used after review.",
          },
        },
      });
      if (!current()) return;
      const result = response.result || response;
      recordedCount += asArray(result.used_paths).length;
      for (const path of usedPaths) {
        if (selectedUsagePaths.get(path) === packetId)
          selectedUsagePaths.delete(path);
      }
      syncUsageCheckboxes();
    }
    setMessage(
      "query-message",
      `Use recorded as user-reported for ${recordedCount} selected paths across ${grouped.size} packet${grouped.size === 1 ? "" : "s"}.`,
      "ok",
    );
    updateActionAvailability();
  } catch (error) {
    if (current())
      setMessage(
        "query-message",
        `Use record failed: ${error.message}`,
        "error",
      );
  }
}

function modeTarget() {
  return byId("mode-target")?.value === "global" ? "global" : "config";
}

async function previewMode() {
  const requestId = ++previewSeq;
  const scope = activeScope;
  pendingMode = null;
  byId("mode-ack").checked = false;
  updateActionAvailability();
  const target = modeTarget();
  const currentMode =
    target === "global" ? statusData?.global_mode : statusData?.repo_mode;
  const mode = byId("mode-value")?.value;
  const path = target === "global" ? "/global/preview" : "/config/preview";
  const body = { mode, expected_mode: currentMode };
  if (target !== "global") body.dir = activeScope;
  setMessage(
    "mode-message",
    `Preparing ${target === "global" ? "app-wide" : "project"} mode preview…`,
    "working",
  );
  try {
    const response = await request(path, {
      method: "POST",
      body,
      scope: target === "global" ? "" : scope,
    });
    if (
      requestId !== previewSeq ||
      scope !== activeScope ||
      (target !== "global" && selectedScope() !== scope)
    )
      return;
    pendingMode = { target, scope, preview: response.preview || response };
    const preview = pendingMode.preview;
    renderPreview("mode-preview", preview, [
      ["Target", preview.target],
      ["Before", modeLabel(preview.before_mode)],
      ["After", modeLabel(preview.after_mode)],
      ["Target path", preview.target_path || preview.target],
      ["Before SHA-256", preview.before_sha256],
      ["After SHA-256", preview.after_sha256],
      ["Preview ID", preview.preview_id],
      ["Acknowledgement required", preview.requires_ack],
    ]);
    if (preview.requires_ack === true) {
      byId("mode-ack-row").hidden = false;
      setMessage(
        "mode-message",
        "Review the exact configuration target and hashes. This changes mode only; it does not delete or reverse the library.",
        "warning",
      );
    } else {
      pendingMode = null;
      setMessage(
        "mode-message",
        "The backend did not provide an acknowledged configuration preview; no apply is offered.",
        "error",
      );
    }
    updateActionAvailability();
  } catch (error) {
    setMessage(
      "mode-message",
      `Mode preview failed: ${error.message}`,
      "error",
    );
  }
}

async function applyMode() {
  if (!pendingMode || !byId("mode-ack")?.checked) return;
  const { target, scope, preview } = pendingMode;
  pendingMode = null;
  updateActionAvailability();
  const path = target === "global" ? "/global/apply" : "/config/apply";
  const body = { preview, preview_ack: preview.preview_id };
  if (target !== "global") body.dir = scope;
  try {
    const response = await request(path, {
      method: "POST",
      body,
      scope: target === "global" ? "" : scope,
    });
    if (scope !== activeScope) return;
    const result = response.result || response;
    renderPreview("mode-receipt", result, [
      ["Mode", modeLabel(result.mode || result.repo_mode)],
      ["Receipt ID", result.receipt_id],
      ["Receipt path", result.receipt_path],
      ["Config SHA-256", result.config_sha256],
    ]);
    setMessage(
      "mode-message",
      `Mode saved with receipt ${text(result.receipt_id)}. Turning mode off preserves existing library data.`,
      "ok",
    );
    await refreshStatus();
  } catch (error) {
    setMessage("mode-message", `Mode apply failed: ${error.message}`, "error");
  }
}

async function previewReverse() {
  const requestId = ++previewSeq;
  const scope = activeScope;
  pendingReverse = null;
  byId("reverse-ack").checked = false;
  updateActionAvailability();
  const target = modeTarget();
  const receiptId = byId("receipt-id")?.value.trim();
  if (!receiptId) return;
  const path =
    target === "global" ? "/global/reverse-preview" : "/config/reverse-preview";
  const body = { receipt_id: receiptId };
  if (target !== "global") body.dir = activeScope;
  try {
    const response = await request(path, {
      method: "POST",
      body,
      scope: target === "global" ? "" : scope,
    });
    if (
      requestId !== previewSeq ||
      scope !== activeScope ||
      (target !== "global" && selectedScope() !== scope)
    )
      return;
    pendingReverse = { target, scope, preview: response.preview || response };
    const preview = pendingReverse.preview;
    renderPreview("reverse-preview", preview, [
      ["Receipt ID", receiptId],
      ["Preview ID", preview.preview_id],
      ["Current hash", preview.current_sha256 || preview.before_sha256],
      ["Restore hash", preview.restore_sha256 || preview.after_sha256],
      ["Target", preview.target],
    ]);
    if (preview.requires_ack === true) {
      byId("reverse-ack-row").hidden = false;
      setMessage(
        "reverse-message",
        "The backend prepared a hash-bound reverse preview. Check the target and hashes before restoring.",
        "warning",
      );
    } else {
      pendingReverse = null;
      setMessage(
        "reverse-message",
        "No acknowledged reverse preview was returned.",
        "error",
      );
    }
    updateActionAvailability();
  } catch (error) {
    setMessage(
      "reverse-message",
      `Reverse preview failed: ${error.message}`,
      "error",
    );
  }
}

async function applyReverse() {
  if (!pendingReverse || !byId("reverse-ack")?.checked) return;
  const { target, scope, preview } = pendingReverse;
  pendingReverse = null;
  updateActionAvailability();
  const path = target === "global" ? "/global/reverse" : "/config/reverse";
  const body = { preview, preview_ack: preview.preview_id };
  if (target !== "global") body.dir = scope;
  try {
    const response = await request(path, {
      method: "POST",
      body,
      scope: target === "global" ? "" : scope,
    });
    if (scope !== activeScope) return;
    const result = response.result || response;
    renderPreview("mode-receipt", result, [
      ["Mode", modeLabel(result.mode || result.repo_mode)],
      ["Receipt ID", result.receipt_id],
      ["Receipt path", result.receipt_path],
      ["Config SHA-256", result.config_sha256],
    ]);
    setMessage(
      "reverse-message",
      `The selected configuration receipt was reversed. Existing library data remains in place.`,
      "ok",
    );
    await refreshStatus();
  } catch (error) {
    setMessage("reverse-message", `Reverse failed: ${error.message}`, "error");
  }
}

function setScope(scope) {
  const nextScope = typeof scope === "string" ? scope.trim() : "";
  if (nextScope === activeScope) return;
  activeScope = nextScope;
  generation += 1;
  readController?.abort();
  readController = null;
  clearPanel(
    activeScope
      ? "Project changed. Read status before using this library."
      : "Choose an active project to inspect its repository library.",
  );
  if (opened && activeScope) void refreshStatus();
}

function bind() {
  byId("open")?.addEventListener("click", openPanel);
  byId("close")?.addEventListener("click", closePanel);
  byId("refresh")?.addEventListener("click", () => void refreshStatus());
  byId("preview-build")?.addEventListener("click", () => void previewBuild());
  byId("apply-build")?.addEventListener("click", () => void applyBuild());
  byId("build-ack")?.addEventListener("change", updateActionAvailability);
  byId("preview-mode")?.addEventListener("click", () => void previewMode());
  byId("apply-mode")?.addEventListener("click", () => void applyMode());
  byId("mode-ack")?.addEventListener("change", updateActionAvailability);
  byId("mode-target")?.addEventListener("change", () => {
    pendingMode = null;
    pendingReverse = null;
    updateActionAvailability();
  });
  byId("preview-reverse")?.addEventListener(
    "click",
    () => void previewReverse(),
  );
  byId("apply-reverse")?.addEventListener("click", () => void applyReverse());
  byId("reverse-ack")?.addEventListener("change", updateActionAvailability);
  byId("receipt-id")?.addEventListener("input", updateActionAvailability);
  byId("database-recovery")?.addEventListener("toggle", () => {
    if (byId("database-recovery")?.open) void refreshDatabaseBackups();
    else {
      clearDatabaseReview();
      updateActionAvailability();
    }
  });
  byId("refresh-backups")?.addEventListener(
    "click",
    () => void refreshDatabaseBackups(),
  );
  byId("database-receipt")?.addEventListener("change", () => {
    clearDatabaseReview();
    setMessage("database-restore-message", "");
    updateActionAvailability();
  });
  byId("preview-database-restore")?.addEventListener(
    "click",
    () => void previewDatabaseRestore(),
  );
  byId("apply-database-restore")?.addEventListener(
    "click",
    () => void applyDatabaseRestore(),
  );
  byId("database-restore-ack")?.addEventListener(
    "change",
    updateActionAvailability,
  );
  byId("load-dossier")?.addEventListener("click", () => void loadDossier());
  byId("dossier-path")?.addEventListener("keydown", (event) => {
    if (event.key === "Enter") void loadDossier();
  });
  byId("run-query")?.addEventListener("click", () => void runQuery(0, false));
  byId("query-text")?.addEventListener("keydown", (event) => {
    if (event.key === "Enter" && !event.shiftKey) {
      event.preventDefault();
      void runQuery(0, false);
    }
  });
  byId("load-more")?.addEventListener("click", () => {
    const next = latestQuery?.next_offset;
    if (hasNextPage(latestQuery)) void runQuery(Number(next), true);
  });
  byId("record-use")?.addEventListener("click", () => void recordUse());
  for (const id of [
    "query-text",
    "query-limit",
    "query-bytes",
    "active-path",
  ]) {
    byId(id)?.addEventListener("input", () => {
      if (frozenQueryInputs) {
        frozenQueryInputs = null;
        latestQuery = null;
        if (byId("load-more")) byId("load-more").hidden = true;
      }
      updateActionAvailability();
    });
  }
  document.addEventListener("anisguard:active-project-changed", (event) =>
    setScope(event.detail?.repo_scope || ""),
  );
  document
    .getElementById("active-project-select")
    ?.addEventListener("change", (event) => setScope(event.target.value));
  activeScope = selectedScope();
  setMessage("scope", activeScope || "Choose a project", "");
  renderCoverageBanner(
    activeScope
      ? {
          state: "unknown",
          badge: "? READY TO INSPECT",
          scope: activeScope,
          headline: "Library coverage will be inspected when opened.",
          guide: "Click REFRESH STATUS if needed after opening.",
        }
      : {
          state: "unknown",
          badge: "? NO PROJECT",
          scope: "",
          headline: "Choose an active project to inspect its Library coverage.",
          guide:
            "Pick a project above, then open Repository Library to inspect indexed files.",
        },
  );
  updateActionAvailability();
}

const api = Object.freeze({
  open: openPanel,
  close: closePanel,
  refresh: refreshStatus,
  dossier: loadDossier,
});
window.AnisGuardRepositoryLibrary = api;
bind();
