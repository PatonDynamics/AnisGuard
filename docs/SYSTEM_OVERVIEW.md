# AnisGuard System Overview

Role: current narrative overview for the public runtime package. Canonical
architecture lives in `docs/ANISGUARD_MASTER_SOURCE_OF_TRUTH.md`; current
structured capability state lives in `capability_ledger.json` and the generated
`docs/ANISGUARD_CAPABILITIES.md`. This overview does not maintain a separate
readiness checklist.

AnisGuard is a local application for making AI coding-agent context boundaries
more explicit. It is not a model, proxy, cloud service, or billing controller.

## Main Components

- `server.py`: Linux/macOS/Python desktop backend and UI server.
- `server.ps1`: Windows fallback backend that needs no Python install.
- `context_estimator.py`: target-aware aggregate corpus, instruction-surface,
  and evidence-packet estimates without provider-savings claims.
- `ui/`: local control panel.
- `Deploy-Shield.*`: writes guardrails and memory scaffolding into detected
  projects.
- `Remove-Shield.*`: removes AnisGuard-managed project artifacts.
- `Repair-Shield.ps1`: report-first cleanup for older stray artifacts.
- `gem-core.cpp`: C++17 BM25 repository indexer and stdio MCP memory server.
- `mcp_server.py`: Python MCP gateway used by development tests and advanced
  Python environments.

## Scope Model

The user chooses one projects folder. AnisGuard scans that folder with bounded
depth, directory-count, time, hidden-folder, system-folder, and symlink guards.
Only detected coding projects are changed.

Repository deployment creates `.agents/mcp_config.json` and `.codex/config.toml`
project profiles. Antigravity 2.0/IDE consumes its central
`~/.gemini/config/mcp_config.json`; a Codex desktop app-server that starts
outside the repository consumes the user-level `~/.codex/config.toml` fallback.
Those host bindings are separate, explicit, receipt-bound changes managed by
`client_binding.py`. Every native child remains bound to one exact repository;
MCP retrieval requires a matching `repo_scope` and returns bounded untrusted
context.

## Memory Model

New deployments create three repository tiers:

- `core_memory.md`
- `episodic_memory.md`
- `archival_memory.md`

They also create three auxiliary lifecycle surfaces, which are not tiers:

- `work_journal.md`
- `project_patterns.md`
- `pattern_archive.md`

Repository source and repository tiers stay process-bounded. Shared memory
remains the same three workstation tiers under
`~/.anisguard/memory/global`, while retrieval is governed separately as `off`,
`on_demand`, or `session_bootstrap`. The native reader returns only active typed
`system_workflow` records and excludes legacy untyped notes without deleting
them. Session bootstrap is a bounded `begin_session` result, not an injection
into every prompt; host invocation remains instruction-guided. Cross-project
promotion is never automatic and is limited to separately reviewed candidates.

The native MCP checkpoint path keeps temporal memory bounded without loading it
into a client prompt: new episodes are `active`, and after 12 active entries the
oldest entries rotate deterministically to local archival memory while retaining
the newest eight. Checkpoint and archive replacement is staged with a local
recovery marker, and duplicate normalized summaries are not written twice.
`get_memory_status` returns this bounded typed status. A reusable workstation
practice can only be proposed in repository-local candidate memory; a separate
explicit approve/reject review is required before a candidate is written to the
configured global-memory plane.

The native repository retriever also has an auxiliary HeLa association graph.
It learns typed co-activation edges without copying query or source text into
the graph and can retrieve through direct BM25 plus bounded spreading
activation. H2 stores generated state in `anisguard-hela-state-v2.txt`, leaving
older V1 state untouched. Lifecycle inspection reports hub candidates and flags
retirement only when weak association, sufficient age, and no recent access are
all true. Retirement is an explicit, receipted, reversible exclusion from the
associative path; direct evidence remains retrievable. Reviewed consolidation
can bind an owner- or agent-supplied summary to current graph provenance and
promote it into core or pattern memory through an exact approval and reversible
receipt. AnisGuard does not autonomously invent those semantic claims.

## Relevance Model

Evidence quantity and evidence relevance are separate. The workflow profile is
a developer-selected baseline envelope, and the evidence slider is a hard
local packet ceiling. Neither one alone determines which files matter.

The current native path combines lexical retrieval, declaration anchors, and
bounded transparent HeLa associations. The versioned synthetic contract in
`evaluation/relevance_gold_v1.json` tests current native behavior and records
future controller-only cases without calling them implemented. Its developer
context boundary is limited to explicit current intent, bounded recent
conversation, repository authority, the active work frontier, reviewed typed
workflow context, and observed machine/client facts. Irrelevant personal
information, raw chat archives, hidden personality inference, and automatic
memory promotion are excluded.

A future per-turn controller may choose less work for a simple question or
request more evidence for ambiguity, contradiction, risk, or multi-hop work,
but only inside the selected profile, repository scope, permissions, memory
rules, and evidence ceiling. See `docs/ANISGUARD_RELEVANCE_MODEL.md` for the
current-versus-future boundary.

## Current Risk Areas

- Windows needs more testing on real messy project trees.
- Repair/remove workflows need more automated coverage.
- Some legacy scripts and documents remain in the development tree and should
  not be shipped to beginner users.
- Global config writes should stay minimal, backed up, and clearly visible in
  the UI.
