# AnisGuard Reproducible Retrieval & Learning Benchmarks

The tables below report measured retrieval and learning runs. Each reproducer
specifies its dataset and comparison arms; some call the compiled `gem-core`
engine over stdio MCP, while baselines may use a different implementation.
These are retrieval measurements, not scores for the coding assistant's answers.

**Reading the tables:** Recall@k measures how much expected evidence appears
within the first k results (with the exact grading unit defined by the runner).
Mean reciprocal rank (MRR) rewards finding the first relevant result earlier;
nDCG rewards ranking relevant results near the top.

- **Generated:** `2026-12-15` on `Linux x86_64` (`Intel i7-3630QM`, 16 GB RAM, CPU-only, no AVX2/GPU, Python `3.12.3`)
- **Product / Engine:** AnisGuard `v3.5.0` (`gem-core` native MCP `1.11.2`)
- **Hardware & Cost Profile:** **0 LLM indexing calls**, **0 per-query LLM calls**, **0 Docker/vector-DB daemons**, `~30–130 ms` local query latency.

---

## 1. Public Datasets and Chronological Learning Replay

### 1.1 Official `princeton-nlp/SWE-bench_Lite` File Localization (`stratified60`, all 12 OSS repos)

Reproduce: `python3 scripts/eval_swebench_localization.py --mode stratified60 --compare-semantic --ablate-flyhash`

For each issue, the runner exports the exact `base_commit` with `git archive` and builds a fresh index. Repo-Map receives the full issue statement. The native arms receive whitespace-normalized text; for long issues the runner keeps the opening text and selected code-like terms from the rest, capped at 1,950 characters. The expected files are the files changed in the merged patch.

Recall@1 is the share of each issue's expected files recovered by the first result, averaged across issues. An issue that changed multiple files contributes only partial recall even when the first result is relevant.

| System | MRR | nDCG@5 | Recall@1 | Recall@3 | Recall@5 | Recall@10 | Latency p50 / p95 |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **Baseline: Repo-Map (path + `def`/`class`)** | `0.3655` | `0.4022` | `0.2333` | `0.4500` | `0.5500` | `0.6167` | `140.3 / 441.6 ms` |
| **Baseline: Pure Lexical BM25 (`V3=0`)** | `0.3567` | `0.3745` | `0.2667` | `0.4333` | `0.4667` | `0.5500` | `129.3 / 226.0 ms` |
| **AnisGuard V3 (`ANISGUARD_V3_FLYHASH_SCAN=1`)** | `0.4575` | `0.4806` | `0.3833` | `0.5000` | `0.5667` | `0.6000` | `128.5 / 282.2 ms` |
| **AnisGuard V3 (`ANISGUARD_V3_FLYHASH=0`, scan off)** | **`0.4686`** | **`0.4829`** | **`0.4000`** | **`0.5167`** | `0.5500` | `0.6000` | **`124.5 / 280.1 ms`** |
| **AnisGuard V3 + Pillar 1 Static Semantic (`FLYHASH_SCAN=1`)** | `0.4575` | `0.4745` | `0.3833` | `0.5167` | `0.5500` | `0.6000` | `131.4 / 297.3 ms` |

- **Statistical significance (`n = 60`):** `V3 (FLYHASH_SCAN=1) vs Pure BM25`: `MRR +0.1008` (95% CI `[+0.0162, +0.1879]`, `p_bootstrap = 0.018`, `p_wilcoxon = 0.0251`); `Recall@5 +0.1000` (`p_bootstrap = 0.070`). Disabling FlyHash full-corpus scan lifts V3 further to `MRR 0.4686` (`+0.1119` over BM25) and `Recall@1 40.0%`. `Pillar 1 vs V3` (paired `FLYHASH_SCAN=1`) has `0.0000` MRR regression (`p = 0.992`).
- **Trade-off:** `Recall@10` (`0.6000`) trails Repo-Map (`0.6167`) by `1.67 pp`. The engine returns bounded packets of source excerpts (`24 KB` cap); Repo-Map returns file paths. This comparison does not isolate the effect of that difference.

---

### 1.2 Official `CoIR-Retrieval/cosqa` Semantic Code Search (`500` queries, `6,267` Python snippets)

Reproduce: `python3 scripts/eval_cosqa_semantic.py --compare-semantic --ablate-flyhash`

| System | Overall MRR@10 | Overall nDCG@10 | Overall R@5 | Overall R@10 | Low-Overlap (`n=183`) MRR@10 | Low-Overlap R@5 | Low-Overlap R@10 | Latency p50 |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **Baseline: Pure BM25** | `0.3204` | `0.3660` | `0.4420` | `0.5100` | `0.1202` | `0.1694` | `0.2186` | `37.5 ms` |
| **AnisGuard V3 (`ANISGUARD_V3_FLYHASH_SCAN=1`)** | `0.3261` | `0.3684` | `0.4300` | `0.5020` | `0.1179` | `0.1803` | `0.2186` | `39.1 ms` |
| **AnisGuard V3 (`ANISGUARD_V3_FLYHASH=0`, scan off)** | `0.3286` | `0.3691` | `0.4240` | `0.4980` | `0.1171` | `0.1694` | `0.2022` | `39.7 ms` |
| **AnisGuard V3 + Pillar 1 (`ANISGUARD_V3_FLYHASH_SCAN=1`)** | `0.3367` | `0.3817` | **`0.4500`** | `0.5240` | `0.1156` | **`0.1803`** | **`0.2350`** | `44.5 ms` |
| **AnisGuard V3 + Pillar 1 (`ANISGUARD_V3_FLYHASH=0`, scan off)** | **`0.3384`** | **`0.3843`** | `0.4340` | **`0.5300`** | `0.1195` | **`0.1803`** | `0.2295` | **`40.8 ms`** |

- **Statistical significance (`Pillar 1 vs V3`, paired `FLYHASH_SCAN=1`, `n = 500`):** `MRR@10 +0.0106` (95% CI `[+0.0002, +0.0215]`, `p_bootstrap = 0.045`, `p_wilcoxon = 0.0109`); `nDCG@10 +0.0133` (95% CI `[+0.0030, +0.0235]`, `p_bootstrap = 0.009`, `p_wilcoxon = 0.0053`). Disabling FlyHash full-corpus scan lifts Pillar 1 further to `MRR@10 0.3384` (`+0.0180` over BM25) and `nDCG@10 0.3843` (`+0.0183` over BM25) while cutting latency from `44.5 ms` to `40.8 ms`.
- **FlyHash ablation decision:** Because disabling the `O(N)` full-corpus character-trigram FlyHash scan improved MRR, nDCG, and latency on both SWE-bench_Lite and CoSQA, full-corpus FlyHash recall is now **opt-in** (`ANISGUARD_V3_FLYHASH_SCAN=1`); FlyHash remains focused on bundle near-duplicate deduplication (`bundle_optimizer.hpp`) and cold-archive indexing (`cold_archive.py`).
- **Trade-off:** On the low-lexical-overlap subset (`n=183`), `MRR@10` with the static model and full-corpus scan off (`0.1195`) is close to BM25 (`0.1202`), while `R@5` and `R@10` rise by `1.09 pp`. The paired setup with the scan on has a different trade-off (`MRR@10 0.1156`, `R@10 +1.64 pp`).

---

### 1.3 Official ICLR 2025 `LongMemEval_S` Full 500-Question Evaluation (`470` answerable + `30` `_abs` abstention)

Reproduce: `python3 scripts/eval_longmemeval_official.py --limit 0 --compare-semantic`

Fairness protocol: `baseline_bm25` receives **100% of sessions uncompressed** in `episodic_memory.md` (zero hidden data, zero cold-archive contamination). Both `anisguard_v3_iceberg` arms compress the older **50% of sessions into Zstd cold archive** (`.agents/memory/cold_archive.jsonl.zst`) and selectively decompress only top IDF-matched records on query.

| System | Answerable MRR | nDCG@5 | Recall@5 | Recall@10 | Abstention Recall (`_abs`, `n=30`) | Advisory False-Abstention (`n=470`) | Abstention Balanced Acc | Latency p50 |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **Baseline: Pure BM25 (100% uncompressed)** | **`0.8989`** | `0.6729` | `0.6130` | `0.6130` | `0.0000` (`0/30`) | `0.0000` | `0.5000` | `124.0 ms` |
| **AnisGuard V3 + 50% Zstd Cold Iceberg** | `0.8504` | `0.7525` | `0.7841` | `0.8287` | `0.4333` (`13/30`) | `0.3043` | `0.5645` | **`95.4 ms`** |
| **AnisGuard V3 + 50% Zstd Iceberg + Pillar 1** | `0.8690` | **`0.7715`** | **`0.8033`** | **`0.8408`** | **`0.4333`** (`13/30`) | `0.2660` | **`0.5837`** | `97.4 ms` |

- **Statistical significance (`n = 470`):**
  - `V3 Iceberg vs Pure BM25 Recall@5`: **`+0.1711`** (95% CI `[+0.1446, +0.1982]`, **`p < 0.0001`**). Median latency for those same arms was `95.4 ms` vs `124.0 ms`.
  - `Pillar 1 vs V3 Iceberg`: **`Recall@5 +0.0192`** (`p_bootstrap = 0.005`, `p_wilcoxon = 0.011`), **`MRR +0.0186`** (`p_bootstrap = 0.010`, `p_wilcoxon = 0.0067`).
- **Trade-offs:** Compared with plain BM25, the archived-history arm with the static model records `-0.0299` MRR (`0.8690` vs `0.8989`), `+19.03 pp` Recall@5, `+22.78 pp` Recall@10, `+9.86 pp` nDCG@5, and lower median query latency. The `[CRAG: LOW_CONFIDENCE]` banner is advisory: the engine still delivers evidence. This arm flagged `26.6%` of answerable queries.

---

### 1.4 Lookahead-Free Chronological Prequential Online Learning (`workspace-shield`, `n = 62` commits)

Reproduce: `python3 scripts/eval_online_learning_prequential.py --repos . --max-commits 80 --ablate-components`

Indexed strictly at the pre-window commit `2725ed813d61` (`lookahead_free = True`, evaluating only files already present before the evaluation window, with 30% synthetic edit noise injected in the final drift window, and deterministic suffix-replay undo verified at end of run).

| Arm | Overall MRR | Delta vs Frozen | Two-Sided Bootstrap `p` | Real PDGD Updates | Suffix-Undo Verified |
| :--- | :---: | :---: | :---: | :---: | :---: |
| **Frozen V3 (`HeLa=off`, no learning)** | `0.2602` | baseline | — | `0` | — |
| **Ablation: `pdgd_weights_only` (`HeLa=off`, no `path_boosts`)** | `0.2530` | `-0.0071` | `0.2660` | `38` | — |
| **Ablation: `path_boosts_only` (`HeLa=off`, frozen weights)** | `0.2517` | `-0.0085` | `0.0870` | `0` | — |
| **Full Learned (`HeLa` co-edit graph + PDGD + `path_boosts`)** | **`0.3750`** | **`+0.1148`** | **`< 0.0001`** | `38` | **PASS** |

- **Takeaway:** The combined learner gained **`+0.1148` MRR** over the frozen baseline in this replay. Neither the ranking-weight-only nor the per-file-boost-only arm improved on the baseline. There is no graph-only arm or full-learner-minus-graph arm, so this result does not isolate the graph's contribution or its interactions with the other components.

---

## 2. Internal Real-Repo & Standalone Offline Benchmarks (Post-Overfitting Scrub)

### 2.1 50-Query Two-Repo Real Scoreboard (`scripts/eval_retrieval_scoreboard.py`)

Measured across `workspace-shield` (`25q`) and `super-pleb` (`25q`) after stripping all repository-specific and benchmark-specific vocabulary from `src/core/continuous_ranker.hpp`:

- **Overall (`50q`):** `MRR 0.7715`, `nDCG@5 0.6628`, `Recall@5 78.0%`, **`Recall@10 90.0%`**, `BundleCov@10 71.4%`, `Top1 68.0%`, **`ZeroHit 2.0%`**, **`p50 82.9 ms` / `p95 160.4 ms`** (down from `397.2 ms` in `v3.2.0`).
- **Per-repo:** `workspace-shield` (`25q`) `MRR 0.7940`, `R@10 89.3%`, `p50 94.2 ms`; `super-pleb` (`25q`) `MRR 0.7490`, `R@10 90.7%`, `p50 60.5 ms`.

### 2.2 Substantive Assertion Benchmark (`12 KB` Delivered Packets, `scripts/eval_honest_benchmark.py`)

Graded strictly on substantive `### Evidence:` blocks delivered inside the `12,288 B` host packet (excluding bare 1-hop filename mentions) with negation enforced across both primary evidence and exploratory tails:

| System | Assertion Coverage | Relevant-Group Recall | Topical Fidelity | Latency p50 |
| :--- | :---: | :---: | :---: | :---: |
| **Baseline: Pure BM25** | `0.6927` | `0.6458` | `0.4143` | `60.89 ms` |
| **Baseline: Repo-Map** | `0.4740` | `0.4323` | `0.0807` | `1.77 ms` |
| **AnisGuard V3 (`incumbent_v3`)** | **`0.8906`** | **`0.8906`** | **`0.5153`** | `75.91 ms` |

### 2.3 4-Domain Offline Retrieval & Learning Lab (`66` queries, `scripts/eval_retrieval_learning_lab.py`)

| Configuration | Recall@5 | MRR | nDCG@5 | Dictation/Typo MRR | Held-Out MRR | Distractor Rejection | Abstention | Latency p50 / p95 |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **A1: Pure Lexical BM25 (Cold)** | `0.7845` | `0.7974` | `0.7807` | `0.3472` | `1.0000` | `100.0%` | `100.0%` | `2.75 / 33.60 ms` |
| **A2: + Hygiene & Dictation Fuzzy (Cold)** | `0.9741` | `0.9914` | `0.9738` | `0.9722` | `1.0000` | `100.0%` | `100.0%` | `3.76 / 32.38 ms` |
| **A3: + Frozen Learned HeLa & Priors** | **`1.0000`** | **`0.9914`** | **`0.9824`** | **`0.9722`** | **`1.0000`** | `100.0%` | `100.0%` | **`2.72 / 32.92 ms`** |

- **Paired Bootstrap (`2,000` resamples):** `A2 vs A1 Overall MRR +0.1940` (`p = 0.0005`), `Dictation/Typo MRR +0.6250` (`p = 0.0005`).
- **All 6 Pathology & Robustness Gates:** `exact_disambiguation_e8_vs_88`, `hub_monopoly_resistance`, `poisoning_and_exact_undo`, `bitemporal_supersession_immunity`, `metamorphic_voice_stability`, and `long_1800_char_voice_rant_hook` — **6/6 PASS**.

---

## 3. Honest Cost & Architectural Scope Comparison vs. LLM-Graph Indexing

AnisGuard is **not** a drop-in replacement for LLM-driven global community summarization (such as Microsoft GraphRAG's map-reduce global sensemaking over large unstructured prose corpora). They target different operating envelopes:

| Dimension | AnisGuard (`gem-core` C++17) | LLM-Extracted Graph Indexing (e.g., GraphRAG) |
| :--- | :--- | :--- |
| **Indexing LLM API calls** | **`0`** (local C++17 tokenization + optional SourceLens AST + optional static lookup table) | Hundreds to thousands of LLM calls per corpus |
| **Per-query LLM API calls** | **`0`** (returns bounded local evidence packets to the coding agent) | 1+ LLM map/reduce synthesis calls per query |
| **Typical query latency (CPU-only)** | **`30–130 ms`** (measured on Intel i7-3630QM, 16 GB RAM) | Seconds to tens of seconds |
| **Best suited for** | Local repository code localization, exact symbol/AST neighborhoods, causal session memory, offline/air-gapped laptops, strict repo isolation & undo | Global thematic synthesis across unstructured document collections ("what are the overarching themes across 10,000 news articles?") |
| **Known limitations** | No LLM entity-relation extraction over unstructured prose; static `potion-base-8M` is English-trained (limited lift on zero-overlap code paraphrases); advisory CRAG abstention still has `26.6%` FAR on multi-session LongMemEval | High indexing token cost, slower incremental updates on rapid code edits, external model/API dependency |
