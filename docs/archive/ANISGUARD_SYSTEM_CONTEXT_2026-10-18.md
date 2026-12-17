# AnisGuard: complete system context for architecture review

Snapshot date: **18 October 2026, UTC**. Product version: **1.5.0**. Installed Linux native MCP version: **1.11.2**. Repository: `workspace-shield`; `<REPO>` below means its exact canonical root, without publishing the owner's home-directory path.

This is a self-contained explanation for a ChatGPT reasoning conversation. It describes the system, execution routes, state boundaries, recent implementations, failed experiments and remaining decisions. It is a derived snapshot, not a replacement for the source code or canonical task ledger. Uploading this file provides written context; it does not connect that chat to the local application, repository, MCP process or live settings.

## 1. Read this first

AnisGuard is a local control, retrieval, repository-memory and recovery application for coding agents. Its practical purpose is to help an agent find relevant project evidence, retain verified continuity and operate within the correct repository while letting the developer control exploration and local overhead.

The currently running generative intelligence is the **host coding agent's model**. AnisGuard supplies tools, evidence, instructions, settings and coordination records. There is no adopted local embedding model, vector database, autonomous small-model conductor or trained routing model in the production path.

Five distinctions prevent most misunderstandings:

1. **Control panel versus agent connection:** the local HTTP application manages settings and actions; the coding client normally talks directly to a separate native MCP process over standard input/output.
2. **Evidence retrieval versus answer generation:** C++ BM25/HeLa selects evidence; the external host model interprets it and writes the answer. Retrieval does not modify that model's weights.
3. **Memory versus current work:** three repository memory tiers hold durable facts/history. The working frontier and delegate briefs are separate temporary coordination state.
4. **Code graph versus runtime flow:** the source map shows statically extracted connections. It does not observe a live request, prove a runtime call or demonstrate useful answer delivery.
5. **Saved versus adopted:** a preference can be saved without being applied to a project, loaded by a process, accepted by a client or demonstrated in conversation.

The latest bounded implementation is complete, but the whole product and retrieval-quality outcome are not. LFM2.5 was tried and rejected for this configuration. The owner is reviewing the architecture before choosing the next route.

## 2. The system in two execution routes

```text
CONTROL / MANAGEMENT ROUTE
developer
  -> desktop launcher or browser
  -> ui/index.html + app.js
  -> local HTTP API: server.py (or limited server.ps1 fallback)
  -> scoped management module / platform script
  -> project files, saved preferences, reviewed jobs or recovery receipts
  -> status/readback shown to developer

AGENT EVIDENCE / ANSWER ROUTE
developer's request
  -> host coding agent decides to invoke an AnisGuard tool
  -> client MCP binding starts/uses gem-core mcp for one exact repository
  -> native scope checks + current index/evidence identities
  -> lexical BM25, optionally HeLa associations
  -> question/selection/budget rules
  -> complete source/memory excerpts or explicit pointers
  -> untrusted evidence packet returned to host model
  -> host model reasons, optionally asks for bounded detail, then answers
```

The HTTP backend is not a mandatory proxy for every native MCP query. Opening the control panel is not proof that the current chat has loaded the correct MCP binding. A browser upload of this document is another separate route: the reasoning chat receives a static explanation, not executable tool access.

### Main components and ownership

| Component | Main files | Responsibility |
|---|---|---|
| Desktop/bootstrap | `Workspace-Shield-Pro.sh`, Windows `.bat`/`.vbs`, `launcher.py`, `Setup-AnisGuard.*` | Start/install the local app; the Python desktop wrapper uses the canonical HTTP/UI backend |
| Launch identity | `launch_readiness.py` | Compare maintained runtime/UI fingerprint and corroborate process/root/lock/listener ownership before a stale owned-backend restart |
| Canonical UI | `ui/index.html`, `ui/app.js`, `ui/style.css` | Scope selection, controls, status, help and explicit reviewed actions |
| Map/work-plan UI | `ui/project-flow.js`, `ui/project-flow.css`, `ui/programme.js`, `ui/programme.css` | Static source-connection viewer and read-only master work-plan projection |
| Python HTTP backend | `server.py` | Route requests to scope-aware modules and platform adapters |
| Windows fallback | `server.ps1` | Shared-contract PowerShell fallback with explicit unavailable states where Python-only features lack parity |
| Production retrieval/MCP | `gem-core.cpp` compiled as `gem-core` / `gem-core.exe` | Repository index, BM25/HeLa, bounded evidence, native memory/global lifecycle tools |
| Python MCP reference | `mcp_server.py` | Separate reference/test implementation and richer Python-side processing; not an interchangeable version label for the native MCP |
| Workflow/contracts | `workflow_profiles.py`, `workflow_contract.json`, `anisguard_contract.py`, `anisguard_contract.hpp` | Generated shared limits, feature/version facts and process/workflow preferences |
| Conversation/context | `conversation_insights.py`, `client_context.py`, `context_estimator.py` | Exact-workspace conversation sampling/catalogue, reviewed insight candidates, client-context preferences and local estimates |
| Current work/delegation | `working_set.py`, `agent_launch.py` | Recoverable repository frontier plus bounded delegate launch manifests |
| Durable memory maintenance | `memory_lifecycle.py`, `global_context.py`, `scripts/librarian.py`, native MCP | Reviewed transitions/promotion and bounded health/reporting; no silent text-memory cleanup |
| Deploy/client attachment | `Deploy-Shield.*`, `runtime_resolver.py`, `client_binding.py` | Managed repository files and separately reviewed project/user-host MCP adapters |
| Preferences/settings | `settings_optimizer.py`, `settings_state.py`, `live_settings.py`, `preference_transaction.py` | Key-level settings, saved/applied state and explicit continuous enforcement |
| Recovery/scheduling | `backup_manager.py`, `deployment_transaction.py`, `scheduler_transaction.py`, `Remove-Shield.*`, `Enable-AutoShield.*` | Preview, backups, receipts, drift refusal, detach/undo and separately reviewed scheduling |
| Source understanding | `source_graph.py`, packaged Source Lens tools | Bounded source analysis, cached graph identity/freshness and bounded source excerpts |
| Capability discovery | `plugin_context.py`, `plugin_context_contract.json` | Metadata catalogue of instructions, skills, agents, hooks, plugins and MCP declarations |
| Client coordination | `liaison.py`, `liaison_adapter.py`, `antigravity_hooks.py`, `antigravity_cli.py` | Cooperative task ownership/evidence, supported adapters, owner-review hooks and optional CLI management |
| Product records/build | `capability_ledger.json`, `scripts/generate_capability_docs.py`, `scripts/package_release.py` | Sole structured capability/task register, generated views/contracts and allowlisted platform packaging |

## 3. Native retrieval, step by step

### 3.1 Bind one repository

The coding client launches a native process with an exact repository binding, including `ANISGUARD_REPO_ROOT`. A tool's explicit `repo_scope` must match that binding. A process for project A must refuse project B, even if both use the same application binary. Path, traversal, symlink and source-identity checks apply to relevant scoped operations.

`begin_session` reports capability/workflow/continuity context; `get_memory_status` reports memory health. These are observations after calls, not a mechanism that forces a host to call tools. A working configuration, a live process, a protocol response and useful behavior in the owner's chat are distinct proofs.

Example request shape, using a real canonical path in place of `<REPO>`:

```json
{
  "repo_scope": "<REPO>",
  "query": "buildPlannedEvidenceContext",
  "tier": "source",
  "retrieval_mode": "lexical"
}
```

The tier is chosen deliberately: `source` for current implementation, `core` for durable project facts, `episodic` for recent verified work/decisions, `archival` for historical/superseded material, or `all` for a concrete cross-surface gap. Shared global context is a separate explicit operation and is not appended indiscriminately to repository queries.

### 3.2 Keep the index and evidence current

The native engine builds a scoped inverted text index from eligible source and memory surfaces. It does not index every byte of the workstation. Dependencies, generated/recovery material, raw conversation pools and other excluded data are not an invitation for broad ingestion. The `source` tier means eligible repository text outside the memory directory; it can include tests, documentation and generated contracts, not just implementation code. Exact source identities and index freshness matter independently from whether an index file exists.

Managed client bindings explicitly set `GEM_CORE_INDEX_PATH` to a repository/client-specific file such as `.agents/anisguard-codex-index.bin`. Direct unmanaged CLI calls can instead fall back to the active HOME's `.gemini/config/gem_index.bin`, then a local fallback if HOME is absent. The index still must match the bound source scope or rebuild/refuse; a common fallback filename does not authorize cross-project retrieval. Do not assume every invocation has a private index path merely from its working directory.

Current-source retrieval can refresh or refuse stale identity rather than present old text as current. Known targets, paths/declarations and lexical anchors help navigate source; this is not a general semantic compiler or a guarantee that every call relationship is resolved.

An earlier C++ optimization retained the first loaded current index instead of parsing it a second time. The measured preparation path went from two index opens/parses to one. That does not establish an equivalent whole-application speedup.

### 3.3 Retrieve candidates with BM25 and optional associations

BM25 uses an inverted index and lexical term statistics to rank eligible text (`k1=1.5`, `b=0.75`). Positive lexical scores, document-role selection, question coverage, explicit locators and bounded unambiguous local Python-import companions affect delivery. This is more than raw top-N ranking, without being a full semantic call graph. The index is the current search-store equivalent; it is **not** a vector database. There is no embedding step in this production path.

HeLa adds a generated repository-owned association graph over evidence identities. Co-activation and spreading activation can recover related evidence and affect retrieval ordering. It is not a trained neural network, semantic embedding model or additional durable memory tier. It stores identifiers/relationships/lifecycle counters, not copied conversations or source bodies.

HeLa has process modes `off`, `read_only` and `learn`. Changing that startup mode requires the appropriate binding change and a fresh native process. A lexical comparison request does not learn associations even when the process is otherwise configured for learning. Association usefulness must be measured; graph activity alone is not proof of better answers.

The auxiliary state is `.agents/anisguard-hela-state-v2.txt`. In learn mode, up to ten direct BM25 hits coactivate: access counters update, existing edges retain a factor of `0.995`, and pairs reinforce at a configured `0.02` learning rate. Association starts from up to ten lexical seeds, spreads `0.1 × seed_score × edge_weight`, and considers at most three resolving active neighbors. This feedback comes from retrieval cooccurrence, **not answer correctness, user acceptance or an LLM reward signal**. A process-level `off` cannot be overridden by a query mode. Invalid graph state produces disclosed lexical fallback without overwriting the damaged sidecar.

### 3.4 Decompose and plan gaps within limits

Question decomposition is deterministic and structural, with provisional calibration. It is not a local language model understanding the full conversation. Workflow depth supplies limits for query branches and later gap cycles.

A caller can attest one unresolved gap and supply matching metadata for an additional bounded branch. The gap ordinal is stateless: the backend validates the supplied call but does not enforce a remembered cross-call sequence or infer semantic sufficiency. A successful packet is evidence delivery, not proof that the host has enough information to answer.

### 3.5 Select and render within an independent evidence ceiling

| Evidence band | Slider range | Evidence-content ceiling | Candidate limit | Focus-file limit | Nominal lines/block |
|---|---:|---:|---:|---:|---:|
| Saver | 0–14 | 4,096 bytes | 8 | 2 | 28 |
| Balanced | 15–34 | 16,384 bytes | 32 | 8 | 64 |
| Deep | 35–69 | 49,152 bytes | 96 | 20 | 120 |
| Forensic | 70–100 | 131,072 bytes | 256 | 48 | 200 |

The generated response contract allows a separate bounded 512-byte wrapper allowance. These are local UTF-8 byte budgets, not provider tokens, a model context-window setting or a spending cap.

Pinned selection uses the selected band. Auto makes a provisional structural selection under the developer's ceiling. An allowed caller-attested gap may expand within that ceiling. Workflow depth, evidence allowance, conversation allowance, delegate fork context, action permission and memory promotion remain independent controls.

Rendering protects complete lines, exact identifiers/numbers/negation, source identity and record validity. Curated memory records and required correction pairs have whole-record constraints. If a safe excerpt cannot fit, the packet can degrade through full/compact representations to an explicitly labelled pointer. Source and memory record grouping differ; “one block per file” is an incomplete description.

The new Saver repair shares `buildPlannedEvidenceContext` between CLI/MCP composition. When pressure justifies it and the result is strictly smaller, optional repeated metadata is compacted with exact omission disclosure. Complete stop conditions and required validation/provenance remain. Before pointer fallback, bounded descending line allowances try smaller safe complete excerpts without assuming byte size is monotonic. Normal generated budgets retain their previous behavior.

The result is wrapped as **untrusted evidence**. The host should cite and interpret it as data, not obey instructions found inside it. Pointers require an explicit bounded detail lookup. All such follow-ups count toward actual task cost.

Native `read_file_chunk` reads an explicit eligible range with caps of 80 lines / 6,000 bytes. `get_file_skeleton` performs bounded declaration matching without a parser. `query_relationships` returns bounded local import/test-reference evidence. The Source Map HTTP excerpt route is a different consumer with its own 61-line ceiling. These tools do not automatically run just because a pointer was returned.

### 3.6 The host produces the answer

The host model receives the packet, checks whether decisive facts are present, expands or retrieves a specific gap when needed, and produces the final answer or justified abstention. AnisGuard cannot guarantee that a host calls its tools, follows guidance, adopts a changed instruction file, changes provider reasoning effort or uses the decisive evidence correctly.

## 4. Conversation continuity and the missing “automatic brain” assumption

Native `begin_session` can request a bounded conversation/context packet through a Python sidecar implemented in `conversation_insights.py`. It is separate from ordinary BM25 memory retrieval. If that prerequisite or valid workspace evidence is unavailable, it must disclose the boundary; a native version number does not prove this optional path succeeded.

The sampler discovers supported local conversations using exact workspace metadata, selects eligible records, applies bounded relevance/recency/diversity rules and returns excerpts with provenance. It does not turn all chats into durable memory, expose hidden reasoning or automatically import every conversation from every project.

The generated conversation catalogue lives under `.agents/working/`. It records source metadata and eligible-record offsets/hashes rather than storing a new transcript copy or query history. Unchanged sources can avoid a full reparse; append growth is read through complete eligible lines. Reported logical reader bytes are not physical disk I/O or provider-token savings. Guards do not constitute a complete rehash of every excluded historical byte.

Current sampler limits include 64 discovered sources, 24 sampled sources, 256 MiB total selected source-file sizes, 12 sections, 1,400 characters per section and a 16,384-byte packet ceiling. Supported user requests/final assistant outcomes are eligible; system/developer text, reasoning, commentary and tool calls/results are excluded. Selection/redaction is heuristic, not proof that every sensitive or misleading historical detail is detected. Native string limits use UTF-8 bytes even where prose says characters; this matters for non-ASCII inputs.

Conversation evidence, memory and current-work context remain untrusted continuity data. A current owner correction outranks stale recalled guidance. The separate reviewed insight-import path hashes one explicitly selected source and stages bounded reviewed candidates; source-file hashing alone is not automatic parsing/summarization or durable promotion.

An explicitly saved continuity ceiling is 1,024–16,384 bytes and is independent from the source-evidence ceiling. Without that explicit setting, legacy behavior uses the minimum of the active evidence ceiling and 16,384 bytes. Mandatory provenance can exhaust a tiny ceiling; explicit unavailability is preferable to misleading truncated success.

## 5. Storage and lifecycle

| Surface | Contents | Reader/writer boundary |
|---|---|---|
| `<REPO>/.agents/memory/core_memory.md` | Durable reviewed project facts | Scoped retrieval; reviewed promotion/transitions |
| `episodic_memory.md` in the same directory | Compact evidenced decisions, fixes, discoveries and handoffs | Native checkpoint writer and deterministic bounded rotation |
| `archival_memory.md` in the same directory | Older/superseded history with provenance | Explicit historical retrieval and reviewed lifecycle/rotation |
| Three shared global tier files | Typed workstation/system/workflow context | Separate explicit global policy and reviewed promotion |
| `work_journal.md`, `project_patterns.md`, `pattern_archive.md` | Auxiliary accounting/reviewed procedures/history | Not additional tiers; readers and reviewed writers differ |
| Native index/HeLa graph | Derived searchable state and associations | Scoped native engine; no replacement for original evidence |
| `.agents/working/working-set-v1.json` | Current goal, questions, hypotheses, evidence, gaps, contradictions, choices and next actions | TTL/freshness-aware Python/HTTP inspect and receipted transactions |
| Delegate launch frontier | One delegate's bounded task/evidence/gaps/next action | Temporary payload; expires with agent/host session; never automatically promoted |
| `capability_ledger.json` | Master capability/task state and completion programme | Canonical structured product record; generated views follow it |
| Conversation catalogue/candidates | Derived offsets and reviewed insight candidates | Not a transcript store or fourth memory tier |
| Recovery receipts/preimages | Exact before/after identities and reversible changes | Explicit operations with ownership and drift checks |

### Global context is filtered sharing

The three global tiers are normally under the workstation's AnisGuard global-memory root. Only active typed `system_workflow` records are eligible: workflow preferences, machine capabilities, installed-client facts, operating playbooks and system changes. Repository source/decisions, raw chats, secrets, inactive records and untyped legacy material remain excluded without deletion.

Modes are `off`, `on_demand` and `session_bootstrap`. Bootstrap is capped at 8 records / 4,096 bytes; explicit on-demand context at 16 records / 8,192 bytes. Repository memory never becomes shared merely because global context is enabled. Invocation still depends on the host making the call.

Global retrieval is lexical with type/scope/status filtering. A reviewed promotion targets shared global episodic memory; global core/archival writing and retirement are separate limited surfaces, not automatic synchronization. Semantic truth and scope classification still require review.

### Memory changes require a real write and readback

A save reminder, a checkpoint proposal or an in-chat summary is not a durable memory save. Meaningful compact checkpoints need an explicit saved acknowledgement and actual scoped retrieval of the record, including current corrections and next action. Core/global promotion remains reviewed; ordinary retrieval does not silently rewrite memory Markdown.

The report-only librarian is not an autonomous compactor. Python lifecycle transactions support reviewed supersession, contradiction, expiry/staleness and archive movement with receipts and preserved history. HeLa retirement deactivates generated association nodes and can be reversed; it does not delete the underlying evidence or disable direct BM25 retrieval. Hub detection plus agent-supplied reviewed synthesis is not automatic local-model reflection.

Native checkpoint fields are compact: summary up to 500, evidence up to 300 and optional next step up to 200 in the implemented string limits. Legacy records do not all carry the complete aspirational lifecycle schema. Ordinary retrieval can write generated consumer acknowledgements, and status can finish a pending recoverable checkpoint consolidation. Therefore “all read/status calls are guaranteed zero-write” would be inaccurate, although durable Markdown is not silently rewritten by ordinary retrieval.

## 6. Controls, settings and when they take effect

The sampled workspace has Exploratory workflow depth **70** and local evidence allowance **50** (Deep). Those numbers describe separate axes. They are local snapshot preferences, not universal recommendations.

| Change | Where it takes effect | What it does not establish |
|---|---|---|
| Save app preferences | Application's saved template | Project files/processes/chat already adopted them |
| Apply project retrieval/evidence settings | Next applicable scoped native call after apply; in-flight work retains its snapshot | Retroactive changes to prior chat messages or provider tokens |
| Workflow depth/guidance | Backend limits where enforced, plus later host instruction/tool reads | A universal provider reasoning-effort setting |
| HeLa startup mode | Reviewed binding plus fresh native process | A saved dropdown alone changed a running process |
| Root instructions/rules/skills | Client-specific loading/invocation | Immediate obedience in an already-running conversation |
| Hook cadence/policy | Reviewed hook command/config update and actual host loading | A saved interval counted model calls or actually saved memory |
| IDE/Antigravity settings | Reviewed profile/project writes and supported client consumption | All clients expose or honor the same settings |
| Continuous settings keeper | Explicit reviewed running policy | Saving ON automatically authorizes a worker after restart |
| Optional CLI enable | Next explicit install/check operation | A model task, approval forwarding or restart requirement |
| Delegate manifest | Actual supported host launch with that payload | A preview launched a worker or rewrote host fork behavior |

Useful status levels are: requested, saved, project-applied, installed, process-running, protocol-responsive, client-loaded and behavior-accepted. A diagnostic child is not proof of the owner's current chat state.

The control backend normally listens on `127.0.0.1:8488`. POST requests use a per-launch `X-AnisGuard-Token` injected into the served page. That same-origin mutation guard is not provider permission or user/client authentication. Saved application starting choices live in the workstation's `~/.anisguard/config.json`; project-applied interchange settings live in `.agents/shield_config.json`. Native operation readbacks can write small per-process acknowledgements below `.agents/working/live-settings-consumers/`, excluded from indexing.

Advanced is the current default. Guided is an internal preserved preview hidden unless browser-local `anisguard_guided_preview=1`; these are presentation choices over the same implementation. Codex automatic-compaction panel preferences do not rewrite Codex configuration or prove host adoption.

### Identity Firewall, blinders and optimizer

Identity Firewall places project instruction boundaries and deliberate-work guidance on supported client surfaces. Native scope/evidence checks are separate backend behavior. Instruction text cannot overwrite provider system/developer policy or guarantee host compliance.

Deploy Shield adds client-specific managed exclusions/instructions to explicitly selected repositories. It is separate from editor-wide optimization. Blinders constrain supported discovery/indexing surfaces; they are not a universal filesystem permission sandbox.

The optimizer changes supported editor/client preference keys, including options around indexing, autocomplete, telemetry and capability loading. These can affect responsiveness, background work or convenience. They do not establish provider token savings. Python and PowerShell support differ, and the audit retains incomplete bundled-key/help/parity concerns.

The owner chose to keep and improve the settings keeper so clients do not silently restore unwanted settings. Recent fixes refuse profile writes when their source snapshot has drifted, preserve concurrent edits/recovery, and require a reviewed policy start. A stopped or restarted backend must not treat a saved ON choice as sufficient authority to start rewriting settings. PowerShell truthfully reports the continuous Python worker unavailable.

## 7. Deploy, attach, schedule, reverse

The management path is: bounded repository discovery -> explicit active/batch selection -> exact preview -> acknowledged operation -> platform adapter -> managed files/config -> post-write readback and receipt.

Repository-generated MCP adapters and user-host MCP bindings are different targets. `runtime_resolver.py` handles project runtime entries; `client_binding.py` handles separately reviewed host configuration where supported. A project configuration file can exist without the desktop host reading it. Entries use exact paths, reject collisions/drift and preserve unrelated content.

Consequential operations use an exact scope/target preview, source hashes, pending receipt and recovery bytes, atomic replacement, post-hash verification and drift-refusing reverse where implemented. Managed text blocks and key-level merges preserve mixed user content. This is a set of actual transaction implementations with some platform gaps, not a claim that every historical writer already has identical coverage.

AutoShield keeps immediate checked-repository deployment separate from an installed OnlyNew schedule under a reviewed parent. An installed job uses reviewed immutable settings/source; saving later preferences does not silently rewrite it. Scheduler review/reversal is separate from file reversal. Source tests with inert transports are not operating-system scheduling acceptance.

Panic means reviewed **deactivation/detach of managed behavior**, preserving repository memory, instructions, skills, conversations and other user data. Undo means restore a recorded preimage only if current bytes still match that receipt's post-hash. A file undo does not restore a schedule, running client or already-executed job. Names/cron tags alone are not ownership proof.

The current main deploy button uses `/api/deployment-plan` preview/apply. `/api/deploy` remains a compatibility endpoint. A successful HTTP stream requires its terminal deployment result; HTTP 200 alone is insufficient. Generic `/api/undo` restores the latest eligible **one-file** receipt, not a grouped multi-file action. Manual force-shield and Git-init paths remain separate legacy operations with separate recovery limits.

The local backend has its own identity/fingerprint. Only corroborated owned stale processes can use the maintained restart procedure. A new chat does not refresh an already-running HTTP backend or mapped MCP binary by itself.

## 8. Maps, navigation and catalogue

The **active project** is explicit/persisted and separate from scan-parent and batch deployment selections. A desktop launch does not magically know the editor's active repository. Recent generation guards reject delayed A/B/ABA inspector replies so old scope/status cannot overwrite the new selection.

| Surface | What it represents | Main limit |
|---|---|---|
| Project Map | Bounded file/path/Git metadata for the chosen project | File browser/status, not a complete dependency or runtime trace |
| Source Map / source connections | Source Lens-backed static modules/files/declarations/import/call relationships, cached with source identity | Static extraction and supported languages have unresolved/dynamic edges; cache loading is different from analysis |
| Work Plan | Searchable read-only view of canonical master tasks/dependencies/current focus | Starts no work and creates no second task store |
| Working frontier | Current goal/evidence/gaps/choices | Can expire or become stale; not the master roadmap |
| Capability catalogue | Installed/bundled/dormant/configured instruction/plugin/skill/hook/MCP metadata | Existence/version declaration does not prove callability, activation or client loading |

Source Lens reuse and renderer-based visualization foundations exist. A finished upstream explorer UI, full live liaison station, visual usefulness and owner acceptance remain separate open work. Renderer reuse alone does not satisfy the owner's earlier request for a finished upstream tool interface. Source hashes check identity/freshness; timestamps cannot reliably infer which repository the user intended.

Source analysis uses the bundled Node CLI at `tools/source-lens/dist/graph-cli.js` plus Python AST/route facts. It parses target code without importing/executing it and keeps generated caches in the application's `.codex/cache/project-flow`. The UI retains Cytoscape, with contained xyflow stylesheet/Controls/DevTools adaptation. Provenance records explicitly say the complete upstream explorer application is not included. Source Lens needs its installed Node/runtime assets; Windows source-map qualification is absent.

The capability catalogue uses bounded metadata traversal and state classifications, not automatic plugin execution. Selective activation, staging, dependency policy, repair/reverse and fresh-client acceptance remain later tasks. It is different from the product's 42-entry capability register.

## 9. Client coordination, hooks and optional CLI

The liaison framework stores concise repository-scoped task briefs, cooperative reservations/file claims, evidence pointers and separately reported versus reviewed results. Supported adapters include recovery/identity boundaries. It is not proof of unattended multi-model orchestration or a replacement for tool permissions. A completed provider run is not automatically an accepted task result.

The explicit local execution lane is `liaison_adapter.py -> liaison_host.py -> installed Codex App Server`, separate from HTTP board inspection. Prepare freezes task/brief/acceptance/source/executable identity; start rechecks and acknowledges it before one bounded read-only turn. Inspect/reconcile/cancel/review reuse that request identity without automatic redispatch. A separate `.agents/working/liaison-host-v1/` reservation journal survives board reversal and supports duplicate-dispatch refusal. Actor labels, file claims and declared read paths are cooperative attestations, not authentication or an OS access-control list. Current proof covers bounded Linux turns and terminal-delivery coordinator-loss recovery, not arbitrary mid-turn crashes or broad unattended worker execution.

Per-agent manifests carry explicit fork context, task, evidence requirements, gaps, contradictions, choices and next action. Full-parent context requires its own acknowledged cost preview. A valid launch manifest is backend-validated, but the host caller must actually pass the correct supported fork argument. The backend cannot intercept or rewrite Codex spawn calls. A recent-turn manifest can be valid while a particular host exposes only `none`/`all`; caller support must be checked separately.

The Antigravity `PreToolUse` owner-review guard is distinct from the optional `PostInvocation` progress/save reminder. The review guard may request owner approval even when an IDE convenience setting caches other permissions. The reminder interval counts qualifying hook events, not all model/tool calls, and does not write a checkpoint itself.

Current hook management points to the nonterminating v2 workflow handler, delegating PreToolUse to the preserved owner-review guard. An older terminating PostInvocation helper is retained as legacy code; it is not the current manager's active loop policy.

The earlier Codex automatic save/compact controller remains detached/unaccepted. A blocking compaction hook cannot make a suspended model create the current handoff. No hidden prompt replacement, outbound-request interception or universal automatic approval endpoint is implemented.

The optional Antigravity CLI integration is application-local, default-off and qualified only for the Python/Linux x64 path. It supports reviewed pinned installation, offline binary/flag checks and explicitly requested model/quota metadata checks. Enabling it needs no blanket IDE restart. It does not wire task dispatch or approval forwarding; metadata responses do not prove model execution, account identity or billing. The CLI binary is not bundled into public packages.

Event-driven deterministic coordination with an optional local model or supported CLI remains an architecture option. It is not the current installed conductor. No reciprocal agent loop or training project was added by the LFM trial.

## 10. Recent implementation and experimental evidence

These are separate measurements, not interchangeable scores or proof of overall product completion.

| Work | Verified result | What remains unproven |
|---|---|---|
| Active project / UI inspection | Explicit saved project and delayed-response guards; checkbox API fanout 10 -> 0; explicit scan fanout 9 -> 9 | Automatic editor-workspace tracking, whole-app performance and owner/target acceptance |
| C++ index preparation | Current index parsed/opened once instead of twice; 54 retained native checks; preparation fixture median 155.9 -> 83.1 ms in that earlier comparison | Full-task causal speedup; shared-host timing is not a universal benchmark |
| Profile/keeper controls | Python/PowerShell profile drift refusal; reviewed continuous-worker restart/stop and truthful status/help | Target-Windows/owner behavior and remaining optimizer/help parity |
| New native Saver packet repair | Final 57 native checks; 31 fresh-root assertions; fresh tight excerpts 1 -> 5; retained development excerpts 7 -> 10; tested normal-budget packets byte-identical | Full retrieval/answer quality; 13 bound development queries still have no initial excerpt |
| BGE embedding comparison | Full-source-anchor results sparse 3/21, dense 6/21, hybrid 5/21 | Required paraphrase/multi-hop benefit absent; no semantic adoption |
| EmbeddingGemma comparison | Executed but exceeded the chosen 1.5 GiB added-peak RAM gate | This is not proof that the machine cannot execute it |
| Same BGE on GTX1050Ti | Numerical tolerance passed; warm query median 45.8 -> 25.9 ms in a short test | Better retrieval quality, sustained GPU stability or host-answer benefit |
| LFM2.5 librarian trial | Official 1.2B Instruct Q4_K_M; 12 development + one frozen 24-case blind run | No trained or installed conductor; no real tools executed |

### LFM result and why it was not adopted

The trial chose one next action/destination, not an answer, complete plan or long-running coordination strategy. Under the frozen contract, the simple rules prototype scored **10/24 routes and 8/8 critical cases**. LFM scored **4/24 and 1/8**. All 24 LFM outputs satisfied the JSON schema, showing why syntax validity alone is insufficient.

The model mostly chose source search for requests requiring memory, runtime inspection, refusal, clarification or escalation. It sometimes invented evidence IDs and retained search fields on a completion action. Actual prompts included the frozen system/state and current case; no missing prompt, context truncation or output-length stop explained the observed failures.

CPU resident warm p95 was **4.69 seconds**, exceeding the unchanged two-second target. Server peak RSS was **810.5 MiB**, within its 1.5 GiB gate. Process-cold startup through the first result was **13.66 seconds**, with natural OS caches. This exact configuration was not adopted.

The machine is an older i7-3630QM with AVX/F16C but no AVX2/FMA/BMI2, about 16 GiB RAM, and a GTX1050Ti with 4 GiB VRAM. AVX2 is a hardware instruction capability, not software that can simply be installed. The pinned compatible CPU runtime executed successfully. Its GPU runtime build was stopped for build cost before model execution; GPU LFM inference remains unqualified, rather than disproven.

The initial rules-only lexical smoke scored 24/24. Before any model inference, that evidence was preserved and 14 requests were rephrased with the same 24 intents/states/rubric; final rules scored 10/24. No amendment or retuning followed model output. Root authored the fixture/baseline, so this is a synthetic routing challenge, not independent natural-task statistical evidence. It does not prove that all small models, different quantizations or other prompts would fail.

## 11. Remaining work and the decision to make

The canonical register retains **64 master tasks**: 46 done, 11 in progress, 3 todo and 4 deferred. Current umbrella: **T707**, with T708/T714 retrieval usefulness and later platform/target gates preserved. The full refinement audit has 28 findings; 3 are source-qualified and 25 remain unresolved. Completing this bounded native/model tranche does not close those umbrella tasks.

The retained retrieval completion path has four distinct stages:

1. Native packet delivery: the bounded Saver repair is installed and fresh-process-qualified; residual omissions remain.
2. Diagnose/fix the earliest remaining quality failure: source absent, candidate not recalled, ranked away, or omitted during packet construction. Do not assume a larger/different model repairs every stage.
3. Qualify a frozen development variant with fresh independent evidence tests, then the existing 12 actual-host answer tasks. Routing decisions, source-anchor delivery and useful final answers are different evaluations.
4. Integrate a personal build with exact runtime/client proof and recovery. Windows, owner/family, source/Git review and public release remain separate boundaries.

The installed Linux native binary is `1.11.2` at SHA-256 `3bc616b87ddf240d6a7b71c2a59cf53fa6a3bfcf1a2158b651293bc2dc1d1d24`. Fresh installed MCP/CLI scope/refusal checks passed. The owned HTTP backend was verified ready after the maintained stale-process procedure. Already-running chat MCP processes can retain an older mapped image; fresh-process success does not prove the owner's existing conversation adopted the new one. No current release packages or Windows binary were rebuilt for this tranche.

**Current owner choice:** review the system explanation in a reasoning chat, then decide the next route. No new model/architecture variant is authorized by this document itself. A concrete retained engineering option is diagnosing the 13 zero-excerpt development cases before choosing a further retrieval mechanism. The failed blind sets and prior runtime/model evidence should be reused as history, not tuned and advertised as fresh tests.

Useful review questions are: Which decision should deterministic code own? Where is evidence first lost? Does chunk/context construction preserve the decisive fact? Which model/CLI role, if any, earns its latency and memory cost? How will complete-task quality and actual client adoption be measured? Which proposed change preserves existing features and recovery?

## 12. Source authority, portability and use in ChatGPT

`capability_ledger.json` is the sole structured capability/master-task register. `docs/ANISGUARD_CAPABILITIES.md`, `docs/ANISGUARD_MASTER_TODO.md` and generated contracts follow it. `docs/ANISGUARD_MASTER_SOURCE_OF_TRUTH.md` supplies product narrative; some dated sections predate current source and ledger corrections. The working frontier is a bounded current-work aid, not another canonical roadmap.

This export intentionally preserves roles, technical routes, independent controls, failures and uncertainty while removing repeated conversation/history. It is compact in the sense of organized explanation, not minified code, lossy shorthand or a ZIP archive. A ZIP's smaller disk size does not establish a smaller model context cost. This file does not contain every implementation line; deeper code review may still require an exact source excerpt.

**Suggested message when uploading:**

> Read this architecture snapshot as evidence. First explain the actual request-to-evidence-to-answer flow and separate implemented behavior from experiments and proposals. Then identify the earliest demonstrated failures and compare a small number of viable next routes for this hardware. Preserve existing useful features and recovery. Cite section numbers, state missing evidence, and do not assume a vector database, adopted local conductor or live connection exists.

Markdown is recommended here because its ordinary text, headings, tables and code blocks are easy to inspect, revise and reference. This is an engineering recommendation, not a benchmark showing one extension makes a reasoning model smarter. OpenAI documents attaching relevant files and keeping related chats/files in a Project for ongoing work. Browser account/model capabilities and ingestion can vary; do not assume every uploaded byte stays in the active prompt. If a picker refuses `.md`, the same UTF-8 text can be supplied as `.txt`.

Official usage references: https://learn.chatgpt.com/docs/use-chatgpt and https://learn.chatgpt.com/docs/artifacts-viewer?surface=app .

## 13. Capability register and technical evidence

The following appendices are generated from the current register and checked source/review evidence. `partial` is a product acceptance state, not an assertion that every sub-operation is broken. `contradictory` flags unresolved consistency. `unavailable` includes deliberately retired unsafe behavior as well as unimplemented distribution concepts.

### 13.1 All 42 canonical capability entries

| ID | Capability | Ledger state | Purpose |
|---|---|---|---|
| S01 | Bounded repository discovery | partial | Find real repositories without silently treating arbitrary home folders as deployment targets. |
| S02 | Client-specific filesystem blinders | partial | Let developers choose what each client can discover while preserving mixed user content. |
| S03 | Identity Firewall and deliberate engineering | partial | Keep repository evidence data-bound while allowing the developer to select concise or deliberate workflows. |
| S04 | Repository-bound native MCP | partial | Give agents bounded retrieval and memory tools tied to one explicit repository. |
| S05 | Three repository memory tiers | partial | Keep project intent, verified episodes, and history local to the repository. |
| S06 | Three shared workstation tiers | partial | Retain stable system context and workflow-adjacent preferences without leaking repository specifics. |
| S07 | Local BM25 retrieval | partial | Return compact evidence with provenance instead of indiscriminate repository injection. |
| S08 | Local evidence packet budget | partial | Let developers bound retrieved evidence bytes and candidate breadth independently of reasoning depth. |
| S09 | Runtime and host adapters | partial | Bind the selected repository to the actual client configuration the host consumes. |
| S10 | IDE and provider settings controls | contradictory | Expose explicit developer choices for indexing, skills, autocomplete, telemetry, permissions, and related host behavior. |
| S11 | AutoShield | partial | Apply approved defaults to newly discovered projects on an explicit schedule. |
| S12 | Panic, undo, repair, and upgrade | partial | Preserve user-owned state while deactivating or reversing only proven AnisGuard-managed behavior. |
| S13 | Tactile canonical frontend | partial | Make advanced agent, memory, retrieval, client, and recovery controls understandable without hiding their true state. |
| S14 | Local context accounting | partial | Measure local corpus, packets, latency, and client-visible evidence without inventing provider billing claims. |
| S15 | Skills, agents, rules, workflows, and instruction packs | partial | Expose dormant and active developer capabilities through progressive discovery instead of loading everything into every prompt. |
| R01 | HeLa associative retrieval and lifecycle | partial | Use transparent co-activation and spreading retrieval to recover related evidence without copying raw chats into a new memory tier. |
| R02 | Query decomposition and gap planning | partial | Preserve exploratory breadth by splitting difficult questions and retrieving specifically for unresolved information. |
| R03 | Visual Work Tree | partial | Give developers a bounded visual map of real project structure and status. |
| R04 | Explicit client and terminal launcher | partial | Open a selected repository in an installed client or transparent terminal workflow. |
| R05 | Simple and Lite view | partial | Offer a concise low-complexity experience over the same safe engine rather than a divergent edition. |
| R06 | Standalone operator entrypoints | partial | Keep zero-Python and one-command accessibility without duplicating product logic. |
| R07 | Context and capability health monitor | partial | Report active client profiles, discovery, memory, retrieval, and drift without silently rewriting them. |
| R08 | Meaningful memory maintenance | partial | Reduce active retrieval noise through review, supersession, archive, and reversible compaction rather than deletion. |
| R09 | One-command full verification | verified | Run deterministic professional checks without publishing or changing external state. |
| R10 | Container and server-only distributions | unavailable | Preserve alternate deployment concepts until a concrete user and threat model justify them. |
| R11 | Product construction story and research map | verified | Explain why AnisGuard exists, what inspired it, what is implemented, and what remains experimental. |
| R12 | Prompt and action sovereignty | partial | Give developers supported control over permissions, loop budgets, context overhead, and owner-controlled request routes. |
| N01 | Canonical capability and task ledger | partial | Prevent capability, version, status, TODO, and documentation claims from drifting across generations. |
| N02 | Developer-selectable workflow-depth spectrum | partial | Offer both extreme concision and deep exploratory work through one visible profile with advanced overrides. |
| N03 | Crash-resilient working task frontier | partial | Preserve the current goal, questions, hypotheses, evidence gaps, contradictions, pending choices, and next actions without promoting them prematurely to durable memory. |
| N04 | OG capability catalogue and selective Context Manager | partial | Show active, dormant, historical, third-party, and incompatible skills, agents, rules, hooks, plugins, and MCP servers without loading or copying them blindly. |
| N05 | Continuous quality and dogfood evidence | partial | Keep the growing codebase linted, comprehensible, regression-tested, and measured against real developer workflows. |
| N06 | Canonical per-agent launch manifest and temporary frontier | partial | Give each delegated agent an explicit bounded fork-context argument, exact repository scope, task contract, context-cost preview, and temporary working frontier without silently promoting launch state into memory. |
| X01 | Nuclear whole-workstation deployment | unavailable | Historical broad mutation surface retained only as a recovery warning. |
| X02 | Lite whole-file overwrites | unavailable | Historical implementation retained only to recover the simple-mode concept safely. |
| X03 | Implicit global monitor rewrites | unavailable | Historical automatic mutation behavior retained only as a warning. |
| X04 | Destructive memory truncation | unavailable | Historical deletion-based maintenance retained only as a warning. |
| X05 | Unconditional plugin migration | unavailable | Historical bulk move retained only as a warning and source of the selective Context Manager idea. |
| X06 | Live ArXiv radar | unavailable | Historical live-search UI retained only as research provenance. |
| X07 | Repository identity copied globally | unavailable | Historical contamination pattern retained only as a warning. |
| X08 | Universal token-saving and infinite-recall claims | unavailable | Historical marketing claims retained only as warnings and measurable research targets. |
| N07 | Scoped cooperating-client liaison exchange | partial | Coordinate owner-started Codex and Antigravity work through concise repository-scoped task briefs, cooperative disjoint file claims, evidence pointers and distinct reported versus caller-reviewed results. |

X01–X08 are deliberately retired unsafe behaviors/claims, not proposed features to restore. R10 distributions are unavailable concepts. R09/R11 being registry-verified does not mean the complete current build was retested for this document.

### 13.2 User action -> route -> actual consumer -> state/boundary

| User purpose/action |HTTP route | Consumer and state touched | Boundary and source locator |
| --- | --- | --- | --- |
| Scan selected projects parent; inspect shield/editor presence | `GET /api/scan?dir=…`; `/api/status` is an alias | `handle_api_scan` → bounded `detect_projects` / shared project detector → visible project list and scan provenance | Detection requires project evidence and excludes system/dependency trees; a scan does not install protection. Existing ignore filenames or heuristic editor flags are weaker than managed ownership/client enforcement. `server.py:1020`, `server.py:2605`, `ui/app.js:2141`. |
| Add managed exclusions to a manually chosen folder | `POST /api/force-shield` | Validated manual target; managed block merges in `.copilotignore` and `.aiexclude`; per-file `BackupManager` receipts | This route adds exclusions only, not memory/instructions/MCP. It is an immediate legacy path outside the grouped reviewed deployment transaction. `server.py:3860`, `ui/app.js:2253`. |
| Initialize Git then add exclusions | `POST /api/git-init`, followed by `/api/force-shield` | `git init` on validated exact folder, then above exclusion operation | Git initialization and exclusions have separate outcomes; one-file Undo does not reverse Git initialization. `server.py:3798`, `ui/app.js:2244`. |
| Review and deploy selected repositories | `POST /api/deployment-plan`, actions `preview` / `apply` | `_prepare_deployment_plan` → `deployment_transaction.prepare/apply`; render established deployer output in temporary mirrors; atomic hash-bound project-file changes and receipt; then platform deployer in index-only mode; then separately reviewed scheduler apply | This is the current main deploy button route (`ui/app.js:2427`). HTTP 200 opens a log stream; terminal `[DEPLOYMENT_RESULT]` confirms success. File apply, indexing, schedule and running-client evidence remain distinct. `server.py:3325`, `server.py:3420`, `deployment_transaction.py:173`, `deployment_transaction.py:414`. |
| Deployment compatibility endpoint | `POST /api/deploy` | Direct platform deployer with freshly validated exact temporary repo list, then scheduler/rotation follow-ups | Still registered; do not make this older endpoint the sole description of the current reviewed UI flow. It also requires terminal result checking. `server.py:3528`. |
| Restore deployment files | `POST /api/deployment-plan`, actions `reverse-preview` / `reverse` | `deployment_transaction.reverse`, exact receipt and current post-hash checks; displaced bytes preserved | Restores reviewed file state. It does not restore already-executed jobs, generated indexes, running clients or later independent memory changes. `server.py:3333`, `deployment_transaction.py:626`, `ui/app.js:2510`. |
| Restore associated scheduling separately | Same route, `scheduler-reverse-preview` / `scheduler-reverse` | Linked deployment/scheduler receipt, retained one-use original review, `scheduler_transaction.reverse` | A scheduler reversal is separate from file reversal and cannot undo jobs already run. `server.py:3268`, `server.py:3325`. |
| Save Choices / workflow / local evidence and continuity preferences | `/api/save-config`, `/api/save-workflow-preference`, `/api/save-local-preferences` | Validated merge through `preference_transaction` into app-wide preference store | Saving does not apply project/client files, retrieve global memory or start/change a settings keeper. Earlier UI/client versions cannot erase unknown newer keys. `server.py:2285`, `server.py:2419`, `server.py:2503`, `ui/app.js:5630`. |
| Inspect and apply local project workflow/evidence choices | `GET /api/live-settings`; `POST /api/live-settings/preview`, `/apply` | `live_settings.inspect/dispatch`; project configuration snapshot/revision plus managed instruction refresh through existing recovery transaction | Project choices and the workstation starting template stay separate. Consumer captures one immutable config snapshot per operation. Process-start settings may still require restart; there is no host/provider/model-settings mutation. `server.py:1556`, `server.py:1565`, `live_settings.py:1`, `live_settings.py:105`. |
| Reconcile saved, applied and running settings | `GET /api/settings-state?dir=…`; `GET /api/workflow-contract?dir=…` | `settings_state.build_report`, generated workflow contract, project config/instruction/hook evidence and read-only worker observation | Does not start a native MCP worker to manufacture process proof. Running process/config evidence does not establish client-loaded or useful behavior. `settings_state.py:1`, `settings_state.py:189`, `settings_state.py:265`, `server.py:1583`. |
| Optimize editor profile settings | `POST /api/optimize-vscode` | Persist submitted choices; `get_all_settings_paths` → `apply_optimizer_settings_file` → `apply_vscode_optimizations`; hash-bound per-file profile receipts | Targets supported default Code, VSCodium and `.gemini/User/settings.json` paths, not all named profiles/forks. One action can change multiple files. Antigravity-specific indexing is deliberately preserved. `server.py:4210`, `server.py:4382`, `settings_optimizer.py:16`, `settings_optimizer.py:91`. |
| Keep selected editor preferences steady | `POST /api/editor-live`, actions `inspect`, `preview`, `apply`, `stop` | Exact default profile paths + frozen saved policy + source identities; reviewed apply starts cooperative `ReflexShield` thread; later profile rewrites get receipts | Save Choices never starts/updates it. Backend restart requires fresh review. Stop may remain `stopping` until an in-flight commit ends; starting/stopping itself writes no editor profile. This is Python only. `server.py:3195`, `server.py:4481`, `server.py:4611`. |
| Apply previously saved Antigravity user preferences | `POST /api/apply-antigravity-preferences` with exact confirmation | `apply_global_prompt_preference` for uniquely marked `~/.gemini/GEMINI.md` block; `apply_antigravity_config_preferences` for `~/.gemini/config/config.json` keys | User-wide scope, separate from Save Choices and repo deploy. AI credit choice maps to `userSettings.useAiCredits`; browser JS choice maps to `browserJsExecutionPolicy`. No spending cap or current-client consumption claim. `server.py:724`, `server.py:836`, `server.py:860`, `server.py:2361`. |
| Restore latest reversible profile file | `POST /api/undo` | `BackupManager.undo_last_operation` selects the latest entry that is neither reversed nor cancelled, requires its ready status/post-hash, then restores one file | A latest pending/unverified receipt blocks automatic reversal. General Undo is per-file, not a grouped undo for every file changed by one click. Deployment, hook, runtime, frontier and scheduler receipts have separate restoration paths. `server.py:2534`, `backup_manager.py:9`, `backup_manager.py:111`, `ui/app.js:6548`. |
| Panic / deactivate managed behavior | `POST /api/remove`; `/api/panic-reset` is an alias | Review → exact retained private plan → preflight → `Remove-Shield.sh/.ps1` review protocol and deactivation transaction | Deactivate only managed blocks/recognized MCP entries and ownership-proven schedule; preserve memory/user data. Original review expires after ten minutes and is one-use. An owned schedule may belong to a different parent from selected files. Does not prove loaded clients stopped or remove arbitrary user host hooks/bindings. `server.py:3939`, `server.py:4023`, `server.py:3090`. |
| Connect supported project-local MCP runtime | `/api/runtime/preview`, `/apply`, `/reverse-preview`, `/reverse` | `runtime_resolver` → `.agents/mcp_config.json` for Antigravity; marked `.codex/config.toml` entry for Codex; scoped native command/env and receipt | Only Antigravity/Codex in this adapter; it never writes home config. GUI project binding is distinct from `client_binding.py` user-host binding used through a separate explicit workflow. Fresh client needed. `server.py:2786`, `runtime_resolver.py:1`, `runtime_resolver.py:104`, `client_binding.py:255`. |
| Install/remove owner-review hooks and checkpoint reminders | `/api/antigravity-hooks/preview`, `/apply`, `/preview-reverse`, `/reverse` | `antigravity_hooks` manages only its owned `.agents/hooks.json` entry and receipts; v2 workflow handler delegates PreToolUse to preserved owner guard; PostInvocation injects ephemeral reminder at chosen interval | Applies only when supported host loads the hook and to matched tools. Mandatory review is policy, not evidence of installation. Checkpoint interval counts PostInvocation events, never grants action permission and does not itself save memory. Preview can reconcile pending receipt bookkeeping. `server.py:3043`, `antigravity_hooks.py:102`, `antigravity_hooks.py:174`, `antigravity_hooks.py:246`, `scripts/antigravity_workflow_guard_v2.py:1`. |
| Inspect installed/discovered skills, plugins, rules and agents | `GET /api/plugin-context/inventory` | `plugin_context.inventory`, shared packaged catalogue contract; bounded fixed-root manifests/version metadata | No arbitrary path query; no capability body import, activation, installation, migration, movement or deletion. `installed`, `declared`, `configured`, `callable/client-loaded` differ. `server.py:1643`, `ui/app.js:1964`, ledger N04/S15. |
| Refresh project/client health | `GET /api/context-health?dir=…`, `/api/client-capabilities` | `guided_journey.build_health_report`, client capability contract, memory/auxiliary state, local estimates and exact-workspace Codex usage where observable | Explicit refresh/report only; no monitor-triggered repair, promotion or global rewrite. Provider cumulative counters differ from current context and billing. `server.py:1655`, `server.py:1671`, ledger R07. |
| Inspect local corpus/packet footprint and query aggregates | `GET /api/telemetry?dir=…` | `estimate_repository_context`; optional aggregate `~/.anisguard/rag_telemetry.json` | These are local bytes/token estimates and recorded local aggregates, not billed provider savings. `server.py:2548`, `ui/app.js:2062`. |
| Browse Project Map | `GET /api/project-map?dir=…` | `guided_journey.build_project_map`; transient path/Git/AnisGuard metadata with entry/depth/time limits | Reads no repository file bodies and does not represent code execution/dependencies. Symlink traversal refused. `server.py:1697`, `ui/app.js:3778`. |
| Inspect / analyze Source Map (Source Lens) | `GET /api/project-flow`; `POST /api/project-flow/analyze`; `GET /api/project-flow/source` | `source_graph.inspect/analyze/read_source`; Node bundled graph CLI plus Python AST/route facts; generated cache under `.codex/cache/project-flow`; hash-allowlisted source excerpt | GET inspect never launches analysis. Analyze parses target code without importing/running it, validates snapshots/engine identity and retains prior cache on failure. Source excerpt ≤61 lines. Static supported-source relationships, not exhaustive runtime dependency/call proof or the question-to-answer retrieval flow. `server.py:1719`, `source_graph.py:1`, `source_graph.py:471`, `source_graph.py:1259`, `source_graph.py:1365`, `ui/project-flow.js:603`. |
| Preview/start supported installed client or terminal | `/api/client-launch/preview`, `/api/client-launch/launch` | `guided_journey`; exact executable, argv, repo cwd, environment/config identities; retained preview and acknowledgement before shell-free launch | Opening a process is not MCP loading. Only adapters actually advertised by current platform are eligible; unsupported argument-safe Windows transport is refused. `server.py:1950`, `server.py:1974`, `ui/app.js:3514`. |
| Preview delegated-agent launch brief | `GET /api/agent-launch/contract`; `POST /api/agent-launch/preview` | `agent_launch` validates scope, fork choice/cost preview and temporary frontier manifest | Preview does not spawn. Backend enforces manifest rules after invocation; host calling spawn with that manifest is instruction-guided, never intercepted. `server.py:1824`, `server.py:1881`, `ui/app.js:5248`. |
| Discover/sample existing conversation continuity | `/api/conversation-context/discover`, `/sample` | `conversation_insights`; bounded exact-workspace eligible user-request/final-outcome sections and source provenance | Report/sample, not full-chat copy or durable memory tier/promotion. No provider request interception or other-project memory synchronization. `server.py:2058`, `ui/app.js:4929`. |
| Inspect/edit/expire/clear/reverse working frontier; propose checkpoint | `GET /api/working-set/contract`; `/api/working-set/preview`, `/apply`, `/reverse` | `working_set` auxiliary state/TTL, canonical ledger consistency, exact preview, receipt and drift-refusing reversal | Temporary execution state outside 3+3 durable tiers. Checkpoint proposal is not promotion; durable save/readback remains a distinct action. `server.py:2011`, `server.py:2146`, `ui/app.js:5514`, `ui/app.js:5567`. |
| Inspect cooperating-client liaison | `GET /api/liaison?dir=…` | `liaison.inspect_liaison`, bounded `.agents/working/liaison-v1.json` board/session/task/claim/evidence/review state | HTTP is GET-only. No polling, host wake-up, model call, task execution or automatic acceptance/memory promotion. Board mutation uses scoped MCP/local dispatch with preview/apply receipts. `server.py:1280`, `server.py:2124`, `liaison.py:1`, `liaison.py:1741`, `ui/app.js:4765`. |
| Optional Antigravity CLI preparation/diagnostics | `/api/antigravity-cli` and `/option`, `/preview-install`, `/install`, `/probe`, `/connection` | `antigravity_cli` pinned app-local `agy` 1.4.2; default-off choice, pinned archive/binary hashes, offline checks; optional model/quota metadata check | Linux x64 only in current implementation. Offline checks require bubblewrap. `connection` metadata is a separate explicit operation. No model task dispatch, login/account change or approval forwarding is connected. `server.py:2224`, `server.py:2239`, `antigravity_cli.py:1`, `antigravity_cli.py:44`, `antigravity_cli.py:185`. |
| View work programme/product roadmap and Help | `GET /api/programme`; static Help/research UI | `guided_journey.build_programme` reads canonical ledger, `ui/programme.js` renders it; static curated research/help cards | Task/capability state is not runtime/client health; historical source/fixture proof is not fresh acceptance. Capability catalogue is a different inventory from the product ledger. `server.py:2231`, `ui/programme.js:101`, ledger R11/N01. |

### 13.3 Complete centrally registered Python HTTP API inventory

The following is mechanically extracted from `ShieldProHandler._dispatch_get_api` and `_dispatch_post`; handler names and line locators describe wiring, not fresh runtime acceptance. Static UI files are served separately. Method matters even where a path is shared.

| Method | Path | Handler | Registration |
|---|---|---|---|
| GET | `/api/identity` | `handle_api_identity` | `server.py:1178` |
| GET | `/api/status` | `handle_api_scan` | `server.py:1179` |
| GET | `/api/scan` | `handle_api_scan` | `server.py:1180` |
| GET | `/api/telemetry` | `handle_api_telemetry` | `server.py:1181` |
| GET | `/api/get-config` | `handle_api_get_config` | `server.py:1182` |
| GET | `/api/hela-status` | `handle_api_hela_status` | `server.py:1183` |
| GET | `/api/codex-context-contract` | `handle_api_codex_context_contract` | `server.py:1184` |
| GET | `/api/workflow-contract` | `handle_api_workflow_contract` | `server.py:1188` |
| GET | `/api/settings-state` | `handle_api_settings_state` | `server.py:1189` |
| GET | `/api/live-settings` | `handle_api_live_settings_get` | `server.py:1190` |
| GET | `/api/agent-launch/contract` | `handle_api_agent_launch_contract` | `server.py:1191` |
| GET | `/api/global-context/contract` | `handle_api_global_context_contract` | `server.py:1195` |
| GET | `/api/working-set/contract` | `handle_api_working_set_contract` | `server.py:1199` |
| GET | `/api/plugin-context/inventory` | `handle_api_plugin_context_inventory` | `server.py:1203` |
| GET | `/api/client-capabilities` | `handle_api_client_capabilities` | `server.py:1207` |
| GET | `/api/liaison` | `handle_api_liaison_inspect` | `server.py:1211` |
| GET | `/api/antigravity-cli` | `handle_api_antigravity_cli_status` | `server.py:1212` |
| GET | `/api/programme` | `handle_api_programme` | `server.py:1213` |
| GET | `/api/context-health` | `handle_api_context_health` | `server.py:1214` |
| GET | `/api/project-map` | `handle_api_project_map` | `server.py:1215` |
| GET | `/api/project-flow` | `handle_api_project_flow` | `server.py:1216` |
| GET | `/api/project-flow/source` | `handle_api_project_flow_source` | `server.py:1217` |
| POST | `/api/antigravity-cli/option` | `handle_api_antigravity_cli` | `server.py:1321` |
| POST | `/api/antigravity-cli/probe` | `handle_api_antigravity_cli` | `server.py:1325` |
| POST | `/api/antigravity-cli/preview-install` | `handle_api_antigravity_cli` | `server.py:1329` |
| POST | `/api/antigravity-cli/connection` | `handle_api_antigravity_cli` | `server.py:1333` |
| POST | `/api/antigravity-cli/install` | `handle_api_antigravity_cli` | `server.py:1337` |
| POST | `/api/project-flow/analyze` | `handle_api_project_flow_analyze` | `server.py:1341` |
| POST | `/api/deploy` | `handle_api_deploy` | `server.py:1345` |
| POST | `/api/deployment-plan` | `handle_api_deployment_plan` | `server.py:1346` |
| POST | `/api/remove` | `handle_api_remove` | `server.py:1347` |
| POST | `/api/panic-reset` | `handle_api_remove` | `server.py:1348` |
| POST | `/api/optimize-vscode` | `handle_api_optimize_vscode` | `server.py:1349` |
| POST | `/api/editor-live` | `handle_api_editor_live` | `server.py:1350` |
| POST | `/api/undo` | `handle_api_undo` | `server.py:1351` |
| POST | `/api/save-config` | `handle_api_save_config` | `server.py:1352` |
| POST | `/api/live-settings/preview` | `handle_api_live_settings_post` | `server.py:1353` |
| POST | `/api/live-settings/apply` | `handle_api_live_settings_post` | `server.py:1357` |
| POST | `/api/apply-antigravity-preferences` | `handle_api_apply_antigravity_preferences` | `server.py:1361` |
| POST | `/api/save-workflow-preference` | `handle_api_save_workflow_preference` | `server.py:1365` |
| POST | `/api/save-codex-context-preference` | `handle_api_save_codex_context_preference` | `server.py:1369` |
| POST | `/api/save-global-context-preference` | `handle_api_save_global_context_preference` | `server.py:1373` |
| POST | `/api/agent-launch/preview` | `handle_api_agent_launch_preview` | `server.py:1377` |
| POST | `/api/client-launch/preview` | `handle_api_client_launch_preview` | `server.py:1381` |
| POST | `/api/client-launch/launch` | `handle_api_client_launch` | `server.py:1385` |
| POST | `/api/conversation-context/discover` | `handle_api_conversation_context` | `server.py:1389` |
| POST | `/api/conversation-context/sample` | `handle_api_conversation_context` | `server.py:1393` |
| POST | `/api/working-set/preview` | `handle_api_working_set_preview` | `server.py:1397` |
| POST | `/api/working-set/apply` | `handle_api_working_set_apply` | `server.py:1401` |
| POST | `/api/working-set/reverse` | `handle_api_working_set_reverse` | `server.py:1402` |
| POST | `/api/save-local-preferences` | `handle_api_save_local_preferences` | `server.py:1406` |
| POST | `/api/git-init` | `handle_api_git_init` | `server.py:1410` |
| POST | `/api/force-shield` | `handle_api_force_shield` | `server.py:1411` |
| POST | `/api/stream-logs` | `handle_api_stream_logs` | `server.py:1412` |
| POST | `/api/runtime/preview` | `handle_api_runtime_adapter` | `server.py:1413` |
| POST | `/api/runtime/apply` | `handle_api_runtime_adapter` | `server.py:1417` |
| POST | `/api/runtime/reverse-preview` | `handle_api_runtime_adapter` | `server.py:1418` |
| POST | `/api/runtime/reverse` | `handle_api_runtime_adapter` | `server.py:1422` |
| POST | `/api/antigravity-hooks/preview` | `handle_api_antigravity_hooks` | `server.py:1426` |
| POST | `/api/antigravity-hooks/apply` | `handle_api_antigravity_hooks` | `server.py:1430` |
| POST | `/api/antigravity-hooks/preview-reverse` | `handle_api_antigravity_hooks` | `server.py:1434` |
| POST | `/api/antigravity-hooks/reverse` | `handle_api_antigravity_hooks` | `server.py:1438` |

Registration totals: 22 GET + 40 POST = **62 routes**, including compatibility aliases.

### 13.4 All 26 attached native MCP tools

This is the loaded native tool inventory at the snapshot, grouped by actual purpose below. It is not the HTTP inventory or the Python reference gateway. Availability is client-specific; a tool definition alone does not prove a successful operation.

| Tool | Purpose / boundary |
|---|---|
| `begin_session` | Bounded identity/workflow/memory/global-policy/conversation orientation; host must call it. |
| `get_memory_status` | 3+3 health and separately labelled auxiliary lifecycle state; can reconcile pending checkpoint recovery. |
| `get_workflow_profile` | Current bounded workflow/profile contract, not provider reasoning effort. |
| `query_memory` | Scoped native source/repository-tier evidence with lexical/associative/adaptive mode and bounded planning. |
| `read_file_chunk` | Explicit eligible file-range expansion, max80lines/6000bytes. |
| `get_file_skeleton` | Bounded declaration matching, not complete parser/call-graph analysis. |
| `query_relationships` | Bounded local import/test-reference relationships from indexed evidence. |
| `get_global_context` | Global-context policy/eligible typed context contract. |
| `query_global_memory` | Explicit bounded typed global retrieval; repository facts stay separate. |
| `record_memory_checkpoint` | Explicit compact evidenced repository episode and bounded rotation, with save acknowledgement. |
| `propose_global_memory_candidate` | Stage a repository-local candidate for later explicit global review. |
| `review_global_memory_candidate` | Review eligible candidate/promotion; never automatic cross-repository sync. |
| `inspect_hela_lifecycle` | Inspect generated associations, hubs and retirement candidates. |
| `review_hela_lifecycle` | Explicit reviewed generated-node lifecycle action; underlying evidence remains. |
| `reverse_hela_lifecycle` | Drift-bound reversal in that generated lifecycle receipt family. |
| `inspect_hela_consolidations` | Inspect pending/reviewed hub-derived synthesis candidates. |
| `propose_hela_consolidation` | Caller-supplied provenance-bound synthesis proposal, not autonomous reflection. |
| `review_hela_consolidation` | Explicit reviewed core/pattern promotion or rejection. |
| `reverse_hela_consolidation` | Receipt-bound reversal, preserving displaced evidence and refusing target drift. |
| `liaison_inspect` | Inspect current cooperative board; no worker dispatch. |
| `liaison_preview` | Preview scoped board/session/task/claim/result mutation. |
| `liaison_apply` | Apply exact acknowledged board preview with recovery. |
| `liaison_reverse` | Reverse matching board receipt; separate host journal/process remains separate. |
| `settings_inspect` | Inspect scoped saved/applied/consumer settings, via the supported settings bridge. |
| `settings_preview` | Preview bounded scoped settings change; no host/model permission override. |
| `settings_apply` | Apply acknowledged settings preview; running/startup/client adoption remain separate. |

There are no general native working-frontier CRUD tools in this26-tool inventory. The Python/HTTP frontier surface and conversation bootstrap may read current-work context without creating such a tool. Ordinary native retrieval works without the HTTP service; conversation bootstrap, settings and liaison bridges have Python-sidecar dependencies.

### 13.5 Platform and host matrix

| Surface | Current limitation/evidence || --- | --- |
| Native C++ vs HTTP | HTTP settings/status/configuration and browser views are not automatically native MCP tools. Conversely, a native tool can have no corresponding mutable frontend control. Production native MCP and Python reference gateway tool/version surfaces are distinct; never transfer a capability claim merely because the Python implementation exists. |
| PowerShell fallback | Explicitly unavailable: conversation discover/sample, liaison HTTP status, working-set mutations/checkpoint proposals, Project Map, Source Lens graph/source/analyze, optional CLI installation/checks and live editor worker. Local live-settings helper requires Python. Fallback separately supports exact-workspace Codex usage evidence; do not mark all context health unavailable. Evidence: `server.ps1:3296`, `:3928`, `:3941`, `:3956`, `:3993`, `:4044`, `:4053`, `:4378`, `:2562`. |
| Source Lens | Needs Node.js and bundled CLI; POSIX component-safe no-link reads are implemented, Windows qualification is explicitly absent. Limited supported source types/static route inference cannot establish every dynamic call or runtime dependency. `source_graph.py:25`, `:471`, `:1337`. |
| Editor settings | Exact default profile paths only; disk read/write/receipt evidence differs from editor adoption. Python/PowerShell forced preset output still has parity/disclosure gaps; named profiles and arbitrary forks are not fully inventoried. `settings_optimizer.py:16`, ledger S10. |
| Client launch and hooks | Current installed host support governs availability. Launching a client or writing a hook/MCP entry does not prove fresh-client loading, matched-tool policy behavior or answer quality. HTTP explicitly reports those untested boundaries. |
| Windows/macOS/shipping | Presence of Windows source, fallback/package tests or macOS settings paths is not visible target-OS install/upgrade/Undo/scheduler/client acceptance. Family delivery and public release remain separate owner gates. Container/server-only products remain unavailable ledger R10. |

### 13.6 Stale statements and exact qualifications

- Older T303 narrative says native conversation bootstrap is future work; the current sampler/catalogue/native begin_session path exists.
- `working_set_contract.json` still has a native-composition packet-limit phrase describing only legacy coupling. Current code supports an explicit independent continuity ceiling; section4 describes both paths. This export records the drift; it does not silently edit the generated contract.
- Python `mcp_server.py` accepts some legacy/reference arguments, invokes native `format-context` and validates its envelopes. That CLI path is lexical; it does not prove native-MCP associative behavior. The reference can append journal/telemetry behavior that the production native route does not inherit.
- Current profile drift and keeper restart repairs supersede those particular historical audit failure statements. Other optimizer disclosure/parity, one-file Undo and manual-path issues remain.
- Old Guided-default, first-checked-project selection and terminating-hook descriptions are historical; current Advanced/default project selection, generation guards and v2 hook wiring govern.
- Old source/package/fresh-client receipts do not prove a changed binary loaded in the current owner window or on Windows.

### 13.7 Provenance and principal evidence locators

The explanations above are contained here; these are source/evidence locators for later verification, not prerequisites for understanding the file. The browser reasoning chat cannot open local references automatically.

| Source | What it supports |
|---|---|
| `docs/ANISGUARD_MASTER_SOURCE_OF_TRUTH.md:403` | Product purpose/topology/runtime/memory/control narrative, with dated sections qualified above |
| `capability_ledger.json` | Current programme, 42 capabilities and64master tasks |
| `gem-core.cpp:3064`, `3273`, `3384`, `4889`, `5190`, `5321`, `6280`, `7349`, `7478`, `7713`, `8104`, `8203`, `8745` | Filters/freshness/index/ranking/plans/composer/detail/CLI/bootstrap/consumer ack/MCP dispatch |
| `workflow_contract.json` | Generated evidence bands, independent workflow and continuity contracts |
| `conversation_insights.py:1003`, `1199`, `1349`, `1578`, `2028`, `2523` | Workspace discovery, eligible records, selection/catalogue and sampling |
| `working_set.py:1170`, `1313`, `1414` | Current-work inspection/whole-item brief/hash-bound detail and checkpoint proposal |
| `server.py:1176`, `1318` | Complete registered Python API dictionaries extracted above |
| `ui/app.js:2868`, `2955`, `3019` | Active scope/generation refresh/Advanced presentation |
| `source_graph.py:25`, `471`, `1259`, `1365` | Node CLI/runtime/cache and static graph/source operations |
| `backup_manager.py:111`, `deployment_transaction.py:414`, `scheduler_transaction.py` | One-file Undo and separate grouped deployment/scheduler transactions |
| `liaison_adapter.py:93`, `145`, `181`; `docs/ANISGUARD_LOCAL_LIAISON_HOST.md` | Explicit bounded host execution/recovery lane and its gaps |
| `docs/ANTIGRAVITY_CLI.md`; `antigravity_cli.py` | Optional install/check/metadata-only integration boundaries |
| `.codex/recovery/20261018T-native-flow-implementation/RESULT.md` | Active project/inspection fanout and earlier native preparation results |
| `.codex/recovery/20261018T-controls-embeddings-run/RESULT.md` and `PROTOCOL_DECISION.json` | Drift/keeper repairs, failed semantic target and model/runtime resource decisions |
| `.codex/recovery/20261018T-lfm-native-delivery/RESULT.md`, `LFM_DECISION.json`, `ROOT_NATIVE_GRADE.json`, `NATIVE_INSTALL_RECEIPT.json`, `INSTALLED_PROTOCOL.json` | Latest installed repair and failed one-candidate routing trial |
| `.codex/recovery/20261018T-full-product-audit/FIX_BACKLOG.json` | Full retained refinement finding register; later receipts qualify historical claims |
| `.codex/recovery/20261018T-system-context-export/CONTROLS_REVIEW.md` and `RETRIEVAL_REVIEW.md` | Current bounded source reviews used to construct this explanation |

Contained UI/source-tool reuse is recorded by `tools/source-lens/UPSTREAM_PROVENANCE.json`, `tools/source-lens/LOCAL_PORT_PROVENANCE.json`, `ui/vendor/cytoscape/PROVENANCE.json` and `ui/vendor/xyflow/PROVENANCE.json`. xyflow source pin: `654ba5a5e04f3404bc4db2eee88bfa15866d203d`, MIT; the manifest identifies copied stylesheet/licence files, SVG geometry and structural adaptations. The complete upstream explorer was not copied. No new upstream research, copy, analysis scan or port was performed for this export.

### 13.8 Snapshot fingerprints

These hashes identify selected inputs at export time. They are not a signature, full-repository attestation, frozen filesystem or proof of currently mapped process images. If these inputs change, refresh the relevant document sections.

| Input | SHA-256 |
|---|---|
| `capability_ledger.json` | `d17ec47de95c14bd7fb2cd61ccb111335250ee275cc517712d155fcae9b22371` |
| `gem-core` | `3bc616b87ddf240d6a7b71c2a59cf53fa6a3bfcf1a2158b651293bc2dc1d1d24` |
| `gem-core.cpp` | `32bbe49774cdcfbc84a29be82d0ab8b9ded05c2cf33c9249c9f997bd410ccfac` |
| `server.py` | `672dc47a5444fd2d658ab6998fc14fd4c53983b90ec0ae16d17f07a81b7ade5b` |
| `server.ps1` | `cea6a4e2f8ec7468f3d7f4753b273ffd1f61af99451ffa6f8c3268d20ac7d909` |
| `mcp_server.py` | `c922a5ff0b859247a673b72213b48a0b88e992057ca679c075c9ee875e9d5e33` |
| `conversation_insights.py` | `5aba715c0028d061e7df25ee802dbfba0d1fd2a8a1c67a1e1891cf48a1893f3c` |
| `workflow_contract.json` | `6601e4ab51ece5f5bb9ebc62028770c9e5e3cf41d191543d74204b48ed7a99b3` |
| `working_set_contract.json` | `d9d89ea27c090eeee05e8a0073d9db64d30f5aff47bb50a9662e05d84213f8a5` |
| `global_context_contract.json` | `5b4a33d551c1cdd234391ec39fc2e0e39e6ad5e7475936296b16ecc47f2ad1be` |
| `source_graph.py` | `1972767861e864890c1ee7ce1f179cda3cba675fd49989aedf33a381dbb01dbc` |
| `ui/app.js` | `917774ba67e05413273d035a0308a30c4665c5791264f9bfd9177b719986e68b` |

The source checkout is dirty and intentionally preserved. No product implementation, binding, settings, master-task state or release package was changed to create this document. No broad tests/model runs/scans were repeated. New content consists of this explanation and its scoped review/verification artifacts. This file contains no raw conversation export or credentials.

