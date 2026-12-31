/**
 * AnisGuard Repository Records UI Module
 * Surfaces /api/repository-records browse, detail, query, and reviewed note filing.
 */

const API_ROOT = "/api/repository-records";

const JSON_HEADERS = () => ({
  "Content-Type": "application/json",
  "X-AnisGuard-Token": window.__ANISGUARD_TOKEN__ || "",
});

let currentScope = "";
let currentOffset = 0;
const PAGE_LIMIT = 15;
let activePreview = null;
let scopeGeneration = 0;
let listingRequest = 0;
let detailRequest = 0;
let previewRequest = 0;
let applyRequest = 0;
let pageFilters = null;
let pageHistory = [];
let nextPageOffset = null;

function byId(id) {
  return document.getElementById(id);
}

function selectedScope() {
  return (
    document.getElementById("active-project-select")?.value?.trim() ||
    currentScope ||
    new window.URLSearchParams(window.location.search).get("dir")?.trim() ||
    ""
  );
}

function isCurrentRequest(scope, generation, requestId, latestId) {
  return (
    requestId === latestId() &&
    generation === scopeGeneration &&
    scope === selectedScope()
  );
}

function clearDetail() {
  const drawer = byId("repository-records-detail");
  const pre = byId("repository-records-detail-content");
  const title = byId("repository-records-detail-title");
  if (drawer) drawer.hidden = true;
  if (pre) pre.textContent = "";
  if (title) title.textContent = "Record Detail";
}

function clearPreview() {
  activePreview = null;
  const previewBox = byId("repository-records-note-preview");
  const applyBtn = byId("repository-records-apply-note");
  const ackCheck = byId("repository-records-note-ack");
  if (previewBox) previewBox.hidden = true;
  if (applyBtn) applyBtn.disabled = true;
  if (ackCheck) ackCheck.checked = false;
}

function bindScope(scope) {
  if (scope === currentScope) return false;
  currentScope = scope;
  scopeGeneration += 1;
  listingRequest += 1;
  detailRequest += 1;
  previewRequest += 1;
  applyRequest += 1;
  currentOffset = 0;
  pageFilters = null;
  pageHistory = [];
  nextPageOffset = null;
  clearDetail();
  clearPreview();
  const result = byId("repository-records-note-result");
  if (result) {
    result.hidden = true;
    result.textContent = "";
  }
  renderRecordsList([], []);
  renderPagination({ total_count: 0, next_offset: null });
  return true;
}

function noteArguments() {
  return {
    kind: byId("rr-note-kind")?.value || "decision",
    summary: byId("rr-note-summary")?.value?.trim() || "",
    evidence: byId("rr-note-evidence")?.value?.trim() || "",
    confidence: byId("rr-note-confidence")?.value || "verified",
    next_step: byId("rr-note-next-step")?.value?.trim() || "",
    reviewer: byId("rr-note-reviewer")?.value?.trim() || "",
  };
}

function sameNoteArguments(left, right) {
  return JSON.stringify(left) === JSON.stringify(right);
}

function disablePagination() {
  for (const id of ["repository-records-prev", "repository-records-next"]) {
    const button = byId(id);
    if (button) button.disabled = true;
  }
}

function setMessage(text, state = "normal") {
  const el = byId("repository-records-message");
  if (!el) return;
  el.textContent = text;
  el.setAttribute("data-state", state);
}

function escapeHtml(str) {
  if (!str) return "";
  return String(str)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#039;");
}

async function request(path, options = {}) {
  const res = await fetch(path, {
    headers: { ...JSON_HEADERS(), ...(options.headers || {}) },
    ...options,
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    throw new Error(data.error || `HTTP ${res.status}: ${res.statusText}`);
  }
  return data;
}

export async function loadRecords(offset = 0, filters = null, history = []) {
  const scope = selectedScope();
  if (!scope) {
    setMessage("Select a repository to inspect its memory records.", "warning");
    return;
  }
  bindScope(scope);
  const generation = scopeGeneration;
  const requestId = ++listingRequest;

  const scopeDisplay = byId("repository-records-scope");
  if (scopeDisplay) scopeDisplay.textContent = scope;

  const selection = filters || {
    tier: byId("repository-records-tier")?.value || "all",
    kind: byId("repository-records-kind")?.value?.trim() || "",
    status: byId("repository-records-status")?.value || "",
    pending: Boolean(byId("repository-records-pending")?.checked),
    query: byId("repository-records-search-input")?.value?.trim() || "",
    limit: PAGE_LIMIT,
  };

  setMessage("Loading records…", "working");
  disablePagination();

  try {
    const params = new window.URLSearchParams({
      repo_scope: scope,
      tier: selection.tier,
      offset: String(offset),
      limit: String(selection.limit),
      include_pending: String(selection.pending),
    });
    if (selection.kind) params.set("kind", selection.kind);
    if (selection.status) params.set("status", selection.status);
    if (selection.query) params.set("query", selection.query);

    const data = await request(`${API_ROOT}?${params.toString()}`);
    if (!isCurrentRequest(scope, generation, requestId, () => listingRequest))
      return;
    currentOffset = data.offset ?? offset;
    pageFilters = { ...selection };
    pageHistory = [...history];

    renderStatusGrid(data);
    const headerTitle = byId("repository-records-header-title");
    if (headerTitle) {
      headerTitle.textContent = selection.query
        ? "RECORD INVENTORY (TEXT-FILTERED)"
        : "RECORD INVENTORY";
    }
    renderRecordsList(data.records || [], data.pending_candidates || []);
    renderPagination(data);

    setMessage(
      `Displaying ${data.records?.length || 0} of ${data.total_count || 0} durable record(s)${
        data.pending_candidates?.length
          ? ` and ${data.pending_candidates.length} pending candidate(s)`
          : ""
      }.`,
      "ok",
    );
  } catch (err) {
    if (!isCurrentRequest(scope, generation, requestId, () => listingRequest))
      return;
    setMessage(`Error loading records: ${err.message}`, "error");
    renderRecordsList([], []);
    pageHistory = [];
    renderPagination({ total_count: 0, next_offset: null });
  }
}

function renderStatusGrid(data) {
  const memEnabledEl = byId("rr-stat-memory-enabled");
  if (memEnabledEl) {
    memEnabledEl.textContent = data.memory_enabled ? "ENABLED" : "INACTIVE";
    memEnabledEl.style.color = data.memory_enabled
      ? "var(--accent)"
      : "var(--amber)";
  }

  const hashes = data.source_hashes || {};
  const coreEl = byId("rr-stat-core-hash");
  if (coreEl)
    coreEl.textContent = hashes.core ? hashes.core.slice(0, 12) + "…" : "NONE";

  const episodicEl = byId("rr-stat-episodic-hash");
  if (episodicEl)
    episodicEl.textContent = hashes.episodic
      ? hashes.episodic.slice(0, 12) + "…"
      : "NONE";

  const archivalEl = byId("rr-stat-archival-hash");
  if (archivalEl)
    archivalEl.textContent = hashes.archival
      ? hashes.archival.slice(0, 12) + "…"
      : "NONE";
}

function renderRecordsList(records, pendingCandidates) {
  const container = byId("repository-records-list");
  if (!container) return;
  container.innerHTML = "";

  if (records.length === 0 && pendingCandidates.length === 0) {
    container.innerHTML = `<div class="rr-empty">No repository memory records matched the selected tier and filters.</div>`;
    return;
  }

  // Render pending candidates first if any
  for (const cand of pendingCandidates) {
    const card = document.createElement("div");
    card.className = "rr-card";
    card.innerHTML = `
      <div class="rr-card-top">
        <div class="rr-badges">
          <span class="rr-badge rr-badge-pending">CANDIDATE</span>
          <span class="rr-badge rr-badge-kind">${escapeHtml(cand.status || "unreviewed")}</span>
        </div>
        <button type="button" class="rr-btn" data-candidate-id="${escapeHtml(cand.candidate_id)}">INSPECT CANDIDATE</button>
      </div>
      <div class="rr-card-summary">Candidate ID: ${escapeHtml(cand.candidate_id)}</div>
      <div class="rr-card-meta">
        <span>Promotion: ${escapeHtml(cand.promotion || "manual_review")}</span>
        <span>SHA: ${escapeHtml(cand.sha256?.slice(0, 16) || "none")}…</span>
      </div>
    `;
    card
      .querySelector("button")
      ?.addEventListener("click", () =>
        inspectCandidateDetail(cand.candidate_id),
      );
    container.appendChild(card);
  }

  // Render durable records
  for (const record of records) {
    const card = document.createElement("div");
    card.className = "rr-card";

    const safeTier = /^[a-z0-9_-]+$/i.test(String(record.tier || ""))
      ? String(record.tier)
      : "episodic";
    const tierClass = `rr-badge-${safeTier}`;
    const locator = record.source
      ? `${record.source.path}#L${record.source.line_start}-${record.source.line_end}`
      : "unknown";

    card.innerHTML = `
      <div class="rr-card-top">
        <div class="rr-badges">
          <span class="rr-badge ${tierClass}">${escapeHtml(record.tier || "episodic")}</span>
          <span class="rr-badge rr-badge-kind">${escapeHtml(record.kind || "reference")}</span>
          <span class="rr-badge rr-badge-status">${escapeHtml(record.status || "active")}</span>
        </div>
        <button type="button" class="rr-btn" data-record-id="${escapeHtml(record.record_id)}">VIEW DETAIL</button>
      </div>
      <div class="rr-card-summary">${escapeHtml(record.summary || "No summary")}</div>
      <div class="rr-card-meta">
        <span class="rr-locator" title="Source locator">${escapeHtml(locator)}</span>
        <span title="Record SHA-256">SHA: ${escapeHtml(record.sha256?.slice(0, 12) || "")}…</span>
      </div>
    `;

    card
      .querySelector("button")
      ?.addEventListener("click", () => inspectRecordDetail(record));
    container.appendChild(card);
  }
}

async function inspectRecordDetail(record) {
  const drawer = byId("repository-records-detail");
  const pre = byId("repository-records-detail-content");
  const title = byId("repository-records-detail-title");
  if (!drawer || !pre) return;

  const scope = selectedScope();
  bindScope(scope);
  const generation = scopeGeneration;
  const requestId = ++detailRequest;
  drawer.hidden = false;
  pre.textContent = "Loading exact record detail from repository source…";
  if (title) title.textContent = `Record Detail: ${record.record_id}`;

  try {
    const params = new window.URLSearchParams({
      repo_scope: scope,
      tier: record.tier,
      record_id: record.record_id,
      record_sha256: record.sha256,
      source_sha256: record.source.sha256,
    });
    const data = await request(`${API_ROOT}/detail?${params.toString()}`);
    if (!isCurrentRequest(scope, generation, requestId, () => detailRequest))
      return;
    if (data.record) {
      pre.textContent =
        data.record.content || JSON.stringify(data.record, null, 2);
    } else {
      pre.textContent = "No content returned.";
    }
  } catch (err) {
    if (!isCurrentRequest(scope, generation, requestId, () => detailRequest))
      return;
    pre.textContent = `Error loading record detail: ${err.message}`;
  }
}

async function inspectCandidateDetail(candidateId) {
  const drawer = byId("repository-records-detail");
  const pre = byId("repository-records-detail-content");
  const title = byId("repository-records-detail-title");
  if (!drawer || !pre) return;

  const scope = selectedScope();
  bindScope(scope);
  const generation = scopeGeneration;
  const requestId = ++detailRequest;
  drawer.hidden = false;
  pre.textContent = "Loading candidate detail…";
  if (title) title.textContent = `Candidate Detail: ${candidateId}`;

  try {
    const params = new window.URLSearchParams({
      repo_scope: scope,
      candidate_id: candidateId,
    });
    const data = await request(`${API_ROOT}/detail?${params.toString()}`);
    if (!isCurrentRequest(scope, generation, requestId, () => detailRequest))
      return;
    pre.textContent = JSON.stringify(data, null, 2);
  } catch (err) {
    if (!isCurrentRequest(scope, generation, requestId, () => detailRequest))
      return;
    pre.textContent = `Error loading candidate detail: ${err.message}`;
  }
}

function renderPagination(data) {
  const info = byId("repository-records-page-info");
  const prevBtn = byId("repository-records-prev");
  const nextBtn = byId("repository-records-next");

  const total = data.total_count || 0;
  const count = data.records?.length || 0;
  const start = count === 0 ? 0 : currentOffset + 1;
  const end = count === 0 ? 0 : Math.min(currentOffset + count, total);
  nextPageOffset = data.next_offset ?? null;

  if (info) info.textContent = `${start}–${end} of ${total}`;

  if (prevBtn) prevBtn.disabled = pageHistory.length === 0;
  if (nextBtn) nextBtn.disabled = nextPageOffset === null;
}

export async function runNativeQuery() {
  const scope = selectedScope();
  bindScope(scope);
  const query = byId("repository-records-search-input")?.value?.trim();
  const tier = byId("repository-records-tier")?.value;
  const selectedTier = tier === "all" ? "episodic" : tier;

  if (!scope || !query) {
    setMessage("Enter search terms to run a native memory search.", "warning");
    return;
  }

  setMessage(
    `Executing native BM25 query on ${selectedTier} memory…`,
    "working",
  );
  const generation = scopeGeneration;
  const requestId = ++listingRequest;
  disablePagination();

  try {
    const data = await request(`${API_ROOT}/query`, {
      method: "POST",
      body: JSON.stringify({
        repo_scope: scope,
        query,
        tier: selectedTier,
      }),
    });

    if (!isCurrentRequest(scope, generation, requestId, () => listingRequest))
      return;

    const headerTitle = byId("repository-records-header-title");
    if (headerTitle) {
      headerTitle.textContent = "NATIVE BM25 SEARCH RESULTS (RANKED)";
    }
    renderRecordsList(data.records || [], []);
    currentOffset = Number.isInteger(data.offset) ? data.offset : 0;
    pageFilters = {
      tier: selectedTier,
      query,
      kind: "",
      status: "",
      pending: false,
      limit: data.limit || PAGE_LIMIT,
    };
    pageHistory = [];
    renderPagination(data);

    const ack = data.native_acknowledgement || {};
    setMessage(
      `Native BM25 search matched ${data.records?.length || 0} record(s) on ${selectedTier} memory. (Native ack: ${
        ack.operation_success ? "success" : "failed"
      })`,
      "ok",
    );
  } catch (err) {
    if (!isCurrentRequest(scope, generation, requestId, () => listingRequest))
      return;
    setMessage(`Native search failed: ${err.message}`, "error");
    renderRecordsList([], []);
    pageHistory = [];
    renderPagination({ total_count: 0, next_offset: null });
  }
}

export async function previewNote() {
  const scope = selectedScope();
  bindScope(scope);
  if (!scope) {
    setMessage("Select a repository before previewing a note.", "warning");
    return;
  }

  const note = noteArguments();
  const { summary, evidence, reviewer } = note;

  if (!summary || !evidence || !reviewer) {
    setMessage(
      "Summary, Evidence and Reviewer are required fields.",
      "warning",
    );
    return;
  }

  setMessage("Generating reviewed note preview…", "working");
  const previewBox = byId("repository-records-note-preview");
  const applyBtn = byId("repository-records-apply-note");
  const ackCheck = byId("repository-records-note-ack");
  const generation = scopeGeneration;
  const requestId = ++previewRequest;
  clearPreview();

  try {
    const data = await request(`${API_ROOT}/preview`, {
      method: "POST",
      body: JSON.stringify({
        repo_scope: scope,
        note,
      }),
    });

    if (
      !isCurrentRequest(scope, generation, requestId, () => previewRequest) ||
      !sameNoteArguments(note, noteArguments())
    )
      return;

    activePreview = { preview: data.preview, scope, generation, note };

    if (previewBox) {
      previewBox.hidden = false;
      const previewIdEl = byId("rr-preview-id");
      if (previewIdEl)
        previewIdEl.textContent = activePreview.preview.preview_id;

      const expEl = byId("rr-preview-expires");
      if (expEl)
        expEl.textContent = new Date(
          activePreview.preview.expires_at,
        ).toLocaleTimeString();

      const reviewerEl = byId("rr-preview-reviewer");
      if (reviewerEl) reviewerEl.textContent = activePreview.preview.reviewer;
      const argumentsEl = byId("rr-preview-arguments");
      if (argumentsEl)
        argumentsEl.textContent = JSON.stringify(
          data.preview.arguments,
          null,
          2,
        );
    }

    if (ackCheck) ackCheck.checked = false;
    if (applyBtn) applyBtn.disabled = true;

    setMessage(
      "Reviewed note preview generated. Acknowledge and apply to record checkpoint.",
      "ok",
    );
  } catch (err) {
    if (!isCurrentRequest(scope, generation, requestId, () => previewRequest))
      return;
    setMessage(`Preview failed: ${err.message}`, "error");
    if (previewBox) previewBox.hidden = true;
  }
}

export async function applyNote() {
  const scope = selectedScope();
  if (
    !activePreview ||
    !scope ||
    activePreview.scope !== scope ||
    activePreview.generation !== scopeGeneration ||
    !sameNoteArguments(activePreview.note, noteArguments())
  ) {
    clearPreview();
    setMessage("No active note preview to apply.", "warning");
    return;
  }

  const ackCheck = byId("repository-records-note-ack");
  if (!ackCheck?.checked) {
    setMessage(
      "You must check the acknowledgement checkbox before applying.",
      "warning",
    );
    return;
  }

  setMessage(
    "Applying reviewed note to episodic repository memory…",
    "working",
  );
  const generation = scopeGeneration;
  const requestId = ++applyRequest;
  const reviewedPreview = activePreview;

  try {
    const data = await request(`${API_ROOT}/apply`, {
      method: "POST",
      body: JSON.stringify({
        repo_scope: scope,
        preview: reviewedPreview.preview,
        preview_ack: reviewedPreview.preview.preview_id,
      }),
    });
    if (
      !isCurrentRequest(scope, generation, requestId, () => applyRequest) ||
      activePreview !== reviewedPreview ||
      !sameNoteArguments(reviewedPreview.note, noteArguments())
    )
      return;

    const result = data.result || {};
    const resultBox = byId("repository-records-note-result");
    if (resultBox) {
      resultBox.hidden = false;
      resultBox.innerHTML = `
        <div class="rr-native-ack">
          <strong>✓ Checkpoint Recorded!</strong><br />
          Receipt ID: <code>${escapeHtml(result.receipt_id)}</code><br />
          Native ack: <code>${escapeHtml(result.native_acknowledgement?.operation)}</code> (Success: ${escapeHtml(String(result.native_acknowledgement?.operation_success))})
        </div>
      `;
    }

    setMessage(`Note filed successfully! Receipt: ${result.receipt_id}`, "ok");
    clearPreview();

    // Refresh records
    loadRecords(0);
  } catch (err) {
    if (!isCurrentRequest(scope, generation, requestId, () => applyRequest))
      return;
    setMessage(`Apply failed: ${err.message}`, "error");
  }
}

export function initRepositoryRecords() {
  const panel = byId("repository-records-panel");
  const openBtn = byId("repository-records-open");
  const closeBtn = byId("repository-records-close");

  openBtn?.addEventListener("click", () => {
    if (!panel) return;
    const isHidden = panel.hidden;
    panel.hidden = !isHidden;
    openBtn.setAttribute("aria-expanded", String(isHidden));
    if (isHidden) {
      loadRecords(0);
      panel.scrollIntoView({ behavior: "smooth" });
    }
  });

  closeBtn?.addEventListener("click", () => {
    if (!panel) return;
    panel.hidden = true;
    openBtn?.setAttribute("aria-expanded", "false");
  });

  byId("repository-records-refresh")?.addEventListener("click", () =>
    loadRecords(currentOffset, pageFilters, pageHistory),
  );
  byId("repository-records-tier")?.addEventListener("change", () =>
    loadRecords(0),
  );
  byId("repository-records-status")?.addEventListener("change", () =>
    loadRecords(0),
  );
  byId("repository-records-kind")?.addEventListener("change", () =>
    loadRecords(0),
  );
  byId("repository-records-kind")?.addEventListener("keydown", (e) => {
    if (e.key === "Enter") {
      e.preventDefault();
      loadRecords(0);
    }
  });
  byId("repository-records-pending")?.addEventListener("change", () =>
    loadRecords(0),
  );

  byId("repository-records-search-btn")?.addEventListener(
    "click",
    runNativeQuery,
  );
  byId("repository-records-search-input")?.addEventListener("keydown", (e) => {
    if (e.key === "Enter") {
      e.preventDefault();
      runNativeQuery();
    }
  });

  byId("repository-records-reset")?.addEventListener("click", () => {
    const search = byId("repository-records-search-input");
    const kind = byId("repository-records-kind");
    if (search) search.value = "";
    if (kind) kind.value = "";
    const headerTitle = byId("repository-records-header-title");
    if (headerTitle) headerTitle.textContent = "RECORD INVENTORY";
    loadRecords(0);
  });

  byId("repository-records-prev")?.addEventListener("click", () => {
    if (pageHistory.length && pageFilters)
      return loadRecords(
        pageHistory.at(-1),
        pageFilters,
        pageHistory.slice(0, -1),
      );
  });

  byId("repository-records-next")?.addEventListener("click", () => {
    if (nextPageOffset !== null && pageFilters)
      return loadRecords(nextPageOffset, pageFilters, [
        ...pageHistory,
        currentOffset,
      ]);
  });

  byId("repository-records-detail-close")?.addEventListener("click", () => {
    const drawer = byId("repository-records-detail");
    if (drawer) drawer.hidden = true;
  });

  byId("repository-records-preview-note")?.addEventListener(
    "click",
    previewNote,
  );
  byId("repository-records-apply-note")?.addEventListener("click", applyNote);

  for (const id of [
    "rr-note-kind",
    "rr-note-summary",
    "rr-note-evidence",
    "rr-note-confidence",
    "rr-note-next-step",
    "rr-note-reviewer",
  ]) {
    for (const eventName of ["input", "change"]) {
      byId(id)?.addEventListener(eventName, () => {
        previewRequest += 1;
        applyRequest += 1;
        clearPreview();
      });
    }
  }

  byId("repository-records-note-ack")?.addEventListener("change", (e) => {
    const applyBtn = byId("repository-records-apply-note");
    if (applyBtn) applyBtn.disabled = !e.target.checked;
  });

  document.addEventListener("anisguard:active-project-changed", () => {
    bindScope(selectedScope());
    if (panel && !panel.hidden) {
      loadRecords(0);
    }
  });
}

if (document.readyState === "loading") {
  document.addEventListener("DOMContentLoaded", initRepositoryRecords);
} else {
  initRepositoryRecords();
}
