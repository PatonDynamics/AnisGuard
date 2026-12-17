# AnisGuard Module Map

A plain-English guide to every module in `workspace-shield` so you can orient yourself in seconds without opening 92 Python files.

> **Audit status (Sprint 2C):** All **92** root Python modules are active, tested, and packaged in `scripts/package_release.py` — **0 defunct modules**. Four modules (`launcher.py`, `behavior_pack.py`, `capability_activation.py`, `project_detector.py`) are intentional standalone entry points or compatibility shims rather than direct `server.py` imports.

---

## Core Engines Outside Root Python

| Surface | Location | What it does |
| --- | --- | --- |
| **Native C++17 Engine** | `gem-core.cpp` + `src/core/` (`fuzzy_fallback.hpp`, `index_exclusions.hpp`) | Fast Hybrid BM25 + RRF + HeLa associative + bi-temporal indexing/retrieval binary (`gem-core` on Linux, static `gem-core.exe` on Windows). |
| **Canonical Web UI** | `ui/` (`index.html`, `app.js`, `styles.css`, `help_content.js`) | Local browser/desktop dashboard for deployment, context health, memory tiers, recovery, Source Lens, and settings. |
| **Windows Fallback Server** | `server.ps1` + `Setup-AnisGuard.ps1` + `START_HERE_WINDOWS.bat` | PowerShell 5.1-compatible Windows backend and one-click installer/launcher with Microsoft Store Python stub protection. |
| **Automation & Eval Scripts** | `scripts/` | Build, packaging (`package_release.py`), warm-socket startup hook (`ordinary_chat_context.py`), live pulse (`live_pulse.py`), spot-check ritual (`spot_check_ritual.py`), and 4-domain Retrieval & Learning Lab (`eval_retrieval_learning_lab.py`). |

---

## 1. Core App, Desktop Shell & Live Server (7 modules)

| Module | Lines | Plain-English Role |
| --- | ---: | --- |
| `server.py` | 6,808 | Canonical loopback HTTP backend serving `ui/`, scans, recovery, Source Lens, telemetry, and configuration APIs. |
| `launcher.py` | 142 | Desktop window launcher (`pywebview 6.x` compatible) that opens the local AnisGuard UI. *(Standalone entry point)* |
| `launch_readiness.py` | 564 | Verifies build readiness and confirms the local backend owns its port before launch. |
| `desktop_diagnostics.py` | 1,131 | Bounded, authenticated diagnostics for the owning desktop window. |
| `project_detector.py` | 34 | Compatibility wrapper exposing project-type detection helpers from `server.py`. *(Standalone shim)* |
| `anisguard_contract.py` | 1,195 | Generated single-source-of-truth product, budget, and runtime identity constants shared with C++ and PowerShell. |
| `live_pulse.py` | 680 | End-to-end truth verifier proving the live binary, warm hook, memory tiers, and MCP runtime are actually working. |

## 2. MCP Gateway, Retrieval & Compression Pipeline (7 modules)

| Module | Lines | Plain-English Role |
| --- | ---: | --- |
| `mcp_server.py` | 3,058 | Scoped MCP gateway bridging IDE/CLI agents to `gem-core`, memory tiers, and Repository Library. |
| `context_flow.py` | 1,006 | Hybrid MCP execution and token-compression engine for structured retrieval flows. |
| `context_estimator.py` | 356 | Local indexable-corpus and instruction-surface size estimator aligned with `gem-core`'s exclusion rules. |
| `turn_router.py` | 954 | Proactive turn router, delta context tracker, skill matcher, and anti-loop circuit breaker. |
| `skill_vault.py` | 495 | Zero-per-turn-tax transient skill discovery and on-demand loader for disabled plugins. |
| `unified_learning.py` | 282 | Transparent, owner-reversible retrieval learning state combining HeLa and prior signals. |
| `hela_graph.py` | 1,521 | HeLa Hebbian association network and memory graph extractor/inspector. |

## 3. 7-Surface Memory, Archival & Continuity (9 modules)

| Module | Lines | Plain-English Role |
| --- | ---: | --- |
| `memory_lifecycle.py` | 1,594 | Reviewed memory checkpoint rotation, promotion, supersession, and lifecycle health transactions. |
| `cold_archive.py` | 456 | Bi-temporal Zstd-compressed cold archive for aged/superseded memory, unpacked only on explicit recall. |
| `global_context.py` | 713 | Policy resolver for bounded shared global system/workflow memory tiers. |
| `repository_records.py` | 462 | Scoped repository-memory records and reviewed native note filing. |
| `repository_onboarding.py` | 1,005 | Standardized first-run repository context seeding and onboarding. |
| `working_set.py` | 3,217 | Preservation-first transactions and review views for auxiliary working state. |
| `compaction_pipeline.py` | 777 | Save-first handoff verifier that secures a curated checkpoint before host compaction. |
| `conversation_insights.py` | 9,570 | Reviewed conversation insights extraction and bounded workspace turn context. |
| `storage_layout.py` | 310 | Process-owned AnisGuard state layout keeping runtime state cleanly separated from repository source. |

## 4. Adaptive Context Controller & Learning Lab (19 modules)

| Module | Lines | Plain-English Role |
| --- | ---: | --- |
| `context_controller.py` | 5,149 | Core bounded context assembler shared by ordinary host turns and the Learning Lab. |
| `context_controller_host.py` | 2,184 | Persistent MCP controller host serving ordinary turns and warm-socket hook queries. |
| `context_controller_engine.py` | 1,757 | Persistent personal-controller engine orchestrating per-repository state. |
| `context_controller_runtime.py` | 1,136 | Request-local module switchboard over persistent, replaceable engine state. |
| `context_controller_config.py` | 702 | Scoped, versioned configuration controls for the controller. |
| `context_controller_contract.py` | 571 | Versioned data contracts and port definitions for controller boundaries. |
| `context_controller_policy.py` | 1,841 | Bounded context selection policy and budget allocation rules. |
| `context_controller_methods.py` | 1,751 | Offline-prepared, query-frozen controller retrieval and scoring mechanisms. |
| `context_controller_learning.py` | 2,238 | Reviewed personal learning over bounded repository development episodes. |
| `context_controller_grounding.py` | 859 | Supervised sparse wording-to-context grounding and calibration. |
| `context_controller_intent.py` | 488 | Literal clause and explicit-constraint extractor for current requests. |
| `context_controller_meaning.py` | 622 | Independent user-intent axes ensuring explicit instructions always outrank learned proposals. |
| `context_controller_joint.py` | 1,083 | Joint meaning-and-evidence state tracker for multi-signal ranking. |
| `context_controller_graph.py` | 620 | Derived, versioned code/memory graph input for native controller ranking. |
| `context_controller_circuit.py` | 579 | Bounded sum/product scoring circuits combining evidence channels. |
| `context_controller_dynamics.py` | 317 | Typed problem constructor for native context bundle assembly. |
| `context_controller_native.py` | 985 | Native current-source evidence bridge to `gem-core`. |
| `context_controller_library.py` | 1,018 | Mode-gated bridge connecting controller turns to the optional Repository Library. |
| `context_controller_lab.py` | 370 | Opt-in loopback Learning Lab for inspecting and tuning controller behavior. |

## 5. Preservation, Recovery, Settings & Deployment Safety (11 modules)

| Module | Lines | Plain-English Role |
| --- | ---: | --- |
| `backup_manager.py` | 668 | Hash-bound single-file backup, changelog, baseline snapshot, and drift-/symlink-safe undo manager. |
| `deployment_transaction.py` | 956 | Preview, apply, and drift-safe reverse engine for receipted deployments and manual exclusions. |
| `preference_transaction.py` | 193 | Cross-thread and cross-process file lock serializer for config and preference writes. |
| `settings_optimizer.py` | 184 | JSONC-safe IDE settings optimizer preserving comments, UTF-8 BOMs, trailing commas, and user keys. |
| `live_settings.py` | 633 | Scoped live preference reader/writer using existing validators and recovery receipts. |
| `settings_state.py` | 478 | Read-only, exact-project settings reconciliation without spawning an MCP worker. |
| `managed_change_validation.py` | 1,429 | Pure, hash-bound pre-write checks for proposed repository file mutations. |
| `runtime_registration.py` | 1,580 | Hash-bound preview and recovery for reviewed context runtime routes. |
| `runtime_resolver.py` | 396 | Previewable, reversible repository-local MCP client adapters. |
| `scheduler_transaction.py` | 2,602 | Reviewed scheduler snapshots, immutable run manifests, and exact recovery. |
| `antigravity_hooks.py` | 662 | Preservation-first workspace-hook preview, merge, drift refusal, and reverse. |

## 6. Client Bindings, Capabilities, Workflows & Agent Launch (12 modules)

| Module | Lines | Plain-English Role |
| --- | ---: | --- |
| `client_binding.py` | 457 | Receipted user-level MCP configuration bindings for desktop clients. |
| `client_capability.py` | 485 | Read-only probe observing installed client binaries, versions, and capabilities. |
| `client_context.py` | 122 | Client-specific context-compaction preference validation and reporting. |
| `antigravity_cli.py` | 380 | Optional pinned CLI installation helper and offline diagnostics. |
| `plugin_context.py` | 1,208 | Read-only catalog of installed plugins and their exposed capabilities. |
| `capability_broker.py` | 458 | Cross-client turn capability broker recommending tools and skills per turn. |
| `capability_backpack.py` | 163 | Shared vocabulary and bounded delivery envelope for capability metadata. |
| `capability_activation.py` | 511 | Selective capability activation, structural verification, and drift-safe reverse. *(Standalone)* |
| `behavior_pack.py` | 549 | Portable Behavior Pack engine for packaging and applying shareable workflow packs. *(Standalone)* |
| `workflow_profiles.py` | 511 | Resolves workflow depth presets (`Focused`, `Exploratory`, etc.) from the contract. |
| `agent_launch.py` | 619 | Builds compact, repo-scoped worker briefs (`< 4 KB`) for delegated subagents and swarms. |
| `developer_profile.py` | 1,043 | Human developer profiles, multi-user identity routing, and isolated learning paths. |

## 7. Liaison Multi-Client Coordination & Station (11 modules)

| Module | Lines | Plain-English Role |
| --- | ---: | --- |
| `liaison.py` | 3,305 | Bounded, repository-local task and evidence exchange board for cooperating clients. |
| `liaison_host.py` | 3,269 | Explicit, bounded local execution host beside the reversible Liaison board. |
| `liaison_station.py` | 3,041 | Runs explicitly approved Liaison objectives independently of any open chat or viewer. |
| `liaison_station_service.py` | 790 | Optional, receipt-bound Linux user service supervision for a Liaison station. |
| `liaison_antigravity.py` | 1,204 | Executes one approved supplied-evidence Liaison task via the pinned local CLI. |
| `liaison_adapter.py` | 261 | Reusable adapter bridging a claimed Liaison task to a local client host. |
| `liaison_activity_viewer.py` | 847 | Read-only local Liaison activity strip with zero provider calls or job controls. |
| `liaison_activity_launch.py` | 167 | Explicit UI-only launcher for the Liaison read-only viewer. |
| `liaison_peer_launch.py` | 238 | Explicit opt-in peer launch bindings (never auto-discovers profiles). |
| `liaison_peer_process.py` | 163 | Explicit local peer-process transport with no implicit discovery or defaults. |
| `liaison_superpleb.py` | 530 | Supplied-evidence peer adapter for Super Pleb (real peer transport remains opt-in/disabled). |

## 8. Source Lens — Read-Only Code & Binary Analysis (7 modules)

| Module | Lines | Plain-English Role |
| --- | ---: | --- |
| `source_graph.py` | 2,140 | Scoped, read-only Source Lens call/dependency graphs and hash-bound source excerpts. |
| `source_lens_workbench.py` | 2,682 | Read-only native binary artifact analysis through the pinned local Ghidra/REA runtime. |
| `source_lens_elf.py` | 393 | Resolves a single ELF symbol and analyzes its bytes via local Ghidra. |
| `source_lens_http.py` | 201 | Scopes Source Lens console and component-review operations for the HTTP backend. |
| `source_lens_preflight.py` | 98 | Bounded static byte-marker preflight checks (reports evidence, never verdicts). |
| `source_lens_providers.py` | 487 | Explicit, bounded contracts for optional standalone Source Lens analysis engines. |
| `source_lens_reuse.py` | 492 | Reviews a selected open-source component and stages an exact local export. |

## 9. Repository Source Library (3 modules)

| Module | Lines | Plain-English Role |
| --- | ---: | --- |
| `repository_library.py` | 5,481 | Scoped source and Markdown dossiers backed by a rebuildable local SQLite library. |
| `repository_library_controls.py` | 761 | Shared Repository Library mode enforcement (`off`, `read_only`, etc.) for HTTP and MCP. |
| `repository_library_mcp.py` | 327 | Exact-scope MCP bridge exposing Repository Library dossier and query tools. |

## 10. Task Focus, Guided Journey & Evaluation (6 modules)

| Module | Lines | Plain-English Role |
| --- | ---: | --- |
| `task_focus.py` | 1,781 | Bounded local task-focus state with scoped IO and explicit return checks. |
| `task_guidance.py` | 201 | HTTP-facing saved task-guidance controls for the canonical repository. |
| `guided_journey.py` | 2,058 | Read-only workspace health report builder and explicit guided client launch flow. |
| `programme_verification.py` | 544 | Finite, observed engineering checks for the live programme projection. |
| `relevance_gold.py` | 888 | Versioned, privacy-safe relevance gold-set contract for retrieval benchmarking. |
| `groundedness_eval.py` | 355 | Evidence-use evaluator checking structured factual claims against retrieved sources. |

---

## Future Refactor Note (Post-Release Package Grouping)

The 92 root `.py` modules remain flat at the repository root for `v2.2` so every existing import, `package_release.py` manifest, sealed runtime directory, and Windows/Linux launcher stays 100% compatible with zero churn right before public launch. When refactoring into `anisguard/<subsystem>/` packages in a future minor release, move one subsystem at a time (starting with `context_controller_*` → `anisguard/controller/` and `liaison_*` → `anisguard/liaison/`) while keeping thin re-export shims during the transition.
