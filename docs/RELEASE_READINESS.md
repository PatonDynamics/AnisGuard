# AnisGuard release readiness

AnisGuard is moving through two distinct delivery stages:

1. a private source repository and non-publishing CI so the owner's son can help
   refine and accept the Windows lane; then
2. a separately reviewed public release after licensing, security, privacy,
   contribution, package, and target-machine gates are complete.

A private upload is not a public-release claim, and a configured workflow is not
a hosted passing run.

## T701 consolidation outcome

As of 2026-09-10:

- the canonical product remains one shared source tree with Linux and Windows
  adapters;
- T609 and T703 are complete at source/current-Linux acceptance boundaries;
- the final fast verification gate passed with 12 inherited complexity hotspots
  and zero ratchet regressions;
- the final full non-publishing local gate passed all five components: 1,056
  Python tests, dependency audit, 29 rendered Playwright tests, native tests,
  Linux-hosted Windows portability, 69 PowerShell fallback checks, strict mypy,
  coverage, ShellCheck, PSScriptAnalyzer, and native sanitizers;
- all 153 pre-existing dirty paths are preserved and classified: 126 keep, 20
  fix-then-keep, and 7 defer/unstaged decisions;
- the Git index is empty and no Git remote is configured; and
- hosted CI, a fresh release archive, Windows installation, Windows
  fresh-client behavior, signing, and publication have not been performed.

The T701 review manifest and reversible evidence live under
`.codex/recovery/20260909T235722Z-t701-worktree-consolidation/`. Recovery
material is private evidence and is not part of a product commit.

## Repository-owned automated gates

Every supported CI provider should call the same repository-owned groups:

```bash
python3 -m pip install -r requirements-dev.txt
bash scripts/ci.sh all
```

The gates cover:

1. Python correctness, full pytest discovery, formatting, critical lint, and the
   no-regression complexity ratchet.
2. JavaScript lint, syntax validation, rendered Playwright tests, and
   high-severity npm audit.
3. Python runtime dependency audit, warning-clean Linux C++ compilation, native
   unit and MCP protocol tests.
4. Bash syntax, PowerShell parsing, MinGW Windows syntax compilation, Windows
   compatibility checks, and the PowerShell fallback integration test.
5. Allowlist-only Linux and Windows packaging, package smoke tests, public
   artifact checks, and SHA-256 reports.
6. Provider-side secret detection before an artifact is retained.

`.gitlab-ci.yml` defines the broad provider matrix.
`.github/workflows/ci.yml` is a read-only, non-publishing Linux and Windows
caller. Its Windows lane compiles `gem-core.cpp` from the checked-out commit,
packages that exact binary under a version-neutral CI filename, and makes the
acceptance harness read the expected native version from the source or packaged
`capability_ledger.json`. It does not trust the checked-in
`gem-core.exe` or a stale version encoded in a filename.

The release structure is defined in `docs/RELEASE_MODEL.md`. Artifacts are
built from the single allowlist in `scripts/package_release.py`;
personalization belongs to private runtime state rather than copied source
trees.

## Private GitHub handoff sequence

The nearest safe path to useful family testing is:

1. Use the completed T701 manifest as the file-by-file review boundary.
2. Retain the completed T704 local commits and the seven explicitly deferred
   paths as separate evidence; do not silently fold deferred owner,
   foreign-project, deleted, or generated-binary material into the source.
3. Preserve T705's delivered status/runtime repairs. Its former Guided-only
   design gate was superseded by the owner's Advanced-default decision. The
   surviving I13 function-by-function usefulness walkthrough remains conditional
   after the personal build is stable; record actual owner observations before
   freezing a new design brief.
4. Have the owner select or create the exact private GitHub repository. Read back
   the remote URL before the first push; do not infer or invent it.
5. Push the reviewed commits and observe both hosted Linux and Windows workflow
   results. A workflow file on disk is configured evidence only.
6. Give the provenance-bound Windows candidate to the owner's son and run
   `tests/windows/Test-AnisGuardWindows.ps1` plus the visible checks in
   `docs/WINDOWS_TESTING_FRAMEWORK.md`.
7. Feed Windows findings back into bounded source tranches, then repeat hosted
   and target-machine evidence as needed.

This sequence does not require the public-release policy to be finalized first.

## Target-machine acceptance

Automation cannot certify desktop behaviour on hardware it cannot see. Before
calling the family update ready, record at least:

- Windows 10 x64 or Windows 11 x64 on the target PC;
- standard-user install and upgrade preservation from the previous install;
- a clean test profile and an existing profile containing projects/settings;
- paths containing spaces and non-ASCII characters;
- launcher/shortcut behavior and offline startup;
- native MCP identity, exact repository scope, one relevant query, and one
  rejected foreign-scope query; and
- fresh supported-client discovery plus one visible start-to-chat task.

Hosted Windows runners can compile, test, and package the application, but they
cannot replace these visible installation and client checks.

## Deferred public-release gates

Before making the repository or an artifact public, complete the ledger's
T801-T804 decisions and evidence, including:

- license and third-party redistribution review;
- public security, privacy, threat-model, and disclosure documents;
- public-facing contribution/support/funding choices;
- source-history and secret/privacy review;
- clean-machine Linux and Windows package acceptance;
- signing and provenance for retained binaries; and
- accepted artifact hashes and client versions.

Neither a passing private workflow nor a generated CI artifact authorizes
public publication.

## Complexity debt

`scripts/check_complexity.py` records ceilings for 12 inherited hotspots and
fails if a new hotspot appears or an existing one worsens. That ratchet is not a
claim that the functions are clean. Use the checker output, rather than a stale
handwritten priority list, to select future one-function refactors behind
existing behavior tests.
