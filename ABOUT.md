# About AnisGuard

AnisGuard is a local-first C++17 and Python memory, retrieval, and repository-intelligence engine designed to keep coding sessions grounded, bounded, and verifiable without sending source trees to external indexing services.

## Core Architecture

1. **Native Engine (`gem-core`):**
   - Portable C++17 MCP server and retrieval engine (Linux + static Windows parity).
   - Combines O(postings) exact BM25F field scoring, SourceLens AST Personalized PageRank (`#include` / import / test edges), persisted 1024-bit SWAR FlyHash WTA similarity, submodular evidence packing, and Zstd cold archival storage.
   - Enforces fail-closed repository boundaries (`repo_scope`, descriptor identity guards, read-only peer isolation, and bounded packet budgets).

2. **3 + 3 Memory Tiers & Foundation:**
   - **Repository tiers:** `core_memory.md`, `episodic_memory.md`, and `archival_memory.md` under `.agents/memory/`, anchored by a bounded `project_genesis.md` foundation.
   - **Global tiers:** Explicit read-only global memory under `~/.anisguard/memory/global/` queried only when requested.
   - **Associative & Ranking Learning:** Reversible HeLa co-activation memory per repository and an 8-float Pairwise Differentiable Gradient Descent (PDGD) ranking learner with an optional compact global prior (`~/.anisguard/learning/global_pdgd_prior.json`) that shares general ranking instincts without sharing repository facts or inflating prompt tokens.

3. **Four Session Isolation Modes:**
   - `single_repo` — strict single-repository isolation (default).
   - `repo_with_peer_peek` — active repository plus owner-approved read-only peer repositories (`read_only_peer_repos` / `connected_scopes`), automatically revoked if `shield_config.json` changes.
   - `observer_read_only` — temp outside-the-repo read-only observer (`ANISGUARD_OBSERVER_MODE=1`, optional `ANISGUARD_OBSERVER_PEERS`) with zero disk, HeLa, or PDGD mutations.
   - `global_only` — explicit global-context session without repository peer expansion (`ANISGUARD_GLOBAL_ONLY_SESSION=1`).

## Starter Skills vs. Personal Skill Vault

Public source distributions intentionally bundle only minimal core starter skills (such as `.agents/skills/clear-context/` for finite-context discipline) and omit personal or machine-specific skill collections. Users can maintain their own private, lazy-loaded skill vault locally under `~/.anisguard/skill_vault/` without coupling it to public repository exports.
