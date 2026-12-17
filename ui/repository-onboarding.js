/**
 * AnisGuard Repository Onboarding Wizard (3 Simple Cards)
 * Standardized first-run setup:
 * Card 1: What is this repository? (Identity, purpose, entrypoints)
 * Card 2: What does it connect to? (Services, databases, protected paths, sensitive keys)
 * Card 3: What should the AI know before changing code? (Test cmd, build cmd, invariants)
 * Followed by deterministic preview diff, atomic apply with recovery receipt, and instant undo.
 */

(function () {
  "use strict";

  const JSON_HEADERS = () => ({
    "Content-Type": "application/json",
    "X-AnisGuard-Token": window.__ANISGUARD_TOKEN__ || "",
  });
  const RECOMMENDED_BASICS = new Set([
    "readme.md",
    "agents.md",
    "architecture.md",
  ]);
  const PROJECT_STARTER_PRESETS = {
    web_app: {
      label: "Web App / JS-TS",
      entrypoints: "src/index.ts, src/App.tsx, package.json",
      protectedPaths: [".git", ".env*", ".agents", "node_modules", "dist"],
      testCmd: "npm test",
      buildCmd: "npm run build",
      rules: [
        "Keep UI changes accessible and check responsive layouts before finishing",
        "Never commit secrets, .env files, or generated dist/ bundles",
      ],
    },
    python_service: {
      label: "Python Service / CLI",
      entrypoints: "src/main.py, app.py, pyproject.toml",
      protectedPaths: [".git", ".env*", ".agents", ".venv", "__pycache__"],
      testCmd: "pytest",
      buildCmd: "",
      rules: [
        "Keep dependencies minimal and run pytest after every behavioral edit",
        "Avoid mutating production configs or secrets outside test fixtures",
      ],
    },
    systems_native: {
      label: "Systems C / C++ / Rust",
      entrypoints: "src/main.cpp, src/main.rs, Makefile, Cargo.toml",
      protectedPaths: [".git", ".env*", ".agents", "build", "target"],
      testCmd: "make test",
      buildCmd: "make",
      rules: [
        "Compile cleanly with warnings enabled and verify memory/bounds safety",
        "Keep public ABI and binary compatibility intact unless asked",
      ],
    },
    monorepo: {
      label: "Monorepo / Multi-Service",
      entrypoints: "apps/, packages/, README.md",
      protectedPaths: [
        ".git",
        ".env*",
        ".agents",
        "node_modules",
        "dist",
        "build",
      ],
      testCmd: "npm test",
      buildCmd: "npm run build",
      rules: [
        "Keep edits scoped to the target package and check shared contract callers",
        "Document cross-package changes before merging",
      ],
    },
  };

  let currentStep = 1;
  let activePreview = null;
  let lastReceiptId = null;
  let repository = "";
  let pending = false;
  let pendingRead = null;
  let closeAfterRequest = false;
  let lastFocusedElement = null;
  let sourcesLoaded = false;

  function byId(id) {
    return document.getElementById(id);
  }

  function appendDescribedBy(control, noteId) {
    if (!control || !noteId) return;
    const ids = (control.getAttribute("aria-describedby") || "")
      .split(/\s+/)
      .filter(Boolean);
    if (!ids.includes(noteId)) {
      ids.push(noteId);
      control.setAttribute("aria-describedby", ids.join(" "));
    }
  }

  function createNoteElement(id, parts) {
    const note = document.createElement("p");
    note.id = id;
    note.className = "onb-helper-note";
    for (const part of parts) {
      if (typeof part === "string") {
        note.append(document.createTextNode(part));
      } else if (part && typeof part.code === "string") {
        const code = document.createElement("code");
        code.textContent = part.code;
        note.append(code);
      }
    }
    return note;
  }

  function ensureGuidanceStyles() {
    if (byId("onb-guidance-style") || !document.head) return;
    const style = document.createElement("style");
    style.id = "onb-guidance-style";
    style.textContent = [
      ".onb-helper-note{margin:0;padding:8px 10px;border-left:2px solid var(--cyan);border-radius:6px;background:var(--glass-sink);color:var(--text-2);font-size:0.78rem;line-height:1.45;overflow-wrap:anywhere;}",
      ".onb-helper-note code{font-family:var(--font-mono);font-size:0.74rem;color:var(--text-1);background:var(--glass-soft);padding:1px 5px;border-radius:4px;}",
      ".onb-markdown-guidance{display:flex;flex-direction:column;gap:8px;margin-top:8px;}",
      ".onb-markdown-actions{display:flex;flex-wrap:wrap;align-items:center;gap:8px;}",
      ".onb-basics-btn:focus-visible{outline:2px solid var(--cyan);outline-offset:2px;}",
      ".onb-basics-hint{font-size:0.75rem;color:var(--text-2);line-height:1.4;overflow-wrap:anywhere;}",
      ".onb-preset-box{display:flex;flex-direction:column;gap:6px;margin-bottom:12px;padding:10px 12px;border:1px solid var(--glass-brd);border-radius:8px;background:var(--glass-sink);}",
      ".onb-preset-box label{font-size:0.78rem;font-weight:700;color:var(--text-1);}",
      ".onb-preset-row{display:flex;flex-wrap:wrap;gap:8px;align-items:center;}",
      ".onb-preset-row select{flex:1 1 200px;min-width:0;padding:7px 9px;color:var(--text-1);background:var(--panel-bg,#17191c);border:1px solid var(--glass-brd);border-radius:6px;font:inherit;font-size:0.8rem;}",
      "@media (forced-colors:active){.onb-helper-note{border-left-color:Highlight;}}",
    ].join("\n");
    document.head.append(style);
  }

  function recommendedCheckboxes() {
    const list = byId("onb-markdown-files");
    if (!list) return [];
    return Array.from(list.querySelectorAll('input[type="checkbox"]')).filter(
      (input) =>
        RECOMMENDED_BASICS.has(
          input.value.replaceAll("\\", "/").trim().toLowerCase(),
        ),
    );
  }

  function updateBasicsButtonState() {
    const btn = byId("btn-onb-select-basics");
    const hint = byId("onb-basics-hint");
    const matches = recommendedCheckboxes();
    if (btn) btn.disabled = pending || matches.length === 0;
    if (hint) {
      if (!sourcesLoaded) {
        hint.textContent =
          "Ticks README.md, AGENTS.md, or ARCHITECTURE.md when present.";
      } else if (matches.length === 0) {
        hint.textContent =
          "No README.md, AGENTS.md, or ARCHITECTURE.md found in this list.";
      } else {
        hint.textContent = `Ticks ${matches.map((input) => input.value).join(", ")} below so you can review before Preview.`;
      }
    }
  }

  function selectRecommendedBasics() {
    if (pending) return;
    const matches = recommendedCheckboxes();
    const newlySelected = [];
    const alreadySelected = [];
    for (const input of matches) {
      if (input.checked) {
        alreadySelected.push(input.value);
      } else {
        input.checked = true;
        newlySelected.push(input.value);
      }
    }
    if (newlySelected.length) {
      activePreview = null;
      setStatus(
        `Selected ${newlySelected.join(", ")}. Review your choices before Preview.`,
      );
    } else if (alreadySelected.length) {
      setStatus(
        `Recommended overview files (${alreadySelected.join(", ")}) are already checked.`,
      );
    } else {
      setStatus(
        "No README.md, AGENTS.md, or ARCHITECTURE.md files were found in this list.",
      );
    }
    updateBasicsButtonState();
  }

  function mergeCommaList(existing, additions) {
    const items = String(existing || "")
      .split(",")
      .map((s) => s.trim())
      .filter(Boolean);
    const seen = new Set(items.map((s) => s.toLowerCase()));
    for (const item of additions) {
      if (!seen.has(item.toLowerCase())) {
        items.push(item);
        seen.add(item.toLowerCase());
      }
    }
    return items.join(", ");
  }

  function applyStarterPreset() {
    if (pending) return;
    const key = byId("onb-preset-select")?.value || "";
    const preset = PROJECT_STARTER_PRESETS[key];
    if (!preset) {
      setStatus(
        "Choose a project preset first, or leave Custom to edit manually.",
      );
      return;
    }
    const entryEl = byId("onb-input-entrypoints");
    if (entryEl && !entryEl.value.trim()) entryEl.value = preset.entrypoints;
    const protEl = byId("onb-input-protected");
    if (protEl) {
      protEl.value = mergeCommaList(protEl.value, preset.protectedPaths);
    }
    const testEl = byId("onb-input-test-cmd");
    if (testEl && !testEl.value.trim() && preset.testCmd) {
      testEl.value = preset.testCmd;
    }
    const buildEl = byId("onb-input-build-cmd");
    if (buildEl && !buildEl.value.trim() && preset.buildCmd) {
      buildEl.value = preset.buildCmd;
    }
    const rulesEl = byId("onb-input-rules");
    if (rulesEl) {
      const existingLines = rulesEl.value
        .split("\n")
        .map((s) => s.trim())
        .filter(Boolean);
      const seen = new Set(existingLines.map((s) => s.toLowerCase()));
      for (const rule of preset.rules) {
        if (!seen.has(rule.toLowerCase())) existingLines.push(rule);
      }
      rulesEl.value = existingLines.join("\n");
    }
    activePreview = null;
    setStatus(
      `Merged ${preset.label} suggestions into editable fields (no files moved). Review Cards 1–3 before Preview.`,
    );
  }

  function ensureGuidanceUI() {
    ensureGuidanceStyles();

    const card1 = byId("onb-card-1");
    if (card1 && !byId("onb-preset-box")) {
      const box = document.createElement("div");
      box.id = "onb-preset-box";
      box.className = "onb-preset-box";
      const label = document.createElement("label");
      label.htmlFor = "onb-preset-select";
      label.textContent = "Starter Layout Preset (optional · editable)";
      const row = document.createElement("div");
      row.className = "onb-preset-row";
      const sel = document.createElement("select");
      sel.id = "onb-preset-select";
      const customOpt = document.createElement("option");
      customOpt.value = "";
      customOpt.textContent = "Custom / auto-detected (keep current fields)";
      sel.append(customOpt);
      for (const [key, preset] of Object.entries(PROJECT_STARTER_PRESETS)) {
        const opt = document.createElement("option");
        opt.value = key;
        opt.textContent = preset.label;
        sel.append(opt);
      }
      const btn = document.createElement("button");
      btn.type = "button";
      btn.id = "btn-onb-apply-preset";
      btn.className = "btn-subtle onb-basics-btn";
      btn.textContent = "Merge Preset Suggestions";
      btn.addEventListener("click", applyStarterPreset);
      row.append(sel, btn);
      const note = createNoteElement("onb-preset-note", [
        "Suggests common entrypoints, protected folders, commands, and starter rules without moving or altering any existing project files.",
      ]);
      box.append(label, row, note);
      card1.insertBefore(box, card1.firstChild);
    }

    const markdownList = byId("onb-markdown-files");
    if (markdownList?.parentElement && !byId("onb-markdown-guidance")) {
      const guidance = document.createElement("div");
      guidance.id = "onb-markdown-guidance";
      guidance.className = "onb-markdown-guidance";

      const note = createNoteElement("onb-markdown-permission-note", [
        "Files start unchecked on purpose so AnisGuard never copies anything into AI memory without your permission.",
      ]);
      const actions = document.createElement("div");
      actions.className = "onb-markdown-actions";

      const basicsBtn = document.createElement("button");
      basicsBtn.type = "button";
      basicsBtn.id = "btn-onb-select-basics";
      basicsBtn.className = "btn-subtle onb-basics-btn";
      basicsBtn.textContent = "Select Recommended Basics";
      basicsBtn.addEventListener("click", selectRecommendedBasics);

      const hint = document.createElement("span");
      hint.id = "onb-basics-hint";
      hint.className = "onb-basics-hint";
      appendDescribedBy(basicsBtn, "onb-basics-hint");

      actions.append(basicsBtn, hint);
      guidance.append(note, actions);
      markdownList.parentElement.insertBefore(guidance, markdownList);
    }

    const card2 = byId("onb-card-2");
    const servicesInput = byId("onb-input-services");
    const databasesInput = byId("onb-input-databases");
    if (card2 && !byId("onb-note-stack")) {
      const stackNote = createNoteElement("onb-note-stack", [
        "Leave blank for local-only apps! Only list external services (like Postgres or Stripe) so future AIs don't guess the wrong stack.",
      ]);
      const servicesGroup = servicesInput?.closest(".onb-field-group");
      card2.insertBefore(stackNote, servicesGroup || card2.firstChild);
    }
    appendDescribedBy(servicesInput, "onb-note-stack");
    appendDescribedBy(databasesInput, "onb-note-stack");

    const envKeysInput = byId("onb-input-envkeys");
    if (envKeysInput?.parentElement && !byId("onb-note-envkeys")) {
      const envNote = createNoteElement("onb-note-envkeys", [
        "List environment variable NAMES only (e.g. ",
        { code: "OPENAI_API_KEY" },
        ") — never paste real secrets. This teaches the AI which names are off-limits.",
      ]);
      envKeysInput.parentElement.insertBefore(envNote, envKeysInput);
    }
    appendDescribedBy(envKeysInput, "onb-note-envkeys");

    const card3 = byId("onb-card-3");
    const testCmdInput = byId("onb-input-test-cmd");
    const buildCmdInput = byId("onb-input-build-cmd");
    if (card3 && !byId("onb-note-commands")) {
      const cmdNote = createNoteElement("onb-note-commands", [
        "The exact terminal command the AI should run to verify its work (e.g. ",
        { code: "pytest" },
        " or ",
        { code: "npm test" },
        " / ",
        { code: "make build" },
        ").",
      ]);
      const testGroup = testCmdInput?.closest(".onb-field-group");
      card3.insertBefore(cmdNote, testGroup || card3.firstChild);
    }
    appendDescribedBy(testCmdInput, "onb-note-commands");
    appendDescribedBy(buildCmdInput, "onb-note-commands");

    const rulesInput = byId("onb-input-rules");
    if (rulesInput?.parentElement && !byId("onb-note-rules")) {
      const rulesNote = createNoteElement("onb-note-rules", [
        "Your personal ground rules saved into Project Genesis so every AI session respects them from Turn 1.",
      ]);
      rulesInput.parentElement.insertBefore(rulesNote, rulesInput);
    }
    appendDescribedBy(rulesInput, "onb-note-rules");

    updateBasicsButtonState();
  }

  function getActiveRepoScope(fromGuidedView) {
    const guided = byId("guided-workspace-input")?.value?.trim();
    if (fromGuidedView && guided) return guided;
    return (
      byId("active-project-select")?.value?.trim() ||
      guided ||
      new window.URLSearchParams(window.location.search).get("dir")?.trim() ||
      window.__ANISGUARD_REPO_SCOPE__ ||
      ""
    );
  }

  async function openWizard(event) {
    const dialog = byId("onboarding-modal-backdrop");
    if (!dialog || dialog.open) return;

    ensureGuidanceUI();
    repository = getActiveRepoScope(
      event.currentTarget.id === "btn-guided-onboarding",
    );
    lastFocusedElement = event.currentTarget;
    currentStep = 1;
    activePreview = null;
    lastReceiptId = null;
    byId("onb-repo-path").textContent = repository || "No project selected";
    byId("onb-undo-status").textContent = "";
    byId("onb-help").hidden = true;
    byId("btn-onb-help").setAttribute("aria-expanded", "false");
    populateFields({});
    showSources(null);
    dialog.showModal();
    updateStepUI();
    document.dispatchEvent(
      new window.CustomEvent("anisguard:context-setup-project", {
        detail: { repo_scope: repository },
      }),
    );

    if (!repository) {
      setStatus("Choose a project folder to continue.");
      return;
    }

    await request("inspect", {}, "Looking for project files…", (data) => {
      populateFields(data.cards);
      showSources(data);
      setStatus("Review the suggestions or add your own.");
    });
  }

  function closeWizard() {
    if (pending && !pendingRead) return;
    pendingRead?.abort();
    pendingRead = null;
    pending = false;
    byId("onboarding-modal-backdrop").close();
  }

  function showSources(data) {
    sourcesLoaded = Boolean(data);
    const details = byId("onb-sources-banner");
    details.open = false;
    const list = byId("onb-markdown-files");
    list.replaceChildren();
    byId("onb-input-markdown").value = "";
    byId("onb-entry-found").textContent = "";
    byId("onb-sources-text").textContent = "";
    byId("onb-docs-status").textContent = "";
    if (!data) {
      updateBasicsButtonState();
      return;
    }

    const consulted = data.sources_consulted || [];
    const entrypoints = data.cards?.identity?.entrypoints || [];
    const markdown = data.markdown_files || [];
    details.open = markdown.length > 0;
    byId("onb-entry-found").textContent = entrypoints.length
      ? "Suggested from files found in this project."
      : "No common entry points found. Add any you know.";
    byId("onb-sources-text").textContent = consulted.length
      ? `Checked ${consulted.join(", ")} for suggestions.`
      : "No standard project files supplied suggestions.";
    const scope = "in the project root and docs folder";
    byId("onb-docs-status").textContent = markdown.length
      ? `${markdown.length} Markdown ${markdown.length === 1 ? "file" : "files"} found ${scope}. Select any to reference.`
      : `No Markdown files found ${scope}.`;
    if (data.markdown_scan_limited) {
      byId("onb-docs-status").textContent +=
        " The scan shows a limited set. Add other paths below.";
    }
    for (const path of markdown) {
      const label = document.createElement("label");
      const input = document.createElement("input");
      input.type = "checkbox";
      input.value = path;
      const code = document.createElement("code");
      code.textContent = path;
      label.append(input, code);
      list.appendChild(label);
    }
    updateBasicsButtonState();
  }

  async function request(action, fields, message, complete) {
    if (!repository || pending) return;
    const read =
      action === "inspect" || action === "preview"
        ? new window.AbortController()
        : null;
    pendingRead = read;
    pending = true;
    updateStepUI({ resetScroll: false });
    setStatus(message);
    try {
      const response = await fetch(`/api/repository-onboarding/${action}`, {
        method: "POST",
        headers: JSON_HEADERS(),
        body: JSON.stringify({ repo_scope: repository, ...fields }),
        signal: read?.signal,
      });
      const data = await response.json();
      if (read?.signal.aborted) return;
      const recoverable =
        action === "apply" &&
        data.status === "apply_incomplete" &&
        data.receipt_id;
      if (!recoverable && (!response.ok || !data.success)) {
        setStatus(
          data.error || data.reason || "The request could not be completed.",
        );
        return;
      }
      if (recoverable) closeAfterRequest = false;
      complete(data);
    } catch (error) {
      if (!read?.signal.aborted)
        setStatus(`The request failed. ${error.message}`);
    } finally {
      if (!read?.signal.aborted) {
        pendingRead = null;
        pending = false;
        updateStepUI({ resetScroll: false });
        if (closeAfterRequest) {
          closeAfterRequest = false;
          closeWizard();
        }
      }
    }
  }

  function populateFields(cards) {
    if (!cards) return;
    const ident = cards.identity || {};
    const conn = cards.connections || {};
    const inv = cards.invariants || {};

    if (byId("onb-input-name")) byId("onb-input-name").value = ident.name || "";
    if (byId("onb-input-purpose"))
      byId("onb-input-purpose").value = ident.purpose || "";
    if (byId("onb-input-entrypoints")) {
      byId("onb-input-entrypoints").value = Array.isArray(ident.entrypoints)
        ? ident.entrypoints.join(", ")
        : ident.entrypoints || "";
    }

    if (byId("onb-input-services")) {
      byId("onb-input-services").value = Array.isArray(conn.external_services)
        ? conn.external_services.join(", ")
        : conn.external_services || "";
    }
    if (byId("onb-input-databases")) {
      byId("onb-input-databases").value = Array.isArray(conn.databases)
        ? conn.databases.join(", ")
        : conn.databases || "";
    }
    if (byId("onb-input-protected")) {
      byId("onb-input-protected").value = Array.isArray(conn.protected_paths)
        ? conn.protected_paths.join(", ")
        : conn.protected_paths || ".git, .env*, .agents";
    }
    if (byId("onb-input-envkeys")) {
      byId("onb-input-envkeys").value = Array.isArray(conn.sensitive_env_keys)
        ? conn.sensitive_env_keys.join(", ")
        : conn.sensitive_env_keys || "";
    }

    if (byId("onb-input-test-cmd"))
      byId("onb-input-test-cmd").value = inv.test_command || "";
    if (byId("onb-input-build-cmd"))
      byId("onb-input-build-cmd").value = inv.build_command || "";
    if (byId("onb-input-rules")) {
      byId("onb-input-rules").value = Array.isArray(inv.rules)
        ? inv.rules.join("\n")
        : inv.rules || "";
    }
  }

  function collectCardsFromUI() {
    const parseList = (str) =>
      str
        ? str
            .split(",")
            .map((s) => s.trim())
            .filter(Boolean)
        : [];
    const parseLines = (str) =>
      str
        ? str
            .split("\n")
            .map((s) => s.trim())
            .filter(Boolean)
        : [];

    return {
      identity: {
        name: byId("onb-input-name")?.value?.trim() || "",
        purpose: byId("onb-input-purpose")?.value?.trim() || "",
        entrypoints: parseList(byId("onb-input-entrypoints")?.value),
        markdown_files: [
          ...new Set([
            ...Array.from(
              byId("onb-markdown-files").querySelectorAll("input:checked"),
              (input) => input.value,
            ),
            ...parseLines(byId("onb-input-markdown").value),
          ]),
        ],
      },
      connections: {
        external_services: parseList(byId("onb-input-services")?.value),
        databases: parseList(byId("onb-input-databases")?.value),
        protected_paths: parseList(byId("onb-input-protected")?.value),
        sensitive_env_keys: parseList(byId("onb-input-envkeys")?.value),
      },
      invariants: {
        test_command: byId("onb-input-test-cmd")?.value?.trim() || "",
        build_command: byId("onb-input-build-cmd")?.value?.trim() || "",
        rules: parseLines(byId("onb-input-rules")?.value),
      },
    };
  }

  function updateStepUI({ resetScroll = true } = {}) {
    const card1 = byId("onb-card-1");
    const card2 = byId("onb-card-2");
    const card3 = byId("onb-card-3");
    const previewView = byId("onb-view-preview");
    const resultView = byId("onb-view-result");

    const prevBtn = byId("btn-onb-prev");
    const nextBtn = byId("btn-onb-next");
    const previewBtn = byId("btn-onb-preview");
    const applyBtn = byId("btn-onb-apply");
    const doneBtn = byId("btn-onb-done");

    if (card1) card1.hidden = currentStep !== 1;
    if (card2) card2.hidden = currentStep !== 2;
    if (card3) card3.hidden = currentStep !== 3;
    if (previewView) previewView.hidden = currentStep !== 4;
    if (resultView) resultView.hidden = currentStep !== 5;

    // Stepper pills
    document.querySelectorAll(".onb-step-pill").forEach((pill) => {
      const step = parseInt(pill.getAttribute("data-step"), 10);
      pill.classList.toggle("is-active", step === currentStep);
      pill.classList.toggle("is-completed", step < currentStep);
      pill.disabled = pending || currentStep === 5;
      if (step === currentStep) pill.setAttribute("aria-current", "step");
      else pill.removeAttribute("aria-current");
    });

    // Buttons
    if (prevBtn) {
      prevBtn.disabled = pending || currentStep === 1 || currentStep === 5;
      prevBtn.hidden = currentStep === 5;
    }

    if (nextBtn) {
      nextBtn.hidden = currentStep >= 3;
      nextBtn.disabled = pending || !repository;
      if (currentStep === 1) nextBtn.textContent = "Next · Connections";
      if (currentStep === 2) nextBtn.textContent = "Next · Rules and checks";
    }

    if (previewBtn) {
      previewBtn.hidden = currentStep !== 3;
      previewBtn.disabled = pending || !repository;
    }

    if (applyBtn) {
      applyBtn.hidden = currentStep !== 4;
      applyBtn.disabled = pending || !activePreview;
    }

    if (doneBtn) {
      doneBtn.hidden = currentStep !== 5;
    }
    byId("btn-onb-undo").disabled = pending || !lastReceiptId;
    byId("btn-onboarding-close").disabled = pending && !pendingRead;
    for (const field of byId("onb-scroll").querySelectorAll(
      "input, textarea",
    )) {
      field.disabled = pending;
    }
    updateBasicsButtonState();
    if (resetScroll) byId("onb-scroll").scrollTop = 0;
  }

  function goToStep(step) {
    currentStep = step;
    updateStepUI();
    byId("onb-scroll").focus({ preventScroll: true });
  }

  function setStatus(msg) {
    const st = byId("onb-status-text");
    if (st) st.textContent = msg;
  }

  function generatePreview() {
    request(
      "preview",
      { cards: collectCardsFromUI() },
      "Preparing preview…",
      (preview) => {
        activePreview = preview;
        renderDiffs(preview);
        goToStep(4);
        setStatus("Review these changes before applying.");
      },
    );
  }

  function renderDiffs(preview) {
    const container = byId("onb-preview-diff-container");
    const badge = byId("onb-preview-id-badge");
    if (badge) badge.textContent = preview.preview_id;
    if (!container) return;

    container.innerHTML = "";
    preview.targets.forEach((target) => {
      const block = document.createElement("div");
      block.className = "onb-diff-file";

      const header = document.createElement("div");
      header.className = "onb-diff-file-header";
      const path = document.createElement("strong");
      path.textContent = target.relative_path;
      const change = document.createElement("span");
      change.textContent = target.unchanged
        ? "Unchanged"
        : target.exists
          ? "Update"
          : "Create";
      header.append(path, change);
      block.appendChild(header);

      const pre = document.createElement("pre");
      pre.className = "onb-diff-code";
      pre.textContent = target.diff || "No changes";
      block.appendChild(pre);

      container.appendChild(block);
    });
  }

  function applyOnboarding() {
    if (!activePreview) return;
    const fields = {
      preview: activePreview,
      preview_ack: activePreview.preview_id,
    };
    request("apply", fields, "Saving project context…", showApplyResult);
  }

  function showApplyResult(result) {
    const incomplete = result.status === "apply_incomplete";
    lastReceiptId = result.receipt_id || null;
    byId("onb-result-heading").textContent = incomplete
      ? "Context setup stopped"
      : result.status === "unchanged"
        ? "Project context is already saved"
        : "Project context saved";
    byId("onb-result-message").textContent = incomplete
      ? result.error
      : result.message || "";
    byId("onb-receipt-id-code").textContent = lastReceiptId || "";
    byId("onb-receipt-id-code").parentElement.hidden = !lastReceiptId;
    byId("btn-onb-undo").parentElement.hidden = !lastReceiptId;
    const icon = byId("onb-view-result").querySelector(".onb-result-icon");
    icon.textContent = incomplete ? "!" : "✓";
    icon.setAttribute("aria-hidden", "true");
    goToStep(5);
    setStatus("");
  }

  function undoOnboarding() {
    if (!lastReceiptId) return;
    request("reverse", { receipt_id: lastReceiptId }, "Undoing setup…", () => {
      lastReceiptId = null;
      byId("onb-result-heading").textContent = "Context setup undone";
      byId("onb-result-message").textContent = "";
      byId("onb-view-result").querySelector(".onb-result-icon").textContent =
        "✓";
      byId("onb-undo-status").textContent =
        "Successfully reversed. Previous files restored.";
      byId("btn-onb-done").focus({ preventScroll: true });
      setStatus("");
    });
  }

  function initListeners() {
    ensureGuidanceUI();
    const scrollArea = byId("onb-scroll");
    const invalidatePreview = () => {
      if (currentStep <= 3) activePreview = null;
    };
    scrollArea?.addEventListener("input", invalidatePreview);
    scrollArea?.addEventListener("change", invalidatePreview);

    // Open trigger buttons
    byId("btn-open-onboarding")?.addEventListener("click", openWizard);
    byId("btn-guided-onboarding")?.addEventListener("click", openWizard);

    const dialog = byId("onboarding-modal-backdrop");
    byId("btn-onboarding-close").addEventListener("click", closeWizard);
    dialog.addEventListener("click", (event) => {
      if (event.target === dialog) closeWizard();
    });
    dialog.addEventListener("cancel", (event) => {
      event.preventDefault();
      closeWizard();
    });
    dialog.addEventListener("close", () => {
      if (!dialog.open) {
        document.dispatchEvent(
          new window.CustomEvent("anisguard:context-setup-project", {
            detail: { repo_scope: "" },
          }),
        );
        lastFocusedElement?.focus({ preventScroll: true });
      }
    });
    document.addEventListener("anisguard:active-project-changed", (event) => {
      if (!dialog.open || event.detail?.repo_scope === repository) return;
      if (pending && !pendingRead) closeAfterRequest = true;
      else closeWizard();
    });
    byId("btn-onb-help").addEventListener("click", (event) => {
      const help = byId("onb-help");
      help.hidden = !help.hidden;
      event.currentTarget.setAttribute("aria-expanded", String(!help.hidden));
      if (!help.hidden) byId("onb-scroll").scrollTop = 0;
    });

    byId("btn-onb-prev")?.addEventListener("click", () =>
      goToStep(currentStep - 1),
    );
    byId("btn-onb-next")?.addEventListener("click", () =>
      goToStep(currentStep + 1),
    );

    byId("btn-onb-preview")?.addEventListener("click", generatePreview);
    byId("btn-onb-apply")?.addEventListener("click", applyOnboarding);
    byId("btn-onb-undo")?.addEventListener("click", undoOnboarding);
    byId("btn-onb-done")?.addEventListener("click", closeWizard);

    // Onboarding context budget quick presets
    byId("onb-budget-presets")
      ?.querySelectorAll(".btn-budget-preset")
      .forEach((btn) => {
        btn.addEventListener("click", () => {
          byId("onb-budget-presets")
            ?.querySelectorAll(".btn-budget-preset")
            .forEach((b) => b.classList.remove("active"));
          btn.classList.add("active");
          const bytes = Number(btn.dataset.bytes);
          const continuityInput = byId("continuity-packet-bytes");
          if (continuityInput) {
            continuityInput.value = bytes;
            window.saveFeatureConfig?.();
          }
        });
      });

    // Stepper pills direct click (only for steps 1-3)
    document.querySelectorAll(".onb-step-pill").forEach((pill) => {
      pill.addEventListener("click", () => {
        const step = parseInt(pill.getAttribute("data-step"), 10);
        if (step >= 1 && step <= 3) {
          goToStep(step);
        }
      });
    });
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", initListeners);
  } else {
    initListeners();
  }
})();
