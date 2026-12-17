/* Explicit experimental controls: every activation uses a reviewed exact ACK. */
(() => {
  "use strict";
  const $ = (id) => document.getElementById(id);
  const pretty = (value) => JSON.stringify(value, null, 2);
  const pendingCloseKey = "anisguard_learning_lab_pending_close";
  const fallbackAxes = {
    investigation_depth: ["unknown", "shallow", "standard", "thorough"],
    edit_breadth: ["unknown", "none", "narrow", "broad"],
    response_detail: ["unknown", "brief", "standard", "detailed"],
    evidence_needs: [
      "unknown",
      "source",
      "history",
      "settings",
      "live",
      "tests",
      "mixed",
    ],
    action_authority: ["unknown", "explain", "inspect", "propose", "execute"],
  };
  const names = {
    investigation_depth: "Investigation depth",
    edit_breadth: "Edit breadth",
    response_detail: "Response detail",
    evidence_needs: "Evidence needed",
    action_authority: "Action authority",
  };
  const state = {
    scope: null,
    skillScope:
      new window.URLSearchParams(window.location.search).get("dir") || null,
    client: `learning-lab-${window.crypto.randomUUID()}`,
    handle: null,
    profile: null,
    runId: null,
    request: null,
    result: null,
    preview: null,
    previewKind: null,
    receipt: null,
    busy: false,
    status: null,
    moduleChoices: {},
    moduleDraft: {},
    graph: null,
  };

  function notice(message, error = false) {
    $("notice").textContent = message;
    $("notice").classList.toggle("error", error);
  }

  const LAB_HELP = {
    "Step 01 Observe": {
      title: "01 · Observe & predict",
      body: "Run a real prompt against the active repository to see how AnisGuard interprets your goal and which code/memory spans it chooses before you teach any correction.",
    },
    "Step 02 Inspect": {
      title: "02 · Inspect the evidence",
      body: "Review the exact source spans delivered, rejected candidates, timing, and remaining evidence gaps so you can verify why a piece of context was included or missed.",
    },
    "Step 03 Correct": {
      title: "03 · Correct & preview",
      body: "Tell AnisGuard what it misjudged (depth, edit scope, detail, or required evidence), preview the exact version-bound change, and explicitly approve it before anything activates.",
    },
    "Step 04 Replay": {
      title: "04 · Replay & transfer",
      body: "Replay reruns the same saved request to check whether your correction took effect; Try a new situation tests different wording so you can check whether it actually generalizes.",
    },
    "Working Record": {
      title: "Working record (this repository)",
      body: "Lists recent Learning Lab runs saved inside the active repository shown in Engine Connection. Click any episode to reload its exact request, retrieved evidence, and provenance.",
    },
    "Request Text": {
      title: "What do you want to do?",
      body: "Enter a realistic question or coding task for this project. Learning Lab does not edit your code — it runs AnisGuard's context retrieval and interpretation pipeline so you can inspect the packet.",
    },
    "Project Goal": {
      title: "Keep the project goal in view",
      body: "A short sentence describing what this project cares about most (e.g. safety, speed, minimal diffs). Helps AnisGuard weigh trade-offs when interpreting requests.",
    },
    Configuration: {
      title: "Configuration profile",
      body: "Baseline runs standard retrieval with full metadata. Token Saver compacts packet JSON and strips decorative comment noise to save context tokens. Changing this only affects Learning Lab runs, never your production app defaults.",
    },
    "Task Identifier": {
      title: "Task identifier (optional)",
      body: "Tag a run with a task ID (like bug-42) if you want a correction to apply only while working on that specific task instead of the whole repository.",
    },
    Deadline: {
      title: "Deadline (100–30,000 ms)",
      body: "Maximum time AnisGuard spends searching before returning the best evidence found so far. 100 ms forces a fast shallow cutoff; 10,000 ms (default) gives normal deep search plenty of time; 30,000 ms allows exhaustive scans on large repos.",
    },
    "Evidence Cap": {
      title: "Evidence cap (2–48 KB)",
      body: "Maximum byte size of the emitted evidence packet. 4 KB is compact (few focused excerpts), 16 KB is balanced (default), and 32–48 KB includes broader surrounding source spans. Steps in 1 KB (1,024 B) increments.",
    },
    "Retrieval Order": {
      title: "Retrieval order",
      body: "Interpret first analyzes your prompt's intent before running targeted searches (best for complex tasks). Recall first runs a fast raw-text search immediately before interpretation (helpful when exact symbol or file names are in your prompt).",
    },
    "Control Scope": {
      title: "Control scope",
      body: "This conversation keeps your deadline, cap, order, and module choices active across runs in this Lab session. This turn only applies them to the very next run and automatically reverts afterwards.",
    },
    "Live Modules": {
      title: "Active v3 engine modules",
      body: "Policy (rules) applies your reviewed interpretation and preference rules. Source selection chooses the live search backend: BM25 (exact lexical/symbol match) or Dense Spatial (64-D topic similarity).",
    },
    "Axis investigation_depth": {
      title: "Investigation depth",
      body: "How thoroughly AnisGuard should inspect the repository before answering: shallow (quick glance), standard (normal check), or thorough (deep multi-file audit).",
    },
    "Axis edit_breadth": {
      title: "Edit breadth",
      body: "How wide the requested code change should be: none (read-only), narrow (minimal surgical fix), or broad (multi-module refactor). Deep investigation can still pair with a narrow edit.",
    },
    "Axis response_detail": {
      title: "Response detail",
      body: "How concise or detailed the answer should be: brief (short bullets), standard (clear summary), or detailed (full walkthrough).",
    },
    "Axis evidence_needs": {
      title: "Evidence needed",
      body: "Primary type of proof the request depends on (source code, history/memory, saved settings, live runtime status, tests, or mixed).",
    },
    "Axis action_authority": {
      title: "Action authority (read-only)",
      body: "Reflects only what the current prompt explicitly authorized (explain, inspect, propose, or execute). Learned preferences can never grant write or execution permission.",
    },
    "Feedback Scope": {
      title: "Where does this apply?",
      body: "Controls how broadly an approved correction takes effect: only this turn, this Lab conversation, one Task ID, or this entire repository.",
    },
    "Change Kind": {
      title: "Change to preview",
      body: "Direct preference only stores an explicit rule for matching conditions. Fit the wording model updates the lightweight local classifier from your example. Preference + model fitting does both.",
    },
    Condition: {
      title: "Only when / Except when",
      body: "Optional guardrails so a correction only triggers in matching situations (e.g., when a prompt contains 'repair' or during a specific phase) and skips prompts containing exception words.",
    },
    "Required Evidence": {
      title: "Evidence that must be delivered",
      body: "Check any evidence categories that MUST appear in the packet before AnisGuard considers retrieval complete for this kind of request.",
    },
    "Evidence Prior Intent": {
      title: "Prior intent",
      body: "Requires earlier saved project decisions, core memory notes, or past conversation intent to be retrieved.",
    },
    "Evidence Current Source": {
      title: "Current source",
      body: "Requires exact up-to-date source code spans from the repository files on disk.",
    },
    "Evidence Saved Settings": {
      title: "Saved settings",
      body: "Requires the repository's saved configuration files (such as .agents/shield_config.json or project settings).",
    },
    "Evidence Live Runtime": {
      title: "Live runtime",
      body: "Requires live engine, runtime seal, or active process status rather than assumptions from docs.",
    },
    "Evidence Task State": {
      title: "Task state",
      body: "Requires active work plan, open tasks, or current tracking ledger entries.",
    },
    "Evidence Tests": {
      title: "Tests",
      body: "Requires relevant unit/integration test files or recent verification outputs.",
    },
    "Why Correction": {
      title: "Why this correction?",
      body: "Saves your plain-English rationale inside the audit trail for this correction so you can remember why a rule exists later (or decide whether to forget/undo it).",
    },
    "Compare Configurations": {
      title: "Compare configurations",
      body: "Re-runs the same saved request side-by-side across the ticked profiles (e.g. Baseline vs Token Saver) using separate handles. Never promotes or changes your saved defaults.",
    },
    SkillsBench: {
      title: "SkillsBench & verification schedules",
      body: "Inspect skill packs measures the size and estimated token footprint of skills available to this repo. Compare schedules runs a local test exercise twice — checking after every item vs once at the end — to compare runtime and log size.",
    },
  };

  let labPopoutTrigger = null;
  let labPopoutPinned = false;
  let labPopoutHideTimer = null;

  function closeLabPopout(restoreFocus = false) {
    const popout = $("lab-help-popout");
    if (!popout || popout.hidden) return;
    window.clearTimeout(labPopoutHideTimer);
    popout.setAttribute("inert", "");
    popout.hidden = true;
    const prev = labPopoutTrigger;
    labPopoutTrigger = null;
    labPopoutPinned = false;
    if (restoreFocus && prev?.isConnected) prev.focus();
  }

  function openLabPopout(trigger, pinned = false) {
    const popout = $("lab-help-popout");
    const key = trigger?.dataset?.labHelp;
    const entry = key ? LAB_HELP[key] : null;
    if (!popout || !entry) return;
    window.clearTimeout(labPopoutHideTimer);
    labPopoutTrigger = trigger;
    labPopoutPinned = pinned;
    $("lab-help-popout-title").textContent = entry.title;
    $("lab-help-popout-body").textContent = entry.body;
    popout.removeAttribute("inert");
    popout.hidden = false;
    const rect = trigger.getBoundingClientRect();
    const width = Math.min(360, window.innerWidth - 24);
    const left = Math.max(
      12,
      Math.min(
        rect.left + rect.width / 2 - width / 2,
        window.innerWidth - width - 12,
      ),
    );
    const popHeight = popout.offsetHeight || 120;
    const spaceBelow = window.innerHeight - rect.bottom - 12;
    const top =
      spaceBelow >= popHeight || rect.top < popHeight + 16
        ? Math.min(rect.bottom + 8, window.innerHeight - popHeight - 12)
        : Math.max(12, rect.top - popHeight - 8);
    popout.style.left = `${left}px`;
    popout.style.top = `${top}px`;
  }

  function wireLabHelpIcons(root = document) {
    for (const icon of root.querySelectorAll(".lab-info-icon[data-lab-help]")) {
      if (icon.dataset.labHelpBound) continue;
      icon.dataset.labHelpBound = "1";
      icon.addEventListener("mouseenter", () => {
        if (!labPopoutPinned) openLabPopout(icon, false);
      });
      icon.addEventListener("mouseleave", () => {
        if (!labPopoutPinned) {
          labPopoutHideTimer = window.setTimeout(
            () => closeLabPopout(false),
            180,
          );
        }
      });
      icon.addEventListener("focus", () => {
        if (!labPopoutPinned) openLabPopout(icon, false);
      });
      icon.addEventListener("blur", () => {
        if (!labPopoutPinned) {
          labPopoutHideTimer = window.setTimeout(
            () => closeLabPopout(false),
            180,
          );
        }
      });
      icon.addEventListener("click", (event) => {
        event.preventDefault();
        event.stopPropagation();
        if (labPopoutPinned && labPopoutTrigger === icon) {
          closeLabPopout(false);
        } else {
          openLabPopout(icon, true);
        }
      });
      icon.addEventListener("keydown", (event) => {
        if (event.key === "Enter" || event.key === " ") {
          event.preventDefault();
          event.stopPropagation();
          openLabPopout(icon, true);
          $("lab-help-popout-close")?.focus();
        }
      });
    }
  }

  function syncEvidencePresets() {
    const val = Number($("max-bytes")?.value);
    for (const btn of document.querySelectorAll(
      ".lab-preset-btn[data-max-bytes]",
    )) {
      btn.classList.toggle("is-active", Number(btn.dataset.maxBytes) === val);
    }
  }

  function renderConfigurationAck(ack) {
    $("configuration").textContent = pretty(ack || {});
    const summaryEl = $("configuration-summary");
    if (!summaryEl) return;
    if (!ack || typeof ack !== "object" || !ack.effective_configuration) {
      summaryEl.textContent =
        "No Lab conversation opened yet. Click Run & inspect or Read back configuration to inspect active settings.";
      return;
    }
    const cfg = ack.effective_configuration;
    const mods = cfg.modules || {};
    const policy = mods.policy
      ? `${mods.policy.mode} (${mods.policy.implementation})`
      : "default";
    const sourceSel = mods.source_selection
      ? `${mods.source_selection.mode} (${String(mods.source_selection.implementation || "").replaceAll("_", " ")})`
      : "disabled";
    const bytes = Number(cfg.max_bytes);
    const bytesLabel = Number.isFinite(bytes)
      ? `${(bytes / 1024).toFixed(bytes % 1024 === 0 ? 0 : 1)} KB (${bytes.toLocaleString()} B)`
      : "default";
    const rows = [
      [
        "Profile",
        String(cfg.profile || state.profile || "baseline").replaceAll("_", " "),
      ],
      [
        "Session handle",
        ack.context_handle
          ? `…${String(ack.context_handle).slice(-10)}`
          : "pending",
      ],
      [
        "Deadline",
        cfg.deadline_ms
          ? `${Number(cfg.deadline_ms).toLocaleString()} ms`
          : "default",
      ],
      ["Evidence cap", bytesLabel],
      ["Retrieval order", orderLabel(cfg.order)],
      [
        "Override scope",
        ack.turn_override_expires_after_request
          ? "This turn only (resets after run)"
          : "This Lab conversation",
      ],
      ["Policy module", policy],
      ["Source selection", sourceSel],
    ];
    const dl = document.createElement("dl");
    dl.className = "config-summary-grid";
    for (const [label, value] of rows) {
      const wrap = document.createElement("div");
      const dt = document.createElement("dt");
      dt.textContent = label;
      const dd = document.createElement("dd");
      dd.textContent = value;
      wrap.append(dt, dd);
      dl.append(wrap);
    }
    summaryEl.replaceChildren(dl);
  }

  function controls() {
    for (const id of ["run", "inspect-controls", "new-conversation"])
      $(id).disabled = state.busy || !state.scope;
    $("refresh").disabled = state.busy;
    for (const id of ["skills-bench-inspect", "skills-bench-compare"])
      if ($(id))
        $(id).disabled = state.busy || !(state.skillScope || state.scope);
    for (const id of ["preview", "replay", "compare", "transfer"])
      $(id).disabled = state.busy || !state.runId;
    $("reverse").disabled = state.busy || !state.receipt;
    $("activate").disabled =
      state.busy || !state.preview || !$("review-ack").checked;
    $("forget-preview").disabled = state.busy || !$("forget-example").value;
  }

  async function task(action) {
    if (state.busy) return;
    state.busy = true;
    controls();
    try {
      await action();
    } catch (error) {
      if (!state.status) $("connection").textContent = "Backend unavailable";
      notice(error.message, true);
    } finally {
      state.busy = false;
      controls();
    }
  }

  async function api(op, payload = {}, options = {}) {
    const response = await fetch("/api/experimental-controller", {
      method: "POST",
      keepalive: options.keepalive === true,
      headers: {
        "Content-Type": "application/json",
        "X-AnisGuard-Token": window.__ANISGUARD_TOKEN__ || "",
      },
      body: JSON.stringify({ ...payload, op, repo_scope: state.scope }),
    });
    let value;
    try {
      value = await response.json();
    } catch {
      throw new Error(
        `Experimental backend unavailable (${response.status}). Reopen Learning Lab from the updated AnisGuard application.`,
      );
    }
    if (
      !response.ok ||
      value.error ||
      value.state === "refused" ||
      value.state === "unavailable"
    ) {
      if (/Unknown or expired conversation handle/.test(value.error || "")) {
        state.handle = null;
        state.profile = null;
      }
      throw new Error(
        value.error || value.reason || `Controller refused ${op}`,
      );
    }
    return value;
  }

  async function closeConversation(options = {}) {
    if (!state.handle) return;
    const context = {
      repo_scope: state.scope,
      context_handle: state.handle,
      client_id: state.client,
    };
    // Retain an unacknowledged departure so the next visit can retry and report it.
    sessionStorage.setItem(pendingCloseKey, JSON.stringify(context));
    const ack = await api("close", context, options);
    if (ack.closed !== true)
      throw new Error("The Lab conversation close was not acknowledged.");
    if (state.handle === context.context_handle) {
      state.handle = null;
      state.profile = null;
    }
    sessionStorage.removeItem(pendingCloseKey);
  }

  async function retryPendingClose() {
    const pending = JSON.parse(
      sessionStorage.getItem(pendingCloseKey) || "null",
    );
    if (!pending) return;
    if (pending.repo_scope !== state.scope)
      throw new Error("Pending Lab cleanup belongs to another repository.");
    try {
      const ack = await api("close", pending, { keepalive: true });
      if (ack.closed !== true)
        throw new Error(
          "Previous Lab conversation close was not acknowledged.",
        );
    } catch (error) {
      // A restart or an already-delivered pagehide request can expire this handle.
      if (!/Unknown or expired conversation handle/.test(error.message))
        throw new Error(
          `Previous Lab conversation cleanup failed: ${error.message}`,
          { cause: error },
        );
    }
    sessionStorage.removeItem(pendingCloseKey);
  }

  for (const link of document.querySelectorAll(".brand, #return-anisguard")) {
    link.addEventListener("click", (event) => {
      if (link.getAttribute("href").startsWith("#")) return;
      event.preventDefault();
      if (state.busy) {
        notice("Wait for the current Lab action to finish before returning.");
        return;
      }
      task(async () => {
        await closeConversation({ keepalive: true });
        const previous = document.referrer && new window.URL(document.referrer);
        if (
          previous?.origin === window.location.origin &&
          ["/", "/index.html"].includes(previous.pathname) &&
          window.history.length > 1
        )
          window.history.back();
        else window.location.assign(link.href);
      });
    });
  }

  window.addEventListener("pagehide", () => {
    closeConversation({ keepalive: true }).catch((error) => {
      console.error(
        "Lab conversation cleanup will be retried on return:",
        error,
      );
    });
  });

  function axes(values = fallbackAxes) {
    const container = $("axes");
    container.replaceChildren();
    for (const [key, options] of Object.entries(values)) {
      const field = document.createElement("div");
      field.className = "axis-field";
      const label = document.createElement("label");
      label.textContent = names[key] || key;
      const select = document.createElement("select");
      select.id = `axis-${key}`;
      label.htmlFor = select.id;
      if (key === "action_authority") {
        select.disabled = true;
        select.title =
          "Describes the explicit current request. Learning cannot grant authority.";
        label.textContent = "Action authority · current request only";
      }
      for (const value of options) {
        const option = document.createElement("option");
        option.value = value;
        option.textContent = value;
        select.append(option);
      }
      select.addEventListener("change", invalidatePreview);
      const helpKey = `Axis ${key}`;
      if (LAB_HELP[helpKey]) {
        const icon = document.createElement("span");
        icon.className = "lab-info-icon";
        icon.dataset.labHelp = helpKey;
        icon.tabIndex = 0;
        icon.setAttribute("role", "button");
        icon.setAttribute("aria-label", `Help with ${names[key] || key}`);
        icon.textContent = "?";
        label.append(icon);
      }
      field.append(label, select);
      container.append(field);
    }
    wireLabHelpIcons(container);
  }

  function invalidatePreview() {
    state.preview = null;
    $("preview-panel").hidden = true;
    $("review-ack").checked = false;
    controls();
  }

  async function loadStatus() {
    const status = await api("lab_status");
    state.status = status;
    $("connection").textContent =
      status.enabled === false
        ? "Learning unavailable"
        : "Persistent engine connected";
    $("qualification").textContent = pretty({
      capture: status.capture_status,
      quality: status.qualification,
      model_version: status.model_version,
    });
    const previous = Object.fromEntries(
      Object.keys(fallbackAxes).map((key) => [key, $(`axis-${key}`)?.value]),
    );
    axes(status.axes || fallbackAxes);
    for (const [key, value] of Object.entries(previous))
      if (value) $(`axis-${key}`).value = value;
    const episodes = $("episodes");
    episodes.replaceChildren();
    if (!status.episodes?.length) {
      const empty = document.createElement("p");
      empty.className = "empty";
      empty.textContent =
        "No development episodes yet. Run an actual request to begin.";
      episodes.append(empty);
    }
    for (const episode of (status.episodes || []).slice().reverse()) {
      const button = document.createElement("button");
      button.type = "button";
      button.className = `episode-button${episode.id === state.runId ? " selected" : ""}`;
      const title = document.createElement("strong");
      title.textContent = episode.text || episode.request_id || episode.id;
      const meta = document.createElement("small");
      meta.textContent = `${episode.reviewed ? "Reviewed" : "Not reviewed"} · ${episode.created_at || episode.id}`;
      button.append(title, meta);
      button.addEventListener("click", () =>
        task(() => inspectEpisode(episode.id)),
      );
      episodes.append(button);
    }
    const selected = $("forget-example").value;
    $("forget-example").replaceChildren();
    const none = document.createElement("option");
    none.value = "";
    none.textContent = "Choose a reviewed example";
    $("forget-example").append(none);
    for (const example of status.examples || []) {
      const option = document.createElement("option");
      option.value = example.id;
      option.textContent = `${example.id} · ${example.scope || "reviewed"}`;
      $("forget-example").append(option);
    }
    $("forget-example").value = selected;
  }

  async function conversation() {
    const profile = $("profile").value;
    if (!state.handle || state.profile !== profile) {
      await closeConversation();
      const ack = await api("open", { client_id: state.client, profile });
      state.handle = ack.context_handle;
      state.profile = profile;
      state.moduleDraft = {};
      renderModules(ack.effective_configuration);
      renderConfigurationAck(ack);
      renderOrderAcknowledgement(ack);
      $("handle-label").textContent = `${profile} · ${state.handle.slice(-10)}`;
    }
    return { context_handle: state.handle, client_id: state.client };
  }

  function controlPatch() {
    const patch = {
      deadline_ms: Number($("deadline").value),
      max_bytes: Number($("max-bytes").value),
      order: $("order").value,
    };
    if (Object.keys(state.moduleDraft).length)
      patch.modules = state.moduleDraft;
    return patch;
  }

  function orderLabel(order) {
    return order === "recall_first" ? "recall first" : "interpret first";
  }

  function renderOrderAcknowledgement(value) {
    const acknowledgement = value?.effective_configuration_ack || value || {};
    const order = acknowledgement.effective_configuration?.order;
    if (!order) return;
    const lifetime = acknowledgement.turn_override_expires_after_request
      ? "this turn only; it expires after this request"
      : "this Lab conversation";
    $("order-effective").textContent =
      `Acknowledged effective order: ${orderLabel(order)} · ${lifetime}.`;
  }

  function markOrderSelectionPending() {
    const scope = $("control-scope").value;
    const lifetime =
      scope === "turn" ? "this turn only" : "this Lab conversation";
    $("order-effective").textContent =
      `Selected ${orderLabel($("order").value)} for ${lifetime}; run to receive an execution acknowledgement.`;
  }

  const LIVE_V3_MODULE_FIELDS = {
    policy: {
      mode: new Set(["disabled", "shadow", "active"]),
      implementation: new Set(["rules"]),
    },
    source_selection: {
      mode: new Set(["disabled", "active"]),
      implementation: new Set(["bm25", "dense_spatial"]),
    },
  };

  function renderModules(configuration) {
    const container = $("module-controls");
    container.replaceChildren();
    const heading = document.createElement("p");
    heading.className = "muted small";
    heading.textContent = "Active v3 engine modules";
    const helpIcon = document.createElement("span");
    helpIcon.className = "lab-info-icon";
    helpIcon.dataset.labHelp = "Live Modules";
    helpIcon.tabIndex = 0;
    helpIcon.setAttribute("role", "button");
    helpIcon.setAttribute("aria-label", "Help with Active v3 engine modules");
    helpIcon.textContent = "?";
    heading.append(helpIcon);
    container.append(heading);
    for (const [name, options] of Object.entries(
      configuration?.modules || {},
    )) {
      const supported = LIVE_V3_MODULE_FIELDS[name];
      if (!supported) continue;
      const row = document.createElement("div");
      row.className = "module-control";
      const title = document.createElement("strong");
      title.textContent = name.replaceAll("_", " ");
      row.append(title);
      for (const [field, allValues] of [
        ["mode", ["disabled", "shadow", "active"]],
        [
          "implementation",
          state.moduleChoices[name] || [options.implementation],
        ],
      ]) {
        const values = allValues.filter((value) => supported[field].has(value));
        const label = document.createElement("label");
        label.textContent = field === "mode" ? "Execution" : "Implementation";
        const select = document.createElement("select");
        select.setAttribute("aria-label", `${name} ${field}`);
        for (const value of values) {
          const option = document.createElement("option");
          option.value = value;
          option.textContent = value.replaceAll("_", " ");
          select.append(option);
        }
        if (values.includes(options[field])) select.value = options[field];
        select.addEventListener("change", () => {
          state.moduleDraft[name] = {
            ...state.moduleDraft[name],
            [field]: select.value,
          };
          if (name === "policy" && field === "mode") {
            if (select.value === "disabled")
              state.moduleDraft[name].replacement = "rules";
            else delete state.moduleDraft[name].replacement;
          }
          notice(
            "Module change staged for the next run. The backend validates dependencies and returns the effective configuration.",
          );
        });
        label.append(select);
        row.append(label);
      }
      container.append(row);
    }
    wireLabHelpIcons(container);
  }

  async function runContext() {
    const context = await conversation();
    if ($("control-scope").value === "conversation") {
      const ack = await api("configure", { ...context, patch: controlPatch() });
      renderConfigurationAck(ack);
      renderOrderAcknowledgement(ack);
      return context;
    }
    return { ...context, turn_override: controlPatch() };
  }

  function request(text, prefix = "lab") {
    const value = {
      schema_version: 1,
      request_id: `${prefix}-${window.crypto.randomUUID()}`,
      repo_scope: state.scope,
      text,
      project_purpose: $("project-purpose").value,
      observations: [],
      constraints: [],
    };
    if ($("task-id").value.trim()) value.task_id = $("task-id").value.trim();
    return value;
  }

  function meaningOf(result) {
    const meaning =
      result.meaning ||
      result.features?.meaning ||
      result.module_outputs?.meaning?.prediction ||
      {};
    return meaning.axes || meaning;
  }

  function renderGraph(graph) {
    state.graph = graph;
    const detailsEl = $("graph-details");
    if (detailsEl) detailsEl.hidden = !graph;
    const select = $("graph-node");
    select.replaceChildren();
    const all = document.createElement("option");
    all.value = "";
    all.textContent = "All graph nodes";
    select.append(all);
    const nodes = Array.isArray(graph?.nodes)
      ? graph.nodes
      : Object.values(graph?.nodes || {});
    const edges = Array.isArray(graph?.edges)
      ? graph.edges
      : Object.values(graph?.edges || {});
    $("graph-counts").textContent = graph
      ? `${nodes.length} nodes · ${edges.length} typed relationships · ${graph.graph_id || "derived graph"}`
      : "No invocation graph emitted (legacy typed_hypergraph execution is retired in the unified v3 engine).";
    select.disabled = !nodes.length;
    for (const node of nodes) {
      const option = document.createElement("option");
      option.value = node.id;
      option.textContent = `${node.type || "node"} · ${node.source_identity?.path || node.id}`;
      select.append(option);
    }
    graphRelationships();
  }

  function graphRelationships() {
    const graph = state.graph;
    const selected = $("graph-node").value;
    const edges = Array.isArray(graph?.edges)
      ? graph.edges
      : Object.values(graph?.edges || {});
    const container = $("graph-relationships");
    container.replaceChildren();
    for (const edge of edges
      .filter(
        (item) =>
          !selected ||
          item.target === selected ||
          item.sources?.includes(selected),
      )
      .slice(0, 100)) {
      const row = document.createElement("div");
      row.className = "graph-relationship";
      const type = document.createElement("strong");
      type.textContent = edge.type;
      const endpoints = document.createElement("span");
      endpoints.textContent = `${(edge.sources || []).join(" + ")} → ${edge.target}`;
      const applicability = document.createElement("small");
      applicability.textContent = `Applicable: ${edge.applicability === null ? "unknown" : edge.applicability} · weight ${edge.weight ?? "unspecified"}`;
      row.append(type, endpoints, applicability);
      container.append(row);
    }
    const nodes = Array.isArray(graph?.nodes)
      ? graph.nodes
      : Object.values(graph?.nodes || {});
    $("graph").textContent = pretty(
      selected
        ? nodes.find((node) => node.id === selected)
        : graph || { state: "disabled", no_graph_fabricated: true },
    );
  }

  function renderCosts(execution = {}, outputs = {}) {
    const container = $("module-costs");
    container.replaceChildren();
    for (const [name, row] of Object.entries(execution)) {
      const line = document.createElement("div");
      line.className = "module-cost";
      const title = document.createElement("strong");
      title.textContent = name.replaceAll("_", " ");
      const mode = document.createElement("span");
      mode.textContent = `${row.mode} · ${row.implementation}`;
      const cost = document.createElement("span");
      const native = outputs[name];
      cost.textContent =
        name === "source_selection" && native
          ? `${Number(row.ms || 0).toFixed(2)} ms · ${row.calls || 0} calls · ${native.native_source_queries || 0} source queries · ${native.native_pool_candidates || 0} pool candidates · ${native.cache_hits || 0} cache hits · ${native.computed_now_queries || 0} computed now`
          : `${Number(row.ms || 0).toFixed(2)} ms · ${row.calls || 0} calls · ${row.operations || 0} operations`;
      line.append(title, mode, cost);
      container.append(line);
    }
  }

  function renderResult(result, episode = null) {
    state.result = result;
    state.request = episode?.request || result.request || state.request;
    state.runId = episode?.id || result.episode_id || state.runId;
    $("original-request").hidden = !state.request;
    $("original-request").textContent = state.request
      ? `Recorded request: ${state.request.text}\nProject goal: ${state.request.project_purpose}`
      : "";
    invalidatePreview();
    const elapsed = result.retrieval_end_to_end_ms ?? result.total_ms;
    const evidence =
      result.assessment?.emitted || result.assessment?.emitted_ids || [];
    const gaps = result.assessment?.gaps || [];
    const metrics = $("run-summary").querySelectorAll("strong");
    metrics[0].textContent =
      typeof elapsed === "number"
        ? `${(elapsed / 1000).toFixed(3)}s`
        : "Recorded";
    metrics[1].textContent = `${new TextEncoder().encode(result.packet || "").length} B`;
    metrics[2].textContent = Array.isArray(gaps)
      ? String(gaps.length)
      : "Unknown";
    $("interpretations").textContent = pretty({
      interpretations: result.interpretations,
      meaning: meaningOf(result),
      features: result.features,
      conditions: result.conditions,
    });
    $("requirements").textContent = pretty(result.requirements || []);
    $("graph").textContent = pretty(
      result.graph ||
        result.module_outputs?.graph || {
          graph_id: result.graph_id,
          relationship_output: result.module_outputs?.joint,
        },
    );
    renderGraph(result.graph || null);
    renderCosts(result.module_execution || {}, result.module_outputs || {});
    $("packet").textContent =
      result.packet ||
      "The engine emitted no evidence. Inspect its assessment for the reason.";
    $("modules").textContent = pretty({
      execution: result.module_execution,
      outputs: result.module_outputs,
      trace: result.trace,
      startup_ms: result.startup_ms,
      preparation_ms: result.learning_preparation_ms,
    });
    $("assessment").textContent = pretty(result.assessment || {});
    $("run-provenance").textContent =
      `Episode: ${state.runId || "capture unavailable"} · model: ${episode?.model_version || result.learning_model_version || result.model_version || result.prepared_methods_version || "reported in modules"} · source: ${episode?.source_version || result.state_version || "reported per candidate"} · emitted records: ${evidence.length || result.selected_ids?.length || 0}`;
    const meaning = meaningOf(result);
    const chips = $("meaning-summary");
    chips.replaceChildren();
    for (const key of Object.keys(fallbackAxes)) {
      const value = meaning[key] || "unknown";
      if ($(`axis-${key}`)) $(`axis-${key}`).value = value;
      const chip = document.createElement("span");
      chip.className = "axis-chip";
      chip.textContent = `${names[key]}: `;
      const bold = document.createElement("b");
      bold.textContent = value;
      chip.append(bold);
      chips.append(chip);
    }
    const candidates = $("candidates");
    candidates.replaceChildren();
    for (const candidate of result.candidates || []) {
      const card = document.createElement("div");
      card.className = "candidate";
      const header = document.createElement("div");
      header.className = "candidate-head";
      const path = document.createElement("strong");
      path.textContent = `${candidate.path}:${candidate.line_start}–${candidate.line_end}`;
      const selection = document.createElement("span");
      selection.textContent = (result.selected_ids || []).includes(candidate.id)
        ? "Selected"
        : "Not selected";
      header.append(path, selection);
      const metadata = document.createElement("p");
      metadata.textContent = `${candidate.id} · SHA256 ${candidate.source_sha256} · score ${candidate.score ?? "unknown"}`;
      const content = document.createElement("pre");
      content.textContent =
        candidate.content || "Metadata only in this recorded episode.";
      card.append(header, metadata, content);
      candidates.append(card);
    }
    renderConfigurationAck(
      result.effective_configuration_ack || episode?.configuration || {},
    );
    renderOrderAcknowledgement(
      result.effective_configuration_ack || episode?.configuration,
    );
    controls();
  }

  async function inspectEpisode(id) {
    const { episode } = await api("lab_get_run", { run_id: id });
    $("request-text").value = episode.request.text;
    $("project-purpose").value = episode.request.project_purpose;
    $("task-id").value = episode.request.task_id || "";
    renderResult(episode.prediction, episode);
    await loadStatus();
    notice(
      "Recorded prediction loaded. Its original request and source versions are retained.",
    );
  }

  function renderPreview(value, kind) {
    state.preview = value;
    state.previewKind = kind;
    $("review-ack").checked = false;
    $("preview-panel").hidden = false;
    $("preview-source").textContent =
      kind === "source_feedback"
        ? `Source decision ${value.decision_id} · ${value.outcome_type} · scope ${value.scope}`
        : kind === "forget"
          ? `Forgetting association: ${$("forget-example").value}`
          : `Correction for ${state.runId}: ${state.request?.text || "recorded request"}`;
    const changes = value.proposed_changes || {};
    $("preference-changes").textContent = pretty(
      changes.direct_preference_edit !== undefined
        ? {
            requested: changes.direct_preference_edit,
            scope: value.scope,
            association_id: changes.association_id,
            before: value.before,
            after: value.after,
          }
        : changes.preference ||
            changes.preferences ||
            changes.direct_preferences ||
            (value.change_kind === "learning"
              ? "No direct preference edit requested."
              : changes),
    );
    $("model-changes").textContent = pretty(
      changes.model_fitting !== undefined
        ? {
            fitting_performed: changes.model_fitting,
            parameters_changed: changes.parameters_changed,
            examples_before: changes.examples_before,
            examples_after: changes.examples_after,
            pre_version: value.pre_version,
            post_version: value.post_version,
          }
        : changes.learning ||
            changes.model ||
            changes.model_fit ||
            (value.change_kind === "preference"
              ? "No model fitting requested."
              : { before: value.before, after: value.after }),
    );
    if (kind === "source_feedback") {
      $("preference-changes").textContent =
        "Interpretation preferences are unchanged.";
      $("model-changes").textContent = pretty({
        reviewed_outcome: value.outcome_type,
        reward: value.reviewed_reward,
        effect:
          value.outcome_type === "retrieval"
            ? "Later eligible adaptive source choices can use this reviewed retrieval outcome."
            : "This records a separate delivery or acceptance outcome.",
        pre_version: value.pre_version,
        post_version: value.post_version,
      });
    }
    $("before-learning").textContent = pretty(
      value.before_learning_assessment ||
        "No prior score reported for this operation.",
    );
    $("preview-detail").textContent = pretty(value);
    controls();
    notice(
      "Preview prepared from the actual current model. Review scope and changes before activation.",
    );
  }

  function verification(title, result) {
    const container = $("verification-result");
    container.replaceChildren();
    const heading = document.createElement("h3");
    heading.textContent = title;
    const output = document.createElement("pre");
    output.textContent = pretty(result);
    container.append(heading, output);
  }

  $("run-form").addEventListener("submit", (event) => {
    event.preventDefault();
    task(async () => {
      notice("Running actual retrieval, inference and evidence rendering…");
      state.runId = null;
      state.request = request($("request-text").value);
      const result = await api("run", {
        ...(await runContext()),
        request: state.request,
      });
      renderResult(result);
      await loadStatus();
      notice(
        result.episode_id
          ? "Prediction captured before learning. Inspect the evidence, then correct what needs changing."
          : "Run completed. Episode capture was not acknowledged; correction is unavailable until capture succeeds.",
      );
    });
  });
  $("refresh").addEventListener("click", () => {
    if (!state.scope) window.location.reload();
    else task(loadStatus);
  });
  $("inspect-controls").addEventListener("click", () =>
    task(async () => {
      const acknowledgement = await api("inspect", await conversation());
      renderConfigurationAck(acknowledgement);
      renderOrderAcknowledgement(acknowledgement);
      notice("Effective configuration read back for this conversation.");
    }),
  );
  $("order").addEventListener("change", markOrderSelectionPending);
  $("control-scope").addEventListener("change", markOrderSelectionPending);
  $("new-conversation").addEventListener("click", () =>
    task(async () => {
      await closeConversation();
      state.moduleDraft = {};
      await conversation();
      notice(
        "New separate Lab conversation opened. Previous run records remain available.",
      );
    }),
  );
  $("correction-form").addEventListener("submit", (event) => {
    event.preventDefault();
    task(async () => {
      const meaning = Object.fromEntries(
        Object.keys(fallbackAxes)
          .filter((key) => key !== "action_authority")
          .map((key) => [key, $(`axis-${key}`).value]),
      );
      const conditions = {};
      const key = $("condition-key").value.trim();
      const value = $("condition-value").value.trim();
      if (key && !value)
        throw new Error(
          "Give the condition a value, or leave both condition fields empty.",
        );
      if (key)
        conditions[key] = key.startsWith("words_")
          ? value
              .split(",")
              .map((word) => word.trim())
              .filter(Boolean)
          : value;
      const exceptions = $("except-words")
        .value.split(",")
        .map((word) => word.trim())
        .filter(Boolean);
      if (exceptions.length) conditions.words_none = exceptions;
      const payload = {
        run_id: state.runId,
        meaning,
        scope: $("feedback-scope").value,
        conditions,
        change_kind: $("change-kind").value,
        reason: $("correction-reason").value,
      };
      if ($("task-id").value.trim())
        payload.task_id = $("task-id").value.trim();
      const requirements = Array.from(
        document.querySelectorAll('input[name="required-evidence"]:checked'),
      ).map((input) => input.value);
      if (requirements.length) payload.requirements = requirements;
      renderPreview(await api("lab_feedback_preview", payload), "feedback");
    });
  });
  for (const id of [
    "feedback-scope",
    "change-kind",
    "condition-key",
    "condition-value",
    "except-words",
    "correction-reason",
    "task-id",
  ])
    $(id).addEventListener("input", invalidatePreview);
  $("max-bytes")?.addEventListener("input", syncEvidencePresets);
  for (const btn of document.querySelectorAll(
    ".lab-preset-btn[data-max-bytes]",
  )) {
    btn.addEventListener("click", () => {
      if ($("max-bytes")) $("max-bytes").value = btn.dataset.maxBytes;
      syncEvidencePresets();
    });
  }
  for (const btn of document.querySelectorAll(
    ".lab-goal-preset-btn[data-goal-preset]",
  )) {
    btn.addEventListener("click", () => {
      if ($("project-purpose")) {
        $("project-purpose").value = btn.dataset.goalPreset;
        notice(`Project goal preset loaded (${btn.textContent.trim()}).`);
      }
    });
  }
  $("lab-help-popout-close")?.addEventListener("click", () =>
    closeLabPopout(true),
  );
  $("lab-help-popout")?.addEventListener("mouseenter", () =>
    window.clearTimeout(labPopoutHideTimer),
  );
  $("lab-help-popout")?.addEventListener("mouseleave", () => {
    if (!labPopoutPinned) {
      labPopoutHideTimer = window.setTimeout(() => closeLabPopout(false), 180);
    }
  });
  document.addEventListener("click", (event) => {
    const popout = $("lab-help-popout");
    if (
      popout &&
      !popout.hidden &&
      !popout.contains(event.target) &&
      !event.target.closest?.(".lab-info-icon")
    ) {
      closeLabPopout(false);
    }
  });
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && !$("lab-help-popout")?.hidden) {
      event.preventDefault();
      closeLabPopout(true);
    }
  });
  wireLabHelpIcons(document);
  syncEvidencePresets();
  document.addEventListener("click", (event) => {
    if (!window.__ANISGUARD_DESKTOP__ && !window.pywebview) return;
    const anchor = event.target?.closest?.('a[target="_blank"][href]');
    if (!anchor) return;
    let parsed;
    try {
      parsed = new window.URL(anchor.href, window.location.href);
    } catch {
      return;
    }
    if (
      parsed.protocol !== "https:" ||
      parsed.origin === window.location.origin
    ) {
      return;
    }
    event.preventDefault();
    const bridge = window.pywebview?.api?.open_external_url;
    const opener =
      typeof bridge === "function"
        ? Promise.resolve(bridge(parsed.href))
        : fetch("/api/client-launch/launch", {
            method: "POST",
            headers: {
              "Content-Type": "application/json",
              "X-AnisGuard-Token": window.__ANISGUARD_TOKEN__ || "",
            },
            body: JSON.stringify({
              action: "open_external_url",
              url: parsed.href,
            }),
          }).then((r) => (r.ok ? r.json() : { opened: false }));
    opener
      .then((res) => {
        if (res?.opened) {
          notice(`Opened ${parsed.hostname} in your system browser.`);
          return;
        }
        return navigator.clipboard?.writeText(parsed.href).then(() => {
          notice(`Copied link to clipboard: ${parsed.href}`);
        });
      })
      .catch(() => {
        navigator.clipboard
          ?.writeText(parsed.href)
          .then(() => notice(`Copied link to clipboard: ${parsed.href}`))
          .catch(() => notice(`External link: ${parsed.href}`));
      });
  });
  $("review-ack").addEventListener("change", controls);
  $("graph-node").addEventListener("change", graphRelationships);
  for (const checkbox of document.querySelectorAll(
    'input[name="required-evidence"]',
  ))
    checkbox.addEventListener("change", invalidatePreview);
  $("activate").addEventListener("click", () =>
    task(async () => {
      if (!state.preview || !$("review-ack").checked)
        throw new Error("Review this exact preview first.");
      const value = await api(
        state.previewKind === "forget" ? "lab_forget" : "lab_feedback_apply",
        {
          ...(await conversation()),
          preview_id: state.preview.preview_id,
          acknowledgement: state.preview.ack_sha256,
          reviewer: $("reviewer").value,
          reviewer_kind: $("reviewer-kind").value,
        },
      );
      state.receipt = value;
      invalidatePreview();
      await loadStatus();
      verification("Reviewed activation", value);
      notice(
        "Reviewed update activated. Replay the corrected example and test a new situation separately.",
      );
    }),
  );
  $("replay").addEventListener("click", () =>
    task(async () => {
      const value = await api("lab_replay", {
        ...(await runContext()),
        run_id: state.runId,
      });
      verification("Corrected-example replay · not transfer evidence", value);
      await loadStatus();
      notice(
        "Replay completed using the saved request and current reviewed state.",
      );
    }),
  );
  $("transfer").addEventListener("click", () =>
    task(async () => {
      if (!$("transfer-text").value.trim())
        throw new Error("Enter a new situation first.");
      const value = await api("lab_transfer", {
        ...(await runContext()),
        source_run_id: state.runId,
        request: request($("transfer-text").value, "transfer"),
      });
      verification(
        "New situation · independent quality still requires review",
        value,
      );
      await loadStatus();
      notice(
        "New input tested after the update. It was not supplied as a fitting target.",
      );
    }),
  );
  $("reverse").addEventListener("click", () =>
    task(async () => {
      const value = await api("lab_reverse", {
        ...(await conversation()),
        receipt_id: state.receipt.receipt_id,
        acknowledgement: state.receipt.post_version,
      });
      state.receipt = null;
      await loadStatus();
      verification("Activation reversed", value);
      notice(
        "Previous reviewed state restored. The original episodes remain inspectable.",
      );
    }),
  );
  $("compare").addEventListener("click", () =>
    task(async () => {
      notice(
        "Comparing the same request and source state under separate configuration handles…",
      );
      const value = await api("lab_compare", {
        run_id: state.runId,
        profiles: Array.from(
          document.querySelectorAll('input[name="compare-profile"]:checked'),
        ).map((input) => input.value),
        client_id: state.client,
      });
      const container = $("verification-result");
      container.replaceChildren();
      const grid = document.createElement("div");
      grid.className = "comparison-grid";
      for (const comparison of value.comparisons || []) {
        const card = document.createElement("article");
        card.className = "comparison-card";
        const title = document.createElement("h3");
        title.textContent = comparison.profile;
        const result = comparison.result;
        const body = document.createElement("p");
        body.textContent =
          comparison.error ||
          `${((result.retrieval_end_to_end_ms ?? result.total_ms) / 1000).toFixed(3)}s · ${result.selected_ids?.length || 0} selected · ${result.assessment?.gaps?.length ?? "unknown"} gaps`;
        const details = document.createElement("details");
        const summary = document.createElement("summary");
        summary.textContent = "Evidence & module outputs";
        const pre = document.createElement("pre");
        pre.textContent = pretty(comparison);
        details.append(summary, pre);
        card.append(title, body, details);
        grid.append(card);
      }
      container.append(grid);
      notice(
        "Configuration comparison complete. No configuration was promoted; unlabeled answer quality stays unknown.",
      );
    }),
  );
  $("forget-example").addEventListener("change", controls);
  $("forget-preview").addEventListener("click", () =>
    task(async () => {
      renderPreview(
        await api("lab_forget_preview", {
          example_id: $("forget-example").value,
          reason: "Owner requested forgetting from the Learning Lab.",
        }),
        "forget",
      );
      $("correction").scrollIntoView({ behavior: "smooth" });
    }),
  );

  function benchTable(target, headings, rows) {
    const table = document.createElement("table");
    const head = table.createTHead().insertRow();
    for (const label of headings) {
      const th = document.createElement("th");
      th.scope = "col";
      th.textContent = label;
      head.append(th);
    }
    const body = table.createTBody();
    for (const fields of rows) {
      const row = body.insertRow();
      for (const value of fields) row.insertCell().textContent = value;
    }
    $(target).replaceChildren(table);
  }

  async function skillBench(compare) {
    const status = $("skills-bench-status");
    const scope = state.skillScope || state.scope;
    if (!scope) return;
    status.textContent = compare
      ? "Running the same local exercise under both schedules…"
      : "Reading skill pack metadata…";
    try {
      const route = "/api/learning-lab/skills-bench";
      const headers = { "X-AnisGuard-Token": window.__ANISGUARD_TOKEN__ || "" };
      const response = compare
        ? await fetch(route + "/compare", {
            method: "POST",
            headers: { ...headers, "Content-Type": "application/json" },
            body: JSON.stringify({ repo_scope: scope }),
          })
        : await fetch(route + "?" + new URLSearchParams({ dir: scope }), {
            headers,
          });
      const data = await response.json();
      if (!response.ok || data.repo_scope !== scope || !data.success)
        throw new Error(
          data.reason || data.error || "The scoped skill check is unavailable.",
        );
      if (compare) {
        benchTable(
          "skills-bench-comparison",
          [
            "Exercise",
            "Schedule",
            "Verification",
            "Processes",
            "Log bytes",
            "Final gates",
          ],
          data.results.map((row) => [
            row.fixture.replaceAll("-", " "),
            row.schedule === "per_item_verification"
              ? "After every item"
              : "Once at the end",
            row.verification_ms + " ms",
            row.verification_processes,
            row.test_log_bytes,
            row.final_gates.filter((gate) => gate === "pass").length + "/4",
          ]),
        );
        status.textContent = data.same_final_files_and_gates
          ? "Both schedules finished with matching files and gate outcomes."
          : "The final files or verification outcomes differ. Review the table.";
      } else {
        benchTable(
          "skills-bench-inventory",
          ["Skill", "Modules", "Bytes", "Estimated tokens", "List items / KiB"],
          data.skills.map((row) => [
            row.skill,
            row.module_count,
            row.bytes,
            row.estimated_tokens,
            row.instruction_list_items_per_kib,
          ]),
        );
        status.textContent = data.skills.length
          ? data.basis
          : "No repository skill packs were available.";
      }
    } catch (error) {
      status.textContent = error.message;
    }
  }

  $("skills-bench-inspect")?.addEventListener("click", () =>
    task(() => skillBench(false)),
  );
  $("skills-bench-compare")?.addEventListener("click", () =>
    task(() => skillBench(true)),
  );
  axes();
  task(async () => {
    const statusUrl = state.skillScope
      ? `/api/experimental-controller?dir=${encodeURIComponent(state.skillScope)}`
      : "/api/experimental-controller";
    const response = await fetch(statusUrl);
    const status = await response.json().catch(() => null);
    if (!status || typeof status !== "object")
      throw new Error(
        "Experimental route unavailable. Invalid status response.",
      );
    if (status?.state === "refused") {
      $("scope").textContent =
        state.skillScope || status.repo_scope || "No project selected";
      $("connection").textContent = "Project folder required";
      notice(
        status.error ||
          status.reason ||
          "Learning Lab refused this directory. Select a project folder and reopen Learning Lab.",
        true,
      );
      return;
    }
    if (!response.ok || status?.state === "unavailable") {
      const reason =
        typeof status?.reason === "string"
          ? ` ${status.reason}`
          : typeof status?.error === "string"
            ? ` ${status.error}`
            : "";
      throw new Error(`Experimental route unavailable.${reason}`);
    }
    if (!status.repo_scope)
      throw new Error("Backend did not acknowledge an exact repository scope.");
    state.scope = status.repo_scope;
    await retryPendingClose();
    if (status.standalone) {
      $("return-anisguard").hidden = true;
      document.querySelector(".brand").href = "#page-title";
      document
        .querySelector(".brand")
        .setAttribute("aria-label", "AnisGuard Learning Lab");
    }
    state.moduleChoices = status.module_choices || {};
    if (status.profiles?.length) {
      $("profile").replaceChildren();
      $("compare-profiles").replaceChildren();
      const defaults = status.profiles.includes("personal_discrete")
        ? ["baseline", "personal_discrete", "personal_hamiltonian"]
        : status.profiles.includes("full_discrete")
          ? ["baseline", "full_discrete", "full_hamiltonian"]
          : status.profiles;
      for (const profile of status.profiles) {
        const option = document.createElement("option");
        option.value = profile;
        option.textContent = profile.replaceAll("_", " ");
        $("profile").append(option);
        const label = document.createElement("label");
        label.className = "check";
        const checkbox = document.createElement("input");
        checkbox.type = "checkbox";
        checkbox.name = "compare-profile";
        checkbox.value = profile;
        checkbox.checked = defaults.includes(profile);
        label.append(
          checkbox,
          document.createTextNode(profile.replaceAll("_", " ")),
        );
        $("compare-profiles").append(label);
      }
      $("profile").value = status.profiles.includes("personal_discrete")
        ? "personal_discrete"
        : status.profiles.includes("baseline")
          ? "baseline"
          : status.profiles[0];
    }
    $("scope").textContent = status.repo_scope;
    $("connection").textContent = "Preparing selected experimental route…";
    await loadStatus();
    notice(
      "Connected to the real repository engine. Runs and reviewed learning stay inside this repository.",
    );
  });
})();
