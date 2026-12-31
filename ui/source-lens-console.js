(() => {
  "use strict";

  const byId = (id) => document.getElementById(id);
  const project = new window.URLSearchParams(window.location.search).get("dir");
  const panes = {
    functions: { operation: "procedures", label: "functions" },
    strings: { operation: "strings", label: "strings" },
    segments: { operation: "segments", label: "memory regions" },
  };
  const facetNames = {
    pseudocode: "Pseudocode",
    assembly: "Assembly",
    callers: "Callers",
    callees: "Callees",
    incoming_references: "Incoming references",
    outgoing_references: "Outgoing references",
    basic_blocks: "Basic blocks",
    referenced_strings: "Referenced strings",
    referenced_names: "Referenced names",
  };
  const importing = new Set(["queued", "validating", "opening", "analyzing"]);
  const closing = new Set(["closing", "cancelling"]);
  const pageSize = 80;
  const stage = byId("rcStage");
  const list = byId("rcList");
  const filter = byId("rcFilter");
  const symbolInput = byId("rcSymbol");
  const pathInput = byId("rcPath");
  const browseButton = byId("rcBrowse");
  const picker = byId("rcFilePicker");
  const browseList = byId("rcBrowseList");
  const browseStatus = byId("rcBrowseStatus");
  const browseUp = byId("rcBrowseUp");
  const browsePrevious = byId("rcBrowsePrev");
  const browseNext = byId("rcBrowseNext");
  const browseCancel = byId("rcBrowseCancel");
  const providerInput = byId("rcProvider");
  const providerSelector = byId("rcProviderSelector");
  const sideButtons = [...document.querySelectorAll("[data-side]")];
  const history = [];
  let fullAvailable = false;
  let selectedAvailable = false;
  let preflightAvailable = false;
  let optionalProviders = [];
  let inspecting = false;
  let opening = false;
  let current = null;
  let pane = "functions";
  let offset = 0;
  let nextOffset = null;
  let rows = [];
  let listRevision = 0;
  let stageRevision = 0;
  let pollTimer;
  let filterTimer;
  let selected = null;
  const linearButton = byId("rcLinearFlow");
  const dossierCache = new Map();
  const projectFlowCache = new Map();
  let linearFlowActive = false;
  let linearSourceMode = "auto";
  let linearSelectedId = null;
  let linearStage4Open = false;
  let browseListing = null;
  let browseController;

  function node(tag, content, className) {
    const element = document.createElement(tag);
    if (content != null) element.textContent = String(content);
    if (className) element.className = className;
    return element;
  }

  function button(label, action, className = "rc-btn small") {
    const element = node("button", label, className);
    element.type = "button";
    element.addEventListener("click", action);
    return element;
  }

  function createLensExplainer() {
    const card = node("div", null, "ag-explainer-card");
    card.id = "rc-explainer-card";
    card.setAttribute("role", "tooltip");
    card.hidden = true;
    const supportsPopover =
      typeof window.HTMLElement !== "undefined" &&
      Object.hasOwn(window.HTMLElement.prototype, "popover") &&
      typeof card.showPopover === "function";
    if (supportsPopover) card.setAttribute("popover", "manual");

    let open = false;
    let hideTimer = null;
    let cardHovered = false;
    let activeAnchor = null;
    let prevDesc = null;
    let hadDesc = false;

    function clearDesc() {
      if (activeAnchor && activeAnchor.isConnected) {
        if (hadDesc) activeAnchor.setAttribute("aria-describedby", prevDesc);
        else activeAnchor.removeAttribute("aria-describedby");
      }
      activeAnchor = null;
      prevDesc = null;
      hadDesc = false;
    }

    function hideImmediate() {
      window.clearTimeout(hideTimer);
      hideTimer = null;
      if (!open) return;
      open = false;
      cardHovered = false;
      clearDesc();
      card.classList.remove("is-open");
      if (supportsPopover) {
        try {
          if (card.matches(":popover-open")) card.hidePopover();
        } catch {
          /* silent-fallback-allow: popover may already be disconnected when hiding */
        }
      }
      card.hidden = true;
    }

    function scheduleHide() {
      window.clearTimeout(hideTimer);
      hideTimer = window.setTimeout(() => {
        if (!cardHovered) hideImmediate();
      }, 140);
    }

    card.addEventListener("mouseenter", () => {
      cardHovered = true;
      window.clearTimeout(hideTimer);
    });
    card.addEventListener("mouseleave", () => {
      cardHovered = false;
      scheduleHide();
    });

    function placeCard(rect) {
      const vw = window.innerWidth || 1024;
      const vh = window.innerHeight || 768;
      const margin = 10;
      const gap = 8;
      card.style.left = "0px";
      card.style.top = "0px";
      const cardRect = card.getBoundingClientRect();
      const width = Math.min(cardRect.width || 320, vw - margin * 2);
      const height = Math.min(cardRect.height || 140, vh - margin * 2);
      let topPos = rect.bottom + gap;
      if (topPos + height > vh - margin && rect.top - gap - height >= margin) {
        topPos = rect.top - gap - height;
      }
      topPos = Math.max(margin, Math.min(topPos, vh - margin - height));
      let leftPos = rect.left + rect.width / 2 - width / 2;
      leftPos = Math.max(margin, Math.min(leftPos, vw - margin - width));
      card.style.left = `${Math.round(leftPos)}px`;
      card.style.top = `${Math.round(topPos)}px`;
    }

    function show(anchorEl, summary) {
      if (!summary) return;
      window.clearTimeout(hideTimer);
      hideTimer = null;
      if (!card.isConnected) document.body.append(card);
      const inner = node("div", null, "ag-explainer-inner");
      const top = node("div", null, "ag-explainer-top");
      top.append(node("span", summary.badge, "ag-explainer-badge"));
      if (summary.meta) {
        top.append(node("span", summary.meta, "ag-explainer-meta"));
      }
      inner.append(top, node("strong", summary.title, "ag-explainer-title"));
      if (summary.path) {
        inner.append(node("div", summary.path, "ag-explainer-path"));
      }
      inner.append(node("p", summary.purpose, "ag-explainer-purpose"));
      if (summary.connectionStory) {
        inner.append(node("p", summary.connectionStory, "ag-explainer-story"));
      }
      if (summary.chips?.length) {
        const chipWrap = node("div", null, "ag-explainer-chips");
        if (summary.chipsLabel) {
          chipWrap.append(
            node("span", summary.chipsLabel, "ag-explainer-chips-label"),
          );
        }
        for (const chip of summary.chips) {
          chipWrap.append(node("span", chip, "ag-explainer-chip"));
        }
        inner.append(chipWrap);
      }
      card.replaceChildren(inner);
      clearDesc();
      if (anchorEl instanceof window.Element) {
        activeAnchor = anchorEl;
        hadDesc = anchorEl.hasAttribute("aria-describedby");
        prevDesc = anchorEl.getAttribute("aria-describedby");
        if (!hadDesc) anchorEl.setAttribute("aria-describedby", card.id);
      }
      card.hidden = false;
      if (supportsPopover) {
        try {
          if (!card.matches(":popover-open")) card.showPopover();
        } catch {
          /* silent-fallback-allow: fall back to fixed positioning if top-layer popover fails */
        }
      }
      const rect =
        anchorEl instanceof window.Element
          ? anchorEl.getBoundingClientRect()
          : { left: 24, top: 24, right: 44, bottom: 44, width: 20, height: 20 };
      card.classList.add("is-open");
      placeCard(rect);
      open = true;
    }

    let resizeFrame = 0;
    const reposition = () => {
      if (
        open &&
        activeAnchor instanceof window.Element &&
        activeAnchor.isConnected
      ) {
        placeCard(activeAnchor.getBoundingClientRect());
      }
    };
    window.addEventListener("resize", () => {
      if (!open) return;
      reposition();
      window.cancelAnimationFrame(resizeFrame);
      resizeFrame = window.requestAnimationFrame(reposition);
    });

    function bind(el, getSummary) {
      el.addEventListener("mouseenter", () => {
        const s = getSummary();
        if (s) show(el, s);
      });
      el.addEventListener("mouseleave", scheduleHide);
      el.addEventListener("focusin", () => {
        const s = getSummary();
        if (s) show(el, s);
      });
      el.addEventListener("focusout", (event) => {
        if (
          event.relatedTarget &&
          (el.contains(event.relatedTarget) ||
            card.contains(event.relatedTarget))
        )
          return;
        scheduleHide();
      });
    }

    document.addEventListener("keydown", (event) => {
      if (event.key === "Escape" && open) {
        event.preventDefault();
        hideImmediate();
      }
    });

    return { bind, hide: hideImmediate, isOpen: () => open };
  }

  const lensExplainer = createLensExplainer();

  function dossierKey(session, address) {
    return `${session?.session_id || ""}:${session?.generation || 0}:${address}`;
  }

  function classifyBinaryFunctionRole(name, dossier) {
    const low = String(name || "").toLowerCase();
    const callers = dossier?.callers?.length || 0;
    const callees = dossier?.callees?.length || 0;
    if (/^(main|_start|winmain|dllmain|entrypoint|entry|init)/u.test(low)) {
      return {
        stage: 1,
        badge: "Binary Entrypoint",
        purpose: `Entry or startup routine "${name}" observed in the analyzed binary.`,
      };
    }
    if (/^(thunk_|fun_|sub_|__|__imp_)/u.test(low) || !name) {
      return {
        stage: 4,
        badge: "Compiler Stub / Unnamed",
        purpose: `Compiler-generated or unnamed routine "${name || "function"}" recovered at this address.`,
      };
    }
    if (
      /\b(handle|dispatch|serve|route|process|probe|run|execute|parse|verify)\b/u.test(
        low,
      ) ||
      (callers > 0 && callees > 0)
    ) {
      return {
        stage: 2,
        badge: "Core Logic / Handler",
        purpose: `Processing or orchestration routine "${name}" observed in the recovered binary.`,
      };
    }
    if (callees === 0 && callers > 0) {
      return {
        stage: 3,
        badge: "Leaf Helper Routine",
        purpose: `Helper or data-level routine "${name}" called by ${callers} ${callers === 1 ? "caller" : "callers"}.`,
      };
    }
    if (callers === 0 && callees > 0) {
      return {
        stage: 1,
        badge: "Root Caller Routine",
        purpose: `Top-level routine "${name}" calling ${callees} downstream ${callees === 1 ? "function" : "functions"}.`,
      };
    }
    return {
      stage: 3,
      badge: "Helper / Data Routine",
      purpose: `Recovered binary function "${name}" available for pseudocode and assembly inspection.`,
    };
  }

  function describeSidebarRow(row, activePane) {
    if (activePane === "strings") {
      return {
        badge: "Embedded Binary String",
        title: row.value || row.address || "String",
        path: row.address || "",
        purpose: `Static text literal stored inside the binary at ${row.address}.${row.truncated ? " Showing a bounded excerpt." : ""}`,
        connectionStory:
          "Click this string to inspect which functions or instructions reference it.",
        chips: [],
      };
    }
    if (activePane === "segments") {
      const segName = String(row.name || "").toLowerCase();
      const perms = String(row.permissions || "").toLowerCase();
      let meaning = "Memory section mapped from the analyzed binary image.";
      if (segName.includes("text") || perms.includes("x")) {
        meaning =
          "Executable code region holding machine instructions for functions.";
      } else if (segName.includes("rodata") || segName.includes("rdata")) {
        meaning =
          "Read-only data region storing fixed constants and embedded strings.";
      } else if (segName.includes("data") || segName.includes("bss")) {
        meaning =
          "Read-write data region holding mutable global or static variables.";
      }
      return {
        badge: `Memory Region${row.permissions ? ` (${row.permissions})` : ""}`,
        title: row.name || row.start || "Segment",
        path: [row.start, row.end].filter(Boolean).join("–"),
        purpose: meaning,
        connectionStory: [row.permissions, row.address_space]
          .filter(Boolean)
          .join(" · "),
        chips: [],
      };
    }
    const cached = current
      ? dossierCache.get(dossierKey(current, row.address))
      : null;
    const role = classifyBinaryFunctionRole(row.name, cached);
    let connectionStory =
      "Select this function to load recovered callers, callees, and pseudocode.";
    const chips = [];
    if (cached) {
      const inList = cached.callers || [];
      const outList = cached.callees || [];
      const inTop = inList
        .slice(0, 2)
        .map((c) => c.name || c.address)
        .join(", ");
      const outTop = outList
        .slice(0, 2)
        .map((c) => c.name || c.address)
        .join(", ");
      connectionStory =
        !inList.length && !outList.length
          ? "No direct callers or callees were recovered for this function."
          : `${inList.length ? `Called by ${inList.length} (${inTop}${inList.length > 2 ? ", …" : ""})` : "No recovered callers"} · ${outList.length ? `Calls ${outList.length} (${outTop}${outList.length > 2 ? ", …" : ""})` : "No outgoing calls"}`;
      if (cached.basic_blocks?.length) {
        chips.push(`${cached.basic_blocks.length} basic blocks`);
      }
      for (const str of (cached.referenced_strings || []).slice(0, 3)) {
        if (str.value) chips.push(str.value.slice(0, 28));
      }
    }
    return {
      badge: role.badge,
      title: row.name || row.address,
      path: row.address || "",
      purpose: role.purpose,
      connectionStory,
      chips,
      chipsLabel: chips.length ? "Observed clues" : "",
    };
  }

  function describeProcedureLink(procedure) {
    const cached =
      current && procedure?.address
        ? dossierCache.get(dossierKey(current, procedure.address))
        : null;
    const role = classifyBinaryFunctionRole(procedure?.name, cached);
    return {
      badge: role.badge,
      title: procedure?.name || "Function",
      path: procedure?.address || "",
      purpose: role.purpose,
      connectionStory: cached
        ? `Called by ${cached.callers?.length || 0} · Calls ${cached.callees?.length || 0}`
        : "Click to jump to this function and inspect its pseudocode and assembly.",
      chips: [],
    };
  }

  function summarizeWorkspaceNode(item, graph) {
    const nodes = graph?.nodes || [];
    const edges = graph?.edges || [];
    const byId = new Map(nodes.map((n) => [n.id, n]));
    const children = new Map();
    for (const n of nodes) {
      const p = n.parent || null;
      if (!children.has(p)) children.set(p, []);
      children.get(p).push(n);
    }
    const descIds = new Set([item.id]);
    const descItems = [];
    const q = [item.id];
    while (q.length) {
      const id = q.shift();
      for (const ch of children.get(id) || []) {
        descItems.push(ch);
        if (!descIds.has(ch.id)) {
          descIds.add(ch.id);
          q.push(ch.id);
        }
      }
    }
    const incoming = new Map();
    const outgoing = new Map();
    let hasInHttp = false;
    let hasOutHttp = false;
    const lift = (id) => {
      let cur = byId.get(id);
      const seen = new Set();
      while (cur && !seen.has(cur.id)) {
        seen.add(cur.id);
        if (cur.kind === "module" || !cur.parent) return cur;
        cur = byId.get(cur.parent);
      }
      return byId.get(id);
    };
    for (const edge of edges) {
      if (edge.kind === "spatial_cosine" || edge.kind === "topological")
        continue;
      const srcIn = descIds.has(edge.source);
      const dstIn = descIds.has(edge.target);
      if (srcIn && !dstIn) {
        if (edge.kind === "http") hasOutHttp = true;
        const peer = lift(edge.target);
        if (peer && !descIds.has(peer.id)) outgoing.set(peer.id, peer);
      } else if (dstIn && !srcIn) {
        if (edge.kind === "http") hasInHttp = true;
        const peer = lift(edge.source);
        if (peer && !descIds.has(peer.id)) incoming.set(peer.id, peer);
      }
    }
    const pText = `${item.path || ""} ${item.label || ""}`.toLowerCase();
    const dText = descItems
      .map((d) => `${d.path || ""} ${d.label || ""}`.toLowerCase())
      .join(" ");
    let badge = "Source Module";
    let stageNum = 2;
    let purpose = `Groups source code under ${item.path || item.label || item.id}.`;
    if (
      /(^|\/|\s)(tests?|specs?|scripts?|fixtures?)\b|\.(sh|ps1|bat|md|txt)$|\b(test_|verification|installation \/ recovery)\b/u.test(
        pText,
      )
    ) {
      stageNum = 4;
      badge = /\btest/u.test(pText)
        ? "Automated Test Suite"
        : "Support & Deployment Script";
      purpose = `Supports verification, tests, or setup tasks for ${item.path || item.label}.`;
    } else if (
      /(^|\/|\s)(ui|frontend|web|client|interface|cli|entry)\b|\.(html|css|jsx|tsx)$/u.test(
        pText,
      ) ||
      (hasOutHttp && !hasInHttp)
    ) {
      stageNum = 1;
      badge = "Console User Interface";
      purpose = `Entrypoints or user interface views triggering work in ${item.path || item.label}.`;
    } else if (
      /\b(memory|storage|store|db|sqlite|archive|cache|index|retrieval|mcp|library|dossier|ledger|gem-core|native|engine|contracts|config)\b|\.(cpp|cc|cxx|hpp|h|rs|json|toml)$/u.test(
        pText,
      )
    ) {
      stageNum = 3;
      badge = /\.(cpp|cc|cxx|hpp|h|rs)$|\b(native|engine|gem-core)\b/u.test(
        pText,
      )
        ? "Native C++ Engine"
        : "Storage & Memory Layer";
      purpose = `Stores records or runs native engine routines in ${item.path || item.label}.`;
    } else if (
      hasInHttp ||
      /\b(server|api|http|router|handler|controller|orchestrat|workflow|liaison|backend)\b/u.test(
        `${pText} ${dText}`,
      )
    ) {
      stageNum = 2;
      badge = "HTTP Backend Server";
      purpose = `Coordinates API routes, workflows, or backend logic in ${item.path || item.label}.`;
    } else if (outgoing.size > 0 && incoming.size === 0) {
      stageNum = 1;
    } else if (incoming.size > 0 && outgoing.size === 0) {
      stageNum = 3;
    }

    const inArr = [...incoming.values()];
    const outArr = [...outgoing.values()];
    const inTop = inArr
      .slice(0, 2)
      .map((n) => n.label || n.path || n.id)
      .join(", ");
    const outTop = outArr
      .slice(0, 2)
      .map((n) => n.label || n.path || n.id)
      .join(", ");
    const connectionStory =
      !inArr.length && !outArr.length
        ? "No direct static links observed at this level."
        : `${inArr.length ? `Receives calls from ${inArr.length} (${inTop}${inArr.length > 2 ? ", …" : ""})` : "No incoming callers observed"} · ${outArr.length ? `Sends work to ${outArr.length} (${outTop}${outArr.length > 2 ? ", …" : ""})` : "No outgoing calls observed"}`;
    const chips = descItems
      .filter((d) => d.kind === "symbol")
      .slice(0, 5)
      .map((d) => d.label || d.id);
    return {
      stageNum,
      badge,
      title: item.label || item.path || item.id,
      path: item.path && item.path !== item.label ? item.path : "",
      purpose,
      connectionStory,
      incoming: inArr,
      outgoing: outArr,
      chips: chips.length
        ? chips
        : descItems
            .filter((d) => d.kind === "file")
            .slice(0, 4)
            .map((d) => d.label || d.path),
      chipsLabel: chips.length ? "Key functions & symbols" : "Files in module",
    };
  }

  function activity(message) {
    const log = byId("rcLog");
    if (log.firstElementChild?.textContent === message) return;
    log.prepend(node("li", message));
    if (log.children.length > 10) log.lastElementChild.remove();
  }

  function status(message, kind = "", log = true) {
    byId("rcState").textContent = message;
    byId("rcLed").className = "rc-led " + kind;
    if (log) activity(message);
  }

  async function request(operation, fields = {}) {
    if (!project || !window.__ANISGUARD_TOKEN__) {
      throw new Error("Open Source Lens from the AnisGuard workspace.");
    }
    const endpoint =
      operation === "verify_export"
        ? "/api/source-lens/verify-behavior"
        : "/api/source-lens-workbench";
    const response = await fetch(endpoint, {
      method: "POST",
      cache: "no-store",
      credentials: "same-origin",
      headers: {
        "Content-Type": "application/json",
        "X-AnisGuard-Token": window.__ANISGUARD_TOKEN__,
      },
      body: JSON.stringify({ ...fields, operation, repo_scope: project }),
    });
    const data = await response.json();
    if (!response.ok || !data.success) {
      const error = new Error(data.error || "Source Lens request failed.");
      error.code = data.code;
      error.status = response.status;
      throw error;
    }
    if (data.repo_scope !== project || !data.result) {
      throw new Error("The response belongs to a different workspace.");
    }
    return data.result;
  }

  function identity(session) {
    return { session_id: session.session_id, generation: session.generation };
  }

  function isCurrent(session) {
    return Boolean(
      current &&
      current.session_id === session.session_id &&
      current.generation === session.generation,
    );
  }

  async function scoped(operation, session, fields = {}) {
    const result = await request(operation, {
      ...fields,
      ...identity(session),
    });
    if (
      result.session_id !== session.session_id ||
      result.generation !== session.generation
    ) {
      throw new Error("The response belongs to a different artifact session.");
    }
    return result;
  }

  function controls() {
    const ready = current?.status === "ready";
    const singleFunction = current?.analysis_scope === "selected_function";
    const pending = importing.has(current?.status);
    const cleanupPending = current?.status === "cleanup_pending";
    const canOpen =
      !opening &&
      !inspecting &&
      !ready &&
      !pending &&
      !cleanupPending &&
      !closing.has(current?.status);
    byId("rcOpenTarget").disabled =
      !canOpen || !(symbolInput.value ? selectedAvailable : fullAvailable);
    pathInput.disabled =
      !canOpen || !(fullAvailable || selectedAvailable || preflightAvailable);
    browseButton.disabled = !project || pathInput.disabled;
    if (browseButton.disabled && picker.open) picker.close();
    symbolInput.disabled = !canOpen || !selectedAvailable;
    const provider = optionalProviders.find(
      ({ id }) => id === providerInput.value,
    );
    byId("rcScan").disabled =
      !canOpen || !preflightAvailable || !pathInput.value;
    byId("rcRunProvider").disabled =
      !canOpen || !provider?.available || !pathInput.value;
    byId("rcCancel").disabled = !pending;
    byId("rcClose").disabled =
      (!ready && !cleanupPending) ||
      ((exporting || verifying) && Boolean(recovered));
    filter.disabled = !ready || singleFunction;
    byId("rcPrev").disabled = !ready || offset === 0;
    byId("rcNext").disabled = !ready || nextOffset === null;
    for (const tab of sideButtons) {
      const active = tab.dataset.side === pane;
      tab.disabled =
        !ready || (singleFunction && tab.dataset.side !== "functions");
      tab.classList.toggle("on", active);
      tab.setAttribute("aria-pressed", String(active));
    }
    if (linearButton) {
      linearButton.disabled = !ready && !project;
      linearButton.setAttribute("aria-pressed", String(linearFlowActive));
      linearButton.classList.toggle("on", linearFlowActive);
    }
  }

  function clearInspection() {
    window.clearTimeout(filterTimer);
    listRevision += 1;
    stageRevision += 1;
    selected = null;
    linearSelectedId = null;
    linearFlowActive = false;
    dossierCache.clear();
    lensExplainer.hide();
    history.length = 0;
    offset = 0;
    nextOffset = null;
    rows = [];
    filter.value = "";
    list.replaceChildren();
    byId("rcPage").textContent = "";
  }

  function artifactStatus(update) {
    const before = current?.status;
    current = update;
    const ready = update.status === "ready";
    const waiting = importing.has(update.status) || closing.has(update.status);
    const failed =
      update.status === "failed" || update.status === "cleanup_pending";
    status(
      update.message,
      ready ? "ready" : waiting ? "busy" : failed ? "off" : "",
    );
    byId("rcScope").textContent = update.artifact
      ? project + " · " + update.artifact.path + " · " + update.artifact.format
      : project;
    const findings =
      update.status === "closed" || update.status === "cancelled"
        ? null
        : update.preflight;
    const warningKey = findings?.warnings.length ? update.artifact.sha256 : "";
    const notice = byId("rcNativeProtection");
    if (notice.dataset.artifact !== warningKey) {
      notice.dataset.artifact = warningKey;
      showProtection(notice, warningKey ? findings : null);
    }
    if (before !== update.status) {
      if (ready) {
        linearFlowActive = false;
        linearSelectedId = null;
        const singleFunction = update.analysis_scope === "selected_function";
        if (singleFunction) {
          pane = "functions";
          filter.placeholder = "Filter functions";
        }
        stage.replaceChildren(
          node("h2", "Native analysis"),
          node(
            "p",
            singleFunction
              ? "Opening the recovered function."
              : "Choose a function to inspect the recovered implementation.",
          ),
        );
        void loadList();
      } else if (before === "ready" || !waiting) {
        clearInspection();
        if (recovered) setRecovered(null);
        stage.replaceChildren(
          node("h2", "Native analysis"),
          node("p", update.message),
        );
      }
    }
    controls();
    window.clearTimeout(pollTimer);
    if (waiting || ready) {
      pollTimer = window.setTimeout(
        () => void poll(update),
        ready ? 5000 : 700,
      );
    }
  }

  function showProtection(container, result) {
    container.replaceChildren();
    if (!result) return;
    container.append(
      node(
        "p",
        result.warnings.length
          ? "Protection markers found"
          : "No known markers appeared in the sampled bytes.",
      ),
    );
    if (result.warnings.length) {
      const items = node("ul");
      for (const warning of result.warnings) {
        items.append(
          node("li", `${warning.message} Byte offset ${warning.offset}.`),
        );
      }
      container.append(items);
    }
    container.append(
      node(
        "p",
        `${result.sampled_bytes.toLocaleString()} bytes checked. ${result.limitation}`,
      ),
    );
  }

  function providerSelection() {
    const provider = optionalProviders.find(
      ({ id }) => id === providerInput.value,
    );
    byId("rcProviderSelectorLabel").hidden = !provider?.selector_label;
    providerSelector.required = Boolean(provider?.selector_label);
    byId("rcProviderSelectorName").textContent = provider?.selector_label || "";
    byId("rcProviderState").textContent = provider
      ? `${provider.format_label} · ${provider.message}`
      : "";
    controls();
  }

  async function inspectArtifact(operation, fields, container, render) {
    inspecting = true;
    controls();
    container.replaceChildren(node("p", "Checking the artifact…"));
    try {
      render(
        container,
        await request(operation, { path: pathInput.value, ...fields }),
      );
    } catch (error) {
      container.replaceChildren(node("p", error.message));
    } finally {
      inspecting = false;
      controls();
    }
  }

  async function poll(session) {
    if (!isCurrent(session)) return;
    try {
      const update = await scoped("status", session);
      if (current === session) artifactStatus(update);
    } catch (error) {
      if (current !== session) return;
      if (error.code === "stale_session") {
        artifactStatus({ status: "failed", message: error.message });
        return;
      }
      status(error.message, "off");
      pollTimer = window.setTimeout(() => void poll(session), 5000);
    }
  }

  function renderList() {
    const contents = rows.map((row) => {
      const active = pane === "functions" && row.address === selected;
      const label = pane === "functions" ? row.name : row.value || row.name;
      const action =
        pane === "functions"
          ? () => {
              linearFlowActive = false;
              controls();
              void openFunction(row.address);
            }
          : () => {
              linearFlowActive = false;
              controls();
              void inspectLocation(row);
            };
      const item = button("", action, "rc-item" + (active ? " on" : ""));
      if (pane === "functions")
        item.setAttribute("aria-pressed", String(active));
      item.append(
        node("span", row.address || row.start, "a"),
        node("span", row.truncated ? label + " (excerpt)" : label, "t"),
      );
      item.dataset.entryLabel = label;
      lensExplainer.bind(item, () => describeSidebarRow(row, pane));
      return item;
    });
    list.replaceChildren(...contents);
  }

  async function loadList() {
    const session = current;
    if (session?.status !== "ready") return;
    const revision = ++listRevision;
    const currentPane = panes[pane];
    nextOffset = null;
    rows = [];
    list.replaceChildren(
      node("p", "Loading " + currentPane.label + "…", "rc-more"),
    );
    byId("rcPage").textContent = "";
    controls();
    try {
      const result = await scoped(currentPane.operation, session, {
        offset,
        limit: pageSize,
        query: filter.value.trim(),
      });
      if (
        revision !== listRevision ||
        !isCurrent(session) ||
        current.status !== "ready"
      )
        return;
      rows = result[currentPane.operation];
      nextOffset = result.next_offset;
      if (rows.length) {
        renderList();
        if (session.analysis_scope === "selected_function" && rows.length === 1)
          void openFunction(rows[0].address, false);
        else if (linearFlowActive && pane === "functions")
          void renderLinearFlow();
        byId("rcPage").textContent =
          `${offset + 1}–${offset + rows.length} of ${result.total}`;
      } else {
        list.replaceChildren(
          node("p", "No matching " + currentPane.label + ".", "rc-more"),
        );
      }
    } catch (error) {
      if (
        revision !== listRevision ||
        !isCurrent(session) ||
        current.status !== "ready"
      )
        return;
      list.replaceChildren(
        node("p", error.message, "rc-more"),
        button("Retry", () => void loadList()),
      );
    }
    controls();
  }

  function codePane(title, value, coverage, highlight = false) {
    const wrapper = node("section", null, "rc-pane");
    const heading = node("header", title);
    if (coverage?.truncated) heading.append(node("span", "Excerpt"));
    const code = node("pre", null, "rc-code");
    code.tabIndex = 0;
    code.setAttribute("aria-label", title);
    if (!value) {
      code.textContent = coverage?.available
        ? "No entries returned."
        : "Unavailable.";
    } else if (highlight) {
      code.append(window.AnisGuardLensCode.highlight(value));
    } else {
      code.textContent = value;
    }
    wrapper.append(heading, code);
    return wrapper;
  }

  function facet(panel, key, dossier, makeItem) {
    panel.append(node("h3", facetNames[key]));
    const values = dossier[key];
    const coverage = dossier.coverage?.[key];
    if (!values?.length) {
      panel.append(
        node(
          "p",
          coverage?.available ? "No entries returned." : "Unavailable.",
        ),
      );
      return;
    }
    if (coverage?.truncated) {
      panel.append(
        node("p", `Showing ${values.length} of ${coverage.total} entries.`),
      );
    }
    const entries = node("ul", null, "rc-reference-list");
    for (const value of values) entries.append(makeItem(value));
    panel.append(entries);
  }

  function procedureLink(procedure) {
    if (!procedure?.address) return node("span", "No resolved function");
    const link = button(
      `${procedure.name || "Function"} (${procedure.address})`,
      () => {
        linearFlowActive = false;
        controls();
        void openFunction(procedure.address);
      },
    );
    lensExplainer.bind(link, () => describeProcedureLink(procedure));
    return link;
  }

  function referenceItem(reference, incoming) {
    const item = node("li");
    const description = [reference.source_address, reference.target_address]
      .filter(Boolean)
      .join(" → ");
    item.append(node("code", description), " " + (reference.kind?.type || ""));
    const procedure = incoming
      ? reference.source_procedure
      : reference.target_procedure;
    if (procedure?.address) item.append(" ", procedureLink(procedure));
    return item;
  }

  function pseudocodeQualityPanel(report, artifactMarkerShown = false) {
    const labels = {
      no_known_markers: "No known markers found",
      limited: "Review suggested",
      incomplete: "Incomplete recovery indicated",
      unavailable: "Pseudocode unavailable",
    };
    if (!report || !Object.hasOwn(labels, report.status)) return null;
    const region = node("section", null, "rc-pseudocode-quality");
    region.setAttribute("aria-label", "Pseudocode confidence");
    region.dataset.quality = report.status;
    region.append(node("strong", labels[report.status]));
    const cues = Array.isArray(report.warnings) ? report.warnings : [];
    const displayedWarnings = cues.filter(
      (cue) => !artifactMarkerShown || cue.id !== "artifact_packer_marker",
    );
    if (displayedWarnings.length) {
      const warnings = node("ul");
      for (const cue of displayedWarnings) {
        const where = Number.isSafeInteger(cue.line)
          ? ` (pseudocode line ${cue.line})`
          : Number.isSafeInteger(cue.byte_offset)
            ? ` (artifact byte ${cue.byte_offset})`
            : "";
        warnings.append(node("li", cue.message + where));
      }
      region.append(warnings);
    }
    if (report.limitation) region.append(node("p", report.limitation));
    return region;
  }

  function showFunction(dossier) {
    const head = node("header", null, "rc-fhead");
    const title = node("div", null, "grow");
    title.append(
      node("h2", dossier.name || "Function"),
      node("code", dossier.address, "addr"),
    );
    head.append(title);
    const singleFunction = current?.analysis_scope === "selected_function";
    if (
      !singleFunction &&
      dossier.pseudocode &&
      !dossier.coverage?.pseudocode?.truncated
    ) {
      head.append(
        button("Review recovered pseudocode", () => setRecovered(dossier)),
      );
    }
    if (history.length) {
      head.append(
        button(
          "Previous function",
          () => void openFunction(history.pop(), false),
        ),
      );
    }
    const tabs = node("nav", null, "rc-ftabs");
    tabs.setAttribute("aria-label", "Function details");
    const content = node("div");
    const panels = {
      Code() {
        const split = node("div", null, "rc-split");
        split.append(
          codePane(
            "Pseudocode",
            dossier.pseudocode,
            dossier.coverage?.pseudocode,
            true,
          ),
          codePane(
            "Assembly",
            dossier.assembly?.join("\n"),
            dossier.coverage?.assembly,
          ),
        );
        if (singleFunction)
          content.append(
            node(
              "p",
              "Selected-function analysis. Whole-artifact coverage is unavailable.",
            ),
          );
        const artifactMarkerShown = current?.preflight?.warnings?.some(
          (cue) => cue.id === "packer_marker",
        );
        const quality = pseudocodeQualityPanel(
          dossier.pseudocode_quality,
          artifactMarkerShown,
        );
        if (quality) content.append(quality);
        content.append(split);
      },
      Flow() {
        const story = node("div", null, "rc-flow-story");
        const callers = dossier.callers || [];
        const callees = dossier.callees || [];
        story.append(
          node("strong", "Execution Story (Callers → Function → Callees)"),
        );
        const cols = node("div", null, "rc-linear-columns");
        const inBox = node("div", null, "rc-linear-col is-upstream");
        inBox.append(node("h3", `What calls this (${callers.length})`));
        if (callers.length) {
          const chips = node("div", null, "rc-linear-chips");
          for (const caller of callers.slice(0, 8)) {
            chips.append(procedureLink(caller));
          }
          inBox.append(chips);
        } else {
          inBox.append(node("p", "No callers recovered for this function."));
        }
        const outBox = node("div", null, "rc-linear-col is-downstream");
        outBox.append(node("h3", `What this calls next (${callees.length})`));
        if (callees.length) {
          const chips = node("div", null, "rc-linear-chips");
          for (const callee of callees.slice(0, 8)) {
            chips.append(procedureLink(callee));
          }
          outBox.append(chips);
        } else {
          outBox.append(
            node("p", "No outgoing function calls recovered here."),
          );
        }
        cols.append(inBox, outBox);
        story.append(cols);
        content.append(story);
        facet(content, "basic_blocks", dossier, (block) => {
          const item = node("li");
          item.append(
            node("code", [block.start, block.end].filter(Boolean).join("–")),
          );
          if (block.successors?.length) {
            item.append(" → ", node("code", block.successors.join(", ")));
            if (block.successors_truncated) item.append(" (excerpt)");
          }
          return item;
        });
      },
      References() {
        for (const key of ["callers", "callees"]) {
          facet(content, key, dossier, (procedure) => {
            const item = node("li");
            item.append(procedureLink(procedure));
            return item;
          });
        }
        for (const key of ["incoming_references", "outgoing_references"]) {
          facet(content, key, dossier, (reference) =>
            referenceItem(reference, key === "incoming_references"),
          );
        }
      },
      Data() {
        for (const key of ["referenced_strings", "referenced_names"]) {
          facet(content, key, dossier, (row) =>
            node("li", [row.address, row.value].filter(Boolean).join(" ")),
          );
        }
      },
      Evidence() {
        const lines = [
          ["Artifact", dossier.artifact?.path],
          ["SHA-256", dossier.artifact?.sha256],
          ["Evidence ID", dossier.evidence_id],
          [
            "Engine",
            [dossier.engine?.rea, dossier.engine?.ghidra]
              .filter(Boolean)
              .join(" / "),
          ],
        ];
        for (const [label, value] of lines) {
          if (!value) continue;
          const entry = node("p", null, "rc-evidence");
          entry.append(node("strong", label), " ", node("code", value));
          content.append(entry);
        }
        for (const limitation of dossier.limitations || [])
          content.append(node("p", limitation));
      },
    };
    function selectTab(name) {
      for (const tab of tabs.children) {
        const active = tab.textContent === name;
        tab.classList.toggle("on", active);
        tab.setAttribute("aria-pressed", String(active));
      }
      content.replaceChildren();
      panels[name]();
    }
    for (const name of Object.keys(panels))
      tabs.append(button(name, () => selectTab(name), ""));
    stage.replaceChildren(head, tabs, content);
    selectTab("Code");
  }

  async function openFunction(address, remember = true) {
    const session = current;
    if (!address || session?.status !== "ready") return;
    const revision = ++stageRevision;
    const previous = selected;
    const key = dossierKey(session, address);
    const cached = dossierCache.get(key);
    if (!cached) {
      stage.replaceChildren(
        node("h2", "Analyzing function"),
        node("p", address),
      );
    }
    try {
      const dossier =
        cached || (await scoped("function", session, { address }));
      dossierCache.set(key, dossier);
      if (
        revision !== stageRevision ||
        !isCurrent(session) ||
        current.status !== "ready"
      )
        return;
      if (remember && previous && previous !== address) history.push(previous);
      if (history.length > 32) history.shift();
      selected = address;
      if (pane === "functions" && rows.length) {
        for (const row of list.querySelectorAll(".rc-item")) {
          const active = row.querySelector(".a").textContent === selected;
          row.classList.toggle("on", active);
          row.setAttribute("aria-pressed", String(active));
        }
      }
      showFunction(dossier);
      if (!cached) {
        activity(
          `Analyzed ${dossier.name || "function"} at ${dossier.address}`,
        );
      }
    } catch (error) {
      if (
        revision !== stageRevision ||
        !isCurrent(session) ||
        current.status !== "ready"
      )
        return;
      stage.replaceChildren(
        node("h2", "Function unavailable"),
        node("p", error.message),
        button("Retry", () => void openFunction(address, remember)),
      );
    }
  }

  async function inspectLocation(row) {
    const session = current;
    if (session?.status !== "ready") return;
    const revision = ++stageRevision;
    const isString = pane === "strings";
    const address = isString ? row.address : row.start;
    stage.replaceChildren(
      node("h2", isString ? "String" : row.name || "Memory region"),
      node("code", [address, row.end].filter(Boolean).join("–")),
    );
    if (isString) {
      stage.append(node("p", row.value), node("p", "Checking references…"));
      if (row.truncated)
        stage.prepend(node("p", "Showing a bounded string excerpt."));
    } else {
      stage.append(
        node(
          "p",
          [row.permissions, row.address_space].filter(Boolean).join(" · "),
        ),
      );
      return;
    }
    try {
      const result = await scoped("xrefs", session, { address });
      if (
        revision !== stageRevision ||
        !isCurrent(session) ||
        current.status !== "ready"
      )
        return;
      stage.lastElementChild.textContent = result.references.length
        ? `References (${result.references.length}${result.truncated ? " shown" : ""})`
        : "No references returned.";
      const items = node("ul", null, "rc-reference-list");
      for (const reference of result.references)
        items.append(node("li", reference.address));
      stage.append(items);
      for (const limitation of result.limitations || [])
        stage.append(node("p", limitation));
    } catch (error) {
      if (
        revision !== stageRevision ||
        !isCurrent(session) ||
        current.status !== "ready"
      )
        return;
      stage.lastElementChild.textContent = error.message;
    }
  }

  function chooseWorkspaceFile(path) {
    if (browseButton.disabled) return;
    const previous = pathInput.value;
    pathInput.value = path;
    if (pathInput.value !== path) {
      pathInput.value = previous;
      browseStatus.textContent =
        "This file name cannot be entered in Source Lens.";
      return;
    }
    pathInput.dispatchEvent(new window.Event("input", { bubbles: true }));
    pathInput.dispatchEvent(new window.Event("change", { bubbles: true }));
    picker.close();
  }

  function renderBrowseListing(data) {
    byId("rcBrowseFolder").textContent = data.current;
    const rows = [];
    for (const entry of data.directories) {
      const open = button(
        entry.name,
        () => void loadBrowseFolder(entry.path),
        "rc-btn rc-file-picker-row rc-file-picker-folder",
      );
      open.setAttribute("aria-label", `Open folder ${entry.name}`);
      rows.push(open);
    }
    for (const entry of data.files) {
      const choose = button(
        entry.name,
        () => chooseWorkspaceFile(entry.path),
        "rc-btn rc-file-picker-row",
      );
      choose.setAttribute("aria-label", `Choose file ${entry.name}`);
      rows.push(choose);
    }
    browseList.replaceChildren(...rows);
    browseList.scrollTop = 0;
    browseStatus.textContent = rows.length ? "" : "This page is empty.";
  }

  async function loadBrowseFolder(path, offset = 0) {
    browseController?.abort();
    const controller = new window.AbortController();
    browseController = controller;
    browseStatus.textContent = "Loading folder…";
    browseList.inert = true;
    browseUp.disabled = browsePrevious.disabled = browseNext.disabled = true;
    const query = new window.URLSearchParams({
      repo_scope: project,
      path,
      offset,
    });
    try {
      const response = await fetch(`/api/fs-browse?${query}`, {
        headers: { "X-AnisGuard-Token": window.__ANISGUARD_TOKEN__ || "" },
        signal: controller.signal,
        cache: "no-store",
        credentials: "same-origin",
      });
      const data = await response.json();
      if (!picker.open || controller.signal.aborted) return;
      if (!response.ok)
        throw new Error(data.error || "Could not open this folder.");
      if (data.repo_scope !== project || data.current !== path) {
        throw new Error(
          "The file browser returned a different workspace or folder.",
        );
      }
      renderBrowseListing(data);
      browseListing = data;
    } catch (error) {
      if (!picker.open || controller.signal.aborted) return;
      browseStatus.textContent = error.message;
    } finally {
      if (picker.open && !controller.signal.aborted) {
        browseList.inert = false;
        browseUp.disabled = !browseListing?.parent;
        browsePrevious.disabled = !(browseListing?.offset > 0);
        browseNext.disabled = browseListing?.next_offset == null;
        if (document.activeElement !== browseCancel)
          browseList.focus({ preventScroll: true });
      }
    }
  }

  browseButton.addEventListener("click", () => {
    browseListing = null;
    browseList.replaceChildren();
    byId("rcBrowseFolder").textContent = project;
    picker.showModal();
    void loadBrowseFolder(project);
  });
  browseUp.addEventListener("click", () => {
    void loadBrowseFolder(browseListing.parent);
  });
  browsePrevious.addEventListener("click", () => {
    const { current, offset, page_size } = browseListing;
    void loadBrowseFolder(current, offset - page_size);
  });
  browseNext.addEventListener("click", () => {
    void loadBrowseFolder(browseListing.current, browseListing.next_offset);
  });
  browseCancel.addEventListener("click", () => picker.close());
  picker.addEventListener("close", () => {
    if (!picker.open) browseController?.abort();
  });

  byId("rcOpen").addEventListener("submit", async (event) => {
    event.preventDefault();
    if (byId("rcOpenTarget").disabled) return;
    const path = pathInput.value;
    const symbol = symbolInput.value;
    opening = true;
    clearInspection();
    controls();
    status("Opening artifact…", "busy");
    try {
      artifactStatus(
        await request("open", symbol ? { path, symbol } : { path }),
      );
    } catch (error) {
      status(error.message, "off");
    } finally {
      opening = false;
      controls();
    }
  });

  symbolInput.addEventListener("input", () => {
    byId("rcOpenTarget").textContent = symbolInput.value
      ? "Analyze function"
      : "Open artifact";
    controls();
  });

  async function closeArtifact() {
    const session = current;
    if (!session) return;
    byId("rcClose").disabled = true;
    byId("rcCancel").disabled = true;
    try {
      const update = await scoped("close", session);
      if (isCurrent(session)) artifactStatus(update);
    } catch (error) {
      if (isCurrent(session)) status(error.message, "off");
      controls();
    }
  }

  byId("rcCancel").addEventListener("click", closeArtifact);
  byId("rcClose").addEventListener("click", closeArtifact);
  pathInput.addEventListener("input", () => {
    byId("rcProtection").replaceChildren();
    byId("rcProviderOutput").replaceChildren();
    controls();
  });
  providerInput.addEventListener("change", () => {
    providerSelector.value = "";
    byId("rcProviderOutput").replaceChildren();
    providerSelection();
  });
  byId("rcScan").addEventListener("click", () => {
    void inspectArtifact("preflight", {}, byId("rcProtection"), showProtection);
  });
  byId("rcProviderForm").addEventListener("submit", (event) => {
    event.preventDefault();
    if (byId("rcRunProvider").disabled) return;
    const fields = { provider: providerInput.value };
    if (providerSelector.required) fields.selector = providerSelector.value;
    void inspectArtifact(
      "run_provider",
      fields,
      byId("rcProviderOutput"),
      (container, result) => {
        container.replaceChildren(
          node("h3", result.provider.label),
          node("p", result.limitation),
          node("p", `Artifact SHA-256 ${result.artifact.sha256}`),
          node(
            "p",
            `Engine executable SHA-256 ${result.provider.executable_sha256}`,
          ),
          node("p", `Output SHA-256 ${result.output.sha256}`),
          node("pre", result.output.text),
        );
        if (result.diagnostic_output_present) {
          container.append(
            node("p", "The engine reported diagnostics during this run."),
          );
        }
      },
    );
  });
  for (const tab of sideButtons) {
    tab.addEventListener("click", () => {
      if (pane === tab.dataset.side) return;
      window.clearTimeout(filterTimer);
      pane = tab.dataset.side;
      offset = 0;
      filter.value = "";
      filter.placeholder = "Filter " + panes[pane].label;
      void loadList();
    });
  }
  filter.maxLength = 120;
  filter.addEventListener("input", () => {
    window.clearTimeout(filterTimer);
    listRevision += 1;
    filterTimer = window.setTimeout(() => {
      offset = 0;
      void loadList();
    }, 250);
  });
  byId("rcPrev").addEventListener("click", () => {
    offset = Math.max(0, offset - pageSize);
    void loadList();
  });
  byId("rcNext").addEventListener("click", () => {
    if (nextOffset === null) return;
    offset = nextOffset;
    void loadList();
  });

  const reuseForm = byId("rcReuseForm");
  const reusePreview = byId("rcReusePreview");
  const reuseStatus = byId("rcReuseStatus");
  const exportButton = byId("rcExport");
  const verifyButton = byId("rcVerifyExport");
  const verificationPanel = byId("rcExportVerification");
  let reviewRevision = 0;
  let reviewed = null;
  let exporting = false;
  let verifying = false;
  let savedBundleHash = null;
  let recovered = null;

  function setRecovered(dossier) {
    if (exporting || verifying) return;
    recovered = dossier
      ? { ...identity(dossier), address: dossier.address }
      : null;
    byId("rcRecovered").hidden = !recovered;
    reuseForm.elements.source_path.required = !recovered;
    if (dossier) {
      byId("rcRecoveredLabel").textContent =
        dossier.name + " · " + dossier.address + " · " + dossier.artifact.path;
      byId("rcReuse").open = true;
      byId("rcReuse").querySelector("summary").focus();
    }
    invalidateReview();
  }

  byId("rcRemoveRecovered").addEventListener("click", () => setRecovered(null));

  function invalidateReview() {
    reviewRevision += 1;
    reviewed = null;
    savedBundleHash = null;
    exportButton.hidden = true;
    verifyButton.hidden = true;
    verificationPanel.hidden = true;
    verificationPanel.replaceChildren();
    reusePreview.hidden = true;
    reuseStatus.textContent = "";
  }

  function renderReview(preview) {
    const summary = node("dl");
    for (const [label, key] of [
      ["Upstream", "upstream_url"],
      ["Revision", "upstream_revision"],
      ["License name", "license_label"],
      ["Permission basis", "permission_basis"],
      ["Destination", "destination"],
      ["Dependencies", "dependencies"],
      ["Assets", "assets"],
      ["Planned changes", "adaptation"],
      ["Verification plan", "verification"],
    ]) {
      const value = preview.review[key];
      if (value) summary.append(node("dt", label), node("dd", value));
    }
    reusePreview.replaceChildren(
      node("h3", "Component review"),
      node("p", preview.license_evidence),
      summary,
    );
    if (preview.analysis) {
      const analysis = preview.analysis;
      reusePreview.append(
        node("p", `Recovered function ${analysis.name} at ${analysis.address}`),
        node(
          "p",
          `Artifact ${analysis.artifact.path} · SHA-256 ${analysis.artifact.sha256}`,
        ),
        node("p", `Evidence ID ${analysis.evidence_id}`),
      );
      const quality = pseudocodeQualityPanel(analysis.pseudocode_quality);
      if (quality) reusePreview.append(quality);
    }
    reusePreview.append(verificationPanel);
    for (const file of preview.files) {
      const entry = node("details");
      entry.append(node("summary", file.path + " · " + file.role));
      entry.append(node("p", `${file.bytes} bytes · SHA-256 ${file.sha256}`));
      if (file.text_preview) entry.append(node("pre", file.text_preview));
      if (file.text_truncated)
        entry.append(node("p", "Showing a bounded excerpt."));
      reusePreview.append(entry);
    }
    reusePreview.hidden = false;
    exportButton.hidden = !preview.export_allowed;
    verifyButton.hidden = !preview.export_allowed;
    reuseStatus.textContent =
      preview.reason || "The reviewed files are ready for private export.";
  }

  reuseForm.addEventListener("input", invalidateReview);
  reuseForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (exporting || verifying) return;
    invalidateReview();
    const revision = reviewRevision;
    const form = Object.fromEntries(new window.FormData(reuseForm));
    const paths = (value) =>
      value
        .split(",")
        .map((entry) => entry.trim())
        .filter(Boolean);
    const { source_path: sources, notices, permission, ...details } = form;
    const review = {
      ...details,
      files: paths(sources),
      notices: paths(notices),
      permission: permission === "on" ? "confirmed" : "unknown",
    };
    reuseStatus.textContent = "Checking the selected local files…";
    const selection = recovered ? { review, analysis: recovered } : { review };
    try {
      const preview = await request("preview_reuse", selection);
      if (revision !== reviewRevision) return;
      reviewed = { ...selection, preview_id: preview.preview_id };
      renderReview(preview);
    } catch (error) {
      if (revision === reviewRevision) reuseStatus.textContent = error.message;
    }
  });

  function renderVerification(report) {
    const labels = {
      matched_sampled_behavior: "Sampled behavior matched",
      differences: "Differences found",
      unsupported: "Behavior comparison unavailable for this component",
      unavailable: "Verification unavailable",
    };
    verificationPanel.hidden = false;
    verificationPanel.dataset.state = report.status;
    const heading = node(
      "strong",
      labels[report.status] || "Behavior verification",
    );
    if (report.verification_mode === "direct") {
      heading.append(node("span", "Direct", "rc-tag ro"));
    } else if (report.verification_mode === "with_deterministic_stubs") {
      heading.append(node("span", "With deterministic stubs", "rc-tag"));
    }
    verificationPanel.replaceChildren(
      heading,
      node("p", report.reason),
      node(
        "p",
        report.evidence === "verified_private_zip"
          ? `Verified saved ZIP · SHA-256 ${report.bundle_sha256}`
          : "Checked the reviewed files before ZIP export.",
      ),
    );
    for (const [side, label, model] of [
      ["reference", "Recovered reference", report.reference],
      ["component", "Exported component", report.component],
    ]) {
      if (!model) continue;
      const signature = model.signature;
      const compilerInput =
        model.compiler_input === "normalized_c_tokens"
          ? "validated C tokens"
          : "exact Python bytes";
      const detail = node("details");
      detail.append(
        node(
          "summary",
          `${label} · ${signature.symbol}(${signature.arguments.join(", ")})`,
        ),
        node(
          "p",
          `${model.path} · ${model.compiler.replaceAll("_", " ")} · ${compilerInput}`,
        ),
        node("pre", JSON.stringify(model.control_flow_blocks, null, 2)),
      );
      if (model.included_helpers?.length) {
        detail.append(
          node("p", `Included helpers · ${model.included_helpers.join(", ")}`),
        );
      }
      if (report.stubs?.[side]?.length) {
        const mocks = node("ul");
        for (const {
          symbol,
          return_value: value,
          sampled_calls: calls,
        } of report.stubs[side]) {
          mocks.append(
            node(
              "li",
              `${symbol} returns ${JSON.stringify(value)} · ${calls} sampled calls`,
            ),
          );
        }
        detail.append(node("p", "Deterministic stub returns"), mocks);
      }
      verificationPanel.append(detail);
    }
    if (typeof report.signature_match === "boolean") {
      verificationPanel.append(
        node(
          "p",
          `Signature ${report.signature_match ? "agrees" : "differs"}. Control-flow blocks ${report.control_flow_match ? "agree" : "differ"}.`,
        ),
      );
    }
    if (report.vectors?.length) {
      const vectors = node("details");
      const examples = node("ul");
      vectors.append(
        node(
          "summary",
          `${report.vectors.filter(({ match }) => match).length} of ${report.vectors.length} sampled outputs agreed`,
        ),
        examples,
      );
      for (const row of report.vectors) {
        examples.append(
          node(
            "li",
            `(${row.inputs.map((input) => JSON.stringify(input)).join(", ")}) · recovered ${row.reference} · export ${row.component}${row.match ? "" : " · differs"}`,
          ),
        );
      }
      verificationPanel.append(vectors);
    }
    if (report.limitation)
      verificationPanel.append(node("p", report.limitation));
  }

  async function checkExport(revision) {
    verificationPanel.dataset.state = "";
    verificationPanel.hidden = false;
    verificationPanel.replaceChildren(
      node(
        "p",
        savedBundleHash
          ? "Checking the saved ZIP and comparing supported behavior…"
          : "Checking the reviewed functions…",
      ),
    );
    try {
      const fields = savedBundleHash
        ? { ...reviewed, bundle_sha256: savedBundleHash }
        : reviewed;
      const report = await request("verify_export", fields);
      if (revision === reviewRevision) renderVerification(report);
    } catch (error) {
      if (revision !== reviewRevision) return;
      verificationPanel.dataset.state = "unavailable";
      verificationPanel.replaceChildren(
        node("strong", "Verification unavailable"),
        node("p", error.message),
      );
    }
  }

  function lockReview(locked) {
    for (const field of reuseForm.elements) field.disabled = locked;
    verifyButton.disabled = locked;
    exportButton.disabled = locked;
    byId("rcRemoveRecovered").disabled = locked;
    controls();
  }

  verifyButton.addEventListener("click", async () => {
    if (!reviewed || exporting || verifying) return;
    verifying = true;
    lockReview(true);
    try {
      await checkExport(reviewRevision);
    } finally {
      verifying = false;
      if (recovered && (!isCurrent(recovered) || current.status !== "ready"))
        setRecovered(null);
      lockReview(false);
    }
  });

  exportButton.addEventListener("click", async () => {
    if (!reviewed || exporting || verifying) return;
    exporting = true;
    const revision = reviewRevision;
    lockReview(true);
    try {
      const result = await request("export_reuse", reviewed);
      if (revision === reviewRevision) {
        exportButton.hidden = true;
        savedBundleHash = result.sha256;
        reuseStatus.textContent = `Saved ${result.bundle} · SHA-256 ${result.sha256}`;
        await checkExport(revision);
      }
    } catch (error) {
      if (revision === reviewRevision) reuseStatus.textContent = error.message;
    } finally {
      exporting = false;
      if (recovered && (!isCurrent(recovered) || current.status !== "ready"))
        setRecovered(null);
      lockReview(false);
    }
  });

  async function renderLinearFlow(forceRefreshWorkspace = false) {
    const revision = ++stageRevision;
    lensExplainer.hide();
    const readyBinary = current?.status === "ready";
    const useBinary =
      linearSourceMode === "binary" ||
      (linearSourceMode === "auto" && readyBinary);
    const panel = node("section", null, "rc-linear-panel");
    panel.setAttribute("aria-label", "Linear Flow");

    const head = node("div", null, "rc-linear-head");
    const headCopy = node("div");
    headCopy.append(
      node("h2", "Linear Flow · Start → Middle → Finish"),
      node(
        "p",
        useBinary
          ? "Trace how execution moves from binary entrypoints through core handlers to helper routines. Hover or focus any card for details."
          : "Follow how requests enter the workspace UI, move through core handlers, and reach memory or native engines.",
      ),
    );
    const headActions = node("div", null, "rc-linear-actions");
    if (readyBinary && project) {
      headActions.append(
        button(
          "Binary functions",
          () => {
            linearSourceMode = "binary";
            linearSelectedId = selected;
            void renderLinearFlow();
          },
          "rc-btn small" + (useBinary ? " on" : ""),
        ),
        button(
          "Workspace modules",
          () => {
            linearSourceMode = "workspace";
            void renderLinearFlow();
          },
          "rc-btn small" + (!useBinary ? " on" : ""),
        ),
      );
    }
    if (!useBinary && project) {
      headActions.append(
        button("Reload saved map", () => void renderLinearFlow(true)),
      );
    }
    headActions.append(
      button("Close Linear Flow", () => {
        linearFlowActive = false;
        controls();
        if (readyBinary && selected) void openFunction(selected, false);
        else {
          stage.replaceChildren(
            node("h2", "Native analysis"),
            node(
              "p",
              readyBinary
                ? "Choose a function to inspect the recovered implementation."
                : "Open an artifact in this workspace. Choose a function to inspect pseudocode, assembly and references.",
            ),
          );
        }
      }),
    );
    head.append(headCopy, headActions);
    panel.append(head);

    if (useBinary) {
      const fnRows = pane === "functions" && rows.length ? rows : [];
      if (!fnRows.length) {
        panel.append(
          node(
            "p",
            "Switch the left list to Functions to load recovered binary functions into Linear Flow.",
          ),
        );
        stage.replaceChildren(panel);
        return;
      }
      const activeAddr = linearSelectedId || selected;
      const activeDossier = activeAddr
        ? dossierCache.get(dossierKey(current, activeAddr))
        : null;
      const upstreamAddrs = new Set(
        (activeDossier?.callers || []).map((c) => c.address).filter(Boolean),
      );
      const downstreamAddrs = new Set(
        (activeDossier?.callees || []).map((c) => c.address).filter(Boolean),
      );
      const spotlight = node("section", null, "rc-linear-spotlight");
      const activeRow = fnRows.find((r) => r.address === activeAddr);
      if (activeRow || activeDossier) {
        const title = activeDossier?.name || activeRow?.name || activeAddr;
        spotlight.append(node("strong", `${title} · ${activeAddr}`));
        if (activeDossier) {
          const cols = node("div", null, "rc-linear-columns");
          const inBox = node("div", null, "rc-linear-col is-upstream");
          inBox.append(
            node(
              "h3",
              `What calls this (${activeDossier.callers?.length || 0})`,
            ),
          );
          if (activeDossier.callers?.length) {
            const chips = node("div", null, "rc-linear-chips");
            for (const c of activeDossier.callers.slice(0, 8)) {
              const btn = button(
                `← ${c.name || c.address}`,
                () => void selectBinaryLinearNode(c.address),
              );
              lensExplainer.bind(btn, () => describeProcedureLink(c));
              chips.append(btn);
            }
            inBox.append(chips);
          } else {
            inBox.append(node("p", "No callers recovered for this function."));
          }
          const outBox = node("div", null, "rc-linear-col is-downstream");
          outBox.append(
            node(
              "h3",
              `What this calls next (${activeDossier.callees?.length || 0})`,
            ),
          );
          if (activeDossier.callees?.length) {
            const chips = node("div", null, "rc-linear-chips");
            for (const c of activeDossier.callees.slice(0, 8)) {
              const btn = button(
                `${c.name || c.address} →`,
                () => void selectBinaryLinearNode(c.address),
              );
              lensExplainer.bind(btn, () => describeProcedureLink(c));
              chips.append(btn);
            }
            outBox.append(chips);
          } else {
            outBox.append(node("p", "No outgoing calls recovered here."));
          }
          cols.append(inBox, outBox);
          spotlight.append(cols);
        } else {
          spotlight.append(
            node(
              "p",
              "Loading recovered callers and callees for this function…",
            ),
          );
        }
        spotlight.append(
          button(
            "Inspect pseudocode & assembly",
            () => {
              linearFlowActive = false;
              controls();
              void openFunction(activeAddr, false);
            },
            "rc-btn small go",
          ),
        );
      } else {
        spotlight.append(
          node(
            "p",
            "Click any recovered function below to highlight What calls this and What this calls next, and sync with the function list.",
          ),
        );
      }
      panel.append(spotlight);

      const stageBuckets = new Map([
        [1, []],
        [2, []],
        [3, []],
        [4, []],
      ]);
      for (const row of fnRows) {
        const cached = dossierCache.get(dossierKey(current, row.address));
        const role = classifyBinaryFunctionRole(row.name, cached);
        stageBuckets.get(role.stage).push({ row, role, cached });
      }
      const defs = [
        [
          1,
          "Stage 1 · Entrypoints & Exports",
          "Program startup and exported entry routines.",
        ],
        [
          2,
          "Stage 2 · Core Logic & Dispatch",
          "Central functions that process data and call helpers.",
        ],
        [
          3,
          "Stage 3 · Leaf Helpers & Data Routines",
          "Utility and leaf functions invoked by core logic.",
        ],
        [
          4,
          "Stage 4 · Compiler Stubs, Thunks & Unnamed",
          "Support stubs and unnamed functions collapsed for clarity.",
        ],
      ];
      const stagesWrap = node("div", null, "rc-linear-stages");
      for (const [num, title, sub] of defs) {
        const entries = stageBuckets.get(num) || [];
        const section = node(
          "section",
          null,
          "rc-linear-stage" + (num === 4 ? " is-support" : ""),
        );
        const sHead = node("div", null, "rc-linear-stage-head");
        const sMeta = node("div");
        sMeta.append(node("h3", title), node("p", sub));
        sHead.append(sMeta);
        const grid = node("div", null, "rc-linear-grid");
        grid.id = `rc-linear-stage-${num}`;
        if (num === 4) {
          grid.hidden = !linearStage4Open;
          const toggle = button(
            linearStage4Open
              ? `Hide ${entries.length} support functions`
              : `Show ${entries.length} support functions`,
            () => {
              linearStage4Open = !linearStage4Open;
              grid.hidden = !linearStage4Open;
              toggle.setAttribute("aria-expanded", String(linearStage4Open));
              toggle.textContent = linearStage4Open
                ? `Hide ${entries.length} support functions`
                : `Show ${entries.length} support functions`;
            },
          );
          toggle.setAttribute("aria-expanded", String(linearStage4Open));
          toggle.setAttribute("aria-controls", grid.id);
          sHead.append(toggle);
        }
        section.append(sHead);
        for (const entry of entries) {
          const isSel = entry.row.address === activeAddr;
          const isUp = !isSel && upstreamAddrs.has(entry.row.address);
          const isDown = !isSel && downstreamAddrs.has(entry.row.address);
          const cardBtn = button(
            "",
            () => void selectBinaryLinearNode(entry.row.address),
            "rc-linear-node" +
              (isSel ? " is-selected" : "") +
              (isUp ? " is-upstream" : "") +
              (isDown ? " is-downstream" : ""),
          );
          cardBtn.setAttribute("aria-pressed", String(isSel));
          const top = node("div", null, "rc-linear-node-top");
          top.append(node("span", entry.role.badge, "ag-explainer-badge"));
          if (isUp)
            top.append(
              node("span", "← What calls this", "rc-linear-tag is-upstream"),
            );
          else if (isDown)
            top.append(
              node(
                "span",
                "What this calls next →",
                "rc-linear-tag is-downstream",
              ),
            );
          cardBtn.append(
            top,
            node("strong", entry.row.name, "rc-linear-node-title"),
            node("span", entry.row.address, "rc-linear-node-path"),
            node("span", entry.role.purpose, "rc-linear-node-desc"),
          );
          lensExplainer.bind(cardBtn, () =>
            describeSidebarRow(entry.row, "functions"),
          );
          grid.append(cardBtn);
        }
        if (!entries.length) {
          grid.append(node("p", "No functions placed in this stage."));
        }
        section.append(grid);
        stagesWrap.append(section);
        if (num < 3) {
          stagesWrap.append(node("div", "↓ Flows into", "rc-linear-arrow"));
        }
      }
      panel.append(stagesWrap);
      stage.replaceChildren(panel);
      return;
    }

    if (!project) {
      panel.append(
        node(
          "p",
          "Open Source Lens from a workspace project to view its Linear Flow.",
        ),
      );
      stage.replaceChildren(panel);
      return;
    }

    let graph = projectFlowCache.get(project);
    if (!graph || forceRefreshWorkspace) {
      panel.append(node("p", "Loading saved workspace flow…"));
      stage.replaceChildren(panel);
      try {
        const params = new window.URLSearchParams({
          dir: project,
          selection: ".",
        });
        const response = await fetch(`/api/project-flow?${params}`, {
          cache: "no-store",
          credentials: "same-origin",
        });
        const packet = await response.json();
        if (revision !== stageRevision || !linearFlowActive) return;
        if (!response.ok) {
          throw new Error(packet.error || "Could not load saved source map.");
        }
        if (packet.repo_scope !== project) {
          throw new Error("The response belonged to a different workspace.");
        }
        graph = packet;
        projectFlowCache.set(project, graph);
      } catch (error) {
        if (revision !== stageRevision || !linearFlowActive) return;
        panel.lastElementChild.textContent = error.message;
        return;
      }
    }

    if (
      !graph ||
      graph.status === "not_analyzed" ||
      !Array.isArray(graph.nodes)
    ) {
      const empty = node("div", null, "rc-linear-spotlight");
      empty.append(
        node("strong", "No saved source map yet"),
        node(
          "p",
          "Run static source analysis in Source Map first, or open a binary artifact above to trace recovered functions.",
        ),
      );
      panel.replaceChildren(head, empty);
      stage.replaceChildren(panel);
      return;
    }

    const rootItems = graph.nodes.filter((n) => !n.parent);
    const items = rootItems.length ? rootItems : graph.nodes;
    const buckets = new Map([
      [1, []],
      [2, []],
      [3, []],
      [4, []],
    ]);
    const summaryById = new Map();
    for (const item of items.slice(0, 120)) {
      const summary = summarizeWorkspaceNode(item, graph);
      summaryById.set(item.id, summary);
      buckets.get(summary.stageNum).push({ item, summary });
    }
    const selSummary = linearSelectedId
      ? summaryById.get(linearSelectedId)
      : null;
    const upstreamIds = new Set((selSummary?.incoming || []).map((n) => n.id));
    const downstreamIds = new Set(
      (selSummary?.outgoing || []).map((n) => n.id),
    );

    const spotlight = node("section", null, "rc-linear-spotlight");
    if (selSummary) {
      spotlight.append(
        node("strong", `${selSummary.title} · ${selSummary.badge}`),
        node("p", selSummary.purpose),
      );
      const cols = node("div", null, "rc-linear-columns");
      const inBox = node("div", null, "rc-linear-col is-upstream");
      inBox.append(
        node("h3", `What calls this (${selSummary.incoming.length})`),
      );
      if (selSummary.incoming.length) {
        const chips = node("div", null, "rc-linear-chips");
        for (const peer of selSummary.incoming.slice(0, 8)) {
          chips.append(
            button(`← ${peer.label || peer.path || peer.id}`, () => {
              linearSelectedId = peer.id;
              void renderLinearFlow();
            }),
          );
        }
        inBox.append(chips);
      } else {
        inBox.append(node("p", "No upstream callers observed at this level."));
      }
      const outBox = node("div", null, "rc-linear-col is-downstream");
      outBox.append(
        node("h3", `What this calls next (${selSummary.outgoing.length})`),
      );
      if (selSummary.outgoing.length) {
        const chips = node("div", null, "rc-linear-chips");
        for (const peer of selSummary.outgoing.slice(0, 8)) {
          chips.append(
            button(`${peer.label || peer.path || peer.id} →`, () => {
              linearSelectedId = peer.id;
              void renderLinearFlow();
            }),
          );
        }
        outBox.append(chips);
      } else {
        outBox.append(node("p", "No outgoing calls observed here."));
      }
      cols.append(inBox, outBox);
      spotlight.append(cols);
    } else {
      spotlight.append(
        node(
          "p",
          "Click any workspace module below to trace What calls this and What this calls next in plain English.",
        ),
      );
    }

    const defs = [
      [
        1,
        "Stage 1 · Entrypoints & User Interface",
        "Files and modules that trigger requests or UI interactions.",
      ],
      [
        2,
        "Stage 2 · Core Orchestration & API Handlers",
        "High-connectivity central modules coordinating work.",
      ],
      [
        3,
        "Stage 3 · Storage, Memory & Native Engine",
        "Persistence, memory layers, contracts, and native engines.",
      ],
      [
        4,
        "Stage 4 · Tests & Support Scripts",
        "Automated tests and support scripts collapsed for clarity.",
      ],
    ];
    const stagesWrap = node("div", null, "rc-linear-stages");
    for (const [num, title, sub] of defs) {
      const entries = buckets.get(num) || [];
      const section = node(
        "section",
        null,
        "rc-linear-stage" + (num === 4 ? " is-support" : ""),
      );
      const sHead = node("div", null, "rc-linear-stage-head");
      const sMeta = node("div");
      sMeta.append(node("h3", title), node("p", sub));
      sHead.append(sMeta);
      const grid = node("div", null, "rc-linear-grid");
      grid.id = `rc-linear-ws-stage-${num}`;
      if (num === 4) {
        grid.hidden = !linearStage4Open;
        const toggle = button(
          linearStage4Open
            ? `Hide ${entries.length} support items`
            : `Show ${entries.length} support items`,
          () => {
            linearStage4Open = !linearStage4Open;
            grid.hidden = !linearStage4Open;
            toggle.setAttribute("aria-expanded", String(linearStage4Open));
            toggle.textContent = linearStage4Open
              ? `Hide ${entries.length} support items`
              : `Show ${entries.length} support items`;
          },
        );
        toggle.setAttribute("aria-expanded", String(linearStage4Open));
        toggle.setAttribute("aria-controls", grid.id);
        sHead.append(toggle);
      }
      section.append(sHead);
      for (const entry of entries) {
        const isSel = entry.item.id === linearSelectedId;
        const isUp = !isSel && upstreamIds.has(entry.item.id);
        const isDown = !isSel && downstreamIds.has(entry.item.id);
        const cardBtn = button(
          "",
          () => {
            linearSelectedId = entry.item.id;
            void renderLinearFlow();
          },
          "rc-linear-node" +
            (isSel ? " is-selected" : "") +
            (isUp ? " is-upstream" : "") +
            (isDown ? " is-downstream" : ""),
        );
        cardBtn.setAttribute("aria-pressed", String(isSel));
        const top = node("div", null, "rc-linear-node-top");
        top.append(node("span", entry.summary.badge, "ag-explainer-badge"));
        if (isUp)
          top.append(
            node("span", "← What calls this", "rc-linear-tag is-upstream"),
          );
        else if (isDown)
          top.append(
            node(
              "span",
              "What this calls next →",
              "rc-linear-tag is-downstream",
            ),
          );
        cardBtn.append(
          top,
          node("strong", entry.summary.title, "rc-linear-node-title"),
          ...(entry.summary.path
            ? [node("span", entry.summary.path, "rc-linear-node-path")]
            : []),
          node("span", entry.summary.purpose, "rc-linear-node-desc"),
          node(
            "span",
            `${entry.summary.incoming.length} in · ${entry.summary.outgoing.length} out`,
            "rc-linear-node-counts",
          ),
        );
        lensExplainer.bind(cardBtn, () => entry.summary);
        grid.append(cardBtn);
      }
      if (!entries.length) {
        grid.append(node("p", "No modules placed in this stage."));
      }
      section.append(grid);
      stagesWrap.append(section);
      if (num < 3) {
        stagesWrap.append(node("div", "↓ Flows into", "rc-linear-arrow"));
      }
    }
    panel.replaceChildren(head, spotlight, stagesWrap);
    stage.replaceChildren(panel);
  }

  async function selectBinaryLinearNode(address) {
    const session = current;
    if (!address || session?.status !== "ready") return;
    linearSelectedId = address;
    selected = address;
    if (pane === "functions" && rows.length) {
      for (const row of list.querySelectorAll(".rc-item")) {
        const active = row.querySelector(".a").textContent === selected;
        row.classList.toggle("on", active);
        row.setAttribute("aria-pressed", String(active));
      }
    }
    const key = dossierKey(session, address);
    if (!dossierCache.has(key)) {
      await renderLinearFlow();
      try {
        const dossier = await scoped("function", session, { address });
        if (!isCurrent(session) || current.status !== "ready") return;
        dossierCache.set(key, dossier);
      } catch {
        return;
      }
    }
    if (linearFlowActive) await renderLinearFlow();
  }

  if (linearButton) {
    linearButton.addEventListener("click", () => {
      linearFlowActive = !linearFlowActive;
      controls();
      if (linearFlowActive) {
        void renderLinearFlow();
      } else if (current?.status === "ready" && selected) {
        void openFunction(selected, false);
      } else {
        stage.replaceChildren(
          node("h2", "Native analysis"),
          node(
            "p",
            current?.status === "ready"
              ? "Choose a function to inspect the recovered implementation."
              : "Open an artifact in this workspace. Choose a function to inspect pseudocode, assembly and references.",
          ),
        );
      }
    });
  }

  byId("rcScope").textContent = project || "Workspace unavailable";
  const backProject = byId("rcBackProject");
  if (project) {
    const query = new window.URLSearchParams({
      dir: project,
      view: "source-map",
    });
    backProject.href = "/?" + query;
    backProject.textContent = "Source Map";
  }
  const frame = window.frameElement;
  if (frame?.hasAttribute("data-source-lens-console")) {
    byId("consolePage").dataset.embedded = "";
    backProject.hidden = true;
    document.addEventListener("keydown", (event) => {
      if (picker.open) return;
      if (event.key === "Escape" && !event.defaultPrevented) {
        event.preventDefault();
        frame.dispatchEvent(new window.Event("anisguard-source-lens-close"));
      } else if (
        event.key === "Tab" &&
        !event.shiftKey &&
        event.target === byId("rcLog")
      ) {
        event.preventDefault();
        frame.dispatchEvent(new window.Event("anisguard-source-lens-tab-end"));
      }
    });
  }
  controls();
  void (async () => {
    try {
      if (window.__ANISGUARD_SOURCE_LENS_UNAVAILABLE__) {
        status("Native Source Lens requires the Linux Python backend.", "off");
        byId("rcReuse").hidden = true;
        return;
      }
      const result = await request("availability");
      preflightAvailable = result.preflight?.available === true;
      optionalProviders = result.optional_providers || [];
      for (const provider of optionalProviders) {
        const choice = node("option", provider.label);
        choice.value = provider.id;
        providerInput.append(choice);
      }
      byId("rcProviderForm").hidden = !optionalProviders.length;
      providerSelection();
      fullAvailable = result.available === true;
      selectedAvailable = result.selected_function?.available === true;
      status(
        selectedAvailable && !fullAvailable
          ? "Enter an exact ELF symbol for selected-function analysis."
          : result.message,
        fullAvailable || selectedAvailable ? "ready" : "off",
      );
      const { session } = await request("current");
      if (session) artifactStatus(session);
    } catch (error) {
      status(error.message, "off");
      if (error.status === 501) byId("rcReuse").hidden = true;
    }
    controls();
  })();
})();
