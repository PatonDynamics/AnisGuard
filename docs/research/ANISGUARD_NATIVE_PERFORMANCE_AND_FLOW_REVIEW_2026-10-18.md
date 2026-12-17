# Native performance and whole-product flow

18 October 2026. Research and proposed engineering decisions for AnisGuard.
The owner has confirmed the embedding direction and requested this deeper
language, scientific and feature-flow assessment. That settled direction is
preserved. No language migration, runtime installation or product behavior
change was performed during this review.

This extends the [retrieval architecture plan](ANISGUARD_RETRIEVAL_ARCHITECTURE_REVIEW_2026-10-18.md)
and the [full product audit](../../.codex/recovery/20261018T-full-product-audit/AUDIT_AND_PLAN.md).
It does not replace their original requirements, completed work or evidence.
The ledger remains the only task/capability register.

## AVX2 is hardware; compatibility is an engineering choice

AVX2 is a set of processor instructions: one instruction can operate on several
numbers together. It is implemented in the CPU's execution hardware. A software
update cannot add that missing execution hardware. This machine's i7-3630QM
supports AVX, with four physical cores and eight hardware threads; the observed
AVX2 and FMA flags are absent. [Intel's exact processor specification](https://www.intel.com/content/www/us/en/products/sku/71459/intel-core-i73630qm-processor-6m-cache-up-to-3-40-ghz/specifications.html)
corroborates the earlier local observation.

AVX already supports256-bit floating-point operations. AVX2 adds important
integer-vector operations, while FMA is a separate feature. Consequently,
missing AVX2 does not mean there is no useful vector acceleration or that
embeddings cannot run. It means an AVX2-only binary is unsuitable and can fail
with an illegal instruction.

Software can emulate unsupported instructions for testing—Intel supplies a
[development emulator](https://www.intel.com/content/www/us/en/developer/articles/tool/software-development-emulator.html).
Emulation does not provide the missing hardware acceleration and is not the
recommended performance route. Choose compatible kernels and qualify the exact
runtime/model; use optional faster kernels on machines that support them.
No hardware purchase or emulator installation is required by this plan.

## The language decision

**The preferred next step is a better native execution and data design.** The
main search path is already C++17, compiled to machine code. The inspected Linux
build uses `-O2`; Windows uses `/O2`. Python coordinates integrations, settings,
recovery, HTTP and conversation preparation. The browser owns interface work;
PowerShell supplies supported Windows behavior.

| Choice | Decision and reason | What could change that decision |
| --- | --- | --- |
| Improve the current C++ core | Preferred immediate route: remove repeated preparation and improve index layout with the smallest migration surface. Current source is not assumed optimal merely because it is native. | The core remains disproportionately costly or difficult to keep correct after bounded repairs. |
| Adopt a mature Rust search substrate such as Tantivy | A serious comparison candidate, using a maintained engine for postings, scoring, indexing and query execution. The previously inspected [Tantivy pin](https://github.com/quickwit-oss/tantivy/tree/6783439906636ad99d1afce07b229f4c26b9e219) is MIT licensed. | A bounded adapter demonstrates superior complete-task performance/maintenance while preserving source locators, correction semantics, role/tier eligibility, updates and recovery. This is a substrate comparison, not a generic Rust-versus-C++ contest. |
| Write a new cohesive subsystem in Rust | Appropriate when safe ownership/concurrency and a clean boundary materially improve a new index/catalogue owner. It can produce native machine code without garbage collection. | Specify and measure its protocol/FFI/build cost; avoid duplicating the whole current core in a second language. |
| Keep useful Python orchestration | Recommended while source proof, transactions and integrations are working. Coarse native calls and retained sessions can avoid repeated process startup. | Move a measured CPU-heavy stage or a persistent data owner when Python execution is the limiting stage. A syntax translation that retains the same scans and child processes is insufficient. |
| WASM, intrinsics and assembly | WASM can serve a demonstrated browser-worker requirement. Tested intrinsics or assembly can serve a small dominant numerical kernel. | Require a measured advantage over an appropriate native/library implementation, including browser/FFI overhead, portability and maintenance. No whole-product benefit is established here. |

The [native-language/runtime study](../../.codex/recovery/20261018T-performance-flow-review/native_choices.md)
contains exact build lines, compiler dispatch evidence, the Tantivy comparison
and conditional inference routes. The source paths inspected in that study
match the earlier retrieval trace; no rebuild or language benchmark was run.

A useful limit: if a proposed rewrite accelerates only10% of a task, making
that part infinitely fast can improve the whole task by at most about11%.
This is an illustrative arithmetic bound, not a measurement of AnisGuard.
We must find where the whole task spends its time.

## Five changes with the strongest whole-product case

### 1. Give a project and an operation one explicit identity

Single-project controls currently inherit the first checked row from batch
selection. Several features independently choose that row or the scan input
(`ui/app.js:1322,4255,4528`). This is a common correctness problem underneath
the Source Map, memory, workflow and launch experience.

Keep the scan parent, batch selection and active project separate. Capture the
canonical active project once for an operation, retain a selection generation,
and reject late results from an older selection. Existing backend scope checks
still govern authorization. This makes the app easier to understand and avoids
wasting work on the wrong project.

### 2. Share preparation and observations across the existing features

One repository checkbox change currently starts five inspections. Status and
scan share a discovery handler; some inspections create native processes
(`ui/app.js:1279`, `server.py:1138,588`). The HeLa loader lacks the stale-response
guard present in other views (`ui/app.js:1322-1388`). These are fresh source
findings; no new race reproduction or latency measurement is claimed.

Separate explicit discovery from cheap active-project observation. Coalesce
identical in-flight inspections and cache immutable contracts by their source
identity. Refresh only affected observations after an operation. Each feature
retains its own provenance and unavailable/partial state; a shared request must
not become a blanket green badge. Cancelling a browser read is different from
stopping backend work or reversing a committed write.

### 3. Make native indexes and model sessions reusable

The current native path can parse a valid cold index twice, rebuild path/node
maps per question, rescan candidate tokens to count term frequencies, and rank
again for graph learning. The earlier source trace establishes these execution
paths without proving their current cost.

Precompute reusable metadata per immutable index version; represent frequent
query data with compact IDs, term-frequency postings and appropriate contiguous
arrays. Keep graph adjacency ready by graph version. Maintain a deliberately
owned model session across requests when its measured memory/idle policy permits.
Document embedding updates and interactive query embedding are separate jobs.

This is a substantial storage/execution improvement within a contained boundary.
It can reduce parsing, string hashing, allocation and pointer chasing before
considering wider SIMD. Original-source verification and graph writer locking
remain required. Cache only what its identity proves reusable.

### 4. Make results, partial failures and actual adoption visible

Existing live-setting and transaction modules already expose useful evidence.
Extend their shared presentation rather than add a second action authority:

`project + operation + requested/saved/applied/observed state + version + receipt/error + next effect`

Keep domain-specific writers and recovery receipts. A file deployment followed
by failed indexing is partial completion, with separate recovery facts. Native
diagnostics, a live owner client and a historical acknowledgement are different
observers. Process-start identity is stronger than merely finding a PID directory.

The settings keeper is explicitly retained. It already stores its latest result,
but its status projection omits that result (`server.py:4438,4530,4553`). Expose
the bounded last attempt, outcome and recovery reference. Separate saved startup
desire from the exact reviewed policy/targets. A running thread alone is not
evidence that the last attempt succeeded.

### 5. Treat memory updates and useful retrieval as one lifecycle

Representations, extraction, routing and maintenance must work together. A
correction should invalidate affected derived views and embeddings while
preserving independently valid facts and original history. Recompute affected
content/model/preprocessing identities, not every representation on every query.
Measure write-to-queryable delay as well as query latency.

The June2026 [agent-native memory systems study](https://arxiv.org/html/2606.24775v1)
examines those modules across workloads and reports important accuracy/update/cost
tradeoffs. Its results support component-level evaluation, not a claim that
AnisGuard or any peer wins universally. Its code is available, but we did not run
or import it. The August2026 [MemoryArena backend study](https://arxiv.org/html/2608.13883v1)
also explicitly distinguishes whole-backend comparisons from representation-only
or equal-cost experiments. We retain those distinctions in our own protocol.

The [module-boundary report](../../.codex/recovery/20261018T-performance-flow-review/module_boundaries.md)
provides the detailed ownership map, source hashes and focused acceptance cases
for these shared feature repairs. It reuses the full audit rather than repeating
every control check. One delegate's conversation bootstrap reported
`workspace_metadata_drift`; its native health succeeded, and its conclusions rely
on source. That does not establish successful conversation retrieval for that call.

## Scientific-edge options: ranked by decision relevance

The [algorithm review](../../.codex/recovery/20261018T-performance-flow-review/frontier_algorithms.md)
checks current primary research and exact source pins. These are options to
evaluate where their prerequisites hold, not modules to install all at once.

| Option | Why it could matter | Gate and priority |
| --- | --- | --- |
| Better postings, cached statistics and immutable per-version metadata | Avoid repeated work before searching; improve locality and allocation behavior in the current native core. | **First.** Preserve current scoring, query multiplicity, eligibility, ordering and evidence while measuring phase costs. |
| Block-Max WAND / safe superblock pruning | Skip candidate work when a proven score bound cannot affect required results. | **Next if scoring dominates.** Bounds must account for AnisGuard's correction groups, per-file selection and every relevant positive adjustment. An exact top-k search primitive is not automatically exact for our final packet. |
| Flat vector scan, then quantized/approximate search | A contiguous exact scan is a quality reference; compression and ANN may reduce large-corpus search cost. | **Stage with embeddings.** Measure inference separately from matching. Demonstrate scale/latency need, memory/update cost and lost recall. Some current high-speed kernels require AVX512 and cannot be copied onto this CPU. |
| Learned sparse retrieval or late interaction | Learned expansion and token-level matching can recover relationships a single-vector representation misses. Recent work improves their execution. | **Conditional quality experiment.** Require a demonstrated residual miss, model/index footprint and compatible kernels. Avoid adding a full second neural pipeline without marginal benefit. |
| Adaptive query routing and selective memory writing | Spend expensive search/maintenance work only where it adds useful evidence. | **Bounded research option.** Compare with explicit simple policies. Preserve abstention, corrections, provenance and an observable stop rule; thresholds are not calibrated confidence merely because a score exists. |
| Parametric memory consolidation | Experimental systems can fine-tune accessible model weights using retained information. | **Separate future lane.** The August2026 [dual-layer memory paper](https://arxiv.org/html/2608.22215v2) uses model cascades and supervised weight updates, and discusses high compute, temporal-conflict and forgetting limitations. Our current host/context interface has no such weight-update path. It is not a drop-in alternative to local embeddings or reviewed memory. |

The [Roofline performance method](https://docs.nersc.gov/tools/performance/roofline/)
helps distinguish waiting for memory movement from spending time in numerical
computation. For our design, that means investigating reuse/layout/I/O when they
dominate, and vectorization/threading when arithmetic dominates. We did not run a
Roofline experiment, hardware-counter benchmark or claim a percentage speedup.

## CPU execution: use the hardware well without requiring newer hardware

ONNX Runtime's CPU dispatch includes pre-AVX2 execution paths, while GGML/llama.cpp
offers CPU variants. Those source mechanisms do not certify an arbitrary binary,
model conversion or operator set. Pin and qualify a compatible implementation
before selecting it. An existing model name is not runtime compatibility proof.

Quantization is also a comparison, not a free speed switch. On this older CPU,
conversion/dequantization work can outweigh a smaller representation's benefit.
Distinguish model-weight quantization from vector-index compression. Limit
inference threads against foreground responsiveness; measure idle worker spinning
and duplicated model sessions across workspaces. A mobile size figure or modern
CPU/GPU benchmark is not this machine's RAM or latency.

After the critical path is known, evaluate compiler optimization, LTO, relevant
profile-guided optimization and isolated SIMD variants. Keep a portable baseline
and check CPU/OS support before dispatch. Preserve ranking/numerical behavior;
fast-math is not a generic safe setting. No assembly or universal language switch
is justified by the current measurements, but a proven better native component
is explicitly allowed to replace an inferior one through a reversible pilot.

## How this changes the implementation path

The embedding direction is confirmed; the earlier finite retrieval protocol is
retained. Add a whole-flow diagnosis before choosing a larger migration:

1. Trace desktop open, project switch, one save/apply/actual-consumer observation,
   an ordinary retrieval and keeper outcome. Capture scans, child starts, parsed
   bytes, cache hits, request fan-out, CPU/RAM and elapsed p50/p95. Reuse old source,
   correctness and clean-build evidence; do not repeat broad suites or six scans.
2. Repair common identity, stale-result and repeated-preparation boundaries with
   focused regression cases and source/receipt parity. This benefits the current
   controls as well as the new semantic path.
3. Compare the accepted embedding candidate with a compatible local runtime under
   the existing quality/resource gates. Compare mature native engine replacement
   only when the trace or maintenance evidence justifies that alternative.
4. Advance the winning result to actual-host answer use and personal acceptance.
   Improve the feature layout/help around verified behavior, preserve the source
   explorer donor request, and finish the retained platform/target gates.

This is a concrete evolution of the execution architecture, with room for a
replacement where evidence warrants one. The result sought is a fast, coherent
developer workflow whose controls do what they say and whose context helps the
conversation. No current source trace or external paper proves the size of the
eventual gain. No application rewrite, feature removal or default change was
performed to produce this research.
