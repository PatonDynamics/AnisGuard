/* Read-only projection of the canonical application programme. No task execution. */
(() => {
  "use strict";
  let dialog;
  let report;
  let filter;
  let search;
  let list;
  let summary;
  let current;
  let refresh;
  let count;
  let progress;
  let guidancePanel;
  let guidanceStatus;
  let guidanceScope;
  let guidanceMode;
  let guidanceModeNote;
  let guidancePreview;
  let guidanceChanges;
  let guidanceApply;
  let guidanceUndo;
  let guidanceCopyStatus;
  let guidance = null;
  let guidanceDraft = null;
  let guidancePending = null;
  let guidanceReceipt = null;
  let guidanceRequest = 0;
  let request = 0;
  let projectPlanSection;
  let projectPlanScopeEl;
  let projectPlanStatusEl;
  let projectPlanListEl;
  let projectPlanForm;
  let projectPlanTitleInput;
  let projectPlanPriorityInput;
  let projectPlanNotesInput;
  let projectPlanAddBtn;
  let projectPlanBusy = false;

  function activeWorkPlanScope() {
    return (
      document.getElementById("active-project-select")?.value?.trim() ||
      document.getElementById("guided-workspace-input")?.value?.trim() ||
      new window.URLSearchParams(window.location.search).get("dir")?.trim() ||
      window.localStorage.getItem("anisguard_active_project")?.trim() ||
      ""
    );
  }

  function workPlanHeaders() {
    return {
      "Content-Type": "application/json",
      "X-AnisGuard-Token": window.__ANISGUARD_TOKEN__ || "",
    };
  }

  function renderProjectPlan(plan) {
    if (!projectPlanSection) return;
    const scope = plan?.repo_scope || activeWorkPlanScope();
    projectPlanScopeEl.textContent = scope || "No project folder selected";
    projectPlanListEl.replaceChildren();
    const canEdit = Boolean(plan?.supported && scope);
    projectPlanTitleInput.disabled = !canEdit || projectPlanBusy;
    projectPlanPriorityInput.disabled = !canEdit || projectPlanBusy;
    projectPlanNotesInput.disabled = !canEdit || projectPlanBusy;
    projectPlanAddBtn.disabled = !canEdit || projectPlanBusy;
    if (!canEdit) {
      projectPlanStatusEl.textContent =
        plan?.error ||
        "Select a coding project folder above to track per-project tasks locally (saved outside git in .agents/working/work-plan-v1.json).";
      return;
    }
    const items = Array.isArray(plan.items) ? plan.items : [];
    const counts = plan.counts || {
      total: items.length,
      done: items.filter((i) => i.status === "done").length,
    };
    projectPlanStatusEl.textContent = items.length
      ? `${counts.total} task${counts.total === 1 ? "" : "s"} · ${counts.done || 0} done · saved in ${plan.storage_path} (git-ignored)`
      : `No project tasks yet. Add tasks below — stored in ${plan.storage_path} so your git tree stays clean.`;
    for (const item of items) {
      const row = element("article", undefined, "wp-project-item");
      row.dataset.status = item.status;
      const head = element("div", undefined, "wp-project-item-head");
      const titleWrap = element("div", undefined, "wp-project-item-title-wrap");
      titleWrap.append(
        element("span", item.id, "wp-id"),
        element(
          "span",
          item.priority,
          `wp-priority wp-priority-${item.priority}`,
        ),
        element("strong", item.title, "wp-project-item-title"),
      );
      const actions = element("div", undefined, "wp-project-item-actions");
      const statusSel = element(
        "select",
        undefined,
        "wp-project-status-select",
      );
      statusSel.setAttribute("aria-label", `Status for ${item.title}`);
      for (const [val, label] of [
        ["todo", "To do"],
        ["in_progress", "In progress"],
        ["done", "Done"],
        ["blocked", "Blocked"],
      ]) {
        const opt = element("option", label);
        opt.value = val;
        statusSel.append(opt);
      }
      statusSel.value = item.status;
      statusSel.disabled = projectPlanBusy;
      statusSel.addEventListener(
        "change",
        () =>
          void mutateProjectPlan({
            action: "update",
            id: item.id,
            status: statusSel.value,
          }),
      );
      const delBtn = element("button", "Remove", "wp-project-remove-btn");
      delBtn.type = "button";
      delBtn.disabled = projectPlanBusy;
      delBtn.setAttribute("aria-label", `Remove ${item.title}`);
      delBtn.addEventListener(
        "click",
        () => void mutateProjectPlan({ action: "delete", id: item.id }),
      );
      actions.append(statusSel, delBtn);
      head.append(titleWrap, actions);
      row.append(head);
      if (item.notes) {
        row.append(element("p", item.notes, "wp-project-item-notes"));
      }
      projectPlanListEl.append(row);
    }
  }

  async function mutateProjectPlan(payload) {
    const scope = activeWorkPlanScope();
    if (!scope || projectPlanBusy) return;
    projectPlanBusy = true;
    projectPlanStatusEl.textContent = "Saving project work plan…";
    try {
      const response = await fetch("/api/programme", {
        method: "POST",
        headers: workPlanHeaders(),
        body: JSON.stringify({ repo_scope: scope, ...payload }),
      });
      const data = await response.json();
      if (!response.ok || !data.success || !data.project_plan) {
        throw new Error(data.error || "Could not save project work plan.");
      }
      if (payload.action === "add") {
        projectPlanTitleInput.value = "";
        projectPlanNotesInput.value = "";
        projectPlanPriorityInput.value = "normal";
      }
      projectPlanBusy = false;
      renderProjectPlan(data.project_plan);
    } catch (error) {
      projectPlanBusy = false;
      projectPlanStatusEl.textContent = error.message;
      if (report?.project_plan) renderProjectPlan(report.project_plan);
    }
  }

  function element(tag, text, className) {
    const node = document.createElement(tag);
    if (text !== undefined) node.textContent = String(text);
    if (className) node.className = className;
    return node;
  }

  function display(value) {
    if (value === null || value === undefined || value === "") return "—";
    if (typeof value === "object") return JSON.stringify(value);
    return String(value);
  }

  function percentage(value) {
    if (value === null || value === undefined || value === "") return "";
    const text = display(value);
    return text.endsWith("%") ? text : `${text}%`;
  }

  function labeledValue(label, value, className) {
    const wrapper = element("div", undefined, className || "wp-field");
    wrapper.append(element("strong", label), element("p", display(value)));
    return wrapper;
  }

  function addReferences(parent, references, title = "Evidence") {
    if (references === null || references === undefined || references === "")
      return;
    const items = Array.isArray(references) ? references : [references];
    if (items.length === 0) return;
    const block = element("div", undefined, "wp-evidence");
    block.append(element("strong", title));
    const list = element("ul");
    for (const reference of items) {
      let text = reference;
      if (reference && typeof reference === "object") {
        text = reference.path || JSON.stringify(reference);
        const line = reference.line_start ?? reference.line;
        if (line !== undefined) text = `${text}:${line}`;
      }
      list.append(element("li", display(text)));
    }
    block.append(list);
    parent.append(block);
  }

  function progressProblem(data) {
    const progressData = data?.progress;
    if (progressData === null || progressData === undefined)
      return "Acceptance tracking is not available from the programme API.";
    if (typeof progressData !== "object" || Array.isArray(progressData))
      return "Acceptance tracking from the programme API is malformed.";
    const metric = progressData?.metric;
    const outcomes = progressData?.outcomes;
    const comparison = progressData?.comparison;
    const snapshots = progressData?.snapshots;
    if (
      !metric ||
      typeof metric !== "object" ||
      Array.isArray(metric) ||
      !Array.isArray(outcomes) ||
      outcomes.length !== 4 ||
      !comparison ||
      typeof comparison !== "object" ||
      Array.isArray(comparison) ||
      !Array.isArray(snapshots) ||
      !Number.isInteger(metric.accepted) ||
      !Number.isInteger(metric.total) ||
      !Number.isFinite(metric.percent) ||
      typeof metric.as_of !== "string" ||
      !/^\d{4}-\d{2}-\d{2}$/.test(metric.as_of)
    )
      return "Saved owner-acceptance metrics are missing or inconsistent.";
    const expectedIds = ["T707", "T708", "T709", "T710"];
    if (
      outcomes.some(
        (item, index) =>
          !item ||
          typeof item !== "object" ||
          item.task_id !== expectedIds[index] ||
          typeof item.accepted !== "boolean",
      )
    )
      return "Saved owner-outcome records are missing or out of order.";
    const accepted = outcomes.filter((item) => item.accepted).length;
    const from = snapshots.find(
      (item) =>
        item && typeof item === "object" && item.date === comparison.from,
    );
    const to = snapshots.find(
      (item) => item && typeof item === "object" && item.date === comparison.to,
    );
    const consistent =
      Boolean(from && to) &&
      metric.total === outcomes.length &&
      metric.accepted === accepted &&
      metric.percent >= 0 &&
      metric.percent <= 100 &&
      metric.percent === Math.round((accepted / outcomes.length) * 100) &&
      (comparison.accepted_from === null ||
        Number.isInteger(comparison.accepted_from)) &&
      Number.isInteger(comparison.accepted_to) &&
      (comparison.percent_from === null ||
        Number.isFinite(comparison.percent_from)) &&
      Number.isFinite(comparison.percent_to) &&
      comparison.accepted_from === from.accepted &&
      comparison.accepted_to === to.accepted &&
      comparison.percent_from === from.percent &&
      comparison.percent_to === to.percent &&
      comparison.delta_percentage_points ===
        (comparison.percent_from === null
          ? null
          : comparison.percent_to - comparison.percent_from);
    return consistent
      ? null
      : "Saved owner-acceptance metrics are missing or inconsistent.";
  }

  const guidanceModes = [
    ["off", "Off"],
    ["context", "Reference only"],
    ["linear", "Linear guidance"],
  ];

  function guidanceMessage(message, error = false) {
    guidanceStatus.textContent = message;
    guidanceStatus.classList.toggle("wp-guidance-error", error);
  }

  function renderGuidance() {
    guidanceChanges.replaceChildren();
    guidancePreview.disabled = !guidance?.supported;
    guidanceApply.disabled = true;
    guidanceUndo.disabled = !guidanceReceipt;
    guidanceMode.disabled = !guidance?.supported;
    if (!guidance) {
      guidanceScope.textContent = "Repository scope not yet verified.";
      guidanceMessage("Reading this repository's saved task-guidance setting…");
      return;
    }
    guidanceScope.textContent =
      guidance.repo_scope || "Repository scope unavailable.";
    if (!guidance.supported) {
      guidanceMode.disabled = true;
      guidanceMessage(
        guidance.reason ||
          "Saved task guidance is not available from this server.",
        true,
      );
      return;
    }
    const validModes = Array.isArray(guidance.modes)
      ? guidance.modes.filter((item) =>
          guidanceModes.some(([id]) => id === item?.id),
        )
      : [];
    guidanceMode.replaceChildren();
    for (const [id, label] of guidanceModes) {
      if (!validModes.some((item) => item.id === id)) continue;
      const option = element("option", label);
      option.value = id;
      guidanceMode.append(option);
    }
    if (!guidanceModes.some(([id]) => id === guidance.mode)) {
      guidanceMessage(
        "The saved task-guidance mode is missing or invalid.",
        true,
      );
      guidanceMode.disabled = true;
      return;
    }
    if (!guidanceDraft) guidanceDraft = guidance.mode;
    guidanceMode.value = guidanceDraft;
    guidanceModeNote.textContent =
      {
        off: "Automatic task-plan steering is off. The saved plan remains available.",
        context:
          "Show the current plan and evidence without directing your next move.",
        linear:
          "Suggest the agreed return point when work veers; your current request takes priority.",
      }[guidanceDraft] || "Choose a saved task-guidance mode.";
    const scopeLabel =
      guidance.scope === "repository_default"
        ? "Repository default"
        : `Returned scope: ${display(guidance.scope)}`;
    const choiceOrigin =
      guidance.mode_origin === "built_in_default"
        ? "Built-in default"
        : guidance.mode_origin === "saved"
          ? "Saved choice"
          : "Reported choice";
    guidanceMessage(
      `${scopeLabel}. ${choiceOrigin}: ${guidanceModes.find(([id]) => id === guidance.mode)?.[1] || guidance.mode}. Current host loading: ${display(guidance.active_client_loaded || "unverified")}.`,
    );
    if (guidancePending) {
      guidanceChanges.append(
        element(
          "p",
          "Review these exact changes before applying:",
          "wp-guidance-review-title",
        ),
      );
      const changes = Array.isArray(guidancePending.changes)
        ? guidancePending.changes
        : [];
      if (changes.length) {
        const list = element("ul", undefined, "wp-guidance-change-list");
        for (const change of changes)
          list.append(
            element(
              "li",
              typeof change === "string" ? change : display(change),
            ),
          );
        guidanceChanges.append(list);
      } else {
        guidanceChanges.append(
          element(
            "p",
            "The server returned no change summary. No setting was applied.",
            "wp-guidance-error",
          ),
        );
        return;
      }
      guidanceChanges.append(
        element(
          "p",
          `Reviewed choice: ${guidanceModes.find(([id]) => id === guidancePending.mode)?.[1] || guidancePending.mode}. Scope: ${guidancePending.repo_scope}.`,
          "wp-guidance-review-scope",
        ),
      );
      guidanceApply.disabled =
        !guidancePending.preview_id || !guidancePending.acknowledgement;
    }
  }

  async function guidancePost(body) {
    const response = await fetch("/api/task-guidance", {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-AnisGuard-Token": window.__ANISGUARD_TOKEN__ || "",
      },
      cache: "no-store",
      body: JSON.stringify(body),
    });
    const data = await response.json();
    if (!response.ok || data.success === false || data.supported === false)
      throw new Error(
        data.error ||
          data.reason ||
          `Task-guidance request failed (${response.status}).`,
      );
    return data;
  }

  async function loadGuidance() {
    const id = ++guidanceRequest;
    guidance = null;
    guidancePending = null;
    guidanceDraft = null;
    renderGuidance();
    try {
      const response = await fetch("/api/task-guidance", { cache: "no-store" });
      const data = await response.json();
      if (!response.ok || data.supported === false)
        throw new Error(
          data.error ||
            data.reason ||
            `Could not read repository guidance (${response.status}).`,
        );
      if (!data.repo_scope || data.scope !== "repository_default")
        throw new Error(
          "The server did not return an exact repository-default scope.",
        );
      if (id !== guidanceRequest) return;
      guidance = data;
      renderGuidance();
    } catch (error) {
      if (id === guidanceRequest) {
        guidance = { supported: false, reason: error.message };
        renderGuidance();
      }
    }
  }

  async function previewGuidance() {
    guidancePreview.disabled = true;
    guidanceMessage("Preparing a review of the selected repository default…");
    guidanceChanges.replaceChildren();
    guidancePending = null;
    try {
      const data = await guidancePost({
        repo_scope: guidance.repo_scope,
        op: "preview",
        mode: guidanceDraft,
      });
      if (
        data.repo_scope !== guidance.repo_scope ||
        data.scope !== "repository_default" ||
        data.mode !== guidanceDraft ||
        !data.preview_id ||
        !data.acknowledgement ||
        !Array.isArray(data.changes)
      )
        throw new Error(
          "The preview did not match the selected mode and exact repository scope.",
        );
      guidancePending = data;
      renderGuidance();
      guidanceMessage(
        "Review the returned scope and changes, then choose Apply reviewed choice.",
      );
    } catch (error) {
      guidanceMessage(
        `Preview failed. No setting was applied: ${error.message}`,
        true,
      );
    } finally {
      guidancePreview.disabled = !guidance?.supported;
    }
  }

  async function applyGuidance() {
    if (!guidancePending) return;
    guidanceApply.disabled = true;
    guidanceMessage(
      "Applying the reviewed repository default and reading it back…",
    );
    try {
      const applied = await guidancePost({
        repo_scope: guidance.repo_scope,
        op: "apply",
        mode: guidancePending.mode,
        preview_id: guidancePending.preview_id,
        acknowledgement: guidancePending.acknowledgement,
      });
      if (applied.repo_scope && applied.repo_scope !== guidance.repo_scope)
        throw new Error(
          "The apply result returned a different repository scope.",
        );
      if (applied.receipt) guidanceReceipt = applied.receipt;
      else if (applied.receipt_id)
        guidanceReceipt = {
          receipt_id: applied.receipt_id,
          post_sha256: applied.post_sha256,
        };
      guidancePending = null;
      guidanceDraft = null;
      const response = await fetch("/api/task-guidance", { cache: "no-store" });
      const readback = await response.json();
      if (
        !response.ok ||
        readback.supported !== true ||
        readback.repo_scope !== guidance.repo_scope ||
        readback.mode !== applied.mode
      )
        throw new Error(
          "The saved choice could not be confirmed by an actual readback.",
        );
      guidance = readback;
      renderGuidance();
      guidanceMessage(
        `Saved and read back: ${guidanceModes.find(([id]) => id === readback.mode)?.[1] || readback.mode} for ${readback.repo_scope}. Current host loading remains ${display(readback.active_client_loaded || "unverified")}.`,
      );
    } catch (error) {
      guidanceMessage(
        `Could not confirm the saved choice: ${error.message}`,
        true,
      );
    }
  }

  async function undoGuidance() {
    if (!guidanceReceipt) return;
    guidanceUndo.disabled = true;
    guidanceMessage(
      "Reversing the exact saved change and checking the result…",
    );
    try {
      const reverted = await guidancePost({
        repo_scope: guidance.repo_scope,
        op: "rollback",
        receipt: guidanceReceipt,
      });
      const response = await fetch("/api/task-guidance", { cache: "no-store" });
      const readback = await response.json();
      if (
        !response.ok ||
        readback.supported !== true ||
        readback.repo_scope !== guidance.repo_scope ||
        readback.mode !== reverted.mode
      )
        throw new Error(
          "The reversed setting could not be confirmed by an actual readback.",
        );
      guidance = readback;
      guidanceReceipt = null;
      guidanceDraft = null;
      renderGuidance();
      guidanceMessage(
        `Reversed and read back: ${guidanceModes.find(([id]) => id === readback.mode)?.[1] || readback.mode} for ${readback.repo_scope}.`,
      );
    } catch (error) {
      guidanceUndo.disabled = false;
      guidanceMessage(
        `Undo was refused or could not be confirmed: ${error.message}`,
        true,
      );
    }
  }

  async function copyChatCommand(command) {
    try {
      await navigator.clipboard.writeText(command);
      guidanceCopyStatus.textContent =
        "Copied. Send that sentence in the conversation where you want it to take effect.";
    } catch (error) {
      guidanceCopyStatus.textContent = `Copy failed: ${error.message}. Select and copy the sentence above.`;
    }
  }

  function renderWorkEvidence(data) {
    const work = data.work_evidence;
    const records = Array.isArray(data.work_log) ? data.work_log : [];
    const catalogue = Array.isArray(data.delivery_catalogue)
      ? data.delivery_catalogue
      : [];
    const classified =
      work?.classification_status === "complete" &&
      work.record_count === records.length &&
      work.delivery_count === catalogue.length &&
      new Set(catalogue.map((item) => item.id)).size === catalogue.length &&
      Object.values(work.record_counts || {}).every(
        (n) => Number.isInteger(n) && n >= 0,
      ) &&
      Object.values(work.record_counts || {}).reduce((sum, n) => sum + n, 0) ===
        records.length;
    const section = element(
      "section",
      undefined,
      "wp-section wp-work-evidence",
    );
    section.append(element("h3", "Work categories"));
    if (classified) {
      const grid = element("div", undefined, "wp-data-grid");
      for (const [kind, label] of Object.entries(work.record_kind_labels || {}))
        grid.append(labeledValue(label, work.record_counts[kind]));
      grid.append(
        labeledValue("Distinct behavior groups", work.delivery_count),
      );
      section.append(
        grid,
        element(
          "p",
          `Activity records describe the work performed. Connected repairs share one behavior ID. Owner acceptance is measured separately above. ${work.provenance_note || ""}`,
          "wp-counting-note",
        ),
      );
    } else {
      const note = element(
        "p",
        `Work categories are unavailable or inconsistent. ${records.length} records remain unclassified.`,
        "wp-work-evidence-unavailable",
      );
      note.setAttribute("role", "status");
      section.append(note);
    }
    progress.append(section);
    if (classified)
      renderRecordList(catalogue, {
        title: "What changed",
        className: "wp-deliveries",
        filterLabels: work.delivery_kind_labels,
        filterField: "kind",
        filterLabel: "Filter changes by category",
        fields: [
          ["Behavior ID", (item) => item.id],
          ["Category", (item) => work.delivery_kind_labels[item.kind]],
          ["Change", (item) => item.summary],
          ["Proof and remaining limits", (item) => item.boundary],
          ["Dated record IDs", (item) => item.entry_ids],
        ],
        referencesField: "evidence_refs",
      });
    renderRecordList(records, {
      title: "Dated work log",
      className: "wp-work-log",
      filterLabels: classified ? work.record_kind_labels : undefined,
      filterField: "record_kind",
      filterLabel: "Filter work log by type",
      fields: [
        ["Record ID", (item) => item.entry_id],
        [
          "Type",
          (item) =>
            classified
              ? work.record_kind_labels[item.record_kind]
              : "Unclassified",
        ],
        ["Behavior IDs", (item) => item.delivery_ids],
        ["Summary", (item) => item.summary],
        ["Changed paths", (item) => item.changed_paths],
        ["Verification", (item) => item.verification],
        ["Outcome effect", (item) => item.outcome_effect],
        ["Remaining at this milestone", (item) => item.remaining_acceptance],
      ],
      dateField: "date",
      referencesField: "evidence_refs",
      newestFirst: true,
    });
  }

  function renderCurrentVerification(verification) {
    const section = element(
      "section",
      undefined,
      "wp-section wp-current-verification",
    );
    section.setAttribute("aria-label", "Current engineering verification");
    section.append(
      element("h3", "Current engineering verification"),
      element(
        "p",
        "Opening or refreshing this Work Plan checks current source and tooling. Changed inputs rerun the scoped checks. Dated notes record what remained at that milestone; owner acceptance and release decisions stay separate.",
        "wp-counting-note",
      ),
    );
    const gates =
      verification?.scope === "engineering_checks_only" &&
      Array.isArray(verification.gates)
        ? verification.gates
        : [];
    if (gates.length === 0) {
      section.append(
        element(
          "p",
          "Current engineering checks are unavailable; no current pass is established.",
        ),
      );
    }
    for (const gate of gates) {
      const card = element("div", undefined, "wp-data-grid");
      const status = ["passed", "failed", "unavailable"].includes(gate.status)
        ? gate.status
        : "unavailable";
      card.setAttribute("data-verification-id", String(gate.id));
      card.append(
        labeledValue("Check", gate.title),
        labeledValue("Measured state", status),
        labeledValue(
          "Scope",
          Array.isArray(gate.paths) ? gate.paths.join(", ") : "Unavailable",
        ),
        labeledValue("Evidence", gate.summary),
        labeledValue("Measured at", gate.measured_at || "Unavailable"),
      );
      section.append(card);
    }
    progress.append(section);
  }

  function renderProgress() {
    progress.replaceChildren();
    const problem = progressProblem(report);
    if (problem) {
      const unavailable = element("p", problem, "wp-progress-unavailable");
      unavailable.setAttribute("role", "alert");
      progress.append(unavailable);
      return;
    }

    const data = report.progress;
    renderCurrentVerification(report.current_verification);
    const metric = data.metric;
    if (metric && typeof metric === "object") {
      const summary = element("section", undefined, "wp-metric");
      summary.setAttribute("aria-label", display(metric.label));
      const heading = element("div", undefined, "wp-metric-heading");
      heading.append(
        element("div", metric.label, "wp-eyebrow"),
        element("p", percentage(metric.percent), "wp-percent"),
      );
      const details = element("div", undefined, "wp-metric-details");
      details.append(
        labeledValue("Accepted outcomes", metric.accepted),
        labeledValue("Outcomes in scope", metric.total),
        labeledValue("As of", metric.as_of),
      );
      summary.append(
        heading,
        details,
        labeledValue("What this counts", metric.scope_note, "wp-scope-note"),
        labeledValue("Formula", metric.formula, "wp-formula"),
        element(
          "p",
          "This score counts only fully accepted owner outcomes. The task-card register below is bookkeeping, not build completion.",
          "wp-counting-note",
        ),
      );
      progress.append(summary);
    }

    if (data.comparison && typeof data.comparison === "object") {
      const item = data.comparison;
      const section = element("section", undefined, "wp-section wp-comparison");
      section.append(
        element("h3", "Progress comparison"),
        element(
          "p",
          `${display(item.from)} → ${display(item.to)} · ${display(item.delta_percentage_points)} percentage points`,
          "wp-comparison-lead",
        ),
      );
      const grid = element("div", undefined, "wp-data-grid");
      grid.append(
        labeledValue("Earlier accepted outcomes", item.accepted_from),
        labeledValue("Earlier percentage", percentage(item.percent_from)),
        labeledValue("Earlier register", item.from_register),
        labeledValue("Later accepted outcomes", item.accepted_to),
        labeledValue("Later percentage", percentage(item.percent_to)),
        labeledValue("Later register", item.to_register),
      );
      section.append(grid);
      progress.append(section);
    }

    renderRecordList(data.outcomes, {
      title: "Owner outcomes",
      className: "wp-outcomes",
      fields: [
        [
          "Acceptance",
          (item) => (item.accepted ? "Accepted" : "Not yet accepted"),
        ],
        ["Stage", (item) => item.stage],
        ["Work completed", (item) => item.work_summary],
        ["Next proof", (item) => item.next_proof],
      ],
      referencesField: "current_evidence",
      referencesTitle: "Current evidence",
    });

    renderWorkEvidence(data);

    renderRecordList(data.snapshots, {
      title: "Progress checkpoints",
      className: "wp-snapshots",
      fields: [
        [
          "Accepted / total",
          (item) => `${display(item.accepted)} / ${display(item.total)}`,
        ],
        ["Percentage", (item) => percentage(item.percent)],
        ["Checkpoint type", (item) => item.kind],
        ["Task register", (item) => item.task_register],
        [
          "Task-card inventory (separate from acceptance)",
          (item) => {
            const cards = item.task_inventory;
            if (!cards) return undefined;
            return `${cards.total} cards · ${cards.done} done · ${cards.in_progress} in progress · ${cards.todo} todo · ${cards.blocked} blocked · ${cards.deferred} deferred`;
          },
        ],
        ["Note", (item) => item.note],
      ],
      dateField: "date",
      referencesField: "evidence_refs",
      newestFirst: true,
    });

    renderRecordList(data.scope_interjections, {
      title: "Scope requests and disposition",
      className: "wp-interjections",
      fields: [
        ["Request", (item) => item.request],
        ["Disposition", (item) => item.disposition],
        ["Effect on the denominator", (item) => item.denominator_effect],
      ],
      dateField: "date",
    });

    renderRecordList(data.separate_gates, {
      title: "Separate gates · not included in the percentage",
      className: "wp-separate-gates",
      fields: [
        ["Status", (item) => item.status],
        ["Reason kept separate", (item) => item.reason],
        ["Next proof", (item) => item.next_proof],
      ],
      referencesField: "evidence_refs",
    });

    if (report.counts && typeof report.counts === "object") {
      const counts = report.counts;
      const inventory = element(
        "section",
        undefined,
        "wp-section wp-task-inventory",
      );
      inventory.append(
        element("h3", "Task-card inventory (bookkeeping only)"),
        element(
          "p",
          `${display(counts.done)} done · ${display(counts.in_progress)} in progress · ${display(counts.todo)} todo · ${display(counts.blocked)} blocked · ${display(counts.deferred)} deferred · ${display(counts.total)} cards`,
        ),
        element(
          "p",
          "Task-card bookkeeping only; these counts are not build completion.",
          "wp-counting-note",
        ),
      );
      progress.append(inventory);
    }
  }

  function renderRecordList(records, options) {
    if (!Array.isArray(records) || records.length === 0) return;
    const section = element(
      "section",
      undefined,
      `wp-section ${options.className}`,
    );
    section.append(element("h3", options.title));
    const list = element("div", undefined, "wp-record-list");
    const ordered = options.newestFirst
      ? [...records].reverse().sort((a, b) => b.date.localeCompare(a.date))
      : records;
    let filter;
    if (options.filterLabels) {
      const label = element("label", options.filterLabel, "wp-controls");
      filter = element("select");
      filter.setAttribute("aria-label", options.filterLabel);
      const all = element("option", `All (${records.length})`);
      all.value = "all";
      filter.append(all);
      for (const [kind, text] of Object.entries(options.filterLabels)) {
        const count = records.filter(
          (item) => item[options.filterField] === kind,
        ).length;
        const choice = element("option", `${text} (${count})`);
        choice.value = kind;
        filter.append(choice);
      }
      filter.addEventListener("change", renderCards);
      label.append(filter);
      section.append(label);
    }
    function renderCards() {
      list.replaceChildren();
      for (const item of ordered) {
        if (
          filter &&
          filter.value !== "all" &&
          item[options.filterField] !== filter.value
        )
          continue;
        const card = element("article", undefined, "wp-record");
        if (options.dateField && item[options.dateField]) {
          const date = element(
            "time",
            display(item[options.dateField]),
            "wp-date",
          );
          if (/^\d{4}-\d{2}-\d{2}$/.test(item[options.dateField]))
            date.dateTime = item[options.dateField];
          card.append(date);
        }
        if (item.task_id)
          card.append(
            element(
              "p",
              `${display(item.task_id)} · ${display(item.title)}`,
              "wp-record-title",
            ),
          );
        else if (item.title)
          card.append(element("h4", display(item.title), "wp-record-title"));
        for (const [label, getter] of options.fields || []) {
          const value = getter(item);
          if (value !== undefined && value !== null && value !== "")
            card.append(
              labeledValue(
                label,
                Array.isArray(value) ? value.join(" · ") : value,
              ),
            );
        }
        addReferences(
          card,
          item[options.referencesField],
          options.referencesTitle,
        );
        list.append(card);
      }
    }
    renderCards();
    section.append(list);
    progress.append(section);
  }

  function render() {
    list.replaceChildren();
    if (!report) return;
    const query = search.value.trim().toLowerCase();
    const selected = report.tasks.filter((task) => {
      const state = filter.value;
      const matchesQuery = /^t\d{3}$/.test(query)
        ? task.id.toLowerCase() === query
        : `${task.id} ${task.title} ${task.execution.next_action || ""}`
            .toLowerCase()
            .includes(query);
      return (
        (state === "all" ||
          (state === "open" ? task.state !== "done" : task.state === state)) &&
        matchesQuery
      );
    });
    selected.sort(
      (a, b) =>
        Number(b.id === report.current_task) -
        Number(a.id === report.current_task),
    );
    count.textContent = `${selected.length} tasks shown`;
    for (const task of selected) {
      const card = element("article", undefined, "wp-task");
      card.setAttribute("role", "listitem");
      const title = element("h3", `${task.id} · ${task.title}`);
      const labels = {
        done: "Completed",
        in_progress: "In progress",
        todo: "Not started",
        blocked: "Blocked",
        deferred: "Deferred",
      };
      const gates = {
        next: "Selected next step",
        conditional: "Conditional",
        waiting: "Waiting",
        target_blocked: "Needs target machine",
        deferred: "Deferred",
      };
      card.append(
        title,
        element(
          "p",
          `${labels[task.state]}${task.id === report.current_task ? " · Current focus" : ""}${task.state !== "done" && gates[task.execution.disposition] ? ` · ${gates[task.execution.disposition]}` : ""}`,
          "wp-state",
        ),
      );
      if (task.execution.next_action)
        card.append(element("p", task.execution.next_action));
      const details = element("details");
      details.append(element("summary", "Requirements and dependencies"));
      for (const key of ["condition", "target"])
        if (task.execution[key])
          details.append(element("p", task.execution[key]));
      if (task.execution.waiting_on?.length)
        details.append(
          element("p", `Waiting for: ${task.execution.waiting_on.join("; ")}`),
        );
      details.append(
        element(
          "p",
          `Dependencies: ${task.depends_on.length ? task.depends_on.join(", ") : "None listed"}`,
        ),
      );
      if (task.acceptance)
        details.append(labeledValue("Required acceptance", task.acceptance));
      card.append(details);
      list.append(card);
    }
    if (!selected.length)
      list.append(element("p", "No tasks match this filter."));
  }

  async function load() {
    const id = ++request;
    refresh.disabled = true;
    summary.textContent = "Reading the saved programme…";
    report = null;
    current.replaceChildren();
    count.textContent = "";
    list.replaceChildren();
    progress.replaceChildren(
      element("p", "Loading dated work evidence…", "wp-progress-loading"),
    );
    try {
      const scope = activeWorkPlanScope();
      const url = scope
        ? `/api/programme?dir=${encodeURIComponent(scope)}`
        : "/api/programme";
      const response = await fetch(url, { cache: "no-store" });
      const data = await response.json();
      if (id !== request) return;
      if (data && typeof data === "object" && "project_plan" in data) {
        renderProjectPlan(data.project_plan || null);
      }
      if (!response.ok || !data.success)
        throw new Error(data.error || "Programme unavailable");
      if (!Array.isArray(data.tasks) || typeof data.counts !== "object")
        throw new Error("Programme data is incomplete; refresh to try again.");
      report = data;
      if (!("project_plan" in data)) renderProjectPlan(null);
      if (data.programme_available === false) {
        summary.textContent =
          "Per-project Work Plan active (no built-in release ledger in this directory).";
        current.replaceChildren();
        progress.replaceChildren();
        render();
      } else {
        const metric = data.progress?.metric;
        summary.textContent =
          !progressProblem(data) && metric
            ? `Owner acceptance: ${metric.accepted}/${metric.total} (${percentage(metric.percent)}) as of ${metric.as_of}`
            : "Task plan loaded; owner-acceptance tracking is unavailable or inconsistent.";
        current.replaceChildren(
          element("strong", `Current focus: ${data.current_task}`),
          element("p", data.priority),
          element("p", `Next action: ${data.next_action}`),
        );
        renderProgress();
        render();
      }
    } catch (error) {
      if (id === request) {
        summary.textContent = `Could not load the saved programme: ${error.message}`;
        current.replaceChildren();
        count.textContent = "";
        list.replaceChildren();
        progress.replaceChildren(
          element(
            "p",
            "Dated work evidence is unavailable until the programme loads.",
            "wp-progress-unavailable",
          ),
        );
      }
    } finally {
      if (id === request) refresh.disabled = false;
    }
    void loadGuidance();
  }

  function open() {
    if (!dialog) {
      const style = element("link");
      style.rel = "stylesheet";
      style.href = "/programme.css";
      document.head.append(style);
      dialog = element("dialog", undefined, "wp-dialog");
      dialog.setAttribute("aria-labelledby", "work-plan-title");
      const header = element("header", undefined, "wp-header");
      const heading = element("h2", "Work plan");
      heading.id = "work-plan-title";
      const close = element("button", "Close", "feature-apply-btn");
      close.type = "button";
      close.addEventListener("click", () => dialog.close());
      header.append(heading, close);
      const toolbar = element("div", undefined, "wp-toolbar");
      summary = element("p");
      summary.setAttribute("role", "status");
      const controls = element("div", undefined, "wp-controls");
      filter = element("select");
      filter.setAttribute("aria-label", "Task status");
      for (const [value, name] of [
        ["open", "Not done"],
        ["all", "All tasks"],
        ["done", "Completed"],
        ["in_progress", "In progress"],
        ["todo", "Not started"],
        ["blocked", "Blocked"],
        ["deferred", "Deferred"],
      ]) {
        const option = element("option", name);
        option.value = value;
        filter.append(option);
      }
      filter.addEventListener("change", render);
      search = element("input");
      search.type = "search";
      search.placeholder = "Find a task or theme";
      search.setAttribute("aria-label", "Find a task or theme");
      search.addEventListener("input", render);
      refresh = element("button", "Refresh", "feature-apply-btn");
      refresh.type = "button";
      refresh.addEventListener("click", load);
      controls.append(filter, search, refresh);
      count = element("p", undefined, "wp-count");
      count.setAttribute("aria-live", "polite");
      toolbar.append(summary, controls, count);
      const scroll = element("div", undefined, "wp-scroll");
      scroll.tabIndex = 0;
      scroll.setAttribute("aria-label", "Programme tasks");
      current = element("section", undefined, "wp-current");
      const note = element(
        "p",
        "This view reads the saved programme. Partial work and acceptance gates remain open until their evidence is reviewed. Opening a task does not start it.",
      );
      list = element("div", undefined, "wp-list");
      list.setAttribute("role", "list");
      progress = element("div", undefined, "wp-progress");
      progress.setAttribute(
        "aria-label",
        "Acceptance progress and dated work evidence",
      );
      guidancePanel = element("section", undefined, "wp-guidance");
      guidancePanel.setAttribute("aria-labelledby", "wp-guidance-title");
      const guidanceHeading = element(
        "h3",
        "Task guidance",
        "wp-guidance-title",
      );
      guidanceHeading.id = "wp-guidance-title";
      guidancePanel.append(guidanceHeading);
      guidancePanel.append(
        element(
          "p",
          "Choose how the saved plan should guide future requests in this repository. This keeps the plan available and does not overrule the request you make now.",
          "wp-guidance-intro",
        ),
      );
      const scope = element("p", undefined, "wp-guidance-scope");
      scope.append(element("strong", "Exact saved scope"), " ");
      guidanceScope = element("code", "Repository scope not yet verified.");
      scope.append(guidanceScope);
      guidanceStatus = element("p", undefined, "wp-guidance-status");
      guidanceStatus.setAttribute("role", "status");
      const guidanceControls = element(
        "div",
        undefined,
        "wp-guidance-controls",
      );
      const modeLabel = element("label", "Saved repository default");
      guidanceMode = element("select");
      guidanceMode.setAttribute(
        "aria-label",
        "Saved repository task-guidance mode",
      );
      guidanceModeNote = element(
        "p",
        "Choose a saved task-guidance mode.",
        "wp-guidance-mode-note",
      );
      guidanceMode.addEventListener("change", () => {
        guidanceDraft = guidanceMode.value;
        guidancePending = null;
        renderGuidance();
      });
      modeLabel.append(guidanceMode, guidanceModeNote);
      guidancePreview = element("button", "Review choice", "feature-apply-btn");
      guidancePreview.type = "button";
      guidancePreview.addEventListener("click", previewGuidance);
      guidanceApply = element(
        "button",
        "Apply reviewed choice",
        "feature-apply-btn",
      );
      guidanceApply.type = "button";
      guidanceApply.disabled = true;
      guidanceApply.addEventListener("click", applyGuidance);
      guidanceUndo = element(
        "button",
        "Undo exact change",
        "feature-apply-btn",
      );
      guidanceUndo.type = "button";
      guidanceUndo.disabled = true;
      guidanceUndo.addEventListener("click", undoGuidance);
      guidanceControls.append(
        modeLabel,
        guidancePreview,
        guidanceApply,
        guidanceUndo,
      );
      guidanceChanges = element("div", undefined, "wp-guidance-changes");
      const conversation = element("div", undefined, "wp-guidance-chat");
      conversation.append(
        element("h4", "Change this conversation", "wp-guidance-chat-title"),
        element(
          "p",
          "The current conversation choice is unverified here. Send one of these plain sentences in the conversation where you want the change. It takes effect on the next request when that host has loaded task guidance; later changes need no reload. An explicit conversation or one-request choice takes priority over this repository default.",
          "wp-guidance-chat-note",
        ),
      );
      const offCommand = "Turn task guidance off for this conversation";
      const defaultCommand = "Use repository task-guidance default";
      for (const command of [offCommand, defaultCommand]) {
        const row = element("div", undefined, "wp-guidance-command");
        row.append(element("code", command));
        const copy = element(
          "button",
          `Copy: ${command === offCommand ? "Off" : "repository default"}`,
          "feature-apply-btn",
        );
        copy.type = "button";
        copy.addEventListener("click", () => void copyChatCommand(command));
        row.append(copy);
        conversation.append(row);
      }
      guidanceCopyStatus = element("p", "", "wp-guidance-copy-status");
      guidanceCopyStatus.setAttribute("role", "status");
      conversation.append(guidanceCopyStatus);
      guidancePanel.append(
        scope,
        guidanceStatus,
        guidanceControls,
        guidanceChanges,
        conversation,
      );
      projectPlanSection = element("section", undefined, "wp-project-plan");
      projectPlanSection.id = "wp-project-plan-section";
      projectPlanSection.setAttribute(
        "aria-labelledby",
        "wp-project-plan-title",
      );
      const ppHeading = element(
        "h3",
        "Project work plan",
        "wp-project-plan-heading",
      );
      ppHeading.id = "wp-project-plan-title";
      const ppScopeLine = element("p", undefined, "wp-project-plan-scope");
      ppScopeLine.append(element("strong", "Active repository"), " ");
      projectPlanScopeEl = element("code", "Checking active repository…");
      ppScopeLine.append(projectPlanScopeEl);
      projectPlanStatusEl = element(
        "p",
        "Loading per-project work plan…",
        "wp-project-plan-status",
      );
      projectPlanStatusEl.setAttribute("role", "status");
      projectPlanForm = element("form", undefined, "wp-project-plan-form");
      projectPlanTitleInput = element("input");
      projectPlanTitleInput.id = "wp-project-task-title";
      projectPlanTitleInput.type = "text";
      projectPlanTitleInput.maxLength = 160;
      projectPlanTitleInput.required = true;
      projectPlanTitleInput.placeholder =
        "Add a planned task for this project…";
      projectPlanTitleInput.setAttribute(
        "aria-label",
        "New project task title",
      );
      projectPlanPriorityInput = element("select");
      projectPlanPriorityInput.id = "wp-project-task-priority";
      projectPlanPriorityInput.setAttribute(
        "aria-label",
        "New project task priority",
      );
      for (const [val, label] of [
        ["normal", "Normal priority"],
        ["high", "High priority"],
        ["low", "Low priority"],
      ]) {
        const opt = element("option", label);
        opt.value = val;
        projectPlanPriorityInput.append(opt);
      }
      projectPlanNotesInput = element("input");
      projectPlanNotesInput.id = "wp-project-task-notes";
      projectPlanNotesInput.type = "text";
      projectPlanNotesInput.maxLength = 1000;
      projectPlanNotesInput.placeholder =
        "Optional notes or acceptance criteria";
      projectPlanNotesInput.setAttribute(
        "aria-label",
        "New project task notes",
      );
      projectPlanAddBtn = element("button", "Add task", "feature-apply-btn");
      projectPlanAddBtn.id = "btn-wp-project-add";
      projectPlanAddBtn.type = "submit";
      projectPlanForm.addEventListener("submit", (event) => {
        event.preventDefault();
        const title = projectPlanTitleInput.value.trim();
        if (!title) return;
        void mutateProjectPlan({
          action: "add",
          title,
          priority: projectPlanPriorityInput.value,
          notes: projectPlanNotesInput.value.trim(),
        });
      });
      projectPlanForm.append(
        projectPlanTitleInput,
        projectPlanPriorityInput,
        projectPlanNotesInput,
        projectPlanAddBtn,
      );
      projectPlanListEl = element("div", undefined, "wp-project-plan-list");
      projectPlanSection.append(
        ppHeading,
        ppScopeLine,
        projectPlanStatusEl,
        projectPlanForm,
        projectPlanListEl,
      );
      scroll.append(
        projectPlanSection,
        current,
        guidancePanel,
        progress,
        note,
        list,
      );
      dialog.append(header, toolbar, scroll);
      document.body.append(dialog);
    }
    if (!dialog.open) dialog.showModal();
    void load();
  }

  document.addEventListener("DOMContentLoaded", () => {
    document
      .getElementById("header-work-plan")
      ?.addEventListener("click", open);
    if (
      new window.URLSearchParams(window.location.search).get("view") ===
      "work-plan"
    )
      open();
  });
})();
