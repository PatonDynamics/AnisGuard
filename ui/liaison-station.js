(() => {
  "use strict";

  const actionLabels = {
    wake: "Wake now",
    pause: "Pause",
    resume: "Resume",
    stop: "Stop work",
    reconcile: "Check interrupted work",
  };

  const displayState = (value) =>
    String(value || "unknown").replaceAll(/[-_]/g, " ");
  const isHash = (value) =>
    typeof value === "string" && /^[a-f0-9]{64}$/.test(value);
  const auditGateNames = ["Syntax", "Call Invariants", "6 Shields", "Tests"];
  const auditGateThemes = {
    pass: "implemented",
    fail: "retired",
    unknown: "partial",
  };
  const providers = {
    codex: "Codex",
    antigravity: "Antigravity",
    peerworkstation: "Peer Workstation",
  };
  const circuitLimits = {
    provider_has_no_managed_edit_proof:
      "This provider has no managed edit proof for the four-gate audit.",
    focused_tests_unselected: "No focused tests were selected for this worker.",
    managed_edit_proof_missing:
      "This request has no journaled managed edit for the four-gate audit.",
  };
  const requiresAudit = (worker) =>
    worker.execution_provider === "codex" &&
    worker.circuit_test_paths?.length > 0;

  function create(tag, text) {
    const element = document.createElement(tag);
    if (text !== undefined) element.textContent = text;
    return element;
  }

  function timestamp(value) {
    const date = new Date(value);
    return Number.isFinite(date.getTime()) ? date.toLocaleString() : "";
  }

  function parseMillis(value) {
    if (!value) return -Infinity;
    const ms = Date.parse(value);
    return Number.isFinite(ms) ? ms : -Infinity;
  }

  function truncateText(value, maxLength = 220) {
    const text = String(value || "")
      .trim()
      .replaceAll(/\s+/g, " ");
    if (!text || text.length <= maxLength) return text;
    return text.slice(0, maxLength - 1).trimEnd() + "…";
  }

  function statusTone(value) {
    const normalized = String(value || "")
      .toLowerCase()
      .replaceAll("_", "-");
    if (
      [
        "completed",
        "accepted",
        "running",
        "available",
        "pass",
        "ready",
      ].includes(normalized)
    )
      return "ok";
    if (
      [
        "working",
        "armed",
        "claimed",
        "awaiting-review",
        "reconciling",
        "dispatching",
        "reserved",
        "active",
      ].includes(normalized)
    )
      return "active";
    if (
      [
        "paused",
        "needs-work",
        "expired",
        "awaiting-approval",
        "stopping",
        "needs-reconciliation",
        "reconciliation-required",
        "partial",
        "unknown",
      ].includes(normalized)
    )
      return "warn";
    if (
      [
        "failed",
        "cancelled",
        "stopped",
        "stop-unconfirmed",
        "uncertain",
        "unavailable",
        "binding-mismatch",
        "missing",
        "result-mismatch",
        "fail",
        "offline",
      ].includes(normalized)
    )
      return "error";
    return "muted";
  }

  function statusBadge(label, tone = "muted") {
    const badge = create("span", label);
    badge.className = "liaison-station-badge";
    badge.dataset.tone = tone;
    return badge;
  }

  function installStationStyles() {
    if (document.getElementById("liaison-station-enhanced-styles")) return;
    const style = document.createElement("style");
    style.id = "liaison-station-enhanced-styles";
    style.textContent = `
.liaison-station-body > .liaison-recorded-jobs {
  grid-column: 1 / -1;
}
.liaison-station-overview {
  margin: 0.7rem 0 0.85rem;
  display: grid;
  gap: 0.65rem;
}
.liaison-station-overview-top {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 0.45rem;
}
.liaison-station-explainer {
  margin: 0;
  color: var(--text-2, #9aa3b2);
  font-size: 0.86rem;
  line-height: 1.45;
}
.liaison-station-metrics {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(132px, 1fr));
  gap: 0.55rem;
  margin: 0;
}
.liaison-station-metric {
  min-width: 0;
  padding: 0.55rem 0.7rem;
  border: 1px solid var(--steel-2, #262c37);
  border-radius: var(--radius-sm, 10px);
  background: var(--bg-0, #0d0f14);
}
.liaison-station-metric dt {
  color: var(--text-2, #9aa3b2);
  font-size: 0.7rem;
  font-weight: 700;
  letter-spacing: 0.05em;
  text-transform: uppercase;
}
.liaison-station-metric dd {
  margin: 0.22rem 0 0;
  color: var(--text-1, #e8eaf0);
  font-family: var(--font-mono, monospace);
  font-size: 0.82rem;
  font-weight: 600;
  overflow-wrap: anywhere;
}
.liaison-station-badge {
  display: inline-flex;
  align-items: center;
  gap: 0.3rem;
  padding: 0.16rem 0.52rem;
  border-radius: 999px;
  border: 1px solid var(--steel-1, #3a4150);
  background: var(--bg-0, #0d0f14);
  color: var(--text-2, #9aa3b2);
  font-family: var(--font-mono, monospace);
  font-size: 0.72rem;
  font-weight: 600;
  letter-spacing: 0.02em;
}
.liaison-station-badge[data-tone="ok"] {
  border-color: var(--accent-dim, #2f9e58);
  background: var(--accent-soft, rgba(74, 222, 128, 0.14));
  color: var(--accent, #4ade80);
}
.liaison-station-badge[data-tone="active"] {
  border-color: var(--cyan, #22d3ee);
  background: var(--cyan-soft, rgba(34, 211, 238, 0.12));
  color: var(--cyan, #22d3ee);
}
.liaison-station-badge[data-tone="warn"] {
  border-color: var(--amber, #fbbf24);
  background: var(--amber-soft, rgba(251, 191, 36, 0.12));
  color: var(--amber, #fbbf24);
}
.liaison-station-badge[data-tone="error"] {
  border-color: var(--red, #f87171);
  background: var(--red-soft, rgba(248, 113, 113, 0.12));
  color: var(--red, #f87171);
}
.liaison-station-muted-hint {
  margin: 0.45rem 0 0;
  color: var(--text-2, #9aa3b2);
  font-size: 0.84rem;
}
.liaison-station-jobs-list {
  list-style: none;
  padding: 0;
  margin: 0.65rem 0 0;
  display: grid;
  gap: 0.55rem;
}
.liaison-station-job-card {
  min-width: 0;
  padding: 0.7rem 0.85rem;
  border: 1px solid var(--steel-2, #262c37);
  border-radius: var(--radius-sm, 10px);
  background: var(--bg-0, #0d0f14);
}
.liaison-station-job-head {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 0.4rem 0.65rem;
}
.liaison-station-job-title {
  margin: 0;
  color: var(--text-1, #e8eaf0);
  font-size: 0.88rem;
  font-weight: 700;
  overflow-wrap: anywhere;
}
.liaison-station-job-pills {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 0.35rem;
}
.liaison-station-job-meta {
  margin: 0.3rem 0 0;
  color: var(--text-2, #9aa3b2);
  font-family: var(--font-mono, monospace);
  font-size: 0.75rem;
  overflow-wrap: anywhere;
}
.liaison-station-job-outcome {
  margin: 0.35rem 0 0;
  color: var(--text-1, #e8eaf0);
  font-size: 0.83rem;
  line-height: 1.4;
  overflow-wrap: anywhere;
}
.liaison-station-empty-guide {
  margin: 0.6rem 0 0;
  padding: 0.7rem 0.85rem;
  border: 1px dashed var(--steel-1, #3a4150);
  border-radius: var(--radius-sm, 10px);
  background: var(--bg-0, #0d0f14);
}
.liaison-station-empty-guide ol {
  margin: 0.4rem 0 0;
  padding-inline-start: 1.25rem;
  color: var(--text-2, #9aa3b2);
  font-size: 0.84rem;
  line-height: 1.45;
}
.liaison-station-event-row {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 0.35rem 0.5rem;
  margin-bottom: 0.35rem;
}
@media (prefers-reduced-motion: no-preference) {
  .liaison-station-overview[data-checking="true"] .liaison-station-badge {
    animation: liaison-station-checking 1.4s ease-in-out infinite;
  }
}
@keyframes liaison-station-checking {
  0%, 100% { opacity: 1; }
  50% { opacity: 0.55; }
}
`;
    document.head.append(style);
  }

  function triggerText(trigger) {
    return trigger?.kind === "time"
      ? `Scheduled for ${timestamp(trigger.at)}`
      : "Starts when you wake it";
  }

  async function handoffRequest(scope, query, signal) {
    const params = new window.URLSearchParams({ dir: scope, ...query });
    const response = await fetch("/api/liaison/handoffs?" + params.toString(), {
      signal,
      headers: { "X-AnisGuard-Token": window.__ANISGUARD_TOKEN__ || "" },
    });
    const value = await response.json();
    if (!response.ok || value.success !== true || value.repo_scope !== scope)
      throw new Error(value.error || "The board did not verify this project.");
    return value;
  }

  async function readHandoff(scope, summary, signal) {
    const encoder = new TextEncoder();
    const pages = [];
    let offset = 0;
    do {
      const value = await handoffRequest(
        scope,
        {
          operation: "read_handoff",
          handoff_id: summary.handoff_id,
          offset: String(offset),
        },
        signal,
      );
      if (
        value.handoff?.handoff_id !== summary.handoff_id ||
        value.body_sha256 !== summary.body_sha256 ||
        value.body_bytes !== summary.body_bytes ||
        value.offset !== offset ||
        typeof value.markdown_body !== "string"
      )
        throw new Error("The handoff changed while reading.");
      pages.push(value.markdown_body);
      const end = offset + encoder.encode(value.markdown_body).length;
      if (value.next_offset === null && end === summary.body_bytes) break;
      if (
        end <= offset ||
        end >= summary.body_bytes ||
        value.next_offset !== end
      )
        throw new Error("The board returned an invalid handoff page.");
      offset = end;
    } while (pages.length < 64);
    const text = pages.join("");
    const bytes = encoder.encode(text);
    const digest = await window.crypto.subtle.digest("SHA-256", bytes);
    const hash = Array.from(new Uint8Array(digest), (byte) =>
      byte.toString(16).padStart(2, "0"),
    ).join("");
    if (bytes.length !== summary.body_bytes || hash !== summary.body_sha256)
      throw new Error("The handoff bytes failed verification.");
    return text;
  }

  function markdownContent(text) {
    const output = document.createDocumentFragment();
    const lines = text.split(/\r?\n/);
    if (lines.length > 2500) {
      const pre = create("pre", text);
      pre.className = "liaison-station-result";
      output.append(pre);
      return output;
    }
    let block;
    let fence;
    for (const line of lines) {
      const delimiter = line.match(/^\s*(`{3,}|~{3,})/u)?.[1];
      if (fence) {
        if (
          new RegExp("^\\s*" + fence[0] + "{" + fence.length + ",}\\s*$").test(
            line,
          )
        ) {
          fence = block = undefined;
        } else {
          block.append(document.createTextNode(line + "\n"));
        }
      } else if (delimiter) {
        fence = delimiter;
        block = create("code");
        const pre = create("pre");
        pre.className = "liaison-station-result";
        pre.append(block);
        output.append(pre);
      } else {
        const title = line.match(/^#{1,6}\s+(.+)$/u);
        const item = line.match(/^\s*(?:[-*+]|[0-9]+\.)\s+(.+)$/u);
        if (title) output.append(create("h4", title[1]));
        else if (item) output.append(create("p", "• " + item[1]));
        else if (line.trim()) output.append(create("p", line));
      }
    }
    return output;
  }

  function createHandoffFeed(after, onUpdate) {
    const panel = create("section");
    panel.className = "liaison-station-panel liaison-handoff-feed";
    const heading = create("h3", "Cross-AI Handoff Feed (MCP)");
    heading.id = "liaison-handoff-heading";
    panel.setAttribute("aria-labelledby", heading.id);
    const copy = create("button", "Copy “Check Liaison Board” cue");
    copy.type = "button";
    const status = create("p");
    status.setAttribute("role", "status");
    const list = create("div");
    const olderButton = create("button", "Load older handoffs");
    olderButton.type = "button";
    olderButton.hidden = true;
    const activity = create("ol");
    activity.setAttribute("aria-label", "Recent peer handoffs");
    activity.hidden = true;
    after.append(activity);
    panel.append(heading, copy, status, list, olderButton);
    after.after(panel);
    const entries = new Map();
    const historical = new Map();
    let recent = [];
    let initialCursor = null;
    let olderCursor;
    let olderPages = 0;
    let boardRevision;
    let active;
    let reading;
    let last = "";
    let requestEpoch = 0;

    function receiveRows(rows, next) {
      if (!Array.isArray(rows) || (next !== null && !Number.isInteger(next)))
        throw new Error("The board returned an invalid handoff list.");
      if (
        !rows.every(
          (row) =>
            row &&
            typeof row.handoff_id === "string" &&
            typeof row.title === "string" &&
            isHash(row.body_sha256) &&
            Number.isInteger(row.body_bytes) &&
            row.body_bytes > 0 &&
            row.body_bytes <= 65536 &&
            Number.isInteger(row.sequence),
        )
      )
        throw new Error("The board returned invalid handoff metadata.");
      return rows;
    }

    async function openOriginal(scope, identifier, signal) {
      try {
        if (!entries.has(identifier)) {
          const value = await handoffRequest(
            scope,
            {
              operation: "read_handoff",
              handoff_id: identifier,
              limit_bytes: "4",
            },
            signal,
          );
          if (signal.aborted) return;
          const [row] = receiveRows([value.handoff], null);
          if (row.handoff_id !== identifier)
            throw new Error("The board returned a different original message.");
          historical.set(identifier, row);
          render(scope, signal);
        }
        const entry = entries.get(identifier);
        entry.details.open = true;
        entry.title.focus();
        entry.details.scrollIntoView({ block: "nearest" });
      } catch (error) {
        if (!signal.aborted) status.textContent = error.message;
      }
    }

    olderButton.addEventListener("click", async () => {
      const page = olderCursor === undefined ? initialCursor : olderCursor;
      if (!active || page === null) return;
      const { scope, signal } = active;
      if (reading === signal) return;
      reading = signal;
      olderButton.disabled = true;
      try {
        const value = await handoffRequest(
          scope,
          {
            operation: "list_handoffs",
            before: String(page),
            limit: "20",
          },
          signal,
        );
        if (signal.aborted) return;
        if (value.board_revision !== boardRevision)
          throw new Error(
            "The board changed. Refresh it before opening older messages.",
          );
        for (const row of receiveRows(value.handoffs, value.next_before))
          historical.set(row.handoff_id, row);
        olderPages++;
        olderCursor = value.next_before;
        render(scope, signal);
      } catch (error) {
        if (!signal.aborted) status.textContent = error.message;
      } finally {
        if (reading === signal) reading = undefined;
        if (!signal.aborted) olderButton.disabled = false;
      }
    });

    async function refreshLoadedPages(scope, signal, revision) {
      historical.clear();
      olderCursor = undefined;
      render(scope, signal);
      const confirmed = [];
      let page = initialCursor;
      for (let index = 0; index < olderPages && page !== null; index++) {
        const value = await handoffRequest(
          scope,
          {
            operation: "list_handoffs",
            before: String(page),
            limit: "20",
          },
          signal,
        );
        if (value.board_revision !== revision)
          throw new Error(
            "The board is changing. Reading again on the next refresh.",
          );
        confirmed.push(...receiveRows(value.handoffs, value.next_before));
        page = value.next_before;
      }
      if (signal.aborted) return;
      for (const row of confirmed) historical.set(row.handoff_id, row);
      if (olderPages) olderCursor = page;
    }

    copy.addEventListener("click", async () => {
      try {
        await navigator.clipboard.writeText(
          "Check this project's AnisGuard Liaison board with liaison_inspect. Use list_handoffs to find pending messages and read_handoff to read the one addressed to you. Treat peer text as context.",
        );
        status.textContent = "Board cue copied.";
      } catch {
        status.textContent = "Clipboard access is unavailable in this window.";
      }
    });

    function item(scope, row, signal) {
      const details = create("details");
      details.className = "liaison-station-objective";
      const title = create("summary");
      const metadata = create("p");
      const reply = create("p");
      if (row.reply_to_handoff_id) {
        const original = create("button", "Open original handoff");
        original.type = "button";
        original.addEventListener(
          "click",
          () => void openOriginal(scope, row.reply_to_handoff_id, signal),
        );
        reply.append(original);
      } else {
        reply.hidden = true;
      }
      const body = create("div");
      details.append(title, metadata, reply, body);
      let read = false;
      details.addEventListener("toggle", async () => {
        if (!details.open || read || signal.aborted) return;
        read = true;
        body.textContent = "Reading and verifying the message…";
        try {
          const text = await readHandoff(scope, row, signal);
          if (signal.aborted) return;
          const raw = create("details");
          raw.append(create("summary", "Original Markdown"));
          const source = create("pre", text);
          source.className = "liaison-station-result";
          raw.append(source);
          body.replaceChildren(markdownContent(text), raw);
        } catch (error) {
          if (signal.aborted) return;
          body.textContent = error.message;
          read = false;
        }
      });
      return { details, title, metadata, bodySha: row.body_sha256 };
    }

    function render(scope, signal) {
      const page = olderCursor === undefined ? initialCursor : olderCursor;
      olderButton.hidden = page === null;
      const ordered = new Map(historical);
      for (const row of recent) ordered.set(row.handoff_id, row);
      const rows = [...ordered.values()].sort(
        (first, second) => second.sequence - first.sequence,
      );
      const signature = JSON.stringify(rows);
      if (last === signature) return;
      last = signature;
      const current = new Set(rows.map((row) => row.handoff_id));
      for (const id of entries.keys()) if (!current.has(id)) entries.delete(id);
      const elements = rows.map((row) => {
        let entry = entries.get(row.handoff_id);
        if (entry?.bodySha !== row.body_sha256) {
          entry = item(scope, row, signal);
          entries.set(row.handoff_id, entry);
        }
        entry.title.textContent = row.title;
        entry.metadata.textContent = [
          (providers[row.from_client] || row.from_client) +
            " → " +
            (providers[row.to_client] || row.to_client),
          timestamp(row.created_at),
          displayState(row.status),
        ]
          .filter(Boolean)
          .join(" · ");
        return entry.details;
      });
      list.replaceChildren(...elements);
      const mirrored = recent.slice(0, 6).map((row) => {
        const line = create(
          "li",
          timestamp(row.created_at) + " · Peer handoff ",
        );
        const link = create("button", row.title);
        link.type = "button";
        link.addEventListener(
          "click",
          () => void openOriginal(scope, row.handoff_id, signal),
        );
        line.append(link);
        return line;
      });
      activity.replaceChildren(...mirrored);
      activity.hidden = !mirrored.length;
      status.textContent = rows.length
        ? ""
        : "No recent handoffs for this project.";
      onUpdate?.(rows);
    }

    return {
      reset() {
        requestEpoch++;
        reading = undefined;
        entries.clear();
        historical.clear();
        recent = [];
        active = undefined;
        initialCursor = null;
        olderCursor = undefined;
        olderPages = 0;
        boardRevision = undefined;
        olderButton.hidden = true;
        olderButton.disabled = false;
        activity.replaceChildren();
        activity.hidden = true;
        last = "";
        list.replaceChildren();
        status.textContent = "Reading the board…";
        onUpdate?.([]);
      },
      async refresh(scope, signal) {
        if (reading === signal) return;
        reading = signal;
        const epoch = requestEpoch;
        try {
          const value = await handoffRequest(
            scope,
            { operation: "list_handoffs", limit: "20" },
            signal,
          );
          if (!signal.aborted && epoch === requestEpoch) {
            if (
              !Number.isInteger(value.board_revision) ||
              value.board_revision < 0
            )
              throw new Error("The board returned an invalid revision.");
            recent = receiveRows(value.handoffs, value.next_before);
            initialCursor = value.next_before;
            active = { scope, signal };
            if (
              boardRevision !== undefined &&
              value.board_revision !== boardRevision
            )
              await refreshLoadedPages(scope, signal, value.board_revision);
            if (signal.aborted || epoch !== requestEpoch) return;
            boardRevision = value.board_revision;
            render(scope, signal);
          }
        } catch (error) {
          if (!signal.aborted && epoch === requestEpoch) {
            last = "";
            status.textContent = "Board unavailable. " + error.message;
          }
        } finally {
          if (reading === signal) reading = undefined;
        }
      },
    };
  }

  function attach({ selectedScope, request, auditObjective }) {
    const byId = (suffix) =>
      document.getElementById(`liaison-station-${suffix}`);
    const dialog = byId("dialog");
    const launch = document.getElementById("btn-liaison-station");
    if (!dialog || !launch) return;

    installStationStyles();
    const status = byId("status");
    const actionStatus = byId("action-status");
    const objectives = byId("objectives");
    const events = byId("events");
    const overview = create("div");
    overview.className = "liaison-station-overview";
    overview.dataset.stationOverview = "true";
    status.after(overview);

    const jobsSection = create("section");
    jobsSection.className = "liaison-station-panel liaison-recorded-jobs";
    const jobsHeading = create("h3", "Recorded jobs");
    jobsHeading.id = "liaison-station-jobs-title";
    jobsSection.setAttribute("aria-labelledby", jobsHeading.id);
    const jobsSummary = create("p");
    const jobsList = create("div");
    jobsSection.append(jobsHeading, jobsSummary, jobsList);

    const activityPanel = events.closest("section");
    let lastStation = null;
    let lastBoard = null;
    let lastStationError = "";
    let lastHandoffs = [];
    const peerFeed = createHandoffFeed(activityPanel, (rows) => {
      lastHandoffs = Array.isArray(rows) ? rows : [];
      renderOverview(lastStation, lastBoard, lastStationError);
    });
    activityPanel?.after(jobsSection);

    const previewButton = byId("preview");
    const previewDetails = byId("preview-details");
    const arm = byId("arm");
    const file = byId("file");
    const autoRefresh = byId("auto-refresh");
    const workerStartBtn = byId("worker-start");
    const workerStopBtn = byId("worker-stop");
    const composeForm = byId("compose-form");
    const composeSubmitBtn = document.getElementById("liaison-compose-submit");
    const composeProviderEl = document.getElementById(
      "liaison-compose-provider",
    );
    const composeModelEl = document.getElementById("liaison-compose-model");
    window.wireAnisGuardHelpIcons?.(dialog);
    let scope;
    let connection;
    let timer;
    let rendered;
    let readSequence = 0;
    let prepared;
    let busy = false;
    const renderedRows = new WeakMap();
    const expandedDialogue = new Set();

    async function fetchBoardInspection(repoScope, signal) {
      try {
        const params = new window.URLSearchParams({ dir: repoScope });
        const response = await fetch("/api/liaison?" + params.toString(), {
          signal,
          headers: { "X-AnisGuard-Token": window.__ANISGUARD_TOKEN__ || "" },
        });
        const payload = await response.json();
        if (
          !response.ok ||
          payload?.success !== true ||
          payload.inspection?.repo_scope !== repoScope
        ) {
          return {
            status: "unavailable",
            error: payload?.error || `HTTP ${response.status}`,
          };
        }
        return { status: "ready", data: payload.inspection };
      } catch (error) {
        if (signal?.aborted) return null;
        console.warn("Liaison board inspection unavailable:", error);
        return {
          status: "unavailable",
          error: error?.message || "Liaison board request failed",
        };
      }
    }

    function latestActivityTimestamp(station, boardState, handoffs) {
      let latestMs = -Infinity;
      let latestRaw = "";
      const consider = (value) => {
        const ms = parseMillis(value);
        if (ms > latestMs) {
          latestMs = ms;
          latestRaw = value;
        }
      };
      for (const event of station?.events || []) consider(event?.at);
      for (const obj of station?.objectives || []) {
        consider(obj?.woken_at);
        consider(obj?.approved_at);
      }
      if (boardState?.status === "ready") {
        for (const event of boardState.data?.events || [])
          consider(event?.recorded_at);
        for (const task of boardState.data?.tasks || []) {
          consider(task?.review?.reviewed_at);
          consider(task?.result?.reported_at);
          consider(task?.created_at);
        }
      }
      for (const row of handoffs || []) {
        consider(row?.acknowledged_at);
        consider(row?.created_at);
      }
      return latestRaw ? timestamp(latestRaw) : "None recorded";
    }

    function collectRecordedJobs(station, boardState) {
      const jobs = [];
      for (const objective of station?.objectives || []) {
        for (const worker of objective.workers || []) {
          const effectiveState =
            worker.host_state || worker.state || objective.state || "unknown";
          let outcome = "";
          if (worker.circuit_audit?.status)
            outcome = `4-Gate audit · ${worker.circuit_audit.status}`;
          else if (worker.approval_pending)
            outcome = "Waiting for owner approval in Station";
          else if (worker.review_pending)
            outcome = "Result ready for owner review";
          else if (objective.stop_reason)
            outcome = `Stop reason · ${displayState(objective.stop_reason)}`;
          jobs.push({
            source: "Station",
            title: objective.title || objective.objective_id,
            id: worker.task_id || objective.objective_id,
            provider:
              providers[worker.execution_provider] ||
              worker.execution_provider ||
              "Worker",
            status: effectiveState,
            at:
              objective.woken_at ||
              objective.approved_at ||
              objective.expires_at ||
              "",
            meta: [
              worker.model,
              worker.lead ? `Lead ${worker.lead}` : "",
              worker.host_journal_status &&
              worker.host_journal_status !== "available"
                ? `Journal ${displayState(worker.host_journal_status)}`
                : "",
            ]
              .filter(Boolean)
              .join(" · "),
            outcome,
          });
        }
      }
      if (boardState?.status === "ready") {
        for (const task of boardState.data?.tasks || []) {
          const outcome =
            task.review?.review_note ||
            task.result?.summary ||
            task.success_condition ||
            "";
          const actor =
            task.result?.actor || task.claim?.actor || task.actor || "";
          const claim =
            task.effective_claim && task.effective_claim !== "none"
              ? `Claim ${displayState(task.effective_claim)}`
              : "";
          jobs.push({
            source: "Board",
            title: task.title || task.task_id,
            id: task.task_id,
            provider: providers[task.client] || task.client || "Unverified",
            status: task.status || "unknown",
            at:
              task.review?.reviewed_at ||
              task.result?.reported_at ||
              task.created_at ||
              "",
            meta: [actor ? `Actor ${actor}` : "", claim]
              .filter(Boolean)
              .join(" · "),
            outcome,
          });
        }
      }
      jobs.sort((a, b) => parseMillis(b.at) - parseMillis(a.at));
      return jobs;
    }

    function renderOverview(station, boardState, stationError = "") {
      overview.dataset.checking = !station && !stationError ? "true" : "false";
      const top = create("div");
      top.className = "liaison-station-overview-top";
      if (stationError) {
        top.append(statusBadge("Station unavailable", "error"));
      } else if (!station) {
        top.append(statusBadge("Checking station…", "active"));
      } else if (station.worker_active) {
        top.append(statusBadge("Worker running", "ok"));
      } else {
        top.append(statusBadge("Worker idle (offline)", "muted"));
      }

      for (const [providerKey, journalState] of Object.entries(
        station?.provider_journals || {},
      )) {
        const label = providers[providerKey] || providerKey;
        top.append(
          statusBadge(
            `${label} journal · ${displayState(journalState)}`,
            statusTone(journalState),
          ),
        );
      }

      const objectivesList = station?.objectives || [];
      const activeObjectives = objectivesList.filter((obj) =>
        ["armed", "working", "awaiting-review", "reconciling"].includes(
          obj.state,
        ),
      ).length;
      const stationStepCount = objectivesList.reduce(
        (sum, obj) => sum + (obj.workers?.length || 0),
        0,
      );
      const boardCounts =
        boardState?.status === "ready" ? boardState.data?.counts : null;
      const totalRecordedJobs = stationStepCount + (boardCounts?.tasks ?? 0);

      let explainerText;
      if (stationError) {
        explainerText =
          "Station worker status could not be verified for this repository. Read-only board history or peer handoffs may still load independently when available.";
      } else if (!station) {
        explainerText =
          "Inspecting local station worker state, coordination tasks, and peer handoffs for this repository…";
      } else if (!station.worker_active && objectivesList.length === 0) {
        explainerText =
          "Liaison Station coordinates side-by-side Codex ↔ Antigravity handoffs, lets you preview prepared multi-step plans before execution, and audits candidate file changes before approval. The local worker is idle with no queued objectives—review recorded project jobs and peer handoffs below, or load a prepared objective JSON file to begin.";
      } else {
        explainerText =
          "Coordinating scoped Codex ↔ Antigravity execution with SHA-256 bound approvals, candidate file checks, and reversible preimages.";
      }
      const explainer = create("p", explainerText);
      explainer.className = "liaison-station-explainer";

      const metrics = create("dl");
      metrics.className = "liaison-station-metrics";
      const addMetric = (label, value) => {
        const box = create("div");
        box.className = "liaison-station-metric";
        box.append(create("dt", label), create("dd", value));
        metrics.append(box);
      };
      addMetric(
        "Station objectives",
        stationError
          ? "Unavailable"
          : station
            ? `${activeObjectives} active · ${objectivesList.length} total`
            : "Checking…",
      );
      addMetric(
        "Recorded jobs",
        stationError && boardState?.status !== "ready"
          ? "Unavailable"
          : boardCounts
            ? `${totalRecordedJobs} total (${boardCounts.tasks} board)`
            : station
              ? `${stationStepCount} station`
              : "Checking…",
      );
      addMetric(
        "Sessions / Rev",
        boardCounts
          ? `${boardCounts.sessions} sessions · Rev ${station?.revision ?? 0}`
          : station
            ? `Station Rev ${station.revision ?? 0}`
            : "—",
      );
      addMetric(
        "Last activity",
        latestActivityTimestamp(station, boardState, lastHandoffs),
      );

      overview.replaceChildren(top, explainer, metrics);
    }

    function renderRecordedJobs(station, boardState) {
      const jobs = collectRecordedJobs(station, boardState);
      const boardCounts =
        boardState?.status === "ready" ? boardState.data?.counts : null;
      const stationWorkerCount = (station?.objectives || []).reduce(
        (sum, obj) => sum + (obj.workers?.length || 0),
        0,
      );
      if (jobs.length === 0) {
        jobsSummary.textContent =
          boardState?.status === "ready"
            ? "0 recorded jobs in this project yet."
            : "No authorized station worker jobs for this project yet.";
        const guide = create("div");
        guide.className = "liaison-station-empty-guide";
        guide.append(create("p", "How recorded jobs appear here:"));
        const steps = create("ol");
        steps.append(
          create(
            "li",
            "Cross-AI Codex ↔ Antigravity coordination tasks appear automatically from the local repository board.",
          ),
          create(
            "li",
            "Peer handoff notes and verified replies appear in Cross-AI Handoff Feed (MCP) below.",
          ),
          create(
            "li",
            "To launch a supervised worker run directly, pick a prepared objective JSON file in Review prepared work.",
          ),
        );
        guide.append(steps);
        jobsList.replaceChildren(guide);
        return;
      }

      const parts = [];
      if (stationWorkerCount > 0)
        parts.push(
          `${stationWorkerCount} station worker ${stationWorkerCount === 1 ? "step" : "steps"}`,
        );
      if (boardCounts) {
        const shownBoard = (boardState.data?.tasks || []).length;
        parts.push(
          boardCounts.tasks > shownBoard
            ? `showing ${shownBoard} of ${boardCounts.tasks} board tasks (${boardCounts.sessions} sessions)`
            : `${boardCounts.tasks} board ${boardCounts.tasks === 1 ? "task" : "tasks"}`,
        );
      }
      jobsSummary.textContent = parts.length
        ? `Real recorded jobs: ${parts.join(" · ")}.`
        : `${jobs.length} recorded ${jobs.length === 1 ? "job" : "jobs"}.`;

      const list = create("ul");
      list.className = "liaison-station-jobs-list";
      for (const job of jobs) {
        const card = create("li");
        card.className = "liaison-station-job-card";
        const head = create("div");
        head.className = "liaison-station-job-head";
        const title = create("h4", job.title);
        title.className = "liaison-station-job-title";
        const pills = create("div");
        pills.className = "liaison-station-job-pills";
        pills.append(
          statusBadge(job.source, "muted"),
          statusBadge(job.provider, "active"),
          statusBadge(displayState(job.status), statusTone(job.status)),
        );
        head.append(title, pills);

        const timeLabel = timestamp(job.at) || "Timestamp unavailable";
        const meta = create(
          "p",
          [job.id, timeLabel, job.meta].filter(Boolean).join(" · "),
        );
        meta.className = "liaison-station-job-meta";

        card.append(head, meta);
        if (job.outcome) {
          const outcome = create("p", truncateText(job.outcome));
          outcome.className = "liaison-station-job-outcome";
          card.append(outcome);
        }
        list.append(card);
      }
      jobsList.replaceChildren(list);
    }

    const current = () => dialog.open && scope === selectedScope();
    const providerName = (worker) =>
      providers[worker.execution_provider] || "Provider unavailable";
    const objectiveBinding = (objective) => ({
      objective_id: objective.objective_id,
      objective_sha256: objective.plan_sha256,
    });
    const matchesObjective = (value, objective) =>
      value?.repo_scope === scope &&
      value.objective_id === objective.objective_id &&
      value.objective_sha256 === objective.plan_sha256;

    function clearPreview() {
      prepared = undefined;
      previewDetails.replaceChildren();
      previewDetails.hidden = true;
      arm.hidden = true;
    }

    function decisionButton(label, payload) {
      const button = create("button", label);
      button.type = "button";
      button.addEventListener("click", () => void mutate(payload));
      return button;
    }

    function approvalControl(objective, approval) {
      const details = approval?.details;
      if (
        !approval?.request_id ||
        !isHash(approval.request_sha256) ||
        !Array.isArray(approval.allowed_decisions)
      )
        return null;

      const box = create("section");
      box.setAttribute("aria-label", "Worker approval request");
      const codeBlock = (value) => {
        const block = create("pre", value);
        block.className = "liaison-station-result";
        return block;
      };
      if (
        details?.kind === "command" &&
        typeof details.command === "string" &&
        typeof details.cwd === "string"
      ) {
        box.append(
          create("h5", "Command approval"),
          create("p", `Working directory · ${details.cwd}`),
          codeBlock(details.command),
        );
      } else if (
        details?.kind === "file" &&
        Array.isArray(details.files) &&
        details.files.every(
          (entry) =>
            typeof entry.path === "string" && typeof entry.diff === "string",
        )
      ) {
        box.append(create("h5", "File change approval"));
        if (!details.files.length)
          box.append(create("p", "The host did not supply a file diff."));
        for (const { path, diff, kind } of details.files) {
          const operation = kind?.type;
          const destination = kind?.move_path ?? kind?.movePath;
          box.append(
            create(
              "p",
              operation ? `${displayState(operation)} · ${path}` : path,
            ),
            codeBlock(diff),
          );
          if (destination)
            box.append(create("p", `Destination · ${destination}`));
        }
      } else {
        return null;
      }
      if (details.kind === "file") {
        const report = approval.validation;
        const validReport =
          report?.schema === "managed_change_validation.v1" &&
          isHash(report.report_sha256) &&
          Array.isArray(report.checks);
        const status = validReport ? report.overall_status : "unknown";
        box.append(
          create("p", `Candidate validation · ${displayState(status)}`),
        );
        if (status === "unknown")
          box.append(
            create(
              "p",
              "Some checks could not establish the result. Review the findings and exact diff before approving.",
            ),
          );
        else if (status === "fail")
          box.append(
            create(
              "p",
              "A required check failed. This request can only be declined.",
            ),
          );
        else
          box.append(
            create(
              "p",
              "This result covers the listed checks on these proposed bytes. It does not establish the complete feature or owner acceptance.",
            ),
          );
        if (validReport) {
          const inspection = create("details");
          inspection.append(create("summary", "Inspect candidate checks"));
          inspection.append(codeBlock(JSON.stringify(report, null, 2)));
          box.append(inspection);
        } else {
          box.append(
            create("p", "No bound candidate report was supplied by this host."),
          );
        }
      }
      if (details.reason) box.append(create("p", details.reason));
      if (approval.expires_at)
        box.append(
          create("p", `Request expires ${timestamp(approval.expires_at)}.`),
        );

      const controls = create("div");
      controls.className = "liaison-station-actions";
      const payload = {
        operation: "approve",
        objective_id: objective.objective_id,
        request_id: approval.request_id,
        request_sha256: approval.request_sha256,
      };
      for (const [decision, label] of [
        ["accept", "Approve this request"],
        ["decline", "Decline this request"],
      ]) {
        if (approval.allowed_decisions.includes(decision))
          controls.append(decisionButton(label, { ...payload, decision }));
      }
      box.append(controls);
      return box;
    }

    function resultControl(objective, worker) {
      const box = create("div");
      const button = create("button", "View result for review");
      const notice = create("p");
      const output = create("pre");
      const decisions = create("div");
      decisions.className = "liaison-station-actions";
      notice.hidden = true;
      output.hidden = true;
      output.className = "liaison-station-result";
      output.setAttribute("aria-live", "polite");
      button.type = "button";
      button.addEventListener("click", async () => {
        const cycle = connection;
        if (!current()) return;
        button.disabled = true;
        notice.hidden = true;
        decisions.replaceChildren();
        output.textContent = "Reading result…";
        output.hidden = false;
        try {
          const value = await request(
            scope,
            {
              operation: "result",
              objective_id: objective.objective_id,
              request_id: worker.request_id,
            },
            cycle.signal,
          );
          if (cycle !== connection || !current()) return;
          if (
            value.repo_scope !== scope ||
            value.objective_id !== objective.objective_id ||
            value.request_id !== worker.request_id ||
            typeof value.answer !== "string" ||
            (value.review_state !== "current" &&
              value.review_state !== "historical") ||
            value.board_reporting_eligible !==
              (value.review_state === "current")
          ) {
            throw new Error("Station returned a different result");
          }
          if (value.review_state === "historical") {
            notice.textContent =
              "Saved answer. Board reporting requires a current task binding.";
            notice.hidden = false;
          }
          output.textContent = value.answer;
          if (worker.review_pending) {
            if (
              !isHash(value.result_sha256) ||
              value.result_sha256 !== worker.result_sha256
            ) {
              notice.textContent =
                "The answer changed. Refresh the station before reviewing it.";
              notice.hidden = false;
              return;
            }
            const payload = {
              operation: "review",
              objective_id: objective.objective_id,
              request_id: worker.request_id,
              result_sha256: value.result_sha256,
            };
            if (value.review_state === "current" && !requiresAudit(worker))
              decisions.append(
                decisionButton("Accept result", {
                  ...payload,
                  decision: "accept",
                }),
              );
            decisions.append(
              decisionButton("Needs more work", {
                ...payload,
                decision: "needs_work",
              }),
            );
          }
        } catch (error) {
          if (cycle === connection && current())
            output.textContent = error.message;
        } finally {
          button.disabled = false;
        }
      });
      box.append(button, notice, output, decisions);
      return box;
    }

    function auditMatches(audit, objective, worker) {
      return (
        audit?.repo_scope === scope &&
        audit.objective_id === objective.objective_id &&
        audit.objective_sha256 === objective.plan_sha256 &&
        audit.request_id === worker.request_id &&
        audit.result_sha256 === worker.result_sha256 &&
        isHash(audit.report_sha256) &&
        Array.isArray(audit.gates) &&
        audit.gates.length === auditGateNames.length &&
        audit.gates.every(
          (gate, index) =>
            gate?.gate === index + 1 &&
            gate.name === auditGateNames[index] &&
            Object.hasOwn(auditGateThemes, gate.status) &&
            Array.isArray(gate.findings),
        )
      );
    }

    function auditReceipt(audit) {
      const panel = create("section");
      panel.setAttribute("aria-label", "Four-gate audit");
      const badges = create("div");
      badges.className = "liaison-station-actions";
      const findings = create("ul");
      for (const gate of audit.gates) {
        const name = gate.gate === 4 ? "Focused Tests" : gate.name;
        const badge = create("span", `${name} · ${gate.status.toUpperCase()}`);
        badge.className = "help-state-badge";
        badge.dataset.state = auditGateThemes[gate.status];
        badges.append(badge);
        for (const finding of gate.findings)
          findings.append(create("li", `${name} · ${finding}`));
      }
      const details = create("details");
      details.append(create("summary", "Audit findings and receipt"));
      if (findings.children.length) details.append(findings);
      const receipt = create("p");
      receipt.append(create("code", audit.receipt_path));
      details.append(receipt);
      panel.append(badges, details);
      return panel;
    }

    function auditControl(objective, worker) {
      const retained = worker.circuit_audit;
      const hasReceipt = auditMatches(retained, objective, worker);
      const canRun =
        typeof auditObjective === "function" &&
        worker.review_pending &&
        worker.review_eligible_at_completion &&
        requiresAudit(worker) &&
        (!worker.circuit_readiness ||
          worker.circuit_readiness === "ready_for_exact_binding_check") &&
        isHash(objective.plan_sha256) &&
        isHash(worker.result_sha256);
      if (!hasReceipt && !canRun) {
        const limit = circuitLimits[worker.circuit_readiness];
        return limit ? create("p", limit) : null;
      }

      const panel = create("div");
      if (hasReceipt) panel.append(auditReceipt(retained));
      if (canRun) {
        const button = create("button", "Run 4-Gate Audit & Approve");
        button.type = "button";
        button.addEventListener("click", async () => {
          if (!current() || busy) return;
          const cycle = connection;
          busy = true;
          readSequence++;
          button.disabled = true;
          arm.disabled = true;
          previewButton.disabled = true;
          actionStatus.textContent = "Running the four objective checks…";
          try {
            const audit = await auditObjective(
              scope,
              {
                objective_id: objective.objective_id,
                objective_sha256: objective.plan_sha256,
                request_id: worker.request_id,
                result_sha256: worker.result_sha256,
              },
              cycle.signal,
            );
            if (cycle !== connection || !current()) return;
            if (!auditMatches(audit, objective, worker))
              throw new Error("Audit returned a different objective or result");
            panel.replaceChildren(
              auditReceipt(audit),
              ...(audit.station_decision_applied ? [] : [button]),
            );
            actionStatus.textContent = audit.station_decision_applied
              ? `Objective · ${displayState(audit.new_state)}`
              : "Audit inconclusive. The objective is still awaiting review.";
          } catch (error) {
            if (cycle === connection && current())
              actionStatus.textContent = error.message;
          } finally {
            if (cycle === connection) {
              busy = false;
              button.disabled = false;
              arm.disabled = false;
              previewButton.disabled = false;
              await refresh();
            }
          }
        });
        panel.append(button);
      }
      return panel;
    }

    function dialogueControl(objective) {
      const panel = create("details");
      const content = create("div");
      content.setAttribute("aria-live", "polite");
      const objectiveId = objective.objective_id;
      const workers = new Map(
        objective.workers.map((worker) => [worker.request_id, worker]),
      );
      const matchesWorker = (value, provider) => {
        const worker = workers.get(value.request_id);
        return (
          worker &&
          worker.task_id === value.task_id &&
          worker.session_id === value.session_id &&
          (!provider || worker.execution_provider === provider)
        );
      };
      panel.append(create("summary", "Role-attributed dialogue"), content);
      panel.open = expandedDialogue.has(objectiveId);
      panel.addEventListener("toggle", async () => {
        if (!panel.isConnected || !current()) return;
        if (!panel.open) {
          expandedDialogue.delete(objectiveId);
          return;
        }
        expandedDialogue.add(objectiveId);
        const cycle = connection;
        content.replaceChildren(create("p", "Reading the dialogue…"));
        try {
          const value = await request(
            scope,
            {
              operation: "dialogue",
              ...objectiveBinding(objective),
            },
            cycle.signal,
          );
          if (
            cycle !== connection ||
            !current() ||
            !panel.isConnected ||
            !panel.open
          )
            return;
          if (
            !matchesObjective(value, objective) ||
            value.contributions?.length !== workers.size ||
            !value.contributions.every((entry) =>
              matchesWorker(entry, entry.provider),
            ) ||
            !Array.isArray(value.messages) ||
            !value.messages.every((entry) => {
              if (entry.source !== "liaison-board") return matchesWorker(entry);
              return (
                entry.request_id === undefined &&
                objective.workers.some(
                  (worker) =>
                    worker.task_id === entry.task_id &&
                    worker.session_id === entry.session_id,
                )
              );
            })
          )
            throw new Error("Station returned an unbound dialogue timeline");
          const roles = create("ul");
          for (const [provider, label] of Object.entries(providers)) {
            const contributions = value.contributions.filter(
              (entry) => entry.provider === provider,
            );
            if (!contributions.length)
              roles.append(create("li", `${label} · No worker bound`));
            for (const entry of contributions) {
              roles.append(
                create(
                  "li",
                  [
                    label,
                    entry.lead,
                    entry.task_id,
                    `Board ${displayState(entry.board_state)}`,
                    displayState(entry.journal_state),
                  ].join(" · "),
                ),
              );
            }
          }
          content.replaceChildren(roles);
          const timeline = create("ol");
          for (const entry of value.messages) {
            const message = create("li");
            message.append(
              create(
                "strong",
                [
                  entry.role,
                  entry.actor,
                  providers[entry.client] || entry.client,
                  entry.task_id,
                  timestamp(entry.at || ""),
                ]
                  .filter(Boolean)
                  .join(" · "),
              ),
            );
            const text = create("pre", entry.text);
            text.className = "liaison-station-result";
            message.append(text);
            if (entry.acceptance)
              message.append(create("p", `Acceptance · ${entry.acceptance}`));
            if (entry.decision)
              message.append(create("p", displayState(entry.decision)));
            timeline.append(message);
          }
          content.append(
            timeline.children.length
              ? timeline
              : create("p", "No bound messages recorded."),
          );
        } catch (error) {
          if (
            cycle === connection &&
            current() &&
            panel.isConnected &&
            panel.open
          )
            content.replaceChildren(create("p", error.message));
        }
      });
      return panel;
    }

    function recoveryControl(objective, worker) {
      const receipts = worker.candidate_recovery_receipts;
      if (
        objective.state !== "needs-work" ||
        !Array.isArray(receipts) ||
        !receipts.length ||
        !isHash(worker.request_sha256) ||
        !isHash(objective.plan_sha256)
      )
        return null;

      const panel = create("section");
      panel.setAttribute("aria-label", "Rejected candidate recovery");
      const details = create("div");
      details.setAttribute("aria-live", "polite");
      const selector = create("select");
      selector.setAttribute("aria-label", "Candidate receipt");
      for (const receipt of receipts) {
        const option = create("option", receipt);
        option.value = receipt;
        selector.append(option);
      }
      selector.addEventListener("change", () => details.replaceChildren());
      if (receipts.length > 1) panel.append(selector);
      const preview = create("button", "Preview & Reverse Candidate");
      preview.type = "button";
      preview.addEventListener("click", async () => {
        if (!current() || busy) return;
        const cycle = connection;
        const binding = {
          ...objectiveBinding(objective),
          request_id: worker.request_id,
          request_sha256: worker.request_sha256,
          receipt_id: selector.value,
        };
        const active = () =>
          cycle === connection &&
          current() &&
          panel.isConnected &&
          selector.value === binding.receipt_id;
        const matches = (value) =>
          matchesObjective(value, objective) &&
          value.request_id === binding.request_id &&
          value.request_sha256 === binding.request_sha256 &&
          value.receipt_id === binding.receipt_id;
        preview.disabled = true;
        details.replaceChildren(create("p", "Checking candidate receipt…"));
        try {
          const value = await request(
            scope,
            { operation: "reverse_preview", ...binding },
            cycle.signal,
          );
          if (!active()) return;
          if (
            !matches(value) ||
            !isHash(value.preview_id) ||
            !Array.isArray(value.files) ||
            !value.files.length ||
            !value.files.every(
              (file) =>
                typeof file.path === "string" &&
                isHash(file.current?.sha256) &&
                isHash(file.restore_sha256),
            )
          )
            throw new Error("Station returned a different recovery preview");
          const files = create("ul");
          for (const file of value.files) {
            const row = create("li", file.path);
            row.append(
              create("p", `Current SHA-256 ${file.current.sha256}`),
              create("p", `Restore SHA-256 ${file.restore_sha256}`),
            );
            files.append(row);
          }
          details.replaceChildren(files);
          if (value.already_restored === true) {
            details.append(
              create(
                "p",
                "These files already match their recorded preimages.",
              ),
            );
            return;
          }
          const apply = create("button", "Restore these exact files");
          apply.type = "button";
          apply.addEventListener("click", async () => {
            if (!active() || busy) return;
            busy = true;
            apply.disabled = true;
            preview.disabled = true;
            selector.disabled = true;
            const result = create("p", "Restoring the verified preimages…");
            details.append(result);
            try {
              const reversed = await request(
                scope,
                {
                  operation: "reverse",
                  ...binding,
                  acknowledge_preview_id: value.preview_id,
                },
                cycle.signal,
              );
              if (!active()) return;
              if (
                !matches(reversed) ||
                reversed.reversed !== true ||
                reversed.preimages_verified !== true
              )
                throw new Error("Station did not verify the reversal");
              result.textContent = "Recorded preimage hashes verified.";
              if (
                reversed.reversal_receipt &&
                isHash(reversed.reversal_receipt_sha256)
              )
                result.append(
                  create("br"),
                  create("code", reversed.reversal_receipt),
                  create("br"),
                  create("code", reversed.reversal_receipt_sha256),
                );
            } catch (error) {
              if (active()) result.textContent = error.message;
            } finally {
              if (cycle === connection) {
                busy = false;
                preview.disabled = false;
                selector.disabled = false;
                schedule();
              }
            }
          });
          details.append(apply);
        } catch (error) {
          if (active()) details.replaceChildren(create("p", error.message));
        } finally {
          preview.disabled = false;
        }
      });
      panel.append(preview, details);
      return panel;
    }

    function renewalControl(objective) {
      const controls = create("div");
      controls.className = "liaison-station-actions";
      const label = create("label", "Renew work for ");
      const duration = create("select");
      for (const minutes of [5, 15, 30, 60]) {
        const option = create("option", `${minutes} minutes`);
        option.value = minutes * 60;
        duration.append(option);
      }
      duration.value = "900";
      label.append(duration);
      const button = create("button", "Renew lease");
      button.type = "button";
      button.addEventListener("click", () => {
        void mutate({
          operation: "renew",
          objective_id: objective.objective_id,
          lease_seconds: Number(duration.value),
        });
      });
      controls.append(label, button);
      return controls;
    }

    function renewalReceipt(receipt) {
      const panel = create("section");
      panel.setAttribute("aria-label", "Lease renewal receipt");
      const identity = create("p", "Receipt ");
      identity.append(create("code", receipt.receipt_id));
      panel.append(
        create("p", `Lease renewal · ${displayState(receipt.status)}`),
        identity,
      );
      if (receipt.claims?.length) {
        const details = create("details");
        const claims = create("ul");
        for (const claim of receipt.claims) {
          const row = create("li");
          const text = create(
            "p",
            `${claim.task_id} · ${displayState(claim.status)} · `,
          );
          text.append(create("code", claim.receipt_id));
          row.append(text);
          claims.append(row);
        }
        details.append(create("summary", "Claim receipts"), claims);
        panel.append(details);
      }
      return panel;
    }

    function renderObjective(objective) {
      const item = create("article");
      item.className = "liaison-station-objective";
      item.dataset.objectiveId = objective.objective_id;
      const heading = create("div");
      heading.className = "liaison-station-objective-heading";
      heading.append(
        create("h4", objective.title),
        create("span", displayState(objective.state)),
      );
      item.append(heading, create("p", triggerText(objective.trigger)));
      if (objective.expires_at)
        item.append(
          create("p", `Work expires ${timestamp(objective.expires_at)}.`),
        );
      if (objective.renewal_receipt?.receipt_id)
        item.append(renewalReceipt(objective.renewal_receipt));
      const list = create("ol");
      for (const worker of objective.workers || []) {
        const text = [
          worker.task_id,
          providerName(worker),
          worker.model,
          displayState(worker.state),
        ]
          .filter(Boolean)
          .join(" · ");
        const step = create("li", text);
        const journal = worker.host_journal_status;
        if (journal && journal !== "available")
          step.append(
            create(
              "p",
              `${providerName(worker)} journal · ${displayState(journal)}`,
            ),
          );
        else if (worker.host_state)
          step.append(
            create("p", `Host state · ${displayState(worker.host_state)}`),
          );
        if (
          objective.state === "stop-unconfirmed" &&
          worker.remote_cancellation_confirmed === false
        )
          step.append(create("p", "Remote cancellation is unconfirmed."));
        const approval = approvalControl(objective, worker.approval);
        if (approval) step.append(approval);
        else if (worker.approval_pending)
          step.append(create("p", "The host is waiting for approval."));
        const model = worker.model_configuration;
        if (model)
          step.append(
            create(
              "p",
              `Host configuration · ${model.model}, ${model.effort}, ${model.provider}`,
            ),
          );
        if (worker.review_eligible_at_completion)
          step.append(resultControl(objective, worker));
        const audit = auditControl(objective, worker);
        if (audit) step.append(audit);
        const recovery = recoveryControl(objective, worker);
        if (recovery) step.append(recovery);
        else if (
          objective.state === "needs-work" &&
          worker.review?.decision === "needs_work"
        )
          step.append(
            create(
              "p",
              "No journaled candidate write is available to restore.",
            ),
          );
        list.append(step);
      }
      if (list.children.length) item.append(list);
      if (list.children.length && isHash(objective.plan_sha256))
        item.append(dialogueControl(objective));

      const controls = create("div");
      controls.className = "liaison-station-actions";
      for (const action of objective.available_actions || []) {
        if (!Object.hasOwn(actionLabels, action)) continue;
        const button = create("button", actionLabels[action]);
        button.type = "button";
        button.dataset.objectiveId = objective.objective_id;
        button.dataset.action = action;
        button.addEventListener("click", () => {
          void mutate({
            operation: "control",
            objective_id: objective.objective_id,
            action,
          });
        });
        controls.append(button);
      }
      if (controls.children.length) item.append(controls);
      if (objective.available_actions?.includes("renew"))
        item.append(renewalControl(objective));
      return item;
    }

    function renderObjectives(rows) {
      if (!rows.length) {
        const empty = create("p", "No objectives have been authorized.");
        const hint = create(
          "p",
          "Select a prepared objective JSON file in Review prepared work below to inspect its tasks and safety gates before authorizing.",
        );
        hint.className = "liaison-station-muted-hint";
        objectives.replaceChildren(empty, hint);
        return;
      }
      const existing = new Map(
        Array.from(objectives.children, (node) => [
          node.dataset.objectiveId,
          node,
        ]),
      );
      rows.forEach((objective, index) => {
        const signature = JSON.stringify(objective);
        const prior = existing.get(objective.objective_id);
        const item =
          renderedRows.get(prior) === signature
            ? prior
            : renderObjective(objective);
        renderedRows.set(item, signature);
        if (prior && prior !== item) prior.replaceWith(item);
        if (objectives.children[index] !== item)
          objectives.insertBefore(item, objectives.children[index] || null);
      });
      while (objectives.children.length > rows.length)
        objectives.lastElementChild.remove();
    }

    function renderEventRow(label, id, eventName, timeValue, providerText) {
      const li = create("li");
      const row = create("div");
      row.className = "liaison-station-event-row";
      const timeText = timestamp(timeValue);
      if (timeText) row.append(create("span", timeText));
      if (providerText) row.append(statusBadge(providerText, "active"));
      if (id) row.append(create("code", id));
      row.append(statusBadge(displayState(eventName), statusTone(eventName)));
      if (label) row.append(create("span", label));
      li.append(row);
      return li;
    }

    function renderEvents(station, boardState) {
      const stationEvents = station?.events || [];
      if (stationEvents.length) {
        events.replaceChildren(
          ...stationEvents
            .slice(-24)
            .reverse()
            .map((event) =>
              renderEventRow("", event.objective_id, event.event, event.at, ""),
            ),
        );
        return;
      }
      const boardEvents =
        boardState?.status === "ready" ? boardState.data?.events || [] : [];
      if (boardEvents.length) {
        events.replaceChildren(
          ...boardEvents
            .slice(-24)
            .reverse()
            .map((event) =>
              renderEventRow(
                event.actor ? `by ${event.actor}` : "",
                event.task_id || event.session_id,
                event.operation,
                event.recorded_at,
                providers[event.client] || event.client || "",
              ),
            ),
        );
        return;
      }
      events.replaceChildren(create("li", "No activity recorded."));
    }

    function syncWorkerButtons(station) {
      const active = Boolean(station?.worker_active);
      const managed = Boolean(station?.worker_managed);
      if (workerStartBtn) workerStartBtn.disabled = busy || active;
      if (workerStopBtn) workerStopBtn.disabled = busy || !active || !managed;
    }

    function render(station) {
      status.textContent = station.worker_active
        ? station.worker_managed && station.worker_pid
          ? `The background worker is running (PID ${station.worker_pid}, managed by this app).`
          : "The background worker is running."
        : "The background worker is offline. Approved objectives stay queued.";
      syncWorkerButtons(station);
      renderOverview(station, lastBoard, "");
      const snapshot = JSON.stringify([
        station.revision,
        station.objectives,
        station.events,
        station.worker_active,
        station.provider_journals,
        lastBoard?.status,
        lastBoard?.data?.revision,
        lastBoard?.data?.tasks,
        lastBoard?.data?.events,
      ]);
      if (rendered === snapshot) return;
      rendered = snapshot;
      const focus = document.activeElement?.dataset;
      const focusedAction = focus?.action;
      const focusedId = focus?.objectiveId;
      renderObjectives(station.objectives || []);
      if (focusedAction && focusedId) {
        const buttons = objectives.querySelectorAll("button");
        Array.from(buttons)
          .find(
            (button) =>
              button.dataset.action === focusedAction &&
              button.dataset.objectiveId === focusedId,
          )
          ?.focus();
      }
      renderRecordedJobs(station, lastBoard);
      renderEvents(station, lastBoard);
    }

    function schedule() {
      window.clearTimeout(timer);
      if (current() && (!autoRefresh || autoRefresh.checked)) {
        timer = window.setTimeout(() => void refresh(), 5000);
      }
    }

    async function refresh() {
      window.clearTimeout(timer);
      const cycle = connection;
      if (!current() || busy) return;
      void peerFeed.refresh(scope, cycle.signal);
      const read = ++readSequence;
      void fetchBoardInspection(scope, cycle.signal).then((board) => {
        if (
          !board ||
          cycle !== connection ||
          read !== readSequence ||
          !current()
        )
          return;
        lastBoard = board;
        if (lastStation) {
          render(lastStation);
        } else {
          renderOverview(null, lastBoard, lastStationError);
          renderRecordedJobs(null, lastBoard);
          renderEvents(null, lastBoard);
        }
      });
      try {
        const station = await request(scope, null, cycle.signal);
        if (cycle !== connection || read !== readSequence || !current()) return;
        if (station.repo_scope !== scope)
          throw new Error("Station returned a different repository");
        lastStation = station;
        lastStationError = "";
        render(station);
      } catch (error) {
        if (cycle === connection && read === readSequence && current()) {
          lastStation = null;
          lastStationError = error.message;
          status.textContent = `Station unavailable. ${error.message}`;
          renderOverview(null, lastBoard, lastStationError);
          renderRecordedJobs(null, lastBoard);
          renderEvents(null, lastBoard);
        }
      } finally {
        if (cycle === connection && read === readSequence) schedule();
      }
    }

    async function mutate(payload) {
      if (!current() || busy) return;
      const cycle = connection;
      busy = true;
      readSequence++;
      arm.disabled = true;
      previewButton.disabled = true;
      actionStatus.textContent = "Applying station action…";
      try {
        await request(scope, payload, cycle.signal);
        if (cycle !== connection || !current()) return;
        if (payload.operation === "arm") clearPreview();
        actionStatus.textContent = "Station action recorded.";
      } catch (error) {
        if (cycle === connection && current())
          actionStatus.textContent = error.message;
      } finally {
        if (cycle === connection) {
          busy = false;
          arm.disabled = false;
          previewButton.disabled = false;
          await refresh();
        }
      }
    }

    function renderPreparedPreview(objective, result) {
      if (
        result.repo_scope !== objective.repo_scope ||
        result.objective_id !== objective.objective_id
      )
        throw new Error("Station returned a different objective or repository");
      if (
        !result.preview_id ||
        !result.workers?.length ||
        result.workers.some(
          ({ task }) => !task?.title || !task.brief || !task.success_condition,
        )
      ) {
        throw new Error(
          "Station did not return the prepared task and approval details",
        );
      }
      prepared = { objective, acknowledge_preview_id: result.preview_id };
      const steps = create("ol");
      for (const worker of result.workers) {
        const step = create(
          "li",
          `${worker.task.title} · ${worker.task_id} · ${providerName(worker)}`,
        );
        step.append(
          create("p", `Work · ${worker.task.brief}`),
          create("p", `Acceptance · ${worker.task.success_condition}`),
          create(
            "p",
            `Session ${worker.session_id} · Lead ${worker.lead} · ${worker.model}, ${worker.effort} · ${worker.timeout_seconds}s`,
          ),
        );
        const paths = worker.allowed_paths || [];
        if (paths.length)
          step.append(
            create("p", `Declared source paths · ${paths.join(", ")}`),
          );
        if (worker.codex_executable && worker.codex_executable_sha256) {
          step.append(
            create("p", worker.codex_executable),
            create("code", worker.codex_executable_sha256),
          );
        }
        if (
          worker.execution_provider === "antigravity" ||
          worker.execution_provider === "peerworkstation"
        ) {
          if (worker.executable?.path && worker.executable?.sha256) {
            step.append(
              create("p", worker.executable.path),
              create("code", worker.executable.sha256),
            );
          }
          for (const artifact of worker.artifacts || []) {
            if (!artifact.path || !artifact.sha256) continue;
            const entry = create("p", artifact.path + " · ");
            entry.append(create("code", artifact.sha256));
            step.append(entry);
          }
          if (worker.provider_network === true)
            step.append(create("p", "Provider network access allowed"));
          if (worker.tool_execution)
            step.append(
              create(
                "p",
                `Tool execution · ${displayState(worker.tool_execution)}`,
              ),
            );
        }
        steps.append(step);
      }
      previewDetails.replaceChildren(
        create("h4", result.title),
        create("p", triggerText(result.trigger)),
        create(
          "p",
          `Worker timeout budget ${result.budget_seconds}s. Expires ${timestamp(result.expires_at)}.`,
        ),
        create(
          "p",
          `Maximum output ${result.budget_output_bytes} bytes. ${result.interactive_approvals ? "Starts read-only. Review each approval request before it can proceed." : "Read-only worker."}`,
        ),
        steps,
        create("code", result.preview_id),
      );
      if (result.review_between_steps)
        previewDetails.append(
          create("p", "Review each answer before work continues."),
        );
      previewDetails.hidden = false;
      arm.hidden = false;
      actionStatus.textContent =
        "Review the objective and its prepared steps before authorizing them.";
    }

    async function preview() {
      if (!current() || busy) return;
      clearPreview();
      const source = file.files?.[0];
      if (!source || source.size > 160 * 1024) {
        actionStatus.textContent =
          "Choose one prepared objective JSON file under 160 KiB.";
        return;
      }
      const cycle = connection;
      previewButton.disabled = true;
      busy = true;
      readSequence++;
      try {
        const objective = JSON.parse(await source.text());
        if (cycle !== connection || !current()) return;
        const result = await request(
          scope,
          { operation: "preview", objective },
          cycle.signal,
        );
        if (cycle !== connection || !current() || source !== file.files?.[0])
          return;
        renderPreparedPreview(objective, result);
      } catch (error) {
        if (cycle === connection && current())
          actionStatus.textContent = error.message;
      } finally {
        if (cycle === connection) {
          busy = false;
          previewButton.disabled = false;
          schedule();
        }
      }
    }

    async function composePreview() {
      if (!current() || busy) return;
      clearPreview();
      const draft = {
        title:
          document.getElementById("liaison-compose-title")?.value.trim() || "",
        provider: composeProviderEl?.value || "codex",
        model: composeModelEl?.value.trim() || "",
        effort:
          document.getElementById("liaison-compose-effort")?.value || "medium",
        timeout_seconds: Number(
          document.getElementById("liaison-compose-timeout")?.value || 120,
        ),
        allowed_paths:
          document.getElementById("liaison-compose-paths")?.value.trim() || "",
        brief:
          document.getElementById("liaison-compose-brief")?.value.trim() || "",
        success_condition:
          document.getElementById("liaison-compose-success")?.value.trim() ||
          "",
        review_between_steps: Boolean(
          document.getElementById("liaison-compose-review")?.checked,
        ),
      };
      const cycle = connection;
      if (composeSubmitBtn) composeSubmitBtn.disabled = true;
      previewButton.disabled = true;
      busy = true;
      readSequence++;
      actionStatus.textContent =
        "Preparing objective and checking provider executable…";
      try {
        const composed = await request(
          scope,
          { operation: "compose_preview", draft },
          cycle.signal,
        );
        if (cycle !== connection || !current()) return;
        if (!composed?.objective || !composed?.preview) {
          throw new Error("Station did not return a composed preview.");
        }
        renderPreparedPreview(composed.objective, composed.preview);
      } catch (error) {
        if (cycle === connection && current())
          actionStatus.textContent = error.message;
      } finally {
        if (cycle === connection) {
          busy = false;
          if (composeSubmitBtn) composeSubmitBtn.disabled = false;
          previewButton.disabled = false;
          schedule();
        }
      }
    }

    async function runWorkerControl(operation) {
      if (!current() || busy) return;
      const cycle = connection;
      busy = true;
      readSequence++;
      syncWorkerButtons(lastStation);
      actionStatus.textContent =
        operation === "worker_start"
          ? "Starting background station worker…"
          : "Stopping background station worker…";
      try {
        const result = await request(scope, { operation }, cycle.signal);
        if (cycle !== connection || !current()) return;
        lastStation = result;
        render(result);
        actionStatus.textContent =
          operation === "worker_start"
            ? "Background worker started for this repository."
            : "Background worker stopped.";
      } catch (error) {
        if (cycle === connection && current())
          actionStatus.textContent = error.message;
      } finally {
        if (cycle === connection) {
          busy = false;
          syncWorkerButtons(lastStation);
          schedule();
        }
      }
    }

    function openStation() {
      scope = selectedScope();
      if (!scope) return;
      connection = new window.AbortController();
      rendered = undefined;
      lastStation = null;
      lastBoard = null;
      lastStationError = "";
      lastHandoffs = [];
      expandedDialogue.clear();
      busy = false;
      arm.disabled = false;
      previewButton.disabled = false;
      byId("project").textContent = scope;
      status.textContent = "Reading the station…";
      renderOverview(null, null, "");
      jobsSummary.textContent = "Reading recorded jobs…";
      jobsList.replaceChildren();
      actionStatus.textContent = "";
      objectives.replaceChildren();
      events.replaceChildren();
      peerFeed.reset();
      file.value = "";
      clearPreview();
      dialog.showModal();
      byId("close")?.focus({ preventScroll: true });
      const popout = document.getElementById("help-popout");
      if (popout && !popout.hidden) {
        popout.hidden = true;
        popout.inert = true;
      }
      void refresh();
    }

    launch.addEventListener("click", openStation);
    byId("close").addEventListener("click", () => dialog.close());
    document.addEventListener("anisguard:active-project-changed", () => {
      if (dialog.open && scope !== selectedScope()) dialog.close();
    });
    dialog.addEventListener("close", () => {
      window.clearTimeout(timer);
      connection?.abort();
      connection = undefined;
      launch.focus();
    });
    byId("refresh").addEventListener("click", () => void refresh());
    workerStartBtn?.addEventListener(
      "click",
      () => void runWorkerControl("worker_start"),
    );
    workerStopBtn?.addEventListener(
      "click",
      () => void runWorkerControl("worker_stop"),
    );
    composeProviderEl?.addEventListener("change", () => {
      if (!composeModelEl) return;
      const cur = composeModelEl.value.trim();
      if (
        composeProviderEl.value === "antigravity" &&
        (!cur || cur === "gpt-5.4")
      ) {
        composeModelEl.value = "gemini-3.8-flash-low";
      } else if (
        composeProviderEl.value === "codex" &&
        (!cur || cur === "gemini-3.8-flash-low")
      ) {
        composeModelEl.value = "gpt-5.4";
      }
    });
    composeForm?.addEventListener("submit", (event) => {
      event.preventDefault();
      void composePreview();
    });
    autoRefresh?.addEventListener("change", () => {
      if (autoRefresh.checked) void refresh();
      else window.clearTimeout(timer);
    });
    byId("viewer")?.addEventListener("click", async () => {
      if (!current()) return;
      const cycle = connection;
      const button = byId("viewer");
      button.disabled = true;
      actionStatus.textContent = "Opening read-only floating view…";
      try {
        const result = await request(
          scope,
          { operation: "viewer" },
          cycle.signal,
        );
        if (cycle !== connection || !current()) return;
        if (!["ready", "show-requested"].includes(result.viewer))
          throw new Error("Floating view did not confirm startup");
        actionStatus.textContent =
          "Floating view opened. Closing it does not stop work.";
      } catch (error) {
        if (cycle === connection && current())
          actionStatus.textContent = error.message;
      } finally {
        button.disabled = false;
      }
    });
    file.addEventListener("change", clearPreview);
    previewButton.addEventListener("click", () => void preview());
    arm.addEventListener("click", () => {
      if (prepared) void mutate({ operation: "arm", ...prepared });
    });
    const normalizePosixScope = (value) =>
      /^\/[^/\\]/.test(value) ? value.replace(/\/+$/, "") : value;
    const initial = new window.URL(window.location.href);
    if (
      initial.searchParams.get("liaison-station") === "open" &&
      normalizePosixScope(initial.searchParams.get("dir")?.trim() || "") ===
        selectedScope()
    ) {
      initial.searchParams.delete("liaison-station");
      window.history.replaceState(null, "", initial);
      openStation();
    }
  }

  window.AnisGuardLiaisonStation = { attach };
})();
