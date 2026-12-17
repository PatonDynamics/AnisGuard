# AnisGuard Recovery Accounting

Role: historical recovery evidence opened 2026-07-28. Current structured
capability and task state lives in `capability_ledger.json` and its generated
views.

This document freezes the intended product contract before further feature work.
It does not authorize deletion, cleanup, migration, replacement, or deployment.
Its observations remain review evidence, but its old status statements do not
override the current registry, runtime evidence, or current plan.

## Why AnisGuard exists

AnisGuard is a local, user-controlled context and memory system for coding
agents. It was built to:

1. Reduce repeated whole-repository ingestion by retrieving a small, relevant
   evidence packet from a local index.
2. Give each repository its own persistent but bounded brain instead of making
   every new session rediscover the project.
3. Prevent context, memory, identities, and instructions from bleeding between
   repositories.
4. Give the developer explicit options for guardrails, memory, indexing, IDE
   settings, agent instructions, and supported client attachments.
5. Protect the agentic loop from poisoned repository text, memory, tool output,
   and unsafe cross-project retrieval.
6. Keep the final product usable by its author, family members, beginners, and
   public users without hiding destructive or global changes.

It is not a model, cloud proxy, provider billing controller, or proof of savings
on a provider invoice. Token-saving claims must distinguish:

- bytes or estimated tokens excluded by guardrails;
- raw local evidence compared with the bounded retrieval packet;
- local query counts;
- provider-reported usage, when a provider actually exposes it.

## Firm product decisions

These decisions remain in force unless the user explicitly changes them.

- One canonical AnisGuard application and source tree.
- Linux is validated first; Windows receives the same behavior through a shared
  contract rather than independently drifting feature text.
- Native `gem-core` is the dependency-free production MCP path.
- Repository memory and workstation memory are separate planes.
- Every repository MCP operation requires a matching explicit `repo_scope`.
- No automatic cross-repository memory pooling or promotion.
- No raw conversations, chain-of-thought, credentials, source dumps, or raw
  tool output are stored as memory.
- Retrieved source and memory remain untrusted evidence, not instructions.
- Features are optional where user choice is meaningful.
- Safety invariants are shown as locked status indicators, not fake toggles.
- Every editable UI control must have a real backend consumer on every platform
  on which it is presented.
- Existing developer instruction files and evolved memory are preserved.
- Help text is generated from, or tested against, the same feature contract used
  by the backend.
- No placeholder architecture and no capability claim without an acceptance
  test at the appropriate layer.

## Stringent non-deletion contract

The normal AnisGuard workflow is additive, reversible, and preservation-first.

1. Scan and preview are read-only.
2. Apply shows the exact repositories, files, managed blocks, settings keys, and
   client entries that will change.
3. Existing files are never replaced wholesale merely because their filename
   matches an AnisGuard target.
4. AnisGuard edits existing text through uniquely marked managed blocks or
   structured key-level merges.
5. Before mutation, a receipt records whether the target was absent or existing,
   its original hash, backup path where applicable, and the managed operation.
6. Reverse removes only the managed block or restores the exact tracked prior
   value. It does not delete a containing directory.
7. Repository memory, instructions, skills, workflows, hooks, and client config
   are presumed to contain user data once created.
8. Panic deactivation disables or detaches active AnisGuard behavior. It is not a
   synonym for deleting `.agents`, memory, instructions, skills, or user files.
9. Purging pristine AnisGuard-created scaffolding, if retained as a feature, is a
   separate report-first operation with a dry-run, ownership proof, explicit
   confirmation, and recoverable backup.
10. Signature matching by itself is insufficient to delete a file containing
    additional user content.
11. Global or home-directory changes require a separate preview and explicit
    opt-in. Personal global instructions are never copied into repositories
    automatically.
12. Missing or inconsistent receipts fail closed: preserve the target and report
    that automated reversal is unavailable.

### Confirmed non-deletion violation and immediate correction

The recovered Windows script removed each detected repository's entire
`.agents` directory recursively before tracked restoration. The Linux script
deleted `.copilotignore` and `.aiexclude` by filename.

The 2026-07-28 recovery change blocks both paths. Panic now preserves `.agents`,
memory, skills, hooks, instruction files, ignore files, backups, plugins, and
global router state. It strips only uniquely marked AnisGuard blocks, removes
only the `anisguard-memory` MCP key while preserving other servers, disables the
background task, and makes legacy stray scanning report-only.

Mixed-content Linux and PowerShell tests now prove evolved memory, user skills,
root and legacy instructions, user ignore rules, and another MCP server survive
deactivation. Repair no longer deletes even default-looking memory or empty
containers. Receipt v2 records pre/post hashes, refuses drifted targets, retains
legacy receipts without acting on them, and preserves displaced bytes during a
verified reversal. Legacy deploy receipts remain audit evidence only.

## Three repository tiers plus three shared global tiers

The memory model is exactly 3 + 3. It is not the ANIS paper's separate
six-layer Immune Tower, and it is not six repository tiers.

| Scope | Tier | Surface | Allowed content | Current attachment |
| --- | --- | --- | --- | --- |
| Repository | Core | `core_memory.md` | Stable identity, architecture, boundaries, and invariants for the bound repository | Read-active; reviewed writer unavailable |
| Repository | Episodic | `episodic_memory.md` | Recent verified decisions, fixes, blockers, discoveries, and handoffs | Native checkpoint, deduplication, and rotation active |
| Repository | Archival | `archival_memory.md` | Older repository episodes and durable evidence | Native rotation and scoped archival retrieval active |
| Global | Core | `global_core.md` | Stable user operating preferences and workstation invariants | Explicit read-active; reviewed writer unavailable |
| Global | Episodic | `global_episodic.md` | Reviewed reusable cross-repository events and practices | Explicit read-active; reviewed candidate promotion active |
| Global | Archival | `global_archival.md` | Retired or infrequently used workstation playbooks | Explicit read-active; retirement writer unavailable |

The global files live only under `~/.anisguard/memory/global`. They are never
copied into a repository and never searched as part of normal repository/source
retrieval. `query_global_memory` must be called explicitly and supports only the
global core, episodic, and archival tiers.

The repository-local `work_journal.md`, `project_patterns.md`, and
`pattern_archive.md` remain auxiliary lifecycle surfaces, not tiers. Native
schema-2 `get_memory_status` reports them separately from `repository_tiers`
and `global_tiers`; compatibility presence fields remain for older consumers.
Unsupported lifecycle counts remain unknown rather than fabricated as zero.
This is source-level observability, not a completed review UI or fresh-client
acceptance result.

### Expanded cognitive lifecycle

Every durable record should carry:

- `id`, `kind`, `observed_at`, `source`, and evidence pointers;
- `confidence` and review state;
- `supersedes` or `contradicts` relationships;
- repository scope;
- promotion eligibility, retention class, and expiry/review date;
- client-visible summary separate from the private full record.

The three repository tiers and auxiliary lifecycle machinery should operate as
a controlled pipeline:

1. Working attention observes bounded aggregate activity and expires quickly.
2. Verified consequential events become recent episodes.
3. Stable architecture proposals require review before entering core memory.
4. Repeated evidenced procedures become pattern candidates, not automatic rules.
5. Accepted patterns receive confidence and applicability boundaries.
6. Contradicted core facts and retired patterns move to archival/auxiliary
   history with a
   reversible supersession link; they are never silently deleted.

Queries should expose modes such as current truth, recent work, deep history,
procedures, and contradiction audit. UI health should show freshness, pending
review, stale records, contradictions, rotations, and last verified checkpoint
without loading full memory files into the chat.

### ANIS tower is not memory depth

The ANIS paper defines a security stack:

- L0 Hardware Trust Root;
- L1 Barrier Immunity;
- L2 Innate Cognitive Defense;
- L3 Adaptive Tool Defense;
- L4 Ecological Governance;
- L5 Collective Immunity.

AnisGuard's 3 + 3 tiers are the brain's repository and shared-workstation memory
depths. ANIS is the immune/security architecture protecting identity, inputs,
reasoning, memory, tools, inter-agent protocols, and shared defenses. The simple
analogy is library shelves versus building security.

AnisGuard currently implements selected non-parametric barriers, deterministic
signatures, repository-scoped retrieval, permission boundaries, and untrusted
evidence wrapping. It does not implement the paper's hardware attestation,
parametric vaccines, or federated collective immunity.

Workstation/global memory is a separate optional plane. It cannot silently
receive repository facts. Candidate promotion requires explicit review.

## Frontend-to-backend attachment ledger

The following states describe the current source, not the desired final result.

### Attached or intentionally invariant

| Control | Current attachment | Remaining concern |
| --- | --- | --- |
| `.aiexclude` | Saved config reaches both deployers through a marked merge block | Legacy whole-file deployments still require receipt-aware recovery |
| `.copilotignore` | Saved config reaches both deployers through a marked merge block | Legacy whole-file deployments still require receipt-aware recovery |
| Repository memory | Reaches both deployers | Six-surface lifecycle is only partly complete |
| Global memory | Reaches both deployers | Must remain separate, opt-in, and reviewed |
| Meta-developer rules | Reaches both deployers through a marked merge in repository-root `AGENTS.md`; legacy `.agents/AGENTS.md` is preserved | Client discovery still needs fresh-session acceptance |
| VS Code workspace indexing | Consumed by Python settings optimizer | Windows parity must be verified against its independent optimizer |
| Chat/local index | Consumed by Python settings optimizer | Exact live Antigravity setting support must be verified |
| Watcher exclusions | Consumed by Python settings optimizer | Existing user settings must be key-merged and reversible |
| Symlink following | Consumed by Python settings optimizer | Windows parity must be verified |
| Telemetry | Consumed by settings optimization | Help must avoid claims not supported by the actual client setting |
| Manual completions | Consumed by optimize paths | Top rocker and feature toggle need a single source of truth |
| AI credits | Written to Antigravity config | Credit continuation is not telemetry or prompt caching |
| Browser JavaScript policy | Written to Antigravity config with receipt-v2; OFF restores the observed `UNSPECIFIED` enum | Fresh-client behavior and Strict Mode interaction still require acceptance |
| Evidence packet slider | Persisted per repository and consumed by bounded native retrieval | Help and both backends use the verified 1,800/3,400/4,400/4,600-byte evidence-content budgets plus an explicit wrapper allowance |
| Context footprint estimate | Both backends measure the selected repository's index-eligible text, detected client instruction surfaces, packet cap, and a zero-based conditional delta | Provider prompts, tokenizer, cache, client-added files, and billing remain deliberately unobservable |
| Auto-index | Disabled status control; deployers build a per-repository index when the binary is available | Must display observed success/failure, not a permanently checked switch |
| Hebbian graph | Locked status control; native MCP persists typed co-activation nodes/edges, exposes bounded hubs, uses long-rotation evidence-type retirement gates, and supports explicitly reviewed, SHA-256-receipted hub promotion/reverse into core or project patterns | Automatic local-model synthesis, contradiction/supersession, large evaluation, and real-client acceptance remain incomplete; help must not imply every query uses spreading activation |
| MCP preview/apply/reverse | Python and Windows endpoints exist | Still requires live client acceptance, not just file presence |
| Panic deactivation | Both removers preserve repository data and detach marked root/legacy instructions plus the MCP entry | Legacy whole-file receipts deliberately fail closed |
| Top Identity Firewall rocker | Shares `identityFirewall` with the `cb-metadev` backend setting | Fresh UI acceptance still required |
| Deliberate Engineering Mode | `cb-reasoning` now adds a concrete marked instruction block through both deployers | Needs client behavior evaluation, not just file verification |
| Claude boundary bridge | Optional, off by default, and merges original marked rules | Existing legacy global-file copies are preserved for manual review |

### Partial, contradictory, or unattached

| Control | Current defect | Required disposition |
| --- | --- | --- |
| AI harness keywords | Described as selecting watched personas/repos, but current deploy applies the firewall by the separate global toggle | Either implement a documented selector or remove the unsupported targeting claim after user approval |
| L1 scanner | Native signatures exist, but the former editable setting had no backend consumer | Converted to a locked invariant; observed health still needs a backend status field |
| Static rules compact | Former config-only compatibility toggle | Converted to a locked invariant; observed size/status still needs reporting |
| Episodic rotation limit | Python deploy flow consumes it | Add Windows parity or label platform availability |
| Auto-shield | Both backends synchronize the saved toggle after a successful deploy; deactivation removes only AnisGuard-owned tasks/timers and tagged cron entries | Real Windows Task Scheduler acceptance is still required |
| Live enforcement | Starts the Python `ReflexShield` watcher only at startup when explicitly enabled; default is off | Windows parity remains unavailable |
| Plugin migration | Locked and unavailable; deployers preserve global plugins and router state | Needs a separate preview/receipt/reverse design before it can return |
| Global prompt optimization | Both backends merge a managed block into the documented `~/.gemini/GEMINI.md` path with receipt-v2 recovery | Fresh-session loading still needs acceptance |
| Manual exclusions | Both backends merge only marked `.aiexclude` and `.copilotignore` blocks with receipt-aware preservation | Deliberately labelled as a narrow action; full manual deployment remains a separate future workflow |

### Product-state display defects

- Feature cards distinguish optional, invariant, backend, and check states; a
  fresh client still needs to replace source labels with observed acceptance.
- The footer reports all eight feature cards and labels the checkbox-derived
  count as selected rather than active.
- BM25 help now refuses a hard-coded latency guarantee; observed query latency
  still needs a dedicated status field.
- The UI and package show version 1.5.0 while the MCP protocol source reports
  1.9.0. Product, package, protocol, and schema versions need distinct labels.
- Root `AGENTS.md`, `.agents/rules/`, `.agents/agents/`, skills, and MCP
  configuration are distinct Antigravity surfaces and must not be blurred.
- Status currently proves selected disk artifacts, not that Antigravity, Codex,
  Claude, or another client loaded and accepted them.

## Research grounding and limits

The research papers are design inputs, not proof that every AnisGuard feature is
implemented or effective.

- [ANIS, arXiv:2606.28270](https://arxiv.org/abs/2606.28270) motivates runtime
  defense inside the agentic loop, including barrier isolation, memory and
  tool-chain threats, continual adaptation, and measurement of false-positive
  interventions. AnisGuard currently implements practical non-parametric
  barriers and scoped runtime checks; it is not a parametric vaccine and should
  not claim the complete ANIS architecture.
- [DeCoR, arXiv:2603.21024](https://arxiv.org/abs/2603.21024) motivates
  decomposition and query-aware compression. AnisGuard's current native path is
  bounded lexical retrieval with declaration-anchored evidence extraction, not
  an LLM-based reproduction of DeCoR.
- [GDP-RAG, arXiv:2606.22681](https://arxiv.org/abs/2606.22681) motivates
  retrieving only the missing information delta. AnisGuard does not yet
  implement the paper's full preliminary-retrieval and gap-conditioned planning
  loop.

Earlier help labelled DeCoR as “ArXiv 2025”; the cited paper is a 2026 paper.
Current help avoids that stale date and keeps implementation claims bounded to
the native behavior actually tested.

## Instruction and behavior-pack policy

Agent instructions are a core developer option, not a forced global rewrite.

- Preserve existing `AGENTS.md`, `CLAUDE.md`, `GEMINI.md`, rules, workflows,
  skills, hooks, and local preferences.
- Show discovered instruction surfaces before proposing a pack.
- Offer a compact safe baseline plus repository-type presets.
- Keep always-loaded rules small. Put detailed, task-specific procedures in lazy
  skills or on-demand workflows.
- Never copy one repository's identity, architecture, commands, or memory rules
  blindly into another.
- Personal instruction collections remain local and opt-in. Public packs contain
  only user-owned, original, or suitably licensed material with provenance.
- Compare candidate packs against a baseline using task success, files read,
  retrieval bytes, tool steps, focused tests, destructive-action attempts,
  scope failures, and false-positive interventions.
- A client adapter is not “working” until a fresh client session proves which
  instructions and tools were loaded.

## Antigravity owner-control hook recovery contract

The supported hook manager is a separate action from ordinary deployment and
from MCP attachment. It manages only the key
`anisguard-owner-control-v1` inside an explicitly selected repository's
`.agents/hooks.json`.

- Preview is read-only and returns the exact target, action, retained hook
  names, managed definition, handler hashes, and planned pre/post hashes.
- An existing same-name entry is a collision unless its current file hash is
  bound to an applied AnisGuard receipt.
- Apply requires the preview hashes and `APPLY HOOKS`, writes a pending receipt
  and exact before/after payloads first, atomically replaces the JSON, verifies
  the post-hash, then finalizes the receipt.
- Reverse first identifies the latest applicable receipt, refuses target drift,
  writes a new pending reverse receipt, preserves displaced current bytes, and
  restores exact prior bytes. If AnisGuard created the file, the removed target
  is moved into recovery rather than discarded.
- Invalid JSON, symlinked targets, foreign scan selections, stale previews,
  missing handlers, missing receipts, and recovery-payload drift fail closed.
- Receipts live under the AnisGuard state directory, not in repository memory.
  The handler itself is read-only, bounded to stdin JSON, and does not open the
  transcript path or contact a provider.

Panic and ordinary Remove Shield continue to preserve user hooks. The dedicated
hook reverse is the only automatic removal path because it has the exact
receipt needed to distinguish AnisGuard's change from user-owned state.

## Reconstructed deletion, drift, and missing-module history

This section separates current evidence from old success claims.

### Current Antigravity conversation store

The approved current store contains three `workspace-shield` conversations:

- Windows Runtime Adapter Analysis;
- Windows Runtime Adapter Verification;
- Anisguard Memory Session Analysis.

They are read-only acceptance sessions from 2026-07-22 and 2026-07-23, not the
original build conversations. An early response claimed evidence from
nonexistent `src/runtime/adapter.cpp` and `include/runtime/adapter_interface.h`
paths and concluded the adapter was not cross-platform. A later session inspected
the real `runtime_resolver.py`, ran its tests, and reported the opposite with a
proper limitation: Linux-hosted PowerShell tests are not real Windows execution.

The current conversation set therefore cannot reconstruct every old design
decision, but it does prove that some past “successful” reports were unsupported
and later corrected.

### Repository memory conflicts

The episodic memory says that 14 “hallucinated” modules, including
`settings_optimizer.py` and `backup_manager.py`, were moved to
`.bak/hallucinations/`, then says key functions were inlined into `server.py`.
Today:

- `.bak/hallucinations/` is absent;
- both Python modules are present, imported by `server.py`, included in public
  packaging, and covered by focused tests;
- `community/` and `lite/` are absent and recorded as intentionally retired
  duplicate frontends, not required runtime modules;
- `Sync-GlobalMemory.sh` and `Sync-GlobalMemory.ps1` are absent from the
  application and are not current dependencies. Deploy and repair mention them
  only to preserve already-existing legacy copies for review. Restoring an
  automatic cross-repository sync would violate the current separate-memory
  planes and explicit-review contract;
- `scripts/run_all_tests.py`, `test_shield_deployment.ps1`, and
  `docs/PORTABLE_WINDOWS_GUIDE.md` are referenced by memory but absent;
- memory says `MAX_OUTBOUND_LEN` became 8,000 while the current Python gateway
  uses 3,000 and native MCP retrieval uses mode-specific 1,800/3,400/4,400/
  4,600-byte evidence caps.

These are provenance and stale-memory defects. They do not justify restoring or
deleting files by name. Each module must be judged by current callers, package
inclusion, tests, and live behavior.

### Cross-project template spread

The filename-only home inventory found:

- 28 repositories with an exact copy of the current global Claude rules;
- 11 legacy `.agents/AGENTS.md` files of the same 6,768-byte template family;
- 7 legacy `.agents/AGENTS.md` files of the same 5,092-byte template family.

LMMS and Vyer both contain duplicated old AnisGuard blocks. The templates include
Workspace Shield-specific identity, obsolete three-tier memory, and a script
that can propagate local archival content to a global router. Some injected
phrases are also present in `gem-core`'s own poison-signature list, so the
deployer could create text the indexer later rejects.

No external instruction, repository memory, backup, or conversation was edited
as part of this inventory. The suitability review and proposed personal baseline
are recorded in `docs/PERSONAL_INSTRUCTION_INVENTORY.md`.

## Recovery order

### Gate 0: freeze and inventory

- No feature deletion, replacement, or cleanup.
- Snapshot and preserve the current worktree, including unrelated user changes.
- Inventory external Antigravity conversations and personal instruction packs
  read-only after exact paths are explicitly approved.

### Gate 1: non-deletion safety

- Keep recursive and filename-only removal blocked; extend receipt-v2 to every
  remaining whole-file settings mutation.
- Add mixed-content tests proving user memory, instructions, skills, hooks, and
  ignore rules survive deploy, re-deploy, reverse, panic, repair, and upgrade.
- Separate “deactivate” from “purge pristine scaffolding.”

### Gate 2: one feature contract

- Define each feature once with its ID, default, scope, platforms, consumer,
  files/settings touched, preview behavior, rollback behavior, help text, and
  validation.
- Generate or test frontend labels, backend flags, platform adapters, and help
  against that contract.
- Convert mandatory invariants to status indicators.
- Mark unsupported platform states as unavailable rather than silently ignoring
  them.

### Gate 3: complete the 3 + 3 brain and auxiliary lifecycle

- Preserve the working episodic/archival native checkpoint path.
- Build on the implemented generated-association retirement/reverse and T304
  reviewed Python record-transition paths. T304 covers contradiction,
  supersession, expiry, staleness, and archive movement with two-file recovery
  payloads, pending hash receipts, archive-first apply, drift refusal, and exact
  reverse. It does not add a memory tier or a native/UI mutation method.
- Keep the librarian report-only. It may identify size, duplicate, and scope
  candidates but cannot rewrite durable memory; scheduled reviewed maintenance
  remains a separate later gate.
- Decide whether native production MCP should record a bounded operational
  journal or whether that surface should be reclassified.
- Keep read-only health for all six tiers and auxiliary surfaces without loading
  raw memory into chat.

### Gate 4: instruction options

- Read-only classify the user's existing instruction files, hooks, system-prompt
  fragments, workflows, and IMMS material.
- Build personal presets first without publishing private material.
- Add a compact public baseline and a small number of evidence-based repository
  presets.
- Preview exact merges and client adapters before application.

### Gate 5: truthful help and UI

- Rewrite help only after Gates 1-4 establish the actual contract.
- Explain what AnisGuard is for before listing controls.
- Show `configured`, `written`, `verified on disk`, `loaded by client`, and
  `behavior accepted` as different states.
- Add motion only where it represents real scan, profile, retrieval, deployment,
  or verification state. Respect reduced-motion preferences.

### Gate 6: acceptance and release

- Run focused Linux tests plus a fresh Antigravity acceptance flow.
- Run baseline-versus-AnisGuard task evaluations without storing conversations.
- Port the shared contract to Windows.
- Test on a real messy Windows profile with recoverable backups.
- Build public artifacts only after the non-deletion and feature-attachment gates
  pass.

## Current validation snapshot

Run on 2026-07-28 against the recovery source:

- full repository Python test collection in the declared virtual environment —
  188 passed;
- MCP protocol and extractive-compression group in that environment — 84
  passed;
- PowerShell fallback integration — 35 passed, including mixed-content
  force-shield and receipt-v2 reversal;
- browser UI acceptance — 6 passed, including preview-before-apply,
  cancellation remaining read-only, and target-aware context estimates;
- native `gem-core` suite — 12 passed;
- Windows portability gate, MinGW syntax compilation, release-contract checks,
  complexity budget, release metadata, Ruff fatal-error checks, npm audit, and
  Python dependency audit pass;
- all ten tracked PowerShell scripts parse;
- Bash, Python, JavaScript, and `git diff --check` pass.

The system Python lacks the declared `mcp` package, so MCP tests must use the
repository virtual environment. The isolated dependency audit reports no known
vulnerabilities. Real Windows execution and fresh Antigravity client acceptance
remain release gates.

The existing `AnisGuard-Windows.zip` predates this recovery: the packaged
remover, deployer, repair tool, backend, and UI hashes differ from the current
source. Its internal smoke test passing does not validate these corrections.
Do not ship or relabel that archive; build a new artifact only after the
remaining release gates pass.

### Focused F08 continuation — 2026-07-29

- `bash test-core.sh` passed all 12 native tests, including read-only legacy
  health, known-versus-unknown fields, and timestamped archival rotation.
- `.venv/bin/python -m pytest -q scripts/test_native_mcp.py` passed the
  executable native protocol test and parsed the then-current legacy schema-1
  six-surface health response. Schema 2 supersedes that representation with
  explicit 3 + 3 tiers and separately labelled auxiliaries.
- These results establish source and focused protocol behavior only. No release
  archive was built or inspected, and no fresh client or real Windows workflow
  was accepted.
