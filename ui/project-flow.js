/*
 * On-demand Source Lens Flow Map workbench.
 * Reuses vendored upstream @xyflow/system + @xyflow/react Controls, Panel,
 * Background, and DevTools NodeInspector structural patterns (MIT, commit
 * 654ba5a5e04f3404bc4db2eee88bfa15866d203d) paired with Cytoscape.js (MIT,
 * commit e394aa858b0699a67be8f9ab426823ae1aae7813) and AnisGuard's hardware
 * console theme.
 */
(function () {
  "use strict";

  const MAX_NODES = 180;
  const MAX_EDGES = 600;
  const KINDS = ["imports", "calls", "http", "references"];
  const SVG_NS = "http://www.w3.org/2000/svg";

  // Verbatim SVG viewBox and paths from @xyflow/react Controls/Icons/*.tsx (MIT)
  const XYFLOW_ICONS = {
    plus: {
      viewBox: "0 0 32 32",
      d: "M32 18.133H18.133V32h-4.266V18.133H0v-4.266h13.867V0h4.266v13.867H32z",
    },
    minus: {
      viewBox: "0 0 32 5",
      d: "M0 0h32v4.2H0z",
    },
    fitView: {
      viewBox: "0 0 32 30",
      d: "M3.692 4.63c0-.53.4-.938.939-.938h5.215V0H4.708C2.13 0 0 2.054 0 4.63v5.216h3.692V4.631zM27.354 0h-5.2v3.692h5.17c.53 0 .984.4.984.939v5.215H32V4.631A4.624 4.624 0 0027.354 0zm.954 24.83c0 .532-.4.94-.939.94h-5.215v3.768h5.215c2.577 0 4.631-2.13 4.631-4.707v-5.139h-3.692v5.139zm-23.677.94c-.531 0-.939-.4-.939-.94v-5.138H0v5.139c0 2.577 2.13 4.707 4.708 4.707h5.138V25.77H4.631z",
    },
    lock: {
      viewBox: "0 0 25 32",
      d: "M21.333 10.667H19.81V7.619C19.81 3.429 16.38 0 12.19 0 8 0 4.571 3.429 4.571 7.619v3.048H3.048A3.056 3.056 0 000 13.714v15.238A3.056 3.056 0 003.048 32h18.285a3.056 3.056 0 003.048-3.048V13.714a3.056 3.056 0 00-3.048-3.047zM12.19 24.533a3.056 3.056 0 01-3.047-3.047 3.056 3.056 0 013.047-3.048 3.056 3.056 0 013.048 3.048 3.056 3.056 0 01-3.048 3.047zm4.724-13.866H7.467V7.619c0-2.59 2.133-4.724 4.723-4.724 2.591 0 4.724 2.133 4.724 4.724v3.048z",
    },
    unlock: {
      viewBox: "0 0 25 32",
      d: "M21.333 10.667H19.81V7.619C19.81 3.429 16.38 0 12.19 0c-4.114 1.828-1.37 2.133.305 2.438 1.676.305 4.42 2.59 4.42 5.181v3.048H3.047A3.056 3.056 0 000 13.714v15.238A3.056 3.056 0 003.048 32h18.285a3.056 3.056 0 003.048-3.048V13.714a3.056 3.056 0 00-3.048-3.047zM12.19 24.533a3.056 3.056 0 01-3.047-3.047 3.056 3.056 0 013.047-3.048 3.056 3.056 0 013.048 3.048 3.056 3.056 0 01-3.048 3.047z",
    },
  };

  let generation = 0;
  let current = null;
  let libraryPromise = null;
  let sourceMapViewerPromise = null;
  let sourceMapViewerStylesPromise = null;

  function element(tag, className, text) {
    const item = document.createElement(tag);
    if (className) item.className = className;
    if (text !== undefined) item.textContent = String(text);
    return item;
  }

  function button(text, action, className) {
    const item = element("button", className || "pf-button", text);
    item.type = "button";
    item.addEventListener("click", action);
    return item;
  }

  function xyflowIcon(name) {
    const spec = XYFLOW_ICONS[name];
    const svg = document.createElementNS(SVG_NS, "svg");
    svg.setAttribute("xmlns", SVG_NS);
    svg.setAttribute("viewBox", spec.viewBox);
    svg.setAttribute("aria-hidden", "true");
    const path = document.createElementNS(SVG_NS, "path");
    path.setAttribute("d", spec.d);
    svg.appendChild(path);
    return svg;
  }

  function iconButton(label, iconName, action, extraClass) {
    const item = button(
      "",
      action,
      `pf-button xy-flow__controls-button ${extraClass || ""}`.trim(),
    );
    item.setAttribute("aria-label", label);
    item.title = label;
    item.appendChild(xyflowIcon(iconName));
    return item;
  }

  function active(state) {
    return current === state && state.generation === generation;
  }

  function unparsedNode(node) {
    return (
      node.kind === "file" &&
      (!node.sha256 || node.parsed === false || node.source_available === false)
    );
  }

  function stylesheet() {
    if (document.getElementById("anisguard-flow-style")) return;
    const link = element("link");
    link.id = "anisguard-flow-style";
    link.rel = "stylesheet";
    link.href = "/project-flow.css";
    document.head.appendChild(link);
  }

  function loadLibrary() {
    if (window.cytoscape) return Promise.resolve(window.cytoscape);
    if (!libraryPromise) {
      libraryPromise = new Promise((resolve, reject) => {
        const script = element("script");
        script.src = "/vendor/cytoscape/cytoscape.min.js";
        script.onload = () =>
          window.cytoscape
            ? resolve(window.cytoscape)
            : reject(new Error("The graph renderer did not load."));
        script.onerror = () => {
          script.remove();
          libraryPromise = null;
          reject(
            new Error(
              "The local graph renderer is unavailable. The source list still works.",
            ),
          );
        };
        document.head.appendChild(script);
      });
    }
    return libraryPromise;
  }

  function loadSourceMapViewer() {
    if (!sourceMapViewerStylesPromise) {
      sourceMapViewerStylesPromise = new Promise((resolve, reject) => {
        const existing = document.getElementById(
          "anisguard-source-map-viewer-style",
        );
        if (existing) {
          resolve();
          return;
        }
        const link = element("link");
        link.id = "anisguard-source-map-viewer-style";
        link.rel = "stylesheet";
        link.href = "/source-map-viewer.css";
        link.onload = () => resolve();
        link.onerror = () => {
          link.remove();
          sourceMapViewerStylesPromise = null;
          reject(new Error("The local diagram viewer styles are unavailable."));
        };
        document.head.appendChild(link);
      });
    }
    if (!sourceMapViewerPromise) {
      const loaded = window.AnisGuardGitDiagramView;
      sourceMapViewerPromise = loaded?.mountSourceMapViewer
        ? Promise.resolve(loaded)
        : new Promise((resolve, reject) => {
            const script = element("script");
            script.src = "/vendor/gitdiagram/source-map-viewer.js";
            script.onload = () => {
              const viewer = window.AnisGuardGitDiagramView;
              if (viewer?.mountSourceMapViewer) resolve(viewer);
              else {
                script.remove();
                sourceMapViewerPromise = null;
                reject(
                  new Error("The local diagram viewer did not initialize."),
                );
              }
            };
            script.onerror = () => {
              script.remove();
              sourceMapViewerPromise = null;
              reject(
                new Error("The local diagram viewer bundle is unavailable."),
              );
            };
            document.head.appendChild(script);
          });
    }
    return Promise.all([
      sourceMapViewerStylesPromise,
      sourceMapViewerPromise,
    ]).then(([, viewer]) => viewer);
  }

  function viewerOptions(state) {
    return {
      repository: state.repo,
      status: state.graph.status,
      nodes: state.visible,
      edges: state.visibleEdges,
      selectedId: state.selected,
      onSelectNode: (id) => {
        if (active(state) && state.index.has(id)) selectNode(state, id);
      },
      onBack: () => hideSourceMapViewer(state),
    };
  }

  function restoreGraphViewElements(state) {
    if (!state.graphViewHiddenStates) return;
    state.graphViewElements.forEach((item, index) => {
      item.hidden = state.graphViewHiddenStates?.[index] ?? false;
    });
    state.graphViewHiddenStates = null;
  }

  function hideSourceMapViewer(state, restoreFocus = true) {
    state.diagramLoadSequence += 1;
    state.spatialCleanup?.();
    state.spatialCleanup = null;
    state.spatialNodes = null;
    state.inspector.querySelector("[data-spatial-selection]")?.remove();
    state.spatialOpening = false;
    state.viewer?.destroy();
    state.viewer = null;
    state.diagramMode = false;
    state.diagramHost.hidden = true;
    state.diagramHost.replaceChildren();
    restoreGraphViewElements(state);
    state.diagramToggle.setAttribute("aria-pressed", "false");
    state.spatialToggle.setAttribute("aria-pressed", "false");
    if (active(state) && state.graph) drawGraph(state);
    if (active(state)) {
      state.diagramToggle.disabled = !state.graph;
      state.spatialToggle.disabled = !state.graph || state.refresh.disabled;
    }
    if (restoreFocus && state.diagramToggle.isConnected)
      state.diagramToggle.focus({ preventScroll: true });
  }

  async function showSourceMapViewer(state) {
    if (!active(state) || !state.graph) return;
    if (
      state.graph.repo_scope !== state.repo ||
      (state.graph.selection || ".") !== state.selection
    ) {
      message(
        state,
        "Repository or source scope changed. Reload the source map before opening its diagram.",
        true,
      );
      return;
    }
    const loadSequence = ++state.diagramLoadSequence;
    state.diagramToggle.disabled = true;
    try {
      const viewerAPI = await loadSourceMapViewer();
      if (!active(state) || state.diagramLoadSequence !== loadSequence) return;
      state.diagramMode = true;
      state.diagramToggle.setAttribute("aria-pressed", "true");
      state.graphViewHiddenStates = state.graphViewElements.map(
        (item) => item.hidden,
      );
      for (const item of state.graphViewElements) item.hidden = true;
      state.diagramHost.hidden = false;
      const initialOptions = viewerOptions(state);
      const viewer = await viewerAPI.mountSourceMapViewer(
        state.diagramHost,
        initialOptions,
      );
      if (
        !active(state) ||
        !state.diagramMode ||
        state.diagramLoadSequence !== loadSequence
      ) {
        viewer.destroy();
        return;
      }
      state.viewer = viewer;
      const currentOptions = viewerOptions(state);
      if (
        currentOptions.nodes !== initialOptions.nodes ||
        currentOptions.edges !== initialOptions.edges ||
        currentOptions.status !== initialOptions.status ||
        currentOptions.selectedId !== initialOptions.selectedId
      ) {
        state.viewer.update(currentOptions);
      }
    } catch (error) {
      if (!active(state) || state.diagramLoadSequence !== loadSequence) return;
      state.diagramMode = false;
      state.diagramHost.hidden = true;
      state.viewer?.destroy();
      state.viewer = null;
      state.diagramHost.replaceChildren();
      restoreGraphViewElements(state);
      state.diagramToggle.setAttribute("aria-pressed", "false");
      message(
        state,
        `Diagram view unavailable: ${error.message} The existing source graph and list are still available.`,
        true,
      );
      state.cy?.resize();
    } finally {
      if (active(state)) state.diagramToggle.disabled = false;
    }
  }

  async function showSpatialClusters(state) {
    if (!active(state) || !state.graph || state.refresh.disabled) return;
    const loadSequence = ++state.diagramLoadSequence;
    state.spatialOpening = true;
    state.spatialToggle.disabled = true;
    try {
      const viewerAPI = await loadSourceMapViewer();
      if (!active(state) || state.diagramLoadSequence !== loadSequence) return;
      state.spatialNodes = state.visible;
      state.graphViewHiddenStates = state.graphViewElements.map(
        (item) => item.hidden,
      );
      for (const item of state.graphViewElements) item.hidden = true;
      state.diagramHost.hidden = false;
      state.spatialToggle.setAttribute("aria-pressed", "true");
      state.spatialCleanup = viewerAPI.mountSourceSpatial(state.diagramHost, {
        graph: state.graph,
        visible: state.spatialNodes,
        run: true,
        loadRenderer: loadLibrary,
        onSelect: (id, placement) => selectNode(state, id, placement),
        onClear: () =>
          state.inspector.querySelector("[data-spatial-selection]")?.remove(),
        onAnalyze: () => selectSourceScope(state, state.selection, true),
        onBack: () => {
          hideSourceMapViewer(state, false);
          state.spatialToggle.focus({ preventScroll: true });
        },
      });
      state.diagramHost.querySelector("button")?.focus();
    } catch (error) {
      if (!active(state) || state.diagramLoadSequence !== loadSequence) return;
      hideSourceMapViewer(state, false);
      message(state, `Spatial clustering unavailable. ${error.message}`, true);
    } finally {
      if (active(state) && state.diagramLoadSequence === loadSequence) {
        state.spatialOpening = false;
        state.spatialToggle.disabled = false;
      }
    }
  }

  function close() {
    const state = current;
    if (!state) return;
    current = null;
    generation += 1;
    state.request?.abort();
    state.sourceRequest?.abort();
    state.spatialCleanup?.();
    state.cy?.destroy();
    state.viewer?.destroy();
    state.viewer = null;
    document.removeEventListener("keydown", state.keyboard);
    state.overlay.remove();
    document.body.style.overflow = state.previousOverflow;
    if (state.previousFocus?.isConnected) {
      state.previousFocus.focus({ preventScroll: true });
    }
    if (typeof state.savedScrollY === "number") {
      window.scrollTo(state.savedScrollX || 0, state.savedScrollY);
    }
  }

  function message(state, text, error) {
    state.status.textContent = text;
    state.status.classList.toggle("pf-error", Boolean(error));
  }

  function applyScrollKey(container, key) {
    if (!container) return false;
    const maxScroll = Math.max(
      0,
      container.scrollHeight - container.clientHeight,
    );
    if (maxScroll <= 0) return false;
    const pageStep = Math.max(120, Math.floor(container.clientHeight * 0.85));
    const lineStep = 56;
    if (key === "ArrowDown") {
      container.scrollTop = Math.min(maxScroll, container.scrollTop + lineStep);
      return true;
    }
    if (key === "ArrowUp") {
      container.scrollTop = Math.max(0, container.scrollTop - lineStep);
      return true;
    }
    if (key === "PageDown") {
      container.scrollTop = Math.min(maxScroll, container.scrollTop + pageStep);
      return true;
    }
    if (key === "PageUp") {
      container.scrollTop = Math.max(0, container.scrollTop - pageStep);
      return true;
    }
    if (key === "End") {
      container.scrollTop = maxScroll;
      return true;
    }
    if (key === "Home") {
      container.scrollTop = 0;
      return true;
    }
    return false;
  }

  function resolveScrollTarget(state, activeEl) {
    if (activeEl && state.dialog.contains(activeEl)) {
      const spatial = activeEl.closest(".ag-source-spatial");
      if (spatial && spatial.scrollHeight > spatial.clientHeight)
        return spatial;
      const code = activeEl.closest(".pf-code, .pf-analysis-data");
      if (code && code.scrollHeight > code.clientHeight) return code;
      const inspector = activeEl.closest(".pf-inspector");
      if (
        inspector &&
        inspector.scrollHeight > inspector.clientHeight &&
        (activeEl === inspector || !activeEl.matches("input, select"))
      ) {
        return inspector;
      }
      const list = activeEl.closest(".pf-node-list, .pf-list-panel");
      if (
        list &&
        state.list.scrollHeight > state.list.clientHeight &&
        (activeEl === state.list || !activeEl.matches("input, select"))
      ) {
        return state.list;
      }
    }
    return state.dialog;
  }

  function buildShell(state) {
    const overlay = element("div", "pf-overlay");
    overlay.id = "project-flow-overlay";
    const dialog = element("section", "pf-dialog xy-flow dark");
    dialog.setAttribute("role", "dialog");
    dialog.setAttribute("aria-modal", "true");
    dialog.setAttribute("aria-labelledby", "pf-title");
    dialog.tabIndex = 0;

    // Sticky top hardware deck so Header, Close, Back, and Breadcrumbs remain reachable at all scroll positions
    const topDeck = element("div", "pf-top-deck");
    const header = element("header", "pf-header");
    const heading = element("div", "pf-heading");
    heading.append(element("div", "pf-eyebrow", "SOURCE LENS / PROJECT FLOW"));
    const title = element("h2", "", "See how your project connects");
    title.id = "pf-title";
    heading.append(title);
    const scope = element("div", "pf-scope", state.repo);
    scope.title = state.repo;
    heading.append(scope);
    const actions = element("div", "pf-header-actions");
    state.refresh = button(
      "Analyse source",
      () => selectSourceScope(state, state.scopeInput.value, true),
      "pf-button pf-primary",
    );
    state.json = button("Export JSON", () => exportJSON(state));
    state.slice = button("Export Slice", () => exportSliceJSON(state));
    state.mermaid = button("Export Mermaid", () => exportMermaid(state));
    state.png = button("Export PNG", () => exportPNG(state));
    state.json.title =
      "Export the complete source snapshot, including evidence and analysis limits.";
    state.slice.title =
      "Export only the selected module and its connected dependencies as JSON.";
    state.mermaid.title =
      "Export the current visible graph as a Mermaid flowchart (.mmd) for GitHub and docs.";
    state.png.title = "Export the current bounded graph view as a PNG image.";
    state.json.disabled = true;
    state.slice.disabled = true;
    state.mermaid.disabled = true;
    state.png.disabled = true;
    const closeButton = button("Close", close, "pf-button pf-close");
    closeButton.setAttribute("aria-label", "Close Flow Map");
    actions.append(
      state.refresh,
      state.json,
      state.slice,
      state.mermaid,
      state.png,
      closeButton,
    );
    header.append(heading, actions);

    const nav = element("nav", "pf-navigation");
    nav.setAttribute("aria-label", "Graph location");
    const navMain = element("div", "pf-nav-main");
    state.back = button("← Back", () => goBack(state));
    state.forward = button("Forward →", () => goForward(state));
    state.back.title = "Go back to the previous explored module (Alt+Left)";
    state.forward.title = "Go forward to the next explored module (Alt+Right)";
    state.forward.disabled = true;
    state.breadcrumb = element("div", "pf-breadcrumb");
    navMain.append(state.back, state.forward, state.breadcrumb);
    nav.append(navMain);
    topDeck.append(header, nav);

    const identity = element("div", "pf-identity");
    identity.append(
      element("span", "pf-static-badge", "STATIC SOURCE ANALYSIS"),
    );
    state.identity = element("span", "pf-build", "No analysis loaded");
    identity.append(
      state.identity,
      element("span", "pf-runtime", "Runtime behaviour has not been verified"),
    );

    const toolbar = element("div", "pf-toolbar");
    const sourceScope = element("div", "pf-source-scope");
    const scopeLabel = element("label", "pf-source-scope-label");
    scopeLabel.append(element("span", "", "Source scope"));
    state.scopeInput = element("input", "pf-scope-input");
    state.scopeInput.type = "text";
    state.scopeInput.value = ".";
    state.scopeInput.placeholder = "Folder or file";
    state.scopeInput.title =
      "Folder or file relative to this project. A dot selects all source.";
    state.scopeInput.addEventListener("keydown", (event) => {
      if (event.key === "Enter") {
        event.preventDefault();
        selectSourceScope(state, state.scopeInput.value, false);
      }
    });
    scopeLabel.append(state.scopeInput);
    sourceScope.append(
      scopeLabel,
      button("Load scope", () =>
        selectSourceScope(state, state.scopeInput.value, false),
      ),
      button("All source", () => selectSourceScope(state, ".", false)),
      element("span", "pf-muted", "Folder or file · '.' covers all source"),
    );
    const searchLabel = element("label", "pf-search-label");
    searchLabel.append(
      element("span", "pf-sr-only", "Search source names or paths"),
    );
    state.search = element("input", "pf-search");
    state.search.type = "search";
    state.search.placeholder = "Find a module, file or function…";
    state.search.addEventListener("input", () => renderView(state));
    searchLabel.append(state.search);
    const relations = element("fieldset", "pf-relations");
    relations.append(element("legend", "pf-sr-only", "Show relations"));
    for (const kind of KINDS) {
      const label = element("label", "pf-filter");
      const input = element("input");
      input.type = "checkbox";
      input.checked = true;
      input.value = kind;
      input.addEventListener("change", () => {
        if (input.checked) state.kinds.add(kind);
        else state.kinds.delete(kind);
        renderView(state);
      });
      label.append(
        input,
        element(
          "span",
          "",
          kind === "http" ? "HTTP" : kind[0].toUpperCase() + kind.slice(1),
        ),
      );
      relations.append(label);
    }
    const candidates = element("label", "pf-filter pf-candidate-filter");
    const candidateInput = element("input");
    candidateInput.type = "checkbox";
    candidateInput.checked = true;
    candidateInput.addEventListener("change", () => {
      state.candidates = candidateInput.checked;
      renderView(state);
    });
    candidates.append(candidateInput, element("span", "", "Candidates"));
    toolbar.append(sourceScope, searchLabel, relations, candidates);

    state.status = element("div", "pf-status", "Loading the saved source map…");
    state.status.setAttribute("role", "status");
    state.status.setAttribute("aria-live", "polite");

    const workspace = element("div", "pf-workspace");
    const listPanel = element("aside", "pf-list-panel");
    const listHead = element("div", "pf-panel-heading");
    listHead.append(
      element("h3", "", "Explore source"),
      element("span", "pf-muted", "Keyboard list"),
    );
    state.list = element("div", "pf-node-list");
    state.list.setAttribute("aria-label", "Visible source nodes");
    state.list.tabIndex = 0;
    listPanel.append(listHead, state.list);

    // Center graph stage using upstream @xyflow/system + @xyflow/react Panel, Background & Controls
    const graphPanel = element("div", "pf-graph-panel");
    const backdrop = element("div", "pf-graph-backdrop xy-flow__background");
    const graphTools = element(
      "div",
      "pf-graph-tools xy-flow__panel top left react-flow__devtools",
    );
    state.trace = button("Trace neighbours", () => {
      state.tracing = !state.tracing;
      state.trace.setAttribute("aria-pressed", String(state.tracing));
      highlight(state);
    });
    state.trace.setAttribute("aria-pressed", "false");
    const directionLabel = element("label", "pf-direction");
    directionLabel.append(element("span", "pf-sr-only", "Trace direction"));
    state.direction = element("select");
    state.direction.setAttribute("aria-label", "Trace direction");
    for (const [value, label] of [
      ["both", "Both directions"],
      ["outgoing", "Outgoing →"],
      ["incoming", "← Incoming"],
    ]) {
      const option = element("option", "", label);
      option.value = value;
      state.direction.append(option);
    }
    state.direction.addEventListener("change", () => highlight(state));
    directionLabel.append(state.direction);
    graphTools.append(state.trace, directionLabel);
    state.diagramToggle = button(
      "Diagram view",
      () => showSourceMapViewer(state),
      "pf-button pf-view-toggle",
    );
    state.diagramToggle.disabled = true;
    state.diagramToggle.setAttribute("aria-pressed", "false");
    state.spatialToggle = button(
      "Spatial Clusters (64-D)",
      () => showSpatialClusters(state),
      "pf-button pf-view-toggle",
    );
    state.spatialToggle.disabled = true;
    state.spatialToggle.setAttribute("aria-pressed", "false");
    graphTools.append(state.diagramToggle, state.spatialToggle);

    // Upstream @xyflow/react Controls component structure & verbatim SVG icons
    const xyControlsPanel = element("div", "xy-flow__panel top right");
    const xyControls = element("div", "xy-flow__controls");
    xyControls.setAttribute("aria-label", "Graph viewport controls");
    const zoomIn = iconButton(
      "Zoom in",
      "plus",
      () => zoom(state, 1.25),
      "xy-flow__controls-zoomin",
    );
    const zoomOut = iconButton(
      "Zoom out",
      "minus",
      () => zoom(state, 0.8),
      "xy-flow__controls-zoomout",
    );
    const fitBtn = iconButton(
      "Fit",
      "fitView",
      () => state.cy?.fit(undefined, 48),
      "xy-flow__controls-fitview",
    );
    state.wheelToggle = iconButton(
      "Toggle wheel zoom",
      "lock",
      () => {
        state.wheelZoom = !state.wheelZoom;
        state.wheelToggle.setAttribute("aria-pressed", String(state.wheelZoom));
        state.wheelToggle.classList.toggle("pf-is-unlocked", state.wheelZoom);
        state.wheelToggle.replaceChildren(
          xyflowIcon(state.wheelZoom ? "unlock" : "lock"),
        );
        state.wheelToggle.title = state.wheelZoom
          ? "Wheel zoom active on graph (click to scroll workbench)"
          : "Wheel scrolls workbench (click or hold Ctrl/Cmd to zoom graph)";
        state.cy?.userZoomingEnabled(Boolean(state.wheelZoom));
      },
      "xy-flow__controls-interactive",
    );
    state.wheelToggle.setAttribute("aria-pressed", "false");
    state.wheelToggle.title =
      "Wheel scrolls workbench (click or hold Ctrl/Cmd to zoom graph)";
    xyControls.append(zoomIn, zoomOut, fitBtn, state.wheelToggle);
    xyControlsPanel.append(xyControls);

    state.canvas = element("div", "pf-canvas");
    state.canvas.setAttribute("role", "img");
    state.canvas.setAttribute(
      "aria-label",
      "Source relation graph. Use the adjacent source list for keyboard access.",
    );
    // Cytoscape handles wheel zoom when unlocked. If its post-scroll lockout
    // ignores a wheel event without preventDefault(), keep the dialog from
    // scrolling out from under the cursor and apply the zoom step directly.
    // Keep Ctrl/Cmd zoom available when locked and send ordinary wheel gestures
    // to the scrollable dialog.
    state.canvas.addEventListener(
      "wheel",
      (event) => {
        if (state.wheelZoom) {
          if (!event.defaultPrevented && state.cy && event.deltaY !== 0) {
            event.preventDefault();
            zoom(state, event.deltaY < 0 ? 1.15 : 0.87);
          }
          return;
        }
        if (event.ctrlKey || event.metaKey) {
          if (!state.cy) return;
          event.preventDefault();
          zoom(state, event.deltaY < 0 ? 1.15 : 0.87);
          return;
        }
        if (dialog.scrollHeight > dialog.clientHeight) {
          dialog.scrollTop += event.deltaY;
          event.preventDefault();
        }
      },
      { passive: false },
    );

    state.canvasNotice = element(
      "div",
      "pf-canvas-notice",
      "Your map will appear here after analysis.",
    );
    state.canvasNotice.append(
      element(
        "small",
        "",
        "Follow source connections. Open a module to see its files.",
      ),
    );
    const legend = element("div", "pf-legend");
    legend.append(
      element("span", "pf-legend-static", "→ Static match"),
      element("span", "pf-legend-candidate", "⇢ Candidate"),
      element("span", "", "Arrow: source → target"),
      element(
        "span",
        "pf-muted",
        "Wheel scrolls workbench · Ctrl/Cmd + wheel zooms",
      ),
    );
    state.summary = element("div", "pf-summary", "No source graph loaded");
    state.diagramHost = element("div", "pf-diagram-viewer");
    state.diagramHost.hidden = true;
    state.graphViewElements = [
      graphTools,
      xyControlsPanel,
      state.canvas,
      state.canvasNotice,
      legend,
      state.summary,
    ];
    graphPanel.append(
      backdrop,
      graphTools,
      xyControlsPanel,
      state.canvas,
      state.canvasNotice,
      legend,
      state.summary,
      state.diagramHost,
    );

    state.inspector = element("aside", "pf-inspector");
    state.inspector.setAttribute("aria-label", "Source and relation details");
    state.inspector.tabIndex = 0;
    state.inspector.addEventListener(
      "wheel",
      (event) => {
        const inner =
          event.target instanceof window.Element
            ? event.target.closest(".pf-code, .pf-analysis-data")
            : null;
        if (inner && inner.scrollHeight > inner.clientHeight) {
          const atTop = event.deltaY < 0 && inner.scrollTop <= 0;
          const atBottom =
            event.deltaY > 0 &&
            inner.scrollTop + inner.clientHeight >= inner.scrollHeight - 1;
          if (!atTop && !atBottom) return;
        }
        if (state.inspector.scrollHeight > state.inspector.clientHeight) {
          state.inspector.scrollTop += event.deltaY;
          event.preventDefault();
        }
      },
      { passive: false },
    );
    if (state.sourceOnly) {
      title.textContent = "Read source";
      actions.replaceChildren(closeButton);
      nav.hidden = true;
      toolbar.hidden = true;
      workspace.classList.add("pf-source-only");
      workspace.append(state.inspector);
    } else {
      workspace.append(listPanel, graphPanel, state.inspector);
    }

    const provenance = element("footer", "pf-provenance-footer");
    provenance.append(
      element(
        "span",
        "",
        "Workbench UI: @xyflow/system + @xyflow/react Controls & DevTools NodeInspector (MIT) · Graph engine: Cytoscape.js (MIT)",
      ),
      element(
        "strong",
        "",
        "Scroll: Mouse wheel or ↑/↓/PgUp/PgDn/Home/End on dialog, source list, and inspector",
      ),
    );

    dialog.append(
      topDeck,
      identity,
      toolbar,
      state.status,
      workspace,
      provenance,
    );
    overlay.append(dialog);
    document.body.append(overlay);
    Object.assign(state, { overlay, dialog });

    state.keyboard = (event) => {
      if (event.key === "Escape") {
        event.preventDefault();
        close();
        return;
      }
      if (event.altKey && event.key === "ArrowLeft") {
        event.preventDefault();
        goBack(state);
        return;
      }
      if (event.altKey && event.key === "ArrowRight") {
        event.preventDefault();
        goForward(state);
        return;
      }
      if (
        ["ArrowDown", "ArrowUp", "PageDown", "PageUp", "Home", "End"].includes(
          event.key,
        )
      ) {
        const activeEl = document.activeElement;
        if (activeEl && activeEl.matches("input, select, textarea")) return;
        const target = resolveScrollTarget(state, activeEl);
        if (applyScrollKey(target, event.key)) {
          event.preventDefault();
          return;
        }
      }
      if (event.key === "Tab") {
        const items = [
          ...dialog.querySelectorAll(
            "button:not(:disabled), input, select, summary",
          ),
        ].filter((item) => item.getClientRects().length);
        const first = items[0];
        const last = items[items.length - 1];
        if (
          event.shiftKey &&
          (document.activeElement === first ||
            !dialog.contains(document.activeElement))
        ) {
          event.preventDefault();
          last?.focus();
        } else if (
          !event.shiftKey &&
          (document.activeElement === last ||
            !dialog.contains(document.activeElement))
        ) {
          event.preventDefault();
          first?.focus();
        }
      }
    };
    document.addEventListener("keydown", state.keyboard);
    dialog.scrollTop = 0;
    closeButton.focus();
    showOverview(state);
  }

  async function fetchGraph(state, analyze, regroup = false) {
    if (!active(state)) return;
    state.request?.abort();
    state.sourceRequest?.abort();
    if (state.spatialNodes || state.spatialOpening)
      hideSourceMapViewer(state, false);
    const viewSequence = state.diagramLoadSequence;
    let analysisApplied = false;
    state.sourceSequence += 1;
    const request = new window.AbortController();
    state.request = request;
    state.refresh.disabled = true;
    state.spatialToggle.disabled = true;
    message(
      state,
      regroup
        ? "Analysing source files. 64-D grouping will start when analysis finishes…"
        : analyze
          ? "Analysing source files. This does not run your program…"
          : "Loading the saved source map…",
    );
    try {
      const response = await fetch(
        analyze
          ? "/api/project-flow/analyze"
          : `/api/project-flow?dir=${encodeURIComponent(state.repo)}&selection=${encodeURIComponent(state.selection)}`,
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
          signal: request.signal,
        },
      );
      const packet = await response.json();
      if (!active(state) || state.request !== request) return;
      if (!response.ok)
        throw new Error(
          packet.error ||
            packet.message ||
            `Source analysis failed (${response.status}).`,
        );
      if (packet.repo_scope !== state.repo)
        throw new Error(
          "Repository mismatch. This response belongs to a different project and was refused.",
        );
      if ((packet.selection || ".") !== state.selection)
        throw new Error(
          "Source scope mismatch. This response belongs to a different folder or file and was refused.",
        );
      if (packet.status === "not_analyzed") {
        message(
          state,
          "No source map yet. Choose Analyse source to build one for this project.",
        );
        state.identity.textContent = `Source: ${state.selection} · Not analysed`;
        state.canvasNotice.hidden = false;
        state.canvasNotice.textContent =
          "No map for this source scope. Choose Analyse source.";
        return;
      }
      if (
        !["ready", "stale", "partial"].includes(packet.status) ||
        !Array.isArray(packet.nodes) ||
        !Array.isArray(packet.edges)
      ) {
        throw new Error(
          "The source map response is incomplete. Try analysing the project again.",
        );
      }
      state.graph = packet;
      state.index = new Map(packet.nodes.map((node) => [node.id, node]));
      state.children = new Map();
      for (const node of packet.nodes) {
        const parent = node.parent || null;
        if (!state.children.has(parent)) state.children.set(parent, []);
        state.children.get(parent).push(node);
      }
      state.parent = null;
      state.selected = null;
      state.search.value = "";
      state.refresh.textContent = "Refresh analysis";
      state.diagramToggle.disabled = false;
      state.json.disabled = false;
      const stamp = packet.generated_at ? new Date(packet.generated_at) : null;
      const date =
        stamp && !Number.isNaN(stamp.getTime())
          ? stamp.toLocaleString()
          : "time unavailable";
      const condition =
        packet.status === "stale"
          ? "SOURCE CHANGED · "
          : packet.status === "partial"
            ? "PARTIAL MAP · "
            : "";
      state.identity.textContent = `${condition}Source: ${state.selection} · Built ${date} · ${String(packet.graph_id || "identity unavailable").slice(0, 16)}`;
      state.identity.title = `Source identity: ${packet.graph_id || "unavailable"}. Refresh analysis after editing source.`;
      message(
        state,
        packet.status === "stale"
          ? "Source changed since this snapshot. Choose Refresh analysis to rebuild the connections. The old snapshot is shown below."
          : packet.status === "partial"
            ? "Partial source map. Review Coverage and limits for omitted files and unresolved connections. Refresh after editing source."
            : "Saved source snapshot. Refresh analysis after editing files. Select a node, then open it to look inside.",
      );
      renderView(state);
      showOverview(state);
      analysisApplied = analyze;
      if (state.cytoscape) return;
      try {
        const cytoscape = await loadLibrary();
        if (!active(state) || state.request !== request) return;
        state.cytoscape = cytoscape;
        drawGraph(state);
      } catch (error) {
        if (active(state)) {
          state.canvasNotice.hidden = false;
          state.canvasNotice.textContent = error.message;
        }
      }
    } catch (error) {
      if (
        active(state) &&
        error.name !== "AbortError" &&
        state.request === request
      ) {
        message(state, error.message, true);
        if (!state.graph) {
          state.canvasNotice.hidden = false;
          state.canvasNotice.textContent =
            "Source map unavailable for this scope.";
        }
      }
    } finally {
      if (active(state) && state.request === request) {
        state.refresh.disabled = false;
        state.spatialToggle.disabled = !state.graph;
        if (
          regroup &&
          analysisApplied &&
          state.diagramLoadSequence === viewSequence
        )
          await showSpatialClusters(state);
      }
    }
  }

  function selectSourceScope(state, value, analyze) {
    const regroup =
      analyze && Boolean(state.spatialNodes || state.spatialOpening);
    const raw = String(value || ".").trim();
    // Keep invalid absolute/parent paths intact so the server can reject them.
    const selection =
      raw.startsWith("/") || raw.split("/").includes("..")
        ? raw
        : raw
            .split("/")
            .filter((part) => part && part !== ".")
            .join("/") || ".";
    state.scopeInput.value = selection;
    if (selection !== state.selection) {
      state.selection = selection;
      state.graph = null;
      state.index.clear();
      state.children.clear();
      state.visible = [];
      state.visibleEdges = [];
      state.parent = null;
      state.selected = null;
      state.search.value = "";
      state.cy?.destroy();
      state.cy = null;
      hideSourceMapViewer(state, false);
      state.diagramToggle.disabled = true;
      state.list.replaceChildren();
      state.breadcrumb.replaceChildren();
      state.summary.textContent = "No source graph loaded for this scope";
      state.canvasNotice.hidden = false;
      state.canvasNotice.textContent = "Loading this source scope…";
      state.identity.textContent = `Source: ${selection} · Not analysed`;
      state.json.disabled = true;
      state.png.disabled = true;
      state.refresh.textContent = "Analyse source";
      showOverview(state);
    }
    return fetchGraph(state, analyze, regroup);
  }

  function pushNav(state) {
    if (!state.historyStack) state.historyStack = [];
    if (!state.forwardStack) state.forwardStack = [];
    state.historyStack.push({
      parent: state.parent,
      selected: state.selected,
    });
    if (state.historyStack.length > 50) state.historyStack.shift();
    state.forwardStack = [];
    updateNavButtons(state);
  }

  function goBack(state) {
    if (state.historyStack && state.historyStack.length > 0) {
      if (!state.forwardStack) state.forwardStack = [];
      state.forwardStack.push({
        parent: state.parent,
        selected: state.selected,
      });
      const prev = state.historyStack.pop();
      navigate(state, prev.parent, { recordHistory: false });
      if (prev.selected) {
        selectNode(state, prev.selected);
      }
    } else if (state.parent) {
      navigate(state, state.index.get(state.parent)?.parent || null);
    }
    updateNavButtons(state);
  }

  function goForward(state) {
    if (state.forwardStack && state.forwardStack.length > 0) {
      if (!state.historyStack) state.historyStack = [];
      state.historyStack.push({
        parent: state.parent,
        selected: state.selected,
      });
      const next = state.forwardStack.pop();
      navigate(state, next.parent, { recordHistory: false });
      if (next.selected) {
        selectNode(state, next.selected);
      }
    }
    updateNavButtons(state);
  }

  function updateNavButtons(state) {
    if (state.back) {
      state.back.disabled =
        (!state.historyStack || state.historyStack.length === 0) &&
        !state.parent &&
        !state.search.value.trim();
    }
    if (state.forward) {
      state.forward.disabled =
        !state.forwardStack || state.forwardStack.length === 0;
    }
  }

  function navigate(state, parent, { recordHistory = true } = {}) {
    if (recordHistory && (state.parent !== parent || state.selected)) {
      pushNav(state);
    }
    state.parent = parent;
    state.selected = null;
    state.sourceRequest?.abort();
    state.sourceSequence += 1;
    state.search.value = "";
    renderView(state);
    showOverview(state);
    updateNavButtons(state);
  }

  function ancestry(state, node) {
    const result = [];
    const seen = new Set();
    while (node && !seen.has(node.id)) {
      seen.add(node.id);
      result.unshift(node);
      node = state.index.get(node.parent);
    }
    return result;
  }

  function renderBreadcrumb(state) {
    state.breadcrumb.replaceChildren(
      button("Project overview", () => navigate(state, null), "pf-crumb"),
    );
    for (const node of ancestry(state, state.index.get(state.parent))) {
      state.breadcrumb.append(
        element("span", "pf-muted", "/"),
        button(node.label, () => navigate(state, node.id), "pf-crumb"),
      );
    }
    if (state.search.value.trim())
      state.breadcrumb.append(element("span", "pf-muted", "/ Search results"));
    updateNavButtons(state);
  }

  function renderView(state) {
    if (!state.graph || !active(state)) return;
    const query = state.search.value.trim().toLocaleLowerCase();
    const candidates = query
      ? state.graph.nodes.filter((node) =>
          `${node.label} ${node.path || ""}`
            .toLocaleLowerCase()
            .includes(query),
        )
      : [...(state.children.get(state.parent) || [])];
    candidates.sort((a, b) => String(a.label).localeCompare(String(b.label)));
    state.visible = candidates.slice(0, MAX_NODES);
    const selected = state.index.get(state.selected);
    if (
      selected &&
      candidates.includes(selected) &&
      !state.visible.includes(selected)
    ) {
      state.visible[state.visible.length - 1] = selected;
    }
    state.visibleIDs = new Set(state.visible.map((node) => node.id));
    const representative = new Map();
    function visibleParent(id) {
      if (representative.has(id)) return representative.get(id);
      let node = state.index.get(id);
      const seen = new Set();
      while (node && !state.visibleIDs.has(node.id) && !seen.has(node.id)) {
        seen.add(node.id);
        node = state.index.get(node.parent);
      }
      const result = node && state.visibleIDs.has(node.id) ? node.id : null;
      representative.set(id, result);
      return result;
    }
    const groups = new Map();
    let internal = 0;
    let outside = 0;
    for (const edge of state.graph.edges) {
      if (
        !state.kinds.has(edge.kind) ||
        (!state.candidates && edge.confidence === "candidate")
      )
        continue;
      const source = visibleParent(edge.source);
      const target = visibleParent(edge.target);
      if (!source || !target) {
        outside += 1;
        continue;
      }
      if (source === target) {
        internal += 1;
        continue;
      }
      const key = JSON.stringify([source, target, edge.kind, edge.confidence]);
      if (!groups.has(key))
        groups.set(key, {
          source,
          target,
          kind: edge.kind,
          confidence: edge.confidence,
          backing: [],
        });
      groups.get(key).backing.push(edge);
    }
    const allGroups = [...groups.values()];
    let prioritized = allGroups;
    if (allGroups.length > MAX_EDGES) {
      const rankWeight = (edge) =>
        (edge.kind === "http" ? 1_000_000 : 0) +
        (edge.confidence === "static" ? 10_000 : 0) +
        (edge.backing?.length || 0);
      const ordered = [...allGroups].sort(
        (a, b) =>
          rankWeight(b) - rankWeight(a) ||
          a.source.localeCompare(b.source) ||
          a.target.localeCompare(b.target) ||
          a.kind.localeCompare(b.kind),
      );
      const chosen = [];
      const seen = new Set();
      const coveredNodes = new Set();
      for (const edge of ordered) {
        if (chosen.length >= MAX_EDGES) break;
        if (
          edge.kind === "http" ||
          !coveredNodes.has(edge.source) ||
          !coveredNodes.has(edge.target)
        ) {
          chosen.push(edge);
          seen.add(edge);
          coveredNodes.add(edge.source);
          coveredNodes.add(edge.target);
        }
      }
      for (const edge of ordered) {
        if (chosen.length >= MAX_EDGES) break;
        if (!seen.has(edge)) {
          chosen.push(edge);
          seen.add(edge);
        }
      }
      prioritized = chosen;
    }
    state.visibleEdges = prioritized.map((edge, index) => ({
      ...edge,
      id: `pf-edge-${index}`,
    }));
    renderBreadcrumb(state);
    state.list.replaceChildren();
    state.list.scrollTop = 0;
    if (!state.visible.length)
      state.list.append(
        element(
          "p",
          "pf-empty",
          query
            ? "No source names match this search."
            : "No deeper source nodes were extracted here.",
        ),
      );
    for (const node of state.visible) {
      const row = element("div", "pf-node-row");
      row.dataset.nodeId = node.id;
      const select = button(
        "",
        () => selectNode(state, node.id),
        "pf-node-select",
      );
      select.setAttribute("aria-label", `Select ${node.label}`);
      select.append(
        element("span", `pf-node-kind pf-kind-${node.kind}`, node.kind),
        element("strong", "", node.label),
      );
      if (unparsedNode(node))
        select.append(
          element("span", "pf-unparsed-label", "Unparsed inventory"),
        );
      if (node.path) select.append(element("small", "", node.path));
      const childCount = state.children.get(node.id)?.length || 0;
      if (childCount) {
        select.append(
          element(
            "small",
            "pf-muted",
            `${childCount} child ${node.kind === "module" ? "files" : "symbols"}`,
          ),
        );
      }
      row.append(select);
      if (childCount) {
        const openBtn = button(
          "↗",
          () => navigate(state, node.id),
          "pf-node-open",
        );
        openBtn.setAttribute("aria-label", `Open ${node.label}`);
        row.append(openBtn);
      }
      state.list.append(row);
    }
    const omitted = Math.max(0, candidates.length - state.visible.length);
    const hiddenEdges = Math.max(0, groups.size - state.visibleEdges.length);
    state.summary.textContent = `${state.visible.length} of ${candidates.length} ${query ? "matches" : "nodes"} · ${state.visibleEdges.length} visible links · ${internal} inside collapsed nodes · ${outside} outside this view`;
    if (omitted || hiddenEdges)
      state.summary.append(
        element(
          "strong",
          "pf-bound-warning",
          ` · ${omitted} nodes / ${hiddenEdges} links omitted. Narrow the search or open a module.`,
        ),
      );
    state.canvasNotice.hidden = Boolean(
      state.cytoscape && state.visible.length,
    );
    if (!state.visible.length)
      state.canvasNotice.textContent = query
        ? "No matching source nodes"
        : "No extracted children in this view";
    if (state.spatialNodes) {
      state.graphViewHiddenStates[
        state.graphViewElements.indexOf(state.canvasNotice)
      ] = state.canvasNotice.hidden;
      if (
        state.visible.length !== state.spatialNodes.length ||
        state.visible.some((item, index) => item !== state.spatialNodes[index])
      ) {
        hideSourceMapViewer(state, false);
        message(
          state,
          "Visible items changed. Choose Spatial Clusters to group this view.",
        );
      } else state.canvasNotice.hidden = true;
    } else if (state.diagramMode) {
      state.graphViewHiddenStates[
        state.graphViewElements.indexOf(state.canvasNotice)
      ] = state.canvasNotice.hidden;
      state.viewer?.update(viewerOptions(state));
    } else drawGraph(state);
    highlight(state);
  }

  function drawGraph(state) {
    if (!state.cytoscape || !state.graph || !active(state)) return;
    const useCompactGrid =
      state.visible.length > 0 &&
      (state.visible.every((node) => node.kind === "module") ||
        (state.visible.length <= 24 &&
          state.visibleEdges.length <= state.visible.length));
    const columns = useCompactGrid
      ? Math.min(
          Math.ceil(Math.sqrt(state.visible.length)),
          Math.max(1, Math.floor((state.canvas.clientWidth - 16) / 156)),
        )
      : Math.ceil(Math.sqrt(state.visible.length));
    state.cy?.destroy();
    state.cy = state.cytoscape({
      container: state.canvas,
      userZoomingEnabled: Boolean(state.wheelZoom),
      userPanningEnabled: true,
      boxSelectionEnabled: false,
      elements: [
        ...state.visible.map((node) => ({
          data: {
            id: node.id,
            label: node.label,
            kind: node.kind,
            unparsed: unparsedNode(node),
          },
        })),
        ...state.visibleEdges.map((edge) => ({
          data: {
            id: edge.id,
            source: edge.source,
            target: edge.target,
            kind: edge.kind,
            confidence: edge.confidence,
            label: `${edge.kind}${edge.backing.length > 1 ? ` ×${edge.backing.length}` : ""}`,
          },
        })),
      ],
      style: [
        {
          selector: "node",
          style: {
            "background-color": "#12151c",
            "border-color": "#38bdf8",
            "border-width": 1.5,
            shape: "round-rectangle",
            width: 152,
            height: 54,
            label: "data(label)",
            color: "#e2e8f0",
            "font-size": 11.5,
            "font-family": '"JetBrains Mono", "Plus Jakarta Sans", monospace',
            "text-valign": "center",
            "text-halign": "center",
            "text-wrap": "ellipsis",
            "text-max-width": 134,
            "overlay-opacity": 0,
          },
        },
        {
          selector: 'node[kind="module"]',
          style: {
            "background-color": "#151922",
            "border-color": "#4ade80",
            "border-width": 2,
            width: 152,
            height: 76,
            "font-size": 16,
            "font-weight": 700,
            "text-wrap": "wrap",
            "text-max-width": 132,
          },
        },
        {
          selector: 'node[kind="symbol"]',
          style: {
            "background-color": "#10131a",
            "border-color": "#f59e0b",
            width: 136,
            height: 46,
            "font-size": 11,
            "text-max-width": 118,
          },
        },
        {
          selector: "node[?unparsed]",
          style: {
            "background-color": "#16181f",
            "border-color": "#64748b",
            "border-style": "dashed",
          },
        },
        {
          selector: "edge",
          style: {
            width: 1.5,
            "line-color": "#4ade80",
            "target-arrow-color": "#4ade80",
            "target-arrow-shape": "triangle",
            "curve-style": "bezier",
            label: "data(label)",
            "font-size": 10,
            "font-family": '"JetBrains Mono", monospace',
            color: "#cbd5e1",
            "text-background-color": "#0d0f14",
            "text-background-opacity": 0.94,
            "text-background-padding": 3,
            "text-rotation": "autorotate",
            "arrow-scale": 0.8,
          },
        },
        {
          selector: 'edge[confidence="candidate"]',
          style: {
            "line-style": "dashed",
            "line-color": "#f59e0b",
            "target-arrow-color": "#f59e0b",
            color: "#fde68a",
          },
        },
        { selector: ".pf-dim", style: { opacity: 0.16 } },
        {
          selector: ".pf-highlight",
          style: { "border-color": "#38bdf8", "border-width": 3 },
        },
        {
          selector: ".pf-selected",
          style: {
            "border-color": "#4ade80",
            "border-width": 3,
            "background-color": "#1a2821",
          },
        },
      ],
      layout: useCompactGrid
        ? {
            name: "grid",
            rows: Math.ceil(state.visible.length / columns),
            cols: columns,
            avoidOverlap: true,
            avoidOverlapPadding: 18,
            condense: false,
            animate: false,
            padding: 16,
          }
        : {
            name: "cose",
            animate: false,
            randomize: false,
            numIter: 180,
            nodeRepulsion: () => 4500,
            idealEdgeLength: () => 96,
            componentSpacing: 32,
            padding: 28,
          },
      minZoom: 0.08,
      maxZoom: 3,
      pixelRatio: Math.min(window.devicePixelRatio || 1, 1.5),
    });
    state.cy.on("tap", "node", (event) => selectNode(state, event.target.id()));
    state.cy.on("dbltap", "node", (event) => {
      const id = event.target.id();
      if (state.children.get(id)?.length) navigate(state, id);
    });
    state.cy.on("tap", "edge", (event) => {
      const edge = state.visibleEdges.find(
        (item) => item.id === event.target.id(),
      );
      if (edge) showEdge(state, edge);
    });
    state.canvasNotice.hidden = state.visible.length > 0;
    state.png.disabled = !state.visible.length;
    if (state.mermaid) state.mermaid.disabled = !state.visible.length;
    if (state.slice) state.slice.disabled = !state.selected;
    highlight(state);
  }

  function zoom(state, factor) {
    if (!state.cy) return;
    state.cy.zoom({
      level: state.cy.zoom() * factor,
      renderedPosition: {
        x: state.canvas.clientWidth / 2,
        y: state.canvas.clientHeight / 2,
      },
    });
  }

  function highlight(state) {
    for (const row of state.list.querySelectorAll(".pf-node-row"))
      row.classList.toggle(
        "pf-is-selected",
        row.dataset.nodeId === state.selected,
      );
    if (!state.cy) return;
    const cy = state.cy;
    cy.elements().removeClass("pf-dim pf-highlight pf-selected");
    const selected = state.selected ? cy.getElementById(state.selected) : null;
    if (!selected?.length) return;
    selected.addClass("pf-selected");
    if (!state.tracing) return;
    const direction = state.direction.value;
    const edges = selected
      .connectedEdges()
      .filter(
        (edge) =>
          direction === "both" ||
          (direction === "outgoing"
            ? edge.source().id() === state.selected
            : edge.target().id() === state.selected),
      );
    cy.elements().addClass("pf-dim");
    edges.union(edges.connectedNodes()).union(selected).removeClass("pf-dim");
    edges.connectedNodes().addClass("pf-highlight");
  }

  function inspectorHeading(state, eyebrow, title) {
    state.sourceRequest?.abort();
    state.sourceSequence += 1;
    state.inspector.replaceChildren(
      element("div", "pf-eyebrow", eyebrow),
      element("h3", "pf-detail-title", title),
    );
    state.inspector.scrollTop = 0;
  }

  function appendDevToolsCard(state, entries) {
    const card = element(
      "div",
      "pf-inspector-card react-flow__devtools-nodeinspector",
    );
    for (const [label, value] of entries) {
      if (value === undefined || value === null || value === "") continue;
      const line = element("div", "");
      line.append(
        element("strong", "", `${label}: `),
        document.createTextNode(String(value)),
      );
      card.append(line);
    }
    state.inspector.append(card);
    return card;
  }

  function showOverview(state) {
    if (state.slice) state.slice.disabled = true;
    inspectorHeading(
      state,
      "READ THE MAP",
      "From the big picture to the small parts",
    );
    state.inspector.append(
      element(
        "p",
        "pf-detail-copy",
        "Select a module to inspect its connections. Open it to see files, then open a file to see the functions and classes extracted from it.",
      ),
    );
    state.inspector.append(
      element(
        "p",
        "pf-detail-copy",
        "Arrows show source → target. A solid line is a static source match. A dashed candidate needs review. Neither proves that the connection ran.",
      ),
    );
    if (!state.graph) return;
    const analysis = state.graph.analysis || {};
    const counts = element("div", "pf-counts");
    counts.append(
      element("strong", "", state.graph.nodes.length),
      element("span", "", "source nodes"),
      element("strong", "", state.graph.edges.length),
      element("span", "", "source relations"),
    );
    state.inspector.append(counts);
    appendDevToolsCard(state, [
      ["scope", state.selection],
      ["status", state.graph.status],
      ["visible nodes", `${state.visible.length} (cap ${MAX_NODES})`],
      ["visible edges", `${state.visibleEdges.length} (cap ${MAX_EDGES})`],
      ["engine", analysis.engine || "Source Lens"],
    ]);
    const details = element("details", "pf-analysis-details");
    details.append(element("summary", "", "Coverage and limits"));
    details.append(
      element(
        "p",
        "pf-detail-copy",
        "This is a bounded source snapshot. Missing edges can reflect unsupported syntax, unresolved targets or analysis limits.",
      ),
    );
    for (const [label, value] of [
      ["Engine", analysis.engine],
      ["Coverage", analysis.coverage],
      ["Limits", analysis.limits],
    ]) {
      if (value !== undefined) {
        details.append(
          element("h4", "", label),
          element(
            "pre",
            "pf-analysis-data",
            typeof value === "string" ? value : JSON.stringify(value, null, 2),
          ),
        );
      }
    }
    if (analysis.limitations?.length) {
      const limitations = element("ul", "pf-limitations");
      for (const item of analysis.limitations)
        limitations.append(
          element(
            "li",
            "",
            typeof item === "string" ? item : JSON.stringify(item),
          ),
        );
      details.append(limitations);
    }
    details.append(
      element(
        "p",
        "pf-detail-copy",
        `${state.graph.unresolved?.length || 0} unresolved references reported.`,
      ),
    );
    if (state.graph.unresolved?.length) {
      const unresolved = element(
        "pre",
        "pf-analysis-data",
        JSON.stringify(state.graph.unresolved.slice(0, 20), null, 2),
      );
      details.append(unresolved);
      if (state.graph.unresolved.length > 20)
        details.append(
          element(
            "p",
            "pf-muted",
            "First 20 shown. Export JSON for all unresolved references.",
          ),
        );
    }
    state.inspector.append(details);
    state.inspector.append(
      element("h4", "pf-detail-section", "Workbench navigation & proof guide"),
      element(
        "p",
        "pf-detail-copy",
        "1. Drill down: Click a module in the left list or graph to inspect its summary, or click ↗ / double-click a node to open its child files and symbols.",
      ),
      element(
        "p",
        "pf-detail-copy",
        "2. Verify source proof: Select any file, symbol, or relation to open SHA-256-verified source excerpts directly from the repository.",
      ),
      element(
        "p",
        "pf-detail-copy",
        "3. Scroll & zoom: Ordinary mouse-wheel scrolling scrolls the workbench and panels. Unlock graph wheel zoom in the top-right Controls bar or hold Ctrl/Cmd while scrolling to zoom the canvas.",
      ),
    );
  }

  function selectNode(state, id, placement) {
    const node = state.index.get(id);
    if (!node) return;
    state.selected = id;
    if (state.slice) state.slice.disabled = false;
    highlight(state);
    state.viewer?.update({ selectedId: id });
    inspectorHeading(state, `${node.kind.toUpperCase()} / SOURCE`, node.label);
    const context = ancestry(state, node).slice(0, -1);
    if (context.length)
      state.inspector.append(
        element(
          "p",
          "pf-muted",
          `Within ${context.map((ancestor) => ancestor.label).join(" / ")}`,
        ),
      );
    if (node.path)
      state.inspector.append(element("p", "pf-detail-path", node.path));
    const children = state.children.get(id) || [];
    appendDevToolsCard(state, [
      ["id", node.id],
      [
        "kind",
        node.symbol_kind ? `${node.kind} (${node.symbol_kind})` : node.kind,
      ],
      ["children", children.length],
      [
        "lines",
        node.line ? `${node.line}–${node.end_line || node.line}` : undefined,
      ],
      [
        "sha256",
        node.sha256 ? `${String(node.sha256).slice(0, 16)}…` : undefined,
      ],
    ]);
    if (placement) {
      const spatialCard = appendDevToolsCard(state, [
        ["64-D cluster", placement.label],
        ["centroid similarity", placement.similarity.toFixed(2)],
      ]);
      spatialCard.dataset.spatialSelection = "true";
    }
    if (unparsedNode(node)) {
      state.inspector.append(
        element("span", "pf-proof-candidate", "Unparsed inventory"),
        element(
          "p",
          "pf-detail-copy",
          `This file was inventoried but its source was not parsed (${node.analysis_status || node.status || "outside the parsed source set"}). Analyse this file to map its functions and connections.`,
        ),
      );
    }
    if (node.kind === "file" && node.path)
      state.inspector.append(
        button(
          "Analyse this file",
          () => selectSourceScope(state, node.path, true),
          "pf-button pf-wide",
        ),
      );
    if (node.kind === "module" && node.grouping === "directory" && node.path)
      state.inspector.append(
        button(
          "Analyse this folder",
          () => selectSourceScope(state, node.path, true),
          "pf-button pf-wide",
        ),
      );
    if (children.length)
      state.inspector.append(
        button(
          `Open ${children.length} ${node.kind === "module" ? "files" : "source symbols"} →`,
          () => navigate(state, id),
          "pf-button pf-primary pf-wide",
        ),
      );
    if (node.symbol_kind || node.language || node.line)
      state.inspector.append(
        element(
          "p",
          "pf-muted",
          [
            node.symbol_kind,
            node.language,
            node.line
              ? `Lines ${node.line}–${node.end_line || node.line}`
              : null,
          ]
            .filter(Boolean)
            .join(" · "),
        ),
      );
    if (node.path && node.sha256 && node.source_available !== false)
      appendProof(
        state,
        { path: node.path, sha256: node.sha256, line: node.line || 1 },
        "Read source",
      );
    const grouped = node.kind === "module" || node.kind === "file";
    const relations = grouped
      ? state.visibleEdges.filter(
          (edge) => edge.source === id || edge.target === id,
        )
      : state.graph.edges.filter(
          (edge) => edge.source === id || edge.target === id,
        );
    state.inspector.append(
      element(
        "h4",
        "pf-detail-section",
        `${relations.length} ${grouped ? "connections in this view" : "direct source relations"}`,
      ),
    );
    if (!relations.length)
      state.inspector.append(
        element(
          "p",
          "pf-detail-copy",
          children.length
            ? "Connections between parts inside this node are grouped on the canvas. Open it to inspect the smaller connections."
            : "No direct relations were extracted for this node. This does not prove it is unused.",
        ),
      );
    for (const edge of relations.slice(0, 36)) {
      const other = state.index.get(
        edge.source === id ? edge.target : edge.source,
      );
      const label = `${edge.source === id ? "→" : "←"} ${other?.label || "Unresolved target"} · ${edge.kind}${edge.backing?.length > 1 ? ` ×${edge.backing.length}` : ""}${edge.confidence === "candidate" ? " · candidate" : ""}`;
      state.inspector.append(
        button(
          label,
          () =>
            showEdge(state, edge.backing ? edge : { ...edge, backing: [edge] }),
          "pf-relation-button",
        ),
      );
    }
    if (relations.length > 36)
      state.inspector.append(
        element(
          "p",
          "pf-muted",
          "First 36 direct relations shown. Export JSON for all relations.",
        ),
      );
  }

  function appendProof(state, proof, label, target) {
    const container = target || state.inspector;
    const item = button(
      label || `${proof.path}:${proof.line || 1}`,
      () => readSource(state, proof),
      "pf-proof-button",
    );
    item.title = `Source identity ${proof.sha256 || "unavailable"}`;
    item.disabled = !proof.path || !proof.sha256;
    container.append(item);
  }

  function showEdge(state, edge) {
    const source = state.index.get(edge.source);
    const target = state.index.get(edge.target);
    inspectorHeading(
      state,
      "RELATION / SOURCE PROOF",
      `${source?.label || "Source"} → ${target?.label || "Target"}`,
    );
    appendDevToolsCard(state, [
      ["relation", edge.kind],
      ["confidence", edge.confidence],
      ["backing edges", edge.backing.length],
    ]);
    const locations = element("div", "pf-locate-actions");
    for (const node of [source, target].filter(
      (node, index, nodes) => node && nodes.indexOf(node) === index,
    )) {
      locations.append(
        button(
          `Locate ${node.label}`,
          () => locateNode(state, node.id),
          "pf-proof-button",
        ),
      );
    }
    state.inspector.append(locations);
    state.inspector.append(
      element(
        "span",
        edge.confidence === "candidate"
          ? "pf-proof-candidate"
          : "pf-proof-static",
        edge.confidence === "candidate"
          ? "Candidate — review required"
          : "Static source match",
      ),
    );
    state.inspector.append(
      element(
        "p",
        "pf-detail-copy",
        `${edge.kind} · ${edge.backing.length} backing source ${edge.backing.length === 1 ? "relation" : "relations"}. Source evidence does not verify runtime execution.`,
      ),
    );
    let proofs = 0;
    for (const backing of edge.backing.slice(0, 40)) {
      const group = element("div", "pf-proof-group");
      const from = state.index.get(backing.source);
      const to = state.index.get(backing.target);
      group.append(
        element(
          "strong",
          "",
          `${from?.label || backing.source} → ${to?.label || backing.target}`,
        ),
      );
      if (backing.label)
        group.append(element("p", "pf-detail-copy", backing.label));
      for (const proof of (backing.evidence || []).slice(0, 8)) {
        if (proofs >= 60) break;
        appendProof(state, proof, null, group);
        proofs += 1;
      }
      state.inspector.append(group);
    }
    if (!proofs)
      state.inspector.append(
        element(
          "p",
          "pf-detail-copy",
          "No readable source proof was supplied for this relation.",
        ),
      );
    if (edge.backing.length > 40 || proofs >= 60)
      state.inspector.append(
        element(
          "p",
          "pf-muted",
          "Proof list bounded for readability. Export JSON for the complete evidence.",
        ),
      );
  }

  function locateNode(state, id) {
    const node = state.index.get(id);
    if (!node) return;
    state.parent = node.parent || null;
    state.selected = id;
    state.search.value = "";
    renderView(state);
    selectNode(state, id);
    const row = [...state.list.children].find(
      (item) => item.dataset.nodeId === id,
    );
    row?.scrollIntoView({ block: "nearest" });
  }

  async function readSource(state, proof) {
    state.sourceRequest?.abort();
    const sequence = ++state.sourceSequence;
    const request = new window.AbortController();
    state.sourceRequest = request;
    state.inspector.querySelector(".pf-source")?.remove();
    const source = element("section", "pf-source");
    source.setAttribute("aria-label", "Source excerpt");
    source.append(
      element("h4", "", `${proof.path}:${proof.line || 1}`),
      element("p", "pf-muted", "Loading source at the recorded identity…"),
    );
    state.inspector.append(source);
    try {
      const params = new window.URLSearchParams({
        dir: state.repo,
        selection: state.selection,
        path: proof.path,
        sha256: proof.sha256,
        line: String(proof.line || 1),
      });
      const endpoint = proof.from_work_tree
        ? "/api/work-tree/source"
        : "/api/project-flow/source";
      if (proof.from_work_tree) {
        params.delete("selection");
        if (!proof.require_anchor) params.delete("line");
      }
      const response = await fetch(`${endpoint}?${params}`, {
        headers: { "X-AnisGuard-Token": window.__ANISGUARD_TOKEN__ || "" },
        signal: request.signal,
      });
      const packet = await response.json();
      if (!active(state) || sequence !== state.sourceSequence) return;
      if (response.status === 409 && proof.from_work_tree) {
        throw new Error(
          "Source changed. Refresh the Work Tree to read the current file.",
        );
      }
      if (response.status === 409) {
        state.identity.textContent = `SOURCE CHANGED · Source: ${state.selection} · refresh required`;
        source.replaceChildren(
          element(
            "p",
            "pf-error",
            "Source changed since this map was built. Refresh analysis to inspect the current file.",
          ),
          button(
            "Refresh analysis",
            () => selectSourceScope(state, state.selection, true),
            "pf-button pf-primary",
          ),
        );
        return;
      }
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
        throw new Error("Source identity mismatch. The excerpt was refused.");
      if (
        proof.require_anchor &&
        (!Number.isInteger(packet.start_line) ||
          !Number.isInteger(packet.end_line) ||
          proof.line < packet.start_line ||
          proof.line > packet.end_line)
      ) {
        throw new Error(
          "The verified excerpt does not contain the selected line.",
        );
      }
      source.replaceChildren(
        element(
          "h4",
          "",
          `${packet.path} · lines ${packet.start_line}–${packet.end_line}`,
        ),
      );
      const code = element("pre", "pf-code");
      code.tabIndex = 0;
      const lines = String(packet.text || "").split("\n");
      for (let index = 0; index < lines.length; index += 1) {
        const number = Number(packet.start_line) + index;
        const row = element(
          "span",
          number === Number(proof.line || 1)
            ? "pf-code-line pf-code-focus"
            : "pf-code-line",
        );
        row.append(
          element("span", "pf-line-number", number),
          document.createTextNode(lines[index]),
        );
        code.append(row);
      }
      source.append(
        code,
        element("small", "pf-muted", `SHA-256 ${packet.sha256}`),
      );
      return packet;
    } catch (error) {
      if (
        active(state) &&
        sequence === state.sourceSequence &&
        error.name !== "AbortError"
      )
        source.replaceChildren(element("p", "pf-error", error.message));
    }
  }

  function download(blob, filename) {
    const url = window.URL.createObjectURL(blob);
    const link = element("a");
    link.href = url;
    link.download = filename;
    document.body.append(link);
    link.click();
    link.remove();
    // The browser has consumed the URL before this one-off task runs.
    setTimeout(() => window.URL.revokeObjectURL(url), 1000);
  }

  function filename(state, extension) {
    const name = state.repo.split(/[\\/]/).filter(Boolean).pop() || "project";
    return `${name.replace(/[^a-zA-Z0-9._-]/g, "-")}-flow.${extension}`;
  }

  function exportJSON(state) {
    if (state.graph)
      download(
        new window.Blob([JSON.stringify(state.graph, null, 2)], {
          type: "application/json",
        }),
        filename(state, "json"),
      );
  }

  function exportSliceJSON(state) {
    if (!state.graph) return;
    if (!state.selected) {
      exportJSON(state);
      return;
    }
    const selectedId = state.selected;
    const directEdges = (state.graph.edges || []).filter(
      (e) => e.source === selectedId || e.target === selectedId,
    );
    const connectedIds = new Set([
      selectedId,
      ...directEdges.map((e) =>
        e.source === selectedId ? e.target : e.source,
      ),
    ]);
    const sliceNodes = (state.graph.nodes || []).filter((n) =>
      connectedIds.has(n.id),
    );
    const sliceData = {
      focused_node: selectedId,
      repo_scope: state.repo,
      exported_at: new Date().toISOString(),
      nodes: sliceNodes,
      edges: directEdges,
    };
    download(
      new window.Blob([JSON.stringify(sliceData, null, 2)], {
        type: "application/json",
      }),
      `${filename(state, "json").replace(".json", "")}-slice-${selectedId.replace(/[^a-zA-Z0-9_-]/g, "_")}.json`,
    );
  }

  function exportMermaid(state) {
    if (!state.visible?.length) return;
    const lines = ["flowchart LR"];
    const idMap = new Map();
    state.visible.forEach((node, i) => {
      const cleanId = `n_${i}`;
      idMap.set(node.id, cleanId);
      const safeLabel = (node.label || node.id).replace(/["[\]()]/g, "'");
      lines.push(`  ${cleanId}["${safeLabel}"]`);
    });
    (state.visibleEdges || []).forEach((edge) => {
      const src = idMap.get(edge.source);
      const tgt = idMap.get(edge.target);
      if (src && tgt) {
        const kind = edge.kind || "calls";
        lines.push(`  ${src} -->|${kind}| ${tgt}`);
      }
    });
    download(
      new window.Blob([lines.join("\n")], {
        type: "text/markdown;charset=utf-8",
      }),
      filename(state, "mmd"),
    );
  }

  function exportPNG(state) {
    if (!state.cy) return;
    try {
      download(
        state.cy.png({
          output: "blob",
          full: true,
          bg: "#0d0f14",
          maxWidth: 2400,
          maxHeight: 1800,
        }),
        filename(state, "png"),
      );
    } catch (error) {
      message(state, `Could not export the image: ${error.message}`, true);
    }
  }

  function open(repo, { sourceOnly = false } = {}) {
    close();
    if (typeof repo !== "string" || !repo.trim())
      return Promise.reject(
        new Error("Select a repository before opening the Flow Map."),
      );
    stylesheet();
    const state = {
      generation: ++generation,
      repo,
      sourceOnly,
      selection: ".",
      graph: null,
      index: new Map(),
      children: new Map(),
      parent: null,
      selected: null,
      visible: [],
      visibleEdges: [],
      kinds: new Set(KINDS),
      candidates: true,
      tracing: false,
      wheelZoom: false,
      historyStack: [],
      forwardStack: [],
      diagramMode: false,
      diagramLoadSequence: 0,
      viewer: null,
      sourceSequence: 0,
      previousFocus: document.activeElement,
      previousOverflow: document.body.style.overflow,
      savedScrollX: window.scrollX || document.documentElement.scrollLeft || 0,
      savedScrollY: window.scrollY || document.documentElement.scrollTop || 0,
    };
    current = state;
    document.body.style.overflow = "hidden";
    buildShell(state);
    if (sourceOnly) {
      state.identity.textContent = "Source Lens · Work Tree";
      state.status.textContent =
        "Checking the file hash observed in the Work Tree…";
      return Promise.resolve();
    }
    return fetchGraph(state, false);
  }

  async function openSource(proof) {
    if (
      !proof ||
      typeof proof.repo_scope !== "string" ||
      typeof proof.path !== "string" ||
      !/^[a-f0-9]{64}$/.test(proof.sha256 || "") ||
      !Number.isInteger(proof.line) ||
      proof.line < 1
    ) {
      throw new Error(
        "A repository, source path, hash and positive line are required.",
      );
    }
    await open(proof.repo_scope, { sourceOnly: proof.from_work_tree });
    const state = current;
    if (!active(state) || state.repo !== proof.repo_scope)
      throw new Error("Repository changed before source opened.");
    if (
      !proof.from_work_tree &&
      !state.graph?.source_manifest?.some(
        (item) => item.path === proof.path && item.sha256 === proof.sha256,
      )
    ) {
      throw new Error(
        "This locator is outside the current source graph; use the library dossier or refresh analysis.",
      );
    }
    const packet = await readSource(state, proof);
    if (active(state) && state.sourceOnly) {
      state.status.textContent = packet
        ? "Verified file excerpt"
        : "Source excerpt unavailable";
    }
    if (
      !packet ||
      packet.path !== proof.path ||
      packet.sha256 !== proof.sha256
    ) {
      throw new Error(
        "The source excerpt was not verified; inspect the source map error or refresh analysis.",
      );
    }
    return packet;
  }

  window.AnisGuardFlowMap = { open, openSource, close, destroy: close };
})();
