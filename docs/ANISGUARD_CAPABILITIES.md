<!-- GENERATED from capability_ledger.json by scripts/generate_capability_docs.py. DO NOT EDIT DIRECTLY. -->
# AnisGuard capability ledger

Ledger revision: `2026-12-02.v3.5.0-world-class-verified.1`

Product version: `3.5.0`

Last reviewed: `2026-12-02`

This is the human view of `capability_ledger.json`. Capability state, surface evidence, workflow profiles, and task links must be changed in the JSON ledger and regenerated.

## Whole-build control

AnisGuard is **one canonical application**, not separate Linux, Windows, Community, Lite, recovery, or package source trees.

- Canonical repository: `.`
- Shared application source: `capability_ledger.json`, `ui/`, `server.py`, `gem-core.cpp`, `mcp_server.py`, `anisguard/platform/runtime_resolver.py`, `scripts/package_release.py`
- Linux adapter sources: `scripts/linux/Workspace-Shield-Pro.sh`, `scripts/linux/Setup-AnisGuard.sh`, `scripts/linux/Deploy-Shield.sh`, `scripts/linux/Remove-Shield.sh`, `scripts/linux/Enable-AutoShield.sh`
- Windows adapter sources: `scripts/windows/Workspace-Shield-Pro.bat`, `scripts/windows/Setup-AnisGuard.ps1`, `server.ps1`, `scripts/windows/Deploy-Shield.ps1`, `scripts/windows/Remove-Shield.ps1`, `scripts/windows/Enable-AutoShield.ps1`
- Single allowlisted packager: `scripts/package_release.py`
- Generated outputs, never source: `anisguard_contract.py`, `anisguard_contract.hpp`, `docs/ANISGUARD_CAPABILITIES.md`, `docs/ANISGUARD_MASTER_TODO.md`, `docs/ANISGUARD_DOCUMENT_REGISTER.md`, `gem-core`, `gem-core.exe`, `AnisGuard-Linux.tar.gz`, `AnisGuard-Windows.zip`
- Private state, never product source: `.agents/`, `.codex/recovery/`, `.pytest_cache/`, `.ruff_cache/`, `.mypy_cache/`, `test-results/`, `release-bundle/`

Owner-only recovery and acceptance records are omitted from this developer-source candidate.

### Whole capability truth

Overall states: **2 verified**, **30 partial**, **1 contradictory**, and **9 unavailable**. A completed design or task does not make its capability available.

### Restored and rebuilt capability boundary

These are the complete `restore_rebuild` family. Missing user-facing surfaces must remain visible here until they are implemented and accepted.

| ID | Capability | State | Open implementation boundary | Tasks |
| --- | --- | --- | --- | --- |
| R01 | HeLa associative retrieval and lifecycle | `partial` | current graph usefulness requires real-task and longitudinal acceptance in T606; automatic semantic reflection remains unavailable | `T401`, `T404`, `T405`, `T708` |
| R02 | Query decomposition and gap planning | `partial` | no host-side ellipsis or conversational-reference resolver; no native semantic-sufficiency inference or stateful cross-call sequencer; concise-versus-research and user-conditioned cases remain controller-contract-only; real-task calibration remains T606; query-branch and gap-cycle limits remain provisional | `T402`, `T403`, `T405`, `T708` |
| R03 | Visual Work Tree | `partial` | PowerShell fallback implements bounded traversal and source slices. Its Source Library graph links and dossiers require Python. Native Windows runtime proof remains open.; Fresh release-archive smoke and packaged desktop acceptance remain untested | `T507`, `T609` |
| R04 | Explicit client and terminal launcher | `partial` | target-Windows runtime, broader supported-client coverage, and fresh release archives remain untested | `T507`, `T609`, `T709` |
| R05 | Simple and Lite view | `partial` | target-Windows rendered runtime and fresh release archives remain untested | `T202`, `T507`, `T609` |
| R06 | Standalone operator entrypoints | `partial` | standalone optimizer decision; single verified developer command | `T607`, `T704`, `T709` |
| R07 | Context and capability health monitor | `partial` | PowerShell fallback still reports conversation sampling and local corpus/retrieval accounting explicitly unavailable; provider usage remains unavailable where installed clients expose no supported exact-workspace event log; target-Windows runtime and fresh release archives remain untested | `T205`, `T503`, `T507`, `T606`, `T609`, `T706` |
| R08 | Meaningful memory maintenance | `partial` | regular maintenance scheduling; real-task semantic usefulness evaluation; native Windows-host inspection acceptance | `T304`, `T404`, `T608` |
| R09 | One-command full verification | `verified` | hosted GitHub Actions execution remains unobserved; target-Windows installation and fresh-client behavior remain separate acceptance gates | `T601`, `T604`, `T605`, `T607` |
| R10 | Container and server-only distributions | `unavailable` | threat model; current runtime port; ownership and acceptance | `T804` |
| R11 | Product construction story and research map | `verified` | None recorded | `T105`, `T106`, `T703` |
| R12 | Prompt and action sovereignty | `partial` | 12-step loop cap suppresses exploration; hook behavior unaccepted in fresh Antigravity 2.12.0 client; no prompt fingerprint dashboard | `T201`, `T203`, `T503`, `T606` |

**Front-and-centre product boundary:** R03 Visual Work Tree is `partial`, R04 Explicit client and terminal launcher is `partial`, R05 Simple and Lite view is `partial`, R07 Context and capability health monitor is `partial`. The individual open implementation boundaries above remain authoritative; a completed task does not erase outstanding platform, package, or fresh-client acceptance.

## Locked invariants

- **I01 — Developer controls cognitive depth:** Token saving, retrieval breadth, exploratory depth, reflection, and workflow persistence are developer-selectable preferences, not universal suppressive defaults.
- **I02 — Scope isolation:** A native repository process remains bound to one explicit repository and rejects foreign repository paths regardless of workflow-depth setting.
- **I03 — Preservation and recovery:** Consequential mutations require exact target preview, ownership evidence, receipt, atomic apply, verification, drift refusal, and recoverable reverse.
- **I04 — Evidence honesty:** Configured, written, package-verified, process-running, protocol-responsive, client-loaded, and behavior-accepted states remain distinct.
- **I05 — Memory is context, not authority:** Repository and global memory are untrusted evidence with provenance and review; they never replace active instructions or silently ingest raw conversations.
- **I06 — One product contract:** Linux, Windows, UI, backends, native runtime, reference runtime, packaging, and documentation derive public capability state from this ledger.
- **I07 — Explicit bounded agent launch context:** Every usable delegated-agent launch emits an explicit fork_turns value supported by the observed host schema; none is the default, recent remains bounded by policy but is unavailable when unsupported by the host, and all requires an owner-approved context-cost preview without coupling workflow depth or evidence allowance to fork context.
- **I08 — Working state is auxiliary and expiring:** The repository working set is scoped, bounded, expiring auxiliary state outside .agents/memory; it never becomes a fourth memory tier, ingests raw chats, or promotes itself to durable repository or global memory.
- **I09 — Typed global context only:** Global session and on-demand context contains only allowlisted system/workflow record types with provenance and bounded packets; repository facts and untyped legacy material remain excluded, preserved, and never auto-promoted.

## Developer-selectable workflow spectrum

The spectrum controls observable retrieval and workflow budgets. It does not weaken repository scope, ownership, recovery, or evidence honesty.

Calibration: `provisional` (`bounded_codex_minimal_research_pair_plus_synthetic_retrieval_plus_t606_measurement_contract_pilot`). The recommendation column does not couple the independent evidence slider to workflow depth.

| Range | Preset | Profile | Intent | Evidence recommendation |
| ---: | ---: | --- | --- | ---: |
| 0-19 | 10 | `Minimal` | Fast, concise work with the smallest relevant local packet. | 10% |
| 20-39 | 30 | `Focused` | Contained engineering with one verification or missing-information pass. | 25% |
| 40-59 | 50 | `Balanced` | General development with explicit questions, evidence, and reflection. | 50% |
| 60-79 | 70 | `Exploratory` | Broad investigation across competing hypotheses without premature convergence. | 75% |
| 80-100 | 90 | `Research` | Long-horizon physics, mathematical, architectural, or forensic inquiry. | 100% |

### Numeric preset matrix

| Profile | Branches | Gap cycles | Frontier | Relationship | Memory policy | Retrieval | Reflection | Checkpoint interval | Detail |
| --- | ---: | ---: | ---: | ---: | --- | --- | --- | ---: | --- |
| `Minimal` | 1 | 0 | 1 | 0 | `core_then_source` | `lexical` | `final_only` | 6 | `brief` |
| `Focused` | 1 | 1 | 2 | 1 | `core_episodic_then_source` | `adaptive` | `final_only` | 12 | `concise` |
| `Balanced` | 3 | 2 | 4 | 2 | `all_repository` | `adaptive` | `milestone` | 24 | `standard` |
| `Exploratory` | 5 | 4 | 8 | 3 | `all_repository_plus_archive` | `associative` | `each_gap_cycle` | 40 | `detailed` |
| `Research` | 8 | 6 | 12 | 4 | `archive_with_current_validation` | `associative` | `each_gap_cycle` | 64 | `expansive` |

### Advanced controls and enforcement

Advanced mode may override each available control. An instruction-backed preference or checkpoint hook is not native provider control, a hard execution guarantee, or mutation permission.

| Control | Value contract | Enforcement class | Status |
| --- | --- | --- | --- |
| `query_branches` | 1-16 | `native_and_instruction` | `available` |
| `gap_cycles` | 0-12 | `native_and_instruction` | `available` |
| `hypothesis_frontier` | 1-24 | `instruction_backed` | `available` |
| `relationship_depth` | 0-8 | `instruction_backed` | `available` |
| `memory_tier_policy` | `core_then_source`, `core_episodic_then_source`, `all_repository`, `all_repository_plus_archive`, `archive_with_current_validation` | `instruction_backed` | `available` |
| `retrieval_mode` | `lexical`, `adaptive`, `associative` | `native_and_instruction` | `available` |
| `hela_process_mode` | `off`, `read_only`, `learn` | `native_process_environment` | `available` |
| `reflection_policy` | `final_only`, `milestone`, `each_gap_cycle` | `instruction_backed` | `available` |
| `checkpoint_interval` | 1-128 | `checkpoint_hook` | `available` |
| `response_detail` | `brief`, `concise`, `standard`, `detailed`, `expansive` | `instruction_backed` | `available` |
| `working_set_capacity_ttl` | T301/T305 provide explicit core transactions and a Python-backed working-frontier UI; workflow-profile binding and configurable capacity/TTL controls remain unavailable. | `unavailable` | `planned` |
| `skill_agent_bundle` | Catalogue provenance and client compatibility controls are scheduled for Day 5. | `unavailable` | `planned` |

### Independent evidence-packet scale

The local evidence slider remains independent of workflow depth. Its provisional limits scale actual bytes, files, candidates, and lines; the outer response envelope adds 512 bytes.

Pinned preserves the selected packet band; Auto uses that band as a ceiling for provisional structural selection and caller-attested gap expansion. Gap ordinals are stateless, never observed cross-call sequence or inferred semantic sufficiency. An explicitly saved conversation continuity cap is independent; absence retains the legacy minimum of the evidence band and sampler ceiling.

| Range | Profile | Bytes | Files | Candidates | Lines |
| ---: | --- | ---: | ---: | ---: | ---: |
| 0-14 | `Saver` | 4096 | 2 | 8 | 28 |
| 15-34 | `Balanced` | 16384 | 8 | 32 | 64 |
| 35-69 | `Deep` | 49152 | 20 | 96 | 120 |
| 70-100 | `Forensic` | 131072 | 48 | 256 | 200 |

## Per-agent launch and temporary frontier

Every validated manifest contains `fork_turns`; the default is explicitly `none`. Recent-turn mode accepts only a bounded positive count, while `all` remains not launch-ready without explicit owner approval and a context-cost preview.

| Mode | Tool value | Owner approval | Cost preview | Preview ack |
| --- | --- | --- | --- | --- |
| `none` | `none` | `false` | `false` | `false` |
| `recent` | `positive_count_string` | `false` | `true` | `false` |
| `all` | `all` | `true` | `true` | `true` |

The launch frontier is a temporary payload scoped to one repository and delegated agent. It is not written by preview, is not a fourth memory tier, and is never promoted automatically. Repository memory remains core, episodic, and archival; global launch context is limited to system and workflow context.

Manifest validation is `backend_enforced`; use of the manifest by the caller is `instruction_guided`. Host spawn interception is `unavailable`: AnisGuard cannot intercept or rewrite Codex `spawn_agent` calls.

## Auxiliary working set

T301 defines a repository-scoped, expiring working set under `.agents/working/`, outside the three durable repository memory tiers. It stores one current goal plus typed questions, hypotheses, evidence pointers, gaps, contradictions, pending decisions, tried approaches, and next actions.

Default TTL: `604800` seconds; maximum items: `128`; maximum serialized bytes: `131072`.

Preview is read-only. Apply and clear require the exact preview ID, then write a pending receipt before atomic mutation and verify the post-hash. Reverse refuses drift and preserves displaced bytes. Inspection reports effective expiry without changing state; owners can explicitly update, clear, or reverse working state, while automatic expiry mutation remains disabled.

The Python-backed frontend supports inspect, edit, explicit expiry, clear, reverse, and checkpoint-proposal operations. PowerShell working-set transactions, a native MCP mutation method, automatic session bootstrap, automatic durable promotion, and an autonomous scheduler remain unavailable. A checkpoint proposal does not invoke MCP or write durable memory automatically.

## Reviewed conversation insight candidates

T303 adds an explicit-source Python importer under the same auxiliary working boundary. It hashes the selected source chat for provenance but does not parse, copy, mutate, discover, or automatically summarize it. Only owner-reviewed questions, hypotheses, decisions, preferences, failures, and open loops can become bounded candidate JSON.

Repository candidates remain repository-scoped. `system_workflow` candidates additionally require reviewer scope attestation and one of `workflow_preference`, `machine_capability`, `installed_client_fact`, `operating_playbook`, `system_change`. They are still stored locally as candidates and never write the three shared global memory tiers.

Schema, size, path, source-hash, preview acknowledgement, receipt, and target-drift checks are backend-enforced. Semantic scope classification is reviewer-attested and instruction-guided; AnisGuard does not claim automatic repository-fact or secret detection.

## Reviewed memory lifecycle transitions

T304 adds cross-platform Python inspect/preview/apply/reverse transactions for `contradict`, `supersede`, `expire`, `stale`, and explicit `archive`. Repository records move only through the declared core/episodic/pattern routes into the existing archival surfaces; this does not add a memory tier.

Contradiction and supersession require a current replacement record. Every transition binds the source-record hash plus both source and archive file hashes, writes recovery payloads and a pending receipt before mutation, writes the archive before removing the active copy, and supports drift-safe exact reversal.

Global transitions require a separately supplied global root, a typed `system_workflow` record, and the exact owner scope attestation `GLOBAL SYSTEM WORKFLOW ONLY`. No workstation-global record is changed merely because a repository transition is approved.

The legacy librarian is now report-only: it may identify cap, compaction, duplicate, or scope-tag candidates, but it cannot rewrite durable memory. Scheduled reviewed maintenance remains T608. Native MCP lifecycle mutation tools, frontend lifecycle mutation controls, and PowerShell fallback routes remain unavailable. T305's implemented working-frontier frontend is a separate auxiliary-state surface.

## Typed global system/workflow context

T302 defines three independent modes: `off`, `on_demand`, `session_bootstrap`. The default is `on_demand`. Native retrieval accepts only active, typed `system_workflow` records; untyped legacy global material is preserved but excluded.

Allowlisted types: `workflow_preference`, `machine_capability`, `installed_client_fact`, `operating_playbook`, `system_change`.

Session bootstrap is delivered only inside a caller-invoked `begin_session` response and is capped at `8` records / `4096` bytes. On-demand retrieval remains an explicit call and is independently capped at `16` records / `8192` bytes.

Mode, type, scope, and packet filtering are `native_backend_enforced` after a call. Managed client behavior is `instruction_guided`; host session invocation is `unavailable`, so fresh-client behavior acceptance remains separate.

Provisional numeric limits require retrieval benchmarks, paired real-task dogfood, and fresh-client acceptance before they can be called stable defaults.

## Capability summary

| ID | Capability | Class | State | User control | Tasks |
| --- | --- | --- | --- | --- | --- |
| S01 | Bounded repository discovery | `keep_harden` | `partial` | editable targets and scan budgets | `T108`, `T205` |
| S02 | Client-specific filesystem blinders | `keep_harden` | `partial` | per-client toggles and managed blocks | `T205`, `T506` |
| S03 | Identity Firewall and deliberate engineering | `keep_harden` | `partial` | optional guardrail plus workflow-depth profile | `T201`, `T202`, `T203`, `T606` |
| S04 | Repository-bound native MCP | `keep_harden` | `partial` | client adapter selection; scope invariant locked | `T103`, `T503`, `T702`, `T707`, `T709`, `T710` |
| S05 | Three repository memory tiers | `keep_harden` | `partial` | enable, retention, review, and retrieval-tier controls | `T301`, `T303`, `T304`, `T405`, `T708` |
| S06 | Three shared workstation tiers | `keep_harden` | `partial` | off, on-demand, or bounded session bootstrap | `T302`, `T303`, `T304`, `T405`, `T708` |
| S07 | Local BM25 retrieval | `keep_harden` | `partial` | workflow-profile retrieval mode plus explicit per-query override, evidence breadth, and tier controls | `T401`, `T402`, `T403`, `T405`, `T708` |
| S08 | Local evidence packet budget | `keep_harden` | `partial` | existing Saver to Forensic evidence slider | `T201`, `T204`, `T405`, `T707`, `T708` |
| S09 | Runtime and host adapters | `keep_harden` | `partial` | preview, apply, reverse per client and repository | `T501`, `T503`, `T504`, `T502`, `T707`, `T709`, `T710` |
| S10 | IDE and provider settings controls | `keep_harden` | `contradictory` | frontend toggles with receipted apply/reverse | `T204`, `T205`, `T503`, `T707`, `T710` |
| S11 | AutoShield | `keep_harden` | `partial` | opt-in scheduled deployment | `T108`, `T702`, `T707`, `T709` |
| S12 | Panic, undo, repair, and upgrade | `keep_harden` | `partial` | distinct preview, deactivate, undo, repair, and upgrade actions | `T104`, `T704`, `T707`, `T709`, `T710` |
| S13 | Tactile canonical frontend | `keep_harden` | `partial` | full advanced controls with scoped teaching and explicit review/apply/status | `T202`, `T204`, `T305`, `T502`, `T707`, `T710` |
| S14 | Local context accounting | `keep_harden` | `partial` | measurement target and reporting mode | `T405`, `T606`, `T706`, `T708`, `T710` |
| S15 | Skills, agents, rules, workflows, and instruction packs | `keep_harden` | `partial` | catalogue, bundle, activate, disable, and client compatibility controls | `T501`, `T502`, `T506` |
| R01 | HeLa associative retrieval and lifecycle | `restore_rebuild` | `partial` | off, read-only, learn; lexical, adaptive, associative | `T401`, `T404`, `T405`, `T708` |
| R02 | Query decomposition and gap planning | `restore_rebuild` | `partial` | workflow profile plus advanced branch and gap-cycle limits | `T402`, `T403`, `T405`, `T708` |
| R03 | Visual Work Tree | `restore_rebuild` | `partial` | read-only map filters and explicit refresh | `T507`, `T609` |
| R04 | Explicit client and terminal launcher | `restore_rebuild` | `partial` | preview exact command and launch | `T507`, `T609`, `T709` |
| R05 | Simple and Lite view | `restore_rebuild` | `partial` | guided/simple view toggle and workflow-depth preset | `T202`, `T507`, `T609` |
| R06 | Standalone operator entrypoints | `restore_rebuild` | `partial` | explicit operator commands | `T607`, `T704`, `T709` |
| R07 | Context and capability health monitor | `restore_rebuild` | `partial` | report-only by default; receipted enforcement separately enabled | `T205`, `T503`, `T507`, `T606`, `T609`, `T706` |
| R08 | Meaningful memory maintenance | `restore_rebuild` | `partial` | preview, approve, reject, reverse, retention policy | `T304`, `T404`, `T608` |
| R09 | One-command full verification | `restore_rebuild` | `verified` | developer command and frontend status | `T601`, `T604`, `T605`, `T607` |
| R10 | Container and server-only distributions | `restore_rebuild` | `unavailable` | separate distribution selection | `T804` |
| R11 | Product construction story and research map | `restore_rebuild` | `verified` | Help and research views | `T105`, `T106`, `T703` |
| R12 | Prompt and action sovereignty | `restore_rebuild` | `partial` | separate permission, loop, workflow, and measurement controls | `T201`, `T203`, `T503`, `T606` |
| N01 | Canonical capability and task ledger | `new_foundation` | `partial` | developer-maintained JSON with generated read views | `T001`, `T002`, `T101`, `T102` |
| N02 | Developer-selectable workflow-depth spectrum | `new_foundation` | `partial` | 0-100 workflow-depth slider plus named presets and advanced overrides | `T201`, `T202`, `T203`, `T204`, `T606`, `T707`, `T708` |
| N03 | Crash-resilient working task frontier | `new_foundation` | `partial` | canonical Python-backed frontend for inspect, safe JSON edit, explicit expire, clear, reverse, and reviewed checkpoint proposal; conversation candidates remain a separate explicit transaction | `T301`, `T303`, `T305`, `T403`, `T606`, `T708` |
| N04 | OG capability catalogue and selective Context Manager | `new_foundation` | `partial` | inventory and filter now; later preview, activate, return, repair, and reverse | `T501`, `T502`, `T504`, `T506` |
| N05 | Continuous quality and dogfood evidence | `new_foundation` | `partial` | fast, full, scheduled, and release validation levels | `T601`, `T602`, `T603`, `T604`, `T605`, `T606`, `T607`, `T608`, `T710` |
| N06 | Canonical per-agent launch manifest and temporary frontier | `new_foundation` | `partial` | agent identity, task, host-supported none/recent/all fork context, bounded recent count when supported, exact-preview-bound all-context approval, and temporary frontier fields | `T206`, `T708` |
| X01 | Nuclear whole-workstation deployment | `keep_retired` | `unavailable` | not offered | None recorded |
| X02 | Lite whole-file overwrites | `keep_retired` | `unavailable` | replaced by R05 | `T507` |
| X03 | Implicit global monitor rewrites | `keep_retired` | `unavailable` | replaced by report-only R07 | `T507` |
| X04 | Destructive memory truncation | `keep_retired` | `unavailable` | replaced by R08 | None recorded |
| X05 | Unconditional plugin migration | `keep_retired` | `unavailable` | replaced by N04 | None recorded |
| X06 | Live ArXiv radar | `keep_retired` | `unavailable` | replaced by curated R11 research map | `T703` |
| X07 | Repository identity copied globally | `keep_retired` | `unavailable` | not offered | `T506` |
| X08 | Universal token-saving and infinite-recall claims | `keep_retired` | `unavailable` | not offered | `T606` |
| N07 | Scoped cooperating-client liaison exchange | `new_foundation` | `partial` | explicit owner-started expiring session; inspect, preview, exact acknowledgement apply and drift-bound receipt reverse through local MCP; HTTP status is read-only | `T708`, `T710`, `T711` |

## Evidence rows

### S01 — Bounded repository discovery

Find real repositories without silently treating arbitrary home folders as deployment targets.

- Classification: `keep_harden`
- Overall state: `partial`
- User control: editable targets and scan budgets
- Default: read-only bounded scan
- Scope: selected parent folder
- Supported clients: `all`
- Evidence: None recorded
- Known gaps: Python and PowerShell scan parity; visible scan-budget provenance
- Tasks: `T108`, `T205`

| Surface | State |
| --- | --- |
| `frontend` | `partial` |
| `python_backend` | `verified` |
| `powershell_backend` | `partial` |
| `linux_deployer` | `unknown` |
| `windows_deployer` | `unknown` |
| `recovery` | `unknown` |
| `help` | `unknown` |
| `focused_tests` | `source_only` |
| `package` | `unknown` |
| `live_client` | `unknown` |

### S02 — Client-specific filesystem blinders

Let developers choose what each client can discover while preserving mixed user content.

- Classification: `keep_harden`
- Overall state: `partial`
- User control: per-client toggles and managed blocks
- Default: project-scoped managed exclusions
- Scope: selected repository and client
- Supported clients: `Antigravity`, `VS Code/Copilot`, `Claude`, `Cursor`
- Evidence: None recorded
- Known gaps: fresh-client enforcement probes; Cursor contract; per-client status
- Tasks: `T205`, `T506`

| Surface | State |
| --- | --- |
| `frontend` | `partial` |
| `python_backend` | `partial` |
| `powershell_backend` | `partial` |
| `linux_deployer` | `unknown` |
| `windows_deployer` | `unknown` |
| `recovery` | `partial` |
| `help` | `unknown` |
| `focused_tests` | `unknown` |
| `package` | `unknown` |
| `live_client` | `unknown` |

### S03 — Identity Firewall and deliberate engineering

Keep repository evidence data-bound while allowing the developer to select concise or deliberate workflows.

- Classification: `keep_harden`
- Overall state: `partial`
- User control: optional guardrail plus workflow-depth profile
- Default: identity boundary on; workflow balanced
- Scope: repository instructions and agent behavior
- Supported clients: `Antigravity`, `Codex`, `VS Code/Copilot`, `Claude`
- Evidence: None recorded
- Known gaps: current deep-reasoning toggle is binary and instruction-only; matched baseline and all-profile behavioral observations have not been run
- Tasks: `T201`, `T202`, `T203`, `T606`

| Surface | State |
| --- | --- |
| `frontend` | `partial` |
| `python_backend` | `partial` |
| `powershell_backend` | `partial` |
| `linux_deployer` | `partial` |
| `windows_deployer` | `partial` |
| `recovery` | `unknown` |
| `help` | `partial` |
| `focused_tests` | `unknown` |
| `package` | `unknown` |
| `live_client` | `unknown` |

### S04 — Repository-bound native MCP

Give agents bounded retrieval and memory tools tied to one explicit repository.

- Classification: `keep_harden`
- Overall state: `partial`
- User control: client adapter selection; scope invariant locked
- Default: native gem-core process
- Scope: one canonical repository per process
- Supported clients: `Antigravity`, `Codex`, `VS Code/Copilot`
- Evidence: None recorded
- Known gaps: VS Code Agent Host portable config drift; VS Code/Copilot loaded behavior unavailable while Copilot extensions are absent
- Tasks: `T103`, `T503`, `T702`, `T707`, `T709`, `T710`

| Surface | State |
| --- | --- |
| `frontend` | `unknown` |
| `python_backend` | `source_only` |
| `powershell_backend` | `source_only` |
| `linux_deployer` | `unknown` |
| `windows_deployer` | `unknown` |
| `recovery` | `unknown` |
| `help` | `unknown` |
| `focused_tests` | `unknown` |
| `package` | `partial` |
| `live_client` | `partial` |

### S05 — Three repository memory tiers

Keep project intent, verified episodes, and history local to the repository.

- Classification: `keep_harden`
- Overall state: `partial`
- User control: enable, retention, review, and retrieval-tier controls
- Default: enabled for explicitly deployed repositories
- Scope: repository
- Supported clients: `all MCP-aware clients`
- Evidence: None recorded
- Known gaps: lifecycle UI; native MCP lifecycle transactions; real repository historical/current retrieval replays remain T606
- Tasks: `T301`, `T303`, `T304`, `T405`, `T708`

| Surface | State |
| --- | --- |
| `frontend` | `partial` |
| `python_backend` | `verified` |
| `powershell_backend` | `partial` |
| `linux_deployer` | `unknown` |
| `windows_deployer` | `unknown` |
| `recovery` | `verified` |
| `help` | `verified` |
| `focused_tests` | `verified` |
| `package` | `verified` |
| `live_client` | `partial` |

### S06 — Three shared workstation tiers

Retain stable system context and workflow-adjacent preferences without leaking repository specifics.

- Classification: `keep_harden`
- Overall state: `partial`
- User control: off, on-demand, or bounded session bootstrap
- Default: on-demand
- Scope: single workstation user
- Supported clients: `all MCP-aware clients`
- Evidence: None recorded
- Known gaps: useful reviewed typed content; automatic user-conditioned relevance fusion remains unavailable pending T606; frontend and native MCP lifecycle transactions
- Tasks: `T302`, `T303`, `T304`, `T405`, `T708`

| Surface | State |
| --- | --- |
| `frontend` | `verified` |
| `python_backend` | `verified` |
| `powershell_backend` | `verified` |
| `linux_deployer` | `verified` |
| `windows_deployer` | `verified` |
| `recovery` | `partial` |
| `help` | `verified` |
| `focused_tests` | `verified` |
| `package` | `verified` |
| `live_client` | `unknown` |

### S07 — Local BM25 retrieval

Return compact evidence with provenance instead of indiscriminate repository injection.

- Classification: `keep_harden`
- Overall state: `partial`
- User control: workflow-profile retrieval mode plus explicit per-query override, evidence breadth, and tier controls
- Default: profile-selected lexical, adaptive, or associative retrieval capped by the native process mode
- Scope: repository plus explicit global query
- Supported clients: `all MCP-aware clients`
- Evidence: None recorded
- Known gaps: controller-only conversational and user-conditioned gold cases are not runtime features; synthetic baseline requires real-task regression in T606; provisional profile thresholds and evidence budgets need empirical calibration; 2026-09-11 live index contains packaged duplicate source; crawler and existing-index eligibility omit release-bundle exclusion (T708).
- Tasks: `T401`, `T402`, `T403`, `T405`, `T708`

| Surface | State |
| --- | --- |
| `frontend` | `partial` |
| `python_backend` | `verified` |
| `powershell_backend` | `verified` |
| `linux_deployer` | `verified` |
| `windows_deployer` | `verified` |
| `recovery` | `unknown` |
| `help` | `verified` |
| `focused_tests` | `verified` |
| `package` | `verified` |
| `live_client` | `partial` |

### S08 — Local evidence packet budget

Let developers bound retrieved evidence bytes and candidate breadth independently of reasoning depth.

- Classification: `keep_harden`
- Overall state: `partial`
- User control: existing Saver to Forensic evidence slider
- Default: 20 percent Balanced evidence packet
- Scope: native retrieval packet
- Supported clients: `all MCP-aware clients`
- Evidence: None recorded
- Known gaps: expanded 4-128 KiB contract still needs runtime consumer parity and real-task benchmark calibration; must not be conflated with exploration depth or relevance utility
- Tasks: `T201`, `T204`, `T405`, `T707`, `T708`

| Surface | State |
| --- | --- |
| `frontend` | `verified` |
| `python_backend` | `verified` |
| `powershell_backend` | `verified` |
| `linux_deployer` | `unknown` |
| `windows_deployer` | `unknown` |
| `recovery` | `unknown` |
| `help` | `verified` |
| `focused_tests` | `verified` |
| `package` | `verified` |
| `live_client` | `unknown` |

### S09 — Runtime and host adapters

Bind the selected repository to the actual client configuration the host consumes.

- Classification: `keep_harden`
- Overall state: `partial`
- User control: preview, apply, reverse per client and repository
- Default: no host mutation without apply
- Scope: selected repository and client profile
- Supported clients: `Antigravity`, `Codex`, `Claude Code`
- Evidence: None recorded
- Known gaps: GUI uses project adapter rather than host binding; dynamic repository switching; managed Cursor adapter; VS Code remains project-binding only; Claude Code hooks need Linux
- Tasks: `T501`, `T503`, `T504`, `T502`, `T707`, `T709`, `T710`

| Surface | State |
| --- | --- |
| `frontend` | `partial` |
| `python_backend` | `verified` |
| `powershell_backend` | `partial` |
| `linux_deployer` | `unknown` |
| `windows_deployer` | `unknown` |
| `recovery` | `verified` |
| `help` | `unknown` |
| `focused_tests` | `unknown` |
| `package` | `unknown` |
| `live_client` | `partial` |

### S10 — IDE and provider settings controls

Expose explicit developer choices for indexing, skills, autocomplete, telemetry, permissions, and related host behavior.

- Classification: `keep_harden`
- Overall state: `contradictory`
- User control: frontend toggles with receipted apply/reverse
- Default: profile-dependent
- Scope: selected IDE profile
- Supported clients: `Antigravity`, `VS Code/Copilot`
- Evidence: None recorded
- Known gaps: live settings contradict source defaults; status does not yet separate configured preference from applied state for every IDE control; Shared saved preferences and per-repository applied/process settings can diverge; exact project preview and running-client reconciliation remain open (T707).
- Tasks: `T204`, `T205`, `T503`, `T707`, `T710`

| Surface | State |
| --- | --- |
| `frontend` | `verified` |
| `python_backend` | `verified` |
| `powershell_backend` | `verified` |
| `linux_deployer` | `unknown` |
| `windows_deployer` | `unknown` |
| `recovery` | `verified` |
| `help` | `unknown` |
| `focused_tests` | `unknown` |
| `package` | `unknown` |
| `live_client` | `contradictory` |

### S11 — AutoShield

Apply approved defaults to newly discovered projects on an explicit schedule.

- Classification: `keep_harden`
- Overall state: `partial`
- User control: opt-in scheduled deployment
- Default: off
- Scope: selected parent and only-new repositories
- Supported clients: `platform service`
- Evidence: None recorded
- Known gaps: actual installed scheduler behavior and visible Linux/Windows acceptance; real Windows task ACL/ownership recovery acceptance; fresh-client saved/applied/running reconciliation
- Tasks: `T108`, `T702`, `T707`, `T709`

| Surface | State |
| --- | --- |
| `frontend` | `partial` |
| `python_backend` | `partial` |
| `powershell_backend` | `partial` |
| `linux_deployer` | `partial` |
| `windows_deployer` | `partial` |
| `recovery` | `unknown` |
| `help` | `unknown` |
| `focused_tests` | `unknown` |
| `package` | `unknown` |
| `live_client` | `unknown` |

### S12 — Panic, undo, repair, and upgrade

Preserve user-owned state while deactivating or reversing only proven AnisGuard-managed behavior.

- Classification: `keep_harden`
- Overall state: `partial`
- User control: distinct preview, deactivate, undo, repair, and upgrade actions
- Default: fail closed on missing or drifted ownership evidence
- Scope: receipt-bound targets
- Supported clients: `all managed clients`
- Evidence: None recorded
- Known gaps: real Windows ownership/ACL and interrupted recovery drills; exact installed-runtime and client restart acceptance; target upgrade acceptance
- Tasks: `T104`, `T704`, `T707`, `T709`, `T710`

| Surface | State |
| --- | --- |
| `frontend` | `partial` |
| `python_backend` | `partial` |
| `powershell_backend` | `partial` |
| `linux_deployer` | `unknown` |
| `windows_deployer` | `unknown` |
| `recovery` | `verified` |
| `help` | `unknown` |
| `focused_tests` | `source_only` |
| `package` | `partial` |
| `live_client` | `unknown` |

### S13 — Tactile canonical frontend

Make advanced agent, memory, retrieval, client, and recovery controls understandable without hiding their true state.

- Classification: `keep_harden`
- Overall state: `partial`
- User control: full advanced controls with scoped teaching and explicit review/apply/status
- Default: complete Advanced surface; Guided preserved as internal preview
- Scope: local loopback application
- Supported clients: `browser`, `desktop wrapper`
- Evidence: None recorded
- Known gaps: workflow spectrum calibration; full accessibility acceptance
- Tasks: `T202`, `T204`, `T305`, `T502`, `T707`, `T710`

| Surface | State |
| --- | --- |
| `frontend` | `verified` |
| `python_backend` | `unknown` |
| `powershell_backend` | `unknown` |
| `linux_deployer` | `unknown` |
| `windows_deployer` | `unknown` |
| `recovery` | `unknown` |
| `help` | `verified` |
| `focused_tests` | `verified` |
| `package` | `unknown` |
| `live_client` | `unknown` |

### S14 — Local context accounting

Measure local corpus, packets, latency, and client-visible evidence without inventing provider billing claims.

- Classification: `keep_harden`
- Overall state: `partial`
- User control: measurement target and reporting mode
- Default: local estimates with zero lower-bound savings
- Scope: selected repository and observed client
- Supported clients: `all`
- Evidence: None recorded
- Known gaps: provider usage remains unavailable for clients or sessions that expose no supported local event log; independently reviewed repeated real-task observations and longitudinal history remain unavailable
- Tasks: `T405`, `T606`, `T706`, `T708`, `T710`

| Surface | State |
| --- | --- |
| `frontend` | `verified` |
| `python_backend` | `verified` |
| `powershell_backend` | `verified` |
| `linux_deployer` | `unknown` |
| `windows_deployer` | `unknown` |
| `recovery` | `unknown` |
| `help` | `verified` |
| `focused_tests` | `verified` |
| `package` | `verified` |
| `live_client` | `partial` |

### S15 — Skills, agents, rules, workflows, and instruction packs

Expose dormant and active developer capabilities through progressive discovery instead of loading everything into every prompt.

- Classification: `keep_harden`
- Overall state: `partial`
- User control: catalogue, bundle, activate, disable, and client compatibility controls
- Default: small repository pack; other material dormant
- Scope: repository, user profile, and selected client
- Supported clients: `Antigravity`, `Codex`, `VS Code/Copilot`, `Claude`, `Cursor`
- Evidence: None recorded
- Known gaps: selection and controlled activation remain T504-T506 work; individual license/redistribution review remains T502; bounded declaration metadata is source-qualified
- Tasks: `T501`, `T502`, `T506`

| Surface | State |
| --- | --- |
| `frontend` | `partial` |
| `python_backend` | `verified` |
| `powershell_backend` | `verified` |
| `linux_deployer` | `unknown` |
| `windows_deployer` | `unknown` |
| `recovery` | `verified` |
| `help` | `verified` |
| `focused_tests` | `verified` |
| `package` | `verified` |
| `live_client` | `partial` |

### R01 — HeLa associative retrieval and lifecycle

Use transparent co-activation and spreading retrieval to recover related evidence without copying raw chats into a new memory tier.

- Classification: `restore_rebuild`
- Overall state: `partial`
- User control: off, read-only, learn; lexical, adaptive, associative
- Default: learn process mode with adaptive use chosen by workflow profile
- Scope: repository-generated auxiliary state
- Supported clients: `all native MCP clients`
- Evidence: None recorded
- Known gaps: current graph usefulness requires real-task and longitudinal acceptance in T606; automatic semantic reflection remains unavailable
- Tasks: `T401`, `T404`, `T405`, `T708`

| Surface | State |
| --- | --- |
| `frontend` | `verified` |
| `python_backend` | `verified` |
| `powershell_backend` | `partial` |
| `linux_deployer` | `verified` |
| `windows_deployer` | `verified` |
| `recovery` | `unknown` |
| `help` | `verified` |
| `focused_tests` | `verified` |
| `package` | `verified` |
| `live_client` | `partial` |

### R02 — Query decomposition and gap planning

Preserve exploratory breadth by splitting difficult questions and retrieving specifically for unresolved information.

- Classification: `restore_rebuild`
- Overall state: `partial`
- User control: workflow profile plus advanced branch and gap-cycle limits
- Default: balanced conditional decomposition
- Scope: current request and exact-repository retrieval packet
- Supported clients: `native MCP clients`, `Python reference gateway`
- Evidence: None recorded
- Known gaps: no host-side ellipsis or conversational-reference resolver; no native semantic-sufficiency inference or stateful cross-call sequencer; concise-versus-research and user-conditioned cases remain controller-contract-only; real-task calibration remains T606; query-branch and gap-cycle limits remain provisional
- Tasks: `T402`, `T403`, `T405`, `T708`

| Surface | State |
| --- | --- |
| `frontend` | `partial` |
| `python_backend` | `verified` |
| `powershell_backend` | `not_applicable` |
| `linux_deployer` | `verified` |
| `windows_deployer` | `verified` |
| `recovery` | `verified` |
| `help` | `verified` |
| `focused_tests` | `verified` |
| `package` | `verified` |
| `live_client` | `partial` |

### R03 — Visual Work Tree

Give developers a bounded visual map of real project structure and status.

- Classification: `restore_rebuild`
- Overall state: `partial`
- User control: read-only map filters and explicit refresh
- Default: off until opened
- Scope: selected repository
- Supported clients: `AnisGuard frontend`
- Evidence: None recorded
- Known gaps: PowerShell fallback implements bounded traversal and source slices. Its Source Library graph links and dossiers require Python. Native Windows runtime proof remains open.; Fresh release-archive smoke and packaged desktop acceptance remain untested
- Tasks: `T507`, `T609`

| Surface | State |
| --- | --- |
| `frontend` | `verified` |
| `python_backend` | `verified` |
| `powershell_backend` | `partial` |
| `linux_deployer` | `unknown` |
| `windows_deployer` | `unknown` |
| `recovery` | `verified` |
| `help` | `verified` |
| `focused_tests` | `verified` |
| `package` | `partial` |
| `live_client` | `partial` |

### R04 — Explicit client and terminal launcher

Open a selected repository in an installed client or transparent terminal workflow.

- Classification: `restore_rebuild`
- Overall state: `partial`
- User control: preview exact command and launch
- Default: no automatic launch or installation
- Scope: selected repository and installed client
- Supported clients: `Antigravity`, `Codex`, `VS Code`, `terminal`
- Evidence: None recorded
- Known gaps: target-Windows runtime, broader supported-client coverage, and fresh release archives remain untested
- Tasks: `T507`, `T609`, `T709`

| Surface | State |
| --- | --- |
| `frontend` | `verified` |
| `python_backend` | `verified` |
| `powershell_backend` | `partial` |
| `linux_deployer` | `unknown` |
| `windows_deployer` | `unknown` |
| `recovery` | `verified` |
| `help` | `verified` |
| `focused_tests` | `verified` |
| `package` | `partial` |
| `live_client` | `partial` |

### R05 — Simple and Lite view

Offer a concise low-complexity experience over the same safe engine rather than a divergent edition.

- Classification: `restore_rebuild`
- Overall state: `partial`
- User control: guided/simple view toggle and workflow-depth preset
- Default: complete Advanced surface; Guided preserved as internal preview
- Scope: frontend presentation
- Supported clients: `AnisGuard frontend`
- Evidence: None recorded
- Known gaps: target-Windows rendered runtime and fresh release archives remain untested
- Tasks: `T202`, `T507`, `T609`

| Surface | State |
| --- | --- |
| `frontend` | `verified` |
| `python_backend` | `verified` |
| `powershell_backend` | `partial` |
| `linux_deployer` | `unknown` |
| `windows_deployer` | `unknown` |
| `recovery` | `verified` |
| `help` | `verified` |
| `focused_tests` | `verified` |
| `package` | `partial` |
| `live_client` | `partial` |

### R06 — Standalone operator entrypoints

Keep zero-Python and one-command accessibility without duplicating product logic.

- Classification: `restore_rebuild`
- Overall state: `partial`
- User control: explicit operator commands
- Default: canonical launch scripts
- Scope: local machine
- Supported clients: `Linux`, `Windows`
- Evidence: None recorded
- Known gaps: standalone optimizer decision; single verified developer command
- Tasks: `T607`, `T704`, `T709`

| Surface | State |
| --- | --- |
| `frontend` | `unknown` |
| `python_backend` | `unknown` |
| `powershell_backend` | `unknown` |
| `linux_deployer` | `partial` |
| `windows_deployer` | `partial` |
| `recovery` | `unknown` |
| `help` | `unknown` |
| `focused_tests` | `unknown` |
| `package` | `partial` |
| `live_client` | `unknown` |

### R07 — Context and capability health monitor

Report active client profiles, discovery, memory, retrieval, and drift without silently rewriting them.

- Classification: `restore_rebuild`
- Overall state: `partial`
- User control: report-only by default; receipted enforcement separately enabled
- Default: report-only
- Scope: selected clients and repositories
- Supported clients: `all managed clients`
- Evidence: None recorded
- Known gaps: PowerShell fallback still reports conversation sampling and local corpus/retrieval accounting explicitly unavailable; provider usage remains unavailable where installed clients expose no supported exact-workspace event log; target-Windows runtime and fresh release archives remain untested
- Tasks: `T205`, `T503`, `T507`, `T606`, `T609`, `T706`

| Surface | State |
| --- | --- |
| `frontend` | `verified` |
| `python_backend` | `verified` |
| `powershell_backend` | `partial` |
| `linux_deployer` | `unknown` |
| `windows_deployer` | `unknown` |
| `recovery` | `verified` |
| `help` | `verified` |
| `focused_tests` | `verified` |
| `package` | `partial` |
| `live_client` | `partial` |

### R08 — Meaningful memory maintenance

Reduce active retrieval noise through review, supersession, archive, and reversible compaction rather than deletion.

- Classification: `restore_rebuild`
- Overall state: `partial`
- User control: preview, approve, reject, reverse, retention policy
- Default: no automatic durable promotion or purge
- Scope: repository and separately reviewed global memory
- Supported clients: `cross-platform Python CLI`, `AnisGuard frontend`, `native MCP clients`
- Evidence: None recorded
- Known gaps: regular maintenance scheduling; real-task semantic usefulness evaluation; native Windows-host inspection acceptance
- Tasks: `T304`, `T404`, `T608`

| Surface | State |
| --- | --- |
| `frontend` | `verified` |
| `python_backend` | `verified` |
| `powershell_backend` | `partial` |
| `linux_deployer` | `unknown` |
| `windows_deployer` | `unknown` |
| `recovery` | `verified` |
| `help` | `verified` |
| `focused_tests` | `verified` |
| `package` | `verified` |
| `live_client` | `partial` |

### R09 — One-command full verification

Run deterministic professional checks without publishing or changing external state.

- Classification: `restore_rebuild`
- Overall state: `verified`
- User control: developer command and frontend status
- Default: manual
- Scope: repository
- Supported clients: `developer tooling`
- Evidence: None recorded
- Known gaps: hosted GitHub Actions execution remains unobserved; target-Windows installation and fresh-client behavior remain separate acceptance gates
- Tasks: `T601`, `T604`, `T605`, `T607`

| Surface | State |
| --- | --- |
| `frontend` | `unknown` |
| `python_backend` | `verified` |
| `powershell_backend` | `verified` |
| `linux_deployer` | `unknown` |
| `windows_deployer` | `unknown` |
| `recovery` | `unknown` |
| `help` | `unknown` |
| `focused_tests` | `verified` |
| `package` | `verified` |
| `live_client` | `unknown` |

### R10 — Container and server-only distributions

Preserve alternate deployment concepts until a concrete user and threat model justify them.

- Classification: `restore_rebuild`
- Overall state: `unavailable`
- User control: separate distribution selection
- Default: not shipped
- Scope: future package
- Supported clients: `future`
- Evidence: None recorded
- Known gaps: threat model; current runtime port; ownership and acceptance
- Tasks: `T804`

| Surface | State |
| --- | --- |
| `frontend` | `unknown` |
| `python_backend` | `unknown` |
| `powershell_backend` | `unknown` |
| `linux_deployer` | `unknown` |
| `windows_deployer` | `unknown` |
| `recovery` | `unknown` |
| `help` | `unknown` |
| `focused_tests` | `unknown` |
| `package` | `unavailable` |
| `live_client` | `unknown` |

### R11 — Product construction story and research map

Explain why AnisGuard exists, what inspired it, what is implemented, and what remains experimental.

- Classification: `restore_rebuild`
- Overall state: `verified`
- User control: Help and research views
- Default: primary citations with implementation labels
- Scope: documentation and frontend Help
- Supported clients: `all users`
- Evidence: None recorded
- Known gaps: None recorded
- Tasks: `T105`, `T106`, `T703`

| Surface | State |
| --- | --- |
| `frontend` | `verified` |
| `python_backend` | `unknown` |
| `powershell_backend` | `unknown` |
| `linux_deployer` | `unknown` |
| `windows_deployer` | `unknown` |
| `recovery` | `unknown` |
| `help` | `verified` |
| `focused_tests` | `verified` |
| `package` | `source_only` |
| `live_client` | `unknown` |

### R12 — Prompt and action sovereignty

Give developers supported control over permissions, loop budgets, context overhead, and owner-controlled request routes.

- Classification: `restore_rebuild`
- Overall state: `partial`
- User control: separate permission, loop, workflow, and measurement controls
- Default: owner review for consequential actions
- Scope: supported client surfaces
- Supported clients: `Antigravity`, `Codex`, `VS Code/Copilot`
- Evidence: None recorded
- Known gaps: 12-step loop cap suppresses exploration; hook behavior unaccepted in fresh Antigravity 2.12.0 client; no prompt fingerprint dashboard
- Tasks: `T201`, `T203`, `T503`, `T606`

| Surface | State |
| --- | --- |
| `frontend` | `partial` |
| `python_backend` | `partial` |
| `powershell_backend` | `partial` |
| `linux_deployer` | `unknown` |
| `windows_deployer` | `unknown` |
| `recovery` | `verified` |
| `help` | `partial` |
| `focused_tests` | `unknown` |
| `package` | `unknown` |
| `live_client` | `unknown` |

### N01 — Canonical capability and task ledger

Prevent capability, version, status, TODO, and documentation claims from drifting across generations.

- Classification: `new_foundation`
- Overall state: `partial`
- User control: developer-maintained JSON with generated read views
- Default: generated documentation must match ledger
- Scope: entire product
- Supported clients: `developers`, `CI`, `frontend`, `packaging`
- Evidence: None recorded
- Known gaps: existing narrative docs not migrated; Full owner-facing capability navigation and status view is not generated from all 42 capability records.
- Tasks: `T001`, `T002`, `T101`, `T102`

| Surface | State |
| --- | --- |
| `frontend` | `unknown` |
| `python_backend` | `unknown` |
| `powershell_backend` | `unknown` |
| `linux_deployer` | `unknown` |
| `windows_deployer` | `unknown` |
| `recovery` | `unknown` |
| `help` | `partial` |
| `focused_tests` | `source_only` |
| `package` | `unknown` |
| `live_client` | `unknown` |

### N02 — Developer-selectable workflow-depth spectrum

Offer both extreme concision and deep exploratory work through one visible profile with advanced overrides.

- Classification: `new_foundation`
- Overall state: `partial`
- User control: 0-100 workflow-depth slider plus named presets and advanced overrides
- Default: provisional Balanced value 50 pending versioned T606 calibration
- Scope: retrieval preference, working-state targets, reflection, answer detail, and non-terminating PostInvocation checkpoint cadence
- Supported clients: `all supported agents`
- Evidence: None recorded
- Known gaps: numeric exploration targets are provider-neutral instructions rather than an enforceable universal agent API; Python reference retrieval remains lexical rather than associative orchestration; independently reviewed repeated baseline and all-five-profile runs remain open in T606
- Tasks: `T201`, `T202`, `T203`, `T204`, `T606`, `T707`, `T708`

| Surface | State |
| --- | --- |
| `frontend` | `partial` |
| `python_backend` | `partial` |
| `powershell_backend` | `partial` |
| `linux_deployer` | `partial` |
| `windows_deployer` | `partial` |
| `recovery` | `verified` |
| `help` | `partial` |
| `focused_tests` | `partial` |
| `package` | `partial` |
| `live_client` | `partial` |

### N03 — Crash-resilient working task frontier

Preserve the current goal, questions, hypotheses, evidence gaps, contradictions, pending choices, and next actions without promoting them prematurely to durable memory.

- Classification: `new_foundation`
- Overall state: `partial`
- User control: canonical Python-backed frontend for inspect, safe JSON edit, explicit expire, clear, reverse, and reviewed checkpoint proposal; conversation candidates remain a separate explicit transaction
- Default: no file until explicitly applied; then bounded to seven days by default and reported expired without automatic mutation
- Scope: one repository and goal/session
- Supported clients: `browser and desktop wrapper on the Python backend`, `Python-capable local callers`
- Evidence: None recorded
- Known gaps: no native working-set MCP transaction tools; PowerShell fallback reports the T305 transaction consumer unavailable; no automatic restart bootstrap; no automatic checkpoint invocation; no workflow-profile capacity binding
- Tasks: `T301`, `T303`, `T305`, `T403`, `T606`, `T708`

| Surface | State |
| --- | --- |
| `frontend` | `verified` |
| `python_backend` | `verified` |
| `powershell_backend` | `unavailable` |
| `linux_deployer` | `unknown` |
| `windows_deployer` | `unknown` |
| `recovery` | `verified` |
| `help` | `verified` |
| `focused_tests` | `verified` |
| `package` | `verified` |
| `live_client` | `unknown` |

### N04 — OG capability catalogue and selective Context Manager

Show active, dormant, historical, third-party, and incompatible skills, agents, rules, hooks, plugins, and MCP servers without loading or copying them blindly.

- Classification: `new_foundation`
- Overall state: `partial`
- User control: inventory and filter now; later preview, activate, return, repair, and reverse
- Default: metadata-only inventory
- Scope: selected repository, user roots, preserved archives, and client
- Supported clients: `Antigravity`, `Codex`, `VS Code/Copilot`, `Claude`, `Cursor`
- Evidence: None recorded
- Known gaps: Python selective activation/repair/reverse (T502, T504, T506) currently targets antigravity and codex skill/rule/plugin items; gemini, claude, hook, and mcp_server activation adapters remain planned; PowerShell/native selective activation parity remains unavailable
- Tasks: `T501`, `T502`, `T504`, `T506`

| Surface | State |
| --- | --- |
| `frontend` | `verified` |
| `python_backend` | `verified` |
| `powershell_backend` | `verified` |
| `linux_deployer` | `unknown` |
| `windows_deployer` | `unknown` |
| `recovery` | `verified` |
| `help` | `verified` |
| `focused_tests` | `verified` |
| `package` | `verified` |
| `live_client` | `unknown` |

### N05 — Continuous quality and dogfood evidence

Keep the growing codebase linted, comprehensible, regression-tested, and measured against real developer workflows.

- Classification: `new_foundation`
- Overall state: `partial`
- User control: fast, full, scheduled, and release validation levels
- Default: fast local checks; weekly full checks
- Scope: repository and supported client acceptance
- Supported clients: `developers`, `CI`
- Evidence: None recorded
- Known gaps: 12 inherited complexity hotspots remain explicitly baselined within their recorded ceilings; weekly workflow is source-configured and its local equivalent passed, but no hosted GitHub Actions run has been observed; T606 has no accepted causal task-success benefit and remains paused pending a conversation-only design; T608 bounded one-shot report and schedule health source delivered; actual reviewed schedule/history/Windows acceptance remains
- Tasks: `T601`, `T602`, `T603`, `T604`, `T605`, `T606`, `T607`, `T608`, `T710`

| Surface | State |
| --- | --- |
| `frontend` | `unknown` |
| `python_backend` | `unknown` |
| `powershell_backend` | `unknown` |
| `linux_deployer` | `unknown` |
| `windows_deployer` | `unknown` |
| `recovery` | `unknown` |
| `help` | `unknown` |
| `focused_tests` | `verified` |
| `package` | `verified` |
| `live_client` | `unknown` |

### N06 — Canonical per-agent launch manifest and temporary frontier

Give each delegated agent an explicit host-supported fork-context argument, exact repository scope, task contract, context-cost preview, and temporary working frontier without silently promoting launch state into memory.

- Classification: `new_foundation`
- Overall state: `partial`
- User control: agent identity, task, host-supported none/recent/all fork context, bounded recent count when supported, exact-preview-bound all-context approval, and temporary frontier fields
- Default: fork_turns explicitly none; preview-only manifest; no spawn interception
- Scope: one canonical repository and one delegated agent
- Supported clients: `Codex`, `other manifest-aware agent callers`
- Evidence: None recorded
- Known gaps: Codex exposes no AnisGuard spawn-interception hook; host transcript bytes and provider tokens are unavailable to the local preview; observed fork-mode support is a dated session snapshot that requires a canonical update after host tooling changes; fresh-client launch behavior not accepted
- Tasks: `T206`, `T708`

| Surface | State |
| --- | --- |
| `frontend` | `partial` |
| `python_backend` | `partial` |
| `powershell_backend` | `partial` |
| `linux_deployer` | `partial` |
| `windows_deployer` | `partial` |
| `recovery` | `partial` |
| `help` | `partial` |
| `focused_tests` | `partial` |
| `package` | `partial` |
| `live_client` | `unknown` |

### X01 — Nuclear whole-workstation deployment

Historical broad mutation surface retained only as a recovery warning.

- Classification: `keep_retired`
- Overall state: `unavailable`
- User control: not offered
- Default: retired
- Scope: historical
- Supported clients: None recorded
- Evidence: None recorded
- Known gaps: None recorded
- Tasks: None recorded

| Surface | State |
| --- | --- |
| `frontend` | `unknown` |
| `python_backend` | `unknown` |
| `powershell_backend` | `unknown` |
| `linux_deployer` | `unknown` |
| `windows_deployer` | `unknown` |
| `recovery` | `source_only` |
| `help` | `unknown` |
| `focused_tests` | `unknown` |
| `package` | `unknown` |
| `live_client` | `unknown` |

### X02 — Lite whole-file overwrites

Historical implementation retained only to recover the simple-mode concept safely.

- Classification: `keep_retired`
- Overall state: `unavailable`
- User control: replaced by R05
- Default: retired
- Scope: historical
- Supported clients: None recorded
- Evidence: None recorded
- Known gaps: None recorded
- Tasks: `T507`

| Surface | State |
| --- | --- |
| `frontend` | `unknown` |
| `python_backend` | `unknown` |
| `powershell_backend` | `unknown` |
| `linux_deployer` | `unknown` |
| `windows_deployer` | `unknown` |
| `recovery` | `source_only` |
| `help` | `unknown` |
| `focused_tests` | `unknown` |
| `package` | `unknown` |
| `live_client` | `unknown` |

### X03 — Implicit global monitor rewrites

Historical automatic mutation behavior retained only as a warning.

- Classification: `keep_retired`
- Overall state: `unavailable`
- User control: replaced by report-only R07
- Default: retired
- Scope: historical
- Supported clients: None recorded
- Evidence: None recorded
- Known gaps: None recorded
- Tasks: `T507`

| Surface | State |
| --- | --- |
| `frontend` | `unknown` |
| `python_backend` | `unknown` |
| `powershell_backend` | `unknown` |
| `linux_deployer` | `unknown` |
| `windows_deployer` | `unknown` |
| `recovery` | `source_only` |
| `help` | `unknown` |
| `focused_tests` | `unknown` |
| `package` | `unknown` |
| `live_client` | `unknown` |

### X04 — Destructive memory truncation

Historical deletion-based maintenance retained only as a warning.

- Classification: `keep_retired`
- Overall state: `unavailable`
- User control: replaced by R08
- Default: retired
- Scope: historical
- Supported clients: None recorded
- Evidence: None recorded
- Known gaps: None recorded
- Tasks: None recorded

| Surface | State |
| --- | --- |
| `frontend` | `unknown` |
| `python_backend` | `unknown` |
| `powershell_backend` | `unknown` |
| `linux_deployer` | `unknown` |
| `windows_deployer` | `unknown` |
| `recovery` | `source_only` |
| `help` | `unknown` |
| `focused_tests` | `unknown` |
| `package` | `unknown` |
| `live_client` | `unknown` |

### X05 — Unconditional plugin migration

Historical bulk move retained only as a warning and source of the selective Context Manager idea.

- Classification: `keep_retired`
- Overall state: `unavailable`
- User control: replaced by N04
- Default: retired
- Scope: historical
- Supported clients: None recorded
- Evidence: None recorded
- Known gaps: None recorded
- Tasks: None recorded

| Surface | State |
| --- | --- |
| `frontend` | `unknown` |
| `python_backend` | `unknown` |
| `powershell_backend` | `unknown` |
| `linux_deployer` | `unknown` |
| `windows_deployer` | `unknown` |
| `recovery` | `source_only` |
| `help` | `unknown` |
| `focused_tests` | `unknown` |
| `package` | `unknown` |
| `live_client` | `unknown` |

### X06 — Live ArXiv radar

Historical live-search UI retained only as research provenance.

- Classification: `keep_retired`
- Overall state: `unavailable`
- User control: replaced by curated R11 research map
- Default: retired
- Scope: historical
- Supported clients: None recorded
- Evidence: None recorded
- Known gaps: None recorded
- Tasks: `T703`

| Surface | State |
| --- | --- |
| `frontend` | `unknown` |
| `python_backend` | `unknown` |
| `powershell_backend` | `unknown` |
| `linux_deployer` | `unknown` |
| `windows_deployer` | `unknown` |
| `recovery` | `source_only` |
| `help` | `verified` |
| `focused_tests` | `verified` |
| `package` | `source_only` |
| `live_client` | `unknown` |

### X07 — Repository identity copied globally

Historical contamination pattern retained only as a warning.

- Classification: `keep_retired`
- Overall state: `unavailable`
- User control: not offered
- Default: forbidden
- Scope: historical
- Supported clients: None recorded
- Evidence: None recorded
- Known gaps: None recorded
- Tasks: `T506`

| Surface | State |
| --- | --- |
| `frontend` | `unknown` |
| `python_backend` | `unknown` |
| `powershell_backend` | `unknown` |
| `linux_deployer` | `unknown` |
| `windows_deployer` | `unknown` |
| `recovery` | `source_only` |
| `help` | `unknown` |
| `focused_tests` | `unknown` |
| `package` | `unknown` |
| `live_client` | `unknown` |

### X08 — Universal token-saving and infinite-recall claims

Historical marketing claims retained only as warnings and measurable research targets.

- Classification: `keep_retired`
- Overall state: `unavailable`
- User control: not offered
- Default: forbidden
- Scope: historical
- Supported clients: None recorded
- Evidence: None recorded
- Known gaps: None recorded
- Tasks: `T606`

| Surface | State |
| --- | --- |
| `frontend` | `unknown` |
| `python_backend` | `unknown` |
| `powershell_backend` | `unknown` |
| `linux_deployer` | `unknown` |
| `windows_deployer` | `unknown` |
| `recovery` | `source_only` |
| `help` | `unknown` |
| `focused_tests` | `unknown` |
| `package` | `unknown` |
| `live_client` | `unknown` |

### N07 — Scoped cooperating-client liaison exchange

Coordinate owner-started Codex and Antigravity work through concise repository-scoped task briefs, cooperative disjoint file claims, evidence pointers and distinct reported versus caller-reviewed results.

- Classification: `new_foundation`
- Overall state: `partial`
- User control: explicit owner-started expiring session; inspect, preview, exact acknowledgement apply and drift-bound receipt reverse through local MCP; HTTP status is read-only
- Default: inactive; no daemon, model call, automatic memory promotion, host polling or IDE wake-up
- Scope: one exact canonical repository and expiring caller-attested liaison session
- Supported clients: `Codex through a freshly loaded local MCP binding`, `Antigravity through a freshly loaded custom MCP binding`, `Python-capable local callers`, `Explicit local Codex App Server CLI on current Linux; one bounded text turn qualified`
- Evidence: None recorded
- Known gaps: One current Codex/Antigravity read-only liaison exchange is accepted; unattended worker orchestration and broader repeated-client/whole-task acceptance remain unverified; PowerShell zero-Python HTTP fallback is explicitly unavailable; Python/native Windows execution remains a real-target gate; cooperative claims do not intercept arbitrary shell writes or authenticate caller labels; host idle polling and automatic wake-up are not implemented; bounded historical state is preserved at capacity; no automatic archive or deletion; Current Linux local turns, exact Antigravity-origin marker, active cancellation/lost-terminal recovery and reusable adapter coordinator crash at terminal delivery are qualified; arbitrary mid-turn process loss, attempted-write enforcement, reusable Antigravity-client invocation, Windows, owner installation and paired remote machines remain unqualified
- Tasks: `T708`, `T710`, `T711`

| Surface | State |
| --- | --- |
| `frontend` | `verified` |
| `python_backend` | `verified` |
| `powershell_backend` | `unavailable` |
| `linux_deployer` | `partial` |
| `windows_deployer` | `partial` |
| `recovery` | `verified` |
| `help` | `source_only` |
| `focused_tests` | `verified` |
| `package` | `partial` |
| `live_client` | `verified` |

## Research basis

- [Agent-Native Immune System: Architecture, Taxonomy, and Engineering](https://arxiv.org/abs/2606.28270) — Layered runtime protection, isolation and explicit defense boundaries; AnisGuard implements selected local non-parametric controls, not the complete paper architecture.
- [HeLa-Mem: Hebbian Learning and Associative Memory for LLM Agents](https://arxiv.org/abs/2604.16839) — Transparent episodic associations, reflective consolidation, and spreading retrieval; AnisGuard must distinguish its partial local adaptation from the full paper.
- [Query, Decompose, Compress: Structured Query Expansion for Efficient Multi-Hop Retrieval](https://arxiv.org/abs/2603.21024) — Structured query decomposition and query-aware evidence compression for difficult tasks.
- [Only Ask What You Don’t Know: Grounded Delta Planning for Efficient Multi-step RAG](https://arxiv.org/abs/2606.22681) — Preliminary retrieval followed by planning only for missing information.
- [Agentic Context Engineering: Evolving Contexts for Self-Improving Language Models](https://arxiv.org/abs/2510.04618) — Generation, reflection, and curation of evolving playbooks while resisting context collapse.
- [PAACE: A Plan-Aware Automated Agent Context Engineering Framework](https://arxiv.org/abs/2512.16970) — Plan-aware relevance and compression rather than generic summarization.
- [Memory in the Age of AI Agents](https://arxiv.org/abs/2512.13564) — Separates factual, experiential, and working-memory functions; supports a non-tier working set.
- [Adaptive Test-Time Compute Allocation for Reasoning LLMs via Constrained Policy Optimization](https://arxiv.org/abs/2604.14853) — Supports task-dependent compute budgets instead of a universal inference budget.
- [Lost in the Middle: How Language Models Use Long Contexts](https://arxiv.org/abs/2307.03172) — Shows that merely maximizing context length is insufficient; retrieval and evidence placement need evaluation.
- [Adaptive-RAG: Learning to Adapt Retrieval-Augmented Large Language Models through Question Complexity](https://arxiv.org/abs/2403.14403) — Supports selecting retrieval effort from task complexity rather than applying one fixed strategy to every turn; AnisGuard does not claim its classifier or model.
- [Self-RAG: Learning to Retrieve, Generate, and Critique through Self-Reflection](https://arxiv.org/abs/2310.11511) — Supports retrieval and evidence-quality decisions as conditional actions; AnisGuard does not implement the paper's trained model or reflection tokens.
- [HippoRAG: Neurobiologically Inspired Long-Term Memory for Large Language Models](https://arxiv.org/abs/2405.14831) — Supports graph relationships and multi-hop evidence as complements to lexical similarity; AnisGuard's bounded HeLa graph is a distinct implementation.
- [LongMemEval: Benchmarking Chat Assistants on Long-Term Interactive Memory](https://arxiv.org/abs/2410.10813) — Motivates temporal update, multi-session, abstention, retrieval, and reading tests for conversational memory; AnisGuard's T405 set is synthetic and does not import this benchmark.
- [Personalize Before Retrieve: LLM-based Personalized Query Expansion for User-Centric Retrieval](https://arxiv.org/abs/2510.08935) — Supports resolving user-specific expression and corpus structure before retrieval while reinforcing the need for explicit provenance and privacy boundaries.
- [Learning User-Aware Recall: Personalized Retrieval in Long-Term Conversational Memory](https://arxiv.org/abs/2607.00017) — Supports a reviewed user-context prior in ranking rather than query similarity alone; AnisGuard does not infer or train a hidden user profile.
- [Personalized Deep Research: A User-Centric Framework, Dataset, and Hybrid Evaluation for Knowledge Discovery](https://arxiv.org/abs/2605.10530) — Motivates adapting research breadth, depth, and stopping to user context; AnisGuard limits this to explicit reviewed context and a bounded profile envelope.
- [Generative Agents: Interactive Simulacra of Human Behavior](https://arxiv.org/abs/2304.03442) — Provides an influential retrieval-recency-importance-reflection pattern while also marking a boundary: AnisGuard is developer tooling, not personality simulation.
- [Visual Studio Code Agent Customization](https://code.visualstudio.com/docs/copilot/concepts/customization) — Distinguishes instructions, skills, agents, MCP, hooks, and prompts and supports layered, task-appropriate customization.
- [Use Agent Skills in VS Code](https://code.visualstudio.com/docs/agent-customization/agent-skills) — Confirms progressive skill loading and shared repository/user skill roots.
- [Google Antigravity Changelog](https://antigravity.google/changelog/) — Tracks changing client customization, rule, skill, agent, permission, MCP, and hook surfaces that require capability probes.
