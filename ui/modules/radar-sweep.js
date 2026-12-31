// AnisGuard UI Module: Canvas Radar Sweep Animation (extracted from ui/app.js)

function signalRadar(type, detail = {}) {
  document.dispatchEvent(
    new CustomEvent("anisguard:radar-signal", {
      detail: { type, ...detail },
    }),
  );
}

// Radar Canvas Sweep Animation Class
const radarInstances = new WeakMap();

class RadarSweep {
  constructor(canvasId) {
    this.canvas = document.getElementById(canvasId);
    radarInstances.get(this.canvas)?.destroy();
    radarInstances.set(this.canvas, this);
    this.ctx = this.canvas.getContext("2d");
    this.width = this.canvas.width;
    this.height = this.canvas.height;
    this.centerX = this.width / 2;
    this.centerY = this.height / 2;
    this.radius = Math.min(this.width, this.height) / 2 - 2;
    this.angle = 0;
    this.blips = [];
    this.tracks = [];
    this.timerHandle = null;
    this.running = false;
    this.destroyed = false;
    this.suspended = false;
    this.inViewport = false;
    this.lastFrameAt = null;
    // Twelve frames per second keeps the ambient sweep smooth without letting
    // decorative work compete with backend/tests on a busy developer machine.
    this.frameIntervalMs = 1000 / 12;
    this.sweepDurationMs = 5000;
    this.reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)");
    this.activityIndicator = this.canvas.closest(".guided-radar");
    this.render = () => {
      this.timerHandle = null;
      if (!this.running) return;
      if (!this.isVisible()) {
        this.stop();
        return;
      }
      const startedAt = performance.now();
      const frameElapsedMs = startedAt - this.lastFrameAt;
      this.lastFrameAt = startedAt;
      this.angle =
        (this.angle + (frameElapsedMs / this.sweepDurationMs) * Math.PI * 2) %
        (Math.PI * 2);
      this.drawRadar(frameElapsedMs);
      const elapsed = performance.now() - startedAt;
      this.timerHandle = window.setTimeout(
        this.render,
        Math.max(0, this.frameIntervalMs - elapsed),
      );
    };
    this.handleVisibility = () => this.refresh();
    this.handlePageHide = () => {
      this.suspended = true;
      this.stop();
    };
    this.handlePageShow = () => {
      this.suspended = false;
      this.refresh();
    };
    this.handleSignal = (event) => {
      const { type, ...detail } = event.detail || {};
      this.signal(type, detail);
    };
    document.addEventListener("visibilitychange", this.handleVisibility);
    document.addEventListener("anisguard:view-change", this.handleVisibility);
    document.addEventListener("anisguard:radar-signal", this.handleSignal);
    window.addEventListener("pagehide", this.handlePageHide);
    window.addEventListener("pageshow", this.handlePageShow);
    this.reducedMotion.addEventListener("change", this.handleVisibility);
    this.observer = new window.IntersectionObserver(([entry]) => {
      this.inViewport = entry.isIntersecting;
      this.refresh();
    });
    this.observer.observe(this.canvas);
  }

  isVisible() {
    const bounds = this.canvas.getBoundingClientRect();
    const intersectsViewport =
      bounds.bottom > 0 &&
      bounds.right > 0 &&
      bounds.top < window.innerHeight &&
      bounds.left < window.innerWidth;
    return (
      !this.destroyed &&
      !this.suspended &&
      !document.hidden &&
      this.inViewport &&
      intersectsViewport &&
      this.canvas.isConnected &&
      !this.canvas.closest("[hidden]")
    );
  }

  refresh() {
    if (!this.isVisible()) {
      this.stop();
      return;
    }
    if (this.reducedMotion.matches) {
      this.stop();
      this.drawRadar();
      return;
    }
    this.start();
  }

  start() {
    if (!this.isVisible() || this.reducedMotion.matches) return;
    if (this.running) return;
    this.running = true;
    this.lastFrameAt = performance.now();
    this.render();
  }

  stop() {
    this.running = false;
    if (this.timerHandle !== null) window.clearTimeout(this.timerHandle);
    this.timerHandle = null;
    this.lastFrameAt = null;
  }

  destroy() {
    this.stop();
    this.destroyed = true;
    this.observer.disconnect();
    document.removeEventListener("visibilitychange", this.handleVisibility);
    document.removeEventListener(
      "anisguard:view-change",
      this.handleVisibility,
    );
    document.removeEventListener("anisguard:radar-signal", this.handleSignal);
    window.removeEventListener("pagehide", this.handlePageHide);
    window.removeEventListener("pageshow", this.handlePageShow);
    this.reducedMotion.removeEventListener("change", this.handleVisibility);
    if (radarInstances.get(this.canvas) === this) {
      radarInstances.delete(this.canvas);
    }
  }

  drawRadar(frameElapsedMs = 0) {
    // Clear background with translucent dark tint to create trailing effect
    this.ctx.fillStyle = "rgba(13, 15, 20, 0.08)";
    this.ctx.fillRect(0, 0, this.width, this.height);

    // Draw grid rings
    this.ctx.strokeStyle = "rgba(74, 222, 128, 0.15)";
    this.ctx.lineWidth = 1;

    // Ring 1 (outer)
    this.ctx.beginPath();
    this.ctx.arc(this.centerX, this.centerY, this.radius, 0, Math.PI * 2);
    this.ctx.stroke();

    // Ring 2 (mid)
    this.ctx.beginPath();
    this.ctx.arc(
      this.centerX,
      this.centerY,
      this.radius * 0.66,
      0,
      Math.PI * 2,
    );
    this.ctx.stroke();

    // Ring 3 (inner)
    this.ctx.beginPath();
    this.ctx.arc(
      this.centerX,
      this.centerY,
      this.radius * 0.33,
      0,
      Math.PI * 2,
    );
    this.ctx.stroke();

    // Canvas and the guided wedge share one clock; hidden displays do no work.
    this.activityIndicator?.style.setProperty(
      "--radar-angle",
      `${this.angle}rad`,
    );

    // Draw sweep line
    let sweepX = this.centerX + Math.cos(this.angle) * this.radius;
    let sweepY = this.centerY + Math.sin(this.angle) * this.radius;

    this.ctx.strokeStyle = "rgba(74, 222, 128, 0.5)";
    this.ctx.lineWidth = 1.5;
    this.ctx.beginPath();
    this.ctx.moveTo(this.centerX, this.centerY);
    this.ctx.lineTo(sweepX, sweepY);
    this.ctx.stroke();

    // Draw trailing sweep wedge
    this.ctx.fillStyle = "rgba(74, 222, 128, 0.02)";
    this.ctx.beginPath();
    this.ctx.moveTo(this.centerX, this.centerY);
    this.ctx.arc(
      this.centerX,
      this.centerY,
      this.radius,
      this.angle - 0.25,
      this.angle,
    );
    this.ctx.lineTo(this.centerX, this.centerY);
    this.ctx.fill();

    // Update and draw blips
    const sweptAngle = (frameElapsedMs / this.sweepDurationMs) * Math.PI * 2;
    this.blips.forEach((blip) => {
      // Find difference in angles
      let diff = this.angle - blip.angle;
      // Wrap difference
      if (diff < 0) diff += Math.PI * 2;

      // If sweep line passed blip, light it up
      if (diff <= sweptAngle && diff > 0) {
        blip.intensity = 1.0;
      } else {
        // Decay intensity
        blip.intensity = Math.max(
          0,
          blip.intensity - (frameElapsedMs / 1000) * 15 * 0.02,
        );
      }

      if (blip.intensity > 0) {
        let blipX = this.centerX + Math.cos(blip.angle) * blip.distance;
        let blipY = this.centerY + Math.sin(blip.angle) * blip.distance;

        this.ctx.fillStyle = `rgba(74, 222, 128, ${blip.intensity})`;
        this.ctx.beginPath();
        this.ctx.arc(blipX, blipY, blip.size * blip.intensity, 0, Math.PI * 2);
        this.ctx.fill();

        // Outer ring ring pulse on glow
        if (blip.intensity > 0.8) {
          this.ctx.strokeStyle = `rgba(74, 222, 128, ${blip.intensity - 0.8})`;
          this.ctx.beginPath();
          this.ctx.arc(blipX, blipY, blip.size * 3, 0, Math.PI * 2);
          this.ctx.stroke();
        }
      }
    });

    const now = performance.now();
    this.tracks = this.tracks.filter(
      (track) => now - track.startedAt <= track.duration,
    );
    this.tracks.forEach((track) => this.drawEventTrack(track, now));
  }

  stableSeed(value) {
    let hash = 2166136261;
    for (const character of String(value)) {
      hash ^= character.charCodeAt(0);
      hash = Math.imul(hash, 16777619);
    }
    return hash >>> 0;
  }

  addRepoBlips(repositories) {
    const contacts = Array.isArray(repositories)
      ? repositories
      : Array.from({ length: Number(repositories) || 0 }, (_, index) => ({
          path: `repository-${index + 1}`,
        }));
    this.blips = contacts.map((repository, index) => {
      const identity =
        repository?.path || repository?.name || `repository-${index + 1}`;
      const seed = this.stableSeed(identity);
      return {
        angle: ((seed % 3600) / 3600) * Math.PI * 2,
        distance: (0.2 + (((seed >>> 8) % 1000) / 1000) * 0.72) * this.radius,
        size: 2.5 + ((seed >>> 20) % 16) / 10,
        intensity: 0,
      };
    });
    this.canvas.dataset.contactCount = String(contacts.length);
    this.canvas.dataset.contactSignature = this.blips
      .map(
        (blip) =>
          `${blip.angle.toFixed(4)}:${blip.distance.toFixed(2)}:${blip.size.toFixed(1)}`,
      )
      .join("|");
    if (!this.tracks.length) {
      this.setStatus(
        contacts.length
          ? `${contacts.length} REPO CONTACT${contacts.length === 1 ? "" : "S"}`
          : "IDLE · LOCAL EVENTS",
      );
    }
    this.refresh();
  }

  setStatus(text) {
    if (this.canvas.id !== "guided-radar-canvas") return;
    const status = document.getElementById("guided-radar-status");
    if (status) status.textContent = text;
  }

  signal(type, detail = {}) {
    const kinds = {
      health: "ship",
      context: "submarine",
      preview: "vector",
      launch: "rocket",
    };
    const kind = kinds[type];
    if (!kind) return;
    const now = performance.now();
    this.tracks = this.tracks
      .filter((track) => now - track.startedAt <= track.duration)
      .concat({ kind, startedAt: now, duration: 5600 })
      .slice(-2);
    this.canvas.dataset.lastEvent = type;
    this.canvas.dataset.trackKind = kind;
    if (type === "health") {
      const count = Number(detail.attentionCount) || 0;
      this.setStatus(
        count ? `HEALTH · ${count} ATTENTION` : "HEALTH PULSE · CLEAR",
      );
    } else if (type === "context") {
      this.setStatus(`CONTEXT DIVE · ${Number(detail.sectionCount) || 0}`);
    } else if (type === "preview") {
      this.setStatus("LAUNCH VECTOR · READY");
    } else {
      this.setStatus("CLIENT · OUTBOUND");
    }
    this.refresh();
  }

  drawEventTrack(track, now) {
    const progress = Math.min(
      1,
      Math.max(0, (now - track.startedAt) / track.duration),
    );
    const ctx = this.ctx;
    const width = this.width;
    const height = this.height;
    let x;
    let y;
    let rotation = 0;
    let color = "#4ade80";

    if (track.kind === "ship") {
      x = width * (0.16 + progress * 0.68);
      y = height * 0.58 + Math.sin(progress * Math.PI * 4) * 1.5;
    } else if (track.kind === "submarine") {
      x = width * (0.84 - progress * 0.68);
      y = height * (0.38 + progress * 0.34);
      rotation = Math.PI;
      color = "#67e8f9";
    } else if (track.kind === "vector") {
      x = width * (0.83 - progress * 0.34);
      y = height * (0.18 + progress * 0.32);
      rotation = Math.PI * 0.75;
      color = "#fbbf24";
    } else {
      x = width * (0.28 + progress * 0.58);
      y = height * (0.76 - progress * 0.6);
      rotation = -Math.PI * 0.8;
      color = "#fbbf24";
    }

    ctx.save();
    ctx.translate(x, y);
    ctx.rotate(rotation);
    ctx.globalAlpha = 0.35 + Math.sin(progress * Math.PI) * 0.65;
    ctx.strokeStyle = color;
    ctx.fillStyle = color;
    ctx.lineWidth = 1;

    if (track.kind === "ship") {
      ctx.beginPath();
      ctx.moveTo(-7, 1);
      ctx.lineTo(7, 1);
      ctx.lineTo(4, 5);
      ctx.lineTo(-4, 5);
      ctx.closePath();
      ctx.stroke();
      ctx.strokeRect(-2, -3, 5, 4);
      ctx.beginPath();
      ctx.moveTo(-9, 7);
      ctx.quadraticCurveTo(-5, 5, -1, 7);
      ctx.stroke();
    } else if (track.kind === "submarine") {
      ctx.beginPath();
      ctx.ellipse(0, 1, 8, 3.5, 0, 0, Math.PI * 2);
      ctx.stroke();
      ctx.strokeRect(-2, -3, 4, 2);
      ctx.beginPath();
      ctx.moveTo(1, -3);
      ctx.lineTo(1, -6);
      ctx.lineTo(4, -6);
      ctx.stroke();
    } else {
      ctx.beginPath();
      ctx.moveTo(8, 0);
      ctx.lineTo(-4, -3.5);
      ctx.lineTo(-2, 0);
      ctx.lineTo(-4, 3.5);
      ctx.closePath();
      ctx.stroke();
      ctx.beginPath();
      ctx.moveTo(-4, 0);
      ctx.lineTo(-8 - Math.sin(progress * Math.PI * 10) * 2, 0);
      ctx.stroke();
      if (track.kind === "vector") {
        ctx.beginPath();
        ctx.arc(11, 0, 3, 0, Math.PI * 2);
        ctx.stroke();
      }
    }
    ctx.restore();
  }
}
