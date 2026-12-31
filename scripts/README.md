# AnisGuard `scripts/` Directory Guide

Canonical grouping of operational scripts so contributors can locate the exact tool quickly.

## 1. Everyday Operations & Verification (Start Here)
- `live_pulse.py` — 5-gate live health verifier (engine, hook, sealed runtime SHA-256, client alignment, workspace).
- `spot_check_ritual.py` — Randomized 8-check live end-to-end verification ritual (includes 5-ability live LongMemEval).
- `audit_context_overhead.py` — Fixed per-turn rules, skills, MCP server, and disk cache token-budget auditor.
- `connect_anisguard.py` — Canonical "Connect to AnisGuard" verification banner.
- `verify.py` / `local_acceptance.py` / `task_close_check.py` — Release and task-closure acceptance gates.

## 2. Runtime Sealing, Hooks & Registration
- `ordinary_chat_context.py` — Startup hook adapter (warm Unix socket, SHA-256 verification, proactive `turn_router` block).
- `prepare_context_runtime.py` — Content-addressed sealed runtime builder and manifest verifier.
- `qualify_context_runtime.py` — Isolated MCP stdio qualification harness (`19` runtime invariants).
- `manage_context_registration.py` / `manage_client_binding.py` — Preview/apply/reverse client hook & MCP registration.
- `antigravity_hook_guard.py` / `antigravity_workflow_guard_v2.py` / `antigravity_cli.py` — Antigravity host guard & CLI helpers.

## 3. Release Packaging, Cross-Platform & Windows Verification
- `package_release.py` — Privacy-gated Linux `.tar.gz` and Windows `.zip` bundle builder.
- `check_mcp_schema_safety.py` — Linear-time ReDoS regex gate over all `38` native MCP tool schemas.
- `check_windows_compat.py` / `windows_testbed_preflight.py` — Cross-OS compatibility and pre-upload privacy audit.
- `verify_windows_bundle_pwsh.ps1` — PowerShell 5.1 strict AST parser & Windows ZIP integrity verifier (runs via `pwsh` on Linux or Windows).
- `setup_windows_kvm_testbed.sh` — Option A local QEMU/KVM Windows 11 testbed helper.
- `linux_install_transaction.py` / `export_public_source.py` / `check_public_artifacts.py` / `check_release_metadata.py` — Release & install integrity tools.

## 4. Memory Maintenance, Liaison & Settings
- `librarian.py` / `compress_memory.py` / `compaction_guard.py` / `save_before_compaction.py` — Memory hygiene and pre-compaction checkpoints.
- `live_settings.py` / `generate_capability_docs.py` — Settings transactions and ledger view generation.
- `liaison_station.py` / `liaison_host.py` / `liaison_adapter.py` / `run_liaison_circuit_breaker.py` — Approved background task coordination.

## 5. Six Security & Engineering Shields
- `shield_dependency_guard.py`, `shield_migration_guard.py`, `shield_negative_invariants.py`, `shield_route_auth.py`, `shield_shell_injection.py`, `shield_socket_guard.py`
- `preflight_syntax_check.py`, `check_call_invariants.py`, `check_complexity.py`, `audit_frontend_parity.py`

## 6. Evaluation, Replay & Telemetry Harnesses
- `evaluate_anisguard.py`, `evaluate_conversation_continuity.py`, `evaluate_groundedness.py`, `evaluate_local_skills.py`
- `causal_task_replay.py`, `run_context_controller_replay.py`, `run_real_task_replays.py`, `compare_context_controller.py`
- `audit_behavior_context_surfaces.py`, `audit_codex_session_context.py`, `measure_context_delta.py`, `measure_controller_delivery.py`, `spatial_fetch_eval.py`, `probe_client_capabilities.py`, `long_turn_orchestrator.py`, `async_test_runner.py`, `ci_test_engine.py`, `seal_task_evidence.py`
