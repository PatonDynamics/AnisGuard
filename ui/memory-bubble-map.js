/**
 * AnisGuard Interactive Memory Bubble Map Visualizer
 * CPU-only animated 2D HTML5 Canvas renderer (zero WebGL / zero GPU required)
 * Displays native 64-D topic clusters, learned HeLa associations, chronological
 * graph growth, and spreading-activation signal pulses.
 */

(function () {
  "use strict";

  let graphRequest = null;
  let graphData = null;
  let stateAgeTimer = null;
  let currentTierFilter = "all";
  let selectedNodeId = "";
  let hoveredNodeId = "";
  let sourceOpenPending = false;
  let anchorReview = null;
  let anchorReviewRequest = null;
  let lastFocusedElement = null;

  const modeKey = "anisguard_memory_bubble_mode";
  let currentViewMode =
    window.localStorage.getItem(modeKey) === "technical"
      ? "technical"
      : "everyday";

  const layerEdges = {
    spatial: ["spatial_cosine", "topological"],
    hebbian: ["hebbian"],
    hybrid: ["spatial_cosine", "topological", "hebbian"],
  };
  const mapViewLabels = {
    spatial: "Grouped by Topic (Spatial Clusters)",
    hebbian: "Used Together (Hebbian Links)",
    hybrid: "Combined Map (Hybrid)",
  };
  const mapViewDescriptions = {
    spatial:
      "Groups files and memories that talk about the same subject, even when they were retrieved separately.",
    hebbian:
      "Shows which memories and files the AI retrieved together in the saved history.",
    hybrid:
      "Shows topic groups alongside the saved links between records retrieved together.",
  };
  const tierChronology = {
    genesis: 0,
    core: 1,
    archival: 2,
    source: 3,
    episodic: 4,
  };
  const relativeTime = new window.Intl.RelativeTimeFormat(undefined, {
    numeric: "auto",
  });
  const placementReasons = {
    outside_repository:
      "Its saved file belongs to a different repository scope.",
    excluded_source:
      "Its saved file is outside the map's approved source paths.",
    missing_source: "Its saved file is missing from this repository.",
    unsafe_source: "Its saved file could not be read safely.",
    source_read_limit: "Its saved file exceeds the bounded map read limit.",
    source_changed_during_read: "Its saved file changed during the map read.",
    non_text_source: "Its saved file could not be read as UTF-8 text.",
    stale_memory_anchor:
      "The original memory record could not be verified in its current files.",
    ambiguous_memory_anchor:
      "More than one current record matches this saved anchor.",
    anchor_search_limit:
      "The map reached its bounded search limit before this anchor could be verified.",
    excluded_memory_block:
      "This compacted memory block is excluded from placement.",
    missing_source_anchor:
      "The saved line is missing from the current source file.",
    empty_passage: "There is no text to compare at its saved line.",
    no_native_vector:
      "The clustering engine found no content vector for this record.",
  };

  const reducedMotionQuery = window.matchMedia
    ? window.matchMedia("(prefers-reduced-motion: reduce)")
    : null;
  let prefersReducedMotion = Boolean(reducedMotionQuery?.matches);

  const STYLE_ID = "bubble-map-canvas-v2-style";
  const SPRITE_SIZE = 144;
  const SPRITE_HALF = SPRITE_SIZE / 2;
  const SPRITE_BODY_RADIUS = 36;

  // Dedicated 2D canvas engine state (kept completely idle when paused/hidden).
  const engine = {
    container: null,
    canvasEl: null,
    ctx: null,
    tooltipEl: null,
    layer: "spatial",
    width: 0,
    height: 0,
    dpr: 1,
    nodes: [],
    nodeById: new Map(),
    orderedNodes: [],
    edges: [],
    overlayEdges: [],
    activeHebbianEdges: [],
    clusters: [],
    clusterBoxes: [],
    sprites: null,
    theme: null,
    cam: { x: 0, y: 0, zoom: 1 },
    camFrom: { x: 0, y: 0, zoom: 1 },
    camTarget: { x: 0, y: 0, zoom: 1 },
    camAnimStart: 0,
    camAnimDuration: 0,
    camAnimActive: false,
    morphStart: 0,
    morphDuration: 420,
    morphActive: false,
    popAnimUntil: 0,
    timelinePercent: 100,
    playProgress: 100,
    visibleNodeCount: 0,
    isPlaying: false,
    playLastTick: 0,
    playStepTimer: null,
    pulsesEnabled: false,
    driftOverlayEnabled: false,
    pulses: [],
    selectionWaveUntil: 0,
    pulseSpawnAccum: 0,
    lastFrameTime: 0,
    rafId: 0,
    inTick: false,
    contentSkipped: false,
    intersectionHidden: false,
    resizeObserver: null,
    intersectionObserver: null,
    contentVisibilityHandler: null,
    dragState: null,
    suppressNextClick: false,
  };

  function byId(id) {
    return document.getElementById(id);
  }

  function clamp(value, min, max) {
    return Math.max(min, Math.min(max, value));
  }

  function easeOutCubic(t) {
    const inv = 1 - clamp(t, 0, 1);
    return 1 - inv * inv * inv;
  }

  function getActiveRepoScope() {
    return (
      byId("active-project-select")?.value?.trim() ||
      byId("guided-workspace-input")?.value?.trim() ||
      new window.URLSearchParams(window.location.search).get("dir")?.trim() ||
      window.__ANISGUARD_REPO_SCOPE__ ||
      ""
    );
  }

  function ensureStyles() {
    if (byId(STYLE_ID)) return;
    const style = document.createElement("style");
    style.id = STYLE_ID;
    style.textContent = `
      .bubble-growth-bar {
        display: flex;
        flex-wrap: wrap;
        align-items: center;
        gap: 6px 12px;
        padding: 6px 16px;
        border-bottom: 1px solid var(--glass-brd);
        background: var(--glass-sink);
        font-size: 0.77rem;
        color: var(--text-2);
        min-width: 0;
        box-sizing: border-box;
      }
      .bubble-growth-bar[hidden] {
        display: none;
      }
      .bubble-growth-play-btn,
      .bubble-growth-pulse-btn {
        min-height: 28px;
        min-width: 28px;
        padding: 4px 11px;
        background: var(--glass-soft);
        color: var(--text-1);
        border: 1px solid var(--glass-brd);
        border-radius: 6px;
        font: inherit;
        font-size: 0.74rem;
        font-weight: 700;
        cursor: pointer;
        transition: background-color 0.16s, border-color 0.16s, color 0.16s;
      }
      .bubble-growth-play-btn:hover:not(:disabled),
      .bubble-growth-pulse-btn:hover:not(:disabled) {
        background: var(--glass-hi);
        border-color: var(--cyan);
      }
      .bubble-growth-play-btn.is-playing {
        border-color: var(--accent);
        color: var(--accent);
        background: var(--accent-soft);
      }
      .bubble-growth-pulse-btn[aria-pressed="true"] {
        border-color: var(--amber);
        color: var(--amber);
        background: var(--amber-soft);
      }
      .bubble-growth-play-btn:disabled,
      .bubble-growth-pulse-btn:disabled,
      #bubble-growth-scrubber:disabled {
        opacity: 0.55;
        cursor: not-allowed;
      }
      .bubble-growth-slider-wrap {
        display: flex;
        align-items: center;
        gap: 8px;
        flex: 1 1 180px;
        min-width: 140px;
        max-width: 100%;
      }
      .bubble-growth-slider-wrap label {
        color: var(--text-1);
        font-weight: 700;
        flex-shrink: 0;
      }
      #bubble-growth-scrubber {
        --slider-track-size: 6px;
        --slider-thumb-size: 16px;
        --slider-track-color: rgba(255, 255, 255, 0.14);
        --slider-fill-color: var(--cyan, #22d3ee);
        --slider-thumb-color: var(--text-1, #e8eaf0);
        --attr-min: 0;
        --attr-max: 100;
        --control-value: 100;
        --slider-progress: calc(
          (var(--control-value) - var(--attr-min)) /
          (var(--attr-max) - var(--attr-min)) * 100%
        );
        -webkit-appearance: none;
        appearance: none;
        flex: 1 1 auto;
        min-width: 80px;
        block-size: 28px;
        margin: 0;
        padding: 0;
        border: 0;
        background: transparent;
        cursor: pointer;
      }
      #bubble-growth-scrubber:focus-visible,
      .bubble-growth-play-btn:focus-visible,
      .bubble-growth-pulse-btn:focus-visible {
        outline: 2px solid var(--cyan, #22d3ee);
        outline-offset: 2px;
      }
      #bubble-growth-scrubber::-webkit-slider-runnable-track {
        block-size: var(--slider-track-size);
        border: 0;
        border-radius: 999px;
        background: linear-gradient(
          to right,
          var(--slider-fill-color) var(--slider-progress),
          var(--slider-track-color) var(--slider-progress)
        );
      }
      #bubble-growth-scrubber::-webkit-slider-thumb {
        -webkit-appearance: none;
        appearance: none;
        inline-size: var(--slider-thumb-size);
        block-size: var(--slider-thumb-size);
        margin-block-start: calc(
          (var(--slider-track-size) - var(--slider-thumb-size)) / 2
        );
        border: 2px solid var(--slider-fill-color);
        border-radius: 50%;
        background: var(--slider-thumb-color);
      }
      #bubble-growth-scrubber::-moz-range-track {
        block-size: var(--slider-track-size);
        border: 0;
        border-radius: 999px;
        background: var(--slider-track-color);
      }
      #bubble-growth-scrubber::-moz-range-progress {
        block-size: var(--slider-track-size);
        border-radius: 999px;
        background: var(--slider-fill-color);
      }
      #bubble-growth-scrubber::-moz-range-thumb {
        inline-size: var(--slider-thumb-size);
        block-size: var(--slider-thumb-size);
        border: 2px solid var(--slider-fill-color);
        border-radius: 50%;
        background: var(--slider-thumb-color);
      }
      .bubble-growth-readout {
        font-family: var(--font-mono);
        font-size: 0.72rem;
        color: var(--text-1);
        white-space: nowrap;
      }
      #bubble-map-graph {
        position: absolute;
        inset: 0;
        overflow: hidden;
        content-visibility: auto;
        contain-intrinsic-size: auto 272px;
      }
      .bubble-map-2d-canvas {
        display: block;
        width: 100%;
        height: 100%;
        touch-action: none;
        user-select: none;
      }
      .bubble-canvas-tooltip {
        position: absolute;
        left: 12px;
        bottom: 12px;
        max-width: calc(100% - 24px);
        padding: 5px 10px;
        border-radius: 8px;
        border: 1px solid var(--glass-brd);
        background: rgba(6, 7, 10, 0.88);
        color: var(--text-1);
        font-family: var(--font-mono);
        font-size: 0.72rem;
        line-height: 1.35;
        pointer-events: none;
        white-space: nowrap;
        overflow: hidden;
        text-overflow: ellipsis;
        z-index: 4;
      }
      @media (max-width: 680px) {
        .bubble-growth-bar {
          padding-inline: 12px;
        }
        .bubble-growth-readout {
          flex: 1 1 100%;
          white-space: normal;
          overflow-wrap: anywhere;
        }
      }
    `;
    document.head.appendChild(style);
  }

  function ensureGrowthBar() {
    ensureStyles();
    let bar = byId("bubble-growth-bar");
    if (bar) return bar;
    const modal = byId("bubble-map-modal");
    const workspace = modal?.querySelector(".bubble-map-workspace");
    if (!modal || !workspace) return null;

    bar = document.createElement("div");
    bar.id = "bubble-growth-bar";
    bar.className = "bubble-growth-bar";
    bar.setAttribute("role", "group");
    bar.setAttribute("aria-label", "Memory growth timeline");

    const playBtn = document.createElement("button");
    playBtn.type = "button";
    playBtn.id = "btn-bubble-growth-play";
    playBtn.className = "bubble-growth-play-btn";
    playBtn.textContent = "Play Growth";

    const sliderWrap = document.createElement("div");
    sliderWrap.className = "bubble-growth-slider-wrap";

    const label = document.createElement("label");
    label.setAttribute("for", "bubble-growth-scrubber");
    label.textContent = "Timeline";

    const scrubber = document.createElement("input");
    scrubber.type = "range";
    scrubber.id = "bubble-growth-scrubber";
    scrubber.min = "0";
    scrubber.max = "100";
    scrubber.step = "1";
    scrubber.value = "100";
    scrubber.setAttribute("aria-describedby", "bubble-growth-readout");

    sliderWrap.append(label, scrubber);

    const readout = document.createElement("span");
    readout.id = "bubble-growth-readout";
    readout.className = "bubble-growth-readout";
    readout.textContent = "Showing 0/0 nodes · 0/0 HeLa links";

    const pulseBtn = document.createElement("button");
    pulseBtn.type = "button";
    pulseBtn.id = "btn-bubble-pulses";
    pulseBtn.className = "bubble-growth-pulse-btn";
    pulseBtn.setAttribute("aria-pressed", "false");
    pulseBtn.textContent = "Signal Pulses";

    const driftBtn = document.createElement("button");
    driftBtn.type = "button";
    driftBtn.id = "btn-bubble-drift-overlay";
    driftBtn.className = "bubble-growth-pulse-btn";
    driftBtn.setAttribute("aria-pressed", "false");
    driftBtn.textContent = "Drift & Hidden Gems";

    bar.append(playBtn, sliderWrap, readout, pulseBtn, driftBtn);
    modal.insertBefore(bar, workspace);

    playBtn.addEventListener("click", toggleGrowthPlayback);
    scrubber.addEventListener("input", () => {
      stopGrowthPlayback(false);
      setTimelinePercent(Number(scrubber.value));
    });
    pulseBtn.addEventListener("click", toggleSignalPulses);
    driftBtn.addEventListener("click", toggleDriftOverlay);

    return bar;
  }

  function readThemeTokens(element) {
    const computed = window.getComputedStyle(
      element || document.documentElement,
    );
    const val = (name, fallback) =>
      computed.getPropertyValue(name).trim() || fallback;
    return {
      cyan: val("--cyan", "#22d3ee"),
      accent: val("--accent", "#4ade80"),
      steel: val("--steel-hi", "#8792a3"),
      amber: val("--amber", "#fbbf24"),
      rose: val("--danger", "#f43f5e"),
      text1: val("--text-1", "#e8eaf0"),
      text2: val("--text-2", "#9aa3b2"),
      pageBg: val("--page-bg", "#06070a"),
      fontUi: val("--font-ui", "Inter, system-ui, sans-serif"),
      fontMono: val("--font-mono", "JetBrains Mono, monospace"),
    };
  }

  function makeOffscreenCanvas(width, height) {
    const c = document.createElement("canvas");
    c.width = width;
    c.height = height;
    return c;
  }

  function buildBubbleSprite(cfg) {
    const canvas = makeOffscreenCanvas(SPRITE_SIZE, SPRITE_SIZE);
    const ctx = canvas.getContext("2d");
    const cx = SPRITE_HALF;
    const cy = SPRITE_HALF;
    const r = SPRITE_BODY_RADIUS;

    // Pre-rendered radial glow halo (replaces per-frame shadowBlur completely).
    const glow = ctx.createRadialGradient(
      cx,
      cy,
      r * 0.55,
      cx,
      cy,
      SPRITE_HALF - 2,
    );
    glow.addColorStop(0, cfg.glowStrong);
    glow.addColorStop(0.55, cfg.glowSoft);
    glow.addColorStop(1, "rgba(0, 0, 0, 0)");
    ctx.fillStyle = glow;
    ctx.beginPath();
    ctx.arc(cx, cy, SPRITE_HALF - 2, 0, Math.PI * 2);
    ctx.fill();

    ctx.save();
    if (cfg.diamond) {
      const d = r * 1.06;
      ctx.beginPath();
      ctx.moveTo(cx, cy - d);
      ctx.lineTo(cx + d, cy);
      ctx.lineTo(cx, cy + d);
      ctx.lineTo(cx - d, cy);
      ctx.closePath();
    } else {
      ctx.beginPath();
      ctx.arc(cx, cy, r, 0, Math.PI * 2);
    }

    const body = ctx.createRadialGradient(
      cx - r * 0.3,
      cy - r * 0.35,
      r * 0.12,
      cx,
      cy,
      r * 1.05,
    );
    body.addColorStop(0, cfg.highlight);
    body.addColorStop(0.38, cfg.fill);
    body.addColorStop(1, cfg.deep);
    ctx.globalAlpha = 0.94;
    ctx.fillStyle = body;
    ctx.fill();

    ctx.globalAlpha = 1;
    ctx.lineWidth = 3.2;
    ctx.strokeStyle = cfg.border;
    ctx.stroke();
    ctx.restore();

    return canvas;
  }

  function buildHaloSprite(innerRgba, midRgba) {
    const size = 160;
    const half = size / 2;
    const canvas = makeOffscreenCanvas(size, size);
    const ctx = canvas.getContext("2d");
    const grad = ctx.createRadialGradient(half, half, 12, half, half, half - 2);
    grad.addColorStop(0, innerRgba);
    grad.addColorStop(0.48, midRgba);
    grad.addColorStop(1, "rgba(0, 0, 0, 0)");
    ctx.fillStyle = grad;
    ctx.fillRect(0, 0, size, size);
    return canvas;
  }

  function buildPulseSprite(centerColor, midRgba) {
    const size = 32;
    const half = size / 2;
    const canvas = makeOffscreenCanvas(size, size);
    const ctx = canvas.getContext("2d");
    const grad = ctx.createRadialGradient(half, half, 1, half, half, half - 1);
    grad.addColorStop(0, centerColor);
    grad.addColorStop(0.4, midRgba);
    grad.addColorStop(1, "rgba(0, 0, 0, 0)");
    ctx.fillStyle = grad;
    ctx.fillRect(0, 0, size, size);
    return canvas;
  }

  function buildSpriteAtlas(theme) {
    const sprites = {
      core: buildBubbleSprite({
        fill: "#0284c7",
        deep: "#0c4a6e",
        highlight: "#7dd3fc",
        border: "#38bdf8",
        glowStrong: "rgba(56, 189, 248, 0.44)",
        glowSoft: "rgba(2, 132, 199, 0.14)",
      }),
      episodic: buildBubbleSprite({
        fill: "#7c3aed",
        deep: "#3b0764",
        highlight: "#d8b4fe",
        border: "#c084fc",
        glowStrong: "rgba(192, 132, 252, 0.44)",
        glowSoft: "rgba(124, 58, 237, 0.14)",
      }),
      archival: buildBubbleSprite({
        fill: "#d97706",
        deep: "#78350f",
        highlight: "#fde68a",
        border: "#fbbf24",
        glowStrong: "rgba(251, 191, 36, 0.44)",
        glowSoft: "rgba(217, 119, 6, 0.14)",
      }),
      source: buildBubbleSprite({
        fill: "#16a34a",
        deep: "#14532d",
        highlight: "#86efac",
        border: "#4ade80",
        glowStrong: "rgba(74, 222, 128, 0.44)",
        glowSoft: "rgba(22, 163, 74, 0.14)",
      }),
      genesis: buildBubbleSprite({
        fill: "#15803d",
        deep: "#052e16",
        highlight: "#bbf7d0",
        border: theme.text1,
        glowStrong: "rgba(74, 222, 128, 0.50)",
        glowSoft: "rgba(74, 222, 128, 0.16)",
        diamond: true,
      }),
      hub: buildHaloSprite(
        "rgba(34, 211, 238, 0.34)",
        "rgba(251, 191, 36, 0.12)",
      ),
      pulseAmber: buildPulseSprite("#fef3c7", "rgba(251, 191, 36, 0.65)"),
      pulseCyan: buildPulseSprite("#ecfeff", "rgba(34, 211, 238, 0.65)"),
    };
    return sprites;
  }

  function hasPlacement(data) {
    return Number.isFinite(data.spatial_x) && Number.isFinite(data.spatial_y);
  }

  function isSample(stats) {
    return stats?.source === "memory_baseline_synthesis";
  }

  function isExcluded(data) {
    return [
      "outside_repository",
      "excluded_source",
      "excluded_memory_block",
    ].includes(data.placement_reason);
  }

  function parseNodeTimestamp(data) {
    const raw =
      data.observed_at ??
      data.created_at ??
      data.recorded_at ??
      data.timestamp ??
      data.last_retrieved_at;
    if (typeof raw === "number" && Number.isFinite(raw)) {
      return raw < 1e12 ? raw * 1000 : raw;
    }
    if (typeof raw === "string" && raw.trim()) {
      const parsed = Date.parse(raw.trim());
      if (Number.isFinite(parsed)) return parsed;
    }
    return null;
  }

  function orderNodesChronologically(nodes) {
    return [...nodes].sort((a, b) => {
      if (a.observedMs !== null && b.observedMs !== null) {
        if (a.observedMs !== b.observedMs) return a.observedMs - b.observedMs;
      } else if (a.observedMs !== null || b.observedMs !== null) {
        return a.observedMs !== null ? -1 : 1;
      }
      const tierDiff =
        (tierChronology[a.data.display_tier] ?? 5) -
        (tierChronology[b.data.display_tier] ?? 5);
      if (tierDiff !== 0) return tierDiff;
      const depthA = (a.data.retrievals ?? 0) + (a.data.coactivations ?? 0);
      const depthB = (b.data.retrievals ?? 0) + (b.data.coactivations ?? 0);
      if (depthA !== depthB) return depthB - depthA;
      return (
        String(a.data.path || "").localeCompare(String(b.data.path || "")) ||
        (a.data.line || 0) - (b.data.line || 0) ||
        a.id.localeCompare(b.id)
      );
    });
  }

  function buildGraphModel(layer) {
    const usePlacement = layer !== "hebbian";
    const rawNodes = graphData.nodes;
    const ids = new Set(rawNodes.map(({ data }) => data.id));
    const recordedEdges = isSample(graphData.stats) ? [] : graphData.edges;
    const filteredEdges = recordedEdges
      .map(({ data }) => ({ ...data, edge_kind: data.edge_kind || "hebbian" }))
      .filter(
        (data) =>
          layerEdges[layer].includes(data.edge_kind) &&
          ids.has(data.source) &&
          ids.has(data.target),
      );

    const prevPos = new Map(
      engine.nodes.map((node) => [node.id, { x: node.x, y: node.y }]),
    );
    const prevBorn = new Map(
      engine.nodes.map((node) => [node.id, node.bornAt]),
    );

    const clusterMeta = new Map(
      (graphData.clusters || []).map((cluster) => [cluster.id, cluster]),
    );
    const groups = new Map();
    const nodes = rawNodes.map(({ data }, idx) => {
      const displayTier = data.display_tier || data.tier || "source";
      const copy = { ...data, display_tier: displayTier };
      const size = Number.isFinite(copy.size) ? clamp(copy.size, 22, 68) : 36;
      const radius = size / 2;
      const prior = prevPos.get(copy.id);
      return {
        id: copy.id,
        index: idx,
        data: copy,
        radius,
        size,
        observedMs: parseNodeTimestamp(copy),
        birthOrder: idx,
        bornAt: prevBorn.get(copy.id) || 0,
        placed: usePlacement && hasPlacement(copy),
        excluded: usePlacement && !hasPlacement(copy) && isExcluded(copy),
        parentId: "",
        parentLabel: "",
        degree: 0,
        hebbianDegree: 0,
        hubScore: 0,
        x: prior ? prior.x : 0,
        y: prior ? prior.y : 0,
        fromX: prior ? prior.x : 0,
        fromY: prior ? prior.y : 0,
        targetX: 0,
        targetY: 0,
        isMatch: false,
        isSelected: false,
        isDimmed: false,
      };
    });

    const nodeById = new Map(nodes.map((node) => [node.id, node]));

    // Build edges and degree telemetry.
    const pairCounts = new Map();
    const pairSeen = new Map();
    for (const edge of filteredEdges) {
      const pairKey =
        edge.source < edge.target
          ? `${edge.source}|${edge.target}`
          : `${edge.target}|${edge.source}`;
      pairCounts.set(pairKey, (pairCounts.get(pairKey) || 0) + 1);
    }

    const edges = [];
    for (const data of filteredEdges) {
      const sourceNode = nodeById.get(data.source);
      const targetNode = nodeById.get(data.target);
      if (!sourceNode || !targetNode) continue;
      sourceNode.degree += 1;
      targetNode.degree += 1;
      if (data.edge_kind === "hebbian") {
        sourceNode.hebbianDegree += 1;
        targetNode.hebbianDegree += 1;
      }
      const pairKey =
        data.source < data.target
          ? `${data.source}|${data.target}`
          : `${data.target}|${data.source}`;
      const count = pairCounts.get(pairKey) || 1;
      const seq = pairSeen.get(pairKey) || 0;
      pairSeen.set(pairKey, seq + 1);
      const curveIndex = seq - (count - 1) / 2;
      const sign = data.source < data.target ? 1 : -1;
      const curveOffset = count > 1 ? curveIndex * 26 * sign : 8 * sign;
      edges.push({
        id: data.id,
        data,
        sourceNode,
        targetNode,
        curveOffset,
        isHighlighted: false,
        isDimmed: false,
      });
    }

    for (const node of nodes) {
      const retrievals = node.data.retrievals ?? 0;
      node.hubScore = clamp(
        (retrievals * 0.55 + node.degree * 2.4 + node.hebbianDegree * 1.4) / 22,
        0,
        1,
      );
    }

    if (usePlacement) {
      assignSpatialTargets(nodes, clusterMeta, groups);
    } else {
      assignHebbianTargets(nodes, edges);
    }

    // If first render (no previous positions), start right at target positions.
    if (prevPos.size === 0) {
      for (const node of nodes) {
        node.x = node.targetX;
        node.y = node.targetY;
        node.fromX = node.targetX;
        node.fromY = node.targetY;
      }
    } else {
      for (const node of nodes) {
        node.fromX = node.x;
        node.fromY = node.y;
      }
    }

    const orderedNodes = orderNodesChronologically(nodes);
    orderedNodes.forEach((node, idx) => {
      node.birthOrder = idx;
    });

    const overlayEdges = [];
    for (const raw of recordedEdges) {
      const data = raw?.data;
      if (
        !data ||
        (data.edge_kind !== "hidden_gem" && data.edge_kind !== "spatial_drift")
      ) {
        continue;
      }
      const sourceNode = nodeById.get(data.source);
      const targetNode = nodeById.get(data.target);
      if (!sourceNode || !targetNode) continue;
      overlayEdges.push({
        id: data.id,
        data,
        sourceNode,
        targetNode,
        curveOffset: data.edge_kind === "hidden_gem" ? 30 : -26,
      });
    }

    return {
      nodes,
      nodeById,
      orderedNodes,
      edges,
      overlayEdges,
      clusters: Array.from(groups.values()),
    };
  }

  function assignSpatialTargets(nodes, clusterMeta, groups) {
    let leftmost = Infinity;
    let rightmost = -Infinity;
    let bottommost = -Infinity;
    let unplacedIndex = 0;
    let excludedIndex = 0;

    for (const node of nodes) {
      if (!hasPlacement(node.data)) continue;
      leftmost = Math.min(leftmost, node.data.spatial_x);
      rightmost = Math.max(rightmost, node.data.spatial_x);
      bottommost = Math.max(bottommost, node.data.spatial_y);
    }
    if (!Number.isFinite(leftmost)) {
      leftmost = 0;
      rightmost = 240;
      bottommost = 0;
    }

    const unplacedColumns = Math.max(
      4,
      Math.min(10, Math.floor((rightmost - leftmost) / 95) + 1),
    );
    const excludedRow = Math.ceil(
      nodes.filter((node) => !hasPlacement(node.data) && !isExcluded(node.data))
        .length / unplacedColumns,
    );

    for (const node of nodes) {
      const { data } = node;
      const placed = hasPlacement(data);
      const excluded = isExcluded(data);
      if (placed) {
        node.targetX = data.spatial_x;
        node.targetY = data.spatial_y;
        if (!clusterMeta.has(data.cluster_id)) continue;
      } else {
        // Display coordinates only. No spatial position or similarity is
        // assigned to these records by the clustering engine.
        const index = excluded ? excludedIndex++ : unplacedIndex++;
        const row =
          Math.floor(index / unplacedColumns) +
          (excluded && excludedRow ? excludedRow + 1 : 0);
        node.targetX = leftmost + (index % unplacedColumns) * 95;
        node.targetY = bottommost + 182 + row * 95;
      }

      const parentId = placed
        ? `map-cluster:${data.cluster_id}`
        : excluded
          ? "map-excluded"
          : "map-unplaced";
      const label = placed
        ? clusterMeta.get(data.cluster_id).label
        : excluded
          ? "Excluded"
          : "No source placement";
      node.parentId = parentId;
      node.parentLabel = label;

      if (!groups.has(parentId)) {
        groups.set(parentId, {
          id: parentId,
          label,
          placed,
          members: [],
        });
      }
      groups.get(parentId).members.push(node);
    }
  }

  function assignHebbianTargets(nodes, edges) {
    const n = nodes.length;
    if (n === 0) return;
    if (n === 1) {
      nodes[0].targetX = 0;
      nodes[0].targetY = 0;
      return;
    }

    // Seed positions deterministically using golden-angle spiral (or spatial coords).
    const pos = nodes.map((node, i) => {
      if (hasPlacement(node.data)) {
        return { x: node.data.spatial_x * 0.85, y: node.data.spatial_y * 0.85 };
      }
      const angle = i * 2.399963229728653;
      const rad = 52 * Math.sqrt(i + 1);
      return { x: Math.cos(angle) * rad, y: Math.sin(angle) * rad };
    });

    const disp = nodes.map(() => ({ x: 0, y: 0 }));
    const idealArea = Math.max(90_000, n * 16_500);
    const k = Math.sqrt(idealArea / n);
    const iterations = n <= 40 ? 110 : 85;

    for (let iter = 0; iter < iterations; iter++) {
      const temp = (1 - iter / iterations) * 95 + 2.5;
      for (let i = 0; i < n; i++) {
        disp[i].x = 0;
        disp[i].y = 0;
      }

      // Coulomb-like repulsion + collision cushion.
      for (let i = 0; i < n; i++) {
        for (let j = i + 1; j < n; j++) {
          let dx = pos[i].x - pos[j].x;
          let dy = pos[i].y - pos[j].y;
          const distSq = dx * dx + dy * dy;
          let dist = Math.sqrt(distSq);
          if (dist < 0.01) {
            dx = ((i + 1) % 3) - 1 || 0.7;
            dy = ((j + 1) % 3) - 1 || -0.7;
            dist = Math.hypot(dx, dy);
          }
          const minSep = nodes[i].radius + nodes[j].radius + 32;
          let rep = (k * k) / Math.max(dist, 16);
          if (dist < minSep) {
            rep += (minSep - dist) * 2.2;
          }
          const fx = (dx / dist) * rep;
          const fy = (dy / dist) * rep;
          disp[i].x += fx;
          disp[i].y += fy;
          disp[j].x -= fx;
          disp[j].y -= fy;
        }
      }

      // Hooke spring attraction weighted by real Hebbian weight & coactivations.
      for (const edge of edges) {
        const i = edge.sourceNode.index;
        const j = edge.targetNode.index;
        const dx = pos[i].x - pos[j].x;
        const dy = pos[i].y - pos[j].y;
        const dist = Math.hypot(dx, dy) || 0.01;
        const weight = clamp(edge.data.weight || 0.05, 0.01, 1);
        const coacts = clamp(edge.data.coactivations || 1, 1, 20);
        const pullScale = 1 + weight * 2.6 + Math.log1p(coacts) * 0.35;
        const targetDist = clamp(128 - weight * 48, 66, 130);
        const force =
          ((dist - targetDist) / Math.max(k, 40)) * dist * 0.28 * pullScale;
        const fx = (dx / dist) * force;
        const fy = (dy / dist) * force;
        disp[i].x -= fx;
        disp[i].y -= fy;
        disp[j].x += fx;
        disp[j].y += fy;
      }

      // Gentle central gravity + hub pull keeps components compact & readable.
      for (let i = 0; i < n; i++) {
        const gravity = 0.065 + nodes[i].hubScore * 0.055;
        disp[i].x -= pos[i].x * gravity;
        disp[i].y -= pos[i].y * gravity;

        const dLen = Math.hypot(disp[i].x, disp[i].y);
        if (dLen > 0) {
          const step = Math.min(dLen, temp);
          pos[i].x += (disp[i].x / dLen) * step;
          pos[i].y += (disp[i].y / dLen) * step;
        }
      }
    }

    // Center around (0, 0).
    let cx = 0;
    let cy = 0;
    for (const p of pos) {
      cx += p.x;
      cy += p.y;
    }
    cx /= n;
    cy /= n;
    for (let i = 0; i < n; i++) {
      nodes[i].targetX = pos[i].x - cx;
      nodes[i].targetY = pos[i].y - cy;
    }
  }

  function computeTargetClusterBounds(nodes) {
    const byGroup = new Map();
    for (const node of nodes) {
      if (!node.parentId) continue;
      if (!byGroup.has(node.parentId)) {
        byGroup.set(node.parentId, []);
      }
      byGroup.get(node.parentId).push(node);
    }
    const boxes = [];
    for (const members of byGroup.values()) {
      let minX = Infinity;
      let minY = Infinity;
      let maxX = -Infinity;
      let maxY = -Infinity;
      for (const m of members) {
        minX = Math.min(minX, m.targetX - m.radius);
        minY = Math.min(minY, m.targetY - m.radius);
        maxX = Math.max(maxX, m.targetX + m.radius);
        maxY = Math.max(maxY, m.targetY + m.radius);
      }
      boxes.push({
        minX: minX - 36,
        minY: minY - 46,
        maxX: maxX + 36,
        maxY: maxY + 34,
      });
    }
    return boxes;
  }

  function computeTargetCameraForNodes(
    nodes,
    padding = 34,
    useCurrent = false,
  ) {
    if (!nodes.length || !engine.width || !engine.height) {
      return { x: engine.width / 2, y: engine.height / 2, zoom: 1 };
    }
    let minX = Infinity;
    let minY = Infinity;
    let maxX = -Infinity;
    let maxY = -Infinity;
    for (const node of nodes) {
      const nx = useCurrent ? node.x : node.targetX;
      const ny = useCurrent ? node.y : node.targetY;
      minX = Math.min(minX, nx - node.radius - 16);
      minY = Math.min(minY, ny - node.radius - 20);
      maxX = Math.max(maxX, nx + node.radius + 16);
      maxY = Math.max(maxY, ny + node.radius + 28);
    }
    if (!useCurrent && engine.layer !== "hebbian") {
      for (const box of computeTargetClusterBounds(nodes)) {
        minX = Math.min(minX, box.minX);
        minY = Math.min(minY, box.minY);
        maxX = Math.max(maxX, box.maxX);
        maxY = Math.max(maxY, box.maxY);
      }
    } else if (useCurrent && engine.clusterBoxes.length) {
      const ids = new Set(nodes.map((node) => node.id));
      for (const box of engine.clusterBoxes) {
        if (box.members.some((m) => ids.has(m.id))) {
          minX = Math.min(minX, box.x);
          minY = Math.min(minY, box.y);
          maxX = Math.max(maxX, box.x + box.w);
          maxY = Math.max(maxY, box.y + box.h);
        }
      }
    }

    const spanW = Math.max(60, maxX - minX);
    const spanH = Math.max(60, maxY - minY);
    const availW = Math.max(60, engine.width - padding * 2);
    const availH = Math.max(60, engine.height - padding * 2);
    const zoom = clamp(Math.min(availW / spanW, availH / spanH), 0.18, 2.2);
    const cx = (minX + maxX) / 2;
    const cy = (minY + maxY) / 2;
    return {
      x: engine.width / 2 - cx * zoom,
      y: engine.height / 2 - cy * zoom,
      zoom,
    };
  }

  function animateCameraTo(target, duration = 340) {
    if (prefersReducedMotion || duration <= 0 || !engine.width) {
      engine.cam = { ...target };
      engine.camTarget = { ...target };
      engine.camAnimActive = false;
      requestDraw();
      return;
    }
    engine.camFrom = { ...engine.cam };
    engine.camTarget = { ...target };
    engine.camAnimStart = performance.now();
    engine.camAnimDuration = duration;
    engine.camAnimActive = true;
    scheduleLoop();
  }

  function fitView(animate = true, padding = 34) {
    const visible = getTimelineVisibleNodes();
    const targetNodes = visible.length ? visible : engine.nodes;
    const target = computeTargetCameraForNodes(targetNodes, padding, false);
    animateCameraTo(target, animate ? 320 : 0);
  }

  function fitCluster(cluster, padding = 38) {
    if (!cluster?.members?.length) return;
    const visibleMembers = cluster.members.filter(isNodeVisibleInTimeline);
    const members = visibleMembers.length ? visibleMembers : cluster.members;
    let minX = Infinity;
    let minY = Infinity;
    let maxX = -Infinity;
    let maxY = -Infinity;
    for (const m of members) {
      minX = Math.min(minX, m.x - m.radius - 16);
      minY = Math.min(minY, m.y - m.radius - 26);
      maxX = Math.max(maxX, m.x + m.radius + 16);
      maxY = Math.max(maxY, m.y + m.radius + 24);
    }
    const spanW = Math.max(50, maxX - minX);
    const spanH = Math.max(50, maxY - minY);
    const availW = Math.max(60, engine.width - padding * 2);
    const availH = Math.max(60, engine.height - padding * 2);
    const zoom = clamp(Math.min(availW / spanW, availH / spanH), 0.25, 3.0);
    const cx = (minX + maxX) / 2;
    const cy = (minY + maxY) / 2;
    animateCameraTo(
      {
        x: engine.width / 2 - cx * zoom,
        y: engine.height / 2 - cy * zoom,
        zoom,
      },
      300,
    );
  }

  function centerOnNode(node) {
    if (!node || !engine.width || !engine.height) return;
    const zoom = Math.max(engine.cam.zoom, 0.85);
    animateCameraTo(
      {
        x: engine.width / 2 - node.x * zoom,
        y: engine.height / 2 - node.y * zoom,
        zoom,
      },
      260,
    );
  }

  function zoomAt(factor, screenX, screenY) {
    if (!engine.width || !engine.height) return;
    const cx = Number.isFinite(screenX) ? screenX : engine.width / 2;
    const cy = Number.isFinite(screenY) ? screenY : engine.height / 2;
    const nextZoom = clamp(engine.cam.zoom * factor, 0.16, 4.0);
    const worldX = (cx - engine.cam.x) / engine.cam.zoom;
    const worldY = (cy - engine.cam.y) / engine.cam.zoom;
    engine.cam = {
      zoom: nextZoom,
      x: cx - worldX * nextZoom,
      y: cy - worldY * nextZoom,
    };
    engine.camAnimActive = false;
    requestDraw();
  }

  function isNodeVisibleInTimeline(node) {
    return node.birthOrder < engine.visibleNodeCount;
  }

  function getTimelineVisibleNodes() {
    return engine.nodes.filter(isNodeVisibleInTimeline);
  }

  function getTimelineVisibleEdges() {
    return engine.edges.filter(
      (edge) =>
        isNodeVisibleInTimeline(edge.sourceNode) &&
        isNodeVisibleInTimeline(edge.targetNode),
    );
  }

  function syncActiveHebbianEdges() {
    const visibleEdges = getTimelineVisibleEdges();
    const hebbian = visibleEdges.filter(
      (edge) => edge.data.edge_kind === "hebbian",
    );
    hebbian.sort(
      (a, b) =>
        (b.data.weight || 0) - (a.data.weight || 0) ||
        (b.data.coactivations || 0) - (a.data.coactivations || 0),
    );
    engine.activeHebbianEdges = hebbian.slice(0, 18);
  }

  function setTimelinePercent(percent, isAuto = false) {
    const total = engine.orderedNodes.length;
    const clamped = clamp(Math.round(percent), 0, 100);
    const prevCount = engine.visibleNodeCount;
    engine.timelinePercent = clamped;
    if (!isAuto) {
      engine.playProgress = clamped;
    }
    engine.visibleNodeCount =
      total === 0
        ? 0
        : clamped >= 100
          ? total
          : clamped <= 0
            ? 0
            : Math.max(1, Math.round((clamped / 100) * total));

    const now = performance.now();
    if (!prefersReducedMotion && engine.visibleNodeCount > prevCount) {
      for (const node of engine.orderedNodes) {
        if (
          node.birthOrder >= prevCount &&
          node.birthOrder < engine.visibleNodeCount
        ) {
          node.bornAt = now;
        }
      }
      engine.popAnimUntil = now + 300;
      if (isAuto) {
        spawnEdgeBirthPulses(prevCount, engine.visibleNodeCount, now);
      }
    }

    syncActiveHebbianEdges();

    if (selectedNodeId) {
      const selected = engine.nodeById.get(selectedNodeId);
      if (selected && !isNodeVisibleInTimeline(selected)) {
        closeInspector();
      } else if (selected && engine.visibleNodeCount !== prevCount) {
        openInspector(selected);
      }
    }

    syncGrowthControls();
    if (shouldRunLoop()) {
      scheduleLoop();
    } else {
      requestDraw();
    }
  }

  function spawnEdgeBirthPulses(prevCount, nextCount, now) {
    if (prefersReducedMotion || !engine.edges.length) return;
    for (const edge of engine.edges) {
      if (edge.data.edge_kind !== "hebbian") continue;
      const srcBorn = edge.sourceNode.birthOrder;
      const dstBorn = edge.targetNode.birthOrder;
      const appearedNow =
        Math.max(srcBorn, dstBorn) >= prevCount &&
        Math.max(srcBorn, dstBorn) < nextCount;
      if (appearedNow && engine.pulses.length < 28) {
        const fromSource = srcBorn <= dstBorn;
        engine.pulses.push({
          edge,
          fromSource,
          start: now,
          duration: 1850,
          variant: "cyan",
        });
      }
    }
  }

  function triggerSelectionWave(node) {
    if (prefersReducedMotion || !node) return;
    const now = performance.now();
    const connected = engine.edges.filter(
      (edge) =>
        edge.data.edge_kind === "hebbian" &&
        isNodeVisibleInTimeline(edge.sourceNode) &&
        isNodeVisibleInTimeline(edge.targetNode) &&
        (edge.sourceNode === node || edge.targetNode === node),
    );
    if (!connected.length) return;
    connected.sort((a, b) => (b.data.weight || 0) - (a.data.weight || 0));
    connected.slice(0, 10).forEach((edge, idx) => {
      if (engine.pulses.length >= 32) return;
      engine.pulses.push({
        edge,
        fromSource: edge.sourceNode === node,
        start: now + idx * 90,
        duration: 1900,
        variant: "amber",
      });
    });
    engine.selectionWaveUntil = Math.max(engine.selectionWaveUntil, now + 2600);
    scheduleLoop();
  }

  function syncGrowthControls() {
    const bar = byId("bubble-growth-bar");
    const playBtn = byId("btn-bubble-growth-play");
    const scrubber = byId("bubble-growth-scrubber");
    const readout = byId("bubble-growth-readout");
    const pulseBtn = byId("btn-bubble-pulses");
    if (!bar || !playBtn || !scrubber || !readout || !pulseBtn) return;

    const totalNodes = engine.orderedNodes.length;
    const hasNodes = totalNodes > 0;
    const sample = isSample(graphData?.stats);
    const visNodes = engine.visibleNodeCount;
    const visibleEdges = getTimelineVisibleEdges();
    const allEdges = engine.edges;
    const totalHebbian = allEdges.filter(
      (edge) => edge.data.edge_kind === "hebbian",
    ).length;
    const visHebbian = visibleEdges.filter(
      (edge) => edge.data.edge_kind === "hebbian",
    ).length;

    let edgeSummary;
    if (sample) {
      edgeSummary = "Sample preview";
    } else if (engine.layer === "hebbian") {
      edgeSummary = `${visHebbian}/${totalHebbian} HeLa links`;
    } else if (engine.layer === "hybrid") {
      edgeSummary = `${visibleEdges.length}/${allEdges.length} links · ${visHebbian}/${totalHebbian} HeLa`;
    } else {
      edgeSummary = `${visibleEdges.length}/${allEdges.length} links`;
    }

    const readoutText = hasNodes
      ? `Showing ${visNodes}/${totalNodes} nodes · ${edgeSummary}`
      : "Showing 0/0 nodes · 0/0 HeLa links";
    const gemTotal = engine.overlayEdges.filter(
      (e) => e.data.edge_kind === "hidden_gem",
    ).length;
    const driftTotal = engine.overlayEdges.filter(
      (e) => e.data.edge_kind === "spatial_drift",
    ).length;
    const driftOutliers = engine.nodes.filter(
      (n) => (n.data.spatial_drift ?? 0) >= 0.52,
    ).length;
    const overlaySummary =
      engine.driftOverlayEnabled &&
      (gemTotal > 0 || driftTotal > 0 || driftOutliers > 0)
        ? ` · ${gemTotal} gems · ${driftTotal} drift`
        : "";
    readout.textContent = `${readoutText}${overlaySummary}`;

    scrubber.disabled = !hasNodes;
    scrubber.value = String(engine.timelinePercent);
    scrubber.style.setProperty("--attr-min", "0");
    scrubber.style.setProperty("--attr-max", "100");
    scrubber.style.setProperty(
      "--control-value",
      String(engine.timelinePercent),
    );
    scrubber.setAttribute("aria-valuetext", readoutText);

    playBtn.disabled = !hasNodes;
    // WCAG 2.2.2 + modern-web-guidance: never set aria-pressed when text switches Play/Pause.
    playBtn.removeAttribute("aria-pressed");
    playBtn.textContent = engine.isPlaying ? "Pause Growth" : "Play Growth";
    playBtn.classList.toggle("is-playing", engine.isPlaying);

    const hasHebbian = !sample && totalHebbian > 0;
    const pulsesAvailable = hasNodes && hasHebbian && !prefersReducedMotion;
    if (!pulsesAvailable && engine.pulsesEnabled) {
      engine.pulsesEnabled = false;
    }
    pulseBtn.disabled = !pulsesAvailable;
    pulseBtn.setAttribute("aria-pressed", String(engine.pulsesEnabled));
    pulseBtn.title = prefersReducedMotion
      ? "Signal pulses are disabled because Reduce Motion is enabled."
      : !hasHebbian
        ? "Switch to Used Together or Combined view to animate Hebbian pulses."
        : "Toggle gentle spreading activation pulses along Hebbian links";

    const driftBtn = byId("btn-bubble-drift-overlay");
    if (driftBtn) {
      const hasSpatialOverlay =
        !sample &&
        hasNodes &&
        (engine.overlayEdges.length > 0 ||
          engine.nodes.some((n) => (n.data.spatial_drift ?? 0) >= 0.52));
      if (!hasSpatialOverlay && engine.driftOverlayEnabled) {
        engine.driftOverlayEnabled = false;
      }
      driftBtn.disabled = !hasSpatialOverlay;
      driftBtn.setAttribute("aria-pressed", String(engine.driftOverlayEnabled));
      driftBtn.title = hasSpatialOverlay
        ? "Highlight 64-D FlyHash spatial drift outliers and unlinked hidden-gem semantic twins"
        : "No 64-D spatial drift or hidden-gem overlay signals are available for this map.";
    }
  }

  function toggleGrowthPlayback() {
    if (!engine.orderedNodes.length) return;
    if (engine.isPlaying) {
      stopGrowthPlayback(true);
      return;
    }
    if (engine.timelinePercent >= 100) {
      setTimelinePercent(0, false);
    }
    engine.playProgress = engine.timelinePercent;
    engine.isPlaying = true;
    engine.playLastTick = performance.now();
    syncGrowthControls();

    if (prefersReducedMotion) {
      // Discrete stepped timeline advancement with zero continuous motion.
      const stepSize = Math.max(
        4,
        Math.ceil(100 / Math.max(1, engine.orderedNodes.length)),
      );
      engine.playStepTimer = window.setInterval(() => {
        if (!engine.isPlaying || document.hidden || engine.contentSkipped)
          return;
        const next = Math.min(100, engine.timelinePercent + stepSize);
        setTimelinePercent(next, false);
        if (next >= 100) {
          stopGrowthPlayback(true);
        }
      }, 220);
      return;
    }
    scheduleLoop();
  }

  function stopGrowthPlayback(updateUi = true) {
    engine.isPlaying = false;
    if (engine.playStepTimer) {
      window.clearInterval(engine.playStepTimer);
      engine.playStepTimer = null;
    }
    if (updateUi) {
      syncGrowthControls();
      if (!shouldRunLoop()) stopLoop();
    }
  }

  function toggleSignalPulses() {
    if (prefersReducedMotion || !engine.activeHebbianEdges.length) {
      engine.pulsesEnabled = false;
      syncGrowthControls();
      return;
    }
    engine.pulsesEnabled = !engine.pulsesEnabled;
    if (engine.pulsesEnabled) {
      engine.pulseSpawnAccum = 0.65;
      scheduleLoop();
    } else if (!shouldRunLoop()) {
      engine.pulses = [];
      stopLoop();
      requestDraw();
    }
    syncGrowthControls();
  }

  function toggleDriftOverlay() {
    const hasOverlay =
      engine.overlayEdges.length > 0 ||
      engine.nodes.some((n) => (n.data.spatial_drift ?? 0) >= 0.52);
    if (!hasOverlay) {
      engine.driftOverlayEnabled = false;
      syncGrowthControls();
      return;
    }
    engine.driftOverlayEnabled = !engine.driftOverlayEnabled;
    syncGrowthControls();
    requestDraw();
  }

  function shouldRunLoop() {
    const backdrop = byId("bubble-map-modal-backdrop");
    if (
      !backdrop ||
      backdrop.hidden ||
      !engine.canvasEl ||
      !engine.nodes.length
    ) {
      return false;
    }
    if (document.hidden || engine.contentSkipped || engine.intersectionHidden) {
      return false;
    }
    const now = performance.now();
    if (engine.isPlaying && !prefersReducedMotion) return true;
    if (engine.morphActive || engine.camAnimActive) return true;
    if (!prefersReducedMotion && now < engine.popAnimUntil) return true;
    if (
      !prefersReducedMotion &&
      engine.activeHebbianEdges.length > 0 &&
      (engine.pulsesEnabled || now < engine.selectionWaveUntil)
    ) {
      return true;
    }
    return false;
  }

  function scheduleLoop() {
    if (engine.rafId || engine.inTick || !shouldRunLoop()) return;
    engine.lastFrameTime = performance.now();
    engine.rafId = window.requestAnimationFrame(tickFrame);
  }

  function stopLoop() {
    if (engine.rafId) {
      window.cancelAnimationFrame(engine.rafId);
      engine.rafId = 0;
    }
  }

  function requestDraw() {
    if (engine.rafId || engine.inTick) return;
    const backdrop = byId("bubble-map-modal-backdrop");
    if (!backdrop || backdrop.hidden || !engine.ctx) return;
    if (engine.contentSkipped || document.hidden) return;
    drawFrame(performance.now());
  }

  function spawnAmbientPulse(now) {
    const candidates = getAmbientPulseEdges();
    if (!candidates.length || engine.pulses.length >= 24) return;
    const focus =
      engine.nodeById.get(hoveredNodeId) ||
      engine.nodeById.get(selectedNodeId) ||
      null;
    const index = Math.floor(
      (now * 0.003 + engine.pulses.length) % candidates.length,
    );
    const edge = candidates[index];
    const fromSource = focus
      ? edge.sourceNode === focus ||
        (edge.targetNode !== focus &&
          edge.sourceNode.hubScore >= edge.targetNode.hubScore)
      : edge.sourceNode.hubScore >= edge.targetNode.hubScore;
    engine.pulses.push({
      edge,
      fromSource,
      start: now,
      duration: 2100, // < 0.5 Hz gentle drift, WCAG 2.3.1 compliant
      variant: focus ? "amber" : "cyan",
    });
  }

  function getAmbientPulseEdges() {
    const focusId = hoveredNodeId || selectedNodeId;
    if (focusId) {
      const focused = engine.activeHebbianEdges.filter(
        (edge) =>
          edge.sourceNode.id === focusId || edge.targetNode.id === focusId,
      );
      if (focused.length) return focused;
    }
    return engine.activeHebbianEdges;
  }

  function tickFrame(now) {
    engine.rafId = 0;
    if (!shouldRunLoop()) {
      drawFrame(now);
      return;
    }

    engine.inTick = true;
    try {
      const dt = clamp(
        (now - (engine.lastFrameTime || now)) / 1000,
        0.001,
        0.1,
      );
      engine.lastFrameTime = now;

      // 1. Advance timeline playback when active using a sub-percent accumulator.
      if (engine.isPlaying && !prefersReducedMotion) {
        const total = Math.max(1, engine.orderedNodes.length);
        const durationSec = clamp(3.6 + total * 0.055, 4.2, 7.8);
        engine.playProgress = Math.min(
          100,
          engine.playProgress + (dt / durationSec) * 100,
        );
        const quantized =
          engine.playProgress >= 100 ? 100 : Math.floor(engine.playProgress);
        if (quantized !== engine.timelinePercent) {
          setTimelinePercent(quantized, true);
        }
        if (engine.playProgress >= 100) {
          stopGrowthPlayback(true);
        }
      }

      // 2. Interpolate node morph positions.
      if (engine.morphActive) {
        const rawT = (now - engine.morphStart) / engine.morphDuration;
        const eased = easeOutCubic(rawT);
        for (const node of engine.nodes) {
          node.x = node.fromX + (node.targetX - node.fromX) * eased;
          node.y = node.fromY + (node.targetY - node.fromY) * eased;
        }
        if (rawT >= 1) {
          engine.morphActive = false;
        }
      }

      // 3. Interpolate camera motion.
      if (engine.camAnimActive) {
        const rawT =
          engine.camAnimDuration <= 0
            ? 1
            : (now - engine.camAnimStart) / engine.camAnimDuration;
        const eased = easeOutCubic(rawT);
        engine.cam.x =
          engine.camFrom.x + (engine.camTarget.x - engine.camFrom.x) * eased;
        engine.cam.y =
          engine.camFrom.y + (engine.camTarget.y - engine.camFrom.y) * eased;
        engine.cam.zoom =
          engine.camFrom.zoom +
          (engine.camTarget.zoom - engine.camFrom.zoom) * eased;
        if (rawT >= 1) {
          engine.camAnimActive = false;
        }
      }

      // 4. Advance gentle spreading-activation signal beads (< 1 Hz).
      if (!prefersReducedMotion) {
        if (
          (engine.pulsesEnabled || engine.isPlaying) &&
          engine.activeHebbianEdges.length > 0
        ) {
          engine.pulseSpawnAccum += dt;
          if (engine.pulseSpawnAccum >= 0.72) {
            engine.pulseSpawnAccum = 0;
            spawnAmbientPulse(now);
          }
        }
        engine.pulses = engine.pulses.filter(
          (pulse) =>
            now <= pulse.start + pulse.duration &&
            isNodeVisibleInTimeline(pulse.edge.sourceNode) &&
            isNodeVisibleInTimeline(pulse.edge.targetNode),
        );
      } else {
        engine.pulses = [];
      }

      drawFrame(now);
    } finally {
      engine.inTick = false;
    }

    if (shouldRunLoop() && !engine.rafId) {
      engine.rafId = window.requestAnimationFrame(tickFrame);
    }
  }

  function drawRoundedRect(ctx, x, y, w, h, r) {
    const radius = Math.min(r, w / 2, h / 2);
    if (typeof ctx.roundRect === "function") {
      ctx.beginPath();
      ctx.roundRect(x, y, w, h, radius);
      return;
    }
    ctx.beginPath();
    ctx.moveTo(x + radius, y);
    ctx.lineTo(x + w - radius, y);
    ctx.quadraticCurveTo(x + w, y, x + w, y + radius);
    ctx.lineTo(x + w, y + h - radius);
    ctx.quadraticCurveTo(x + w, y + h, x + w - radius, y + h);
    ctx.lineTo(x + radius, y + h);
    ctx.quadraticCurveTo(x, y + h, x, y + h - radius);
    ctx.lineTo(x, y + radius);
    ctx.quadraticCurveTo(x, y, x + radius, y);
    ctx.closePath();
  }

  function pointOnQuadratic(p0x, p0y, cpx, cpy, p1x, p1y, t) {
    const inv = 1 - t;
    return {
      x: inv * inv * p0x + 2 * inv * t * cpx + t * t * p1x,
      y: inv * inv * p0y + 2 * inv * t * cpy + t * t * p1y,
    };
  }

  function edgeControlPoint(edge) {
    const sx = edge.sourceNode.x;
    const sy = edge.sourceNode.y;
    const tx = edge.targetNode.x;
    const ty = edge.targetNode.y;
    const mx = (sx + tx) / 2;
    const my = (sy + ty) / 2;
    const dx = tx - sx;
    const dy = ty - sy;
    const len = Math.hypot(dx, dy) || 1;
    const nx = -dy / len;
    const ny = dx / len;
    return {
      x: mx + nx * edge.curveOffset,
      y: my + ny * edge.curveOffset,
    };
  }

  function drawFrame(now) {
    const ctx = engine.ctx;
    if (!ctx || !engine.width || !engine.height) return;
    const theme = engine.theme;

    ctx.setTransform(engine.dpr, 0, 0, engine.dpr, 0, 0);
    ctx.clearRect(0, 0, engine.width, engine.height);

    ctx.save();
    ctx.translate(engine.cam.x, engine.cam.y);
    ctx.scale(engine.cam.zoom, engine.cam.zoom);

    const visibleNodes = getTimelineVisibleNodes();
    const visibleEdges = getTimelineVisibleEdges();

    // 1. Cluster halos (spatial / hybrid views).
    engine.clusterBoxes = [];
    if (engine.layer !== "hebbian" && engine.clusters.length) {
      drawClusters(ctx, theme);
    }

    // 2. Edges (dimmed -> regular -> highlighted).
    drawEdges(ctx, theme, visibleEdges);

    // 2b. Optional 64-D FlyHash Spatial Drift & Hidden-Gem overlay.
    if (engine.driftOverlayEnabled && engine.overlayEdges.length) {
      drawDriftAndGemOverlay(ctx, theme, visibleNodes);
    }

    // 3. Spreading-activation signal beads along active Hebbian links.
    if (!prefersReducedMotion && engine.pulses.length) {
      drawPulses(ctx, now);
    }

    // 4. Bubbles + real hub rings + selection/match/hover indicators.
    drawNodes(ctx, theme, visibleNodes, now);

    // 5. Crisp labels above bubbles.
    drawLabels(ctx, theme, visibleNodes);

    ctx.restore();
  }

  function drawClusters(ctx, theme) {
    const fontScale = clamp(1 / Math.max(engine.cam.zoom, 0.35), 0.75, 2.2);
    for (const cluster of engine.clusters) {
      const members = cluster.members.filter(isNodeVisibleInTimeline);
      if (!members.length) continue;

      let minX = Infinity;
      let minY = Infinity;
      let maxX = -Infinity;
      let maxY = -Infinity;
      for (const m of members) {
        minX = Math.min(minX, m.x - m.radius);
        minY = Math.min(minY, m.y - m.radius);
        maxX = Math.max(maxX, m.x + m.radius);
        maxY = Math.max(maxY, m.y + m.radius);
      }
      const x = minX - 34;
      const y = minY - 44;
      const w = maxX - minX + 68;
      const h = maxY - minY + 78;

      engine.clusterBoxes.push({ cluster, x, y, w, h, members });

      ctx.save();
      drawRoundedRect(ctx, x, y, w, h, 18);
      if (cluster.placed) {
        ctx.fillStyle = "rgba(34, 211, 238, 0.08)";
        ctx.fill();
        ctx.lineWidth = 2 / Math.max(engine.cam.zoom, 0.6);
        ctx.strokeStyle = "rgba(34, 211, 238, 0.56)";
        ctx.stroke();
      } else {
        ctx.fillStyle = "rgba(135, 146, 163, 0.05)";
        ctx.fill();
        ctx.lineWidth = 1.6 / Math.max(engine.cam.zoom, 0.6);
        ctx.setLineDash([7, 5]);
        ctx.strokeStyle = "rgba(135, 146, 163, 0.50)";
        ctx.stroke();
      }
      ctx.restore();

      // Cluster title badge anchored at top center of hull.
      if (engine.cam.zoom >= 0.25) {
        ctx.save();
        const fontSize = Math.round(13 * fontScale);
        ctx.font = `700 ${fontSize}px ${theme.fontUi}`;
        const maxLabelW = Math.max(110, Math.min(w - 16, 260 * fontScale));
        const labelText = fitText(ctx, cluster.label, maxLabelW - 18);
        const textW = ctx.measureText(labelText).width;
        const pillW = textW + 20;
        const pillH = fontSize + 10;
        const px = x + w / 2 - pillW / 2;
        const py = y - pillH * 0.45;
        drawRoundedRect(ctx, px, py, pillW, pillH, 8);
        ctx.fillStyle = theme.pageBg;
        ctx.fill();
        ctx.lineWidth = 1.2 * fontScale;
        ctx.strokeStyle = cluster.placed
          ? "rgba(34, 211, 238, 0.5)"
          : "rgba(135, 146, 163, 0.4)";
        ctx.stroke();
        ctx.fillStyle = theme.text1;
        ctx.textAlign = "center";
        ctx.textBaseline = "middle";
        ctx.fillText(labelText, px + pillW / 2, py + pillH / 2 + 0.5);
        ctx.restore();
      }
    }
  }

  function drawEdges(ctx, theme, visibleEdges) {
    const ordered = [
      ...visibleEdges.filter((e) => e.isDimmed && !e.isHighlighted),
      ...visibleEdges.filter((e) => !e.isDimmed && !e.isHighlighted),
      ...visibleEdges.filter((e) => e.isHighlighted),
    ];

    for (const edge of ordered) {
      const kind = edge.data.edge_kind;
      const sx = edge.sourceNode.x;
      const sy = edge.sourceNode.y;
      const tx = edge.targetNode.x;
      const ty = edge.targetNode.y;
      const cp = edgeControlPoint(edge);

      ctx.save();
      ctx.beginPath();
      ctx.moveTo(sx, sy);
      ctx.quadraticCurveTo(cp.x, cp.y, tx, ty);

      let color = theme.steel;
      let baseAlpha = 0.46;
      if (kind === "spatial_cosine") {
        color = theme.cyan;
        baseAlpha = 0.66;
      } else if (kind === "topological") {
        color = theme.accent;
        baseAlpha = 0.62;
        ctx.setLineDash([6, 5]);
      } else if (edge.isHighlighted) {
        color = theme.amber;
      }

      if (edge.isHighlighted) {
        ctx.globalAlpha = 0.95;
        ctx.lineWidth = Math.max(2.6, (edge.data.width || 2) * 1.2);
      } else if (edge.isDimmed) {
        ctx.globalAlpha = 0.1;
        ctx.lineWidth = Math.max(1, (edge.data.width || 1.6) * 0.85);
      } else {
        ctx.globalAlpha = baseAlpha;
        ctx.lineWidth = clamp(edge.data.width || 1.8, 1.1, 6.5);
      }

      ctx.strokeStyle = color;
      ctx.stroke();
      ctx.restore();
    }
  }

  function drawDriftAndGemOverlay(ctx, theme, visibleNodes) {
    const visibleIds = new Set(visibleNodes.map((n) => n.id));
    for (const edge of engine.overlayEdges) {
      if (
        !visibleIds.has(edge.sourceNode.id) ||
        !visibleIds.has(edge.targetNode.id)
      ) {
        continue;
      }
      const isGem = edge.data.edge_kind === "hidden_gem";
      const sx = edge.sourceNode.x;
      const sy = edge.sourceNode.y;
      const tx = edge.targetNode.x;
      const ty = edge.targetNode.y;
      const cp = edgeControlPoint(edge);

      ctx.save();
      ctx.beginPath();
      ctx.moveTo(sx, sy);
      ctx.quadraticCurveTo(cp.x, cp.y, tx, ty);
      ctx.strokeStyle = isGem ? theme.amber : theme.rose;
      ctx.globalAlpha = isGem ? 0.85 : 0.78;
      ctx.lineWidth = isGem ? 2.2 : 2.0;
      ctx.setLineDash(isGem ? [8, 5] : [3, 5]);
      ctx.stroke();

      if (isGem) {
        const mid = pointOnQuadratic(sx, sy, cp.x, cp.y, tx, ty, 0.5);
        ctx.setLineDash([]);
        ctx.beginPath();
        ctx.moveTo(mid.x, mid.y - 4.5);
        ctx.lineTo(mid.x + 4.5, mid.y);
        ctx.lineTo(mid.x, mid.y + 4.5);
        ctx.lineTo(mid.x - 4.5, mid.y);
        ctx.closePath();
        ctx.fillStyle = theme.amber;
        ctx.fill();
      }
      ctx.restore();
    }
  }

  function drawPulses(ctx, now) {
    for (const pulse of engine.pulses) {
      const raw = (now - pulse.start) / pulse.duration;
      if (raw < 0 || raw > 1) continue;
      const edge = pulse.edge;
      const cp = edgeControlPoint(edge);
      const t = pulse.fromSource ? raw : 1 - raw;
      const pos = pointOnQuadratic(
        edge.sourceNode.x,
        edge.sourceNode.y,
        cp.x,
        cp.y,
        edge.targetNode.x,
        edge.targetNode.y,
        t,
      );
      const envelope = Math.sin(Math.PI * raw);
      const sprite =
        pulse.variant === "amber"
          ? engine.sprites.pulseAmber
          : engine.sprites.pulseCyan;
      const r = 11 + (edge.data.weight || 0.05) * 6;
      ctx.save();
      ctx.globalAlpha = 0.88 * envelope;
      ctx.drawImage(sprite, pos.x - r, pos.y - r, r * 2, r * 2);
      ctx.restore();
    }
  }

  function drawNodes(ctx, theme, visibleNodes, now) {
    const ordered = [
      ...visibleNodes.filter(
        (n) => n.isDimmed && !n.isSelected && n.id !== hoveredNodeId,
      ),
      ...visibleNodes.filter(
        (n) => !n.isDimmed && !n.isSelected && n.id !== hoveredNodeId,
      ),
      ...visibleNodes.filter((n) => n.id === hoveredNodeId && !n.isSelected),
      ...visibleNodes.filter((n) => n.isSelected),
    ];

    for (const node of ordered) {
      const isHovered = node.id === hoveredNodeId;
      let popScale = 1;
      if (!prefersReducedMotion && node.bornAt > 0 && now - node.bornAt < 260) {
        const pt = (now - node.bornAt) / 260;
        popScale = 0.55 + 0.45 * easeOutCubic(pt);
      }

      const r = node.radius * popScale;
      const sprite =
        engine.sprites[node.data.display_tier] || engine.sprites.source;
      const drawHalf = r * (SPRITE_HALF / SPRITE_BODY_RADIUS);

      ctx.save();
      ctx.globalAlpha =
        node.isDimmed && !isHovered && !node.isSelected ? 0.16 : 1;

      // Subtle hub halo sprite behind active hubs (zero shadowBlur).
      if (node.hubScore >= 0.32 || node.degree >= 2) {
        const haloR = r * (2.05 + node.hubScore * 0.55);
        ctx.save();
        ctx.globalAlpha *= 0.45 + node.hubScore * 0.35;
        ctx.drawImage(
          engine.sprites.hub,
          node.x - haloR,
          node.y - haloR,
          haloR * 2,
          haloR * 2,
        );
        ctx.restore();
      }

      // Stamp pre-rendered tier bubble sprite.
      ctx.drawImage(
        sprite,
        node.x - drawHalf,
        node.y - drawHalf,
        drawHalf * 2,
        drawHalf * 2,
      );

      // Real hub telemetry arc scaled by retrievals & degree.
      if ((node.data.retrievals ?? 0) > 0 || node.degree > 0) {
        const arcR = r + 4.5;
        const sweep = Math.PI * (0.45 + node.hubScore * 1.45);
        ctx.save();
        ctx.beginPath();
        ctx.arc(node.x, node.y, arcR, -Math.PI / 2, -Math.PI / 2 + sweep);
        ctx.lineWidth = 1.6;
        ctx.strokeStyle =
          node.hubScore >= 0.5 ? theme.amber : "rgba(34, 211, 238, 0.72)";
        ctx.globalAlpha *= 0.42 + node.hubScore * 0.48;
        ctx.stroke();
        ctx.restore();
      }

      // Unplaced dashed outer marker.
      if (engine.layer !== "hebbian" && !hasPlacement(node.data)) {
        ctx.save();
        ctx.beginPath();
        ctx.arc(node.x, node.y, r + 1.5, 0, Math.PI * 2);
        ctx.lineWidth = 1.6;
        ctx.setLineDash([4, 3]);
        ctx.strokeStyle = theme.steel;
        ctx.stroke();
        ctx.restore();
      }

      // Search match highlight.
      if (node.isMatch) {
        ctx.beginPath();
        ctx.arc(node.x, node.y, r + 3.5, 0, Math.PI * 2);
        ctx.lineWidth = 3;
        ctx.strokeStyle = theme.cyan;
        ctx.stroke();
      }

      // 64-D FlyHash spatial drift outlier & hidden-gem indicator rings.
      if (engine.driftOverlayEnabled) {
        const driftVal = Number(node.data.spatial_drift ?? 0);
        if (driftVal >= 0.52) {
          ctx.save();
          ctx.beginPath();
          ctx.arc(node.x, node.y, r + 6.5, 0, Math.PI * 2);
          ctx.lineWidth = 2.1;
          ctx.setLineDash([4, 4]);
          ctx.strokeStyle = theme.rose;
          ctx.stroke();
          ctx.restore();
        } else if ((node.data.hidden_gem_count ?? 0) > 0) {
          ctx.save();
          ctx.beginPath();
          ctx.arc(node.x, node.y, r + 6.0, 0, Math.PI * 2);
          ctx.lineWidth = 2.0;
          ctx.strokeStyle = theme.amber;
          ctx.stroke();
          ctx.restore();
        }
      }

      // Hover ring.
      if (isHovered && !node.isSelected) {
        ctx.beginPath();
        ctx.arc(node.x, node.y, r + 4.5, 0, Math.PI * 2);
        ctx.lineWidth = 2.4;
        ctx.strokeStyle = theme.text1;
        ctx.stroke();
      }

      // Selection ring.
      if (node.isSelected) {
        ctx.beginPath();
        ctx.arc(node.x, node.y, r + 4.5, 0, Math.PI * 2);
        ctx.lineWidth = 3.2;
        ctx.strokeStyle = theme.amber;
        ctx.stroke();
      }

      ctx.restore();
    }
  }

  function fitText(ctx, text, maxWidth) {
    if (!text) return "";
    if (ctx.measureText(text).width <= maxWidth) return text;
    let out = text;
    while (out.length > 1 && ctx.measureText(out + "…").width > maxWidth) {
      out = out.slice(0, -1);
    }
    return out + "…";
  }

  function drawLabels(ctx, theme, visibleNodes) {
    const zoom = engine.cam.zoom;
    const dense = visibleNodes.length > 28 && zoom < 0.5;
    const invZoom = clamp(1 / Math.max(zoom, 0.42), 0.78, 1.8);
    const fontSize = Math.round(11.5 * invZoom);
    ctx.font = `600 ${fontSize}px ${theme.fontUi}`;
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";

    const prioritized = [...visibleNodes].sort((a, b) => {
      const aImp = a.isSelected || a.id === hoveredNodeId || a.isMatch ? 1 : 0;
      const bImp = b.isSelected || b.id === hoveredNodeId || b.isMatch ? 1 : 0;
      if (bImp !== aImp) return bImp - aImp;
      return b.hubScore - a.hubScore;
    });
    const placedBoxes = [];
    const padGap = 4 * invZoom;

    for (const node of prioritized) {
      const important =
        node.isSelected || node.id === hoveredNodeId || node.isMatch;
      if (node.isDimmed && !important) continue;
      if (dense && !important && node.hubScore < 0.45) continue;

      const label = fitText(ctx, node.data.label, 128 * invZoom);
      if (!label) continue;
      const textW = ctx.measureText(label).width;
      const padX = 5 * invZoom;
      const boxH = fontSize + 5 * invZoom;
      const boxW = textW + padX * 2;
      const lx = node.x;
      const ly = node.y + node.radius + 7 * invZoom + boxH / 2;
      const left = lx - boxW / 2;
      const top = ly - boxH / 2;
      const right = left + boxW;
      const bottom = top + boxH;

      if (!important) {
        const overlaps = placedBoxes.some(
          (b) =>
            left < b.right + padGap &&
            right + padGap > b.left &&
            top < b.bottom + padGap &&
            bottom + padGap > b.top,
        );
        if (overlaps) continue;
      }
      placedBoxes.push({ left, top, right, bottom });

      ctx.save();
      drawRoundedRect(
        ctx,
        lx - boxW / 2,
        ly - boxH / 2,
        boxW,
        boxH,
        5 * invZoom,
      );
      ctx.fillStyle = "rgba(6, 7, 10, 0.84)";
      ctx.fill();
      if (important) {
        ctx.lineWidth = 1 * invZoom;
        ctx.strokeStyle = node.isSelected ? theme.amber : theme.cyan;
        ctx.stroke();
      }
      ctx.fillStyle = theme.text1;
      ctx.fillText(label, lx, ly + 0.4);
      ctx.restore();
    }
  }

  function screenToWorld(sx, sy) {
    return {
      x: (sx - engine.cam.x) / engine.cam.zoom,
      y: (sy - engine.cam.y) / engine.cam.zoom,
    };
  }

  function worldToScreen(wx, wy) {
    return {
      x: wx * engine.cam.zoom + engine.cam.x,
      y: wy * engine.cam.zoom + engine.cam.y,
    };
  }

  function hitTestNode(sx, sy) {
    const world = screenToWorld(sx, sy);
    const visible = getTimelineVisibleNodes();
    // Reverse order of importance so top-most node wins.
    const candidates = [
      ...visible.filter((n) => n.isSelected),
      ...visible.filter((n) => n.id === hoveredNodeId && !n.isSelected),
      ...visible
        .filter((n) => !n.isDimmed && !n.isSelected && n.id !== hoveredNodeId)
        .reverse(),
      ...visible
        .filter((n) => n.isDimmed && !n.isSelected && n.id !== hoveredNodeId)
        .reverse(),
    ];
    for (const node of candidates) {
      const minWorldHit = 14 / Math.max(engine.cam.zoom, 0.25);
      const hitR = Math.max(node.radius + 4, minWorldHit);
      const dx = world.x - node.x;
      const dy = world.y - node.y;
      if (dx * dx + dy * dy <= hitR * hitR) {
        return node;
      }
    }
    return null;
  }

  function hitTestCluster(sx, sy) {
    if (engine.layer === "hebbian" || !engine.clusterBoxes.length) return null;
    const world = screenToWorld(sx, sy);
    for (let i = engine.clusterBoxes.length - 1; i >= 0; i--) {
      const box = engine.clusterBoxes[i];
      if (
        world.x >= box.x &&
        world.x <= box.x + box.w &&
        world.y >= box.y &&
        world.y <= box.y + box.h
      ) {
        return box.cluster;
      }
    }
    return null;
  }

  function updateTooltip(node) {
    const tip = engine.tooltipEl;
    if (!tip) return;
    if (!node) {
      tip.hidden = true;
      tip.textContent = "";
      return;
    }
    const sample = isSample(graphData?.stats);
    const tier = String(node.data.display_tier || "source").toUpperCase();
    const parts = [node.data.label, tier];
    if (!sample) {
      const retrievals = node.data.retrievals ?? 0;
      parts.push(
        `${retrievals} ${retrievals === 1 ? "retrieval" : "retrievals"}`,
      );
      parts.push(`${node.degree} ${node.degree === 1 ? "link" : "links"}`);
    }
    if (node.parentLabel && engine.layer !== "hebbian") {
      parts.push(node.parentLabel);
    }
    tip.textContent = parts.join(" · ");
    tip.hidden = false;
  }

  function resizeCanvas() {
    if (!engine.container || !engine.canvasEl) return;
    const rect = engine.container.getBoundingClientRect();
    const width = Math.max(1, Math.round(rect.width));
    const height = Math.max(1, Math.round(rect.height));
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    if (
      width === engine.width &&
      height === engine.height &&
      dpr === engine.dpr
    ) {
      return;
    }
    const hadSize = engine.width > 0 && engine.height > 0;
    engine.width = width;
    engine.height = height;
    engine.dpr = dpr;
    engine.canvasEl.width = Math.max(1, Math.round(width * dpr));
    engine.canvasEl.height = Math.max(1, Math.round(height * dpr));
    if (!hadSize && engine.nodes.length) {
      fitView(false);
    } else {
      requestDraw();
    }
  }

  function attachCanvasObservers(container) {
    if (window.ResizeObserver) {
      engine.resizeObserver = new window.ResizeObserver(() => resizeCanvas());
      engine.resizeObserver.observe(container);
    }
    engine.contentVisibilityHandler = (event) => {
      engine.contentSkipped = Boolean(event.skipped);
      if (engine.contentSkipped) {
        stopLoop();
      } else if (shouldRunLoop()) {
        scheduleLoop();
      } else {
        requestDraw();
      }
    };
    container.addEventListener(
      "contentvisibilityautostatechange",
      engine.contentVisibilityHandler,
    );

    if (
      !("contentVisibility" in document.documentElement.style) &&
      window.IntersectionObserver
    ) {
      engine.intersectionObserver = new window.IntersectionObserver(
        (entries) => {
          const entry = entries[0];
          if (!entry) return;
          engine.intersectionHidden = !entry.isIntersecting;
          if (engine.intersectionHidden) {
            stopLoop();
          } else if (shouldRunLoop()) {
            scheduleLoop();
          } else {
            requestDraw();
          }
        },
        { rootMargin: "200px" },
      );
      engine.intersectionObserver.observe(container);
    }
  }

  function attachCanvasEvents(canvasEl) {
    canvasEl.addEventListener(
      "wheel",
      (event) => {
        event.preventDefault();
        const rect = canvasEl.getBoundingClientRect();
        const sx = event.clientX - rect.left;
        const sy = event.clientY - rect.top;
        const factor = event.deltaY < 0 ? 1.14 : 0.88;
        zoomAt(factor, sx, sy);
      },
      { passive: false },
    );

    canvasEl.addEventListener("pointerdown", (event) => {
      if (event.button !== 0) return;
      engine.suppressNextClick = false;
      canvasEl.setPointerCapture?.(event.pointerId);
      engine.dragState = {
        pointerId: event.pointerId,
        startX: event.clientX,
        startY: event.clientY,
        camStartX: engine.cam.x,
        camStartY: engine.cam.y,
        moved: false,
      };
    });

    canvasEl.addEventListener("pointermove", (event) => {
      const rect = canvasEl.getBoundingClientRect();
      const sx = event.clientX - rect.left;
      const sy = event.clientY - rect.top;

      if (engine.dragState && engine.dragState.pointerId === event.pointerId) {
        const dx = event.clientX - engine.dragState.startX;
        const dy = event.clientY - engine.dragState.startY;
        if (Math.hypot(dx, dy) > 4) {
          engine.dragState.moved = true;
          engine.camAnimActive = false;
          engine.cam.x = engine.dragState.camStartX + dx;
          engine.cam.y = engine.dragState.camStartY + dy;
          canvasEl.style.cursor = "grabbing";
          requestDraw();
          return;
        }
      }

      const hit = hitTestNode(sx, sy);
      const nextHover = hit ? hit.id : "";
      if (nextHover !== hoveredNodeId) {
        hoveredNodeId = nextHover;
        updateTooltip(hit);
        refreshHighlighting();
      }
      canvasEl.style.cursor = hit
        ? "pointer"
        : hitTestCluster(sx, sy)
          ? "zoom-in"
          : "grab";
    });

    const endDrag = (event) => {
      if (!engine.dragState || engine.dragState.pointerId !== event.pointerId) {
        return;
      }
      if (engine.dragState.moved) {
        engine.suppressNextClick = true;
        setTimeout(() => {
          engine.suppressNextClick = false;
        }, 0);
      }
      engine.dragState = null;
      canvasEl.style.cursor = hoveredNodeId ? "pointer" : "grab";
    };
    canvasEl.addEventListener("pointerup", endDrag);
    canvasEl.addEventListener("pointercancel", endDrag);

    canvasEl.addEventListener("pointerleave", () => {
      if (hoveredNodeId) {
        hoveredNodeId = "";
        updateTooltip(null);
        refreshHighlighting();
      }
    });

    canvasEl.addEventListener("click", (event) => {
      if (engine.suppressNextClick) {
        engine.suppressNextClick = false;
        return;
      }
      const rect = canvasEl.getBoundingClientRect();
      const sx = event.clientX - rect.left;
      const sy = event.clientY - rect.top;
      const hitNode = hitTestNode(sx, sy);
      if (hitNode) {
        selectNode(hitNode);
        triggerSelectionWave(hitNode);
        return;
      }
      const hitCluster = hitTestCluster(sx, sy);
      if (hitCluster) {
        fitCluster(hitCluster);
        return;
      }
      closeInspector();
    });

    canvasEl.addEventListener("dblclick", (event) => {
      const rect = canvasEl.getBoundingClientRect();
      const sx = event.clientX - rect.left;
      const sy = event.clientY - rect.top;
      if (!hitTestNode(sx, sy) && !hitTestCluster(sx, sy)) {
        fitView(true);
      }
    });
  }

  function exposeDebugSurface(container) {
    container.__anisguardBubbleGraph = {
      getState() {
        return {
          renderer: "canvas-2d",
          layout: engine.layer,
          zoom: engine.cam.zoom,
          pan: { x: engine.cam.x, y: engine.cam.y },
          timelinePercent: engine.timelinePercent,
          visibleNodeCount: engine.visibleNodeCount,
          totalNodeCount: engine.orderedNodes.length,
          visibleEdgeCount: getTimelineVisibleEdges().length,
          totalEdgeCount: engine.edges.length,
          isPlaying: engine.isPlaying,
          pulsesEnabled: engine.pulsesEnabled,
          reducedMotion: prefersReducedMotion,
          rafActive: Boolean(engine.rafId),
          nodes: engine.nodes.map((node) => ({
            id: node.id,
            position: { x: node.x, y: node.y },
            target: { x: node.targetX, y: node.targetY },
            parentLabel: node.parentLabel,
            clusterSimilarity: node.data.cluster_similarity ?? null,
            visible: isNodeVisibleInTimeline(node),
          })),
          edgeKinds: getTimelineVisibleEdges().map(
            (edge) => edge.data.edge_kind,
          ),
        };
      },
      getNodeScreenPoint(nodeId) {
        const node = engine.nodeById.get(nodeId);
        if (!node) return null;
        return worldToScreen(node.x, node.y);
      },
      getClusterScreenPoint(clusterLabel) {
        const box = engine.clusterBoxes.find(
          (item) => item.cluster.label === clusterLabel,
        );
        if (!box) return null;
        // Top-left padding point inside the cluster halo away from node centers.
        return worldToScreen(box.x + 14, box.y + 14);
      },
    };
  }

  function ensureCanvasStage() {
    const stage = byId("bubble-map-canvas");
    if (!stage) return null;

    let container = byId("bubble-map-graph");
    if (!container) {
      container = document.createElement("div");
      container.id = "bubble-map-graph";
      stage.prepend(container);
    }

    if (!engine.canvasEl || !container.contains(engine.canvasEl)) {
      container.replaceChildren();
      const canvasEl = document.createElement("canvas");
      canvasEl.className = "bubble-map-2d-canvas";
      canvasEl.setAttribute("aria-hidden", "true");

      const tip = document.createElement("div");
      tip.className = "bubble-canvas-tooltip";
      tip.hidden = true;

      container.append(canvasEl, tip);
      engine.container = container;
      engine.canvasEl = canvasEl;
      engine.ctx = canvasEl.getContext("2d", { alpha: true });
      engine.tooltipEl = tip;
      engine.theme = readThemeTokens(stage);
      engine.sprites = buildSpriteAtlas(engine.theme);

      attachCanvasObservers(container);
      attachCanvasEvents(canvasEl);
      exposeDebugSurface(container);
    }

    resizeCanvas();
    return container;
  }

  function destroyGraph() {
    stopGrowthPlayback(false);
    stopLoop();
    engine.morphActive = false;
    engine.camAnimActive = false;
    engine.pulses = [];
    engine.selectionWaveUntil = 0;
    engine.nodes = [];
    engine.nodeById = new Map();
    engine.orderedNodes = [];
    engine.edges = [];
    engine.activeHebbianEdges = [];
    engine.clusters = [];
    engine.clusterBoxes = [];
    hoveredNodeId = "";

    if (engine.resizeObserver) {
      engine.resizeObserver.disconnect();
      engine.resizeObserver = null;
    }
    if (engine.intersectionObserver) {
      engine.intersectionObserver.disconnect();
      engine.intersectionObserver = null;
    }
    if (engine.container && engine.contentVisibilityHandler) {
      engine.container.removeEventListener(
        "contentvisibilityautostatechange",
        engine.contentVisibilityHandler,
      );
      engine.contentVisibilityHandler = null;
    }
    if (engine.container) {
      delete engine.container.__anisguardBubbleGraph;
      engine.container.replaceChildren();
      engine.container.remove();
    }
    engine.container = null;
    engine.canvasEl = null;
    engine.ctx = null;
    engine.tooltipEl = null;
    engine.width = 0;
    engine.height = 0;
    syncGrowthControls();
  }

  async function openBubbleMap(event) {
    const backdrop = byId("bubble-map-modal-backdrop");
    if (!backdrop || !backdrop.hidden || sourceOpenPending) return;
    lastFocusedElement = event?.currentTarget || document.activeElement;
    ensureGrowthBar();
    backdrop.removeAttribute("inert");
    backdrop.hidden = false;

    setGraphStatus("Loading memory network…");
    updateLayoutOptions(null);
    updateStatsBar();
    updateViewMode();
    closeInspector();
    syncGrowthControls();
    byId("btn-bubble-map-close")?.focus();
    stateAgeTimer = window.setInterval(() => {
      if (graphData) updateStateSummary();
    }, 60_000);
    await refreshBubbleMap();
  }

  async function refreshBubbleMap() {
    if (graphRequest || anchorReviewRequest) return;
    const request = new window.AbortController();
    graphRequest = request;
    const repo = getActiveRepoScope();
    const hadGraph = Boolean(graphData);
    const status = byId("bubble-refresh-status");
    const preferredView = hadGraph
      ? byId("bubble-layout-select").value
      : undefined;
    status.textContent = hadGraph ? "Reading saved state…" : "";
    if (!hadGraph)
      byId("bubble-state-summary").textContent = "Reading saved brain state…";
    updateRefreshControls();
    try {
      const refreshed = await fetchAndRenderGraph(
        repo,
        request.signal,
        preferredView,
      );
      if (refreshed && hadGraph) status.textContent = "Map refreshed.";
    } catch (err) {
      if (request.signal.aborted) return;
      if (hadGraph) {
        status.textContent = `Refresh failed. Showing the last loaded map. ${err.message}`;
      } else {
        byId("bubble-state-summary").textContent =
          "Saved brain state unavailable";
        setGraphStatus("Could not load the memory map. " + err.message);
      }
    } finally {
      if (graphRequest === request) {
        graphRequest = null;
        updateRefreshControls();
      }
    }
  }

  function updateRefreshControls() {
    byId("btn-bubble-refresh").disabled = Boolean(
      graphRequest || anchorReviewRequest,
    );
    byId("btn-bubble-reanchor").disabled = Boolean(graphRequest);
  }

  function setCanvasExpanded(expanded) {
    const isExpanded = Boolean(expanded);
    const modal = byId("bubble-map-modal");
    const backdrop = byId("bubble-map-modal-backdrop");
    const btn = byId("btn-bubble-canvas-expand");
    modal?.classList.toggle("is-canvas-expanded", isExpanded);
    backdrop?.classList.toggle("is-canvas-expanded", isExpanded);
    if (btn) {
      btn.setAttribute("aria-pressed", String(isExpanded));
      btn.textContent = isExpanded ? "SHOW CONTROLS" : "EXPAND CANVAS";
      btn.title = isExpanded
        ? "Restore search, tier filters, and view selector"
        : "Collapse top filter rows and expand the neural network canvas";
    }
    if (engine.canvasEl) {
      window.requestAnimationFrame(() => {
        resizeCanvas();
        if (engine.nodes.length) fitView(!prefersReducedMotion, 26);
      });
    }
  }

  function closeBubbleMap() {
    const backdrop = byId("bubble-map-modal-backdrop");
    if (!backdrop || backdrop.hidden) return;
    setCanvasExpanded(false);
    graphRequest?.abort();
    graphRequest = null;
    graphData = null;
    window.clearInterval(stateAgeTimer);
    stateAgeTimer = null;
    byId("bubble-refresh-status").textContent = "";
    closeAnchorReview(false);
    byId("btn-bubble-reanchor").hidden = true;
    byId("bubble-anchor-maintenance-status").hidden = true;
    destroyGraph();
    updateStatsBar();
    backdrop.setAttribute("inert", "");
    backdrop.hidden = true;
    closeInspector();
    if (lastFocusedElement?.isConnected)
      lastFocusedElement.focus({ preventScroll: true });
    lastFocusedElement = null;
  }

  function setGraphStatus(message) {
    const loading = byId("bubble-map-loading");
    loading.textContent = message;
    loading.style.display = message ? "flex" : "none";
  }

  async function fetchAndRenderGraph(repo, signal, preferredView) {
    const query = new window.URLSearchParams({
      dir: repo,
      limit: "90",
      view: "spatial",
    });
    const resp = await fetch(`/api/hela-graph?${query}`, {
      signal,
      headers: { "X-AnisGuard-Token": window.__ANISGUARD_TOKEN__ || "" },
    });
    const data = await resp.json();
    if (signal.aborted || repo !== getActiveRepoScope()) return false;

    if (!resp.ok || !data.success) {
      throw new Error(data.error || "Failed to fetch HeLa graph data");
    }
    if (repo && data.repo_scope !== repo) {
      throw new Error("The graph belongs to a different project.");
    }

    updateStatsBar(data.stats);
    graphData = data;
    updateStateSummary();
    byId("btn-bubble-reanchor").hidden = data.anchor_maintenance !== true;
    const maintenance = byId("bubble-anchor-maintenance-status");
    maintenance.textContent =
      data.anchor_maintenance_status === "malformed"
        ? "Saved anchor repair is unavailable because the graph contains invalid records."
        : "";
    maintenance.hidden = !maintenance.textContent;
    const layer = updateLayoutOptions(data, preferredView);
    if (!data.nodes.length) {
      destroyGraph();
      closeInspector();
      setGraphStatus(
        "No recorded memory associations for this folder yet. Select a shielded project repository in Active Project above (or run Deploy Shield and query it once) to populate this map.",
      );
    } else {
      renderGraph(layer);
    }
    return true;
  }

  function closeAnchorReview(restoreFocus = true) {
    anchorReviewRequest?.abort();
    anchorReviewRequest = null;
    anchorReview = null;
    updateRefreshControls();
    byId("bubble-reanchor-review").hidden = true;
    const button = byId("btn-bubble-reanchor");
    button.setAttribute("aria-expanded", "false");
    if (restoreFocus && !button.hidden) button.focus({ preventScroll: true });
  }

  function showAnchorMoves(rows, button, review) {
    rows.replaceChildren();
    for (const move of review.moves) {
      const row = document.createElement("li");
      row.textContent = `${move.from.path}:${move.from.line} → ${move.to.path}:${move.to.line}`;
      rows.append(row);
    }
    rows.hidden = button.hidden = !review.moves.length;
  }

  async function refreshAnchors(action) {
    const repo = graphData?.repo_scope;
    if (!graphData?.anchor_maintenance || repo !== getActiveRepoScope()) return;
    if (anchorReviewRequest || (action === "apply" && !anchorReview)) return;

    const request = new window.AbortController();
    anchorReviewRequest = request;
    updateRefreshControls();
    const panel = byId("bubble-reanchor-review");
    const status = byId("bubble-reanchor-status");
    const apply = byId("btn-bubble-reanchor-apply");
    const rows = byId("bubble-reanchor-moves");
    const close = byId("btn-bubble-reanchor-close");
    panel.hidden = false;
    byId("btn-bubble-reanchor").setAttribute("aria-expanded", "true");
    apply.hidden = true;
    rows.hidden = true;
    rows.replaceChildren();
    status.textContent =
      action === "preview"
        ? "Checking saved memory anchors…"
        : "Saving reviewed anchor changes…";
    close.focus({ preventScroll: true });
    const body = { repo_scope: repo, action };
    const submitted = action === "apply" ? anchorReview : null;
    if (submitted) body.preview_id = submitted.preview_id;
    anchorReview = null;

    try {
      const response = await fetch("/api/hela-graph/reanchor-stale", {
        method: "POST",
        signal: request.signal,
        headers: {
          "Content-Type": "application/json",
          "X-AnisGuard-Token": window.__ANISGUARD_TOKEN__ || "",
        },
        body: JSON.stringify(body),
      });
      const data = await response.json();
      if (request.signal.aborted || repo !== getActiveRepoScope()) return;
      if (!response.ok || !data.success)
        throw new Error(data.error || "Anchor repair failed.");
      if (action === "preview") {
        if (data.repo_scope !== repo)
          throw new Error("The anchor review belongs to a different project.");
        const held = data.held.length;
        const unresolved = Object.values(data.unresolved).reduce(
          (total, count) => total + count,
          0,
        );
        status.textContent = [
          data.moves.length
            ? `${data.moves.length} verified changes in ${data.target}. Saving preserves a recovery copy.`
            : "No anchor changes can be saved for the displayed records.",
          held
            ? `${held} verified moves are held because the graph already uses their identities or keeps historical references.`
            : "",
          unresolved
            ? `${unresolved} memory records are still unresolved or excluded.`
            : "",
        ]
          .filter(Boolean)
          .join(" ");
        apply.textContent = "Apply reviewed changes";
        showAnchorMoves(rows, apply, data);
        if (data.moves.length) {
          anchorReview = data;
        }
        return;
      }
      status.textContent = `${data.applied_count} anchor changes saved. Recovery receipt ${data.receipt}.`;
      try {
        await fetchAndRenderGraph(
          repo,
          request.signal,
          byId("bubble-layout-select").value,
        );
      } catch (error) {
        if (!request.signal.aborted)
          status.textContent += ` The map could not reload. ${error.message}`;
      }
    } catch (error) {
      if (!request.signal.aborted) {
        status.textContent = error.message;
        if (submitted) {
          anchorReview = submitted;
          apply.textContent = "Retry reviewed changes";
          showAnchorMoves(rows, apply, submitted);
        }
      }
    } finally {
      if (anchorReviewRequest === request) {
        anchorReviewRequest = null;
        updateRefreshControls();
      }
    }
  }

  function updateLayoutOptions(data, preferredView) {
    const select = byId("bubble-layout-select");
    const sample = isSample(data?.stats);
    const available =
      !sample &&
      data?.spatial?.status === "available" &&
      data.nodes.some(({ data: item }) => hasPlacement(item));
    select.value = available ? preferredView || "spatial" : "hebbian";
    select.disabled = sample || !data?.nodes.length;
    for (const option of select.options) {
      option.disabled = option.value !== "hebbian" && !available;
      option.textContent =
        sample && option.value === "hebbian"
          ? "Sample layout"
          : mapViewLabels[option.value];
    }
    byId("bubble-layout-status").textContent = sample
      ? "Sample preview. No recorded memory history is available for this folder yet — select a shielded project repository in Active Project above (or run Deploy Shield) to inspect its real memory graph."
      : data && !available
        ? `Topic grouping unavailable. ${data.spatial?.reason || "This graph has no topic placements."}`
        : "";
    byId("bubble-map-legend").hidden = true;
    updateRecordOptions([]);
    return select.value;
  }

  function renderGraph(layer) {
    ensureGrowthBar();
    const stage = byId("bubble-map-canvas");
    stage.dataset.layout = layer;
    const priorSelection = selectedNodeId;
    const hadRenderedNodes = engine.nodes.length > 0;
    closeInspector();
    ensureCanvasStage();
    setGraphStatus("");
    stopGrowthPlayback(false);

    const model = buildGraphModel(layer);
    engine.layer = layer;
    engine.nodes = model.nodes;
    engine.nodeById = model.nodeById;
    engine.orderedNodes = model.orderedNodes;
    engine.edges = model.edges;
    engine.overlayEdges = model.overlayEdges;
    engine.clusters = model.clusters;
    engine.pulses = [];
    engine.timelinePercent = 100;
    engine.playProgress = 100;
    engine.visibleNodeCount = model.orderedNodes.length;
    syncActiveHebbianEdges();

    updateRecordOptions(graphData.nodes);
    updateMapLegend(layer);
    updateStatsBar({
      ...graphData.stats,
      rendered_nodes: model.nodes.length,
      rendered_edges: model.edges.length,
    });

    if (hadRenderedNodes && !prefersReducedMotion) {
      engine.morphStart = performance.now();
      engine.morphDuration = 420;
      engine.morphActive = true;
      fitView(true);
    } else {
      for (const node of engine.nodes) {
        node.x = node.targetX;
        node.y = node.targetY;
      }
      engine.morphActive = false;
      fitView(false);
    }

    syncGrowthControls();

    const previouslySelected = engine.nodeById.get(priorSelection);
    if (previouslySelected) {
      selectNode(previouslySelected);
    } else {
      refreshHighlighting();
    }
    if (shouldRunLoop()) {
      scheduleLoop();
    } else {
      requestDraw();
    }
  }

  function updateMapLegend(layer) {
    const legend = byId("bubble-map-legend");
    legend.hidden = isSample(graphData.stats);
    if (legend.hidden) return;
    for (const item of legend.children) {
      item.hidden = !layerEdges[layer].includes(item.dataset.edgeKind);
    }
    const description = mapViewDescriptions[layer];
    const status = byId("bubble-layout-status");
    if (graphData.spatial?.status !== "available") {
      status.textContent = `${description} Topic grouping is unavailable for this graph.`;
      return;
    }
    const { dimensions, qualified_nodes, unplaced_nodes } = graphData.spatial;
    if (layer === "hebbian") {
      status.textContent = description;
    } else {
      const placed = `${qualified_nodes} of ${qualified_nodes + unplaced_nodes} records placed`;
      const coverage =
        currentViewMode === "technical"
          ? `${placed} using ${dimensions}-D content comparisons.`
          : `${placed}.`;
      status.textContent = `${description} ${coverage}`;
    }
  }

  function connectedEdgesForNode(node) {
    return engine.edges.filter(
      (edge) =>
        (edge.sourceNode === node || edge.targetNode === node) &&
        isNodeVisibleInTimeline(edge.sourceNode) &&
        isNodeVisibleInTimeline(edge.targetNode),
    );
  }

  function selectNode(node) {
    if (!node) return;
    if (!isNodeVisibleInTimeline(node)) {
      const neededPct = Math.ceil(
        ((node.birthOrder + 1) / Math.max(1, engine.orderedNodes.length)) * 100,
      );
      setTimelinePercent(neededPct);
    }
    selectedNodeId = node.id;
    byId("bubble-record-select").value = selectedNodeId;
    refreshHighlighting();
    openInspector(node);
  }

  function openInspector(node) {
    const inspector = byId("bubble-node-inspector");
    const data = node.data;
    const sample = isSample(graphData.stats);
    const connectedEdges = connectedEdgesForNode(node);
    inspector.hidden = false;

    byId("inspector-node-title").textContent = data.label;
    const original =
      data.anchor_status === "reanchored_read_view"
        ? data.recorded_anchor
        : null;
    const saved = original
      ? ` • Verified current location, saved at ${original.path}:${original.line}`
      : "";
    byId("inspector-node-path").textContent =
      `${sample ? "Example path " : ""}${data.path}:${data.line}${saved}`;
    byId("btn-bubble-open-source").hidden = sample || !canOpenSource(data);

    const badge = byId("inspector-tier-badge");
    badge.textContent = data.display_tier.toUpperCase();
    badge.className = `badge-tier tier-${data.display_tier}`;

    const spatialAvailable =
      !sample &&
      (graphData.spatial?.status === "available" || data.placement_reason);
    byId("inspector-spatial-metrics").hidden = !spatialAvailable;
    const placed = hasPlacement(data);
    const cluster = data.cluster_label || "Source placement";
    const unplaced = "This record has no source placement.";
    const reason = placementReasons[data.placement_reason] || "";
    updateEverydayInspector(data, connectedEdges, sample, placed, reason);
    byId("inspector-spatial-cluster").textContent = placed ? cluster : unplaced;
    const similarity = Number.isFinite(data.cluster_similarity)
      ? ` • Cluster similarity ${data.cluster_similarity.toFixed(3)}`
      : "";
    const driftNote = Number.isFinite(data.spatial_drift)
      ? ` • 64-D drift ${data.spatial_drift.toFixed(3)}`
      : "";
    const gemNote =
      (data.hidden_gem_count ?? 0) > 0
        ? ` • ${data.hidden_gem_count} hidden gem${data.hidden_gem_count === 1 ? "" : "s"}`
        : "";
    let basis = "";
    if (data.placement_basis === "memory_record") {
      const [start, end] = data.memory_record_lines;
      basis = ` • Current memory record, lines ${start}–${end}`;
    } else if (data.placement_basis === "source_line") {
      basis = ` • Current source text around line ${data.line}`;
    }
    byId("inspector-spatial-details").textContent = placed
      ? `Map position (${data.spatial_x.toFixed(1)}, ${data.spatial_y.toFixed(1)})${similarity}${driftNote}${gemNote} • ${data.tree_distance_neighbor_count ?? 0} tree neighbors${basis}`
      : reason;

    byId("inspector-stat-retrievals").textContent = sample
      ? "—"
      : (data.retrievals ?? 0);
    byId("inspector-stat-coacts").textContent = sample
      ? "—"
      : (data.coactivations ?? 0);

    const edgeList = byId("inspector-edge-list");
    edgeList.replaceChildren();
    connectedEdges.forEach((edge) => {
      const ed = edge.data;
      const other =
        edge.sourceNode === node ? edge.targetNode : edge.sourceNode;
      const li = document.createElement("li");
      const label = document.createElement("span");
      label.textContent = other.data.label;
      const metric = document.createElement("code");
      if (ed.edge_kind === "spatial_cosine") {
        metric.textContent = `Cosine ${ed.similarity.toFixed(3)}`;
      } else if (ed.edge_kind === "topological") {
        metric.textContent = `Tree distance ${ed.tree_distance}`;
      } else {
        metric.textContent = `Hebbian w=${ed.weight} (×${ed.coactivations})`;
      }
      li.append(label, metric);
      edgeList.append(li);
    });
    if (!connectedEdges.length) {
      const li = document.createElement("li");
      li.textContent = sample
        ? "No recorded links."
        : "No linked records in this view.";
      edgeList.append(li);
    }
  }

  function updateEverydayInspector(data, edges, sample, placed, reason) {
    byId("inspector-everyday-desc").textContent = sample
      ? "This is a sample bubble."
      : data.plain_excerpt ||
        "No verified excerpt is available for this location.";
    byId("inspector-record-role").textContent =
      data.record_role_hint || data.everyday_desc || "A saved project record.";
    byId("inspector-everyday-spatial").textContent = placed
      ? data.cluster_reason ||
        "Placed by comparing the text of current records."
      : reason || "There is no topic placement for this record.";
    const keywords = byId("inspector-shared-keywords");
    const shared = data.cluster_shared_keywords || [];
    const group = data.cluster_keywords || [];
    keywords.textContent = shared.length
      ? `Shared words · ${shared.join(", ")}`
      : group.length
        ? `Group keywords · ${group.join(", ")}`
        : "";
    keywords.hidden = !keywords.textContent;
    renderEverydayNeighbors(data, edges, sample);
  }

  function describeRelationship(edge, left, right) {
    if (edge.edge_kind === "spatial_cosine") {
      return `Similar topic (${Math.round(edge.similarity * 100)}%)`;
    }
    if (edge.edge_kind === "topological") {
      if (edge.tree_distance === 0) return "Same file";
      return left.path.split("/").slice(0, -1).join("/") ===
        right.path.split("/").slice(0, -1).join("/")
        ? "Same folder"
        : "Nearby file location";
    }
    const count = edge.recorded_together_count;
    if (!Number.isSafeInteger(count)) return "Saved retrieval link";
    return `Retrieved together ${count.toLocaleString()} ${count === 1 ? "time" : "times"}`;
  }

  function renderEverydayNeighbors(selected, edges, sample) {
    const list = byId("inspector-everyday-edges");
    const neighbors = new Map();
    const neighborIds = new Set();
    const byKind = { spatial_cosine: [], topological: [], hebbian: [] };
    edges.forEach((edge) => {
      const data = edge.data;
      const otherNode =
        edge.sourceNode.id === selected.id ? edge.targetNode : edge.sourceNode;
      neighborIds.add(otherNode.id);
      if (byKind[data.edge_kind]) {
        byKind[data.edge_kind].push({ data, other: otherNode.data });
      }
    });
    byKind.spatial_cosine.sort((a, b) => b.data.similarity - a.data.similarity);
    byKind.topological.sort(
      (a, b) => a.data.tree_distance - b.data.tree_distance,
    );
    byKind.hebbian.sort(
      (a, b) =>
        (b.data.recorded_together_count ?? 0) -
        (a.data.recorded_together_count ?? 0),
    );
    for (const matches of Object.values(byKind)) {
      for (const { data, other } of matches.slice(0, 3)) {
        if (!neighbors.has(other.id))
          neighbors.set(other.id, { label: other.label, links: [] });
        neighbors
          .get(other.id)
          .links.push(describeRelationship(data, selected, other));
      }
    }
    list.replaceChildren();
    for (const { label, links } of neighbors.values()) {
      const row = document.createElement("li");
      const name = document.createElement("strong");
      const details = document.createElement("span");
      name.textContent = label;
      details.textContent = links.join(" · ");
      row.append(name, details);
      list.append(row);
    }
    const count = neighborIds.size;
    byId("inspector-everyday-connections").textContent = sample
      ? "This preview has no recorded connections."
      : count
        ? `${count} linked ${count === 1 ? "record" : "records"} in this view.`
        : "No linked records in this view.";
  }

  function canOpenSource(data) {
    return (
      /^[a-f0-9]{64}$/.test(data?.source_sha256 || "") &&
      Number.isInteger(data.line) &&
      data.line > 0
    );
  }

  async function openSelectedSource() {
    const node = engine.nodeById.get(selectedNodeId);
    const data = node?.data;
    const repo = graphData?.repo_scope;
    if (
      isSample(graphData?.stats) ||
      repo !== getActiveRepoScope() ||
      !canOpenSource(data)
    )
      return;
    const proof = {
      repo_scope: repo,
      path: data.path,
      line: data.line,
      sha256: data.source_sha256,
      from_work_tree: true,
      require_anchor: true,
    };
    const notice = byId("source-map-launch-status");
    sourceOpenPending = true;
    try {
      notice.hidden = true;
      closeBubbleMap();
      if (window.AnisGuardFlowMap?.openSource) {
        await window.AnisGuardFlowMap.openSource(proof);
      } else {
        await window.openProjectFlow(repo, false, proof);
      }
    } catch (error) {
      if (repo !== getActiveRepoScope()) return;
      notice.textContent = `Source Lens could not open ${data.path}. ${error.message}`;
      notice.hidden = false;
    } finally {
      sourceOpenPending = false;
    }
  }

  function closeInspector() {
    byId("bubble-node-inspector").hidden = true;
    byId("bubble-record-select").value = "";
    selectedNodeId = "";
    refreshHighlighting();
  }

  function updateRecordOptions(nodes) {
    const select = byId("bubble-record-select");
    select.replaceChildren(new window.Option("Choose a record", ""));
    const ordered = [...nodes].sort(({ data: left }, { data: right }) => {
      const placesFirst =
        Number(hasPlacement(right)) - Number(hasPlacement(left));
      return (
        placesFirst ||
        left.path.localeCompare(right.path) ||
        left.line - right.line
      );
    });
    const records = ordered.map(
      ({ data }) => new window.Option(`${data.path}:${data.line}`, data.id),
    );
    select.append(...records);
    select.disabled = !nodes.length;
  }

  function updateStatsBar(stats = {}) {
    const sample = isSample(stats);
    if (byId("bubble-stat-nodes"))
      byId("bubble-stat-nodes").textContent = stats.rendered_nodes ?? "—";
    if (byId("bubble-stat-edges"))
      byId("bubble-stat-edges").textContent = sample
        ? "—"
        : (stats.rendered_edges ?? "—");
    if (byId("bubble-stat-retrievals"))
      byId("bubble-stat-retrievals").textContent = sample
        ? "—"
        : (stats.total_retrievals ?? "—");
    if (byId("bubble-stat-source"))
      byId("bubble-stat-source").textContent = sample
        ? "Sample layout"
        : (stats.source ?? "—");
  }

  function stateAge(timestamp) {
    const elapsed = Math.floor((Date.now() - timestamp) / 60_000);
    if (elapsed < 0) return new Date(timestamp).toLocaleString();
    if (elapsed === 0) return "less than a minute ago";
    if (elapsed < 60) return relativeTime.format(-elapsed, "minute");
    const hours = Math.floor(elapsed / 60);
    if (hours < 24) return relativeTime.format(-hours, "hour");
    return relativeTime.format(-Math.floor(hours / 24), "day");
  }

  function updateStateSummary() {
    const { stats, state_updated_at: stamp } = graphData;
    const summary = byId("bubble-state-summary");
    if (isSample(stats)) {
      summary.textContent = "Sample preview · No saved brain state";
      return;
    }
    const count = stats.total_retrievals;
    const retrievals = Number.isSafeInteger(count)
      ? ` · ${count.toLocaleString()} recorded ${count === 1 ? "retrieval" : "retrievals"}`
      : "";
    const timestamp = Date.parse(stamp);
    if (!Number.isFinite(timestamp)) {
      summary.textContent = `Saved brain state · Update time unavailable${retrievals}`;
      return;
    }
    const time = document.createElement("time");
    time.dateTime = stamp;
    time.title = stamp;
    time.textContent = stateAge(timestamp);
    summary.replaceChildren("Saved brain state · Updated ", time, retrievals);
  }

  function applyTierFilter(tier) {
    currentTierFilter = tier;
    document.querySelectorAll(".bubble-filter-btn").forEach((btn) => {
      const active = btn.dataset.tier === tier;
      btn.classList.toggle("is-active", active);
      btn.setAttribute("aria-pressed", String(active));
    });
    refreshHighlighting();
  }

  function refreshHighlighting() {
    if (!engine.nodes.length) return;
    const query = byId("bubble-search-input").value.trim().toLowerCase();
    const activeFocusId = selectedNodeId || hoveredNodeId;
    const relatedIds = new Set();
    const highlightedEdgeIds = new Set();

    if (activeFocusId) {
      relatedIds.add(activeFocusId);
      for (const edge of engine.edges) {
        if (
          edge.sourceNode.id === activeFocusId ||
          edge.targetNode.id === activeFocusId
        ) {
          highlightedEdgeIds.add(edge.id);
          relatedIds.add(edge.sourceNode.id);
          relatedIds.add(edge.targetNode.id);
        }
      }
    }

    for (const node of engine.nodes) {
      const data = node.data;
      const match = [
        data.label,
        data.path,
        data.display_tier,
        data.cluster_label,
      ].some((value) => value?.toLowerCase().includes(query));
      const tierMatch =
        currentTierFilter === "all" || data.display_tier === currentTierFilter;
      node.isSelected = data.id === selectedNodeId;
      node.isMatch = Boolean(query && match && tierMatch);
      node.isDimmed =
        (!tierMatch ||
          !match ||
          (Boolean(activeFocusId) && !relatedIds.has(data.id))) &&
        data.id !== activeFocusId;
    }

    for (const edge of engine.edges) {
      edge.isHighlighted = highlightedEdgeIds.has(edge.id);
      edge.isDimmed =
        !edge.isHighlighted &&
        (edge.sourceNode.isDimmed || edge.targetNode.isDimmed);
    }

    requestDraw();
  }

  function toggleViewMode() {
    currentViewMode = currentViewMode === "everyday" ? "technical" : "everyday";
    window.localStorage.setItem(modeKey, currentViewMode);
    updateViewMode();
  }

  function updateViewMode() {
    const btn = byId("btn-bubble-mode-toggle");
    if (btn) {
      btn.textContent = `MODE: ${currentViewMode.toUpperCase()}`;
      btn.setAttribute("data-mode", currentViewMode);
    }

    const everydayView = byId("inspector-view-everyday");
    const technicalView = byId("inspector-view-technical");
    if (everydayView) everydayView.hidden = currentViewMode !== "everyday";
    if (technicalView) technicalView.hidden = currentViewMode !== "technical";
    if (engine.nodes.length && graphData)
      updateMapLegend(byId("bubble-layout-select").value);
  }

  function handleReducedMotionChange(event) {
    prefersReducedMotion = Boolean(event.matches);
    if (prefersReducedMotion) {
      engine.pulsesEnabled = false;
      engine.pulses = [];
      engine.selectionWaveUntil = 0;
      if (engine.morphActive) {
        engine.morphActive = false;
        for (const node of engine.nodes) {
          node.x = node.targetX;
          node.y = node.targetY;
        }
      }
      if (engine.camAnimActive) {
        engine.camAnimActive = false;
        engine.cam = { ...engine.camTarget };
      }
      if (engine.isPlaying) {
        stopGrowthPlayback(true);
      } else {
        syncGrowthControls();
      }
      stopLoop();
      requestDraw();
    } else {
      syncGrowthControls();
    }
  }

  function initListeners() {
    ensureGrowthBar();

    if (reducedMotionQuery) {
      if (typeof reducedMotionQuery.addEventListener === "function") {
        reducedMotionQuery.addEventListener(
          "change",
          handleReducedMotionChange,
        );
      } else if (typeof reducedMotionQuery.addListener === "function") {
        reducedMotionQuery.addListener(handleReducedMotionChange);
      }
    }

    document.addEventListener("visibilitychange", () => {
      if (document.hidden) {
        stopLoop();
      } else if (shouldRunLoop()) {
        scheduleLoop();
      } else {
        requestDraw();
      }
    });

    byId("btn-open-bubble-map")?.addEventListener("click", openBubbleMap);
    byId("btn-card-rag-bubble-map")?.addEventListener("click", openBubbleMap);
    document.addEventListener("anisguard:active-project-changed", () => {
      closeBubbleMap();
    });

    byId("btn-bubble-map-close")?.addEventListener("click", closeBubbleMap);
    byId("btn-bubble-canvas-expand")?.addEventListener("click", () => {
      const modal = byId("bubble-map-modal");
      setCanvasExpanded(!modal?.classList.contains("is-canvas-expanded"));
    });
    byId("btn-bubble-refresh")?.addEventListener("click", refreshBubbleMap);
    byId("btn-bubble-reanchor")?.addEventListener("click", () =>
      refreshAnchors("preview"),
    );
    byId("btn-bubble-reanchor-apply")?.addEventListener("click", () =>
      refreshAnchors("apply"),
    );
    byId("btn-bubble-reanchor-close")?.addEventListener("click", () =>
      closeAnchorReview(),
    );
    byId("btn-inspector-close")?.addEventListener("click", () => {
      closeInspector();
      byId("bubble-record-select").focus();
    });
    byId("btn-bubble-open-source")?.addEventListener(
      "click",
      openSelectedSource,
    );

    byId("bubble-map-modal-backdrop")?.addEventListener("click", (e) => {
      if (e.target === byId("bubble-map-modal-backdrop")) {
        closeBubbleMap();
      }
    });

    document.addEventListener(
      "keydown",
      (e) => {
        const backdrop = byId("bubble-map-modal-backdrop");
        if (!backdrop || backdrop.hidden) return;
        if (e.key === "Escape") {
          e.preventDefault();
          e.stopPropagation();
          closeBubbleMap();
        } else if (e.key === "Tab") {
          const controls = Array.from(
            backdrop.querySelectorAll(
              "button:not(:disabled), input:not(:disabled), select:not(:disabled), summary, [tabindex='0']",
            ),
          ).filter((control) => control.getClientRects().length > 0);
          const active = document.activeElement;
          const first = controls[0];
          const last = controls[controls.length - 1];
          if (
            !controls.includes(active) ||
            (e.shiftKey ? active === first : active === last)
          ) {
            e.preventDefault();
            (e.shiftKey ? last : first)?.focus();
          }
        }
      },
      { capture: true },
    );

    byId("btn-bubble-mode-toggle")?.addEventListener("click", toggleViewMode);

    const searchInput = byId("bubble-search-input");
    searchInput?.addEventListener("input", refreshHighlighting);
    byId("btn-bubble-search-clear")?.addEventListener("click", () => {
      if (searchInput) {
        searchInput.value = "";
        refreshHighlighting();
      }
    });

    byId("bubble-layout-select")?.addEventListener("change", (e) => {
      if (graphData) renderGraph(e.target.value);
    });
    byId("bubble-record-select")?.addEventListener("change", (e) => {
      const node = engine.nodeById.get(e.target.value);
      if (node) {
        selectNode(node);
        centerOnNode(node);
      } else {
        closeInspector();
      }
    });

    document.querySelectorAll(".bubble-filter-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        applyTierFilter(btn.getAttribute("data-tier"));
      });
    });
    applyTierFilter(currentTierFilter);

    byId("btn-bubble-zoom-in")?.addEventListener("click", () => {
      if (engine.nodes.length) zoomAt(1.25);
    });
    byId("btn-bubble-zoom-out")?.addEventListener("click", () => {
      if (engine.nodes.length) zoomAt(0.8);
    });
    byId("btn-bubble-fit")?.addEventListener("click", () => {
      if (engine.nodes.length) fitView(true, 30);
    });
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", initListeners);
  } else {
    initListeners();
  }
})();
