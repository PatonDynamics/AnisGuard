// AnisGuard UI Module: Live Truth Pulse Strip Controller (extracted from ui/app.js)

let livePulseRevision = 0;

function renderLivePulse(report) {
  const strip = document.getElementById("live-pulse-strip");
  const verdictEl = document.getElementById("live-pulse-verdict");
  const headlineEl = document.getElementById("live-pulse-headline");
  const listEl = document.getElementById("live-pulse-gate-list");
  if (!strip || !verdictEl || !headlineEl) return;

  const verdict = report?.verdict || "OFF_OR_BROKEN";
  strip.dataset.verdict = verdict;
  verdictEl.textContent = report?.verdict_label || verdict;
  headlineEl.textContent =
    report?.headline || report?.error || "Live truth check unavailable.";

  const gates = report?.gates || {};
  const labels = {
    engine: "ENGINE",
    hook: "HOOK",
    runtime: "RUNTIME",
    clients: "CLIENTS",
    workspace: "CONFIG",
  };
  for (const [key, label] of Object.entries(labels)) {
    const chip = strip.querySelector(`.live-pulse-chip[data-gate="${key}"]`);
    const gate = gates[key];
    if (!chip) continue;
    chip.dataset.state = gate?.status || "unknown";
    let chipText = label;
    if (key === "hook" && gate?.latest?.age_human) {
      chipText = `${label} · ${gate.latest.age_human}`;
    } else if (key === "engine" && typeof gate?.elapsed_ms === "number") {
      chipText = `${label} · ${Math.round(gate.elapsed_ms)}ms`;
    }
    chip.textContent = chipText;
    chip.title = gate?.summary || "";
  }

  if (listEl) {
    listEl.textContent = "";
    for (const [key, label] of Object.entries(labels)) {
      const gate = gates[key];
      if (!gate) continue;
      const row = document.createElement("div");
      row.className = "live-pulse-gate-row";
      row.dataset.state = gate.status || "error";

      const title = document.createElement("div");
      title.className = "live-pulse-gate-title";
      title.textContent = `${label} — ${(gate.status || "error").toUpperCase()}`;
      row.appendChild(title);

      const summary = document.createElement("div");
      summary.textContent = gate.summary || "";
      row.appendChild(summary);

      if (gate.fix) {
        const fix = document.createElement("div");
        fix.className = "live-pulse-gate-fix";
        fix.textContent = `Fix: ${gate.fix}`;
        row.appendChild(fix);
      }
      listEl.appendChild(row);
    }
  }
}

async function loadLivePulse() {
  const strip = document.getElementById("live-pulse-strip");
  const verdictEl = document.getElementById("live-pulse-verdict");
  const headlineEl = document.getElementById("live-pulse-headline");
  if (!strip) return;
  const select = document.getElementById("active-project-select");
  const target = (select?.value || "").trim();
  const revision = ++livePulseRevision;
  strip.dataset.verdict = "checking";
  if (verdictEl) verdictEl.textContent = "CHECKING…";
  if (headlineEl) {
    headlineEl.textContent = "Probing live gem-core engine, hooks, runtime hashes, and clients…";
  }
  try {
    const query = target ? `?dir=${encodeURIComponent(target)}` : "";
    const response = await fetch(`/api/live-pulse${query}`);
    const report = await response.json();
    if (revision !== livePulseRevision) return;
    renderLivePulse(report);
  } catch (error) {
    if (revision !== livePulseRevision) return;
    renderLivePulse({
      verdict: "OFF_OR_BROKEN",
      verdict_label: "OFF / BROKEN",
      headline: `Live probe failed: ${error?.message || "server unreachable"}`,
      gates: {},
    });
  }
}

document.addEventListener("DOMContentLoaded", () => {
  document
    .getElementById("btn-live-pulse-check")
    ?.addEventListener("click", () => {
      void loadLivePulse();
    });
  const detailsBtn = document.getElementById("btn-live-pulse-details");
  const detailsBox = document.getElementById("live-pulse-details");
  detailsBtn?.addEventListener("click", () => {
    if (!detailsBox) return;
    const open = detailsBox.hidden;
    detailsBox.hidden = !open;
    detailsBtn.setAttribute("aria-expanded", open ? "true" : "false");
  });
});
