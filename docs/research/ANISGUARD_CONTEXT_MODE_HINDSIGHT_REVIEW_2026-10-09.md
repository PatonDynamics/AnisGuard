# Context Mode and Hindsight: AnisGuard comparison

Reviewed 9 October 2026, UTC. This closes the owner's bounded
research detour and records candidates for later experiments. It does not
qualify either upstream runtime or replace the existing liaison work.
Current task and implementation state remain in `capability_ledger.json`.

## What they share with AnisGuard

All three try to give an assistant useful context without repeatedly supplying
an entire repository or history. Context Mode concentrates on bulky tool
results and session continuation. Hindsight concentrates on extracting,
retrieving and reasoning about remembered information. AnisGuard combines
repository-bound source and conversation retrieval, reviewed memory lifecycle,
local context controls, recovery and optional client coordination.

| Area | Context Mode | Hindsight | Existing AnisGuard |
| --- | --- | --- | --- |
| Less material in the conversation | Processes tool output separately and returns selected results or search pointers. | Returns selected memories; more reasoning can consume additional model calls. | Bounded native evidence packets and exact-workspace conversation selection. |
| Retrieval | SQLite FTS5/BM25, heading/code-aware chunks, additional lexical ranking paths. | Semantic, keyword/BM25, graph and temporal retrieval with fusion/reranking. | Native BM25 plus bounded HeLa associations; direct lexical retrieval remains available. |
| Continuation | Session events and generated resume snapshots. | Persistent memory banks and derived observations/mental models. | Existing conversation catalogue, working frontier, liaison state and three repository tiers. |
| Boundaries | Client-specific hooks/instructions and execution policies need separate qualification. | Banks partition retrieval; authentication is a separate configuration. | Each native process binds to one exact repository; typed global workflow context is explicit. |
| Cost proof | Output-byte reductions and token estimates are distinct from provider usage. | Ingestion, reflection and refresh can add model use. | Local bytes, estimates, client-reported usage and billing remain separate. |

AnisGuard's current architecture and accounting contract are documented in
[the master source of truth](../ANISGUARD_MASTER_SOURCE_OF_TRUTH.md), particularly
code topology, native retrieval, memory architecture and honest accounting.
Storage health alone does not close its useful-answer acceptance gate.

## Versions and evidence

- Context Mode: commit `51a716fd2be075fc71610f876f44ea6895b46970`, package
  `1.0.169`; [pinned source](https://github.com/mksglu/context-mode/tree/51a716fd2be075fc71610f876f44ea6895b46970).
- Hindsight: commit `6d8b096786df335fc2cc1e5d6662092f0e1b8694`;
  [pinned source](https://github.com/vectorize-io/hindsight/tree/6d8b096786df335fc2cc1e5d6662092f0e1b8694).
- Live AnisGuard bootstrap/status answered for this exact repository with native
  version `1.11.1`, product `1.5.0`, healthy 3 + 3 memory and build provenance
  `generated_from_capability_ledger@2026-10-06.personal-source.1`.
- Selected upstream source and inspection receipts are retained under
  `.codex/recovery/20261009T-context-research/`. Upstream tests were read as
  evidence, not executed. Neither upstream was installed or started.

## Context Mode: the closest context-saving comparison

Its useful difference is **handling a large tool result before that result
enters the assistant's conversation**. Current execution code indexes output
above 102,400 bytes. With a stated retrieval intent, output above 5,000 bytes
can instead become previews and searchable material. AnisGuard's native
retriever already bounds its own evidence; it does not intercept every shell,
browser, external app or other MCP result supplied by a host. This distinction
defines a worthwhile complementary experiment.
[Execution and output selection](https://github.com/mksglu/context-mode/blob/51a716fd2be075fc71610f876f44ea6895b46970/src/server.ts#L1883),
[thresholds](https://github.com/mksglu/context-mode/blob/51a716fd2be075fc71610f876f44ea6895b46970/src/server.ts#L1979).

Its BM25 overlap is substantial. Heading/code-aware lexical indexing, multiple
lexical paths and rank fusion suggest selection experiments; they do not justify
replacing AnisGuard's native engine or existing associations.
[FTS5 indexes](https://github.com/mksglu/context-mode/blob/51a716fd2be075fc71610f876f44ea6895b46970/src/store.ts#L523),
[rank fusion](https://github.com/mksglu/context-mode/blob/51a716fd2be075fc71610f876f44ea6895b46970/src/store.ts#L1244).

Client support is uneven. The inspected Antigravity desktop adapter declares
its hook/context-injection capabilities unavailable. Codex's adapter declares
hooks but cannot modify tool arguments/output; its pre-tool formatter denies
or passes through. Upstream installation prerequisites and source claims do
not prove those hooks are loaded in either of the owner's active clients.
[Antigravity adapter](https://github.com/mksglu/context-mode/blob/51a716fd2be075fc71610f876f44ea6895b46970/src/adapters/antigravity/index.ts#L59),
[Codex adapter](https://github.com/mksglu/context-mode/blob/51a716fd2be075fc71610f876f44ea6895b46970/src/adapters/codex/index.ts#L309).

Do not adopt its execution permissions as an AnisGuard boundary. Its subprocess
inherits filesystem access and much of the parent environment after filtering.
Server-side command checks enforce deny patterns, cannot display ask prompts,
and some checks allow execution when resolution fails. The file-specific
project check explicitly allows that failure case. A subprocess is not proof
of operating-system containment or preserved provider approvals.
[Executor](https://github.com/mksglu/context-mode/blob/51a716fd2be075fc71610f876f44ea6895b46970/src/executor.ts#L438),
[environment](https://github.com/mksglu/context-mode/blob/51a716fd2be075fc71610f876f44ea6895b46970/src/executor.ts#L674),
[deny-only policy](https://github.com/mksglu/context-mode/blob/51a716fd2be075fc71610f876f44ea6895b46970/src/security.ts#L566),
[file boundary](https://github.com/mksglu/context-mode/blob/51a716fd2be075fc71610f876f44ea6895b46970/src/server.ts#L1164).

Two continuation details should also remain outside our design: its snapshot
options explicitly ignore `maxBytes`, and its session store has a latest
unconsumed-snapshot fallback. AnisGuard must enforce the complete response
bound and exact repository/session identity rather than assume a compact title
or recent record makes a packet safe.
[Snapshot options](https://github.com/mksglu/context-mode/blob/51a716fd2be075fc71610f876f44ea6895b46970/src/session/snapshot.ts#L29),
[snapshot fallback](https://github.com/mksglu/context-mode/blob/51a716fd2be075fc71610f876f44ea6895b46970/src/session/db.ts#L1068).

Its advertised reduction is an upstream workload result, not an AnisGuard
prediction. The inspected benchmark estimates tokens from bytes divided by
four; no provider-billing saving is established by that conversion.
[Benchmark method](https://github.com/mksglu/context-mode/blob/51a716fd2be075fc71610f876f44ea6895b46970/tests/ecosystem-benchmark.ts#L578).

## Hindsight: the closest memory comparison

Hindsight separates retaining information, recalling relevant evidence and
reflecting over it. Normal retention uses model extraction; its chunks mode
can skip extraction. Recall combines semantic, lexical, graph and temporal
paths, while reflection performs further model reasoning. This supports
better answers as a goal, but total ingestion/retrieval/refresh/answer cost must
be counted before claiming savings.
[Retention](https://hindsight.vectorize.io/developer/retain),
[retrieval](https://hindsight.vectorize.io/developer/retrieval),
[reflection](https://hindsight.vectorize.io/developer/reflect).

The best matching ideas are sourced observations that can become stale, and
cached answers to recurring questions that refresh when relevant evidence
changes. AnisGuard already has reviewed contradiction and supersession
transitions. Extend how those records affect retrieval; do not introduce
automatic durable beliefs, silently rewrite history or add memory tiers.
[Observations](https://hindsight.vectorize.io/developer/observations),
[mental models](https://hindsight.vectorize.io/developer/mental-models).

Preserve our stronger scope/packet boundaries. The default Hindsight tenant
extension accepts requests without authentication; its simple API-key variant
returns one configured schema. A named memory bank is not caller authority.
Its documented return-token limit counts memory text rather than all metadata,
and a top result can exceed that limit when nothing fits. Neither behavior is
an acceptable substitute for AnisGuard's exact repository and full-envelope
limits.
[Tenant implementation](https://github.com/vectorize-io/hindsight/blob/6d8b096786df335fc2cc1e5d6662092f0e1b8694/hindsight-api-slim/hindsight_api/extensions/builtin/tenant.py#L8),
[retrieval packing](https://hindsight.vectorize.io/developer/retrieval).

Document re-ingestion replaces outgoing memory units and invalidates dependent
observations in the inspected source. That is different from preserving
AnisGuard's original conversation material and reviewed historical evidence.
Borrow invalidation principles for derived views while preserving underlying
owner data. Its PostgreSQL/API/model stack also brings more machinery than
our current local native retrieval lane; installation resource estimates are
not measurements on the owner's hardware.
[Re-ingestion](https://github.com/vectorize-io/hindsight/blob/6d8b096786df335fc2cc1e5d6662092f0e1b8694/hindsight-api-slim/hindsight_api/engine/retain/fact_storage.py#L230),
[installation](https://hindsight.vectorize.io/developer/installation).

## Licensing and reuse

Context Mode currently uses **Elastic License 2.0**, not MIT. Its terms include
hosted-service restrictions, retained license-key functionality/notices and
modified-copy notices. General design ideas are recorded here; no upstream
implementation is incorporated into AnisGuard. Do not relabel copied ELv2 code
as AnisGuard MIT code.
[Pinned license](https://github.com/mksglu/context-mode/blob/51a716fd2be075fc71610f876f44ea6895b46970/LICENSE).

Hindsight's inspected repository license is **MIT**. Any future code reuse must
retain its notices and separately account for dependencies, model licenses and
service terms. Neither license is a security audit or permission to transfer
accounts, credentials, project bindings or memory.
[Pinned license](https://github.com/vectorize-io/hindsight/blob/6d8b096786df335fc2cc1e5d6662092f0e1b8694/LICENSE).

## Source Lens

**Source Lens** is the owner's friendly name for the existing REA-inspired,
read-only source inspection helper. Its current package remains
`@super-pleb/source-analysis`; no peer package, configuration or file is renamed.
It is not yet an installed AnisGuard capability.

The existing CLI inspected 14 selected Context Mode TypeScript files: 542,723
bytes, zero parser errors and zero fact omissions within that selection. It
reported import/export relationships and lexical process/file-write signals.
Coverage remains partial and `runtimeVerified` remains false. The retained
report is `.codex/recovery/20261009T-context-research/source-lens-context-mode.json`.
No target module or upstream script was executed.

Source Lens does not support Python. Hindsight's two selected Python modules
were separately parsed with Python AST and read manually without execution.
Their hashes and definition locators are in
`.codex/recovery/20261009T-context-research/hindsight-source-hashes.json`.
Neither method is an exhaustive vulnerability scan or runtime qualification.

## Small next experiments, after the original liaison work

1. Extend the existing **progressive observation disclosure** step with a
   repository/session-scoped result artifact, status, full-error evidence,
   immutable hash/locator and bounded relevant excerpts. Start with one
   AnisGuard-owned diagnostic or inspection path; do not introduce a generic
   code executor, background service or arbitrary-tool interception claim.
2. Improve the bounded continuation guide using existing conversation
   catalogue/frontier/liaison identifiers. Enforce complete packet bounds and
   exact session matching. Keep this generated view outside durable memory.
3. Extend existing **temporal correction provenance** with when an event
   happened, when it was recorded, its source and explicit correction links.
   Unresolved competing claims remain visible; current source and owner
   corrections outrank stale inference.
4. Evaluate small, reviewed orientation views with source hashes and explicit
   staleness. Invalidate only affected derived views; keep the native source
   fallback and existing three repository plus three global tiers.

These enrich existing T708 research steps, rather than create a replacement
brain or interrupt the original T711 qualification. Compare one variable at a
time after the current usefulness gate. Use matched tasks and total budgets,
including every follow-up lookup and any ingestion/refresh model work. Measure
answer correctness, source accuracy, lost error/negation evidence, stale claims,
foreign-scope refusals, complete response size, latency and memory use. Local
reductions remain local; provider savings need supported usage evidence.

## Future system map and return point

The owner stopped visual implementation and selected **React Flow as the
candidate for a future polished AnisGuard system map**. The original
[SVG](../../drafts/anisguard-system-map-2026-10-09/system-map.svg) and
[editable drawing](../../drafts/anisguard-system-map-2026-10-09/system-map.excalidraw)
remain the concept. Crossed marks in the sketch mean bidirectional arrows.

T712 records this upcoming work. Keep modular glass styling with opaque readable
content, distinguish conceptual links from tested connections, and preserve
the existing Project Map and every capability. React Flow is React-based while
the canonical UI uses plain JavaScript: decide the contained integration and
review dependency/license/package costs at implementation time. No framework
or dependency is adopted by this plan.

This research review is complete at the source/documentation level. Return to
T711: qualify an actual Antigravity-originated local Codex task through an
approved host route, then live cancellation/reconnect. Preserve the accepted
local proofs and all open usefulness/family gates. Paired machines, Windows,
reusable installation, provider-model identity and polished viewer acceptance
remain separate evidence boundaries.
