# AnisGuard relevance model

Status: T405 evaluation contract plus the provisional T402 `structural-v1` and
T403 `explicit-gap-v1` runtimes. Native retrieval keeps simple requests as one
query and splits only explicitly structured complex requests into a bounded,
deduplicated question set. A second retrieval is allowed only when the caller
supplies the preliminary marker, parent question, missing query, reason, and
cycle ordinal together. Automatic conversation-conditioned personalization and
automatic memory promotion are not runtime features.

## The plain-language model

AnisGuard needs to answer two separate questions:

1. **What matters for this turn?** This is relevance.
2. **How much of it may be assembled?** This is the evidence allowance.

The evidence slider answers only the second question. Increasing it must never
make irrelevant, foreign, stale, or unreviewed material relevant. A future
automatic mode should first choose the smallest useful evidence set, then fit it
inside the selected allowance.

The workflow profile is a developer-selected baseline envelope, not a rigid
answer template. Within that envelope, a later per-turn controller may use less
work for a straightforward request or request more justified exploration for an
ambiguous, high-risk, contradictory, or multi-hop task. It may never expand
action permission, repository scope, durable-memory promotion, or the hard
evidence ceiling.

## A developer ontology, not a hidden persona

For AnisGuard, an individual developer ontology means a small typed map of
work-relevant context:

- explicit intent and constraints from the current turn;
- bounded recent conversation needed to resolve phrases such as "that one" or
  "the safer way we agreed";
- the selected repository's current authority, source, tests, and recovery
  boundaries;
- the active auxiliary working frontier: goal, gaps, contradictions, and next
  action;
- reviewed developer workflow preferences and operating practices;
- observed machine, process, platform, and client facts;
- time, freshness, supersession, and historical/current distinctions;
- evidence roles and provenance-bearing relationships; and
- negative relevance: information that is personal but immaterial, unreviewed,
  foreign-scoped, stale, or contradicted.

This is not a psychological profile. It does not infer identity, temperament,
beliefs, or private traits. Reviewed preferences are ranking priors, not facts or
instructions. The current request may override a preference, repository
authority outranks it, and irrelevant personal information should be excluded
even when available.

## Candidate relevance pipeline

The target pipeline for T402, T403, and T606 is:

1. **Hard gates:** bind one repository; reject foreign paths, secrets, raw chat
   archives, ineligible global types, and permission escalation.
2. **Resolve the turn:** identify the requested outcome, references to bounded
   recent conversation, explicit constraints, uncertainty, and risk.
3. **Plan bounded questions:** `structural-v1` currently recognizes multiple
   non-empty lines, explicit list items, step markers, semicolon clauses, and
   multiple question clauses. It does not split an ordinary conjunction. The
   active workflow branch allowance is an upper bound, not a calibrated target.
4. **Build preliminary candidates:** combine lexical BM25, declaration/test relationships,
   current working-frontier pointers, selected repository tiers, explicit typed
   global context, and transparent HeLa associations.
5. **Plan an explicit evidence gap:** stop by default. Open one additional
   exact-scope branch only when the caller identifies an unresolved gap and all
   five fields match the preliminary request. Native code reports objective
   candidates, emitted evidence, provenance, and the stop reason; it does not
   decide semantic sufficiency, invent a query, persist cross-call sequence, or
   multiply HeLa learning for the follow-up branch.
6. **Rank utility:** score task fit, authority, freshness, evidence role,
   relationship support, contradiction, reviewed developer fit, and negative
   relevance. Keyword overlap is one signal, not the definition.
7. **Pack evidence:** deduplicate and preserve provenance, place the most useful
   evidence early, and stop at the independent evidence allowance.
8. **Explain:** report which relevance signals changed selection, what was
   excluded, whether another retrieval cycle is justified, and which behavior is
   merely a preference versus natively enforced.

No hidden scalar score should be presented as truth. The gold set records
facets, required evidence, forbidden evidence, and current execution readiness
so that each future ranking rule can be falsified.

## Current measured baseline

`evaluation/relevance_gold_v1.json` contains only synthetic tasks. It includes
lexical mismatch, multi-hop evidence, longer-file evidence, historical/current
conflict, HeLa association, scope rejection, concise-versus-research behavior,
conversation resolution, reviewed developer context, machine/client state, and
irrelevant-personal-context exclusion. Two executable T402 cases separately
prove that an ordinary conjunction remains one query and an explicitly
structured request is deduplicated into three stable questions. Three executable
T403 cases prove that no explicit gap stops, one complete gap opens exactly one
branch, and a supplied cycle beyond the active provisional profile cap stops
without the extra retrieval.

`scripts/evaluate_anisguard.py` executes the current native subset in a temporary
repository and emits aggregate results plus task IDs only. It does not persist
queries or fixture contents. The T402 report checks question identity,
provenance, boundaries, and stop conditions. The T403 report records only task
IDs and aggregate open/stop, candidate, emitted, and required-evidence counts;
it does not persist the query or caller reason. Controller-only cases remain
visibly unexecuted and cannot make a capability claim.

The first Day 4.2 source-built native baseline retrieved 11 of 13 required paths
(`recall_proxy = 0.8462`) with `MRR = 0.8571`, mean `nDCG = 0.8457`, no duplicate
files, and one deliberately irrelevant lexical match. The vocabulary-gap task
retrieved the keyword-matching audit-output file and missed the semantically
correct sanitizer and consumer. This is useful failure evidence: packet size was
not the problem; candidate relevance was.

These figures are one synthetic baseline, not stable product thresholds. Real
task replays, repeated runs, developer preference, latency distributions, and
fresh-client evidence remain required before numerical profile defaults can be
called calibrated.

## T606 context-utility calibration

The practical "Goldilocks zone" is not one universal token limit. The primary
measurement is one privacy-reviewed task version run under one execution
variant, client/model stratum, repository snapshot, and evidence allowance.
The required variants are a no-AnisGuard baseline plus Minimal, Focused,
Balanced, Exploratory, and Research. Only matched tasks can be compared; a
conversation, repository, or workspace summary must not hide a change of task,
client, model, build, or source state.

Each run records explicit availability for task success, relevant questions,
evidence recall, unsupported claims, repeated loops, local context bytes, tool
calls, wall latency, and structured developer preference. Local byte counts and
tokenizer-independent estimates remain separate. Provider input tokens are
nullable and may be recorded only when a client or provider supplies their
provenance; legacy cumulative compression telemetry is not task-level evidence.

Candidate zones are found after hard quality gates by comparing the Pareto
frontier: a run is useful only if another run cannot preserve or improve
success, support, and owner preference while using fewer bytes, calls, loops,
or time. T606 reports that candidate region but does not select a knee, change a
profile, or promote a numerical default automatically. Task-class and
repository patterns require matched repeated runs. Workspace-level learning is
limited to reviewed workflow preferences and never pools repository facts.

`evaluation/real_task_replays_v1.json` begins with one sanitized task derived
from the owner's current request. It stores no raw request, response, chat,
source body, credentials, reasoning, or free-text preference rationale. Until
that task has reviewed baseline and all-profile observations, the evaluator
must report `insufficient_matched_replays`; this pilot is a tracking contract,
not evidence that the Goldilocks zone or stable defaults have been determined.

## Research basis

- [LongMemEval](https://arxiv.org/abs/2410.10813) separates indexing, retrieval,
  and reading, and reports gains from round-level values, multi-key indexing,
  and time-aware query expansion. It also shows that compressing everything to
  isolated user facts can lose useful detail.
- [Adaptive-RAG](https://arxiv.org/abs/2403.14403) routes simple and complex
  questions to different retrieval strategies instead of imposing one fixed
  workflow.
- [Self-RAG](https://arxiv.org/abs/2310.11511) motivates selective retrieval and
  explicit checks for relevance, support, and utility rather than inserting a
  fixed number of passages.
- [HippoRAG](https://arxiv.org/abs/2405.14831) combines graph relations with
  retrieval to recover multi-hop evidence efficiently; AnisGuard's HeLa graph
  is a smaller transparent local adaptation, not a reproduction claim.
- [Personalize Before Retrieve](https://arxiv.org/abs/2510.08935) and
  [Learning User-Aware Recall](https://arxiv.org/abs/2607.00017) support using
  explicit user-conditioned priors in retrieval, while AnisGuard adds stricter
  provenance, review, scope, and irrelevance requirements.
- [Personalized Deep Research](https://arxiv.org/abs/2605.10530) motivates
  adapting exploration breadth, depth, and stopping to user context; AnisGuard
  restricts that context to reviewed work-relevant evidence inside an explicit
  profile envelope.
- [Generative Agents](https://arxiv.org/abs/2304.03442) demonstrates dynamic use
  of experiences and higher-level reflections. AnisGuard deliberately rejects
  automatic reflection or promotion as a substitute for reviewed evidence.

Research results are design evidence, not proof that AnisGuard implements or
reproduces these systems.
