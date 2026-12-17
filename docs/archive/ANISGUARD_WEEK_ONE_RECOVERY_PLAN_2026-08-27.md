# AnisGuard week-one product recovery plan

Date: 2026-08-27 UTC

Status: superseded sequencing snapshot. It records the August 27 recovery plan
and the origin of the day-numbered task structure, but it no longer selects the
next task. Current capability, completion, and task state lives only in
`capability_ledger.json`; `docs/ANISGUARD_MASTER_TODO.md` is generated from it.

## Outcome for the week

The week is successful if AnisGuard finishes with:

1. one validated capability, version, status, and task ledger;
2. an honestly wired developer-selectable workflow spectrum from extremely
   concise to research-depth exploratory work;
3. a crash-resilient working task frontier that does not become a fourth
   durable memory tier;
4. useful, bounded global system context with no repository-specific leakage;
5. HeLa participating deliberately in real retrieval instead of merely existing
   as an empty implementation;
6. a visible catalogue of active, dormant, historical, and third-party skills,
   agents, rules, workflows, hooks, plugins, and MCP servers;
7. professional lint, static-analysis, scheduled validation, and real-task
   dogfood evidence;
8. the current dirty worktree organized into accepted, reviewable commits only
   after its accumulated work has been classified and verified.

Open-source publication is a later explicit decision. The week prepares the
product for that decision; it does not publish, push, delete recovery evidence,
or silently alter user profiles.

## Starting boundary

Before these additive planning files, the repository was at HEAD
`06e472ef97eef87be728e6da806a6633ab404b10` with 42 modified/staged paths,
zero deleted paths, and 21 untracked paths. That pre-existing state belongs to
the user and remains unstaged and uncleaned.

The historical recovery evidence remains where it is: Git history and tags,
the backup branch, `.codex/recovery`, named USB/archive snapshots, the July
backup checkout, and rollout summaries. No wholesale restoration is planned.
Former features are recovered one purpose at a time on top of the stronger
bounded and recoverable engine.

## Product decision: a spectrum, not universal suppression

The current UI has two different controls that are easy to confuse:

- `slider-context` controls a small native evidence packet between approximately
  1.8 KB and 4.6 KB;
- `cb-reasoning` deploys a binary Deliberate Engineering instruction block.

Neither is a complete exploration mode. The future frontend therefore has a
new workflow-depth spectrum while keeping the evidence packet budget as an
independent advanced control.

The guided spectrum is:

| Range | Profile | Primary developer need |
| ---: | --- | --- |
| 0-19 | Minimal | Very concise response, smallest retrieval, manual memory |
| 20-39 | Focused | Contained implementation with one evidence-gap pass |
| 40-59 | Balanced | Ordinary development with questions, evidence, and reflection |
| 60-79 | Exploratory | Competing hypotheses, associative retrieval, repeated gap checks |
| 80-100 | Research | Long-horizon physics, mathematics, architecture, and forensic inquiry |

The slider selects a coordinated preset. Advanced mode can then override
retrieval breadth, focus files, decomposition branches, gap cycles, hypothesis
frontier size, relationship expansion, memory tiers, global context policy,
HeLa mode, working-set TTL, reflection policy, soft tool budget, response
detail, and capability bundle.

Repository scope, ownership, receipt/recovery behavior, and honest evidence
labels are invariants, not workflow-depth restrictions. Action autonomy is also
separate: a developer may want deep exploration with read-only tools while
still requiring confirmation for every mutation.

Numeric budgets beyond the current native limits remain provisional until the
dogfood and retrieval gold sets show their quality, latency, and context cost.
The product must not assume that maximum context is always better; long-context
research shows that models can still miss evidence based on placement and
retrieval demands.

## Day 0 — Preserve and establish control

Goal: stop creating more competing truth sources.

- Preserve the dirty-worktree boundary before new work.
- Bootstrap `capability_ledger.json` with stable IDs for retained, restored,
  new, and intentionally retired product capabilities.
- Generate the human capability view and master TODO from the JSON ledger.
- Make generated-document drift a deterministic validation failure.
- Record the roles of narrative, historical, generated, and runtime evidence.

Review gate:

- The ledger validates.
- Generated output is reproducible.
- Existing files and recovery material have not been removed or rewritten.
- The developer agrees that the new workflow spectrum represents both desired
  extremes without weakening preservation invariants.

## Day 1 — Stop version and documentation drift

Goal: make it impossible for a client to repeat the native-1.9-versus-Python-
1.7 identity mistake or for old plans to silently become current truth.

- Create a singular registry for product version, native/reference component
  versions, protocol versions, health schemas, and capability schema.
- Return runtime name, implementation, version, build provenance, bound scope,
  and schemas from initialize, `begin_session`, and `get_memory_status`.
- Replace duplicated feature-status tables in the master, overview, census,
  recovery, Help, and release documentation with generated ledger views.
- Classify every existing plan or ledger as current narrative, generated view,
  historical evidence, or superseded.
- Inventory the pre-existing dirty paths by purpose and provenance without
  staging them.
- Recover the original May-to-August problem statement from bounded Git,
  archive, document, and rollout evidence.

Review gate:

- One runtime cannot be misidentified by inspecting another implementation's
  source file.
- A changed ledger deterministically reveals every generated-document change.
- Every existing planning document states whether it is current or historical.

## Day 2 — Build the developer-controlled workflow spectrum

Goal: make concision and salience deliberate product choices.

- Define the exact observable behavior of Minimal, Focused, Balanced,
  Exploratory, and Research profiles.
- Add the workflow-depth slider, named presets, an explanation panel, and
  advanced overrides to the existing tactile frontend.
- Keep the current local evidence slider but label it only as packet size and
  candidate breadth.
- Replace the universal 12-invocation hard stop with profile-aware soft budgets,
  visible checkpoints, loop diagnostics, and continue/stop choice.
- Keep write/command/delegation approval independent from exploration depth.
- Trace every existing frontend switch into the Python backend, PowerShell
  fallback, both deployers, recovery, Help, tests, package, and live client.
- Display preference, applied, running, protocol-responsive, client-loaded,
  and behavior-accepted states separately.

Review gate:

- Minimal genuinely reduces context and work.
- Research genuinely preserves branches and open questions across long work.
- Changing a workflow profile does not silently change repository scope or
  mutation permission.
- No frontend option is a placebo.

## Day 3 — Working memory and useful global context

Goal: stop losing the active line of inquiry while keeping durable memory
clean.

The working task frontier is auxiliary state, not a repository or global memory
tier. It holds:

- current goal and success condition;
- questions and unresolved subquestions;
- competing hypotheses and falsifiers;
- evidence pointers and coverage gaps;
- contradictions and uncertainty;
- pending developer decisions;
- approaches tried and failure causes;
- next actions, stop conditions, update time, TTL, and recovery metadata.

It must not contain raw prompts, full conversations, source dumps, credentials,
or unverifiable conclusions. It may survive a restart, but it expires and is
not durable truth. Promotion to episodic/core/global memory remains an explicit
reviewed transaction.

Global system context receives a three-state frontend policy:

- Off: never queried;
- On demand: queried only when the task needs machine or cross-project context;
- Session bootstrap: a small allowlisted system/workflow packet is included at
  session orientation.

Allowed global material includes stable developer preferences, installed client
and machine capabilities, reusable operating playbooks, and system-level change
history. Repository source, project decisions, raw chats, secrets, and unreviewed
claims remain forbidden.

The conversation importer begins as a reviewed insight-capsule workflow. It
leaves the source chat untouched and proposes only typed questions, hypotheses,
decisions, preferences, failed approaches, and open loops with source/date
provenance.

Review gate:

- Restarting can resume a current goal without pretending working state is
  durable truth.
- Global bootstrap cannot leak repository-specific content.
- Clearing working state does not delete any durable memory or original chat.

## Day 4 — Retrieval brain and HeLa integration

Goal: make retrieval serve exploration rather than remain a passive tool list.

- Map workflow profiles deliberately to lexical, adaptive, or associative
  retrieval and to HeLa off/read-only/learn process modes.
- Make status explain whether HeLa learned, why it did or did not learn, and
  which evidence was promoted through association.
- Build versioned retrieval gold sets before increasing packet sizes.
- Implement bounded query decomposition with deduplication and explicit stop
  conditions.
- Perform preliminary retrieval, identify missing information, then open only
  evidence branches required by those gaps.
- Store branch/gap state in the working frontier.
- Expose direct versus associative provenance, hub proposals, retirement,
  reactivation, and reviewed consolidation without calling the graph a tier or
  claiming automatic reflection.

Evaluation includes lexical misses, synonyms, multi-hop evidence, current versus
historical conflicts, multiple relevant regions, scope rejection, large repos,
poison attempts, and real AnisGuard tasks. Metrics include task success,
Recall@k, Precision@k, MRR/nDCG where useful, duplicate ratio, unsupported
claims, packet bytes, latency, tool calls, and developer preference.

Review gate:

- HeLa is demonstrably used in Exploratory/Research mode and can be disabled or
  compared lexically.
- Association improves at least selected gold tasks without unacceptable noise
  or latency.
- Missing-information planning performs fewer irrelevant retrievals than blind
  broadening.

## Day 5 — Recover the OG capability ecosystem

Goal: make the computer's wider capability library visible and selectable
without turning it into always-loaded prompt bloat.

The catalogue inventories:

- repository, user-profile, archived, and third-party sources;
- skills, agents, rules, workflows, prompt files, hooks, plugins, MCP servers,
  and unknown legacy items;
- provenance, license, hashes, size, timestamps, dependencies, duplicates,
  compatibility, active discovery path, current loaded evidence, and preserved
  source location;
- triggers, tools, permissions, stop conditions, destructive-action policy, and
  project-type assumptions.

Known historical material includes the 12 Claude agents and 16 Claude skills,
the downloaded `everything-claude-code`, `awesome-claude-code`,
`awesome-claude-skills`, and `claude-mem` collections, historical AnisGuard
files and USB/archive variants, global Gemini/Antigravity materials, and current
Codex/plugin skills. Third-party bodies remain dormant until selected and their
licenses permit adaptation or distribution.

The frontend must show more than the currently staged four skills and nine
profiles. Progressive disclosure loads metadata first and the selected body
only when needed.

One item-level Context Manager operation is implemented end to end before any
group activation: preview, dependency/collision plan, pending receipt, staging,
atomic apply, structural verification, fresh-client discovery, and drift-safe
reverse.

Separate bounded reconstruction designs are written for Visual Work Tree,
Launch Agy/client launcher, Simple/Lite view, and the report-only health
monitor. Their valuable purposes are kept; unsafe bulk mutation and duplicate
product forks are not restored.

Review gate:

- Dormant capabilities are discoverable without being loaded.
- License and compatibility constraints are visible.
- No catalogue operation copies repository identity or silently mutates global
  profiles.

## Day 6 — Professional quality and dogfooding

Goal: make quality continuous instead of episodic cleanup.

- Define production lint scopes that exclude dependencies, builds, generated
  output, and immutable recovery evidence without hiding live source.
- Resolve correctness-class lint first, including duplicate Cyrillic mapping
  keys whose later entries currently override earlier semantics.
- Burn down complexity in the real execution paths and reduce broad exception
  handling without a broad rewrite.
- Add fast pre-commit checks for ledger drift, formatting, critical lint,
  metadata, and diff hygiene.
- Add scheduled weekly full validation: full Ruff, strict mypy, coverage policy,
  JavaScript lint/format/browser checks, ShellCheck, PowerShell ScriptAnalyzer,
  native warnings and sanitizers/static analysis, dependency audit, existing
  suites, and package checks.
- Restore one deterministic fast/full/release developer command that never
  publishes.
- Schedule bounded memory candidate reporting only after lifecycle review and
  reversal are implemented.

Dogfood replays use privacy-reviewed tasks from real development and research
work. Compare no-AnisGuard baseline plus every workflow profile on outcome,
questions asked, evidence relevance, unresolved gaps, unsupported claims,
repeated loops, context bytes, tool calls, latency, and the developer's own
preference. Physics/research cases must test preservation of alternative models,
units, assumptions, falsifiers, and uncertainty rather than rewarding sheer
answer length.

Review gate:

- No new correctness-class lint or unapproved complexity regression enters.
- A weekly scheduled run reports actionable evidence.
- Research mode improves selected real tasks rather than merely using more
  tokens and tools.

## Day 7 — Organize, commit, and prepare for open source

Goal: turn the accumulated recovery work into understandable history.

- Review each dirty-worktree tranche path by path.
- Decide keep, fix now, defer intact, historical/archive only, or reject with
  evidence.
- Run the relevant verification for each accepted tranche.
- Perform fresh-client acceptance for every advertised client/profile,
  including restart persistence and selected workflow mode.
- Stage only one coherent tranche at a time and inspect the staged diff.
- Commit product contract, runtime/memory, frontend, client adapters, quality,
  documentation, and recovery evidence as separate reviewable units where the
  actual changes support that separation.
- Leave any uncertain or unrelated material unstaged with an explicit task.
- Update Help with the original problem, recovered design, current capability
  map, workflow spectrum, memory model, and primary research labels.

Review gate:

- The worktree is no longer one unexplained multi-generation mass.
- Every commit states purpose, evidence, verification, and remaining boundary.
- No recovery artifact, chat store, user customization, or unowned file was
  deleted to obtain a clean status.

## Open-source gates after the week

Open source should happen only after:

- a license and third-party provenance/redistribution review;
- CONTRIBUTING, security disclosure, code of conduct, support boundaries, and
  threat/privacy documentation;
- removal or externalization of personal absolute paths and private machine
  assumptions;
- reproducible Linux and Windows packages built from the same accepted source;
- clean-machine install, upgrade, restart, reverse, and uninstall acceptance;
- stable capability ledger, generated changelog/readiness, signed hashes, and
  rollback instructions;
- an explicit decision to publish rather than an automatic CI release.

## Research use

Research is an input to falsifiable product experiments, not a feature claim.
The ledger maps HeLa-Mem, DeCoR, GDP-RAG, Agentic Context Engineering, PAACE,
agent-memory taxonomy, adaptive test-time compute, long-context retrieval, VS
Code customization, and Antigravity client changes to exact capability IDs and
tasks. Each adaptation needs:

1. the paper or official-document claim;
2. AnisGuard's proposed local adaptation;
3. implemented/partial/unavailable state;
4. privacy, dependency, platform, and recovery consequences;
5. a gold-set or real-task comparison;
6. acceptance or rejection based on evidence.

Monthly literature review is appropriate. Live ArXiv search in the product is
not required and should not replace deliberate review.

## Daily operating rhythm

Every work session follows the same short contract:

1. read the generated TODO and select one bounded task;
2. snapshot overlapping dirty paths;
3. inspect the real UI-to-runtime execution path;
4. preview the exact change and recovery effect;
5. implement the smallest complete tranche;
6. run focused checks during development and the milestone gate at completion;
7. update the JSON ledger with observed evidence and state;
8. regenerate documentation and check drift;
9. inspect the diff and record the next unresolved boundary;
10. stage or commit only after the developer accepts the tranche.

This rhythm keeps the long programme coherent without forcing every task into a
short, non-exploratory response style.
