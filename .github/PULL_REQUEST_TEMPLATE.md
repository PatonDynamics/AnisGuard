## Summary
Explain **why** this change exists and summarize the user-visible or contract impact.

## Affected Surfaces
- [ ] Native C++17 engine (`gem-core.cpp`, `src/core/*.hpp`)
- [ ] Python backend / hooks / CLI (`server.py`, `adaptive_lod.py`, `turn_router.py`, `scripts/`)
- [ ] Windows PowerShell fallback / scripts (`server.ps1`, `*.ps1`)
- [ ] Frontend UI (`ui/`) or Antigravity plugin (`plugins/anisguard-antigravity/`)
- [ ] Documentation / contracts (`capability_ledger.json` -> `scripts/generate_capability_docs.py`)

## Safety & Parity Checklist
- [ ] Fail-loud error handling: no silent `except Exception:` blocks masking primary failures.
- [ ] Read-only / Observer Mode (`ANISGUARD_OBSERVER_MODE=1`, `ANISGUARD_CONNECTED_SCOPE_READ_ONLY=1`): zero repository, `.agents/`, HeLa, or PDGD writes.
- [ ] Consequential mutations follow preview -> SHA-256 preimage -> atomic apply -> drift-refusing undo.
- [ ] Zero personal paths, credentials, or attribution metadata in tracked files.
- [ ] Cross-platform Linux + Windows parity considered (unsupported PowerShell routes remain explicitly reported unavailable).

## Verification Performed
List exact commands executed after your final edit and their observed outcomes:

- [ ] `python3 scripts/generate_capability_docs.py --check`
- [ ] `python3 scripts/check_release_metadata.py`
- [ ] `python3 scripts/check_mcp_schema_safety.py`
- [ ] `pytest` (specify exact test files or full suite)
- [ ] `bash scripts/linux/test-core.sh` (if C++ touched)
- [ ] `npm run lint && npm run format:check` (if JS/CSS/HTML touched)
