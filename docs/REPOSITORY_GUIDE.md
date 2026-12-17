# Finding your way around AnisGuard

This is the one starting point when returning to the project. This checkout is the canonical source;
backups, release bundles and recovery receipts are evidence and outputs.

## Return after a break

1. Open the top of [the master TODO](ANISGUARD_MASTER_TODO.md). Read the current
   focus and next action. Several tasks can be unfinished; only one is the
   current owner-selected task.
2. If you need a feature, use [the capability view](ANISGUARD_CAPABILITIES.md).
   A feature can be source-tested while its Windows or client acceptance is
   still open. Do not treat `partial` as either completely broken or complete.
3. Work on one reviewable change. Keep its purpose, expected result and focused
   check together. Record a failed attempt with its cause and the condition
   that would justify retrying it.
4. Before leaving, save and read back a compact AnisGuard checkpoint with the
   current next action. Reconcile the ledger and temporary working frontier;
   a dated handoff is supporting evidence, not another live task list.

The 12 October whole-build review (archived local recovery record: `.codex/recovery/20261012T-owner-organization/review-pack/BUILD_REVIEW.md`)
is a dated assessment for you or another reviewer. Its portable pack describes
features, source locations, failures, runtime connections and the proposed
cleanup sequence. Return to this guide and the live ledger afterward.

The source-and-verification collection note (archived local recovery record: `.codex/recovery/20261012T-source-review-bundle/bundle/COLLECTION_NOTE.md`)
records the next small review export, its source identity and the original
report dates. The source candidate is captured. The current intent and completion review (archived local recovery record: `.codex/recovery/20261012T-checkpoint-candidate/intent-and-completion/RESULT.md`)
records the original-owner evidence, full-stack coverage, corrected rotation checks,
exact interrupted-case follow-up and proposed Git source checkpoint. The generated
TODO carries the live next action and the preserved client, continuity, family and
public gates; these dated reports are evidence rather than another planner.

The selected implementation report (archived local recovery record: `.codex/recovery/20261012T-selected-implementation/RESULT.md`)
now includes the 13 October restarted-connection, quote-overlap, catalogue and
report-only maintenance continuation. The generated TODO exposes
the complete canonical task register and every unfinished item's disposition.
Its dated progress section separates verified engineering work from the four
owner-acceptance outcomes. The latest native fix
is identified by its executable hash; the same version label can describe an
earlier process still loaded in an editor. Resume from the live ledger and the
verified project handoff rather than replaying an old restart instruction.

## Your everyday entry points

The [30 October classification refresh](ANISGUARD_REPOSITORY_CLASSIFICATION_2026-10-30.md)
compares the current 64 root Python modules and 20 top-level UI assets with the
dated baseline and links the preliminary source/Git proposal. T707–T710 remain
accepted 4/4 (100%); T715 source inclusion and reproducibility review remain open.

The [26 October module classification](archive/ANISGUARD_MODULE_CLASSIFICATION_2026-10-26.md)
accounts for all 63 root Python files and 20 top-level UI assets. It separates
connected subsystems, optional/reference entry points and the one detector
duplication candidate. It authorizes no cleanup. It also records the actual
Records archive-size failure and bounded read repair; source wiring, live use
and owner acceptance remain separate.

| Need | Open |
| --- | --- |
| What is being worked on now? | [Generated task view](ANISGUARD_MASTER_TODO.md), generated from [the ledger](../capability_ledger.json) |
| What actually works, and what is still unverified? | [Generated capability view](ANISGUARD_CAPABILITIES.md) |
| How should an agent work here? | [Root AGENTS.md](../AGENTS.md) |
| How does the application fit together? | [Master source of truth](ANISGUARD_MASTER_SOURCE_OF_TRUTH.md) |
| How should the engine learn my habits and handle urgent task changes? | [Owner-steerable developer learning](research/ANISGUARD_GRAND_LIBRARY_REVIEW_2026-10-22.md#24-october-direction-owner-steerable-developer-learning) |
| Can our computers or a business learn from selected experience together? | [Enterprise and Linux/Windows pilot plan](research/ANISGUARD_ENTERPRISE_LEARNING_PLAN_2026-10-25.md) — proposed; no sharing service is activated |
| What should Antigravity continue next? | 24 October continuation prompt (archived local recovery record: `.codex/recovery/20261024T041526Z-owner-steering-plan/ANTIGRAVITY_CONTINUATION_PROMPT.txt`), reconciled against the live ledger |
| What happened in the current cleanup? | October 12 results and recovery (archived local recovery record: `.codex/recovery/20261012T-repository-order-and-context/RESULT.md`) |
| Where can useful context improve? | [Obsidian Mind comparison and proposed experiment](research/ANISGUARD_OBSIDIAN_MIND_REVIEW_2026-10-12.md) |
| What should we keep, repair or borrow from other projects? | [Peer decisions and ranked delivery gates](research/ANISGUARD_PEER_DECISIONS_2026-10-12.md) |
| How should we write a clear task brief or handoff? | [Optional communication guide](ANISGUARD_COMMUNICATION_GUIDE.md) |
| How does research become working upgrades? | [Research execution in the generated planner](ANISGUARD_MASTER_TODO.md#research-execution), with state kept in the ledger |
| Can I save, review and compact in this Codex chat? | [Verified VS Code procedure and hook boundaries](CODEX_SAVE_REVIEW_COMPACT_2026-10-12.md) |
| Can settings change during an existing conversation? | [Live settings, client acknowledgements and desktop launch boundaries](ANISGUARD_LIVE_SETTINGS.md) |
| How do modules, files and functions connect? | [Interactive source-flow guide](PROJECT_FLOW_GUIDE.md) and [tool comparison](research/PROJECT_FLOW_TOOLS_2026-10-18.md) |

T713 is complete: repository order, corrected memory retrieval and recorded
response usage are verified. A subsequent scoped session call confirmed this
chat loaded that installed build. T714 now carries the owner-authorized research
implementation: necessary evidence per token, explicit compact/pointer disclosure,
quality checks and bounded current-work inspection. The generated planner shows
each research step alongside the preserved personal-build upgrades. Automatic
hook qualification and T711 have separate gates. The ledger is the sole authority
for current task and capability state.

For a bounded current-work view, run
`python3 working_set.py inspect --repo <WORKSPACE_ROOT> --brief`.
It reports the source hash and omitted whole items. Use its expansion command
when detail matters; an expected-hash mismatch requires a fresh inspection.

## Where things belong

| Location | Purpose |
| --- | --- |
| Root Python modules, `gem-core.cpp`, shell/PowerShell launchers | Application entry points, backend, retrieval engine and platform adapters. Existing import and packaging paths stay coherent. |
| `ui/` | Canonical frontend and its assets. |
| `tools/source-lens/` | Shared optional source analyser, pinned engine recipes and retained upstream notices; installed dependencies/native runtimes are generated local state. |
| `tests/` | Maintained Python and native regression tests. The approved consolidation collects the former root and script test modules here. |
| `scripts/` | Development, validation, packaging and maintenance commands. |
| `docs/` | Product contracts, specialist guidance and clearly identified historical evidence. [The generated document register](ANISGUARD_DOCUMENT_REGISTER.md) classifies registered documents. |
| `.agents/skills/` | Task-triggered procedures; load the relevant skill rather than every procedure. |
| `.agents/memory/` | Repository core, episodic and archival memory plus auxiliary lifecycle records. |
| `.agents/working/` | Temporary current-work frontier. It is not another durable memory tier. |
| `.codex/recovery/`, `release-bundle/`, logs and caches | Private recovery/evidence or generated outputs, excluded from maintained source validation and packaging. |

Keeping established runtime modules at the root is a valid flat Python layout.
Moving them requires coordinated imports, platform adapters and package changes;
this cleanup first separates tests, commands, current guidance and history.
Older `.agents/AGENTS.md` and dated execution documents remain preserved history.

## Filing and engineering standard

Keep one application and one authoritative state registry. A cleaner-looking
layout is useful only if it remains correct, understandable and recoverable.
The current flat Python root is intentional during this stabilization phase;
it is not a reason to let unrelated drafts or live state become application
source. A future package move must update imports, native paths, both platform
adapters, launchers, tests and the release allowlist together.

| Material | Home and rule |
| --- | --- |
| Application code | Existing root runtime/domain modules and `ui/`. Every module has a caller, tested purpose or explicitly recorded experimental role. |
| Tests | `tests/`; commands/helpers in `scripts/`. Keep the approved test migration and update current structured evidence locators. |
| Product/task state | `capability_ledger.json`. Regenerate its views; never maintain a competing current checklist. |
| Current guidance | This guide, root `AGENTS.md`, current specialist contracts. Add new maintained documents to the ledger's document register with their role and authority. |
| Research and reviews | `docs/research/` for sourced research; ignored audit/recovery outputs for dated owner assessments, linked from this guide. Donor source is external reference evidence and must not be represented as this application's implementation. |
| Frozen evaluation data | `evaluation/`; keep measured synthetic results separate from natural owner-task acceptance. |
| Agent procedures | Public task-triggered procedures in `.agents/skills/`. Repository memory, working state and client configuration have separate privacy/ownership rules. |
| Private continuity | `.agents/memory/` and `.agents/working/`; never publish or copy to another project by default. |
| Recovery and outputs | Existing ignored recovery, build, release and test-output locations. Preserve recovery; generated artifacts are not alternate source trees. |
| Drafts and old snapshots | Preserve their current locations until exact destinations are approved. Classify before moving; never bulk-ignore unfinished application code or delete from a filename guess. |

A consequential move has an exact old-to-new list, caller/import/package checks,
original hashes, a preview, an approved destination, an atomic apply receipt and
reversal. No move is accepted until behavior and public links still work.

### The repeatable development loop

- Identify the user-visible outcome and the smallest affected execution path.
  Use one current task; record dependencies and parked work rather than
  branching invisibly into another project or experiment.
- Check the existing formatter and lint rules. Run focused regressions for
  behavior changes, then the appropriate broader gate at a milestone. Formatting
  alone is not proof of correctness, and focused green checks do not mean full CI
  is green.
- Measure a slow path before optimizing it. Compare the same input and preserve
  the resulting file set or behavior. Prefer a contained change before a new
  service, dependency, language or architecture.
- Distinguish saved preferences, deployment receipts, canonical disk binaries,
  running processes, MCP responses and actual client behavior. Installing a new
  binary does not replace an already loaded process. A `(deleted)` executable
  after atomic replacement is an old open inode, not proof that the install
  failed.
- Close each tranche with what changed, what failed, what remains unverified and
  one next action. Update the ledger/frontier and save a factual checkpoint. Do
  not relabel a failed gate, broaden ignores or raise a complexity baseline to
  manufacture a green result.

### Before public GitHub publication

Review the dirty and untracked source in coherent units, preserve the current
working build, and make the tracked snapshot sufficient to reproduce it. Do
not use `git add .` as a classification step. Separately verify public-artifact
privacy, licensing/provenance, link completeness, Linux and Windows package
contents, clean-machine installation, fresh advertised clients and user-visible
behavior. Public readiness is a later explicit decision; a private working tree
and a release archive have different inclusion rules.

## Keep retrieval and tool use small

Three different things consume context: tool definitions supplied by the host,
tool results returned to the model, and accumulated conversation history.
Concurrent execution alone does not determine how much is injected.

1. Start with the exact repository and a bounded current-request packet. Use
   `episodic` for current work, `core` for durable repository facts, or `source`
   for implementation evidence; broaden to `all` only for a named cross-surface
   gap. Follow the returned evidence pointers rather than loading every tier.
2. Discover tools on demand where the client supports deferred tool loading.
   Keep only frequently used tools immediately available. AnisGuard cannot
   force a host to unload definitions or enable a provider feature.
3. Run independent inspections together when useful, but filter results in code
   before returning them to chat. Store full inventories and receipts as local
   artifacts; return the relevant rows, counts and unresolved evidence gaps.
4. Ask for additional branches only to resolve a named gap. Do not call every
   tool or repeat complete status dumps each turn.
5. Treat historical records as history. Current retrieval follows corrections
   and supersession links; explicit historical questions retain the original
   evidence alongside its correction.

The current pinned Deep setting permits up to 20 evidence blocks. The actual
curated-memory probe returned 23–35 KB per query, including roughly 10 KB of
framing and metadata. Scope selection and filtering matter even when a result
is within its byte cap. These are local measurements, not provider token bills.

This matches [OpenAI tool search](https://developers.openai.com/api/docs/guides/tools-tool-search)
and [Anthropic's tool-use guidance](https://www.anthropic.com/engineering/advanced-tool-use):
defer definitions when supported and keep large intermediate results outside
model context. Local JSON byte counts are not measured provider tokens.

## Measure actual response usage

Use `.venv/bin/python scripts/audit_codex_session_context.py SESSION.jsonl
--usage-csv OUTPUT.csv --response-limit 10` with an actual Codex session file.
The output reports provider-recorded usage by response ID, cached and new input,
output, reasoning where recorded, compaction boundaries, and the reported
context window. It exports metadata, not message or tool contents.

Repeated input across responses is cumulative work, not unique retained text.
Reasoning is a subset of output where reported; do not add it twice. Dollar
cost, unrecorded retries and host tool-definition tokens remain unknown. The
closeout snapshot includes 249 recorded responses (archived local recovery record: `.codex/recovery/20261012T-repository-order-and-context/per-response-usage-final.csv`).
The earlier 129-response snapshot remains preserved with the context-growth
analysis; neither snapshot includes subsequent responses or every child session.

## Older versions and feature continuity

The filesystem discovery summary (archived local recovery record: `.codex/recovery/20261012T-repository-order-and-context/discovery/system-inventory-summary.json`)
records scan limits, inaccessible locations, candidate copies, archive hashes,
and purpose-by-purpose comparison. The separate historical checkout and
selected archives supplied provenance, not a replacement application.

Earlier project-tree, launcher, Lite and health-monitor purposes map to current
ledger capabilities R03, R04, R05 and R07. Their remaining gates stay visible.
An absent old filename does not establish a missing feature, and obsolete
unsafe overwrite paths are not restored merely for completeness. No foreign
repository memory or configuration is consolidated into this checkout.

## Validate a change

Use the existing `.venv`, run focused tests for the changed path, and run a
broader gate at a completed phase. `pytest` uses the maintained test scope;
`scripts/ci.sh` keeps the canonical development checks together. Validate
generated views with `scripts/generate_capability_docs.py --check`.

Consequential changes have previews, original bytes, hashes and reversal
receipts. Recovery material remains in place; it is not a cleanup target.
