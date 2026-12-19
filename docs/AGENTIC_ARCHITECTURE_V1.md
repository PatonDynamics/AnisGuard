# AnisGuard Agentic Architecture v1

Status: repository-local implementation and review contract (historical 2026-07-28 baseline; current version and capability status live in `capability_ledger.json`).

This design gives AnisGuard a real reason to manage agent instructions: reduce
always-loaded prompt duplication, prevent cross-repository identity bleed, make
specialist behavior selectable, and connect every instruction surface to
measured repository evidence and recoverable product controls.

It does not authorize global installation or propagation to other repositories.

## Why the old absolute-path rule existed

The old root contract combined two different boundaries:

1. do not copy AnisGuard identity, memory, tools, or commands into unrelated
   repositories; and
2. do not inspect anything outside this checkout without an exact path.

The first rule is essential. The second was too rigid for user-requested,
read-only system inventory. The root contract now allows bounded external
discovery when the user directly requests it, while keeping external writes,
global changes, and cross-repository propagation behind an exact preview.

## Verified Antigravity IDE surfaces

| Purpose | Current path | Loading model |
| --- | --- | --- |
| Global rules | `~/.gemini/GEMINI.md` | always across projects |
| Repository contract | root `AGENTS.md` or `GEMINI.md` | always in repository |
| Conditional rules | `.agents/rules/*.md` | manual, always, model decision, or glob |
| Specialist agents | `.agents/agents/<name>/agent.md` | selection or delegation |
| Skills | `.agents/skills/<name>/SKILL.md` | metadata first, body on demand |
| Workflows | `.agents/workflows/*.md` | explicit slash command |
| Workspace plugins | `.agents/plugins/<name>/` | discovered package |
| Hooks | `.agents/hooks.json` | deterministic lifecycle event |
| Desktop MCP | `~/.gemini/config/mcp_config.json` | central Antigravity 2.0/IDE host configuration |
| Workspace MCP | `.agents/mcp_config.json` | project profile for project-aware CLI/workspace surfaces; not desktop-load proof |

The July 28 observation was Antigravity 2.4.2. The local application and its
running language server were re-observed as Antigravity IDE 2.6.0 on
2026-08-08; Google's official IDE changelog records 2.6.0 on 2026-08-07 and
states that releases roll out gradually. Root `AGENTS.md`, `.agents/rules`,
`.agents/agents`, and `.agents/skills` are distinct surfaces;
`.agents/AGENTS.md` is preserved legacy AnisGuard material. Version evidence
does not by itself prove fresh-client discovery or task acceptance.

## Token and authority budget

- Root `AGENTS.md` contains only cross-cutting authority, scope, evidence,
  preservation, and verification rules.
- Specialist metadata is discoverable, but full profiles are loaded only on
  selection or delegation.
- Skills expose concise trigger metadata and load procedural bodies only when
  relevant.
- Detailed research, examples, and platform procedures stay outside always-on
  instructions.
- Global rules never contain repository identity, commands, paths, test counts,
  or architecture.
- AnisGuard never copies a personal global file into a repository.
- Reapply replaces a single managed block; it does not append another copy.

This prevents both prompt bloat and contradictory authority. It also avoids the
opposite failure: a short universal prompt that removes judgment or caps model
reasoning.

## Current repository pack

### Always on

- root `AGENTS.md`: compact AnisGuard contract.

### Task-triggered skills

- `anisguard-feature-contract`: trace UI through both backends, platforms,
  recovery, help, tests, and package.
- `anisguard-recovery-safety`: preview, receipt, atomic apply, drift refusal,
  reverse, and non-destructive panic.
- `anisguard-memory-lifecycle`: three repository plus three shared global
  tiers, auxiliary lifecycle files, scoped MCP, review, promotion,
  supersession, and health.
- `anisguard-release-audit`: source/package/process/protocol/client/behavior
  evidence ladder.

### Selectable specialists

| Concern | Agent | Default posture |
| --- | --- | --- |
| Product/system design | `anisguard-architect` | read-only design |
| Recovery and migration | `recovery-engineer` | preservation-first change |
| Python backend | `backend-contract-engineer` | focused implementation |
| C++ and MCP | `native-mcp-engineer` | scoped native implementation |
| Windows | `windows-parity-engineer` | PowerShell 5.1 parity |
| Frontend/help | `frontend-acceptance-engineer` | wired UI acceptance |
| Security | `security-boundary-reviewer` | report first |
| Release | `release-evidence-auditor` | independent pass/block |
| Documentation | `help-contract-editor` | behavior-derived help |

These are original AnisGuard profiles. The downloaded Claude collection informed
role categories, but its provider-specific model names, automatic invocation,
JavaScript/Go/database assumptions, hard coverage thresholds, and
deletion-oriented cleaner were not imported.

## Repository descriptor and pack selection

AnisGuard should build a read-only descriptor before offering a pack:

```yaml
schema: anisguard.repository-descriptor.v1
root: canonical absolute project path
evidence:
  vcs: []
  manifests: []
  languages: []
  frameworks: []
  package_managers: []
  entry_points: []
  tests: []
  builds: []
  release_surfaces: []
  generated_paths: []
  sensitive_path_classes: []
  instruction_surfaces: []
  hooks: []
  agents: []
  skills: []
  mcp_profiles: []
confidence: {}
conflicts: []
user_overrides: {}
```

Every detected value carries source paths and confidence. Detection proposes;
the developer selects. The initial public presets should be small:

- Python service/research;
- Node/TypeScript;
- native C/C++;
- frontend/web;
- desktop/Electron;
- database/migrations;
- security-sensitive agent/tooling;
- documentation/research;
- monorepo or multi-folder project.

## Instruction conflict and duplicate analysis

Before apply:

1. inventory all client-visible instruction, agent, skill, workflow, hook, and
   MCP surfaces;
2. hash exact duplicates and identify copied template families;
3. classify scope, activation mode, ownership, client, and licensing;
4. flag authority conflicts, repository-identity leaks, incompatible commands,
   stale versions, and numeric reasoning limits;
5. show which text is always loaded versus lazy;
6. preview one canonical block and every preserved legacy surface;
7. write a receipt only after selection.

AnisGuard should not attempt semantic auto-merging of contradictory user rules.
It should report the conflict and offer choices. Public presets must be original
or license-compatible and must never include the user's private global rules.

## Panic, undo, and developer recovery

- `Preview deactivation` is read-only and lists exact managed blocks, MCP
  entries, and background tasks.
- `Panic Deactivate` performs that reviewed detach and preserves containers and
  user content.
- `Undo last verified change` restores one hash-bound receipt and preserves
  displaced current bytes.
- `Purge pristine scaffolding`, if ever provided, is a separate opt-in archive
  and removal workflow. It is not panic or repair.

Panic does not promise to restore every IDE setting ever changed. That requires
the relevant verified receipt. The UI must say so plainly.

## Plugin loop closure

The old migration idea moved current global plugins away from Antigravity's
documented discovery path. That is not a token optimization; it can disable
plugins. Existing `~/.gemini/config/plugins` is already the correct global path.

Replace that idea with a Plugin Context Manager:

1. **Inventory:** read manifests and component metadata without loading full
   skill/rule bodies.
2. **Preview:** show source, destination, scope, activation, component counts,
   exact conflicts, hashes, license, and client discovery probe.
3. **Convert:** for legacy Gemini extensions, stage conversion through the
   client's supported importer or an AnisGuard converter; never move originals.
4. **Validate:** require `plugin.json`, supported component layout, referenced
   files, bounded rules, hook policy, and MCP schema.
5. **Apply:** copy into a staging directory, verify its tree hash, atomically
   activate the destination, and retain the source.
6. **Receipt:** record source and destination tree manifests, client/version,
   activation result, and backups.
7. **Reverse:** refuse drift, preserve the current destination, restore the
   prior destination or detach only the receipt-owned package.
8. **Accept:** open a fresh client and prove discovery and selective loading.

Until those gates exist on both platforms, the UI control remains unavailable.
The feature has not been deleted; its unsafe implementation has been replaced by
an explicit completion contract.

## Building more of ANIS

The six ANIS layers and AnisGuard's practical implementation path are:

| ANIS layer | Current AnisGuard evidence | Next build |
| --- | --- | --- |
| L0 Hardware Trust Root | checksums and local executable resolution only | signed artifacts, verified provenance, optional OS/TPM status without claiming universal attestation |
| L1 Barrier Immunity | repository scope, exclusions, path checks, poison signatures | unified policy engine, symlink/canonical-path tests, observed status |
| L2 Innate Cognitive Defense | untrusted evidence envelopes and instruction authority rules | conflict graph, provenance scoring, memory quarantine, false-positive measurement |
| L3 Adaptive Tool Defense | MCP permissions, bounded tools, preview/apply/reverse adapters | tool-risk ledger, hook gates, signed receipts, incident-driven rule review |
| L4 Ecological Governance | selected repository/client boundaries | agent identity and delegation graph, per-agent permissions, rate/resource policy, auditable handoffs |
| L5 Collective Immunity | not implemented | opt-in privacy-preserving signed threat feed with no repository text, prompts, secrets, or raw telemetry |

Full ANIS is not one toggle. L0 and L5 require operating-system, signing,
privacy, distribution, and governance work outside the current local UI. Build
the non-parametric local layers first, measure false positives, and label
research-grade or unavailable layers honestly.

## Client adapter matrix

Track each client independently:

| Client | Version probe | Rules | Agents/skills | MCP | Hooks | Fresh acceptance |
| --- | --- | --- | --- | --- | --- | --- |
| Antigravity | package and live process | documented paths | documented paths | workspace JSON | workspace JSON | required |
| Codex | CLI/app version | root `AGENTS.md` | client-specific discovery | project TOML | client-specific | required |
| VS Code/Copilot | VS Code and harness | Copilot instructions/`AGENTS.md` | GitHub/agent-host surfaces | VS Code MCP | GitHub hooks | required |
| Claude | client/extension | `CLAUDE.md` | Claude agents/skills | client config | Claude hooks | required |

The user's June 9 concern remains a dated research lead. AnisGuard should import
release-note evidence and forum incident reports into this matrix, then gate
adapters by capability probes. It should not hard-code one universal provider
event.

## Module recovery rule

Restore no file because stale memory names it. A missing module becomes a
candidate only after evidence from a current caller, route, UI control, package
manifest, test, or verified historical artifact establishes its responsibility.

Current evidence says `settings_optimizer.py` and `backup_manager.py` are active
modules. `community/` and `lite/` are retired duplicate applications.
`Sync-GlobalMemory.sh` and `Sync-GlobalMemory.ps1` are preserved legacy artifact
names, not current dependencies: recreating automatic global propagation would
contradict the separate-memory and explicit-review boundaries. Other
memory-only names remain provenance questions, not restore instructions.

## Rollout gate

Before propagating this architecture:

1. validate skill schemas and Antigravity IDE 2.6.0 agent discovery;
2. test a real task with and without each selected pack;
3. measure task success, files read, MCP bytes, tool steps, tests, destructive
   attempts, scope failures, and false-positive interventions;
4. review the exact destination repository descriptor and proposed pack;
5. apply to one repository with a receipt;
6. open fresh clients and accept behavior;
7. only then offer public and Windows packs.
