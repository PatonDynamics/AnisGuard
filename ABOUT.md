# About AnisGuard

AnisGuard is a local-first adaptive learning engine for AI coding assistants. It combines persistent project memory, intelligent code search and context management to connect your code, decisions and development history across sessions.

Ask something like *"Why did we rule out the previous retry design?"* AnisGuard can return source excerpts and any relevant recorded decision, within the configured evidence limit. It does not send the source tree to an external indexing service; your coding assistant controls what it sends to its own provider.

## Core Architecture

1. **Native C++17 Search & MCP Engine (`gem-core` / `gem-core.exe`):**
   - Portable C++17 MCP server and local retrieval engine for Linux with a statically linked Windows build.
   - Ranks candidates from lexical matches and optional structural or learned relationships. Near-duplicate filtering shapes the returned packet; compressed archive retrieval adds older memory when the selected policy includes it. See `ARCHITECTURE.md` for the algorithms.
   - Enforces fail-closed repository boundaries (`repo_scope`, POSIX directory descriptor checks, read-only peer locks, and byte-capped packets).

2. **Memory: 3 + 3 Tiers & Foundation:**
   - **Repository tiers (3):** Durable facts (`core_memory.md`), recent causal checkpoints (`episodic_memory.md`), and rotated history (`archival_memory.md`) under `.agents/memory/`, anchored by a short founding note (`project_genesis.md`, not a tier).
   - **Shared workstation tiers (3):** The same three categories for workstation-wide guidance under `~/.anisguard/memory/global/`. Available `on_demand` by default (configurable to `off` or `session_bootstrap`), with changes gated behind explicit separate review.
   - **Reversible Learning:** Per-repository HeLa file co-activation memory and an 8-float PDGD ranking learner, both reversible. An optional compact global prior (`~/.anisguard/learning/global_pdgd_prior.json`) stores only the 8 ranking weights (zero file paths or project facts) to warm-start new repositories.

3. **Four Session Isolation Modes:**
   - **`single_repo`** *(default)* — strict single-repository isolation.
   - **`repo_with_peer_peek`** — active repository plus read-only peer repositories you explicitly allow (`read_only_peer_repos` / `connected_scopes`), revoked automatically if `.agents/shield_config.json` changes.
   - **`observer_read_only`** — temporary outside-the-repo read-only session (`ANISGUARD_OBSERVER_MODE=1`, optional `ANISGUARD_OBSERVER_PEERS`) that never mutates project files or learning state.
   - **`global_only`** — explicit shared-guidance session without reading other repositories (`ANISGUARD_GLOBAL_ONLY_SESSION=1`).

## Starter Skills vs. Your Local Skill Vault

Public source distributions bundle only minimal portable starter skills (such as `.agents/skills/clear-context/`) and omit personal skill collections. Your personal skills stay outside the repository: the on-demand skill-vault scanner indexes installed plugins (`~/.gemini/config/plugins/`), your local vault (`~/.gemini/skill_vault/`), user skills (`~/.gemini/config/skills/`), and optional repository skills into `~/.anisguard/skill-vault-index.json`.

Start with the user guide (`docs/AnisGuard-Guide.md`) in the source repository or the Quick Start in `README.md`. See also the [security policy](SECURITY.md).
