# A searchable library that learns what helps its user

Reviewed 22 October 2026. This records the owner's direction, current source
findings and the recommended implementation. It is not a second task list.
The active tranche and its acceptance remain in `capability_ledger.json`.

## The outcome

A new idea must survive the conversation. A completed task must leave a small,
searchable account of what changed and why. A later agent must be able to find
the applicable goal, decision, preference and evidence without being given the
whole history again. The user can inspect, correct, pause and forget learned
preferences. This must work for each installation's user, not depend on the
current owner's name or personal directory.

The owner clarified that the Meta reference means Instagram-style behavioural
recommendation. The approximate name "svgd6" has not been identified from a
primary source. It is not treated as an identified algorithm or dependency.

## Existing work that should be connected

| Existing part | What it actually does | Boundary still open |
| --- | --- | --- |
| Three repository and three workstation tiers | Store durable records; native retrieval reads eligible records in exact scope | Their presence does not prove that ideas or completed tasks are filed automatically |
| `conversation_insights.py` | Stages bounded reviewed questions, hypotheses, decisions, preferences, failures and open loops with source hashes/locators | A staged candidate is not yet durable memory; there is no complete candidate-to-tier writer |
| `memory_lifecycle.py` | Previews and applies receipted supersession, expiry and archival of existing records | It does not capture or classify a new idea or outcome |
| `context_controller_learning.py` | Keeps experimental episodes, reviewed conditional preferences and fitted examples; versions activation and reversal | This repository-scoped store is auxiliary application state, not a universal user profile or a memory tier |
| `context_controller_grounding.py` and meaning/learning modules | Fit sparse wording and context features; retain explicit current instructions | Existing meaning axes do not cover every requested coding-language/style habit; natural transfer remains unaccepted |
| `context_controller_circuit.py` | Compiles bounded categorical examples into a sum/product decision graph and queries conditional probabilities | A compiled untrained prior is not learned personal knowledge |
| Guarded plan reuse | Reuses a prepared plan while checking current dependencies | This is a different mechanism from the probabilistic compiler |
| Task-close preflight | Checks acceptance, a recorded revision, evidence fingerprints and review fields | Manual preflight alone does not file a durable outcome or prove historical ledger provenance |

The compiler has not disappeared from the build. `ControllerLearning` feeds
reviewed examples into `compile_circuit`; the implementation matrix and the
existing controller milestone describe its engineering qualification. That
qualification does not close ordinary-work usefulness or owner acceptance.

## Six shelves, several ways to find a record

Scope answers **where the record is allowed to apply**. Tier answers **how it is
retained**. Priority and subject are separate fields.

| Scope | Core | Episodic | Archival |
| --- | --- | --- | --- |
| This repository | Reviewed stable project facts, goals and decisions | Recent evidenced work, decisions and outcomes | Preserved older or superseded project records |
| This user's workstation | Reviewed reusable workflow preferences and machine facts | Reviewed cross-project workflow events and changes | Preserved older workstation records |

Global retrieval currently accepts only typed `system_workflow` records.
Project plans, source facts and raw conversations stay out of the global tiers.
Current global core/archival writer gaps must be implemented and qualified
before the UI offers those writes. Work on the repository loop does not grant a
global promotion or make all six writers complete.

An idea can be long term and still repository-scoped. An urgent task can depend
on an old archived decision. Neither urgency nor age gives a record permission
to cross a repository or user boundary.

The library should provide views for ideas, goals/visions, active work,
completed outcomes, decisions, preferences and history. These are filters over
the existing shelves, not extra memory tiers or duplicate editable task lists.
The master task register stays authoritative for task state.

A completed outcome should enter this searchable library immediately. It may
remain in recent episodic memory before the retention policy moves it to the
archival tier. Completion is the work's state; archival is its storage lifetime.
Both remain recallable, with explicit tier selection and scope.

Each record needs a stable ID; profile and repository scope; tier; record type;
parent goal/task where relevant; state and time horizon; source locator and
content identity; observed time; review status; conditions and exceptions;
supersession/contradiction links; and evidence pointers. A file's physical path
and logical labels must remain separate so that classifying it does not break
imports, links or provenance.

```mermaid
flowchart LR
    A[Idea or work outcome] --> B[Source-linked candidate]
    B --> C[Review meaning and scope]
    C --> D[Write to an existing memory tier]
    D --> E[Native retrieval and library view]
    E --> F[Useful, corrected or rejected outcome]
    F --> G[Reviewed preference and model update]
    G --> E
    D --> H[Receipted supersession or archive]
    H --> E
```

## The literal learning algorithm

The useful part of Instagram's approach is an event-to-recommendation loop:
retain a perpeer's recent and lasting signals, retrieve plausible candidates,
rank them for the current situation, and update from outcomes. Meta documents
[multi-stage Instagram Explore retrieval and ranking](https://engineering.fb.com/2023/08/09/ml-applications/scaling-instagram-explore-recommendations-system/)
and [ordered behavioural event modelling](https://engineering.fb.com/2024/11/19/data-infrastructure/sequence-learning-personalized-ads-recommendations/).
These are families of models, not one verified "svgd6" algorithm.

For AnisGuard, the target is correct useful work and retained intent. Reading a
record or spending time in a conversation does not by itself establish that the
record helped. Record explicit usefulness, rejection, correction and actual
task outcome separately; missing feedback remains unknown. Meta's later
[user-feedback work](https://engineering.fb.com/2026/01/14/ml-applications/adapting-the-facebook-reels-recsys-ai-model-based-on-user-feedback/)
is a useful reference for separating reported value from engagement signals.

The first implementation should extend the present reviewed-learning boundary:

1. Retrieve candidates using current native keyword search, eligible graph
   relationships and any separately qualified semantic representation.
2. Build a bounded feature record: task/goal relevance, source identity,
   current/superseded state, record type, explicit preference applicability,
   conditions/exceptions, recency and reviewed outcomes. Keep hard scope and
   authority checks outside the learned score.
3. Compare an explicit-rule baseline with a small regularized ranking model.
   For a reviewed useful record `g` and rejected record `b` in the same situation,
   one concrete candidate is `s(r) = theta dot features(r)` trained with
   `log(1 + exp(-(s(g) - s(b)))) + lambda * ||theta||^2`.
   This is a proposed pairwise ranking algorithm, not a claim that this new
   ranker has already been fitted or deployed.
4. Keep examples, user profile, conditions, feature schema and model versions
   bound together. Evaluate a correction on later tasks without using their
   future answers during fitting. Compare against existing rules and sparse
   learners before adopting new defaults.
5. Compile repeated supported conditional decisions through the existing
   compiler/guarded-plan paths where that measurably helps. Later sequence
   models can be compared against the existing bounded temporal methods once
   there is enough reviewed sequential evidence.

For example, "prefer Rust on a measured hot path, preserve functioning Python
orchestration" is one conditional preference with an exception. It must not
become an unconditional rule to rewrite every Python module. The current user
instruction outranks an inferred habit. Action permission is never learned.

This requires a structured preference database, but not a second unconnected
store. Extend the existing reviewed records and model state, then build a
rebuildable catalogue over them and the six tiers. Any later SQLite/vector
index is a derived index with an explicit source revision; it is not a seventh
durable memory tier. A shared computer also needs an actual profile boundary:
conversation handles are not user authentication and must not merge people.

## What to borrow from filing systems

| Reference inspected | Useful mechanism | AnisGuard decision |
| --- | --- | --- |
| [TagSpaces metadata](https://github.com/tagspaces/documentation/blob/70c9614a5f4f24ca3ed3d00751da1bad770b376f/docs/tagging.md) | Searchable tags can live beside files without changing filenames | Use stable record IDs and metadata; preserve source paths |
| [Paperless matching](https://github.com/paperless-ngx/paperless-ngx/blob/232f9c8dcc55da70aa6ee61bda3ca3dc8a91fe13/docs/advanced_usage.md#automatic-matching) | Learn filing labels from corrected, reviewed documents; allow an unmatched result | Keep an inbox/review boundary, negative examples and abstention |
| [Paperless classifier source](https://github.com/paperless-ngx/paperless-ngx/blob/232f9c8dcc55da70aa6ee61bda3ca3dc8a91fe13/src/documents/classifier.py) | A confidence cutoff can decline a classification | Uncertain scope or label stays pending; never force a global preference |
| [Meta FAISS](https://github.com/facebookresearch/faiss/blob/7834abae4f86839f2220dc88fb7b3403d2bb5e00/README.md) | Efficient C++ search over already-produced vectors | An optional search implementation; it does not create meaning or learn preferences by itself |

No upstream code or dependency was copied or installed in this review. These
are mechanism references. Runtime, hardware, licensing, Windows and packaging
qualification remain necessary before any later adoption.

## Sorting this project

The bounded file inventory records 635 visible nonignored paths, including 113
root files. It excludes private recovery, raw memory, dependency/vendor trees
and caches. Its exact scope and content fingerprints are in
`.codex/recovery/20261022T-grand-library-review/FILE-INVENTORY.json`.
This is a file inventory, not a claim that every module was semantically audited.

Eleven visible Markdown files were missing from the document register,
including the host-route contract, whole-build map, optional CLI guide and
progress procedure. Registering their role and authority is an immediate
organization repair. The new library review is registered alongside them.

Nine exact-content groups were found within the hashed portion of that
inventory. Byte identity does not establish disposability. The Source Lens
licence copies have separate distribution consumers, and root/script CLI pairs
can be implementation-plus-wrapper rather than duplicates.

Keep one canonical source location for each module and generated view.
`ui/`, `tests/`, `scripts/`, `docs/research/`, `docs/progress/` and private recovery
already have distinct jobs. A future root-to-package source move must bind each
old/new path and update imports, both platform launchers, packaging and source
maps together. Prepare that exact migration before asking for the required
destination approval; do not move files merely to make a tree look smaller.

## The next complete product slice

Prove one real reviewed record through capture, exact-scope episodic write,
native retrieval, corrected/superseded state and receipted archive retrieval.
Connect that path to completed-task filing and the visible library before
calling it automatic. Preserve the original receipt and every source pointer.
Then extend the same contract to ideas/goals and reviewed global preferences,
with per-user controls and an explicitly verified writer for each shelf.

The API receipt-gate repair and document registration are completed engineering
work only when their checks pass. They do not complete this larger library
slice, prove learned personal usefulness, or close T708.
## 22 October follow-up: source atlas, bounded retrieval, and scoped automation

This dated design records the document audit and expanded owner direction. It
proposes behavior; it does not claim an atlas, CLI roles, unattended cleaner,
coordinator, or provider adapters are implemented. The original review remains
intact.

### What the audit establishes

The generated register lists 86 documents in ten roles. 52 are current-classified:
canonical registry 1, generated current-state 9, specialist contracts 27,
canonical narratives 2, release gate 1, and current plans 12. The other 34 are
historical evidence 24, historical handoff 4, superseded snapshots 4, and
foreign-project evidence 2. These are role counts, not live index membership.

The native builder indexes eligible files, including Markdown, under the bound
repository and applies path/filename exclusions; it does not read the register
as its index list. The manifest has only aggregate fingerprints. Some documents
are hard-excluded, while history, generated views, and pinned external material
may be indexed and role-ranked. Low ordinary-query priority is not hard
exclusion; explicit paths remain navigable.

No complete compressed catalogue of relevant project Markdown exists today.
The register gives document purpose and authority; the master source of truth
summarizes architecture; conversation insights stage source-linked candidates;
and the Python compressor shortens a query's returned evidence. None is a
persistent summary of the repository's Markdown set. The conversation
catalogue is metadata and is excluded from ordinary source indexing.

One live exact-scope call reported packet budget 50%, deep profile,
`max_focus_files=20`, `max_candidates=96`, `max_bytes=49152`, and
`legacy_default_pinned`. One query returned 20 unique excerpts; its complete
tool text, including metadata, was 33,062 characters. This is an observation,
not a benchmark. Current source maps the same 50% to Balanced/eight files, so
reconcile the runtime and generated contract identities before changing limits. The
loaded native query schema lacked `active_file` and `top_k`; Source Lens graph
was not connected to retrieval. The experimental controller can retrieve up to
12 candidates per query and accumulate candidates across several queries without
a pool-wide bound. Final selection is capped at 12; fetched and emitted counts
are different limits.

### Proposed source-linked document atlas

Generate a derived atlas for selected relevant Markdown, scoped by verified
user/profile and repository. Each section keeps its repository scope, relative
path, register role/purpose, heading and line range, concise main points,
conditions, exceptions, negations, unresolved claims, source hash and observed
revision. Full Markdown remains authoritative. A missing or changed hash makes
the summary stale until rebuilt; stale summaries cannot serve as current
evidence. A conversation handle alone is not user authentication.

Label historical, generated and external material; make it opt-in for ordinary
work and reachable by explicit path/history query. Do not turn raw chats into
atlas documents or memory dumps, or include secrets or another repository's
project facts. The separately selected historical extraction planned below
produces source-linked records with review and scope; it preserves original
conversations as evidence. The atlas is a rebuildable
catalogue and a view over the six memory shelves, not another tier or task
register. An explicitly reviewed idea, goal, preference, or outcome can enter
an existing tier with source links and lifecycle state; retain review,
supersession and archive receipts with that record.

### Bounded retrieval and CLI roles

Determine eligibility from direct, auditable source/record links before ranking
and caps. Do not guess graph edges from similar wording, pad quotas, or bury a
direct correction under repetition. Keep current owner authority outside learned
scores. Put relevant goals/preferences/document links in a separate tiny
qualified bucket. Broader traversal requires explicit, audited expansion.

The earlier proposal specified five emitted items and ten overall. The later
owner correction supersedes that ceiling: five-to-ten is normal, and verified
incoming/outgoing or source-bound historical-use connections may expand it.
Deduplication, candidate-work, byte, excerpt and page bounds still apply, with
explicit omissions. These control evidence additions, not host conversation
context, tool definitions or provider billing. The earlier live native packet
setting is separate from the optional library's new controls.

A future CLI may expose `checker` (source-backed findings/gaps), `scribe`
(source-linked drafts, no approval), `librarian` (existing reviewed,
receipt-backed lifecycle transitions), and `cleaner` (configured targets only).
The existing liaison is the proposed coordination surface for these roles on
the scoped retrieval path; this integration is not implemented. It cannot grant
provider or memory-write authority. YAML may describe settings; it is not
learning or enforcement.

### Scoped writes and global coordinator

The owner authorizes unattended cleaning writes only within selected scopes and
policy. Require a developer/global-launch toggle, actual user profile,
selected repositories, provider/model per role, write/clean targets, and
per-repository inherit/disable settings. A conversation override may narrow but
must not silently broaden persistent scope or permission. Toggle-off stops new
and queued work, requests in-flight cancellation and reports uncertain state; it
does not silently undo completed writes. Every write still uses preview,
pending receipt, atomic apply, post-hash verification and receipt-led reversal.

Recommended starting point: reuse the existing three global system/workflow
tiers with the three repository tiers. The owner also raised separate
coordinator memory; its scope and placement remain undecided. Decide explicitly
whether profile/role namespaces in existing tiers suffice or a separately
authorized design is needed; do not silently create or reject a tier. Keep
project facts and source summaries in their repository. Global memory remains
typed system/workflow only. Namespace jobs by verified profile and role;
queues/status/receipts are auxiliary state. A filtered global-core playbook
probe returned zero eligible records, not proof that all global memory is empty.
The live native health report marks ordinary global-core writing and global
archival retirement unavailable; this is a live-path gap, not proof that every
source-level lifecycle operation is absent.

All modules may emit typed observations, but only reviewed, accepted feedback
with provenance and conditions trains the existing learning path. Captures,
counts, inferred links, rejected candidates and cleaning actions are not positive
examples. Do not duplicate plans or leak secrets/repository facts globally.
Reuse the existing compiler only after its inputs and ordinary-work behavior
are demonstrated. No new model is claimed; action permission is never learned.

### Provider and acceptance sequence

Codex's current executor is read-only; Gemini and Argon adapters are not
implemented. An app-local `agy` executable exists; standalone `agy` is absent
from PATH and role dispatch is not connected. Gemini CLI 0.42 is installed,
authentication unknown. These observations do not prove readiness.
Antigravity's [headless CLI documentation](https://antigravity.google/docs/cli/headless/)
describes model selection and JSON results; workspace writes are default and a
soft-deny may exit zero, so exit status alone is insufficient. Google's
[Argon announcement](https://www.antigravity.google/blog/gemini-4-argon-in-google-antigravity)
and Anthropic's [model overview](https://platform.claude.com/docs/en/models/overview)
identify model options, not local adapters or authorization. Adapters must
inspect structured results and verify resulting source state.

1. Reconcile the live packet response with generated mapping; prove direct-edge
   eligibility, source locators and any supported query controls at the actual
   entry point.
2. Continue the existing T708 next action: save one reviewed source-linked
   candidate to native episodic memory, read it back, apply receipted
   supersession/archive, and retrieve archived history. Keep its natural-use,
   correction-transfer and owner-acceptance gates open.
3. Build the selected-document atlas; test hashes, line locators, stale
   invalidation, role labels and explicit history/panorama access. Do not treat
   the 86 register entries as index coverage.
4. Add CLI roles over the same native path; test normal 5/10 allowances and verified expansion,
   pre-ranking edge filters, deduplication, work/byte bounds and abstention.
5. Add scoped coordinator settings/adapters; test repo isolation, typed global
   context, toggle-off and cancellation reporting, and receipts for every write.
   Qualify each provider separately; Codex read-only is the only established
   connected executor here.
6. After reviewed examples accumulate, compare existing learning/compiler paths
   with a rule baseline on held-out tasks. Require usefulness, correction
   transfer, scope isolation and owner acceptance before defaulting to learning.

This follow-up clarifies design without creating a roadmap, task status,
denominator or completion claim. T708 remains open until actual-path evidence
and required acceptance close it.


## 22 October implementation: per-repository source dossier library

The later owner correction supersedes the hard-ten proposal above. **Five to
ten is the normal allowance, not a cap that hides a real eleventh connection.**
An active-file query may expand for verified incoming/outgoing static links and
source-bound, explicitly reported historical use. A byte allowance and page
size still bound delivery; totals, omissions and the next offset must remain
visible. An unrelated lexical match cannot enter an active-file packet just
because its words match. Static candidate links remain distinguishable from
verified static links and from runtime use.

### Storage and compression

`repository_library.py` creates one owned SQLite database at
`.agents/library/repository.sqlite3` in a selected repository. It inventories
first-party source and Markdown, records source hashes and line locators, stores
extractive dossiers, and keeps source-linked graph findings and packet history.
The original files remain where they are. Dependency trees, secrets, private
memory, recovery material and generated output are excluded with reasons.
Unsupported analysis is reported as unknown; a file dossier does not prove
complete dependency coverage.

There are two different kinds of compression:

- **Reading compression:** extractive summaries retain selected original lines,
  declarations and headings with locators. The context pyramid means overview,
  then module dossier, then exact source excerpt. This reduces what the agent
  reads, but selection is lossy: the summary cannot replace the complete file.
  Negations, numbers and source evidence need explicit checks.
- **Storage compression:** zlib stores source bytes reversibly inside SQLite.
  Decompression must reproduce the recorded source hash. This implementation
  choice saves stored bytes; it does not itself save prompt tokens or prove
  lower provider bills. The earlier Python reference used TF-IDF sentence
  selection; the established native memory path uses BM25 and declaration-
  anchored packing. Neither has been silently replaced by a new learned model.

### Real consumers and optional operation

`repository_library_controls.py` is the shared HTTP/MCP gate. The app setting
`repository-library-mode` and each selected repository's
`repository_library_mode` both support `off`, `manual`, and `auto`; the more
restrictive choice applies. Defaults are off. Off preserves stored bytes and
prevents new content operations. Manual permits explicit build/query actions.
Auto rebuilds a stale/missing library on a query through the same receipted
build path; it does not launch a background watcher. Mode changes and reversal
use hash-bound previews and receipts. Installers offer the selected-repository
choice without sweeping other repositories or turning on providers.

The Project Map's Repository Library panel uses the real `/api/repository-library`
status, build, dossier, query, reported-use and settings routes. It shows source
identity, freshness, coverage limits and omissions. Source Map opens only
manifest-bound source; Markdown and unsupported files retain exact dossier
locators. The PowerShell fallback server reports this feature unavailable with
HTTP 501 rather than fabricated data. Linux/Python qualification does not prove
Windows acceptance.

The candidate native MCP and Python gateway expose
`repository_library_inspect`, `get_repository_dossier`,
`query_repository_library`, and `record_repository_library_usage` through the
same controls. The current stable chat binary is preserved. Source implementation
and a tested candidate do not prove that an already-running chat loaded new
tool definitions; fresh-client qualification remains a separate boundary.

Source Lens now projects the already-pinned REA static analyzer's application
findings into `derived_packets` and per-file `application_analysis`, carrying
source path, hash, line range, engine pin, status and limitations. It does not
invent call edges from findings or infer runtime execution. A stale source graph
cannot supply current relationships. Recorded packet delivery is operational
lineage; reported use requires an explicit source-bound record and is not a
correctness verdict, accepted preference or training reward.

### Comparison with primary upstream projects

This is a design comparison, not a replication of upstream performance claims.
No new upstream library is installed by this tranche.

| Primary project | Useful mechanism | Applied here / remaining distinction |
| --- | --- | --- |
| [Microsoft GraphRAG](https://github.com/microsoft/graphrag) | A graph-based transformation/indexing pipeline for targeted context | Reuse current source graph and provenance instead of introducing another graph store. Its current README describes a research project largely in maintenance mode; popularity is not deployment evidence. |
| [LightRAG](https://github.com/HKUDS/LightRAG#about-lightrag) | Author-described graph/detail retrieval, incremental updates and document-aware chunking | Source hashes, graph/currentness checks and bounded module detail address the same maintenance problem. This local library uses deterministic source analysis and SQLite search, not LightRAG's embeddings/LLM extraction. Fast incremental indexing is a further measured optimization, not claimed from a full rebuild. |
| [RAGFlow glossary](https://github.com/infiniflow/ragflow/blob/main/docs/references/glossary.mdx) | Chunks carry source, location and metadata; citations return to evidence; BM25 may combine with vector search | Every dossier/packet retains exact provenance and stale checks. This tranche adds no vector service, and lexical retrieval is not claimed to understand arbitrary paraphrases. |

Primary file excerpts and GitHub blob identities are preserved in
`.codex/recovery/20261022T-repository-library/UPSTREAM-COMPARISON.json`.
Actual qualification, timings, coverage counts and remaining acceptance belong
in that recovery lane's result and the canonical dated progress log.

### Remaining parent outcome

This database is an auxiliary source library, not a seventh memory tier. It
must not promote raw conversations, overwrite reviewed decisions, move files,
or merge repository facts into global workflow memory. Reviewed native
save/readback/archive, ordinary-work usefulness and correction-transfer checks,
conditional behavior learning, optional CLI adapters and owner acceptance keep
their original gates. This implementation does not close all of T708.

## 23 October plan: deferred historical library population

**State: planned, inactive.** The owner requests a later, linear part of the
existing library programme, not population during this planning turn. Apply the
conversation-audit discipline to recovering missed ideas, issues, decisions and
conditions across supported conversation sources, including Antigravity as well
as Codex, selected Markdown and other relevant material. Build a reusable process
for any installation's user and selected repository; personal paths below are
evidence for this development session, not product defaults.

The aim is to recover useful points of context into the final searchable brain.
An unimplemented idea remains a discoverable idea; absence from today's code is
not permission to discard it or describe it as completed. An older proposal or
assistant claim is not automatically an active owner instruction. Preserve the
source, its meaning and its disposition together.

The canonical deferred step is
`completion_programme.current_implementation_tranche.steps` entry
`deferred_historical_library_population`, under T708. The following stages are
its implementation order. They do not advance the current coding frontier,
close any master task, or replace the existing owner outcomes.

### Start gate and linear stages

| Stage | Work and required result | Gate before proceeding |
| --- | --- | --- |
| 0. Finish the foundations | Qualify stable exact-scope context support and meaning/correction preservation; complete the existing single-record native save, recall, supersession, archive and archived-recall loop; qualify user/repository controls and source-linked library views. | Actual loaded-client and writer/recall evidence on the selected supported platform. The current client reload and ordinary-work gate remain open; tests or healthy storage alone do not close them. |
| 1. Select and inventory | The user selects their profile, repository and exact source roots/imports. Inventory supported Codex/Antigravity conversations, selected Markdown and other supported formats through adapters, with immutable source identity, hash/version, timestamps, roles, scope and readable/unavailable status. | Show coverage, exclusions, estimated work and resource limits before the user starts that job. Ambiguous ownership and unsupported/encrypted/unreadable formats stay explicit; do not assign them to the current repo by similarity. |
| 2. Audit and extract batches | Read selected eligible source units systematically, using resumable chunks with enough surrounding text to retain meaning. Extract ideas/goals, constraints, preferences, decisions, failures, unresolved work and evidenced outcomes; preserve original conditions and correction chains. | Each eligible unit has a disposition and source locator. A partial read, context-window cutoff or unavailable archive is not complete coverage. The process reports skipped, failed, stale and remaining work. |
| 3. Reconcile and stage | Link duplicates without flattening distinct scopes, times or exceptions. Distinguish owner requests, quoted material, assistant proposals, hypotheses and verified results. Compare claimed work with source/receipts when needed; keep unverified claims and unresolved conflicts labelled. | Source-linked candidates retain their original prohibitions, thresholds, units, alternatives, actor and time/condition scope. A summary cannot manufacture permission, erase an exception or turn a future idea into the current task. |
| 4. Prove a small pilot | Use a selected historical conversation from each supported installed client and a Markdown example, including missed ideas and nuanced correction cases. Take eligible reviewed records through the actual native writer, library view, restart recall, supersession and archive. | Independently compare retained points with original source spans. Include ordinary-task recall, stale-decision rejection, exact user/repo isolation and rollback. Candidate counts or passing extraction fixtures are insufficient. |
| 5. Enable bulk population | Automate the same qualified path across the selected inventory in bounded, checkpointed batches. Show scanned/staged/accepted/rejected/conflicted/deferred/failed counts and remaining units; permit pause, cancel and resume without repeating unchanged work. | The selected review/write policy is explicit and qualified. Keep pending or conflicting material pending. No mass job starts from this design note, a remembered plan or ordinary chat startup. |
| 6. Verify and maintain | Retrieve the imported idea, its applicable correction and original evidence through ordinary coding and library views. On later runs process only new/changed source versions, invalidate stale derived records and preserve supersession/history. | Restart and retry are idempotent; changed sources, duplicate exports and selective reversal are covered. Report context usefulness and source fidelity separately from throughput and storage health. |

Only prerequisites that protect the selected path are required. An unrelated
Windows/family release gate or full learned model is not an invented prerequisite
for designing or qualifying this importer on a supported platform. Conditional
learning remains its own existing step; imported records are not training
examples merely because the population job accepted or retrieved them.

### Reuse the existing mechanisms and retain the distinctions

- Reuse T306 exact-workspace source discovery/adapters and T708's
  metadata/offset catalogue; extend them with an explicit batch-coverage cursor.
  Ordinary current-context sampling is bounded and cannot establish exhaustive
  history coverage. Do not increase normal-chat sampling or packet limits to
  simulate a bulk importer.
- Reuse T303 candidate schemas, source hashes/locators and reviewed transaction
  receipts, then the qualified native tier writers and `memory_lifecycle.py`.
  Today the importer does not automatically summarize/promote conversations;
  this plan adds that future integration rather than claiming it already works.
- Reuse the optional source dossier library for Markdown roles, section/line
  references, freshness and source lookup. Source catalogues, job queues,
  checkpoints and diagnostics are auxiliary state; the library remains a view
  over the existing three repository and three global tiers, not a new tier or
  duplicate task register. Native archive rotation is not Antigravity chat
  restoration and does not move or overwrite the original conversation files.

Every candidate needs a stable source-linked identity; user and repository;
source hash/version and precise turn/role or section/line references; record type,
priority and time horizon; exact conditions, exceptions and prohibitions;
attribution and evidence state; parent goal where known; links to conflicting or
superseded records; review/policy identity; destination tier and write receipt.
Preserve the original wording needed to check meaning. If one bounded record
cannot retain a condition, use linked source spans or records rather than
silently trimming it. A newest timestamp alone does not resolve a contradiction.

Automate inventory, extraction, duplicate proposals, checkpointing and eligible
filing. Keep review and write authority explicit at the selected user/repo/job
policy, with batch review where qualified; do not demand a manual prompt for
every context point. Existing explicit-review contracts remain in force until
the new policy is implemented and qualified. Uncertain attribution, contradictory
meaning or scope expansion goes to a visible exception queue. Automatic
extraction and association counts cannot approve their own learning or global
promotion. Global records remain eligible typed system/workflow context only.

Provide real Off/Manual/Automatic and start/pause/cancel/resume controls at the
app, user and repository boundaries. Off prevents new work and preserves stored
records; cancellation reports the last committed batch and any uncertain
in-flight work. Jobs use selected source roots, bounded CPU/memory/I/O/model
budgets and supported authorised providers; no always-running sweep, new paid
service or cross-repo copy is activated by planning. Keep source originals
unchanged. Reversal targets only that job's receipted writes and preserves later
owner edits, current records and valid incoming references.

Acceptance must expose source-level and unit-level coverage, omitted/unreadable
material, preservation of linked corrections and conditions, source revalidation,
retry/idempotency, user/repository isolation, meaningful native recall after
restart, archived recall, reversible writes and actual ordinary-task usefulness.
Do not infer source-reading completeness from a few top-ranked excerpts, or
context fidelity from a model's confident summary. This development's conversation
audit supplies failure examples; it is not a substitute for the importer's own
coverage proof or every future user's selection and scope policy.

### Conductor and Antigravity execution

Codex maintains scope, ordering, integration and acceptance; Antigravity can
inspect and implement bounded assignments with exclusive candidate paths,
baseline/preimage hashes, original conditions, positive and negative controls,
receipts and a precise return point. Codex independently checks the resulting
diff and actual consumer before accepting it. Scope expansion and stable-runtime
activation retain their existing preview/approval rules. The user can relay
these briefs in the existing Antigravity conversation; no unattended provider
or liaison execution is claimed by this manual workflow.

The next prepared assignment concerns the reported object-specific prohibition
bug, not population. Its reviewed brief and the Antigravity follow-up evidence
are in the clean coordinator's
`logs/anisguard-requirements-20261023/library-population-20261023/` and
`logs/anisguard-requirements-20261023/antigravity-followup-inspection.txt`.
Successful candidate work does not silently replace the approved frozen runtime.

## 24 October direction: owner-steerable developer learning

Status: owner-requested design intake and implementation guidance, not a claim
that automatic task interruption or general personal learning already works.
This extends T708/T714; T606 evaluates usefulness. The canonical current task,
next action, original acceptance and four owner outcomes are unchanged.

### Worldview: the developer directs; the engine adapts

AnisGuard should become a user-controlled context and learning engine. It should
recover relevant work, recognise the developer's conditional language and
methods, and improve evidence selection through reviewed outcomes. Coding
languages, architectural methods, dependency choices, tool and skill choices,
testing habits, explanation depth and performance needs are part of this goal.
An urgent request can change what matters now without losing the longer goal.
A preference is conditional evidence, not permanent permission or a personality
judgement. Task success and owner satisfaction are the objective; session length,
feedback volume and token reduction alone are not success.

The owner's request is broader than filing and broader than the present meaning
axes. It does not select a new model or approve an immediate default change.

### Separate authority, focus and learned ranking

1. Resolve the active instruction and authorisation boundaries. Repository,
   target, source eligibility and recovery checks apply before any learned score.
   The owner can explicitly change an authorised task or scope; a changed external
   target or binding still follows the existing exact-target preview/receipt path.
2. Track current focus separately from the durable parent task. “Fix this first”,
   “replace the old task”, “cancel”, “leave that paused” and “explain this error”
   have different effects. Quoted text and a pasted stack trace are evidence;
   they do not independently authorise edits or create an emergency task.
3. Use reviewed user preferences to rank eligible evidence for the selected
   focus. Current explicit instructions outrank inferred habits. A temporary
   interruption does not become a general preference without reviewed promotion.

These are responsibilities, not three new memory tiers. Preserve the existing
three repository plus three global tiers and their type/scope rules.

For example, a developer can interrupt a refactor with “Fix startup first.”
Preserve the refactor's acceptance and last verified action; select startup
source and tests for the interruption; then resume or offer the recorded return
point only if the latest owner instruction and source state still permit it.
Keep the required contract and recovery evidence available during the diversion.

### What exists and what remains to implement

| Surface | Current source evidence | Remaining behaviour |
| --- | --- | --- |
| Foreground wording | `context_controller_intent.py:17` and `:304` separate the current request and transient corrections from background. | Natural priority/intent qualification beyond literal cues. |
| Task guidance | Off/Reference/Linear and the guarded focus backend have candidate tests; new profile/focus MCP routes now exist in current source. | The 24 October profile review found handle-binding, persistence, recovery and learning-isolation blockers. Fresh-client qualification and host preemption remain unproved. |
| One-turn controls | `context_controller_config.py:345` freezes config overrides for one request. | Semantic focus changes are a different state transition, not an extra config flag. |
| Learned context | Existing reviewed fit/preview/apply, grounding, circuits and guarded plans are connected. Delivery1's repaired native fixture is qualified. | Expanded developer traits, ordinary owner use, longitudinal benefit and complete profile boundaries. |
| Library | Candidate native save/current/archive/supersession/reverse paths are tested; all removal paths now preserve colliding survivor IDs. | Ordinary owner-client filing, user views, correction transfer and ongoing usefulness remain open. |

Dated review: [24 October source repairs and remaining acceptance](../../.codex/recovery/20261024T055944Z-focus-delivery-review/REVIEW.md). The final focused phase passed 209 tests; this does not qualify the already-running client or close an owner outcome.

Later 24 October review: [human-profile and MCP delivery blockers](../../.codex/recovery/20261024T070915Z-profile-review/REVIEW.md). Profile folders and acknowledgements do not yet separate actual learning; repair the scoped route and persistence before qualifying a replacement client.

Repair recheck, 24 October: [remaining regressions and actual recovery probes](../../.codex/recovery/20261024T082914Z-profile-repair-review/REVIEW.md). Correctly selected people now have distinct capture stores, but the existing learning suite fails and real pending recovery, upgrade and identity paths remain unqualified. The selected 113-test pass does not close those gaps.

Extend existing task/scope-interjection records and the bounded controller task
projection. The focus record must bind an interruption ID, parent link,
repository/worktree, selected profile, conversation, owner source locator,
acceptance/return snapshot, pending operation, return policy and revision. Keep
short diversions out of the master-task completion denominator. Persist the
minimal authorised unfinished state for restart; rebuild temporary frontier views
from it rather than relying on an expiring frontier as the only recovery source.

Record “stop requested”, “safe boundary reached” and “operation reconciled”
separately. An MCP response cannot preempt a host or prove that a running command
stopped. Prevent the next unstarted action at the available host boundary, retain
receipts for in-flight work, and reconcile its outcome before restart/resume.
Nested diversions return in order; explicit replace/cancel invalidates the old
return. Recheck owner intent, source and focus revisions before resuming. Updates
need drift/concurrency refusal so two conversations cannot overwrite each other.

### What the learning algorithm should track

| Record | Useful fields and distinctions |
| --- | --- |
| Identity and situation | Selected human profile, repository/worktree, client, conversation, task/focus revision, language, module role, phase and active goal. A client/handle is not human identity. Unavailable fields remain unknown. |
| Conditional meaning | Preference or correction, source span, conditions, exceptions, expiry, confidence, review, supersedes/contradicts links and applicable scope. |
| Exposure and delivery | Eligible candidates, exclusion/omission reasons, policy/model/config versions, selected items, genuine choice probability or deterministic/unknown status, packet receipt and actual delivered source bodies. Unshown items are not rejected examples. |
| Observed use and outcome | Explicit owner feedback, accepted/revised/reverted changes, tool/skill use, tests and task outcomes as distinct observations with availability and provenance. Acceptance without review and test success are weak preference evidence. |
| Learning and recovery | Reviewed training set, feature schema, model/compiler/cache versions, activation/reversal receipt and later held-out correction use. A capture or co-occurrence is not training or benefit. |

Use the supported event entry points and selected collection controls; do not
invent host observability or silently sweep other projects. Keep local event and
feature indexes auxiliary and rebuildable, not another curated memory tier.
Existing reviewed collection/learning policy governs matching actions; routine
in-scope work should not trigger repeated ceremonial approvals. A new policy,
material scope expansion or unsupported observation remains explicit.

### What to borrow from recommendation research

| Primary evidence | Transfer into AnisGuard; proposed adaptation |
| --- | --- |
| [Meta Explore](https://engineering.fb.com/2023/08/09/ml-applications/scaling-instagram-explore-recommendations-system/) describes retrieval, ranking, reranking and precomputation. | Reuse native candidate retrieval; rank eligible evidence for the current situation; preserve mandatory facts during packing; prepare expensive structures outside lookup. This does not require adopting Meta's neural architecture. |
| [Meta sequence learning](https://engineering.fb.com/2024/11/19/data-infrastructure/sequence-learning-personalized-ads-recommendations/) records event streams, order, timestamps and event attributes. | Preserve a correction's circumstances and order. Start with bounded event records and existing temporal methods; a new sequence model is a later measured experiment. |
| [Vowpal Wabbit contextual bandits](https://vowpalwabbit.org/docs/vowpal_wabbit/python/latest/tutorials/python_Contextual_bandits_and_Vowpal_Wabbit.html) distinguish context, chosen action, choice probability and observed reward. Its [offline evaluation guide](https://vowpalwabbit.org/docs/vowpal_wabbit/python/latest/tutorials/off_policy_evaluation.html) evaluates alternative policies from logs. | Log eligibility, exposure, delivery and reviewed usefulness before experimenting. Exploration may compare eligible evidence in shadow mode; it never explores permissions or code mutations. Do not infer unseen outcomes or counterfactual benefit without support. |
| [Luo et al., 2018](https://proceedings.mlr.press/v75/luo18a.html) study contextual learning when distributions change. | Compare stable preferences, temporary intent and lasting corrections separately. An explicit owner correction acts immediately; statistical change detection is only a candidate aid for uncertain longer-term drift. |

The preferred first comparison is existing explicit rules and circuit/grounding
versus the already-proposed small regularized pairwise ranker, using the same
eligible candidates and total budgets. Justify another learner by measured gaps;
do not add a duplicate model because a recommendation system uses one. Keep
SVGD, Hamiltonian and other current method families as preserved candidates,
with separate objectives, source identities, measurements and adoption decisions.
Exact circuit inference does not establish correct meaning, calibrated confidence
or a useful reward objective. Measure wrong/stale intrusions, source/condition
fidelity, appropriate abstention, owner task success and cold/warm full-path cost.

### Delivery order and acceptance

Continue the existing ordinary-runtime/native-library delivery first; retain all
open T708 acceptance. Integrate related focus/feedback work where its real entry
point is touched rather than creating an unrelated parallel framework.

1. Finish the reviewed filing/current recall/supersession/archive/archived recall
   path and intended owner-client delivery, with restart/readback and reversal.
2. Add bounded focus transitions through existing task/control consumers. Prove
   urgent B during A, nested C, cancellation, explicit replacement, changed source,
   concurrent conversations and restart. Parent acceptance must survive; a stale
   or unwanted return must be refused or reconciled.
3. Extend typed conditional developer/profile feedback through existing reviewed
   learning. Test profile/repository isolation, explicit override, exception,
   correction, expiry and reversal. Invalidate derived models, prepared methods
   and caches when profile, focus, source, eligibility/config or correction changes.
4. Compare learned ranking in shadow mode against the existing baseline on
   preregistered tasks and held-out contexts. Log missing observations honestly;
   keep broad T606 paused until its required causal task is eligible.
5. Qualify useful ordinary work before default adoption or personal-build closure.
   Preserve existing packet/depth controls, frozen runtime rollback, platform and
   family gates. Historical bulk population and public release remain deferred.

This ordering is implementation guidance, not new accepted stages or a renamed
finish line. The dated Delivery1 review remains evidence at
[the review receipt](../../.codex/recovery/20261024T035053Z-delivery1-review/REVIEW.md).
The current continuation prompt is linked from the repository guide; use its
source hashes and the live ledger rather than treating this dated sequence as
permission to override a newer owner request.

