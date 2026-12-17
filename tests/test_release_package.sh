#!/usr/bin/env bash
# Sandbox smoke-test for the Windows release ZIP.
# Extracts to a temp dir, then validates every release requirement.
# Run: bash tests/test_release_package.sh [path/to/AnisGuard-Windows.zip]
# Exit 0 = PASS, exit 1 = FAIL.

set -euo pipefail

ZIP="${1:-$(dirname "$0")/../AnisGuard-Windows.zip}"
ZIP="$(realpath "$ZIP")"
TMPDIR_BASE="$(mktemp -d)"
EXTRACT_DIR="$TMPDIR_BASE/release"
PASS=0
FAIL=0

RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
NC='\033[0m'

ok()   { echo -e "${GREEN}[PASS]${NC} $1"; PASS=$((PASS + 1)); }
fail() { echo -e "${RED}[FAIL]${NC} $1"; FAIL=$((FAIL + 1)); }
info() { echo -e "${YELLOW}[INFO]${NC} $1"; }

cleanup() { rm -rf "$TMPDIR_BASE"; }
trap cleanup EXIT

echo "=========================================="
echo " AnisGuard Release Package Smoke-Test"
echo " ZIP: $ZIP"
echo "=========================================="
echo ""

# ── 1. ZIP exists and is not empty ────────────────────────────────────────────
if [[ -f "$ZIP" && $(stat -c%s "$ZIP") -gt 100000 ]]; then
    ok "ZIP exists and is not empty ($(du -sh "$ZIP" | cut -f1))"
else
    fail "ZIP missing or too small: $ZIP"
    exit 1
fi

# ── 2. Extract ────────────────────────────────────────────────────────────────
mkdir -p "$EXTRACT_DIR"
unzip -q "$ZIP" -d "$EXTRACT_DIR"
# Find root dir inside zip (may be AnisGuard-Release/ or flat)
ROOT="$(find "$EXTRACT_DIR" -maxdepth 1 -mindepth 1 -type d | head -1)"
EXPECTED_BUILD_PROVENANCE="$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1], encoding="utf-8"))["registry"]["build_provenance"])' "$ROOT/capability_ledger.json")"
EXPECTED_NATIVE_VERSION="$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1], encoding="utf-8"))["registry"]["mcp"]["native"]["version"])' "$ROOT/capability_ledger.json")"
[[ -z "$ROOT" ]] && ROOT="$EXTRACT_DIR"
ok "ZIP extracted cleanly to $ROOT"

# ── 3. Critical files present ─────────────────────────────────────────────────
REQUIRED_FILES=(
    "Setup-AnisGuard.bat"
    "Setup-AnisGuard.ps1"
    "START_HERE_WINDOWS.vbs"
    "START_HERE_WINDOWS.bat"
    "Workspace-Shield-Pro.bat"
    "Repair-My-PC.bat"
    "Repair-Shield.ps1"
    "server.ps1"
    "server.py"
    "anisguard/platform/preference_transaction.py"
    "RELEASE_MANIFEST.json"
    "docs/REPOSITORY_GUIDE.md"
    "docs/RELEASE_MODEL.md"
    "capability_ledger.json"
    "anisguard_contract.py"
    "workflow_contract.json"
    "anisguard/platform/client_context.py"
    "agent_launch_contract.json"
    "agent_launch.py"
    "working_set_contract.json"
    "working_set.py"
    "conversation_insights.py"
    "memory_lifecycle_contract.json"
    "memory_lifecycle.py"
    "anisguard/platform/relevance_gold.py"
    "evaluation/relevance_gold_v1.json"
    "evaluation/real_task_replays_v1.json"
    "evaluation/real_task_replay_results_v1.json"
    "evaluation/conversation_continuity_gold_v1.json"
    "global_context_contract.json"
    "anisguard/core/global_context.py"
    "anisguard/platform/guided_journey.py"
    "anisguard/core/workflow_profiles.py"
    "anisguard/platform/client_binding.py"
    "anisguard/platform/antigravity_hooks.py"
    "anisguard/platform/plugin_context.py"
    "plugin_context_contract.json"
    "scripts/local_acceptance.py"
    "scripts/evaluate_anisguard.py"
    "scripts/evaluate_conversation_continuity.py"
    "scripts/audit_codex_session_context.py"
    "scripts/manage_client_binding.py"
    "scripts/antigravity_hook_guard.py"
    "scripts/antigravity_hook_guard.ps1"
    "scripts/antigravity_workflow_guard_v2.py"
    "scripts/antigravity_workflow_guard_v2.ps1"
    "scripts/antigravity_hook_manager.ps1"
    "Deploy-Shield.ps1"
    "Remove-Shield.ps1"
    "INSTALL_WINDOWS_QUICKSTART.md"
    "WINDOWS_AI_INVENTORY_PROMPT.txt"
    "WINDOWS_AI_INSTALL_PROMPT.txt"
    "WINDOWS_AI_PROJECT_BINDING_PROMPT.txt"
    "WINDOWS_POST_ACCEPTANCE_CLEANUP_PROMPT.txt"
    "WINDOWS_FAMILY_ACCEPTANCE_CHECKLIST.txt"
    "RELEASE_README.txt"
    "docs/RESEARCH_ATTRIBUTION.md"
    "docs/ANISGUARD_RELEVANCE_MODEL.md"
    "docs/ANISGUARD_CAPABILITIES.md"
    "docs/ANISGUARD_DOCUMENT_REGISTER.md"
    "docs/WINDOWS_INSTALL_GUIDE.md"
    "ui/index.html"
    "ui/app.js"
    "ui/style.css"
    "gem-core.exe"
)
for f in "${REQUIRED_FILES[@]}"; do
    if [[ -f "$ROOT/$f" ]]; then
        ok "Required file present: $f"
    else
        fail "MISSING: $f"
    fi
done

if strings "$ROOT/gem-core.exe" | grep -F '"version":' >/dev/null \
    && strings "$ROOT/gem-core.exe" | grep -Fx "$EXPECTED_NATIVE_VERSION" >/dev/null \
    && strings "$ROOT/gem-core.exe" | grep -F '"health_schema":2' >/dev/null \
    && strings "$ROOT/gem-core.exe" | grep -F '3_repository_plus_3_global' >/dev/null; then
    ok "Packaged Windows native binary embeds MCP $EXPECTED_NATIVE_VERSION, health schema 2, typed global context, and the 3 + 3 tier model"
else
    fail "Packaged Windows native binary is stale or lacks the ledger-versioned/schema-2/3+3 contract"
fi
if strings "$ROOT/gem-core.exe" | grep -F 'ANISGUARD_HELA_STATE_V2' >/dev/null \
    && strings "$ROOT/gem-core.exe" | grep -F 'retrieval path associative' >/dev/null \
    && strings "$ROOT/gem-core.exe" | grep -F 'records_query_text' >/dev/null \
    && strings "$ROOT/gem-core.exe" | grep -F 'inspect_hela_lifecycle' >/dev/null \
    && strings "$ROOT/gem-core.exe" | grep -F 'reviewed_reversible_generated_state' >/dev/null \
    && strings "$ROOT/gem-core.exe" | grep -F 'reverse_hela_lifecycle' >/dev/null \
    && strings "$ROOT/gem-core.exe" | grep -F 'long_rotation' >/dev/null \
    && strings "$ROOT/gem-core.exe" | grep -F 'propose_hela_consolidation' >/dev/null \
    && strings "$ROOT/gem-core.exe" | grep -F 'review_hela_consolidation' >/dev/null \
    && strings "$ROOT/gem-core.exe" | grep -F 'reverse_hela_consolidation' >/dev/null; then
    ok "Packaged Windows native binary embeds HeLa learning, long retention, reviewed consolidation, and reverse contracts"
else
    fail "Packaged Windows native binary lacks the current HeLa lifecycle contract"
fi
if strings "$ROOT/gem-core.exe" | grep -F 'get_workflow_profile' >/dev/null \
    && strings "$ROOT/gem-core.exe" | grep -F 'checkpoint_interval' >/dev/null \
    && strings "$ROOT/gem-core.exe" | grep -F 'outer_envelope_allowance_bytes' >/dev/null \
    && strings "$ROOT/gem-core.exe" | grep -F 'max_response_bytes' >/dev/null \
    && strings "$ROOT/gem-core.exe" | grep -F 'forensic' >/dev/null \
    && strings "$ROOT/gem-core.exe" | grep -F 'agent_launch_manifest' >/dev/null \
    && strings "$ROOT/gem-core.exe" | grep -F 'working_set' >/dev/null \
    && strings "$ROOT/gem-core.exe" | grep -F 'get_global_context' >/dev/null \
    && strings "$ROOT/gem-core.exe" | grep -F 'memory_lifecycle' >/dev/null \
    && strings "$ROOT/gem-core.exe" | grep -F "$EXPECTED_BUILD_PROVENANCE" >/dev/null \
    && strings "$ROOT/gem-core.exe" | grep -F 'conversation_context' >/dev/null \
    && strings "$ROOT/gem-core.exe" | grep -F 'current_request' >/dev/null \
    && strings "$ROOT/gem-core.exe" | grep -F 'query_decomposition' >/dev/null \
    && strings "$ROOT/gem-core.exe" | grep -F 'structural-v1' >/dev/null \
    && strings "$ROOT/gem-core.exe" | grep -F 'evidence_gap_plan' >/dev/null \
    && strings "$ROOT/gem-core.exe" | grep -F 'explicit-gap-v1' >/dev/null \
    && strings "$ROOT/gem-core.exe" | grep -F 'preliminary_query_id' >/dev/null \
    && strings "$ROOT/gem-core.exe" | grep -F 'process_retrieval' >/dev/null \
    && strings "$ROOT/gem-core.exe" | grep -F 'learning_reason' >/dev/null \
    && strings "$ROOT/gem-core.exe" | grep -F 'native_process_environment_restart_required' >/dev/null; then
    ok "Packaged Windows native binary embeds workflow, evidence, agent-launch, working-set, and lifecycle schema identity"
else
    fail "Packaged Windows native binary predates the current generated runtime contract"
fi

# ── 4. START_HERE is self-contained and starts a server window ────────────────
# START_HERE_WINDOWS.bat is now self-contained (does not call Workspace-Shield-
# Pro.bat). Verify it starts the PS1 server in its own named window.
if grep -q "start \"AnisGuard Server\" powershell.exe" "$ROOT/START_HERE_WINDOWS.bat"; then
    ok "START_HERE_WINDOWS.bat opens server in its own named window"
else
    fail "START_HERE_WINDOWS.bat does not open a named server window"
fi

# ── 5. Launcher handles server-not-ready gracefully ───────────────────────────
if grep -q "AnisGuard server did not start" "$ROOT/Workspace-Shield-Pro.bat"; then
    ok "Launcher has server-not-ready error handling"
else
    fail "Launcher missing server-not-ready error message"
fi

# ── 6. server.ps1 carries Risk B parity fields ────────────────────────────────
PARITY_FIELDS=("plugins_migrated" "ai_credits" "global_prompt_optimization" "host_system")
for field in "${PARITY_FIELDS[@]}"; do
    if grep -q "$field" "$ROOT/server.ps1"; then
        ok "server.ps1 has parity field: $field"
    else
        fail "server.ps1 MISSING parity field: $field"
    fi
done

# ── 7. server.ps1 does NOT have deprecated arxiv route ────────────────────────
if ! grep -q "arxiv-search" "$ROOT/server.ps1"; then
    ok "server.ps1: deprecated /api/arxiv-search is gone"
else
    fail "server.ps1 still contains removed /api/arxiv-search route"
fi

# ── 8. server.py carries host_system ──────────────────────────────────────────
if grep -q '"host_system"' "$ROOT/server.py"; then
    ok "server.py emits host_system in /api/status"
else
    fail "server.py missing host_system in status response"
fi

# ── 9. server.ps1 uses 999999 delay for disabled completions ──────────────────
if grep -q "999999" "$ROOT/server.ps1"; then
    ok "server.ps1 uses 999999 delay for disabled completions"
else
    fail "server.ps1 missing 999999 disabled-completion delay"
fi

# ── 10. Both packaged backends expose the managed runtime adapter ────────────
for endpoint in "api/runtime/preview" "api/runtime/apply" "api/runtime/reverse"; do
    if grep -q "$endpoint" "$ROOT/server.py" && grep -q "$endpoint" "$ROOT/server.ps1"; then
        ok "Both packaged backends include /$endpoint"
    else
        fail "Packaged runtime adapter missing /$endpoint"
    fi
done
if grep -q "BEGIN ANISGUARD MANAGED MCP" "$ROOT/server.ps1" && grep -q "gem-core.exe" "$ROOT/server.ps1"; then
    ok "Packaged Windows fallback resolves only the managed native runtime"
else
    fail "Packaged Windows fallback lacks managed native runtime safeguards"
fi
if grep -q "api/hela-status" "$ROOT/server.py" \
    && grep -q "api/hela-status" "$ROOT/server.ps1" \
    && grep -q 'id="hela-inspection-panel"' "$ROOT/ui/index.html" \
    && grep -q "inspect_hela_consolidations" "$ROOT/server.py" \
    && grep -q "inspect_hela_consolidations" "$ROOT/server.ps1"; then
    ok "Both packaged backends and the existing BM25 card expose read-only native HeLa inspection"
else
    fail "Packaged HeLa visibility path is incomplete"
fi

# Both packaged backends expose the receipted Antigravity hook workflow.
for endpoint in "api/antigravity-hooks/preview" "api/antigravity-hooks/apply" "api/antigravity-hooks/preview-reverse" "api/antigravity-hooks/reverse"; do
    if grep -q "$endpoint" "$ROOT/server.py" && grep -q "$endpoint" "$ROOT/server.ps1"; then
        ok "Both packaged backends include /$endpoint"
    else
        fail "Packaged Antigravity hook workflow missing /$endpoint"
    fi
done
if grep -q "force_ask" "$ROOT/scripts/antigravity_hook_guard.py" \
    && grep -q "force_ask" "$ROOT/scripts/antigravity_hook_guard.ps1" \
    && grep -q "not_tested_requires_fresh_client" "$ROOT/server.py"; then
    ok "Packaged hook guard forces review and keeps client loading unclaimed"
else
    fail "Packaged hook guard contract is incomplete"
fi
if grep -q 'api/workflow-contract' "$ROOT/server.py" \
    && grep -q 'api/workflow-contract' "$ROOT/server.ps1" \
    && grep -q 'checkpoint_hook' "$ROOT/ui/app.js" \
    && grep -q 'client_loaded' "$ROOT/ui/app.js"; then
    ok "Packaged workflow status separates configured, hook, process, protocol, client, and behavior evidence"
else
    fail "Packaged workflow status is missing an evidence layer"
fi
for endpoint in "api/agent-launch/contract" "api/agent-launch/preview"; do
    if grep -q "$endpoint" "$ROOT/server.py" && grep -q "$endpoint" "$ROOT/server.ps1"; then
        ok "Both packaged backends include /$endpoint"
    else
        fail "Packaged agent launch surface missing /$endpoint"
    fi
done
for endpoint in "api/working-set/contract" "api/working-set/preview" "api/working-set/apply" "api/working-set/reverse"; do
    if grep -q "$endpoint" "$ROOT/server.py"; then
        ok "Packaged Python backend includes /$endpoint"
    else
        fail "Packaged Python working-frontier surface missing /$endpoint"
    fi
done
if grep -q 'api/working-set/contract' "$ROOT/server.ps1" \
    && grep -q 'unavailable_on_powershell_backend' "$ROOT/server.ps1" \
    && grep -q 'id="header-work-plan"' "$ROOT/ui/index.html" \
    && grep -Fq 'getElementById("header-work-plan")' "$ROOT/ui/programme.js" \
    && grep -Fq 'fetch("/api/programme"' "$ROOT/ui/programme.js" \
    && grep -q 'api/working-set/preview' "$ROOT/server.py" \
    && grep -q 'record_memory_checkpoint' "$ROOT/working_set.py"; then
    ok "Packaged Work Plan loads the task plan and preserves the scoped working-frontier backend"
else
    fail "Packaged Work Plan or working-frontier backend contract is incomplete"
fi
for endpoint in "api/global-context/contract" "api/save-global-context-preference"; do
    if grep -q "$endpoint" "$ROOT/server.py" && grep -q "$endpoint" "$ROOT/server.ps1"; then
        ok "Both packaged backends include /$endpoint"
    else
        fail "Packaged global-context surface missing /$endpoint"
    fi
done
if grep -q 'global-context-mode' "$ROOT/ui/index.html" \
    && grep -q 'instruction_guided_unverified' "$ROOT/server.py" \
    && grep -q '"host_session_invocation": "unavailable"' "$ROOT/global_context_contract.json"; then
    ok "Packaged global-context UI keeps native enforcement and host invocation separate"
else
    fail "Packaged global-context UI/status contract is incomplete"
fi
for endpoint in "api/codex-context-contract" "api/save-codex-context-preference"; do
    if grep -q "$endpoint" "$ROOT/server.py" && grep -q "$endpoint" "$ROOT/server.ps1"; then
        ok "Both packaged backends include /$endpoint"
    else
        fail "Packaged Codex context surface missing /$endpoint"
    fi
done
if grep -q 'id="codex-context-panel"' "$ROOT/ui/index.html" \
    && grep -q 'preset_thresholds.*\[\]' "$ROOT/anisguard/platform/client_context.py"; then
    ok "Packaged Codex compaction experiment keeps host default and no presets"
else
    fail "Packaged Codex compaction experiment is missing or claims a preset"
fi

# ── 11. No dev-only artifacts shipped ─────────────────────────────────────────
DEV_ARTIFACTS=(".git" "__pycache__" ".venv" "node_modules" "AnisGuard-Release")
for a in "${DEV_ARTIFACTS[@]}"; do
    if [[ ! -e "$ROOT/$a" ]]; then
        ok "Dev artifact stripped: $a"
    else
        fail "Dev artifact NOT stripped: $a"
    fi
done

INTERNAL_ARTIFACTS=(
    "MISSING_CODE_SWEEP.txt"
    "SESSION_HANDOFF.md"
    "FULL_BUILD_SOURCE_OF_TRUTH.txt"
    "MASTER_MANIFEST.md"
    "workspace_shield_source_of_truth.txt"
    "token_analyzer.py"
    "tests"
    "tests/test_windows_compat.py"
)
for a in "${INTERNAL_ARTIFACTS[@]}"; do
    if [[ ! -e "$ROOT/$a" ]]; then
        ok "Internal artifact excluded: $a"
    else
        fail "Internal artifact shipped: $a"
    fi
done

# ── 11. PowerShell syntax check (if pwsh available) ───────────────────────────
if command -v pwsh &>/dev/null; then
    PSOUT=$(pwsh -NoProfile -Command "
        \$errs = @()
        \$null = [System.Management.Automation.Language.Parser]::ParseFile(
            '$ROOT/server.ps1', [ref]\$null, [ref]\$errs
        )
        if (\$errs.Count -gt 0) { \$errs | ForEach-Object { Write-Host \$_.Message }; exit 1 }
        exit 0
    " 2>&1)
    if [[ $? -eq 0 ]]; then
        ok "server.ps1 passes PowerShell syntax check"
    else
        fail "server.ps1 syntax error: $PSOUT"
    fi
else
    info "pwsh not available on this machine — PS1 syntax check skipped"
fi

# ── 12. Python server syntax check ────────────────────────────────────────────
if command -v python3 &>/dev/null; then
    WORKING_REPO="$TMPDIR_BASE/working-repo"
    mkdir -p "$WORKING_REPO"
    if (
        cd "$ROOT"
        PYTHONPATH="$ROOT" python3 -S -c 'import sys, agent_launch, memory_lifecycle, server, working_set; from anisguard.core import global_context; from anisguard.platform import guided_journey, plugin_context; catalogue=plugin_context.adapter_map(); assert catalogue["read_only"] is True and catalogue["schema"] == 3 and {"active_repository","installed_third_party","dormant","preserved_historical","incompatible","unknown"} <= set(catalogue["catalog_states"]); assert global_context.load_global_context_contract()["default_mode"] == "on_demand"; lifecycle=memory_lifecycle.load_memory_lifecycle_contract(); assert lifecycle["is_memory_tier"] is False and lifecycle["record_contract"]["automatic_transition"] is False; project_map=guided_journey.build_project_map(sys.argv[1], maximum_entries=10); assert project_map["read_only"] is True and project_map["file_contents_read"] is False; base={"repo_scope":sys.argv[1],"agent_id":"package-audit","task":"Verify the extracted launch contract."}; default=agent_launch.build_launch_preview(base); assert default["manifest"]["fork_turns"] == "none"; all_preview=agent_launch.build_launch_preview({**base,"fork_mode":"all"}); approved=agent_launch.build_launch_preview({**base,"fork_mode":"all","owner_approved_all_context":True,"context_cost_preview_ack":all_preview["manifest"]["manifest_id"]}); assert all_preview["launch_ready"] is False and approved["launch_ready"] is True and approved["manifest"]["owner_approval"]["preview_ack_matches"] is True; request={"goal":{"summary":"Package working state","success_condition":"Exact transaction passes","status":"active"}}; preview=working_set.preview_update(sys.argv[2],request); applied=working_set.apply_preview(sys.argv[2],preview,preview["preview_id"]); inspected=working_set.inspect_working_set(sys.argv[2]); expiry=working_set.preview_expire(sys.argv[2]); expired=working_set.apply_preview(sys.argv[2],expiry,expiry["preview_id"]); proposal=working_set.propose_memory_checkpoint(sys.argv[2]); assert applied["changed"] is True and inspected["is_memory_tier"] is False and "recovery" not in inspected["editable_request"] and proposal["repository_state_written"] is False and proposal["native_call"]["tool"] == "record_memory_checkpoint"; assert working_set.reverse(sys.argv[2],expired["receipt_id"])["success"] is True' "$ROOT" "$WORKING_REPO" ;
    ); then
        ok "Python package loads Plugin Context, launch, typed global-context, lifecycle, and auxiliary working-set contracts"
    else
        fail "Python package cannot load Plugin Context, launch, typed global-context, lifecycle, or auxiliary working-set contracts"
    fi
fi

for endpoint in "api/client-capabilities" "api/context-health" "api/project-map" "api/client-launch/preview" "api/client-launch/launch"; do
    if grep -q "$endpoint" "$ROOT/server.py" && grep -q "$endpoint" "$ROOT/server.ps1"; then
        ok "Both packaged backends include /$endpoint"
    else
        fail "Packaged Guided journey is missing /$endpoint"
    fi
done
if grep -q 'id="guided-journey"' "$ROOT/ui/index.html" \
    && grep -q 'id="card-project-map"' "$ROOT/ui/index.html" \
    && grep -q 'id="view-guided"' "$ROOT/ui/index.html" \
    && grep -q 'id="view-advanced"' "$ROOT/ui/index.html" \
    && grep -q 'GUIDED SETUP' "$ROOT/ui/index.html" \
    && grep -q 'ADVANCED CONSOLE' "$ROOT/ui/index.html" \
    && grep -Fq 'setAnisGuardView("guided");' "$ROOT/ui/app.js" \
    && grep -Fq 'setAnisGuardView("advanced");' "$ROOT/ui/app.js" \
    && [[ "$(grep -oE '<input[^>]*type="checkbox"[^>]*disabled|<input[^>]*disabled[^>]*type="checkbox"' "$ROOT/ui/index.html" | wc -l)" -eq 1 ]] \
    && grep -q 'id="live-settings-enabled" type="checkbox" disabled' "$ROOT/ui/index.html" \
    && grep -q 'toggle.disabled = !target;' "$ROOT/ui/app.js"; then
    ok "Packaged UI wires Guided Setup and Advanced Console and scopes Live Apply enablement"
else
    fail "Packaged UI view boundary, Project Map, or checkbox affordance contract is incomplete"
fi

if grep -q 'id="product-story"' "$ROOT/ui/index.html" \
    && grep -q 'id="research-capability-map"' "$ROOT/ui/index.html" \
    && grep -q 'https://arxiv.org/abs/2604.16839' "$ROOT/ui/index.html" \
    && ! grep -q '/api/arxiv-search' "$ROOT/ui/index.html" \
    && ! grep -q '/api/arxiv-search' "$ROOT/ui/app.js" \
    && ! grep -q '/api/arxiv-search' "$ROOT/server.py" \
    && ! grep -q '/api/arxiv-search' "$ROOT/server.ps1"; then
    ok "Packaged Help contains the static product story and primary research map"
else
    fail "Packaged Help story is incomplete or reintroduces live research search"
fi

if grep -q 'id="plugin-context-state-filter"' "$ROOT/ui/index.html" \
    && grep -q 'Capability catalogue:' "$ROOT/ui/app.js"; then
    ok "Packaged capability catalogue exposes state and version filtering"
else
    fail "Packaged capability catalogue is missing its state/version UI"
fi

# ── 13. App-status element is dynamically updated (not permanently hardcoded) ──
# index.html shows STARTING during initial load; app.js sets READY only after the
# local HTTP application responds and never labels the native MCP as ready here.
if grep -q 'backend-status' "$ROOT/ui/app.js" && grep -q '"READY"' "$ROOT/ui/app.js" \
    && ! grep -q '"NATIVE READY"' "$ROOT/ui/app.js"; then
    ok "app.js: app status becomes READY after the local backend responds"
else
    fail "app.js: app status does not follow the local backend response"
fi

if ! grep -q "plugins_migrated" "$ROOT/ui/app.js" \
    && ! grep -q "cb-migrate" "$ROOT/ui/index.html"; then
    ok "UI does not advertise the unavailable bulk plugin migration"
else
    fail "UI still exposes the unavailable bulk plugin migration"
fi

# ── Installer present and runs Unblock-File ───────────────────────────────────
if grep -q "Unblock-File" "$ROOT/Setup-AnisGuard.ps1" 2>/dev/null; then
    ok "Setup-AnisGuard.ps1: present and runs Unblock-File"
else
    fail "Setup-AnisGuard.ps1: missing or lacks Unblock-File"
fi

# ── Optimize log reflects actual delay value (no hardcoded 500ms) ─────────────
if ! grep -q '"500ms"' "$ROOT/server.py"; then
    ok "server.py: optimize log reports actual delay, not hardcoded 500ms"
else
    fail "server.py: optimize log still hardcodes 500ms"
fi

# ── Manual add endpoints present in both backends ──────────────────────────────
for ep in "api/git-init" "api/force-shield"; do
    if grep -q "$ep" "$ROOT/server.py" && grep -q "$ep" "$ROOT/server.ps1"; then
        ok "Both backends implement /$ep"
    else
        fail "/$ep missing from server.py or server.ps1"
    fi
done

# ── Manual add UI wired in index.html and app.js ───────────────────────────────
if grep -q "btn-git-init-shield" "$ROOT/ui/index.html" && grep -q "btn-force-shield" "$ROOT/ui/index.html"; then
    ok "index.html: manual-add buttons present"
else
    fail "index.html: manual-add buttons missing"
fi

# ── Results ───────────────────────────────────────────────────────────────────
echo ""
echo "=========================================="
echo " RESULTS: ${PASS} passed / ${FAIL} failed"
echo "=========================================="
if [[ $FAIL -gt 0 ]]; then
    echo -e "${RED} RELEASE BLOCKED — fix failures above before shipping.${NC}"
    exit 1
else
    echo -e "${GREEN} PACKAGE SMOKE CHECKS PASS — desktop/client acceptance remains a separate gate.${NC}"
    exit 0
fi
