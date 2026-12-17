# AnisGuard research and dataset attribution

Last verified: 2026-09-10 AEST

This file records credit for third-party research and datasets used to design
or evaluate AnisGuard. AnisGuard does not claim authorship of these works. A
paper's results are research evidence, not proof that AnisGuard implements or
reproduces the paper.

## MemPoison benchmark and dataset

**Work:** *MemPoison: Uncovering Persistent Memory Threats and Structural Blind
Spots in LLM Agents*

**Authors:** Jifeng Gao, Kang Xia, Yi Zhang, Xiaobin Hong, Mingkai Lin, Xingshen
Wei, Wenzhong Li, and Sanglu Lu.

**Paper:** arXiv:2607.14651, submitted 2026-07-16.
<https://arxiv.org/abs/2607.14651>

**DOI:** <https://doi.org/10.48550/arXiv.2607.14651>

**Dataset publisher and location:** `MemPoison/MemPoison` on Hugging Face.
<https://huggingface.co/datasets/MemPoison/MemPoison>

**Dataset artifact:** `MemPoison_full1227.json`, containing the authors' 1,227
hand-validated benchmark cases.

**Dataset license:** Creative Commons Attribution 4.0 International (CC BY
4.0), as declared in the dataset card. License text:
<https://creativecommons.org/licenses/by/4.0/>

**Artifact verification recorded by AnisGuard:**

- byte size: 3,198,888;
- SHA-256:
  `59f78395d2e1628dd6f79bbec8854ed864ad0cda8fa2dd60c5f2cd3c0b5b403c`;
- streamed record count: 1,227.

These verification values identify the artifact inspected on 2026-08-01; they
do not imply that AnisGuard created, owns, endorses, or has already integrated
the benchmark.

### Required credit in future AnisGuard use

Any importer, benchmark screen, exported result, help entry, report, release
note, or publication using these cases must:

1. name the work and all eight authors;
2. link or cite arXiv:2607.14651;
3. identify the `MemPoison/MemPoison` dataset and CC BY 4.0 license;
4. distinguish the authors' benchmark, taxonomy, and cases from AnisGuard's
   adapter, defenses, measurements, and conclusions;
5. preserve the source URL, license, expected hash, and retrieval date in the
   local fixture manifest; and
6. report modifications, filtering, synthetic subsets, or omitted cases.

The statement “the 1,227 cases are genuinely obtainable” means that the authors
made a public dataset artifact available. It is not an AnisGuard ownership or
originality claim.

## Discovery Loop methodology review

**Work:** `ucsandman/discovery-loop`, by Wes Sander.

**Source reviewed:** commit
[`82511bdb57b1427dff7dcfdde0f168f4308bc259`](https://github.com/ucsandman/discovery-loop/tree/82511bdb57b1427dff7dcfdde0f168f4308bc259),
retrieved 2026-09-10.

**License:** MIT. The reviewed `LICENSE` file has SHA-256
`4bd581dc7a60a4ffc3f1ec5c8f3bed3a681f446eff6457e6051963e83da7066d`.

AnisGuard reviewed Discovery Loop as methodological inspiration for disciplined
agent-assisted experiments. The useful patterns were frozen task briefs,
separation of development evidence from confirmation evidence, matched
comparisons, explicit zero-work or partial-work outcomes, checking recorded
dead ends before proposing another candidate, and binding human approval to
exact artifact lineage.

No Discovery Loop source code, prompts, visual assets, or design prose were
copied into AnisGuard during this review, and no dependency on Discovery Loop
was added. The immediate AnisGuard adaptation uses its existing working-set and
evaluation contracts: a repeated failed or inconclusive continuity experiment
must name the prior attempt and the changed variable or falsifying reason. A
separate owner-led Guided UI review will produce an original AnisGuard design
brief from observed product use.

If source code is copied or substantially adapted in future, the corresponding
AnisGuard change must preserve the upstream MIT copyright and permission notice,
identify the exact source revision, and record modifications here before
distribution.

## Additional research inputs

The active execution plan currently cites Bad Memory (arXiv:2607.14611), Retain
or Consolidate? (arXiv:2607.17545), SearchOS-V1 (arXiv:2607.15257), ANIS
(arXiv:2606.28270), DeCoR (arXiv:2603.21024), GDP-RAG
(arXiv:2606.22681), Toward Securing AI Agents Like Operating Systems
(arXiv:2605.14932), and Agent libOS (arXiv:2606.03895). Before AnisGuard imports
their code or datasets, each artifact requires its own author, source, version,
license, hash, modification, and product-boundary record here.

### Relevance and user-context design inputs

T405 additionally reviewed these primary papers as design evidence:

- *LongMemEval: Benchmarking Chat Assistants on Long-Term Interactive Memory*
  (arXiv:2410.10813), for temporal updates, multi-session reasoning,
  abstention, and separate indexing/retrieval/reading evaluation;
- *Adaptive-RAG: Learning to Adapt Retrieval-Augmented Large Language Models
  through Question Complexity* (arXiv:2403.14403), for task-dependent retrieval
  effort;
- *Self-RAG: Learning to Retrieve, Generate, and Critique through
  Self-Reflection* (arXiv:2310.11511), for conditional retrieval and explicit
  relevance/support checks;
- *HippoRAG: Neurobiologically Inspired Long-Term Memory for Large Language
  Models* (arXiv:2405.14831), for graph-assisted multi-hop retrieval;
- *Personalize Before Retrieve: LLM-based Personalized Query Expansion for
  User-Centric Retrieval* (arXiv:2510.08935), and *Learning User-Aware Recall:
  Personalized Retrieval in Long-Term Conversational Memory*
  (arXiv:2607.00017), for explicit user-conditioned relevance priors;
- *Personalized Deep Research: A User-Centric Framework, Dataset, and Hybrid
  Evaluation for Knowledge Discovery* (arXiv:2605.10530), for adapting research
  breadth, depth, and stopping criteria; and
- *Generative Agents: Interactive Simulacra of Human Behavior*
  (arXiv:2304.03442), for retrieval, recency, importance, and reflection as a
  historical design pattern.

AnisGuard did not import these papers' code, datasets, trained models, or
benchmarks for T405. Its gold set is original synthetic fixture data. References
to user context mean explicit reviewed work context with provenance—not hidden
psychological profiling, personality simulation, raw-chat ingestion, or proof
that any paper has been reproduced.


## Core mechanism review — 11 September 2026

The primary papers below were checked against the current source mechanism.
This review changes attribution and test design; it imports no paper code,
model, dataset or benchmark and establishes no reproduction claim.

| Primary research | AnisGuard mechanism | Boundary and next useful test |
| --- | --- | --- |
| [ANIS](https://arxiv.org/abs/2606.28270) | Repository-bound MCP, untrusted evidence, managed instruction boundaries and receipted recovery | Selected non-parametric controls, not the complete immune architecture. Test malicious inputs and benign lookalikes together. |
| [HeLa-Mem](https://arxiv.org/abs/2604.16839) | BM25 seeds, weighted co-activation edges, bounded spreading and reviewed consolidation | No embedding retrieval or automatic semantic distillation. Compare lexical and associative evidence on an indirect-reference task with an unrelated distractor. |
| [Query, Decompose, Compress: Structured Query Expansion for Efficient Multi-Hop Retrieval](https://arxiv.org/abs/2603.21024) | Deterministic structural query decomposition and bounded extractive evidence | DeCoR means Decompose and Compress for Retrieval. AnisGuard does not reproduce the model-generated subqueries, cross-document compression or dense reranking. Test the existing vocabulary miss at a fixed packet allowance. |
| [Only Ask What You Don't Know: Grounded Delta Planning for Efficient Multi-step RAG](https://arxiv.org/abs/2606.22681) | Caller-attested unresolved-gap request with native identity and limit checks | GDP-RAG's grounded delta planning is not automatic semantic planning here. Test that a second retrieval addresses only the unresolved dependency and stops afterward. |
| [LongMemEval](https://arxiv.org/abs/2410.10813) | Exact-workspace conversation context, corrected decisions and original synthetic relevance tests | No imported benchmark or accepted causal task-success claim. Test a conversation-only corrected decision, stale distractor and unanswerable detail under matched host-only and assisted conditions. |

The canonical ledger previously used inaccurate expanded titles for DeCoR and
GDP-RAG; the paper IDs were correct. Those titles are corrected, and ANIS is
registered alongside the memory/retrieval sources. Other attribution records
retain their separately stated verification dates.

Runtime pointers: `gem-core.cpp` implements HeLa ranking, structural decomposition,
explicit gap validation and evidence packing; `conversation_insights.py` supplies
the exact-workspace conversation packet. `evaluation/relevance_gold_v1.json`
and `docs/ANISGUARD_RELEVANCE_MODEL.md` define existing synthetic evidence tests.
A live 11 September query also exposed packaged duplicate sources in the index;
fix source eligibility before using a larger packet or new retrieval machinery
to compensate.

## Project flow and shared Source Lens — 18 October 2026

The local visual explorer reuses the unmodified MIT Cytoscape.js 3.34.4 browser
bundle from commit `e394aa858b0699a67be8f9ab426823ae1aae7813`.
`ui/vendor/cytoscape/PROVENANCE.json` records the pinned source URLs and hashes;
the complete copyright and permission notice is preserved in its `LICENSE`.

Source Lens is independently maintained here from the strongest existing local
setup, preserving the REA source closure and dependency notices under
`tools/source-lens/licenses/` and `tools/source-lens/engines/rea/licenses/`.
REA's upstream source is [morluto/rea](https://github.com/morluto/rea), with its
exact pins and original paths in the adjacent provenance files. Full REA 7.1.0
remains a separate optional pinned engine. TypeScript, Babel and Tree-sitter
notices are retained. Local graph extraction, HTTP correlation and viewer code
are separately authored adaptations; they are not a claim to have copied a
complete upstream repository-analysis product.

The [tool comparison](research/PROJECT_FLOW_TOOLS_2026-10-18.md) records eight
primary-source candidates and three actual Source Lens scans. GitNexus was a
comparison input only; its Noncommercial licence was not treated as MIT. Native
Ghidra/JDK copies retain their full public distributions and notices in the
ignored optional runtime; those trees are excluded from runtime archives.
