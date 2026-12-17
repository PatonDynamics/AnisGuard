# AnisGuard

**Fast, local-first memory, retrieval, and safety guardrails for AI coding agents — with zero cloud lock-in, zero Docker/database dependencies, and hash-bound undo.**

AnisGuard keeps AI coding assistants (Google Antigravity, Codex, VS Code / Copilot, Super Pleb, or any MCP client) focused on the **exact code, decisions, and causal history** of your repository without dumping entire source trees into prompts, leaking data across project boundaries, or silently overwriting configuration.

> **Version surfaces:** The application/package contract in [`package.json`](package.json), [`capability_ledger.json`](capability_ledger.json), [`ui/index.html`](ui/index.html), and [`plugins/anisguard-antigravity/plugin.json`](plugins/anisguard-antigravity/plugin.json) is unified at product version **`3.5.0`**. The native `gem-core` MCP server wire version reports `1.11.2`, the Python reference gateway (`mcp_server.py`) reports `1.9.0` (MCP protocol `2024-11-05`), and `@local/source-lens` reports `0.3.0`.
>
> **Platform prerequisites:** **Linux and Windows** (macOS is not currently supported or tested in CI). Python **3.11+** (stdlib only for the core CLI/hooks; optional desktop app / Python MCP gateway extras live in `requirements.txt`). Prebuilt Linux `gem-core` targets modern glibc (`GLIBC >= 2.38`, e.g., Ubuntu 24.04+ / Debian 13+); on older Linux distros (Ubuntu 22.04 / Debian 12), compile natively in seconds with `make build` (`g++`/`clang++` C++17). Prebuilt Windows `gem-core.exe` is statically linked against stock `KERNEL32.dll` + `msvcrt.dll` only (zero MinGW DLLs required).
>
> **New here?** Read the plain-English architecture walkthrough in [`docs/ANISGUARD_PLAIN_ENGLISH_GUIDE.md`](docs/ANISGUARD_PLAIN_ENGLISH_GUIDE.md) or the opt-in verification harness guide in [`docs/ANISGUARD_VERIFICATION_HARNESS.md`](docs/ANISGUARD_VERIFICATION_HARNESS.md).

---

## Why AnisGuard Exists & Verified Capabilities (v3.0–v3.5.0)

### 1. Native C++17 Continuous Retrieval Engine (`gem-core` / `gem-core.exe`)
- **Why it exists:** Brittle binary keyword cutoffs miss files when identifiers live in paths, symbol declarations, or imported test/companion modules, while Python fallbacks or broad source crawls add latency.
- **What is implemented (`v3.0–v3.2`):**
  - **`O(postings)` exact BM25 + 8-feature continuous ranker (`gem-core.cpp`, `src/core/continuous_ranker.hpp`):** Combines normalized BM25 with Zoekt-inspired BM25F path/filename/symbol-declaration scoring, multi-atom distinct query coverage, soft file-category priors, HeLa co-activation (`anisguard-hela-state-v2.txt`), and reversible outcome priors (`unified-learning-v1.json`).
  - **Bidirectional SourceLens AST Personalized PageRank (`src/core/graph_pagerank.hpp`):** Propagates relevance along `#include`, import, and test edges persisted in `.agents/library/graph-ppr-v1.tsv` (damping `0.55`).
  - **Persisted 1024-bit SWAR FlyHash WTA (`src/core/flyhash_experiment.hpp`):** Projects IDF-weighted tokens and character trigrams into 1024-bit sparse Winner-Take-All codes (`K = 48` active bits) used for bundle near-duplicate deduplication (`bundle_optimizer.hpp`) and cold-archive indexing (`cold_archive.py`). Full-corpus `O(N)` FlyHash recall is opt-in (`ANISGUARD_V3_FLYHASH_SCAN=1`) because empirical ablations showed better MRR/latency without it on SWE-bench_Lite and CoSQA.
  - **Repo-scoped dictation & typo fallback (`src/core/fuzzy_fallback.hpp`):** Bounded Damerau-Levenshtein and compound voice-dictation fallback on out-of-vocabulary terms of length `>= 5` (preserving exact short identifiers such as `E8` vs `88`).
  - **Submodular bundle optimizer (`src/core/bundle_optimizer.hpp`) & 8-float PDGD learner (`unified_learning.py`):** Reorders top candidates for multi-aspect query coverage and graph diversity while penalizing FlyHash/directory redundancy, and updates 8 continuous ranking weights in Python via Pairwise Differentiable Gradient Descent (applied at C++ inference time) with atomic 1-click reversal.
- **Measured evaluation results (CPU-only Linux `i7-3630QM`, 0 LLM indexing/query calls; full CIs, ablations, and honest limits in [`BENCHMARKS.md`](BENCHMARKS.md)):**
  - **Official `SWE-bench_Lite` (`stratified60`, 12 real OSS repos):** `MRR 0.4686`, `nDCG@5 0.4829`, `Recall@1 40.0%`, `Recall@5 55.0%`, `p50 124.5 ms` — beating both Pure BM25 (`MRR 0.3567`, `p = 0.018`) and Repo-Map (`MRR 0.3655`, `Recall@1 23.3%`), while `Recall@10` (`60.0%`) trails Repo-Map (`61.7%`) by `1.7 pp`.
  - **Official `CoIR-Retrieval/cosqa` (`500` queries, `6,267` snippets):** With optional static `potion-base-8M` embeddings (`ANISGUARD_SEMANTIC_EMBED=on`), `MRR@10 0.3384`, `nDCG@10 0.3843` (`p = 0.009` vs V3), `Recall@10 53.0%` vs Pure BM25 (`MRR@10 0.3204`, `Recall@10 51.0%`), `p50 40.8 ms`.
  - **Official ICLR 2025 `LongMemEval_S` (all `500` questions: `470` answerable + `30` `_abs`):** Compressing 50% of older sessions into Zstd cold archive achieves **`Recall@5 80.33%`** (`nDCG@5 0.7715`, `p < 0.0001`) at `p50 97.4 ms` vs 100%-uncompressed Pure BM25 (`Recall@5 61.30%`, `p50 124.0 ms`), trading `-2.99 pp` top-1 MRR (`0.8690` vs `0.8989`); advisory CRAG abstention reaches `43.3%` (`13/30`) recall with `26.6%` false-abstention rate.
  - **Lookahead-free Prequential Online Learning (`workspace-shield`, `n = 62` commits):** Full learned (`HeLa + PDGD + path_boosts`) lifts `MRR` from `0.2602` -> **`0.3750`** (`+11.48 pp`, `p < 0.0001`, suffix-undo `PASS`), with 3-way ablation confirming HeLa co-edit associations drive the lift (`pdgd_weights_only -0.0071`, `path_boosts_only -0.0085`).
  - **50-query real-repo scoreboard (post-overfitting scrub) & 66-query offline lab:** `Recall@10 90.0%`, `ZeroHit 2.0%`, `MRR 0.7715`, `p50 82.9 ms` (`50q`); `Recall@5 1.0000`, `MRR 0.9914`, `6/6` pathology gates (`66q` lab).

### 2. True-Hybrid Adaptive LOD (`adaptive_lod.py`) & Causal Checkpoints
- **Why it exists:** Large Turn-1 continuity dumps and hook-boundary full-repo source crawls dilute model attention and stall interactive turns, while plain summary lines drop *why* an approach failed across host compactions.
- **What is implemented (`v3.3.1–v3.3.3`):**
  - **Compact Turn-1 briefing & deterministic prefix ordering:** Clamps startup packets to `4,096–32,768 B` (`10,240 B` / `10 KB` default; local Linux runs on `v3.3.2–v3.3.3` observed `~5.4–10.2 KB` Turn-1 briefings in `~180–202 ms`). Places static `project_genesis.md` and active `core_memory.md` facts above an append-only episodic timeline (with no mutable closing footer) and uses SHA-256 snapshot diffing (`delta_unchanged` emits `0 B` when static and timeline content are unchanged) so AnisGuard avoids gratuitous local prefix churn without claiming control over hidden provider caches or billing.
  - **ACT-R power-law ranking & lossless block packing:** Ranks active episodes with ACT-R decay while protecting the newest `ceil(limit / 4)` recency head, applies bi-temporal exclusion (`superseded` / `inactive` / `retired` / `archived`), degrades cleanly across `LOD-2 full -> LOD-1 causal -> LOD-0 index` with fair water-filling row handles, and packs whole `### Evidence:` blocks (`_pack_evidence_blocks_lossless`) rather than emitting clipped 2-line stubs.
  - **True-Hybrid live Turn-2+ recall:** Keeps the Turn-1 static prefix untouched on subsequent turns while continuing to run `turn_router.py` (PDGD implicit loop, Skill Vault, and cold-archive routing) and live `gem-core` `tier="episodic"`, `retrieval_mode="adaptive"` HeLa/FlyHash delta recall (`query_native_learned_delta`, with slash-path query normalization; local Linux Turn-2 deltas measured `~114–172 ms`), sealed into registered startup hooks via `ADAPTIVE_LOD_POLICY.json` ([`scripts/prepare_context_runtime.py`](scripts/prepare_context_runtime.py)).
  - **4 causal compaction-loss checkpoint fields:** `record_memory_checkpoint` and `product_record_checkpoint` accept bounded `why_root_cause`, `rejected_paths`, `owner_intent`, and `open_micro_threads` fields (validated by `gem-core.cpp` against size and secret-leak rules) and surface them at `LOD-1` and `LOD-2`.

### 3. 4-Mode Session Isolation, Observer Mode & Global PDGD Prior
- **Why it exists:** Cross-repository inspection from an outside bench must never mutate repositories or learning graphs, while newly initialized repositories lack local ranking outcome history.
- **What is implemented (`v3.3.0`):**
  - **Four session isolation modes (`gem-core.cpp`, [`ABOUT.md`](ABOUT.md)):**
    1. `single_repo` — strict single-repository isolation (default).
    2. `repo_with_peer_peek` — active repository plus owner-approved read-only peers (`read_only_peer_repos` / `connected_scopes` or session overrides), revoked automatically if `.agents/shield_config.json` changes.
    3. `observer_read_only` — outside-the-repo read-only observer (`ANISGUARD_OBSERVER_MODE=1`, optional `ANISGUARD_OBSERVER_PEERS`), write-locked across repository files, `.agents/`, HeLa, and PDGD.
    4. `global_only` — explicit workstation global-context session without repository peer expansion (`ANISGUARD_GLOBAL_ONLY_SESSION=1`).
  - **Hierarchical 8-float Global PDGD Prior (`~/.anisguard/learning/global_pdgd_prior.json`):** Stores only the 8 general ranking feature weights, update counter, and reversible EMA event history (with SHA-256 `repo_hash` only — zero file paths, repository facts, or prompts). Cold-start repositories inherit the compact `~250 B` global prior and shrink smoothly toward local updates via empirical Bayes (`local_n / (local_n + 8.0)`), with atomic undo and automatic skip in Observer Mode.

### 4. Memory Architecture vs. ANIS Security Model
AnisGuard keeps three distinct concepts separate (also documented in [`docs/ANISGUARD_MASTER_SOURCE_OF_TRUTH.md`](docs/ANISGUARD_MASTER_SOURCE_OF_TRUTH.md)):
- **3 + 3 Memory Tiers + Foundation + Cold Archive:** Repository tiers (`core_memory.md`, `episodic_memory.md`, `archival_memory.md`, anchored by `project_genesis.md` capped at `8,192 B`) and explicit shared workstation tiers (`~/.anisguard/memory/global/global_core.md`, `global_episodic.md`, `global_archival.md`). Aged or superseded archival entries pack into `.agents/memory/cold_archive.jsonl.zst` via `cold_archive.py` (`zstd` with `zlib` fallback), decompressing only matching entries on explicit recall, while `.agents/working/working-set-v1.json` and `work_journal.md` / `project_patterns.md` / `pattern_archive.md` remain auxiliary lifecycle surfaces rather than extra tiers.
- **Six Cognitive Memory Functions:** Working-frontier attention, episodic/causal capture, reviewed semantic/core consolidation, procedure/pattern candidacy, outcome/association priors, and bi-temporal supersession with reversible archival.
- **Six ANIS Security Layers (Research Stack vs. Implemented Controls):** The ANIS Immune Tower defines six security layers (L0 Hardware Trust Root, L1 Barrier Immunity, L2 Innate Cognitive Defense, L3 Adaptive Tool Defense, L4 Ecological Governance, L5 Collective Immunity). AnisGuard implements practical non-parametric local controls (fail-closed `repo_scope` and POSIX descriptor validation, read-only observer/peer locks, untrusted-data framing, ReDoS-safe MCP schema checks, secret rejection, and SHA-256 preimage undo) rather than hardware trust roots, parametric model vaccines, or federated collective immunity.

### 5. Proactive Turn Router, Token Overhead Auditor, Antigravity Plugin & Reversible Safety
- **Proactive Cognitive Turn Router (`turn_router.py`) & On-Demand Skill Vault (`skill_vault.py`):** Classifies an advisory gear (`pause_or_ack`, `question_or_audit`, `surgical_fix`, `deep_build`, `historical_recall`), detects stuck retry loops, triggers selective cold-archive matches on historical cues, and indexes disabled/installed skills locally so `search_skill_vault` -> `load_vault_skill` loads a matching `SKILL.md` only for the active turn. `scripts/audit_context_overhead.py` estimates local rule, skill, MCP-schema, and cache byte footprints (`4 B/token` heuristic) without claiming fixed provider billing savings.
- **Antigravity 2.0 Drop-In Plugin & Native MCP App (`plugins/anisguard-antigravity/`):** Serves `ui://anisguard/dashboard.html` inside Antigravity's side pane and sidebar for Live Truth Pulse, turn-level router/learning inspection (`+Helpful` / `-Noise` / `Undo`), overhead audits, Skill Vault lookup, cold-archive search, and `< 4 KB` Swarm worker briefs (`agent_launch.py`).
- **Hash-Bound Reversible Safety (`backup_manager.py`):** Preview -> SHA-256 preimage -> atomic apply -> drift-refusing undo for deployments, IDE settings, memory lifecycle transitions, and product checkpoints (`product_record_checkpoint` / `product_reverse_checkpoint`). Panic deactivates AnisGuard-managed hooks and blocks — it never deletes `.agents/` or user files.

---

## Quick Start & Connection Verification

### Linux (Fresh Git Clone)
```bash
# 1. Build the native C++17 gem-core binary first (not tracked in git)
make build

# 2. Launch the desktop window or local browser console (127.0.0.1:8488)
./Workspace-Shield-Pro.sh --app
./Workspace-Shield-Pro.sh --browser

# 3. Verify live native MCP connection, health, and local overhead
python3 scripts/live_pulse.py
python3 scripts/audit_context_overhead.py
```

### Generic MCP Client (Claude Desktop / Cursor / Windsurf / Cline)
Use `ANISGUARD_MCP_PROFILE=discover` (recommended: **7 tools / ~8.9 KB** schema footprint instead of the full **38 tools / ~25.2 KB** catalog) and bind one canonical repository per server entry:
```json
{
  "mcpServers": {
    "anisguard-my-repo": {
      "command": "/abs/path/to/workspace-shield/gem-core",
      "args": ["mcp"],
      "env": {
        "ANISGUARD_REPO_ROOT": "/abs/path/to/your-repo",
        "GEM_CORE_INDEX_PATH": "/abs/path/to/your-repo/.agents/anisguard-index.bin",
        "ANISGUARD_MCP_PROFILE": "discover"
      }
    }
  }
}
```

### Windows
Extract `AnisGuard-Windows-*.zip`, verify `SHA256SUMS` with `Get-FileHash`, close AI clients, and run:
```bat
Setup-AnisGuard.bat
```
Then launch via the single **AnisGuard** Desktop shortcut (`server.ps1` provides a PowerShell 5.1 fallback when Python is absent, explicitly reporting Python-only features such as the controller host, working-set transactions, and Antigravity CLI as unavailable).

### Antigravity 2.0 Drop-In Plugin & Native MCP App
```bash
# Preview exact files and SHA-256 hashes first
python3 plugins/anisguard-antigravity/install_plugin.py preview

# Install into ~/.gemini/config/plugins/anisguard/ (saves preimage receipt)
python3 plugins/anisguard-antigravity/install_plugin.py apply
```
Restart or reload an already-running Antigravity window after installing or upgrading plugins or sealed native binaries so the active client pool picks up the new version.

### Everyday CLI Tools
```bash
# Pack aged archival_memory.md entries into Zstd cold archive / search cold archive
python3 cold_archive.py pack --repo . --keep-hot 30
python3 cold_archive.py search --repo . --query "your topic"

# Inspect, record, or reverse unified retrieval learning priors (local + 8-float global prior)
python3 unified_learning.py status --repo .
python3 unified_learning.py feedback --repo . --path server.py --outcome helpful
python3 unified_learning.py reverse --repo .

# Build a compact (<4 KB) Antigravity Swarm worker brief
python3 agent_launch.py swarm-brief --repo . --worker worker-1 --goal "Audit API routes"

# Reviewed preview/apply/reverse lifecycle CLIs (auxiliary working frontier, conversation insights, memory lifecycle)
python3 working_set.py preview-expire --repo .
python3 working_set.py propose-checkpoint --repo .
python3 conversation_insights.py preview --repo-scope . --request reviewed-insights.json
python3 memory_lifecycle.py preview --repo-scope . --request lifecycle-request.json
```

> **Lifecycle safety:** Conversation insight candidates are never promoted automatically into durable memory. Shared-global lifecycle changes require the explicit `GLOBAL SYSTEM WORKFLOW ONLY` attestation, and `No global record is changed by a repository transition`.

---

## Honest Scope: What AnisGuard Does Not Claim

- It does **not** alter model weights, act as a parametric "model vaccine", or implement ANIS hardware attestation or federated collective immunity.
- It does **not** guarantee provider prompt/KV-cache hit rates, observe hidden provider tokenizers or system prompts, or guarantee API billing reductions (local estimators report local packet bytes and deterministic prefix hashes honestly).
- It does **not** treat source checks, `connect_anisguard.py` probes, or sealed runtime checksums as proof that an already-open IDE session reloaded the updated binary or plugin.
- It does **not** auto-promote raw chat logs into durable memory or silently delete user files.
- Native Windows acceptance requires running `Setup-AnisGuard.bat` on a real Windows machine or local Windows VM (Linux cross-compilation and PowerShell syntax/parity tests verify packaging and scripts, not physical Windows desktop UX).

---

## Verification & Maintainer Commands

```bash
bash test-core.sh                                      # C++17 gem-core test suite
python3 scripts/check_mcp_schema_safety.py             # ReDoS gate across all MCP schemas
python3 scripts/check_release_metadata.py              # Product/MCP/schema registry alignment
python3 scripts/windows_testbed_preflight.py --strict  # Pre-upload privacy & two-machine audit
python3 scripts/verify.py fast                         # Fast hygiene, lint & ledger check
python3 scripts/eval_retrieval_learning_lab.py         # 66-query / 4-domain lab (BENCHMARKS.md)
python3 scripts/eval_retrieval_scoreboard.py           # 50-query real-repo retrieval scoreboard
.venv/bin/python3 -m pytest -q tests/test_source_export.py  # Public export privacy/schema checks
```

For project guides, policies, and deep architecture records, see:
- [About AnisGuard](ABOUT.md) — Core engine, 3+3 tiers, 4 session modes, starter vs. personal skill vault
- [Security Policy](SECURITY.md) — Loopback defaults, fail-closed scopes, observer lock, vulnerability reporting
- [Contributing Guide](CONTRIBUTING.md) — Local build, Windows static cross-compile parity, fail-loud contract
- [LAN & Tailscale Access Guide](docs/LAN_TAILSCALE_GUIDE.md) — Opt-in Tailscale Serve and scoped UFW firewall guidance
- [Retrieval & Learning Lab Benchmarks](BENCHMARKS.md) — Reproducible 4-domain ablation metrics and honest limits
- [Repository Layout](docs/REPO_LAYOUT.md) | [Repository Guide](docs/REPOSITORY_GUIDE.md) | [Master Source of Truth](docs/ANISGUARD_MASTER_SOURCE_OF_TRUTH.md) | [Top-70 Static AST Architectural Survey](docs/research/ANISGUARD_TOP70_FRONTIER_BENCHMARK_2026-11-22.md)

## License

MIT. See [LICENSE](LICENSE).
