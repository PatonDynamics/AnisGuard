# AnisGuard Architecture Overview

## Why AnisGuard Exists

AI coding assistants routinely fail on real repositories in two predictable ways: either they lose causal context across turns and compactions—repeating dead ends and forgetting design constraints—or they ingest indiscriminate source dumps that dilute prompt attention, bleed across workspaces, and stall interactive turns. Meanwhile, ad-hoc configuration helpers frequently overwrite user settings without previews, provenance, or a safe rollback path.

AnisGuard solves these problems locally on the developer's workstation without cloud lock-in, external databases, or silent background rewriters. It keeps every repository's index and memory strictly scoped, retrieves bounded code and causal history within user-configured byte budgets, provides explicit zero-restart or previewed controls, and backs consequential edits with SHA-256 preimage receipts and drift-refusing undo.

> **Version surfaces:** Product metadata in [`capability_ledger.json`](capability_ledger.json), [`package.json`](package.json), [`ui/index.html`](ui/index.html), and [`plugins/anisguard-antigravity/plugin.json`](plugins/anisguard-antigravity/plugin.json) is unified at **`3.5.0`**. Wire-protocol metadata reports native `gem-core` `1.11.2`, Python reference gateway `1.9.0` (MCP protocol `2024-11-05`), and `@local/source-lens` `0.3.0` ([`tools/source-lens/package.json`](tools/source-lens/package.json)).

---

## System Architecture

```mermaid
flowchart LR
    Prompt["User Prompt / Host Hook"] --> Hook["scripts/ordinary_chat_context.py\n(True-Hybrid Adaptive LOD + Turn-2+ Recall)"]
    Hook --> LOD["adaptive_lod.py\n(ACT-R + Causal LOD-2/1/0 + Cap Respect)"]
    Hook --> Router["turn_router.py\n(Gear, Skill Vault, Cold Archive, Anti-Loop)"]
    Hook --> Controller["context_controller_host.py\n(Standard Scoped Controller Path)"]
    LOD --> Core["gem-core (C++17, 38 MCP Tools)\nsrc/core/*.hpp"]
    Controller --> Core
    Core --> Lib["repository_library.py\n(.agents/library/repository.sqlite3 + graph-ppr-v1.tsv)"]
    Core --> Learn["unified_learning.py\n(.agents/working/unified-learning-v1.json + global prior)"]
    Router --> Learn
    Router --> Vault["skill_vault.py\n(On-Demand Skill Index)"]
    Router --> Cold["cold_archive.py\n(Zstd Bi-Temporal Cold Store)"]
    Router --> Trace[".agents/working/last-turn-route-v1.json"]
    Trace --> App["plugins/anisguard-antigravity/\n(Native SEP-1865 MCP App Side Pane)"]
    Core --> Flow["context_flow.py (FlowMCP)\n(Single-Trip DAG + Skeletonizer)"]
    Lib --> SL["tools/source-lens (v0.3.0)\n(80-Language Polyglot AST & Call Graph)"]
```

---

## Core Subsystems

| Subsystem | Canonical Entrypoints | Responsibility & Verified Boundary |
|---|---|---|
| **Native C++17 Engine (`gem-core`)** | [`gem-core.cpp`](gem-core.cpp), [`anisguard_contract.hpp`](anisguard_contract.hpp), [`experimental_controller_dynamics.hpp`](src/core/experimental_controller_dynamics.hpp), [`dense_semantic_clustering.hpp`](src/core/dense_semantic_clustering.hpp), and modular [`src/core/`](src/core/continuous_ranker.hpp) headers | Local stdio MCP server exposing **38 tools** (38/38 ReDoS-safe via [`scripts/check_mcp_schema_safety.py`](scripts/check_mcp_schema_safety.py)). Combines `O(postings)` exact BM25, 8-feature continuous ranker (`continuous_ranker.hpp`: normalized BM25, Zoekt-inspired BM25F path/symbol scoring, multi-atom query coverage, bidirectional SourceLens AST Personalized PageRank via `graph_pagerank.hpp`, HeLa co-activation, soft role priors, persisted 1024-bit SWAR FlyHash WTA similarity via `flyhash_experiment.hpp`, and 8-float PDGD weights), long-prompt top-40 IDF token focusing (`query_focus.hpp`), bounded `len >= 5` dictation/typo fallback (`fuzzy_fallback.hpp`), submodular bundle selection (`bundle_optimizer.hpp`), `O(N)` top-256 RRF fusion (`hybrid_rrf.hpp`), bi-temporal expiration (`bitemporal.hpp`), and generated-tree indexing exclusions (`index_exclusions.hpp`). |
| **True-Hybrid Adaptive LOD & Hooks** | [`adaptive_lod.py`](anisguard/core/adaptive_lod.py), [`scripts/ordinary_chat_context.py`](scripts/ordinary_chat_context.py), [`scripts/prepare_context_runtime.py`](scripts/prepare_context_runtime.py) | Sealed SHA-256 hook runtime (`ADAPTIVE_LOD_POLICY.json`). Config precedence honors `ANISGUARD_STARTUP_PACKET_MODE` > `.agents/shield_config.json` (`startup_packet_mode`, `continuity_packet_max_bytes`, `context_limit_percent`, `adaptive_lod_budget_bytes`, `adaptive_lod_delta_budget_bytes`) > `--adaptive-lod`; explicit `"standard"` mode in `shield_config.json` is never silently overridden. Turn-1 emits a bounded briefing (`Project Genesis` + active `Core` above append-only ACT-R episodic rows across `LOD-2 -> LOD-1 -> LOD-0`, packing whole `### Evidence:` blocks and emitting `0 B` on unchanged SHA-256 snapshots). Turn-2+ substantive prompts run `turn_router.py` and live `gem-core` `tier="all"` `retrieval_mode="adaptive"` multi-file code + memory + HeLa + PDGD recall. The Linux AF_UNIX warm controller daemon is strictly opt-in via `ANISGUARD_HOOK_WARM=1` (and still suppressed by `ANISGUARD_HOOK_NO_WARM=1`, `ANISGUARD_OBSERVER_MODE=1`, or `ANISGUARD_CONNECTED_SCOPE_READ_ONLY=1`), keeping `0 MB` idle background daemon RAM by default while executing Turn-2+ recall via cold `gem-core mcp` subprocesses. |
| **Unified 7-Surface Memory & Cold Archive** | `gem-core.cpp`, [`cold_archive.py`](cold_archive.py), [`memory_lifecycle.py`](memory_lifecycle.py), [`global_context.py`](anisguard/core/global_context.py) | Separates **Project Genesis** (`.agents/memory/project_genesis.md`, `8,192 B` cap, owner-amended foundation only—never rotated or overwritten), **3 repository temporal tiers** (`core_memory.md`, `episodic_memory.md`, `archival_memory.md`, with Zstd cold compression at `cold_archive.jsonl.zst` + `cold_archive_index.json`), and **3 typed shared workstation global tiers** (`~/.anisguard/memory/global/{global_core,global_episodic,global_archival}.md`, strictly `system_workflow` records under `off` / `on_demand` / `session_bootstrap`). Auxiliary surfaces (`.agents/working/working-set-v1.json`, `work_journal.md`, `project_patterns.md`, `pattern_archive.md`) track temporary/procedural state and are never additional durable tiers. |
| **4-Mode Isolation & Hierarchical PDGD** | `gem-core.cpp`, [`unified_learning.py`](unified_learning.py), [`storage_layout.py`](anisguard/core/storage_layout.py) | Enforces `single_repo` (default), `repo_with_peer_peek` (`read_only_peer_repos` / `connected_scopes` with config-drift revocation), `observer_read_only` (`ANISGUARD_OBSERVER_MODE=1`, zero disk/HeLa/PDGD mutations), and `global_only` (`ANISGUARD_GLOBAL_ONLY_SESSION=1`). Stores local PDGD ranking weights in `.agents/working/unified-learning-v1.json` and shares only 8 general feature weights + SHA-256 `repo_hash` events via `~/.anisguard/learning/global_pdgd_prior.json` (`local_n / (local_n + 8.0)` empirical-Bayes shrinkage, isolated from tests via `ANISGUARD_GLOBAL_PDGD_PATH`). |
| **Proactive Router & Skill Vault** | [`turn_router.py`](anisguard/core/turn_router.py), [`skill_vault.py`](anisguard/core/skill_vault.py), [`plugins/anisguard-antigravity/mcp_app_server.py`](plugins/anisguard-antigravity/mcp_app_server.py) | Classifies advisory cognitive gear (`pause_or_ack`, `question_or_audit`, `surgical_fix`, `deep_build`, `historical_recall`), runs implicit PDGD updates from verified multi-file citations, detects 3-turn retry loops, performs selective Zstd cold-archive recall, and indexes local/disabled/vault skills into `~/.anisguard/skill-vault-index.json` at `0 B/turn` fixed prompt overhead for transient `search_skill_vault` / `load_vault_skill` loading. |
| **FlowMCP, Repository Library & Source Lens** | [`context_flow.py`](context_flow.py), [`repository_library.py`](anisguard/core/repository_library.py), [`source_graph.py`](anisguard/core/source_graph.py), [`tools/source-lens/`](tools/source-lens/README.md) | `execute_context_flow` chains read-only retrieval, skeleton, dossier, and conversation continuity steps in one bounded round-trip. `repository_library.py` maintains `.agents/library/repository.sqlite3` and exports `.agents/library/graph-ppr-v1.tsv` using `@local/source-lens` (`v0.3.0`, 80-language polyglot AST/call-graph analyzer). |
| **Local Console, Antigravity Plugin & Windows Parity** | [`server.py`](server.py), [`anisguard/work_tree.py`](anisguard/work_tree.py), [`anisguard/presence.py`](anisguard/presence.py), [`server.ps1`](server.ps1), [`ui/index.html`](ui/index.html), [`ui/app.js`](ui/app.js), [`plugins/anisguard-antigravity/ui_app.html`](plugins/anisguard-antigravity/ui_app.html) | Loopback console (`127.0.0.1:8488`) featuring Guided and Advanced flows across uniform Panels `01–06` (`Workspace`, `Context & Work`, `Memory & Brain`, `Connected Apps`, `Safety Shields`, `Project Map & Guide`), plain-English Basic/Technical Help, CPU-only 2D Canvas Memory Bubble Map, Linear Source Explorer / Mermaid + Cytoscape Source Map, Liaison Station, Live Companion, and Live Truth Pulse (`live_pulse.py`). `server.ps1` provides PowerShell 5.1 fallback parity on Windows, explicitly marking Python-only routes unavailable. |
| **Reversible Safety & Packaging** | [`backup_manager.py`](anisguard/core/backup_manager.py), [`managed_change_validation.py`](anisguard/core/managed_change_validation.py), [`deployment_transaction.py`](anisguard/platform/deployment_transaction.py), [`scripts/package_release.py`](scripts/package_release.py), [`scripts/export_public_source.py`](scripts/export_public_source.py) | Implements the 6 Backend Protection Shields (dependency, route auth, migration, shell boundary, negative invariants, socket guard), preview -> SHA-256 preimage -> atomic apply -> drift-refusing undo, non-destructive Panic deactivation, and privacy-gated Linux/Windows release packaging and clean source export. |

---

## Three Distinct Taxonomies (Do Not Conflate)

1. **Six Cognitive Memory Functions:** (1) Working-frontier attention (`.agents/working/working-set-v1.json`), (2) Episodic and causal capture (`record_memory_checkpoint` / `product_record_checkpoint`), (3) Reviewed semantic/core consolidation (`core_memory.md` and HeLa hub proposals), (4) Procedure/pattern candidacy (`project_patterns.md`), (5) Outcome and association priors (HeLa co-activation + 8-float PDGD), and (6) Bi-temporal supersession with Zstd cold archival (`cold_archive.py`, `memory_lifecycle.py`).
2. **Six Backend Protection Shields (Operational Code Guards in Panel 05):** Static, read-only candidate and source checks in `managed_change_validation.py` (`shield_dependency_guard.py`, `shield_route_auth.py`, `shield_migration_guard.py`, `shield_shell_injection.py`, `shield_negative_invariants.py`, `shield_socket_guard.py`).
3. **Six ANIS Immune Tower Security Layers (Research Inspiration vs. Implementation):** The ANIS paper (arXiv:2606.28270) describes L0 Hardware Trust Root through L5 Collective Immunity. AnisGuard implements practical, non-parametric local controls (descriptor and `repo_scope` enforcement, untrusted-data framing, ReDoS-safe schemas, secret checks, observer read-only locks, and SHA-256 preimage undo) and explicitly does **not** implement hardware roots, parametric model vaccines, or federated collective immunity.

See [`THREAT_MODEL.md`](THREAT_MODEL.md) for the concrete local security boundary and non-goals, and [`docs/ANISGUARD_MASTER_SOURCE_OF_TRUTH.md`](docs/ANISGUARD_MASTER_SOURCE_OF_TRUTH.md) for the full engineering contract.

---

## Separation of Responsibilities: AnisGuard vs. Peer Workstations

- **AnisGuard (`workspace-shield`)** is the **open-source external memory, retrieval, routing, and safety control plane**. Its coordination modules (`liaison.py`, `liaison_host.py`, `agent_launch.py` `< 4 KB` Swarm briefs, `turn_router.py`) manage scoped context, file claims, receipts, and task boundaries without bundling an LLM runner or cloud proxy.
- **Peer AI workstations** (such as Super Pleb, or MCP clients like Antigravity, Codex, and VS Code) run their own model loops and invoke AnisGuard strictly through MCP (`gem-core mcp` / `mcp_server.py`), reviewed hooks, or loopback HTTP routes.

---

## Quick Verification Commands

```bash
make build                                  # Compile Linux gem-core
make build-windows                          # Cross-compile static Windows gem-core.exe
make test                                   # C++17 core tests + core Python regression suites
python3 scripts/check_mcp_schema_safety.py  # Verify 38/38 native MCP schemas are ReDoS-safe
python3 scripts/check_release_metadata.py   # Verify registry/contract/UI metadata alignment
python3 scripts/live_pulse.py               # Live 5-gate Truth Pulse
python3 scripts/spot_check_ritual.py        # Randomized 8-check live end-to-end ritual
python3 scripts/verify_finish_line.py       # Zero-mock 7-gate finish-line verifier
make verify-windows                         # PowerShell 5.1 AST & Windows bundle check
```
