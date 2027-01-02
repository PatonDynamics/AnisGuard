# AnisGuard repository layout

Start at the process that owns the behavior you are changing. The dashboard
does not perform native retrieval, and a saved preference is not proof that
the running search process has loaded it.

## Running components

| Source | Responsibility |
|---|---|
| `server.py`, `server.ps1`, `ui/` | Local dashboard and HTTP API. The Python server exposes the full backend; Windows PowerShell 5.1 provides a reduced fallback. `ui/index.html` and `ui/app.js` are the main console. Separate screens and modules cover onboarding, settings, project flow, memory records and maps, the repository library, diagnostics, Liaison and SourceLens. |
| `launcher.py`, `scripts/linux/Workspace-Shield-Pro.sh`, `scripts/windows/Workspace-Shield-Pro.bat`, `scripts/linux/Setup-AnisGuard.sh`, `scripts/windows/Setup-AnisGuard.*` | Start the dashboard in a browser or desktop window, or install the packaged application. Packaged releases place these launchers at the archive root for one-click access. |
| `gem-core.cpp`, `src/core/` | Native C++17 engine and stdio MCP server. The main file handles process scope, indexing and tool dispatch; the headers hold ranking, graph walks, query preparation, packet assembly, index access and tool definitions. |
| `mcp_server.py` | Python reference MCP gateway. It also provides dispatchers imported by the native Context Flow sidecar; it is not the same transport or feature set as native MCP. |
| `context_flow.py`, `repository_library_mcp.py`, `capability_broker.py`, `desktop_diagnostics.py`, `liaison.py` | Entry points the native engine can call for composed retrieval, the optional source library, capability metadata, local diagnostics and Liaison. |
| `cold_archive.py`, `memory_lifecycle.py`, `conversation_insights.py`, `working_set.py` | Query compressed history, review memory lifecycle transitions, propose reviewed conversation insights and manage temporary task continuity, respectively. |
| `unified_learning.py`, `agent_launch.py` | Record, inspect and reverse supported learning updates; prepare scoped launch context separately from durable memory. |
| `scripts/linux/{Deploy,Remove,Enable-Auto}Shield.sh`, `scripts/windows/{Deploy,Remove,Repair,Enable-Auto}Shield.ps1` | Apply managed project setup, deactivate managed behavior, repair legacy artifacts and manage optional scheduling. These are distinct from installed-app setup and removal. |

## Python and native libraries

| Area | Where to look |
|---|---|
| **Query preparation and ranking** | `src/core/query_focus.hpp` and `fuzzy_fallback.hpp` prepare requests; `hybrid_rrf.hpp` and `continuous_ranker.hpp` combine ranking signals; `graph_pagerank.hpp` scores structural neighbors; `static_embeddings.hpp` handles optional static semantic lookup. |
| **Index and evidence packet** | `src/core/index_exclusions.hpp` and `mmap_index.hpp` cover indexing boundaries and cache access; `bitemporal.hpp`, `bundle_optimizer.hpp` and `flyhash_experiment.hpp` handle time-aware evidence, result bundles and fingerprints. |
| **Context choice and delivery** | `src/core/compiled_tier_circuit.hpp` and `anisguard/controller/context_controller_circuit.py` implement the tier circuit. `anisguard/core/adaptive_lod.py`, `turn_router.py`, `workflow_profiles.py`, `token_budget.py` and `compaction_pipeline.py` cover startup detail, follow-up routing, configured workflow, local budgets and reviewed handoffs. |
| **Memory and learning support** | `anisguard/core/hela_graph.py` holds associative graph logic; `global_context.py` resolves shared-guidance policy; `storage_layout.py` resolves local state locations. `developer_profile.py` handles developer-specific state routing. `rank_fusion.py` and `static_embeddings_py.py` provide Python ranking and lookup helpers. |
| **Optional evidence sources** | `anisguard/core/repository_library.py` builds and reads scoped source dossiers; `repository_library_controls.py` applies its access mode. `source_graph.py` serves scoped graph and source excerpts; `skill_vault.py` discovers and loads skills on request. `capability_backpack.py` provides bounded capability metadata. |
| **Project settings and recovery** | `anisguard/core/live_settings.py` handles scoped preference changes; `managed_change_validation.py` checks proposed bytes; `backup_manager.py` tracks managed file changes. `anisguard/platform/` contains deployment, preferences, scheduler, runtime registration and capability transactions, plus the read-only settings reconciliation and editor optimizer. |
| **Client setup and observation** | `anisguard/platform/` contains client binding, capability checks, hook definitions, launch readiness, onboarding, behaviour packs and repository record handlers. Its evaluation helpers define test cases and grade evidence; they are not runtime retrieval. |
| **Other support** | `anisguard/core/task_focus.py` and `task_guidance.py` maintain scoped task state and saved guidance. `live_pulse.py` checks observed runtime health. `secret_guard.py` and `mcp_param_coercion.py` handle redaction and request parameters. `elastic_budget.py`, `exploratory_diffusion.py` and `nuance_harvest.py` contain prototype or configurable logic; see their callers before treating them as defaults. |
| **Optional workbenches** | `anisguard/liaison/` contains the local multi-agent station, client adapters and activity viewer. `anisguard/sourcelens/` coordinates static analysis providers; `tools/source-lens/` contains the TypeScript parser. |

### Context controller entry points

`context_controller_host.py` serves the warm context path used by
`scripts/ordinary_chat_context.py` when selected and available.
`context_controller_lab.py` runs the Learning Lab API. Both use modules under
`anisguard/controller/`; those modules are not interchangeable with the native
MCP transport. Start with the calling entry point to determine which policy,
runtime or retrieval path a given operation uses.

## Contracts, checks and shipping

| Source | Responsibility |
|---|---|
| `capability_ledger.json`, `*_contract.json` | Structured capability, task and protocol definitions. `scripts/generate_capability_docs.py` generates derived views and runtime bindings from the ledger. |
| `scripts/` | Runtime hooks, diagnostics, build and release checks, and benchmark runners. `ordinary_chat_context.py` prepares per-turn evidence; `hook_capture.py` handles supported activity capture. |
| `evaluation/` | Retrieval fixtures, expected evidence, recorded benchmark outputs and replay definitions. |
| `tests/` | Python behavior and contract tests, browser specs in `tests/frontend/`, Windows checks in `tests/windows/`, and native C++ checks. |
| `scripts/package_release.py`, `scripts/export_public_source.py`, `packaging/` | Runtime bundle assembly, public source projection and Linux package definitions. Public source and runtime archives do not include the same files. |
| `plugins/anisguard-antigravity/` | Optional Antigravity integration and native MCP dashboard app. |

[System architecture](../ARCHITECTURE.md) · [Capabilities](ANISGUARD_CAPABILITIES.md) · [Verification harness](ANISGUARD_VERIFICATION_HARNESS.md)
