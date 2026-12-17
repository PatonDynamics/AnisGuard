# Source relevance and associative measurement

Source retrieval must put answer-bearing evidence near the top while preserving
implementation navigation, corrections, historical evidence and explicit file
access. A larger association graph is an activity measure, not a quality score.

## Source-role policy

The native engine collects lexical candidates, optionally adds eligible learned
neighbors, classifies each source, chooses its leading result and then sorts by
selection priority and score. After the leading excerpts, the packet may
include one extra learned passage from an already represented project source.
Packet limits and source-freshness checks apply to every passage. AnisGuard's
source policy determines index eligibility independently of Git ignore.

| Evidence | Ordinary selection | Explicit indexed path |
| --- | --- | --- |
| Product code | Normal relevance; an additional priority only for identifiable programming intent | Highest path priority |
| Project documents | Normal relevance; never below all code merely because the caller selected the source tier | Highest path priority |
| `.agents/working/` code and skill helpers | Supporting source; no product-code priority | Preserved |
| `.agents/skills/<skill>/examples/` | External examples; below ordinary project evidence | Preserved |
| `.agents/working/` JSON/Markdown diagnostics | Generated view; below ordinary project evidence | Preserved |
| Historical material and generated panoramas | Existing history-request safeguards | Preserved within existing policy |
| Curated memory and corrections | Existing record validity and replacement safeguards | Existing correction groups remain indivisible |

Managed-area classification uses the path relative to the bound repository.
An ancestor directory named `.agents/working` or `.agents/skills` does not
change the role of a project's own files. Classification changes ordering;
it neither removes files nor grants authority to their content.

Programming intent is a bounded lexical heuristic, not a model of meaning.
Programming terms, phrases such as `source code` and `call graph`, and
language-qualified function questions can request the code preference. Bare
business words such as `source`, `class`, `method`, `implement` and `exception`
do not. Questions without a programming signal still retrieve relevant code
by its normal lexical score and retain the existing Python-import expansion.
Task-specific, explicit-path and memory-correction priorities are separate.

Existing eligibility controls remain independent: secrets, raw histories,
excluded build/dependency/recovery paths and unsafe files retain their guards.
The indexable extension list currently omits plain `.txt`; a missing email in
that format cannot be assumed to be merely a low-ranking result. Expanding
that list needs explicit tests for logs, transcripts and secret-bearing files.

## Inspecting a result

Full evidence excerpts include document role and retrieval path. When the
packet budget permits, they also include selection priority, lexical score,
association contribution and final ranking score. These are
bounded diagnostics for the implemented ordering, not confidence or semantic
quality scores. Saver packets, compact excerpts and pointers retain their smaller framing
so diagnostic text cannot displace a required correction. Dependency evidence reports its real lexical
score even when an import relationship supplies a positive ranking floor.
Explicit locators, corrections, dependency grouping and an associative
reservation can affect delivery in addition to the ordinary priority/score sort.

## What learns, and what does not

`query_memory` in associative or adaptive mode can learn only when the native
process is in `learn` mode and the source/state checks succeed. Rendering uses
the starting saved graph; successful coactivation is recorded afterwards.
Lexical queries never train this graph. Direct file reads, source skeletons,
relationship inspection, shell commands and ordinary chat messages are not
association-learning calls. Checkpoints are a separate durable-memory operation.

HeLa uses strong lexical chunks as activation seeds and can add related chunks.
Direct seed order uses their ordinary scores. The direct result keeps its
place when both paths reach the same file. One nonoverlapping learned passage
can follow it if the current source validates and the packet has room. Inspect
the returned passage and retrieval path as well as the list of file names.

Report these outcomes separately:

- **Association update:** saved nodes, edges, weights and learning-retrieval count.
- **Retrieval benefit:** measured answer-bearing evidence and useful delivered results.
- **Reviewed adaptation:** an explicitly reviewed repository decision or preference,
  with its own provenance; graph coactivation does not establish it.

## Graph writer recovery

The native graph uses one lock for learning, lifecycle decisions and their
reversals. The operating system releases the lock when the writer exits. The
empty regular file beside the graph stays in place so every writer uses the
same lock. Keep this file in place during normal operation and while writers
are running.

Native memory status reports readable graph state separately from write
availability. `learning_configured` describes the process mode.
`learning_enabled` also reflects the graph and the lock at the time of the
check. `write_lock_state` distinguishes a busy writer, a legacy lock directory,
an unsafe lock path and an unavailable lock. Associative reads can still use
the published graph while writes are blocked.

The earlier runtime used a directory at the same lock path. A directory there
could belong to an active old writer or a crashed one. Keep it for review and
coordinate shutdown of every writer before quarantining it with a recovery
receipt. A persistent regular lock file prevents old runtimes from writing.
Upgrade or restart every client that uses the same graph during the cutover.

## Evaluation without learning

The existing native process mode `ANISGUARD_HELA_MODE=read_only` performs
associative retrieval from saved state without updating it. It is a process
boundary, so use a dedicated evaluator process rather than changing the live
learning setting. `off` disables association retrieval as well as learning;
lexical mode is a separate baseline.

Use an isolated, authorised frozen corpus and preserve its initial state.
Record source, index and graph hashes; declare relevance before measuring.
Evaluate lexical and associative results in `read_only`, conduct a separate
`learn` phase, then evaluate again in new `read_only` processes. Include unseen
paraphrases and verify that evaluation leaves the graph and index unchanged.
Compare relevant top results and whether returned excerpts actually support an
ordinary task. A file name alone does not prove a useful answer was delivered.

`tests/test_native_retrieval_quality.py` exercises this boundary with synthetic
sources, a separate learning phase, held-out wording and fresh native reloads.
It demonstrates learned expansion without claiming general usefulness.
The frozen native synthetic benchmark
shows the expected passage only after a separate six-retrieval learning phase.
An external real-project replay
retained the same leading five excerpts and all six expected markers before
and after learning. Operating-system crash recovery for the writer lock is a
separate check from power-loss durability and measured gains in ordinary work.
