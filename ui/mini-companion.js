const FRESH_OBSERVATION_MS = 120_000;
const RECENT_OBSERVATION_MS = 24 * 60 * 60 * 1000;
const PULSE_REFRESH_MS = 30_000;
const STATUS = {
  context_ready: "Context ready",
  context_unavailable: "Context unavailable",
};
const CLIENTS = ["codex", "antigravity", "claude_code"];
const ORIGIN = window.location.origin;
const MESSAGE = "anisguard:mini-companion";

function formatRelativeAge(ageMs) {
  const totalSeconds = Math.max(0, Math.floor(ageMs / 1000));
  if (totalSeconds < 60) return "just now";
  const totalMinutes = Math.floor(totalSeconds / 60);
  if (totalMinutes < 60) return `${totalMinutes}m ago`;
  const hours = Math.floor(totalMinutes / 60);
  const mins = totalMinutes % 60;
  return mins > 0 ? `${hours}h ${mins}m ago` : `${hours}h ago`;
}

function createCompanion(root, options) {
  const { detached, onWindowAction, onEscape } = options;
  root.innerHTML = `
    <header class="mini-companion-header">
      <h2 class="mini-companion-heading">Mini companion <span class="info-icon" data-help="Mini Companion" aria-label="Companion HUD help" tabindex="0" title="Read-only 30s status HUD for the active project: AI startup hook timings, 6 protection shields, 7-tier memory presence, gem-core latency, and Liaison Station activity.">?</span></h2>
      <div class="mini-companion-controls">
        <button type="button" data-minimize aria-expanded="true" aria-controls="mini-companion-body">Minimize</button>
        <button type="button" data-window-action></button>
      </div>
    </header>
    <div class="mini-companion-body" id="mini-companion-body">
      <p class="mini-companion-summary-hint">Read-only 30s HUD: AI startup hooks, 6 shields, 7-tier memory &amp; gem-core latency.</p>
      <p class="mini-companion-scope">Project <output data-scope></output></p>
      <p class="mini-companion-note mini-companion-scope-hint" data-scope-hint role="status" hidden></p>
      <div class="mini-companion-display" role="group" aria-label="Startup hook observations">
        <div class="mini-companion-row" data-client="codex">
          <div class="mini-companion-reading"><strong>Codex</strong><span class="mini-companion-state"></span></div>
          <div class="mini-companion-measurement" hidden>
            <span></span><meter min="0" aria-label="Codex conversation evidence bytes"></meter>
          </div>
        </div>
        <div class="mini-companion-row" data-client="antigravity">
          <div class="mini-companion-reading"><strong>Antigravity</strong><span class="mini-companion-state"></span></div>
          <div class="mini-companion-measurement" hidden>
            <span></span><meter min="0" aria-label="Antigravity conversation evidence bytes"></meter>
          </div>
        </div>
        <div class="mini-companion-row" data-client="claude_code">
          <div class="mini-companion-reading"><strong>Claude Code</strong><span class="mini-companion-state"></span></div>
          <div class="mini-companion-measurement" hidden>
            <span></span><meter min="0" aria-label="Claude Code conversation evidence bytes"></meter>
          </div>
        </div>
      </div>
      <div class="mini-companion-health" role="group" aria-label="Workspace health">
        <output class="mini-companion-pill" data-shield-pill>Shields · Waiting</output>
        <output class="mini-companion-pill" data-memory-pill>7-Tier Brain · Waiting</output>
      </div>
      <section class="mini-companion-telemetry" data-telemetry aria-label="Engine and brain telemetry">
        <div class="mini-companion-telemetry-head">
          <h3 class="mini-companion-subheading">Engine &amp; Brain</h3>
          <output class="mini-companion-pill" data-telemetry-status>Waiting</output>
        </div>
        <dl class="mini-companion-telemetry-grid">
          <div class="mini-companion-metric">
            <dt>gem-core</dt>
            <dd data-metric="latency">—</dd>
          </div>
          <div class="mini-companion-metric">
            <dt>Episodes</dt>
            <dd data-metric="episodes">—</dd>
          </div>
          <div class="mini-companion-metric">
            <dt>HeLa Graph</dt>
            <dd data-metric="hela">—</dd>
          </div>
          <div class="mini-companion-metric">
            <dt>Runtime</dt>
            <dd data-metric="runtime">—</dd>
          </div>
        </dl>
      </section>
      <section class="mini-companion-row" data-station hidden aria-label="Liaison Station">
        <strong class="mini-companion-station-title">Liaison Station</strong>
        <p data-station-summary></p>
        <ul data-station-workers></ul>
        <p class="mini-companion-audit" data-station-audit hidden></p>
        <ul data-station-events aria-label="Recent station activity" hidden></ul>
        <div class="mini-companion-controls">
          <button type="button" data-station-open hidden>Review in station</button>
          <button type="button" data-station-view hidden>Open native floating view</button>
        </div>
        <p data-station-launch role="status" hidden></p>
      </section>
      <p class="mini-companion-note" data-floating-note role="status" hidden>
        Floating overlay active (browser blocked separate popup window).
      </p>
      <p class="mini-companion-note" role="status" hidden></p>
    </div>
    <button class="mini-companion-resize" type="button" aria-label="Resize floating companion" hidden>↘</button>`;
  const body = root.querySelector(".mini-companion-body");
  const scopeLabel = root.querySelector("[data-scope]");
  const scopeHint = root.querySelector("[data-scope-hint]");
  const note = root.querySelector(
    ".mini-companion-note:not([data-floating-note]):not([data-scope-hint])",
  );
  window.wireAnisGuardHelpIcons?.(root);
  const minimize = root.querySelector("[data-minimize]");
  const windowAction = root.querySelector("[data-window-action]");
  const rows = CLIENTS.map((client) => {
    const element = root.querySelector('[data-client="' + client + '"]');
    return {
      client,
      element,
      state: element.querySelector(".mini-companion-state"),
      latency: document.createElement("output"),
      measurement: element.querySelector(".mini-companion-measurement"),
      bytes: element.querySelector(".mini-companion-measurement span"),
      meter: element.querySelector("meter"),
    };
  });
  for (const row of rows) {
    row.latency.className = "mini-companion-pill";
    row.latency.hidden = true;
    row.latency.setAttribute("aria-label", "Observed hook response time");
    row.state.after(row.latency);
  }
  const shieldPill = root.querySelector("[data-shield-pill]");
  const memoryPill = root.querySelector("[data-memory-pill]");
  const telemetry = root.querySelector("[data-telemetry]");
  const telemetryStatus = root.querySelector("[data-telemetry-status]");
  const telemetryMetrics = {
    latency: root.querySelector('[data-metric="latency"]'),
    episodes: root.querySelector('[data-metric="episodes"]'),
    hela: root.querySelector('[data-metric="hela"]'),
    runtime: root.querySelector('[data-metric="runtime"]'),
  };
  let shieldObservedAt = 0;
  let pulseObservedAt = 0;
  let lastObservations = [];
  let lastPulse = null;
  const station = root.querySelector("[data-station]");
  const stationView = station.querySelector("[data-station-view]");
  const stationOpen = station.querySelector("[data-station-open]");
  const stationEvents = station.querySelector("[data-station-events]");
  const stationLaunch = station.querySelector("[data-station-launch]");
  const stationProviders = {
    codex: "Codex",
    antigravity: "Antigravity",
    peerworkstation: "Peer Workstation",
  };
  const stationWorkers = station.querySelector("[data-station-workers]");
  let scope = "";
  let request;
  let pollTimer;
  let expiryTimer;

  function mergedObservations() {
    const byClient = new Map();
    const consider = (row, preferTie) => {
      if (!row || !Object.hasOwn(STATUS, row.status)) return;
      const ms = Date.parse(row.observed_at);
      if (!Number.isFinite(ms)) return;
      const existing = byClient.get(row.client);
      if (!existing) {
        byClient.set(row.client, { row, ms });
        return;
      }
      if (ms > existing.ms || (preferTie && ms >= existing.ms - 2000)) {
        byClient.set(row.client, { row, ms });
      }
    };
    if (lastPulse?.success === true && lastPulse.repo_scope === scope) {
      const hookClients = lastPulse.gates?.hook?.clients;
      if (Array.isArray(hookClients)) {
        for (const item of hookClients) consider(item, false);
      }
    }
    for (const item of lastObservations) consider(item, true);
    return Array.from(byClient.values(), (entry) => entry.row);
  }

  function renderTelemetry(report, overrideState = "") {
    if (overrideState === "waiting") {
      telemetry.dataset.state = "checking";
      telemetryStatus.textContent = "Checking…";
      telemetryStatus.dataset.state = "";
      for (const el of Object.values(telemetryMetrics)) el.textContent = "—";
      return;
    }
    if (overrideState === "idle") {
      telemetry.dataset.state = "";
      telemetryStatus.textContent = "Waiting";
      telemetryStatus.dataset.state = "";
      for (const el of Object.values(telemetryMetrics)) el.textContent = "—";
      return;
    }
    if (
      overrideState === "unavailable" ||
      report?.success !== true ||
      report.repo_scope !== scope
    ) {
      telemetry.dataset.state = "unavailable";
      telemetryStatus.textContent = "Unavailable";
      telemetryStatus.dataset.state = "attention";
      for (const el of Object.values(telemetryMetrics)) el.textContent = "—";
      return;
    }
    const engine = report.gates?.engine;
    const clients = report.gates?.clients;
    const runtime = report.gates?.runtime;
    if (report.verdict === "WORKING") {
      telemetry.dataset.state = "ready";
      telemetryStatus.textContent = "Verified live";
      telemetryStatus.dataset.state = "ready";
    } else if (report.verdict === "DEGRADED") {
      telemetry.dataset.state = "attention";
      telemetryStatus.textContent = "Needs attention";
      telemetryStatus.dataset.state = "attention";
    } else {
      telemetry.dataset.state = "unavailable";
      telemetryStatus.textContent = "Offline / Broken";
      telemetryStatus.dataset.state = "attention";
    }

    if (
      engine?.protocol_responsive === true &&
      Number.isFinite(engine.elapsed_ms)
    ) {
      const version = engine.native_version
        ? ` · v${engine.native_version}`
        : "";
      telemetryMetrics.latency.textContent = `${Math.round(engine.elapsed_ms)} ms${version}`;
    } else {
      telemetryMetrics.latency.textContent = "Unavailable";
    }

    if (Number.isInteger(engine?.active_episodes)) {
      const archived = Number.isInteger(engine.archived_episodes)
        ? ` / ${engine.archived_episodes} arch`
        : "";
      telemetryMetrics.episodes.textContent = `${engine.active_episodes} active${archived}`;
    } else {
      telemetryMetrics.episodes.textContent = "—";
    }

    if (
      Number.isInteger(engine?.hela_nodes) &&
      Number.isInteger(engine?.hela_edges)
    ) {
      telemetryMetrics.hela.textContent = `${engine.hela_nodes.toLocaleString()} nodes · ${engine.hela_edges.toLocaleString()} edges`;
    } else {
      telemetryMetrics.hela.textContent = "—";
    }

    const rawRoot =
      clients?.aligned_runtime_root || runtime?.runtime_root || "";
    const tag = rawRoot
      ? rawRoot
          .replace(/[\\/]+$/, "")
          .split(/[\\/]/)
          .pop()
      : "";
    if (
      clients?.recovery_clients?.length > 0 ||
      runtime?.uses_recovery_path === true
    ) {
      telemetryMetrics.runtime.textContent = tag
        ? `${tag} (recovery)`
        : "Recovery path";
    } else if (
      Array.isArray(clients?.distinct_runtimes) &&
      clients.distinct_runtimes.length > 1
    ) {
      telemetryMetrics.runtime.textContent = `Drifted (${clients.distinct_runtimes.length} paths)`;
    } else if (
      runtime?.manifest_checked &&
      runtime?.manifest_hashes_verified === false
    ) {
      telemetryMetrics.runtime.textContent = tag
        ? `${tag} · mismatch`
        : "Hash mismatch";
    } else if (tag) {
      telemetryMetrics.runtime.textContent = tag;
    } else if (clients?.status === "ok") {
      telemetryMetrics.runtime.textContent = "Local binary";
    } else {
      telemetryMetrics.runtime.textContent = "Unbound";
    }
  }

  function render(observations, message = "") {
    window.clearTimeout(expiryTimer);
    const now = Date.now();
    const recent = observations.filter((row) => {
      if (!row || !Object.hasOwn(STATUS, row.status)) return false;
      const observedMs = Date.parse(row.observed_at);
      if (!Number.isFinite(observedMs)) return false;
      const age = now - observedMs;
      return age >= 0 && age < RECENT_OBSERVATION_MS;
    });
    let nextTick = Infinity;
    for (const row of rows) {
      let observation;
      let observedMs = -Infinity;
      for (const item of recent) {
        if (item.client !== row.client) continue;
        const itemMs = Date.parse(item.observed_at);
        if (itemMs > observedMs) {
          observation = item;
          observedMs = itemMs;
        }
      }
      const status = observation?.status || "";
      if (!observation) {
        row.element.dataset.state = "";
        row.state.textContent = "No recent observation";
        row.latency.hidden = true;
        row.latency.textContent = "";
        row.measurement.hidden = true;
        continue;
      }
      const age = now - observedMs;
      const fresh = age < FRESH_OBSERVATION_MS;
      if (fresh) {
        row.element.dataset.state = status;
        row.state.textContent =
          status === "context_ready"
            ? "Active · Context ready (just now)"
            : STATUS[status];
        nextTick = Math.min(nextTick, observedMs + FRESH_OBSERVATION_MS);
      } else {
        const relative = formatRelativeAge(age);
        row.element.dataset.state =
          status === "context_ready" ? "stale_observed" : status;
        row.state.textContent = `Last seen ${relative} · ${STATUS[status]}`;
        const msToNextMinute = 60_000 - (age % 60_000);
        nextTick = Math.min(
          nextTick,
          now + Math.max(1000, msToNextMinute),
          observedMs + RECENT_OBSERVATION_MS,
        );
      }
      const latency = observation.latency_ms;
      const timed = Number.isFinite(latency) && latency >= 0;
      row.latency.hidden = !timed;
      row.latency.textContent = timed
        ? latency < 1000
          ? `${Math.round(latency)} ms`
          : `${(latency / 1000).toFixed(1)} s`
        : "";
      const bytes = observation.context_bytes;
      const limit = observation.context_limit_bytes;
      const measured =
        status === "context_ready" &&
        Number.isSafeInteger(bytes) &&
        Number.isSafeInteger(limit) &&
        bytes >= 0 &&
        bytes <= limit &&
        limit > 0;
      row.measurement.hidden = !measured;
      if (measured) {
        row.bytes.textContent =
          bytes.toLocaleString() + " / " + limit.toLocaleString() + " bytes";
        row.meter.max = limit;
        row.meter.value = bytes;
      }
    }
    note.textContent = message;
    note.hidden = !message;
    if (Number.isFinite(nextTick)) {
      expiryTimer = window.setTimeout(
        () => render(recent, message),
        Math.max(250, nextTick - Date.now()),
      );
    }
  }

  function formatAudit(audit) {
    if (!Array.isArray(audit?.gates) || audit.gates.length !== 4) return "";
    const labels = ["Syntax", "Call Invariants", "6 Shields", "Tests"];
    return labels
      .map((label, index) => `${label} ${stationLabel(audit.gates[index])}`)
      .join(" · ");
  }

  function renderStation(data) {
    const latest = station.querySelector("[data-station-audit]");
    const audit = data?.recent_circuit_audit;
    const result = formatAudit(audit);
    latest.textContent = result ? `${audit.objective} · ${result}` : "";
    latest.hidden = !result;
    station.hidden = !data;
    stationView.hidden = data?.native_view_available !== true;
    stationOpen.hidden = data?.available !== true;
    stationWorkers.replaceChildren();
    stationEvents.replaceChildren();
    stationEvents.hidden = true;
    const count = Number.isSafeInteger(data?.working_objective_count)
      ? data.working_objective_count
      : 0;
    station.querySelector("[data-station-summary]").textContent =
      data?.available !== true
        ? "Station status is unavailable."
        : count > 0
          ? `${count} active ${count === 1 ? "objective" : "objectives"}.`
          : data.station_active
            ? "Station is ready. No active objectives."
            : "Station is idle.";
    for (const worker of (Array.isArray(data?.workers)
      ? data.workers
      : []
    ).slice(0, 3)) {
      const item = document.createElement("li");
      const provider = Object.hasOwn(stationProviders, worker.provider)
        ? stationProviders[worker.provider]
        : "Worker";
      const attention = [
        worker.approval_pending === true ? "Approval needed" : "",
        worker.recovery_required === true ? "Check interrupted work" : "",
        worker.review_pending === true ? "Result ready for review" : "",
      ].filter(Boolean);
      item.textContent = [
        provider,
        worker.objective,
        ...(attention.length ? attention : [stationLabel(worker.state)]),
      ].join(" · ");
      const details =
        formatAudit(worker.circuit_audit) ||
        (worker.circuit_audit_ready === true
          ? "4-Gate audit ready in Station"
          : "");
      if (details) {
        const audit = document.createElement("span");
        audit.className = "mini-companion-audit";
        audit.textContent = details;
        item.append(audit);
      }
      stationWorkers.append(item);
    }
    if (count === 0 && stationWorkers.children.length) {
      station.querySelector("[data-station-summary]").textContent =
        "The station has work that needs your attention.";
    }
    const events = Array.isArray(data?.events) ? data.events.slice(-3) : [];
    for (const event of events.reverse()) {
      const item = document.createElement("li");
      item.textContent = [event.objective, stationLabel(event.event)].join(
        " · ",
      );
      stationEvents.append(item);
    }
    stationEvents.hidden = events.length === 0;
  }

  function stationLabel(value) {
    return String(value || "unknown").replaceAll(/[-_]/g, " ");
  }

  stationOpen.addEventListener("click", () => {
    if (!scope || stationOpen.hidden) return;
    if (!detached) {
      document.getElementById("btn-liaison-station")?.click();
      return;
    }
    const url = new window.URL("/", ORIGIN);
    url.searchParams.set("dir", scope);
    url.searchParams.set("liaison-station", "open");
    window.location.assign(url);
  });

  stationView.addEventListener("click", async () => {
    const selectedScope = scope;
    if (!selectedScope || stationView.hidden) return;
    stationView.disabled = true;
    stationLaunch.hidden = false;
    stationLaunch.textContent = "Opening the floating view…";
    try {
      const response = await window.fetch("/api/liaison-station", {
        method: "POST",
        headers: {
          "X-AnisGuard-Token": window.__ANISGUARD_TOKEN__ || "",
          "Content-Type": "application/json",
        },
        body: JSON.stringify({
          operation: "viewer",
          repo_scope: selectedScope,
        }),
      });
      const result = await response.json();
      if (scope !== selectedScope) return;
      if (
        !response.ok ||
        result.station?.repo_scope !== selectedScope ||
        !["ready", "show-requested"].includes(result.station?.viewer)
      ) {
        throw new Error(result.error || "The floating view did not open.");
      }
      stationLaunch.textContent = "Floating view opened.";
    } catch (error) {
      if (scope === selectedScope) stationLaunch.textContent = error.message;
    } finally {
      if (scope === selectedScope) stationView.disabled = false;
    }
  });

  function renderMemory(health) {
    const measured =
      health?.expected === 7 &&
      Number.isInteger(health.observed) &&
      health.observed >= 0 &&
      health.observed <= 7;
    memoryPill.textContent = measured
      ? `7-Tier Brain · ${health.observed}/7 on disk`
      : "7-Tier Brain · Unavailable";
    memoryPill.dataset.state =
      measured && health.observed === 7 ? "ready" : "attention";
  }

  async function refreshShields(currentScope, current) {
    if (Date.now() - shieldObservedAt < 60_000) return;
    shieldObservedAt = Date.now();
    try {
      const query = new window.URLSearchParams({ dir: currentScope });
      const response = await window.fetch("/api/protection-shields?" + query, {
        headers: { "X-AnisGuard-Token": window.__ANISGUARD_TOKEN__ || "" },
        cache: "no-store",
        signal: current.signal,
      });
      if (!response.ok) throw new Error("Shield status unavailable");
      const report = await response.json();
      if (request !== current) return;
      const shields = report.shields;
      if (
        report.repo_scope !== currentScope ||
        !Array.isArray(shields) ||
        shields.length !== 6
      )
        throw new Error("Shield report did not match the project");
      const passed = shields.filter(
        (row) => row.status === "pass" && row.finding_count === 0,
      ).length;
      shieldPill.textContent =
        passed === 6 ? "6/6 Shields · Green" : `Shields · ${passed}/6 clear`;
      shieldPill.dataset.state = passed === 6 ? "ready" : "attention";
    } catch {
      if (request === current) {
        shieldPill.textContent = "Shields · Unavailable";
        shieldPill.dataset.state = "attention";
      }
    }
  }

  async function refreshPulse(currentScope, current) {
    if (Date.now() - pulseObservedAt < PULSE_REFRESH_MS) return;
    pulseObservedAt = Date.now();
    try {
      const query = new window.URLSearchParams({ dir: currentScope });
      const response = await window.fetch("/api/live-pulse?" + query, {
        headers: { "X-AnisGuard-Token": window.__ANISGUARD_TOKEN__ || "" },
        cache: "no-store",
        signal: current.signal,
      });
      if (!response.ok) throw new Error("Live pulse unavailable");
      const report = await response.json();
      if (request !== current) return;
      if (report?.success !== true || report.repo_scope !== currentScope)
        throw new Error("Live pulse did not match the project");
      lastPulse = report;
      renderTelemetry(report);
      render(mergedObservations());
    } catch {
      if (request === current) {
        lastPulse = null;
        renderTelemetry(null, "unavailable");
      }
    }
  }

  function shouldPoll() {
    return scope && !root.hidden && !body.hidden && !document.hidden;
  }

  async function poll() {
    if (!shouldPoll()) return;
    const currentScope = scope;
    const current = new window.AbortController();
    request = current;
    const timeout = window.setTimeout(() => current.abort(), 8000);
    try {
      const query = new window.URLSearchParams({ dir: currentScope });
      const response = await window.fetch("/api/mini-companion?" + query, {
        headers: { "X-AnisGuard-Token": window.__ANISGUARD_TOKEN__ || "" },
        cache: "no-store",
        signal: current.signal,
      });
      const data =
        response.ok || response.status === 501 ? await response.json() : null;
      if (request !== current) return;
      if (
        response.status === 501 &&
        data?.backend_state === "unavailable_on_powershell_fallback"
      ) {
        lastObservations = [];
        lastPulse = null;
        renderStation(null);
        renderMemory(data.memory_health);
        renderTelemetry(null, "unavailable");
        shieldPill.textContent = "Shields · Unavailable";
        shieldPill.dataset.state = "attention";
        render(
          [],
          "Hook observations are unavailable in the PowerShell fallback.",
        );
        return;
      }
      if (
        data?.success !== true ||
        data.repo_scope !== currentScope ||
        !Array.isArray(data.observations)
      ) {
        lastObservations = [];
        lastPulse = null;
        renderStation(null);
        renderMemory(null);
        renderTelemetry(null, "unavailable");
        render([], "Could not read hook observations for this project.");
        return;
      }
      renderStation(data.liaison);
      renderMemory(data.memory_health);
      lastObservations = data.observations;
      const merged = mergedObservations();
      render(merged);
      const noProjectMemory =
        data.memory_health?.expected === 7 && data.memory_health.observed === 0;
      if (scopeHint) {
        if (!merged.length && noProjectMemory) {
          scopeHint.textContent =
            "No project memory or hook records found for this folder yet. Select a shielded project repository in Active Project above (or run Deploy Shield) to see live metrics.";
          scopeHint.hidden = false;
        } else {
          scopeHint.textContent = "";
          scopeHint.hidden = true;
        }
      }
      await Promise.allSettled([
        refreshShields(currentScope, current),
        refreshPulse(currentScope, current),
      ]);
    } catch {
      if (request === current) {
        lastObservations = [];
        lastPulse = null;
        renderStation(null);
        renderMemory(null);
        renderTelemetry(null, "unavailable");
        render([], "Could not read hook observations for this project.");
      }
    } finally {
      window.clearTimeout(timeout);
      if (request === current) {
        request = null;
        if (shouldPoll()) pollTimer = window.setTimeout(poll, 4000);
      }
    }
  }

  function restart() {
    window.clearTimeout(pollTimer);
    request?.abort();
    request = null;
    scopeLabel.textContent = scope || "Choose an active project";
    if (scopeHint) {
      if (!scope) {
        scopeHint.textContent =
          "Choose a project repository in Active Project above to monitor live hook timings, shields, and memory.";
        scopeHint.hidden = false;
      } else {
        scopeHint.textContent = "";
        scopeHint.hidden = true;
      }
    }
    shieldObservedAt = 0;
    pulseObservedAt = 0;
    lastObservations = [];
    lastPulse = null;
    shieldPill.textContent = "Shields · Waiting";
    shieldPill.dataset.state = "";
    memoryPill.textContent = "7-Tier Brain · Waiting";
    memoryPill.dataset.state = "";
    renderTelemetry(null, shouldPoll() ? "waiting" : "idle");
    stationLaunch.hidden = true;
    stationView.disabled = false;
    renderStation(null);
    render([], shouldPoll() ? "Reading hook observations…" : "");
    if (shouldPoll()) void poll();
  }

  minimize.addEventListener("click", () => {
    body.hidden = !body.hidden;
    minimize.textContent = body.hidden ? "Restore" : "Minimize";
    minimize.setAttribute("aria-expanded", String(!body.hidden));
    restart();
  });
  windowAction.textContent = detached ? "Return to dock" : "Detach";
  windowAction.addEventListener("click", onWindowAction);
  root.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && !event.defaultPrevented) {
      event.preventDefault();
      event.stopPropagation();
      onEscape();
    }
  });
  document.addEventListener("visibilitychange", restart);
  restart();
  return {
    setScope(value) {
      if (value === scope) return;
      scope = value;
      restart();
    },
    setVisible(visible) {
      if (root.hidden === !visible) return;
      root.hidden = !visible;
      restart();
    },
    focus() {
      minimize.focus();
    },
  };
}

function installFloatingDock(root) {
  const header = root.querySelector(".mini-companion-header");
  const handle = root.querySelector(".mini-companion-resize");
  const note = root.querySelector("[data-floating-note]");
  const action = root.querySelector("[data-window-action]");
  const floatingClass = "mini-companion-floating";
  const floating = () => root.classList.contains(floatingClass);
  const margin = 8;
  const clamp = (value, min, max) => Math.max(min, Math.min(value, max));

  function position({ left, top, width, height }) {
    const maxWidth = Math.max(window.innerWidth - 2 * margin, 1);
    const maxHeight = Math.max(window.innerHeight - 2 * margin, 1);
    width = clamp(width, Math.min(232, maxWidth), maxWidth);
    height = clamp(height, Math.min(144, maxHeight), maxHeight);
    left = clamp(left, margin, window.innerWidth - width - margin);
    top = clamp(top, margin, window.innerHeight - height - margin);
    Object.assign(root.style, {
      left: left + "px",
      top: top + "px",
      width: width + "px",
      height: height + "px",
    });
  }

  function adjust(rect, x, y, resize) {
    const { left, top, width, height } = rect;
    if (resize) {
      position({
        left,
        top,
        width: Math.min(width + x, window.innerWidth - left - margin),
        height: Math.min(height + y, window.innerHeight - top - margin),
      });
    } else {
      position({ left: left + x, top: top + y, width, height });
    }
  }

  function attach(control, resize) {
    let gesture;
    control.addEventListener("pointerdown", (event) => {
      if (
        !floating() ||
        !event.isPrimary ||
        event.button !== 0 ||
        (!resize && event.target.closest("button"))
      )
        return;
      control.setPointerCapture(event.pointerId);
      gesture = {
        id: event.pointerId,
        x: event.clientX,
        y: event.clientY,
        rect: root.getBoundingClientRect(),
      };
      control.focus();
      event.preventDefault();
    });
    control.addEventListener("pointermove", (event) => {
      if (!floating() || gesture?.id !== event.pointerId) return;
      adjust(
        gesture.rect,
        event.clientX - gesture.x,
        event.clientY - gesture.y,
        resize,
      );
    });
    control.addEventListener("lostpointercapture", () => {
      gesture = undefined;
    });
    control.addEventListener("keydown", (event) => {
      if (!floating() || event.target !== control) return;
      const delta = {
        ArrowLeft: [-1, 0],
        ArrowUp: [0, -1],
        ArrowRight: [1, 0],
        ArrowDown: [0, 1],
      }[event.key];
      if (!delta) return;
      adjust(
        root.getBoundingClientRect(),
        delta[0] * 12,
        delta[1] * 12,
        resize,
      );
      event.preventDefault();
    });
  }

  attach(header, false);
  attach(handle, true);
  window.addEventListener("resize", () => {
    if (floating() && !root.hidden) position(root.getBoundingClientRect());
  });
  return (active) => {
    const rect = root.getBoundingClientRect();
    root.classList.toggle(floatingClass, active);
    action.textContent = active ? "Dock" : "Detach";
    note.hidden = handle.hidden = !active;
    if (active) {
      header.tabIndex = 0;
      header.setAttribute(
        "aria-label",
        "Move floating companion with arrow keys",
      );
      position({
        left: rect.left,
        top: rect.top,
        width: rect.width,
        height: rect.height + 44,
      });
    } else {
      header.removeAttribute("tabindex");
      header.removeAttribute("aria-label");
      for (const property of ["left", "top", "width", "height"])
        root.style.removeProperty(property);
    }
  };
}

const dock = document.getElementById("mini-companion-dock");
const detached = document.getElementById("mini-companion-window");

if (dock) {
  const button = document.getElementById("btn-mini-companion");
  const selector = document.getElementById("active-project-select");
  let popup;
  let popupMonitor;

  function showDock(visible) {
    widget.setScope(selector.value);
    widget.setVisible(visible);
    button.setAttribute("aria-expanded", String(visible));
    (visible ? widget : button).focus();
  }

  function detach() {
    if (dock.classList.contains("mini-companion-floating")) {
      setFloating(false);
      return;
    }
    const url = new window.URL("/mini-companion.html", ORIGIN);
    if (selector.value) url.searchParams.set("dir", selector.value);
    popup = window.open(
      url,
      "_blank",
      "popup,width=436,height=370,resizable=yes",
    );
    if (!popup) {
      setFloating(true);
      return;
    }
    showDock(false);
    popup.focus();
    popupMonitor = window.setInterval(() => {
      if (popup.closed) returnToDock();
    }, 500);
  }

  function returnToDock() {
    window.clearInterval(popupMonitor);
    const closingPopup = popup;
    popup = null;
    showDock(true);
    window.setTimeout(() => closingPopup?.close(), 20);
  }

  function sendScope() {
    popup?.postMessage(
      { type: MESSAGE + ":scope", scope: selector.value },
      ORIGIN,
    );
  }

  function openBubbleMap() {
    const launcher = document.getElementById("btn-open-bubble-map");
    if (
      !selector.value &&
      !new window.URLSearchParams(window.location.search).get("dir")
    )
      return;
    launcher?.click();
  }
  const widget = createCompanion(dock, {
    detached: false,
    onWindowAction: detach,
    onEscape: () => {
      if (dock.classList.contains("mini-companion-floating"))
        setFloating(false);
      else showDock(false);
    },
    onOpenBubbleMap: openBubbleMap,
  });
  const setFloating = installFloatingDock(dock);
  button.addEventListener("click", () => {
    if (popup && !popup.closed) {
      popup.focus();
    } else {
      showDock(dock.hidden);
    }
  });
  document.addEventListener("anisguard:active-project-changed", () => {
    widget.setScope(selector.value);
    sendScope();
  });
  function isDetachedPopup(source) {
    try {
      return (
        source?.opener === window &&
        source.location.origin === ORIGIN &&
        source.location.pathname === "/mini-companion.html"
      );
    } catch {
      /* silent-fallback-allow: cross-origin WindowProxy probe throws SecurityError */
      return false;
    }
  }

  window.addEventListener("message", (event) => {
    if (event.origin !== ORIGIN) return;
    if (
      event.data?.type === MESSAGE + ":return" &&
      (popup ? event.source === popup : isDetachedPopup(event.source))
    ) {
      popup = event.source;
      returnToDock();
    }
    if (
      popup &&
      event.source === popup &&
      event.data?.type === MESSAGE + ":ready"
    ) {
      sendScope();
    }
    if (
      popup &&
      event.source === popup &&
      event.data?.type === MESSAGE + ":bubble-map"
    ) {
      openBubbleMap();
      window.focus();
    }
  });
  const params = new window.URLSearchParams(window.location.search);
  if (params.get("mini-companion") === "open") showDock(true);
  if (params.get("bubble-map") === "open") {
    if (document.readyState === "loading")
      document.addEventListener("DOMContentLoaded", openBubbleMap, {
        once: true,
      });
    else openBubbleMap();
  }
} else if (detached) {
  const scope =
    new window.URLSearchParams(window.location.search).get("dir") || "";
  let activeScope = scope;
  let returnTimer;

  function openDockHere() {
    const url = new window.URL("/", ORIGIN);
    if (activeScope) url.searchParams.set("dir", activeScope);
    url.searchParams.set("mini-companion", "open");
    window.location.assign(url);
  }

  function returnToDock() {
    if (returnTimer) return;
    if (!window.opener || window.opener.closed) {
      openDockHere();
      return;
    }
    window.opener.postMessage({ type: MESSAGE + ":return" }, ORIGIN);
    // Closing this popup acknowledges the return. If the opener no longer
    // hosts the app, open the same selected project here instead.
    returnTimer = window.setTimeout(openDockHere, 650);
  }
  const widget = createCompanion(detached, {
    detached: true,
    onWindowAction: returnToDock,
    onEscape: returnToDock,
    onOpenBubbleMap() {
      if (window.opener && !window.opener.closed) {
        window.opener.postMessage({ type: MESSAGE + ":bubble-map" }, ORIGIN);
        return;
      }
      const url = new window.URL("/", ORIGIN);
      url.searchParams.set("dir", activeScope);
      url.searchParams.set("bubble-map", "open");
      window.location.assign(url);
    },
  });
  widget.setScope(scope);
  widget.setVisible(true);
  window.addEventListener("message", (event) => {
    if (
      event.origin !== ORIGIN ||
      event.source !== window.opener ||
      event.data?.type !== MESSAGE + ":scope" ||
      typeof event.data.scope !== "string"
    )
      return;
    if (activeScope === event.data.scope) return;
    activeScope = event.data.scope;
    const url = new window.URL(window.location.href);
    if (activeScope) url.searchParams.set("dir", activeScope);
    else url.searchParams.delete("dir");
    window.history.replaceState(null, "", url);
    widget.setScope(activeScope);
  });
  window.opener?.postMessage({ type: MESSAGE + ":ready" }, ORIGIN);
}
