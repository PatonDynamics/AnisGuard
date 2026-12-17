# T507 bounded restoration designs

Status: design complete; implementation not started

Repository: `<WORKSPACE_ROOT>`

Ledger task: `T507`

Reviewed: 2026-09-07 UTC

## Purpose and authority

This dossier accounts for four useful product ideas that were removed without
an individual owner decision: the Visual Work Tree, explicit client/terminal
launcher, Simple/Lite view, and context/capability health monitor. It preserves
their purpose without restoring old bytes or reviving unsafe behavior.

`capability_ledger.json` remains authoritative for capability and task state.
This document is the reviewable design evidence referenced by R03, R04, R05,
R07, and T507. Every implementation recommendation below remains a separate
owner decision. None of the proposed routes, controls, or product behavior
exists merely because it is described here.

The designs preserve the current product finish line: open AnisGuard, choose
one repository, understand the recommended workflow, confirm that relevant
conversation continuity is active, and start a supported client without
retelling the project history.

## Evidence method

The review used only bounded, read-only evidence:

- historical Git tree `f690a12` for the former executable surfaces;
- `docs/PRODUCT_RECOVERY_LEDGER_2026-08-01.md` and
  `docs/ANISGUARD_SOVEREIGN_RESTORATION_LEDGER_2026-08-15.md` through the
  evidence pointers recorded in the capability ledger;
- current routes and consumers in `server.py`, `server.ps1`, `ui/`,
  `client_capability.py`, `client_capability_contract.json`,
  `runtime_resolver.py`, `plugin_context.py`, `context_estimator.py`, and
  `working_set.py`;
- sealed T702.1 client evidence in
  `.codex/recovery/20260906T075951Z-t702-continuity-recency-fix/RECEIPT.md`;
- a source-level comparison with
  [`sbolten/agy-memory-engine`](https://github.com/sbolten/agy-memory-engine)
  at main commit `fa3d0dd` and release `v2.1.0`, observed 2026-09-06 UTC.

No competitor code was copied, installed, imported, or executed.

## Shared design invariants

All four designs use the canonical frontend and existing safe engine. They do
not create Lite, Community, monitor, launcher, or dashboard product forks.

- One exact canonical repository is selected before a consumer runs.
- Read-only opening or refresh performs no deploy, configuration, memory,
  scheduler, hook, package, or client mutation.
- Repository traversal is bounded by depth, entry count, byte allowance, and
  wall time; symlinks are reported and never followed.
- Values are rendered as text, not trusted HTML.
- Configured, disk-written, build/package, process-observed,
  protocol-responsive, client-loaded, behavior-accepted, and restart-persistent
  evidence remain separate.
- Local bytes and estimated tokens remain separate from provider-reported usage
  and billing.
- Missing platform or client support is shown as unavailable, never simulated.
- A write-capable follow-up requires its own exact preview, owner confirmation,
  pending receipt, atomic apply, verification, drift-safe reverse, tests, and
  package/client acceptance.
- Original conversations, repository memory, shared global memory, the HeLa
  graph, and the auxiliary working frontier are not changed by these surfaces.

## R03 — Visual Work Tree

### Evidence row

| Field | State | Evidence or decision |
| --- | --- | --- |
| Former purpose | `verified` | Give the developer an expandable view of repository files. `git:f690a12:Visual-Work-Tree.py:7-27,127-161`. |
| Former behavior | `verified` | Recursively walked `.` with `os.walk`, excluded six names, generated `work_tree.html`, and labelled the result an “Interactive Dependency & Architecture Map”. `git:f690a12:Visual-Work-Tree.py:5-27,111-116,166-173`. |
| Current state | `unavailable` | R03 has no current frontend or backend equivalent. `/api/scan` detects bounded project roots but does not return a repository file map. |
| Current reusable consumers | `partial` | `server.py:detect_projects` supplies bounded-walk patterns; `plugin_context.py` supplies symlink, path-kind, child-count, and traversal-depth patterns; the canonical UI already maintains one selected repository. |
| Retained purpose | `verified` | A secondary, read-only project map helps users understand what AnisGuard sees and where active work or capability evidence lives. |
| Rejected mechanics | `decided` | Do not restore unbounded traversal, the small hard-coded exclusion list, fixed `work_tree.html` writes, or the false dependency/architecture-graph label. Do not read file bodies merely to draw the map. |
| Recommendation | `owner_review_required` | Implement a bounded Project Map drawer inside the canonical T609 desktop surface; do not restore a standalone generator. |
| Implementation state | `unavailable` | No route, control, package change, or live-client behavior is implemented by T507. |

### Proposed consumer contract

The future Python backend may expose one read-only repository-map consumer by
extending the existing bounded scan family, rather than creating a daemon or
index service. Its input is one selected canonical repository and optional
filters. Its transient response contains:

- relative path, entry kind, depth, and parent identifier;
- bounded Git state when available: tracked change, untracked, ignored, or
  unknown;
- AnisGuard-owned surface labels derived from existing current contracts;
- explicit `truncated`, `scanned_entries`, `maximum_entries`, `maximum_depth`,
  `elapsed_ms`, and exclusion-policy provenance;
- symlink and special-file entries as skipped metadata only.

The response must not claim imports, dependencies, architecture, ownership, or
semantic importance unless a separate current parser or contract supplies that
evidence. It writes no HTML or cache. The PowerShell fallback must either
produce the same bounded response or visibly report the map as unavailable.

### Proposed UI contract

- Label: **Project Map**, not Dependency Graph.
- Default: closed and unloaded.
- Entry point: the selected-repository summary in the advanced view.
- Controls: explicit Refresh; name/type/state filters; expand/collapse; show
  ignored/skipped metadata.
- Visible boundaries: exact scope, last refresh, scan limits, truncation,
  symlink refusal, backend/platform state, and “file contents not read”.
- No edit, delete, reveal-in-external-app, deployment, or cleanup action.

### Implementation evidence required

- Deterministic unit tests for depth, entry, time, ignored-path, symlink,
  special-file, permission, large-directory, Git-absent, and truncation cases.
- Python/PowerShell parity or an explicit unavailable fallback state.
- Rendered browser tests for keyboard expansion, filters, truncation, escaping,
  narrow screens, and unchanged selected scope.
- Package inclusion and fresh desktop acceptance, with repository state and
  memory hashes unchanged.

Stop after the reviewable design. Do not add the route or UI under T507.

## R04 — Explicit client and terminal launcher

### Evidence row

| Field | State | Evidence or decision |
| --- | --- | --- |
| Former purpose | `verified` | Open a chosen directory in an Antigravity CLI terminal. `git:f690a12:Install-Agy-Terminal.sh:3-11`. |
| Former behavior | `verified` | Selected `gnome-terminal` or `xterm`, interpolated the target into a shell string, and ran `agy --help`; it did not prove AnisGuard was loaded or behavior-accepted. |
| Current state | `unavailable` | Current launchers open the AnisGuard application itself. `runtime_resolver.py` safely manages MCP bindings but does not launch a developer client. |
| Current reusable consumers | `partial` | `client_capability_contract.json` and `client_capability.py` define supported clients, configuration paths, version probes, discovery surfaces, process evidence, and fresh-client checks. T702.1 provides the accepted evidence ladder. |
| Retained purpose | `verified` | After setup, a beginner should be able to open the selected repository in an installed supported client or transparent terminal without copying paths or commands. |
| Rejected mechanics | `decided` | No hidden installation, shell-string interpolation, home-directory default, unverified executable lookup, background global changes, fake support, or claim that process launch proves MCP loading. |
| Recommendation | `owner_review_required` | Implement the exact-command preview and launch action as a primary T609 start-to-chat step for supported installed clients and a transparent terminal fallback. |
| Implementation state | `unavailable` | No client-launch route, process start, setting change, or installation is performed by T507. |

### Proposed consumer contract

The future launcher is a two-call backend transaction because starting a local
process is an external action even when it writes no repository files.

1. `preview` accepts an exact repository and client ID from the generated
   client-capability contract.
2. It resolves one existing executable without a shell, constructs an argv
   vector and exact working directory, records platform and version evidence,
   hashes the preview, and reports every environment addition.
3. Missing, unsupported, ambiguous, stale, or unadvertised clients return an
   unavailable state and installation guidance only.
4. `launch` requires the exact preview ID and explicit confirmation, rechecks
   executable identity and repository scope, then uses an argv-based process
   API with `shell=false`.
5. The result reports only `launch_requested` or `process_observed`. It leaves
   protocol, client-loaded, behavior-accepted, and restart-persistent states
   pending until their real probes succeed.

The action never installs a client, rewrites its config, deploys AnisGuard,
opens an unrelated repository, or passes inherited secrets in a displayed
command. Closing the launched client is the process-level stop action; no
“undo” claim is made for a process launch.

### Proposed UI contract

- Primary label: **Open workspace in…**
- Show only supported installed clients, plus **Terminal** when a safe terminal
  adapter is observed.
- Before confirmation show executable, client version, exact repository, argv,
  working directory, configuration state, and current evidence ladder.
- After launch show “Client opened; verifying connection is still required.”
- Provide one plain restart/refresh instruction appropriate to that client.
- Advanced details retain every config/process/protocol/loaded/behavior field.

### Implementation evidence required

- Unit tests for paths containing spaces, apostrophes, Unicode, option-like
  names, missing executables, ambiguous candidates, changed executables,
  unsupported clients, and exact-scope rejection.
- Linux and Windows process-launch parity with no shell interpolation.
- Browser confirmation and unavailable-state tests.
- Package inclusion plus fresh Codex and Antigravity launch, MCP loading,
  exact-scope continuity, foreign-scope refusal, and restart evidence kept in
  separate columns.

Stop after the reviewable design. Do not launch or install a client under T507.

## R05 — Simple and Lite view

### Evidence row

| Field | State | Evidence or decision |
| --- | --- | --- |
| Former purpose | `verified` | Provide a small single-command protection experience. `git:f690a12:Shield-Lite.sh:3-30` and `Shield-Lite.ps1:1-23`. |
| Former behavior | `verified` | Overwrote complete `.copilotignore`, `.aiexclude`, and `.vscode/settings.json` files; Linux could also overwrite global managed settings under `/etc` or `/Library`. `git:f690a12:Shield-Lite.sh:32-45,47-113`; `Shield-Lite.ps1:25-78`. |
| Current state | `unavailable` | The canonical frontend has workflow presets and detailed feature cards but no current guided/simple presentation. There is no separate Lite edition. |
| Current reusable consumers | `verified` | The same `/api/scan`, generated workflow contract, saved preference, runtime-adapter preview/apply/reverse, conversation-context sampling, and working-frontier contracts already used by the advanced UI. |
| Retained purpose | `verified` | New users need one plain recommended route from selecting a workspace to starting a context-aware chat, while advanced controls remain available. |
| Rejected mechanics | `decided` | Never restore a Lite script, product fork, different engine, whole-file overwrite, sudo/global policy write, hidden safety default, automatic evidence-limit change, or reduced recovery contract. |
| Recommendation | `owner_review_required` | Make a Guided view the default T609 presentation over the canonical UI and engine, with an obvious Advanced view switch. |
| Implementation state | `unavailable` | No presentation toggle, layout change, saved view preference, or package change is implemented by T507. |

### Proposed consumer contract

Guided and Advanced are views of the same state, routes, configuration, and
receipts. A presentation preference may remember which view is open, but it
must not change workflow depth, evidence allowance, HeLa mode, global-context
mode, deployment selection, or mutation permission.

Guided view contains one ordered journey:

1. **Choose workspace** — exact path, detection reason, and current AnisGuard
   state.
2. **Choose how deeply to work** — plain descriptions of the workflow presets;
   the recommendation is advice and never moves the independent evidence
   allowance automatically.
3. **Check continuity** — conversation sources found, bounded sections/bytes,
   memory health, current frontier, and clear loaded/not-loaded state.
4. **Open a client and chat** — use the separately confirmed R04 launcher or
   show the exact manual command/instructions.

Advanced view exposes all current feature, recovery, capability catalogue,
agent-launch, global-context, working-frontier, and diagnostic controls. No
control exists in only one view, and switching views cannot apply anything.

### Proposed UI contract

- Default: Guided for a first launch; remember only the view preference.
- Use ordinary language first, with exact technical evidence expandable.
- Keep one selected repository visible at every step.
- Show clear states: Not configured, Configured, Restart required, Connected,
  Continuity verified, and Unavailable.
- Every consequential action retains preview, exact targets, confirmation,
  receipt, and reverse even when presented as a recommended step.
- Narrow screens preserve the same ordered journey; there is no mobile fork.

### Implementation evidence required

- State-equivalence tests proving Guided and Advanced submit identical payloads
  for the same explicit choice.
- Tests proving the view switch cannot change configuration or permissions.
- Rendered keyboard, focus, narrow-screen, first-use, returning-user, failure,
  restart-required, and unavailable-client journeys.
- Linux/Windows backend, Help, package, and fresh primary-client acceptance for
  the complete start-to-chat path.

Stop after the reviewable design. Do not change the frontend under T507.

## R07 — Context and capability health monitor

### Evidence row

| Field | State | Evidence or decision |
| --- | --- | --- |
| Former purpose | `verified` | Monitor profiles, a process lock, and three repository memory files. `git:f690a12:scripts/grand_monitor.py:3-5,44-91`. |
| Former behavior | `verified` | Rewrote every discovered IDE profile, removed a lock it considered stale, and then described problems as resolved. `git:f690a12:scripts/grand_monitor.py:27-72,86-98`. |
| Current state | `partial` | Current read-only evidence exists across status, telemetry, workflow, HeLa, conversation, working-frontier, plugin-context, and client-capability consumers, but no consolidated observed-state dashboard exists. |
| Current reusable consumers | `verified` | `/api/status`, `/api/telemetry`, `/api/hela-status`, `/api/workflow-contract`, `/api/global-context/contract`, `/api/conversation-context/sample`, `/api/working-set/contract`, `/api/plugin-context/inventory`, `client_capability.build_report`, and native `get_memory_status`. |
| Retained purpose | `verified` | Users need one trustworthy answer to: “Is the correct AnisGuard process connected to this workspace, what context will it use, and does anything need attention?” |
| Rejected mechanics | `decided` | No implicit settings rewrite, lock removal, memory maintenance, queue processing, capture, promotion, optimize button, global sweep, auto-fix wording, or periodic full transcript scan. Monitoring never becomes enforcement by naming it health. |
| Recommendation | `owner_review_required` | Implement a compact continuity-health strip in the Guided T609 journey and a report-only detailed panel in Advanced view, using current consumers plus a thin read-only client-capability HTTP exposure. |
| Implementation state | `partial` | Underlying evidence consumers exist; aggregation, frontend presentation, package parity, and live behavior remain unimplemented. |

### Proposed consumer contract

The future monitor composes current read-only consumers. It must not introduce a
background daemon. Explicit Refresh is the default; opening the panel may run
one bounded refresh. The response groups rather than flattens:

1. **Workspace** — requested path, canonical path, selection source, scan
   truncation, and foreign-scope refusal state.
2. **Client evidence** — configured, process observed, protocol responsive,
   client loaded, build/package provenance, behavior accepted, and restart
   persistence as separate fields.
3. **Continuity** — eligible Codex/Antigravity source counts and newest
   timestamps; selected section count and packet bytes only after an explicit
   bounded sample. Raw conversation bodies remain collapsed and are never
   exported by the health refresh.
4. **Memory** — repository core/episodic/archival first, shared global
   core/episodic/archival second, then auxiliary working/frontier, patterns,
   and HeLa state with their real readers and writers.
5. **Retrieval controls** — workflow profile, HeLa process mode, evidence bytes,
   provisional status, query/gap limits, and restart need.
6. **Context accounting** — local corpus and packet estimates, local aggregate
   retrieval counters, and provider-reported usage in separate labelled rows.
7. **Attention items** — evidence mismatch, stale process versus disk build,
   unavailable client, expired frontier, due rotation, recovery required,
   truncated scan, or missing package evidence. Each item says whether it is
   informational, requires refresh/restart, or requires a separately previewed
   mutation.

The HTTP backend may expose `client_capability.build_report` through a thin GET
route. It must continue to report protocol, loaded, behavior, and package fields
as not tested when it cannot observe them. The frontend must not convert an
unknown into a warning-free success state.

### Proposed UI contract

- Guided strip: Workspace, Client connection, Conversation continuity, Memory,
  and Attention with plain-language status.
- Advanced panel: the full evidence ladder, exact provenance, timestamps,
  counts, provisional limits, and source/consumer labels.
- Explicit Refresh; no autonomous fix, optimize, promote, clear, restore, or
  queue-processing controls.
- “Restart required” shows both loaded-process and disk provenance and explains
  which client must restart.
- Historical or sealed acceptance is visibly different from a current live
  observation.

### Implementation evidence required

- Contract tests ensuring every evidence layer remains distinct and unknown or
  unavailable states survive aggregation.
- Tests proving refresh changes no repository, configuration, memory, HeLa,
  frontier, conversation, scheduler, hook, or process state.
- Python/PowerShell parity or explicit fallback limitations.
- Rendered tests for healthy, stale-process, foreign-scope, truncated,
  unavailable-client, recovery-required, and provider-usage-unknown states.
- Package inclusion and fresh Codex/Antigravity acceptance without claiming
  current evidence from a sealed historical receipt.

Stop after the reviewable design. Do not add aggregation or UI under T507.

## Competitor-informed decisions

The `agy-memory-engine` comparison changes presentation priorities, not
AnisGuard's memory or authority model.

Adopt as design lessons:

- one understandable health cockpit instead of scattered expert terminology;
- visible freshness, queue/state, retrieval, and lifecycle information;
- quick local lexical search and multilingual evaluation as a later measured
  retrieval candidate;
- delayed/calm processing as a possible future proposal-queue interaction,
  only if it remains scope-bound, reviewable, and non-promoting by default.

Do not adopt:

- one global raw user/assistant turn queue for repository work;
- automatic LLM extraction followed by direct durable-memory writes;
- unbounded full-memory export;
- mutation-default optimization or a “dry” operation with side effects;
- permission-bypassing agent invocation;
- an unauthenticated network-bound dashboard with write endpoints.

Multilingual tokenization, calm capture proposals, and automatic memory
promotion are not T507 or T609 implementation scope. They require independent
evaluation and owner authorization later.

## Separate implementation recommendations

| Capability | Recommendation | Proposed home | Current authority |
| --- | --- | --- | --- |
| R03 Project Map | Implement bounded read-only drawer | T609 Advanced view | Pending owner review |
| R04 Client launcher | Implement preview-confirmed start action | T609 Guided step 4 | Pending owner review |
| R05 Guided view | Implement as default presentation over the canonical engine | T609 primary journey | Pending owner review |
| R07 Health monitor | Implement compact strip plus report-only details | T609 Guided and Advanced views | Pending owner review |

These recommendations are deliberately separate. The owner may approve,
defer, or retire each one without reopening T507 evidence gathering. Approval
authorizes only a bounded T609 implementation plan and preview; it does not
authorize installation, deployment to other repositories, memory promotion,
multi-model orchestration, cleanup, packaging, publication, or commit.

## T507 completion boundary

T507 is complete when:

- the four evidence rows and contracts above are reviewable;
- the authoritative ledger records the dossier and design-only state;
- generated views agree with the ledger;
- the auxiliary working frontier points to owner review before T609;
- the recovery receipt contains pre/post hashes and verification evidence.

T507 stops there. No described product surface is implemented or advertised as
available.
