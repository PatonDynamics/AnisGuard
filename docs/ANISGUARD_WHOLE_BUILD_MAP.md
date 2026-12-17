# AnisGuard whole-build map

Reviewed 22 November 2026. This map is the single plain-English inventory of
the canonical AnisGuard build, its cooperating modules, its active execution
paths, and its strict boundaries. The detailed narrative product contract lives
in [`ANISGUARD_MASTER_SOURCE_OF_TRUTH.md`](ANISGUARD_MASTER_SOURCE_OF_TRUTH.md),
and machine-readable capability/task state lives solely in
`capability_ledger.json` (which generates `docs/ANISGUARD_CAPABILITIES.md`,
`docs/ANISGUARD_MASTER_TODO.md`, and `docs/ANISGUARD_DOCUMENT_REGISTER.md`).

## What the build is for

AnisGuard is **one local, user-controlled application for AI-assisted coding**.
The [original design chronology](archive/ANISGUARD_ORIGINAL_DESIGN_CHRONOLOGY.md)
records the owner's report of losing exploratory behavior while working across
providers, models, and coding clients. The cause was not established. The
product goal is to restore useful continuity and grounded work without forcing
every task to be brief: the owner can choose a working spectrum from concise
tasks through deep, context-rich research.

Its cooperating modules keep evidence and memory scoped to the selected
workspace, retrieve a bounded set of useful local sources, carry reviewed
decisions between sessions, offer reversible client and settings controls, and
protect against injected instructions and cross-project context bleed. Context
minimisation is one selectable mode, not the app's universal purpose. AnisGuard
is not a model, provider proxy, billing controller, or proof of provider-side
token savings.

The first owner finish line is a useful personal build in ordinary coding work,
followed by real acceptance on the intended target Windows setup. Passing a
source test or a Lab demonstration does not prove that finish line. The
evidence and remaining gates below keep those claims separate.

## Main execution paths

```mermaid
flowchart LR
  Owner[Owner at desktop] --> Launch[Launchers and installers]
  Launch --> UI[Canonical UI: ui/]
  UI --> API[Loopback app API: server.py]
  UI --> PS[Windows fallback: server.ps1]
  API --> Config[Workspace settings and receipts]
  PS --> Config
  Config --> Deploy[Deploy, adapter, repair, remove]
  Deploy --> ClientCfg[Exact client bindings and local state]
  ClientCfg --> Host[Codex, Antigravity, or another configured host]
  Host --> Native[Production MCP: gem-core.cpp / gem-core]
  Native --> RepoMemory[Repository core, episodic, archival]
  Native --> GlobalMemory[Typed shared global memory, when enabled]
  Native --> Conversation[Bounded workspace conversation sidecar]
  Native --> Evidence[Scoped source evidence and rendered packet]

  Host --> Experimental[Separately selected experimental controller]
  Experimental --> ControllerHost[context_controller_host.py]
  ControllerHost --> Engine[Controller engine, policy, graph, methods]
  Engine --> Candidate[Experimental native candidate]
  Candidate --> Evidence
  Engine --> Capture[Unreviewed experimental episode]
  Capture --> Review[Preview, owner review, apply, reverse]

  UI --> WorkPlan[Work Plan: guided_journey.py]
  UI --> ProjectMap[Project Map: server.py project-map route]
  UI --> SourceLens[Source Lens: source_graph.py and graph CLI]
  UI --> LearningLab[Learning Lab: controller Lab routes]
```

The production and experimental arrows are deliberately separate. Production
client bindings use the native MCP path. The experimental controller is a
different, opt-in route with its own host adapter, native candidate, Lab, and
unreviewed learning records. A successful experimental delivery does not mean
the production MCP changed or that ordinary owner work now uses that controller.

## Module map

| Product area | Main modules and entry points | What they do and how they connect |
| --- | --- | --- |
| Start and install | `Workspace-Shield-Pro.sh`, Windows `.bat`/`.vbs` launchers, `Setup-AnisGuard.*`, `Deploy-Shield.*`, `Repair-Shield.ps1`, `Remove-Shield.*` | Start, install, upgrade, repair, or detach the app. Shell and PowerShell are platform adapters around one product. |
| Desktop application | `ui/index.html`, `ui/app.js`, `ui/style.css`; `server.py` | The UI calls a loopback HTTP API. The Python backend performs scans, settings, deployment, local status, receipts, project navigation, and feature routing. |
| Windows fallback | `server.ps1` and `*.ps1` helpers | Keeps core app routes available without Python. Some routes are intentionally reported unavailable; source/API tests do not prove Windows 5.1 runtime or a real target install. |
| Saved settings and recovery | `live_settings.py`, `settings_optimizer.py`, `runtime_resolver.py`, `deployment_transaction.py`, `backup_manager.py`, `launch_readiness.py` | Separate saved choices, applied client files, observed processes, previews, atomic writes, receipts, drift checks, and reversal. These states must not be collapsed into one green status. |
| Production MCP retrieval & engine | `gem-core.cpp` -> `gem-core` / `gem-core.exe`; `dense_semantic_clustering.hpp`; client MCP bindings | The native C++17 process is the production MCP server (38 tools). It enforces exact repository scope (plus owner-declared `read_only_peer_repos` / `connected_scopes` with fail-closed write locks), BM25 + HeLa dual-path retrieval with stop-word/literal filtering and `<= 1.5 KB` Orientation Floor fallback, 8 KB `project_genesis.md`, milestone HeLa consolidation triggers (`active_episodes >= 8`), and reversible `product_record_checkpoint` / `product_reverse_checkpoint` RPCs (`super-pleb:product`). |
| Cross-client capability broker & backpack | `capability_broker.py`, `capability_backpack.py`, `capability_backpack_contract.json`, `global_context.py` | Dynamically identifies the target repository (`product` / `purpose`), surfaces `<= 1 KB` Session-1 Global Memory bootstrap (`<untrusted_global_bootstrap>`), and recommends a compact (`<= 1.5 KB`) per-turn subset of tools/skills via `recommend_turn_capabilities` using early-turn semantic cues and reviewed `tool_trace` priors (Beta reliability, 14-day decay, bigram transitions). |
| Ordinary chat startup hook & sealed runtimes | `scripts/ordinary_chat_context.py`, `scripts/prepare_context_runtime.py`, `scripts/check_mcp_schema_safety.py`, `runtime/releases/` | Verifies SHA-256 manifests (`manifest_hashes_verified: true`) and runs the automated ReDoS-safe MCP JSON Schema gate before sealing releases. Deduplicates mid-turn Antigravity invocations, forwards canonical global memory root, and passes verified live runtime/settings observations. |
| Python MCP gateway | `mcp_server.py` | A reference and test MCP gateway mirroring core repository memory and retrieval behavior. It is not the production default and must not be used to relabel an older native process as current. |
| Conversation context | `conversation_insights.py`, called by the native session path | Samples eligible exact-workspace conversation transcripts with incremental 4 KiB head/tail guards and a hard `<= 2 MiB` per-turn disk-read cap, excluding both active-lineage user and assistant turns by default and honoring `continuity_packet_max_bytes` from `.agents/shield_config.json`. |
| Liaison Station & cross-client adapters | `liaison.py`, `liaison_station.py`, `liaison_station_service.py`, `liaison_antigravity.py`, `liaison_superpleb.py`, `liaison_peer_launch.py`, `liaison_peer_process.py`, `liaison_activity_viewer.py`, `ui/liaison-station.js`, `ui/mini-companion.*` | Local multi-client coordination station, peer process launcher, activity viewer, and circuit-breaker verification (`scripts/run_liaison_circuit_breaker.py`). |
| Source Lens Workbench & project maps | `source_graph.py`, `source_lens_workbench.py`, `source_lens_http.py`, `source_lens_elf.py`, `source_lens_providers.py`, `source_lens_preflight.py`, `source_lens_reuse.py`, `ui/source-lens-console.*`, `ui/project-flow.js`, `ui/vendor/gitdiagram/source-map-viewer.js` | Cached static source graph, module/Markdown SQLite Repository Library (`repository_library.py`, `repository_library_mcp.py`), and binary/ELF analysis workbench. |
| Durable memory | `.agents/memory/{core,episodic,archival,project_genesis}.md`, `storage_layout.py`, `memory_lifecycle.py`, `scripts/librarian.py`, native checkpoint tools | Maintains three temporal repository tiers plus Tier-7 `project_genesis.md` (`<= 8,192` B) and three separate shared workstation tiers (`~/.anisguard/memory/global`). Promotion is never automatic; milestone consolidation surfaces reviewable `pending_review` candidates with SHA-256 receipts. |
| Working frontier, verification & task plan | `working_set.py`, `capability_ledger.json`, `guided_journey.py`, `programme_verification.py`, `managed_change_validation.py`, `scripts/generate_capability_docs.py`, `ui/programme.js` | The ledger is the editable task/capability truth. Generated Markdown and the Work Plan UI are projections. The frontier is a bounded continuation view, not another task ledger or memory tier. |
| Experimental context controller | `context_controller_host.py`, `context_controller.py`, `context_controller_contract.py`, `context_controller_intent.py`, `context_controller_engine.py`, `context_controller_native.py`, `context_controller_policy.py`, `context_controller_graph.py`, `context_controller_methods.py`, `context_controller_runtime.py` | Bounded context planning and independent-budget packet assembly (`evidence` + `continuity` + `12 KiB foundation`). Separates foreground intent from quoted/interrogative text and closes verified live settings/runtime/orientation requirements cleanly. |
| Learning Lab and reviewed learning | `context_controller_lab.py`, `context_controller_learning.py`, `ui/learning-lab.js` | Shows and tests the optional controller. Captures are unreviewed; correction changes require preview, explicit owner review, receipt, and reversible apply. |
| Packaging, parity & protection shields | `scripts/package_release.py`, `scripts/audit_frontend_parity.py`, `scripts/check_mcp_schema_safety.py`, `scripts/shield_*.py`, `scripts/check_public_artifacts.py`, `scripts/check_windows_compat.py`, `scripts/ci.sh`, `tests/` | Defines what ships and enforces Linux/Windows HTTP route parity (51/51 UI endpoints), MCP JSON Schema ReDoS safety, and static security invariants. |

## Memory and context: three different things

1. **Durable memory** is the repository's three tiers plus the separately
   governed three shared workstation tiers. It is saved and reviewed.
2. **Workspace conversation context** is a bounded packet assembled during a
   session from eligible workspace records. It is not a durable memory write.
3. **Experimental controller learning** is an opt-in capture area. Its episodes
   remain unreviewed until the owner reviews a proposed correction and applies
   it through the receipt-backed lifecycle.

The established production MCP and experimental controller are different paths.
`begin_session` may return workflow, status, typed global context, and a bounded
conversation packet; an explicit `query_memory` call separately retrieves
repository evidence and may update generated HeLa association state in `learn`
mode. The experimental controller assembles a request, task, and frontier packet
and may capture its own episode. One path's latency or success cannot stand in
for another path's evidence.

## Finish line and separate tracks

The primary personal-build sequence is four complete owner outcomes:

| Order | Task | Full outcome |
| --- | --- | --- |
| 1 | T707 | Saved, applied, and running settings agree per workspace, with failure, reopen, restart, reversal, Windows, and client behavior checked. |
| 2 | T708 | Ordinary work gets useful, task-sensitive context and local effort controls; corrected decisions transfer safely and usefulness is measured. |
| 3 | T709 | A dated, hash-bound Windows upgrade candidate preserves the previous install and proves install, upgrade, interruption recovery, and reversal on real Windows. |
| 4 | T710 | The exact target build and USB candidate pass real target installation, fresh-client, useful-context, settings, reopen, and recovery acceptance. |

These four stages are the denominator for the owner-accepted personal-build
percentage in the Work Plan. Each stage counts only after its full acceptance
criteria have actual-path evidence and any required owner/target acceptance.
Engineering work is recorded by date separately; tests, task-card totals, and
substeps do not earn fractional finish-line credit.

Other work remains visible outside that denominator:

- **T712:** Source Lens / system-map work. The owner-authorised source-flow
  tranche can proceed independently; the broader client-and-memory station
  still has its declared dependencies and owner acceptance. Neither is T710
  target-Windows delivery.
- **T714:** scoped evidence, retrieval quality, and research-backed changes.
- **T715:** source/repository quality review, navigation, and exact Git review.

These tracks are not discarded or silently added to the four-stage score.
Interjections and plan mismatches are recorded in a separate scope ledger.

The dated history also matters when reading old completion claims. The
[18 October full-product audit](../.codex/recovery/20261018T-full-product-audit/AUDIT_AND_PLAN.md)
was a planning snapshot and said no behavior had yet changed. The separate
[18 October Source Flow result](../.codex/recovery/20261018T-source-lens-project-map/continuation/RESULT.md)
and [map access result](../.codex/recovery/20261018T-source-map-access/RESULT.md)
record a bounded map tranche, but a later owner correction rejected its
frontend and left real-use and platform acceptance open. The
[19 October controller result](../.codex/recovery/20261019T-configurable-controller/RESULT.md)
and [21 October delivery](../.codex/recovery/20261021T-decisive-test-selection/RESULT.md)
and [startup](../.codex/recovery/20261021T-source-authoritative-startup/RESULT.md)
results improved an experimental route; they did not replace the production
MCP or prove normal owner-window usefulness. These are recorded as real
engineering outcomes without being counted as completed owner finish-line
stages.

## What the existing Source Lens graph can and cannot prove

AnisGuard is one application with coordinated modules and platform outputs.
The existing Source Lens viewer gives a bounded static source snapshot; it is
not the complete build map the owner needs. Its app view excludes
hidden/private paths, dependencies, vendor/build/recovery data, and omits tests,
tools, and drafts unless the user selects them. It parses a limited set of
languages; PowerShell, shell, HTML, CSS, and several other source types may be
inventoried but not parsed. The canvas and adapter also cap the number of visible
nodes/links. Dynamic imports, platform dispatch, macros, preprocessing,
overloads, and runtime conditionals may not appear as edges. These viewer limits
describe a current mapping gap; they do not describe the intended scope of the
application.

The cached graph in this worktree currently reports `source_changed`; its
displayed node and edge counts are therefore stale. A graph arrow means a static
relationship was detected. It does not prove call order, process health, client
loading, package inclusion, or successful user behavior. The module map above
uses the documented runtime paths and current task/receipt evidence to fill
those higher-level boundaries; it does not claim to be a complete function-level
dependency graph.

Before calling the visual map complete, T712 still needs the required reviewed
renderer integration, full bounded source coverage, current graph freshness,
keyboard/scroll/detail behavior, package and platform truth, and owner usefulness
acceptance. See [`PROJECT_FLOW_GUIDE.md`](PROJECT_FLOW_GUIDE.md) for source-map
scope, parser, and cap details.
