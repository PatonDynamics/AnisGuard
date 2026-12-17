# AnisGuard original-design chronology and evidence map

This chronology separates what the user remembers, what local source control
proves, what historical documents report, and what remains an evidence gap. It
does not try to prove a provider billing or model-policy cause.

## Evidence boundary

- User-reported starting observation: around May 9, the user noticed a broad
  loss of exploratory behavior while working across several AI providers,
  models, VS Code/Antigravity surfaces, and a Linux desktop environment. The
  causal layer was and remains unknown; the product problem was continuity,
  context quality, exploratory depth, token/context control, and hallucination.
- Earliest commit in this repository: `fa9faa1`, dated 2026-06-29. Therefore
  Git cannot independently prove the May observation or exact first prototype.
- Earliest currently located local fallback: 2026-07-05 under
  `~/.anisguard/fallbacks/`. Additional stable/archive evidence exists on July
  6-7, and an Antigravity/workspace metadata backup exists on July 15.
- Searches found no local May-dated AnisGuard/workspace-shield file within the
  bounded home scan. That absence is an evidence gap, not proof that the work
  or observation did not exist.

## Chronology

| Period | Observed goal or change | Local evidence | Current capability mapping |
| --- | --- | --- | --- |
| Around 2026-05-09 | Preserve exploratory, salient, cross-model work after the user-observed behavior change; reduce hallucination without forcing universal brevity. | User report in the current design discussion. No May Git/file artifact found. | `S03`, `S08`, `N02`, `N03`, `N04`, `R12` |
| 2026-06-29 | First repository snapshot combines Workspace Shield V6 and an optimized native core. | Git `fa9faa1`. | `S01`, `S04`, `S08` |
| 2026-07-01 to 2026-07-03 | Cross-platform launcher, Windows parity, UI, undo, status, memory, MCP, and source-of-truth work accelerates; several product lanes are consolidated. | Git history from `f8ae99a` through `ee9df9e`; current historical docs and memory files. | `S04`, `S09`, `S10`, `S11`, `S12`, `S13`, `N01` |
| 2026-07-03 | Query decomposition appears, alongside explicit MCP and research-foundation work. | Git `68f7822`, `0968e42`. | `N03`, `R01`, `R02`, `R03` |
| 2026-07-04 to 2026-07-06 | The project oscillates between deep-reasoning recovery and aggressive token/loop suppression: context slider wiring, skill disabling, an 8,000-character guillotine, sanitizer, lock, and sweeper work. | Git `e5eb202`, `ad7796b`, `f573897`, `3a016d4`, `b698fd5`; `.agents/memory/` historical records. | `S03`, `S08`, `S11`, `R12`, `X08` |
| 2026-07-05 to 2026-07-07 | First located stable fallbacks and standalone repository backup. | `~/.anisguard/fallbacks/workspace-shield_stable_20260705_191710.zip`, `~/.anisguard/fallbacks/workspace-shield_stable_20260706_173821.tar.gz`, `~/workspace-shield-stable-backup.tar.gz`. | `S12`, `R11` |
| 2026-07-08 to 2026-07-12 | Six-tier memory, extractive compression, librarian, Windows hardening, and a critical scope-inversion/token-bleed fix are added. | Git `d7e914a`, `bf06c4a`, `4657f89`, `bc5f739`, `5caecbb`. | `S04`, `S05`, `S06`, `S07`, `S08`, `S09` |
| 2026-07-15 | Antigravity chat/config recovery preserves conversation stores and a workspace metadata snapshot. | `~/SAFE_BACKUP_antigravity_conversations_2026-07-15/` and `~/antigravity_backup/workspace-shield-meta_bak/`. | `S12`, `R11` |
| 2026-07-20 to 2026-07-23 | Launcher cleanup, USB sync, native evidence packets, temporal memory, runtime adapters, MCP rebinding, and VS Code/Antigravity acceptance are investigated. | External rollout-summary filenames under `~/.codex/memories/rollout_summaries/` dated July 20-23; repository historical docs. | `S02`, `S04`, `S06`, `S08`, `S09`, `R11` |
| 2026-07-27 to 2026-07-28 | AnisGuard 1.5.0 release candidate, source-of-truth migration, feature census, and task-triggered skills establish a more honest product boundary. | Git `3f9e65f`; `docs/SOURCE_OF_TRUTH_MIGRATION_2026-07-28.md`; `docs/FEATURE_READINESS_CENSUS_2026-07-28.md`; `.agents/skills/`. | `N01`, `N05`, `R09`, `R10` |
| 2026-08-01 to 2026-08-08 | Product recovery ledger/audit work separates local packet metrics from provider billing, restores recovery-safe deployment, formalizes repository/global memory, and repairs repo-scoped Codex MCP launch. | `docs/PRODUCT_RECOVERY_LEDGER_2026-08-01.md`, `docs/THREE_WEEK_PRODUCT_AUDIT_2026-08-01.md`, Git `38c637c` through `06e472e`. | `S04`, `S05`, `S06`, `S12`, `N01`, `N05` |
| 2026-08-14 to 2026-08-16 | Native MCP 1.8/1.9, 3+3 memory, shared global memory, HeLa dual-path/lifecycle/consolidation, plugin inventory, hook readiness, host binding, and restart repair are developed with receipts. | `.codex/recovery/20260814*` through `.codex/recovery/20260816*`; `docs/ANISGUARD_SOVEREIGN_RESTORATION_LEDGER_2026-08-15.md`; `docs/ANISGUARD_CLIENT_HOST_BINDING.md`. | `S04`, `S05`, `S06`, `S07`, `R01`, `R05`, `R06`, `R11` |
| 2026-08-22 to 2026-08-23 | A uniquely named Windows-family candidate is cross-compiled, package-tested, transferred, and preserved without claiming native Windows/client acceptance. | `.codex/recovery/20260822T220116Z-windows-family-candidate/RECEIPT.md`; `release-bundle/AnisGuard-Windows-2026-08-23-family-r1.zip`. | `S09`, `S12`, `N05`, `R10` |
| 2026-08-27 | Current recovery week begins: one capability registry, explicit document roles, self-describing runtime identity, dirty-worktree provenance, and a planned developer-controlled spectrum from Minimal to Research. | `capability_ledger.json`, its generated views, and the locally preserved Codex design conversation identified below. | `N01`, `N02`, `N03`, `N04`, `N05` |

## Original goals that were diluted or split

| Original intent | What drifted | Current correction |
| --- | --- | --- |
| Developer chooses between terse and deep work. | A context slider became four small evidence-packet caps; suppression and permission controls were treated as cognitive depth. | Day 2 tasks `T201`-`T203` define observable Minimal/Focused/Balanced/Exploratory/Research profiles while keeping mutation approval independent. |
| Long investigations keep active questions, alternatives, and evidence gaps. | Durable memory tiers stored summaries, but no explicit working frontier carried current hypotheses and contradictions. | `N04` and tasks `T301`-`T304` add an auxiliary, expiring, crash-resilient working set with reviewed promotion. |
| Local memory improves continuity across clients without leaking repositories. | Repository, global, auxiliary, historical, and generated HeLa state were repeatedly described as one undifferentiated memory feature. | `S04`-`S07` and `R01` keep the 3+3 tiers, auxiliary surfaces, global policy, and associative state distinct. |
| The system works in Antigravity, Codex, VS Code/Copilot, Claude, and future clients. | Configured paths were sometimes reported as live/client-loaded proof; old tools/skills on the machine were not discoverable from one registry. | `R05`, `R06`, `R11`, tasks `T502`-`T506`, and fresh-client gates separate discovery, configuration, protocol, loading, and accepted behavior. |
| The product is trustworthy and recoverable for non-experts. | Feature claims, plans, versions, package contents, and runtime identity drifted across documents and binaries. | Day 1 tasks `T101`-`T107`, recovery invariants `I03`-`I04`, and later release gates `T801`-`T804`. |
| Research informs implementation without turning papers into marketing. | Named research ideas were sometimes collapsed into broad claims such as universal token savings or complete HeLa memory. | `R01`-`R04`, `N03`, `N05`, and task `T606` require claim/evidence mapping, benchmark baselines, and explicit partial-adaptation labels. |

## Archive and rollout pointers for later bounded review

The following are evidence locations, not current authority:

- `~/antigravity_backup/workspace-shield-meta_bak/AnisGuard-Pro.zip`
- `~/antigravity_backup/workspace-shield-meta_bak/workspace_shield_source_of_truth.txt`
- `~/workspace-shield-stable-backup.tar.gz`
- `~/.anisguard/fallbacks/`
- `~/.codex/memories/rollout_summaries/2026-07-15T09-08-50-sMsq-antigravity_recovery_workspace_shield_unification.md`
- `~/.codex/memories/rollout_summaries/2026-07-20T07-58-01-a9Wy-antigravity_launcher_cleanup_and_anisguard_mcp_usb_sync.md`
- `~/.codex/memories/rollout_summaries/2026-07-21T23-29-33-Be5z-anisguard_native_evidence_packing_codex_project_local_mcp_ha.md`
- `~/.codex/memories/rollout_summaries/2026-07-22T04-05-49-p8P1-anisguard_temporal_memory_runtime_adapter_benchmark.md`
- `~/.codex/memories/rollout_summaries/2026-07-30T07-52-07-0VJY-anisguard_codex_vscode_feature_audit_and_telemetry_compariso.md`
- `~/.codex/memories/rollout_summaries/2026-08-14T12-28-45-cgJo-anisguard_3plus3_accounting_and_carry_on_prompt.md`
- `~/.codex/memories/rollout_summaries/2026-08-15T09-35-24-s75C-anisguard_fresh_client_acceptance_and_skill_loading_assessme.md`
- `~/.codex/sessions/2026/08/24/rollout-2026-08-24T19-02-19-01a03301-a0a3-7522-a9c1-096976a970b9.jsonl`
- `~/.codex/memories/rollout_summaries/2026-08-24T09-02-19-Jgal-anisguard_fork_turns_agent_memory_policy.md`

Later forensic work should read only the relevant slices from these candidates,
record hashes/provenance, and migrate confirmed requirements into stable ledger
IDs. It should not dump archives or raw conversations into prompts or memory.
