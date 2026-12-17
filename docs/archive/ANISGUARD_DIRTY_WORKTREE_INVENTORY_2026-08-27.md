# AnisGuard dirty-worktree provenance inventory

Snapshot date: 2026-08-27 UTC

Git baseline: `06e472ef97eef87be728e6da806a6633ab404b10`

This is preservation evidence, not a staging plan. Before the capability-ledger
work began, the repository contained 42 tracked modified paths, zero deleted
paths, 21 untracked path groups, and zero staged paths. Those changes are
user-owned. Nothing in this inventory authorises cleanup, reset, deletion,
bulk staging, or commit.

The exact 42/21 boundary is also recorded by
`.codex/recovery/20260822T220116Z-windows-family-candidate/RECEIPT.md`. The
classification below assigns every path in that boundary to one primary
review tranche. A path can affect several capabilities; primary assignment is
only a way to make review manageable.

## Tranche A — native MCP, memory, HeLa, and evaluation

Purpose: repository/global memory, native protocol, retrieval, associative
state, and its direct verification.

Tracked modified paths (10):

- `.agents/skills/anisguard-memory-lifecycle/SKILL.md`
- `.agents/skills/anisguard-memory-lifecycle/agents/openai.yaml`
- `gem-core.cpp`
- `gem-core.exe`
- `mcp_server.py`
- `scripts/evaluate_anisguard.py`
- `scripts/test_evaluate_anisguard.py`
- `scripts/test_extractive_compression.py`
- `scripts/test_native_mcp.py`
- `tests/test_gem_core.cpp`

Primary provenance: July/August retrieval and memory work, followed by the
August 14-15 native 1.8/1.9, shared-global-memory, HeLa lifecycle, and reviewed
consolidation recovery receipts.

Overlap risk: highest. Source, checked-in Windows binary, package claims, and
process-observed binaries can represent different builds. Review source,
candidate artifacts, checked-in binaries, protocol acceptance, and live client
loading as separate evidence.

## Tranche B — host binding, deployment, and runtime resolution

Purpose: make each supported client launch the intended repository-bound
runtime and reject accidental cross-repository scope.

Tracked modified paths (7):

- `.codex/config.toml`
- `.vscode/mcp.json`
- `Deploy-Shield.ps1`
- `Deploy-Shield.sh`
- `runtime_resolver.py`
- `scripts/test_local_mcp_configs.py`
- `scripts/test_runtime_resolver.py`

Untracked path groups (4):

- `client_binding.py`
- `docs/ANISGUARD_CLIENT_HOST_BINDING.md`
- `scripts/manage_client_binding.py`
- `test_client_binding.py`

Primary provenance: August 15-16 active-repository wiring, desktop-host
fallback repair, restart repair, and scope-clarification receipts.

Overlap risk: configuration-on-disk is not process or fresh-client proof.
Never rewrite home/client configuration from this tranche without an exact
preview and recovery receipt.

## Tranche C — plugin context and Antigravity hook controls

Purpose: bounded client/plugin inventory plus owner-controlled Antigravity hook
guarding and recovery.

Untracked path groups (8):

- `antigravity_hooks.py`
- `plugin_context.py`
- `plugin_context_contract.json`
- `scripts/antigravity_hook_guard.py`
- `scripts/antigravity_hook_guard.ps1`
- `scripts/antigravity_hook_manager.ps1`
- `scripts/test_antigravity_hooks.py`
- `test_plugin_context.py`

Primary provenance: August 14-15 Plugin Context P1 and Antigravity hook-readiness
receipts.

Overlap risk: inventory is read-only; activation, migration, selection, and
reverse are different capabilities. Do not infer client activation from a
candidate path.

## Tranche D — backend, frontend, and platform parity

Purpose: Python/PowerShell API parity, visible controls/status, and rendered UI
behavior.

Tracked modified paths (8):

- `server.py`
- `server.ps1`
- `test_server.py`
- `tests/frontend/layout.spec.js`
- `tests/test_windows_server.sh`
- `ui/app.js`
- `ui/index.html`
- `ui/style.css`

Primary provenance: accumulated recovery, parity, context accounting, and UI
work. This tranche contains the future Day-2 workflow-depth control surface,
but that feature is not yet implemented.

Overlap risk: a visible toggle is not proof that both backends and deployers
apply it. Review every control through the feature-contract matrix.

## Tranche E — packaging, platform acceptance, and release metadata

Purpose: CI, clean allowlisted archives, platform install tests, public-facing
guides, and metadata checks.

Tracked modified paths (12):

- `.github/workflows/ci.yml`
- `README.md`
- `RELEASE_README.txt`
- `docs/LINUX_INSTALL_GUIDE.md`
- `docs/WINDOWS_INSTALL_GUIDE.md`
- `scripts/check_release_metadata.py`
- `scripts/ci.sh`
- `scripts/package_release.py`
- `scripts/test_package_release.py`
- `scripts/test_windows_compat.py`
- `tests/test_linux_package.sh`
- `tests/test_release_package.sh`

Untracked path groups (4):

- `docs/WINDOWS_TESTING_FRAMEWORK.md`
- `scripts/local_acceptance.py`
- `scripts/test_local_acceptance.py`
- `tests/windows/`

Primary provenance: August recovery-safe packaging, P1 package verification,
native Windows-family candidate, and clean-machine acceptance preparation.

Overlap risk: Linux-hosted Windows tests and archive inspection do not prove a
native Windows install or fresh-client acceptance. Existing archives and
checked-in binaries must never be overwritten merely to make metadata agree.

## Tranche F — narrative, recovery, handoffs, and cross-project evidence

Purpose: architectural intent, historical audits, session continuity, and
evidence that must be retained without becoming current structured state.

Tracked modified paths (5):

- `docs/AGENTIC_ARCHITECTURE_V1.md`
- `docs/ANISGUARD_MULTI_DAY_EXECUTION_PLAN_2026-08-01.md`
- `docs/ANISGUARD_RECOVERY_ACCOUNTING.md`
- `docs/FEATURE_READINESS_CENSUS_2026-07-28.md`
- `docs/SYSTEM_OVERVIEW.md`

Untracked path groups (4):

- `docs/ANISGUARD_NEXT_SESSION_HANDOFF_2026-08-15.md`
- `docs/ANISGUARD_SOVEREIGN_RESTORATION_LEDGER_2026-08-15.md`
- `docs/SUPER_PLEB_BACKEND_PORT_CATALOGUE_2026-08-16.md`
- `docs/SUPER_PLEB_INTERNAL_MEMORY_NEXT_CHAT_PROMPT_2026-08-16.md`

Primary provenance: July 28-August 16 audits, restoration ledgers, handoffs,
and a deliberately separate Super Pleb comparison lane.

Overlap risk: historical version/TODO claims drift. Super Pleb documents are
foreign-project evidence and must not define AnisGuard or be silently moved
into the public package.

## Tranche G — recovery store

Untracked path group (1):

- `.codex/recovery/`

Purpose and provenance: hash/receipt-bound recovery evidence from August 14-22,
including preserved preimages, native candidates, package candidates, host
binding repairs, and Windows-family transfer evidence.

Overlap risk: this can be large and contains historical artifacts, but size is
not authority to delete it. Its retention/public-package policy must be decided
after the dirty work is committed and independently recoverable.

## Capability-ledger work added after the 42/21 boundary

These paths are not part of the user-owned 42/21 snapshot:

- Day 0 new: `capability_ledger.json`,
  `scripts/generate_capability_docs.py`, `docs/ANISGUARD_CAPABILITIES.md`,
  `docs/ANISGUARD_MASTER_TODO.md`, and
  `docs/ANISGUARD_WEEK_ONE_RECOVERY_PLAN_2026-08-27.md`.
- Day 0 tracked narrative/CI edits: `AGENTS.md`,
  `docs/ANISGUARD_MASTER_SOURCE_OF_TRUTH.md`, and `scripts/ci.sh`.
  `scripts/ci.sh` already belonged to the dirty boundary; the other two made
  the tracked-dirty count rise from 42 to 44.
- Day 1 new: `anisguard_contract.py`, `anisguard_contract.hpp`,
  `docs/ANISGUARD_DOCUMENT_REGISTER.md`, this inventory, and
  `docs/ANISGUARD_ORIGINAL_DESIGN_CHRONOLOGY.md`.
- Day 1 tracked files that were clean at the 42-path boundary:
  `docs/PRODUCT_RECOVERY_LEDGER_2026-08-01.md`,
  `docs/THREE_WEEK_PRODUCT_AUDIT_2026-08-01.md`,
  `scripts/check_complexity.py`, and `scripts/test_mcp_protocol.py`. These made
  the tracked-dirty count rise from 44 to 48.
- Day 1 overlaps with user-owned dirty paths: `README.md`,
  `RELEASE_README.txt`, `docs/ANISGUARD_MULTI_DAY_EXECUTION_PLAN_2026-08-01.md`,
  `docs/ANISGUARD_RECOVERY_ACCOUNTING.md`,
  `docs/FEATURE_READINESS_CENSUS_2026-07-28.md`, `docs/SYSTEM_OVERVIEW.md`,
  `docs/ANISGUARD_SOVEREIGN_RESTORATION_LEDGER_2026-08-15.md`,
  `docs/ANISGUARD_NEXT_SESSION_HANDOFF_2026-08-15.md`, `gem-core.cpp`,
  `mcp_server.py`, `scripts/check_release_metadata.py`,
  `scripts/local_acceptance.py`, `scripts/package_release.py`,
  `scripts/test_native_mcp.py`, `scripts/test_package_release.py`, `server.py`,
  `server.ps1`, `test_server.py`, `tests/test_linux_package.sh`,
  `tests/test_release_package.sh`, `tests/test_windows_server.sh`, `ui/app.js`,
  and `ui/index.html`.

Before the Day-1 overlap edits, critical preimages included native source
SHA-256 `8189e1dc90b2bf642f3f17566f32c76a98ded434e4b2fec5ecc525b759ad6c43`,
Windows binary SHA-256
`d2432452661a311d39e3bd6603aa3985db003b2dc1a6557043bb4e0153a67c1c`,
and packager SHA-256
`d5bf9ecf86a269f6e95684430684da24f3161e44bb5f600b87a68230e17cf951`.
The Windows binary was not overwritten in Day 1.

## Review and eventual commit order

1. Review each tranche against its receipts and focused tests.
2. Separate foreign-project documents and historical recovery artifacts from
   public product/package decisions without deleting them.
3. Rebuild binaries into uniquely named candidates; compare before replacing
   any checked-in binary.
4. Run cross-platform and fresh-client acceptance at the correct evidence
   layers.
5. Only then stage intentional paths by reviewed tranche and create commits
   that explain provenance. No bulk `git add -A` is implied.
