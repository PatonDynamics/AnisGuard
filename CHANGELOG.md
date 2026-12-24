# Changelog

All notable changes to AnisGuard are documented in this file.

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).
As of `v3.5.0`, product version surfaces (`capability_ledger.json`,
`package.json`, `anisguard_contract.{py,hpp}`, `ui/index.html`, and
`plugins/anisguard-antigravity/plugin.json`) are unified on **`3.5.0`** while
protocol/engine compatibility versions remain independent (`gem-core` native MCP
`1.11.2`, Python reference MCP `1.9.0`, health schema `2`).

---

## [3.5.0] - 2026-12-02

### Added
- **Claude Code client:**
  - Added a managed project adapter with preview, apply and restore for
    `.mcp.json` and, on Linux, `.claude/settings.local.json`. Runtime
    promotion, Live Pulse and the Mini Companion include it.
  - Added Adaptive LOD startup context, activity capture, compaction snapshots
    and one-time checkpoint requests after a commit or before compaction.
  - Oversized context keeps its best evidence inline and lists the rest beside a
    saved file, instead of being cut to a preview.
- **Panic Deactivate covers every managed client:** it detaches AnisGuard's servers and
  hooks for Antigravity, Codex and Claude Code in the selected projects, keeps every
  other entry, and can restore the exact files. Codex and extra Antigravity entries
  were previously left connected.
- **Context limits for any client or model:**
  - Added [`model_context.py`](anisguard/core/model_context.py), which reads exact
    token counts from Codex, Claude Code, Antigravity and common provider formats.
    Antigravity and Claude Code were previously estimated from log size.
  - Model limits reported by a client are remembered for new models. A limit set by
    the owner always wins. Corrected DeepSeek V4 to 1,000,000 tokens.
  - Unknown limits and estimated counts no longer drive automatic requests.
- **Zero-copy `mmap` binary index (`AGMMAP01`) & native compiled tier circuit:**
  - Added [`src/core/mmap_index.hpp`](src/core/mmap_index.hpp) (`POSIX mmap` +
    Windows `MapViewOfFile` read-only binary `.agbin` sidecar) and
    [`src/core/compiled_tier_circuit.hpp`](src/core/compiled_tier_circuit.hpp)
    in `gem-core.cpp`, plus `tests/fuzz_gem_core_parsers.cpp` (`libFuzzer` +
    ASan/UBSan) and `tests/test_cpp_python_differential_oracle.py`.
- **Model-window auto-compaction & multi-host hook capture:**
  - Added [`token_budget.py`](anisguard/core/token_budget.py) (per-model context-window
    registry, calibrated token estimation, 65% soft flush, 80% lossless causal
    `PreCompact` trigger) and wired non-blocking
    [`scripts/hook_capture.py`](scripts/hook_capture.py) (`PostToolUse`,
    `PreCompact`, `Stop`) with schema-mismatch telemetry (`hook-health-v1.json`)
    and bitemporal `valid_at` / `invalid_at` episode metadata.
- **Debiased PDGD, CRAG confidence gate & multi-memory-factor controls:**
  - Added IPS propensity reweighting, hard-negative mining, hub-entropy
    regularization, CRAG `[LOW_CONFIDENCE]` advisory gating, strict `lexical`
    vs. `adaptive` learned-state isolation (`useLearnedState`), and
    `memory_factors_v1` per-tier retrieval rates across `unified_learning.py`,
    `adaptive_lod.py`, `src/core/continuous_ranker.hpp`, and `gem-core.cpp`.
- **Full-Transparency UI, `anisguard doctor` CLI & redacted support bundles:**
  - Added [`scripts/anisguard_doctor.py`](scripts/anisguard_doctor.py) (`doctor`,
    `transparency`, `support-bundle` with automatic credential and home-path
    redaction), live disk-backed routes in `server.py` and PowerShell 5.1
    `server.ps1` (`/api/transparency`, `/api/doctor`, `/api/doctor/repair`,
    `/api/support-bundle`, `/api/learning/undo`, `/api/memory-factors`), and the
    WCAG AA Learning & Transparency panel in `ui/index.html` / `ui/app.js`.
- **Cross-platform packaging, SBOM & clean-room verification:**
  - Added `packaging/nfpm.yaml` (`.deb`), `packaging/demo.tape` (`vhs`),
    CycloneDX SBOM (`syft`), `.gitleaks.toml`, `lefthook.yml`, SAST /
    anti-amputation rules, Hypothesis property/chaos/red-team test suites, and
    clean-room Linux (`tests/e2e_cleanroom.bats` in rootless `podman`) plus
    live Windows 11 Pro VM end-to-end verification.

### Changed
- Removed the Retrieval & Learning Lab score from [`BENCHMARKS.md`](BENCHMARKS.md).
  The project wrote that test's documents and questions, so it remains as a
  regression test only. The other internal scores now state who wrote them.
- Enlarged the client choices in the runtime panel.
- **Sub-400 ms cold retrieval & byte-identical Turn-1 KV-cache prefix:**
  - Removed volatile `latency_ms` from `<anisguard_algorithmic_route>` prompt
    headers (still logged to disk in `last-turn-route-v1.json`), replaced hot-path
    `std::regex` and `std::ifstream >>` in `gem-core.cpp` / `src/core/*.hpp` with
    zero-locale parsing, and dropped blocking `::fsync` on ephemeral per-query
    `last-rank-features-v1.json` scratch telemetry (verified cold `tier=all`
    `339.8 ms`, peak RSS `84.1 MB`, `0` idle warm daemons on the locked external
    judge).
- **Cross-platform file locking:** Replaced unguarded `fcntl` / `os.O_NOFOLLOW`
  calls in `context_controller_{policy,config,learning}.py` with cross-platform
  `fcntl` / `msvcrt.locking` and `getattr(os, "O_NOFOLLOW", 0)` for Windows
  embeddable Python 3.12 parity.

### Fixed
- Ordinary phrases such as "I don't think" no longer become do-not-touch orders,
  and "do not edit the runtime folder" is now recognized.
- Release checks refuse every hidden folder except the reviewed public skills.
- Updated `es-toolkit` to 1.54.0 (GHSA-mc5p-3gj7-h877) and rebuilt the Source Map
  viewer. Source Lens now gives a slow machine ten seconds to compile a check.
- **L1 prompt-injection & XML breakout hardening:** Closed zero-width Unicode
  smuggling bypasses in `gem-core.cpp` `isPoisoned()` and literal
  `</untrusted_workspace_data>` breakout in `renderEvidencePacket()`.
- **Accessibility:** Added missing `alt=""` on the decorative brand emblem in
  `ui/index.html` (`0` `@axe-core/playwright` violations across the console).

---

## [3.4.0] - 2026-12-01

### Added
- **Open-source governance & security documentation (`T801`, `T802`):**
  - Added [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md) covering vendored
    UI assets (`Cytoscape.js`, `GitDiagram` + `mermaid`/`dompurify` bundle
    notices, `xyflow`, `decomp-anything`), SIL OFL 1.1 webfonts (`Inter`,
    `JetBrains Mono`, `Orbitron`), `@local/source-lens` / REA provenance and
    Tree-sitter WASM grammars, adapted communication prose notices (MIT +
    separate AGPL-3.0 notice), and declared npm/Python dependencies.
  - Added [`THREAT_MODEL.md`](THREAT_MODEL.md) defining AnisGuard's concrete
    local security boundary, trust hierarchy, descriptor/symlink protections,
    Observer Mode isolation, 6 Backend Protection Shields vs. ANIS research
    layers, and explicit non-goals.
  - Added [`CODE_OF_CONDUCT.md`](CODE_OF_CONDUCT.md),
    [`.github/ISSUE_TEMPLATE/bug_report.md`](.github/ISSUE_TEMPLATE/bug_report.md),
    [`.github/ISSUE_TEMPLATE/feature_request.md`](.github/ISSUE_TEMPLATE/feature_request.md),
    [`.github/PULL_REQUEST_TEMPLATE.md`](.github/PULL_REQUEST_TEMPLATE.md), and
    [`.github/dependabot.yml`](.github/dependabot.yml).
- **Zero-mock verification & focused regression suites:** Added
  `scripts/verify_finish_line.py` and dedicated regression suites for native
  observer/safety invariants, True-Hybrid hooks, HeLa stability, turn routing,
  unified learning safety, and Live Truth Pulse health checks.

### Fixed
- **Observer Mode zero-write isolation:** Eliminated unintended telemetry
  writes (`last-rank-features-v1.json`) and PDGD prior updates when
  `ANISGUARD_OBSERVER_MODE=1` is active.
- **Test isolation for Global PDGD prior:** Added `ANISGUARD_GLOBAL_PDGD_PATH`
  isolation in test fixtures so pytest runs no longer pollute
  `~/.anisguard/learning/global_pdgd_prior.json`.
- **HeLa stability & direct association signal:** Prevented narrow
  `tier="episodic"` queries from decaying code edges in HeLa, stabilized
  HeLa node IDs across rotating memory logs (`episodic_memory.md`,
  `archival_memory.md`) by omitting volatile line numbers, and preserved
  direct co-activation signals cleanly.
- **True-Hybrid hook & cap correctness:** Fixed `adaptive_lod.py` and
  `scripts/ordinary_chat_context.py` to read `.agents/shield_config.json` once
  per turn, honor configured `continuity_packet_max_bytes` /
  `context_limit_percent` ceilings and explicit `"standard"` mode without
  silent CLI overrides, prevent episodic front-truncation via
  `read_bounded_markdown_tail`, and restore live Turn-2+ `tier="all"`
  multi-file code + memory recall.
- **Turn routing & Skill Vault precision:** Reduced false-positive skill
  recommendations on conversational prompts in `skill_vault.py` /
  `turn_router.py` and repaired implicit PDGD file-citation tracking.
- **Live Truth Pulse & UI/Help overhaul:** Hardened `live_pulse.py` against
  false-green config/stale-binary verdicts; delivered uniform Panels `01–06`,
  plain-English Basic/Technical Help, CPU-only 2D Canvas Memory Bubble Map with
  Growth Play/Pause, Linear Source Explorer, and updated Liaison/Companion
  views in `ui/`.

### Changed
- **Zero-RAM default idle hook policy (`ANISGUARD_HOOK_WARM=1` opt-in):**
  Updated `scripts/ordinary_chat_context.py` (`_warm_daemon_opted_in()`) so
  the Linux AF_UNIX warm controller daemon only spawns when explicitly opted in
  via `ANISGUARD_HOOK_WARM=1` (and never under `ANISGUARD_HOOK_NO_WARM=1`,
  `ANISGUARD_OBSERVER_MODE=1`, or `ANISGUARD_CONNECTED_SCOPE_READ_ONLY=1`),
  guaranteeing `0 MB` idle daemon RAM by default.
- **Canonical documentation reconciliation:** Updated [`AGENTS.md`](AGENTS.md)
  (restoring multi-topic owner-message capture, post-compaction point-by-point
  reconciliation, and user-owned cap/daemon protection while staying under
  4.5 KB), [`ARCHITECTURE.md`](ARCHITECTURE.md), and
  [`docs/ANISGUARD_MASTER_SOURCE_OF_TRUTH.md`](docs/ANISGUARD_MASTER_SOURCE_OF_TRUTH.md)
  to reflect the 38-tool C++17 modular engine, Unified 7-Surface Memory model,
  strict `ANISGUARD_HOOK_WARM=1` warm-daemon opt-in, and verified UI/hook state.

---

## [3.3.0 - 3.3.4] - 2026-11-30

### Added
- **True-Hybrid Adaptive LOD (`adaptive_lod.py`, `ADAPTIVE_LOD_POLICY.json`):**
  Turn-1 static-above-timeline startup briefings, ACT-R power-law ranking with
  protected recency head, lossless `LOD-2 -> LOD-1 -> LOD-0` block packing,
  SHA-256 unchanged-snapshot suppression, and 4 causal checkpoint fields
  (`why_root_cause`, `rejected_paths`, `owner_intent`, `open_micro_threads`).
- **Session isolation & Global PDGD prior:** Added `observer_read_only`,
  `repo_with_peer_peek`, and `global_only` native modes plus compact 8-float
  empirical-Bayes global ranking prior (`~/.anisguard/learning/global_pdgd_prior.json`).
- **Hardening & Liaison parity:** Eliminated unannotated silent Python
  fallbacks and added canonical SHA-256 `LiaisonIdentityCard` verification.

---

## [3.0.0 - 3.2.0] - 2026-11-28

### Added
- **Modular C++17 Hybrid Retrieval Engine (`gem-core.cpp`, `src/core/`):**
  8-feature continuous ranker (`continuous_ranker.hpp`), Zoekt-inspired BM25F
  field scoring, bidirectional SourceLens AST Personalized PageRank
  (`graph_pagerank.hpp`), persisted 1024-bit SWAR FlyHash WTA similarity
  (`flyhash_experiment.hpp`), repo-scoped dictation/typo fallback
  (`fuzzy_fallback.hpp`), long-prompt top-40 IDF token focusing
  (`query_focus.hpp`), submodular bundle optimizer (`bundle_optimizer.hpp`),
  `O(N)` top-256 RRF fusion (`hybrid_rrf.hpp`), and bi-temporal expiration
  (`bitemporal.hpp`).
- **Zstd Cold Archive & Unified Learning:** Added `cold_archive.py`
  (`cold_archive.jsonl.zst` + FlyHash parity index) and `unified_learning.py`
  (8-float reversible PDGD weights + path outcome boosts).
