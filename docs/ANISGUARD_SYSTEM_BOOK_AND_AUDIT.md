# AnisGuard system reference and release preparation

Dated engineering reference, 9 November 2026. This is an orientation document,
not the product authority or proof that a current client has loaded a build.
The canonical product contract is [the master source of truth](ANISGUARD_MASTER_SOURCE_OF_TRUTH.md);
structured capability and programme state live in [the ledger](../capability_ledger.json).
The function inventory below was recorded during the original audit and must be
checked against current source when implementing changes.

## 1. Current position and evidence

This developer-source candidate intentionally omits private owner programme, progress and closure records, diaries, and owner acceptance evidence. No accepted outcome count, completed-task count, or owner-completion score is asserted here. The retained task register is descriptive engineering input and does not replace the missing owner evidence.

Source commit: `05437f99f9b8c9bf0177d3b1a3b3d5ff99a50f93`. This local candidate is not a publication or licence clearance.

## 2. Architecture and what remains to prove

| Layer | Existing mechanism | Evidence boundary and relevant follow-up |
| --- | --- | --- |
| Native retrieval | BM25 lexical ranking, repository scoping and HeLa associations | Index freshness, filesystem eligibility and revocation must survive caching. HeLa associations do not establish semantic understanding or owner acceptance. |
| Memory | Three repository tiers and three typed shared workflow tiers, with reviewed lifecycle transitions | Saving, retrieving, promoting and using a decision are separate events. Verify complete checkpoint content, not only a matching summary. |
| Context controller | Bounded intent, evidence, policy and grounding readers | Literal rules are fallible and are never permission grants. Test the real consumer, including prohibitions, quotes, corrections and unresolved wording. |
| Source library | SQLite source/doc catalogues and static relationships | Static links and fetched packets do not prove runtime execution or answer use. Preserve source identity and explicit stale/unavailable states. |
| Conversation continuity | Exact-workspace Codex/Antigravity sampling and bounded provenance | Empty bounded results do not prove that no history exists. Active-host delivery must be observed separately. |
| App and clients | Local HTTP/native UI, scoped MCP registrations and client diagnostics | Configured, running, protocol-responsive and client-loaded are distinct states. A pre-detector process needs initial adoption before in-place updates can work. |
| Platform support | Linux native runtime and Windows fallback/backend paths | Linux process-control tests and Windows crosscompiler syntax are not Windows runtime acceptance. |
| Distribution | Existing runnable-app packages; developer-source export needs its own profile | Tests, CI and build inputs belong in source exports. Personal programme receipts, live configurations and Git history do not become public merely because paths were replaced. |

## 3. Performance findings and current repairs

Commit `4e2656a` removed a duplicate refresh check and added connected in-memory
indexes plus timeout-bounded Linux helper execution. These are concrete source
changes. They do not establish a measured end-to-end speedup or eliminate every
per-query filesystem check. No two-second freshness waiver is introduced here:
a performance change must preserve immediate file eligibility and revocation.

Independent actual-path review reproduced three follow-up defects: a checkpoint
truncated after its summary was still reported saved; stdout EOF before process
exit caused roughly 15 CPU seconds of spinning during a 15-second timeout; and
revoked scopes retained their cached index contents. The connected cache did
preserve tested content refresh, symlink exclusion and retrieval refusal after
revocation. Final repair qualification is recorded in the dated takeover report;
source changes alone must not be described as loaded in every client.

Timeout handling bounds the managed helper/process group. A deliberately detached
session is a separate containment boundary. Do not claim universal descendant
containment from a process-group kill. Likewise, the earlier Markdown parsing
complexity/2.37-second claim needs a reproducible workload before driving a rewrite.

Moving declarations into headers does not by itself reduce total C++ compilation
time. Measure the translation-unit/build path before promising faster builds or
splitting a cohesive engine. An optional embedding/reranking path is a research
choice requiring a measured retrieval gap, resource budget and held-out evaluation;
it is not a prerequisite for this local repair or a claim of being "best".

## 4. Context efficiency, authority and comparison with working systems

The intended workflow is to locate relevant code quickly, read the full functions
and connected callers needed for correctness, then return a compact evidence
packet. Reading every file and forcing tiny arbitrary slices are both poor defaults.
Keep detailed receipts and inventories on disk. Use one meaningful phase record
and a verified checkpoint rather than repeatedly placing full status tables in the
model context. Measure delivered bytes and latency; provider billing is separate.

Host Turbo/Auto-Run controls command approval. The owner's current request controls
the outcome and scope. An acknowledgement-only request starts no implementation;
an explicit fix request can proceed through necessary recoverable changes without
per-file permission prompts. An open ledger task cannot overrule the current turn.
Rules should encode that distinction, not guess intent from an action keyword.
No transcript evidence here proves that one instruction caused every prior miss.

Useful comparisons come from mechanisms rather than completion scores:

- [SQLite FTS5](https://www.sqlite.org/fts5.html) supplies lexical ranking and
  documented consistency/integrity controls. The relevant lesson is to keep
  source-of-truth updates and indexes consistent, not to assume a different
  database automatically fixes retrieval quality.
- [LlamaIndex ingestion](https://developers.llamaindex.ai/python/framework/module_guides/loading/ingestion_pipeline/)
  separates transformations, cache and document-store persistence. This supports
  checking cache identity and changed-document behavior explicitly. It does not
  require adding an embedding service to AnisGuard.
- [Qdrant's hybrid query API](https://qdrant.tech/documentation/search/hybrid-queries/)
  composes candidate retrieval and ranking stages, including rank fusion. It is
  a concrete comparison for a future measured lexical-recall gap; there is no
  same-corpus benchmark here establishing that AnisGuard is better or worse.

For AnisGuard, compare cold/warm retrieval latency, source scans, eligible-source
recall, correction retention, packet bytes and answer use on the same tasks.
Preserve the personal-workspace boundaries and evaluate changes on held-out cases
before promoting a new algorithm or learned preference.

## 5. Subsystem and selected-function inventory

The original 9 November static inventory groups AnisGuard into **8 architectural layers** across **69 root Python modules**, **37 operational scripts**, **1 native C++17 engine (`gem-core.cpp`)**, **1 Windows PowerShell backend (`server.ps1`)**, and **20 Web UI assets (`ui/`)**.

```mermaid
flowchart TD
    subgraph Clients["AI Hosts & Desktop Shell"]
        AGY["Antigravity IDE (7 Scoped MCP Connections)"]
        CDX["Codex CLI / Desktop"]
        UI["AnisGuard Web / pywebview Desktop UI (ui/app.js)"]
    end

    subgraph NativeMCP["Layer 1: Native C++17 Engine (gem-core.cpp — 32 MCP Tools)"]
        RPC["JSON-RPC Loop + Linux execv Hot-Upgrade"]
        BM25["Scoped BM25 Lexical Index + Connected Repo Indexer"]
        HELA["HeLa Hebbian Graph (Learn / Read-Only / Off)"]
        MEM["6-Tier Memory Store (Core / Episodic / Archival + 3 Global)"]
    end

    subgraph PythonSidecars["Layer 2–5: Python Sidecars & Context Intelligence"]
        FLOW["context_flow.py & conversation_insights.py"]
        LIB["repository_library.py & source_graph.py (.agents/library/repository.sqlite3)"]
        CTRL["19x context_controller*.py (Intent, Meaning, Circuit, Grounding, Lab)"]
        LIAISON["liaison.py & liaison_host.py (Cross-Agent Task Board)"]
    end

    subgraph HTTPBackend["Layer 6–8: Local Backend, Recovery & Governance"]
        SRV["server.py (Linux/Cross-Platform HTTP) & server.ps1 (Windows HTTP)"]
        LIVE["live_settings.py, settings_state.py & deployment_transaction.py"]
        WORK["working_set.py, capability_ledger.json & task_focus.py"]
    end

    AGY --> RPC
    CDX --> RPC
    UI --> SRV
    RPC --> BM25
    RPC --> HELA
    RPC --> MEM
    RPC --> FLOW
    RPC --> LIB
    RPC --> LIAISON
    SRV --> LIVE
    SRV --> LIB
    SRV --> CTRL
    SRV --> WORK
```

---

### Layer 1: Native C++17 Engine & MCP Gateway
**Files:** [`gem-core.cpp`](../gem-core.cpp) (`13,148` lines), [`mcp_server.py`](../mcp_server.py) (`2,708` lines), [`anisguard_contract.py`](../anisguard_contract.py) (`1,195` lines)

#### [`gem-core.cpp`](../gem-core.cpp) — Core Functions & Responsibilities
1. **Contract, Scope & Path Safety (`L1–L2000`):**
   - `canonicalScopePath()`, `repositoryDataPathAllowed()`, `shouldSkipIndexedDirectory()`, `shouldSkipFile()` (`L3670–L3730`): Enforces strict repository boundary containment, skips symlinks, excludes `.git`, `node_modules`, `.venv`, and generated `.agents/shield_config.json` working metadata so live settings writes do not invalidate the BM25 source index.
2. **Six-Tier Memory & HeLa Lifecycle Engine (`L2001–L4024`):**
   - `buildRepositoryMemorySnapshot()`, `recordMemoryCheckpoint()`, `queryGlobalMemory()`, `getGlobalContext()`: Reads and writes structured Markdown memory blocks with SHA-256 content hashes, secret detection (rejecting API keys/tokens), duplicate detection, and provenance tags.
   - `loadHeLaState()`, `saveHeLaStateAtomic()`, `inspectHeLaLifecycle()`, `reviewHeLaLifecycle()`, `reverseHeLaLifecycle()`, `proposeHeLaConsolidation()`: Manages the Hebbian learning (`HeLa`) co-occurrence graph (synaptic weights between co-retrieved files/records, decay, consolidation, and hash-bound reversal).
3. **BM25 Source Indexing & Query Decomposition (`L4025–L6500`):**
   - [`indexNeedsRefresh()`](../gem-core.cpp#L4026-L4065): Walks the repository directory tree to verify whether any indexed source file's size/mtime/hash changed relative to `cachedIndex.sources`.
   - [`buildIndex()`](../gem-core.cpp#L4272-L4380): Crawls allowed source extensions, chunks code/Markdown on structural boundaries, computes BM25 document lengths and term frequencies, and preserves prior Hebbian graph weights.
   - `decomposeQuery()`, `scoreChunksBM25()`, `relationshipEvidence()`: Splits multi-clause queries into up to `workflow.queryBranches` sub-queries, ranks chunks via BM25 + HeLa associative boost, and extracts static import/call relationships.
4. **Live Settings, Connected Scopes & Sidecar Bridges (`L8900–L10979`):**
   - `loadLiveSettingsOverlay()`, `applyLiveSettingsTool()`, `previewLiveSettingsTool()`, `inspectLiveSettingsTool()`: Resolves live preferences (`workflow_profile`, `memory_policy`, `retrieval_mode`, `hela_mode`, `global_context_mode`, `connected_scopes`) from `.agents/shield_config.json` + in-memory session overrides, pinning `(st_dev, st_ino)` directory identities for authorized `connected_scopes`.
   - `sampleConversationContextFromSidecar()` (`L9400`), `runLiaisonSidecar()` (`L9650`), [`runBoundedDesktopChild()`](../gem-core.cpp#L9875), `runRepositoryLibrarySidecar()` (`L10260`), `runContextFlowSidecar()` (`L10415`): Invokes Python sidecars for transcript sampling, liaison tasks, desktop diagnostics, SQLite library queries, and unified context flows.
5. **MCP Server Loop & Zero-Restart Linux `execv` Hot-Upgrade (`L10980–L13148`):**
   - [`runMcpServer()`](../gem-core.cpp#L10890-L12955): Implements the 32-tool JSON-RPC 2.0 server over `stdin`/`stdout`.
   - **Zero-Restart Hot-Upgrade (`L11072–L11104`):** On Linux, before dispatching a JSON-RPC request line (when `std::cin.rdbuf()->in_avail() == 0`), checks `stat(configuredExecutablePath)`. If the on-disk binary was rebuilt (`st_ino` or `st_mtime` changed), serializes `nativeSessionId`, `sessionOverrides`, `connectedRootIdentities`, and `pendingHotExecLine` into `ANISGUARD_HOTEXEC_*` environment variables and calls `::execv()` to upgrade the process image in-place without dropping the client's stdio pipe.

#### [`mcp_server.py`](../mcp_server.py) (`2,708` lines, 64 defs/classes)
- Python reference MCP gateway and parity implementation for all 32 MCP tools (`query_memory`, `begin_session`, `execute_context_flow`, `settings_inspect/preview/apply`, `repository_library_*`, `liaison_*`, `inspect/review/reverse_hela_*`). Enforces `read_only_connected` isolation when a tool is invoked against an authorized `connected_scopes` repository.

---

### Layer 2: Six-Tier Memory, Records & Compaction Safety
**Files:** [`memory_lifecycle.py`](../memory_lifecycle.py) (`1,594` lines), [`repository_records.py`](../anisguard/platform/repository_records.py) (`462` lines), [`global_context.py`](../anisguard/core/global_context.py) (`475` lines), [`compaction_pipeline.py`](../anisguard/core/compaction_pipeline.py) (`417` lines), [`hela_graph.py`](../anisguard/core/hela_graph.py) (`332` lines), [`scripts/librarian.py`](../scripts/librarian.py) (`629` lines), [`scripts/compaction_guard.py`](../scripts/compaction_guard.py) (`946` lines)

- **[`memory_lifecycle.py`](../memory_lifecycle.py) (64 defs/classes):** Parses, validates, promotes, supersedes, archives, and reverses records across the 3 repository memory tiers (`core_memory.md`, `episodic_memory.md`, `archival_memory.md`) and 3 global memory tiers (`~/.anisguard/global_memory/`). Every mutation requires a preimage SHA-256 hash and writes a reversible receipt.
- **[`repository_records.py`](../anisguard/platform/repository_records.py) (14 defs/classes):** Powers the UI Records tab and HTTP record browser. Uses a bounded 4 MiB streaming file reader (`_read_memory_file_bounded`) that verifies regular-file identity (`st_dev`, `st_ino`, `st_size`, `st_mtime_ns`) before and after read so large archival files (`311+ KB`) paginate cleanly in ~0.19s without hitting the 256 KB mutation cap.
- **[`global_context.py`](../anisguard/core/global_context.py) (18 defs/classes):** Enforces the `off` / `on_demand` / `always_bootstrap` policy for shared global context, restricting eligible records to five safe `system_workflow` types (`workflow_preference`, `machine_capability`, `installed_client_fact`, `operating_playbook`, `system_change`) and blocking private repo facts or secrets.
- **[`compaction_pipeline.py`](../anisguard/core/compaction_pipeline.py) (13 defs/classes) & [`scripts/compaction_guard.py`](../scripts/compaction_guard.py) (40 defs/classes):** Implements the "Save-First Before Compaction" transaction (`run_save_first`), verifying that an episodic memory checkpoint is written and read-back verified before allowing a host context compaction handoff. *(Audit note: `compaction_pipeline.py` currently has no dedicated `tests/test_compaction_pipeline.py` file and is tested only indirectly via `scripts/save_before_compaction.py`; adding a direct unit test file is recommended.)*

---

### Layer 3: Repository Source Library & Static Code Intelligence
**Files:** [`repository_library.py`](../anisguard/core/repository_library.py) (`3,586` lines), [`repository_library_controls.py`](../anisguard/core/repository_library_controls.py) (`660` lines), [`repository_library_mcp.py`](../repository_library_mcp.py) (`279` lines), [`source_graph.py`](../anisguard/core/source_graph.py) (`1,521` lines)

- **[`repository_library.py`](../anisguard/core/repository_library.py) (71 defs/classes):** Builds and queries the rebuildable SQLite code/documentation library at `.agents/library/repository.sqlite3`.
  - `preview_build(repo_root)` / `apply_build(repo_root)`: Scans all tracked/maintained Python, C++, PowerShell, JS, CSS, HTML, and Markdown files; extracts symbols, imports, headings, roles, and SHA-256 digests; and populates `.agents/library/repository.sqlite3`.
  - `inspect(repo_root)`, `dossier(repo_root, path, ...)`, `query(repo_root, query_text, active_path, ...)`, `record_usage(repo_root, ...)`: Serves bounded 5-to-10 item structural dossiers with incoming/outgoing import edges, Markdown section summaries, and freshness checks (`fresh` vs. `stale` source hashes). Respects `read_only=True` on connected scopes so foreign repositories are never mutated.
- **[`source_graph.py`](../anisguard/core/source_graph.py) (61 defs/classes):** Powers Source Lens and the GitDiagram/Mermaid + Cytoscape architecture visualizers. Parses Python AST imports, JS/HTML asset links, and C++/PowerShell entrypoints into a static dependency graph with exact line-range locators.

---

### Layer 4: Conversation Continuity, Context Flow & Working Frontier
**Files:** [`conversation_insights.py`](../conversation_insights.py) (`4,956` lines), [`context_flow.py`](../context_flow.py) (`926` lines), [`working_set.py`](../working_set.py) (`3,183` lines), [`task_focus.py`](../anisguard/core/task_focus.py) (`1,644` lines), [`task_guidance.py`](../anisguard/core/task_guidance.py) (`192` lines)

- **[`conversation_insights.py`](../conversation_insights.py) (132 defs/classes):** Samples local Codex (`~/.codex/sessions`) and Antigravity (`~/.gemini/antigravity/brain`) conversation transcripts scoped to the active repository. Strips boilerplate tool dumps, filters secrets, prevents unanswered-query echo, and returns bounded continuity sections (`sample_conversation_context`).
- **[`context_flow.py`](../context_flow.py) (22 defs/classes):** Implements `execute_context_flow`, the one-call unified context orchestrator that combines repository memory (`core`/`episodic`/`archival`), source relationships, repository library dossiers, and conversation continuity into a single token-budgeted packet.
- **[`working_set.py`](../working_set.py) (90 defs/classes):** Manages `.agents/working/` state and `capability_ledger.json` orientation views (`orientation --repo ...`, `inspect --brief`), binding task acceptance criteria and next actions to exact file SHA-256 hashes.
- **[`task_focus.py`](../anisguard/core/task_focus.py) (40 defs/classes) & [`task_guidance.py`](../anisguard/core/task_guidance.py) (8 defs/classes):** Tracks urgent task detours (`interruption` / `resumption` stack) and implements the owner's `Off` / `Reference only` / `Linear` plan-steering modes.

---

### Layer 5: Context Controller & Developer Learning Engine (19 Modules)
**Files:** [`context_controller.py`](../anisguard/controller/context_controller.py) (`2,499` lines) plus 18 `context_controller_*.py` modules and [`developer_profile.py`](../anisguard/core/developer_profile.py) (`1,026` lines)

| Module | Lines / Defs | Exact Responsibility |
| :--- | :---: | :--- |
| [`context_controller.py`](../anisguard/controller/context_controller.py) | 2,499 / 39 | Top-level request preparation and candidate orchestration over native evidence, library dossiers, task focus, and learned policy. |
| [`context_controller_engine.py`](../anisguard/controller/context_controller_engine.py) | 1,412 / 32 | Persistent per-repository controller service managing native worker lifecycle and derived state. |
| [`context_controller_runtime.py`](../anisguard/controller/context_controller_runtime.py) | 844 / 20 | Request-local switchboard executing intent, graph, circuit, and grounding stages over engine state. |
| [`context_controller_host.py`](../context_controller_host.py) | 1,854 / 28 | MCP host adapter (`anisguard-experimental-controller-host`) providing `controller_run_turn` with handle lifecycle and owner correction preview/apply. |
| [`context_controller_learning.py`](../anisguard/controller/context_controller_learning.py) | 1,622 / 41 | Supervised episode capture and reviewed preference learning from explicit owner corrections/outcomes. |
| [`context_controller_methods.py`](../context_controller_methods.py) | 1,699 / 76 | Bounded method bank and feature extractors for scoring evidence candidates. |
| [`context_controller_policy.py`](../anisguard/controller/context_controller_policy.py) | 1,471 / 41 | Policy evaluator combining explicit user constraints, intent clauses, and learned weights. |
| [`context_controller_joint.py`](../context_controller_joint.py) | 945 / 10 | Joint meaning-and-evidence state tracker across multi-turn conversations. |
| [`context_controller_grounding.py`](../context_controller_grounding.py) | 747 / 17 | Sparse wording alignment and grounded claim verification. |
| [`context_controller_config.py`](../anisguard/controller/context_controller_config.py) | 638 / 20 | Versioned per-repository controller configuration and profile binding. |
| [`context_controller_native.py`](../anisguard/controller/context_controller_native.py) | 618 / 23 | Bridge from controller runtime to native `gem-core` evidence packets. |
| [`context_controller_meaning.py`](../anisguard/controller/context_controller_meaning.py) | 602 / 9 | Projects user prompt clauses onto orthogonal meaning axes (action, scope, risk, verification). |
| [`context_controller_circuit.py`](../anisguard/controller/context_controller_circuit.py) | 519 / 12 | Tractable sum-product circuit inference for combining evidence probabilities. |
| [`context_controller_graph.py`](../anisguard/controller/context_controller_graph.py) | 430 / 4 | Constructs local dependency/relevance subgraphs for candidate selection. |
| [`context_controller_contract.py`](../context_controller_contract.py) | 421 / 19 | Shared dataclasses, schema validators, and error types across all 19 controller files. |
| [`context_controller_intent.py`](../anisguard/controller/context_controller_intent.py) | 348 / 9 | Deterministic clause splitter and imperative/negation extractor for user prompts. |
| [`context_controller_lab.py`](../context_controller_lab.py) | 307 / 13 | Loopback HTTP adapter for the UI Learning Lab (`ui/learning-lab.html`). |
| [`context_controller_dynamics.py`](../context_controller_dynamics.py) | 298 / 7 | Formats typed native bundle inputs for dynamic reranking. |
| [`context_controller_library.py`](../anisguard/controller/context_controller_library.py) | 286 / 6 | Connects controller candidate expansion to `repository_library.py` dossiers. |
| [`developer_profile.py`](../anisguard/core/developer_profile.py) | 1,026 / 36 | Multi-developer profile isolation (up to 5 human profiles per repo) so personal learned preferences never bleed across users. |

---

### Layer 6: Multi-Agent Liaison, Client Bindings & Live Settings
**Files:** [`live_settings.py`](../anisguard/core/live_settings.py) (`612` lines), [`settings_state.py`](../anisguard/platform/settings_state.py) (`467` lines), [`liaison.py`](../liaison.py) (`1,873` lines), [`liaison_host.py`](../anisguard/liaison/liaison_host.py) (`2,116` lines), [`liaison_adapter.py`](../anisguard/liaison/liaison_adapter.py) (`250` lines), [`client_binding.py`](../anisguard/platform/client_binding.py) (`457` lines), [`runtime_registration.py`](../anisguard/platform/runtime_registration.py) (`1,036` lines), [`runtime_resolver.py`](../anisguard/platform/runtime_resolver.py) (`327` lines), [`agent_launch.py`](../agent_launch.py) (`515` lines)

- **[`live_settings.py`](../anisguard/core/live_settings.py) (23 defs/classes) & [`settings_state.py`](../anisguard/platform/settings_state.py) (13 defs/classes):** Provides zero-restart `inspect` / `preview` / `apply` for repository settings (`workflow_profile`, `memory_policy`, `retrieval_mode`, `hela_mode`, `global_context_mode`, `connected_scopes`). Validates canonical directory identities (`st_dev`, `st_ino`) and writes atomically under [`preference_transaction.py`](../anisguard/platform/preference_transaction.py) locks.
- **[`liaison.py`](../liaison.py) (73 defs/classes) & [`liaison_host.py`](../anisguard/liaison/liaison_host.py) (81 defs/classes):** Implements the structured cross-agent task/evidence board (`liaison_inspect`, `liaison_preview`, `liaison_apply`, `liaison_reverse`) so Codex and Antigravity can post tasks, claim work, attach evidence receipts, and reverse mutations safely.
- **[`client_binding.py`](../anisguard/platform/client_binding.py), [`runtime_registration.py`](../anisguard/platform/runtime_registration.py), [`runtime_resolver.py`](../anisguard/platform/runtime_resolver.py):** Manages MCP client registrations in `~/.gemini/antigravity/mcp_config.json` and `~/.codex/config.toml` with hash-bound backup and rollback.

---

### Layer 7: Local HTTP Servers & Desktop/Web UI
**Files:** [`server.py`](../server.py) (`5,686` lines, 180 defs/classes), [`server.ps1`](../server.ps1) (`6,311` lines), [`launcher.py`](../launcher.py) (`133` lines), [`desktop_diagnostics.py`](../desktop_diagnostics.py) (`941` lines), [`launch_readiness.py`](../anisguard/platform/launch_readiness.py) (`508` lines), [`guided_journey.py`](../anisguard/platform/guided_journey.py) (`1,935` lines), and [`ui/*`](../ui/index.html)

- **[`server.py`](../server.py) (180 defs/classes):** The canonical Python HTTP backend serving the UI and JSON APIs (`/api/status`, `/api/deploy`, `/api/undo`, `/api/panic`, `/api/live-settings/*`, `/api/records/*`, `/api/library/*`, `/api/source-map/*`, `/api/programme/*`, `/api/learning-lab/*`, `/api/scheduler/*`, `/api/desktop-diagnostics/*`). Protected by per-session CSRF/auth tokens and strict loopback origin checks.
- **[`server.ps1`](../server.ps1) (`6,311` lines):** Native PowerShell 5.1 HTTP listener providing Windows fallback parity when Python is unavailable or when running Windows-native deployment/repair flows.
- **Web UI (`ui/`):**
  - [`ui/index.html`](../ui/index.html) (`5,445` lines) & [`ui/app.js`](../ui/app.js) (`7,860` lines): Main dashboard, Guided vs. Advanced mode toggle, project selector, ANIS layer shield controls, live settings cards, and recovery controls.
  - [`ui/programme.js`](../ui/programme.js) (`1,094` lines): Interactive Work Plan and task guidance UI.
  - [`ui/repository-library.js`](../ui/repository-library.js) (`1,592` lines) & [`ui/repository-records.js`](../ui/repository-records.js) (`746` lines): Interactive Repository Library dossier browser and 6-tier Memory Records browser.
  - [`ui/source-map-tool.js`](../ui/source-map-tool.js) (`1,232` lines), [`ui/source-map-viewer.js`](../ui/source-map-viewer.js) (`435` lines), & [`ui/project-flow.js`](../ui/project-flow.js) (`2,112` lines): Dual interactive architecture visualizers (GitDiagram/Mermaid diagram pan-zoom viewer + Cytoscape node/edge explorer).
  - [`ui/learning-lab.html`](../ui/learning-lab.html) (`471` lines) & [`ui/learning-lab.js`](../ui/learning-lab.js) (`950` lines): Standalone Learning Lab interface for testing controller turns and reviewing learned episodes.

---


## 6. Bounded release-preparation sequence

1. Independently review and repair the latest runtime and intent changes, with
   focused regressions, one broader gate and a reversible binary installation.
2. Prepare a distinct developer-source candidate from the current source plus
   reviewed changes. Keep the personal checkout and Git history intact. Omit live
   configurations/private records, derive portable examples and disclose omitted
   owner acceptance evidence explicitly.
3. Qualify the actual exported tree: required sources, tests, CI/build inputs,
   notices, generated views, privacy checks and reproducible hashes. Do not weaken
   canonical receipt validation or fabricate historical evidence to make it pass.
4. Resolve remaining provenance, contribution and target-platform gates against
   concrete evidence. Keep public release deferred until the owner opens it.

A path-clean working tree does not sanitize earlier Git objects. A source snapshot
without history is a separate artifact; it is not authorization to publish the
personal repository. The canonical programme remains the authority for numbered
milestone acceptance, and this preparation creates no new owner acceptance.
