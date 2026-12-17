---
name: anisguard-operations-runbook
description: Detailed AnisGuard MCP ordinary-turn mechanics, optional repository source library controls, task-closure sealing (`task_close_check.py`), owner UI/dev preferences, and verification commands. Load on demand when running task closure, controller routes, or frontend/release workflows.
---

# AnisGuard Operations & Verification Runbook

Moved out of root `AGENTS.md` for progressive disclosure so ordinary turns stay compact and zero instructions get truncated.

## AnisGuard MCP & Ordinary Controller Use

- Use the project-local `anisguard` MCP server's scoped retrieval before guessing repository facts.
- When a verified startup hook packet attests the current host session/turn, workspace, and packet, use it directly. Note that hook delivery closes its temporary handle; reviewed corrections require an ordinary controller handle.
- If no verified hook packet arrived and `anisguard-experimental-controller-host` is present, call `controller_run_turn` with exact caller `repo_scope`, keeping original user wording in `request.text` (and `request.host_context.current_request` when supported) without mixing nested `host_context` and legacy fields.
- Prove configured, process-running, protocol-responsive, and client-accepted states separately.

## Optional Repository Source Library (`.agents/library/repository.sqlite3`)

- Auxiliary source state (not a replacement for the 3+3 memory tiers or capability ledger).
- Expand evidence beyond 5–10 items only for verified incoming/outgoing source links or source-bound history; keep unrelated lexical noise excluded.
- Preimage retention is capped automatically at the newest 2 compressed snapshots (`MAX_RETAINED_PREIMAGE_BACKUPS = 2`) to prevent unbounded disk growth.

## Change & Verification Discipline

- **Agglomerated verification:** Use fast syntax checks (`py_compile`, `node --check`, PowerShell AST) between edits; batch heavy `pytest`, `bash test-core.sh`, Playwright, and runtime qualification at phase milestones.
- **Validation commands:**
  - Python/backend: `pytest tests/test_server.py tests/test_reasoning.py tests/test_quality_gates.py`
  - MCP & compression: `pytest tests/test_mcp_protocol.py tests/test_extractive_compression.py`
  - Memory maintenance: `pytest tests/test_librarian.py`
  - C++ native engine: `bash test-core.sh`
  - Groundedness eval: `pytest tests/test_groundedness_eval.py` (`docs/ANISGUARD_GROUNDEDNESS_EVAL.md`)
  - Live health & overhead: `python3 scripts/live_pulse.py` and `python3 scripts/audit_context_overhead.py`

## Task Closure & Evidence Sealing

- For formal **programme / release milestone closures** tracked in `capability_ledger.json` (not routine fixes or incremental improvements):
  1. `python3 scripts/task_close_check.py template TASK_ID` and fill every acceptance item with real evidence.
  2. `python3 scripts/seal_task_evidence.py --receipt RECEIPT.json --output .codex/recovery/NEW_CLOSURE`
  3. `python3 scripts/task_close_check.py check SEALED_RECEIPT.json`
  4. Record `closure_receipt` and `closure_source_revision` in `capability_ledger.json`, regenerate views, and verify readback.
- Keep owner-outcome acceptance separate from unit-test or subtask counts. Never claim completion from placeholders, fake green banners, or disconnected modules.

## Owner UI & Development Preferences

- For substantial frontend or visual redesigns, consult `docs/OWNER_DESIGN_PREFERENCES.md` (polished modular glass with opaque readable text or deliberate tactile craft; verify scrolling at normal, short, and narrow sizes).
- When reusing upstream UI, record exact repo/pin, copied files, changes, and license.
- For deep performance work, consult `docs/OWNER_DEVELOPMENT_PREFERENCES.md` (fast startup `< 1 s` on older hardware, C++/WASM on hot paths, compact on-demand tool/skill discovery).
