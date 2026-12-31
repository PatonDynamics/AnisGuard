// AnisGuard - App Controller Logic (Cross-Platform)

// Keep unexpected client failures visible to both the owner and browser QA.
// Expected offline fallbacks remain handled at their call sites.
window.__ANISGUARD_RUNTIME_ERRORS__ = [];
let hasUiRuntimeError = false;
function recordRuntimeError(kind, error) {
  const message =
    error instanceof Error
      ? error.message
      : String(error || "Unknown UI error");
  window.__ANISGUARD_RUNTIME_ERRORS__.push({ kind, message });
  hasUiRuntimeError = true;
  const backend = document.getElementById("backend-status");
  if (backend) {
    backend.textContent = "UI ERROR";
    backend.className = "font-red";
    backend.title = `${kind}: ${message}`;
  }
  console.error(`[AnisGuard ${kind}]`, error);
}
window.addEventListener("error", (event) =>
  recordRuntimeError("runtime error", event.error || event.message),
);
window.addEventListener("unhandledrejection", (event) =>
  recordRuntimeError("unhandled promise rejection", event.reason),
);

// HardwareSynth + synth live in ui/modules/hardware-synth.js
// signalRadar + RadarSweep live in ui/modules/radar-sweep.js
// renderLivePulse + loadLivePulse live in ui/modules/live-pulse.js

// Auth headers for all mutating API calls. The backend injects
// window.__ANISGUARD_TOKEN__ into index.html when serving it (browser
// mode); the desktop launcher bridge sets it directly (pywebview mode).
function apiHeaders() {
  return {
    "Content-Type": "application/json",
    "X-AnisGuard-Token": window.__ANISGUARD_TOKEN__ || "",
  };
}

// App Initialization
document.addEventListener("DOMContentLoaded", () => {
  const cliEnabled = document.getElementById("antigravity-cli-enabled");
  const cliStatus = document.getElementById("antigravity-cli-status");
  const cliTelemetry = document.getElementById("antigravity-cli-telemetry");
  const cliBrief = document.getElementById("antigravity-cli-brief");
  const cliCheck = document.getElementById("antigravity-cli-check");
  const cliConnectionCheck = document.getElementById(
    "antigravity-cli-connection-check",
  );
  const cliConnection = document.getElementById("antigravity-cli-connection");
  const cliInstall = document.getElementById("antigravity-cli-install");
  const cliApply = document.getElementById("antigravity-cli-apply");
  const cliPreview = document.getElementById("antigravity-cli-preview");
  let cliState = null;
  let cliPlan = null;
  const showCliFeedback = (message, brief, reveal = false) => {
    cliStatus.textContent = message;
    cliBrief.textContent = brief;
    if (reveal) cliTelemetry.open = true;
  };
  const showCli = (state, { reveal = false } = {}) => {
    cliState = state;
    cliEnabled.checked = state.enabled === true;
    cliEnabled.disabled = !state.supported;
    cliCheck.disabled =
      !state.enabled || !state.installed || !state.probe_available;
    cliConnectionCheck.disabled = cliCheck.disabled;
    cliInstall.disabled = !state.enabled || !state.supported;
    const checkState = !state.supported
      ? "Unavailable on this platform"
      : !state.probe_available
        ? "Offline checks require bubblewrap"
        : state.offline_probe === "passed"
          ? `Version ${state.version_observed}, offline check passed`
          : "Not verified this refresh";
    showCliFeedback(
      `${state.enabled ? "Enabled" : "Off"} · ${state.installed ? "Installed" : "Not installed"} · ${checkState} · ${state.connection_metadata === "observed" ? "Quota response observed; model execution unverified" : "Login not checked"} · Task dispatch not connected`,
      !state.enabled
        ? "Off"
        : state.connection_metadata === "observed"
          ? "Quota read"
          : state.offline_probe === "passed"
            ? "CLI verified"
            : "Enabled",
      reveal,
    );
    cliConnection.textContent = state.quotas
      ? `${state.models.length} advertised models:\n${state.models.map((model) => `${model.label} (${model.id})`).join("\n")}\n\n${state.quotas.map((q) => `${q.group} · ${q.period}: ${q.remaining_percent}% · resets ${q.resets_at}`).join("\n")}`
      : "Models and quota not checked.";
  };
  const cliRequest = async (operation, body = {}) => {
    const response = await fetch(
      `/api/antigravity-cli${operation ? `/${operation}` : ""}`,
      operation
        ? { method: "POST", headers: apiHeaders(), body: JSON.stringify(body) }
        : {},
    );
    const result = await response.json();
    if (!response.ok || result.success === false)
      throw new Error(result.error || "CLI request failed");
    return result;
  };
  const cliRefresh = async () => {
    try {
      showCli(await cliRequest(""));
    } catch (error) {
      showCliFeedback(error.message, "Status unavailable", true);
      cliEnabled.disabled =
        cliCheck.disabled =
        cliConnectionCheck.disabled =
        cliInstall.disabled =
          true;
    }
  };
  const cliBusy = async (action) => {
    cliEnabled.disabled =
      cliCheck.disabled =
      cliConnectionCheck.disabled =
      cliInstall.disabled =
      cliApply.disabled =
        true;
    try {
      await action();
    } catch (error) {
      await cliRefresh();
      showCliFeedback(error.message, "Check failed", true);
    } finally {
      cliApply.disabled = false;
    }
  };
  cliEnabled?.addEventListener("change", () =>
    cliBusy(async () => {
      cliPlan = null;
      cliPreview.hidden = cliApply.hidden = true;
      showCli(
        await cliRequest("option", {
          enabled: cliEnabled.checked,
          expected_enabled: cliState.enabled,
        }),
      );
    }),
  );
  cliCheck?.addEventListener("click", () =>
    cliBusy(async () => {
      showCliFeedback("Checking pinned binary offline…", "Checking CLI…");
      showCli(await cliRequest("probe"));
    }),
  );
  cliConnectionCheck?.addEventListener("click", () =>
    cliBusy(async () => {
      showCliFeedback(
        "Reading online model and quota metadata…",
        "Checking metadata…",
        true,
      );
      cliConnection.textContent = "Reading online model and quota metadata…";
      showCli(await cliRequest("connection"), { reveal: true });
    }),
  );
  cliInstall?.addEventListener("click", () =>
    cliBusy(async () => {
      const result = await cliRequest("preview-install");
      cliPlan = result.preview;
      cliPreview.textContent = `Version: ${cliPlan.version}\nTarget: ${cliPlan.target}\nSource: ${cliPlan.url}\nSHA-512: ${cliPlan.sha512}\n${cliPlan.scope}`;
      cliPreview.style.whiteSpace = "pre-wrap";
      cliPreview.style.overflowWrap = "anywhere";
      cliPreview.hidden = cliApply.hidden = false;
      showCli(cliState);
    }),
  );
  cliApply?.addEventListener("click", () =>
    cliBusy(async () => {
      if (!cliPlan) throw new Error("Review a fresh installation first.");
      showCliFeedback("Installing reviewed CLI…", "Installing…");
      showCli(await cliRequest("install", { preview_id: cliPlan.preview_id }));
      cliPlan = null;
      cliPreview.hidden = cliApply.hidden = true;
    }),
  );
  if (cliEnabled) {
    cliEnabled.disabled =
      cliCheck.disabled =
      cliConnectionCheck.disabled =
      cliInstall.disabled =
        true;
    cliRefresh();
  }

  const radarCanvasIds = ["radar-canvas", "guided-radar-canvas"];
  radarCanvasIds.forEach((id) => new RadarSweep(id));
  const addRepoBlips = (repositories) =>
    radarCanvasIds.forEach((id) =>
      radarInstances
        .get(document.getElementById(id))
        ?.addRepoBlips(repositories),
    );

  // DOM Elements
  const terminalOutput = document.getElementById("terminal-output");
  const targetDirInput = document.getElementById("target-dir-input");
  const rememberedTarget = localStorage.getItem("anisguard_target_dir");
  if (rememberedTarget) targetDirInput.value = rememberedTarget;
  const guidedWorkspaceInput = document.getElementById(
    "guided-workspace-input",
  );
  if (guidedWorkspaceInput && rememberedTarget)
    guidedWorkspaceInput.value = rememberedTarget;
  const keywordsInput = document.getElementById("keywords-input");
  const firewallCheckbox = document.getElementById("firewall-checkbox");
  const autocompleteCheckbox = document.getElementById("autocomplete-checkbox");
  const cbMetaDeveloper = document.getElementById("cb-metadev");

  // The top Identity Firewall rocker is a summary control for the same
  // backend setting as cb-metadev. Keep both views in lockstep.
  if (firewallCheckbox && cbMetaDeveloper) {
    firewallCheckbox.addEventListener("change", () => {
      cbMetaDeveloper.checked = firewallCheckbox.checked;
    });
    cbMetaDeveloper.addEventListener("change", () => {
      firewallCheckbox.checked = cbMetaDeveloper.checked;
    });
  }

  // Keep autocomplete switch and manual completions checkbox in sync
  const cbManual = document.getElementById("cb-manualcompletions");
  if (autocompleteCheckbox && cbManual) {
    autocompleteCheckbox.checked = !cbManual.checked;
    autocompleteCheckbox.addEventListener("change", () => {
      cbManual.checked = !autocompleteCheckbox.checked;
      autocompleteDraftEdited = true;
    });
    cbManual.addEventListener("change", () => {
      autocompleteCheckbox.checked = !cbManual.checked;
      autocompleteDraftEdited = true;
    });
  }

  const btnScan = document.getElementById("btn-scan");
  const btnDeploy = document.getElementById("btn-deploy");
  const btnOptimize = document.getElementById("btn-optimize");
  const runtimeReposEl = document.getElementById("runtime-repos");
  const helaRepositoryEl = document.getElementById("hela-repository");
  const helaDirectStatusEl = document.getElementById("hela-direct-status");
  const helaAssociatedStatusEl = document.getElementById(
    "hela-associated-status",
  );
  const helaCoactivationEl = document.getElementById("hela-coactivation");
  const helaGraphEl = document.getElementById("hela-graph");
  const helaHubsEl = document.getElementById("hela-hubs");
  const helaLifecycleEl = document.getElementById("hela-lifecycle");
  const helaReviewLineEl = document.getElementById("hela-review-line");
  const helaNativeLineEl = document.getElementById("hela-native-line");
  const hookGuardSummaryEl = document.getElementById("hook-guard-summary");
  const hookLoopCapEnabledEl = document.getElementById("hook-loop-cap-enabled");
  const hookLoopCapEl = document.getElementById("hook-loop-cap");
  const pluginContextInventorySummaryEl = document.getElementById(
    "plugin-context-inventory-summary",
  );
  const pluginContextInventoryResultsEl = document.getElementById(
    "plugin-context-inventory-results",
  );
  const pluginContextInventoryRowsEl = document.getElementById(
    "plugin-context-inventory-rows",
  );
  const pluginContextStateSummaryEl = document.getElementById(
    "plugin-context-state-summary",
  );
  const pluginContextCollisionListEl = document.getElementById(
    "plugin-context-collision-list",
  );
  const pluginContextCollisionSummaryEl = document.getElementById(
    "plugin-context-collisions-heading",
  );
  const pluginContextClientFilterEl = document.getElementById(
    "plugin-context-client-filter",
  );
  const pluginContextTypeFilterEl = document.getElementById(
    "plugin-context-type-filter",
  );
  const pluginContextStateFilterEl = document.getElementById(
    "plugin-context-state-filter",
  );
  const pluginContextActiveOnlyEl = document.getElementById(
    "plugin-context-active-only",
  );
  const PLUGIN_CONTEXT_ACTIVE_STATES = new Set([
    "active_repository",
    "configured_user",
    "installed_third_party",
    "client_bundled",
  ]);
  const PLUGIN_CONTEXT_STATE_HELP = {
    active_repository:
      "Checked into this repository and active for this project.",
    configured_user:
      "Configured in your personal user profile across projects.",
    installed_third_party:
      "Installed third-party plugin or extension found on this machine.",
    client_bundled: "Built into the AI client itself as a bundled default.",
    dormant: "Present on disk, currently inactive or turned off.",
    preserved_historical:
      "Archived older copy kept for reference — not loaded by active clients.",
    catalog_cache:
      "Cached marketplace or registry listing — not necessarily installed.",
    staging: "Temporary staging or install folder — not active.",
    incompatible: "Declared incompatible with the detected client or platform.",
    unknown:
      "Unclassified layout or missing manifest — review source path before trusting.",
  };
  const pluginContextMetadataFilters = [
    [
      "source",
      "All sources",
      (item) => pluginContextDisplay(item.provenance_class),
    ],
    ["profile", "All profiles", (item) => pluginContextDisplay(item.profile)],
    [
      "compatibility",
      "All compatibility states",
      (item) => pluginContextDisplay(item.compatibility_state),
    ],
    [
      "license",
      "All licence declarations",
      (item) => pluginContextFieldFilterValue(item, "license"),
    ],
    [
      "bundle",
      "All bundle declarations",
      (item) => pluginContextFieldFilterValue(item, "bundle"),
    ],
  ].map(([key, label, value]) => ({
    key,
    label,
    value,
    select: document.getElementById(`plugin-context-${key}-filter`),
  }));
  const pluginContextFilterSummaryEl = document.getElementById(
    "plugin-context-filter-summary",
  );
  let pluginContextInventory = null;
  let scannedRuntimeRepos = [];
  let repositoryLoadGeneration = 0;
  let explicitScanRequested = false;
  let hookApplyPreviews = {};
  let hookApplyReview = null;
  let hookReverseReview = null;
  const btnPanic = document.getElementById("btn-panic");
  const btnSound = document.getElementById("btn-sound");
  const panicCover = document.getElementById("panic-glass-cover");
  const panicScopeBadge = document.getElementById("panic-target-scope");
  const panicConfirmDialog = document.getElementById("panic-confirm-dialog");
  const panicTargetDir = () =>
    (targetDirInput && targetDirInput.value
      ? targetDirInput.value.trim()
      : "") || selectedActiveProject();
  const updatePanicScopeBadge = () => {
    if (!panicScopeBadge) return;
    const dir = panicTargetDir();
    panicScopeBadge.textContent = dir ? `Target: ${dir}` : "Target: —";
    panicScopeBadge.title = dir || "Enter or select a target directory";
  };
  targetDirInput?.addEventListener("input", updatePanicScopeBadge);
  targetDirInput?.addEventListener("change", updatePanicScopeBadge);
  document.addEventListener(
    "anisguard:active-project-changed",
    updatePanicScopeBadge,
  );
  updatePanicScopeBadge();

  // Status Elements
  const hostOSVal = document.getElementById("host-os-val");
  const reposCountVal = document.getElementById("repos-count-val");
  const vscodeStateVal = document.getElementById("vscode-state-val");
  const networkVal = document.getElementById("network-val");

  const renderBackendCapabilities = (report) => {
    const summary = document.getElementById("backend-capability-summary");
    const scope = document.getElementById("backend-capability-scope");
    const list = document.getElementById("backend-capability-list");
    if (!summary || !scope || !list || !report) return;
    const backend = String(report.backend || "unknown backend").replaceAll(
      "_",
      " ",
    );
    const target = String(
      report.target_platform || "unspecified target",
    ).replaceAll("_", " ");
    const runtime = String(
      report.execution_platform || "runtime unobserved",
    ).toUpperCase();
    summary.textContent = `${backend.toUpperCase()} · ${runtime}`;
    scope.textContent = `Target: ${target}. ${report.report_scope || "Route status only."}.`;
    const labels = {
      conversation_sampling: "Conversation sampling",
      optional_cli: "Optional CLI",
      work_plan_projection: "Work-plan projection",
      liaison: "Liaison",
      working_frontier_transactions: "Working frontier transactions",
      project_map: "Project Map",
      source_map: "Source Map",
      live_settings_keeper: "Live settings keeper",
      live_retrieval_transactions: "Live retrieval transactions",
      experimental_controller: "Experimental controller Lab",
    };
    list.replaceChildren();
    (Array.isArray(report.features) ? report.features : []).forEach(
      (feature) => {
        const row = document.createElement("li");
        const name = document.createElement("strong");
        const state = document.createElement("span");
        const detail = document.createElement("small");
        name.textContent =
          labels[feature.id] || String(feature.id || "Feature");
        state.textContent = ` · ${String(
          feature.state || "unreported",
        ).replaceAll("_", " ")}`;
        detail.textContent = String(feature.detail || "").trim();
        if (feature.endpoint) {
          detail.title = `Endpoint: ${feature.endpoint}`;
        }
        row.append(name, state, detail);
        list.append(row);
      },
    );
    if (!Array.isArray(report.features) || report.features.length === 0) {
      const empty = document.createElement("li");
      empty.textContent = "No backend feature routes were reported.";
      list.append(empty);
    }
  };

  const shieldLed = document.getElementById("shield-led");

  // Tabs
  const tabLog = document.getElementById("tab-log");
  const paneLog = document.getElementById("pane-log");
  const tabHelp = document.getElementById("tab-help");
  const paneHelp = document.getElementById("pane-help");

  // Network status detection
  const updateNetworkStatus = () => {
    if (navigator.onLine) {
      networkVal.innerText = "ONLINE";
      networkVal.classList.remove("font-red");
      networkVal.classList.add("font-green");
    } else {
      networkVal.innerText = "OFFLINE";
      networkVal.classList.remove("font-green");
      networkVal.classList.add("font-red");
    }
  };
  window.addEventListener("online", updateNetworkStatus);
  window.addEventListener("offline", updateNetworkStatus);
  updateNetworkStatus();

  tabHelp.addEventListener("click", () => {
    synth.playClick();
    tabHelp.classList.add("active");
    tabLog.classList.remove("active");
    paneHelp.classList.add("active");
    paneLog.classList.remove("active");
  });

  tabLog.addEventListener("click", () => {
    synth.playClick();
    tabLog.classList.add("active");
    tabHelp.classList.remove("active");
    paneLog.classList.add("active");
    paneHelp.classList.remove("active");
  });

  // Help mode controller (Basic Plain-English / Advanced How It Works)
  const btnHelpNonTech = document.getElementById("btn-help-nontech");
  const btnHelpTech = document.getElementById("btn-help-tech");
  const helpViewNonTech = document.getElementById("help-view-nontech");
  const helpViewTech = document.getElementById("help-view-tech");
  const helpTabs = [btnHelpNonTech, btnHelpTech].filter(Boolean);

  const setHelpMode = (mode = "nontech") => {
    const isTech = mode === "tech";
    if (btnHelpNonTech) {
      btnHelpNonTech.classList.toggle("active", !isTech);
      btnHelpNonTech.setAttribute("aria-selected", String(!isTech));
    }
    if (btnHelpTech) {
      btnHelpTech.classList.toggle("active", isTech);
      btnHelpTech.setAttribute("aria-selected", String(isTech));
    }
    if (helpViewNonTech) {
      helpViewNonTech.style.display = isTech ? "none" : "block";
      helpViewNonTech.hidden = isTech;
    }
    if (helpViewTech) {
      helpViewTech.style.display = isTech ? "block" : "none";
      helpViewTech.hidden = !isTech;
    }
  };
  window.setHelpMode = setHelpMode;
  setHelpMode("nontech");

  if (btnHelpNonTech && btnHelpTech && helpViewNonTech && helpViewTech) {
    btnHelpNonTech.addEventListener("click", () => {
      synth.playClick();
      setHelpMode("nontech");
    });

    btnHelpTech.addEventListener("click", () => {
      synth.playClick();
      setHelpMode("tech");
    });

    const helpTabList = btnHelpNonTech.closest('[role="tablist"]');
    helpTabList?.addEventListener("keydown", (event) => {
      const index = helpTabs.indexOf(event.target);
      if (index === -1) return;
      let nextIndex = null;
      if (event.key === "ArrowRight") nextIndex = (index + 1) % helpTabs.length;
      else if (event.key === "ArrowLeft")
        nextIndex = (index - 1 + helpTabs.length) % helpTabs.length;
      else if (event.key === "Home") nextIndex = 0;
      else if (event.key === "End") nextIndex = helpTabs.length - 1;
      if (nextIndex === null) return;
      event.preventDefault();
      const targetTab = helpTabs[nextIndex];
      setHelpMode(targetTab === btnHelpTech ? "tech" : "nontech");
      targetTab.focus();
    });
  }

  const renderSoundState = () => {
    if (!btnSound) return;
    const label = document.getElementById("sound-label");
    btnSound.classList.toggle("sound-on", synth.enabled);
    btnSound.classList.toggle("sound-muted", !synth.enabled);
    btnSound.setAttribute("aria-pressed", String(synth.enabled));
    btnSound.setAttribute(
      "aria-label",
      synth.enabled
        ? "Sound on — mute interface sounds"
        : "Sound off — enable interface sounds",
    );
    if (label) label.textContent = synth.enabled ? "SOUND ON" : "SOUND OFF";
  };
  synth.enabled = localStorage.getItem("anisguard_sound") !== "off";
  renderSoundState();

  // Sound remains a visible, owner-controlled part of both views.
  btnSound?.addEventListener("click", () => {
    synth.enabled = !synth.enabled;
    localStorage.setItem("anisguard_sound", synth.enabled ? "on" : "off");
    renderSoundState();
    if (synth.enabled) {
      synth.playClick();
    }
  });

  // Shared helper: load a clicked folder path directly into the upper Target & Manual Initialization inputs
  const loadFolderIntoInitInputs = (folderPath) => {
    const clean = String(folderPath || "").trim();
    if (!clean) return;
    const targetInput = document.getElementById("target-dir-input");
    const manualInput = document.getElementById("manual-dir-input");
    for (const input of [targetInput, manualInput]) {
      if (!input) continue;
      input.value = clean;
      input.dispatchEvent(new Event("input", { bubbles: true }));
      input.classList.remove("input-loaded-flash");
      void input.offsetWidth;
      input.classList.add("input-loaded-flash");
      setTimeout(() => input.classList.remove("input-loaded-flash"), 1400);
    }
    if (manualInput) {
      manualInput.scrollIntoView({ behavior: "smooth", block: "center" });
      manualInput.focus();
    }
    log(
      `[INIT TARGET LOADED] ${clean} — ready in Project Folder & Add Folder Manually above.`,
    );
  };

  // Logging helper — preserves selectable text and turns absolute repo paths into clickable Load/Copy links
  const log = (text, append = true, options = {}) => {
    const raw = String(text ?? "");
    if (!append) {
      terminalOutput.textContent = "";
    }
    const lineEl = document.createElement("div");
    lineEl.className = "terminal-log-line";
    const repoPath =
      typeof options.repoPath === "string" && options.repoPath.trim()
        ? options.repoPath.trim()
        : null;
    const idx = repoPath ? raw.indexOf(repoPath) : -1;
    if (repoPath && idx !== -1) {
      const before = raw.slice(0, idx);
      const after = raw.slice(idx + repoPath.length);
      if (before) {
        const preSpan = document.createElement("span");
        preSpan.className = "terminal-log-text";
        preSpan.textContent = before;
        lineEl.appendChild(preSpan);
      }
      const pathBtn = document.createElement("button");
      pathBtn.type = "button";
      pathBtn.className = "terminal-path-link";
      pathBtn.textContent = repoPath;
      pathBtn.title = `Load ${repoPath} into Project Folder & Manual Initialization above`;
      pathBtn.addEventListener("click", () =>
        loadFolderIntoInitInputs(repoPath),
      );
      lineEl.appendChild(pathBtn);

      const copyBtn = document.createElement("button");
      copyBtn.type = "button";
      copyBtn.className = "terminal-path-copy";
      copyBtn.textContent = "Copy";
      copyBtn.title = `Copy path ${repoPath}`;
      copyBtn.addEventListener("click", async () => {
        try {
          if (navigator.clipboard) {
            await navigator.clipboard.writeText(repoPath);
          } else {
            const ta = document.createElement("textarea");
            ta.value = repoPath;
            ta.setAttribute("readonly", "");
            ta.style.cssText = "position:fixed;top:0;opacity:0";
            document.body.appendChild(ta);
            ta.select();
            document.execCommand("copy");
            ta.remove();
          }
          copyBtn.textContent = "Copied";
          setTimeout(() => {
            copyBtn.textContent = "Copy";
          }, 1500);
        } catch {
          copyBtn.textContent = "Failed";
          setTimeout(() => {
            copyBtn.textContent = "Copy";
          }, 1500);
        }
      });
      lineEl.appendChild(copyBtn);

      if (after) {
        const postSpan = document.createElement("span");
        postSpan.className = "terminal-log-text";
        postSpan.textContent = after;
        lineEl.appendChild(postSpan);
      }
    } else {
      const textSpan = document.createElement("span");
      textSpan.className = "terminal-log-text";
      textSpan.textContent = raw;
      lineEl.appendChild(textSpan);
    }
    terminalOutput.appendChild(lineEl);
    terminalOutput.scrollTop = terminalOutput.scrollHeight;
  };

  // Tab Switching

  // Toggle Hazard Glass Cover
  panicCover.addEventListener("click", () => {
    synth.playFlipping();
    panicCover.classList.toggle("open");
    btnPanic.disabled = !panicCover.classList.contains("open");
    updatePanicScopeBadge();
  });

  // Initial Status Check
  const checkStatus = async ({ refreshContextContracts = true } = {}) => {
    const requestGeneration = ++repositoryLoadGeneration;
    const targetDir = targetDirInput.value || "";
    try {
      const res = await fetch(
        `/api/status?dir=${encodeURIComponent(targetDir)}`,
      );
      if (res.ok) {
        const data = await res.json();
        if (requestGeneration !== repositoryLoadGeneration) return;
        hostOSVal.innerText = data.host_system
          ? data.host_system.toUpperCase()
          : "DETECTED";
        renderBackendCapabilities(data.backend_capabilities);
        reposCountVal.innerText = data.repos.length;
        scannedRuntimeRepos = data.repos || [];
        renderRuntimeRepos();
        hookApplyPreviews = {};
        hookApplyReview = null;
        hookReverseReview = null;
        if (hookGuardSummaryEl) {
          const configured = scannedRuntimeRepos.filter(
            (repo) => repo.antigravity_hook_configured,
          ).length;
          const clientLoadStatus =
            data.antigravity_hook_client_loaded ===
            "not_tested_requires_fresh_client"
              ? "Fresh-client loading is unverified."
              : data.antigravity_hook_client_loaded
                ? `Client load status: ${data.antigravity_hook_client_loaded}.`
                : "Client loading status is unavailable.";
          hookGuardSummaryEl.textContent = data.antigravity_hook_guard_available
            ? `${configured} scanned repository hook entr${configured === 1 ? "y" : "ies"} configured on disk. ${clientLoadStatus}`
            : `Hook handler is unavailable in this installation. ${clientLoadStatus}`;
        }
        addRepoBlips(data.repos);
        if (data.scan_truncated) {
          log(
            `Scan stopped safely after ${data.scanned_directories || 0} folders. Choose a narrower projects folder for complete results.`,
          );
        }

        // Set default input if scanned path is different
        if (data.scanned_dir && !targetDirInput.value) {
          targetDirInput.value = data.scanned_dir;
        }
        updatePanicScopeBadge();
        if (data.scanned_dir) {
          rememberHomeProjectScope(data.scanned_dir, {
            force: !homeProjectScope,
          });
        }

        // Marker presence is not proof of client enforcement.
        const managedMarkerRepos = data.repos.filter(
          (repo) => repo.shield_managed_markers_present,
        ).length;
        if (managedMarkerRepos > 0) {
          shieldLed.classList.add("active");
          log(
            `Found complete AnisGuard exclusion marker blocks in ${managedMarkerRepos} scanned repos; client enforcement is unverified.`,
          );
        } else {
          shieldLed.classList.remove("active");
        }

        // An exact selected-profile policy comparison has not run.
        vscodeStateVal.classList.remove("font-green");
        vscodeStateVal.classList.remove("font-red");
        if (data.vscode_policy_status === "verified_match") {
          vscodeStateVal.innerText = "POLICY MATCH";
          vscodeStateVal.classList.add("font-green");
        } else if (data.vscode_policy_status === "verified_mismatch") {
          vscodeStateVal.innerText = "POLICY DIFFERS";
          vscodeStateVal.classList.add("font-red");
        } else {
          vscodeStateVal.innerText = "POLICY UNVERIFIED";
          vscodeStateVal.title =
            "No exact selected-profile policy comparison has been completed.";
        }

        // Configuration check states. Live disk probes are AUTHORITATIVE
        // only when the user hasn't explicitly saved a preference for that
        // key — otherwise the persisted preference wins (fixes "settings
        // keep turning themselves off after a scan").
        const cbManual = document.getElementById("cb-manualcompletions");
        if (
          cbManual &&
          !autocompleteDraftEdited &&
          !SERVER_SAVED_KEYS.has("cb-manualcompletions")
        ) {
          cbManual.checked = data.vscode_copilot_disabled;
          autocompleteCheckbox.checked = !cbManual.checked;
        }
        autocompleteCheckbox.title = `Detected editor settings ${data.vscode_copilot_disabled ? "confirm" : "do not confirm"} autocomplete disabled. The choice shown here is your preference; verify behavior inside your editor.`;
        if (
          data.ai_credits !== undefined &&
          !SERVER_SAVED_KEYS.has("cb-aicredits")
        ) {
          const aiCreditsCb = document.getElementById("cb-aicredits");
          if (aiCreditsCb) aiCreditsCb.checked = data.ai_credits;
        }
        if (
          data.js_scraper !== undefined &&
          !SERVER_SAVED_KEYS.has("cb-jsscraper")
        ) {
          const jsScraperCb = document.getElementById("cb-jsscraper");
          if (jsScraperCb) jsScraperCb.checked = data.js_scraper;
        }
        if (
          data.global_prompt_optimization !== undefined &&
          !SERVER_SAVED_KEYS.has("cb-globalprompt")
        ) {
          const globalPromptCb = document.getElementById("cb-globalprompt");
          if (globalPromptCb)
            globalPromptCb.checked = data.global_prompt_optimization;
        }
        if (typeof window.applyAnisGuardPlatformHints === "function") {
          window.applyAnisGuardPlatformHints(data.host_system);
        }
        if (typeof window.updateAntigravityProfileProbe === "function") {
          window.updateAntigravityProfileProbe(data);
        }
        if (typeof window.updateDeploySettingsSummary === "function") {
          window.updateDeploySettingsSummary();
        }
        // Update footer backend indicator (preserve UI error indicator if set)
        const backendEl = document.getElementById("backend-status");
        if (backendEl && !hasUiRuntimeError) {
          backendEl.innerText = "READY";
          backendEl.className = "font-green";
          backendEl.removeAttribute("title");
        }
        if (refreshContextContracts) {
          await refreshActiveProject();
          if (requestGeneration !== repositoryLoadGeneration) return;
        }
        document.dispatchEvent(
          new CustomEvent("anisguard:scan-complete", { detail: data }),
        );
      }
    } catch {
      if (requestGeneration !== repositoryLoadGeneration) return;
      const backendEl = document.getElementById("backend-status");
      if (backendEl && !hasUiRuntimeError) {
        backendEl.innerText = "OFFLINE";
        backendEl.className = "font-red";
      }
      log(
        `[WARNING] Failed to reach local loopback daemon. Interface operating in offline client mode.`,
      );
    }
  };

  const renderRuntimeRepos = () => {
    if (!runtimeReposEl) return;
    const previous = [
      ...runtimeReposEl.querySelectorAll('input[type="checkbox"]'),
    ];
    const known = new Set(previous.map((input) => input.value));
    const selected = new Set(
      previous.filter((input) => input.checked).map((input) => input.value),
    );
    const keepSelection = scannedRuntimeRepos.some((repo) =>
      known.has(repo.path),
    );
    activeProjectChoices = scannedRuntimeRepos;
    renderActiveProjectChoices();
    runtimeReposEl.replaceChildren();
    if (!scannedRuntimeRepos.length) {
      runtimeReposEl.textContent =
        "Scan a projects folder to choose repositories.";
      return;
    }
    scannedRuntimeRepos.forEach((repo) => {
      const label = document.createElement("label");
      const input = document.createElement("input");
      input.type = "checkbox";
      input.value = repo.path;
      input.checked = !keepSelection || selected.has(repo.path);
      const name = document.createElement("strong");
      name.textContent = ` ${repo.name}`;
      const pathText = document.createElement("span");
      pathText.className = "repo-path-text";
      pathText.textContent = repo.path;
      pathText.title = "Click to populate folder input, or copy";
      pathText.addEventListener("click", (event) => {
        event.stopPropagation();
        const targetInput = document.getElementById("target-dir-input");
        const manualInput = document.getElementById("manual-dir-input");
        if (targetInput) {
          targetInput.value = repo.path;
          targetInput.dispatchEvent(new Event("input", { bubbles: true }));
        }
        if (manualInput) {
          manualInput.value = repo.path;
          manualInput.dispatchEvent(new Event("input", { bubbles: true }));
        }
      });
      label.style.cursor = "pointer";
      label.title = `Click to use ${repo.name} as active/manual folder`;
      label.addEventListener("click", (event) => {
        if (
          event.target.tagName === "INPUT" ||
          event.target.tagName === "BUTTON"
        )
          return;
        const targetInput = document.getElementById("target-dir-input");
        const manualInput = document.getElementById("manual-dir-input");
        if (targetInput) {
          targetInput.value = repo.path;
          targetInput.dispatchEvent(new Event("input", { bubbles: true }));
        }
        if (manualInput) {
          manualInput.value = repo.path;
          manualInput.dispatchEvent(new Event("input", { bubbles: true }));
        }
      });
      const useBtn = document.createElement("button");
      useBtn.type = "button";
      useBtn.className = "repo-select-btn";
      useBtn.textContent =
        repo.path === activeProjectScope ? "ACTIVE ✓" : "USE PROJECT";
      if (repo.path === activeProjectScope) useBtn.classList.add("active");
      useBtn.title = `Select ${repo.name} as active project`;
      useBtn.addEventListener("click", (event) => {
        event.preventDefault();
        event.stopPropagation();
        const activeSelect = document.getElementById("active-project-select");
        if (activeSelect) activeSelect.value = repo.path;
        const targetInput = document.getElementById("target-dir-input");
        if (targetInput) targetInput.value = repo.path;
        setActiveProject(repo.path);
        runtimeReposEl.querySelectorAll(".repo-select-btn").forEach((btn) => {
          btn.textContent = "USE PROJECT";
          btn.classList.remove("active");
        });
        useBtn.textContent = "ACTIVE ✓";
        useBtn.classList.add("active");
      });
      const copy = document.createElement("button");
      copy.type = "button";
      copy.className = "repo-copy-btn";
      copy.textContent = "COPY PATH";
      copy.addEventListener("click", async (event) => {
        event.preventDefault();
        event.stopPropagation();
        try {
          await navigator.clipboard.writeText(repo.path);
          copy.textContent = "COPIED ✓";
        } catch {
          const range = document.createRange();
          range.selectNodeContents(pathText);
          const sel = window.getSelection();
          sel.removeAllRanges();
          sel.addRange(range);
          copy.textContent = "PRESS CTRL+C";
        }
        setTimeout(() => (copy.textContent = "COPY PATH"), 1800);
      });
      label.append(input, name, pathText, useBtn, copy);
      runtimeReposEl.append(label);
    });
  };

  const selectedRuntimeRepos = () =>
    [...(runtimeReposEl?.querySelectorAll("input:checked") || [])].map(
      (input) => input.value,
    );

  const setHeLaText = (element, value) => {
    if (element) element.textContent = value;
  };

  const countLabel = (value, singular, plural = `${singular}s`) => {
    const count = Number(value) || 0;
    return `${count} ${count === 1 ? singular : plural}`;
  };

  const helaLearningPauseReason = (association) => {
    if (association.learning_reason === "state_unavailable")
      return "The association graph could not be read.";
    if (association.learning_reason === "state_path_unavailable")
      return "The association graph path is unavailable.";
    if (association.learning_reason === "graph_write_unsafe")
      return "The association graph cannot be safely updated.";
    switch (association.write_lock_state) {
      case "busy":
        return "Another process is updating the association graph.";
      case "legacy_directory":
        return "An old lock directory is blocking graph updates.";
      case "unsafe":
        return "The graph's write lock failed a safety check.";
      case "unavailable":
        return "The graph's write lock is unavailable.";
      default:
        return "Graph updates are unavailable.";
    }
  };

  const setRagCardStatus = (text, toneClass = "status-neutral") => {
    const badge = document.getElementById("rag-card-status");
    if (!badge) return;
    badge.textContent = text;
    badge.className = `feature-card-status ${toneClass}`;
  };

  const resetHeLaSnapshot = (repository = "Scan and select a repository") => {
    setHeLaText(helaRepositoryEl, repository);
    setHeLaText(helaDirectStatusEl, "WAITING");
    setHeLaText(helaAssociatedStatusEl, "WAITING");
    setHeLaText(helaCoactivationEl, "—");
    setHeLaText(helaGraphEl, "—");
    setHeLaText(helaHubsEl, "—");
    setHeLaText(helaLifecycleEl, "—");
    setHeLaText(
      helaReviewLineEl,
      "Retirement, reactivation, and consolidation history will appear here.",
    );
    setHeLaText(helaNativeLineEl, "Native inspection has not run yet.");
    setRagCardStatus("READY", "status-neutral");
  };

  const loadHeLaSnapshot = async () => {
    const repoScope = selectedActiveProject();
    const read = beginProjectRead("hela", repoScope);
    if (!repoScope) {
      resetHeLaSnapshot();
      return;
    }
    resetHeLaSnapshot(repoScope);
    setHeLaText(helaNativeLineEl, "Inspecting native association state…");
    try {
      const response = await fetch(
        `/api/hela-status?dir=${encodeURIComponent(repoScope)}`,
        { signal: read.controller.signal },
      );
      const data = await response.json();
      if (!read.current()) return;
      if (data.repo_scope && data.repo_scope !== repoScope)
        throw new Error("Association inspection returned another project.");
      if (!response.ok || !data.success) {
        setHeLaText(helaDirectStatusEl, "UNAVAILABLE");
        setHeLaText(helaAssociatedStatusEl, "UNAVAILABLE");
        setHeLaText(
          helaNativeLineEl,
          data.error || "Native association inspection is unavailable.",
        );
        setRagCardStatus("UNAVAILABLE", "status-backend");
        return;
      }
      const association = data.memory?.association_memory || {};
      const lifecycle = data.lifecycle || {};
      const activity = lifecycle.lifecycle_activity || {};
      const consolidation = data.consolidation || {};
      const associatedPath = data.retrieval_paths?.associated;
      const associatedAvailable = associatedPath?.available === true;
      const associatedUnavailable =
        associatedPath?.available === false && data.process_mode !== "off";
      const learning = associatedAvailable && associatedPath?.learning === true;
      const learningPaused =
        associatedAvailable &&
        !learning &&
        association.learning_configured === true;
      let associatedStatus = "OFF";
      if (associatedUnavailable) associatedStatus = "UNAVAILABLE";
      else if (learning) associatedStatus = "LEARN MODE";
      else if (learningPaused) associatedStatus = "LEARNING PAUSED";
      else if (associatedAvailable) associatedStatus = "READ ONLY";
      setHeLaText(helaDirectStatusEl, "AVAILABLE");
      setHeLaText(helaAssociatedStatusEl, associatedStatus);
      if (!associatedUnavailable) {
        setHeLaText(
          helaCoactivationEl,
          countLabel(association.retrievals, "retrieval"),
        );
        setHeLaText(
          helaGraphEl,
          `${countLabel(association.nodes, "node")} · ${countLabel(association.edges, "link")}`,
        );
      }
      if (associatedUnavailable) {
        setRagCardStatus("BM25 ONLY", "status-warning");
      } else if (data.process_mode === "off" || !associatedAvailable) {
        setRagCardStatus("BM25 READY", "status-neutral");
      } else {
        const nodeCount = Number(association.nodes) || 0;
        setRagCardStatus(`ACTIVE · ${nodeCount} NODES`, "status-active");
      }
      setHeLaText(
        helaHubsEl,
        countLabel(lifecycle.hub_candidate_count, "candidate"),
      );
      setHeLaText(
        helaLifecycleEl,
        `${lifecycle.active_nodes || 0} active · ${lifecycle.retired_nodes || 0} retired`,
      );
      setHeLaText(
        helaReviewLineEl,
        `Recorded: ${countLabel(activity.retirements, "retirement")}, ${countLabel(activity.reactivations, "reactivation")}, ${countLabel(activity.reversals, "reversal")}. Consolidation: ${consolidation.pending_review || 0} pending, ${consolidation.approved || 0} approved, ${consolidation.rejected || 0} rejected, ${consolidation.reversed || 0} reversed.`,
      );
      const identity = data.native?.identity || {};
      const server = data.native?.server || {};
      const provenance = String(identity.build_provenance || "").trim();
      const revision = provenance.match(/day(\d+\.\d+)/i);
      const memoryStatus = data.memory || {};
      const hasRetentionReadback = [
        memoryStatus.active_episodes,
        memoryStatus.max_active_episodes,
        memoryStatus.episodic_bytes,
        memoryStatus.max_episodic_bytes,
      ].every(Number.isSafeInteger);
      const retentionReadback = hasRetentionReadback
        ? `Active episodes ${memoryStatus.active_episodes}/${memoryStatus.max_active_episodes} · bytes ${memoryStatus.episodic_bytes}/${memoryStatus.max_episodic_bytes}`
        : "Native retention readback unavailable";
      const learningDetail = associatedUnavailable
        ? "Native association status is unavailable. "
        : learningPaused
          ? `${helaLearningPauseReason(association)} `
          : "";
      setHeLaText(
        helaNativeLineEl,
        `${learningDetail}Native ${server.version || "runtime"} · ${revision ? `Day ${revision[1]} build` : provenance || "build unknown"} · ${retentionReadback} · native memory status`,
      );
    } catch (error) {
      if (!read.current()) return;
      setHeLaText(helaDirectStatusEl, "UNAVAILABLE");
      setHeLaText(helaAssociatedStatusEl, "UNAVAILABLE");
      setHeLaText(
        helaNativeLineEl,
        error?.message
          ? `Native association inspection failed: ${error.message}`
          : "Native association inspection failed.",
      );
      setRagCardStatus("UNAVAILABLE", "status-backend");
    }
  };

  window.loadHeLaSnapshot = loadHeLaSnapshot;
  window.resetHeLaSnapshot = resetHeLaSnapshot;
  document
    .getElementById("btn-hela-refresh")
    ?.addEventListener("click", loadHeLaSnapshot);

  // Full-Transparency Learning, Token Budget, Memory Factors & Doctor Panel (live disk state)
  const trStatusEl = document.getElementById("transparency-live-status");
  const trRepoEl = document.getElementById("transparency-repo-scope");
  const trCircuitEl = document.getElementById("tr-circuit-summary");
  const trPdgdEl = document.getElementById("tr-pdgd-summary");
  const trHookEl = document.getElementById("tr-hook-summary");
  const trQueueEl = document.getElementById("tr-queue-summary");
  const trMmapEl = document.getElementById("tr-mmap-summary");
  const trDoctorEl = document.getElementById("tr-doctor-summary");
  const trWeightsEl = document.getElementById("tr-pdgd-weights-line");
  const trBudgetMeter = document.getElementById("transparency-budget-meter");
  const trBudgetLabel = document.getElementById("transparency-budget-label");
  const trBudgetDetail = document.getElementById("transparency-budget-detail");
  const mfDecayInput = document.getElementById("mf-episodic-decay");
  const mfPriorInput = document.getElementById("mf-prior-strength");
  const mfHelaInput = document.getElementById("mf-hela-fallback");

  const activeTransparencyDir = () =>
    selectedActiveProject() ||
    (targetDirInput && targetDirInput.value ? targetDirInput.value.trim() : "");

  let transparencyLoadedScope = "";
  let doctorLoadedScope = "";

  const setTrStatus = (msg) => {
    if (trStatusEl) trStatusEl.textContent = String(msg || "");
  };

  const loadTransparencySnapshot = async () => {
    const dir = activeTransparencyDir();
    const read = beginProjectRead("transparency", dir);
    const qs = dir ? `?dir=${encodeURIComponent(dir)}` : "";
    try {
      const resp = await fetch(`/api/transparency${qs}`, {
        signal: read.controller.signal,
      });
      const data = await resp.json();
      if (!read.current()) return;
      if (!resp.ok || !data.success) {
        setTrStatus(data.error || "Failed to load transparency telemetry.");
        return;
      }
      transparencyLoadedScope = dir;
      if (trRepoEl)
        trRepoEl.textContent = data.repo_scope || dir || "Active workspace";
      const circ = data.compiled_tier_circuit || {};
      if (trCircuitEl) {
        trCircuitEl.textContent = circ.present
          ? `${circ.observed_rows || 0} rows (${String(circ.version || "").slice(0, 8)})`
          : "Uncompiled";
      }
      const pdgd = data.pdgd || {};
      const gp = pdgd.global_pdgd_prior || {};
      if (trPdgdEl) {
        trPdgdEl.textContent = `Local ${pdgd.pdgd_updates || 0} / Global ${gp.global_updates || 0} (${pdgd.active_path_boosts || 0} boosts)`;
      }
      const eff = pdgd.effective_pdgd_weights || {};
      if (trWeightsEl) {
        const parts = Object.entries(eff).map(
          ([k, v]) => `${k}=${Number(v).toFixed(3)}`,
        );
        trWeightsEl.textContent = parts.length
          ? `Effective PDGD: ${parts.join(" · ")}`
          : "Default PDGD weights active.";
      }
      const mf = pdgd.memory_factors || {};
      if (mfDecayInput && mf.episodic_actr_decay != null) {
        mfDecayInput.value = Number(mf.episodic_actr_decay).toFixed(2);
      }
      if (mfPriorInput && mf.pdgd_prior_strength != null) {
        mfPriorInput.value = Number(mf.pdgd_prior_strength).toFixed(1);
      }
      if (mfHelaInput && mf.hela_coedit_fallback != null) {
        mfHelaInput.value = Number(mf.hela_coedit_fallback).toFixed(2);
      }
      const hh = data.hook_health || {};
      if (trHookEl) {
        trHookEl.textContent = hh.present
          ? `${hh.events_recorded || 0} events · ${hh.schema_mismatch_count || 0} schema mismatches`
          : "Awaiting hook event";
      }
      const pb = data.playbooks || {};
      const hela = data.hela || {};
      if (trQueueEl) {
        trQueueEl.textContent = `${pb.count || 0} playbooks · ${hela.pending_consolidations || 0} pending HeLa (${hela.active_nodes || 0}N/${hela.active_edges || 0}E)`;
      }
      const mm = data.mmap_index || {};
      if (trMmapEl) {
        const mb = mm.sidecar_bytes
          ? (mm.sidecar_bytes / (1024 * 1024)).toFixed(1)
          : "0.0";
        trMmapEl.textContent = mm.sidecar_present
          ? `${mm.sidecar_fresh ? "ACTIVE" : "STALE"} (${mb} MB .agbin)`
          : mm.index_present
            ? "ASCII index only"
            : "Not indexed";
      }
      const tb = data.token_budget || {};
      const pct = Math.max(0, Math.min(100, Number(tb.percent || 0)));
      if (trBudgetMeter) {
        trBudgetMeter.value = pct;
        trBudgetMeter.textContent = `${pct.toFixed(1)}%`;
      }
      if (trBudgetLabel) {
        trBudgetLabel.textContent = `Model Token Budget (${tb.model || "unknown"}): ${pct.toFixed(1)}%`;
      }
      if (trBudgetDetail) {
        trBudgetDetail.textContent = `Zone: ${tb.zone || "healthy"} · Window: ${tb.window_tokens || 128000} tok`;
      }
      setTrStatus(`Telemetry refreshed at ${data.generated_at || "now"}.`);
    } catch (err) {
      if (read.current() && err?.name !== "AbortError")
        setTrStatus(
          `Transparency telemetry unavailable: ${err?.message || err}`,
        );
    }
  };

  const runDoctorPanel = async () => {
    const dir = activeTransparencyDir();
    const read = beginProjectRead("doctor", dir);
    const qs = dir ? `?dir=${encodeURIComponent(dir)}` : "";
    try {
      const resp = await fetch(`/api/doctor${qs}`, {
        signal: read.controller.signal,
      });
      const data = await resp.json();
      if (!read.current()) return;
      if (!resp.ok || !data.success) {
        setTrStatus(data.error || "Doctor check failed.");
        return;
      }
      doctorLoadedScope = dir;
      const s = data.summary || {};
      if (trDoctorEl) {
        trDoctorEl.textContent = `${String(data.status || "").toUpperCase()} (${s.passed || 0}/${s.total || 0} ok, ${s.warnings || 0} warn)`;
      }
      setTrStatus(
        `Doctor completed: ${data.status} (${s.passed}/${s.total} passed).`,
      );
    } catch (err) {
      if (read.current() && err?.name !== "AbortError")
        setTrStatus(`Doctor error: ${err?.message || err}`);
    }
  };

  document
    .getElementById("btn-transparency-refresh")
    ?.addEventListener("click", () => {
      loadTransparencySnapshot();
      runDoctorPanel();
    });
  document
    .getElementById("btn-transparency-doctor")
    ?.addEventListener("click", runDoctorPanel);
  document
    .getElementById("btn-transparency-undo")
    ?.addEventListener("click", async () => {
      try {
        const resp = await fetch("/api/learning/undo", {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
            "X-AnisGuard-Token": window.__ANISGUARD_TOKEN__ || "",
          },
          body: JSON.stringify({ dir: activeTransparencyDir() }),
        });
        const data = await resp.json();
        setTrStatus(
          data.success
            ? `Learning undo: ${data.status} (${data.reversed_event_id || "none"})`
            : `Undo failed: ${data.error || resp.status}`,
        );
        await loadTransparencySnapshot();
      } catch (err) {
        setTrStatus(`Undo request failed: ${err?.message || err}`);
      }
    });
  document
    .getElementById("btn-transparency-bundle")
    ?.addEventListener("click", async () => {
      const dir = activeTransparencyDir();
      const qs = dir ? `?dir=${encodeURIComponent(dir)}` : "";
      try {
        const resp = await fetch(`/api/support-bundle${qs}`, {
          headers: { "X-AnisGuard-Token": window.__ANISGUARD_TOKEN__ || "" },
        });
        const data = await resp.json();
        if (!resp.ok || !data.success) {
          setTrStatus(data.error || "Support bundle generation failed.");
          return;
        }
        const blob = new window.Blob([JSON.stringify(data, null, 2)], {
          type: "application/json",
        });
        const url = URL.createObjectURL(blob);
        const a = document.createElement("a");
        a.href = url;
        a.download = "anisguard-support-bundle-redacted.json";
        a.click();
        URL.revokeObjectURL(url);
        setTrStatus("Redacted support bundle downloaded.");
      } catch (err) {
        setTrStatus(`Support bundle error: ${err?.message || err}`);
      }
    });
  document
    .getElementById("transparency-factors-form")
    ?.addEventListener("submit", async (evt) => {
      evt.preventDefault();
      try {
        const payload = {
          dir: activeTransparencyDir(),
          memory_factors: {
            episodic_actr_decay: Number(mfDecayInput?.value),
            pdgd_prior_strength: Number(mfPriorInput?.value),
            hela_coedit_fallback: Number(mfHelaInput?.value),
          },
        };
        const resp = await fetch("/api/memory-factors", {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
            "X-AnisGuard-Token": window.__ANISGUARD_TOKEN__ || "",
          },
          body: JSON.stringify(payload),
        });
        const data = await resp.json();
        setTrStatus(
          data.success
            ? `Memory factors ${data.status}.`
            : `Save failed: ${data.error || resp.status}`,
        );
        await loadTransparencySnapshot();
      } catch (err) {
        setTrStatus(`Save memory factors error: ${err?.message || err}`);
      }
    });

  const syncTransparencyPanelIfNeeded = () => {
    const dir = activeTransparencyDir();
    if (trRepoEl) trRepoEl.textContent = dir || "Active workspace";
    if (transparencyLoadedScope !== dir) {
      void loadTransparencySnapshot();
    }
    if (doctorLoadedScope !== dir) {
      void runDoctorPanel();
    }
  };

  document.addEventListener("anisguard:active-project-changed", () => {
    const dir = activeTransparencyDir();
    transparencyLoadedScope = "";
    doctorLoadedScope = "";
    if (trRepoEl) trRepoEl.textContent = dir || "Active workspace";
    if (document.getElementById("card-rag")?.classList.contains("open")) {
      void loadTransparencySnapshot();
      void runDoctorPanel();
    } else {
      if (trDoctorEl) trDoctorEl.textContent = "Awaiting check";
      setTrStatus(
        dir
          ? `Active project set to ${dir}. Expand BM25 & HeLa RAG or click Refresh Telemetry.`
          : "Select an active project to inspect telemetry.",
      );
    }
  });

  window.loadTransparencySnapshot = loadTransparencySnapshot;
  window.runDoctorPanel = runDoctorPanel;
  window.syncTransparencyPanelIfNeeded = syncTransparencyPanelIfNeeded;
  void initializeActiveProject().then(() => {
    updatePanicScopeBadge();
    loadTransparencySnapshot();
    runDoctorPanel();
  });

  let runtimeBusy = false;
  const runRuntimeAdapter = async (operation) => {
    if (
      runtimeBusy ||
      deploymentBusy ||
      editorLiveBusy ||
      document.getElementById("deployment-review")?.open
    )
      return;
    const clients = [
      document.getElementById("runtime-antigravity")?.checked && "antigravity",
      document.getElementById("runtime-codex")?.checked && "codex",
      document.getElementById("runtime-claude")?.checked && "claude",
    ].filter(Boolean);
    const repos = selectedRuntimeRepos();
    if (!clients.length || !repos.length) {
      log("[RUNTIME] Select at least one scanned repository and client.");
      return;
    }
    const restoring = operation === "reverse";
    const receiptInput = document.getElementById("runtime-receipt");
    const payload = {
      dir: targetDirInput.value,
      repos,
      clients,
      global_memory:
        document.getElementById("cb-globalmemory")?.checked === true,
      receipt_dir: restoring ? receiptInput.value.trim() : undefined,
    };
    if (restoring && !payload.receipt_dir) {
      log(
        "[RUNTIME] Enter the recovery receipt directory from the earlier apply.",
      );
      return;
    }
    const buttons = [
      "btn-runtime-preview",
      "btn-runtime-apply",
      "btn-runtime-reverse",
    ].map((id) => document.getElementById(id));
    runtimeBusy = true;
    buttons.forEach((button) => {
      button.disabled = true;
    });
    const request = (action, body) =>
      safeFetchJson(`/api/runtime/${action}`, {
        method: "POST",
        headers: apiHeaders(),
        body: JSON.stringify(body),
      });
    try {
      const preview = await request(
        restoring ? "reverse-preview" : "preview",
        payload,
      );
      if (preview.success !== true || !preview.preview_id)
        throw new Error(
          preview.error || "Client preview could not be verified.",
        );
      if (!(await reviewDeployment(preview, restoring))) {
        log("[RUNTIME] Review cancelled; client files were not changed.");
        return;
      }
      log(`[RUNTIME RECOVERY] ${preview.receipt_root || preview.receipt_dir}`);
      const result = await request(restoring ? "reverse" : "apply", {
        ...payload,
        preview_id: preview.preview_id,
        confirm: restoring ? undefined : "APPLY",
      });
      if (
        result.success !== true ||
        (restoring ? result.reversed !== true : result.files_applied !== true)
      )
        throw new Error(
          result.error || "Client file operation was not verified.",
        );
      if (result.receipt_dir) receiptInput.value = result.receipt_dir;
      log(
        `[RUNTIME] ${restoring ? "Prior client files restored" : "Reviewed client files applied"}. Recovery: ${result.receipt_dir}. Restart the selected AI client and verify its connection; running state is not yet verified.`,
      );
    } catch (error) {
      log(`[RUNTIME] ${error.message}`);
    } finally {
      loadSettingsState();
      runtimeBusy = false;
      buttons.forEach((button) => {
        button.disabled = false;
      });
    }
  };

  document
    .getElementById("btn-runtime-preview")
    ?.addEventListener("click", () => runRuntimeAdapter("preview"));
  document
    .getElementById("btn-runtime-apply")
    ?.addEventListener("click", () => runRuntimeAdapter("apply"));
  document
    .getElementById("btn-runtime-reverse")
    ?.addEventListener("click", () => runRuntimeAdapter("reverse"));

  const selectedHookRepos = selectedRuntimeRepos;

  const clearHookReviews = () => {
    hookApplyPreviews = {};
    hookApplyReview = null;
    hookReverseReview = null;
  };

  const hookReviewSnapshot = (repos, checkpointInterval) => ({
    targetDir: targetDirInput.value,
    repos: [...repos],
    checkpointInterval,
  });

  const hookReviewStillMatches = (review, repos, checkpointInterval) =>
    Boolean(
      review &&
      review.targetDir === targetDirInput.value &&
      review.checkpointInterval === checkpointInterval &&
      JSON.stringify(review.repos) === JSON.stringify(repos),
    );

  const classifyHookResults = (repos, data, operation) => {
    const results = Array.isArray(data?.results) ? data.results : [];
    const seen = new Set();
    if (
      results.length !== repos.length ||
      results.some((item, index) => {
        const repo = String(item?.repo || "").replaceAll("\\", "/");
        if (
          !repo ||
          repo !== repos[index].replaceAll("\\", "/") ||
          seen.has(repo)
        )
          return true;
        seen.add(repo);
        return false;
      })
    ) {
      return null;
    }

    return results.map((item) => {
      let state = "refused";
      if (item.available && item.change_required === false) {
        state = "unchanged";
      } else if (item.available && item.change_required === true) {
        if (operation === "apply") {
          const validPreHash =
            item.pre_hash === null || /^[a-f0-9]{64}$/i.test(item.pre_hash);
          if (validPreHash && /^[a-f0-9]{64}$/i.test(item.post_hash || "")) {
            state = "actionable";
          }
        } else if (typeof item.receipt_id === "string" && item.receipt_id) {
          state = "actionable";
        }
      }
      return { ...item, review_state: state };
    });
  };

  const hookReviewGroup = (review, state) =>
    review.rows
      .filter((item) => item.review_state === state)
      .map((item) => item.repo || item.target || "unknown repository");

  const hookReviewConfirmation = (verb, review) => {
    const actionableLabel = verb === "apply" ? "Apply" : "Restore";
    const actionable = hookReviewGroup(review, "actionable");
    const unchanged = hookReviewGroup(review, "unchanged");
    const refused = review.rows
      .filter((item) => item.review_state === "refused")
      .map(
        (item) =>
          `${item.repo || item.target || "unknown repository"}: ${item.reason || "preview evidence was incomplete"}`,
      );
    return [
      `${actionableLabel} hooks for these reviewed repositories:\n${actionable.join("\n")}`,
      `Already configured or no change needed (${unchanged.length}):\n${unchanged.join("\n") || "None"}`,
      `Refused and excluded (${refused.length}):\n${refused.join("\n") || "None"}`,
      `Only the ${actionable.length} actionable entr${actionable.length === 1 ? "y" : "ies"} will be sent for ${verb}.`,
    ].join("\n\n");
  };

  const hookCheckpointInterval = () => {
    if (!hookLoopCapEnabledEl?.checked) return 0;
    const value = Number.parseInt(hookLoopCapEl?.value || "", 10);
    return Number.isInteger(value) && value >= 1 && value <= 128 ? value : -1;
  };

  hookLoopCapEnabledEl?.addEventListener("change", () => {
    if (hookLoopCapEl) hookLoopCapEl.disabled = !hookLoopCapEnabledEl.checked;
    clearHookReviews();
  });
  hookLoopCapEl?.addEventListener("change", () => {
    clearHookReviews();
    const value = Number.parseInt(hookLoopCapEl.value, 10);
    if (Number.isInteger(value) && value >= 1 && value <= 128) {
      setWorkflowOverrideValue("checkpoint_interval", value);
    }
  });

  const logHookResults = (prefix, data) => {
    (data?.results || []).forEach((item) => {
      const targetPath = item.repo || item.target || "";
      const state = item.available
        ? item.action ||
          (item.applied ? "applied" : item.reversed ? "reversed" : "ready")
        : `REFUSED: ${item.reason || "unknown reason"}`;
      log(`[HOOK ${prefix}] ${targetPath}: ${state}`, true, {
        repoPath: targetPath,
      });
    });
  };

  const previewHooks = async () => {
    const repos = selectedHookRepos();
    const checkpointInterval = hookCheckpointInterval();
    if (!repos.length) {
      log("[HOOK] Select at least one scanned repository.");
      return;
    }
    if (checkpointInterval < 0) {
      log(
        "[HOOK] PostInvocation checkpoint interval must be between 1 and 128.",
      );
      return;
    }
    clearHookReviews();
    const data = await safeFetchJson("/api/antigravity-hooks/preview", {
      method: "POST",
      headers: apiHeaders(),
      body: JSON.stringify({
        dir: targetDirInput.value,
        repos,
        checkpoint_interval: checkpointInterval,
      }),
    });
    const rows = classifyHookResults(repos, data, "apply");
    if (!rows) {
      log(
        "[HOOK PREVIEW] The response did not cover the exact selected repositories; preview again before applying.",
      );
      if (hookGuardSummaryEl)
        hookGuardSummaryEl.textContent =
          "Preview did not match the full checked selection. No apply is ready.";
      return;
    }
    hookApplyReview = {
      ...hookReviewSnapshot(repos, checkpointInterval),
      rows,
    };
    rows.forEach((item) => {
      if (item.review_state === "actionable") {
        hookApplyPreviews[item.repo] = {
          pre_hash: item.pre_hash,
          post_hash: item.post_hash,
        };
      }
    });
    logHookResults("PREVIEW", data);
    if (hookGuardSummaryEl) {
      const ready = rows.filter(
        (item) => item.review_state === "actionable",
      ).length;
      const unchanged = rows.filter(
        (item) => item.review_state === "unchanged",
      ).length;
      const refused = rows.filter(
        (item) => item.review_state === "refused",
      ).length;
      hookGuardSummaryEl.textContent = `${ready} change(s) ready; ${unchanged} already configured or unchanged; ${refused} refused. Apply will include only the ready repositories.`;
    }
  };

  const applyHooks = async () => {
    const repos = selectedHookRepos();
    const checkpointInterval = hookCheckpointInterval();
    if (!repos.length || checkpointInterval < 0 || !hookApplyReview) {
      log(
        "[HOOK] Preview the current checked repositories and options before apply.",
      );
      return;
    }
    if (!hookReviewStillMatches(hookApplyReview, repos, checkpointInterval)) {
      clearHookReviews();
      log(
        "[HOOK] The checked repositories, folder, or checkpoint interval changed; preview the full selection again.",
      );
      return;
    }
    const actionable = hookApplyReview.rows.filter(
      (item) => item.review_state === "actionable",
    );
    if (!actionable.length) {
      log("[HOOK] The complete preview contains no actionable repositories.");
      return;
    }
    if (!window.confirm(hookReviewConfirmation("apply", hookApplyReview)))
      return;
    const data = await safeFetchJson("/api/antigravity-hooks/apply", {
      method: "POST",
      headers: apiHeaders(),
      body: JSON.stringify({
        dir: targetDirInput.value,
        repos: actionable.map((item) => item.repo),
        checkpoint_interval: checkpointInterval,
        confirm: "APPLY HOOKS",
        previews: hookApplyPreviews,
      }),
    });
    logHookResults("APPLY", data);
    const applied = (data?.results || []).filter((item) => item.applied).length;
    const stillUnchanged = (data?.results || []).filter(
      (item) => item.available && !item.applied,
    ).length;
    const refusedAfterReview = (data?.results || []).filter(
      (item) => !item.available,
    ).length;
    const previewUnchanged = hookApplyReview.rows.filter(
      (item) => item.review_state === "unchanged",
    ).length;
    const previewRefused = hookApplyReview.rows.filter(
      (item) => item.review_state === "refused",
    ).length;
    hookApplyReview = null;
    hookApplyPreviews = {};
    if (hookGuardSummaryEl) {
      hookGuardSummaryEl.textContent = `${applied} hook receipt(s) applied; ${previewUnchanged + stillUnchanged} unchanged; ${previewRefused + refusedAfterReview} refused. Fresh-client loading remains untested.`;
    }
  };

  const reverseHooks = async () => {
    const repos = selectedHookRepos();
    if (!repos.length) {
      log("[HOOK] Select at least one scanned repository.");
      return;
    }
    hookReverseReview = null;
    const preview = await safeFetchJson(
      "/api/antigravity-hooks/preview-reverse",
      {
        method: "POST",
        headers: apiHeaders(),
        body: JSON.stringify({
          dir: targetDirInput.value,
          repos,
          checkpoint_interval: 0,
        }),
      },
    );
    logHookResults("REVERSE PREVIEW", preview);
    const rows = classifyHookResults(repos, preview, "reverse");
    if (!rows) {
      hookReverseReview = null;
      log(
        "[HOOK REVERSE] The response did not cover the exact selected repositories; preview again before restoring.",
      );
      return;
    }
    hookReverseReview = {
      ...hookReviewSnapshot(repos, 0),
      rows,
    };
    const actionable = rows.filter(
      (item) => item.review_state === "actionable",
    );
    if (!actionable.length) {
      log(
        "[HOOK REVERSE] The complete preview contains no reversible repositories.",
      );
      return;
    }
    if (!hookReviewStillMatches(hookReverseReview, repos, 0)) {
      hookReverseReview = null;
      log(
        "[HOOK REVERSE] The checked repositories or folder changed; preview the full selection again.",
      );
      return;
    }
    if (!window.confirm(hookReviewConfirmation("reverse", hookReverseReview)))
      return;
    const receiptIds = Object.fromEntries(
      actionable.map((item) => [item.repo, item.receipt_id]),
    );
    const data = await safeFetchJson("/api/antigravity-hooks/reverse", {
      method: "POST",
      headers: apiHeaders(),
      body: JSON.stringify({
        dir: targetDirInput.value,
        repos: actionable.map((item) => item.repo),
        checkpoint_interval: 0,
        confirm: "REVERSE HOOKS",
        receipt_ids: receiptIds,
      }),
    });
    logHookResults("REVERSE", data);
    const reversed = (data?.results || []).filter(
      (item) => item.reversed,
    ).length;
    const unchanged = rows.filter(
      (item) => item.review_state === "unchanged",
    ).length;
    const refusedBefore = rows.filter(
      (item) => item.review_state === "refused",
    ).length;
    const refusedAfter = (data?.results || []).filter(
      (item) => !item.available,
    ).length;
    hookReverseReview = null;
    if (hookGuardSummaryEl) {
      hookGuardSummaryEl.textContent = `${reversed} exact hook change(s) reversed; ${unchanged} unchanged; ${refusedBefore + refusedAfter} refused. Recovery payloads retained.`;
    }
  };

  document
    .getElementById("btn-hook-preview")
    ?.addEventListener("click", previewHooks);
  document
    .getElementById("btn-hook-apply")
    ?.addEventListener("click", applyHooks);
  document
    .getElementById("btn-hook-reverse")
    ?.addEventListener("click", reverseHooks);

  const pluginContextDisplay = (value, fallback = "unknown") => {
    if (value === null || value === undefined || value === "") return fallback;
    return String(value);
  };

  const pluginContextMetadata = (item) => {
    const fragments = [
      pluginContextDisplay(item.provenance_class),
      pluginContextDisplay(item.discovery_state),
      pluginContextDisplay(item.compatibility_state),
    ];
    if (Number.isFinite(item.byte_count)) {
      fragments.push(`${item.byte_count.toLocaleString()} bytes`);
    } else if (Number.isFinite(item.direct_byte_count)) {
      fragments.push(`${item.direct_byte_count.toLocaleString()} direct bytes`);
    }
    if (item.modified_at) fragments.push(`modified ${item.modified_at}`);
    if (item.sha256) fragments.push(`SHA-256 ${item.sha256}`);
    if (item.manifest_name) {
      fragments.push(
        `manifest ${item.manifest_name}${item.manifest_version ? ` ${item.manifest_version}` : ""}`,
      );
    }
    return fragments.join(" · ");
  };

  const pluginContextVersion = (item) => {
    const installed = item.installed_version;
    const manifest = item.manifest_version;
    if (installed && manifest && installed !== manifest) {
      return `installed ${installed} · manifest ${manifest}`;
    }
    if (installed) return `version ${installed}`;
    if (manifest) return `version ${manifest}`;
    return "version not declared";
  };

  const replacePluginContextFilterOptions = (select, values, allLabel) => {
    if (!select) return;
    const selected = select.value;
    const all = document.createElement("option");
    all.value = "";
    all.textContent = allLabel;
    const options = [all];
    values.forEach(([value, label]) => {
      const option = document.createElement("option");
      option.value = value;
      option.textContent = label;
      options.push(option);
    });
    select.replaceChildren(...options);
    if (values.some(([value]) => value === selected)) select.value = selected;
  };

  const pluginContextFieldValue = (item, key) => {
    const field = item.catalogue_metadata?.fields?.[key];
    if (field?.state !== "declared_unverified") return null;
    if (typeof field.value === "string") return field.value;
    if (
      Array.isArray(field.value) &&
      field.value.every((value) => typeof value === "string")
    ) {
      return field.value.slice(0, 16);
    }
    return null;
  };

  const pluginContextFieldFilterValue = (item, key) => {
    const value = pluginContextFieldValue(item, key);
    return value === null ? "unknown" : JSON.stringify(value);
  };

  const pluginContextBoundedText = (value, limit = 256) => {
    const text = Array.isArray(value)
      ? value.slice(0, 4).join("; ")
      : String(value);
    const omitted =
      text.length > limit || (Array.isArray(value) && value.length > 4);
    return omitted ? `${text.slice(0, limit)}… (excerpt; see source)` : text;
  };

  const pluginContextItemDetail = (item) => {
    const details = document.createElement("details");
    details.className = "plugin-context-collisions plugin-context-metadata";
    const summary = document.createElement("summary");
    summary.textContent = "Purpose, licence & client evidence";
    details.append(summary);
    details.addEventListener("toggle", () => {
      if (!details.open || details.children.length > 1) return;
      const list = document.createElement("ul");
      const add = (label, text) => {
        const entry = document.createElement("li");
        const name = document.createElement("strong");
        name.textContent = `${label}: `;
        entry.append(name, document.createTextNode(text));
        list.append(entry);
      };
      [
        ["title", "Title"],
        ["description", "Purpose"],
        ["trigger", "When to use"],
        ["supported_clients", "Declared clients"],
        ["license", "Licence"],
        ["modification_rights", "Modification rights"],
        ["permissions", "Permissions"],
        ["stop_conditions", "Stop conditions"],
        ["dependencies", "Dependencies"],
        ["provenance", "Declared origin"],
        ["redistribution", "Redistribution declaration"],
        ["bundle", "Bundle"],
      ].forEach(([key, label]) => {
        const value = pluginContextFieldValue(item, key);
        const field = item.catalogue_metadata?.fields?.[key];
        add(
          label,
          value === null
            ? "Unknown"
            : `${pluginContextBoundedText(value)} · source declaration, unverified`,
        );
        if (value !== null && field?.evidence?.path) {
          add(
            "Source",
            `${field.evidence.path} · key ${pluginContextDisplay(field.evidence.key)}`,
          );
        }
      });
      const states = item.capability_states || {};
      add(
        "Installed layout",
        states.installed === "installed_layout_observed"
          ? "Observed"
          : "Not established",
      );
      add(
        "Client discovery",
        pluginContextDisplay(states.discoverable, "not_tested").replaceAll(
          "_",
          " ",
        ),
      );
      add(
        "Callable",
        pluginContextDisplay(states.callable, "not_tested").replaceAll(
          "_",
          " ",
        ),
      );
      add(
        "Instructions loaded",
        pluginContextDisplay(states.body_loaded, "not_observed").replaceAll(
          "_",
          " ",
        ),
      );
      add("Redistribution decision", "Not reviewed; no action");
      const source = item.catalogue_metadata?.source;
      if (source) {
        add(
          "Metadata source",
          `${pluginContextDisplay(source.path)} · ${pluginContextDisplay(source.hash_basis)} · SHA-256 ${pluginContextDisplay(source.sha256)}`,
        );
      }
      details.append(list);
    });
    return details;
  };

  const renderPluginContextInventory = () => {
    if (!pluginContextInventory || !pluginContextInventoryRowsEl) return;
    const clientFilter = pluginContextClientFilterEl?.value || "";
    const typeFilter = pluginContextTypeFilterEl?.value || "";
    const stateFilter = pluginContextStateFilterEl?.value || "";
    const activeOnly = Boolean(pluginContextActiveOnlyEl?.checked);
    const items = [...(pluginContextInventory.items || [])]
      .filter((item) => {
        const clientProfile = `${item.client || "unknown"}|${item.profile || "unknown"}`;
        const itemState = item.catalog_state || "unknown";
        return (
          (!activeOnly || PLUGIN_CONTEXT_ACTIVE_STATES.has(itemState)) &&
          (!clientFilter || clientProfile === clientFilter) &&
          (!typeFilter || (item.item_type || "unknown") === typeFilter) &&
          (!stateFilter || itemState === stateFilter) &&
          pluginContextMetadataFilters.every(
            ({ select, value }) =>
              !select?.value || value(item) === select.value,
          )
        );
      })
      .sort((left, right) =>
        [left.client, left.profile, left.item_type, left.name, left.path]
          .map((value) => pluginContextDisplay(value, ""))
          .join("|")
          .localeCompare(
            [
              right.client,
              right.profile,
              right.item_type,
              right.name,
              right.path,
            ]
              .map((value) => pluginContextDisplay(value, ""))
              .join("|"),
          ),
      );

    const rows = items.map((item) => {
      const row = document.createElement("tr");
      const client = document.createElement("td");
      client.dataset.label = "Scope / client";
      client.textContent = `${pluginContextDisplay(item.scope)} / ${pluginContextDisplay(item.client)} / ${pluginContextDisplay(item.profile)}`;
      const state = document.createElement("td");
      state.dataset.label = "State";
      state.className = "plugin-context-state";
      const stateKey = pluginContextDisplay(item.catalog_state);
      state.dataset.state = stateKey;
      state.textContent = stateKey.replaceAll("_", " ");
      if (PLUGIN_CONTEXT_STATE_HELP[stateKey]) {
        state.title = PLUGIN_CONTEXT_STATE_HELP[stateKey];
      }
      const type = document.createElement("td");
      type.dataset.label = "Capability";
      type.textContent = pluginContextDisplay(item.item_type);
      const candidate = document.createElement("td");
      candidate.dataset.label = "Name / version";
      const candidateName = document.createElement("strong");
      candidateName.textContent = pluginContextDisplay(item.name);
      const version = document.createElement("small");
      version.textContent = pluginContextVersion(item);
      candidate.append(candidateName, version);
      const source = document.createElement("td");
      source.dataset.label = "Source and evidence";
      const path = document.createElement("code");
      path.textContent = pluginContextDisplay(item.source_path || item.path);
      const evidence = document.createElement("small");
      evidence.textContent = pluginContextMetadata(item);
      source.append(path, evidence, pluginContextItemDetail(item));
      row.append(client, state, type, candidate, source);
      return row;
    });
    if (!rows.length) {
      const row = document.createElement("tr");
      const cell = document.createElement("td");
      cell.colSpan = 5;
      cell.textContent =
        "No inventory candidates match these read-only filters.";
      row.append(cell);
      rows.push(row);
    }
    pluginContextInventoryRowsEl.replaceChildren(...rows);
    if (pluginContextFilterSummaryEl) {
      const total = (pluginContextInventory.items || []).length;
      const suffix = activeOnly
        ? " (Active & installed only; uncheck to view archived/cache/incompatible entries.)"
        : "";
      pluginContextFilterSummaryEl.textContent = `Showing ${items.length} of ${total} catalogue entries.${suffix}`;
    }
  };

  const renderPluginContextCollisions = (reporting) => {
    if (!pluginContextCollisionListEl) return;
    const entries = [];
    (reporting?.duplicates || []).forEach((candidate) => {
      entries.push(
        `Matching ${pluginContextDisplay(candidate.hash_basis)} ${pluginContextDisplay(candidate.sha256)}: ${(candidate.source_paths || []).join(" ↔ ")}. Review only.`,
      );
    });
    (reporting?.collision_risks || []).forEach((candidate) => {
      entries.push(
        `Same ${pluginContextDisplay(candidate.item_type)} name “${pluginContextDisplay(candidate.normalized_name)}”: ${(candidate.source_paths || []).join(" ↔ ")}. Review only.`,
      );
    });
    if (!entries.length)
      entries.push(
        "No matching-hash or same-name candidates were found in this catalogue.",
      );
    pluginContextCollisionListEl.replaceChildren(
      ...entries.map((entry) => {
        const item = document.createElement("li");
        item.textContent = entry;
        return item;
      }),
    );
    if (pluginContextCollisionSummaryEl) {
      const count = entries.length;
      pluginContextCollisionSummaryEl.textContent = `Duplicate and name-collision review · ${count} group${count === 1 ? "" : "s"}`;
    }
  };

  const renderPluginContextStateSummary = (stateCounts) => {
    if (!pluginContextStateSummaryEl) return;
    const chips = Object.entries(stateCounts || {})
      .filter(([, count]) => count > 0)
      .sort(([left], [right]) => left.localeCompare(right))
      .map(([state, count]) => {
        const chip = document.createElement("span");
        chip.dataset.state = state;
        chip.textContent = `${count} ${state.replaceAll("_", " ")}`;
        const description = PLUGIN_CONTEXT_STATE_HELP[state];
        if (description) {
          chip.title = description;
          chip.setAttribute(
            "aria-label",
            `${chip.textContent}: ${description}`,
          );
        }
        return chip;
      });
    pluginContextStateSummaryEl.replaceChildren(...chips);
  };

  const runPluginContextInventory = async () => {
    synth.playThud();
    if (pluginContextInventorySummaryEl) {
      pluginContextInventorySummaryEl.textContent =
        "Cataloguing bounded metadata…";
    }
    const data = await safeFetchJson("/api/plugin-context/inventory");
    if (!data || data.error || data.log) {
      const message = data?.error || data?.log || "Inventory request failed.";
      if (pluginContextInventorySummaryEl) {
        pluginContextInventorySummaryEl.textContent = message;
      }
      log(`[CAPABILITY CATALOGUE] ${message}`);
      return;
    }
    const stateCounts = data.catalog_summary?.state_counts || {};
    const collisionReporting = data.collision_reporting || {};
    const duplicateCount = (collisionReporting.duplicates || []).length;
    const collisionCount = (collisionReporting.collision_risks || []).length;
    const collisionSummary =
      collisionReporting.state === "candidate_only"
        ? ` Duplicate review: ${duplicateCount} matching-hash group(s), ${collisionCount} same-name group(s).`
        : " Duplicate review unavailable.";
    const itemCount = (data.items || []).length;
    const rootCount = (data.locations || []).length;
    const summary = `Capability catalogue: ${itemCount} ${itemCount === 1 ? "entry" : "entries"} · ${rootCount} fixed ${rootCount === 1 ? "root" : "roots"}. Filter by scope, type, or state.${collisionSummary}`;
    if (pluginContextInventorySummaryEl) {
      pluginContextInventorySummaryEl.textContent = summary;
    }
    pluginContextInventory = data;
    renderPluginContextStateSummary(stateCounts);
    const clientProfiles = new Map();
    const itemTypes = new Set();
    const catalogStates = new Set();
    (data.items || []).forEach((item) => {
      const client = pluginContextDisplay(item.client);
      const profile = pluginContextDisplay(item.profile);
      clientProfiles.set(`${client}|${profile}`, `${client} / ${profile}`);
      itemTypes.add(pluginContextDisplay(item.item_type));
      catalogStates.add(pluginContextDisplay(item.catalog_state));
    });
    replacePluginContextFilterOptions(
      pluginContextClientFilterEl,
      [...clientProfiles.entries()].sort((left, right) =>
        left[1].localeCompare(right[1]),
      ),
      "All clients and profiles",
    );
    replacePluginContextFilterOptions(
      pluginContextTypeFilterEl,
      [...itemTypes].sort().map((itemType) => [itemType, itemType]),
      "All capability types",
    );
    replacePluginContextFilterOptions(
      pluginContextStateFilterEl,
      [...catalogStates]
        .sort()
        .map((state) => [state, state.replaceAll("_", " ")]),
      "All catalogue states",
    );
    pluginContextMetadataFilters.forEach(({ key, select, label, value }) => {
      const values = new Set(["unknown", ...(data.items || []).map(value)]);
      const options = [...values].sort().map((entry) => {
        const display =
          entry === "unknown"
            ? "Unknown"
            : ["license", "bundle"].includes(key)
              ? `${pluginContextBoundedText(JSON.parse(entry), 96)} (declared, unverified)`
              : entry.replaceAll("_", " ");
        return [entry, display];
      });
      replacePluginContextFilterOptions(select, options, label);
    });
    renderPluginContextInventory();
    renderPluginContextCollisions(collisionReporting);
    if (pluginContextInventoryResultsEl)
      pluginContextInventoryResultsEl.hidden = false;
    log(`[CAPABILITY CATALOGUE] ${summary}`);
  };

  document
    .getElementById("btn-plugin-context-inventory")
    ?.addEventListener("click", runPluginContextInventory);
  pluginContextClientFilterEl?.addEventListener(
    "change",
    renderPluginContextInventory,
  );
  pluginContextTypeFilterEl?.addEventListener(
    "change",
    renderPluginContextInventory,
  );
  pluginContextStateFilterEl?.addEventListener(
    "change",
    renderPluginContextInventory,
  );
  pluginContextActiveOnlyEl?.addEventListener(
    "change",
    renderPluginContextInventory,
  );
  pluginContextMetadataFilters.forEach(({ select }) =>
    select?.addEventListener("change", renderPluginContextInventory),
  );

  const updateTelemetry = async () => {
    const measurementTarget = selectedActiveProject();
    const read = beginProjectRead("telemetry", measurementTarget);
    if (!measurementTarget) return;
    try {
      const res = await fetch(
        `/api/telemetry?dir=${encodeURIComponent(measurementTarget)}`,
        { signal: read.controller.signal },
      );
      if (res.ok) {
        const data = await res.json();
        if (!read.current()) return;
        const tokensSavedVal = document.getElementById("tokens-saved-val");
        const estimate = data.telemetry?.context_estimate;
        if (tokensSavedVal && estimate) {
          const corpus = estimate.indexable_corpus.estimated_tokens;
          const packet = estimate.evidence_packet_budget.estimated_tokens;
          const delta = estimate.potential_context_delta;
          const compact = (value) =>
            value >= 1000000
              ? `${(value / 1000000).toFixed(1)}M`
              : value >= 1000
                ? `${(value / 1000).toFixed(1)}K`
                : value.toLocaleString();
          tokensSavedVal.innerText = `≤${compact(packet.upper)} est.`;

          const measuredRepo = document.getElementById("context-measured-repo");
          const corpusValue = document.getElementById(
            "context-corpus-estimate",
          );
          const packetValue = document.getElementById(
            "context-packet-estimate",
          );
          const deltaValue = document.getElementById("context-delta-estimate");
          if (measuredRepo)
            measuredRepo.textContent =
              measurementTarget.split(/[\\/]/).filter(Boolean).pop() ||
              measurementTarget;
          if (corpusValue)
            corpusValue.textContent = `${compact(corpus.lower)}–${compact(corpus.upper)} est.`;
          if (packetValue)
            packetValue.textContent = `${estimate.evidence_packet_budget.mode}: ≤${compact(packet.upper)} est.`;
          if (deltaValue)
            deltaValue.textContent = `0–${compact(delta.upper)} est.`;

          const helpIcon = document.getElementById("tokens-saved-help");
          if (helpIcon) {
            const instructions = estimate.instruction_surfaces;
            const detailKey = "Context Footprint Estimate";
            helpIcon.setAttribute("data-help", detailKey);
            infoDescriptions[detailKey] =
              `Measured locally for ${measurementTarget}.\n\n• Eligible corpus: ${compact(corpus.lower)}–${compact(corpus.upper)} estimated tokens\n• ${estimate.evidence_packet_budget.mode} packet cap: ${compact(packet.lower)}–${compact(packet.upper)} estimated tokens\n• Detected Antigravity repo rules: ${compact(instructions.antigravity.estimated_tokens.lower)}–${compact(instructions.antigravity.estimated_tokens.upper)} estimated tokens\n• Detected Claude repo rules: ${compact(instructions.claude.estimated_tokens.lower)}–${compact(instructions.claude.estimated_tokens.upper)} estimated tokens\n• Possible per-retrieval delta: 0–${compact(delta.upper)} estimated tokens\n\nZero is the honest lower bound. The upper bound assumes a client would otherwise inject the whole eligible corpus. Provider prompts, chat history, tokenizer, cache hits, client-selected files, and billing are not visible to AnisGuard. Detected files are not proof that a client loaded them.`;
          }
        }
      }
    } catch (error) {
      if (!read.current() || error.name === "AbortError") return;
      console.warn("Context telemetry unavailable", error);
    }
  };
  window.updateContextEstimate = updateTelemetry;

  // Restore runs once on DOMContentLoaded. The delayed status probe must not
  // duplicate contract reads or walk the repository for telemetry at startup.
  setTimeout(() => {
    synth.playBootSound();
    if (!explicitScanRequested) checkStatus({ refreshContextContracts: false });
  }, 800);

  // Scan Button Handler
  btnScan.addEventListener("click", async () => {
    synth.playThud();
    const dir = targetDirInput.value.trim();
    if (!dir) {
      log(
        "Choose one projects folder before scanning. AnisGuard will not crawl an entire profile automatically.",
      );
      return;
    }
    explicitScanRequested = true;
    const requestGeneration = ++repositoryLoadGeneration;
    localStorage.setItem("anisguard_target_dir", dir);
    log(`\nScanning '${dir}' for repositories...`);
    try {
      const res = await fetch(`/api/scan?dir=${encodeURIComponent(dir)}`);
      if (res.ok) {
        const data = await res.json();
        if (requestGeneration !== repositoryLoadGeneration) return;
        reposCountVal.innerText = data.repos.length;
        scannedRuntimeRepos = data.repos || [];
        renderRuntimeRepos();
        await refreshActiveProject();
        if (requestGeneration !== repositoryLoadGeneration) return;
        document.dispatchEvent(
          new CustomEvent("anisguard:scan-complete", { detail: data }),
        );
        addRepoBlips(data.repos);
        log(`Scan complete. Found ${data.repos.length} Git repositories.`);
        if (data.automation) {
          log(
            `Auto-Shield: ${data.automation.state} (${data.automation.mechanism || "no registered scheduler"}); saved preference: ${data.automation.requested_in_saved_config ? "on" : "off"}. Scan made no scheduler changes.`,
          );
        }

        if (data.repos.length > 0) {
          data.repos.forEach((r) => {
            const anyExclusionFile =
              r.copilotignore_present || r.aiexclude_present;
            const shieldStatus = r.shield_managed_markers_present
              ? "[MANAGED EXCLUSION MARKERS PRESENT; CLIENT EFFECT UNVERIFIED]"
              : anyExclusionFile
                ? "[EXCLUSION FILES PRESENT; MANAGED MARKERS UNVERIFIED]"
                : "[NO EXCLUSION FILES]";
            const fwStatus = r.firewall_managed_markers_present
              ? "[AGENT MARKERS PRESENT; CLIENT LOADING UNVERIFIED]"
              : "";
            let why = r.reason ? ` (detected via ${r.reason})` : "";
            log(` - ${r.name}: ${shieldStatus} ${fwStatus}${why}`);
          });
        }
      } else {
        const err = await res.json();
        if (requestGeneration !== repositoryLoadGeneration) return;
        log(`[ERROR] Scan failed: ${err.error || "Unknown error"}`);
      }
    } catch {
      if (requestGeneration !== repositoryLoadGeneration) return;
      log(`[ERROR] Connect failed: Could not scan local directories.`);
    }
  });

  // Manual folder add handlers
  const manualDirInput = document.getElementById("manual-dir-input");

  async function safeFetchJson(url, options) {
    try {
      const res = await fetch(url, options);
      const text = await res.text();
      if (!text || !text.trim()) {
        return {
          success: false,
          log: `Server returned empty response (HTTP ${res.status}).`,
        };
      }
      try {
        return JSON.parse(text);
      } catch {
        return {
          success: false,
          log: `Server response (HTTP ${res.status}): ${text}`,
        };
      }
    } catch (netErr) {
      return { success: false, log: `Network error: ${netErr.message}` };
    }
  }

  async function runManualAction(extraLabel, { initializeGit = false } = {}) {
    const dir = manualDirInput?.value?.trim();
    if (!dir) {
      log("\n[ERROR] Paste a folder path first.");
      return;
    }
    synth.playThud();
    log(`\nReviewing ${extraLabel}: ${dir}`);
    const preview = await safeFetchJson("/api/manual-exclusions/preview", {
      method: "POST",
      headers: apiHeaders(),
      body: JSON.stringify({ dir }),
    });
    if (
      !preview.success ||
      !preview.preview_id ||
      !Array.isArray(preview.changes)
    ) {
      log(
        `[ERROR] ${preview.error || preview.log || "Could not prepare the exclusion preview."}`,
      );
      return;
    }

    const exactChanges = preview.changes
      .map((change) => `${change.path}\n${change.diff}`)
      .join("\n\n");
    if (preview.changes.length) {
      log(
        `Exact exclusion preview (${preview.changes.length} file(s)):\n${exactChanges}`,
      );
      if (
        !window.confirm(
          `Review the exact .copilotignore and .aiexclude changes below. Apply this preview?\n\n${exactChanges}`,
        )
      ) {
        log("Preview cancelled. No exclusion files were changed.");
        return;
      }
    } else {
      log("Both managed exclusion blocks are already current.");
    }

    if (preview.changes.length) {
      const applyResult = await safeFetchJson("/api/manual-exclusions/apply", {
        method: "POST",
        headers: apiHeaders(),
        body: JSON.stringify({ dir, preview_id: preview.preview_id }),
      });
      if (!applyResult.success) {
        log(
          `[ERROR] ${applyResult.error || applyResult.log || "Exclusion apply failed; review the recovery receipt."}`,
        );
        return;
      }
      log(
        `Managed exclusions applied. Receipt: ${applyResult.receipt_dir || "unreported"}`,
      );
    }

    if (
      initializeGit &&
      window.confirm(
        "Git initialization is a separate action and is outside the exclusion receipt. Initialize Git in this folder now?",
      )
    ) {
      const gitResult = await safeFetchJson("/api/git-init", {
        method: "POST",
        headers: apiHeaders(),
        body: JSON.stringify({ dir }),
      });
      if (!gitResult.success) {
        log(
          `[ERROR] Exclusions are applied, but Git initialization failed: ${gitResult.error || gitResult.log || "Unknown error."}`,
        );
        return;
      }
      log(gitResult.log || "Git is ready.");
    } else if (initializeGit) {
      log("Exclusions are applied; Git initialization was skipped.");
    }

    const scanDir = targetDirInput.value || dir;
    const scanData = await safeFetchJson(
      `/api/scan?dir=${encodeURIComponent(scanDir)}`,
      { headers: apiHeaders() },
    );
    if (scanData.repos) {
      reposCountVal.innerText = scanData.repos.length;
      addRepoBlips(scanData.repos);
    }
  }

  document
    .getElementById("btn-git-init-shield")
    ?.addEventListener("click", async () => {
      await runManualAction("managed exclusions", { initializeGit: true });
    });

  document
    .getElementById("btn-force-shield")
    ?.addEventListener("click", () =>
      runManualAction("managed exclusions (no Git required)"),
    );

  // Stream Reader utility for processing script execution output chunk-by-chunk
  const readResponseStream = async (
    response,
    resultPrefix = "[DEACTIVATION_RESULT] ",
  ) => {
    const reader = response.body.getReader();
    const decoder = new TextDecoder();
    let buffer = "";
    let result = null;
    let resultCount = 0;
    let invalidTerminal = false;
    const consumeLine = (line) => {
      if (resultCount && line.trim()) invalidTerminal = true;
      if (line.startsWith(resultPrefix)) {
        resultCount += 1;
        try {
          result = JSON.parse(line.slice(resultPrefix.length));
        } catch (error) {
          result = null;
          console.warn(
            "Failed to parse terminal stream result payload:",
            error,
          );
        }
      } else log(line);
    };

    while (true) {
      const { value, done } = await reader.read();
      if (done) break;

      buffer += decoder.decode(value, { stream: true });
      const lines = buffer.split("\n");

      // Loop through completed lines, leaving trailing in buffer
      for (let i = 0; i < lines.length - 1; i++) {
        consumeLine(lines[i]);
      }
      buffer = lines[lines.length - 1];
    }

    // Log final chunk
    buffer += decoder.decode();
    if (buffer) consumeLine(buffer);
    return invalidTerminal ? null : result;
  };

  let deploymentBusy = false;
  let editorLiveBusy = false;
  const receiptInput = document.getElementById("deployment-receipt");
  const receiptSelect = document.getElementById("deployment-receipt-select");
  const deploymentRecoveryEl = document.getElementById("deployment-recovery");
  const undoDeployment = document.getElementById("btn-review-deployment-undo");
  const undoScheduler = document.getElementById("btn-review-scheduler-undo");

  const renderDeploymentReceiptOptions = (receipts) => {
    if (!receiptSelect) return;
    const current = receiptInput?.value.trim() || "";
    receiptSelect.replaceChildren();
    const promptOption = document.createElement("option");
    promptOption.value = "";
    promptOption.textContent = receipts.length
      ? "Choose a recent saved receipt (or edit path below)…"
      : "No saved deployment receipts found for this folder yet";
    receiptSelect.append(promptOption);
    receipts.forEach((item) => {
      const opt = document.createElement("option");
      opt.value = item.receipt_dir;
      const parts = [
        item.name,
        item.state,
        `${item.file_count} file${item.file_count === 1 ? "" : "s"}`,
      ];
      if (item.has_scheduler) parts.push("+ schedule");
      opt.textContent = parts.join(" · ");
      if (item.receipt_dir === current) opt.selected = true;
      receiptSelect.append(opt);
    });
  };

  const loadDeploymentReceipts = async () => {
    if (!receiptSelect) return;
    const target =
      targetDirInput?.value.trim() || selectedActiveProject() || "";
    if (!target) {
      renderDeploymentReceiptOptions([]);
      return;
    }
    try {
      const res = await fetch("/api/deployment-plan", {
        method: "POST",
        headers: apiHeaders(),
        body: JSON.stringify({ dir: target, action: "list-receipts" }),
      });
      if (!res.ok) {
        renderDeploymentReceiptOptions([]);
        return;
      }
      const data = await res.json();
      renderDeploymentReceiptOptions(
        Array.isArray(data?.receipts) ? data.receipts : [],
      );
    } catch {
      // Graceful fallback when running against an older backend or server.ps1 without list-receipts.
      renderDeploymentReceiptOptions([]);
    }
  };

  receiptSelect?.addEventListener("change", () => {
    if (receiptSelect.value && receiptInput) {
      receiptInput.value = receiptSelect.value;
    }
  });
  deploymentRecoveryEl?.addEventListener("toggle", () => {
    if (deploymentRecoveryEl.open) void loadDeploymentReceipts();
  });

  const schedulerReviewText = (scheduler) =>
    [
      "REVIEWED HOURLY SCHEDULE",
      `Current user: ${scheduler.user_root}`,
      `Schedule root: ${scheduler.root}`,
      `Hourly scope: OnlyNew discovery of verified projects within this parent, including future projects. Immediate deployment selection: ${JSON.stringify(scheduler.repos)}.`,
      `Mechanism: ${scheduler.mechanism}; ${scheduler.enable ? "enable" : "disable"}`,
      "Saved preferences stay separate. This schedule uses the reviewed settings snapshot until another explicit apply.",
      ...scheduler.jobs.map(
        (job) =>
          `${job.kind}: ${job.scope}\n${JSON.stringify(job.command || job.arguments || [])}`,
      ),
      `Settings snapshot:\n${JSON.stringify(scheduler.config, null, 2)}`,
      `Prior schedule:\n${JSON.stringify(scheduler.prior_schedule, null, 2)}`,
      `Source hashes:\n${JSON.stringify(scheduler.source_hashes, null, 2)}`,
      `Prior state hash: ${scheduler.before_hash}`,
      `Review expires: ${scheduler.valid_until}`,
      `Separate recovery receipts: ${scheduler.recovery_root}`,
      "Jobs already executed are outside schedule restoration.",
    ].join("\n\n");

  const reviewDeployment = (preview, restoring = false) => {
    const runtime = preview.kind === "runtime";
    const scheduler = preview.kind === "scheduler";
    const editor = preview.kind === "editor_live";
    const optimizer = preview.kind === "optimizer_disclosure";
    const backupUndo = preview.kind === "backup_undo";
    const dialog = document.getElementById("deployment-review");
    const confirm = document.getElementById("deployment-review-apply");
    const cancel = document.getElementById("deployment-review-cancel");
    document.getElementById("deployment-review-title").textContent = restoring
      ? backupUndo
        ? "Review one file restore"
        : scheduler
          ? "Review schedule restoration"
          : runtime
            ? "Review client restoration"
            : "Review deployment restoration"
      : editor
        ? "Review live settings policy"
        : optimizer
          ? "Review editor optimizer effects"
          : runtime
            ? "Review client connections"
            : "Review project changes";
    confirm.textContent = restoring
      ? backupUndo
        ? "Restore this verified file"
        : scheduler
          ? "Restore reviewed schedule"
          : "Restore reviewed files"
      : editor
        ? preview.enabled
          ? "Start reviewed policy"
          : editorLiveLastState === "running"
            ? "Stop live enforcement"
            : "Confirm watcher stays off"
        : optimizer
          ? "Apply disclosed settings"
          : "Apply reviewed changes";
    document.getElementById("deployment-review-scope").textContent = restoring
      ? preview.scope
      : editor
        ? preview.scope
        : optimizer
          ? preview.scope
          : `${preview.recovery_scope} ${runtime ? "Selected client and shared-memory choices are used." : "Saved choices are used."} A changed file or preference requires a new review.`;
    const content = restoring
      ? backupUndo
        ? [
            `Receipt family: ${preview.receipt_family}`,
            `Operation: ${preview.operation}`,
            `Target file: ${preview.target_path}`,
            `Receipt ID: ${preview.receipt_id}`,
            `Current target SHA-256: ${preview.target_current_hash || "file absent"}`,
            `Recorded applied SHA-256: ${preview.recorded_post_hash || "file absent"}`,
            `Prior file SHA-256: ${preview.recorded_pre_hash || "not recorded"}`,
            preview.restore_source_path
              ? `Recovery copy: ${preview.restore_source_path}\nRecovery copy SHA-256: ${preview.restore_source_hash}`
              : "This created file will be moved into preserved recovery storage.",
          ].join("\n\n")
        : scheduler
          ? JSON.stringify(preview.restoration, null, 2)
          : preview.paths.join("\n")
      : editor
        ? [
            `Action: ${
              preview.enabled
                ? "start the reviewed policy"
                : editorLiveLastState === "running"
                  ? "stop live enforcement"
                  : "confirm live enforcement stays off (watcher is not running; turn on 'Continuously reapply settings' and click Save Choices first to start it)"
            }`,
            "The running policy stays fixed until another explicit apply. Saving choices alone does not change it.",
            "EDITOR TARGETS",
            ...preview.profiles.map(
              (item) =>
                `${item.path}\nCurrent hash: ${item.before_hash || "file absent"}`,
            ),
            `Saved policy:\n${JSON.stringify(preview.policy, null, 2)}`,
            `Source hashes:\n${JSON.stringify(preview.source_hashes, null, 2)}`,
            "Review expires in 10 minutes. Editor settings are not written by starting or stopping the worker.",
          ].join("\n\n")
        : optimizer
          ? preview.disclosure
          : [
              "PROJECTS",
              ...preview.repos,
              "",
              "FILE CHANGES",
              ...preview.changes.map(
                (change) =>
                  `${change.scope}: ${change.path}\n${change.diff || "File permissions will change."}`,
              ),
              "",
              ...(runtime
                ? []
                : [
                    "SEPARATE FOLLOW-UP ACTIONS",
                    preview.followups.indexing,
                    `User-wide scheduler: ${preview.followups.scheduler}`,
                    `Memory rotation: ${preview.followups.rotation ? (preview.followups.rotation_in_file_receipt ? "included in the reviewed file changes and recovery receipt" : "requested; may change memory after file apply") : "off"}`,
                    ...(preview.scheduler
                      ? [schedulerReviewText(preview.scheduler)]
                      : []),
                  ]),
              "Running AI client: requires a separate connection check.",
            ].join("\n\n");
    document.getElementById("deployment-review-content").textContent = content;
    dialog.showModal();
    return new Promise((resolve) => {
      const finish = (accepted) => {
        dialog.close();
        confirm.onclick = null;
        cancel.onclick = null;
        dialog.oncancel = null;
        resolve(accepted);
      };
      confirm.onclick = () => finish(true);
      cancel.onclick = () => finish(false);
      dialog.oncancel = (event) => {
        event.preventDefault();
        finish(false);
      };
    });
  };
  window.reviewDeployment = reviewDeployment;

  const deploymentRequest = (payload) =>
    fetch("/api/deployment-plan", {
      method: "POST",
      headers: apiHeaders(),
      body: JSON.stringify(payload),
    });

  const runReviewedDeployment = async (restoring, schedulerOnly = false) => {
    if (
      deploymentBusy ||
      editorLiveBusy ||
      runtimeBusy ||
      document.getElementById("deployment-review")?.open
    )
      return;
    const payload = {
      dir: targetDirInput.value,
      repos: selectedRuntimeRepos(),
      keywords: keywordsInput.value,
      identityFirewall: firewallCheckbox.checked,
      receipt_dir: receiptInput.value.trim(),
    };
    if (
      !payload.dir ||
      (restoring ? !payload.receipt_dir : !payload.repos.length)
    ) {
      log(
        restoring
          ? "[DEPLOY] Enter the deployment target and its receipt directory."
          : "[DEPLOY] Scan first and keep at least one repository selected.",
      );
      return;
    }
    deploymentBusy = true;
    btnDeploy.disabled = true;
    undoDeployment.disabled = true;
    undoScheduler.disabled = true;
    try {
      log(
        restoring
          ? "[DEPLOY] Checking the receipt and current files..."
          : "[DEPLOY] Preparing exact changes; project files have not been applied.",
      );
      const response = await deploymentRequest({
        ...payload,
        action: schedulerOnly
          ? "scheduler-reverse-preview"
          : restoring
            ? "reverse-preview"
            : "preview",
      });
      const preview = await response.json();
      if (!response.ok || preview.success !== true || !preview.preview_id) {
        throw new Error(
          preview.error || "Deployment preview could not be verified.",
        );
      }
      if (preview.receipt_root)
        log(`[RECOVERY LOCATION] ${preview.receipt_root}`);
      if (!(await reviewDeployment(preview, restoring))) {
        log("[DEPLOY] Review cancelled; no project changes applied.");
        return;
      }
      const applied = await deploymentRequest({
        ...payload,
        action: schedulerOnly
          ? "scheduler-reverse"
          : restoring
            ? "reverse"
            : "apply",
        preview_id: preview.preview_id,
        scheduler_review_token: preview.scheduler_review_token,
      });
      const result = (applied.headers.get("content-type") || "").includes(
        "application/json",
      )
        ? await applied.json()
        : await readResponseStream(applied, "[DEPLOYMENT_RESULT] ");
      if (result?.receipt_dir && !schedulerOnly) {
        receiptInput.value = result.receipt_dir;
        log(`[RECEIPT] ${result.receipt_dir}`);
        if (deploymentRecoveryEl?.open) void loadDeploymentReceipts();
      }
      if (result?.scheduler_receipt_dir)
        log(`[SCHEDULER RECEIPT] ${result.scheduler_receipt_dir}`);
      if (result?.log) log(result.log);
      if (!applied.ok)
        throw new Error(
          result?.error || "Reviewed changes could not be applied.",
        );
      if (restoring && result?.success === true && result.reversed === true) {
        log(
          schedulerOnly
            ? "[DEPLOY] Reviewed schedule restored. Jobs already executed and project files were not restored."
            : "[DEPLOY] Reviewed files restored. Generated indexes, schedules, later memory changes and running clients were not restored.",
        );
        synth.playSuccessChime();
      } else if (
        !restoring &&
        result?.schema_version === 1 &&
        result.success === true &&
        result.script_exit_code === 0 &&
        result.followups_completed === true
      ) {
        log(
          "[DEPLOY] Deployment completed. Running AI client: not verified; reconnect and check the selected project.",
        );
        synth.playSuccessChime();
      } else {
        log(
          "[ERROR] Deployment completion was not confirmed. Some changes may already exist; review the output and receipt before retrying.",
        );
      }
      checkStatus();
    } catch (error) {
      log(
        `[ERROR] ${error.message || "Deployment connection lost."} Some changes may already exist after apply; review the receipt before retrying.`,
      );
    } finally {
      loadSettingsState();
      deploymentBusy = false;
      btnDeploy.disabled = false;
      undoDeployment.disabled = false;
      undoScheduler.disabled = false;
    }
  };
  btnDeploy.addEventListener("click", () => runReviewedDeployment(false));
  undoDeployment.addEventListener("click", () => runReviewedDeployment(true));
  undoScheduler.addEventListener("click", () =>
    runReviewedDeployment(true, true),
  );

  const liveApply = document.getElementById("btn-editor-live-apply");
  const liveStop = document.getElementById("btn-editor-live-stop");
  const liveStatus = document.getElementById("editor-live-status");
  const vscodeCardStatus = document.getElementById("vscode-card-status");
  let editorStatusSequence = 0;
  let editorLiveLastState = "stopped";
  let editorLiveInspectError = false;
  let vscodeOptimizeOutcome = null;
  const updateVscodeCardStatus = () => {
    if (!vscodeCardStatus) return;
    let label = "READY";
    let tone = "status-neutral";
    if (editorLiveLastState === "running") {
      label = "LIVE WATCH ON";
      tone = "status-active";
    } else if (editorLiveLastState === "stopping") {
      label = "STOPPING";
      tone = "status-warning";
    } else if (vscodeOptimizeOutcome === "failed" || editorLiveInspectError) {
      label =
        vscodeOptimizeOutcome === "failed" ? "WRITE FAILED" : "UNAVAILABLE";
      tone = "status-backend";
    } else if (
      vscodeOptimizeOutcome === "applied" ||
      vscodeOptimizeOutcome === "already_applied"
    ) {
      label = "WRITTEN";
      tone = "status-active";
    } else if (vscodeOptimizeOutcome === "partial") {
      label = "PARTIAL";
      tone = "status-warning";
    } else if (vscodeOptimizeOutcome === "skipped") {
      label = "SKIPPED";
      tone = "status-warning";
    } else if (vscodeOptimizeOutcome === "no_profiles") {
      label = "NO PROFILES";
      tone = "status-neutral";
    }
    vscodeCardStatus.textContent = label;
    vscodeCardStatus.className = `feature-card-status ${tone}`;
  };
  const editorLiveRequest = async (payload) => {
    const result = await safeFetchJson("/api/editor-live", {
      method: "POST",
      headers: apiHeaders(),
      body: JSON.stringify(payload),
    });
    if (result.success !== true)
      throw new Error(
        result.error || result.log || "Live settings policy unavailable.",
      );
    return result;
  };
  const renderEditorLive = (status) => {
    editorLiveInspectError = false;
    editorLiveLastState = status.state || "stopped";
    const attempt = status.last_attempt;
    const observed = attempt
      ? `Last reapply: ${String(attempt.outcome || (attempt.success ? "succeeded" : "failed")).slice(0, 120)}${attempt.error ? ` — ${String(attempt.error).slice(0, 240)}` : ""}${attempt.observed_at ? ` (${String(attempt.observed_at).slice(0, 64)})` : ""}.`
      : Object.hasOwn(status, "last_attempt")
        ? "No reapply attempt observed."
        : "Last reapply attempt not reported by this backend.";
    const saved =
      status.saved_policy_state === "invalid"
        ? "Saved choice could not be read."
        : typeof status.saved_enabled === "boolean"
          ? `Saved choice: ${status.saved_enabled ? "on" : "off"}.`
          : "";
    const restart =
      status.restart_policy === "fresh_review_after_backend_restart"
        ? "After a server restart, review this policy again before starting it."
        : "";
    liveStatus.textContent = `Running policy: ${status.state || "unavailable"}. ${saved} ${observed} ${restart} Saving choices stays separate; editor acceptance is unverified.`;
    updateVscodeCardStatus();
  };
  const inspectEditorLive = async () => {
    const sequence = ++editorStatusSequence;
    try {
      const status = await editorLiveRequest({ action: "inspect" });
      if (sequence === editorStatusSequence) renderEditorLive(status);
    } catch (error) {
      if (sequence === editorStatusSequence) {
        editorLiveInspectError = true;
        editorLiveLastState = "unavailable";
        liveStatus.textContent =
          error.message || "Live policy status unavailable.";
        updateVscodeCardStatus();
      }
    }
  };
  const controlEditorLive = async (stop) => {
    if (
      editorLiveBusy ||
      deploymentBusy ||
      runtimeBusy ||
      document.getElementById("deployment-review").open
    )
      return;
    editorLiveBusy = true;
    ++editorStatusSequence;
    liveApply.disabled = true;
    liveStop.disabled = true;
    try {
      if (stop) {
        renderEditorLive(await editorLiveRequest({ action: "stop" }));
        log(
          "[EDITOR] Stop requested. An in-flight commit may finish; no settings were written by this stop action.",
        );
      } else {
        await preferenceSaveQueue;
        const preview = await editorLiveRequest({ action: "preview" });
        if (!(await reviewDeployment(preview))) return;
        renderEditorLive(
          await editorLiveRequest({
            action: "apply",
            preview_id: preview.preview_id,
            review_token: preview.review_token,
          }),
        );
        log(
          "[EDITOR] Reviewed live policy applied. Saved choices and running policy remain separate.",
        );
      }
    } catch (error) {
      log(
        `[ERROR] ${error.message || "Live settings policy was not confirmed."}`,
      );
    } finally {
      editorLiveBusy = false;
      liveApply.disabled = false;
      liveStop.disabled = false;
    }
  };
  liveApply.addEventListener("click", () => controlEditorLive(false));
  liveStop.addEventListener("click", () => controlEditorLive(true));
  document
    .getElementById("btn-editor-live-refresh")
    .addEventListener("click", () => {
      if (!editorLiveBusy) inspectEditorLive();
    });
  inspectEditorLive();

  // VS Code Optimizer Button Handler
  btnOptimize.addEventListener("click", async () => {
    const enableCompletions = autocompleteCheckbox.checked;
    const optimizerConfig = {};
    [
      "cb-wsindex",
      "cb-localindex",
      "cb-watchers",
      "cb-symlinks",
      "cb-telemetry",
    ].forEach((id) => {
      const control = document.getElementById(id);
      if (control) optimizerConfig[id] = control.checked;
    });

    const policyNote = document.getElementById("vscode-optimizer-policy-note");
    const accepted = await reviewDeployment({
      kind: "optimizer_disclosure",
      scope:
        "Detected default Code, VSCodium and .gemini/User settings paths only. No exact per-profile key diff is available in this build.",
      disclosure:
        policyNote?.textContent || "Optimizer policy disclosure unavailable.",
    });
    if (!accepted) return;

    synth.playServoWhir();
    log(`\n===================================================`);
    log(`OPTIMIZING VS CODE CONTEXT CONFIGURATION...`);
    log(`Enable Auto-Completions: ${enableCompletions}`);
    log(`===================================================\n`);

    try {
      const res = await fetch("/api/optimize-vscode", {
        method: "POST",
        headers: apiHeaders(),
        body: JSON.stringify({
          enableCompletions: enableCompletions,
          config: optimizerConfig,
        }),
      });

      if (res.ok) {
        const data = await res.json();
        editorLiveInspectError = false;
        log(data.log);
        if (data.success === true) {
          vscodeOptimizeOutcome = data.outcome || "applied";
          synth.playSuccessChime();
        } else {
          if (data.outcome === "partial") vscodeOptimizeOutcome = "partial";
          else if (data.detected_count === 0)
            vscodeOptimizeOutcome = "no_profiles";
          else if (data.skipped_count > 0) vscodeOptimizeOutcome = "skipped";
          else vscodeOptimizeOutcome = "failed";
          log(
            "Editor changes were incomplete. Read the file results above before retrying.",
          );
        }
        updateVscodeCardStatus();
        checkStatus();
      } else {
        const data = await res.json();
        vscodeOptimizeOutcome = "failed";
        updateVscodeCardStatus();
        log(`[ERROR] Optimization failed: ${data.log}`);
      }
    } catch (error) {
      vscodeOptimizeOutcome = "failed";
      updateVscodeCardStatus();
      log(
        `[ERROR] Connection failed: VS Code optimization aborted.${error?.message ? ` (${error.message})` : ""}`,
      );
    }
  });

  const confirmPanicDeactivation = (dir, preview) => {
    const warning =
      `Apply these exact de-activation changes to ${dir}? ` +
      "This also requests disabling user-wide AnisGuard scheduling, which can affect other projects. " +
      "Project data and recovery receipts remain intact. AI apps with connections already loaded may need a restart.";
    if (
      !panicConfirmDialog ||
      typeof panicConfirmDialog.showModal !== "function"
    ) {
      return Promise.resolve(
        window.confirm(`Review the preview in the log for ${dir}. ${warning}`),
      );
    }
    const scopeEl = document.getElementById("panic-confirm-scope");
    const warningEl = document.getElementById("panic-confirm-warning");
    const detailsEl = document.getElementById("panic-confirm-details");
    const files = Array.isArray(preview?.files) ? preview.files : [];
    const repos = Array.isArray(preview?.scheduler?.repos)
      ? preview.scheduler.repos
      : [];
    if (scopeEl) scopeEl.textContent = `Target: ${dir}`;
    if (warningEl) warningEl.textContent = warning;
    if (detailsEl) {
      detailsEl.textContent = [
        `Reviewed repository files (${files.length}):`,
        files.length
          ? JSON.stringify(files, null, 2)
          : "(No file changes listed)",
        "",
        schedulerReviewText(preview?.scheduler),
        `Schedule project scope: ${JSON.stringify(repos)}`,
        `Review expires: ${preview?.valid_until || "unknown"}`,
      ].join("\n");
    }
    return new Promise((resolve) => {
      panicConfirmDialog.returnValue = "";
      panicConfirmDialog.addEventListener(
        "close",
        () => {
          const choice = panicConfirmDialog.returnValue;
          panicConfirmDialog.returnValue = "";
          resolve(choice === "apply");
        },
        { once: true },
      );
      panicConfirmDialog.showModal();
    });
  };

  // Panic Button Handler (preview, then safe managed deactivation)
  btnPanic.addEventListener("click", async () => {
    synth.playAlarmKlaxon();
    const dir = panicTargetDir();
    updatePanicScopeBadge();
    if (!dir) {
      log(
        "[ERROR] Select an active project or enter a target directory before de-activating.",
      );
      btnPanic.disabled = !panicCover.classList.contains("open");
      return;
    }
    btnPanic.disabled = true;
    document.getElementById("tab-log")?.click();

    log(`\n===================================================`);
    log(`PREVIEWING EMERGENCY SHIELD DE-ACTIVATION...`);
    log(`Targeting: ${dir}`);
    log(`===================================================\n`);

    try {
      const previewRes = await fetch("/api/remove", {
        method: "POST",
        headers: apiHeaders(),
        body: JSON.stringify({
          dir: dir,
          sweepStrays: false,
          preview: true,
        }),
      });

      if (!previewRes.ok) {
        log("[ERROR] Server could not preview de-activation.");
        return;
      }
      const preview = await readResponseStream(previewRes);
      if (
        preview?.success !== true ||
        preview.script_exit_code !== 0 ||
        !/^[a-f0-9]{64}$/.test(preview.preview_id || "") ||
        !/^[a-f0-9]{48}$/.test(preview.review_token || "")
      ) {
        log(
          `[ERROR] No successful deactivation preview: ${preview?.error || preview?.reason || "verified result missing"}. Nothing will be applied.`,
        );
        return;
      }

      log(
        `Reviewed repository files:\n${JSON.stringify(preview.files, null, 2)}`,
      );
      log(schedulerReviewText(preview.scheduler));
      log(`Schedule project scope: ${JSON.stringify(preview.scheduler.repos)}`);
      log(`Review expires: ${preview.valid_until}`);

      const confirmed = await confirmPanicDeactivation(dir, preview);
      if (!confirmed) {
        log("De-activation cancelled after preview. No changes were made.");
        return;
      }

      log("\nAPPLYING THE REVIEWED DEACTIVATION PLAN...\n");
      const applyRes = await fetch("/api/remove", {
        method: "POST",
        headers: apiHeaders(),
        body: JSON.stringify({
          dir: dir,
          sweepStrays: false,
          preview: false,
          previewId: preview.preview_id,
          review_token: preview.review_token,
        }),
      });
      if (!applyRes.ok) {
        log("[ERROR] Server returned error during de-activation.");
        return;
      }
      const result = await readResponseStream(applyRes);
      if (result?.success !== true || result.script_exit_code !== 0) {
        log(
          `[ERROR] Deactivation was not completed: ${result?.error || result?.reason || "verified result missing"}. Review the file results before retrying.`,
        );
        return;
      }
      log(
        `Reviewed deactivation completed. Repository files changed: ${result.changed_files}. Schedule changed: ${result.scheduler_applied === true}. AI app connections already loaded still require their own acceptance check.`,
      );
      if (result.receipt_dir) log(`Recovery receipt: ${result.receipt_dir}`);
      if (result.scheduler_receipt_dir)
        log(
          `Separate schedule recovery receipt: ${result.scheduler_receipt_dir}`,
        );
      if (result.schedulerUndo)
        log(`Schedule recovery: ${JSON.stringify(result.schedulerUndo)}`);
      panicCover.classList.remove("open");
      btnPanic.disabled = true;
      checkStatus();
    } catch {
      log(`[ERROR] De-activation failed: Local server connection lost.`);
    } finally {
      btnPanic.disabled = !panicCover.classList.contains("open");
    }
  });
});

// ═══════════════════════════════════════════════════════════════════
// ANISGUARD SUITE — Card toggle + localStorage persistence
// ═══════════════════════════════════════════════════════════════════

const ACTIVE_PROJECT_STORAGE_KEY = "anisguard_active_project";
const ACTIVE_PROJECT_HISTORY_STORAGE_KEY = "anisguard_active_project_history";
const ACTIVE_PROJECT_HOME_STORAGE_KEY = "anisguard_home_project";
const MAX_ACTIVE_PROJECT_HISTORY = 12;

function normalizeActiveProjectScope(scope) {
  // Exact-scope endpoints expect a local POSIX path without trailing separators.
  if (typeof scope !== "string") return "";
  const trimmed = scope.trim();
  if (/^\/[^/\\]/.test(trimmed)) return trimmed.replace(/\/+$/, "");
  if (/^[A-Za-z]:[\\/].+/.test(trimmed)) return trimmed.replace(/[\\/]+$/, "");
  return trimmed;
}

function parentDirectoryScope(scope) {
  const clean = normalizeActiveProjectScope(scope);
  if (!clean) return "";
  const posixIdx = clean.lastIndexOf("/");
  if (posixIdx > 0) return clean.slice(0, posixIdx);
  const winIdx = clean.lastIndexOf("\\");
  if (winIdx > 2) return clean.slice(0, winIdx);
  return "";
}

function folderBaseName(scope) {
  const clean = normalizeActiveProjectScope(scope);
  if (!clean) return "";
  const parts = clean.split(/[\\/]/).filter(Boolean);
  return parts[parts.length - 1] || clean;
}

function loadActiveProjectHistory() {
  try {
    const raw = JSON.parse(
      localStorage.getItem(ACTIVE_PROJECT_HISTORY_STORAGE_KEY) || "[]",
    );
    if (!Array.isArray(raw)) return [];
    const seen = new Set();
    const out = [];
    for (const item of raw) {
      const normalized = normalizeActiveProjectScope(item);
      if (!normalized || seen.has(normalized)) continue;
      seen.add(normalized);
      out.push(normalized);
      if (out.length >= MAX_ACTIVE_PROJECT_HISTORY) break;
    }
    return out;
  } catch {
    /* silent-fallback-allow: malformed localStorage history resets cleanly to empty */
    return [];
  }
}

const initialView = new window.URLSearchParams(window.location.search);
const linkedActiveProject =
  initialView.get("view") === "source-map"
    ? ""
    : normalizeActiveProjectScope(initialView.get("dir")?.trim() || "");
let activeProjectScope =
  linkedActiveProject ||
  normalizeActiveProjectScope(
    localStorage.getItem(ACTIVE_PROJECT_STORAGE_KEY) || "",
  );
const initialActiveProjectScope = activeProjectScope; // eslint-disable-line no-unused-vars -- read dynamically via desktop_diagnostics.py
let runtimeProjectScope = "";
let homeProjectScope = normalizeActiveProjectScope(
  localStorage.getItem(ACTIVE_PROJECT_HOME_STORAGE_KEY) ||
    localStorage.getItem("anisguard_target_dir") ||
    "",
);
let activeProjectHistory = loadActiveProjectHistory();
if (activeProjectScope && !activeProjectHistory.includes(activeProjectScope)) {
  activeProjectHistory = [activeProjectScope, ...activeProjectHistory].slice(
    0,
    MAX_ACTIVE_PROJECT_HISTORY,
  );
}
let activeProjectChoices = [];
let activeProjectInitialization;
let activeProjectGeneration = 0;
let activeProjectRefresh;
const projectReads = new Map();

function saveActiveProjectHistory() {
  try {
    localStorage.setItem(
      ACTIVE_PROJECT_HISTORY_STORAGE_KEY,
      JSON.stringify(activeProjectHistory),
    );
  } catch {
    /* silent-fallback-allow: storage quota errors do not block switching */
  }
}

function rememberHomeProjectScope(scope, { force = false } = {}) {
  const normalized = normalizeActiveProjectScope(scope);
  if (!normalized) return;
  if (!force && homeProjectScope) return;
  homeProjectScope = normalized;
  try {
    localStorage.setItem(ACTIVE_PROJECT_HOME_STORAGE_KEY, normalized);
  } catch {
    /* silent-fallback-allow: storage quota errors do not block switching */
  }
  renderActiveProjectChoices();
}

function recordActiveProjectTransition(
  previousScope,
  nextScope,
  { persist = true } = {},
) {
  const ordered = [];
  for (const candidate of [nextScope, previousScope, ...activeProjectHistory]) {
    const normalized = normalizeActiveProjectScope(candidate);
    if (!normalized || ordered.includes(normalized)) continue;
    ordered.push(normalized);
    if (ordered.length >= MAX_ACTIVE_PROJECT_HISTORY) break;
  }
  activeProjectHistory = ordered;
  if (persist) saveActiveProjectHistory();
}

function previousActiveProject() {
  return (
    activeProjectHistory.find(
      (candidate) => candidate && candidate !== activeProjectScope,
    ) || ""
  );
}

function resolveManualProjectPath(rawValue) {
  const trimmed = String(rawValue || "").trim();
  if (!trimmed) return "";
  const homeBase =
    homeProjectScope || parentDirectoryScope(runtimeProjectScope);
  if (trimmed === "~" && homeBase) return homeBase;
  if (/^~[\\/]/.test(trimmed) && homeBase) {
    const sep = homeBase.includes("\\") ? "\\" : "/";
    return normalizeActiveProjectScope(`${homeBase}${sep}${trimmed.slice(2)}`);
  }
  return normalizeActiveProjectScope(trimmed);
}

function selectedActiveProject() {
  return activeProjectScope;
}

function beginProjectRead(name, scope = selectedActiveProject()) {
  projectReads.get(name)?.controller.abort();
  const read = {
    scope,
    generation: activeProjectGeneration,
    controller: new window.AbortController(),
  };
  projectReads.set(name, read);
  read.current = () =>
    projectReads.get(name) === read &&
    read.generation === activeProjectGeneration &&
    read.scope === selectedActiveProject();
  return read;
}

function renderActiveProjectChoices() {
  const select = document.getElementById("active-project-select");
  if (!select) return;
  const repoNames = new Map(
    activeProjectChoices.map((repo) => [
      normalizeActiveProjectScope(repo.path),
      repo.name,
    ]),
  );
  const fallbackHome =
    homeProjectScope || parentDirectoryScope(runtimeProjectScope);
  const paths = new Map();
  const addPath = (scope, label) => {
    const normalized = normalizeActiveProjectScope(scope);
    if (!normalized || paths.has(normalized)) return;
    paths.set(normalized, label);
  };
  const labelFor = (scope, tag = "") => {
    const base =
      repoNames.get(scope) ||
      (scope === fallbackHome
        ? "Home / Root"
        : scope === runtimeProjectScope
          ? "App project"
          : folderBaseName(scope));
    return tag ? `${tag}: ${base}` : base;
  };
  if (activeProjectScope) {
    addPath(activeProjectScope, labelFor(activeProjectScope));
  }
  for (const recent of activeProjectHistory) {
    if (recent === activeProjectScope) continue;
    addPath(recent, labelFor(recent, "Recent"));
  }
  if (fallbackHome) {
    addPath(fallbackHome, repoNames.get(fallbackHome) || "Home / Root");
  }
  if (runtimeProjectScope) {
    addPath(
      runtimeProjectScope,
      repoNames.get(runtimeProjectScope) || "App project",
    );
  }
  for (const repo of activeProjectChoices) {
    addPath(repo.path, repo.name);
  }
  select.replaceChildren();
  if (!activeProjectScope) {
    const empty = document.createElement("option");
    empty.value = "";
    empty.textContent = "Choose a project";
    select.append(empty);
  }
  for (const [scope, name] of paths) {
    const option = document.createElement("option");
    option.value = scope;
    option.textContent = `${name} — ${scope}`;
    select.append(option);
  }
  select.value = activeProjectScope;
  select.title = activeProjectScope || "Choose a project after scanning";
  const datalist = document.getElementById("active-project-datalist");
  if (datalist) {
    datalist.replaceChildren();
    for (const [scope, name] of paths) {
      const option = document.createElement("option");
      option.value = scope;
      option.label = name;
      datalist.append(option);
    }
  }
  const pathInput = document.getElementById("active-project-input");
  if (pathInput && document.activeElement !== pathInput) {
    pathInput.value = activeProjectScope || "";
  }
  const refresh = document.getElementById("btn-active-project-refresh");
  if (refresh) refresh.disabled = !activeProjectScope;
  const backButton = document.getElementById("btn-active-project-back");
  if (backButton) {
    const previous = previousActiveProject();
    backButton.disabled = !previous;
    backButton.title = previous
      ? `Return to previous folder: ${previous}`
      : "No previous folder yet";
  }
}

function setActiveProject(scope, { remember = true, refresh = true } = {}) {
  scope = normalizeActiveProjectScope(
    typeof scope === "string" ? scope.trim() : "",
  );
  if (scope === activeProjectScope) {
    renderActiveProjectChoices();
    return;
  }
  const previousScope = activeProjectScope;
  activeProjectScope = scope;
  recordActiveProjectTransition(previousScope, scope, { persist: remember });
  activeProjectGeneration++;
  for (const read of projectReads.values()) read.controller.abort();
  if (remember && scope) {
    localStorage.setItem(ACTIVE_PROJECT_STORAGE_KEY, scope);
    const linked = new window.URL(window.location.href);
    if (linked.searchParams.get("view") !== "source-map") {
      linked.searchParams.set("dir", scope);
      window.history.replaceState(null, "", linked);
    }
  }
  renderActiveProjectChoices();
  window.resetHeLaSnapshot?.(scope || "Choose an active project");
  projectFlowOpenRevision++;
  window.AnisGuardFlowMap?.close();
  // Invalidate scope-bound approvals and visible evidence before another request.
  workflowContract = globalContextContract = null;
  document
    .getElementById("slider-workflow-depth")
    ?.setAttribute("disabled", "");
  document.getElementById("global-context-mode")?.setAttribute("disabled", "");
  const workflowStatus = document.getElementById("workflow-card-status");
  if (workflowStatus) workflowStatus.textContent = "READING PROJECT";
  const settingsStateScope = document.getElementById("settings-state-scope");
  if (settingsStateScope)
    settingsStateScope.textContent = scope || "NOT SELECTED";
  syncLiveSettingsSelection();
  clearSettingsState("Active project changed. Reading its settings…");
  prepareLiaisonForRepository();
  prepareConversationContextForRepository();
  resetProjectMap(scope);
  resetContextHealth(scope);
  if (
    refresh &&
    scope &&
    document.getElementById("card-context-health")?.classList.contains("open")
  ) {
    void refreshContextHealth();
  }
  const lab = new window.URL("learning-lab.html", window.location.href);
  if (scope) lab.searchParams.set("dir", scope);
  for (const link of document.querySelectorAll("a[data-learning-lab-entry]"))
    link.href = lab.href;
  if (refresh) void refreshActiveProject();
  document.dispatchEvent(
    new CustomEvent("anisguard:active-project-changed", {
      detail: { repo_scope: scope },
    }),
  );
}

async function initializeActiveProject() {
  if (!activeProjectInitialization)
    activeProjectInitialization = (async () => {
      if (activeProjectScope) resetProjectMap(activeProjectScope);
      renderActiveProjectChoices();
      try {
        const response = await fetch("/api/identity");
        const identity = await response.json();
        if (
          response.ok &&
          identity.product === "anisguard" &&
          typeof identity.runtime_root === "string"
        ) {
          runtimeProjectScope = identity.runtime_root.trim();
          if (!activeProjectScope)
            setActiveProject(runtimeProjectScope, {
              remember: false,
              refresh: false,
            });
        }
      } catch {
        /* silent-fallback-allow: offline /api/identity startup probe keeps explicit project */
      }
      if (linkedActiveProject && activeProjectScope === linkedActiveProject)
        localStorage.setItem(ACTIVE_PROJECT_STORAGE_KEY, linkedActiveProject);
      renderActiveProjectChoices();
    })();
  return activeProjectInitialization;
}

async function refreshActiveProject({ includeTelemetry = true } = {}) {
  await initializeActiveProject();
  const generation = activeProjectGeneration;
  if (activeProjectRefresh?.generation !== generation) {
    activeProjectRefresh = {
      generation,
      includesTelemetry: false,
      promise: Promise.allSettled([
        window.loadHeLaSnapshot?.(),
        loadWorkflowContract(),
        loadGlobalContextContract(),
        loadSettingsState(),
        loadLiveSettings(),
        loadLivePulse(),
      ]),
    };
  }
  const refresh = activeProjectRefresh;
  if (includeTelemetry && !refresh.includesTelemetry) {
    // An explicit scan or refresh can join the startup reads in progress.
    refresh.includesTelemetry = true;
    refresh.promise = Promise.allSettled([
      refresh.promise,
      window.updateContextEstimate?.(),
    ]);
  }
  const { promise } = refresh;
  try {
    await promise;
  } finally {
    if (activeProjectRefresh === refresh && refresh.promise === promise)
      activeProjectRefresh = null;
  }
}

const FEATURE_STORAGE_KEY = "anisguard_feature_config";
let continuityPreferenceEdited = false;

let workflowContract = null;
let workflowControlsProject = null;
let codexContextContract = null;
const workflowOverrideIds = new Set();
let globalContextContract = null;
let conversationContextPacket = null;
const VIEW_STORAGE_KEY = "anisguard_active_view";
let guidedLaunchPreview = null;
let guidedRevision = 0;
let guidedPreviewRevision = 0;
let guidedConfirmedScope = null;
let guidedContextPacket = null;
let autocompleteDraftEdited = false;
let preferenceSaveQueue = Promise.resolve();
const preferenceSaveRevisions = new Map();
let projectMapReport = null;
let projectFlowLoader = null;
let sourceMapToolLoader = null;
let projectFlowOpenRevision = 0;
const projectMapCollapsed = new Set();
const guidedProgress = {
  workspace: false,
  depth: false,
  continuity: false,
  client: false,
};
const guidedStepOrder = [
  ["workspace", "guided-step-workspace"],
  ["depth", "guided-step-depth"],
  ["continuity", "guided-step-continuity"],
  ["client", "guided-step-client"],
];

function setAnisGuardView(view, { remember = true } = {}) {
  const resolved = view === "guided" ? "guided" : "advanced";
  document.body.dataset.view = resolved;
  document.querySelectorAll("[data-view-panel]").forEach((panel) => {
    panel.hidden = panel.dataset.viewPanel !== resolved;
  });
  ["guided", "advanced"].forEach((candidate) => {
    const button = document.getElementById(`view-${candidate}`);
    const active = candidate === resolved;
    if (button) button.hidden = false;
    button?.classList.toggle("active", active);
    button?.setAttribute("aria-pressed", String(active));
  });
  const backToGuided = document.getElementById("help-back-to-guided");
  if (backToGuided) backToGuided.hidden = false;
  if (remember) localStorage.setItem(VIEW_STORAGE_KEY, resolved);
  document.dispatchEvent(
    new CustomEvent("anisguard:view-change", { detail: { view: resolved } }),
  );
}

function initializeAnisGuardView() {
  const saved = localStorage.getItem(VIEW_STORAGE_KEY);
  setAnisGuardView(saved === "guided" ? "guided" : "advanced");
}

function openHelpTopic(topicId = "help-start") {
  setAnisGuardView("advanced", { remember: false });
  document.getElementById("tab-help")?.click();
  window.requestAnimationFrame(() => {
    const topic =
      document.getElementById(topicId) || document.getElementById("help-start");
    if (!topic) return;
    const techParent = topic.closest("#help-view-tech");
    if (typeof window.setHelpMode === "function") {
      window.setHelpMode(techParent ? "tech" : "nontech");
    } else {
      if (techParent && techParent.style.display === "none") {
        techParent.style.display = "block";
      }
      const nonTechParent = topic.closest("#help-view-nontech");
      if (nonTechParent && nonTechParent.style.display === "none") {
        nonTechParent.style.display = "block";
      }
    }
    const detailsParent = topic.closest("details");
    if (detailsParent) detailsParent.open = true;
    document
      .querySelectorAll(".help-topic-highlight")
      .forEach((element) => element.classList.remove("help-topic-highlight"));
    topic.classList.add("help-topic-highlight");
    topic.scrollIntoView({
      behavior: "auto",
      block: "start",
    });
    topic.focus({ preventScroll: true });
    window.setTimeout(
      () => topic.classList.remove("help-topic-highlight"),
      1800,
    );
  });
}

function setGuidedState(id, value, tone = "waiting") {
  const element = document.getElementById(id);
  if (!element) return;
  element.textContent = value;
  element.className = `guided-state state-${tone}`;
}

function guidedRepository() {
  return document.getElementById("guided-workspace-input")?.value.trim() || "";
}

function updateGuidedStepPresentation() {
  const firstIncomplete =
    guidedStepOrder.find(([key]) => !guidedProgress[key])?.[0] || "client";
  guidedStepOrder.forEach(([key, id]) => {
    const done = Boolean(guidedProgress[key]);
    const active = key === firstIncomplete;
    const step = document.getElementById(id);
    step?.classList.toggle("is-complete", done);
    step?.classList.toggle("is-active", active);
    const railButton = document.querySelector(`[data-guided-target="${id}"]`);
    railButton?.classList.toggle("complete", done);
    railButton?.classList.toggle("active", active);
    if (active) railButton?.setAttribute("aria-current", "step");
    else railButton?.removeAttribute("aria-current");
  });
}

function updateGuidedReadyState() {
  updateGuidedStepPresentation();
  const title = document.getElementById("guided-ready-title");
  const summary = document.getElementById("guided-ready-summary");
  const next = document.getElementById("btn-guided-next");
  if (!title || !summary) return;
  const step =
    guidedStepOrder.find(([key]) => !guidedProgress[key])?.[0] || "verify";
  const instructions = {
    workspace: [
      "Start with your project folder.",
      "Paste the folder path in step 1, then choose Check this project. This also finds installed AI apps.",
      "guided-step-workspace",
      "GO TO STEP 1",
    ],
    depth: [
      "Review how much help you want.",
      "Choose a working style in step 2, or continue with the displayed choices. Use the setup instructions there if this project needs different settings.",
      "guided-step-depth",
      "REVIEW MY CHOICES",
    ],
    continuity: [
      "Continue earlier work, or skip it.",
      "In step 3, find and copy useful context, or choose Continue without earlier chats.",
      "guided-step-continuity",
      "CONTINUE OR SKIP",
    ],
    client: [
      "Open your AI app.",
      "In step 4, choose an app and Review open. You can also open the app yourself and use Copy connection check.",
      "guided-step-client",
      "GO TO MY AI APP",
    ],
    verify: [
      "Check the connection in your new chat.",
      "Copy the connection-check message in step 4 and paste it into your AI app. Check that the reply names this exact project and a successful AnisGuard tool call.",
      "guided-step-client",
      "GET CONNECTION CHECK",
    ],
  };
  const [heading, detail, target, label] = instructions[step];
  title.textContent = heading;
  summary.textContent = detail;
  if (next) {
    next.dataset.guidedTarget = target;
    next.textContent = label;
  }
}

function guidedDepthDescription(profile) {
  const descriptions = {
    minimal: "A tiny, clear task: correct a label or answer a simple question.",
    focused:
      "One small fix with a clear target. Start here to limit extra investigation.",
    balanced: "Everyday project work that needs a few checks before a change.",
    exploratory:
      "An unclear bug: compare possible causes before choosing a fix.",
    research:
      "A difficult investigation needing broad evidence. Expect more work and tokens.",
  };
  return descriptions[profile.id] || profile.intent;
}

function syncGuidedWorkflowControls() {
  const slider = document.getElementById("slider-workflow-depth");
  const evidence = document.getElementById("slider-context");
  const guidedEvidence = document.getElementById("guided-evidence-slider");
  if (guidedEvidence && evidence && guidedEvidence.value !== evidence.value)
    guidedEvidence.value = evidence.value;
  const evidenceValue = document.getElementById("guided-evidence-value");
  if (evidenceValue && guidedEvidence)
    evidenceValue.textContent = `${guidedEvidence.value}%`;
  const activeProfile = workflowProfileForDepth(slider?.value);
  document.querySelectorAll(".guided-choice").forEach((button) => {
    const active = button.dataset.profileId === activeProfile?.id;
    button.classList.toggle("active", active);
    button.setAttribute("aria-pressed", String(active));
  });
  const summary = document.getElementById("guided-depth-summary");
  if (summary && activeProfile && slider) {
    summary.textContent = `${activeProfile.label} · depth ${slider.value}/100. Evidence remains ${guidedEvidence?.value || evidence?.value || "unknown"}%.`;
    if (!guidedProgress.depth)
      setGuidedState("guided-depth-state", "REVIEW CHOICES", "waiting");
    updateGuidedReadyState();
  }
}

function renderGuidedWorkflowControls() {
  const container = document.getElementById("guided-workflow-presets");
  if (!container || !workflowContract) return;
  container.replaceChildren();
  workflowContract.profiles.forEach((profile) => {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "guided-choice";
    button.dataset.profileId = profile.id;
    button.setAttribute("aria-pressed", "false");
    const label = document.createElement("strong");
    label.textContent = profile.label;
    const description = document.createElement("span");
    description.textContent = guidedDepthDescription(profile);
    button.append(label, description);
    button.addEventListener("click", () => {
      synth.playToggleSnap();
      const depth = document.getElementById("slider-workflow-depth");
      const evidence = document.getElementById("slider-context")?.value;
      if (!depth) return;
      depth.value = profile.preset_value;
      renderWorkflowAdvancedControls({
        depth: Number(profile.preset_value),
        overrides: {},
      });
      depth.dispatchEvent(new Event("input"));
      depth.dispatchEvent(new Event("change"));
      const independence = document.getElementById("guided-depth-independence");
      if (independence)
        independence.textContent = `Depth changed; evidence stayed at ${evidence}%.`;
      syncGuidedWorkflowControls();
    });
    container.append(button);
  });
  syncGuidedWorkflowControls();
}

function closeGuidedClientPicker({ restoreFocus = false } = {}) {
  const trigger = document.getElementById("guided-client-select");
  const options = document.getElementById("guided-client-options");
  if (!trigger || !options) return;
  trigger.setAttribute("aria-expanded", "false");
  options.hidden = true;
  if (restoreFocus) trigger.focus();
}

function openGuidedClientPicker() {
  const trigger = document.getElementById("guided-client-select");
  const options = document.getElementById("guided-client-options");
  if (!trigger || !options || trigger.disabled) return;
  trigger.setAttribute("aria-expanded", "true");
  options.hidden = false;
  const selected = options.querySelector(
    '[role="option"][aria-selected="true"]',
  );
  (selected || options.querySelector('[role="option"]'))?.focus();
}

function selectGuidedClient(clientId, label) {
  const trigger = document.getElementById("guided-client-select");
  const value = document.getElementById("guided-client-value");
  const options = document.getElementById("guided-client-options");
  if (!trigger || !value || !options) return;
  trigger.value = clientId;
  value.textContent = label;
  options.querySelectorAll('[role="option"]').forEach((option) => {
    option.setAttribute(
      "aria-selected",
      String(option.dataset.clientId === clientId),
    );
  });
  closeGuidedClientPicker({ restoreFocus: true });
  trigger.dispatchEvent(new Event("change", { bubbles: true }));
}

function populateGuidedClients(report) {
  const select = document.getElementById("guided-client-select");
  const value = document.getElementById("guided-client-value");
  const optionList = document.getElementById("guided-client-options");
  const previewButton = document.getElementById("btn-guided-launch-preview");
  if (!select || !value || !optionList) return;
  closeGuidedClientPicker();
  optionList.replaceChildren();
  select.value = "";
  const options = report?.client_evidence?.launch_options || [];
  if (!options.length) {
    value.textContent = "No supported AI app found";
    select.disabled = true;
    if (previewButton) previewButton.disabled = true;
    setGuidedState("guided-client-state", "UNAVAILABLE", "attention");
    document.getElementById("guided-launch-summary").textContent =
      "Open your AI app yourself and choose this project folder, or install a supported app and Check project & find AI apps again. The connection-check message below also works when you open the app manually.";
    return;
  }
  options.forEach((candidate, index) => {
    const option = document.createElement("button");
    const label = candidate.version
      ? `${candidate.label} ${candidate.version}`
      : candidate.label;
    option.type = "button";
    option.className = "guided-client-option";
    option.dataset.clientId = candidate.id;
    option.setAttribute("role", "option");
    option.setAttribute("aria-selected", String(index === 0));
    option.textContent = label;
    optionList.append(option);
    if (index === 0) {
      select.value = candidate.id;
      value.textContent = label;
    }
  });
  select.disabled = false;
  if (previewButton) previewButton.disabled = false;
  setGuidedState("guided-client-state", "AVAILABLE", "ready");
  document.getElementById("guided-launch-summary").textContent =
    "Choose the AI app you use, then Review open. Check the app name and project folder before opening it.";
}

let contextHealthLoadedScope = "";

function resetContextHealth(scope) {
  contextHealthLoadedScope = "";
  document.getElementById("context-health-matrix")?.replaceChildren();
  const summary = document.getElementById("context-health-summary");
  if (summary)
    summary.textContent = scope
      ? `Refresh to inspect ${scope}.`
      : "Select an active project before refreshing.";
}

function renderContextHealth(report) {
  const matrix = document.getElementById("context-health-matrix");
  const summary = document.getElementById("context-health-summary");
  if (!matrix || !summary) return;
  const memory = report.memory || {};
  const metrics = report.health_metrics || {};
  const legacyGroups = [
    [
      "Repository memory",
      [
        ["Core Memory", memory.repository?.core],
        ["Episodic Memory", memory.repository?.episodic],
        ["Archival Memory", memory.repository?.archival],
      ],
    ],
    [
      "Shared global memory",
      [
        ["Global Core", memory.shared_global?.core],
        ["Global Episodic", memory.shared_global?.episodic],
        ["Global Archival", memory.shared_global?.archival],
      ],
    ],
    ["Repository foundation", [["Project Genesis", memory.foundation]]],
  ];

  const groups = Array.isArray(report.tier_matrix)
    ? [
        ["Repository memory", "repository"],
        ["Shared global memory", "shared_global"],
        ["Repository foundation", "foundation"],
      ].map(([title, key]) => [
        title,
        report.tier_matrix
          .filter((tier) => tier.group === key)
          .map((tier) => [tier.label, tier]),
      ])
    : legacyGroups;

  function group(title, rows) {
    const section = document.createElement("section");
    const heading = document.createElement("h3");
    heading.textContent = title;
    section.append(heading);
    for (const [label, state, detail, evidence] of rows) {
      const row = document.createElement("div");
      row.className = "context-health-row";
      row.dataset.observed = String(
        ["observed", "observed_disk", "recent_observations"].includes(state),
      );
      const name = document.createElement("strong");
      name.textContent = label;
      const reading = document.createElement("span");
      reading.textContent = detail || formatEvidenceState(state);
      if (evidence) row.title = evidence;
      row.append(name, reading);
      section.append(row);
    }
    return section;
  }

  const sections = groups.map(([title, tiers]) =>
    group(
      title,
      tiers.map(([label, tier]) => {
        const info =
          tier?.state === "observed"
            ? `${tier.bytes.toLocaleString()} B · On disk`
            : formatEvidenceState(tier?.state);
        return [
          label,
          tier?.state,
          info,
          [tier?.path, tier?.modified_at].filter(Boolean).join(" · "),
        ];
      }),
    ),
  );
  const hook = metrics.hook_latency;
  const library = metrics.source_library;
  const hela = metrics.hela_graph;
  const mib = (bytes) => (bytes / 1048576).toFixed(1);
  sections.push(
    group("Runtime evidence", [
      [
        "Hook latency",
        hook?.state,
        hook?.observations
          ?.map(
            (row) =>
              `${row.client} ${row.latency_ms} ms (${formatEvidenceState(row.status).toLowerCase()})`,
          )
          .join(" · "),
        [
          "Recent context acquisition timings from the hook",
          ...(hook?.observations || []).map((row) => row.observed_at),
        ].join(" · "),
      ],
      [
        "Source Library SQLite",
        library?.state,
        library?.state === "observed_disk"
          ? `${mib(library.database_bytes)} / ${mib(library.limit_bytes)} MiB · ${mib(library.headroom_bytes)} MiB free`
          : undefined,
      ],
      [
        "HeLa graph",
        hela?.state,
        hela?.state === "observed_disk"
          ? `${hela.nodes} nodes · ${hela.edges} edges on disk`
          : undefined,
        hela?.path,
      ],
    ]),
  );
  matrix.replaceChildren(...sections);
  contextHealthLoadedScope = report.workspace?.canonical_path || "";
  summary.textContent = `${report.workspace.canonical_path} · Refreshed ${new Date(report.generated_at).toLocaleString()}`;
}

async function refreshContextHealth() {
  await initializeActiveProject();
  const repo = selectedActiveProject();
  const summary = document.getElementById("context-health-summary");
  if (!repo || !summary) return;
  const read = beginProjectRead("context-health", repo);
  summary.textContent = `Reading memory health for ${repo}…`;
  document.getElementById("context-health-matrix")?.replaceChildren();
  try {
    const query = new URLSearchParams({ dir: repo, view: "tier_matrix" });
    const response = await fetch(`/api/context-health?${query}`, {
      signal: read.controller.signal,
    });
    const report = await response.json();
    if (!read.current()) return;
    if (!response.ok)
      throw new Error(report.error || `HTTP ${response.status}`);
    if (report.workspace?.canonical_path !== repo)
      throw new Error("The backend returned another project.");
    renderContextHealth(report);
  } catch (error) {
    if (read.current() && error.name !== "AbortError")
      summary.textContent = `Memory health unavailable · ${error.message}`;
  }
}

function renderGuidedHealth(report) {
  const clients = report.client_evidence?.clients || [];
  const configured = clients.filter((client) =>
    ["verified_exact_scope", "configured_scope_unverified"].includes(
      client.configured?.state,
    ),
  ).length;
  const running = clients.filter(
    (client) => client.process_observed?.state === "observed",
  ).length;
  const memory = report.memory || {};
  const attention = report.attention || [];
  const provider = report.context_accounting?.provider_reported_usage;
  const pressure = report.context_accounting?.client_context_pressure;
  const compactTokens = (value) => {
    if (!Number.isFinite(Number(value))) return null;
    const numeric = Number(value);
    if (numeric >= 1000000) return `${(numeric / 1000000).toFixed(1)}M`;
    if (numeric >= 1000) return `${(numeric / 1000).toFixed(1)}K`;
    return numeric.toLocaleString();
  };
  const activeTokens = compactTokens(pressure?.value?.active_total_tokens);
  const contextWindow = compactTokens(pressure?.value?.model_context_window);
  const usageSummary =
    activeTokens && contextWindow
      ? `${activeTokens} / ${contextWindow}`
      : "NOT OBSERVED";
  const values = {
    "guided-health-workspace": "EXACT SCOPE",
    "guided-health-client": `${configured} CONFIGURED · ${running} PROCESS OBSERVED`,
    "guided-health-continuity": `${report.continuity?.source_count || 0} SOURCES · NOT SAMPLED`,
    "guided-health-memory": `${memory.repository_tiers_observed || 0}/3 REPO · ${memory.shared_global_tiers_observed || 0}/3 GLOBAL · GENESIS ${formatEvidenceState(memory.foundation?.state)}`,
    "guided-health-usage": usageSummary,
    "guided-health-attention": attention.length
      ? `${attention.length} ITEM${attention.length === 1 ? "" : "S"}`
      : "NONE OBSERVED",
  };
  Object.entries(values).forEach(([id, value]) => {
    const element = document.getElementById(id);
    if (element) element.textContent = value;
  });
  const usageElement = document.getElementById("guided-health-usage");
  if (usageElement) {
    const cumulative = compactTokens(provider?.value?.cumulative_input_tokens);
    const cachedShare = provider?.value?.cached_input_share;
    usageElement.title =
      activeTokens && contextWindow
        ? `Latest active Codex context: ${activeTokens} of ${contextWindow}. Cumulative session input: ${cumulative || "not reported"}${Number.isFinite(Number(cachedShare)) ? `; ${(Number(cachedShare) * 100).toFixed(1)}% cached` : ""}. Provider-reported session evidence, not billing.`
        : `Codex token evidence: ${formatEvidenceState(provider?.state)}.`;
  }
  const boundary = document.getElementById("guided-health-boundary");
  if (boundary) {
    boundary.textContent =
      "Starting something new? Skip earlier chats. To continue old work, describe it below and review the excerpts before copying. The usage figure is reported context, not billing or proof of savings; a high cached share does not measure useful recall.";
  }
  const details = document.getElementById("guided-health-details");
  if (details) details.textContent = JSON.stringify(report, null, 2);
  const summary = document.getElementById("guided-continuity-summary");
  if (summary)
    summary.textContent = `${report.continuity?.source_count || 0} previous-chat source(s) found for this project. Choose Find context to read relevant excerpts, or continue without earlier chats.`;
  const exactScope = report.workspace?.canonical_path;
  guidedConfirmedScope = exactScope;
  setActiveProject(exactScope);
  document.getElementById("guided-workspace-input").value = exactScope;
  for (const id of ["guided-persistent-scope", "guided-workspace-summary"]) {
    const element = document.getElementById(id);
    if (element)
      element.textContent =
        id === "guided-workspace-summary"
          ? `Project checked: ${exactScope}. Next, review your choices in step 2. Your AI apps are listed in step 4.`
          : exactScope;
  }
  setGuidedState("guided-workspace-state", "CONFIRMED", "ready");
  guidedProgress.workspace = true;
  populateGuidedClients(report);
  const prompt = document.getElementById("guided-chat-prompt");
  if (prompt)
    prompt.value = `Check whether AnisGuard is connected to this chat for the exact project ${JSON.stringify(exactScope)}. Call begin_session with repo_scope set to that path (and this request as current_request if supported), then get_memory_status for the same path. Report the returned repository path and whether both calls succeeded. If tools are unavailable or the scope differs, stop and tell me the exact missing connection or mismatch. Do not install, deploy, change settings, or claim connection from configuration files alone.`;
  document.getElementById("btn-guided-copy-prompt").disabled = false;
  updateGuidedReadyState();
  signalRadar("health", { attentionCount: attention.length });
}

async function refreshGuidedHealth() {
  const input = document.getElementById("guided-workspace-input");
  let repo = guidedRepository();
  if (!repo) {
    const fallback = selectedActiveProject();
    if (fallback && input) {
      input.value = fallback;
      repo = fallback;
    }
  }
  const summary = document.getElementById("guided-continuity-summary");
  const launchSummary = document.getElementById("guided-launch-summary");
  const workspaceSummary = document.getElementById("guided-workspace-summary");
  if (!repo) {
    const prompt =
      "Paste your project folder in step 1, then choose Check this project.";
    if (summary) summary.textContent = prompt;
    if (launchSummary) launchSummary.textContent = prompt;
    if (workspaceSummary) workspaceSummary.textContent = prompt;
    document
      .getElementById("guided-step-workspace")
      ?.scrollIntoView({ block: "start" });
    input?.focus();
    return null;
  }
  invalidateGuidedWorkspace();
  const revision = guidedRevision;
  const findButton = document.getElementById("btn-guided-find-clients");
  if (findButton) findButton.disabled = true;
  setGuidedState("guided-workspace-state", "CHECKING", "waiting");
  const checkingMsg = `Checking ${repo} and finding installed AI apps…`;
  if (summary) summary.textContent = checkingMsg;
  if (launchSummary) launchSummary.textContent = checkingMsg;
  try {
    const response = await fetch(
      `/api/context-health?dir=${encodeURIComponent(repo)}`,
    );
    const report = await response.json();
    if (revision !== guidedRevision || repo !== guidedRepository()) return null;
    if (!response.ok)
      throw new Error(report.error || `HTTP ${response.status}`);
    if (!report.workspace?.canonical_path)
      throw new Error("The server did not confirm a project folder.");
    renderGuidedHealth(report);
    return report;
  } catch (error) {
    if (revision !== guidedRevision || repo !== guidedRepository()) return null;
    const errorMsg = `Project check failed: ${error.message}. Check the folder path in step 1 and try Check this project again.`;
    if (summary) summary.textContent = errorMsg;
    if (workspaceSummary) workspaceSummary.textContent = errorMsg;
    if (launchSummary)
      launchSummary.textContent = `Project check failed: ${error.message}. Correct the path in step 1 and retry; AI app choices appear after that check succeeds.`;
    setGuidedState("guided-workspace-state", "CHECK FAILED", "attention");
    guidedProgress.workspace = false;
    guidedProgress.continuity = false;
    updateGuidedReadyState();
    return null;
  } finally {
    if (findButton) findButton.disabled = false;
  }
}

async function selectGuidedWorkspace() {
  const input = document.getElementById("guided-workspace-input");
  const target = document.getElementById("target-dir-input");
  const path = input?.value.trim();
  if (!path) {
    const summary = document.getElementById("guided-workspace-summary");
    if (summary) summary.textContent = "Enter one exact repository path.";
    return;
  }
  if (target) target.value = path;
  localStorage.setItem("anisguard_target_dir", path);
  setGuidedState("guided-workspace-state", "CHECKING", "waiting");
  await refreshGuidedHealth();
}

function invalidateGuidedWorkspace() {
  guidedRevision += 1;
  guidedConfirmedScope = null;
  guidedContextPacket = null;
  guidedProgress.workspace = false;
  guidedProgress.continuity = false;
  closeGuidedClientPicker();
  document.getElementById("guided-client-options")?.replaceChildren();
  const select = document.getElementById("guided-client-select");
  if (select) {
    select.value = "";
    select.disabled = true;
  }
  document.getElementById("guided-client-value").textContent =
    "Check your project in step 1";
  document.getElementById("btn-guided-launch-preview").disabled = true;
  document.getElementById("btn-guided-copy-prompt").disabled = true;
  document.getElementById("guided-chat-prompt").value = "";
  document.getElementById("guided-copy-status").textContent = "";
  document.getElementById("guided-context-results").replaceChildren();
  document.getElementById("btn-guided-context-copy").disabled = true;
  document.getElementById("guided-launch-summary").textContent =
    "Choose Check this project in step 1 to find AI apps for this folder.";
  document.getElementById("guided-persistent-scope").textContent =
    "NOT CHECKED";
  document.getElementById("guided-health-details").textContent =
    "Not checked for the current folder.";
  document
    .querySelectorAll(".guided-health-strip strong")
    .forEach((element) => {
      element.textContent = "NOT CHECKED";
    });
  setGuidedState("guided-client-state", "CHECK PROJECT", "waiting");
  resetGuidedLaunchPreview();
}

function resetGuidedLaunchPreview() {
  guidedPreviewRevision += 1;
  guidedLaunchPreview = null;
  guidedProgress.client = false;
  const command = document.getElementById("guided-launch-command");
  const confirmation = document.getElementById("guided-launch-confirmation");
  const ack = document.getElementById("guided-launch-ack");
  const launch = document.getElementById("btn-guided-launch");
  if (command) command.hidden = true;
  if (confirmation) confirmation.hidden = true;
  if (ack) ack.checked = false;
  if (launch) launch.disabled = true;
  updateGuidedReadyState();
}

async function previewGuidedClientLaunch() {
  resetGuidedLaunchPreview();
  const revision = guidedPreviewRevision;
  const repo = guidedRepository();
  const clientId = document.getElementById("guided-client-select")?.value;
  const summary = document.getElementById("guided-launch-summary");
  if (!repo || repo !== guidedConfirmedScope || !clientId) {
    if (summary)
      summary.textContent =
        "Check this project in step 1, then choose your AI app here.";
    return;
  }
  if (summary) summary.textContent = "Resolving exact executable and command…";
  try {
    const response = await fetch("/api/client-launch/preview", {
      method: "POST",
      headers: apiHeaders(),
      body: JSON.stringify({ repo_scope: repo, client_id: clientId }),
    });
    const preview = await response.json();
    if (
      revision !== guidedPreviewRevision ||
      repo !== guidedRepository() ||
      clientId !== document.getElementById("guided-client-select")?.value
    )
      return;
    if (!response.ok)
      throw new Error(preview.error || `HTTP ${response.status}`);
    if (!preview.available) {
      if (summary)
        summary.textContent = `Unavailable — ${preview.reason}. ${preview.installation_guidance}`;
      setGuidedState("guided-client-state", "UNAVAILABLE", "attention");
      return;
    }
    if (
      preview.repo_scope !== guidedConfirmedScope ||
      preview.client_id !== clientId
    )
      throw new Error(
        "The preview belongs to a different project or app. Check the project again.",
      );
    guidedLaunchPreview = preview;
    const command = document.getElementById("guided-launch-command");
    if (command) {
      command.textContent = JSON.stringify(
        {
          preview_id: preview.preview_id,
          client: preview.client_label,
          exact_repository: preview.repo_scope,
          executable: preview.resolved_executables,
          argv: preview.argv,
          display_command: preview.display_command,
          working_directory: preview.working_directory,
          configuration: preview.configuration,
          evidence_ladder: preview.evidence_ladder,
          build_package_provenance: preview.build_package_provenance,
          shell: preview.shell,
          environment_additions: preview.environment_additions,
          environment_removals: preview.environment_removals,
          process_observation_seconds: preview.process_observation_seconds,
        },
        null,
        2,
      );
      command.hidden = false;
    }
    const confirmation = document.getElementById("guided-launch-confirmation");
    if (confirmation) confirmation.hidden = false;
    if (summary)
      summary.textContent = `${preview.client_label} will open ${preview.repo_scope}. If that is correct, tick the confirmation below and choose Open AI app. Connection setup will still need checking inside the chat.`;
    setGuidedState("guided-client-state", "PREVIEW READY", "ready");
    signalRadar("preview", { clientId: preview.client_id });
  } catch (error) {
    if (revision !== guidedPreviewRevision) return;
    if (summary)
      summary.textContent = `Launch preview failed — ${error.message}`;
    setGuidedState("guided-client-state", "PREVIEW FAILED", "attention");
  }
}

async function launchGuidedClient() {
  if (
    !guidedLaunchPreview ||
    guidedLaunchPreview.repo_scope !== guidedConfirmedScope ||
    guidedRepository() !== guidedConfirmedScope ||
    !document.getElementById("guided-launch-ack")?.checked
  )
    return;
  const preview = guidedLaunchPreview;
  const revision = guidedPreviewRevision;
  document.getElementById("btn-guided-launch").disabled = true;
  const summary = document.getElementById("guided-launch-summary");
  try {
    const response = await fetch("/api/client-launch/launch", {
      method: "POST",
      headers: apiHeaders(),
      body: JSON.stringify({
        preview_id: preview.preview_id,
        confirmation: true,
      }),
    });
    const result = await response.json();
    if (revision !== guidedPreviewRevision) return;
    if (!response.ok)
      throw new Error(result.error || `HTTP ${response.status}`);
    if (summary)
      summary.textContent = `${result.message} Next: copy the connection-check message below and paste it into a new chat in that app.`;
    setGuidedState("guided-client-state", "OPENED · VERIFY", "attention");
    guidedProgress.client = true;
    const launch = document.getElementById("btn-guided-launch");
    if (launch) launch.disabled = true;
    updateGuidedReadyState();
    signalRadar("launch", { clientId: preview.client_id });
  } catch (error) {
    if (revision !== guidedPreviewRevision) return;
    if (summary) summary.textContent = `Client open failed — ${error.message}`;
    setGuidedState("guided-client-state", "OPEN FAILED", "attention");
  }
}

function visibleProjectMapEntries(entries) {
  const name = document
    .getElementById("project-map-name-filter")
    .value.trim()
    .toLocaleLowerCase();
  const kind = document.getElementById("project-map-kind-filter").value;
  const role = document.getElementById("project-map-role-filter").value;
  const quick = document.getElementById("project-map-quick-filter").value;
  const frontier = new Set(projectMapReport.active_frontier?.paths || []);
  const filtered = name || kind !== "all" || role !== "all" || quick !== "all";
  const included = new Set();
  for (const entry of entries) {
    if (
      filtered &&
      (!entry.path.toLocaleLowerCase().includes(name) ||
        (kind !== "all" && entry.kind !== kind) ||
        (role !== "all" && entry.role !== role) ||
        (quick === "frontier" && !frontier.has(entry.path)) ||
        (quick === "linked" &&
          (entry.incoming ?? 0) + (entry.outgoing ?? 0) < 8))
    )
      continue;
    included.add(entry.path);
    if (filtered) {
      const parts = entry.path.split("/");
      while (parts.length > 1) {
        parts.pop();
        included.add(parts.join("/"));
      }
      included.add(".");
    }
  }
  const hidden = new Set();
  for (const entry of entries) {
    if (
      !included.has(entry.path) ||
      (!filtered &&
        (hidden.has(entry.parent) || projectMapCollapsed.has(entry.parent)))
    ) {
      hidden.add(entry.path);
    }
  }
  return { hidden, filtered, hasMatches: included.size > 0 };
}

async function openWorkTreeFile(report, entry, view) {
  const repo = report.repo_scope;
  const summary = document.getElementById("project-map-summary");
  if (repo !== selectedActiveProject()) return;
  try {
    if (view === "dossier") {
      const library = window.AnisGuardRepositoryLibrary;
      if (!library) throw new Error("The Repository Library did not load.");
      const card = document.getElementById("card-repo-tools");
      if (!card?.classList.contains("open")) toggleCard("card-repo-tools");
      library.open();
      await library.refresh();
      if (repo !== selectedActiveProject()) return;
      const pathInput = document.getElementById(
        "repository-library-dossier-path",
      );
      if (pathInput) pathInput.value = entry.path;
      await library.dossier(entry.path, entry.source_sha256 || null);
      if (repo !== selectedActiveProject()) return;
      pathInput?.focus({ preventScroll: true });
      pathInput?.scrollIntoView({ block: "nearest" });
    } else if (entry.source_sha256) {
      await openProjectFlow(repo, false, {
        repo_scope: repo,
        path: entry.path,
        sha256: entry.source_sha256,
        line: 1,
        from_work_tree: true,
      });
    }
  } catch (error) {
    if (summary && repo === selectedActiveProject())
      summary.textContent = `Could not open ${entry.path} · ${error.message}`;
  }
}

function resetProjectMap(scope) {
  projectMapReport = null;
  projectMapCollapsed.clear();
  const tree = document.getElementById("project-map-tree");
  if (tree) {
    tree.hidden = true;
    tree.replaceChildren();
  }
  const values = {
    "project-map-scope": scope || "NOT SELECTED",
    "project-map-refreshed": "NEVER",
    "project-map-limits": "NOT LOADED",
    "project-map-graph": "NOT LOADED",
    "project-map-summary": scope
      ? "Refresh to read the selected project's file metadata."
      : "Select one exact repository first.",
  };
  Object.entries(values).forEach(([id, value]) => {
    const element = document.getElementById(id);
    if (element) element.textContent = value;
  });
  const status = document.getElementById("project-map-card-status");
  if (status) {
    status.textContent = "ON DEMAND";
    status.className = "feature-card-status status-neutral";
  }
  for (const id of ["btn-project-map-expand", "btn-project-map-collapse"]) {
    const button = document.getElementById(id);
    if (button) button.disabled = true;
  }
}

function renderProjectMap() {
  const tree = document.getElementById("project-map-tree");
  if (!tree || !projectMapReport) return;
  const focusedPath = tree.contains(document.activeElement)
    ? document.activeElement.closest(".project-map-row")?.dataset.path
    : undefined;
  let nextFocus;
  tree.replaceChildren();
  const entries = projectMapReport.entries;
  const { hidden, filtered, hasMatches } = visibleProjectMapEntries(entries);
  const directories = new Set(entries.map((entry) => entry.parent));
  if (!hasMatches) {
    const empty = document.createElement("p");
    const quick = document.getElementById("project-map-quick-filter").value;
    empty.textContent =
      quick === "frontier" &&
      projectMapReport.active_frontier?.state !== "latest_current_task_work_log"
        ? "This project has no readable active frontier."
        : "No scanned entries match these filters.";
    tree.append(empty);
  }
  entries
    .filter((entry) => !hidden.has(entry.path))
    .forEach((entry) => {
      const row = document.createElement("div");
      row.className = "project-map-row";
      row.dataset.path = entry.path;
      const path = document.createElement("div");
      path.className = "project-map-path";
      path.style.paddingLeft = `${Math.min(entry.depth, 12) * 14}px`;
      if (!filtered && directories.has(entry.path)) {
        const toggle = document.createElement("button");
        toggle.type = "button";
        toggle.className = "project-map-toggle";
        toggle.textContent = projectMapCollapsed.has(entry.path) ? "▸" : "▾";
        toggle.setAttribute(
          "aria-label",
          `${projectMapCollapsed.has(entry.path) ? "Expand" : "Collapse"} ${entry.path}`,
        );
        toggle.setAttribute(
          "aria-expanded",
          String(!projectMapCollapsed.has(entry.path)),
        );
        toggle.addEventListener("click", () => {
          if (projectMapCollapsed.has(entry.path))
            projectMapCollapsed.delete(entry.path);
          else projectMapCollapsed.add(entry.path);
          renderProjectMap();
        });
        toggle.addEventListener("keydown", (event) => {
          if (event.key === "ArrowLeft") projectMapCollapsed.add(entry.path);
          else if (event.key === "ArrowRight")
            projectMapCollapsed.delete(entry.path);
          else return;
          event.preventDefault();
          renderProjectMap();
        });
        path.append(toggle);
        if (entry.path === focusedPath) nextFocus = toggle;
      } else {
        const spacer = document.createElement("span");
        spacer.className = "project-map-toggle";
        spacer.textContent = "·";
        path.append(spacer);
      }
      const action = entry.source_sha256
        ? "source"
        : entry.dossier
          ? "dossier"
          : null;
      const label = document.createElement(action ? "button" : "span");
      label.textContent = entry.name;
      label.title = entry.path;
      if (action) {
        label.type = "button";
        label.className = "project-map-file-name";
        label.addEventListener("click", () =>
          openWorkTreeFile(projectMapReport, entry, action),
        );
        if (entry.path === focusedPath) nextFocus = label;
      } else if (entry.kind === "directory")
        label.className = "project-map-surface";
      path.append(label);
      const kind = document.createElement("span");
      kind.className = "project-map-meta";
      kind.textContent = entry.role
        ? `${entry.role} · ${entry.bytes.toLocaleString()} B · ${entry.lines == null ? "Lines unavailable" : `${entry.lines.toLocaleString()} lines`}`
        : `${entry.kind} · ${formatEvidenceState(entry.scan_state).toLowerCase()}`;
      if (entry.line_state) kind.title = formatEvidenceState(entry.line_state);
      const state = document.createElement("span");
      state.className = "project-map-meta";
      if (entry.kind === "file" && entry.scan_state === "observed") {
        state.textContent =
          entry.incoming == null
            ? "Graph links unavailable"
            : `${entry.incoming} in · ${entry.outgoing} out`;
        state.title =
          "Incoming and outgoing connections in the saved Source Graph";
      }
      const actions = document.createElement("div");
      actions.className = "project-map-actions";
      for (const [view, label, enabled] of [
        ["source", "Source Lens", Boolean(entry.source_sha256)],
        ["dossier", "Library Dossier", entry.dossier],
      ]) {
        if (!enabled) continue;
        const button = document.createElement("button");
        button.type = "button";
        button.textContent = label;
        button.setAttribute("aria-label", `Open ${entry.name} in ${label}`);
        button.addEventListener("click", () =>
          openWorkTreeFile(projectMapReport, entry, view),
        );
        actions.append(button);
      }
      row.append(path, kind, state, actions);
      tree.append(row);
    });
  tree.hidden = false;
  nextFocus?.focus({ preventScroll: true });
}

async function openProjectFlow(
  requestedRepo,
  standalone = false,
  proof = null,
  standaloneOptions = {},
) {
  await initializeActiveProject();
  const explicitRepo =
    typeof requestedRepo === "string" ? requestedRepo.trim() : "";
  const selectedRepo = selectedActiveProject();
  let repo = explicitRepo || selectedRepo;
  const revision = ++projectFlowOpenRevision;
  const launchStatus = document.getElementById("source-map-launch-status");
  if (launchStatus) launchStatus.hidden = true;
  try {
    if (!repo) {
      const response = await fetch("/api/identity");
      const identity = await response.json();
      if (
        !response.ok ||
        identity.product !== "anisguard" ||
        typeof identity.runtime_root !== "string" ||
        !identity.runtime_root.trim()
      )
        throw new Error("Choose one project folder before opening its map.");
      repo = identity.runtime_root;
    }
    if (standalone && !sourceMapToolLoader) {
      sourceMapToolLoader = Promise.all([
        ...["source-map-viewer.css", "source-map-tool.css"].map(
          (path) =>
            new Promise((resolve, reject) => {
              const link = document.createElement("link");
              link.rel = "stylesheet";
              link.href = `/${path}`;
              link.onload = resolve;
              link.onerror = () => {
                link.remove();
                reject(
                  new Error("The local Source Map styles could not be loaded."),
                );
              };
              document.head.append(link);
            }),
        ),
        new Promise((resolve, reject) => {
          if (window.AnisGuardSourceMap) return resolve();
          const script = document.createElement("script");
          script.src = "/vendor/gitdiagram/source-map-viewer.js";
          script.onload = () =>
            window.AnisGuardSourceMap
              ? resolve()
              : reject(
                  new Error("The standalone Source Map did not initialise."),
                );
          script.onerror = () => {
            script.remove();
            reject(new Error("The local Source Map tool could not be loaded."));
          };
          document.head.append(script);
        }),
      ]).catch((error) => {
        sourceMapToolLoader = null;
        throw error;
      });
    }
    if (!standalone && !window.AnisGuardFlowMap && !projectFlowLoader) {
      projectFlowLoader = new Promise((resolve, reject) => {
        const script = document.createElement("script");
        script.src = "/project-flow.js";
        script.onload = () => {
          if (window.AnisGuardFlowMap) resolve();
          else {
            projectFlowLoader = null;
            reject(new Error("The flow viewer did not initialise."));
          }
        };
        script.onerror = () => {
          projectFlowLoader = null;
          script.remove();
          reject(new Error("The local flow viewer could not be loaded."));
        };
        document.head.append(script);
      });
    }
    if (standalone) await sourceMapToolLoader;
    else if (projectFlowLoader) await projectFlowLoader;
    if (revision !== projectFlowOpenRevision) return;
    if (!explicitRepo && selectedActiveProject() !== selectedRepo) return;
    if (standalone) {
      window.AnisGuardFlowMap?.close();
      await window.AnisGuardSourceMap.open(repo, {
        openExplorer: () => openProjectFlow(repo),
        ...standaloneOptions,
      });
    } else {
      if (proof) await window.AnisGuardFlowMap.openSource(proof);
      else await window.AnisGuardFlowMap.open(repo);
    }
  } catch (error) {
    if (proof) throw error;
    if (revision === projectFlowOpenRevision && launchStatus) {
      launchStatus.textContent = `Source Map could not open — ${error.message}`;
      launchStatus.hidden = false;
    }
  }
}

async function refreshProjectMap() {
  await initializeActiveProject();
  const repo = selectedActiveProject();
  const summary = document.getElementById("project-map-summary");
  if (!repo) {
    if (summary) summary.textContent = "Select one exact repository first.";
    return;
  }
  resetProjectMap(repo);
  if (summary)
    summary.textContent = "Reading project files and saved Source Graph links…";
  const read = beginProjectRead("project-map", repo);
  const showIgnored = document.getElementById(
    "project-map-show-ignored",
  )?.checked;
  try {
    const response = await fetch(
      `/api/work-tree?dir=${encodeURIComponent(repo)}&show_ignored=${showIgnored ? "true" : "false"}`,
      { signal: read.controller.signal },
    );
    const report = await response.json();
    if (!read.current()) return;
    if (!response.ok)
      throw new Error(report.error || `HTTP ${response.status}`);
    if (report.repo_scope !== repo)
      throw new Error("Project map returned another project.");
    projectMapReport = report;
    projectMapCollapsed.clear();
    for (const entry of report.entries) {
      if (entry.kind === "directory" && entry.depth > 0)
        projectMapCollapsed.add(entry.path);
    }
    renderProjectMap();
    const values = {
      "project-map-scope": report.repo_scope,
      "project-map-refreshed": report.generated_at,
      "project-map-limits": `${report.scanned_entries}/${report.maximum_entries} entries · depth ${report.maximum_depth} · ${report.maximum_line_probe_bytes / 1048576} MiB line budget`,
      "project-map-graph": formatEvidenceState(report.source_graph_state),
    };
    Object.entries(values).forEach(([id, value]) => {
      const element = document.getElementById(id);
      if (element) element.textContent = value;
    });
    if (summary)
      summary.textContent = `${report.entries.length} entries shown · ${report.truncated ? formatEvidenceState(report.truncation_reason) : "Scan complete"} · Links and special files skipped. Line counts use bounded reads.`;
    const status = document.getElementById("project-map-card-status");
    if (status) {
      const fileCount = Array.isArray(report.entries)
        ? report.entries.filter((entry) => entry.kind === "file").length
        : 0;
      status.textContent = report.truncated
        ? `LOADED · ${fileCount} FILES (BOUNDED)`
        : `LOADED · ${fileCount} FILES`;
      status.className = `feature-card-status ${report.truncated ? "status-warning" : "status-active"}`;
    }
    for (const id of ["btn-project-map-expand", "btn-project-map-collapse"]) {
      const button = document.getElementById(id);
      if (button) button.disabled = false;
    }
  } catch (error) {
    if (!read.current() || error.name === "AbortError") return;
    if (summary)
      summary.textContent = `Visual Work Tree unavailable · ${error.message}`;
    const status = document.getElementById("project-map-card-status");
    if (status) {
      status.textContent = "UNAVAILABLE";
      status.className = "feature-card-status status-backend";
    }
  }
}

function workflowProfileForDepth(value) {
  if (!workflowContract) return null;
  return workflowContract.profiles.find(
    (profile) =>
      Number(profile.range_min) <= Number(value) &&
      Number(value) <= Number(profile.range_max),
  );
}

function formatEvidenceState(value) {
  if (value === null || value === undefined) return "NOT REPORTED";
  return String(value).replaceAll("_", " ").toUpperCase();
}

function workflowPreferenceFromUI() {
  const depthInput = document.getElementById("slider-workflow-depth");
  if (!depthInput || !workflowContract) return null;
  const overrides = {};
  workflowOverrideIds.forEach((controlId) => {
    const input = document.querySelector(
      `[data-workflow-control="${controlId}"]`,
    );
    if (!input) return;
    overrides[controlId] =
      input.dataset.workflowType === "integer"
        ? Number.parseInt(input.value, 10)
        : input.value;
  });
  return {
    schema_version: Number(workflowContract.schema_version || 1),
    depth: Number.parseInt(depthInput.value, 10),
    overrides,
  };
}

function setWorkflowOverrideValue(controlId, value) {
  const input = document.querySelector(
    `[data-workflow-control="${controlId}"]`,
  );
  const toggle = document.querySelector(
    `[data-workflow-override="${controlId}"]`,
  );
  if (!input || !toggle) return;
  toggle.checked = true;
  input.disabled = false;
  input.value = value;
  workflowOverrideIds.add(controlId);
  saveFeatureConfig();
  saveWorkflowPreferenceOnly();
}

function updateWorkflowDisplay() {
  if (!workflowContract) return;
  const depthInput = document.getElementById("slider-workflow-depth");
  const profile = workflowProfileForDepth(depthInput?.value);
  if (!depthInput || !profile) return;
  const display = document.getElementById("workflow-depth-display");
  if (display)
    display.textContent = `${depthInput.value}% · ${profile.label.toUpperCase()}`;
  depthInput.setAttribute(
    "aria-valuetext",
    `${depthInput.value} percent, ${profile.label} profile`,
  );
  const intent = document.getElementById("workflow-profile-intent");
  if (intent) intent.textContent = profile.intent;
  const recommendation = document.getElementById(
    "workflow-evidence-recommendation",
  );
  if (recommendation)
    recommendation.textContent = `${profile.recommended_evidence_percent}%`;
  document.querySelectorAll(".workflow-preset-button").forEach((button) => {
    const active = button.dataset.profileId === profile.id;
    button.classList.toggle("active", active);
    button.setAttribute("aria-pressed", String(active));
  });
  const shortcut = document.getElementById("cb-reasoning");
  if (shortcut) shortcut.checked = Number(depthInput.value) >= 60;

  workflowContract.controls.forEach((control) => {
    if (workflowOverrideIds.has(control.id)) return;
    const input = document.querySelector(
      `[data-workflow-control="${control.id}"]`,
    );
    if (input && profile.settings[control.id] !== undefined)
      input.value = profile.settings[control.id];
  });
  const checkpointIntervalControl = document.querySelector(
    '[data-workflow-control="checkpoint_interval"]',
  );
  const hookBudgetControl = document.getElementById("hook-loop-cap");
  if (checkpointIntervalControl && hookBudgetControl)
    hookBudgetControl.value = checkpointIntervalControl.value;
}

function workflowEnforcementDisplay(control) {
  const cls = String(control?.enforcement_class || "");
  if (cls === "native_and_instruction") {
    return {
      label: "Engine (immediate)",
      tier: "engine-immediate",
      detail:
        "Enforced directly by the local gem-core engine on the next query and included in agent instructions.",
    };
  }
  if (cls === "native_process_environment") {
    return {
      label: "Engine (restart required)",
      tier: "engine-restart",
      detail:
        "Enforced at the native gem-core process boundary; changing off / read_only / learn requires restarting your AI app's MCP server.",
    };
  }
  if (cls === "checkpoint_hook") {
    return {
      label: "AI guidance (checkpoint hook)",
      tier: "guidance",
      detail:
        "Sets the soft PostInvocation checkpoint reminder interval when the Antigravity Owner-Control Hook is installed.",
    };
  }
  return {
    label: "AI guidance",
    tier: "guidance",
    detail:
      "Advisory workflow rule written into your project instructions to guide the AI's thoroughness; does not expand permissions.",
  };
}

function renderWorkflowAdvancedControls(preference) {
  const container = document.getElementById("workflow-advanced-controls");
  if (!container || !workflowContract) return;
  container.replaceChildren();
  workflowOverrideIds.clear();
  Object.keys(preference?.overrides || {}).forEach((id) =>
    workflowOverrideIds.add(id),
  );

  workflowContract.controls.forEach((control) => {
    const row = document.createElement("div");
    row.className = "workflow-advanced-control";
    const enforcement = workflowEnforcementDisplay(control);
    const helpKey = `Workflow Override: ${control.label}`;
    const bounds =
      control.type === "integer"
        ? ` Range: ${control.minimum}–${control.maximum}.`
        : Array.isArray(control.values)
          ? ` Options: ${control.values.join(", ")}.`
          : "";
    infoDescriptions[helpKey] =
      `${control.description || control.label} [${enforcement.label}] ${enforcement.detail}${bounds} Leave 'Custom override' unchecked to follow the main slider preset automatically.`;

    const label = document.createElement("label");
    label.textContent = control.label;
    const helpIcon = document.createElement("span");
    helpIcon.className = "info-icon";
    helpIcon.dataset.help = helpKey;
    helpIcon.tabIndex = 0;
    helpIcon.textContent = "?";
    label.append(" ", helpIcon);

    const evidence = document.createElement("small");
    evidence.id = `workflow-control-evidence-${control.id}`;
    evidence.className = "workflow-enforcement-tag";
    evidence.dataset.enforcementTier = enforcement.tier;
    evidence.textContent = enforcement.label;
    evidence.title = `${control.enforcement_class} · ${control.enforcement_status}`;
    label.append(document.createElement("br"), evidence);

    const inputGroup = document.createElement("div");
    inputGroup.className = "workflow-control-input";
    const overrideLabel = document.createElement("label");
    overrideLabel.className = "workflow-override-toggle";
    const overrideToggle = document.createElement("input");
    overrideToggle.type = "checkbox";
    overrideToggle.id = `workflow-override-${control.id}`;
    overrideToggle.dataset.workflowOverride = control.id;
    overrideToggle.setAttribute("aria-label", `Override ${control.label}`);
    overrideLabel.htmlFor = overrideToggle.id;
    overrideToggle.checked = workflowOverrideIds.has(control.id);
    overrideLabel.append(overrideToggle, " Custom override");

    const input = document.createElement(
      control.type === "integer" ? "input" : "select",
    );
    input.dataset.workflowControl = control.id;
    input.dataset.workflowType = control.type;
    input.id = `workflow-control-${control.id}`;
    input.setAttribute("aria-describedby", evidence.id);
    label.htmlFor = input.id;
    input.disabled = !overrideToggle.checked;
    if (control.type === "integer") {
      input.type = "number";
      input.min = control.minimum;
      input.max = control.maximum;
    } else {
      control.values.forEach((value) => {
        const option = document.createElement("option");
        option.value = value;
        option.textContent = String(value).replaceAll("_", " ");
        input.append(option);
      });
    }
    const activeProfile = workflowProfileForDepth(preference.depth);
    input.value =
      preference.overrides?.[control.id] ??
      activeProfile?.settings?.[control.id] ??
      "";

    overrideToggle.addEventListener("change", () => {
      input.disabled = !overrideToggle.checked;
      if (overrideToggle.checked) workflowOverrideIds.add(control.id);
      else workflowOverrideIds.delete(control.id);
      updateWorkflowDisplay();
      saveFeatureConfig();
      saveWorkflowPreferenceOnly();
    });
    input.addEventListener("change", () => {
      if (!overrideToggle.checked) return;
      saveFeatureConfig();
      saveWorkflowPreferenceOnly();
    });
    inputGroup.append(overrideLabel, input);
    row.append(label, inputGroup);
    container.append(row);
    window.wireAnisGuardHelpIcons?.(row);
  });

  const planned = document.getElementById("workflow-planned-controls");
  if (planned) {
    const labels = (workflowContract.planned_controls || []).map(
      (control) => control.label || control.id,
    );
    planned.textContent = labels.length
      ? `Unavailable roadmap controls (disabled, not simulated): ${labels.join(
          ", ",
        )}.`
      : "";
  }
}

function renderEvidencePacketContract() {
  const packet = workflowContract?.evidence_packet;
  if (!packet?.profiles?.length) return;
  const descriptions = packet.profiles.map(
    (profile) =>
      `${profile.label} (${profile.range_min}–${profile.range_max}%) ` +
      `${Number(profile.max_bytes).toLocaleString()} bytes / ` +
      `${profile.max_candidates} candidates / ${profile.max_files} files / ` +
      `${profile.max_lines} lines`,
  );
  infoDescriptions["Local Evidence Packet Budget"] =
    "Limit the amount of project evidence. Ranking chooses relevance; this slider limits size. Pinned uses the selected packet band. Auto uses it as your ceiling, starts from provisional query structure, and expands only for a stated missing-information request within that ceiling. Neither mode certifies that evidence is sufficient. Query selection is shown by the AI retrieval receipt; this panel shows saved choices and project readback. A blank continuity budget retains the legacy minimum of the evidence band and sampler cap. An explicit continuity budget is independent. Very small budgets may leave no room for required provenance; a bounded sample can then be unavailable. Set choices, check the save message, then review Deploy Shield to apply them to your project. Limits: " +
    `${descriptions.join("; ")}. The outer MCP envelope adds ` +
    `${Number(packet.outer_envelope_allowance_bytes).toLocaleString()} bytes. ` +
    "These numerical limits remain provisional pending real-task calibration. " +
    "It does not control workflow exploration, hidden reasoning, chat history, " +
    "provider caches, permissions, or billing.";
  const summary = document.getElementById("evidence-contract-summary");
  if (summary) {
    summary.textContent = `Generated limits: ${descriptions.join("; ")}. Outer envelope allowance: ${Number(
      packet.outer_envelope_allowance_bytes,
    ).toLocaleString()} bytes.`;
  }
  const slider = document.getElementById("slider-context");
  slider?.dispatchEvent(new Event("input"));
  renderEvidencePreferenceControls();
}

let settingsStateRevision = 0;
let settingsStateController;

function settingsStateTarget() {
  return selectedActiveProject();
}

let liveSettingsScope = "";
let liveSettingsEnabled = false;
let liveSettingsGeneration = 0;
let liveSettingsReadRevision = 0;
let liveSettingsRequested = {};
let liveSettingsReport = null;
let pendingLiveSettingsReverse = null;

function liveSettingsTarget() {
  return selectedActiveProject();
}

function liveSettingsCurrent(binding) {
  return (
    binding &&
    liveSettingsEnabled &&
    binding.scope === liveSettingsScope &&
    binding.scope === liveSettingsTarget() &&
    binding.generation === liveSettingsGeneration
  );
}

function liveSettingsBinding() {
  return liveSettingsEnabled
    ? { scope: liveSettingsScope, generation: liveSettingsGeneration }
    : null;
}

function setLiveSettingsStatus(message) {
  const status = document.getElementById("live-settings-status");
  if (status) status.textContent = message;
}

function liveSettingsOption(label, value) {
  const option = document.createElement("option");
  option.textContent = label;
  option.value = value;
  return option;
}

function syncLiveSettingsSelection() {
  const target = liveSettingsTarget();
  if (target !== liveSettingsScope) {
    liveSettingsGeneration++;
    liveSettingsReadRevision++;
    liveSettingsScope = target;
    liveSettingsEnabled = false;
    liveSettingsRequested = {};
    liveSettingsReport = null;
    pendingLiveSettingsReverse = null;
    document.getElementById("live-settings-rows")?.replaceChildren();
    const consumerSelect = document.getElementById(
      "live-settings-consumer-select",
    );
    if (consumerSelect)
      consumerSelect.replaceChildren(
        liveSettingsOption("Select a consumer acknowledgement", ""),
      );
    const consumers = document.getElementById("live-settings-consumers");
    if (consumers) consumers.textContent = "";
    const receiptSelect = document.getElementById(
      "live-settings-receipt-select",
    );
    if (receiptSelect)
      receiptSelect.replaceChildren(
        liveSettingsOption("No applied receipt found", ""),
      );
    const previewReverse = document.getElementById(
      "btn-preview-live-settings-reverse",
    );
    if (previewReverse) previewReverse.disabled = true;
    const reverseButton = document.getElementById("btn-reverse-live-settings");
    if (reverseButton) reverseButton.disabled = true;
    const recoveryCoverage = document.getElementById(
      "live-settings-recovery-coverage",
    );
    if (recoveryCoverage)
      recoveryCoverage.textContent = "Receipt coverage has not been inspected.";
    setLiveSettingsStatus(
      "Off. Saving choices keeps them in the starting template.",
    );
  }
  const toggle = document.getElementById("live-settings-enabled");
  if (toggle) {
    toggle.checked = liveSettingsEnabled;
    toggle.disabled = !target;
  }
  const scope = document.getElementById("live-settings-scope");
  if (scope)
    scope.textContent = target
      ? `Applies only to ${target}`
      : "Choose an active project to enable live apply.";
}

async function liveSettingsRequest(url, body) {
  const response = await fetch(url, {
    method: "POST",
    headers: apiHeaders(),
    body: JSON.stringify(body),
  });
  const report = await response.json();
  if (!response.ok || report.success !== true)
    throw new Error(report.error || `HTTP ${response.status}`);
  return report;
}

async function applySavedLiveSettings(binding) {
  if (!liveSettingsCurrent(binding))
    return {
      state: "selection_changed_before_apply",
      repo_scope: binding.scope,
    };
  let applyDispatched = false;
  setLiveSettingsStatus("Previewing saved choices for this project…");
  try {
    const report = await liveSettingsRequest("/api/live-settings/preview", {
      dir: binding.scope,
      use_saved: true,
    });
    if (!liveSettingsCurrent(binding))
      return {
        state: "selection_changed_before_apply",
        repo_scope: binding.scope,
      };
    const preview = report.preview || report;
    if (
      preview.repo_scope !== binding.scope ||
      typeof preview.preview_id !== "string" ||
      !preview.preview_id
    )
      throw new Error("Preview did not confirm this exact project.");
    liveSettingsRequested = preview.patch || preview.requested || {};
    setLiveSettingsStatus("Applying the verified project preview…");
    applyDispatched = true;
    const applied = await liveSettingsRequest("/api/live-settings/apply", {
      dir: binding.scope,
      preview,
      preview_id: preview.preview_id,
    });
    if (applied.repo_scope !== binding.scope)
      throw new Error("Apply did not confirm this exact project.");
    const current = liveSettingsCurrent(binding);
    if (current) {
      setLiveSettingsStatus(
        `Project .agents/shield_config.json updated for ${binding.scope}. Managed instructions, checkpoint hooks, client startup bindings, and processes were not changed. Review required bindings and verify a fresh client before claiming loading or actual use.`,
      );
      void loadWorkflowContract({ preserveControls: true });
      void loadSettingsState();
      void loadLiveSettings();
    }
    return {
      state: current ? "applied" : "applied_selection_changed",
      repo_scope: binding.scope,
    };
  } catch (error) {
    if (liveSettingsCurrent(binding))
      setLiveSettingsStatus(
        `Live apply was not confirmed: ${error.message}. Saved choices remain in the starting template. Refresh to inspect the project; toggle off and on to retry.`,
      );
    return {
      state:
        applyDispatched && !liveSettingsCurrent(binding)
          ? "unknown_after_selection_changed"
          : "failed",
      error: error.message,
      repo_scope: binding.scope,
    };
  }
}

function liveSettingsSavedMessage(result, name) {
  if (result?.state === "applied")
    return `${name} saved. Eligible settings were written to this project's .agents/shield_config.json. Managed instructions, checkpoint hooks, client startup bindings, and running processes were not changed; loading and actual use remain unverified.`;
  if (result?.state === "applied_selection_changed")
    return `${name} saved. Eligible settings were written to ${result.repo_scope}/.agents/shield_config.json. The selection changed while the request was in flight; the newly selected project was not targeted. Client loading and actual use remain unverified.`;
  if (result?.state === "unknown_after_selection_changed")
    return `${name} saved in the starting template, but the apply result for ${result.repo_scope} was not confirmed after the project selection changed. Refresh that exact project before retrying; no other project was targeted.`;
  if (result?.state === "selection_changed_before_apply")
    return `${name} saved in the starting template only. The project selection changed before apply began, so no project file was changed.`;
  if (result?.state === "failed")
    return `${name} saved in the starting template. The project .agents/shield_config.json write was not confirmed: ${result.error}.`;
  return `${name} saved in the starting template only. Saved your starting choices only. No project, editor profile, Antigravity profile, scheduler, or running process was changed. Managed instructions, checkpoint hooks, and startup bindings were also unchanged. Next for project settings: scan the project folder and enable Live apply to write eligible choices only to its .agents/shield_config.json.`;
}

async function setLiveSettingsEnabled() {
  const toggle = document.getElementById("live-settings-enabled");
  const wanted = toggle?.checked;
  syncLiveSettingsSelection();
  // The checked value comes from this explicit click, never stored preferences.
  liveSettingsGeneration++;
  liveSettingsEnabled = Boolean(wanted && liveSettingsScope);
  if (toggle) toggle.checked = liveSettingsEnabled;
  if (!liveSettingsEnabled) {
    if (toggle) toggle.checked = false;
    setLiveSettingsStatus(
      "Off. Future saves update the starting template only.",
    );
    return;
  }
  const binding = liveSettingsBinding();
  setLiveSettingsStatus("Waiting for earlier saves before applying choices…");
  const pending = preferenceSaveQueue.then(() =>
    applySavedLiveSettings(binding),
  );
  preferenceSaveQueue = pending.catch((error) => {
    console.warn("Live-settings queue step failed before next save:", error);
  });
  await pending;
  document.dispatchEvent(new Event("anisguard:settings-changed"));
}

async function loadLiveSettings() {
  syncLiveSettingsSelection();
  const target = liveSettingsTarget();
  if (!target) return;
  const revision = ++liveSettingsReadRevision;
  try {
    const response = await fetch(
      `/api/live-settings?dir=${encodeURIComponent(target)}`,
    );
    const report = await response.json();
    if (
      revision !== liveSettingsReadRevision ||
      target !== liveSettingsTarget()
    )
      return;
    if (!response.ok || report.success !== true || report.repo_scope !== target)
      throw new Error(report.error || "Live settings readback is unavailable.");
    liveSettingsReport = report;
    renderLiveSettings(report, true);
  } catch (error) {
    if (
      revision === liveSettingsReadRevision &&
      target === liveSettingsTarget()
    )
      setLiveSettingsStatus(`Live settings readback failed: ${error.message}`);
  }
}

function liveSettingsReverseCurrent(binding, receiptId) {
  return (
    binding &&
    binding.scope === liveSettingsTarget() &&
    binding.generation === liveSettingsGeneration &&
    document.getElementById("live-settings-receipt-select")?.value === receiptId
  );
}

async function previewLiveSettingsReverse() {
  syncLiveSettingsSelection();
  const scope = liveSettingsTarget();
  const receiptId = document.getElementById(
    "live-settings-receipt-select",
  )?.value;
  if (!scope || !receiptId) return;
  const binding = { scope, generation: liveSettingsGeneration };
  pendingLiveSettingsReverse = null;
  const reverseButton = document.getElementById("btn-reverse-live-settings");
  if (reverseButton) reverseButton.disabled = true;
  setLiveSettingsStatus(`Reviewing receipt ${receiptId} for ${scope}…`);
  try {
    const preview = await liveSettingsRequest(
      "/api/live-settings/reverse-preview",
      { dir: scope, receipt_id: receiptId },
    );
    if (!liveSettingsReverseCurrent(binding, receiptId)) return;
    const expectedPath = `${scope}/.agents/shield_config.json`;
    if (
      preview.repo_scope !== scope ||
      preview.receipt_id !== receiptId ||
      preview.paths?.length !== 1 ||
      preview.paths[0] !== expectedPath ||
      typeof preview.preview_id !== "string"
    )
      throw new Error(
        "Reverse preview did not confirm this exact project receipt.",
      );
    pendingLiveSettingsReverse = { binding, receiptId, preview };
    const reverseButton = document.getElementById("btn-reverse-live-settings");
    if (reverseButton) reverseButton.disabled = false;
    setLiveSettingsStatus(
      `Preview ready for receipt ${receiptId}. It restores only ${expectedPath} and will refuse if that file changed after apply. Confirm RESTORE THIS RECEIPT to continue.`,
    );
  } catch (error) {
    if (liveSettingsReverseCurrent(binding, receiptId))
      setLiveSettingsStatus(`Restore preview refused: ${error.message}`);
  }
}

async function reverseLiveSettingsReceipt() {
  const pending = pendingLiveSettingsReverse;
  if (
    !pending ||
    !liveSettingsReverseCurrent(pending.binding, pending.receiptId)
  ) {
    setLiveSettingsStatus("Choose and preview one applied receipt first.");
    return;
  }
  const path = `${pending.binding.scope}/.agents/shield_config.json`;
  if (
    !window.confirm(
      `Restore the prior bytes for ${path} from receipt ${pending.receiptId}? The restore applies only if the file still matches the reviewed applied state.`,
    )
  )
    return;
  setLiveSettingsStatus(`Restoring receipt ${pending.receiptId}…`);
  try {
    const result = await liveSettingsRequest("/api/live-settings/reverse", {
      dir: pending.binding.scope,
      preview: pending.preview,
      preview_id: pending.preview.preview_id,
    });
    if (!liveSettingsReverseCurrent(pending.binding, pending.receiptId)) return;
    if (
      result.repo_scope !== pending.binding.scope ||
      result.receipt_id !== pending.receiptId ||
      result.reversed !== true
    )
      throw new Error(
        "Restore did not confirm this exact receipt and project.",
      );
    pendingLiveSettingsReverse = null;
    setLiveSettingsStatus(
      `Receipt ${result.receipt_id} reversed and verified for this project. Other projects and running clients were not changed.`,
    );
    await loadLiveSettings();
  } catch (error) {
    if (liveSettingsReverseCurrent(pending.binding, pending.receiptId))
      setLiveSettingsStatus(`Restore refused: ${error.message}`);
  }
}

function liveSettingsOperationState(client) {
  if (typeof client?.operation_state === "string" && client.operation_state)
    return client.operation_state;
  if (client?.operation_success === true) return "succeeded";
  if (client?.operation_success === false) return "failed";
  return "unknown";
}

function liveSettingsProcessObservation(client) {
  if (client?.process_observation === "pid_exists_unverified")
    return `PID ${client.pid ?? "unreported"} present; identity unverified`;
  if (client?.process_observation === "pid_not_observed")
    return `PID ${client.pid ?? "unreported"} not observed`;
  if (client?.process_observation === "unavailable")
    return "process state unavailable";
  if (client?.process_alive === true)
    return `PID ${client.pid ?? "unreported"} present; identity unverified`;
  if (client?.process_alive === false)
    return `PID ${client.pid ?? "unreported"} not observed`;
  return "process state unverified";
}

function isDiagnosticConsumerClient(client) {
  return (
    client?.client_name === "anisguard-ui" ||
    client?.client_name === "anisguard-live-pulse"
  );
}

function liveSettingsAckReason(client) {
  if (!client) return "select a consumer acknowledgement";
  if (isDiagnosticConsumerClient(client))
    return "diagnostic UI inspection is not a consuming operation";
  if (liveSettingsOperationState(client) !== "succeeded")
    return "operation success was not confirmed";
  const sourceState = client.source_state || client.configuration_state;
  if (sourceState === "superseded")
    return "acknowledgement uses superseded project settings";
  if (sourceState !== "current")
    return "project configuration source identity is unverified";
  const currentHash = liveSettingsReport?.saved?.project?.source_hash;
  if (
    typeof currentHash !== "string" ||
    !currentHash ||
    client.source_hash !== currentHash
  )
    return "project configuration identity is missing or does not match";
  if (client.config_valid !== true)
    return "consumer did not confirm valid configuration";
  if (
    !client.effective ||
    typeof client.effective !== "object" ||
    Array.isArray(client.effective)
  )
    return "effective settings were not reported";
  return "";
}

function renderLiveSettings(report, resetSelection = false) {
  const table = document.getElementById("live-settings-rows");
  if (!table) return;
  const consumerSelect = document.getElementById(
    "live-settings-consumer-select",
  );
  if (consumerSelect) {
    const selectedValue = resetSelection ? "" : consumerSelect.value;
    consumerSelect.replaceChildren(
      liveSettingsOption("Select a consumer acknowledgement", ""),
    );
    const clients = Array.isArray(report.clients) ? report.clients : [];
    clients.forEach((client, index) => {
      const name = client.consumer || client.client_name || "native consumer";
      const operation = client.operation || "operation unreported";
      const identity = client.session_id
        ? `session ${client.session_id}`
        : client.pid
          ? `process ${client.pid}`
          : "session unreported";
      const process = liveSettingsProcessObservation(client);
      const source =
        client.source_state ||
        client.configuration_state ||
        "source unverified";
      const result = liveSettingsOperationState(client);
      const option = liveSettingsOption(
        `${name} · ${identity} · ${operation} · ${process} · source ${source} · operation ${result}`,
        String(index),
      );
      consumerSelect.append(option);
    });
    if (
      [...consumerSelect.options].some((item) => item.value === selectedValue)
    )
      consumerSelect.value = selectedValue;
  }
  const receiptSelect = document.getElementById("live-settings-receipt-select");
  if (receiptSelect) {
    const selectedReceipt = resetSelection ? "" : receiptSelect.value;
    const receiptIds = report.recovery_receipts?.receipt_ids || [];
    receiptSelect.replaceChildren(
      liveSettingsOption(
        receiptIds.length
          ? "Select one applied receipt"
          : "No applied receipt found",
        "",
      ),
      ...receiptIds.map((id) => liveSettingsOption(id, id)),
    );
    if (receiptIds.includes(selectedReceipt))
      receiptSelect.value = selectedReceipt;
    receiptSelect.disabled = receiptIds.length === 0;
    const previewButton = document.getElementById(
      "btn-preview-live-settings-reverse",
    );
    if (previewButton) previewButton.disabled = receiptIds.length === 0;
    const reverseButton = document.getElementById("btn-reverse-live-settings");
    if (reverseButton) reverseButton.disabled = !pendingLiveSettingsReverse;
  }
  const recoveryCoverage = document.getElementById(
    "live-settings-recovery-coverage",
  );
  if (recoveryCoverage) {
    const recovery = report.recovery_receipts || {};
    const receiptCount = Array.isArray(recovery.receipt_ids)
      ? recovery.receipt_ids.length
      : 0;
    const failures = Array.isArray(recovery.failures) ? recovery.failures : [];
    recoveryCoverage.textContent =
      recovery.available === false
        ? `Applied receipt inspection unavailable${failures.length ? `: ${failures.map((item) => item.error || item.state || "inspection failed").join("; ")}` : "."}`
        : `${receiptCount} reversible applied receipt(s) found${recovery.omitted ? "; additional receipts omitted by the inspection bound" : ""}${failures.length ? `; ${failures.length} receipt inspection failure(s)` : ""}. Restore preview checks the exact project file and refuses later changes.`;
  }
  table.replaceChildren();
  const requested =
    report.requested?.values ||
    (Object.keys(liveSettingsRequested).length
      ? liveSettingsRequested
      : report.saved?.template) ||
    {};
  const saved = report.saved?.project?.values || {};
  const clients = Array.isArray(report.clients) ? report.clients : [];
  const selectedIndex = consumerSelect?.value;
  const selected =
    selectedIndex !== undefined && selectedIndex !== ""
      ? clients[Number(selectedIndex)]
      : null;
  const reason = liveSettingsAckReason(selected);
  const acknowledged = reason ? {} : selected.effective;
  const timing = report.timing || {};
  const keys = new Set([
    ...Object.keys(saved),
    ...Object.keys(requested),
    ...Object.keys(acknowledged),
  ]);
  for (const key of keys) {
    const row = document.createElement("tr");
    row.dataset.liveSetting = key;
    const activation = timing.reconnect_required?.includes(key)
      ? "project config only; startup binding unchanged; fresh process verification required"
      : timing.next_turn_guidance?.includes(key)
        ? "next turn guidance / host adoption unverified"
        : timing.next_request?.includes(key)
          ? "next request"
          : "not reported";
    for (const value of [
      key.replaceAll("_", " "),
      requested[key] ?? "No pending request",
      saved[key] ?? "Not written",
      acknowledged[key] ??
        (selected && !reason
          ? "Not reported by selected consumer"
          : reason
            ? `Not applicable: ${reason}`
            : "Select a consumer"),
      activation,
    ]) {
      const cell = document.createElement("td");
      cell.textContent = String(value);
      row.append(cell);
    }
    table.append(row);
  }
  const consumers = document.getElementById("live-settings-consumers");
  if (consumers) {
    if (!selected) {
      consumers.textContent = clients.length
        ? `${clients.length} project acknowledgement(s) available. Select one to inspect. Host loading and behavior acceptance remain unverified.`
        : "No recent project consumer acknowledgement. Host loading and behavior acceptance remain unverified.";
    } else {
      const name =
        selected.consumer || selected.client_name || "native consumer";
      const operation = selected.operation || "operation unreported";
      const identity = selected.session_id
        ? `session ${selected.session_id}`
        : selected.pid
          ? `process ${selected.pid}`
          : "session unreported";
      const process = liveSettingsProcessObservation(selected);
      const operationState = liveSettingsOperationState(selected);
      const result =
        operationState === "succeeded"
          ? "operation succeeded"
          : operationState === "failed"
            ? "operation failed"
            : "operation result unverified";
      const source =
        selected.source_state ||
        selected.configuration_state ||
        "configuration identity unverified";
      consumers.textContent = `Selected ${name}, ${identity}, ${operation}, ${process}, source ${source}, ${result}, configuration ${selected.config_valid === true ? "valid" : selected.config_valid === false ? "invalid" : "unverified"}. ${reason ? `Effective values unavailable: ${reason}.` : "Effective values shown for this acknowledgement."} Host loading and behavior acceptance remain unverified.`;
    }
    const diagnostics = clients.filter((client) =>
      isDiagnosticConsumerClient(client),
    ).length;
    const pidNotObserved = clients.filter(
      (client) =>
        client.process_observation === "pid_not_observed" ||
        (client.process_observation === undefined &&
          client.process_alive === false),
    ).length;
    const stale = clients.filter(
      (client) =>
        (client.source_state || client.configuration_state) === "superseded",
    ).length;
    const failed = clients.filter(
      (client) => liveSettingsOperationState(client) === "failed",
    ).length;
    const unverifiedOrNonconsuming = clients.filter(
      (client) => liveSettingsAckReason(client) !== "",
    ).length;
    if (clients.length)
      consumers.textContent += ` Receipt types: ${diagnostics} diagnostic, ${pidNotObserved} PID not observed, ${stale} superseded, ${failed} failed, ${unverifiedOrNonconsuming} unverified or nonconsuming.`;
  }
  const coverage = report.acknowledgement_coverage;
  if (consumers && (coverage?.omitted || coverage?.failures?.length))
    consumers.textContent += ` Acknowledgement coverage is partial: ${coverage.failures?.length || 0} read failure(s)${coverage.omitted ? "; additional consumers omitted by the inspection bound" : ""}.`;
}

function clearSettingsState(message) {
  settingsStateRevision++;
  settingsStateController?.abort();
  for (const id of [
    "settings-state-rows",
    "settings-state-bindings",
    "settings-state-workers",
    "settings-state-guidance",
  ])
    document.getElementById(id)?.replaceChildren();
  for (const id of [
    "settings-state-scope",
    "settings-state-sources",
    "settings-state-running",
  ]) {
    const node = document.getElementById(id);
    if (node) node.textContent = "";
  }
  const summary = document.getElementById("settings-state-summary");
  if (summary) summary.textContent = message;
  const runtime = document.getElementById("workflow-runtime-status");
  if (runtime) runtime.textContent = "NOT CHECKED FOR CURRENT PROJECT";
}

function renderSettingsState(report) {
  const list = (id, values) => {
    const element = document.getElementById(id);
    element.replaceChildren();
    values.forEach((value) => {
      const item = document.createElement("li");
      item.textContent = value;
      element.append(item);
    });
  };
  const runtimeStatus = document.getElementById("workflow-runtime-status");
  if (runtimeStatus)
    runtimeStatus.textContent = `${report.running.state.replaceAll("_", " ")} / protocol not tested`;
  const matched = report.rows.filter(
    (row) => row.comparison === "matches",
  ).length;
  document.getElementById("settings-state-summary").textContent =
    `${matched}/${report.rows.length} project values match the saved choices. Checked ${new Date(report.checked_at).toLocaleTimeString()}.`;
  document.getElementById("settings-state-scope").textContent =
    `Showing active project: ${report.repo_scope}. Checked repositories are for batch actions.`;
  const sourceStatus = (name, source) => {
    const state = source?.state || "unknown";
    const detail =
      state === "unreadable" && source?.error ? ` (${source.error})` : "";
    return `${name}: ${state === "missing" ? "defaults; no saved file" : state}${detail}`;
  };
  document.getElementById("settings-state-sources").textContent =
    `${sourceStatus("Saved choices", report.saved)}. ${sourceStatus("Project settings", report.applied)}.`;
  const table = document.getElementById("settings-state-rows");
  table.replaceChildren();
  report.rows.forEach((row) => {
    const tr = document.createElement("tr");
    tr.dataset.setting = row.key;
    [
      row.label,
      row.saved ?? "Not verified",
      row.applied ?? "Not written / unreadable",
      row.comparison.replaceAll("_", " "),
    ].forEach((value) => {
      const cell = document.createElement("td");
      cell.textContent = String(value);
      tr.append(cell);
    });
    table.append(tr);
  });
  list(
    "settings-state-bindings",
    report.bindings.map((binding) => {
      const checks = [
        ["scope_matches", "repository scope differs"],
        ["command_matches", "server command differs"],
        ["cwd_matches", "working directory differs"],
        ["args_matches", "startup arguments differ"],
        ["enabled_matches", "server is disabled"],
        ["mode_matches", "process mode differs"],
      ];
      const mismatches = checks
        .filter(([key]) => binding[key] === false)
        .map(([, description]) => description);
      const detail = mismatches.length ? `; ${mismatches.join(", ")}` : "";
      return `Project-local ${binding.client}: ${binding.state.replaceAll("_", " ")} — ${binding.path}${detail}${binding.evidence_level === "managed_block_only" ? " (managed block only; full TOML parsing unavailable)" : ""}`;
    }),
  );
  document.getElementById("settings-state-running").textContent = report.running
    .workers.length
    ? `Observed ${report.running.workers.length} exact-project worker(s). Startup settings only; client loading and other settings remain unverified.${report.restart_required === true ? " Restart needed after client-file review." : ""}`
    : "No exact-project running settings verified. This does not prove the client is stopped.";
  list(
    "settings-state-workers",
    report.running.workers.map(
      (worker) =>
        `Worker ${worker.pid}: HeLa ${worker.hela_mode ?? "unverified"}; ${worker.runtime_matches ? "current executable" : "different executable"} — ${worker.executable}`,
    ),
  );
  list("settings-state-guidance", report.guidance);
}

async function loadSettingsState() {
  if (!document.getElementById("settings-state-summary")) return;
  const target = settingsStateTarget();
  clearSettingsState(
    target
      ? "Reading saved choices, project files and existing worker state…"
      : "Scan and select a project to inspect its settings.",
  );
  if (!target) return;
  const revision = settingsStateRevision;
  settingsStateController = new window.AbortController();
  try {
    const response = await fetch(
      `/api/settings-state?dir=${encodeURIComponent(target)}`,
      { signal: settingsStateController.signal },
    );
    const report = await response.json();
    if (revision !== settingsStateRevision || target !== settingsStateTarget())
      return;
    if (
      !response.ok ||
      report.success !== true ||
      report.repo_scope !== target ||
      !Array.isArray(report.rows) ||
      !Array.isArray(report.bindings) ||
      !Array.isArray(report.running?.workers) ||
      !Array.isArray(report.guidance)
    )
      throw new Error(
        report.error || "Settings state is unavailable from this backend.",
      );
    renderSettingsState(report);
  } catch (error) {
    if (revision !== settingsStateRevision || error.name === "AbortError")
      return;
    clearSettingsState(
      `Settings state could not be verified: ${error.message}`,
    );
  }
}

function renderWorkflowEvidence(states) {
  const preference = document.getElementById("workflow-preference-status");
  const repositoryConfig = document.getElementById("workflow-config-status");
  const instruction = document.getElementById("workflow-instruction-status");
  const hook = document.getElementById("workflow-hook-status");
  const runtime = document.getElementById("workflow-runtime-status");
  const client = document.getElementById("workflow-client-status");
  if (preference)
    preference.textContent = formatEvidenceState(states.configured_preference);
  if (repositoryConfig)
    repositoryConfig.textContent = formatEvidenceState(
      states.repository_config?.state,
    );
  if (instruction)
    instruction.textContent = formatEvidenceState(
      states.managed_instruction?.state,
    );
  if (hook)
    hook.textContent = `${formatEvidenceState(
      states.checkpoint_hook?.state,
    )} / receipt ${formatEvidenceState(states.checkpoint_hook?.receipt_bound)}`;
  if (runtime)
    runtime.textContent = `${formatEvidenceState(
      states.process_observed,
    )} / ${formatEvidenceState(states.protocol_verified)}`;
  if (client)
    client.textContent = `${formatEvidenceState(
      states.client_loaded,
    )} / ${formatEvidenceState(states.behavior_accepted)}`;
}

async function loadWorkflowContract({ preserveControls = false } = {}) {
  const target = selectedActiveProject();
  const read = beginProjectRead("workflow", target);
  if (!target) return;
  const workflowRevision = preferenceSaveRevisions.get("workflow") || 0;
  const cardStatus = document.getElementById("workflow-card-status");
  try {
    const response = await fetch(
      `/api/workflow-contract?dir=${encodeURIComponent(target)}`,
      { signal: read.controller.signal },
    );
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    const payload = await response.json();
    if (!read.current()) return;
    workflowContract = payload.contract;
    const controlsContainer = document.getElementById(
      "workflow-advanced-controls",
    );
    const presets = document.getElementById("workflow-preset-buttons");
    const hasRenderedControls =
      workflowContract.controls.length > 0 &&
      controlsContainer?.childElementCount === workflowContract.controls.length;
    const hasRenderedPresets =
      workflowContract.profiles.length > 0 &&
      presets?.childElementCount === workflowContract.profiles.length;
    const editingControls = Boolean(
      controlsContainer &&
      document.activeElement &&
      controlsContainer.contains(document.activeElement),
    );
    const newerSaveStarted =
      workflowRevision !== (preferenceSaveRevisions.get("workflow") || 0);
    const keepExistingControls =
      workflowControlsProject === target &&
      hasRenderedControls &&
      hasRenderedPresets &&
      (preserveControls || editingControls || newerSaveStarted);
    if (!keepExistingControls) {
      const slider = document.getElementById("slider-workflow-depth");
      slider.min = workflowContract.depth.minimum;
      slider.max = workflowContract.depth.maximum;
      slider.value = payload.preference.depth;
      slider.disabled = false;
      renderWorkflowAdvancedControls(payload.preference);
      presets?.replaceChildren();
      workflowContract.profiles.forEach((profile) => {
        const button = document.createElement("button");
        button.type = "button";
        button.className = "workflow-preset-button";
        button.dataset.profileId = profile.id;
        button.setAttribute("aria-pressed", "false");
        button.textContent = profile.label.toUpperCase();
        button.addEventListener("click", () => {
          slider.value = profile.preset_value;
          // A named preset means the canonical generated settings, not the
          // previous profile plus invisible advanced overrides.
          renderWorkflowAdvancedControls({
            depth: Number(profile.preset_value),
            overrides: {},
          });
          slider.dispatchEvent(new Event("input"));
          slider.dispatchEvent(new Event("change"));
        });
        presets?.append(button);
      });
      workflowControlsProject = target;
    }
    updateWorkflowDisplay();
    renderEvidencePacketContract();
    renderWorkflowEvidence(payload.evidence_states);
    const guidedPresets = document.getElementById("guided-workflow-presets");
    if (
      keepExistingControls &&
      workflowContract.profiles.length > 0 &&
      guidedPresets?.childElementCount === workflowContract.profiles.length
    ) {
      syncGuidedWorkflowControls();
    } else {
      renderGuidedWorkflowControls();
    }
    const scopePill = document.getElementById("workflow-scope-pill");
    if (scopePill) {
      const repoCfg = payload.evidence_states?.repository_config;
      const repoName = folderBaseName(target) || target;
      const hasRepoConfig =
        repoCfg?.state === "present_matches_saved" ||
        repoCfg?.state === "present_differs_from_saved";
      scopePill.dataset.scopeKind = hasRepoConfig ? "repo" : "global";
      scopePill.textContent = hasRepoConfig
        ? repoCfg.state === "present_differs_from_saved"
          ? `Showing: Global preference (differs from ${repoName} repo config — deploy or Live apply to sync)`
          : `Showing: ${repoName} live repo config`
        : `Showing: Global default template (${repoName} has no .agents/shield_config.json yet)`;
    }
    if (cardStatus) {
      cardStatus.textContent = "CONTRACT LOADED";
      cardStatus.className = "feature-card-status status-active";
    }
  } catch (error) {
    if (!read.current() || error.name === "AbortError") return;
    workflowControlsProject = null;
    if (cardStatus) {
      cardStatus.textContent = "CONTRACT UNAVAILABLE";
      cardStatus.className = "feature-card-status status-backend";
    }
    const slider = document.getElementById("slider-workflow-depth");
    if (slider) slider.disabled = true;
    console.warn("Workflow contract unavailable", error);
  }
}

function codexContextPreferenceFromUI() {
  const mode = document.getElementById("codex-context-mode")?.value;
  const scope = document.getElementById("codex-context-scope")?.value;
  const tokenInput = document.getElementById("codex-context-token-limit");
  if (!mode || !scope) return null;
  return {
    schema_version: Number(codexContextContract?.schema_version || 1),
    mode,
    token_limit:
      mode === "custom_threshold"
        ? Number.parseInt(tokenInput?.value || "", 10)
        : null,
    scope,
  };
}

function updateCodexContextFields() {
  const custom =
    document.getElementById("codex-context-mode")?.value === "custom_threshold";
  const tokenInput = document.getElementById("codex-context-token-limit");
  const scope = document.getElementById("codex-context-scope");
  if (tokenInput) tokenInput.disabled = !custom;
  if (scope) scope.disabled = !custom;
}

function renderCodexContextContract(payload) {
  codexContextContract = payload;
  const preference = payload.preference || {};
  const mode = document.getElementById("codex-context-mode");
  const tokenInput = document.getElementById("codex-context-token-limit");
  const scope = document.getElementById("codex-context-scope");
  const status = document.getElementById("codex-context-status");
  const snippet = document.getElementById("codex-context-snippet");
  if (mode) mode.value = preference.mode || "host_default";
  if (tokenInput)
    tokenInput.value = Number.isInteger(preference.token_limit)
      ? String(preference.token_limit)
      : "";
  if (scope) scope.value = preference.scope || "total";
  updateCodexContextFields();
  if (status) {
    const saved = payload.preference_saved ? "SAVED" : "NOT SAVED";
    status.textContent = `${saved} · REPOSITORY NOT APPLIED · CLIENT NOT TESTED`;
  }
  if (snippet) {
    snippet.textContent = payload.config_snippet || "";
    snippet.hidden = !payload.config_snippet;
  }
}

async function loadCodexContextContract() {
  const status = document.getElementById("codex-context-status");
  try {
    const response = await fetch("/api/codex-context-contract");
    const payload = await response.json();
    if (!response.ok)
      throw new Error(payload.error || `HTTP ${response.status}`);
    renderCodexContextContract(payload);
  } catch (error) {
    if (status) status.textContent = `UNAVAILABLE · ${error.message}`;
    console.warn("Codex context contract unavailable", error);
  }
}

async function saveCodexContextPreferenceOnly() {
  const preference = codexContextPreferenceFromUI();
  const status = document.getElementById("codex-context-status");
  if (!preference) return;
  if (
    preference.mode === "custom_threshold" &&
    !Number.isInteger(preference.token_limit)
  ) {
    if (status) status.textContent = "ENTER A WHOLE-NUMBER TOKEN THRESHOLD";
    return;
  }
  if (status) status.textContent = "SAVING PREFERENCE";
  try {
    const response = await fetch("/api/save-codex-context-preference", {
      method: "POST",
      headers: apiHeaders(),
      body: JSON.stringify({ codex_context: preference }),
    });
    const payload = await response.json();
    if (!response.ok)
      throw new Error(payload.error || `HTTP ${response.status}`);
    renderCodexContextContract(payload);
  } catch (error) {
    if (status) status.textContent = `SAVE REFUSED · ${error.message}`;
  }
}

function globalContextPreferenceFromUI() {
  const mode = document.getElementById("global-context-mode")?.value;
  if (!mode || !globalContextContract) return null;
  return {
    schema_version: Number(globalContextContract.schema_version || 1),
    mode,
  };
}

function renderGlobalContextEvidence(states) {
  const mappings = [
    ["global-context-preference-status", states.configured_preference],
    ["global-context-config-status", states.repository_config?.state],
    ["global-context-instruction-status", states.managed_instruction?.state],
    [
      "global-context-native-status",
      `${formatEvidenceState(states.native_backend)} / ${formatEvidenceState(
        states.protocol_verified,
      )}`,
    ],
    ["global-context-host-status", states.host_invocation],
    [
      "global-context-client-status",
      `${formatEvidenceState(states.client_loaded)} / ${formatEvidenceState(
        states.behavior_accepted,
      )}`,
    ],
  ];
  mappings.forEach(([id, state]) => {
    const element = document.getElementById(id);
    if (element)
      element.textContent = String(state).includes(" / ")
        ? String(state).toUpperCase()
        : formatEvidenceState(state);
  });
}

async function loadGlobalContextContract() {
  if (!document.getElementById("global-context-summary")) return; // Some embedded views omit these controls.
  const target = selectedActiveProject();
  const read = beginProjectRead("global-context", target);
  if (!target) return;
  const mode = document.getElementById("global-context-mode");
  const summary = document.getElementById("global-context-summary");
  try {
    const response = await fetch(
      `/api/global-context/contract?dir=${encodeURIComponent(target)}`,
      { signal: read.controller.signal },
    );
    const payload = await response.json();
    if (!read.current()) return;
    if (!response.ok)
      throw new Error(payload.error || `HTTP ${response.status}`);
    globalContextContract = payload.contract;
    mode?.replaceChildren();
    (globalContextContract.modes || []).forEach((definition) => {
      const option = document.createElement("option");
      option.value = definition.id;
      option.textContent = definition.label;
      mode?.append(option);
    });
    if (mode) {
      mode.value = payload.preference.mode;
      mode.disabled = false;
    }
    if (summary) {
      summary.textContent = `${payload.effective.label}: ${payload.effective.description}`;
    }
    renderGlobalContextEvidence(payload.evidence_states || {});
  } catch (error) {
    if (!read.current() || error.name === "AbortError") return;
    globalContextContract = null;
    if (mode) mode.disabled = true;
    if (summary) summary.textContent = `Policy unavailable — ${error.message}`;
    console.warn("Global context contract unavailable", error);
  }
}

async function saveGlobalContextPreferenceOnly() {
  if (!document.getElementById("global-context-summary")) return; // Some embedded views omit these controls.
  const preference = globalContextPreferenceFromUI();
  if (!preference) return;
  const read = beginProjectRead("global-context-save");
  const status = document.getElementById("global-context-save-status");
  if (status) status.textContent = "SAVING PREFERENCE";
  try {
    const payload = await queuePreferenceSave(
      "/api/save-global-context-preference",
      { global_context: preference },
    );
    if (!read.current()) return;
    if (status)
      status.textContent = liveSettingsSavedMessage(
        payload.live_apply,
        "Global context",
      );
    if (payload.live_apply?.state === "applied") {
      void loadGlobalContextContract();
    } else {
      const projectApplyFailed = payload.live_apply?.state === "failed";
      [
        "global-context-config-status",
        "global-context-instruction-status",
      ].forEach((id) => {
        const evidence = document.getElementById(id);
        if (evidence)
          evidence.textContent = projectApplyFailed
            ? "PROJECT APPLY NOT CONFIRMED"
            : "NOT YET REDEPLOYED";
      });
    }
    const definition = globalContextContract.modes.find(
      (candidate) => candidate.id === preference.mode,
    );
    const summary = document.getElementById("global-context-summary");
    if (summary && definition)
      summary.textContent = `${definition.label}: ${definition.description}`;
    saveFeatureConfig();
    loadSettingsState();
  } catch (error) {
    if (!read.current()) return;
    if (status) status.textContent = `Preference save failed: ${error.message}`;
    console.error("Global context preference save failed", error);
  }
}

let liaisonSelectedScope = null;

function selectedLiaisonRepository() {
  return selectedActiveProject();
}

function prepareLiaisonForRepository() {
  const scope = selectedLiaisonRepository();
  if (scope === liaisonSelectedScope) return;
  liaisonSelectedScope = scope;
  const station = document.getElementById("btn-liaison-station");
  if (station) {
    station.disabled = !scope;
    station.title = scope
      ? `Open Liaison Station for ${scope}`
      : "Select or scan an active project above to open Liaison Station";
  }
}

function setConversationContextText(id, value) {
  const element = document.getElementById(id);
  if (element) element.textContent = value;
}

function prepareConversationContextForRepository() {
  if (!document.getElementById("conversation-context-query")) return; // Some embedded views omit these controls.
  prepareLiaisonForRepository();
  conversationContextPacket = null;
  const repoScope = selectedActiveProject();
  const sampleButton = document.getElementById(
    "btn-conversation-context-sample",
  );
  const copyButton = document.getElementById("btn-conversation-context-copy");
  const results = document.getElementById("conversation-context-results");
  if (sampleButton) sampleButton.disabled = !repoScope;
  if (copyButton) copyButton.disabled = true;
  if (results) {
    results.replaceChildren();
    results.hidden = true;
  }
  setConversationContextText(
    "conversation-context-scope",
    repoScope || "NOT SELECTED",
  );
  setConversationContextText("conversation-context-sources", "NOT SAMPLED");
  setConversationContextText("conversation-context-packet", "NOT ASSEMBLED");
  setConversationContextText("conversation-context-backend", "NOT CALLED");
  setConversationContextText("conversation-context-host", "EXPLICIT");
  setConversationContextText("conversation-context-client", "PENDING");
  setConversationContextText("conversation-context-status", "NOT SAMPLED");
  setConversationContextText(
    "conversation-context-summary",
    repoScope
      ? "Ready to find relevant context for this repository."
      : "Select one repository, then find a bounded context packet.",
  );
}

function renderConversationContextSections(
  packet,
  targetId = "conversation-context-results",
) {
  const results = document.getElementById(targetId);
  if (!results) return;
  results.replaceChildren();
  packet.sections.forEach((section) => {
    const article = document.createElement("article");
    article.className = "conversation-context-result";
    const header = document.createElement("div");
    header.className = "conversation-context-result-header";
    const identity = document.createElement("span");
    identity.textContent = `${section.client.toUpperCase()} · ${section.section_kind.replaceAll("_", " ").toUpperCase()}`;
    const score = document.createElement("span");
    score.textContent = `RELEVANCE ${section.relevance_score}`;
    header.append(identity, score);
    const content = document.createElement("p");
    content.textContent = section.content;
    const provenance = document.createElement("small");
    provenance.textContent = `${section.timestamp || "time unavailable"} · ${section.locator} · ${section.content_truncated ? "bounded excerpt" : "complete section"}`;
    article.append(header, content, provenance);
    results.append(article);
  });
  if (!packet.sections.length) {
    const empty = document.createElement("p");
    empty.textContent =
      "No eligible conversation sections matched this repository.";
    results.append(empty);
  }
  results.hidden = false;
}

function conversationContextForChat(packet) {
  const lines = [
    "AnisGuard bounded conversation context",
    `Repository: ${packet.repo_scope}`,
    `Generated: ${packet.generated_at}`,
    "Prior conversation evidence; current repository state wins if they conflict.",
    "",
  ];
  packet.sections.forEach((section, index) => {
    lines.push(
      `[${index + 1}] ${section.client} ${section.section_kind} · ${section.timestamp || "time unavailable"} · ${section.locator}`,
      section.content,
      "",
    );
  });
  return lines.join("\n").trim();
}

async function sampleConversationContext(options = {}) {
  if (!options.query && !document.getElementById("conversation-context-query"))
    return;
  const repoScope = options.repoScope || selectedActiveProject();
  const read = beginProjectRead("conversation-sample", repoScope);
  const query =
    options.query ||
    document.getElementById("conversation-context-query")?.value.trim();
  const sampleButton = document.getElementById(
    "btn-conversation-context-sample",
  );
  const copyButton = document.getElementById("btn-conversation-context-copy");
  if (!repoScope || !query) {
    setConversationContextText(
      "conversation-context-summary",
      "Choose one repository and describe the context you need.",
    );
    return null;
  }
  conversationContextPacket = null;
  if (sampleButton) sampleButton.disabled = true;
  if (copyButton) copyButton.disabled = true;
  setConversationContextText("conversation-context-status", "SAMPLING");
  setConversationContextText(
    "conversation-context-summary",
    "Reading exact-workspace conversation sections within the provisional limits…",
  );
  try {
    const response = await fetch("/api/conversation-context/sample", {
      method: "POST",
      signal: read.controller.signal,
      headers: apiHeaders(),
      body: JSON.stringify({ repo_scope: repoScope, query }),
    });
    const packet = await response.json();
    if (!read.current()) return null;
    if (options.isCurrent && !options.isCurrent()) return null;
    if (!response.ok)
      throw new Error(packet.error || `HTTP ${response.status}`);
    conversationContextPacket = packet;
    const codexSources = packet.source_count_by_client?.codex || 0;
    const antigravitySources = packet.source_count_by_client?.antigravity || 0;
    const discovered = packet.source_count + packet.sources_skipped_for_budget;
    setConversationContextText(
      "conversation-context-sources",
      `${codexSources} CODEX / ${antigravitySources} ANTIGRAVITY · ${discovered} FOUND`,
    );
    setConversationContextText(
      "conversation-context-packet",
      `${packet.selected_section_count} SECTIONS · ${(packet.packet_bytes / 1024).toFixed(1)} KIB`,
    );
    setConversationContextText(
      "conversation-context-backend",
      formatEvidenceState(packet.backend_states?.conversation_sampling?.state),
    );
    setConversationContextText(
      "conversation-context-host",
      formatEvidenceState(packet.backend_states?.host_invocation?.state),
    );
    setConversationContextText(
      "conversation-context-client",
      packet.backend_states?.client_loaded ===
        "not_tested_requires_fresh_client"
        ? "PENDING ACCEPTANCE"
        : formatEvidenceState(packet.backend_states?.client_loaded),
    );
    if (
      packet.sampling_preferences?.scope ===
      "saved_choice_for_explicit_ui_sample"
    ) {
      const cap = packet.selection_policy?.maximum_packet_bytes;
      const basis =
        packet.sampling_preferences.continuity_source === "explicit"
          ? "separate saved budget"
          : "legacy linked budget";
      setConversationContextText(
        "conversation-context-packet",
        `${packet.selected_section_count} SECTIONS · ${(packet.packet_bytes / 1024).toFixed(1)} KIB · UI SAMPLE ${Number(cap).toLocaleString()} BYTES (${basis})`,
      );
    }
    setConversationContextText("conversation-context-status", "READY");
    setConversationContextText(
      "conversation-context-summary",
      `READY — ${packet.selected_section_count} relevant section(s) from ${packet.source_count} bounded source(s). Nothing was written to chats or memory.`,
    );
    renderConversationContextSections(packet);
    if (copyButton) copyButton.disabled = !packet.sections.length;
    return packet;
  } catch (error) {
    if (!read.current() || error.name === "AbortError") return null;
    setConversationContextText("conversation-context-status", "FAILED");
    setConversationContextText(
      "conversation-context-summary",
      `CONTEXT REQUEST FAILED — ${error.message}`,
    );
    return null;
  } finally {
    if (sampleButton && read.current()) sampleButton.disabled = false;
  }
}

async function sampleGuidedConversationContext() {
  const repoScope = guidedRepository();
  const revision = guidedRevision;
  const query = document
    .getElementById("guided-continuity-query")
    ?.value.trim();
  const summary = document.getElementById("guided-continuity-summary");
  if (!repoScope || repoScope !== guidedConfirmedScope || !query) {
    if (summary)
      summary.textContent =
        "Check your project in step 1, then describe what you need from an earlier chat.";
    return;
  }
  const advancedQuery = document.getElementById("conversation-context-query");
  if (advancedQuery) advancedQuery.value = query;
  if (summary)
    summary.textContent = "Finding a bounded exact-workspace packet…";
  guidedContextPacket = null;
  document.getElementById("btn-guided-context-copy").disabled = true;
  const isCurrent = () =>
    revision === guidedRevision &&
    repoScope === guidedRepository() &&
    query === document.getElementById("guided-continuity-query")?.value.trim();
  const packet = await sampleConversationContext({
    repoScope,
    query,
    isCurrent,
  });
  if (!isCurrent()) return;
  if (!packet) {
    if (summary)
      summary.textContent =
        "Context request failed; open Advanced for details.";
    return;
  }
  if (summary) {
    summary.textContent = `${packet.selected_section_count} relevant section(s), ${packet.packet_bytes.toLocaleString()} bytes, from ${packet.source_count} bounded source(s). Nothing was written to chats or memory.`;
  }
  guidedContextPacket = packet;
  renderConversationContextSections(packet, "guided-context-results");
  document.getElementById("btn-guided-context-copy").disabled =
    !packet.sections.length;
  guidedProgress.continuity = true;
  updateGuidedReadyState();
  const continuity = document.getElementById("guided-health-continuity");
  if (continuity)
    continuity.textContent = `${packet.selected_section_count} SECTIONS · ${packet.packet_bytes.toLocaleString()} BYTES`;
  signalRadar("context", { sectionCount: packet.selected_section_count });
}

async function copyConversationContextForChat() {
  if (!document.getElementById("conversation-context-query")) return; // card removed from the console
  if (!conversationContextPacket) return;
  const content = conversationContextForChat(conversationContextPacket);
  try {
    if (navigator.clipboard?.writeText) {
      await navigator.clipboard.writeText(content);
    } else {
      const temporary = document.createElement("textarea");
      temporary.value = content;
      temporary.style.position = "fixed";
      temporary.style.opacity = "0";
      document.body.append(temporary);
      temporary.select();
      const copied = document.execCommand("copy");
      temporary.remove();
      if (!copied) throw new Error("clipboard unavailable");
    }
    setConversationContextText(
      "conversation-context-summary",
      "COPIED — paste this bounded context into the repository chat you are continuing.",
    );
  } catch (error) {
    setConversationContextText(
      "conversation-context-summary",
      `COPY FAILED — ${error.message}. The selected excerpts remain visible below.`,
    );
  }
}

async function copyGuidedText(content, statusId, successMessage) {
  const status = document.getElementById(statusId);
  const revision = guidedRevision;
  const scope = guidedConfirmedScope;
  const packet = guidedContextPacket;
  const isCurrent = () =>
    revision === guidedRevision &&
    (statusId !== "guided-continuity-summary" ||
      packet === guidedContextPacket);
  try {
    if (!navigator.clipboard?.writeText)
      throw new Error("Clipboard access is unavailable");
    await navigator.clipboard.writeText(content);
    if (status && isCurrent())
      status.textContent = `${successMessage} Project: ${scope}.`;
  } catch (error) {
    if (status && isCurrent())
      status.textContent = `${error.message}. Select and copy the visible text manually.`;
  }
}

function queuePreferenceSave(url, body) {
  const binding = liveSettingsBinding();
  const liveEligible =
    url === "/api/save-workflow-preference" ||
    url === "/api/save-global-context-preference" ||
    url === "/api/save-config" ||
    (url === "/api/save-local-preferences" &&
      [
        "slider-context",
        "evidence-selection-mode",
        "continuity-packet-bytes",
      ].some((key) => Object.hasOwn(body, key)));
  const pending = preferenceSaveQueue.then(async () => {
    const response = await fetch(url, {
      method: "POST",
      headers: apiHeaders(),
      body: JSON.stringify(body),
    });
    const payload = await response.json();
    if (!response.ok || payload.success !== true)
      throw new Error(payload.error || `HTTP ${response.status}`);
    if (liveEligible && liveSettingsCurrent(binding))
      payload.live_apply = await applySavedLiveSettings(binding);
    document.dispatchEvent(new Event("anisguard:settings-changed"));
    return payload;
  });
  // A refused save must not prevent the next explicit retry from running.
  preferenceSaveQueue = pending.catch((error) => {
    console.warn("Preference save queue failed; allowing next retry:", error);
  });
  return pending;
}

async function saveWorkflowPreferenceOnly() {
  const workflow = workflowPreferenceFromUI();
  if (!workflow) return;
  const revision = (preferenceSaveRevisions.get("workflow") || 0) + 1;
  preferenceSaveRevisions.set("workflow", revision);
  const status = document.getElementById("workflow-preference-status");
  if (status) status.textContent = "SAVING PREFERENCE";
  const guidedStatus = document.getElementById("guided-preference-status");
  if (guidedStatus)
    guidedStatus.textContent = "Saving your working-style choice…";
  try {
    const payload = await queuePreferenceSave("/api/save-workflow-preference", {
      workflow,
    });
    if (revision !== preferenceSaveRevisions.get("workflow")) return;
    if (status) status.textContent = "SAVED";
    if (guidedStatus)
      guidedStatus.textContent = liveSettingsSavedMessage(
        payload.live_apply,
        "Working style",
      );
    void loadWorkflowContract({ preserveControls: true });
    void loadSettingsState();
  } catch (error) {
    if (revision !== preferenceSaveRevisions.get("workflow")) return;
    if (status) status.textContent = "SAVE FAILED";
    if (guidedStatus)
      guidedStatus.textContent = `Working style was not confirmed saved: ${error.message}. Choose the preset again to retry before applying it to a project.`;
    console.error("Workflow preference save failed", error);
  }
}

// Keys the user has explicitly saved to ~/.anisguard/config.json. The
// /api/status response probes disk state (AGENTS.md markers, gemini
// useAiCredits, etc.) and used to CLOBBER these toggles on every scan,
// which is what made settings look like they "kept triggering off". We
// treat the persisted user preference as authoritative and only fall
// back to the disk probe when the user has never saved that key.
const SERVER_SAVED_KEYS = new Set();

// Restore saved toggle states from localStorage & server config
async function restoreFeatureConfig() {
  let config = {};
  const saved = localStorage.getItem(FEATURE_STORAGE_KEY);
  if (saved) {
    try {
      config = JSON.parse(saved);
    } catch (e) {
      console.warn("Failed to parse local feature config:", e);
    }
  }

  // Sync with server-side config store (~/.anisguard/config.json)
  try {
    const res = await fetch("/api/get-config");
    if (res.ok) {
      const data = await res.json();
      if (
        data.config &&
        typeof data.config === "object" &&
        !Array.isArray(data.config)
      ) {
        // Absence after a confirmed backend read is authoritative for these
        // optional controls: a cleared cap must not return from browser cache.
        for (const key of [
          "evidence-selection-mode",
          "continuity-packet-bytes",
        ]) {
          if (!Object.hasOwn(data.config, key)) {
            delete config[key];
            SERVER_SAVED_KEYS.delete(key);
          }
        }
        // Only override keys explicitly set in server config
        Object.keys(data.config).forEach((k) => {
          if (data.config[k] !== undefined) {
            config[k] = data.config[k];
            SERVER_SAVED_KEYS.add(k);
          }
        });
        localStorage.setItem(FEATURE_STORAGE_KEY, JSON.stringify(config));
      }
    }
  } catch (e) {
    console.warn(
      "Backend get-config offline, falling back to local storage",
      e,
    );
  }

  try {
    // Default only when absent; an explicit Off remains authoritative offline too.
    if (typeof config["cb-repomemory"] !== "boolean") {
      config["cb-repomemory"] = true;
    }
    if (
      typeof config["cb-globalmemory"] !== "boolean" &&
      typeof config["cb-globalhook"] === "boolean"
    ) {
      config["cb-globalmemory"] = config["cb-globalhook"];
    }
    Object.entries(config).forEach(([id, checked]) => {
      if (id === "cb-manualcompletions" && autocompleteDraftEdited) return;
      const el = document.getElementById(id);
      if (el && !el.disabled && typeof checked === "boolean")
        el.checked = checked;
    });
    const autocomplete = document.getElementById("autocomplete-checkbox");
    const manual = document.getElementById("cb-manualcompletions");
    if (autocomplete && manual) autocomplete.checked = !manual.checked;
    const firewallSummary = document.getElementById("firewall-checkbox");
    const metaDeveloper = document.getElementById("cb-metadev");
    if (firewallSummary && metaDeveloper) {
      firewallSummary.checked = metaDeveloper.checked;
    }
    restoreEvidencePreferenceControls(config);
    const sliderEl = document.getElementById("slider-context");
    if (
      sliderEl &&
      config["slider-context"] !== undefined &&
      config["slider-context"] !== null &&
      config["slider-context"] !== ""
    ) {
      sliderEl.value = config["slider-context"];
      sliderEl.dispatchEvent(new Event("input"));
    }
    const sliderEp = document.getElementById("slider-episodes");
    if (
      sliderEp &&
      config["slider-episodes"] !== undefined &&
      config["slider-episodes"] !== null &&
      config["slider-episodes"] !== ""
    ) {
      sliderEp.value = config["slider-episodes"];
      sliderEp.dispatchEvent(new Event("input"));
    }
    await Promise.all([
      refreshActiveProject({ includeTelemetry: false }),
      loadCodexContextContract(),
    ]);
    prepareConversationContextForRepository();
  } catch (e) {
    console.warn("Failed to apply restored feature config to UI DOM:", e);
  }
}

// Collect and save current toggle states
function saveFeatureConfig() {
  const checkboxIds = [
    "cb-aiexclude",
    "cb-copilotignore",
    "cb-claudemd",
    "cb-autosweep",
    "cb-rotate",
    "cb-repomemory",
    "cb-globalmemory",
    "cb-metadev",
    "cb-wsindex",
    "cb-localindex",
    "cb-watchers",
    "cb-liveenforce",
    "cb-symlinks",
    "cb-telemetry",
    "cb-manualcompletions",
    "cb-aicredits",
    "cb-jsscraper",
    "cb-globalprompt",
    "cb-reasoning",
  ];
  const config = {};
  checkboxIds.forEach((id) => {
    const el = document.getElementById(id);
    if (el) config[id] = el.checked;
  });
  const sliderEl = document.getElementById("slider-context");
  if (sliderEl) config["slider-context"] = sliderEl.value;
  config["evidence-selection-mode"] = evidenceSelectionMode();
  const continuity = document.getElementById("continuity-packet-bytes");
  if (continuity && continuity.value !== "")
    config["continuity-packet-bytes"] = Number(continuity.value);
  else if (continuityPreferenceEdited) config["continuity-packet-bytes"] = null;
  const sliderEp = document.getElementById("slider-episodes");
  if (sliderEp) config["slider-episodes"] = sliderEp.value;
  const workflow = workflowPreferenceFromUI();
  if (workflow) config.workflow = workflow;
  const globalContext = globalContextPreferenceFromUI();
  if (globalContext) config.global_context = globalContext;
  localStorage.setItem(FEATURE_STORAGE_KEY, JSON.stringify(config));
}

// Toggle card open/close
function toggleCard(cardId) {
  synth.playMetalLatch();
  const card = document.getElementById(cardId);
  if (!card) return;
  const expanded = card.classList.toggle("open");
  card
    .querySelector(".feature-card-header")
    ?.setAttribute("aria-expanded", String(expanded));
  if (expanded && cardId === "card-context-health") {
    const repo = selectedActiveProject();
    if (!repo || contextHealthLoadedScope !== repo) {
      void refreshContextHealth();
    }
  }
  if (expanded && cardId === "card-rag") {
    window.syncTransparencyPanelIfNeeded?.();
  }
}

// Apply button handler — saves config and logs to terminal
async function applyFeatureConfig() {
  synth.playThud();
  if (!validateEvidencePreferenceControls()) return;
  saveFeatureConfig();
  setEvidencePreferenceStatus("Saving choices…");

  // Post config to backend
  let backendNotes = [];
  let backendPersisted = false;
  let liveApply;
  const saved = localStorage.getItem(FEATURE_STORAGE_KEY);
  if (saved) {
    try {
      // The complete choices share the narrow saves' ordered transaction queue.
      const data = await queuePreferenceSave(
        "/api/save-config",
        JSON.parse(saved),
      );
      liveApply = data.live_apply;
      backendPersisted = data.success === true;
      if (backendPersisted) {
        loadSettingsState();
        if (data.config) {
          restoreEvidencePreferenceControls(data.config);
          const cached = JSON.parse(
            localStorage.getItem(FEATURE_STORAGE_KEY) || "{}",
          );
          if (!Object.hasOwn(data.config, "continuity-packet-bytes"))
            delete cached["continuity-packet-bytes"];
          localStorage.setItem(FEATURE_STORAGE_KEY, JSON.stringify(cached));
        }
        setEvidencePreferenceStatus(
          liveSettingsSavedMessage(liveApply, "Choices"),
        );
      }
      if (!backendPersisted) {
        backendNotes.push(
          "[ERROR] Backend did not confirm the save. Repository settings and client loading have not been verified.",
        );
      }
      // Every key we just wrote to disk is now an explicit user preference;
      // stop the next /api/status probe from overriding these toggles.
      try {
        const savedObj = JSON.parse(saved);
        if (backendPersisted)
          Object.entries(savedObj).forEach(([key, value]) => {
            if (key === "continuity-packet-bytes" && value === null)
              SERVER_SAVED_KEYS.delete(key);
            else SERVER_SAVED_KEYS.add(key);
          });
      } catch (err) {
        console.warn("Failed to sync saved preference keys:", err);
      }
    } catch (e) {
      console.error("Failed to sync settings config to local filesystem", e);
      backendNotes.push(
        `[WARN] Backend save could not be confirmed: ${e.message}. Configuration remains in this browser only.`,
      );
    }
  }

  if (!backendPersisted)
    setEvidencePreferenceStatus(
      "Choices were not confirmed saved to disk. Retry Save Choices before applying them to a project.",
    );

  if (typeof window.updateAntigravityProfileProbe === "function") {
    window.updateAntigravityProfileProbe();
  }
  if (typeof window.updateDeploySettingsSummary === "function") {
    window.updateDeploySettingsSummary();
  }

  const terminalOutput = document.getElementById("terminal-output");
  if (terminalOutput) {
    terminalOutput.innerText +=
      "\n\n===================================================";
    terminalOutput.innerText += backendPersisted
      ? "\nCONFIGURATION SAVED"
      : "\nCONFIGURATION NOT SAVED TO DISK";
    terminalOutput.innerText += backendPersisted
      ? `\n${liveSettingsSavedMessage(liveApply, "Choices")}`
      : "\nOnly this browser has the edited values. Retry saving before deployment.";
    terminalOutput.innerText +=
      "\nNext for project settings: scan the project folder, select one project, then enable Live apply to write eligible settings only to that project's .agents/shield_config.json. Managed instructions, checkpoint hooks, startup bindings, and client connections use separate reviewed actions. Initial setup and other deployment features still use Deploy Shield. Editor settings use Optimize VS Code separately. Check the selected client before treating it as connected.";
    backendNotes.forEach((note) => {
      terminalOutput.innerText += "\n" + note;
    });
    terminalOutput.innerText +=
      "\n===================================================";
    terminalOutput.scrollTop = terminalOutput.scrollHeight;
    // Switch to log tab to show confirmation
    document.getElementById("tab-log")?.click();
  }
}

async function applyAntigravityPreferences() {
  synth.playServoWhir();
  const summary = document.getElementById("antigravity-preference-summary");
  const terminal = document.getElementById("terminal-output");
  const writeLog = (message) => {
    if (!terminal) return;
    terminal.innerText += `\n${message}`;
    terminal.scrollTop = terminal.scrollHeight;
  };
  const confirmation = window.confirm(
    "Apply the already-saved Antigravity choices to this user's Antigravity profile? This can change ~/.gemini/config/config.json and the managed AnisGuard block in ~/.gemini/GEMINI.md. It does not change a project or prove a running client reloaded them.",
  );
  if (!confirmation) {
    if (summary)
      summary.textContent =
        "CANCELLED — saved choices remain preferences only; no profile was changed.";
    writeLog(
      "[ANTIGRAVITY] Client-wide apply cancelled. No profile change requested.",
    );
    return;
  }

  if (summary) summary.textContent = "APPLYING SAVED USER-PROFILE CHOICES…";
  try {
    const response = await fetch("/api/apply-antigravity-preferences", {
      method: "POST",
      headers: apiHeaders(),
      body: JSON.stringify({
        confirmation: "APPLY ANTIGRAVITY USER SETTINGS",
      }),
    });
    let payload = {};
    try {
      payload = await response.json();
    } catch {
      payload = { error: `HTTP ${response.status}` };
    }
    const outcome = String(payload.outcome || "failed").toUpperCase();
    if (summary) {
      summary.textContent = response.ok
        ? `${outcome} — saved user-profile choices processed. Running client: NOT TESTED.`
        : `${outcome} — ${payload.error || "one or more profile writes failed"}`;
    }
    writeLog(`\n[ANTIGRAVITY USER PROFILE] ${outcome}`);
    if (payload.antigravity_config_log)
      writeLog(payload.antigravity_config_log);
    if (payload.global_prompt_log) writeLog(payload.global_prompt_log);
    writeLog(
      "Project applied: NO. Running/client-loaded state: NOT TESTED — reopen and check Antigravity if a setting requires reload.",
    );
    if (!response.ok) throw new Error(payload.error || outcome);
    synth.playSuccessChime();
  } catch (error) {
    writeLog(
      `[ERROR] Antigravity user-profile apply was not confirmed: ${error.message}`,
    );
  }
}

// These two functions are the deliberate public surface used by the classic
// script's inline handlers in index.html.
window.toggleCard = toggleCard;
window.applyFeatureConfig = applyFeatureConfig;

// Init on load
document.addEventListener("DOMContentLoaded", () => {
  initializeAnisGuardView();
  restoreFeatureConfig();
  updateGuidedStepPresentation();

  document.getElementById("view-guided")?.addEventListener("click", () => {
    synth.playClick();
    setAnisGuardView("guided");
  });
  document.getElementById("view-advanced")?.addEventListener("click", () => {
    synth.playClick();
    setAnisGuardView("advanced");
  });
  document
    .getElementById("guided-open-advanced")
    ?.addEventListener("click", () => {
      synth.playMetalLatch();
      setAnisGuardView("advanced");
    });
  document
    .getElementById("header-help-link")
    ?.addEventListener("click", () => openHelpTopic("help-start"));
  document
    .getElementById("help-back-to-guided")
    ?.addEventListener("click", () => {
      synth.playClick();
      setAnisGuardView("guided");
      document
        .getElementById("guided-journey")
        ?.scrollIntoView({ behavior: "smooth", block: "start" });
    });
  document.querySelectorAll("[data-guided-target]").forEach((button) => {
    button.addEventListener("click", () => {
      synth.playHoverTick();
      document.getElementById(button.dataset.guidedTarget)?.scrollIntoView({
        behavior: window.matchMedia("(prefers-reduced-motion: reduce)").matches
          ? "auto"
          : "smooth",
        block: "center",
      });
    });
  });
  document
    .getElementById("btn-guided-workspace")
    ?.addEventListener("click", selectGuidedWorkspace);
  document
    .getElementById("btn-guided-health")
    ?.addEventListener("click", refreshGuidedHealth);
  document
    .getElementById("btn-guided-continuity")
    ?.addEventListener("click", sampleGuidedConversationContext);
  document
    .getElementById("btn-guided-launch-preview")
    ?.addEventListener("click", previewGuidedClientLaunch);
  document
    .getElementById("btn-guided-launch")
    ?.addEventListener("click", launchGuidedClient);
  document
    .getElementById("guided-launch-ack")
    ?.addEventListener("change", (event) => {
      const launch = document.getElementById("btn-guided-launch");
      if (launch)
        launch.disabled = !guidedLaunchPreview || !event.target.checked;
    });
  document
    .getElementById("guided-client-select")
    ?.addEventListener("change", resetGuidedLaunchPreview);
  document
    .getElementById("btn-guided-find-clients")
    ?.addEventListener("click", refreshGuidedHealth);
  document
    .getElementById("btn-guided-keep-choices")
    ?.addEventListener("click", () => {
      guidedProgress.depth = true;
      setGuidedState("guided-depth-state", "REVIEWED", "ready");
      updateGuidedReadyState();
      document
        .getElementById("guided-step-continuity")
        ?.scrollIntoView({ block: "start" });
    });
  document
    .getElementById("btn-guided-skip-context")
    ?.addEventListener("click", () => {
      guidedProgress.continuity = true;
      updateGuidedReadyState();
      document
        .getElementById("guided-step-client")
        ?.scrollIntoView({ block: "start" });
    });
  document
    .getElementById("btn-guided-next")
    ?.addEventListener("click", (event) => {
      document
        .getElementById(event.currentTarget.dataset.guidedTarget)
        ?.scrollIntoView({ block: "start" });
    });
  document.getElementById("btn-guided-setup")?.addEventListener("click", () => {
    setAnisGuardView("advanced");
    document.getElementById("target-dir-input")?.focus();
    document.getElementById("btn-scan")?.scrollIntoView({ block: "center" });
  });
  document
    .getElementById("btn-guided-copy-prompt")
    ?.addEventListener("click", () => {
      if (!guidedConfirmedScope || guidedConfirmedScope !== guidedRepository())
        return;
      copyGuidedText(
        document.getElementById("guided-chat-prompt").value,
        "guided-copy-status",
        "Copied. Paste this into a new chat in your AI app.",
      );
    });
  document
    .getElementById("btn-guided-context-copy")
    ?.addEventListener("click", () => {
      if (
        !guidedContextPacket ||
        guidedContextPacket.repo_scope !== guidedConfirmedScope
      )
        return;
      copyGuidedText(
        conversationContextForChat(guidedContextPacket),
        "guided-continuity-summary",
        "Copied. Paste this context into the chat where it is useful.",
      );
    });
  document
    .getElementById("guided-continuity-query")
    ?.addEventListener("input", () => {
      guidedContextPacket = null;
      document.getElementById("btn-guided-context-copy").disabled = true;
    });

  const guidedClientTrigger = document.getElementById("guided-client-select");
  const guidedClientOptions = document.getElementById("guided-client-options");
  guidedClientTrigger?.addEventListener("click", () => {
    synth.playClick();
    if (guidedClientTrigger.getAttribute("aria-expanded") === "true")
      closeGuidedClientPicker();
    else openGuidedClientPicker();
  });
  guidedClientTrigger?.addEventListener("keydown", (event) => {
    if (!["ArrowDown", "ArrowUp"].includes(event.key)) return;
    event.preventDefault();
    openGuidedClientPicker();
  });
  guidedClientOptions?.addEventListener("click", (event) => {
    const option = event.target.closest('[role="option"]');
    if (!option) return;
    synth.playToggleSnap();
    selectGuidedClient(option.dataset.clientId, option.textContent);
  });
  guidedClientOptions?.addEventListener("keydown", (event) => {
    const option = event.target.closest('[role="option"]');
    if (!option) return;
    const options = [
      ...guidedClientOptions.querySelectorAll('[role="option"]'),
    ];
    const index = options.indexOf(option);
    let next = null;
    if (event.key === "ArrowDown") next = options[(index + 1) % options.length];
    if (event.key === "ArrowUp")
      next = options[(index - 1 + options.length) % options.length];
    if (event.key === "Home") next = options[0];
    if (event.key === "End") next = options[options.length - 1];
    if (event.key === "Escape") {
      event.preventDefault();
      closeGuidedClientPicker({ restoreFocus: true });
      return;
    }
    if (next) {
      event.preventDefault();
      next.focus();
    }
  });
  document.addEventListener("click", (event) => {
    if (!event.target.closest(".guided-client-picker"))
      closeGuidedClientPicker();
  });

  const guidedEvidence = document.getElementById("guided-evidence-slider");
  guidedEvidence?.addEventListener("input", () => {
    const evidence = document.getElementById("slider-context");
    if (!evidence) return;
    evidence.value = guidedEvidence.value;
    evidence.dispatchEvent(new Event("input"));
    syncGuidedWorkflowControls();
  });
  guidedEvidence?.addEventListener("change", () => {
    const evidence = document.getElementById("slider-context");
    evidence?.dispatchEvent(new Event("change"));
  });

  const targetInput = document.getElementById("target-dir-input");
  document
    .getElementById("guided-workspace-input")
    ?.addEventListener("input", (event) => {
      if (targetInput) targetInput.value = event.target.value;
      invalidateGuidedWorkspace();
      document.getElementById("guided-workspace-summary").textContent =
        "Folder changed. Choose Check this project before opening an AI app.";
      setGuidedState("guided-workspace-state", "NOT CONFIRMED", "waiting");
    });

  document.addEventListener("anisguard:scan-complete", (event) => {
    const repos = event.detail?.repos || [];
    const summary = document.getElementById("guided-workspace-summary");
    if (!summary || !guidedRepository() || guidedConfirmedScope) return;
    summary.textContent = repos.length
      ? `${repos.length} project${repos.length === 1 ? "" : "s"} detected. Exact health confirmation remains a separate read-only check.`
      : "No Git repository was detected by the project scan; exact folder health can still be checked.";
  });

  document
    .getElementById("context-health-refresh")
    ?.addEventListener("click", refreshContextHealth);
  document
    .getElementById("btn-project-map-refresh")
    ?.addEventListener("click", refreshProjectMap);
  document
    .getElementById("btn-project-flow-open")
    ?.addEventListener("click", openProjectFlow);
  document
    .getElementById("header-source-map")
    ?.addEventListener("click", () => openProjectFlow(undefined, true));
  document
    .getElementById("header-source-lens")
    ?.addEventListener("click", () => {
      const dir = selectedActiveProject();
      const openInAppDecompiler = () =>
        void openProjectFlow(dir || undefined, true, null, {
          initialMode: "lens",
          initialLensInput: "local",
        });
      if (window.__ANISGUARD_DESKTOP__ || window.pywebview) {
        openInAppDecompiler();
        return;
      }
      const url = dir
        ? `/source-lens-console.html?dir=${encodeURIComponent(dir)}`
        : "/source-lens-console.html";
      const popup = window.open(url, "_blank");
      if (!popup) openInAppDecompiler();
    });
  if (initialView.get("view") === "source-map")
    void openProjectFlow(initialView.get("dir"), true);
  for (const id of [
    "project-map-quick-filter",
    "project-map-name-filter",
    "project-map-kind-filter",
    "project-map-role-filter",
  ]) {
    document.getElementById(id)?.addEventListener("input", renderProjectMap);
    document.getElementById(id)?.addEventListener("change", renderProjectMap);
  }
  document
    .getElementById("btn-project-map-expand")
    ?.addEventListener("click", () => {
      projectMapCollapsed.clear();
      renderProjectMap();
    });
  document
    .getElementById("btn-project-map-collapse")
    ?.addEventListener("click", () => {
      projectMapReport?.entries
        ?.filter((entry) => entry.kind === "directory")
        .forEach((entry) => projectMapCollapsed.add(entry.path));
      renderProjectMap();
    });
});

// --- Help Content (Plain English for Everyday Users) ---
const infoDescriptions = {
  "Target Repo Directory":
    "Choose the main folder where your coding projects live. AnisGuard quickly scans for your projects without touching your entire hard drive or personal files.",
  "AI Harness Keywords":
    "Optional tags to identify your tools (like copilot or local scripts). Helps AnisGuard spot any files or tools you want to keep extra safe.",
  "Identity Firewall":
    "Safety Shield against bad instructions. When turned ON, AI assistants are blocked from treating random code or web comments as commands, keeping your project secure from hidden prompt attacks.",
  "Copilot Autocomplete":
    "Draft editor preference synced with Panel 4 'Manual completions only'. Takes effect when you click OPTIMIZE VS CODE (or run Live Editor Enforcement). Turns inline Copilot typing pop-ups ON or OFF to cut editor distractions and Copilot completion quota — it does not change AnisGuard's MCP context budget.",
  "Deploy Shield":
    "Applies your chosen safety settings and protection rules to the selected projects. You will always see a clear preview first, and every change comes with an automatic One-Click Undo receipt.",
  "Restore deployment files":
    "Undoes a previous Deploy Shield run using its saved recovery receipt. Choose a receipt from the dropdown (or paste its path), then click Review restoration to restore managed files or Review schedule restoration to revert the hourly auto-shield timer. Never deletes your own code.",
  "MCP Client Adapter":
    "Connects AnisGuard directly to your AI apps (like Antigravity, Codex and Claude Code). This lets your AI use AnisGuard's memory and search tools safely without manual setup. For Claude Code it adds .mcp.json and, on Linux, hooks in .claude/settings.local.json. Both hold paths from this computer, so keep them out of Git.",
  "Antigravity CLI":
    "Optional read-only Linux helper (sandboxed with bwrap) that checks your installed agy CLI version, advertised models, and quota metadata without starting an AI chat or spending tokens.",
  "Antigravity Hook Guard":
    "Installs AnisGuard's workspace hook (.agents/hooks.json) for Antigravity so writes and shell commands ask for owner approval first. PREVIEW inspects the exact diff, APPLY writes with a SHA-256 receipt, and PREVIEW + REVERSE cleanly removes the managed hook.",
  "PostInvocation Checkpoint Interval":
    "Optional non-terminating progress reminder every N Antigravity PostInvocation events (for example 40). Prompts the AI to save a clean memory checkpoint without stopping your session.",
  "Capability Catalogue":
    "A read-only inventory of tools, skills, and extensions detected across your projects and AI clients. Use 'Active & installed only' to hide historical backups, marketplace caches, staging folders, and incompatible entries.",
  "Capability Catalogue States":
    "Active repository: active inside this repo. Configured user: in your personal profile. Installed third party: installed extension. Client bundled: built into the AI app. Dormant: on disk but inactive. Preserved historical / Catalog cache / Staging / Incompatible: archived, cached, temporary, or unsupported copies not loaded by active clients.",
  "Mini Companion":
    "Read-only live HUD (30-second pulse) for your active project: tracks Codex and Antigravity startup hook timings & evidence bytes, 6 backend shields, 7-tier memory presence, gem-core latency/HeLa graph size, and Liaison Station activity. Shows Waiting or empty metrics when pointed at a non-repo folder like your home directory.",
  "Memory Bubble Map":
    "Interactive 2D canvas map of your active project's saved memory and source records (.agents/anisguard-hela-state-v2.txt). Switch between Topic Clusters (64-D spatial grouping), Used Together (Hebbian co-retrieval links), and Combined Hybrid views, filter by memory tier, or click any bubble to inspect its source. Requires a shielded project repository — home/unshielded folders show a sample preview.",
  "Liaison Station":
    "Owner-gated coordination desk for cross-agent tasks across Codex, Antigravity, and local background workers on the active project. Lets you preview prepared task plans, approve tool requests step-by-step, inspect 4-gate audits (Syntax, Call Invariants, 6 Shields, Tests), and review results before acceptance.",
  "Liaison Background Worker":
    "Shows whether the local background station worker is running for this project. When offline, any objectives you approve stay safely queued in .agents/working/ until the worker runs. Live auto-refresh polls every 5s while this dialog is open and stops immediately when closed.",
  "Liaison Objectives":
    "Authorized multi-step work items for this project. Each objective tracks its state (armed, paused, awaiting approval, awaiting review, completed), active workers, timeout lease renewal, and owner review decisions.",
  "Liaison Prepared Work":
    "Load a prepared objective .json file to inspect its exact steps, allowed source paths, executable SHA-256 hashes, network/tool permissions, and timeout budget. Preview objective never executes anything until you explicitly click Authorize these steps.",
  "Optimize VS Code":
    "Writes your saved editor preferences directly to detected VS Code, VSCodium, and Antigravity user settings.json files (exclusions, file watchers, telemetry off, Copilot workspace indexing, inline completions, and instruction file paths). Does not connect MCP servers — use MCP Client Adapter below for that.",
  "Continuously reapply settings":
    "Defaults to OFF so AnisGuard never surprises you by reverting manual changes you make in VS Code or VSCodium. Turning this switch on and saving only stores your preference; to start the background watcher you must click Review live settings policy and confirm the preview, and you can stop it anytime.",
  "Panic Deactivate":
    "Emergency Stop Switch. Safely previews and detaches AnisGuard managed shields and scheduling for the displayed target folder without deleting any of your code or project work.",
  "Scan Directory":
    "Checks your project folders to see which ones are protected. This is 100% safe and read-only — it never changes or deletes any files.",
  ".aiexclude injection":
    "Writes a managed .aiexclude block at each checked repository's root during Deploy Shield, blocking bloat/secrets plus any custom paths you list under Manual Exclusions below. Enforcement depends on each AI app honoring .aiexclude.",
  ".copilotignore injection":
    "Tells GitHub Copilot to ignore private folders and sensitive documents in your project (including custom Manual Exclusions).",
  "Optional CLAUDE.md boundary bridge":
    "Keeps your project's Claude rules local and clean. It never leaks your private home settings into shared project repositories.",
  "Auto-shield new project folders":
    "Registers a quiet hourly OS background check (systemd timer or cron on Linux; Task Scheduler on Windows) that automatically protects brand-new coding folders created under your reviewed parent directory, skipping projects already shielded.",
  "Auto-rotate episodic logs":
    "Keeps your memory tidy. Automatically archives older session notes to permanent storage during Deploy Shield so your active project stays fast and lightweight.",
  "Repository memory":
    "The Project Memory Vault. When ON, AnisGuard remembers your instructions, architectural decisions, and bug fixes so the AI never forgets what you discussed.",
  "Global workstation memory":
    "Shared Workstation Brain. Remembers your general developer preferences and hardware capabilities across all your projects without mixing up private project code.",
  "Shared workstation context":
    "Controls when shared preferences and machine facts (~/.anisguard/memory/global/) reach your AI: Off (never auto-included; stored records preserved), On demand (included only when requested, up to 16 records / 8 KB), or Session bootstrap (compact summary at chat start, up to 8 records / 4 KB).",
  "Evidence format":
    "Standard returns full JSON diagnostics. Token Saver (Compact JSON) strips empty fields/whitespace and collapses decorative comment noise per repository without shrinking test diff windows — refuses $HOME.",
  "Evidence selection":
    "Pinned always uses the exact packet band you choose on the slider. Auto treats the slider as an upper ceiling: small focused questions start in Saver (4 KB) and only expand up to your ceiling when follow-up gaps are requested.",
  "Conversation continuity budget":
    "Sets an independent byte cap (1,024–65,536 B) for prior-chat excerpts retrieved by Find Context, separate from the source-code evidence slider below.",
  "Use legacy continuity budget":
    "Clears the custom continuity byte override so prior-chat excerpts fall back to the smaller of your evidence band cap and 64 KB.",
  "Episodic ACT-R Decay":
    "Controls how fast older episodic checkpoints fade in relevance (0.10–1.50; default 0.50). Lower values (e.g. 0.25) remember older sessions longer; higher values (e.g. 0.75+) favor only the most recent work. Persisted per project when you click Save Memory Factors.",
  "PDGD Prior Strength":
    "Controls how strongly your workstation's cross-project ranking prior anchors a new repo (1.0–32.0; default 8.0). Higher values (e.g. 15.0) lean more on global experience; lower values adapt faster to this repo alone. Persisted per project.",
  "HeLa Co-Edit Fallback":
    "Multiplier applied to HeLa co-edit association boosts when direct lexical match is weak (0.20–1.00; default 0.70, clamped at 1.00 in gem-core). Higher values pull in more co-edited sibling files. Persisted per project.",
  "Inject Meta-Developer rules into AGENTS.md":
    "Preserves all of your custom AGENTS.md rules — inserts or updates only a fenced <!-- ANISGUARD:BEGIN/END --> Identity Firewall block, backs up the file first, previews the exact diff before writing, and supports One-Click Undo.",
  "6 Backend Protection Shields & Undo":
    "Runs six read-only static safety checks across your active project (auto-discovering Python, PowerShell, and SQL sources safely without executing code), and lets you preview and restore the newest verified AnisGuard file receipt via Review Last File Undo.",
  "6 BACKEND PROTECTION SHIELDS & UNDO":
    "Runs six read-only static safety checks across your active project (auto-discovering Python, PowerShell, and SQL sources safely without executing code), and lets you preview and restore the newest verified AnisGuard file receipt via Review Last File Undo.",
  "Backend Protection Shields":
    "Runs six read-only static safety checks across your active project (auto-discovering Python, PowerShell, and SQL sources safely without executing code), and lets you preview and restore the newest verified AnisGuard file receipt via Review Last File Undo.",
  "Index poison signatures":
    "Always-on safety shield (locked). Automatically blocks prompt-injection phrases and malicious instruction text from entering trusted project memory or search results.",
  "Index poison signatures (locked)":
    "Always-on safety shield (locked). Automatically blocks prompt-injection phrases and malicious instruction text from entering trusted project memory or search results.",
  "Disable Copilot workspace indexing":
    "Stops Copilot from constantly re-indexing your open coding workspaces in the background, saving laptop battery, RAM, and CPU (does not directly reduce chat prompt tokens).",
  "Disable chat history / localIndex":
    "Stops local background indexing of your chat conversations, keeping your discussions private and responsive.",
  "Watcher exclusions (node_modules, dist, build)":
    "Tells your editor to ignore giant build and temporary folders. Speeds up file searches and eliminates editor lag.",
  "Disable symlink following":
    "Prevents file scanners from following shortcuts or recursive folder loops that could freeze your computer.",
  "Disable global telemetry":
    "Privacy Protection. Blocks your code editor from sending background telemetry, diagnostic logs, and typing habits to outside tracking servers.",
  "Manual completions only":
    "Ask for Copilot suggestions only via hotkey instead of automatic pop-ups while typing. Directly synced with the top COPILOT AUTOCOMPLETE switch (ON here = autocomplete OFF) and applied when you click Optimize VS Code.",
  "Visual Work Tree":
    "Read-only file explorer for your active project. Unlike Source Map (which draws architecture diagrams), Visual Work Tree lets you filter exact files by role or link density, inspect source excerpts, and verify what .aiexclude is hiding.",
  "Show excluded names":
    "When checked and refreshed, lists hidden/excluded file names (read-only) so you can verify your .aiexclude and exclusion rules are blocking the right folders.",
  "Repository Library":
    "Builds and searches a local SQLite dossier index (.agents/library/repository.sqlite3) of your project's modules, symbols, and verified playbooks — and exports an AST PageRank graph (graph-ppr-v1.tsv) straight into gem-core to sharpen code search.",
  "Library Search":
    "Queries your project's local Repository Library dossiers and code notes without sending anything off-machine. Optional Active Source Path boosts neighboring modules.",
  "Library Result Limit":
    "Choose how many evidence items (3, 5, 10, 20, or 50) a normal library search returns before pagination. Higher limits return broader coverage within your Maximum Evidence Bytes cap.",
  "Library Dossier Lookup":
    "Reads the saved module summary, AST imports/exports, and notes for one repository-relative file path (requires Library mode to be Manual or Auto for this project; disabled on $HOME).",
  "Library Configuration Target":
    "App-wide mode sets the ceiling across all projects; This project sets the mode for the active repository only. The stricter mode always wins (effective = min(App-wide, Project)).",
  "Library Requested Mode":
    "Off: disables search/build while keeping existing files safe. Manual: lets you search and build when you click Build. Auto: automatically refreshes a stale library before searching.",
  "Library Build & Refresh":
    "Scans eligible project sources, updates .agents/library/repository.sqlite3 through a receipt-bound transaction, and refreshes graph-ppr-v1.tsv so gem-core uses current AST PageRank weights.",
  "Library Backups":
    "Lists automatic pre-build SQLite backups for this project and lets you preview/restore an earlier snapshot safely (each restore also saves a backup of the replaced database).",
  "Guided: Choose Workspace":
    "Pick the exact coding project folder you want your AI chat to work in (not your entire home drive). Checking the folder is read-only and finds installed AI apps. You can switch projects or change settings anytime later.",
  "Guided: Working Depth":
    "Sets how thoroughly the agent investigates by default (Focused for quick fixes, Balanced for daily work, Exploratory for hard bugs). You can change this anytime later in Guided Setup or Panel 2.",
  "Guided: Earlier Chat Context":
    "Optional step. If you are continuing work from an earlier chat, describe it and click Find Context to pull bounded, reviewable excerpts from local session logs and project memory. Skip this if starting fresh — you can run it anytime later.",
  "Guided: Open AI App":
    "Checks which AI coding apps are installed on this computer, previews the exact launch command, and gives you a one-click prompt to verify that AnisGuard MCP is actually connected inside your chat. You can change apps anytime later.",
  "Allow Antigravity AI credit overages":
    "Extra Runway Credits. When turned ON, Antigravity can seamlessly use your extra AI credits if your daily quota runs out, ensuring uninterrupted long coding sessions.",
  "Disable browser JavaScript execution":
    "Security setting for web browsing. Disables untrusted scripts when the AI opens web pages.",
  "Enable Global API Prompt Optimization":
    "Enables compact, high-efficiency prompt rules across all projects to give you faster AI responses and lower costs.",
  "Keep static rules compact":
    "Keeps the core rules short and sweet so the AI has more room to focus on your actual code.",
  "Keep retrieved context bounded":
    "Safety limit. Ensures the AI only loads relevant code snippets instead of dumping massive files into your chat.",
  "Auto-index on deploy":
    "Automatically builds a lightning-fast local search index using our C++ engine whenever you protect a project.",
  "Hebbian spreading activation":
    "Intelligent Memory Associations. Gradually connects related files and topics that you work on together, helping the AI find relevant code faster.",
  "Local Evidence Packet Budget":
    "Context Size Controller. Adjusts how much relevant code and memory the C++ engine feeds into the AI. Keeps answers accurate while preventing token waste.",
  "Episodic Log Rotation Capacity":
    "Adjusts how many recent sessions the AI keeps in active memory before moving older notes into the permanent archive.",
  "Manual Add":
    "Add any folder path directly. Shows you the exact safety protections before applying them, with full one-click undo.",
  "Deep Reasoning":
    "Investigation Style. Choose FOCUSED for quick, simple fixes, or EXPLORE for deep, thorough investigations of tricky bugs.",
  "Context Footprint Estimate":
    "Measures how much context space your project uses and shows how much memory AnisGuard saves you.",
};

// --- Help Popout (hover a ? icon) ---
const POPOUT_HIDE_DELAY = 260;
let popoutHideTimer = null;
let popoutPinned = false;
let popoutAnchor = null;

function getPopout() {
  return document.getElementById("help-popout");
}

function positionPopout(popout, anchor) {
  const rect = anchor.getBoundingClientRect();
  const margin = 12;

  // The popout is always laid out (hidden via opacity), so it is measurable.
  const pw = popout.offsetWidth;
  const ph = popout.offsetHeight;

  // Prefer a neighbouring position, then centre above/below on narrow
  // viewports. There is deliberately no magic horizontal offset: each ?
  // should explain its own control regardless of window size.
  let left = rect.right + margin;
  let arrowSide = "left";
  if (
    left + pw > window.innerWidth - margin &&
    rect.left - pw - margin >= margin
  ) {
    left = rect.left - pw - margin;
    arrowSide = "right";
  } else if (left + pw > window.innerWidth - margin) {
    left = rect.left + rect.width / 2 - pw / 2;
    arrowSide = "none";
  }
  left = Math.max(margin, Math.min(left, window.innerWidth - pw - margin));

  let top = rect.top + rect.height / 2 - ph / 2;
  top = Math.max(margin, Math.min(top, window.innerHeight - ph - margin));

  popout.style.left = `${Math.round(left)}px`;
  popout.style.top = `${Math.round(top)}px`;
  popout.dataset.arrow = arrowSide;

  // Point the arrow at the icon's vertical center
  const arrowY = Math.max(
    14,
    Math.min(rect.top + rect.height / 2 - top, ph - 14),
  );
  popout.style.setProperty("--arrow-y", `${Math.round(arrowY)}px`);
}

function openHelpPopout(anchor, pin = false) {
  const popout = getPopout();
  if (!popout) return;
  clearTimeout(popoutHideTimer);

  const label = (anchor.dataset.help || "").trim();
  document.getElementById("help-popout-title").innerText = label;
  let desc = infoDescriptions[label];
  if (!desc) {
    const lower = label.toLowerCase();
    for (const [k, v] of Object.entries(infoDescriptions)) {
      if (k.toLowerCase() === lower) {
        desc = v;
        break;
      }
    }
  }
  document.getElementById("help-popout-body").innerText =
    desc || "Detailed information for this feature is unavailable.";

  const hostDialog = anchor.closest?.("dialog[open]");
  const hostParent = hostDialog || document.body;
  if (popout.parentNode !== hostParent) {
    hostParent.append(popout);
  }
  popout.removeAttribute("inert");
  popout.hidden = false;
  positionPopout(popout, anchor);
  popout.classList.add("open");
  popoutAnchor = anchor;
  anchor.setAttribute("aria-expanded", "true");
  if (pin) {
    popoutPinned = true;
    popout.classList.add("pinned");
  }
}

function closeHelpPopout(force = false) {
  const popout = getPopout();
  if (!popout) return;
  if (popoutPinned && !force) return;
  popoutAnchor?.setAttribute("aria-expanded", "false");
  popoutPinned = false;
  popoutAnchor = null;
  popout.classList.remove("open", "pinned");
  popout.setAttribute("inert", "");
  popout.hidden = true;
  if (popout.parentNode !== document.body) {
    document.body.append(popout);
  }
}

function scheduleHidePopout() {
  clearTimeout(popoutHideTimer);
  popoutHideTimer = setTimeout(() => closeHelpPopout(), POPOUT_HIDE_DELAY);
}

function wireHelpIcon(icon) {
  if (!icon || icon.dataset.helpWired === "1") return;
  icon.dataset.helpWired = "1";
  if (icon.tagName !== "BUTTON") {
    icon.setAttribute("role", "button");
  }
  if (!icon.getAttribute("aria-label")) {
    icon.setAttribute(
      "aria-label",
      `Help: ${(icon.dataset.help || "").trim()}`,
    );
  }
  icon.setAttribute("aria-expanded", "false");
  icon.addEventListener("mouseenter", () => {
    synth.playHoverTick();
    if (!popoutPinned) openHelpPopout(icon);
  });
  icon.addEventListener("mouseleave", scheduleHidePopout);
  icon.addEventListener("focus", () => {
    if (!popoutPinned) openHelpPopout(icon);
  });
  icon.addEventListener("blur", () => closeHelpPopout());
  icon.addEventListener("click", (e) => {
    e.preventDefault();
    e.stopPropagation();
    synth.playClick();
    openHelpPopout(icon, true);
  });
  icon.addEventListener("keydown", (e) => {
    if (e.key === "Enter" || e.key === " ") {
      e.preventDefault();
      synth.playClick();
      openHelpPopout(icon, true);
      document.getElementById("help-popout-close")?.focus();
    }
  });
}

window.wireAnisGuardHelpIcons = (root = document) => {
  root
    .querySelectorAll(".info-icon[data-help], .guided-help-link[data-help]")
    .forEach(wireHelpIcon);
};

let lastAntigravityDiskProbe = null;

window.updateAntigravityProfileProbe = (
  statusData = null,
  { force = false } = {},
) => {
  if (statusData && typeof statusData === "object") {
    if (
      statusData.antigravity_home_present !== undefined ||
      statusData.antigravity_config_present !== undefined ||
      statusData.ai_credits !== undefined
    ) {
      lastAntigravityDiskProbe = {
        homePresent:
          statusData.antigravity_home_present !== undefined
            ? Boolean(statusData.antigravity_home_present)
            : Boolean(
                statusData.antigravity_config_present ||
                statusData.ai_credits ||
                statusData.js_scraper ||
                statusData.global_prompt_optimization,
              ),
        configPresent:
          statusData.antigravity_config_present !== undefined
            ? Boolean(statusData.antigravity_config_present)
            : Boolean(statusData.ai_credits || statusData.js_scraper),
        aiCredits: Boolean(statusData.ai_credits),
        jsScraper: Boolean(statusData.js_scraper),
        globalPrompt: Boolean(statusData.global_prompt_optimization),
      };
    }
  }
  const summary = document.getElementById("antigravity-preference-summary");
  if (!summary || !lastAntigravityDiskProbe) return;
  if (
    !force &&
    /^APPLIED\b|^ALREADY_APPLIED\b|^CANCELLED\b|^APPLYING\b/i.test(
      summary.textContent.trim(),
    )
  ) {
    return;
  }
  if (!lastAntigravityDiskProbe.homePresent) {
    summary.textContent =
      "ANTIGRAVITY NOT INSTALLED — ~/.gemini/ was not found on this machine.";
    return;
  }
  const wantCredits = Boolean(document.getElementById("cb-aicredits")?.checked);
  const wantJs = Boolean(document.getElementById("cb-jsscraper")?.checked);
  const wantPrompt = Boolean(
    document.getElementById("cb-globalprompt")?.checked,
  );
  const matches =
    lastAntigravityDiskProbe.configPresent &&
    wantCredits === lastAntigravityDiskProbe.aiCredits &&
    wantJs === lastAntigravityDiskProbe.jsScraper &&
    wantPrompt === lastAntigravityDiskProbe.globalPrompt;
  summary.textContent = matches
    ? "MATCHES PROFILE — your ~/.gemini/ settings already match these choices."
    : "CHANGES READY TO APPLY — click above to update ~/.gemini/ (separate from Save Choices and project deployment).";
};

window.applyAnisGuardPlatformHints = (hostSystem) => {
  const isWindows = String(hostSystem || "")
    .toLowerCase()
    .includes("win");
  document.body.dataset.hostPlatform = isWindows ? "windows" : "linux";
  const autoNote = document.getElementById("autoshield-platform-copy");
  if (autoNote) {
    autoNote.textContent = isWindows
      ? "Auto-shield registers an hourly Windows Task Scheduler job and shields brand-new folders only, skipping projects that already carry an AnisGuard deployment receipt."
      : "Auto-shield registers an hourly Linux systemd user timer (with cron fallback) and shields brand-new folders only, skipping projects that already carry an AnisGuard deployment receipt.";
  }
  const cliNote = document.getElementById("antigravity-cli-platform-note");
  if (cliNote && isWindows) {
    cliNote.textContent =
      "Linux x64 only (sandboxed with bwrap) — unavailable on Windows hosts; your other AnisGuard features work normally on Windows.";
  }
};

window.updateDeploySettingsSummary = () => {
  const el = document.getElementById("deploy-settings-summary");
  if (!el) return;
  const items = [];
  const checked = (id) => Boolean(document.getElementById(id)?.checked);
  if (checked("cb-aiexclude")) items.push(".aiexclude");
  if (checked("cb-copilotignore")) items.push(".copilotignore");
  if (checked("firewall-checkbox") || checked("cb-metadev"))
    items.push("AGENTS.md firewall");
  if (checked("cb-claudemd")) items.push("CLAUDE.md bridge");
  if (checked("cb-repomemory")) items.push("Memory vault");
  if (checked("cb-rotate")) items.push("Episodic rotation");
  if (checked("cb-autoindex")) items.push("Auto-index");
  if (checked("cb-autosweep")) items.push("Hourly auto-shield");
  const depth = document.getElementById("slider-workflow-depth")?.value;
  const budget = document.getElementById("slider-context")?.value;
  const suffix = [
    depth !== undefined ? `Depth ${depth}%` : "",
    budget !== undefined ? `Budget ${budget}%` : "",
  ]
    .filter(Boolean)
    .join(" · ");
  const list = items.length ? items.join(", ") : "No optional blocks enabled";
  el.textContent = suffix
    ? `Will apply: ${list} · ${suffix}`
    : `Will apply: ${list}`;
};

document.addEventListener("DOMContentLoaded", () => {
  const popout = getPopout();
  if (!popout) return;
  popout.setAttribute("inert", "");
  popout.hidden = true;

  window.wireAnisGuardHelpIcons(document);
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
        if (res?.opened) return;
        return navigator.clipboard?.writeText(parsed.href);
      })
      .catch(() =>
        navigator.clipboard?.writeText(parsed.href).catch(() => {
          // silent-fallback-allow: clipboard fallback optional when WebView denies clipboard access
        }),
      );
  });
  for (const id of [
    "cb-aiexclude",
    "cb-copilotignore",
    "cb-claudemd",
    "cb-autosweep",
    "cb-repomemory",
    "cb-rotate",
    "cb-autoindex",
    "cb-metadev",
    "firewall-checkbox",
    "slider-workflow-depth",
    "slider-context",
  ]) {
    document
      .getElementById(id)
      ?.addEventListener("change", window.updateDeploySettingsSummary);
    document
      .getElementById(id)
      ?.addEventListener("input", window.updateDeploySettingsSummary);
  }
  for (const id of ["cb-aicredits", "cb-jsscraper", "cb-globalprompt"]) {
    document
      .getElementById(id)
      ?.addEventListener("change", () =>
        window.updateAntigravityProfileProbe(null, { force: true }),
      );
  }
  window.updateDeploySettingsSummary();

  // Let the cursor travel into the popout (e.g. to scroll) without closing it
  popout.addEventListener("mouseenter", () => clearTimeout(popoutHideTimer));
  popout.addEventListener("mouseleave", scheduleHidePopout);

  document
    .getElementById("help-popout-close")
    ?.addEventListener("click", (e) => {
      e.stopPropagation();
      const prevAnchor = popoutAnchor;
      closeHelpPopout(true);
      if (prevAnchor) prevAnchor.focus();
    });
  document
    .getElementById("help-popout-more")
    ?.addEventListener("click", (e) => {
      e.stopPropagation();
      const targetTopic = popoutAnchor?.dataset.helpTopic || "help-start";
      closeHelpPopout(true);
      openHelpTopic(targetTopic);
    });

  document.addEventListener("click", (e) => {
    if (popoutPinned && !popout.contains(e.target)) closeHelpPopout(true);
  });
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") {
      const prevAnchor = popoutAnchor;
      closeHelpPopout(true);
      if (prevAnchor) prevAnchor.focus();
    }
  });
  const repositionOpenPopout = () => {
    if (popoutAnchor && popout.classList.contains("open"))
      positionPopout(popout, popoutAnchor);
  };
  let repositionFrame = null;
  const queuePopoutReposition = () => {
    if (repositionFrame !== null) cancelAnimationFrame(repositionFrame);
    repositionFrame = requestAnimationFrame(() => {
      repositionFrame = null;
      repositionOpenPopout();
    });
  };
  window.addEventListener("resize", repositionOpenPopout);
  // Capture scrolls from the page and any future nested scroller. Waiting for
  // the next animation frame ensures getBoundingClientRect() sees the final
  // compositor position before the popout is anchored again.
  document.addEventListener("scroll", queuePopoutReposition, {
    capture: true,
    passive: true,
  });
});

// --- Fort Knox tactile layer: hover ticks + switch snaps ---
document.addEventListener("DOMContentLoaded", () => {
  const hoverTargets =
    ".industrial-button, .metal-button, .feature-apply-btn, " +
    ".screen-tab, .sound-toggle-btn, .rocker-switch label, .toggle-track, .panic-cover";
  document.querySelectorAll(hoverTargets).forEach((el) => {
    el.addEventListener("mouseenter", () => synth.playHoverTick());
  });

  document
    .querySelectorAll(
      '.feature-toggle input[type="checkbox"], #firewall-checkbox, #autocomplete-checkbox',
    )
    .forEach((cb) => {
      cb.addEventListener("change", () => synth.playToggleSnap());
    });
});

window.undoLastAction = async function (selectedOnly = false) {
  const terminalOutput = document.getElementById("terminal-output");
  if (synth) synth.playThud();
  const appendUndoLog = (message) => {
    if (selectedOnly) showBaselineStatus(message);
    if (!terminalOutput) return;
    terminalOutput.innerText += `\n${message}`;
    terminalOutput.scrollTop = terminalOutput.scrollHeight;
  };
  const scope = selectedOnly ? selectedActiveProject() : "";
  if (selectedOnly && !scope) {
    appendUndoLog("Choose a project to review its file recovery.");
    return;
  }

  appendUndoLog(
    "Reviewing the newest eligible single-file recovery receipt...",
  );
  try {
    const preview = await fetchUndoPreview(scope);
    if (selectedOnly && scope !== selectedActiveProject()) return;
    if (preview.state === "baseline_verified") {
      showSavedBaseline(preview.baseline);
      if (!selectedOnly) appendUndoLog(preview.message);
      return;
    }
    if (!preview.available) {
      appendUndoLog(
        `[UNDO UNAVAILABLE] ${preview.message || "No reviewed file restore is available."}`,
      );
      return;
    }
    if (!preview.preview_id || !preview.receipt_id || !preview.target_path) {
      appendUndoLog(
        "[ERROR] Recovery preview omitted its receipt-bound target.",
      );
      return;
    }

    const review = {
      ...preview,
      kind: "backup_undo",
      scope:
        "Restores this one verified file receipt only. Optimizer profiles, deployments, schedules, hooks, and other transaction families are not grouped here.",
    };
    if (!(await window.reviewDeployment(review, true))) {
      appendUndoLog("Recovery review canceled. No file was changed.");
      return;
    }
    if (selectedOnly && scope !== selectedActiveProject()) return;

    const response = await fetch("/api/undo", {
      method: "POST",
      headers: apiHeaders(),
      body: JSON.stringify({
        preview_id: preview.preview_id,
        receipt_id: preview.receipt_id,
        post_hash: preview.recorded_post_hash,
        ...(scope ? { dir: scope } : {}),
      }),
    });
    const result = await response.json();
    appendUndoLog(
      response.ok && result.success
        ? result.log
        : `[ERROR] Restore failed: ${result.log || "Review the current receipt again."}`,
    );
  } catch {
    appendUndoLog(
      "[ERROR] Could not prepare or perform the reviewed file restore.",
    );
  }
};

// --- Slider Logic ---
infoDescriptions["Local Evidence Packet Budget"] =
  "This independently controls how much repository evidence gem-core may return, not which evidence matters. Exact ranges and caps load from the generated workflow contract and remain provisional pending real-task calibration. It does not control workflow exploration, hidden reasoning, chat history, provider caches, permissions, or billing.";

infoDescriptions["Workflow Exploration Depth"] =
  "Why use this? Tell the AI how widely to investigate before acting. When? Start Focused for a small fix, Balanced for ordinary work, and Exploratory for unclear causes. Research asks for the broadest investigation and may use more tokens. How? Choose a preset, check that it saved, select the intended project, use DEPLOY SHIELD to review its exact changes, apply the reviewed changes, and start a fresh client session. The AI must follow the installed instructions; this is not a provider spending limit. Evidence allowance stays separate. It does not grant more permissions or automatically decide how much work each turn needs.";
infoDescriptions["Exploration Shortcut"] =
  "Why use this? Switch quickly between a small investigation and a broader one. FOCUSED selects the Focused preset; EXPLORE selects Exploratory for an unclear bug or design question. It controls the same saved workflow preference as Working Depth in the Guided preview. Check the save message, select the intended project, and use DEPLOY SHIELD to review and apply its exact changes. Broader work may use more tokens; this switch does not change your AI model.";

const workflowDepthSlider = document.getElementById("slider-workflow-depth");
if (workflowDepthSlider) {
  workflowDepthSlider.addEventListener("input", () => {
    updateWorkflowDisplay();
    syncGuidedWorkflowControls();
    saveFeatureConfig();
  });
  workflowDepthSlider.addEventListener("change", saveWorkflowPreferenceOnly);
}
document.getElementById("cb-reasoning")?.addEventListener("change", (event) => {
  if (!workflowDepthSlider || !workflowContract) return;
  const profileId = event.target.checked ? "exploratory" : "focused";
  const profile = workflowContract.profiles.find(
    (candidate) => candidate.id === profileId,
  );
  if (!profile) return;
  workflowDepthSlider.value = profile.preset_value;
  renderWorkflowAdvancedControls({
    depth: Number(profile.preset_value),
    overrides: {},
  });
  workflowDepthSlider.dispatchEvent(new Event("input"));
  saveWorkflowPreferenceOnly();
});

document
  .getElementById("codex-context-mode")
  ?.addEventListener("change", updateCodexContextFields);
document
  .getElementById("btn-save-codex-context")
  ?.addEventListener("click", saveCodexContextPreferenceOnly);
document
  .getElementById("btn-apply-antigravity-preferences")
  ?.addEventListener("click", applyAntigravityPreferences);

document
  .getElementById("global-context-mode")
  ?.addEventListener("change", saveGlobalContextPreferenceOnly);

document
  .getElementById("btn-conversation-context-sample")
  ?.addEventListener("click", sampleConversationContext);
document
  .getElementById("btn-conversation-context-copy")
  ?.addEventListener("click", copyConversationContextForChat);
document
  .getElementById("conversation-context-query")
  ?.addEventListener("input", () => {
    if (!conversationContextPacket) return;
    conversationContextPacket = null;
    const copyButton = document.getElementById("btn-conversation-context-copy");
    if (copyButton) copyButton.disabled = true;
    setConversationContextText("conversation-context-status", "QUERY CHANGED");
    setConversationContextText(
      "conversation-context-summary",
      "Query changed. Find a fresh context packet before copying.",
    );
  });

const slider = document.getElementById("slider-context");
const sliderValDisplay = document.getElementById("slider-val-display");

function evidenceProfileForValue(value) {
  return workflowContract?.evidence_packet?.profiles?.find(
    (profile) =>
      Number(profile.range_min) <= Number(value) &&
      Number(value) <= Number(profile.range_max),
  );
}

function evidenceSelectionMode() {
  return document.getElementById("evidence-selection-mode")?.value || "pinned";
}

function setEvidencePreferenceStatus(message) {
  const status = document.getElementById("evidence-preference-status");
  if (status) status.textContent = message;
}

function restoreEvidencePreferenceControls(config) {
  const mode = document.getElementById("evidence-selection-mode");
  if (mode) mode.value = config["evidence-selection-mode"] || "pinned";
  const continuity = document.getElementById("continuity-packet-bytes");
  if (continuity) continuity.value = config["continuity-packet-bytes"] ?? "";
  continuityPreferenceEdited = false;
  renderEvidencePreferenceControls();
}

function validateEvidencePreferenceControls() {
  const input = document.getElementById("continuity-packet-bytes");
  if (!input || input.checkValidity()) return true;
  setEvidencePreferenceStatus(
    "Continuity budget was not saved. Enter a whole number within the displayed limits, or use the legacy budget.",
  );
  document.getElementById("card-context")?.classList.add("open");
  input.focus();
  return false;
}

function renderEvidencePreferenceControls() {
  const packet = workflowContract?.evidence_packet;
  const mode = evidenceSelectionMode();
  const label = document.getElementById("evidence-allowance-label");
  if (label)
    label.textContent =
      mode === "auto" ? "Auto evidence ceiling" : "Pinned packet band";
  const profile = evidenceProfileForValue(
    document.getElementById("slider-context")?.value,
  );
  const summary = document.getElementById("evidence-policy-summary");
  if (summary)
    summary.textContent =
      mode === "auto"
        ? `Auto preview: ${profile?.label || "selected band"} ceiling. Start with a smaller band when query structure permits; expand for a stated evidence gap within this ceiling. Query selection is not observed here.`
        : "Pinned uses the selected packet band. Query selection is not observed here.";
  const input = document.getElementById("continuity-packet-bytes");
  const limits = packet?.continuity;
  if (input && limits) {
    input.min = limits.minimum_bytes;
    input.max = limits.maximum_bytes;
  }
  const continuitySummary = document.getElementById(
    "continuity-budget-summary",
  );
  if (!input || !continuitySummary) return;

  input.disabled = !limits;
  const currentVal = input.value === "" ? null : Number(input.value);
  document.querySelectorAll(".btn-budget-preset").forEach((btn) => {
    const btnBytes = Number(btn.dataset.bytes);
    btn.disabled =
      !limits ||
      btnBytes < Number(limits.minimum_bytes) ||
      btnBytes > Number(limits.maximum_bytes);
    btn.setAttribute("aria-pressed", String(currentVal === btnBytes));
    if (currentVal === btnBytes) {
      btn.classList.add("active");
    } else {
      btn.classList.remove("active");
    }
  });

  if (!limits) {
    continuitySummary.textContent =
      "Continuity settings are unavailable until the selected project’s backend contract is loaded.";
    return;
  }
  if (!input.checkValidity()) {
    continuitySummary.textContent = `Enter a whole number from ${Number(input.min).toLocaleString()} to ${Number(input.max).toLocaleString()} bytes, or clear to use the legacy budget.`;
  } else if (input.value !== "") {
    const val = Number(input.value);
    const kb = (val / 1024).toFixed(val % 1024 === 0 ? 0 : 1);
    continuitySummary.textContent = `Separate continuity budget: ${kb} KB (${val.toLocaleString()} bytes), independent of the evidence slider. Required provenance must also fit. Changes are saved per-repository preferences.`;
  } else {
    const cap =
      profile && limits
        ? Math.min(profile.max_bytes, limits.maximum_bytes)
        : null;
    continuitySummary.textContent = `Legacy continuity budget${cap ? `: up to ${Number(cap).toLocaleString()} bytes` : ""}, linked to the evidence band. Enter a budget or choose a supported preset to control continuity independently.`;
  }
}

// Persist a slider-only preference without reapplying unrelated global
// Antigravity or prompt settings.
async function _autoSaveSlider(preferenceId, value) {
  const revision = (preferenceSaveRevisions.get(preferenceId) || 0) + 1;
  preferenceSaveRevisions.set(preferenceId, revision);
  const status = document.getElementById("guided-evidence-save-status");
  if (status && preferenceId === "slider-context")
    status.textContent = "Saving evidence allowance…";
  try {
    const payload = await queuePreferenceSave("/api/save-local-preferences", {
      [preferenceId]: value,
    });
    if (revision === preferenceSaveRevisions.get(preferenceId)) {
      const cached = JSON.parse(
        localStorage.getItem(FEATURE_STORAGE_KEY) || "{}",
      );
      if (preferenceId === "continuity-packet-bytes" && value === null)
        delete cached[preferenceId];
      else cached[preferenceId] = payload.preferences?.[preferenceId] ?? value;
      localStorage.setItem(FEATURE_STORAGE_KEY, JSON.stringify(cached));
      if (
        preferenceId === "continuity-packet-bytes" &&
        document.getElementById("continuity-packet-bytes")?.value ===
          (value === null ? "" : String(value))
      )
        continuityPreferenceEdited = false;
      const names = {
        "slider-context": "Evidence allowance",
        "evidence-selection-mode": "Evidence mode",
        "continuity-packet-bytes": "Continuity budget",
      };
      if (names[preferenceId])
        setEvidencePreferenceStatus(
          liveSettingsSavedMessage(payload.live_apply, names[preferenceId]),
        );
    }
    if (revision !== preferenceSaveRevisions.get(preferenceId)) return;
    if (preferenceId === "slider-context") {
      if (status)
        status.textContent = liveSettingsSavedMessage(
          payload.live_apply,
          "Evidence allowance",
        );
      await window.updateContextEstimate?.();
    }
  } catch (error) {
    if (revision !== preferenceSaveRevisions.get(preferenceId)) return;
    if (status && preferenceId === "slider-context")
      status.textContent = `Evidence allowance was not confirmed saved: ${error.message}. Move the slider again to retry.`;
    if (
      [
        "slider-context",
        "evidence-selection-mode",
        "continuity-packet-bytes",
      ].includes(preferenceId)
    )
      setEvidencePreferenceStatus(
        `Choice was not confirmed saved: ${error.message}. Change the control again to retry.`,
      );
  }
}

if (slider && sliderValDisplay) {
  slider.addEventListener("input", (e) => {
    let val = e.target.value;
    const profile = evidenceProfileForValue(val);
    const text = profile
      ? `${val}% (${profile.label}: ${Number(profile.max_bytes).toLocaleString()} bytes / ${profile.max_candidates} candidates / ${profile.max_files} files)`
      : `${val}% (generated contract required for exact cap)`;

    sliderValDisplay.innerText = text;

    // Change color based on risk
    if (val >= 70) sliderValDisplay.style.color = "#f59e0b";
    else sliderValDisplay.style.color = "#4ade80";

    // Persist immediately to localStorage so value survives page restores
    // even if the user never clicks Apply.
    saveFeatureConfig();
    renderEvidencePreferenceControls();
    syncGuidedWorkflowControls();
  });
  // Also persist to disk (config.json) when the user lets go of the handle.
  slider.addEventListener("change", () =>
    _autoSaveSlider("slider-context", slider.value),
  );
}

document
  .getElementById("evidence-selection-mode")
  ?.addEventListener("change", () => {
    renderEvidencePreferenceControls();
    saveFeatureConfig();
    _autoSaveSlider("evidence-selection-mode", evidenceSelectionMode());
  });
const continuityInput = document.getElementById("continuity-packet-bytes");
continuityInput?.addEventListener("input", () => {
  continuityPreferenceEdited = true;
  renderEvidencePreferenceControls();
  saveFeatureConfig();
});
continuityInput?.addEventListener("change", () => {
  continuityPreferenceEdited = true;
  if (!validateEvidencePreferenceControls()) return;
  _autoSaveSlider(
    "continuity-packet-bytes",
    continuityInput.value === "" ? null : Number(continuityInput.value),
  );
});
document
  .getElementById("btn-clear-continuity-budget")
  ?.addEventListener("click", () => {
    if (!continuityInput) return;
    continuityInput.value = "";
    continuityPreferenceEdited = true;
    renderEvidencePreferenceControls();
    saveFeatureConfig();
    _autoSaveSlider("continuity-packet-bytes", null);
  });

document.querySelectorAll(".btn-budget-preset").forEach((btn) => {
  btn.addEventListener("click", () => {
    if (!continuityInput) return;
    const bytes = Number(btn.dataset.bytes);
    if (btn.disabled) return;
    continuityInput.value = bytes;
    if (!validateEvidencePreferenceControls()) return;
    continuityPreferenceEdited = true;
    renderEvidencePreferenceControls();
    saveFeatureConfig();
    _autoSaveSlider("continuity-packet-bytes", bytes);
  });
});

const sliderEpisodes = document.getElementById("slider-episodes");
const sliderEpisodesDisplay = document.getElementById(
  "slider-episodes-display",
);

if (sliderEpisodes && sliderEpisodesDisplay) {
  sliderEpisodes.addEventListener("input", (e) => {
    sliderEpisodesDisplay.innerText = `${e.target.value} episodes`;
    sliderEpisodesDisplay.style.color = "#4ade80";

    saveFeatureConfig();
  });
  sliderEpisodes.addEventListener("change", () =>
    _autoSaveSlider("slider-episodes", sliderEpisodes.value),
  );
}

document
  .getElementById("btn-refresh-settings-state")
  ?.addEventListener("click", loadSettingsState);
document.addEventListener("anisguard:settings-changed", loadSettingsState);
document.addEventListener("anisguard:settings-changed", loadLiveSettings);
document
  .getElementById("live-settings-enabled")
  ?.addEventListener("change", setLiveSettingsEnabled);
document
  .getElementById("live-settings-receipt-select")
  ?.addEventListener("change", () => {
    pendingLiveSettingsReverse = null;
    const reverseButton = document.getElementById("btn-reverse-live-settings");
    if (reverseButton) reverseButton.disabled = true;
  });
document
  .getElementById("btn-preview-live-settings-reverse")
  ?.addEventListener("click", previewLiveSettingsReverse);
document
  .getElementById("btn-reverse-live-settings")
  ?.addEventListener("click", reverseLiveSettingsReceipt);
document
  .getElementById("btn-refresh-live-settings")
  ?.addEventListener("click", loadLiveSettings);
document
  .getElementById("live-settings-consumer-select")
  ?.addEventListener("change", () => {
    if (liveSettingsReport) renderLiveSettings(liveSettingsReport);
  });
document.addEventListener(
  "anisguard:scan-complete",
  prepareLiaisonForRepository,
);
document
  .getElementById("active-project-select")
  ?.addEventListener("change", (event) => {
    setActiveProject(event.target.value);
  });
document
  .getElementById("btn-active-project-refresh")
  ?.addEventListener("click", () => {
    void refreshActiveProject();
  });
document
  .getElementById("btn-active-project-back")
  ?.addEventListener("click", () => {
    const previous = previousActiveProject();
    if (previous) setActiveProject(previous);
  });
const activeProjectPathInput = document.getElementById("active-project-input");
activeProjectPathInput?.addEventListener("input", () => {
  activeProjectPathInput.setCustomValidity("");
});
activeProjectPathInput?.addEventListener("anisguard:folder-picked", (event) => {
  const picked = resolveManualProjectPath(event.detail?.path || "");
  if (picked) setActiveProject(picked);
});
document
  .getElementById("active-project-path-form")
  ?.addEventListener("submit", (event) => {
    event.preventDefault();
    if (!activeProjectPathInput) return;
    const resolved = resolveManualProjectPath(activeProjectPathInput.value);
    if (!resolved) {
      activeProjectPathInput.setCustomValidity(
        "Enter a folder path to switch the active project.",
      );
      activeProjectPathInput.reportValidity();
      activeProjectPathInput.focus();
      return;
    }
    activeProjectPathInput.setCustomValidity("");
    activeProjectPathInput.value = resolved;
    setActiveProject(resolved);
  });
window.AnisGuardLiaisonStation?.attach({
  selectedScope: selectedLiaisonRepository,
  async auditObjective(scope, body, signal) {
    const response = await fetch("/api/liaison/station/audit-objective", {
      method: "POST",
      headers: {
        "X-AnisGuard-Token": window.__ANISGUARD_TOKEN__ || "",
        "Content-Type": "application/json",
      },
      body: JSON.stringify({ ...body, repo_scope: scope }),
      signal,
    });
    const payload = await response.json();
    if (
      !response.ok ||
      payload.success !== true ||
      payload.audit?.repo_scope !== scope
    )
      throw new Error(
        payload.error ||
          "The station audit did not verify the selected project.",
      );
    return payload.audit;
  },
  async request(scope, body, signal) {
    const token = window.__ANISGUARD_TOKEN__ || "";
    const headers = { "X-AnisGuard-Token": token };
    const response = body
      ? await fetch("/api/liaison-station", {
          method: "POST",
          headers: { ...headers, "Content-Type": "application/json" },
          body: JSON.stringify({ ...body, repo_scope: scope }),
          signal,
        })
      : await fetch(`/api/liaison-station?dir=${encodeURIComponent(scope)}`, {
          headers,
          signal,
        });
    const payload = await response.json();
    if (!response.ok || payload.success !== true) {
      throw new Error(payload.error || `HTTP ${response.status}`);
    }
    return payload.station;
  },
});
const packetProfilePanels = [
  ...document.querySelectorAll("[data-controller-packet-profile]"),
];

const packetProfileReads = new WeakMap();
const mainPacketPanel = packetProfilePanels.find(
  (panel) => !panel.closest("dialog"),
);
const setupPacketPanel = packetProfilePanels.find((panel) =>
  panel.closest("dialog"),
);

function packetProject(panel) {
  return panel === setupPacketPanel
    ? panel.dataset.repoScope || ""
    : selectedActiveProject();
}

function beginPacketRead(panel) {
  packetProfileReads.get(panel)?.controller.abort();
  const scope = packetProject(panel);
  const controller = new window.AbortController();
  const read = {
    scope,
    controller,
    current: () =>
      packetProfileReads.get(panel) === read && packetProject(panel) === scope,
  };
  packetProfileReads.set(panel, read);
  return read;
}

function showPacketProfile(
  panel,
  { value, message, enabled = false, preview },
) {
  const choice = panel.querySelector("[data-packet-choice]");
  if (value) choice.value = value;
  choice.disabled = !enabled;
  panel.querySelector("[data-packet-status]").textContent = message;
  const save = panel.querySelector("[data-packet-save]");
  save.disabled = !enabled || !preview;
  save.dataset.preview = preview || "";
}

const packetProfileLabels = {
  standard: "Standard",
  token_saver: "Token Saver",
};

async function refreshPacketProfile(panel, proposed) {
  if (!panel) return;
  const read = beginPacketRead(panel);
  if (!read.scope) {
    showPacketProfile(panel, { message: "Choose an active project." });
    return;
  }
  showPacketProfile(panel, {
    value: proposed,
    message: "Reading the project’s evidence format…",
  });
  try {
    const query = new window.URLSearchParams({ dir: read.scope });
    if (proposed) query.set("profile", proposed);
    const response = await fetch(`/api/controller-packet-profile?${query}`, {
      headers: { "X-AnisGuard-Token": window.__ANISGUARD_TOKEN__ || "" },
      cache: "no-store",
      signal: read.controller.signal,
    });
    const saved = await response.json();
    if (!read.current()) return;
    if (
      !response.ok ||
      saved.repo_scope !== read.scope ||
      !Object.hasOwn(packetProfileLabels, saved.profile)
    ) {
      throw new Error(
        saved.error || "The project’s evidence format is unavailable.",
      );
    }
    const proposedLabel = packetProfileLabels[saved.proposed_profile];
    showPacketProfile(panel, {
      value: proposedLabel ? saved.proposed_profile : saved.profile,
      enabled: true,
      preview: saved.preview_id,
      message:
        proposedLabel && saved.preview_id
          ? `Change ${packetProfileLabels[saved.profile]} to ${proposedLabel} for this project’s next controller request.`
          : `Saved for this project: ${packetProfileLabels[saved.profile]}. Applies when a compatible controller reads it.`,
    });
  } catch (error) {
    if (read.current()) showPacketProfile(panel, { message: error.message });
  }
}

async function savePacketProfile(panel) {
  const read = beginPacketRead(panel);
  const profile = panel.querySelector("[data-packet-choice]").value;
  const preview = panel.querySelector("[data-packet-save]").dataset.preview;
  if (!read.scope || !preview) return;
  showPacketProfile(panel, {
    value: profile,
    message: "Saving the reviewed evidence format…",
  });
  try {
    const response = await fetch("/api/controller-packet-profile", {
      method: "POST",
      headers: {
        "X-AnisGuard-Token": window.__ANISGUARD_TOKEN__ || "",
        "Content-Type": "application/json",
      },
      body: JSON.stringify({
        repo_scope: read.scope,
        profile,
        preview_id: preview,
      }),
      signal: read.controller.signal,
    });
    const saved = await response.json();
    if (!read.current()) return;
    if (
      !response.ok ||
      saved.repo_scope !== read.scope ||
      saved.profile !== profile
    ) {
      throw new Error(
        saved.error || "The project’s evidence format could not be confirmed.",
      );
    }
    showPacketProfile(panel, {
      value: profile,
      enabled: true,
      message: `Saved for this project: ${packetProfileLabels[profile]}. Applies when a compatible controller reads it.`,
    });
    for (const other of packetProfilePanels) {
      if (other !== panel && packetProject(other) === read.scope)
        void refreshPacketProfile(other);
    }
  } catch (error) {
    if (read.current())
      showPacketProfile(panel, { enabled: true, message: error.message });
  }
}

for (const panel of packetProfilePanels) {
  panel
    .querySelector("[data-packet-choice]")
    .addEventListener(
      "change",
      (event) => void refreshPacketProfile(panel, event.target.value),
    );
  panel
    .querySelector("[data-packet-save]")
    .addEventListener("click", () => void savePacketProfile(panel));
}

const shieldCheckButton = document.getElementById("btn-run-six-shields");
const shieldStatus = document.getElementById("shield-check-status");
const shieldResults = document.getElementById("shield-check-results");
const baselineButton = document.getElementById("btn-snapshot-baseline");
const baselineStatus = document.getElementById("shield-baseline-status");
const shieldStatusLabels = {
  pass: "No findings",
  findings: "Review findings",
  unavailable: "Unavailable",
};

async function fetchUndoPreview(scope, signal) {
  const suffix = scope ? `?${new window.URLSearchParams({ dir: scope })}` : "";
  const response = await fetch(`/api/undo/preview${suffix}`, {
    headers: apiHeaders(),
    cache: "no-store",
    signal,
  });
  const preview = await response.json();
  if (!response.ok || !preview.success)
    throw new Error(preview.error || "File recovery preview is unavailable.");
  return preview;
}

function showBaselineStatus(message) {
  if (!baselineStatus) return;
  baselineStatus.hidden = !message;
  baselineStatus.textContent = message;
}

function showSavedBaseline(baseline) {
  showBaselineStatus(
    `Baseline receipt ${baseline.receipt_id} saved and verified for ${baseline.target_path}. ` +
      `Undo leaves this file unchanged. Saved receipt: ${baseline.receipt_path}`,
  );
}

function resetBaselineControl() {
  if (baselineButton) baselineButton.disabled = !selectedActiveProject();
  showBaselineStatus("");
}

async function snapshotCurrentBaseline() {
  const read = beginProjectRead("baseline-snapshot");
  if (!read.scope) return;
  baselineButton.disabled = true;
  showBaselineStatus("Reading the current file recovery target…");
  try {
    const preview = await fetchUndoPreview(read.scope, read.controller.signal);
    if (!read.current()) return;
    if (preview.state === "baseline_verified") {
      showSavedBaseline(preview.baseline);
      await runShieldChecks();
      return;
    }
    const expected = preview.baseline_candidate;
    if (!expected)
      throw new Error(
        "No exact existing tracked file is eligible for a baseline in this project.",
      );
    if (
      !window.confirm(
        `Save a recovery copy of ${expected.target_path} as the current baseline? The project file will stay unchanged.`,
      )
    ) {
      showBaselineStatus("Baseline snapshot canceled.");
      return;
    }
    if (!read.current()) return;
    const response = await fetch("/api/undo/snapshot-baseline", {
      method: "POST",
      headers: apiHeaders(),
      body: JSON.stringify({ dir: read.scope, expected }),
    });
    const report = await response.json();
    if (!read.current()) return;
    if (
      !response.ok ||
      report.state !== "baseline_verified" ||
      report.baseline?.repo_scope !== read.scope
    )
      throw new Error(
        report.error || "The baseline receipt could not be verified.",
      );
    showSavedBaseline(report.baseline);
    await runShieldChecks();
  } catch (error) {
    if (read.current()) showBaselineStatus(error.message);
  } finally {
    if (read.current()) baselineButton.disabled = false;
  }
}

function resetShieldResults() {
  if (!shieldCheckButton) return;
  const scope = selectedActiveProject();
  shieldCheckButton.disabled = !scope;
  shieldResults.hidden = true;
  shieldResults.replaceChildren();
  shieldStatus.textContent = scope
    ? "These checks read the selected project’s files."
    : "Choose a project to check its files.";
}

async function runShieldChecks() {
  const read = beginProjectRead("shield-check");
  if (!read.scope) return;
  resetShieldResults();
  shieldCheckButton.disabled = true;
  shieldStatus.textContent = "Checking project files…";
  try {
    const query = new window.URLSearchParams({ dir: read.scope });
    const response = await fetch(`/api/shield-check?${query}`, {
      headers: { "X-AnisGuard-Token": window.__ANISGUARD_TOKEN__ || "" },
      cache: "no-store",
      signal: read.controller.signal,
    });
    const report = await response.json();
    if (!read.current()) return;
    if (
      !response.ok ||
      report.repo_scope !== read.scope ||
      !Array.isArray(report.shields) ||
      report.shields.length !== 6
    ) {
      throw new Error(report.error || "The six-check report is unavailable.");
    }
    for (const shield of report.shields) {
      const row = document.createElement("li");
      const name = document.createElement("strong");
      const status = document.createElement("span");
      const detail = document.createElement("span");
      name.textContent = shield.label;
      status.dataset.shieldStatus = shield.status;
      status.textContent = shieldStatusLabels[shield.status] || "Unavailable";
      detail.textContent = shield.summary;
      if (
        shield.status !== "unavailable" &&
        Number.isSafeInteger(shield.finding_count)
      ) {
        detail.append(
          ` ${shield.finding_count} ${shield.finding_count === 1 ? "finding" : "findings"}.`,
        );
      }
      if (Array.isArray(shield.scanned_paths) && shield.scanned_paths.length) {
        const files = document.createElement("small");
        files.textContent = `Files checked: ${shield.scanned_paths.join(", ")}`;
        detail.append(files);
      }
      row.append(name, status, detail);
      shieldResults.append(row);
    }
    shieldResults.hidden = false;
    shieldStatus.textContent =
      "Read-only checks finished. Review the results below.";
  } catch (error) {
    if (read.current()) shieldStatus.textContent = error.message;
  } finally {
    if (read.current()) shieldCheckButton.disabled = false;
  }
}

shieldCheckButton?.addEventListener("click", () => void runShieldChecks());
baselineButton?.addEventListener("click", () => void snapshotCurrentBaseline());
document.addEventListener("anisguard:active-project-changed", () => {
  resetShieldResults();
  resetBaselineControl();
  void refreshPacketProfile(mainPacketPanel);
});
document.addEventListener("anisguard:context-setup-project", (event) => {
  if (!setupPacketPanel) return;
  setupPacketPanel.dataset.repoScope = event.detail?.repo_scope || "";
  void refreshPacketProfile(setupPacketPanel);
});
resetShieldResults();
resetBaselineControl();
void refreshPacketProfile(mainPacketPanel);

// --- Active User Presence Heartbeat ---
function initPresenceHeartbeat() {
  const HEARTBEAT_INTERVAL_MS = 20000;
  const IDLE_TIMEOUT_MS = 5 * 60 * 1000;
  let lastUserActivity = Date.now();
  let currentPresenceState = "active";
  const presenceSessionId =
    "sess_" +
    Math.random().toString(36).slice(2, 10) +
    "_" +
    Date.now().toString(36);

  const markActive = () => {
    lastUserActivity = Date.now();
    if (
      currentPresenceState === "idle" &&
      document.visibilityState === "visible"
    ) {
      currentPresenceState = "active";
      sendHeartbeat("active");
    }
  };

  ["pointerdown", "keydown", "scroll", "touchstart"].forEach((evt) => {
    window.addEventListener(evt, markActive, { passive: true, capture: true });
  });

  const getPresencePayload = (overrideState = null, action = "ping") => {
    const isVisible = document.visibilityState === "visible";
    const isFocused =
      typeof document.hasFocus === "function" ? document.hasFocus() : isVisible;
    const isIdle = Date.now() - lastUserActivity > IDLE_TIMEOUT_MS;
    const computedState = !isVisible
      ? "background"
      : isIdle
        ? "idle"
        : "active";
    const state = overrideState || computedState;
    currentPresenceState = state;
    const isDesktop = Boolean(
      window.__ANISGUARD_DESKTOP__ ||
      window.pywebview ||
      window.__ANISGUARD_PORT__ ||
      window.__ANISGUARD_DESKTOP_DIAGNOSTICS__,
    );
    const scope =
      typeof activeProjectScope === "string" && activeProjectScope
        ? activeProjectScope
        : null;
    return {
      session_id: presenceSessionId,
      action,
      state,
      focused: isFocused,
      client: isDesktop ? "desktop" : "browser",
      repo_scope: scope,
    };
  };

  const sendHeartbeat = (overrideState = null, action = "ping") => {
    const payload = getPresencePayload(overrideState, action);
    const token = window.__ANISGUARD_TOKEN__ || "";
    fetch("/api/presence", {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-AnisGuard-Token": token,
      },
      body: JSON.stringify(payload),
    }).catch((error) => {
      if (window.location.protocol !== "file:") {
        console.warn("Presence heartbeat request failed:", error);
      }
    });
  };

  document.addEventListener("visibilitychange", () => {
    const isVisible = document.visibilityState === "visible";
    sendHeartbeat(isVisible ? "active" : "background");
  });

  window.addEventListener("focus", () => sendHeartbeat("active"));
  window.addEventListener("blur", () => {
    if (document.visibilityState === "hidden") {
      sendHeartbeat("background");
    }
  });

  window.addEventListener("pagehide", () => {
    const token = window.__ANISGUARD_TOKEN__ || "";
    const payload = getPresencePayload("offline", "closing");
    const blob = new window.Blob([JSON.stringify(payload)], {
      type: "application/json",
    });
    if (navigator.sendBeacon) {
      navigator.sendBeacon(
        `/api/presence?token=${encodeURIComponent(token)}`,
        blob,
      );
    }
  });

  window.setInterval(() => {
    sendHeartbeat();
  }, HEARTBEAT_INTERVAL_MS);

  sendHeartbeat();
}

document.addEventListener("DOMContentLoaded", () => {
  initPresenceHeartbeat();
});

// ── In-Browser Folder and File Browser ──────────────────────────────────
let activeFolderBrowserTarget = null;
let currentBrowserPath = "";
let currentBrowserMode = "folder";
let browserFileUsesParent = false;
let folderBrowserRevision = 0;
let folderBrowserController;

function folderBrowserMessage(message, failed = false) {
  const status = document.createElement("p");
  status.className = `folder-browser-message${failed ? " is-error" : ""}`;
  status.setAttribute("role", "status");
  status.textContent = message;
  return status;
}

function folderBrowserItem(name, kind, activate) {
  const item = document.createElement("button");
  item.type = "button";
  item.className = `folder-browser-item is-${kind}`;
  item.setAttribute("role", "option");
  item.setAttribute("aria-selected", "false");
  item.setAttribute(
    "aria-label",
    kind === "more"
      ? "Show more items"
      : `${kind === "file" ? "Choose file" : "Open folder"} ${name}`,
  );
  item.tabIndex = -1;
  item.title = name;
  const icon = document.createElement("span");
  icon.className = "folder-browser-item-icon";
  icon.setAttribute("aria-hidden", "true");
  icon.textContent = kind === "more" ? "…" : kind === "file" ? "▤" : "▣";
  const label = document.createElement("span");
  label.className = "folder-browser-item-name";
  label.textContent = name;
  item.append(icon, label);
  item.addEventListener("click", activate);
  item.addEventListener("focus", () => {
    for (const option of item.parentElement.querySelectorAll('[role="option"]'))
      option.tabIndex = option === item ? 0 : -1;
  });
  return item;
}

function renderFolderBrowserPage(data, offset, list) {
  if (!offset) list.replaceChildren();
  else
    list
      .querySelectorAll(".folder-browser-page-note, .folder-browser-more")
      .forEach((node) => node.remove());
  let firstNew;
  const append = (name, kind, activate) => {
    const item = folderBrowserItem(name, kind, activate);
    firstNew ||= item;
    list.append(item);
  };
  if (!offset && data.parent)
    append(".. (Up to Parent)", "parent", () =>
      loadFolderBrowserContents(data.parent),
    );
  for (const directory of data.directories)
    append(directory.name, "directory", () =>
      loadFolderBrowserContents(directory.path),
    );
  const files = currentBrowserMode === "folder" ? [] : data.files;
  for (const file of files)
    append(file.name, "file", () => {
      if (currentBrowserPath)
        selectPathAndClose(
          browserFileUsesParent ? currentBrowserPath : file.path,
        );
    });
  if (!offset && !data.directories.length && !files.length)
    list.append(
      folderBrowserMessage(
        currentBrowserMode === "folder"
          ? "No subfolders. You can use this folder."
          : "No files or subfolders in this folder.",
      ),
    );
  const pageSize = Number(data.page_size || 150);
  const more =
    Number.isInteger(data.next_offset) &&
    data.next_offset > offset &&
    (data.total_directories > offset + pageSize ||
      (currentBrowserMode !== "folder" &&
        data.total_files > offset + pageSize));
  if (
    Number.isInteger(data.total_directories) &&
    Number.isInteger(data.total_files)
  ) {
    const folders = list.querySelectorAll(".is-directory").length;
    const shownFiles = list.querySelectorAll(".is-file").length;
    const note = folderBrowserMessage(
      `${folders} of ${data.total_directories} folders${currentBrowserMode === "folder" ? "" : ` · ${shownFiles} of ${data.total_files} files`}`,
    );
    note.classList.add("folder-browser-page-note");
    list.append(note);
  } else if (data.truncated) {
    list.append(
      folderBrowserMessage(
        "This backend limits the listing to 150 folders and 150 files. Type a full path in the main form to reach another item.",
      ),
    );
  }
  if (more) {
    const button = folderBrowserItem("Show more…", "more", () =>
      loadFolderBrowserContents(data.current, { offset: data.next_offset }),
    );
    button.classList.add("folder-browser-more");
    list.append(button);
  }
  if (!offset) {
    const first = list.querySelector('[role="option"]');
    if (first) first.tabIndex = 0;
  }
  return firstNew;
}

async function loadFolderBrowserContents(path, { offset = 0 } = {}) {
  const dialog = document.getElementById("folder-browser-dialog");
  const list = document.getElementById("folder-browser-list");
  const breadcrumbs = document.getElementById("folder-browser-breadcrumbs");
  if (!dialog?.open || !list) return;
  folderBrowserController?.abort();
  const controller = new window.AbortController();
  folderBrowserController = controller;
  const revision = ++folderBrowserRevision;
  const keepFocus =
    list === document.activeElement || list.contains(document.activeElement);
  const scrollTop = list.scrollTop;
  if (!offset) {
    currentBrowserPath = "";
    delete dialog.dataset.currentPath;
    delete dialog.dataset.parentPath;
    document.getElementById("folder-browser-select").disabled = true;
    document.getElementById("folder-browser-up").disabled = true;
    if (breadcrumbs) breadcrumbs.textContent = path || "Home folder";
    list.replaceChildren(folderBrowserMessage("Loading directory contents…"));
  } else {
    const more = list.querySelector(".folder-browser-more");
    if (more) more.disabled = true;
  }
  list.setAttribute("aria-busy", "true");
  try {
    const response = await fetch(
      `/api/fs-browse?path=${encodeURIComponent(path || "")}&offset=${offset}`,
      {
        headers: { "X-AnisGuard-Token": window.__ANISGUARD_TOKEN__ || "" },
        signal: controller.signal,
      },
    );
    const data = await response.json();
    if (revision !== folderBrowserRevision || !dialog.open) return;
    if (!response.ok) throw new Error(data.error || `HTTP ${response.status}`);
    if (
      typeof data.current !== "string" ||
      !Array.isArray(data.directories) ||
      !Array.isArray(data.files)
    )
      throw new Error("The backend did not return a directory listing.");
    if (offset && data.current !== currentBrowserPath)
      throw new Error(
        "The directory changed while loading more items. Reopen it before continuing.",
      );
    currentBrowserPath = data.current;
    dialog.dataset.currentPath = data.current;
    dialog.dataset.parentPath = data.parent || "";
    if (breadcrumbs) breadcrumbs.textContent = data.current;
    document.getElementById("folder-browser-select").disabled =
      currentBrowserMode === "file";
    document.getElementById("folder-browser-up").disabled = !data.parent;
    const firstNew = renderFolderBrowserPage(data, offset, list);
    if (offset) {
      list.scrollTop = scrollTop;
      if (keepFocus && firstNew) {
        firstNew.focus({ preventScroll: true });
        firstNew.scrollIntoView({ block: "nearest" });
      }
    } else if (keepFocus) list.focus({ preventScroll: true });
  } catch (error) {
    if (
      revision !== folderBrowserRevision ||
      error.name === "AbortError" ||
      !dialog.open
    )
      return;
    const message = folderBrowserMessage(
      `Could not load ${offset ? "more items" : "folder"}: ${error.message}`,
      true,
    );
    message.classList.add("folder-browser-page-note");
    if (!offset) list.replaceChildren(message);
    else list.append(message);
    if (keepFocus && !offset) list.focus({ preventScroll: true });
  } finally {
    if (revision === folderBrowserRevision) {
      list.setAttribute("aria-busy", "false");
      const more = list.querySelector(".folder-browser-more");
      if (more) more.disabled = false;
    }
  }
}

function selectPathAndClose(path) {
  const input = document.getElementById(activeFolderBrowserTarget);
  if (!path || !input) return;
  input.value = path;
  input.dispatchEvent(new Event("input", { bubbles: true }));
  input.dispatchEvent(new Event("change", { bubbles: true }));
  input.dispatchEvent(
    new CustomEvent("anisguard:folder-picked", {
      bubbles: true,
      detail: { path },
    }),
  );
  document.getElementById("folder-browser-dialog")?.close();
}

function setFolderBrowserMinimized(minimized) {
  const dialog = document.getElementById("folder-browser-dialog");
  // A minimized chooser is nonmodal so the owner can still use the main form.
  dialog.close();
  dialog.classList.toggle("is-minimized", minimized);
  dialog.classList.remove("is-maximized");
  const button = document.getElementById("folder-browser-minimize");
  button.setAttribute("aria-pressed", String(minimized));
  button.setAttribute(
    "aria-label",
    minimized ? "Restore folder chooser" : "Minimize folder chooser",
  );
  button.title = minimized ? "Restore chooser" : "Minimize";
  const maximize = document.getElementById("folder-browser-maximize");
  maximize.textContent = "⛶";
  maximize.title = "Maximize window";
  if (minimized) dialog.show();
  else dialog.showModal();
}

function openFolderBrowser(
  targetInputId,
  mode = "folder",
  fileUsesParent = false,
) {
  const dialog = document.getElementById("folder-browser-dialog");
  const input = document.getElementById(targetInputId);
  if (!dialog || !input) return;
  activeFolderBrowserTarget = targetInputId;
  currentBrowserMode = ["file", "both"].includes(mode) ? mode : "folder";
  browserFileUsesParent = fileUsesParent;
  document.getElementById("folder-browser-title").textContent =
    currentBrowserMode === "both"
      ? "Choose Folder or File"
      : currentBrowserMode === "file"
        ? "Choose File"
        : "Choose Project Folder";
  document.getElementById("folder-browser-hint").textContent = fileUsesParent
    ? "Open a folder and use it, or choose a file to use its containing folder."
    : currentBrowserMode === "file"
      ? "Open folders, then choose a file."
      : "Open a folder, then choose Use this folder.";
  document.getElementById("folder-browser-select").textContent =
    currentBrowserMode === "file" ? "CHOOSE A FILE ABOVE" : "USE THIS FOLDER";
  if (dialog.classList.contains("is-minimized"))
    setFolderBrowserMinimized(false);
  else if (!dialog.open) dialog.showModal();
  document.getElementById("folder-browser-list").focus({ preventScroll: true });
  void loadFolderBrowserContents(input.value.trim());
}

document.addEventListener("DOMContentLoaded", () => {
  const dialog = document.getElementById("folder-browser-dialog");
  if (!dialog) return;
  for (const id of ["folder-browser-close", "folder-browser-cancel"])
    document
      .getElementById(id)
      ?.addEventListener("click", () => dialog.close());
  dialog.addEventListener("close", () => {
    if (dialog.open) return; // Minimize/restore reopens synchronously.
    folderBrowserController?.abort();
    folderBrowserRevision++;
  });
  document
    .getElementById("folder-browser-maximize")
    ?.addEventListener("click", (event) => {
      if (dialog.classList.contains("is-minimized"))
        setFolderBrowserMinimized(false);
      const maximized = dialog.classList.toggle("is-maximized");
      event.currentTarget.textContent = maximized ? "❐" : "⛶";
      event.currentTarget.title = maximized
        ? "Restore window size"
        : "Maximize window";
      event.currentTarget.setAttribute("aria-pressed", String(maximized));
    });
  document
    .getElementById("folder-browser-minimize")
    ?.addEventListener("click", () =>
      setFolderBrowserMinimized(!dialog.classList.contains("is-minimized")),
    );
  document
    .getElementById("folder-browser-select")
    ?.addEventListener("click", () => {
      if (currentBrowserMode !== "file" && currentBrowserPath)
        selectPathAndClose(currentBrowserPath);
    });
  document
    .getElementById("folder-browser-up")
    ?.addEventListener("click", () => {
      if (dialog.dataset.parentPath)
        void loadFolderBrowserContents(dialog.dataset.parentPath);
    });
  document
    .getElementById("folder-browser-home")
    ?.addEventListener("click", () => loadFolderBrowserContents(""));
  document
    .getElementById("folder-browser-workspace")
    ?.addEventListener("click", () => loadFolderBrowserContents("."));
  document
    .getElementById("folder-browser-list")
    ?.addEventListener("keydown", (event) => {
      if (!["ArrowDown", "ArrowUp", "Home", "End"].includes(event.key)) return;
      const options = [
        ...event.currentTarget.querySelectorAll('[role="option"]'),
      ];
      if (!options.length) return;
      event.preventDefault();
      const current = options.indexOf(document.activeElement);
      const index =
        event.key === "Home"
          ? 0
          : event.key === "End"
            ? options.length - 1
            : event.key === "ArrowDown"
              ? Math.min(current + 1, options.length - 1)
              : Math.max(current - 1, 0);
      options[index].focus();
    });
});

document.addEventListener("click", (event) => {
  const button = event.target.closest?.("[data-pick-for]");
  if (button)
    openFolderBrowser(
      button.dataset.pickFor,
      button.dataset.pickMode,
      button.dataset.pickFileParent === "true",
    );
});
