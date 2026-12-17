# Module classification — 26 October 2026

**Later 26 October follow-up:** The detector candidate described below is now a lazy compatibility shim for the canonical scanner and safer configured-home validator in `server.py`. All ten legacy exports and package inclusion are retained; four compatibility tests and 57 package tests pass with independent approval. The original tables and counts below remain pre-repair audit evidence. No other root module or source viewer was changed in this follow-up. Exact preview, recovery and limits: [.codex/recovery/20261026T-detector-shim-timeout/RESULT.md](../.codex/recovery/20261026T-detector-shim-timeout/RESULT.md).

This is a dated source classification for T715, with a connected T708 Records repair. The canonical ledger remains the task and capability authority. No module was moved, renamed or removed.

## What the dense map means

There is one concrete duplication candidate. `project_detector.py` has no maintained runtime caller found in this bounded audit and is still packaged; the live scanner is in `server.py`. Its `detect_projects` function has an identical Python syntax tree in both files. `ProjectScan` differs only by a docstring, while `_validate_manual_target` uses different home-directory resolution. Those differences must be reconciled before any consolidation. This is evidence for a small follow-up review, not proof that deleting the whole module is safe.

The other dense clusters mostly represent connected responsibilities. The 19 controller files form a layered controller: persistent engine, request runtime, contracts, scoring/circuit, policy, reviewed learning, host adapter and optional Lab. Library manages source dossiers; Records reads/writes repository memory; lifecycle handles reviewed record transitions. The old Cytoscape explorer remains reachable and retains useful trace/list/source/export behavior. The new Source Map tool uses the copied/adapted GitDiagram/Mermaid viewer and its own editor shell. They share data/rendering helpers without being interchangeable files.

Graph node/edge totals include symbols, files and static relations. They are not a count of duplicate Python modules, proof of runtime execution, or a dead-code test.

## Coverage and evidence limits

- 63/63 root Python files and 20/20 authored top-level UI assets classified. Static import and filename references were collected across 345 maintained source/test/contract inputs; dependency trees and historical recovery copies were excluded.
- Root classification: 50 source-wired subsystems, eight optional surfaces, two alternate host/platform entries, two reference/test surfaces and one unreferenced candidate. These categories describe maintained source wiring, not whether every feature is enabled or every function is live.
- Python imports, native/CLI dispatch, alternate entry points, packaging and tests were distinguished. Packaging alone is not a runtime caller. No execution-trace, full symbol liveness, semantic-equivalence or target-Windows audit is claimed.
- Source identities and exact caller pointers are retained in the JSON evidence. `repository_records.py` was subsequently repaired as described below; its original audit hash and final repair hash remain separate.

The root import graph contains 146 distinct source-level import relations and two three-file cycles: `context_controller_contract` / `context_controller_intent` / `context_controller_meaning`, and `context_controller` / `context_controller_graph` / `context_controller_joint`. These include lazy function-local imports; they identify coupling worth reviewing, not a demonstrated startup failure. `IMPORT-RELATIONSHIPS.json` preserves the result.

## Root Python files

| File | Source classification | Purpose | Caller evidence |
| --- | --- | --- | --- |
| `agent_launch.py` | active entry/subsystem | Build bounded, repository-scoped delegated-agent launch previews. | server.py:22 (python_import) |
| `anisguard_contract.py` | active entry/subsystem | Generated AnisGuard product and runtime identity constants. | context_estimator.py:15 (python_import); mcp_server.py:25 (python_import) |
| `antigravity_cli.py` | active entry/subsystem | Optional, pinned CLI installation and offline diagnostics. Never sends a prompt. | scripts/antigravity_cli.py:11 (python_import); server.py:23 (python_import) |
| `antigravity_hooks.py` | active entry/subsystem | Preservation-first Antigravity workspace-hook management. | server.py:24 (python_import) |
| `backup_manager.py` | active entry/subsystem | See source module docstring | server.py:45 (python_import) |
| `client_binding.py` | active entry/subsystem | Receipted user-level MCP bindings for desktop clients. | scripts/manage_client_binding.py:17 (python_import) |
| `client_capability.py` | active entry/subsystem | Read-only client capability and version observations. | guided_journey.py:21 (python_import); scripts/probe_client_capabilities.py:13 (python_import) |
| `client_context.py` | active entry/subsystem | Codex-specific context-compaction preference validation and reporting. | server.py:25 (python_import) |
| `compaction_pipeline.py` | optional | Prepare, save and verify a curated handoff before a host compaction request. | scripts/save_before_compaction.py:19 (python_import) |
| `context_controller.py` | active entry/subsystem | Opt-in request preparation/orchestration over bounded native evidence; delegates policy, runtime, graph and library scope. | context_controller_engine.py:16 (static runtime import); context_controller_host.py:1346 (static runtime import); context_controller_joint.py:505 (static runtime import) |
| `context_controller_circuit.py` | active entry/subsystem | Categorical sum/product circuit methods used by runtime, engine and reviewed learning. | context_controller_engine.py:204 (static runtime import); context_controller_learning.py:714 (static runtime import); context_controller_runtime.py:322 (static runtime import) |
| `context_controller_config.py` | active entry/subsystem | Versioned scoped settings consumed by engine/Lab and HTTP task-guidance adapter. | context_controller_engine.py:17 (static runtime import); context_controller_lab.py:88 (static runtime import); scripts/compare_context_controller.py:26 (static runtime import) |
| `context_controller_contract.py` | active entry/subsystem | Shared schema, validation, path and error contract imported across the pipeline. | context_controller.py:20 (static runtime import); context_controller_circuit.py:20 (static runtime import); context_controller_config.py:21 (static runtime import) |
| `context_controller_dynamics.py` | active entry/subsystem | Builds typed native-bundle problem inputs for controller runtime. | context_controller_runtime.py:570 (static runtime import); scripts/package_release.py:177 (package inclusion only; not runtime proof) |
| `context_controller_engine.py` | active entry/subsystem | Explicitly selected persistent personal-controller service owning native process/index and derived per-repository state. | context_controller_lab.py:139 (static runtime import); scripts/compare_context_controller.py:28 (static runtime import); scripts/measure_controller_delivery.py:26 (static runtime import) |
| `context_controller_graph.py` | active entry/subsystem | Derives versioned graph input from request and evidence for controller. | context_controller.py:2319 (static runtime import); context_controller_runtime.py:520 (static runtime import); context_controller_runtime.py:720 (static runtime import) |
| `context_controller_grounding.py` | active entry/subsystem | Reviewed/supervised sparse wording and context learning component. | context_controller_learning.py:715 (static runtime import); context_controller_learning.py:926 (static runtime import); context_controller_runtime.py:272 (static runtime import) |
| `context_controller_host.py` | alternate host/platform | Separately named experimental MCP route for an ordinary Codex conversation, bound to controller service. | scripts/measure_controller_delivery.py:27 (static runtime import); scripts/package_release.py:181 (package inclusion only; not runtime proof) |
| `context_controller_intent.py` | active entry/subsystem | Extracts bounded literal clause evidence from current instructions; used by controller, policy, meaning and task focus. | context_controller.py:30 (static runtime import); context_controller_graph.py:22 (static runtime import); context_controller_learning.py:30 (static runtime import) |
| `context_controller_joint.py` | active entry/subsystem | Maintains bounded joint meaning/evidence state for controller selection. | context_controller_graph.py:317 (static runtime import); context_controller_runtime.py:35 (static runtime import); context_controller_runtime.py:656 (static runtime import) |
| `context_controller_lab.py` | optional | Opt-in loopback Learning Lab constructs/reuses one repository engine; exposed through a lazy HTTP route and host route. | context_controller_host.py:24 (static runtime import); server.py:1311 (static runtime import); scripts/package_release.py:183 (package inclusion only; not runtime proof) |
| `context_controller_learning.py` | active entry/subsystem | Reviewed personal learning over bounded repository-owned development episodes; instantiated by engine when learning enabled. | context_controller_engine.py:60 (static runtime import); context_controller_engine.py:107 (static runtime import); scripts/compare_context_controller.py:498 (static runtime import) |
| `context_controller_library.py` | active entry/subsystem | Mode-gated controller adapter returning allowed source-library paths for a request. | context_controller.py:1562 (static runtime import); scripts/package_release.py:185 (package inclusion only; not runtime proof) |
| `context_controller_meaning.py` | active entry/subsystem | Maps bounded user intent to independent meaning axes, preserving explicit constraints over learned proposals. | context_controller_contract.py:360 (static runtime import); context_controller_engine.py:206 (static runtime import); context_controller_host.py:25 (static runtime import) |
| `context_controller_methods.py` | active entry/subsystem | Prepares bounded experimental method bank/cache used by controller engine and runtime. | context_controller_circuit.py:21 (static runtime import); context_controller_engine.py:24 (static runtime import); context_controller_grounding.py:23 (static runtime import) |
| `context_controller_native.py` | active entry/subsystem | Experimental adapter to native evidence service, used in controller execution and replay. | context_controller.py:2449 (static runtime import); context_controller_engine.py:30 (static runtime import); context_controller_engine.py:458 (static runtime import) |
| `context_controller_policy.py` | active entry/subsystem | Applies bounded policy to controller candidate selection using intent, graph, methods and learned state. | context_controller.py:62 (static runtime import); context_controller.py:1342 (static runtime import); context_controller.py:1503 (static runtime import) |
| `context_controller_runtime.py` | active entry/subsystem | Request-local module switchboard over persistent replaceable engine state. | context_controller_engine.py:32 (static runtime import); scripts/package_release.py:191 (package inclusion only; not runtime proof) |
| `context_estimator.py` | active entry/subsystem | Aggregate-only local context footprint estimates. | guided_journey.py:25 (python_import); scripts/measure_context_delta.py:18 (python_import); server.py:46 (python_import) |
| `conversation_insights.py` | active entry/subsystem | Reviewed conversation insights and bounded workspace turn context. | context_controller.py:1410 (python_import); context_controller.py:1454 (python_import); guided_journey.py:22 (python_import) |
| `deployment_transaction.py` | active entry/subsystem | Preview the existing deployer's output, then apply exact receipted bytes. | antigravity_cli.py:19 (python_import); guided_journey.py:26 (python_import); live_settings.py:19 (python_import) |
| `desktop_diagnostics.py` | active entry/subsystem | Bounded, authenticated diagnostics for the owning AnisGuard desktop window. | server.py:28 (python_import) |
| `developer_profile.py` | active entry/subsystem | Human developer identity/profile routing and isolated learning paths, consumed by config, engine and learning. | context_controller_config.py:319 (static runtime import); context_controller_config.py:391 (static runtime import); context_controller_config.py:350 (static runtime import) |
| `global_context.py` | active entry/subsystem | Resolve AnisGuard's typed global system/workflow context policy. | scheduler_transaction.py:33 (python_import); server.py:29 (python_import); settings_state.py:12 (python_import) |
| `groundedness_eval.py` | optional | Evidence-use evaluation for reviewed, structured factual claims. | scripts/evaluate_groundedness.py:13 (python_import) |
| `guided_journey.py` | active entry/subsystem | Read-only T609 journey evidence plus an explicit client launch transaction. | scripts/generate_capability_docs.py:28 (python_import); server.py:30 (python_import) |
| `launch_readiness.py` | active entry/subsystem | Bounded build readiness and corroborated local desktop backend ownership. | desktop_diagnostics.py:801 (python_import); desktop_diagnostics.py:828 (python_import); desktop_diagnostics.py:117 (python_import) |
| `launcher.py` | alternate host/platform | AnisGuard Desktop Launcher — pywebview 6.x compatible | launcher.py:83 (entrypoint); launcher.py:117 (entrypoint); launcher.spec:31 (packaging-entry) |
| `liaison.py` | active entry/subsystem | Bounded, repository-local task/evidence exchange for cooperating clients. | liaison_adapter.py:31 (python_import); liaison_host.py:34 (python_import); server.py:32 (python_import) |
| `liaison_adapter.py` | optional | Reusable, explicit adapter from a claimed liaison task to the local Codex host. | scripts/liaison_adapter.py:8 (python_import); scripts/liaison_adapter.py:8 (cli-wrapper) |
| `liaison_host.py` | optional | Explicit, bounded local Codex execution beside the reversible liaison board. | liaison_adapter.py:32 (python_import); scripts/liaison_host.py:8 (python_import); scripts/liaison_host.py:8 (cli-wrapper) |
| `live_settings.py` | active entry/subsystem | Scoped live preferences, using existing validators and recovery transactions. | scripts/live_settings.py:10 (python_import); server.py:33 (python_import) |
| `mcp_server.py` | reference/test-only | Standalone Python MCP reference gateway | mcp_server.py:2443 (entrypoint); mcp_server.py:2487 (entrypoint); tests/test_mcp_protocol.py:30 (test-loader) |
| `memory_lifecycle.py` | active entry/subsystem | Implements reviewed, hash-bound memory record lifecycle transitions and reads lifecycle contract. | repository_records.py:13 (static runtime import); repository_records.py:13, 45-82 (import, tier contract, safe read/record parse); scripts/package_release.py:132 (package inclusion only) |
| `plugin_context.py` | active entry/subsystem | Read-only Plugin Context capability catalogue. | server.py:34 (python_import) |
| `preference_transaction.py` | active entry/subsystem | Serialize cooperating preference writers across threads and backend processes. | live_settings.py:20 (python_import); repository_library_controls.py:18 (python_import); runtime_registration.py:23 (python_import) |
| `project_detector.py` | unreferenced candidate | Project folder discovery helper | project_detector.py:115 (candidate-entry); server.py:1026 (overlap) |
| `relevance_gold.py` | reference/test-only | Versioned, privacy-safe relevance gold-set contract for AnisGuard. | scripts/evaluate_anisguard.py:23 (python_import); scripts/run_real_task_replays.py:26 (python_import) |
| `repository_library.py` | optional | Builds and queries scoped source/Markdown dossiers backed by a rebuildable SQLite library. | context_controller_library.py:155 (static runtime import); context_controller_library.py:155 (lazy/dynamic library use; see bridge); gem-core.cpp:9589, 9635 (native MCP dispatch loads sidecar and validates packet) |
| `repository_library_controls.py` | optional | Shared repository-library mode, scope and dispatch enforcement for HTTP, controller bridge and MCP bridge. | context_controller_library.py:13 (static runtime import); repository_library_mcp.py:180 (static runtime import); server.py:36 (static runtime import) |
| `repository_library_mcp.py` | optional | Exact-scope MCP bridge delegating library tools to shared controls/library behavior. | mcp_server.py:2345 (static runtime import); mcp_server.py:2351 (static runtime import); mcp_server.py:2344-2351 (lazy definitions/dispatch) |
| `repository_records.py` | active entry/subsystem | Scoped repository-memory browsing/detail/query and preview/apply for explicitly reviewed native note filing. | server.py:37 (static runtime import); server.py:37 (direct import); server.py:1185-1186, 1265-1300, 1581-1583 (HTTP routes and handlers) |
| `runtime_registration.py` | active entry/subsystem | Hash-bound preview and recovery for the three reviewed runtime routes. | scripts/manage_context_registration.py:17 (python_import) |
| `runtime_resolver.py` | active entry/subsystem | Previewable, reversible repository-local MCP client adapters. | server.py:38 (python_import) |
| `scheduler_transaction.py` | active entry/subsystem | Reviewed scheduler snapshots, immutable run manifests and exact recovery. | server.py:39 (python_import) |
| `server.py` | active entry/subsystem | See source module docstring | launcher.py:25 (python_import); scripts/antigravity_cli.py:28 (python_import) |
| `settings_optimizer.py` | active entry/subsystem | See source module docstring | server.py:47 (python_import) |
| `settings_state.py` | active entry/subsystem | Read-only, exact-project settings reconciliation; never starts an MCP worker. | live_settings.py:21 (python_import); server.py:40 (python_import) |
| `source_graph.py` | active entry/subsystem | Scoped, read-only Source Lens graphs and hash-bound source excerpts. | mcp_server.py:980 (python_import); mcp_server.py:703 (python_import); repository_library.py:27 (python_import) |
| `task_focus.py` | active entry/subsystem | Bounded local task-focus state with scoped IO and explicit return checks, integrated by controller and engine. | context_controller.py:2336 (static runtime import); context_controller_engine.py:805 (static runtime import); context_controller.py:2336 (controller integration) |
| `task_guidance.py` | active entry/subsystem | HTTP-facing saved task-guidance controls for the canonical repository. | server.py:42 (python_import) |
| `workflow_profiles.py` | active entry/subsystem | Resolve AnisGuard workflow preferences from the generated capability contract. | client_binding.py:21 (python_import); guided_journey.py:23 (python_import); live_settings.py:22 (python_import) |
| `working_set.py` | active entry/subsystem | Preservation-first transactions and review views for auxiliary working state. | context_controller.py:264 (python_import); context_controller.py:2241 (python_import); conversation_insights.py:1307 (python_import) |

## Top-level UI assets

| Asset | Classification | Real consumer/build pointer |
| --- | --- | --- |
| `ui/app.js` | main runtime asset | ui/index.html:4963; package.json:11; package.json:12 |
| `ui/desktop-diagnostics.js` | main runtime asset | ui/index.html:7 |
| `ui/index.html` | main entry | ui/learning-lab.html:14; ui/learning-lab.html:19; ui/app.js:311 |
| `ui/learning-lab.css` | optional retained tool | ui/learning-lab.html:8; package.json:12; package.json:13 |
| `ui/learning-lab.html` | optional retained tool | ui/index.html:80; ui/index.html:3992; server.py:1651 |
| `ui/learning-lab.js` | optional retained tool | ui/learning-lab.html:9; package.json:11; package.json:12 |
| `ui/programme.css` | lazy runtime asset | ui/programme.js:803; package.json:12; package.json:13 |
| `ui/programme.js` | main runtime asset | ui/index.html:4964; package.json:11; package.json:12 |
| `ui/project-flow.css` | optional retained tool | ui/project-flow.js:101; package.json:12; package.json:13 |
| `ui/project-flow.js` | optional retained tool | ui/app.js:4094; package.json:11; package.json:12 |
| `ui/repository-library.css` | main runtime asset | ui/index.html:10; package.json:12; package.json:13 |
| `ui/repository-library.js` | main runtime asset | ui/index.html:4965; package.json:11; package.json:12 |
| `ui/repository-records.css` | main runtime asset | ui/index.html:11 |
| `ui/repository-records.js` | main runtime asset | ui/index.html:4966 |
| `ui/source-map-tool.css` | lazy runtime asset | ui/app.js:4054 |
| `ui/source-map-tool.js` | maintained build input | ui/source-map-viewer.js:22 |
| `ui/source-map-viewer.css` | lazy runtime asset | ui/app.js:4054; ui/project-flow.js:143; package.json:12 |
| `ui/source-map-viewer.js` | maintained build input | ui/app.js:4073; ui/project-flow.js:159; scripts/build_source_map_viewer.mjs:8 |
| `ui/style.css` | main runtime asset | ui/index.html:9; ui/project-flow.css:7; ui/project-flow.css:10 |
| `ui/theme-tokens.css` | shared runtime asset | ui/learning-lab.css:1; ui/style.css:1; package.json:12 |

The runtime diagram bundle is `ui/vendor/gitdiagram/source-map-viewer.js`. The similarly named top-level file and `source-map-tool.js` are build inputs, not extra running viewers. `ui/app.js` independently opens the new tool from the header/direct link and still lazy-loads `project-flow.js` for the retained explorer. MIT notices and provenance remain intact.

## Real Records failure and contained repair

The actual desktop Records view failed on this repository: `archival_memory.md` was 311,974 bytes, above the lifecycle editor’s 262,144-byte mutation-file cap. Earlier small-fixture HTTP tests did not expose that condition.

Records now uses a separate bounded read-only file reader (4 MiB per file). It preserves regular-file/no-symlink checks, bounded descriptor reads, UTF-8 validation and refusal if a file changes or its path is replaced during the read. The 512-record grammar bound and 24,576-byte page budget remain. Source hashes are computed once per tier, rather than once per record. Lifecycle mutation limits, retrieval budgets and all existing memory bytes are unchanged.

The large-archive regression failed before the repair. Thirteen focused HTTP/native and reader-safety tests now pass, including late-record lookup/detail, pagination/source hashes, oversized files, symlinks, FIFOs, UTF-8 and path replacement. Independent review approves the repair. Actual-source browsing returned 262 records, with 15 on the first page, in a single measured 0.1945-second call. A reviewer’s synthetic near-bound 4,135,716-byte/512-record case took 2.3708 seconds; this is a bounded single measurement, not a general throughput claim. The existing parser is still proportional to bytes multiplied by record count in some steps.

After a normal, exact-owned reopen through the maintained launcher, the actual GTK/WebKit desktop displays 15 of 262 durable records. A full-UI Playwright check on this actual repository (no API mocks) verifies page1→page2→page1, exact archival detail content against the real detail response, and an archived native BM25 search matching one record with a successful native acknowledgement. No page errors were observed. This proves those consumer paths, not owner acceptance or useful learned correction transfer.

## Alignment and remaining T708 proof

The desktop Records query currently selects the checkout native executable (`gem-core`, SHA-256 `3bc616b87ddf240d6a7b71c2a59cf53fa6a3bfcf1a2158b651293bc2dc1d1d24`), while the registered native MCP uses sealed v5 (`aa6e456fc3226fd39a24f3298f287223cef5094beb3d612ca3b84c10938b2269`). The real Records query succeeded on its selected executable; this is not a whole-runtime parity claim. Neither executable was replaced. `RECORDS-NATIVE-IDENTITY.json` records this split.

Readiness hashes a maintained input allowlist and UI assets; it does not cover every imported root Python module (for example, `repository_records.py` is absent from `launch_readiness.RUNTIME_FILES`). Therefore a ready fingerprint alone cannot prove all Python consumers loaded current source. This repair was verified after an exact-owned fresh process and by the changed actual Records behavior. Expanding that coverage is a separate bounded identity follow-up, not an unreviewed runtime replacement.

The quoted v4-only instruction is stale: current Codex native and controller registrations point to immutable runtime-v5. Old v4 processes or old PIDs do not establish which runtime this chat uses. Loaded `app_diagnostics` and the new actual desktop identity are recorded separately. Antigravity’s source change permitting diagnostics on a stale backend is retained; a source patch does not by itself update the sealed v5 sidecar.

The live controller route timed out once at the start of this turn; it was not retried or presented as delivered context. Read-only profile/focus inspections succeeded: one active default human profile, no active interruption. This does not prove multi-person switching or held-out correction transfer. Existing fixture qualification is not rerun and relabelled as ordinary-use benefit. The next causal gate needs a fresh eligible ordinary-host request, a separately held-out reviewed correction, profile-isolation controls and matched host-only/assisted scoring. T708 and fixed personal-build owner acceptance remain open at 0/4. T712 remains integrated/qualified within its recorded scope, with reference/usefulness/owner and broader station gates open.

## Recommended next action

Review the detector candidate first, preserving the live server’s `user_home()` safety behavior. If consolidation is selected, use a separate exact preview/receipt and parity checks before replacing callers or retiring any file. Keep the controller layers, both source viewers, Python reference gateway, package launcher and optional host surfaces until their contracts are deliberately changed. No filing move or broad refactor follows automatically from this report.

## Detailed evidence

- `.codex/recovery/20261026T-t715-module-classification/ROOT-MODULE-INVENTORY.json`: initial hashes, AST imports and textual filename references.
- `ROOT-CLASSIFICATION.json`, `CORE-CLASSIFICATION.json`, `ROOTS-CLASSIFICATION.json`: all root modules, exact callers, purposes and qualifications.
- `UI-CLASSIFICATION.json`, `UI-REFERENCES.json`: all top-level authored UI assets.
- `DETECTOR-COMPARISON.json`: exact AST comparison and source locations.
- `RECORDS-READ-PREVIEW.json`, `RECORDS-TESTS-FINAL.log`, `RECORDS-REVIEW.md`: bounded repair and checks.
- `RUNTIME-BINDINGS.json`, final Records/native observations and `RESULT.md`: current identity and consumer evidence.

These are dated evidence, not an alternative task register.
