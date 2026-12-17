# Source-of-Truth Migration — 2026-07-28

The old operational story was spread across `.agents/BOOT_SEQUENCE.md`,
`docs/SYSTEM_OVERVIEW.md`, `docs/NEXT_CONVERSATION_HANDOFF.md`, comments, and
stale memory. The canonical replacement is
`docs/ANISGUARD_MASTER_SOURCE_OF_TRUTH.md`.

No legacy file was deleted. This ledger records why older claims no longer
control implementation.

| Old claim or structure | Current verified contract |
| --- | --- |
| `.agents/BOOT_SEQUENCE.md` was an architectural mandate | Preserved as legacy evidence; root `AGENTS.md` is operational authority |
| Targeted Fable/3.5-era harnesses | Client adapters are versioned and accepted independently; the July 28 observation was Antigravity 2.4.2 (superseded by a 2.6.0 observation on 2026-08-08) |
| One fixed 8,000-character “Token Guillotine” | Four tested evidence-content budgets: 1,800/3,400/4,400/4,600 bytes, plus an explicit MCP-wrapper allowance in estimates |
| `read_file_chunk` allowed 100 lines | Native tool currently enforces 80 lines plus a 6,000-byte cap |
| Skeleton extraction was described as AST parsing | Native structural extraction is deliberately parser-free and declaration-anchored |
| ReflexShield was an unconditional invariant | Continuous rewriting is an explicit advanced option, off by default and startup-gated |
| New modules/scripts were forbidden | Focused modules are allowed when they reduce duplicated logic and are fully tested |
| `server.py` and `mcp_server.py` contained everything | Responsibilities now include `runtime_resolver.py`, `backup_manager.py`, `settings_optimizer.py`, and `context_estimator.py` |
| Community/Lite frontends had to mirror canonical UI | Duplicate live layouts were retired; `ui/` is the single canonical frontend |
| Three-tier local memory | Six distinct cognitive functions with different lifecycle maturity |
| Automatic `GLOBAL_HOOK` propagation | Repository/global planes are separate; promotion is explicit and reviewed |
| Panic returned projects to “clean default” | Panic is managed deactivation, never recursive repository-data deletion |
| Ignore filenames could be deleted during removal | Existing ignore files are preserved; only uniquely marked blocks are detached |
| Plugin directories could be migrated during ordinary deploy | Migration is locked until its separate preview/receipt/reverse workflow exists |
| “Tokens saved” was inferred from repository bytes | Target-aware corpus, instruction, and packet estimates are separate; possible delta starts at zero |
| Slider represented a “compression ratio” | Slider selects a concrete bounded evidence-packet budget |
| Hard-coded latency or savings claims | UI reports observed/local state and states unobservable provider boundaries |
| Global Antigravity instructions were placed under config internals | Documented global rules target is `~/.gemini/GEMINI.md`; repository rules remain more specific |
| Agent instructions could be copied globally or between repos | Compact root contract plus lazy skills/specialists, with per-repository preview and provenance |
| Windows fallback had partial toggle parity | Critical deploy, removal, runtime adapter, preference receipt, Undo, and Auto-Shield paths are covered by integration tests |
| Passing source/package checks implied the live client worked | Configured, packaged, running, protocol-tested, and fresh-client-accepted states are reported separately |
| GitHub release workflow could publish from partial gates | Current GitHub workflow is read-only and non-publishing; packaging/publication remain explicit gates |

## Documents after migration

- `AGENTS.md`: compact repository operating contract.
- `docs/ANISGUARD_MASTER_SOURCE_OF_TRUTH.md`: one-file architecture and current
  product truth for developers and other AIs.
- `docs/ANISGUARD_RECOVERY_ACCOUNTING.md`: detailed defect, decision, and
  remaining-work ledger.
- `docs/FEATURE_READINESS_CENSUS_2026-07-28.md`: reproducible feature maturity,
  removal, and acceptance accounting.
- `docs/AGENTIC_ARCHITECTURE_V1.md`: instruction/profile/skill design.
- `docs/RELEASE_READINESS.md`: CI and target-machine release gates.
- `docs/NEXT_CONVERSATION_HANDOFF.md`: historical handoff, not canonical truth.
- `.agents/BOOT_SEQUENCE.md`: preserved legacy artifact, not authority.

## Still unresolved

The migration does not pretend the product is finished. The remaining
high-priority work is:

1. Sample Project and other large repositories need previewable index-exclusion
   policy; their existing client ignore files do not automatically prove native
   gem-core exclusion.
2. Repository-type descriptors and instruction-pack deployment need a
   no-overwrite preview/apply/reverse workflow.
3. Core and pattern memory promotion/retirement need full UI and backend
   lifecycle attachment.
4. Plugin Context Manager implementation remains locked.
5. Real Windows and fresh-client acceptance remain mandatory before packaging.
