/* Standalone Source Lens shell around the local GitDiagram/Mermaid renderer.
 * The shell is AnisGuard work; the renderer and its provenance are documented
 * in ui/vendor/gitdiagram/PROVENANCE.json.
 */
import { createPublicRepositoryPanel } from "./source-map-public-repository.js";

const MAX_NODES = 34;
const MAX_EDGES = 48;
const MAX_LINEAR_ITEMS = 120;
const MAX_SOURCE_TEXT = 180_000;
const MAX_MERMAID_TEXT = 24_000;
const MERMAID_KINDS = new Set(["imports", "calls", "http", "references"]);
const DRAFTS = new Map();
const GRAPH_CACHE = new Map();
const SPATIAL_CACHE = new Map();
const LOCAL_SKETCH =
  "flowchart LR\n  start[Start] --> inspect[Inspect source]\n  inspect --> result[Result]\n";

function setBoundedCache(cache, key, value, limit = 24) {
  if (cache.has(key)) cache.delete(key);
  cache.set(key, value);
  while (cache.size > limit) {
    const oldest = cache.keys().next().value;
    cache.delete(oldest);
  }
}

export function snapshotIdentity(graph) {
  if (!graph || typeof graph !== "object") return "none";
  if (typeof graph.graph_id === "string" && graph.graph_id)
    return graph.graph_id;
  const nodes = Array.isArray(graph.nodes) ? graph.nodes : [];
  const edges = Array.isArray(graph.edges) ? graph.edges : [];
  const sample = nodes
    .slice(0, 6)
    .map((item) => `${item.id}:${item.sha256 || ""}`)
    .join("|");
  return `${graph.status || "unknown"}:${graph.freshness || ""}:${nodes.length}:${edges.length}:${sample}`;
}

function node(tag, className, text) {
  const item = document.createElement(tag);
  if (className) item.className = className;
  if (text !== undefined) item.textContent = String(text);
  return item;
}

function button(label, action, className = "sm-button", title = label) {
  const item = node("button", className, label);
  item.type = "button";
  item.title = title;
  item.addEventListener("click", (event) => action(event));
  return item;
}

function buildGraphIndexes(nodes) {
  const byId = new Map();
  const childrenByParent = new Map();
  for (const item of nodes || []) {
    if (!item || !item.id) continue;
    byId.set(item.id, item);
    const parent = item.parent || null;
    if (!childrenByParent.has(parent)) childrenByParent.set(parent, []);
    childrenByParent.get(parent).push(item);
  }
  return { byId, childrenByParent };
}

function collectDescendants(rootId, childrenByParent, includeSelf = true) {
  const ids = new Set();
  const items = [];
  const queue = [rootId];
  while (queue.length) {
    const currentId = queue.shift();
    if (ids.has(currentId)) continue;
    if (includeSelf || currentId !== rootId) ids.add(currentId);
    for (const child of childrenByParent.get(currentId) || []) {
      items.push(child);
      queue.push(child.id);
    }
  }
  if (includeSelf) ids.add(rootId);
  return { ids, items };
}

function resolvePeerUnit(nodeId, ownItem, byId, preferModule = false) {
  let cursor = byId.get(nodeId);
  const visited = new Set();
  while (cursor && !visited.has(cursor.id)) {
    visited.add(cursor.id);
    if (preferModule && cursor.kind === "module") return cursor;
    if (!preferModule && ownItem.kind === "file" && cursor.kind === "file")
      return cursor;
    if (!cursor.parent) return cursor;
    const parent = byId.get(cursor.parent);
    if (!parent) return cursor;
    if (!preferModule && ownItem.kind === "symbol") return cursor;
    cursor = parent;
  }
  return byId.get(nodeId) || null;
}

function collectNodeConnections(item, nodes, edges) {
  const { byId, childrenByParent } = buildGraphIndexes(nodes);
  const { ids: descendantIds, items: descendantsList } =
    item.kind === "symbol"
      ? { ids: new Set([item.id]), items: [] }
      : collectDescendants(item.id, childrenByParent, true);
  const incoming = new Map();
  const outgoing = new Map();
  let hasIncomingHttp = false;
  let hasOutgoingHttp = false;
  let allCandidate = true;
  let anyEdge = false;
  const preferModule = item.kind === "module";

  for (const edge of edges || []) {
    if (!edge || edge.kind === "spatial_cosine" || edge.kind === "topological")
      continue;
    const srcIn = descendantIds.has(edge.source);
    const dstIn = descendantIds.has(edge.target);
    if (srcIn && !dstIn) {
      anyEdge = true;
      if (edge.confidence !== "candidate") allCandidate = false;
      if (edge.kind === "http") hasOutgoingHttp = true;
      const peer =
        resolvePeerUnit(edge.target, item, byId, preferModule) ||
        byId.get(edge.target);
      if (peer && peer.id !== item.id && !descendantIds.has(peer.id)) {
        const entry = incomingOrOutgoingEntry(outgoing, peer);
        entry.kinds.add(edge.kind);
        if (edge.label) entry.labels.add(edge.label);
      }
    } else if (dstIn && !srcIn) {
      anyEdge = true;
      if (edge.confidence !== "candidate") allCandidate = false;
      if (edge.kind === "http") hasIncomingHttp = true;
      const peer =
        resolvePeerUnit(edge.source, item, byId, preferModule) ||
        byId.get(edge.source);
      if (peer && peer.id !== item.id && !descendantIds.has(peer.id)) {
        const entry = incomingOrOutgoingEntry(incoming, peer);
        entry.kinds.add(edge.kind);
        if (edge.label) entry.labels.add(edge.label);
      }
    }
  }
  return {
    descendantsList,
    incoming: [...incoming.values()],
    outgoing: [...outgoing.values()],
    hasIncomingHttp,
    hasOutgoingHttp,
    onlyCandidateEdges: anyEdge && allCandidate,
  };
}

function incomingOrOutgoingEntry(map, peer) {
  if (!map.has(peer.id)) {
    map.set(peer.id, {
      id: peer.id,
      node: peer,
      label: peer.label || peer.path || peer.id,
      kinds: new Set(),
      labels: new Set(),
    });
  }
  return map.get(peer.id);
}

function inferNodeRole(item, conn) {
  const label = item.label || item.path || item.id;
  const pathText = (item.path || "").toLowerCase();
  const labelText = (item.label || "").toLowerCase();
  const combined = `${pathText} ${labelText}`;
  const lang = (item.language || "").toLowerCase();
  const fileDescendants = conn.descendantsList.filter(
    (entry) => entry.kind === "file",
  );
  const symbolDescendants = conn.descendantsList.filter(
    (entry) => entry.kind === "symbol",
  );

  if (
    item.kind === "file" &&
    (item.parsed === false || item.source_available === false)
  ) {
    return {
      badge: "Unparsed File Inventory",
      purpose: `Observed in the repository tree (${item.path || label}), but its source internals were not parsed in this bounded snapshot.`,
    };
  }

  if (item.kind === "symbol") {
    const symKind = item.symbol_kind || "symbol";
    const titled = symKind.charAt(0).toUpperCase() + symKind.slice(1);
    const routeEdge = [...conn.incoming, ...conn.outgoing].find((entry) =>
      entry.kinds.has("http"),
    );
    const routeNote =
      routeEdge && routeEdge.labels.size
        ? ` linked to route ${[...routeEdge.labels][0]}`
        : "";
    const lineNote = item.line
      ? ` at lines ${item.line}–${item.end_line || item.line}`
      : "";
    return {
      badge: `Observed ${titled}`,
      purpose: `${titled} "${label}" defined in ${item.path || "this scope"}${lineNote}${routeNote}.`,
    };
  }

  if (
    /(^|\/)(tests?|__tests__|specs?)\b|\.(test|spec)\.[a-z0-9]+$|^test_|automated test/u.test(
      combined,
    )
  ) {
    return {
      badge: "Automated Test Suite",
      purpose: `Checks behavior and guards against regressions for ${item.path || label}.`,
    };
  }
  if (
    /ui\/vendor|vendor\/|vendored renderer/u.test(combined) ||
    combined.includes("third-party")
  ) {
    return {
      badge: "Vendored UI Library",
      purpose: `Pinned third-party browser module bundled locally for visual rendering (${item.path || label}).`,
    };
  }
  if (
    /(^|\/)(ui|frontend|web|client|views?|pages?|components?)\b|\.(html|css|jsx|tsx|vue|svelte)$|\binterface\b/u.test(
      combined,
    )
  ) {
    return {
      badge: "Console User Interface",
      purpose: `Presents browser views, interactive controls, or layout styles in ${item.path || label}.`,
    };
  }
  if (
    conn.hasIncomingHttp ||
    /\b(server|api|http|router|route|endpoint|handler|controller|backend)\b/u.test(
      combined,
    )
  ) {
    return {
      badge: "HTTP Backend Server",
      purpose: `Handles incoming requests, routes API endpoints, or coordinates backend actions (${item.path || label}).`,
    };
  }
  if (
    /\.(cpp|cc|cxx|hpp|hh|c|h|rs)$|\b(cpp|c|rust)\b|\b(gem-core|native|engine)\b/u.test(
      `${combined} ${lang}`,
    )
  ) {
    return {
      badge:
        lang === "rust" || pathText.endsWith(".rs")
          ? "Native Rust Engine"
          : "Native C++ Engine",
      purpose: `Runs compiled native code or low-level indexing and scoring routines (${item.path || label}).`,
    };
  }
  if (
    /\b(memory|storage|store|db|sqlite|archive|cache|index|retrieval|mcp|library|dossier|ledger|graph)\b/u.test(
      combined,
    )
  ) {
    return {
      badge: "Storage & Memory Layer",
      purpose: `Stores, indexes, or retrieves structured project records and memory tiers (${item.path || label}).`,
    };
  }
  if (
    /(^|\/)(scripts?|tools?|deploy|install)\b|\.(sh|ps1|bat|cmd)$|\b(deploy|recover|backup|install|verification)\b/u.test(
      combined,
    )
  ) {
    return {
      badge: "Support & Deployment Script",
      purpose: `Automates setup, verification checks, builds, or safe recovery tasks (${item.path || label}).`,
    };
  }
  if (
    /\.(md|txt|json|ya?ml|toml|ini|lock|editorconfig)$|\b(docs?|readme|config|contracts?|license)\b/u.test(
      combined,
    )
  ) {
    return {
      badge: "Project Documentation / Config",
      purpose: `Defines configuration, contracts, or project documentation in ${item.path || label}.`,
    };
  }
  if (item.kind === "module") {
    const fileNote = fileDescendants.length
      ? `${fileDescendants.length} ${fileDescendants.length === 1 ? "file" : "files"}`
      : "source items";
    return {
      badge: "Source Module",
      purpose: `Groups ${fileNote}${symbolDescendants.length ? ` and ${symbolDescendants.length} observed symbols` : ""} under ${item.path || label}.`,
    };
  }
  return {
    badge: "Utility / Helper Module",
    purpose: `Provides ${item.language ? `${item.language} ` : ""}helper logic${symbolDescendants.length ? ` with ${symbolDescendants.length} observed symbol${symbolDescendants.length === 1 ? "" : "s"}` : ""} in ${item.path || label}.`,
  };
}

function formatNeighborNoun(count, list) {
  const allModules =
    list.length > 0 && list.every((entry) => entry.node?.kind === "module");
  if (allModules) return count === 1 ? "module" : "modules";
  const allFiles =
    list.length > 0 && list.every((entry) => entry.node?.kind === "file");
  if (allFiles) return count === 1 ? "file" : "files";
  return count === 1 ? "item" : "items";
}

function formatConnectionStory(conn) {
  const inCount = conn.incoming.length;
  const outCount = conn.outgoing.length;
  if (!inCount && !outCount) {
    return "No direct static links observed at this view level.";
  }
  const topIn = conn.incoming
    .slice(0, 2)
    .map((entry) => entry.label)
    .join(", ");
  const topOut = conn.outgoing
    .slice(0, 2)
    .map((entry) => entry.label)
    .join(", ");
  const inPart = inCount
    ? `Receives calls from ${inCount} ${formatNeighborNoun(inCount, conn.incoming)} (${topIn}${inCount > 2 ? ", …" : ""})`
    : "No incoming callers observed";
  const outPart = outCount
    ? `Sends work to ${outCount} ${formatNeighborNoun(outCount, conn.outgoing)} (${topOut}${outCount > 2 ? ", …" : ""})`
    : "No outgoing calls observed";
  return `${inPart} · ${outPart}${conn.onlyCandidateEdges ? " (candidate match)" : ""}`;
}

export function summarizeSourceNode(item, context = {}) {
  if (!item) return null;
  const nodes = context.nodes || [];
  const edges = context.edges || [];
  const conn = collectNodeConnections(item, nodes, edges);
  const role = inferNodeRole(item, conn);
  const symbolChips = conn.descendantsList
    .filter((entry) => entry.kind === "symbol")
    .slice(0, 6)
    .map((entry) => entry.label || entry.id);
  const fileChips =
    !symbolChips.length && item.kind === "module"
      ? conn.descendantsList
          .filter((entry) => entry.kind === "file")
          .slice(0, 5)
          .map((entry) => entry.label || entry.path || entry.id)
      : [];
  const metaParts = [];
  if (item.language) metaParts.push(item.language);
  if (item.line)
    metaParts.push(`Lines ${item.line}–${item.end_line || item.line}`);
  if (context.placement?.label) {
    metaParts.push(
      `64-D cluster: ${context.placement.label} (similarity ${context.placement.similarity.toFixed(2)})`,
    );
  }
  return {
    id: item.id,
    title: item.label || item.path || item.id,
    path: item.path && item.path !== item.label ? item.path : "",
    badge: role.badge,
    purpose: role.purpose,
    connectionStory: formatConnectionStory(conn),
    incoming: conn.incoming,
    outgoing: conn.outgoing,
    chips: symbolChips.length ? symbolChips : fileChips,
    chipsLabel: symbolChips.length
      ? "Key functions & symbols"
      : fileChips.length
        ? "Files in module"
        : "",
    meta: metaParts.join(" · "),
  };
}

let explainerSeq = 0;
const ACTIVE_EXPLAINERS = new Set();

function dismissOpenExplainers() {
  let dismissed = false;
  for (const instance of ACTIVE_EXPLAINERS) {
    if (instance.isOpen()) {
      instance.hide();
      dismissed = true;
    }
  }
  return dismissed;
}

export function createFloatingExplainer({ onDismiss } = {}) {
  const card = node("div", "ag-explainer-card");
  card.id = `ag-explainer-card-${++explainerSeq}`;
  card.setAttribute("role", "tooltip");
  card.hidden = true;
  const supportsPopover =
    typeof window.HTMLElement !== "undefined" &&
    Object.hasOwn(window.HTMLElement.prototype, "popover") &&
    typeof card.showPopover === "function";
  if (supportsPopover) card.setAttribute("popover", "manual");

  let hideTimer = null;
  let open = false;
  let activeAnchor = null;
  let previousDescribedBy = null;
  let hadDescribedBy = false;
  let cardHovered = false;

  function clearDescribedBy() {
    if (activeAnchor && activeAnchor.isConnected) {
      if (hadDescribedBy)
        activeAnchor.setAttribute("aria-describedby", previousDescribedBy);
      else activeAnchor.removeAttribute("aria-describedby");
    }
    activeAnchor = null;
    previousDescribedBy = null;
    hadDescribedBy = false;
  }

  function hideImmediate() {
    window.clearTimeout(hideTimer);
    hideTimer = null;
    if (!open) return;
    open = false;
    cardHovered = false;
    clearDescribedBy();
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

  function renderSummary(summary) {
    const inner = node("div", "ag-explainer-inner");
    const top = node("div", "ag-explainer-top");
    top.append(node("span", "ag-explainer-badge", summary.badge));
    if (summary.meta) {
      top.append(node("span", "ag-explainer-meta", summary.meta));
    }
    inner.append(top, node("strong", "ag-explainer-title", summary.title));
    if (summary.path) {
      inner.append(node("div", "ag-explainer-path", summary.path));
    }
    inner.append(node("p", "ag-explainer-purpose", summary.purpose));
    if (summary.connectionStory) {
      inner.append(node("p", "ag-explainer-story", summary.connectionStory));
    }
    if (summary.chips?.length) {
      const chipWrap = node("div", "ag-explainer-chips");
      if (summary.chipsLabel) {
        chipWrap.append(
          node("span", "ag-explainer-chips-label", summary.chipsLabel),
        );
      }
      for (const chip of summary.chips) {
        chipWrap.append(node("span", "ag-explainer-chip", chip));
      }
      inner.append(chipWrap);
    }
    card.replaceChildren(inner);
  }

  function placeCard(rect) {
    const vw = window.innerWidth || 1024;
    const vh = window.innerHeight || 768;
    const margin = 10;
    const gap = 10;
    card.style.left = "0px";
    card.style.top = "0px";
    const cardRect = card.getBoundingClientRect();
    const width = Math.min(cardRect.width || 310, vw - margin * 2);
    const height = Math.min(cardRect.height || 150, vh - margin * 2);
    let placement = "bottom";
    let top = rect.bottom + gap;
    if (top + height > vh - margin && rect.top - gap - height >= margin) {
      top = rect.top - gap - height;
      placement = "top";
    }
    top = Math.max(margin, Math.min(top, vh - margin - height));
    let left = rect.left + rect.width / 2 - width / 2;
    left = Math.max(margin, Math.min(left, vw - margin - width));
    card.dataset.placement = placement;
    card.style.left = `${Math.round(left)}px`;
    card.style.top = `${Math.round(top)}px`;
  }

  let lastCustomRect = null;

  function show(anchorEl, summary, customRect) {
    if (!summary) return;
    window.clearTimeout(hideTimer);
    hideTimer = null;
    if (!card.isConnected) document.body.append(card);
    renderSummary(summary);
    clearDescribedBy();
    if (anchorEl instanceof window.Element) {
      activeAnchor = anchorEl;
      hadDescribedBy = anchorEl.hasAttribute("aria-describedby");
      previousDescribedBy = anchorEl.getAttribute("aria-describedby");
      if (!hadDescribedBy) anchorEl.setAttribute("aria-describedby", card.id);
    }
    lastCustomRect = customRect || null;
    card.hidden = false;
    if (supportsPopover) {
      try {
        if (!card.matches(":popover-open")) card.showPopover();
      } catch {
        /* silent-fallback-allow: fall back to non-top-layer fixed positioning if popover fails */
      }
    }
    const rect =
      customRect ||
      (anchorEl instanceof window.Element
        ? anchorEl.getBoundingClientRect()
        : { left: 24, top: 24, right: 44, bottom: 44, width: 20, height: 20 });
    card.classList.add("is-open");
    placeCard(rect);
    open = true;
  }

  let resizeFrame = 0;

  function reposition() {
    if (!open) return;
    if (activeAnchor instanceof window.Element && activeAnchor.isConnected) {
      placeCard(lastCustomRect || activeAnchor.getBoundingClientRect());
    } else if (lastCustomRect) {
      placeCard(lastCustomRect);
    }
  }

  function onResize() {
    if (!open) return;
    reposition();
    window.cancelAnimationFrame(resizeFrame);
    resizeFrame = window.requestAnimationFrame(reposition);
  }
  function onScroll(event) {
    if (!open || cardHovered) return;
    if (
      activeAnchor instanceof window.Element &&
      activeAnchor.isConnected &&
      document.activeElement === activeAnchor &&
      !lastCustomRect
    ) {
      const rect = activeAnchor.getBoundingClientRect();
      const vw = window.innerWidth || 1024;
      const vh = window.innerHeight || 768;
      let visible =
        rect.width > 0 &&
        rect.height > 0 &&
        rect.bottom > 0 &&
        rect.top < vh &&
        rect.right > 0 &&
        rect.left < vw;
      if (
        visible &&
        event?.target instanceof window.Element &&
        event.target.contains(activeAnchor)
      ) {
        const box = event.target.getBoundingClientRect();
        visible =
          rect.bottom > box.top &&
          rect.top < box.bottom &&
          rect.right > box.left &&
          rect.left < box.right;
      }
      if (visible) {
        reposition();
        return;
      }
    }
    hideImmediate();
  }
  window.addEventListener("resize", onResize);
  window.addEventListener("scroll", onScroll, { capture: true, passive: true });

  function bindTrigger(triggerEl, getSummary, getRect) {
    if (!triggerEl) return () => {};
    const onEnter = () => {
      const summary = getSummary();
      if (summary) show(triggerEl, summary, getRect?.());
    };
    const onLeave = () => scheduleHide();
    const onFocusIn = () => {
      const summary = getSummary();
      if (summary) show(triggerEl, summary, getRect?.());
    };
    const onFocusOut = (event) => {
      if (
        event.relatedTarget &&
        (triggerEl.contains(event.relatedTarget) ||
          card.contains(event.relatedTarget))
      )
        return;
      scheduleHide();
    };
    triggerEl.addEventListener("mouseenter", onEnter);
    triggerEl.addEventListener("mouseleave", onLeave);
    triggerEl.addEventListener("focusin", onFocusIn);
    triggerEl.addEventListener("focusout", onFocusOut);
    return () => {
      triggerEl.removeEventListener("mouseenter", onEnter);
      triggerEl.removeEventListener("mouseleave", onLeave);
      triggerEl.removeEventListener("focusin", onFocusIn);
      triggerEl.removeEventListener("focusout", onFocusOut);
    };
  }

  function onDocKeydown(event) {
    if (event.key === "Escape" && open) {
      hideImmediate();
      onDismiss?.(event);
    }
  }
  document.addEventListener("keydown", onDocKeydown);

  const api = {
    show,
    hide: hideImmediate,
    scheduleHide,
    bindTrigger,
    isOpen: () => open,
    contains: (target) => card.contains(target),
    destroy() {
      ACTIVE_EXPLAINERS.delete(api);
      window.cancelAnimationFrame(resizeFrame);
      hideImmediate();
      window.removeEventListener("resize", onResize);
      window.removeEventListener("scroll", onScroll, { capture: true });
      document.removeEventListener("keydown", onDocKeydown);
      card.remove();
    },
  };
  ACTIVE_EXPLAINERS.add(api);
  return api;
}

function classifyLinearStage(item, conn) {
  const pathText = (item.path || "").toLowerCase();
  const labelText = (item.label || "").toLowerCase();
  const descText = conn.descendantsList
    .map((entry) => `${entry.path || ""} ${entry.label || ""}`.toLowerCase())
    .join(" ");
  const text = `${pathText} ${labelText} ${descText}`;

  if (
    /(^|\/|\s)(tests?|__tests__|specs?|scripts?|fixtures?)\b|\.(test|spec)\.[a-z0-9]+$|\b(test_|scripts & verification|installation \/ recovery|automated test)\b/u.test(
      `${pathText} ${labelText}`,
    ) ||
    /\.(sh|ps1|bat|cmd|md|txt)$/u.test(pathText)
  ) {
    return 4;
  }
  if (
    /(^|\/|\s)(ui|frontend|web|client|interface|views?|pages?|components?|cli|entry|launcher)\b|\.(html|css|jsx|tsx|vue|svelte)$|\b(app\.js|index\.html|main\.)\b/u.test(
      `${pathText} ${labelText}`,
    ) ||
    (conn.hasOutgoingHttp && !conn.hasIncomingHttp)
  ) {
    return 1;
  }
  if (
    /\b(memory|storage|store|db|sqlite|archive|cache|index|retrieval|mcp|library|dossier|ledger|graph|gem-core|native|engine|contracts|config)\b|\.(cpp|cc|cxx|hpp|hh|c|h|rs|json|toml)$/u.test(
      `${pathText} ${labelText}`,
    ) ||
    (conn.incoming.length > 0 &&
      conn.outgoing.length === 0 &&
      !/\b(server|api|http|handler|controller|backend)\b/u.test(text))
  ) {
    return 3;
  }
  if (
    conn.hasIncomingHttp ||
    /\b(server|api|http|router|route|handler|controller|orchestrat|workflow|liaison|backend|service|dispatch)\b/u.test(
      text,
    ) ||
    (conn.incoming.length > 0 && conn.outgoing.length > 0)
  ) {
    return 2;
  }
  if (conn.outgoing.length > 0 && conn.incoming.length === 0) return 1;
  if (conn.incoming.length > 0 && conn.outgoing.length === 0) return 3;
  return 2;
}

export function buildLinearFlowModel(graph, parentId = null) {
  if (!graph || !Array.isArray(graph.nodes)) {
    return {
      items: [],
      stages: [],
      upstreamById: new Map(),
      downstreamById: new Map(),
    };
  }
  const { childrenByParent } = buildGraphIndexes(graph.nodes);
  let items = (childrenByParent.get(parentId || null) || []).slice(
    0,
    MAX_LINEAR_ITEMS,
  );
  if (!items.length && !parentId) {
    items = graph.nodes.slice(0, MAX_LINEAR_ITEMS);
  }
  const visibleIds = new Set(items.map((item) => item.id));
  const stageBuckets = new Map([
    [1, []],
    [2, []],
    [3, []],
    [4, []],
  ]);
  const summaryById = new Map();
  const upstreamById = new Map();
  const downstreamById = new Map();

  for (const item of items) {
    const conn = collectNodeConnections(item, graph.nodes, graph.edges);
    const stageNum = classifyLinearStage(item, conn);
    const summary = summarizeSourceNode(item, {
      nodes: graph.nodes,
      edges: graph.edges,
    });
    summaryById.set(item.id, summary);
    upstreamById.set(
      item.id,
      conn.incoming.filter((entry) => visibleIds.has(entry.id) || entry.node),
    );
    downstreamById.set(
      item.id,
      conn.outgoing.filter((entry) => visibleIds.has(entry.id) || entry.node),
    );
    stageBuckets.get(stageNum).push({ item, summary, conn });
  }

  const stageDefs = [
    {
      number: 1,
      title: "Stage 1 · Entrypoints & User Interface",
      subtitle:
        "Starts the flow — screens, CLI entrypoints, and request triggers.",
      collapsedDefault: false,
    },
    {
      number: 2,
      title: "Stage 2 · Core Orchestration & API Handlers",
      subtitle:
        "Coordinates work — routes requests, runs logic, and connects layers.",
      collapsedDefault: false,
    },
    {
      number: 3,
      title: "Stage 3 · Storage, Memory & Native Engine",
      subtitle:
        "Persists & computes — memory stores, indexes, config, and native code.",
      collapsedDefault: false,
    },
    {
      number: 4,
      title: "Stage 4 · Tests & Support Scripts",
      subtitle:
        "Supports the project — automated tests, deployers, and build scripts.",
      collapsedDefault: true,
    },
  ];

  const stages = stageDefs.map((def) => ({
    ...def,
    entries: stageBuckets.get(def.number) || [],
  }));
  return { items, stages, summaryById, upstreamById, downstreamById };
}

function safeSelection(value) {
  const selection = String(value || ".").trim() || ".";
  return (
    selection === "." ||
    (!selection.startsWith("/") &&
      !selection.split(/[\\/]+/u).some((part) => part === ".." || part === ""))
  );
}

function safeProof(nodeValue) {
  return Boolean(
    nodeValue &&
    typeof nodeValue.path === "string" &&
    nodeValue.path.length <= 2048 &&
    !nodeValue.path.startsWith("/") &&
    !nodeValue.path.split(/[\\/]+/u).includes("..") &&
    /^[a-f0-9]{64}$/u.test(nodeValue.sha256 || "") &&
    Number.isInteger(Number(nodeValue.line || 1)) &&
    Number(nodeValue.line || 1) > 0,
  );
}

let spatialLibrary;

function loadSpatialLibrary() {
  if (window.cytoscape) return Promise.resolve(window.cytoscape);
  spatialLibrary ??= new Promise((resolve, reject) => {
    const script = node("script");
    script.src = "/vendor/cytoscape/cytoscape.min.js";
    script.onload = () => resolve(window.cytoscape);
    script.onerror = () => {
      script.remove();
      reject(new Error("The local spatial renderer is unavailable."));
    };
    document.head.append(script);
  }).catch((error) => {
    spatialLibrary = null;
    throw error;
  });
  return spatialLibrary;
}

export function mountSourceSpatial(
  host,
  {
    graph,
    visible,
    run,
    selectedId = null,
    onSelect,
    onClear,
    onBack,
    onAnalyze,
    onOpenLinear,
    onOpenDiagram,
    loadRenderer = loadSpatialLibrary,
  },
) {
  const panel = node("section", "ag-source-spatial");
  panel.setAttribute("aria-label", "Spatial Clusters (64-D)");
  const controls = node("div", "ag-source-spatial-controls");
  const status = node("p", "ag-source-spatial-status");
  status.setAttribute("role", "status");
  const legend = node(
    "div",
    "ag-source-spatial-legend",
    "Solid links: excerpt similarity · Dashed links: nearby items in the source tree · Scroll to zoom · Drag to pan · Drag bottom bar or click Expand to enlarge · Hover or focus any node for a plain-English summary",
  );
  const plotFrame = node("div", "ag-source-spatial-plot-frame");
  const plotToolbar = node("div", "ag-source-spatial-plot-toolbar");
  plotToolbar.setAttribute("role", "toolbar");
  plotToolbar.setAttribute("aria-label", "Spatial clusters view controls");
  const plot = node("div", "ag-source-spatial-plot");
  plot.setAttribute("role", "img");
  plot.setAttribute(
    "aria-label",
    "Spatial source map. Scroll to zoom, drag to pan, hover dots for summaries, or use the grouped list below for keyboard access.",
  );
  const resizer = node("div", "ag-source-spatial-resizer");
  resizer.setAttribute("role", "separator");
  resizer.setAttribute("aria-orientation", "horizontal");
  resizer.setAttribute("aria-label", "Resize spatial clusters canvas height");
  resizer.setAttribute("aria-valuemin", "200");
  resizer.setAttribute("aria-valuemax", "900");
  resizer.tabIndex = 0;
  resizer.title = "Drag to resize canvas height (double-click to reset)";
  plotFrame.hidden = plot.hidden = legend.hidden = true;
  const groups = node("div", "ag-source-spatial-groups");
  const back = button("← Source graph", onBack, "ag-source-spatial-button");
  const safeVisible = Array.isArray(visible) ? visible : [];
  const eligible = safeVisible.filter(
    (item) =>
      item.kind === "module" ||
      (item.source_available !== false && safeProof(item)),
  );
  const selected = new Map(
    eligible.slice(0, 48).map((item) => [item.id, item]),
  );
  const explainer = createFloatingExplainer();
  const memberButtons = new Map();
  let activeSelectedId = selectedId;
  let request,
    cy,
    plotRevision = 0,
    expanded = false,
    resizeObserver = null;

  const dialog = host.closest?.(".sm-dialog") || null;

  function stepZoom(factor) {
    if (!cy) return;
    const next = Math.min(6, Math.max(0.2, cy.zoom() * factor));
    cy.zoom({
      level: next,
      renderedPosition: {
        x: Math.round(plot.clientWidth / 2),
        y: Math.round(plot.clientHeight / 2),
      },
    });
    explainer.hide();
  }

  function fitPlot() {
    if (!cy) return;
    cy.resize();
    cy.fit(undefined, 32);
    explainer.hide();
  }

  function setExpanded(next) {
    expanded = Boolean(next);
    panel.classList.toggle("is-expanded", expanded);
    host.classList.toggle("is-spatial-expanded", expanded);
    dialog?.classList.toggle("is-spatial-expanded", expanded);
    expandBtn.textContent = expanded ? "Restore" : "Expand";
    expandBtn.title = expanded
      ? "Restore controls and cluster list"
      : "Expand spatial canvas over controls";
    expandBtn.setAttribute("aria-label", expandBtn.title);
    expandBtn.setAttribute("aria-pressed", String(expanded));
    explainer.hide();
    if (cy) {
      window.requestAnimationFrame(() => {
        if (!cy) return;
        cy.resize();
        cy.fit(undefined, 32);
      });
    }
  }

  function setPlotHeight(px) {
    const maxPx = Math.max(420, Math.round(window.innerHeight * 0.85));
    const clamped = Math.round(Math.min(maxPx, Math.max(200, px)));
    plot.style.setProperty("--ag-spatial-plot-height", `${clamped}px`);
    resizer.setAttribute("aria-valuemax", String(maxPx));
    resizer.setAttribute("aria-valuenow", String(clamped));
    if (cy) cy.resize();
  }

  const handlePlotWheel = (event) => {
    if (!cy || event.deltaY === 0) return;
    event.preventDefault();
    event.stopPropagation();
    const rect = plot.getBoundingClientRect();
    const factor = event.deltaY < 0 ? 1.15 : 1 / 1.15;
    const nextZoom = Math.min(6, Math.max(0.2, cy.zoom() * factor));
    cy.zoom({
      level: nextZoom,
      renderedPosition: {
        x: event.clientX - rect.left,
        y: event.clientY - rect.top,
      },
    });
    explainer.hide();
  };
  plot.addEventListener("wheel", handlePlotWheel, {
    passive: false,
    capture: true,
  });

  let dragState = null;
  const finishResizeDrag = () => {
    if (!dragState) return;
    resizer.classList.remove("is-resizing");
    dragState = null;
  };
  resizer.addEventListener("pointerdown", (event) => {
    if (expanded || event.button !== 0) return;
    event.preventDefault();
    dragState = {
      pointerId: event.pointerId,
      startY: event.clientY,
      startHeight: plot.getBoundingClientRect().height,
    };
    resizer.classList.add("is-resizing");
    resizer.setPointerCapture?.(event.pointerId);
  });
  resizer.addEventListener("pointermove", (event) => {
    if (!dragState || event.pointerId !== dragState.pointerId) return;
    setPlotHeight(dragState.startHeight + (event.clientY - dragState.startY));
  });
  resizer.addEventListener("pointerup", finishResizeDrag);
  resizer.addEventListener("pointercancel", finishResizeDrag);
  resizer.addEventListener("dblclick", () => {
    plot.style.removeProperty("--ag-spatial-plot-height");
    resizer.removeAttribute("aria-valuenow");
    if (cy) {
      cy.resize();
      cy.fit(undefined, 32);
    }
  });
  resizer.addEventListener("keydown", (event) => {
    if (expanded) return;
    const currentHeight = plot.getBoundingClientRect().height;
    if (event.key === "ArrowDown") {
      event.preventDefault();
      setPlotHeight(currentHeight + 32);
    } else if (event.key === "ArrowUp") {
      event.preventDefault();
      setPlotHeight(currentHeight - 32);
    } else if (event.key === "Home") {
      event.preventDefault();
      plot.style.removeProperty("--ag-spatial-plot-height");
      resizer.removeAttribute("aria-valuenow");
      fitPlot();
    }
  });

  const zoomOutBtn = button(
    "−",
    () => stepZoom(1 / 1.25),
    "ag-source-spatial-button",
    "Zoom out spatial clusters",
  );
  zoomOutBtn.setAttribute("aria-label", "Zoom out spatial clusters");
  const fitBtn = button(
    "Fit",
    () => fitPlot(),
    "ag-source-spatial-button",
    "Fit spatial clusters to view",
  );
  fitBtn.setAttribute("aria-label", "Fit spatial clusters to view");
  const zoomInBtn = button(
    "+",
    () => stepZoom(1.25),
    "ag-source-spatial-button",
    "Zoom in spatial clusters",
  );
  zoomInBtn.setAttribute("aria-label", "Zoom in spatial clusters");
  const expandBtn = button(
    "Expand",
    () => setExpanded(!expanded),
    "ag-source-spatial-button",
    "Expand spatial canvas over controls",
  );
  expandBtn.setAttribute("aria-label", "Expand spatial canvas over controls");
  expandBtn.setAttribute("aria-pressed", "false");
  plotToolbar.append(zoomOutBtn, fitBtn, zoomInBtn, expandBtn);
  plotFrame.append(plotToolbar, plot, resizer);

  if (typeof window.ResizeObserver === "function") {
    resizeObserver = new window.ResizeObserver(() => {
      if (cy && !plot.hidden) cy.resize();
    });
    resizeObserver.observe(plot);
  }

  function spatialCacheKey() {
    if (!graph) return "";
    return JSON.stringify([
      graph.repo_scope || "",
      graph.selection || ".",
      snapshotIdentity(graph),
      [...selected.keys()],
    ]);
  }

  function syncMemberSelection(id) {
    activeSelectedId = id;
    for (const [memberId, btn] of memberButtons.entries()) {
      const isMatch = memberId === id;
      btn.classList.toggle("is-selected", isMatch);
      btn.setAttribute("aria-pressed", String(isMatch));
    }
    if (cy) {
      cy.nodes().unselect();
      if (id) {
        const target = cy.getElementById(id);
        if (target?.length) target.select();
      }
    }
  }

  function clearPlot() {
    plotRevision += 1;
    explainer.hide();
    delete plot._agCy;
    cy?.destroy();
    cy = null;
    if (expanded) setExpanded(false);
    plotFrame.hidden = plot.hidden = legend.hidden = true;
    delete plot.dataset.spatialEdges;
  }

  function renderGuidanceCard({
    heading = "2D Spatial Clusters (64-D)",
    reason,
    canGroup = false,
    canAnalyze = false,
    analyzeLabel = "Analyze active project",
  }) {
    const empty = node("div", "ag-source-spatial-empty");
    empty.append(
      node("h3", "ag-source-spatial-empty-title", heading),
      node(
        "p",
        "ag-source-spatial-empty-intro",
        "Spatial Clusters map related modules and files into 2D neighborhoods using 64-dimensional source similarity.",
      ),
      node("p", "ag-source-spatial-empty-reason", reason),
    );
    const actionsRow = node("div", "ag-source-spatial-empty-actions");
    if (canGroup) {
      actionsRow.append(
        button(
          "Group visible items (64-D)",
          () => void cluster(true),
          "ag-source-spatial-button is-primary",
        ),
      );
    }
    if (canAnalyze && typeof onAnalyze === "function") {
      actionsRow.append(
        button(
          analyzeLabel,
          () => void onAnalyze(),
          "ag-source-spatial-button is-primary",
        ),
      );
    }
    if (typeof onOpenLinear === "function") {
      actionsRow.append(
        button(
          "Switch to Linear Flow",
          () => onOpenLinear(),
          "ag-source-spatial-button",
        ),
      );
    }
    if (typeof onOpenDiagram === "function") {
      actionsRow.append(
        button(
          "Switch to Diagram",
          () => onOpenDiagram(),
          "ag-source-spatial-button",
        ),
      );
    }
    if (actionsRow.children.length) empty.append(actionsRow);
    groups.replaceChildren(empty);
  }

  function renderLoadingCard() {
    const box = node("div", "ag-source-spatial-loading");
    box.setAttribute("role", "status");
    box.append(
      node("div", "ag-loading-bar"),
      node(
        "p",
        "",
        `Grouping ${selected.size} visible items into 64-D similarity neighborhoods…`,
      ),
    );
    groups.replaceChildren(box);
  }

  async function drawPlot(elements, edgeCount, placements) {
    const revision = plotRevision;
    try {
      const renderer = await loadRenderer();
      if (revision !== plotRevision) return;
      if (typeof renderer !== "function")
        throw new Error("The local spatial renderer is unavailable.");
      const theme = window.getComputedStyle(panel);
      const color = (name, fallback) =>
        theme.getPropertyValue(name).trim() || fallback;
      plotFrame.hidden = plot.hidden = legend.hidden = false;
      cy = renderer({
        container: plot,
        elements,
        layout: { name: "preset", padding: 32 },
        userZoomingEnabled: true,
        userPanningEnabled: true,
        minZoom: 0.2,
        maxZoom: 6,
        wheelSensitivity: 0.2,
        boxSelectionEnabled: false,
        autoungrabify: true,
        style: [
          {
            selector: "node",
            style: {
              label: "data(label)",
              "font-size": 11,
              color: color("--text-1", "#e8eaf0"),
              "background-color": color("--accent", "#4ade80"),
              width: 24,
              height: 24,
              "text-valign": "bottom",
              "text-margin-y": 5,
              "text-max-width": 98,
              "text-wrap": "ellipsis",
            },
          },
          {
            selector: "node:selected",
            style: {
              "border-width": 3,
              "border-color": "#ffffff",
              width: 28,
              height: 28,
            },
          },
          {
            selector: ":parent",
            style: {
              shape: "round-rectangle",
              padding: 24,
              "text-valign": "top",
              "background-opacity": 0.65,
              "text-max-width": 180,
              "background-color": color("--steel-3", "#1b202a"),
              "border-width": 1,
              "border-color": color("--steel-hi", "#8792a3"),
            },
          },
          {
            selector: "edge",
            style: {
              width: 2,
              "curve-style": "bezier",
              "line-color": color("--accent", "#4ade80"),
              opacity: 0.85,
            },
          },
          {
            selector: 'edge[kind = "topological"]',
            style: {
              "line-color": color("--cyan", "#22d3ee"),
              "line-style": "dashed",
            },
          },
        ],
      });
      cy.on("tap", "node:child", (event) => {
        const id = event.target.id();
        syncMemberSelection(id);
        onSelect(id, placements.get(id));
      });
      cy.on("mouseover", "node:child", (event) => {
        const id = event.target.id();
        const item =
          selected.get(id) ||
          (graph?.nodes || []).find((candidate) => candidate.id === id);
        if (!item) return;
        const plotRect = plot.getBoundingClientRect();
        const box = event.target.renderedBoundingBox({ includeLabels: false });
        const anchorRect = {
          left: plotRect.left + box.x1,
          right: plotRect.left + box.x2,
          top: plotRect.top + box.y1,
          bottom: plotRect.top + box.y2,
          width: Math.max(16, box.w),
          height: Math.max(16, box.h),
        };
        const summary = summarizeSourceNode(item, {
          nodes: graph?.nodes || safeVisible,
          edges: graph?.edges || [],
          placement: placements.get(id),
        });
        explainer.show(plot, summary, anchorRect);
      });
      cy.on("mouseout", "node:child", () => explainer.scheduleHide());
      cy.on("pan zoom", () => explainer.hide());
      if (activeSelectedId) syncMemberSelection(activeSelectedId);
      plot._agCy = cy;
      plot.dataset.spatialEdges = String(edgeCount);
    } catch (error) {
      if (revision !== plotRevision) return;
      clearPlot();
      status.textContent += ` ${error.message} The grouped list is available below.`;
    }
  }

  function renderGroups(packet, fromCache = false) {
    if (packet.status === "unavailable") {
      const reason =
        packet.reason || "No spatial placements were produced for these items.";
      status.textContent = `Spatial clustering unavailable. ${reason}`;
      renderGuidanceCard({
        heading: "No spatial placements available yet",
        reason,
        canGroup: !unavailable,
        canAnalyze: Boolean(onAnalyze),
        analyzeLabel: "Refresh analysis",
      });
      return;
    }
    if (
      packet.status !== "available" ||
      !Array.isArray(packet.clusters) ||
      !Array.isArray(packet.edges) ||
      packet.edges.length > 192
    )
      throw new Error("The clustering result was incomplete.");
    const seen = new Set();
    const groupIds = new Set();
    const placements = new Map();
    const rendered = [];
    const plotElements = [];
    memberButtons.clear();
    for (const clusterItem of packet.clusters) {
      if (
        !Number.isInteger(clusterItem.id) ||
        groupIds.has(clusterItem.id) ||
        typeof clusterItem.label !== "string" ||
        !clusterItem.label ||
        clusterItem.label.length > 160 ||
        !Array.isArray(clusterItem.members) ||
        !clusterItem.members.length
      )
        throw new Error("The clustering result was incomplete.");
      groupIds.add(clusterItem.id);
      const groupId = `spatial-cluster-${clusterItem.id}`;
      plotElements.push({ data: { id: groupId, label: clusterItem.label } });
      const card = node("section", "ag-source-spatial-cluster");
      card.append(node("h3", "", clusterItem.label));
      const list = node("ul", "ag-source-spatial-members");
      for (const member of clusterItem.members) {
        const item = selected.get(member.node_id);
        if (
          !item ||
          seen.has(item.id) ||
          !Number.isFinite(member.similarity) ||
          Math.abs(member.similarity) > 1 ||
          ![1, 2].includes(member.sample_count) ||
          ![member.x, member.y].every(
            (value) => Number.isInteger(value) && value >= 0 && value <= 4096,
          )
        )
          throw new Error(
            "The clustering result did not match the visible items.",
          );
        seen.add(item.id);
        const placement = {
          label: clusterItem.label,
          similarity: member.similarity,
        };
        placements.set(item.id, placement);
        plotElements.push({
          data: { id: item.id, label: item.label || item.id, parent: groupId },
          position: { x: member.x, y: member.y },
        });
        const row = node("li", "");
        const inspect = button(
          item.label || item.path || item.id,
          () => {
            syncMemberSelection(item.id);
            onSelect(item.id, placement);
          },
          `ag-source-spatial-member${item.id === activeSelectedId ? " is-selected" : ""}`,
        );
        inspect.setAttribute(
          "aria-pressed",
          String(item.id === activeSelectedId),
        );
        inspect.append(
          node(
            "small",
            "",
            `${item.kind} · ${member.sample_count} source ${member.sample_count === 1 ? "excerpt" : "excerpts"} · similarity ${member.similarity.toFixed(2)}`,
          ),
        );
        explainer.bindTrigger(inspect, () =>
          summarizeSourceNode(item, {
            nodes: graph?.nodes || safeVisible,
            edges: graph?.edges || [],
            placement,
          }),
        );
        memberButtons.set(item.id, inspect);
        row.append(inspect);
        list.append(row);
      }
      card.append(list);
      rendered.push(card);
    }
    if (!seen.size || seen.size !== packet.grouped_nodes)
      throw new Error("The clustering result was incomplete.");
    for (const [index, edge] of packet.edges.entries()) {
      if (
        !seen.has(edge.source) ||
        !seen.has(edge.target) ||
        edge.source === edge.target ||
        !["spatial_cosine", "topological"].includes(edge.kind)
      )
        throw new Error(
          "The clustering links did not match the grouped items.",
        );
      plotElements.push({
        data: {
          id: `spatial-edge-${index}`,
          source: edge.source,
          target: edge.target,
          kind: edge.kind,
        },
      });
    }
    groups.replaceChildren(...rendered);
    const omitted = eligible.length - selected.size;
    status.textContent = `${seen.size} of ${selected.size} sampled items grouped · ${rendered.length} clusters${omitted ? ` · ${omitted} additional items outside the sample limit` : ""}${fromCache ? " · loaded from snapshot cache" : ""}. Similarity comes from source excerpts.`;
    void drawPlot(plotElements, packet.edges.length, placements);
  }

  async function cluster(force = false) {
    const key = spatialCacheKey();
    if (!force && key && SPATIAL_CACHE.has(key)) {
      clearPlot();
      renderGroups(SPATIAL_CACHE.get(key), true);
      return;
    }
    onClear?.();
    request?.abort();
    clearPlot();
    const controller = new window.AbortController();
    request = controller;
    action.disabled = true;
    renderLoadingCard();
    status.textContent = "Grouping the visible source excerpts…";
    const timeout = window.setTimeout(() => {
      if (request !== controller) return;
      controller.abort();
      request = null;
      const reason =
        "Spatial clustering took too long. Try again or switch to Linear Flow.";
      status.textContent = reason;
      renderGuidanceCard({
        heading: "Spatial clustering timed out",
        reason,
        canGroup: true,
        canAnalyze: Boolean(onAnalyze),
        analyzeLabel: "Refresh analysis",
      });
      action.disabled = false;
    }, 10000);
    try {
      const response = await fetch("/api/project-flow/spatial", {
        method: "POST",
        redirect: "error",
        headers: {
          "Content-Type": "application/json",
          "X-AnisGuard-Token": window.__ANISGUARD_TOKEN__ || "",
        },
        body: JSON.stringify({
          dir: graph.repo_scope,
          selection: graph.selection || ".",
          graph_id: graph.graph_id,
          node_ids: [...selected.keys()],
        }),
        signal: controller.signal,
      });
      const packet = await response.json();
      if (request !== controller) return;
      if (!response.ok)
        throw new Error(packet.error || `Request failed (${response.status}).`);
      if (
        packet.repo_scope !== graph.repo_scope ||
        packet.selection !== (graph.selection || ".") ||
        packet.graph_id !== graph.graph_id ||
        packet.dimensions !== 64
      )
        throw new Error(
          "The clustering result did not match the saved source map.",
        );
      if (packet.status === "available" && key) {
        setBoundedCache(SPATIAL_CACHE, key, packet, 24);
      }
      renderGroups(packet, false);
    } catch (error) {
      if (request === controller) {
        status.textContent = `Spatial clustering unavailable. ${error.message}`;
        renderGuidanceCard({
          heading: "Spatial clustering unavailable",
          reason: error.message,
          canGroup: !unavailable,
          canAnalyze: Boolean(onAnalyze),
          analyzeLabel: "Refresh analysis",
        });
      }
    } finally {
      window.clearTimeout(timeout);
      if (request === controller) {
        request = null;
        action.disabled = Boolean(unavailable);
      }
    }
  }

  const action = button(
    "Group visible items",
    () => void cluster(true),
    "ag-source-spatial-button",
  );
  controls.append(back, action);
  panel.append(controls, status, legend, plotFrame, groups);
  host.append(panel);
  const missingGraph = !graph || !/^[a-f0-9]{64}$/u.test(graph.graph_id || "");
  const staleGraph =
    graph &&
    (graph.status === "stale" ||
      (graph.freshness && graph.freshness !== "current"));
  const unavailable = missingGraph
    ? "No current saved source map is loaded yet. Analyze this project first to generate 64-D spatial clusters."
    : staleGraph
      ? "Files changed since the last analysis. Refresh analysis before grouping these items into 64-D clusters."
      : selected.size
        ? ""
        : "No visible items at this level have approved source excerpts for 64-D clustering.";
  action.disabled = Boolean(unavailable);
  status.textContent =
    unavailable ||
    "Group visible items by similarity in their source excerpts.";

  const initialKey = spatialCacheKey();
  if (!unavailable && initialKey && SPATIAL_CACHE.has(initialKey)) {
    renderGroups(SPATIAL_CACHE.get(initialKey), true);
  } else if (run && !unavailable) {
    void cluster(false);
  } else {
    renderGuidanceCard({
      heading: unavailable
        ? "No spatial placements loaded yet"
        : "Ready to compute 64-D clusters",
      reason:
        unavailable ||
        `${selected.size} visible items are ready to be grouped by source similarity.`,
      canGroup: !unavailable,
      canAnalyze: Boolean(missingGraph || staleGraph),
      analyzeLabel: staleGraph
        ? "Refresh analysis & group (64-D)"
        : "Analyze active project",
    });
  }

  return () => {
    request?.abort();
    plot.removeEventListener("wheel", handlePlotWheel, { capture: true });
    resizeObserver?.disconnect();
    resizeObserver = null;
    clearPlot();
    host.classList.remove("is-spatial-expanded");
    dialog?.classList.remove("is-spatial-expanded");
    explainer.destroy();
    request = null;
    panel.remove();
  };
}

function statusLabel(status) {
  if (status === "stale") return ["SOURCE CHANGED", "warning"];
  if (status === "partial") return ["PARTIAL MAP", "warning"];
  if (status === "not_analyzed") return ["NOT ANALYSED", "muted"];
  if (status === "error") return ["SOURCE MAP UNAVAILABLE", "error"];
  return ["STATIC SOURCE MAP", "good"];
}

export function createSourceMapTool({ mountViewer, buildDiagram }) {
  if (typeof mountViewer !== "function" || typeof buildDiagram !== "function")
    throw new TypeError(
      "Source Map Tool requires the local viewer and diagram builder.",
    );

  let current = null;

  function graphCacheKey(repo, selection = ".") {
    return `${repo}::${selection || "."}`;
  }

  function clearRepoSpatialCache(repo, selection = ".") {
    const prefix = JSON.stringify([repo, selection || "."]).slice(0, -1);
    for (const key of SPATIAL_CACHE.keys()) {
      if (key.startsWith(prefix)) SPATIAL_CACHE.delete(key);
    }
  }

  function close() {
    const state = current;
    if (!state) return;
    current = null;
    state.closed = true;
    state.renderRevision += 1;
    state.graphRequest?.abort();
    state.sourceRequest?.abort();
    state.spatialCleanup?.();
    state.explainer?.destroy();
    state.publicRepository?.destroy();
    state.sourceSequence += 1;
    state.viewer?.destroy?.();
    document.removeEventListener("keydown", state.onKeydown, true);
    state.overlay.remove();
    document.body.style.overflow = state.previousOverflow;
    window.scrollTo(state.scrollX, state.scrollY);
    if (state.previousFocus?.isConnected) state.previousFocus.focus();
  }

  async function open(
    repo,
    { openExplorer, initialMode = "diagram", initialLensInput = "public" } = {},
  ) {
    close();
    if (typeof repo !== "string" || !repo.trim())
      throw new Error(
        "Select a repository before opening the Source Map Tool.",
      );

    const allowedModes = new Set([
      "graph",
      "linear",
      "diagram",
      "spatial",
      "mermaid",
      "lens",
    ]);
    const startMode = allowedModes.has(initialMode) ? initialMode : "diagram";
    const previousFocus = document.activeElement;
    const overlay = node("div", "sm-tool");
    overlay.dataset.sourceMapTool = "true";
    const dialog = node("section", "sm-dialog");
    dialog.setAttribute("role", "dialog");
    dialog.setAttribute("aria-modal", "true");
    dialog.setAttribute("aria-labelledby", "sm-title");
    dialog.tabIndex = -1;
    overlay.append(dialog);

    const state = {
      repo,
      selection: ".",
      graph: null,
      graphRequest: null,
      sourceRequest: null,
      viewer: null,
      explainer: createFloatingExplainer(),
      parent: null,
      selected: null,
      mode: startMode,
      preferredLensInput: initialLensInput === "local" ? "local" : "public",
      stage4Open: false,
      query: "",
      kindFilter: "all",
      relationFilter: "all",
      draft: DRAFTS.get(repo)?.text || LOCAL_SKETCH,
      draftOrigin: DRAFTS.get(repo)?.origin || "local",
      draftDirty: Boolean(DRAFTS.get(repo)?.dirty),
      closed: false,
      sequence: 0,
      sourceSequence: 0,
      renderRevision: 0,
      historyStack: [],
      forwardStack: [],
      previousFocus,
      previousOverflow: document.body.style.overflow,
      scrollX: window.scrollX || 0,
      scrollY: window.scrollY || 0,
      overlay,
      dialog,
      openExplorer,
    };
    current = state;
    document.body.append(overlay);
    document.body.style.overflow = "hidden";
    buildShell(state);
    state.onKeydown = (event) => {
      if (current !== state) return;
      if (event.key === "Escape") {
        if (
          state.mode !== "graph" &&
          state.mode !== "lens" &&
          dismissOpenExplainers()
        ) {
          event.preventDefault();
          event.stopPropagation();
          return;
        }
        const restoreSpatial =
          state.mode === "spatial" &&
          state.dialog.classList.contains("is-spatial-expanded")
            ? state.main.querySelector(
                '.ag-source-spatial-plot-toolbar button[aria-pressed="true"]',
              )
            : null;
        if (restoreSpatial) {
          event.preventDefault();
          event.stopPropagation();
          restoreSpatial.click();
          return;
        }
        event.preventDefault();
        close();
      } else if (
        state.mode !== "lens" &&
        event.altKey &&
        event.key === "ArrowLeft"
      ) {
        event.preventDefault();
        goBack(state);
      } else if (
        state.mode !== "lens" &&
        event.altKey &&
        event.key === "ArrowRight"
      ) {
        event.preventDefault();
        goForward(state);
      } else if (event.key === "Tab") {
        const focusable = [
          ...dialog.querySelectorAll(
            'button:not(:disabled), input:not(:disabled), textarea:not(:disabled), select:not(:disabled), a[href], iframe, [tabindex="0"]',
          ),
        ].filter((item) => item.offsetParent !== null);
        if (!focusable.length) return;
        const first = focusable[0];
        const last = focusable[focusable.length - 1];
        if (event.shiftKey && document.activeElement === first) {
          event.preventDefault();
          last.focus();
        } else if (!event.shiftKey && document.activeElement === last) {
          event.preventDefault();
          first.focus();
        }
      }
    };
    document.addEventListener("keydown", state.onKeydown, true);
    state.dialog.dataset.view = state.mode;
    state.closeButton.focus();

    if (state.mode === "lens") {
      render(state);
    }

    const cached = GRAPH_CACHE.get(graphCacheKey(repo, state.selection));
    if (cached) {
      state.graph = cached.packet;
      setStatus(state, cached.packet.status);
      state.message.textContent =
        "Loaded cached source map · checking for source updates…";
      if (
        !state.draftDirty &&
        ["local", "generated"].includes(state.draftOrigin)
      )
        seedDraft(state);
      else syncDraftLabel(state);
      render(state);
      await fetchGraph(state, false, { backgroundCached: cached });
      return;
    }
    await fetchGraph(state, false);
  }

  function buildShell(state) {
    const dialog = state.dialog;
    const header = node("header", "sm-header");
    const identity = node("div", "sm-identity");
    const eyebrow = node("div", "sm-eyebrow", "SOURCE MAP");
    const title = node("h1", "", "Explore project connections");
    title.id = "sm-title";
    const repo = node("div", "sm-repo", state.repo);
    repo.title = state.repo;
    identity.append(eyebrow, title, repo);
    const actions = node("div", "sm-header-actions");
    state.status = node("span", "sm-status is-muted", "LOADING SAVED MAP");
    state.refreshButton = button(
      "Refresh analysis",
      () => fetchGraph(state, true),
      "sm-button sm-primary",
      "Build a fresh static analysis of this source scope",
    );
    state.explorerButton = button(
      "Open source explorer",
      async () => {
        const callback = state.openExplorer;
        close();
        if (typeof callback === "function") await callback();
      },
      "sm-button",
    );
    state.closeButton = button("Close", close, "sm-button sm-close");
    actions.append(
      state.status,
      state.refreshButton,
      state.explorerButton,
      state.closeButton,
    );
    header.append(identity, actions);

    const tabs = node("nav", "sm-tabs");
    tabs.setAttribute("aria-label", "Source Map view");
    state.viewButtons = {};
    for (const [key, label] of [
      ["graph", "Source graph"],
      ["linear", "Linear Flow"],
      ["diagram", "Diagram"],
      ["spatial", "Spatial Clusters (64-D)"],
      ["mermaid", "Mermaid code"],
      ["lens", "Source Lens"],
    ]) {
      const tab = button(
        label,
        () => setMode(state, key, key === "spatial"),
        "sm-tab",
      );
      tab.setAttribute("aria-pressed", String(key === state.mode));
      state.viewButtons[key] = tab;
      tabs.append(tab);
    }

    state.message = node("div", "sm-message", "Loading the saved source map…");
    state.message.setAttribute("role", "status");
    state.message.setAttribute("aria-live", "polite");
    const workspace = node("main", "sm-workspace");
    state.main = node("section", "sm-main");
    state.main.setAttribute("aria-label", "Project map");
    state.side = node("aside", "sm-side");
    state.side.setAttribute("aria-label", "Selected source details");
    workspace.append(state.main, state.side);
    const footer = node("footer", "sm-footer");
    footer.append(
      node(
        "span",
        "",
        "Static source evidence · program execution and runtime behavior are not verified",
      ),
      node(
        "span",
        "sm-credit",
        "GitDiagram viewer + Mermaid renderer · AnisGuard source-flow extensions",
      ),
    );
    state.workspace = workspace;
    dialog.append(header, tabs, state.message, workspace, footer);
    state.dialog = dialog;
    renderLoadingPanel(state, "Loading the saved source map…");
  }

  function renderLoadingPanel(state, text, detail) {
    const box = node("div", "sm-loading sm-loading-card");
    box.setAttribute("role", "status");
    box.append(node("div", "ag-loading-bar"), node("strong", "", text));
    if (detail) box.append(node("p", "sm-muted", detail));
    state.main.replaceChildren(box);
    state.side.replaceChildren(
      node(
        "div",
        "sm-empty sm-detail-empty",
        "Select a source item to see its details and verified source options.",
      ),
    );
  }

  function renderEmpty(
    state,
    text,
    { allowAnalyze = false, allowRetry = false } = {},
  ) {
    const box = node("div", "sm-empty sm-empty-card");
    box.append(node("p", "", text));
    const actionsRow = node("div", "sm-empty-actions");
    if (allowAnalyze) {
      actionsRow.append(
        button(
          "Analyze active project",
          () => void fetchGraph(state, true),
          "sm-button sm-primary",
        ),
      );
    }
    if (allowRetry) {
      actionsRow.append(
        button(
          "Retry loading",
          () => void fetchGraph(state, false),
          "sm-button",
        ),
      );
    }
    if (allowAnalyze || allowRetry) {
      actionsRow.append(
        button(
          "Open Mermaid code",
          () => setMode(state, "mermaid"),
          "sm-button",
        ),
      );
    }
    if (actionsRow.children.length) box.append(actionsRow);
    state.main.replaceChildren(box);
    state.side.replaceChildren(
      node(
        "div",
        "sm-empty sm-detail-empty",
        "Select a source item to see its details and verified source options.",
      ),
    );
  }

  async function fetchGraph(state, analyze, { backgroundCached = null } = {}) {
    if (current !== state || !safeSelection(state.selection)) return;
    state.graphRequest?.abort();
    state.sourceRequest?.abort();
    if (!backgroundCached) {
      state.spatialCleanup?.();
      state.spatialCleanup = null;
      state.viewButtons.spatial.disabled = true;
    }
    state.sourceSequence += 1;
    const controller = new window.AbortController();
    state.graphRequest = controller;
    const sequence = ++state.sequence;
    state.refreshButton.disabled = true;
    const progressText = analyze
      ? "Analyzing source files and mapping connections… This static pass does not run your program."
      : "Loading saved source map…";
    if (!backgroundCached) {
      state.message.textContent = progressText;
      if (!state.graph || analyze) {
        renderLoadingPanel(
          state,
          analyze
            ? "Analyzing project source files…"
            : "Checking saved source map…",
          analyze
            ? "Scanning modules, imports, routes, and function definitions statically."
            : "Reading cached static snapshot for this project.",
        );
      }
    }
    try {
      const params = new window.URLSearchParams({
        dir: state.repo,
        selection: state.selection,
      });
      const response = await fetch(
        analyze ? "/api/project-flow/analyze" : `/api/project-flow?${params}`,
        {
          method: analyze ? "POST" : "GET",
          headers: analyze
            ? {
                "Content-Type": "application/json",
                "X-AnisGuard-Token": window.__ANISGUARD_TOKEN__ || "",
              }
            : undefined,
          body: analyze
            ? JSON.stringify({ dir: state.repo, selection: state.selection })
            : undefined,
          signal: controller.signal,
        },
      );
      const packet = await response.json();
      if (current !== state || sequence !== state.sequence) return;
      if (!response.ok)
        throw new Error(
          packet.error ||
            packet.message ||
            `Source map request failed (${response.status}).`,
        );
      if (
        packet.repo_scope !== state.repo ||
        (packet.selection || ".") !== state.selection
      )
        throw new Error(
          "Repository or source selection mismatch. This response was refused.",
        );
      const cacheKey = graphCacheKey(state.repo, state.selection);
      if (packet.status === "not_analyzed") {
        GRAPH_CACHE.delete(cacheKey);
        clearRepoSpatialCache(state.repo, state.selection);
        state.lastError = null;
        state.graph = null;
        state.viewer?.destroy?.();
        state.viewer = null;
        setStatus(state, packet.status);
        state.message.textContent =
          "No saved map exists for this source scope. Choose Refresh analysis to build one.";
        state.refreshButton.disabled = false;
        render(state);
        return;
      }
      if (
        !["ready", "stale", "partial"].includes(packet.status) ||
        !Array.isArray(packet.nodes) ||
        !Array.isArray(packet.edges)
      )
        throw new Error(
          "The source map response is incomplete and was refused.",
        );

      const nextSnapshotId = snapshotIdentity(packet);
      if (analyze) clearRepoSpatialCache(state.repo, state.selection);
      setBoundedCache(
        GRAPH_CACHE,
        cacheKey,
        { packet, snapshotId: nextSnapshotId },
        16,
      );

      const unchanged =
        backgroundCached &&
        backgroundCached.snapshotId === nextSnapshotId &&
        backgroundCached.packet.status === packet.status;

      state.lastError = null;
      state.graph = packet;
      setStatus(state, packet.status);
      state.message.textContent =
        packet.status === "stale"
          ? "This saved map is stale. Refresh analysis to inspect current source."
          : packet.status === "partial"
            ? "This map covers only part of the source. Review the listed nodes and refresh when you need current analysis."
            : "Saved static analysis loaded. Select a module, file or symbol to inspect its source connections.";
      state.refreshButton.disabled = false;
      if (unchanged) return;

      state.parent = null;
      state.selected = null;
      if (
        !state.draftDirty &&
        ["local", "generated"].includes(state.draftOrigin)
      )
        seedDraft(state);
      else syncDraftLabel(state);
      render(state, Boolean(analyze && state.mode === "spatial"));
    } catch (error) {
      if (current !== state || error.name === "AbortError") return;
      GRAPH_CACHE.delete(graphCacheKey(state.repo, state.selection));
      state.lastError = error.message;
      state.graph = null;
      state.refreshButton.disabled = false;
      setStatus(state, "error");
      state.message.textContent = error.message;
      render(state);
    } finally {
      if (current === state && sequence === state.sequence)
        state.viewButtons.spatial.disabled = false;
    }
  }

  function setStatus(state, status) {
    const [label, tone] = statusLabel(status);
    state.status.textContent = label;
    state.status.className = `sm-status is-${tone}`;
  }

  function seedDraft(state) {
    if (!state.graph) {
      state.draft = LOCAL_SKETCH;
      state.draftOrigin = "local";
      state.draftDirty = false;
      saveDraft(state);
      syncDraftLabel(state);
      return;
    }
    const visible = descendants(state, state.parent);
    const edges = visibleEdges(state, visible).filter((edge) =>
      MERMAID_KINDS.has(edge.kind),
    );
    const built = buildDiagram(visible, edges, state.selected);
    state.draft = String(
      built?.exportSource || built?.source || "flowchart LR\n",
    );
    state.draftOrigin = "generated";
    state.draftDirty = false;
    saveDraft(state);
    syncDraftLabel(state);
  }

  function saveDraft(state) {
    DRAFTS.set(state.repo, {
      text: state.draft,
      origin: state.draftOrigin,
      dirty: state.draftDirty,
    });
  }

  function syncDraftLabel(state) {
    if (!state.draftNote) return;
    state.draftNote.textContent = state.draftDirty
      ? `${state.draftOrigin === "imported" ? "Imported" : "Edited"} Mermaid draft · no source proof`
      : state.draftOrigin === "generated" && state.graph
        ? "Generated from the current static source map"
        : state.draftOrigin === "generated"
          ? "Saved from an earlier map · current source not loaded"
          : "Local Mermaid sketch · no source proof";
    state.draftNote.classList.toggle("is-dirty", state.draftDirty);
  }

  function setMode(state, mode, runSpatial = false) {
    if (current !== state) return;
    state.sourceSequence += 1;
    state.sourceRequest?.abort();
    state.mode = mode;
    state.dialog.dataset.view = mode;
    for (const [key, tab] of Object.entries(state.viewButtons))
      tab.setAttribute("aria-pressed", String(key === mode));
    render(state, runSpatial);
  }

  function descendants(state, root) {
    const children = new Map();
    for (const item of state.graph.nodes) {
      const parent = item.parent || null;
      if (!children.has(parent)) children.set(parent, []);
      children.get(parent).push(item);
    }
    const visible = children.get(root || null) || [];
    const needle = state.query.trim().toLocaleLowerCase();
    return visible
      .filter(
        (item) =>
          (state.kindFilter === "all" || item.kind === state.kindFilter) &&
          (!needle ||
            `${item.label || ""} ${item.path || ""} ${item.symbol_kind || ""}`
              .toLocaleLowerCase()
              .includes(needle)),
      )
      .slice(0, MAX_NODES);
  }

  function visibleEdges(state, visible) {
    const ids = new Set(visible.map((item) => item.id));
    const parentById = new Map(visible.map((item) => [item.id, item]));
    const index = new Map(state.graph.nodes.map((item) => [item.id, item]));
    function visibleAncestor(id) {
      const seen = new Set();
      let item = index.get(id);
      while (item && !ids.has(item.id) && !seen.has(item.id)) {
        seen.add(item.id);
        item = parentById.get(item.parent) || index.get(item.parent);
      }
      return item && ids.has(item.id) ? item.id : null;
    }
    const grouped = new Map();
    for (const edge of state.graph.edges) {
      if (state.relationFilter !== "all" && edge.kind !== state.relationFilter)
        continue;
      const source = visibleAncestor(edge.source);
      const target = visibleAncestor(edge.target);
      if (!source || !target || source === target) continue;
      const key = JSON.stringify([source, target, edge.kind, edge.confidence]);
      if (!grouped.has(key))
        grouped.set(key, {
          id: `sm-edge-${grouped.size}`,
          source,
          target,
          kind: edge.kind,
          confidence: edge.confidence,
          backing: [],
        });
      const group = grouped.get(key);
      if (group.backing.length < 120) group.backing.push(edge);
    }
    const all = [...grouped.values()];
    if (all.length <= MAX_EDGES) return all;
    const rankWeight = (edge) =>
      (edge.kind === "http" ? 1_000_000 : 0) +
      (edge.confidence === "static" ? 10_000 : 0) +
      (edge.backing?.length || 0);
    const ordered = [...all].sort(
      (a, b) =>
        rankWeight(b) - rankWeight(a) ||
        a.source.localeCompare(b.source) ||
        a.target.localeCompare(b.target) ||
        a.kind.localeCompare(b.kind),
    );
    const chosen = [];
    const seenEdge = new Set();
    const coveredNodes = new Set();
    for (const edge of ordered) {
      if (chosen.length >= MAX_EDGES) break;
      if (
        edge.kind === "http" ||
        !coveredNodes.has(edge.source) ||
        !coveredNodes.has(edge.target)
      ) {
        chosen.push(edge);
        seenEdge.add(edge.id);
        coveredNodes.add(edge.source);
        coveredNodes.add(edge.target);
      }
    }
    for (const edge of ordered) {
      if (chosen.length >= MAX_EDGES) break;
      if (!seenEdge.has(edge.id)) {
        chosen.push(edge);
        seenEdge.add(edge.id);
      }
    }
    return chosen;
  }

  function render(state, runSpatial = false) {
    state.renderRevision += 1;
    state.explainer?.hide();
    state.viewer?.destroy?.();
    state.viewer = null;
    state.spatialCleanup?.();
    state.spatialCleanup = null;
    if (state.mode === "lens") return showLens(state);
    if (state.lens) state.lens.hidden = true;
    if (state.mode === "mermaid") return renderMermaid(state);
    if (state.mode === "diagram") return renderDiagram(state);
    if (state.mode === "linear") return renderLinearFlow(state);
    if (state.mode === "spatial") {
      state.main.classList.remove("is-viewer");
      state.main.replaceChildren();
      state.spatialCleanup = mountSourceSpatial(state.main, {
        graph: state.graph,
        visible: state.graph ? descendants(state, state.parent) : [],
        run: runSpatial,
        selectedId: state.selected,
        onSelect: (id, placement) => {
          state.selected = id;
          renderDetails(state, placement);
        },
        onClear: () =>
          state.side.querySelector("[data-spatial-selection]")?.remove(),
        onBack: () => {
          setMode(state, "graph");
          state.viewButtons.graph.focus();
        },
        onAnalyze: () => fetchGraph(state, true),
        onOpenLinear: () => setMode(state, "linear"),
        onOpenDiagram: () => setMode(state, "diagram"),
      });
      renderDetails(state);
      return;
    }
    renderGraph(state);
  }

  function showLens(state) {
    const startLocal = state.preferredLensInput === "local";
    if (state.lens) {
      state.lens.hidden = false;
      if (startLocal && typeof state.selectLensInput === "function") {
        state.selectLensInput(true);
      }
      return;
    }
    const panel = node("section", "sm-lens");
    panel.setAttribute("aria-label", "Source Lens");
    const choices = node("nav", "sm-lens-choices");
    choices.setAttribute("aria-label", "Source Lens input");
    const remote = createPublicRepositoryPanel(node, button, {
      onOpenSandboxMap: (packet) => {
        if (!packet || !packet.sandbox_dir) return;
        state.repo = packet.sandbox_dir;
        state.selection = ".";
        state.parent = null;
        state.selected = null;
        state.lastError = null;
        state.graph = packet;
        if (state.scope) {
          state.scope.textContent = `${packet.repo_slug || "Sandbox"} · ${packet.sandbox_dir}`;
        }
        setStatus(state, packet.status || "ready");
        if (state.message) {
          state.message.textContent = `Opened isolated GitHub sandbox (${packet.repo_slug || packet.sandbox_dir}). Explore Diagram, Linear, or Spatial Clusters safely.`;
        }
        setMode(state, "graph");
      },
    });
    state.publicRepository = remote;
    const publicButton = button(
      "Public repository",
      () => selectInput(false),
      "sm-button",
      "Browse public GitHub repository files read-only or clone into an isolated sandbox for Source Map",
    );
    const localButton = button(
      "Local binary",
      () => selectInput(true),
      "sm-button",
      "Decompile a local binary (ELF, PE) into pseudocode, assembly, and references",
    );
    choices.append(publicButton, localButton);
    panel.append(choices, remote.panel);
    state.workspace.after(panel);
    state.lens = panel;
    let frame;
    function selectInput(local) {
      state.preferredLensInput = local ? "local" : "public";
      publicButton.setAttribute("aria-pressed", String(!local));
      localButton.setAttribute("aria-pressed", String(local));
      remote.panel.hidden = local;
      if (local && !frame) {
        frame = node("iframe", "sm-lens-frame");
        frame.title = "Local binary workbench";
        frame.dataset.sourceLensConsole = "";
        const url = new window.URL(
          "/source-lens-console.html",
          window.location.href,
        );
        url.searchParams.set("dir", state.repo);
        frame.src = url.href;
        frame.addEventListener("anisguard-source-lens-close", close);
        frame.addEventListener("anisguard-source-lens-tab-end", () =>
          state.closeButton.focus(),
        );
        panel.append(frame);
      }
      if (frame) frame.hidden = !local;
    }
    state.selectLensInput = selectInput;
    selectInput(startLocal);
  }

  function makeToolbar(state) {
    const toolbar = node("div", "sm-toolbar");
    state.search = node("input", "sm-search");
    state.search.type = "search";
    state.search.value = state.query;
    state.search.placeholder = "Filter this level…";
    state.search.setAttribute(
      "aria-label",
      "Filter source items at this level",
    );
    state.search.addEventListener("input", () => {
      state.query = state.search.value;
      const start = state.search.selectionStart;
      const end = state.search.selectionEnd;
      renderGraph(state);
      state.search.focus();
      state.search.setSelectionRange(start, end);
    });
    const kinds = node("select", "sm-filter");
    kinds.setAttribute("aria-label", "Filter source item type");
    for (const [value, label] of [
      ["all", "All item types"],
      ["module", "Modules"],
      ["file", "Files"],
      ["symbol", "Symbols"],
    ]) {
      const option = node("option", "", label);
      option.value = value;
      kinds.append(option);
    }
    kinds.value = state.kindFilter;
    kinds.addEventListener("change", () => {
      state.kindFilter = kinds.value;
      renderGraph(state);
      state.main
        .querySelector('[aria-label="Filter source item type"]')
        ?.focus();
    });
    const relations = node("select", "sm-filter");
    relations.setAttribute("aria-label", "Filter connection type");
    for (const value of ["all", ...MERMAID_KINDS]) {
      const option = node(
        "option",
        "",
        value === "all" ? "All connections" : value,
      );
      option.value = value;
      relations.append(option);
    }
    relations.value = state.relationFilter;
    relations.addEventListener("change", () => {
      state.relationFilter = relations.value;
      renderGraph(state);
      state.main
        .querySelector('[aria-label="Filter connection type"]')
        ?.focus();
    });
    toolbar.append(state.search, kinds, relations);
    return toolbar;
  }

  function pushNav(state) {
    if (!state.historyStack) state.historyStack = [];
    if (!state.forwardStack) state.forwardStack = [];
    state.historyStack.push({
      parent: state.parent,
      selected: state.selected,
      query: state.query,
      mode: state.mode,
    });
    if (state.historyStack.length > 50) state.historyStack.shift();
    state.forwardStack = [];
  }

  function goBack(state) {
    if (state.historyStack && state.historyStack.length > 0) {
      if (!state.forwardStack) state.forwardStack = [];
      state.forwardStack.push({
        parent: state.parent,
        selected: state.selected,
        query: state.query,
        mode: state.mode,
      });
      const prev = state.historyStack.pop();
      state.parent = prev.parent;
      state.selected = prev.selected;
      state.query = prev.query || "";
      if (prev.mode && prev.mode !== state.mode) setMode(state, prev.mode);
      else render(state);
    } else if (state.parent) {
      state.parent = null;
      state.selected = null;
      state.query = "";
      render(state);
    }
  }

  function goForward(state) {
    if (state.forwardStack && state.forwardStack.length > 0) {
      if (!state.historyStack) state.historyStack = [];
      state.historyStack.push({
        parent: state.parent,
        selected: state.selected,
        query: state.query,
        mode: state.mode,
      });
      const next = state.forwardStack.pop();
      state.parent = next.parent;
      state.selected = next.selected;
      state.query = next.query || "";
      if (next.mode && next.mode !== state.mode) setMode(state, next.mode);
      else render(state);
    }
  }

  function renderGraph(state) {
    state.viewer?.destroy?.();
    state.viewer = null;
    state.main.classList.remove("is-viewer");
    if (!state.graph) {
      renderEmpty(
        state,
        state.lastError
          ? `The saved source map could not be loaded (${state.lastError}).`
          : "No saved source map is available. Use Refresh analysis to create one, or edit the local Mermaid sketch.",
        { allowAnalyze: true, allowRetry: Boolean(state.lastError) },
      );
      return;
    }
    if (!state.draftDirty && ["local", "generated"].includes(state.draftOrigin))
      seedDraft(state);
    state.main.replaceChildren();
    const currentNode = state.graph.nodes.find(
      (item) => item.id === state.parent,
    );
    const header = node("div", "sm-level-head");
    const location = node(
      "div",
      "sm-location",
      currentNode
        ? `${currentNode.label} · ${currentNode.kind}`
        : "Whole project",
    );
    const controls = node("div", "sm-level-actions");
    const backBtn = button(
      "← Back",
      () => goBack(state),
      "sm-button",
      "Go back to the previous source view (Alt+Left)",
    );
    backBtn.disabled = !state.historyStack?.length && !state.parent;
    const forwardBtn = button(
      "Forward →",
      () => goForward(state),
      "sm-button",
      "Go forward to the next source view (Alt+Right)",
    );
    forwardBtn.disabled = !state.forwardStack?.length;
    controls.append(backBtn, forwardBtn);
    controls.append(
      button(
        "Whole project",
        () => {
          if (state.parent !== null || state.selected !== null) {
            pushNav(state);
            state.parent = null;
            state.selected = null;
            state.query = "";
            render(state);
          }
        },
        "sm-button",
        "Return to root project level",
      ),
    );
    header.append(location, controls);
    const toolbar = makeToolbar(state);
    const list = node("div", "sm-node-list");
    const visible = descendants(state, state.parent);
    const edges = visibleEdges(state, visible);
    for (const item of visible) {
      const row = node(
        "article",
        `sm-node${item.id === state.selected ? " is-selected" : ""}`,
      );
      row.tabIndex = 0;
      row.setAttribute(
        "aria-label",
        `${item.kind}: ${item.label || item.path || item.id}`,
      );
      row.addEventListener("click", () => selectNode(state, item.id));
      row.addEventListener("keydown", (event) => {
        if (event.key === "Enter" || event.key === " ") {
          event.preventDefault();
          selectNode(state, item.id);
        }
      });
      const description = node("div", "sm-node-copy");
      description.append(
        node(
          "span",
          `sm-kind is-${item.kind || "unknown"}`,
          item.symbol_kind || item.kind || "source",
        ),
        node("strong", "", item.label || item.path || item.id),
      );
      if (item.path && item.path !== item.label)
        description.append(node("small", "", item.path));
      const linked = edges.reduce(
        (count, edge) =>
          count + Number(edge.source === item.id || edge.target === item.id),
        0,
      );
      const meta = node("span", "sm-node-meta", `${linked} links`);
      row.append(description, meta);
      const childCount = state.graph.nodes.reduce(
        (count, candidate) => count + Number(candidate.parent === item.id),
        0,
      );
      if (childCount)
        row.append(
          button(
            "Open →",
            (event) => {
              event.stopPropagation?.();
              pushNav(state);
              state.parent = item.id;
              state.selected = item.id;
              state.query = "";
              render(state);
            },
            "sm-button sm-node-open",
            `Open ${childCount} child source items`,
          ),
        );
      list.append(row);
    }
    if (!visible.length)
      list.append(
        node(
          "div",
          "sm-empty",
          state.query
            ? "No items match this filter."
            : "No deeper source items were extracted here.",
        ),
      );
    const graphMeta = node(
      "div",
      "sm-graph-meta",
      `${visible.length} items · ${edges.length} grouped connections${visible.length >= MAX_NODES || edges.length >= MAX_EDGES ? " · view is bounded" : ""}`,
    );
    state.main.append(header, toolbar, graphMeta, list);
    renderDetails(state);
  }

  function selectNode(state, id) {
    state.selected = id;
    state.sourceSequence += 1;
    state.sourceRequest?.abort();
    render(state);
  }

  function renderDetails(state, placement) {
    state.dialog.dataset.details =
      state.selected &&
      state.graph &&
      !(
        state.mode === "diagram" &&
        (state.draftDirty || state.draftOrigin !== "generated")
      )
        ? "open"
        : "closed";
    state.sourceSequence += 1;
    state.sourceRequest?.abort();
    if (!state.graph) {
      state.side.replaceChildren(
        node(
          "div",
          "sm-empty sm-detail-empty",
          "Mermaid drafts are local diagrams. Source details appear when a saved source map is available.",
        ),
      );
      return;
    }
    const item = state.graph.nodes.find(
      (candidate) => candidate.id === state.selected,
    );
    state.side.replaceChildren();
    if (!item) {
      state.side.append(
        node(
          "div",
          "sm-empty sm-detail-empty",
          "Select a source item to see its details and verified source options.",
        ),
      );
      return;
    }
    const panel = node("section", "sm-detail");
    panel.append(
      node(
        "span",
        `sm-kind is-${item.kind || "unknown"}`,
        item.symbol_kind || item.kind || "source",
      ),
      node("h2", "", item.label || item.path || item.id),
    );
    if (item.path) panel.append(node("p", "sm-detail-path", item.path));
    const plainSummary = summarizeSourceNode(item, {
      nodes: state.graph.nodes,
      edges: state.graph.edges,
      placement,
    });
    if (plainSummary) {
      const box = node("div", "sm-detail-summary");
      box.append(
        node("span", "ag-explainer-badge", plainSummary.badge),
        node("p", "sm-detail-purpose", plainSummary.purpose),
        node("p", "sm-detail-story", plainSummary.connectionStory),
      );
      if (plainSummary.chips.length) {
        const chips = node("div", "ag-explainer-chips");
        for (const chip of plainSummary.chips) {
          chips.append(node("span", "ag-explainer-chip", chip));
        }
        box.append(chips);
      }
      panel.append(box);
    }
    if (placement) {
      const spatial = node("div", "sm-spatial-selection");
      spatial.dataset.spatialSelection = "true";
      spatial.append(
        node("p", "sm-muted", `64-D cluster: ${placement.label}`),
        node(
          "p",
          "sm-muted",
          `Centroid similarity: ${placement.similarity.toFixed(2)}`,
        ),
      );
      panel.append(spatial);
    }
    const meta = [
      item.language,
      item.line ? `Lines ${item.line}–${item.end_line || item.line}` : null,
    ]
      .filter(Boolean)
      .join(" · ");
    if (meta) panel.append(node("p", "sm-muted", meta));
    const proof = {
      path: item.path,
      sha256: item.sha256,
      line: item.line || 1,
    };
    if (safeProof(proof) && item.source_available !== false)
      panel.append(
        button(
          "Read verified source",
          () => readSource(state, proof),
          "sm-button sm-primary sm-wide",
        ),
      );
    const childCount = state.graph.nodes.reduce(
      (count, candidate) => count + Number(candidate.parent === item.id),
      0,
    );
    if (childCount)
      panel.append(
        button(
          `Open ${childCount} child items →`,
          () => {
            pushNav(state);
            state.parent = item.id;
            state.query = "";
            if (!state.draftDirty) seedDraft(state);
            if (state.mode === "spatial") setMode(state, "graph");
            else render(state);
          },
          "sm-button sm-wide",
        ),
      );
    const direct = state.graph.edges
      .filter((edge) => edge.source === item.id || edge.target === item.id)
      .slice(0, 24);
    panel.append(
      node(
        "h3",
        "sm-detail-heading",
        `Connections (${direct.length}${direct.length === 24 ? "+" : ""})`,
      ),
    );
    if (!direct.length)
      panel.append(
        node(
          "p",
          "sm-muted",
          "No direct connections were extracted. This does not prove the item is unused.",
        ),
      );
    const index = new Map(
      state.graph.nodes.map((candidate) => [candidate.id, candidate]),
    );
    for (const edge of direct) {
      const other = index.get(
        edge.source === item.id ? edge.target : edge.source,
      );
      const label = `${edge.source === item.id ? "→" : "←"} ${other?.label || "Unresolved target"} · ${edge.kind}${edge.confidence === "candidate" ? " · candidate" : ""}`;
      const relation = button(
        label,
        () => {
          pushNav(state);
          state.selected = other?.id || null;
          render(state);
        },
        "sm-relation",
      );
      panel.append(relation);
    }
    if (item.sha256)
      panel.append(node("small", "sm-hash", `Recorded SHA-256 ${item.sha256}`));
    state.side.append(panel);
  }

  async function readSource(state, proof) {
    if (!safeProof(proof)) {
      state.message.textContent =
        "This source item has no safe, hash-bound source locator.";
      return;
    }
    state.sourceRequest?.abort();
    const controller = new window.AbortController();
    state.sourceRequest = controller;
    const seq = ++state.sourceSequence;
    const selected = state.selected;
    state.side.replaceChildren(
      node("div", "sm-loading", "Checking the recorded source identity…"),
    );
    const params = new window.URLSearchParams({
      dir: state.repo,
      selection: state.selection,
      path: proof.path,
      sha256: proof.sha256,
      line: String(proof.line || 1),
    });
    try {
      const response = await fetch(`/api/project-flow/source?${params}`, {
        headers: { "X-AnisGuard-Token": window.__ANISGUARD_TOKEN__ || "" },
        signal: controller.signal,
      });
      const packet = await response.json();
      if (
        current !== state ||
        seq !== state.sourceSequence ||
        selected !== state.selected
      )
        return;
      if (response.status === 409)
        throw new Error(
          "The source changed since this map was built. Refresh analysis before opening it.",
        );
      if (!response.ok)
        throw new Error(
          packet.error ||
            packet.message ||
            `Source could not be read (${response.status}).`,
        );
      if (
        packet.repo_scope !== state.repo ||
        (packet.selection !== undefined &&
          packet.selection !== state.selection) ||
        packet.path !== proof.path ||
        packet.sha256 !== proof.sha256
      )
        throw new Error(
          "Source repository, scope, path or hash did not match. The excerpt was refused.",
        );
      const excerpt = String(packet.text || "");
      if (excerpt.length > MAX_SOURCE_TEXT)
        throw new Error(
          "Source excerpt exceeded the display limit and was refused.",
        );
      const box = node("section", "sm-source");
      box.append(
        button("← Details", () => renderDetails(state), "sm-button"),
        node(
          "h3",
          "",
          `${packet.path} · lines ${packet.start_line}–${packet.end_line}`,
        ),
      );
      const code = node("pre", "sm-code", excerpt);
      code.tabIndex = 0;
      code.setAttribute("aria-label", "Hash-verified source excerpt");
      box.append(
        code,
        node("small", "sm-hash", `Verified SHA-256 ${packet.sha256}`),
      );
      state.side.replaceChildren(box);
    } catch (error) {
      if (
        current !== state ||
        seq !== state.sourceSequence ||
        selected !== state.selected ||
        error.name === "AbortError"
      )
        return;
      const box = node("section", "sm-detail");
      box.append(
        node("p", "sm-error", error.message),
        button("← Details", () => renderDetails(state), "sm-button"),
      );
      state.side.replaceChildren(box);
    }
  }

  function renderLinearFlow(state, restoreFocusId = null) {
    state.viewer?.destroy?.();
    state.viewer = null;
    state.main.classList.remove("is-viewer");
    if (!state.graph) {
      renderEmpty(
        state,
        state.lastError
          ? `The saved source map could not be loaded (${state.lastError}).`
          : "No saved source map is loaded yet. Analyze the active project to organize its modules into a Start → Middle → Finish flow.",
        { allowAnalyze: true, allowRetry: Boolean(state.lastError) },
      );
      return;
    }
    const prevScroll = state.main.scrollTop;
    const model = buildLinearFlowModel(state.graph, state.parent);
    const currentNode = state.graph.nodes.find(
      (item) => item.id === state.parent,
    );
    const header = node("div", "sm-level-head sm-linear-head");
    const headingCopy = node("div", "sm-linear-heading-copy");
    headingCopy.append(
      node("h2", "sm-linear-title", "Linear Flow · Start → Middle → Finish"),
      node(
        "p",
        "sm-linear-subtitle",
        currentNode
          ? `Showing flow inside ${currentNode.label}. Click any card to trace callers and callees, or hover/focus for a floating guide.`
          : "Follow how requests enter the app, move through core logic, and reach memory or native engines. Hover or focus any card for details.",
      ),
    );
    const headActions = node("div", "sm-level-actions");
    if (state.parent) {
      headActions.append(
        button(
          "Whole project",
          () => {
            pushNav(state);
            state.parent = null;
            state.selected = null;
            renderLinearFlow(state);
            renderDetails(state);
          },
          "sm-button",
        ),
      );
    }
    headActions.append(
      button("View in Diagram", () => setMode(state, "diagram"), "sm-button"),
      button(
        "View in 2D Clusters",
        () => setMode(state, "spatial", true),
        "sm-button",
      ),
    );
    header.append(headingCopy, headActions);

    const selectedItem =
      model.items.find((item) => item.id === state.selected) || null;
    const upstream = selectedItem
      ? model.upstreamById.get(selectedItem.id) || []
      : [];
    const downstream = selectedItem
      ? model.downstreamById.get(selectedItem.id) || []
      : [];
    const upstreamIds = new Set(upstream.map((entry) => entry.id));
    const downstreamIds = new Set(downstream.map((entry) => entry.id));

    const spotlight = node("section", "sm-linear-spotlight");
    spotlight.setAttribute("aria-label", "Selected step connections");
    if (selectedItem) {
      const selectedSummary = model.summaryById.get(selectedItem.id);
      const spotlightHead = node("div", "sm-linear-spotlight-head");
      spotlightHead.append(
        node("span", "ag-explainer-badge", selectedSummary?.badge || "Module"),
        node(
          "strong",
          "",
          selectedItem.label || selectedItem.path || selectedItem.id,
        ),
      );
      spotlight.append(spotlightHead);
      if (selectedSummary?.purpose) {
        spotlight.append(
          node("p", "sm-linear-spotlight-purpose", selectedSummary.purpose),
        );
      }
      const columns = node("div", "sm-linear-columns");
      const inBox = node("div", "sm-linear-col is-upstream");
      inBox.append(node("h3", "", `What calls this (${upstream.length})`));
      if (upstream.length) {
        const list = node("div", "sm-linear-rel-chips");
        for (const entry of upstream.slice(0, 8)) {
          list.append(
            button(
              `← ${entry.label}`,
              () => {
                state.selected = entry.id;
                renderLinearFlow(state, entry.id);
                renderDetails(state);
              },
              "sm-linear-rel-chip is-upstream",
            ),
          );
        }
        inBox.append(list);
      } else {
        inBox.append(
          node(
            "p",
            "sm-muted",
            "No upstream callers observed here — acts as a starting point.",
          ),
        );
      }
      const outBox = node("div", "sm-linear-col is-downstream");
      outBox.append(
        node("h3", "", `What this calls next (${downstream.length})`),
      );
      if (downstream.length) {
        const list = node("div", "sm-linear-rel-chips");
        for (const entry of downstream.slice(0, 8)) {
          list.append(
            button(
              `${entry.label} →`,
              () => {
                state.selected = entry.id;
                renderLinearFlow(state, entry.id);
                renderDetails(state);
              },
              "sm-linear-rel-chip is-downstream",
            ),
          );
        }
        outBox.append(list);
      } else {
        outBox.append(
          node(
            "p",
            "sm-muted",
            "No outgoing calls observed here — end of static call chain.",
          ),
        );
      }
      columns.append(inBox, outBox);
      spotlight.append(columns);
    } else {
      spotlight.append(
        node(
          "p",
          "sm-muted",
          "Select any module card below to highlight What calls this and What this calls next in plain English, and sync with the Inspector and 2D maps.",
        ),
      );
    }

    const stagesContainer = node("div", "sm-linear-stages");
    const buttonById = new Map();

    function buildStageCard(entry) {
      const isSelected = entry.item.id === state.selected;
      const isUpstream = !isSelected && upstreamIds.has(entry.item.id);
      const isDownstream = !isSelected && downstreamIds.has(entry.item.id);
      const wrap = node(
        "div",
        `sm-linear-card-wrap${isSelected ? " is-selected" : ""}${isUpstream ? " is-upstream" : ""}${isDownstream ? " is-downstream" : ""}`,
      );
      const cardBtn = node(
        "button",
        `sm-linear-node${isSelected ? " is-selected" : ""}${isUpstream ? " is-upstream" : ""}${isDownstream ? " is-downstream" : ""}`,
      );
      cardBtn.type = "button";
      cardBtn.setAttribute("aria-pressed", String(isSelected));
      const topRow = node("div", "sm-linear-node-top");
      topRow.append(
        node(
          "span",
          "ag-explainer-badge",
          entry.summary?.badge || entry.item.kind,
        ),
      );
      if (isUpstream) {
        topRow.append(
          node("span", "sm-linear-tag is-upstream", "← What calls this"),
        );
      } else if (isDownstream) {
        topRow.append(
          node("span", "sm-linear-tag is-downstream", "What this calls next →"),
        );
      }
      cardBtn.append(
        topRow,
        node(
          "strong",
          "sm-linear-node-title",
          entry.item.label || entry.item.path || entry.item.id,
        ),
      );
      if (entry.item.path && entry.item.path !== entry.item.label) {
        cardBtn.append(node("small", "sm-linear-node-path", entry.item.path));
      }
      if (entry.summary?.purpose) {
        cardBtn.append(
          node("span", "sm-linear-node-desc", entry.summary.purpose),
        );
      }
      cardBtn.append(
        node(
          "span",
          "sm-linear-node-counts",
          `${entry.conn.incoming.length} in · ${entry.conn.outgoing.length} out`,
        ),
      );
      cardBtn.addEventListener("click", () => {
        state.selected = entry.item.id;
        renderLinearFlow(state, entry.item.id);
        renderDetails(state);
      });
      state.explainer.bindTrigger(cardBtn, () => entry.summary);
      buttonById.set(entry.item.id, cardBtn);
      wrap.append(cardBtn);

      const childCount = state.graph.nodes.reduce(
        (count, candidate) =>
          count + Number(candidate.parent === entry.item.id),
        0,
      );
      if (childCount) {
        wrap.append(
          button(
            `Open ${childCount} →`,
            () => {
              pushNav(state);
              state.parent = entry.item.id;
              state.selected = entry.item.id;
              renderLinearFlow(state);
              renderDetails(state);
            },
            "sm-button sm-linear-open",
            `Inspect ${childCount} child items inside ${entry.item.label}`,
          ),
        );
      }
      return wrap;
    }

    for (const stage of model.stages) {
      if (stage.number === 4) {
        const supportSection = node("section", "sm-linear-stage is-support");
        supportSection.dataset.stage = "4";
        const supportHead = node("div", "sm-linear-stage-head");
        const supportMeta = node("div", "sm-linear-stage-meta");
        supportMeta.append(
          node("h3", "", stage.title),
          node("p", "sm-muted", stage.subtitle),
        );
        const stage4Body = node("div", "sm-linear-grid");
        stage4Body.id = "sm-linear-stage-4-body";
        stage4Body.hidden = !state.stage4Open;
        if (stage.entries.length) {
          for (const entry of stage.entries) {
            stage4Body.append(buildStageCard(entry));
          }
        } else {
          stage4Body.append(
            node(
              "p",
              "sm-muted",
              "No separate test or support script modules were observed at this level.",
            ),
          );
        }
        const toggleBtn = button(
          state.stage4Open
            ? `Hide ${stage.entries.length} support items`
            : `Show ${stage.entries.length} support items`,
          () => {
            state.stage4Open = !state.stage4Open;
            stage4Body.hidden = !state.stage4Open;
            toggleBtn.setAttribute("aria-expanded", String(state.stage4Open));
            toggleBtn.textContent = state.stage4Open
              ? `Hide ${stage.entries.length} support items`
              : `Show ${stage.entries.length} support items`;
          },
          "sm-button",
        );
        toggleBtn.setAttribute("aria-expanded", String(state.stage4Open));
        toggleBtn.setAttribute("aria-controls", stage4Body.id);
        supportHead.append(supportMeta, toggleBtn);
        supportSection.append(supportHead, stage4Body);
        stagesContainer.append(supportSection);
        continue;
      }

      const section = node("section", "sm-linear-stage");
      section.dataset.stage = String(stage.number);
      const stageHead = node("div", "sm-linear-stage-head");
      const stageMeta = node("div", "sm-linear-stage-meta");
      stageMeta.append(
        node("h3", "", stage.title),
        node("p", "sm-muted", stage.subtitle),
      );
      stageHead.append(
        stageMeta,
        node(
          "span",
          "sm-linear-count",
          `${stage.entries.length} ${stage.entries.length === 1 ? "item" : "items"}`,
        ),
      );
      section.append(stageHead);
      if (stage.entries.length) {
        const grid = node("div", "sm-linear-grid");
        for (const entry of stage.entries) grid.append(buildStageCard(entry));
        section.append(grid);
      } else {
        section.append(
          node(
            "p",
            "sm-linear-stage-empty",
            "No modules classified into this stage at the current scope level.",
          ),
        );
      }
      stagesContainer.append(section);
      if (stage.number < 3) {
        const connector = node("div", "sm-linear-arrow", "↓ Flows into");
        connector.setAttribute("aria-hidden", "true");
        stagesContainer.append(connector);
      }
    }

    state.main.replaceChildren(header, spotlight, stagesContainer);
    state.main.scrollTop = prevScroll;
    if (restoreFocusId && buttonById.has(restoreFocusId)) {
      buttonById.get(restoreFocusId).focus({ preventScroll: true });
    }
    renderDetails(state);
  }

  async function renderDiagram(state) {
    const revision = state.renderRevision;
    state.main.replaceChildren();
    const tools = node("div", "sm-editor-toolbar");
    const back = button(
      "← Source graph",
      () => setMode(state, "graph"),
      "sm-button",
    );
    const linear = button(
      "Linear Flow",
      () => setMode(state, "linear"),
      "sm-button",
    );
    const code = button(
      "Mermaid code",
      () => setMode(state, "mermaid"),
      "sm-button",
    );
    const note = node("span", "sm-draft-note");
    state.draftNote = note;
    syncDraftLabel(state);
    tools.append(back, linear, code, note);
    state.main.append(tools);
    state.main.classList.add("is-viewer");
    const host = node("div", "sm-viewer");
    state.main.append(host);
    const visible = state.graph ? descendants(state, state.parent) : [];
    const edges = state.graph
      ? visibleEdges(state, visible).filter((edge) =>
          MERMAID_KINDS.has(edge.kind),
        )
      : [];
    const sourceBacked = Boolean(
      state.graph && state.draftOrigin === "generated" && !state.draftDirty,
    );
    try {
      const viewer = await mountViewer(host, {
        repository: state.repo,
        snapshotId: snapshotIdentity(state.graph),
        initialFit: "readable",
        status: sourceBacked ? state.graph.status : "draft",
        nodes: visible,
        edges,
        allNodes: state.graph?.nodes || visible,
        allEdges: state.graph?.edges || edges,
        selectedId: state.selected,
        onSelectNode: sourceBacked
          ? (id) => {
              state.selected = id;
              state.viewer?.update?.({ selectedId: id });
              renderDetails(state);
            }
          : undefined,
        onBack: () => setMode(state, "graph"),
        ...(sourceBacked ? {} : { mermaidSource: state.draft }),
      });
      if (current !== state || revision !== state.renderRevision) {
        viewer?.destroy?.();
        return;
      }
      state.viewer = viewer;
    } catch (error) {
      if (current !== state || revision !== state.renderRevision) return;
      host.replaceChildren(
        node("div", "sm-error", `Diagram could not be drawn: ${error.message}`),
      );
    }
    if (current !== state || revision !== state.renderRevision) return;
    renderDetails(state);
  }

  function renderMermaid(state) {
    state.dialog.dataset.details = "closed";
    state.main.classList.remove("is-viewer");
    state.side.replaceChildren();
    state.main.replaceChildren();
    const tools = node("div", "sm-editor-toolbar");
    tools.append(
      button("← Diagram", () => setMode(state, "diagram"), "sm-button"),
    );
    const sourceButton = button(
      "Reset from source map",
      () => {
        if (!state.graph) return;
        if (
          state.draftDirty &&
          !window.confirm(
            "Discard your Mermaid edits and replace them with the generated source map?",
          )
        )
          return;
        seedDraft(state);
        state.editor.value = state.draft;
        state.draftDirty = false;
        syncDraftLabel(state);
      },
      "sm-button",
      "Replace this draft with Mermaid generated from the saved source map",
    );
    sourceButton.disabled = !state.graph;
    const importButton = button(
      "Import .mmd",
      () => state.fileInput.click(),
      "sm-button",
    );
    const exportButton = button(
      "Export .mmd",
      () =>
        download(
          state.draft,
          `${filename(state.repo)}.mmd`,
          "text/plain;charset=utf-8",
        ),
      "sm-button",
    );
    const exportSvg = button(
      "Export SVG",
      async () => {
        const exportHost = node("div", "");
        Object.assign(exportHost.style, {
          position: "fixed",
          left: "-10000px",
          top: "0",
          width: "1200px",
          height: "800px",
          overflow: "hidden",
        });
        document.body.append(exportHost);
        let exportViewer;
        try {
          const visible = state.graph ? descendants(state, state.parent) : [];
          const edges = state.graph
            ? visibleEdges(state, visible).filter((edge) =>
                MERMAID_KINDS.has(edge.kind),
              )
            : [];
          const sourceBacked = Boolean(
            state.graph &&
            state.draftOrigin === "generated" &&
            !state.draftDirty,
          );
          exportViewer = await mountViewer(exportHost, {
            repository: state.repo,
            status: sourceBacked ? state.graph.status : "draft",
            nodes: visible,
            edges,
            selectedId: state.selected,
            ...(sourceBacked ? {} : { mermaidSource: state.draft }),
          });
          const blob = await exportViewer?.exportSVG?.();
          if (!blob)
            throw new Error("The current draft has no rendered SVG to export.");
          download(blob, `${filename(state.repo)}.svg`, "image/svg+xml");
        } catch (error) {
          state.message.textContent = error.message;
        } finally {
          exportViewer?.destroy?.();
          exportHost.remove();
        }
      },
      "sm-button",
    );
    state.fileInput = node("input", "sm-file-input");
    state.fileInput.type = "file";
    state.fileInput.accept = ".mmd,.mermaid,text/plain";
    state.fileInput.setAttribute(
      "aria-label",
      "Import a local Mermaid diagram",
    );
    state.fileInput.addEventListener("change", async () => {
      const file = state.fileInput.files?.[0];
      state.fileInput.value = "";
      if (!file) return;
      if (file.size > MAX_MERMAID_TEXT) {
        state.message.textContent = "Mermaid import is limited to 24 KB.";
        return;
      }
      const text = await file.text();
      if (text.length > MAX_MERMAID_TEXT) {
        state.message.textContent = "Mermaid import is limited to 24 KB.";
        return;
      }
      state.draft = text;
      state.draftOrigin = "imported";
      state.draftDirty = true;
      saveDraft(state);
      state.editor.value = text;
      syncDraftLabel(state);
    });
    tools.append(
      sourceButton,
      importButton,
      exportButton,
      exportSvg,
      state.fileInput,
    );
    state.draftNote = node("div", "sm-draft-note");
    syncDraftLabel(state);
    tools.append(state.draftNote);
    state.editor = node("textarea", "sm-editor");
    state.editor.value = state.draft || LOCAL_SKETCH;
    state.editor.spellcheck = false;
    state.editor.setAttribute("aria-label", "Editable Mermaid diagram source");
    state.editor.addEventListener("input", () => {
      if (state.editor.value.length > MAX_MERMAID_TEXT) {
        state.editor.value = state.editor.value.slice(0, MAX_MERMAID_TEXT);
        state.message.textContent = "Mermaid draft limit is 24 KB.";
      }
      state.draft = state.editor.value;
      state.draftOrigin = "edited";
      state.draftDirty = true;
      saveDraft(state);
      syncDraftLabel(state);
    });
    const renderButton = button(
      "Render draft",
      async () => {
        if (state.editor.value.length > MAX_MERMAID_TEXT) {
          state.message.textContent = "Mermaid draft limit is 24 KB.";
          return;
        }
        state.draft = state.editor.value;
        state.message.textContent = "Rendering local Mermaid draft…";
        try {
          state.mode = "diagram";
          state.dialog.dataset.view = state.mode;
          state.renderRevision += 1;
          for (const [key, tab] of Object.entries(state.viewButtons))
            tab.setAttribute("aria-pressed", String(key === state.mode));
          await renderDiagram(state);
          if (current !== state || state.mode !== "diagram") return;
          state.message.textContent = !state.viewer?.isRendered?.()
            ? "This Mermaid draft could not be rendered. Review the diagram error and edit the code."
            : state.draftDirty
              ? "Draft rendered locally. It does not change the saved source analysis."
              : "Generated source diagram rendered. Connections remain static source evidence.";
        } catch (error) {
          state.message.textContent = `Draft could not be rendered: ${error.message}`;
        }
      },
      "sm-button sm-primary",
    );
    const note = node(
      "p",
      "sm-editor-help",
      "Edit this local draft, then choose Render draft. Source-map refreshes never replace your edits.",
    );
    state.main.append(tools, renderButton, state.editor, note);
    const help = node("div", "sm-detail");
    help.append(
      node(
        "p",
        "sm-muted",
        "Mermaid source is a local diagram draft. It does not prove that the shown paths execute.",
      ),
    );
    state.side.append(help);
  }

  function download(text, name, type) {
    const blob =
      text instanceof window.Blob ? text : new window.Blob([text], { type });
    const url = window.URL.createObjectURL(blob);
    const link = node("a", "");
    link.href = url;
    link.download = name;
    document.body.append(link);
    link.click();
    link.remove();
    window.setTimeout(() => window.URL.revokeObjectURL(url), 1000);
  }

  function filename(repo) {
    return (
      repo
        .split(/[\\/]+/u)
        .filter(Boolean)
        .at(-1) || "project"
    ).replace(/[^\w.-]/gu, "-");
  }

  return { open, close };
}
