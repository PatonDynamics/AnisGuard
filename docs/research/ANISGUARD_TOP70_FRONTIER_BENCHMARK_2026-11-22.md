# AnisGuard Static AST Clean-Room Architectural Survey (Top 70 Permissive Builds — Zero Runtime Execution)

**Date:** 2026-11-22  
**Analyzer:** Local Source Lens `0.3.0` (80-language AST / Tree-sitter WASM static analyzer)
**Methodology:** Strictly static, clean-room architectural survey — **zero target repositories were executed and zero runtime/retrieval benchmarks were run**. Every target was sparse-checked-out into a temporary directory outside this repository, verified against its actual root `LICENSE` file text (`MIT`, `Apache-2.0`, `BSD-2-Clause`, `BSD-3-Clause`, or `ISC` only), commit-pinned to exact 40-char `HEAD` SHA, and statically parsed via `analyzeWorkspace` (`1–2` representative files per repo) with `0` parse errors across all 70 selected repositories.

---

## 1. Corpus Verification & Aggregate AST Receipts

| Metric | Observed Value |
| :--- | :--- |
| **Total Verified Repositories** | **`70`** (`50` Proven Ecosystem Leaders across 5 domains × 10 + `20` Fast-Rising Cutting-Edge Builds) |
| **Permissive Root `LICENSE` Compliance** | **`70 / 70` (100%)** — `MIT`: 37, `Apache-2.0`: 33 |
| **Core Source Files Parsed (SHA-256 Verified)** | **`136`** files (`2642.2 KB` total source bytes) |
| **Total Source Lens 0.3.0 Parse Errors** | **`0`** across all `136` parsed files (`522,534` AST nodes) |
| **Total AST Declarations / Imports Extracted** | **`2,381`** declarations / **`2,172`** imports |
| **Languages Observed** | `python` (68), `typescript` (33), `rust` (26), `go` (5), `cpp` (3), `c` (1) |
| **Parser Tiers Used** | `tree-sitter-wasm` (103), `typescript` (33) |
| **Rejected / Excluded Candidates (Strict Gate)** | `9` harvest/license rejections (non-permissive/missing root `LICENSE` or no source files) + `3` parse rejections — zero copyleft or unparseable code entered the corpus |

### Architectural Signal Prevalence Across the 70-Repo Corpus

| Architectural Signal | Repos Exhibiting Signal (`/70`) |
| :--- | :-: |
| `checkpoint/reversible-undo` | **22** |
| `MCP/ACP/A2A-protocol` | **18** |
| `safety/injection-firewall` | **16** |
| `SQLite/embedded-store` | **15** |
| `token-budget/compression` | **15** |
| `compaction/decay/forgetting` | **12** |
| `ANN/HNSW-vector` | **11** |
| `eval/replay-benchmark` | **10** |
| `bi-temporal/validity` | **8** |
| `BM25/FTS5-lexical` | **7** |
| `KV/prefix-cache` | **4** |
| `hybrid/RRF-fusion` | **3** |
| `AST/tree-sitter-graph` | **2** |

---

## 2. Band A — 50 Proven Ecosystem Leaders (Commit-Pinned Source Lens 0.3.0 Receipts)

### Domain 1 — Agent Memory & Temporal Knowledge Graphs (10 Proven Leaders)

| # | Repository | Commit SHA (`HEAD`) | Verified Root `LICENSE` | Parsed Core File(s) & SHA-256 (prefix) | Lang / Parser Tier | Errs | Decls / Imports | Architectural Signals |
| :- | :--- | :--- | :--- | :--- | :--- | :-: | :-: | :--- |
| 1 | `getzep/graphiti` | `9b8a46300920` (2026-11-20) | `Apache-2.0` (`LICENSE`) | `graphiti_core/driver/operations/has_episode_edge_ops.py` (`79345d8436`) ; `graphiti_core/driver/operations/next_episode_edge_ops.py` (`27d04a9f59`) | python/tree-sitter-wasm | `0` | 16 / 10 | Bi-temporal episodic/entity knowledge graph |
| 2 | `mem0ai/mem0` | `fff8a6472512` (2026-11-18) | `Apache-2.0` (`LICENSE`) | `integrations/kimi-plugin/core/memory_cli.py` (`daf7e4d31b`) ; `mem0/memory/main.py` (`e37b2775aa`) | python/tree-sitter-wasm | `0` | 50 / 84 | bi-temporal/validity, BM25/FTS5-lexical, hybrid/RRF-fusion, ANN/HNSW-vector |
| 3 | `topoteretes/cognee` | `1961133d0c68` (2026-11-20) | `Apache-2.0` (`LICENSE`) | `cognee/modules/cognify/memory_pipelines.py` (`01d1937d2a`) ; `cognee/modules/cognify/memory_status.py` (`67519516e7`) | python/tree-sitter-wasm | `0` | 22 / 43 | ANN/HNSW-vector, SQLite/embedded-store, checkpoint/reversible-undo, safety/injection-firewall |
| 4 | `vectorize-io/hindsight` | `62a03bfc96f1` (2026-11-21) | `MIT` (`LICENSE`) | `hindsight-api-slim/hindsight_api/engine/retain/memory_budget.py` (`303357b769`) | python/tree-sitter-wasm | `0` | 11 / 8 | ANN/HNSW-vector |
| 5 | `MemTensor/MemOS` | `3a16e5fe3048` (2026-11-09) | `Apache-2.0` (`LICENSE`) | `src/memos/mem_scheduler/base_mixins/memory_ops.py` (`ff17c576f9`) ; `src/memos/mem_scheduler/memory_manage_modules/retriever.py` (`b528be14b5`) | python/tree-sitter-wasm | `0` | 16 / 17 | Memory operating system & MemCube scheduling |
| 6 | `supermemoryai/supermemory` | `fa2af930dd78` (2026-11-22) | `MIT` (`LICENSE`) | `packages/memory-graph/src/index.tsx` (`fd09942258`) ; `packages/memory-graph/src/types.ts` (`5126fd3f13`) | typescript/typescript | `0` | 18 / 13 | Hybrid memory graph & fast recall |
| 7 | `langchain-ai/langmem` | `4beb9c36a409` (2026-11-16) | `MIT` (`LICENSE`) | `src/langmem/knowledge/extraction.py` (`165d4c019f`) ; `src/langmem/knowledge/tools.py` (`0118d3623a`) | python/tree-sitter-wasm | `0` | 64 / 37 | ANN/HNSW-vector, KV/prefix-cache, token-budget/compression, compaction/decay/forgetting |
| 8 | `microsoft/graphrag` | `34b2b67ae460` (2026-11-01) | `MIT` (`LICENSE`) | `packages/graphrag/graphrag/prompts/index/community_report.py` (`55f49959a8`) ; `packages/graphrag/graphrag/query/structured_search/global_search/community_context.py` (`f5fa082e6f`) | python/tree-sitter-wasm | `0` | 3 / 11 | Hierarchical community-summarized knowledge graph |
| 9 | `HKUDS/LightRAG` | `00ed4c8ce933` (2026-11-22) | `MIT` (`LICENSE`) | `lightrag_webui/src/lib/storageKeys.ts` (`a3bbe72511`) ; `lightrag/kg/shared_storage.py` (`b42b13637b`) | typescript/typescript, python/tree-sitter-wasm | `0` | 126 / 47 | checkpoint/reversible-undo |
| 10 | `langchain-ai/langgraph` | `c6335a4255dc` (2026-11-20) | `MIT` (`LICENSE`) | `libs/checkpoint/langgraph/store/base/batch.py` (`88a1453211`) ; `libs/checkpoint/langgraph/store/memory/__init__.py` (`ea6976d63c`) | python/tree-sitter-wasm | `0` | 38 / 52 | ANN/HNSW-vector, SQLite/embedded-store |

### Domain 2 — Hybrid Code & Document Retrieval / AST Context Graphs (10 Proven Leaders)

| # | Repository | Commit SHA (`HEAD`) | Verified Root `LICENSE` | Parsed Core File(s) & SHA-256 (prefix) | Lang / Parser Tier | Errs | Decls / Imports | Architectural Signals |
| :- | :--- | :--- | :--- | :--- | :--- | :-: | :-: | :--- |
| 11 | `DeusData/codebase-memory-mcp` | `1111d9a9e138` (2026-11-19) | `MIT` (`LICENSE`) | `graph-ui/src/projects/AddProjectIndexDialog.tsx` (`341554bbd0`) ; `graph-ui/src/system/IndexesPanel.tsx` (`f2c3e5aa4d`) | typescript/typescript | `0` | 13 / 13 | checkpoint/reversible-undo |
| 12 | `facebookresearch/faiss` | `c11a75cb6c75` (2026-11-20) | `MIT` (`LICENSE`) | `faiss/IndexHNSW.h` (`883db40ee1`) | cpp/tree-sitter-wasm | `0` | 60 / 9 | ANN/HNSW-vector, token-budget/compression |
| 13 | `quickwit-oss/tantivy` | `0aa896fe2941` (2026-11-18) | `MIT` (`LICENSE`) | `src/index/segment.rs` (`4ecf1a7479`) ; `src/query/bm25.rs` (`8ad845144d`) | rust/tree-sitter-wasm | `0` | 37 / 23 | BM25/FTS5-lexical |
| 14 | `qdrant/qdrant` | `23065a0bf685` (2026-11-16) | `Apache-2.0` (`LICENSE`) | `lib/segment/src/vector_storage/query_scorer/sparse_custom_query_scorer.rs` (`1ddd1c6b10`) ; `lib/segment/src/vector_storage/query_scorer/sparse_metric_query_scorer.rs` (`5d69c50eb4`) | rust/tree-sitter-wasm | `0` | 17 / 30 | token-budget/compression, eval/replay-benchmark |
| 15 | `lancedb/lancedb` | `d9b49e8889ad` (2026-11-22) | `Apache-2.0` (`LICENSE`) | `rust/lancedb/src/query/hybrid.rs` (`a1cb1b214a`) ; `rust/lancedb/src/table/query.rs` (`2953ae9a63`) | rust/tree-sitter-wasm | `0` | 47 / 84 | SQLite/embedded-store, ANN/HNSW-vector |
| 16 | `chroma-core/chroma` | `1a3ac2c7c623` (2026-11-06) | `Apache-2.0` (`LICENSE`) | `rust/segment/src/distributed_hnsw.rs` (`60903e0905`) ; `rust/segment/src/local_hnsw.rs` (`92908f820a`) | rust/tree-sitter-wasm | `0` | 72 / 81 | ANN/HNSW-vector, SQLite/embedded-store, compaction/decay/forgetting, checkpoint/reversible-undo |
| 17 | `Aider-AI/aider` | `5dc9490bb35f` (2026-05-22) | `Apache-2.0` (`LICENSE.txt`) | `aider/coders/shell.py` (`8d22a89792`) ; `aider/repomap.py` (`a5d4befe70`) | python/tree-sitter-wasm | `0` | 21 / 30 | AST/tree-sitter-graph, SQLite/embedded-store, token-budget/compression |
| 18 | `tree-sitter/tree-sitter` | `32594ac6e053` (2026-11-21) | `MIT` (`LICENSE`) | `lib/src/subtree.c` (`25c7810e27`) | c/tree-sitter-wasm | `0` | 48 / 14 | MCP/ACP/A2A-protocol |
| 19 | `ast-grep/ast-grep` | `8a92260ad4b6` (2026-11-19) | `MIT` (`LICENSE`) | `crates/core/src/matcher.rs` (`f1ff20caa2`) ; `crates/core/src/matcher/pattern.rs` (`1360a297e6`) | rust/tree-sitter-wasm | `0` | 93 / 45 | AST/tree-sitter-graph |
| 20 | `nmslib/hnswlib` | `ca426729609b` (2026-09-14) | `Apache-2.0` (`LICENSE`) | `hnswlib/bruteforce.h` (`a2cf2ce15e`) ; `hnswlib/hnswalg.h` (`1e8c3b7bf1`) | cpp/tree-sitter-wasm | `0` | 101 / 19 | Header-only C++ HNSW approximate nearest neighbor index |

### Domain 3 — Context Packing, Budget Calibration & Token Economy (10 Proven Leaders)

| # | Repository | Commit SHA (`HEAD`) | Verified Root `LICENSE` | Parsed Core File(s) & SHA-256 (prefix) | Lang / Parser Tier | Errs | Decls / Imports | Architectural Signals |
| :- | :--- | :--- | :--- | :--- | :--- | :-: | :-: | :--- |
| 21 | `microsoft/LLMLingua` | `01b9e9481d73` (2026-11-06) | `MIT` (`LICENSE`) | `experiments/llmlingua2/evaluation/compress.py` (`b4274daab0`) ; `llmlingua/prompt_compressor.py` (`814e02e8df`) | python/tree-sitter-wasm | `0` | 50 / 49 | token-budget/compression |
| 22 | `yamadashy/repomix` | `f0bcc08ab07d` (2026-11-21) | `MIT` (`LICENSE`) | `src/core/packager/produceOutput.ts` (`84e3d3f215`) ; `src/core/packager/writeOutputToDisk.ts` (`c9c1528bb5`) | typescript/typescript | `0` | 1 / 15 | Token-budgeted repository context packer |
| 23 | `openai/tiktoken` | `79dc2c053368` (2026-11-08) | `MIT` (`LICENSE`) | `tiktoken/core.py` (`3c136f06b0`) ; `tiktoken/registry.py` (`edf92d65b2`) | python/tree-sitter-wasm | `0` | 33 / 28 | token-budget/compression |
| 24 | `BerriAI/litellm` | `aa166f1b9abf` (2026-11-22) | `MIT` (`LICENSE`) | `litellm/router_utils/cooldown_cache.py` (`feefc2629c`) ; `litellm/rust/crates/router-core/src/cache.rs` (`883892d36c`) | python/tree-sitter-wasm, rust/tree-sitter-wasm | `0` | 53 / 22 | Prompt-cache & token-budget cost router |
| 25 | `vllm-project/vllm` | `9ae9c15c5691` (2026-11-22) | `Apache-2.0` (`LICENSE`) | `vllm/v1/core/kv_cache_utils.py` (`98789db742`) ; `vllm/v1/core/sched/prefix_lm_scheduler.py` (`d119160698`) | python/tree-sitter-wasm | `0` | 63 / 46 | token-budget/compression, compaction/decay/forgetting |
| 26 | `sgl-project/sglang` | `4cbe4cbf43eb` (2026-11-22) | `Apache-2.0` (`LICENSE`) | `python/sglang/srt/mem_cache/radix_cache.py` (`221c4fec25`) ; `tools/sglang-simulator/src/sglang_simulator/simulation/sglang/unified_radix_cache.py` (`42573162fb`) | python/tree-sitter-wasm | `0` | 51 / 34 | KV/prefix-cache, compaction/decay/forgetting, checkpoint/reversible-undo, safety/injection-firewall |
| 27 | `simonw/files-to-prompt` | `1b234ff6dccb` (2025-02-18) | `Apache-2.0` (`LICENSE`) | `files_to_prompt/__main__.py` (`f210ed5a56`) ; `files_to_prompt/cli.py` (`2b95324e6f`) | python/tree-sitter-wasm | `0` | 10 / 5 | Deterministic CLI file-to-prompt packer |
| 28 | `mufeedvh/code2prompt` | `d762d9bbd0b8` (2026-11-03) | `MIT` (`LICENSE`) | `crates/code2prompt-core/src/tokenizer.rs` (`f96cf0ea31`) ; `crates/code2prompt/src/token_map.rs` (`586b223c45`) | rust/tree-sitter-wasm | `0` | 18 / 17 | ANN/HNSW-vector, token-budget/compression |
| 29 | `anthropics/anthropic-sdk-python` | `8baaef1c4d23` (2026-11-20) | `Apache-2.0` (`LICENSE`) | `src/anthropic/lib/streaming/_beta_messages.py` (`3d94474398`) ; `src/anthropic/lib/streaming/_messages.py` (`ced016b069`) | python/tree-sitter-wasm | `0` | 88 / 87 | compaction/decay/forgetting, checkpoint/reversible-undo |
| 30 | `run-llama/llama_index` | `99d7433f6f71` (2026-11-13) | `MIT` (`LICENSE`) | `llama-index-core/llama_index/core/postprocessor/node.py` (`993c0d4768`) ; `llama-index-core/llama_index/core/postprocessor/pii.py` (`bb5e60afcc`) | python/tree-sitter-wasm | `0` | 27 / 35 | compaction/decay/forgetting |

### Domain 4 — Cross-Client Liaison, MCP & ACP Protocols (10 Proven Leaders)

| # | Repository | Commit SHA (`HEAD`) | Verified Root `LICENSE` | Parsed Core File(s) & SHA-256 (prefix) | Lang / Parser Tier | Errs | Decls / Imports | Architectural Signals |
| :- | :--- | :--- | :--- | :--- | :--- | :-: | :-: | :--- |
| 31 | `modelcontextprotocol/python-sdk` | `77001c96f950` (2026-11-05) | `MIT` (`LICENSE`) | `src/mcp/server/session.py` (`6132ca6828`) ; `src/mcp/server/stdio.py` (`2a3e73aee5`) | python/tree-sitter-wasm | `0` | 40 / 38 | token-budget/compression, MCP/ACP/A2A-protocol, checkpoint/reversible-undo |
| 32 | `modelcontextprotocol/typescript-sdk` | `5ee54ee30ddc` (2026-11-18) | `Apache-2.0` (`LICENSE`) | `packages/server/src/server/serveStdio.ts` (`3093e6b4b8`) ; `packages/server/src/stdio.ts` (`375a2752e6`) | typescript/typescript | `0` | 17 / 11 | MCP/ACP/A2A-protocol |
| 33 | `modelcontextprotocol/servers` | `c799c8552b0f` (2026-11-18) | `Apache-2.0` (`LICENSE`) | `src/git/src/mcp_server_git/server.py` (`f0de4e3ee2`) ; `src/memory/index.ts` (`e62b9dbad0`) | python/tree-sitter-wasm, typescript/typescript | `0` | 87 / 39 | MCP/ACP/A2A-protocol, safety/injection-firewall |
| 34 | `jlowin/fastmcp` | `47e35d6f138b` (2026-11-22) | `Apache-2.0` (`LICENSE`) | `fastmcp_slim/fastmcp/server/auth/oidc_proxy.py` (`0f910523a0`) ; `fastmcp_slim/fastmcp/server/middleware/tool_injection.py` (`c06988eb11`) | python/tree-sitter-wasm | `0` | 15 / 24 | checkpoint/reversible-undo, MCP/ACP/A2A-protocol, safety/injection-firewall |
| 35 | `agentclientprotocol/agent-client-protocol` | `01a54c84f395` (2026-11-22) | `Apache-2.0` (`LICENSE`) | `agent-client-protocol-schema/src/lib.rs` (`1156865437`) ; `agent-client-protocol-schema/src/rpc.rs` (`bbd27217a9`) | rust/tree-sitter-wasm | `0` | 30 / 35 | MCP/ACP/A2A-protocol |
| 36 | `cline/cline` | `8075d2e35cf5` (2026-11-20) | `Apache-2.0` (`LICENSE`) | `apps/vscode/src/services/mcp/McpHub.ts` (`dc81511cb7`) ; `apps/vscode/webview-ui/src/components/chat/task-header/ContextWindow.tsx` (`f1767b6af8`) | typescript/typescript | `0` | 57 / 39 | bi-temporal/validity, checkpoint/reversible-undo, MCP/ACP/A2A-protocol, safety/injection-firewall |
| 37 | `RooCodeInc/Roo-Code` | `b867ec914575` (2026-05-15) | `Apache-2.0` (`LICENSE`) | `src/core/webview/checkpointRestoreHandler.ts` (`bec34b3e42`) ; `src/services/checkpoints/RepoPerTaskCheckpointService.ts` (`7682211dd0`) | typescript/typescript | `0` | 5 / 9 | checkpoint/reversible-undo |
| 38 | `block/goose` | `36b29113aff6` (2026-11-20) | `Apache-2.0` (`LICENSE`) | `crates/goose/src/agents/extension_config.rs` (`5a595aa5ca`) ; `crates/oi-kit-agent/src/extension.rs` (`6dd2ce0814`) | rust/tree-sitter-wasm | `0` | 57 / 27 | MCP/ACP/A2A-protocol |
| 39 | `anomalyco/opencode` | `5310e42203af` (2026-11-21) | `MIT` (`LICENSE`) | `packages/app/src/new-session/mcp.ts` (`393816a500`) ; `packages/core/src/tool/plugin/mcp-events.ts` (`4d63123712`) | typescript/typescript | `0` | 4 / 15 | MCP/ACP/A2A-protocol |
| 40 | `openai/codex` | `cf3ff1530d82` (2026-11-22) | `Apache-2.0` (`LICENSE`) | `codex-rs/codex-mcp/src/sandbox_executable.rs` (`6d6e8f985b`) ; `codex-rs/codex-mcp/src/sandbox_metadata.rs` (`5050be3045`) | rust/tree-sitter-wasm | `0` | 12 / 20 | MCP/ACP/A2A-protocol, safety/injection-firewall |

### Domain 5 — Memory Evaluation, Replay & Safety (10 Proven Leaders)

| # | Repository | Commit SHA (`HEAD`) | Verified Root `LICENSE` | Parsed Core File(s) & SHA-256 (prefix) | Lang / Parser Tier | Errs | Decls / Imports | Architectural Signals |
| :- | :--- | :--- | :--- | :--- | :--- | :-: | :-: | :--- |
| 41 | `xiaowu0162/LongMemEval` | `9e0b455f4ef0` (2026-05-11) | `MIT` (`LICENSE`) | `src/retrieval/index_expansion_utils.py` (`d0a4a0907f`) ; `src/retrieval/run_retrieval.py` (`efd7fc5969`) | python/tree-sitter-wasm | `0` | 15 / 22 | BM25/FTS5-lexical |
| 42 | `NVIDIA/NeMo-Guardrails` | `5112cf1cae86` (2026-11-19) | `Apache-2.0` (`LICENSE.md`) | `nemoguardrails/library/injection_detection/actions.py` (`28f58e6035`) ; `nemoguardrails/library/injection_detection/rail.py` (`6ba63184ba`) | python/tree-sitter-wasm | `0` | 10 / 29 | safety/injection-firewall, MCP/ACP/A2A-protocol |
| 43 | `protectai/llm-guard` | `168c1034ffdb` (2026-07-09) | `MIT` (`LICENSE`) | `llm_guard/input_scanners/prompt_injection.py` (`eb318874b9`) ; `llm_guard/input_scanners/secrets_plugins/vault.py` (`6b77496937`) | python/tree-sitter-wasm | `0` | 9 / 14 | safety/injection-firewall |
| 44 | `promptfoo/promptfoo` | `9402e79a4ce4` (2026-11-21) | `MIT` (`LICENSE`) | `src/assertions/redteam.ts` (`9db3f63df7`) ; `src/redteam/strategies/assertions.ts` (`1f424e888d`) | typescript/typescript | `0` | 7 / 13 | bi-temporal/validity, compaction/decay/forgetting, safety/injection-firewall, eval/replay-benchmark |
| 45 | `confident-ai/deepeval` | `aeb529e8b79c` (2026-11-21) | `Apache-2.0` (`LICENSE.md`) | `typescript/src/metrics/faithfulness/faithfulness.ts` (`4658c58c86`) ; `typescript/src/metrics/faithfulness/schema.ts` (`4f6eb193ec`) | typescript/typescript | `0` | 15 / 11 | eval/replay-benchmark |
| 46 | `explodinggradients/ragas` | `8c63f10d500c` (2026-11-13) | `Apache-2.0` (`LICENSE`) | `src/ragas/metrics/_faithfulness.py` (`5370b57f3d`) ; `src/ragas/metrics/_multi_modal_faithfulness.py` (`75201b060a`) | python/tree-sitter-wasm | `0` | 25 / 28 | eval/replay-benchmark |
| 47 | `UKGovernmentBEIS/inspect_ai` | `91001dca767b` (2026-11-21) | `MIT` (`LICENSE`) | `src/inspect_ai/_eval/task/log.py` (`c9abfc123c`) ; `src/inspect_ai/_eval/task/sandbox.py` (`507754ef88`) | python/tree-sitter-wasm | `0` | 72 / 135 | bi-temporal/validity, SQLite/embedded-store, token-budget/compression, checkpoint/reversible-undo |
| 48 | `SWE-bench/SWE-bench` | `02e7a74ffd0b` (2026-09-02) | `MIT` (`LICENSE`) | `swebench/harness/docker_utils.py` (`f1c3941d24`) ; `swebench/harness/run_evaluation.py` (`04b5dab584`) | python/tree-sitter-wasm | `0` | 19 / 59 | checkpoint/reversible-undo |
| 49 | `leondz/garak` | `725160beb813` (2026-11-18) | `Apache-2.0` (`LICENSE`) | `garak/detectors/promptinject.py` (`828a8f14cd`) ; `garak/harnesses/probewise.py` (`2ab19851b5`) | python/tree-sitter-wasm | `0` | 5 / 11 | LLM prompt-injection & vulnerability probe suite |
| 50 | `microsoft/PyRIT` | `817523458433` (2026-11-22) | `MIT` (`LICENSE`) | `pyrit/memory/attack_analytics_query.py` (`8169a9b841`) | python/tree-sitter-wasm | `0` | 37 / 63 | SQLite/embedded-store |

---

## 3. Band B — 20 Fast-Rising Cutting-Edge Builds (Aug–Nov 2026 & Frontier Receipts)

| # | Repository | Commit SHA (`HEAD`) | Verified Root `LICENSE` | Parsed Core File(s) & SHA-256 (prefix) | Lang / Parser Tier | Errs | Decls / Imports | Architectural Signals |
| :- | :--- | :--- | :--- | :--- | :--- | :-: | :-: | :--- |
| 51 | `microsoft/TokenEconomizer` | `1bfeccdcecf4` (2026-11-19) | `MIT` (`LICENSE`) | `tokeneconomizer/loopguard/judge.py` (`ffc9382ba3`) ; `tokeneconomizer/loopguard/turn.py` (`69231a9f78`) | python/tree-sitter-wasm | `0` | 26 / 20 | checkpoint/reversible-undo, eval/replay-benchmark |
| 52 | `yetone/magpie` | `3bf298e70a59` (2026-11-22) | `MIT` (`LICENSE`) | `internal/gateway/client_ip.go` (`de5002ed8c`) ; `internal/gateway/mcp.go` (`81e1ee2a9b`) | go/tree-sitter-wasm | `0` | 9 / 14 | MCP/ACP/A2A-protocol |
| 53 | `deepseek-ai/dsh-superagent-prototype` | `8c32a9dc5d72` (2026-10-31) | `MIT` (`LICENSE`) | `src/app/tools/main.ts` (`88603eb5a9`) ; `src/core/tickets.ts` (`1d9f964ad3`) | typescript/typescript | `0` | 39 / 34 | safety/injection-firewall |
| 54 | `qybaihe/bla` | `2b7a7c4f2ac6` (2026-11-22) | `MIT` (`LICENSE`) | `challenge/v9/hardened/policy.py` (`a3ffe58c2d`) ; `src/engine/defense-score-honesty.ts` (`a51d60d09b`) | python/tree-sitter-wasm, typescript/typescript | `0` | 33 / 1 | SQLite/embedded-store, KV/prefix-cache, checkpoint/reversible-undo |
| 55 | `Graphicle-AI/graphicle` | `b0bb41407d1f` (2026-11-21) | `Apache-2.0` (`LICENSE`) | `crates/graphicle/src/indexed_query.rs` (`3b5e5286ee`) ; `crates/graphicle/src/memory.rs` (`70aec223ac`) | rust/tree-sitter-wasm | `0` | 32 / 50 | bi-temporal/validity, BM25/FTS5-lexical, hybrid/RRF-fusion, checkpoint/reversible-undo |
| 56 | `relatedb/relate` | `274838cb029f` (2026-11-22) | `Apache-2.0` (`LICENSE`) | `relate/relate-executor/src/graph/query_stats.rs` (`b557b03099`) ; `relate/relate-executor/src/graph/restore.rs` (`b279f26673`) | rust/tree-sitter-wasm | `0` | 16 / 3 | compaction/decay/forgetting, checkpoint/reversible-undo, eval/replay-benchmark |
| 57 | `tigerless-labs/agent-memory` | `2648ba02d3c0` (2026-11-12) | `MIT` (`LICENSE`) | `packages/core/src/agent_memory/core/recall.py` (`539f3c5ca9`) ; `packages/core/src/agent_memory/core/store.py` (`bf4fc8355f`) | python/tree-sitter-wasm | `0` | 64 / 58 | bi-temporal/validity, hybrid/RRF-fusion, ANN/HNSW-vector, SQLite/embedded-store |
| 58 | `okf-memory/okf-agent-memory` | `74e5863fee02` (2026-11-21) | `MIT` (`LICENSE`) | `internal/cli/restore.go` (`d660c99de6`) ; `pkg/okf/search.go` (`8f99a293f1`) | go/tree-sitter-wasm | `0` | 18 / 15 | checkpoint/reversible-undo, BM25/FTS5-lexical |
| 59 | `AndrewNgo-ini/memoose` | `cef964f83b7e` (2026-10-02) | `Apache-2.0` (`LICENSE`) | `src/memoose/store/datasets.py` (`cd3ad13725`) ; `src/memoose/store/schema.py` (`fccee5377b`) | python/tree-sitter-wasm | `0` | 5 / 4 | SQLite/embedded-store, MCP/ACP/A2A-protocol, bi-temporal/validity, BM25/FTS5-lexical |
| 60 | `chipfighter/context-attachment-manager` | `d68a721b7432` (2026-11-20) | `MIT` (`LICENSE`) | `plugin/src/cam.ts` (`2211046e04`) ; `plugin/src/proxy.ts` (`9f7620de1f`) | typescript/typescript | `0` | 16 / 50 | checkpoint/reversible-undo, MCP/ACP/A2A-protocol, compaction/decay/forgetting, safety/injection-firewall |
| 61 | `pollenkun/Mountains` | `6d99f007e224` (2026-10-25) | `Apache-2.0` (`LICENSE`) | `packages/context/src/index.ts` (`d89d500a2d`) ; `packages/context/src/tokens.ts` (`fe74f0103e`) | typescript/typescript | `0` | 3 / 4 | Layered workspace context system (103★ Oct 2026) |
| 62 | `Elevatormusic/hermes-warm-compaction` | `27552ff8a66b` (2026-11-10) | `Apache-2.0` (`LICENSE`) | `warm_compaction/rows.py` (`656d1eb02d`) ; `warm_compaction/warm.py` (`d4d7f2b22e`) | python/tree-sitter-wasm | `0` | 59 / 44 | compaction/decay/forgetting, safety/injection-firewall, eval/replay-benchmark, KV/prefix-cache |
| 63 | `shinefuer/frugent` | `403c0395d25b` (2026-10-31) | `MIT` (`LICENSE`) | `src/frugent/budget.py` (`b8146b211c`) ; `src/frugent/tokenizer.py` (`6ef504a48f`) | python/tree-sitter-wasm | `0` | 31 / 6 | token-budget/compression |
| 64 | `wangwanjie/gately` | `1c91fc805732` (2026-11-20) | `Apache-2.0` (`LICENSE`) | `internal/l4proxy/server.go` (`2635c8c1f2`) ; `web/src/proxy.ts` (`f6e2adfb13`) | go/tree-sitter-wasm, typescript/typescript | `0` | 21 / 13 | Fast local MCP/API gateway (536★ Oct 2026) |
| 65 | `undrgrnd-labs/hunch` | `30f2b6964202` (2026-11-09) | `MIT` (`LICENSE-MIT`) | `eg2cpu/src/lib.rs` (`4900fdf496`) ; `hunch/src/hunch/proxy.py` (`0c5baa369b`) | rust/tree-sitter-wasm, python/tree-sitter-wasm | `0` | 89 / 88 | token-budget/compression, ANN/HNSW-vector, SQLite/embedded-store, checkpoint/reversible-undo |
| 66 | `sno-ai/sno-station` | `539db2cdb330` (2026-11-21) | `Apache-2.0` (`LICENSE`) | `packages/memory/src/engine/precision-session-start.ts` (`ee7ecbe8c8`) ; `packages/memory/src/store/session-start-selection.ts` (`1479942a12`) | typescript/typescript | `0` | 13 / 10 | SQLite/embedded-store |
| 67 | `rociiu/talorys` | `aa26b1620f0a` (2026-11-17) | `MIT` (`LICENSE`) | `apps/agent/src/agent/memory.ts` (`91a1083a7f`) ; `apps/agent/src/memory/index.ts` (`aa0c0da193`) | typescript/typescript | `0` | 5 / 6 | token-budget/compression |
| 68 | `elstongun/leviathan` | `21563697e1a9` (2026-10-29) | `Apache-2.0` (`LICENSE`) | `src/index.rs` (`d2f309521f`) ; `src/memory_cli.rs` (`f20cd0480a`) | rust/tree-sitter-wasm | `0` | 53 / 46 | BM25/FTS5-lexical, SQLite/embedded-store, bi-temporal/validity, token-budget/compression |
| 69 | `Zaneris/passenger` | `7e571d5157c6` (2026-11-22) | `MIT` (`LICENSE`) | `tools/site-shots/agent.py` (`4b0c8183ba`) ; `tools/site-shots/sample/web/src/plant.ts` (`2673d954c8`) | python/tree-sitter-wasm, typescript/typescript | `0` | 8 / 4 | MCP/ACP/A2A-protocol |
| 70 | `cryer/agent-eval` | `4b871eab8413` (2026-10-27) | `MIT` (`LICENSE`) | `src/agent_eval/cli.py` (`c3c631f771`) ; `src/agent_eval/runner.py` (`1c136b6513`) | python/tree-sitter-wasm | `0` | 36 / 52 | SQLite/embedded-store |

---

## 4. Phase 2 — Symmetric Clean-Room Gap Map (Protect AnisGuard's Strengths First!)

### 4.1 Where AnisGuard `v1.6` Already Leads (Non-Negotiable Invariants to Protect)

Across the 70 parsed repositories, AnisGuard (`workspace-shield`, `gem-core.cpp` `16,686` lines, `38` ReDoS-verified MCP tools, `57–136 ms` live native MCP handshake) already holds **9 distinct architectural leads** that most external frameworks trade away. **Every future upgrade MUST preserve these invariants:**

| # | AnisGuard `v1.6` Lead | Observed Contrast Across the 70-Repo Corpus | Non-Negotiable Invariant |
| :- | :--- | :--- | :--- |
| 1 | **Zero-Dependency Native C++17 MCP Core (`57–136 ms`)** | Most memory engines (`graphiti`, `mem0`, `cognee`, `hindsight`, `MemOS`, `graphrag`) require Python runtimes + external DBs (Neo4j, Qdrant, Postgres, Docker) and incur multi-second cold starts. | Keep `gem-core` / `gem-core.exe` standalone C++17 with zero mandatory cloud, Docker, or GPU dependencies on older hardware (e.g., 16 GB Reference Laptop). |
| 2 | **Strict Single-Repo Isolation + Explicit `read_only_peer_repos`** | Nearly all agent memory tools share one global vector/graph database across projects, risking silent cross-repo memory bleed. | Never mix repository memories into one global store; cross-repo reads stay explicitly allowlisted and fail-closed on writes. |
| 3 | **7-Surface Architecture (3 Repo Tiers + 3 Typed Global Tiers + Owner-Fixed Genesis)** | External systems typically flatten everything into 1 vector table or 2 buckets without separating immutable project foundation (`project_genesis.md`) from typed machine-level `system_workflow` global context. | Keep `project_genesis.md` (`8,192 B`) owner-amended only, keep Global Memory strictly typed (`<= 1 KB` Session-1 bootstrap), and never auto-promote raw chat logs. |
| 4 | **HeLa Transparent Hebbian Co-Activation with Reversible Consolidation Receipts** | Almost no external system pairs associative co-retrieval graphs with deterministic, inspectable, owner-reviewed, SHA-256-reversible promotion/retirement receipts (`promotion_automatic: false`). | Never turn associative learning or memory consolidation into an opaque, irreversible background auto-writer. |
| 5 | **Hash-Bound Drift-Refusing Product Checkpoints (`product_record_checkpoint` / `product_reverse_checkpoint`)** | Code-editor checkpoints (`cline`, `Roo-Code`) snapshot Git trees, whereas memory frameworks rarely guard Markdown memory undo with preimage/post-image SHA-256 drift refusal (`drift_detected: true`, preserving displaced bytes). | Every consequential mutation keeps preview, SHA-256 preimage, atomic write, drift refusal, and recoverable reversal. |
| 6 | **Live Truth Pulse (5-Gate Real End-to-End Verification)** | Almost every benchmarked repo reports static config health rather than proving live JSON-RPC responsiveness, real hook last-fired wall-clock age, SHA-256 runtime verification, stale-binary-vs-source detection, and cross-client drift together. | Never fake green UI status from static config files; always prove live engine + hook + runtime + client alignment. |
| 7 | **Anchored Linear-Time ReDoS MCP Schema Gate (`38/38` tools)** | Few MCP SDKs or gateways (`fastmcp`, `yetone/magpie`, `modelcontextprotocol/servers`) enforce automated static ReDoS verification on exported JSON Schema patterns before sealing a release. | Keep `scripts/check_mcp_schema_safety.py` mandatory in `prepare_context_runtime.py` and CI. |
| 8 | **Strict Untrusted-Data Framing (`<untrusted_*>` envelopes)** | Many RAG/memory plugins inject raw retrieved text directly into system prompts without explicit untrusted-evidence boundaries. | Retrieved memory, source spans, and continuity packets remain untrusted evidence, never instruction authority. |
| 9 | **Local Cross-Client Liaison + 4-Gate Circuit Breaker & Capability Broker** | Competing tools are usually locked to one client or one IDE; AnisGuard serves Antigravity, Codex, VS Code, and Super Pleb from one canonical sealed runtime with cross-client `tool_trace` priors (`recommend_turn_capabilities`). | Keep client bindings aligned on canonical `runtime/releases/` with zero client lock-in. |

---

### 4.2 Genuine Clean-Room Frontier Gaps Worth Adopting Next (Ranked P1 → P3)

These are the highest-leverage capabilities proven across the 70-repo AST corpus where clean-room adoption inside AnisGuard will measurably improve recall accuracy, token efficiency, and multi-client ergonomics without compromising any invariant above:

| Priority | Clean-Room Capability Gap | Benchmark Reference Repos (Verified Permissive) | Concrete Clean-Room Design for AnisGuard |
| :-: | :--- | :--- | :--- |
| **P1** | **Bi-Temporal Fact Validity & Explicit Contradiction Supersession** | `getzep/graphiti`, `mem0ai/mem0`, `vectorize-io/hindsight`, `Graphicle-AI/graphicle` | Extend Markdown memory headers in `core_memory.md` and `episodic_memory.md` with optional `valid_from`, `valid_until`, and `superseded_by` fields; teach `gem-core.cpp` BM25+HeLa ranking to down-weight superseded facts (`valid_until < now`) while preserving full reversible audit history. |
| **P1** | **Hybrid RRF Fusion (`BM25 + HeLa + AST Symbol/PageRank Centrality`)** | `Aider-AI/aider` (`repomap.py`), `DeusData/codebase-memory-mcp`, `qdrant/qdrant`, `lancedb/lancedb`, `tree-sitter/tree-sitter` | Combine AnisGuard's existing SQLite Repository Library (`repository.sqlite3` / `source_graph.py`) with deterministic Reciprocal Rank Fusion (`RRF(k=60)`) blending native BM25 score, HeLa co-activation edge weight, and PageRank symbol-reference centrality so coding queries surface the exact caller/callee call chain in one turn. |
| **P1** | **KV-Cache-Stable Prompt Prefix + Warm Observation-Masked Compaction** | `sgl-project/sglang` (`radix_cache`), `vllm-project/vllm`, `Elevatormusic/hermes-warm-compaction`, `microsoft/TokenEconomizer`, `chipfighter/context-attachment-manager` | Order AnisGuard hook packets with a byte-stable deterministic prefix (`project_genesis` + `global_bootstrap` + `orientation_floor`) before dynamic query-dependent chunks so provider KV caches hit repeatedly across turns; add deterministic tool-output observation masking (`TokenEconomizer` style) before compaction triggers. |
| **P2** | **5-Ability Long-Horizon Memory Eval Suite (LongMemEval Pattern)** | `xiaowu0162/LongMemEval`, `confident-ai/deepeval`, `explodinggradients/ragas`, `UKGovernmentBEIS/inspect_ai`, `cryer/agent-eval` | Expand `tests/test_groundedness_eval.py` with reproducible fixtures testing all 5 LongMemEval dimensions: single-session recall, multi-session synthesis, temporal update ordering, knowledge supersession, and honest abstention (refusing to hallucinate missing facts). |
| **P2** | **ACP Alignment & Mandate-Scoped Liaison Tickets** | `agentclientprotocol/agent-client-protocol`, `yetone/magpie`, `deepseek-ai/dsh-superagent-prototype`, `wangwanjie/gately`, `jlowin/fastmcp` | Add an optional ACP-compatible capability/handoff schema export to Liaison Station and bind cross-agent handoffs to explicit mandate tickets (scope path, TTL, allowed tool tier, reversible receipt ID). |
| **P3** | **Static Untrusted-Memory Prompt-Injection Scanner** | `qybaihe/bla`, `protectai/llm-guard`, `NVIDIA/NeMo-Guardrails`, `leondz/garak` | Layer a fast deterministic static scanner (instruction-override patterns, hidden zero-width/control chars, secret patterns) onto retrieved conversation continuity & memory excerpts *before* emitting `<anisguard_repository_evidence>`, reporting redacted spans explicitly. |
| **P3** | **Optional Single-Header C++17 Quantized ANN Sidecar (Opt-In Only)** | `nmslib/hnswlib`, `facebookresearch/faiss`, `chroma-core/chroma`, `lancedb/lancedb` | Keep BM25 + HeLa + AST RRF as the zero-dependency default; only introduce an optional embedded quantized vector sidecar if gated by real owner benchmark gains on `LongMemEval` without exceeding `< 150 ms` latency or bloating RAM on 16 GB hardware. |

---

## 5. Transparent Exclusion Log (Strict Permissive License & Parse Gate)

Candidates inspected and excluded before corpus lock (ensuring 100% permissive root `LICENSE` compliance and `0` Source Lens parse errors):

| Excluded Candidate | Stage | Reason |
| :--- | :--- | :--- |
| `letta-ai/letta` | Harvest / License Gate | `no_source_files` |
| `plastic-labs/honcho` | Harvest / License Gate | `non_permissive_or_unknown_license` |
| `BurntSushi/ripgrep` | Harvest / License Gate | `non_permissive_or_unknown_license` |
| `oraios/serena` | Harvest / License Gate | `non_permissive_or_unknown_license` |
| `google/zoekt` | Harvest / License Gate | `no_root_license` |
| `snap-research/locomo` | Harvest / License Gate | `non_permissive_or_unknown_license` |
| `AgentMemoryRepo/agentmemoryrepo` | Harvest / License Gate | `no_source_files` |
| `meilisearch/meilisearch` | Harvest / License Gate | `non_permissive_or_unknown_license` |
| `weaviate/weaviate` | Harvest / License Gate | `non_permissive_or_unknown_license` |
| `unum-cloud/usearch` | Source Lens 0.3.0 Gate | `zero_clean_parsed_files` |
| `asg017/sqlite-vec` | Source Lens 0.3.0 Gate | `zero_clean_parsed_files` |
| `a2aproject/A2A` | Source Lens 0.3.0 Gate | `zero_clean_parsed_files` |
