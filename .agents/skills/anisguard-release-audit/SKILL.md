---
name: anisguard-release-audit
description: Performs evidence-led AnisGuard release and CI audits across source, Linux, Windows, package contents, native runtime, MCP protocol, frontend/backend parity, upgrades, and fresh-client acceptance. Use for readiness claims, ZIPs, installers, CI failures, version drift, cross-platform parity, or public shipping decisions.
---

# AnisGuard Release Audit

Do not collapse build success into product acceptance. Audit each layer and
label the strongest state actually proven.

## Evidence ladder

1. `source-configured`: code or config contains the intended behavior.
2. `focused-tested`: the affected source path passes focused tests.
3. `package-verified`: the exact built artifact contains matching bytes.
4. `process-observed`: the intended executable is actually running.
5. `protocol-verified`: the running service responds with the expected schema.
6. `client-loaded`: a fresh client exposes the intended rules/tools.
7. `behavior-accepted`: a user-visible task proves the promised result.

Never report a lower rung as a higher one.

## Audit sequence

1. Snapshot the dirty worktree and identify pre-existing changes.
2. Read the root contract and current handoff.
3. Trace changed UI controls to both backends and platform scripts.
4. Run the narrowest relevant Python, C++, PowerShell, Bash, JavaScript, and
   browser checks.
5. Inspect `git diff --check` and public-artifact policy.
6. Build into a new artifact; never relabel or overwrite an old release.
7. Compare hashes for critical source/package files.
8. Install or stage through the real upgrade path with the prior installation
   retained.
9. Prove mixed user content survives apply, reapply, reverse, panic, repair,
   and upgrade.
10. Launch fresh supported clients and run scoped MCP/rule/skill acceptance.

## Client matrix

Version and probe Antigravity, Codex, VS Code/Copilot, and Claude adapters
independently. Record instruction paths, MCP schema, tool permissions, timeout,
status, and acceptance date per client. Do not encode one ecosystem date as a
universal migration event.

## Release gate

Block public shipping for:

- recursive or untracked deletion paths;
- unattached advertised controls;
- source/package hash drift;
- stale help or version labels;
- fake Linux/Windows parity;
- missing receipt/reverse tests for mutations;
- failed repo-scope rejection;
- missing fresh-client acceptance for advertised adapters;
- Law 0 anti-fake failures: stubbed handlers, dead UI controls, mock/fixture evidence presented as live acceptance, or redundant unverified abstractions violating Ponytail minimalism.

Finish with a pass/block table, exact commands, artifact hashes, and unverified
boundaries. A stale archive remains blocked even when its internal smoke test
passes.
