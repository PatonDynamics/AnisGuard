/*
 * Local Source Map adapter for GitDiagram's MIT diagram-view UI.
 * Upstream identity and the deliberate local-only changes are in
 * vendor/gitdiagram/PROVENANCE.json. This module receives only a bounded,
 * already-scoped Source Lens snapshot; it performs no network requests.
 */
import DOMPurify from "dompurify";
import mermaid from "mermaid";
import {
  createHiddenRenderTarget,
  withDomNodesSerializingSafely,
} from "./vendor/gitdiagram/mermaid-diagram-helpers.ts";
import {
  buildMermaidConfig,
  MERMAID_SVG_SANITIZE_OPTIONS,
} from "./vendor/gitdiagram/mermaid-config.ts";
import {
  enforceSafeMermaidLinks,
  sanitizeMermaidSourceForRender,
} from "./vendor/gitdiagram/mermaid-security.ts";
import { createViewport } from "./vendor/gitdiagram/viewport.ts";
import {
  createFloatingExplainer,
  createSourceMapTool,
  mountSourceSpatial,
  snapshotIdentity,
  summarizeSourceNode,
} from "./source-map-tool.js";

const MAX_VIEW_NODES = 34;
const MAX_VIEW_EDGES = 48;
const DIAGRAM_SVG_CACHE = new Map();

function setCachedDiagramSvg(key, sanitizedSvg) {
  if (DIAGRAM_SVG_CACHE.has(key)) DIAGRAM_SVG_CACHE.delete(key);
  DIAGRAM_SVG_CACHE.set(key, sanitizedSvg);
  while (DIAGRAM_SVG_CACHE.size > 12) {
    const oldest = DIAGRAM_SVG_CACHE.keys().next().value;
    DIAGRAM_SVG_CACHE.delete(oldest);
  }
}

function el(tag, attributes = {}, text) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(attributes))
    node.setAttribute(key, value);
  if (text !== undefined) node.textContent = text;
  return node;
}

function cleanLabel(value) {
  return String(value ?? "")
    .normalize("NFC")
    .replace(/[\p{Cc}\u2028\u2029]+/gu, " ")
    .replace(/\s+/gu, " ")
    .trim()
    .slice(0, 180);
}

function buildDiagram(nodes, edges, selectedId) {
  let visible = nodes.slice(0, MAX_VIEW_NODES);
  if (selectedId && !visible.some((node) => node.id === selectedId)) {
    const selected = nodes.find((node) => node.id === selectedId);
    if (selected && visible.length)
      visible = [...visible.slice(0, -1), selected];
  }
  const ids = new Map(visible.map((node, index) => [node.id, `n${index}`]));
  const included = edges
    .filter((edge) => ids.has(edge.source) && ids.has(edge.target))
    .slice(0, MAX_VIEW_EDGES);
  const lines = ["flowchart LR"];
  const labelByMermaid = new Map();
  for (const node of visible) {
    const label = cleanLabel(node.label || node.path || node.id);
    lines.push(`  ${ids.get(node.id)}["Source item"]`);
    labelByMermaid.set(ids.get(node.id), label);
  }
  for (const edge of included) {
    if (!["imports", "calls", "http", "references"].includes(edge.kind))
      continue;
    const marker = edge.confidence === "candidate" ? " · candidate" : "";
    const label = `${edge.kind}${marker}`;
    lines.push(
      `  ${ids.get(edge.source)} -->|${label}| ${ids.get(edge.target)}`,
    );
  }
  const labeledSource = (maximum) =>
    lines
      .map((line) => {
        const match = line.match(/^\s+(n\d+)\["Source item"\]$/u);
        if (!match) return line;
        const original = labelByMermaid.get(match[1]);
        const characters = Array.from(original);
        const label =
          characters.length > maximum
            ? `${characters.slice(0, Math.max(1, maximum - 3)).join("")}...`
            : original;
        const escaped = Array.from(label)
          .map((char) =>
            /[\p{L}\p{N} /_.:-]/u.test(char)
              ? char
              : `#${char.codePointAt(0)};`,
          )
          .join("");
        return `  ${match[1]}["${escaped}"]`;
      })
      .join("\n");
  return {
    source: lines.join("\n"),
    nodes: visible,
    idByMermaid: new Map(
      [...ids].map(([sourceId, diagramId]) => [diagramId, sourceId]),
    ),
    labelByMermaid,
    exportSource: labeledSource(180),
    renderSource: labeledSource(26),
    omittedNodes: Math.max(0, nodes.length - visible.length),
    omittedEdges: Math.max(0, edges.length - included.length),
  };
}

function localMermaidConfig() {
  const config = buildMermaidConfig({
    isDark: true,
    backgroundColor: "#12151c",
  });
  config.securityLevel = "strict";
  config.htmlLabels = false;
  config.themeVariables = {
    ...config.themeVariables,
    background: "#12151c",
    primaryColor: "#1e1e1e",
    primaryBorderColor: "#4ade80",
    primaryTextColor: "#e8eaf0",
    lineColor: "#4ade80",
    secondaryColor: "#262c37",
    tertiaryColor: "#303640",
  };
  return config;
}

function updateNodeAccess(
  svg,
  idByMermaid,
  labelByMermaid,
  selectedId,
  onSelectNode,
  { explainer, nodes, allNodes, edges, allEdges } = {},
) {
  const visibleMap = new Map((nodes || []).map((item) => [item.id, item]));
  const contextNodes =
    Array.isArray(allNodes) && allNodes.length ? allNodes : nodes || [];
  const contextEdges =
    Array.isArray(allEdges) && allEdges.length ? allEdges : edges || [];
  const contextMap = new Map(contextNodes.map((item) => [item.id, item]));
  for (const node of svg.querySelectorAll("g.node[id]")) {
    const match = node.id.match(/(?:^|-)flowchart-(n\d+)-/u);
    const sourceId = match && idByMermaid.get(match[1]);
    if (!sourceId) continue;
    const label = labelByMermaid.get(match[1]) || "source node";
    const data = { sourceId };
    node.setAttribute("tabindex", "0");
    node.setAttribute("role", "button");
    node.setAttribute("aria-label", `Inspect ${label}`);
    node.setAttribute("aria-pressed", String(sourceId === selectedId));
    node.classList.toggle("pf-selected", sourceId === selectedId);
    node.addEventListener("click", (event) => {
      event.preventDefault();
      onSelectNode?.(data.sourceId);
    });
    node.addEventListener("keydown", (event) => {
      if (event.key !== "Enter" && event.key !== " ") return;
      event.preventDefault();
      onSelectNode?.(data.sourceId);
    });
    if (explainer) {
      explainer.bindTrigger(node, () => {
        const item = contextMap.get(sourceId) ||
          visibleMap.get(sourceId) || {
            id: sourceId,
            label,
            kind: "file",
          };
        return summarizeSourceNode(item, {
          nodes: contextNodes,
          edges: contextEdges,
        });
      });
    }
  }
}

export async function mountSourceMapViewer(container, options) {
  let disposed = false;
  let renderRevision = 0;
  let viewport = null;
  let renderedIdByMermaid = new Map();
  let lastSource = "";
  let exportableSvg = null;
  const explainer = createFloatingExplainer();
  const root = el("div", { class: "gd" });
  const header = el("header", { class: "gd-bar" });
  const title = el("div", { class: "gd-title" });
  title.append(el("strong", {}, options.repository));
  const statusText =
    options.status === "draft"
      ? "MERMAID DRAFT · NO SOURCE PROOF"
      : options.status === "stale"
        ? "SOURCE CHANGED"
        : options.status === "partial"
          ? "PARTIAL SOURCE MAP"
          : "STATIC SOURCE MAP";
  const statusTag = el(
    "span",
    {
      class: `gd-status-tag${options.status === "ready" ? "" : " is-warning"}`,
    },
    statusText,
  );
  title.append(statusTag);

  const actions = el("div", { class: "gd-actions" });
  const stage = el("div", {
    class: "gd-stage",
    tabindex: "0",
    role: "region",
    "aria-label": `Static source diagram for ${options.repository}`,
  });
  const canvas = el("div", { class: "gd-canvas" });
  stage.append(canvas);
  const hideExplainer = () => explainer.hide();
  stage.addEventListener("pointerdown", hideExplainer);
  stage.addEventListener("wheel", hideExplainer, { passive: true });
  const hint = el(
    "p",
    { class: "gd-hint", role: "status", "aria-live": "polite" },
    "Drag to move · Ctrl/Cmd-scroll to zoom · hover or focus a node for a plain-English summary.",
  );
  hint.id = "anisguard-source-map-hint";
  stage.setAttribute("aria-describedby", hint.id);

  const fit = () => viewport?.fit("whole");
  const zoomIn = () => viewport?.step(1);
  const zoomOut = () => viewport?.step(-1);
  const syncExpand = () => {
    const expanded =
      document.fullscreenElement === root ||
      root.classList.contains("gd-fullscreen-fallback");
    expand.textContent = expanded ? "Exit" : "Expand";
    expand.title = expanded
      ? "Close the full-screen diagram"
      : "Open the diagram full screen";
    expand.setAttribute("aria-label", expand.title);
    expand.setAttribute("aria-pressed", String(expanded));
  };
  const expand = el(
    "button",
    {
      type: "button",
      class: "gd-button gd-expand",
      title: "Open the diagram full screen",
      "aria-label": "Open the diagram full screen",
      "aria-pressed": "false",
    },
    "Expand",
  );
  const onFullscreenChange = () => syncExpand();
  document.addEventListener("fullscreenchange", onFullscreenChange);
  expand.addEventListener("click", async () => {
    if (document.fullscreenElement === root) {
      await document.exitFullscreen().catch(() => {});
      syncExpand();
      return;
    }
    if (root.classList.contains("gd-fullscreen-fallback")) {
      root.classList.remove("gd-fullscreen-fallback");
      syncExpand();
      return;
    }
    try {
      await root.requestFullscreen();
    } catch {
      root.classList.add("gd-fullscreen-fallback");
    }
    syncExpand();
  });
  const back = el(
    "button",
    {
      type: "button",
      class: "gd-button gd-primary",
      title: "Return to the source graph",
    },
    "Source graph",
  );
  back.addEventListener("click", () => options.onBack?.());
  back.hidden = typeof options.onBack !== "function";
  for (const [text, label, action] of [
    ["−", "Zoom out", zoomOut],
    ["Fit", "Show the whole diagram", fit],
    ["Read", "Show readable diagram labels", () => viewport?.fit("readable")],
    ["+", "Zoom in", zoomIn],
  ]) {
    const button = el(
      "button",
      {
        type: "button",
        class: "gd-button",
        title: label,
        "aria-label": label,
      },
      text,
    );
    button.addEventListener("click", action);
    actions.append(button);
  }
  actions.append(expand, back);
  header.append(title, actions);
  root.append(header, stage, hint);
  container.replaceChildren(root);

  const draw = async () => {
    const revision = ++renderRevision;
    explainer.hide();
    viewport?.destroy();
    viewport = null;
    exportableSvg = null;
    canvas.replaceChildren();
    const result = buildDiagram(
      options.nodes,
      options.edges,
      options.selectedId,
    );
    const draft = typeof options.mermaidSource === "string";
    lastSource = draft ? options.mermaidSource : result.exportSource;
    if (!draft && !result.nodes.length) {
      canvas.append(
        el(
          "p",
          { class: "gd-message" },
          "No bounded source nodes are available in this view.",
        ),
      );
      return;
    }
    const cacheKey = !draft
      ? JSON.stringify([
          options.repository || "",
          options.snapshotId ||
            snapshotIdentity({
              status: options.status,
              nodes: options.nodes,
              edges: options.edges,
            }),
          result.renderSource,
        ])
      : "";
    const cachedSvg = cacheKey ? DIAGRAM_SVG_CACHE.get(cacheKey) : null;
    if (cachedSvg) {
      canvas.innerHTML = DOMPurify.sanitize(cachedSvg, {
        ...MERMAID_SVG_SANITIZE_OPTIONS,
        FORBID_TAGS: ["script", "foreignObject", "image", "a"],
      });
      enforceSafeMermaidLinks(canvas);
      const renderedSvg = canvas.querySelector("svg");
      if (renderedSvg)
        updateNodeAccess(
          renderedSvg,
          result.idByMermaid,
          result.labelByMermaid,
          options.selectedId,
          options.onSelectNode,
          {
            explainer,
            nodes: options.nodes,
            allNodes: options.allNodes,
            edges: options.edges,
            allEdges: options.allEdges,
          },
        );
      renderedIdByMermaid = result.idByMermaid;
      exportableSvg = renderedSvg?.outerHTML || null;
    } else {
      const theme = localMermaidConfig();
      mermaid.initialize(theme);
      const target = createHiddenRenderTarget(Math.max(root.clientWidth, 640));
      try {
        if (
          draft &&
          (options.mermaidSource.length > 24000 ||
            /^\s*---/u.test(options.mermaidSource) ||
            /(?:https?|data|file|javascript|blob):|url\s*\(|@\s*\{|\bimg\s*:|!\[|<\s*(?:img|image|iframe|object|embed|script|link|style)\b|\\[0-9a-f]/iu.test(
              options.mermaidSource,
            ))
        )
          throw new Error(
            "Use local Mermaid text up to 24,000 characters without front matter, URLs or external images. Node metadata (@{…}) is unavailable in local drafts.",
          );
        const { svg } = await withDomNodesSerializingSafely(() =>
          mermaid.render(
            `anisguard-source-${revision}`,
            sanitizeMermaidSourceForRender(
              draft ? options.mermaidSource : result.renderSource,
            ),
            target,
          ),
        );
        if (disposed || revision !== renderRevision) return;
        const sanitized = DOMPurify.sanitize(svg, {
          ...MERMAID_SVG_SANITIZE_OPTIONS,
          FORBID_TAGS: ["script", "foreignObject", "image", "a"],
        });
        canvas.innerHTML = sanitized;
        enforceSafeMermaidLinks(canvas);
        const renderedSvg = canvas.querySelector("svg");
        if (renderedSvg && !draft) {
          if (cacheKey) setCachedDiagramSvg(cacheKey, sanitized);
          updateNodeAccess(
            renderedSvg,
            result.idByMermaid,
            result.labelByMermaid,
            options.selectedId,
            options.onSelectNode,
            {
              explainer,
              nodes: options.nodes,
              allNodes: options.allNodes,
              edges: options.edges,
              allEdges: options.allEdges,
            },
          );
        }
        renderedIdByMermaid = result.idByMermaid;
        exportableSvg = renderedSvg?.outerHTML || null;
      } catch (error) {
        if (disposed || revision !== renderRevision) return;
        canvas.append(
          el(
            "p",
            { class: "gd-message", role: "status" },
            draft
              ? `Mermaid could not render this draft: ${String(error.message).slice(0, 240)}`
              : "The source diagram could not be drawn. The original graph and source list remain available.",
          ),
        );
        return;
      } finally {
        target.remove();
      }
    }
    viewport?.destroy();
    viewport = createViewport(stage, canvas);
    viewport.setTouchPanning(true);
    viewport.fit(options.initialFit === "readable" ? "readable" : "whole");
    hint.textContent = draft
      ? "Edited Mermaid diagram · not verified source evidence. Drag to move · Ctrl/Cmd-scroll to zoom."
      : "Drag to move · Ctrl/Cmd-scroll to zoom · hover or focus a node for a plain-English summary.";
    if (!draft && (result.omittedNodes || result.omittedEdges)) {
      hint.textContent = `Showing ${result.nodes.length} nodes and ${Math.min(options.edges.length, MAX_VIEW_EDGES)} links in this diagram; ${result.omittedNodes} nodes and ${result.omittedEdges} links omitted. Use the full source graph and list for everything else.`;
    }
  };

  await draw();
  const updateSelection = (id) => {
    for (const node of canvas.querySelectorAll("g.node[id]")) {
      const match = node.id.match(/(?:^|-)flowchart-(n\d+)-/u);
      const sourceId = match && renderedIdByMermaid.get(match[1]);
      if (!sourceId) continue;
      const selected = sourceId === id;
      node.classList.toggle("pf-selected", selected);
      node.setAttribute("aria-pressed", String(selected));
    }
    options.selectedId = id;
  };
  return {
    update(next) {
      const redraw =
        next.nodes !== undefined ||
        next.edges !== undefined ||
        next.repository !== undefined ||
        Object.hasOwn(next, "mermaidSource");
      options = { ...options, ...next };
      if (next.selectedId !== undefined) updateSelection(next.selectedId);
      if (next.status !== undefined) {
        statusTag.textContent =
          next.status === "draft"
            ? "MERMAID DRAFT · NO SOURCE PROOF"
            : next.status === "stale"
              ? "SOURCE CHANGED"
              : next.status === "partial"
                ? "PARTIAL SOURCE MAP"
                : "STATIC SOURCE MAP";
        statusTag.classList.toggle("is-warning", next.status !== "ready");
      }
      if (redraw) return draw();
      return Promise.resolve();
    },
    getSource() {
      return lastSource;
    },
    isRendered() {
      return exportableSvg !== null;
    },
    exportSVG() {
      return exportableSvg
        ? new window.Blob([exportableSvg], { type: "image/svg+xml" })
        : null;
    },
    destroy() {
      disposed = true;
      renderRevision += 1;
      explainer.destroy();
      stage.removeEventListener("pointerdown", hideExplainer);
      stage.removeEventListener("wheel", hideExplainer);
      document.removeEventListener("fullscreenchange", onFullscreenChange);
      viewport?.destroy();
      viewport = null;
      renderedIdByMermaid.clear();
      root.remove();
    },
  };
}

window.AnisGuardGitDiagramView = { mountSourceMapViewer, mountSourceSpatial };
window.AnisGuardSourceMap = createSourceMapTool({
  mountViewer: mountSourceMapViewer,
  buildDiagram,
});
