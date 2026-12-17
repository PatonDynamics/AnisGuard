# AnisGuard Repository Layout

AnisGuard is organized as a single canonical cross-platform codebase (Linux + Windows) with a native C++17 retrieval/MCP core, a modular Python 3.11+ stdlib package, a zero-framework web console, and explicit release/verification tooling.

---

## Top-Level Directory Map

| Path | Role |
|---|---|
| `gem-core.cpp` + `src/core/*.hpp` (`14` headers) + `anisguard_contract.hpp` | **Native C++17 Retrieval & MCP Engine (`gem-core` / `gem-core.exe`)** — exact BM25, 8-feature continuous ranker + PDGD weights, 1024-bit SWAR FlyHash WTA, bidirectional AST PPR, Compiled Tier Circuit, `mmap` sidecar, HeLa associative graph, and 38-tool stdio MCP server. |
| `anisguard/` | **Modular Python 3.11+ Stdlib Package (`75` modules):** |
| ├── `anisguard/core/` (`21` modules) | Core memory/retrieval libraries (`adaptive_lod`, `hela_graph`, `turn_router`, `skill_vault`, `repository_library`, `source_graph`, `nuance_harvest`, `storage_layout`, `global_context`, `workflow_profiles`, `live_pulse`, `live_settings`, `token_budget`, `backup_manager`, `compaction_pipeline`, `capability_backpack`, `developer_profile`, `managed_change_validation`, `task_focus`, `task_guidance`, `repository_library_controls`). |
| ├── `anisguard/platform/` (`23` modules) | Desktop/CLI onboarding, client bindings, installer transactions, capability activation, behavior packs, and evaluation harnesses. |
| ├── `anisguard/controller/` (`12` modules) | Compiled Tier Circuit (`context_controller_circuit.py`) plus quarantined Wave F internal context-controller modules (see roadmap below). |
| ├── `anisguard/liaison/` (`10` modules) | Optional Liaison multi-agent coordination station, host adapters, and floating activity viewer. |
| ├── `anisguard/sourcelens/` (`6` modules) | Optional SourceLens static analysis workbench and HTTP/ELF providers. |
| └── `anisguard/{paths,presence,work_tree}.py` | Canonical `REPO_ROOT` path resolver, presence heartbeats, and POSIX work-tree scanner. |
| Root `*.py` (`19` files) | **External Entrypoints & Cross-Language Sidecars Only:** user CLIs (`server.py`, `mcp_server.py`, `launcher.py`, `cold_archive.py`, `unified_learning.py`, `agent_launch.py`, `working_set.py`, `conversation_insights.py`, `memory_lifecycle.py`), generated contract (`anisguard_contract.py`), C++ `gem-core.cpp` direct sidecars (`capability_broker.py`, `context_flow.py`, `desktop_diagnostics.py`, `liaison.py`, `repository_library_mcp.py`), `super-pleb` runtime anchors (`context_controller_host.py`, `context_controller_contract.py`, `context_controller_lab.py`), and `project_detector.py` compatibility shim. |
| `server.ps1` + root `*.sh` / `*.ps1` / `*.bat` | Platform launchers, installers, deploy/remove/repair scripts, and the stock Windows PowerShell 5.1 fallback console. |
| `*_contract.json` + `capability_ledger.json` | Machine-readable single-source-of-truth contracts and canonical capability registry (regenerates `anisguard_contract.{py,hpp}` and `docs/ANISGUARD_*.md` via `scripts/generate_capability_docs.py`). |
| `ui/` | Local web console (`index.html`, `learning-lab.html`, `mini-companion.html`, `source-lens-console.html`), JS modules, and CSS tokens. |
| `plugins/anisguard-antigravity/` | Drop-in Antigravity 2.0 plugin and native MCP App (`ui://anisguard/dashboard.html`). |
| `scripts/` (`scripts/archive/` for retired probes) | Runtime hooks (`ordinary_chat_context.py`, `hook_capture.py`), `anisguard_doctor.py`, CI/packaging/release gates, and benchmark evaluators. |
| `packaging/` | Linux `.deb` (`nfpm.yaml`), `anisguard-doctor` wrapper, and demo assets. |
| `tools/source-lens/` | Bundled TypeScript AST structural parser (`@local/source-lens`). |
| `evaluation/` | Reproducible offline retrieval scoreboards, gold sets, and replay suites. |
| `docs/` | Current architecture, install, and operational guides (`docs/windows-prompts/` for Windows ZIP root prompts; `docs/archive/` for preserved dated historical audits/snapshots; `docs/research/` for research notes). |
| `tests/` | C++17 tests & 10-target libFuzzer harness, Python pytest suites, Playwright UI specs (`tests/frontend/`), and Windows PowerShell integration harnesses (`tests/windows/`). |

---

## Wave F Legacy Controller Retirement Roadmap (`v3.6.0`)

Static AST transitive-closure analysis proved that the `15` `context_controller*.py` modules split into three distinct strata:

1. **Live Core Primitives (Permanent Keep):** `anisguard/controller/context_controller_circuit.py` (Compiled Tier Circuit paired with `src/core/compiled_tier_circuit.hpp`), `context_controller_native.py`, `context_controller_config.py`, `context_controller_intent.py`, and root `context_controller_contract.py`.
2. **Active Host / UI Bridges (`v3.5.0` Compatibility Anchors):** Root `context_controller_host.py` (consumed by `scripts/ordinary_chat_context.py` and `super-pleb/packages/anisguard-runtime`) and `context_controller_lab.py` (consumed by `learning-lab.html`).
3. **Quarantined Wave F Subtree (`8` modules under `anisguard/controller/`, `~13.5k` LOC):** `context_controller.py`, `_learning.py`, `_policy.py`, `_engine.py`, `_library.py`, `_meaning.py`, `_runtime.py`, `_graph.py`. None have direct live callers outside the bridges in (2). In `v3.6.0`, once `learning-lab.html` and the warm host migrate fully onto native `gem-core` + `unified_learning.py`, these `8` quarantined modules can be retired cleanly without affecting core retrieval, hooks, or MCP tools.
