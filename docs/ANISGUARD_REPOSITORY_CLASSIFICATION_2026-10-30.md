# Repository classification — 30 October 2026

The personal build remains accepted: T707–T710 are 4/4 (100%). T715 repository classification is the selected next step. This refresh changes planning and navigation only. No runtime setting, application feature, liaison task, file location or Git index is changed.

## Current source compared with 26 October

| Scope | Current | Same hash | Changed hash | Added | Missing |
| --- | ---: | ---: | ---: | ---: | ---: |
| Root Python modules | 64 | 42 | 21 | 1 | 0 |
| Top-level authored UI assets | 20 | 18 | 2 | 0 | 0 |

The added `storage_layout.py` describes process-owned state layout independent of repository source identity. Fourteen maintained modules import it statically. This establishes source wiring; runtime execution and semantic role review require separate evidence. Current Python AST extraction reported no parse errors.

Changed Python files:

- `context_controller.py`
- `context_controller_config.py`
- `context_controller_contract.py`
- `context_controller_engine.py`
- `context_controller_host.py`
- `context_controller_lab.py`
- `context_controller_learning.py`
- `context_controller_native.py`
- `conversation_insights.py`
- `desktop_diagnostics.py`
- `developer_profile.py`
- `global_context.py`
- `guided_journey.py`
- `live_settings.py`
- `project_detector.py`
- `repository_library.py`
- `repository_library_controls.py`
- `runtime_resolver.py`
- `settings_state.py`
- `task_focus.py`
- `working_set.py`

Changed UI files: `ui/learning-lab.html` and `ui/programme.js`. No rendered interaction was retested in this planning step.

The [26 October classification](archive/ANISGUARD_MODULE_CLASSIFICATION_2026-10-26.md) remains dated evidence. Its detector candidate was already repaired as a compatibility shim; that completed repair is preserved. Unchanged hashes retain the old audit's limited evidence. Changed hashes require current semantic review. No file is declared dead or safe to remove here.

## Exact preliminary Git proposal

The initial inventory contains 806 paths: 520 tracked and 286 nonignored untracked, bound to HEAD and the semantic index. Path-based classification proposes 640 source-review candidates, holds 165 personal/history/reference paths for separate review, and excludes the compiled Windows delivery from a source checkpoint. The final proposal also includes this new report and refreshes planning/documentation hashes.

These are proposed review groups. Dependency completeness, privacy, licence/provenance, correctness, portability and reproducibility remain unqualified. Existing tracked exclusions stay in place; no index removal or ignore change is proposed. The accepted `gem-core.exe` is preserved. No archive or public export was made.

Exact paths, hashes, Git state and proposed membership are in [the internal proposal](../.agents/assessment/20261030T-t715-classification/git-checkpoint-proposal.json). The [module delta](../.agents/assessment/20261030T-t715-classification/classification-delta.json) records every root/UI hash and static importer. These are local assessment evidence; the ledger remains the task authority.

## Remaining review

Review proposed membership and changed-source purpose, then account for nonliteral imports, invoked scripts, native includes, UI/build assets, generated contracts and necessary fixtures. Preserve approved migration mappings. Review privacy, licence/provenance and dependency reproducibility before source checkpoint approval. Historical test passes keep their original dates and do not qualify the current candidate.

T715 stays open. Its next action is source/Git proposal review. Staging, committing, filing moves, installation and publication require separate explicit decisions. Optional T711 liaison qualification is preserved separately.

## Verification and preservation

[Verification](../.agents/assessment/20261030T-t715-classification/VERIFICATION.json) records actual commands, exit codes, source identity and preservation checks. [The change receipt](../.agents/assessment/20261030T-t715-classification/CHANGE-RECEIPT.json) binds planning/navigation targets to originals and expected results; reverse must refuse drift. Recovery was read only. A full recovery metadata snapshot and content hashes for the three classification baseline files are retained; this is not a full recovery content-hash audit.

The ledger, generated Work Plan and temporary frontier identify T715. All T707–T710 task records, the fixed acceptance metric and prior snapshots remain unchanged. Checks qualify this planning/navigation step, not the entire source candidate or a new owner acceptance decision.
