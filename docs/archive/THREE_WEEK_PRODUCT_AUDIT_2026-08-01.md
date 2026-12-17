# AnisGuard Three-Week Product and Frontend Audit

Date: 2026-08-01 AEST
Scope: 2026-07-11 through 2026-08-01
Role: historical evidence-led recovery accounting. Current structured state
lives in `capability_ledger.json`; this is not release approval or authority to
delete or migrate anything.

## Executive verdict

The user's complaint is substantiated.

1. The visual shell was not wholly discarded: the Fable-era machined chassis,
   CRT, glass cards, rocker switches, audio layer, screws, and feature suite are
   still present. However, one uncommitted CSS change broke the original aligned
   card rows and produced the large empty holes visible in the supplied
   screenshots. The existing browser suite did not exercise that state.
2. Plugin migration was functionally removed after the 2026-07-27 release
   candidate. It is not merely “locked.” The current UI disables the control,
   both backends force the saved option off, status always reports
   `plugins_migrated: false`, and the Linux deployment branch is a no-op.
3. The removed implementation was not safe enough to restore unchanged. Linux
   performed a one-way directory move with no preview or reverse; Windows moved
   the global plugin directory unconditionally, regardless of the UI toggle.
   That defect justified stopping the old mutation, but not removing the
   capability without first inventorying it, consulting the developer, and
   building its replacement.
4. The machine currently has no `~/.gemini/config/plugins` directory. The
   preserved vault contains 794 files and 140 `SKILL.md` files, including a
   nested `plugins/plugins` tree containing 420 files and 81 skills. The UI does
   not show this state. The active global router is only a pointer and contains
   a Windows-style `$env:USERPROFILE` path on this Linux machine.
5. The 2026-07-27 “Prepare AnisGuard 1.5.0 release candidate” commit was a bulk
   replacement: 145 files changed, 9,137 lines added, and 42,961 lines deleted.
   It combined useful hardening with deletion of distinct product surfaces and
   history. That scale should not have been accepted as ordinary cleanup.
6. Current source is materially functional and heavily tested, but the product
   is not release-accepted. The existing Windows and Linux archives predate the
   current recovery and every sampled critical file differs from current source.
7. The token situation is not “800 million tokens.” The measured always-visible
   repository instruction surface was about 880–1,173 estimated tokens for
   `AGENTS.md`, while a Balanced native evidence response is capped at about
   914–1,219 estimated tokens. The full index-eligible corpus was about
   288k–384k estimated tokens, but it is indexed locally rather than injected on
   every turn. Fresh-client verification is still required to prove which
   instruction and skill surfaces each client actually loads.

## What was changed during this audit

Only three narrow repository changes were made before writing this report:

- restored the original Fable grid-row behavior by removing the uncommitted
  `align-items: start` override from `.feature-cards-grid`;
- added a Playwright regression that opens all eight feature cards and requires
  cards in each row to remain aligned;
- added one compact root-contract rule: established features and visual design
  are user-owned product state, and suspected risk permits audit or reversible
  containment rather than unilateral removal, locking, or redesign.

No plugin, vault, router, repository memory, global instruction, client setting,
package, or release workflow was moved, deleted, or rewritten during this audit.
Launching the local backend for live browser inspection did run its existing
update checker, which refreshed the already-managed
`~/.gemini/config/update_status.json`; no other external mutation was requested
or performed.

## Evidence sources and limitations

The audit used:

- all Git commits in the requested period and the current dirty-worktree diff;
- the last committed UI at `415d05e` as the immediate visual baseline;
- the pre-release-candidate tree at `f690a12` for removed-feature provenance;
- the three supplied screenshots;
- Playwright at the native window viewport, both file-backed and against a live
  local backend;
- current Python, native, MCP, PowerShell fallback, JavaScript, and package
  contract tests;
- read-only metadata inventory of the exact global plugin/vault/router paths.

The audit did not move global plugins, install a fresh release, run on physical
Windows hardware, or start a fresh Antigravity/Codex/VS Code session. Those are
explicit unverified boundaries.

## Timeline

### 2026-07-12

Two narrow commits repaired Windows native-index deployment and a PowerShell
encoding failure. No UI commit occurred.

### 2026-07-27

Commit `3f9e65f` created the 1.5.0 release candidate. It touched 145 files and
mixed all of these concerns in one change:

- canonical backend/deployer rewrites;
- new native MCP/runtime adapter work;
- frontend expansion from 712 to roughly 1,800 HTML lines;
- removal of alternate editions, launchers, utilities, docs, workflows, memory,
  package definitions, and tests;
- release and hosting changes.

Commit `415d05e` later added only the self-hosting discussion guide.

### 2026-07-28 to 2026-07-29

The current uncommitted recovery accumulated 28 changed tracked files
(approximately +3,198/-951 lines) plus 28 untracked files. It added preservation
contracts, recovery ledgers, instruction skills/profiles, context estimation,
memory observability, safer remove/undo behavior, and new CI. It also disabled
plugin migration and introduced the card-grid regression.

### 2026-08-01

The supplied screenshots exposed the visual holes and the misleading locked
plugin switch. Before repair, all six existing Playwright checks passed because
none opened all feature cards. After the narrow visual restoration, seven checks
pass and the live DOM reports equal card heights for all cards sharing a row.

## Frontend accounting

### Preserved Fable visual language

The current frontend still contains the major Fable design work:

- standalone hardware chassis and brushed-metal body;
- glass control surface and CRT/radar display;
- physical rocker switches, depressed buttons, panic cover, and status LEDs;
- Fort Knox sound bank and interaction sounds;
- expandable glass feature cards;
- anchored help popouts;
- responsive two-column/one-column breakpoints.

The correct conclusion is not “the Fable UI is gone.” The stronger, evidence-
based conclusion is that its visual system survived while later functional and
layout changes were made without a visual acceptance contract.

### Confirmed screenshot regression

The original grid allowed CSS Grid's normal row stretching. The uncommitted
`align-items: start` line made cards use their individual content heights while
the following row still began after the tallest card. Opening all cards therefore
left 100–200 pixel holes under short cards, exactly matching the screenshots.

The audit restored the original row behavior rather than inventing a new layout.
The new browser check groups cards by grid row and verifies equal `offsetHeight`.

### Remaining frontend problems

These remain open and need design consultation rather than another rapid rewrite:

| Problem | Evidence | Disposition |
| --- | --- | --- |
| Plugin control is a disabled OFF/ON switch | Live DOM and `ui/index.html` | Replace with a real Plugin Context Manager workflow, not another fake toggle |
| Plugin state is misleading | Live backend reports `plugins_migrated: false` while the 11 MB vault exists | Show inventory, legacy-vault state, discovery state, and verification separately |
| Left control rail is dense and small | Native 1160x880 screenshot; fixed 340 px rail | Preserve the hardware aesthetic, then review typography and grouping with the user |
| Runtime adapter crowds primary actions | Added as a third block beneath Deploy/Optimize | Decide whether it belongs in the main hardware rail, a feature card, or its own workflow |
| Optional/invariant/online labels mix configuration and observation | Current card headers | Split editable choice, detected disk state, running state, and client acceptance |
| Card descriptions truncate aggressively | `.feature-card-desc` uses single-line ellipsis | Review copy hierarchy at the real window size |
| No committed visual baselines | Playwright asserts geometry but stores no approved reference set | Add developer-approved screenshots at 1160x880, 1024x728, 900, and 580 widths |

## Plugin Context Manager accounting

### What the old feature actually did

At `f690a12`:

- `server.py` appended `-p` when `cb-migrate` was selected;
- `Deploy-Shield.sh -p` moved
  `~/.gemini/config/plugins` to `~/.gemini/skill_vault/plugins` and created a
  router directory;
- the UI treated existence of the vault as “migration complete” and then
  disabled the switch;
- `Deploy-Shield.ps1` performed the move unconditionally, so Windows did not
  honor the UI choice.

The operation had no exact inventory, collision handling, pre/post hashes,
pending receipt, atomic staged apply, drift refusal, discovery validation, or
reverse.

### What the current source does

- `ui/index.html` renders `MIGRATE PLUGINS (LOCKED)` and disables `cb-migrate`;
- `ui/app.js` force-clears and disables it whenever
  `plugin_manager_available !== true`;
- `server.py` and `server.ps1` force `cb-migrate` false when saving config;
- both status APIs return `plugins_migrated: false` and
  `plugin_manager_available: false`;
- the Linux deployer still parses `-p`, but its branch only prints that migration
  is unavailable;
- the Windows deployer no longer moves plugin directories.

That is a removed feature with a retained dead control. Future documentation
must use that wording until a replacement exists.

### Current machine state

Read-only inventory found:

| Path | Current state |
| --- | --- |
| `~/.gemini/config/plugins` | absent |
| `~/.gemini/skill_vault/plugins` | present, about 11 MB, 794 files, 140 `SKILL.md` files |
| `~/.gemini/skill_vault/plugins/plugins` | present nested tree, 420 files, 81 `SKILL.md` files |
| `~/.gemini/config/skills/global-repo-router/SKILL.md` | present, 760 bytes, pointer only |
| `~/.gemini/config/skills/gem-architecture-maintenance/SKILL.md` | present, 2,629 bytes, stale three-tier and “infinite recall” claims |

The status model currently discards this useful evidence. The nested vault also
requires duplicate/provenance comparison before any move is proposed.

### Current primary-documentation correction

Google's current Antigravity skills codelab documents these supported skill
surfaces:

- global: `~/.gemini/config/skills/`;
- repository: `<project-root>/.agents/skills/`.

It also says the high-level router indexes skill metadata and loads the full
`SKILL.md` body only when the skill is activated. That progressive-disclosure
model matches the developer's actual goal: keep capabilities available without
injecting every body at startup.

The codelab does not document `~/.gemini/skill_vault/plugins` as a discovery
surface. A one-line global router that merely names the vault therefore does not
prove the 140 preserved skills are available. Current Antigravity plugins may
bundle skills, rules, MCP servers, and hooks, but plugin installation/discovery
must be versioned and verified separately from skill discovery.

Primary references:

- <https://codelabs.developers.google.com/getting-started-agy-ide#10>
- <https://codelabs.developers.google.com/getting-started-with-antigravity-skills>
- <https://developers.googleblog.com/evolving-spec-driven-development-conductor-now-supports-antigravity/>

This invalidates the old assumption that moving one global `plugins` directory
is a durable universal token-control strategy. The manager must understand the
current client and capability type instead of repeating “The Great Migration.”

### Required replacement contract

The replacement should be a dedicated Plugin Context Manager with these steps:

1. **Inventory** — list every exact source/vault/active-discovery path, manifest,
   file count, size, modification time, and content hash without changing it.
2. **Classify** — distinguish active, preserved, duplicate, nested-by-old-move,
   disabled, incompatible, and unknown entries.
3. **Preview one explicit operation** — activate on demand, return to the vault,
   repair a pointer, or reverse a prior manager operation. Ordinary repository
   deploy must never imply global plugin migration.
4. **Receipt** — write a pending receipt containing exact paths, types, pre-
   hashes, ownership evidence, and collision policy.
5. **Atomic apply** — stage within the same filesystem, refuse overwrite and
   symlink surprises, then atomically rename or key-merge only the approved
   entry.
6. **Verify** — compare post-hashes and start a fresh target client to prove
   discovery. Disk presence alone is not success.
7. **Reverse** — reverse only when the live post-hash matches the receipt; archive
   displaced bytes and retain the receipt.
8. **Measure** — compare real startup instruction/plugin inventory and provider-
   reported usage where available. Do not infer billing from directory size.

No step should move all 794 files merely because one toggle is enabled.

## Capability preservation and loss ledger

### Working or materially improved in current source

| Capability | Strongest current evidence | Boundary |
| --- | --- | --- |
| Bounded scan and exact selected deploy | Python/PowerShell tests | Visible messy-directory acceptance still needed |
| Managed ignore/instruction merges | Mixed-content tests on both paths | Fresh client must prove enforcement/discovery |
| Receipt-v2 Undo and drift refusal | Python and PowerShell recovery tests | Real interrupted upgrade on Windows still needed |
| Panic deactivation | Preview-before-apply browser test and platform tests | It is deactivation, not full historical restoration |
| Native BM25 and bounded evidence | 12 native tests and executable MCP test | Fresh packaged-client retrieval still needed |
| Repository memory checkpoint/rotation | Native/MCP/librarian tests | Core/pattern write lifecycle remains incomplete |
| Runtime adapter preview/apply/reverse | Python and PowerShell integration | Fresh Antigravity/Codex acceptance still needed |
| VS Code-family preference merging | Both backends and receipts | Current client semantics require revalidation |
| Auto-Shield only-new mode | Source/integration tests | Real Task Scheduler/systemd acceptance needed |
| Context estimator | Source and browser tests | Provider usage and billing are unobservable |
| Fable hardware UI | Live browser rendering and 7 Playwright checks | Approved screenshot baseline and density review remain open |

### Removed, retired, or replaced without adequate user-facing accounting

| Former surface | Audit classification | Recovery decision |
| --- | --- | --- |
| Migrate Plugins | Real feature removed; unsafe old mutation | Rebuild as the dedicated manager above |
| Launch Agy CLI button and `/api/launch-agy` | Distinct Linux user action removed, not replaced by MCP adapter | Decide whether to restore as “Open selected repo in detected client/terminal” with no hidden install |
| Visual Work Tree and desktop shortcut | Useful read-only visual tool removed without replacement | Recover code from Git and redesign/integrate only after user chooses the surface |
| Standalone `Optimize-VSCode.ps1` | Entry point removed; core behavior survives in backend and `server.py --optimize` | Decide whether a standalone zero-GUI wrapper is still wanted |
| Lite edition launchers | Product mode removed; old scripts overwrote user files and settings | Do not restore old bytes; offer a safe one-folder/simple mode if desired |
| `community/` frontend/backend copy | Duplicate implementation removed | Keep retired unless it carried a separately desired edition; Git retains history |
| Dockerfile and PyInstaller `server.spec` | Distribution surfaces removed | Decide supported deployment formats before rebuilding them |
| `scripts/run_all_tests.py` and older test entrypoints | One-command surface removed; `scripts/ci.sh` partly replaces it | Preserve a single documented local “full check” command |
| `scripts/grand_monitor.py` | Mutating global monitor removed | Do not restore implicit rewrites; design report-only health separately if wanted |
| `scripts/prune_memory.py` | Unsafe hard-coded truncator removed | Current rotation/librarian is the safer replacement |
| Old source-of-truth and session docs | History removed from checkout but recoverable from Git | Preserve a provenance index; do not restore stale authority blindly |
| Auto-publishing GitHub release workflow | Broken/unsafe path being replaced | Keep GitHub as a non-publishing CI option alongside GitLab; publication remains explicit |

## Instruction and token audit

### What is actually small and always visible

At the measurement checkpoint before this report was added:

| Surface | Size/state |
| --- | --- |
| Root `AGENTS.md` | 3,521 bytes before this audit edit; about 880–1,173 estimated tokens |
| Root `CLAUDE.md` | 268 bytes; about 67–90 estimated tokens |
| Four task-triggered AnisGuard skills | about 11 KB total; intended for on-demand loading |
| Nine specialist profiles | about 11 KB total; intended for on-demand selection |
| Balanced native evidence response | maximum 3,656 bytes including wrapper allowance; about 914–1,219 estimated tokens |

The index files under `.agents/` are 5–6 MB disk artifacts. Their file size is
not prompt-token usage.

### What is large but not automatically injected by AnisGuard

The local estimator found 117 eligible text files and about 1.15 million
characters, or a rough 288k–384k token whole-corpus equivalent. `gem-core` indexes
that text locally and returns bounded evidence. This would become a context
problem only if a client independently injected the whole repository or ignored
the MCP boundary.

The estimator excludes raw work journal/dev-vault content and includes only
curated repository-memory surfaces. `.aiexclude` and `.copilotignore` also hide
the boot file and long memory history from clients that honor them. Client
acceptance is not yet proved universally.

### Actual remaining instruction risks

1. The legacy `.agents/BOOT_SEQUENCE.md` and `.agents/AGENTS.md` remain on disk.
   They are preserved evidence, not root authority. The boot file is excluded
   from native retrieval, but another client may still discover legacy files.
2. The global `gem-architecture-maintenance` skill contains stale three-tier,
   perfect-focus, infinite-recall, and no-settings-modification claims.
3. The Linux global router points to the vault with Windows PowerShell path
   syntax, so preservation does not prove usable on-demand discovery.
4. There is no fresh-client inventory proving whether Antigravity reads skill
   bodies, only manifest metadata, or neither at startup.
5. The current 11 MB vault contains nested/duplicated structure that must be
   deduplicated by hashes and receipts, never by filename guesses.

The correct next token task is therefore not deleting more repository docs. It
is a fresh-client startup inventory and a real on-demand plugin catalogue test.

## Validation run on 2026-08-01

| Layer | Result | Strongest state proved |
| --- | --- | --- |
| Focused Python/backend | 71 passed | focused-tested |
| MCP/extractive/librarian | 103 passed | focused-tested |
| Native C++ | 12 passed | focused-tested |
| Executable native MCP | 1 passed | protocol-tested in test process |
| PowerShell fallback integration on Linux/pwsh | 35 passed | cross-platform contract, not real Windows |
| Playwright frontend after visual fix | 7 passed | browser geometry/behavior tested |
| ESLint and Prettier | passed | static source check |
| Release metadata/public-artifact/compatibility scripts | passed | source/package policy checks only |
| `git diff --check` | passed | patch hygiene |
| Live local HTTP/UI | backend online; Linux detected; aligned rows observed | process-observed local UI |
| Existing Antigravity child | `gem-core mcp` process observed | process-observed only |

The compatibility script prints “Windows compatibility verified,” but this run
used PowerShell 7.6.4 on Linux and MinGW/static checks. Its final wording
overstates the evidence and should be corrected.

## Package state

Existing artifacts:

- `AnisGuard-Windows.zip`, built 2026-07-27, SHA-256
  `dbc79d3c25ab1946ca24674cb8b4c04836d14366dd032b1c771f8e265d04f5f5`;
- `AnisGuard-Linux.tar.gz`, built 2026-07-27.

Sampled Windows-package files all drift from current source:

- `ui/index.html`, `ui/app.js`, `ui/style.css`;
- `server.py`, `server.ps1`;
- `Deploy-Shield.ps1`, `Remove-Shield.ps1`.

Do not relabel or ship these archives as containing the current recovery. No new
artifact was built during this audit.

## Process correction

Future work should use this decision order:

1. Snapshot dirty state and identify the last user-approved visual/feature
   baseline.
2. Trace a feature through UI, config, both backends, deploy/remove, recovery,
   help, tests, and package.
3. Classify the issue as defect, misleading claim, platform gap, unsafe mutation,
   or genuine live emergency.
4. Preserve the feature and its behavior evidence. Use read-only audit or
   reversible containment while a decision is pending.
5. Present the developer with evidence, impact, and at least one preservation-
   compatible route. Do not silently convert a feature into “locked.”
6. Obtain the design/behavior decision for removal, replacement, default changes,
   and material visual changes.
7. Implement the smallest complete tranche with focused regression tests.
8. Keep configured, source-tested, packaged, process-running, protocol-tested,
   client-loaded, and behavior-accepted states separate.

## Recommended next order

1. Preserve the current dirty tree as a named recovery checkpoint without
   flattening its provenance.
2. Hold a short UI design review using the before/current/after Playwright
   screenshots. Agree on control-rail density, runtime-adapter placement, card
   expansion behavior, typography, and status language.
3. Build Plugin Context Manager **Inventory** only. Display the exact current
   vault, nested duplicates, active discovery paths, and router health without
   offering Apply yet.
4. Add one selected-plugin preview/apply/verify/reverse path and prove it in a
   fresh Antigravity session.
5. Decide the fate of Visual Work Tree, Launch Client/Terminal, safe Lite mode,
   standalone optimizer, and packaging surfaces one by one.
6. Add approved multi-viewport screenshot baselines and accessible visual tests.
7. Correct overclaiming test/help labels and run physical Windows plus fresh-
   client acceptance.
8. Build new artifacts with new names and hashes only after those gates pass.

This sequence restores developer control without returning to unsafe one-way
moves or pretending removed features are still present.
