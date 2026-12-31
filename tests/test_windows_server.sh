#!/usr/bin/env bash
# Integration test: start server.ps1 via pwsh (PowerShell on Linux) and verify
# every critical API endpoint responds correctly.
#
# Run: bash tests/test_windows_server.sh
# Requires: pwsh (sudo apt install -y powershell   OR   snap install powershell)
# This gives you a real end-to-end Windows server test without needing Windows.

set -euo pipefail

PASS=0
FAIL=0
SERVER_PID=""
PORT=18488  # Use a non-standard port so we don't clash with a running dev server
TEST_ROOT="$(mktemp -d /tmp/anisguard_windows_test_XXXXXX)"
TEST_HOME="$TEST_ROOT/home"
TEST_STATE="$TEST_ROOT/state"
TEST_GEMINI_CONFIG="$TEST_HOME/.gemini/config/config.json"
TEST_GLOBAL_RULES="$TEST_HOME/.gemini/GEMINI.md"
mkdir -p "$TEST_HOME" "$TEST_STATE" "$TEST_HOME/AppData/Roaming" "$(dirname "$TEST_GEMINI_CONFIG")"
printf '%s\n' '{"userSettings":{"useAiCredits":true,"browserJsExecutionPolicy":"BROWSER_JS_EXECUTION_POLICY_UNSPECIFIED","preserved":"keep"}}' > "$TEST_GEMINI_CONFIG"
printf '%s\n' '# User rules' > "$TEST_GLOBAL_RULES"
LIVE_CONFIG="${HOME}/.anisguard/config.json"
LIVE_CONFIG_BEFORE="missing"
if [[ -f "$LIVE_CONFIG" ]]; then
    LIVE_CONFIG_BEFORE="$(sha256sum "$LIVE_CONFIG" | cut -d' ' -f1)"
fi

RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
NC='\033[0m'

ok()   { echo -e "${GREEN}[PASS]${NC} $1"; PASS=$((PASS + 1)); }
fail() { echo -e "${RED}[FAIL]${NC} $1"; FAIL=$((FAIL + 1)); }
info() { echo -e "${YELLOW}[INFO]${NC} $1"; }

SCRIPT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
SERVER_PS1="$SCRIPT_DIR/server.ps1"
LOG_FILE="$(mktemp /tmp/anisguard_server_XXXXXX.log)"

cleanup() {
    if [[ -n "$SERVER_PID" ]]; then
        kill "$SERVER_PID" 2>/dev/null || true
        wait "$SERVER_PID" 2>/dev/null || true
    fi
    rm -f "$LOG_FILE"
    rm -rf "$TEST_ROOT"
}
trap cleanup EXIT

echo "=========================================="
echo " AnisGuard Windows Server Integration Test"
echo " (runs server.ps1 via pwsh on Linux)"
echo "=========================================="
echo ""

# ── Prerequisite check ───────────────────────────────────────────────────────
if ! command -v pwsh &>/dev/null; then
    echo -e "${RED}[SKIP]${NC} pwsh not installed."
    echo "  Install: sudo snap install powershell --classic"
    echo "  OR:      sudo apt-get install -y powershell"
    exit 0  # Not a failure — just not testable on this machine
fi
ok "pwsh is available: $(pwsh --version)"

if [[ ! -f "$SERVER_PS1" ]]; then
    fail "server.ps1 not found at $SERVER_PS1"
    exit 1
fi

# ── Start server ──────────────────────────────────────────────────────────────
info "Starting server.ps1 on port $PORT..."
HOME="$TEST_HOME" \
USERPROFILE="$TEST_HOME" \
APPDATA="$TEST_HOME/AppData/Roaming" \
ANISGUARD_USER_HOME="$TEST_HOME" \
ANISGUARD_STATE_DIR="$TEST_STATE" \
ANISGUARD_PORT="$PORT" \
ANISGUARD_NO_BROWSER=1 \
pwsh -ExecutionPolicy Bypass -NoProfile -File "$SERVER_PS1" >"$LOG_FILE" 2>&1 &
SERVER_PID=$!

# A managed HttpListener can accept a connection before Start returns.
# Wait for the server's signal before opening a socket, then verify HTTP.
READY=0
readiness_deadline=$((SECONDS + 12))
while (( SECONDS < readiness_deadline )) && kill -0 "$SERVER_PID" 2>/dev/null; do
    if grep -qF 'AnisGuard Pro GUI Server started.' "$LOG_FILE" &&
        curl -sf --max-time 1 "http://localhost:$PORT/" -o /dev/null 2>/dev/null; then
        READY=1
        break
    fi
    sleep 0.1
done

if [[ $READY -eq 0 ]]; then
    fail "Server exited or did not become ready within 12 seconds"
    echo "--- Server log ---"
    cat "$LOG_FILE"
    exit 1
fi
ok "Server started and accepted connections on port $PORT"

INDEX_HTML=$(curl -s --max-time 5 "http://localhost:$PORT/")
API_TOKEN=$(printf '%s' "$INDEX_HTML" | sed -n 's/.*window.__ANISGUARD_TOKEN__="\([a-f0-9]*\)".*/\1/p')
if [[ ${#API_TOKEN} -eq 32 ]]; then
    ok "Per-launch API token is injected into index.html"
else
    fail "Per-launch API token missing from index.html"
    echo "--- Server log ---"
    cat "$LOG_FILE"
    exit 1
fi
AUTH_HEADER=( -H "X-AnisGuard-Token: $API_TOKEN" )

route_status() {
    local method="$1" path="$2"
    shift 2
    if [[ "$method" == "POST" ]]; then
        set -- --data '{}' "$@"
    fi
    curl -s --max-time 5 -o /dev/null -w "%{http_code}" -X "$method" "$@" "http://127.0.0.1:$PORT$path"
}

if [[ "$(route_status GET /api/conversation-context/sample)" == "405" &&
      "$(route_status GET /api/Conversation-context/sample)" == "404" &&
      "$(route_status GET /api/runtime/Preview)" == "405" &&
      "$(route_status POST /api/runtime/Preview "${AUTH_HEADER[@]}")" == "404" ]]; then
    ok "PowerShell applies route and operation case consistently before dispatch"
else
    fail "Case-sensitive route or operation classification differs from dispatch"
fi

NONMATCHING_TOKEN="${API_TOKEN^^}"
if [[ "$NONMATCHING_TOKEN" == "$API_TOKEN" ]]; then
    NONMATCHING_TOKEN="${API_TOKEN}a"
fi
if [[ "$(route_status POST /api/task-guidance)" == "403" &&
      "$(route_status POST /api/task-guidance "${AUTH_HEADER[@]}")" == "501" &&
      "$(route_status POST /api/conversation-context/sample -H "X-AnisGuard-Token: $NONMATCHING_TOKEN")" == "403" &&
      "$(route_status POST /api/conversation-context/sample "${AUTH_HEADER[@]}")" == "501" ]]; then
    ok "PowerShell requires the exact POST token and retains typed unavailable routes"
else
    fail "PowerShell did not enforce the exact POST token or preserve unavailable status"
fi

if [[ "$(route_status GET /api/protection-shields)" == "501" &&
      "$(route_status POST /api/protection-shields "${AUTH_HEADER[@]}")" == "405" ]] &&
   cmp -s <(curl -s --max-time 5 "http://localhost:$PORT/api/shield-check") \
          <(curl -s --max-time 5 "http://localhost:$PORT/api/protection-shields"); then
    ok "PowerShell protection-shields alias preserves the canonical GET-only fallback"
else
    fail "PowerShell protection-shields alias differs from the canonical fallback"
fi

LAB_UNAVAILABLE_BODY="$TEST_ROOT/learning-lab-unavailable.json"
LAB_UNAVAILABLE_CODE=$(curl -s --max-time 5 -o "$LAB_UNAVAILABLE_BODY" -w "%{http_code}" \
    "http://localhost:$PORT/api/experimental-controller" 2>/dev/null || echo "000")
if [[ "$LAB_UNAVAILABLE_CODE" == "501" ]] && python3 - "$LAB_UNAVAILABLE_BODY" <<'PY'
import json, sys
with open(sys.argv[1], encoding="utf-8") as handle:
    data = json.load(handle)
assert data["route"] == "anisguard-experimental-controller"
assert data["state"] == "unavailable"
assert data["enabled"] is False and data["native_available"] is False
assert data["engine_started"] is False and data["production_default_changed"] is False
assert "PowerShell fallback" in data["reason"]
PY
then
    ok "GET /api/experimental-controller reports explicit unavailable status on PowerShell"
else
    fail "PowerShell Learning Lab route did not return its typed unavailable status"
fi

MINI_COMPANION_BODY="$TEST_ROOT/mini-companion-unavailable.json"
MINI_COMPANION_CODE=$(curl -s --max-time 5 -o "$MINI_COMPANION_BODY" -w "%{http_code}" \
    "http://localhost:$PORT/api/mini-companion?dir=/nonexistent-fixture" 2>/dev/null || echo "000")
MINI_COMPANION_POST_CODE=$(curl -s --max-time 5 -o /dev/null -w "%{http_code}" -X POST \
    "${AUTH_HEADER[@]}" -d '' "http://localhost:$PORT/api/mini-companion" 2>/dev/null || echo "000")
if [[ "$MINI_COMPANION_CODE" == "501" && "$MINI_COMPANION_POST_CODE" == "405" ]] \
    && python3 - "$MINI_COMPANION_BODY" <<'VERIFY'
import json, sys
with open(sys.argv[1], encoding="utf-8") as handle:
    data = json.load(handle)
assert set(data) == {"success", "error", "backend_state"}
assert data["success"] is False
assert data["backend_state"] == "unavailable_on_powershell_fallback"
assert "Mini companion hook observations" in data["error"]
VERIFY
then
    ok "PowerShell Mini companion discloses its GET-only fallback without exposing observations"
else
    fail "PowerShell Mini companion fallback did not return GET 501 and POST 405"
fi

undo_last_reviewed() {
    local preview body
    preview=$(curl -s --max-time 5 "http://localhost:$PORT/api/undo/preview") || return 1
    body=$(printf '%s' "$preview" | python3 -c 'import json,sys; d=json.load(sys.stdin); assert d["available"] and d["preview_id"] and d["receipt_id"]; print(json.dumps({"preview_id":d["preview_id"],"receipt_id":d["receipt_id"],"post_hash":d["recorded_post_hash"]}))') || return 1
    curl -s --max-time 10 -o /dev/null -w '%{http_code}' -X POST \
        "${AUTH_HEADER[@]}" -H "Content-Type: application/json" -d "$body" \
        "http://localhost:$PORT/api/undo" 2>/dev/null || echo "000"
}

# ── API tests ─────────────────────────────────────────────────────────────────
TMPDIR_SCAN="$(mktemp -d)"
SCAN_DIR_ENC=$(python3 -c "import urllib.parse; print(urllib.parse.quote('$TMPDIR_SCAN'))")
RUNTIME_REPO="$TMPDIR_SCAN/runtime-repo"
mkdir -p "$RUNTIME_REPO/.codex" "$RUNTIME_REPO/.agents"
printf '%s\n' '{"name":"runtime-parity-fixture"}' > "$RUNTIME_REPO/package.json"
printf '%s\n' '[profile]' 'name = "keep-me"' > "$RUNTIME_REPO/.codex/config.toml"
printf '%s\n' '{"mcpServers":{"other":{"command":"keep"}}}' > "$RUNTIME_REPO/.agents/mcp_config.json"
printf '%s\n' 'owner/private/' > "$RUNTIME_REPO/.copilotignore"
printf '%s\n' 'owner/evidence/' > "$RUNTIME_REPO/.aiexclude"
RUNTIME_REPO="$RUNTIME_REPO" python3 - <<'PY'
import json
import os
from pathlib import Path

repo = Path(os.environ["RUNTIME_REPO"])
working = repo / ".agents" / "working"
working.mkdir(parents=True)
(working / "working-set-v1.json").write_text(
    json.dumps(
        {
            "schema_version": 1,
            "repo_scope": str(repo),
            "status": "active",
            "expires_at": "2099-09-10T00:00:00Z",
            "is_memory_tier": False,
            "item_count": 1,
            "next_actions": [
                {
                    "id": "next-action-t704-reviewable-commits",
                    "summary": "Finish T704 reviewable commits.",
                    "status": "pending",
                }
            ],
            "pending_decisions": [],
        }
    )
    + "\n",
    encoding="utf-8",
)
(repo / "capability_ledger.json").write_text(
    json.dumps(
        {
            "ledger_revision": "windows-test.t705",
            "completion_programme": {"current_task": "T705"},
            "tasks": [
                {"id": "T704", "state": "done"},
                {"id": "T705", "state": "todo"},
            ],
        }
    )
    + "\n",
    encoding="utf-8",
)
PY
CODEX_SESSION_DIR="$TEST_HOME/.codex/sessions/2026/09/10"
mkdir -p "$CODEX_SESSION_DIR"
printf '%s\n' \
    "{\"type\":\"session_meta\",\"payload\":{\"id\":\"windows-context-fixture\",\"cwd\":\"$RUNTIME_REPO\"}}" \
    '{"type":"compacted","payload":{}}' \
    '{"timestamp":"2026-09-10T06:00:00Z","type":"event_msg","payload":{"type":"token_count","info":{"total_token_usage":{"input_tokens":1000,"cached_input_tokens":750,"output_tokens":80,"reasoning_output_tokens":20,"total_tokens":1080},"last_token_usage":{"input_tokens":190,"cached_input_tokens":120,"output_tokens":10,"reasoning_output_tokens":5,"total_tokens":200},"model_context_window":1000}}}' \
    > "$CODEX_SESSION_DIR/rollout-windows-context-fixture.jsonl"

# GET /api/status  (use temp dir so scan is instant, not the whole home dir)
STATUS=$(curl -s --max-time 15 "http://localhost:$PORT/api/status?dir=$SCAN_DIR_ENC" 2>/dev/null || echo "CURL_FAIL")
if [[ "$STATUS" == "CURL_FAIL" ]]; then
    fail "GET /api/status returned no response"
else
    ok "GET /api/status responded"

    # Verify required parity fields
    for field in plugins_migrated plugin_manager_available plugin_context_inventory_available agent_launch_preview_available working_frontier_available antigravity_hook_guard_available antigravity_hook_client_loaded legacy_plugin_vault_detected ai_credits global_prompt_optimization host_system backend_capabilities vscode_optimized vscode_policy_status repos automation selection_contract; do
        if echo "$STATUS" | python3 -c "import sys,json; d=json.load(sys.stdin); assert '$field' in d" 2>/dev/null; then
            ok "  /api/status has field: $field"
        else
            fail "  /api/status MISSING field: $field"
        fi
    done

    if echo "$STATUS" | python3 -c 'import sys,json; d=json.load(sys.stdin); r=next(x for x in d["repos"] if x["name"]=="runtime-repo"); assert r["copilotignore_present"] and r["aiexclude_present"]; assert r["shield_exclusion_files_present"] is True; assert r["shield_managed_markers_present"] is False; assert r["firewall_managed_markers_present"] is False; assert d["vscode_policy_status"]=="not_verified" and d["vscode_optimized"] is None' 2>/dev/null; then
        ok "  /api/status separates unmanaged owner files from managed markers and policy verification"
    else
        fail "  /api/status overstates unmanaged file or editor-policy state"
    fi

    if STATUS="$STATUS" python3 - <<'PY'
import json, os, platform
data=json.loads(os.environ["STATUS"])
report=data["backend_capabilities"]
features={item["id"]:item["state"] for item in report["features"]}
assert data["host_system"] == platform.system().lower()
assert report["backend"] == "powershell_fallback"
assert report["target_platform"] == "windows"
assert report["execution_platform"] == platform.system().lower()
assert features["conversation_sampling"] == "unavailable_on_powershell_fallback"
assert features["mini-companion"] == "unavailable_on_powershell_fallback"
assert features["working_frontier_transactions"] == "unavailable_on_powershell_fallback"
assert features["project_map"] == "unavailable_on_powershell_fallback"
assert features["source_map"] == "unavailable_on_powershell_fallback"
assert features["live_retrieval_transactions"] == "partial_requires_python_helper"
assert "not client loading or behavior acceptance" in report["report_scope"]
PY
    then
        ok "  fallback reports unavailable routes and the actual execution platform separately from its Windows target"
    else
        fail "  fallback platform-capability report overstated route or execution-host support"
    fi
fi

RUNTIME_REPO_ENC=$(python3 -c "import urllib.parse; print(urllib.parse.quote('$RUNTIME_REPO'))")
HELA_BODY="$TEST_ROOT/hela-status.json"
HELA_CODE=$(curl -s -o "$HELA_BODY" -w '%{http_code}' --max-time 15 "http://localhost:$PORT/api/hela-status?dir=$RUNTIME_REPO_ENC" 2>/dev/null || echo "CURL_FAIL")
if [[ "$HELA_CODE" == "200" ]] && python3 - "$HELA_BODY" <<'PY'
import json, sys
data = json.load(open(sys.argv[1], encoding="utf-8"))
assert data["success"] is True
assert data["read_only"] is True
assert data["native"]["protocol_responsive"] is True
assert data["native"]["client_loaded"] is False
assert data["retrieval_paths"]["direct"] == {
    "label": "direct-bm25",
    "available": True,
}
assert set(data) >= {"memory", "lifecycle", "consolidation"}
PY
then
    ok "GET /api/hela-status reports existing native MCP inspection on this host"
elif [[ "$HELA_CODE" == "503" ]] && python3 - "$HELA_BODY" <<'PY'
import json, sys
data = json.load(open(sys.argv[1], encoding="utf-8"))
assert data["success"] is False
assert data["state"] in {
    "native_runtime_unavailable",
    "native_protocol_unavailable",
}
PY
then
    ok "GET /api/hela-status reports the native-host limitation truthfully"
else
    fail "GET /api/hela-status neither inspected native HeLa nor returned its explicit host limitation"
fi

HELA_GRAPH_BODY="$TEST_ROOT/hela-graph.json"
HELA_GRAPH_CODE=$(curl -s -o "$HELA_GRAPH_BODY" -w '%{http_code}' --max-time 15 "http://localhost:$PORT/api/hela-graph?dir=$RUNTIME_REPO_ENC" 2>/dev/null || echo "CURL_FAIL")
if [[ "$HELA_GRAPH_CODE" == "501" ]] && python3 -c 'import json,sys; x=json.load(open(sys.argv[1])); assert x["supported"] is False and "PowerShell backend" in x["reason"]' "$HELA_GRAPH_BODY"; then
    ok "GET /api/hela-graph reports PowerShell limitation truthfully with 501"
else
    fail "GET /api/hela-graph did not return 501 limitation (got $HELA_GRAPH_CODE)"
fi

WORKFLOW_STATUS=$(curl -s --max-time 10 "http://localhost:$PORT/api/workflow-contract?dir=$RUNTIME_REPO_ENC" 2>/dev/null || echo "CURL_FAIL")
if WORKFLOW_STATUS="$WORKFLOW_STATUS" python3 - <<'PY'
import json, os
data = json.loads(os.environ["WORKFLOW_STATUS"])
states = data["evidence_states"]
assert "repository_applied" not in states
assert states["repository_config"]["state"] in {"missing", "legacy_without_workflow_contract"}
assert states["managed_instruction"]["state"] == "missing_root_agents"
assert states["checkpoint_hook"]["state"] == "missing_managed_hook"
assert states["checkpoint_hook"]["receipt_bound"] is False
assert states["checkpoint_hook"]["read_only_probe"] is True
assert states["process_observed"] == "not_observed_by_http_backend"
assert states["client_loaded"] == "not_tested_requires_fresh_client"
PY
then
    ok "GET /api/workflow-contract separates config, instruction, hook receipt, runtime, and client evidence"
else
    printf '%s' "$WORKFLOW_STATUS" | python3 -c 'import json,sys; print(json.dumps(json.load(sys.stdin).get("evidence_states"), indent=2))' 2>/dev/null || true
    fail "GET /api/workflow-contract collapsed or misreported workflow evidence"
fi

CODEX_CONTEXT_STATUS=$(curl -s --max-time 10 "http://localhost:$PORT/api/codex-context-contract" 2>/dev/null || echo "CURL_FAIL")
if CODEX_CONTEXT_STATUS="$CODEX_CONTEXT_STATUS" python3 - <<'PY'
import json, os
data = json.loads(os.environ["CODEX_CONTEXT_STATUS"])
assert data["supported_client"] == "codex"
assert data["preference"]["mode"] == "host_default"
assert data["preference"]["token_limit"] is None
assert data["preset_thresholds"] == []
assert data["repository_applied"] is False
assert data["process_observed"] == "not_tested"
assert data["client_loaded"] == "not_tested"
assert data["behavior_accepted"] == "not_tested"
PY
then
    ok "GET /api/codex-context-contract keeps host default and evidence boundaries explicit"
else
    fail "GET /api/codex-context-contract misreported the default or evidence boundaries"
fi

CODEX_CONTEXT_SAVE=$(curl -s --max-time 10 -X POST "${AUTH_HEADER[@]}" -H "Content-Type: application/json" -d '{"codex_context":{"mode":"custom_threshold","token_limit":200000,"scope":"body_after_prefix"}}' "http://localhost:$PORT/api/save-codex-context-preference" 2>/dev/null || echo "CURL_FAIL")
if CODEX_CONTEXT_SAVE="$CODEX_CONTEXT_SAVE" TEST_STATE="$TEST_STATE" python3 - <<'PY'
import json, os
from pathlib import Path

data = json.loads(os.environ["CODEX_CONTEXT_SAVE"])
persisted = json.loads((Path(os.environ["TEST_STATE"]) / "config.json").read_text(encoding="utf-8"))
assert data["success"] is True
assert data["preference"] == {
    "schema_version": 1,
    "mode": "custom_threshold",
    "token_limit": 200000,
    "scope": "body_after_prefix",
}
assert data["config_snippet"].startswith("model_auto_compact_token_limit = 200000")
assert data["side_effects"] == "preference_store_only"
assert data["repository_applied"] is False
assert data["client_loaded"] == "not_tested"
assert persisted["codex_context"]["token_limit"] == 200000
PY
then
    ok "POST /api/save-codex-context-preference stores only a validated experimental preference"
else
    printf '%s' "$CODEX_CONTEXT_SAVE" | python3 -m json.tool 2>/dev/null || printf '%s\n' "$CODEX_CONTEXT_SAVE"
    fail "POST /api/save-codex-context-preference applied or reported the preference incorrectly"
fi

LOCAL_PREFERENCES=$(curl -s --max-time 10 -X POST "${AUTH_HEADER[@]}" -H "Content-Type: application/json" -d '{"slider-context":"73","slider-episodes":"42"}' "http://localhost:$PORT/api/save-local-preferences" 2>/dev/null || echo "CURL_FAIL")
if LOCAL_PREFERENCES="$LOCAL_PREFERENCES" TEST_STATE="$TEST_STATE" python3 - <<'PY'
import json, os
from pathlib import Path

data = json.loads(os.environ["LOCAL_PREFERENCES"])
persisted = json.loads((Path(os.environ["TEST_STATE"]) / "config.json").read_text(encoding="utf-8"))
assert data == {
    "success": True,
    "preferences": {"slider-context": "73", "slider-episodes": "42"},
    "side_effects": "preference_store_only",
}
assert persisted["slider-context"] == "73"
assert persisted["slider-episodes"] == "42"
assert persisted["codex_context"]["token_limit"] == 200000
PY
then
    ok "POST /api/save-local-preferences merges bounded slider values on PowerShell"
else
    fail "POST /api/save-local-preferences is missing, destructive, or invalid"
fi

LOCAL_INVALID_CODE=$(curl -s --max-time 10 -o /dev/null -w '%{http_code}' -X POST "${AUTH_HEADER[@]}" -H "Content-Type: application/json" -d '{"unexpected":10}' "http://localhost:$PORT/api/save-local-preferences" 2>/dev/null || echo "000")
if [[ "$LOCAL_INVALID_CODE" == "400" ]]; then
    ok "POST /api/save-local-preferences rejects unknown keys"
else
    fail "POST /api/save-local-preferences accepted an unknown key (HTTP $LOCAL_INVALID_CODE)"
fi

AGENT_LAUNCH_CONTRACT=$(curl -s --max-time 10 "http://localhost:$PORT/api/agent-launch/contract?dir=$RUNTIME_REPO_ENC" 2>/dev/null || echo "CURL_FAIL")
if AGENT_LAUNCH_CONTRACT="$AGENT_LAUNCH_CONTRACT" python3 - <<'PY'
import json, os
data = json.loads(os.environ["AGENT_LAUNCH_CONTRACT"])
assert data["contract"]["default_fork_turns"] == "none"
assert data["scope"]["state"] == "canonical_repository_resolved"
states = data["enforcement_states"]
assert states["manifest_validation"] == {
    "class": "backend_enforced",
    "state": "available",
}
assert states["caller_launch_behavior"] == {
    "class": "instruction_guided",
    "state": "available",
}
assert states["host_spawn_interception"]["class"] == "host_enforced"
assert states["host_spawn_interception"]["state"] == "unavailable"
assert "cannot intercept" in states["host_spawn_interception"]["reason"]
assert data["contract"]["host_capability_observation"]["supported_modes"] == ["none", "all"]
PY
then
    ok "GET /api/agent-launch/contract separates instruction guidance from unavailable host interception"
else
    fail "GET /api/agent-launch/contract misreported launch enforcement"
fi

WORKING_FRONTIER_CONTRACT=$(curl -s --max-time 10 "http://localhost:$PORT/api/working-set/contract?dir=$RUNTIME_REPO_ENC" 2>/dev/null || echo "CURL_FAIL")
if WORKING_FRONTIER_CONTRACT="$WORKING_FRONTIER_CONTRACT" python3 - <<'PY'
import json, os
data = json.loads(os.environ["WORKING_FRONTIER_CONTRACT"])
assert data["contract"]["is_memory_tier"] is False
assert data["scope"]["state"] == "canonical_repository_resolved"
inspection = data["inspection"]
assert inspection["success"] is True
assert inspection["state"] == "contradictory_stale"
assert inspection["canonical_alignment"]["current_task"] == "T705"
assert inspection["canonical_alignment"]["semantic_alignment"] == "not_evaluated"
assert inspection["canonical_alignment"]["alignment_basis"] == "task_reference_consistency_only"
assert inspection["canonical_alignment"]["conflicting_completed_tasks"] == ["T704"]
assert inspection["canonical_alignment"]["frontier_guidance_usable"] is False
assert data["inspection"]["is_memory_tier"] is False
states = data["backend_states"]
assert states["working_set_transactions"] == {
    "class": "backend_enforced",
    "state": "unavailable_on_powershell_backend",
}
assert states["checkpoint_proposal"]["state"] == "unavailable_on_powershell_backend"
assert states["checkpoint_invocation"]["class"] == "instruction_guided"
assert states["client_loaded"] == "not_tested_requires_fresh_client"
PY
then
    ok "GET /api/working-set/contract detects stale guidance while keeping mutations unavailable"
else
    fail "GET /api/working-set/contract hid or misreported the PowerShell limitation"
fi

WORKING_FRONTIER_CODE=$(curl -s -o "$TEST_ROOT/working-frontier-post.json" -w '%{http_code}' --max-time 10 -X POST "${AUTH_HEADER[@]}" -H "Content-Type: application/json" -d "{\"repo_scope\":\"$RUNTIME_REPO\",\"operation\":\"expire\"}" "http://localhost:$PORT/api/working-set/preview" 2>/dev/null || echo "CURL_FAIL")
if [[ "$WORKING_FRONTIER_CODE" == "501" ]] && python3 - "$TEST_ROOT/working-frontier-post.json" <<'PY'
import json, sys
data = json.load(open(sys.argv[1], encoding="utf-8"))
assert data["success"] is False
assert data["backend_state"] == "unavailable_on_powershell_backend"
PY
then
    ok "POST /api/working-set/preview fails honestly with HTTP 501 on PowerShell"
else
    fail "POST /api/working-set/preview did not return the explicit PowerShell limitation"
fi

CONVERSATION_BODY="$TEST_ROOT/conversation-context-post.json"
CONVERSATION_CODE=$(curl -s -o "$CONVERSATION_BODY" -w '%{http_code}' --max-time 10 -X POST "${AUTH_HEADER[@]}" -H "Content-Type: application/json" -d "{\"repo_scope\":\"$RUNTIME_REPO\",\"query\":\"current decision\"}" "http://localhost:$PORT/api/conversation-context/sample" 2>/dev/null || echo "CURL_FAIL")
if [[ "$CONVERSATION_CODE" == "501" ]] && python3 - "$CONVERSATION_BODY" <<'PY'
import json, sys
data = json.load(open(sys.argv[1], encoding="utf-8"))
assert data["success"] is False
assert data["backend_state"] == "unavailable_on_powershell_backend"
assert data["repo_scope_enforced"] is True
assert data["original_sources_mutated"] is False
assert data["durable_memory_written"] is False
PY
then
    ok "POST /api/conversation-context/sample reports the explicit PowerShell limitation"
else
    fail "POST /api/conversation-context/sample fell through instead of reporting unavailable"
fi

CLIENT_CAPABILITIES=$(curl -s --max-time 15 "http://localhost:$PORT/api/client-capabilities?dir=$RUNTIME_REPO_ENC" 2>/dev/null || echo "CURL_FAIL")
if CLIENT_CAPABILITIES="$CLIENT_CAPABILITIES" python3 - <<'PY'
import json, os
data = json.loads(os.environ["CLIENT_CAPABILITIES"])
assert data["read_only"] is True
assert data["platform"] == "windows"
assert len(data["clients"]) == 5
assert all(item["protocol_responsive"]["state"] == "not_tested" for item in data["clients"])
assert all(item["client_loaded"]["state"] == "not_tested" for item in data["clients"])
assert data["build_package_provenance"]["package_verified"] is False
PY
then
    ok "GET /api/client-capabilities preserves the Windows evidence ladder"
else
    fail "GET /api/client-capabilities collapsed unknown or package evidence"
fi

CONTEXT_HEALTH=$(curl -s --max-time 15 "http://localhost:$PORT/api/context-health?dir=$RUNTIME_REPO_ENC" 2>/dev/null || echo "CURL_FAIL")
if CONTEXT_HEALTH="$CONTEXT_HEALTH" RUNTIME_REPO="$RUNTIME_REPO" python3 - <<'PY'
import json, os
data = json.loads(os.environ["CONTEXT_HEALTH"])
assert data["read_only"] is True
assert data["background_monitor"] is False
assert data["workspace"]["canonical_path"] == os.environ["RUNTIME_REPO"]
assert data["continuity"]["state"] == "unavailable_on_powershell_fallback"
assert data["continuity"]["source_content_read"] is False
provider = data["context_accounting"]["provider_reported_usage"]
pressure = data["context_accounting"]["client_context_pressure"]
compaction = data["context_accounting"]["client_compaction"]
assert provider["state"] == "observed_codex_session_log"
assert provider["value"]["cumulative_total_tokens"] == 1080
assert provider["value"]["latest_input_tokens"] == 190
assert provider["value"]["observed_at"] == "2026-09-10T06:00:00Z"
assert provider["billing_claim"] is False
assert provider["evidence"]["session_id"] == "windows-context-fixture"
assert provider["evidence"]["source_file_path_returned"] is False
assert provider["evidence"]["message_content_parsed"] is False
assert pressure["state"] == "observed_codex_session_log"
assert pressure["value"] == {
    "active_total_tokens": 200,
    "model_context_window": 1000,
    "active_window_share": 0.2,
}
assert compaction["state"] == "observed_codex_session_log"
assert compaction["value"]["compaction_events"] == 1
assert isinstance(data["client_evidence"]["launch_options"], list)
assert data["client_evidence"]["build_package_provenance"]["package_verified"] is False
frontier = data["auxiliary"]["working_frontier"]
assert frontier["state"] == "contradictory_stale"
assert frontier["canonical_alignment"]["frontier_guidance_usable"] is False
assert any(item["id"] == "working_frontier_contradictory_stale" for item in data["attention"])
PY
then
    ok "GET /api/context-health reports exact-workspace Codex usage without parsing message bodies"
else
    printf '%s' "$CONTEXT_HEALTH" | python3 -m json.tool 2>/dev/null || true
    fail "GET /api/context-health hid a Windows limitation or upgraded unknown evidence"
fi

PROJECT_MAP_BODY="$TEST_ROOT/project-map.json"
PROJECT_MAP_CODE=$(curl -s -o "$PROJECT_MAP_BODY" -w '%{http_code}' --max-time 10 "http://localhost:$PORT/api/project-map?dir=$RUNTIME_REPO_ENC" 2>/dev/null || echo "CURL_FAIL")
if [[ "$PROJECT_MAP_CODE" == "501" ]] && python3 - "$PROJECT_MAP_BODY" <<'PY'
import json, sys
data = json.load(open(sys.argv[1], encoding="utf-8"))
assert data["state"] == "unavailable_on_powershell_fallback"
assert data["read_only"] is True
assert data["file_contents_read"] is False
PY
then
    ok "GET /api/project-map reports the explicit PowerShell fallback limitation"
else
    fail "GET /api/project-map did not return its explicit bounded-traversal limitation"
fi

CLIENT_PREVIEW=$(curl -s --max-time 10 -X POST "${AUTH_HEADER[@]}" -H "Content-Type: application/json" -d "{\"repo_scope\":\"$RUNTIME_REPO\",\"client_id\":\"cursor\"}" "http://localhost:$PORT/api/client-launch/preview" 2>/dev/null || echo "CURL_FAIL")
if CLIENT_PREVIEW="$CLIENT_PREVIEW" python3 - <<'PY'
import json, os
data = json.loads(os.environ["CLIENT_PREVIEW"])
assert data["available"] is False
assert data["mutation_performed"] is False
assert "no installation or config change" in data["installation_guidance"]
PY
then
    ok "POST /api/client-launch/preview fails closed without installing or configuring"
else
    fail "POST /api/client-launch/preview did not preserve unavailable-client boundaries"
fi

STALE_LAUNCH_CODE=$(curl -s -o /dev/null -w '%{http_code}' --max-time 10 -X POST "${AUTH_HEADER[@]}" -H "Content-Type: application/json" -d '{"preview_id":"missing-preview","confirmation":true}' "http://localhost:$PORT/api/client-launch/launch" 2>/dev/null || echo "CURL_FAIL")
if [[ "$STALE_LAUNCH_CODE" == "409" ]]; then
    ok "POST /api/client-launch/launch refuses a missing or stale preview"
else
    fail "POST /api/client-launch/launch accepted a missing preview (HTTP $STALE_LAUNCH_CODE)"
fi

AGENT_LAUNCH_NONE=$(curl -s --max-time 10 -X POST "${AUTH_HEADER[@]}" -H "Content-Type: application/json" -d "{\"repo_scope\":\"$RUNTIME_REPO\",\"agent_id\":\"windows-parity\",\"task\":\"Trace the Windows fallback contract.\"}" "http://localhost:$PORT/api/agent-launch/preview" 2>/dev/null || echo "CURL_FAIL")
if AGENT_LAUNCH_NONE="$AGENT_LAUNCH_NONE" python3 - <<'PY'
import json, os
data = json.loads(os.environ["AGENT_LAUNCH_NONE"])
manifest = data["manifest"]
assert data["launch_ready"] is True
assert data["side_effects"] == "none_preview_only"
assert data["repository_state_written"] is False
assert manifest["fork_turns"] == "none"
assert manifest["caller_arguments"]["fork_turns"] == "none"
assert manifest["working_frontier"]["durable_memory_tier"] is False
assert manifest["workflow"]["independent_from_fork_context"] is True
assert manifest["evidence_allowance"]["independent_from_fork_context"] is True
PY
then
    ok "POST /api/agent-launch/preview emits explicit none and a temporary frontier"
else
    fail "POST /api/agent-launch/preview did not preserve the default launch contract"
fi

AGENT_LAUNCH_RECENT=$(curl -s --max-time 10 -X POST "${AUTH_HEADER[@]}" -H "Content-Type: application/json" -d "{\"repo_scope\":\"$RUNTIME_REPO\",\"agent_id\":\"unsupported-recent\",\"task\":\"Return an accurate non-launchable preview.\",\"fork_mode\":\"recent\",\"recent_turns\":5}" "http://localhost:$PORT/api/agent-launch/preview" 2>/dev/null || echo "CURL_FAIL")
if AGENT_LAUNCH_RECENT="$AGENT_LAUNCH_RECENT" python3 - <<'PY'
import json, os
data = json.loads(os.environ["AGENT_LAUNCH_RECENT"])
manifest = data["manifest"]
assert data["launch_ready"] is False
assert manifest["requested_fork_turns"] == "5"
assert manifest["fork_turns"] is None
assert manifest["caller_arguments"] is None
assert manifest["host_capability"]["supported_modes"] == ["none", "all"]
assert manifest["enforcement"]["launch_block_reason"] == "host_mode_unsupported"
PY
then
    ok "PowerShell launch preview refuses unsupported recent mode without caller arguments"
else
    fail "PowerShell launch preview emitted unsupported recent caller arguments"
fi

AGENT_LAUNCH_ALL=$(curl -s --max-time 10 -X POST "${AUTH_HEADER[@]}" -H "Content-Type: application/json" -d "{\"repo_scope\":\"$RUNTIME_REPO\",\"agent_id\":\"all-context\",\"task\":\"Preview all parent turns.\",\"fork_mode\":\"all\"}" "http://localhost:$PORT/api/agent-launch/preview" 2>/dev/null || echo "CURL_FAIL")
if AGENT_LAUNCH_ALL="$AGENT_LAUNCH_ALL" python3 - <<'PY'
import json, os
data = json.loads(os.environ["AGENT_LAUNCH_ALL"])
manifest = data["manifest"]
assert data["launch_ready"] is False
assert manifest["fork_turns"] == "all"
assert manifest["owner_approval"]["required"] is True
assert manifest["owner_approval"]["approved"] is False
assert manifest["context_cost_preview"]["present"] is True
assert manifest["context_cost_preview"]["fork_context"]["estimated_tokens"] is None
PY
then
    ok "All-turn preview remains blocked without owner approval and exposes unknown host cost"
else
    fail "All-turn launch preview bypassed approval or hid context cost"
fi

AGENT_LAUNCH_ACK=$(AGENT_LAUNCH_ALL="$AGENT_LAUNCH_ALL" python3 -c 'import json,os; print(json.loads(os.environ["AGENT_LAUNCH_ALL"])["manifest"]["manifest_id"])' 2>/dev/null || echo "")
AGENT_LAUNCH_ALL_APPROVED=$(curl -s --max-time 10 -X POST "${AUTH_HEADER[@]}" -H "Content-Type: application/json" -d "{\"repo_scope\":\"$RUNTIME_REPO\",\"agent_id\":\"all-context\",\"task\":\"Preview all parent turns.\",\"fork_mode\":\"all\",\"owner_approved_all_context\":true,\"context_cost_preview_ack\":\"$AGENT_LAUNCH_ACK\"}" "http://localhost:$PORT/api/agent-launch/preview" 2>/dev/null || echo "CURL_FAIL")
if AGENT_LAUNCH_ALL_APPROVED="$AGENT_LAUNCH_ALL_APPROVED" python3 - <<'PY'
import json, os
data = json.loads(os.environ["AGENT_LAUNCH_ALL_APPROVED"])
approval = data["manifest"]["owner_approval"]
assert data["launch_ready"] is True
assert approval["requested"] is True
assert approval["preview_ack_matches"] is True
assert approval["approved"] is True
PY
then
    ok "All-turn launch readiness requires owner approval bound to the exact preview ID"
else
    fail "All-turn launch did not honor the exact preview acknowledgement contract"
fi

# Capability catalogue: fixed-profile, metadata-only read.
PLUGIN_FIXTURE="$TEST_HOME/.gemini/config/plugins/demo"
mkdir -p "$PLUGIN_FIXTURE"
printf '%s\n' '{"name":"demo-plugin","version":"1.2.3","description":"must not escape metadata"}' > "$PLUGIN_FIXTURE/plugin.json"
printf '%s\n' '{"version":"1.2.3"}' > "$PLUGIN_FIXTURE/installed_version.json"
PLUGIN_CONTEXT_FILE="$TEST_ROOT/plugin-context.json"
curl -s --max-time 10 "http://localhost:$PORT/api/plugin-context/inventory" -o "$PLUGIN_CONTEXT_FILE" 2>/dev/null || printf '%s' 'CURL_FAIL' > "$PLUGIN_CONTEXT_FILE"
if PLUGIN_CONTEXT_FILE="$PLUGIN_CONTEXT_FILE" PLUGIN_CONTEXT_CONTRACT="$SCRIPT_DIR/plugin_context_contract.json" python3 - <<'PY'
import json, os
with open(os.environ["PLUGIN_CONTEXT_FILE"], encoding="utf-8") as handle:
    data = json.load(handle)
with open(os.environ["PLUGIN_CONTEXT_CONTRACT"], encoding="utf-8") as handle:
    contract = json.load(handle)
expected_adapter_map = {
    key: contract[key]
    for key in (
        "schema",
        "adapter_map_version",
        "read_only",
        "supported_operations",
        "deferred_operations",
        "catalog_states",
        "provenance_classes",
        "adapters",
    )
}
assert data["read_only"] is True
assert data["mutations_available"] is False
assert data["fresh_client_discovery"] == "not_tested"
assert data["client_acceptance"] == "not_tested"
assert data["adapter_map"] == expected_adapter_map
assert data["limits"] == contract["limits"]
assert data["catalog_summary"]["state_counts"]["installed_third_party"] == 1
item = next(entry for entry in data["items"] if entry["name"] == "demo")
assert item["item_type"] == "plugin"
assert item["manifest_name"] == "demo-plugin"
assert item["source_role"] == "installed_plugins"
assert item["catalog_state"] == "installed_third_party"
assert item["provenance_class"] == "third_party"
assert item["installed_version"] == "1.2.3"
assert item["version_state"] == "matching_declared_versions"
assert item["sha256"]
assert item["hash_basis"] == "plugin_manifest"
assert item["direct_file_count"] == 2
assert data["collision_reporting"]["state"] == "candidate_only"
description = item["catalogue_metadata"]["fields"]["description"]
assert description["state"] == "declared_unverified"
assert description["value"] == "must not escape metadata"
assert description["evidence"]["key"] == "description"
assert "description" not in item
assert json.dumps(data).count("must not escape metadata") == 1
PY
then
    ok "GET /api/plugin-context/inventory returns the bounded capability catalogue"
else
    fail "GET /api/plugin-context/inventory did not preserve the catalogue contract"
fi
PLUGIN_CONTEXT_POST_CODE=$(curl -s --max-time 10 -o /dev/null -w "%{http_code}" -X POST "${AUTH_HEADER[@]}" -H "Content-Type: application/json" -d '{}' "http://localhost:$PORT/api/plugin-context/inventory" 2>/dev/null || echo "000")
if [[ "$PLUGIN_CONTEXT_POST_CODE" == "405" ]]; then
    ok "Capability catalogue exposes no POST mutation route"
else
    fail "Capability catalogue POST route returned $PLUGIN_CONTEXT_POST_CODE (expected 405)"
fi

# Exercise the same paginated browser shape consumed by the desktop chooser.
BROWSE_DIR="$TEST_ROOT/file-browser [literal]"
mkdir -p "$BROWSE_DIR/.agents" "$BROWSE_DIR/subfolder"
touch "$BROWSE_DIR/.hidden"
ln -s "$BROWSE_DIR/subfolder" "$BROWSE_DIR/linked"
for index in $(seq -w 1 151); do touch "$BROWSE_DIR/file-$index.txt"; done
if python3 - "$PORT" "$BROWSE_DIR" "$API_TOKEN" <<'BROWSE_PY'
import json
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

port, root, api_token = sys.argv[1], Path(sys.argv[2]), sys.argv[3]
try:
    urllib.request.urlopen(
        f"http://localhost:{port}/api/fs-browse?path={urllib.parse.quote(str(root))}",
        timeout=5,
    ).close()
except urllib.error.HTTPError as error:
    assert error.code == 403
else:
    raise AssertionError("unauthenticated /api/fs-browse unexpectedly accepted")

def browse(path, offset=0):
    query = urllib.parse.urlencode({"path": str(path), "offset": offset})
    req = urllib.request.Request(
        f"http://localhost:{port}/api/fs-browse?{query}",
        headers={"X-AnisGuard-Token": api_token},
    )
    with urllib.request.urlopen(req, timeout=5) as response:
        return json.load(response)

first, last = browse(root), browse(root, 150)
assert first["current"] == str(root) and first["parent"] == str(root.parent)
assert first["page_size"] == 150 and first["next_offset"] == 150 and first["truncated"]
assert len(first["files"]) == 150 and first["total_files"] == 151
assert {item["name"] for item in first["directories"]} == {".agents", "subfolder"}
assert last["directories"] == [] and len(last["files"]) == 1
assert last["files"][0]["name"] == "file-151.txt" and last["next_offset"] is None
assert browse(root / "file-001.txt")["current"] == str(root)
for path, offset in [(root, "-1"), (root / "linked", 0), ("//remote.invalid/share", 0)]:
    try:
        browse(path, offset)
    except urllib.error.HTTPError as error:
        assert error.code == 400
    else:
        raise AssertionError("unsafe path or offset unexpectedly accepted")
request = urllib.request.Request(f"http://localhost:{port}/api/fs-browse", method="POST")
try:
    urllib.request.urlopen(request, timeout=5).close()
except urllib.error.HTTPError as error:
    assert error.code == 405
else:
    raise AssertionError("folder browser accepted a mutation method")
BROWSE_PY
then
    ok "GET /api/fs-browse lists local folders and files in bounded pages without following links"
else
    fail "PowerShell folder browser did not satisfy its read-only pagination contract"
fi

# GET /api/scan with a temp dir
SCAN=$(curl -s --max-time 15 "http://localhost:$PORT/api/scan?dir=$SCAN_DIR_ENC" 2>/dev/null || echo "CURL_FAIL")
if [[ "$SCAN" != "CURL_FAIL" ]]; then
    ok "GET /api/scan responded"
    if echo "$SCAN" | python3 -c "import sys,json; d=json.load(sys.stdin); assert 'repos' in d" 2>/dev/null; then
        ok "  /api/scan response contains 'repos'"
    else
        fail "  /api/scan response missing 'repos'"
    fi
    if echo "$SCAN" | python3 -c "import sys,json; d=json.load(sys.stdin); assert d['selection_contract'] == {'source':'request.repos','required_for_deploy':True,'scan_mutates_scheduler':False}; assert d['automation']['read_only_probe'] is True" 2>/dev/null && [[ ! -e "$TEST_STATE/repo_list.txt" ]]; then
        ok "  /api/scan is read-only and reports selection/scheduler semantics"
    else
        fail "  /api/scan mutated deploy state or misreported selection/scheduler semantics"
    fi
else
    fail "GET /api/scan returned no response"
fi

DEPLOY_WITHOUT_SELECTION=$(curl -s --max-time 10 -o /dev/null -w "%{http_code}" -X POST "${AUTH_HEADER[@]}" -H "Content-Type: application/json" -d "{\"dir\":\"$TMPDIR_SCAN\"}" "http://localhost:$PORT/api/deploy" 2>/dev/null || echo "000")
if [[ "$DEPLOY_WITHOUT_SELECTION" == "400" ]]; then
    ok "POST /api/deploy refuses an implicit all-repositories target"
else
    fail "POST /api/deploy without explicit repositories returned $DEPLOY_WITHOUT_SELECTION"
fi

# GET / (index.html)
HTTP_CODE=$(curl -s --max-time 5 -o /dev/null -w "%{http_code}" "http://localhost:$PORT/" 2>/dev/null || echo "000")
if [[ "$HTTP_CODE" == "200" ]]; then
    ok "GET / serves index.html (HTTP 200)"
else
    fail "GET / returned HTTP $HTTP_CODE"
fi

# GET /api/arxiv-search must be gone (404)
ARXIV_CODE=$(curl -s --max-time 5 -o /dev/null -w "%{http_code}" "http://localhost:$PORT/api/arxiv-search" 2>/dev/null || echo "000")
if [[ "$ARXIV_CODE" == "404" ]]; then
    ok "GET /api/arxiv-search returns 404 (deprecated route is gone)"
else
    fail "GET /api/arxiv-search returned $ARXIV_CODE (should be 404)"
fi

# GET /api/telemetry
TELEMETRY=$(curl -s --max-time 10 "http://localhost:$PORT/api/telemetry?dir=$TEST_HOME" 2>/dev/null || echo "CURL_FAIL")
if [[ "$TELEMETRY" != "CURL_FAIL" ]]; then
    ok "GET /api/telemetry responded"
    if echo "$TELEMETRY" | python3 -c "import sys,json; t=json.load(sys.stdin)['telemetry']; e=t['context_estimate']; assert e['potential_context_delta']['lower'] == 0 and t.get('source') == 'local aggregate estimate; provider prompt usage and billing are unobservable'" 2>/dev/null; then
        ok "  /api/telemetry labels the bounded target estimate honestly"
    else
        fail "  /api/telemetry is missing the canonical local estimate fields"
    fi
else
    fail "GET /api/telemetry returned no response"
fi

# Runtime adapter parity: the PowerShell fallback must offer the same
# repository-scoped preview/apply/reverse flow as the Python backend, without
# touching unselected repositories or client-wide configuration.
printf '%s\n' '{"workflow_depth":30,"workflow_profile":"focused"}' > "$RUNTIME_REPO/.agents/shield_config.json"
RUNTIME_PREVIEW=$(python3 - "$TMPDIR_SCAN" "$RUNTIME_REPO" <<'PY'
import json, sys
print(json.dumps({"dir": sys.argv[1], "repos": [sys.argv[2]], "clients": ["antigravity", "codex"]}))
PY
)
RUNTIME_RESPONSE=$(curl -s --max-time 10 -X POST "${AUTH_HEADER[@]}" -H "Content-Type: application/json" \
    -d "$RUNTIME_PREVIEW" "http://localhost:$PORT/api/runtime/preview" 2>/dev/null || echo "CURL_FAIL")
if RUNTIME_RESPONSE="$RUNTIME_RESPONSE" python3 - "$RUNTIME_REPO" <<'PY'
import json, os, sys
data = json.loads(os.environ["RUNTIME_RESPONSE"])
assert data["success"] is True
assert set(data["clients"]) == {"antigravity", "codex"}
assert data["preview_id"] and all("read_only" in item["diff"] for item in data["changes"])
assert not os.path.exists(os.path.join(sys.argv[1], ".codex", "config.toml.anisguard-runtime"))
PY
then
    ok "POST /api/runtime/preview is scoped and read-only"
else
    fail "POST /api/runtime/preview did not return the managed adapter plan"
fi

# Apply must remain an explicit action; a preview-shaped request cannot write.
RUNTIME_RESPONSE=$(curl -s --max-time 10 -X POST "${AUTH_HEADER[@]}" -H "Content-Type: application/json" \
    -d "$RUNTIME_PREVIEW" "http://localhost:$PORT/api/runtime/apply" 2>/dev/null || echo "CURL_FAIL")
if RUNTIME_RESPONSE="$RUNTIME_RESPONSE" python3 - "$RUNTIME_REPO" <<'PY'
import json, os, sys
data = json.loads(os.environ["RUNTIME_RESPONSE"])
assert data["success"] is False
assert "confirm: APPLY" in data["error"]
assert "BEGIN ANISGUARD MANAGED MCP" not in open(os.path.join(sys.argv[1], ".codex", "config.toml"), encoding="utf-8").read()
PY
then
    ok "POST /api/runtime/apply requires explicit APPLY confirmation"
else
    fail "POST /api/runtime/apply accepted an unconfirmed request"
fi

# A hand-authored Codex adapter is never overwritten by the managed path.
printf '%s\n' '[mcp_servers.anisguard]' 'command = "manual"' > "$RUNTIME_REPO/.codex/config.toml"
RUNTIME_CODEX_ONLY=$(python3 - "$TMPDIR_SCAN" "$RUNTIME_REPO" <<'PY'
import json, sys
print(json.dumps({"dir": sys.argv[1], "repos": [sys.argv[2]], "clients": ["codex"], "confirm": "APPLY"}))
PY
)
RUNTIME_RESPONSE=$(curl -s --max-time 10 -X POST "${AUTH_HEADER[@]}" -H "Content-Type: application/json" \
    -d "$RUNTIME_CODEX_ONLY" "http://localhost:$PORT/api/runtime/preview" 2>/dev/null || echo "CURL_FAIL")
if RUNTIME_RESPONSE="$RUNTIME_RESPONSE" python3 - "$RUNTIME_REPO" <<'PY'
import json, os, sys
data = json.loads(os.environ["RUNTIME_RESPONSE"])
assert data["success"] is False
assert "manual review" in data["error"]
assert open(os.path.join(sys.argv[1], ".codex", "config.toml"), encoding="utf-8").read() == '[mcp_servers.anisguard]\ncommand = "manual"\n'
PY
then
    ok "POST /api/runtime/apply refuses unmanaged Codex adapters"
else
    fail "POST /api/runtime/apply overwrote an unmanaged Codex adapter"
fi
printf '%s\n' '[profile]' 'name = "keep-me"' > "$RUNTIME_REPO/.codex/config.toml"

RUNTIME_REVIEW=$(curl -s --max-time 10 -X POST "${AUTH_HEADER[@]}" -H "Content-Type: application/json" \
    -d "$RUNTIME_PREVIEW" "http://localhost:$PORT/api/runtime/preview")
RUNTIME_APPLY=$(RUNTIME_REVIEW="$RUNTIME_REVIEW" python3 - "$TMPDIR_SCAN" "$RUNTIME_REPO" <<'PYCODE'
import json, os, sys
print(json.dumps({"dir": sys.argv[1], "repos": [sys.argv[2]], "clients": ["antigravity", "codex"], "confirm": "APPLY", "preview_id": json.loads(os.environ["RUNTIME_REVIEW"])["preview_id"]}))
PYCODE
)
RUNTIME_RESPONSE=$(curl -s --max-time 10 -X POST "${AUTH_HEADER[@]}" -H "Content-Type: application/json" \
    -d "$RUNTIME_APPLY" "http://localhost:$PORT/api/runtime/apply" 2>/dev/null || echo "CURL_FAIL")
RUNTIME_APPLIED="$RUNTIME_RESPONSE"

if RUNTIME_RESPONSE="$RUNTIME_RESPONSE" python3 - "$RUNTIME_REPO" <<'PY'
import json, os, sys
data = json.loads(os.environ["RUNTIME_RESPONSE"])
assert data["success"] is True
assert data["files_applied"] is True and data["receipt_dir"]
repo = sys.argv[1]
codex = open(os.path.join(repo, ".codex", "config.toml"), encoding="utf-8").read()
assert "BEGIN ANISGUARD MANAGED MCP" in codex
assert "ANISGUARD_HELA_STATE_PATH" in codex and "anisguard-hela-state-v2.txt" in codex
assert 'ANISGUARD_HELA_MODE = "read_only"' in codex
assert 'ANISGUARD_HELA_RETENTION_PROFILE = "long_rotation"' in codex
servers = json.load(open(os.path.join(repo, ".agents", "mcp_config.json"), encoding="utf-8"))["mcpServers"]
assert servers["other"]["command"] == "keep"
assert servers["anisguard-memory"]["args"] == ["mcp"]
assert servers["anisguard-memory"]["env"]["ANISGUARD_HELA_STATE_PATH"].endswith("/.agents/anisguard-hela-state-v2.txt")
assert servers["anisguard-memory"]["env"]["ANISGUARD_HELA_MODE"] == "read_only"
assert servers["anisguard-memory"]["env"]["ANISGUARD_HELA_RETENTION_PROFILE"] == "long_rotation"
assert servers["anisguard-memory"]["env"]["GEM_CORE_INDEX_PATH"].endswith("/.agents/anisguard-antigravity-index.bin")
assert 'GEM_CORE_INDEX_PATH = "' in codex and '.agents/anisguard-codex-index.bin"' in codex
PY
then
    ok "POST /api/runtime/apply writes only managed repository adapters"
else
    fail "POST /api/runtime/apply failed to preserve existing client content"
fi

RUNTIME_REVERSE=$(RUNTIME_APPLIED="$RUNTIME_APPLIED" python3 - "$TMPDIR_SCAN" "$RUNTIME_REPO" <<'PYCODE'
import json, os, sys
print(json.dumps({"dir": sys.argv[1], "repos": [sys.argv[2]], "clients": ["antigravity", "codex"], "receipt_dir": json.loads(os.environ["RUNTIME_APPLIED"])["receipt_dir"]}))
PYCODE
)
RUNTIME_UNDO_PREVIEW=$(curl -s --max-time 10 -X POST "${AUTH_HEADER[@]}" -H "Content-Type: application/json" \
    -d "$RUNTIME_REVERSE" "http://localhost:$PORT/api/runtime/reverse-preview")
RUNTIME_REVERSE=$(RUNTIME_REVERSE="$RUNTIME_REVERSE" RUNTIME_UNDO_PREVIEW="$RUNTIME_UNDO_PREVIEW" python3 - <<'PYCODE'
import json, os
request = json.loads(os.environ["RUNTIME_REVERSE"])
request["preview_id"] = json.loads(os.environ["RUNTIME_UNDO_PREVIEW"])["preview_id"]
print(json.dumps(request))
PYCODE
)
RUNTIME_RESPONSE=$(curl -s --max-time 10 -X POST "${AUTH_HEADER[@]}" -H "Content-Type: application/json" \
    -d "$RUNTIME_REVERSE" "http://localhost:$PORT/api/runtime/reverse" 2>/dev/null || echo "CURL_FAIL")

if RUNTIME_RESPONSE="$RUNTIME_RESPONSE" python3 - "$RUNTIME_REPO" <<'PY'
import json, os, sys
data = json.loads(os.environ["RUNTIME_RESPONSE"])
assert data["success"] is True
assert data["reversed"] is True
repo = sys.argv[1]
codex = open(os.path.join(repo, ".codex", "config.toml"), encoding="utf-8").read()
assert "BEGIN ANISGUARD MANAGED MCP" not in codex and "keep-me" in codex
servers = json.load(open(os.path.join(repo, ".agents", "mcp_config.json"), encoding="utf-8"))["mcpServers"]
assert servers == {"other": {"command": "keep"}}
PY
then
    ok "POST /api/runtime/reverse restores receipt-bound prior client files"
else
    fail "POST /api/runtime/reverse did not preserve existing client content"
fi

# Antigravity owner-control hooks: preview -> exact hash-bound apply ->
# preview reverse -> exact restore. Existing user hook names must survive.
printf '%s\n' '{"user-hook":{"enabled":true}}' > "$RUNTIME_REPO/.agents/hooks.json"
HOOK_COMMON=$(python3 - "$TMPDIR_SCAN" "$RUNTIME_REPO" <<'PY'
import json, sys
print(json.dumps({"dir": sys.argv[1], "repos": [sys.argv[2]], "checkpoint_interval": 24}))
PY
)
HOOK_PREVIEW=$(curl -s --max-time 10 -X POST "${AUTH_HEADER[@]}" -H "Content-Type: application/json" \
    -d "$HOOK_COMMON" "http://localhost:$PORT/api/antigravity-hooks/preview" 2>/dev/null || echo "CURL_FAIL")
if HOOK_PREVIEW="$HOOK_PREVIEW" python3 - "$RUNTIME_REPO" <<'PY'
import json, os, sys
data = json.loads(os.environ["HOOK_PREVIEW"])
item = data["results"][0]
assert data["success"] is True and item["action"] == "add_managed_entry"
assert item["preserved_hook_names"] == ["user-hook"]
assert json.load(open(os.path.join(sys.argv[1], ".agents", "hooks.json"), encoding="utf-8")) == {"user-hook": {"enabled": True}}
PY
then
    ok "POST /api/antigravity-hooks/preview is scoped and read-only"
else
    fail "Antigravity hook preview was not read-only or did not preserve inventory"
fi

HOOK_APPLY=$(HOOK_PREVIEW="$HOOK_PREVIEW" python3 - "$TMPDIR_SCAN" "$RUNTIME_REPO" <<'PY'
import json, os, sys
preview = json.loads(os.environ["HOOK_PREVIEW"])["results"][0]
repo = os.path.abspath(sys.argv[2])
print(json.dumps({
    "dir": sys.argv[1], "repos": [repo], "checkpoint_interval": 24,
    "confirm": "APPLY HOOKS",
    "previews": {repo: {"pre_hash": preview["pre_hash"], "post_hash": preview["post_hash"]}},
}))
PY
)
HOOK_RESPONSE=$(curl -s --max-time 15 -X POST "${AUTH_HEADER[@]}" -H "Content-Type: application/json" \
    -d "$HOOK_APPLY" "http://localhost:$PORT/api/antigravity-hooks/apply" 2>/dev/null || echo "CURL_FAIL")
if HOOK_RESPONSE="$HOOK_RESPONSE" python3 - "$RUNTIME_REPO" "$TEST_STATE" <<'PY'
import json, os, sys
data = json.loads(os.environ["HOOK_RESPONSE"])
assert data["success"] is True and data["client_loaded"] == "not_tested_requires_fresh_client"
assert data["results"][0]["applied"] is True
hooks = json.load(open(os.path.join(sys.argv[1], ".agents", "hooks.json"), encoding="utf-8"))
managed = hooks["anisguard-owner-control-v1"]
assert hooks["user-hook"] == {"enabled": True}
assert managed["PreToolUse"][0]["hooks"][0]["timeout"] == 5
assert managed["PostInvocation"][0]["timeout"] == 5
receipt = os.path.join(sys.argv[2], "hook-receipts", data["results"][0]["receipt_id"], "receipt.json")
assert json.load(open(receipt, encoding="utf-8"))["state"] == "applied"
PY
then
    ok "POST /api/antigravity-hooks/apply merges a receipted owner-control hook"
else
    fail "Antigravity hook apply failed or overwrote existing hooks"
fi

HOOK_REVERSE_PREVIEW=$(curl -s --max-time 10 -X POST "${AUTH_HEADER[@]}" -H "Content-Type: application/json" \
    -d "$HOOK_COMMON" "http://localhost:$PORT/api/antigravity-hooks/preview-reverse" 2>/dev/null || echo "CURL_FAIL")
HOOK_REVERSE=$(HOOK_REVERSE_PREVIEW="$HOOK_REVERSE_PREVIEW" python3 - "$TMPDIR_SCAN" "$RUNTIME_REPO" <<'PY'
import json, os, sys
item = json.loads(os.environ["HOOK_REVERSE_PREVIEW"])["results"][0]
repo = os.path.abspath(sys.argv[2])
print(json.dumps({
    "dir": sys.argv[1], "repos": [repo], "checkpoint_interval": 0,
    "confirm": "REVERSE HOOKS", "receipt_ids": {repo: item["receipt_id"]},
}))
PY
)
HOOK_RESPONSE=$(curl -s --max-time 15 -X POST "${AUTH_HEADER[@]}" -H "Content-Type: application/json" \
    -d "$HOOK_REVERSE" "http://localhost:$PORT/api/antigravity-hooks/reverse" 2>/dev/null || echo "CURL_FAIL")
if HOOK_RESPONSE="$HOOK_RESPONSE" python3 - "$RUNTIME_REPO" <<'PY'
import json, os, sys
data = json.loads(os.environ["HOOK_RESPONSE"])
assert data["success"] is True and data["results"][0]["reversed"] is True
hooks = json.load(open(os.path.join(sys.argv[1], ".agents", "hooks.json"), encoding="utf-8"))
assert hooks == {"user-hook": {"enabled": True}}
PY
then
    ok "POST /api/antigravity-hooks/reverse restores exact prior hook content"
else
    fail "Antigravity hook reverse failed to restore prior content"
fi

# Mixed hook selection: the live PowerShell fallback must accept a batch with
# one already-configured repo and one clean repo, and only apply/reverse the
# exact actionable subset.
MIXED_HOOK_ROOT="$TMPDIR_SCAN/mixed-hooks"
CONFIGURED_REPO="$MIXED_HOOK_ROOT/configured"
CLEAN_REPO="$MIXED_HOOK_ROOT/clean"
BLOCKED_REPO="$MIXED_HOOK_ROOT/blocked"
UNTOUCHED_REPO="$MIXED_HOOK_ROOT/untouched"
mkdir -p "$CONFIGURED_REPO/.agents" "$CLEAN_REPO/.agents" "$BLOCKED_REPO/.agents" "$UNTOUCHED_REPO/.agents"
for repo in "$CONFIGURED_REPO" "$CLEAN_REPO" "$BLOCKED_REPO" "$UNTOUCHED_REPO"; do
    printf '%s\n' '{"name":"mixed-hook-fixture"}' > "$repo/package.json"
done
HOOK_ORIGINAL='{"user-hook":{"enabled":true}}'
printf '%s\n' "$HOOK_ORIGINAL" > "$CONFIGURED_REPO/.agents/hooks.json"
printf '%s\n' "$HOOK_ORIGINAL" > "$CLEAN_REPO/.agents/hooks.json"
printf '%s\n' '{broken' > "$BLOCKED_REPO/.agents/hooks.json"
printf '%s\n' "$HOOK_ORIGINAL" > "$UNTOUCHED_REPO/.agents/hooks.json"

hook_post_json() {
    local endpoint="$1" body="$2"
    curl -s --max-time 25 -X POST "${AUTH_HEADER[@]}" -H "Content-Type: application/json" \
        -d "$body" "http://localhost:$PORT$endpoint"
}

apply_hook_fixture() {
    local repo="$1" common preview apply_body result
    common=$(python3 - "$MIXED_HOOK_ROOT" "$repo" <<'PY'
import json,sys
print(json.dumps({"dir":sys.argv[1],"repos":[sys.argv[2]],"checkpoint_interval":0}))
PY
)
    preview=$(hook_post_json "/api/antigravity-hooks/preview" "$common")
    apply_body=$(HOOK_PREVIEW="$preview" HOOK_COMMON="$common" python3 - <<'PY'
import json,os
common=json.loads(os.environ['HOOK_COMMON']);item=json.loads(os.environ['HOOK_PREVIEW'])['results'][0]
common.update(confirm='APPLY HOOKS',previews={item['repo']:{'pre_hash':item['pre_hash'],'post_hash':item['post_hash']}})
print(json.dumps(common))
PY
)
    result=$(hook_post_json "/api/antigravity-hooks/apply" "$apply_body")
    printf '%s' "$result" | python3 -c 'import json,sys;d=json.load(sys.stdin);assert d["success"] and d["results"][0]["applied"]'
}

apply_hook_fixture "$CONFIGURED_REPO"
MIXED_COMMON=$(python3 - "$MIXED_HOOK_ROOT" "$CONFIGURED_REPO" "$CLEAN_REPO" "$BLOCKED_REPO" <<'PY'
import json,sys
print(json.dumps({"dir":sys.argv[1],"repos":sys.argv[2:],"checkpoint_interval":0}))
PY
)
MIXED_PREVIEW=$(hook_post_json "/api/antigravity-hooks/preview" "$MIXED_COMMON")
MIXED_APPLY_BODY=$(MIXED_PREVIEW="$MIXED_PREVIEW" MIXED_COMMON="$MIXED_COMMON" python3 - <<'PY'
import json,os
common=json.loads(os.environ['MIXED_COMMON']);rows=json.loads(os.environ['MIXED_PREVIEW'])['results']
by_repo={row['repo']:row for row in rows}
assert len(rows)==3 and by_repo[common['repos'][0]]['change_required'] is False
assert by_repo[common['repos'][1]]['available'] and by_repo[common['repos'][1]]['change_required'] is True
assert not by_repo[common['repos'][2]]['available']
repo=common['repos'][1];plan=by_repo[repo]
common.update(confirm='APPLY HOOKS',repos=[repo],previews={repo:{'pre_hash':plan['pre_hash'],'post_hash':plan['post_hash']}})
print(json.dumps(common))
PY
)
if MIXED_PREVIEW="$MIXED_PREVIEW" python3 - <<'PY'
import json,os
assert len(json.loads(os.environ['MIXED_PREVIEW'])['results'])==3
PY
then
    ok "Live PowerShell hook preview classified configured, actionable, and refused repositories"
else
    fail "Live PowerShell hook preview did not account for the full mixed selection"
fi
MIXED_APPLY=$(hook_post_json "/api/antigravity-hooks/apply" "$MIXED_APPLY_BODY")
if MIXED_APPLY="$MIXED_APPLY" CONFIGURED_REPO="$CONFIGURED_REPO" BLOCKED_REPO="$BLOCKED_REPO" python3 - <<'PY'
import json,os
from pathlib import Path
data=json.loads(os.environ['MIXED_APPLY'])
assert data['success'] and len(data['results'])==1 and data['results'][0]['applied']
assert json.loads((Path(os.environ['CONFIGURED_REPO'])/'.agents/hooks.json').read_text())['user-hook']['enabled'] is True
assert (Path(os.environ['BLOCKED_REPO'])/'.agents/hooks.json').read_text()=='{broken\n'
PY
then
    ok "Live PowerShell hook apply changed only the actionable repository"
else
    fail "Live PowerShell mixed hook apply changed an unchanged or refused repository"
fi
MIXED_REVERSE_COMMON=$(python3 - "$MIXED_HOOK_ROOT" "$CLEAN_REPO" "$UNTOUCHED_REPO" <<'PY'
import json,sys
print(json.dumps({"dir":sys.argv[1],"repos":sys.argv[2:],"checkpoint_interval":0}))
PY
)
MIXED_REVERSE_PREVIEW=$(hook_post_json "/api/antigravity-hooks/preview-reverse" "$MIXED_REVERSE_COMMON")
MIXED_REVERSE_BODY=$(MIXED_REVERSE_PREVIEW="$MIXED_REVERSE_PREVIEW" MIXED_REVERSE_COMMON="$MIXED_REVERSE_COMMON" python3 - <<'PY'
import json,os
common=json.loads(os.environ['MIXED_REVERSE_COMMON']);rows=json.loads(os.environ['MIXED_REVERSE_PREVIEW'])['results']
by_repo={row['repo']:row for row in rows}
assert len(rows)==2 and by_repo[common['repos'][0]]['change_required'] is True
assert by_repo[common['repos'][1]]['available'] and by_repo[common['repos'][1]]['change_required'] is False
repo=common['repos'][0];common.update(confirm='REVERSE HOOKS',repos=[repo],receipt_ids={repo:by_repo[repo]['receipt_id']})
print(json.dumps(common))
PY
)
MIXED_REVERSE=$(hook_post_json "/api/antigravity-hooks/reverse" "$MIXED_REVERSE_BODY")
if MIXED_REVERSE="$MIXED_REVERSE" CLEAN_REPO="$CLEAN_REPO" UNTOUCHED_REPO="$UNTOUCHED_REPO" HOOK_ORIGINAL="$HOOK_ORIGINAL" python3 - <<'PY'
import json,os
from pathlib import Path
data=json.loads(os.environ['MIXED_REVERSE'])
assert data['success'] and len(data['results'])==1 and data['results'][0]['reversed']
assert (Path(os.environ['CLEAN_REPO'])/'.agents/hooks.json').read_text(encoding='utf-8')==os.environ['HOOK_ORIGINAL']+'\n'
assert (Path(os.environ['UNTOUCHED_REPO'])/'.agents/hooks.json').read_text(encoding='utf-8')==os.environ['HOOK_ORIGINAL']+'\n'
PY
then
    ok "Live PowerShell hook reverse restored only the reversible repository"
else
    fail "Live PowerShell mixed hook reverse changed an unchanged or unselected repository"
fi

# A pure preview reports that no single-file receipt is available without creating state.
UNDO_PREVIEW=$(curl -s --max-time 5 "http://localhost:$PORT/api/undo/preview" 2>/dev/null || echo "CURL_FAIL")
if printf '%s' "$UNDO_PREVIEW" | python3 -c 'import json,sys; d=json.load(sys.stdin); assert d["available"] is False and d["state"] == "no_reversible_receipt"' 2>/dev/null; then
    ok "GET /api/undo/preview reports no receipt without preparing a mutation"
else
    fail "GET /api/undo/preview created or misreported recovery state"
fi
UNDO_CODE=$(curl -s --max-time 5 -o /dev/null -w "%{http_code}" -X POST \
    "${AUTH_HEADER[@]}" -H "Content-Type: application/json" -d '{}' \
    "http://localhost:$PORT/api/undo" 2>/dev/null || echo "000")
if [[ "$UNDO_CODE" == "400" ]]; then
    ok "POST /api/undo refuses recovery without its exact reviewed preview"
else
    fail "POST /api/undo accepted an unreviewed recovery request (HTTP $UNDO_CODE)"
fi

# POST without token must be rejected (403)
POST_CODE=$(curl -s --max-time 5 -o /dev/null -w "%{http_code}" -X POST \
    -H "Content-Type: application/json" \
    -d '{"cb-globalprompt":false}' \
    "http://localhost:$PORT/api/save-config" 2>/dev/null || echo "000")
if [[ "$POST_CODE" == "403" ]]; then
    ok "POST /api/save-config without token is rejected (403)"
else
    fail "POST /api/save-config returned unexpected code: $POST_CODE"
fi

# Authorized partial updates merge with existing state, but Save Choices is
# preference-only and never touches the isolated Antigravity user profile.
mkdir -p "$TEST_STATE"
printf '%s\n' '{"preserved-setting":"keep-me","cb-globalprompt":true}' > "$TEST_STATE/config.json"
SAVE_BODY="$TEST_ROOT/save-config.json"
SAVE_CODE=$(curl -s --max-time 5 -o "$SAVE_BODY" -w "%{http_code}" -X POST \
    "${AUTH_HEADER[@]}" \
    -H "Content-Type: application/json" \
    -d '{"cb-globalprompt":true,"cb-aicredits":false,"cb-jsscraper":true}' \
    "http://localhost:$PORT/api/save-config" 2>/dev/null || echo "000")
if [[ "$SAVE_CODE" == "200" ]] && python3 - "$SAVE_BODY" "$TEST_STATE/config.json" "$TEST_GEMINI_CONFIG" "$TEST_GLOBAL_RULES" <<'PY'
import json, sys
with open(sys.argv[1], encoding="utf-8") as handle:
    response = json.load(handle)
with open(sys.argv[2], encoding="utf-8") as handle:
    config = json.load(handle)
assert config["preserved-setting"] == "keep-me"
assert config["cb-globalprompt"] is True
assert response["side_effects"] == "preference_store_only"
assert response["repository_applied"] is False
assert response["client_profile_applied"] is False
assert response["process_observed"] is False
with open(sys.argv[3], encoding="utf-8") as handle:
    gemini = json.load(handle)
assert gemini["userSettings"]["useAiCredits"] is True
assert gemini["userSettings"]["browserJsExecutionPolicy"] == "BROWSER_JS_EXECUTION_POLICY_UNSPECIFIED"
assert gemini["userSettings"]["preserved"] == "keep"
assert open(sys.argv[4], encoding="utf-8").read() == "# User rules\n"
PY
then
    ok "Authorized config save merges keys without changing Antigravity's user profile"
else
    fail "Authorized config save failed or erased an existing key (HTTP $SAVE_CODE)"
fi

APPLY_BODY="$TEST_ROOT/apply-antigravity.json"
APPLY_CODE=$(curl -s --max-time 5 -o "$APPLY_BODY" -w "%{http_code}" -X POST \
    "${AUTH_HEADER[@]}" -H "Content-Type: application/json" \
    -d '{"confirmation":"APPLY ANTIGRAVITY USER SETTINGS"}' \
    "http://localhost:$PORT/api/apply-antigravity-preferences" 2>/dev/null || echo "000")
if [[ "$APPLY_CODE" == "200" ]] && python3 - "$APPLY_BODY" "$TEST_GEMINI_CONFIG" "$TEST_GLOBAL_RULES" "$TEST_STATE/backups/changelog.json" <<'PY'
import json, sys
response = json.load(open(sys.argv[1], encoding="utf-8"))
gemini = json.load(open(sys.argv[2], encoding="utf-8"))
rules = open(sys.argv[3], encoding="utf-8").read()
receipts = json.load(open(sys.argv[4], encoding="utf-8"))
assert response["success"] is True
assert response["outcome"] == "applied"
assert response["scope"] == "antigravity_user_profile"
assert response["side_effects"] == "client_wide_receipted_apply"
assert response["repository_applied"] is False
assert response["process_observed"] is False
assert response["client_loaded"] == "not_tested_requires_fresh_client"
assert gemini["userSettings"]["useAiCredits"] is False
assert gemini["userSettings"]["browserJsExecutionPolicy"] == "BROWSER_JS_EXECUTION_POLICY_OFF"
assert gemini["userSettings"]["preserved"] == "keep"
assert "<!-- ANISGUARD:GLOBAL-PROMPT-OPT:BEGIN -->" in rules
assert "# User rules" in rules
assert [entry["target_path"] for entry in receipts[-2:]] == [sys.argv[2], sys.argv[3]]
assert all(entry["status"] == "ready" for entry in receipts[-2:])
PY
then
    ok "Explicit Antigravity action applies saved user-profile choices with receipts"
else
    fail "Explicit Antigravity action failed or crossed its declared scope (HTTP $APPLY_CODE)"
fi

FIRST_UNDO_CODE=$(undo_last_reviewed)
SECOND_UNDO_CODE=$(undo_last_reviewed)
if [[ "$FIRST_UNDO_CODE" == "200" && "$SECOND_UNDO_CODE" == "200" ]] && python3 - "$TEST_GEMINI_CONFIG" "$TEST_GLOBAL_RULES" <<'PY'
import json, sys
with open(sys.argv[1], encoding="utf-8") as handle:
    gemini = json.load(handle)
assert gemini["userSettings"]["useAiCredits"] is True
assert gemini["userSettings"]["browserJsExecutionPolicy"] == "BROWSER_JS_EXECUTION_POLICY_UNSPECIFIED"
assert gemini["userSettings"]["preserved"] == "keep"
assert open(sys.argv[2], encoding="utf-8").read() == "# User rules\n"
PY
then
    ok "Two UNDO actions restore both receipted Antigravity user-profile files"
else
    fail "UNDO did not restore both Antigravity user-profile changes"
fi

# The visible optimizer switches must travel with the Optimize action. Exercise
# the real PowerShell endpoint in an isolated profile and verify exact reversal.
CODE_SETTINGS="$TEST_HOME/AppData/Roaming/Code/User/settings.json"
mkdir -p "$(dirname "$CODE_SETTINGS")"
printf '%s\n' '{"preserved.setting":"keep","telemetry.telemetryLevel":"all","files.watcherExclude":{"**/node_modules/**":true,"custom/**":true}}' > "$CODE_SETTINGS"
CODE_SETTINGS_BEFORE=$(sha256sum "$CODE_SETTINGS" | cut -d' ' -f1)
OPTIMIZER_RESULT=$(curl -s --max-time 20 -X POST "${AUTH_HEADER[@]}" -H "Content-Type: application/json" -d '{"enableCompletions":false,"config":{"cb-wsindex":false,"cb-localindex":false,"cb-watchers":false,"cb-symlinks":false,"cb-telemetry":false}}' "http://localhost:$PORT/api/optimize-vscode" 2>/dev/null || echo "CURL_FAIL")
if OPTIMIZER_RESULT="$OPTIMIZER_RESULT" TEST_STATE="$TEST_STATE" python3 - "$CODE_SETTINGS" <<'PY'
import json, os, sys
from pathlib import Path

data = json.loads(os.environ["OPTIMIZER_RESULT"])
settings = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
config = json.loads((Path(os.environ["TEST_STATE"]) / "config.json").read_text(encoding="utf-8"))
assert data["success"] is True
assert settings["preserved.setting"] == "keep"
assert settings["github.copilot.advanced"]["workspaceIndexing"] is True
assert settings["github.copilot.chat.localIndex.enabled"] is True
assert settings["files.watcherExclude"] == {"custom/**": True}
assert settings["search.followSymlinks"] is True
assert "telemetry.telemetryLevel" not in settings
assert settings["github.copilot.editor.enableAutoCompletions"] is False
for key in ("cb-wsindex", "cb-localindex", "cb-watchers", "cb-symlinks", "cb-telemetry"):
    assert config[key] is False
PY
then
    ok "POST /api/optimize-vscode consumes every visible optimizer switch on PowerShell"
else
    printf '%s' "$OPTIMIZER_RESULT" | python3 -m json.tool 2>/dev/null || printf '%s\n' "$OPTIMIZER_RESULT"
    fail "POST /api/optimize-vscode ignored or misapplied a visible optimizer switch"
fi

OPTIMIZER_UNDO=$(undo_last_reviewed)
CODE_SETTINGS_AFTER_UNDO=$(sha256sum "$CODE_SETTINGS" | cut -d' ' -f1)
if [[ "$OPTIMIZER_UNDO" == "200" && "$CODE_SETTINGS_AFTER_UNDO" == "$CODE_SETTINGS_BEFORE" ]]; then
    ok "UNDO restores the exact pre-optimizer VS Code settings"
else
    fail "UNDO did not restore the exact pre-optimizer VS Code settings"
fi

LIVE_CONFIG_AFTER="missing"
if [[ -f "$LIVE_CONFIG" ]]; then
    LIVE_CONFIG_AFTER="$(sha256sum "$LIVE_CONFIG" | cut -d' ' -f1)"
fi
if [[ "$LIVE_CONFIG_AFTER" == "$LIVE_CONFIG_BEFORE" ]]; then
    ok "Integration test did not modify live AnisGuard preferences"
else
    fail "Integration test modified live AnisGuard preferences"
fi

# ── Static asset ──────────────────────────────────────────────────────────────
JS_CODE=$(curl -s --max-time 5 -o /dev/null -w "%{http_code}" "http://localhost:$PORT/app.js" 2>/dev/null || echo "000")
if [[ "$JS_CODE" == "200" ]]; then
    ok "GET /app.js (static asset) serves correctly"
else
    fail "GET /app.js returned HTTP $JS_CODE"
fi

# ── Validation guards: shallow path rejected (400) ────────────────────────────
for ep in "git-init" "force-shield"; do
    GUARD_CODE=$(curl -s --max-time 5 -o /dev/null -w "%{http_code}" -X POST \
        "${AUTH_HEADER[@]}" \
        -H "Content-Type: application/json" \
        -d "{\"dir\":\"/tmp\"}" \
        "http://localhost:$PORT/api/$ep" 2>/dev/null || echo "000")
    if [[ "$GUARD_CODE" == "400" ]]; then
        ok "POST /api/$ep rejects shallow path /tmp (400)"
    else
        fail "POST /api/$ep allowed shallow path /tmp — validation missing (got $GUARD_CODE)"
    fi
done

# ── Manual exclusions require an exact preview and one reversible receipt ────
# Match the other deployment contract tests. A cold PowerShell child may
# take more than five seconds to return its verified transaction receipt.
FORCE_TARGET="$TMPDIR_SCAN/manual/loose-project"
mkdir -p "$FORCE_TARGET"
printf '%s\n' 'user/private/' > "$FORCE_TARGET/.copilotignore"
printf '%s\n' 'user/evidence/' > "$FORCE_TARGET/.aiexclude"
FORCE_PREVIEW_CODE=$(curl -s --max-time 10 -o "$TEST_ROOT/force-preview.json" -w "%{http_code}" -X POST \
    "${AUTH_HEADER[@]}" \
    -H "Content-Type: application/json" \
    -d "{\"dir\":\"$FORCE_TARGET\"}" \
    "http://localhost:$PORT/api/manual-exclusions/preview" 2>/dev/null || echo "000")
FORCE_PREVIEW=$(cat "$TEST_ROOT/force-preview.json" 2>/dev/null || true)
FORCE_PREVIEW_ID=$(python3 -c 'import json,sys; print(json.loads(sys.argv[1])["preview_id"])' "$FORCE_PREVIEW" 2>/dev/null || true)
if [[ "$FORCE_PREVIEW_CODE" == "200" ]] \
    && [[ -n "$FORCE_PREVIEW_ID" ]] \
    && [[ "$(cat "$FORCE_TARGET/.copilotignore")" == "user/private/" ]] \
    && [[ "$(cat "$FORCE_TARGET/.aiexclude")" == "user/evidence/" ]] \
    && python3 -c 'import json,sys; x=json.loads(sys.argv[1]); assert x["operation"]=="manual_exclusions" and len(x["changes"])==2 and x["git_initialization"]=="separate_action_not_included"' "$FORCE_PREVIEW"; then
    ok "POST /api/manual-exclusions/preview shows both files without writing"
else
    fail "Manual exclusion preview wrote files or omitted exact two-file review"
    cat "$TEST_ROOT/force-preview.json" 2>/dev/null || true
    cat "$LOG_FILE"
fi

# The legacy alias must no longer write without a reviewed preview identifier.
FORCE_NO_PREVIEW_CODE=$(curl -s --max-time 5 -o /dev/null -w "%{http_code}" -X POST \
    "${AUTH_HEADER[@]}" \
    -H "Content-Type: application/json" \
    -d "{\"dir\":\"$FORCE_TARGET\"}" \
    "http://localhost:$PORT/api/force-shield" 2>/dev/null || echo "000")
if [[ "$FORCE_NO_PREVIEW_CODE" == "400" ]] \
    && [[ "$(cat "$FORCE_TARGET/.copilotignore")" == "user/private/" ]] \
    && [[ "$(cat "$FORCE_TARGET/.aiexclude")" == "user/evidence/" ]]; then
    ok "POST /api/force-shield refuses unreviewed writes"
else
    fail "Legacy force-shield alias wrote without a reviewed preview"
fi

FORCE_APPLY_CODE=$(curl -s --max-time 15 -o "$TEST_ROOT/force-apply.json" -w "%{http_code}" -X POST \
    "${AUTH_HEADER[@]}" \
    -H "Content-Type: application/json" \
    -d "{\"dir\":\"$FORCE_TARGET\",\"preview_id\":\"$FORCE_PREVIEW_ID\"}" \
    "http://localhost:$PORT/api/manual-exclusions/apply" 2>/dev/null || echo "000")
FORCE_APPLY=$(cat "$TEST_ROOT/force-apply.json" 2>/dev/null || true)
FORCE_RECEIPT=$(python3 -c 'import json,sys; print(json.loads(sys.argv[1])["receipt_dir"])' "$FORCE_APPLY" 2>/dev/null || true)
if [[ "$FORCE_APPLY_CODE" == "200" ]] \
    && grep -q "ANISGUARD:COPILOTIGNORE:BEGIN" "$FORCE_TARGET/.copilotignore" \
    && grep -q "user/private/" "$FORCE_TARGET/.copilotignore" \
    && grep -q "ANISGUARD:AIEXCLUDE:BEGIN" "$FORCE_TARGET/.aiexclude" \
    && grep -q "user/evidence/" "$FORCE_TARGET/.aiexclude" \
    && python3 -c 'import json,sys; x=json.loads(sys.argv[1]); assert x["success"] and x["files_applied"] and x["receipt_dir"]' "$FORCE_APPLY"; then
    ok "POST /api/manual-exclusions/apply merges both blocks into one receipt"
else
    fail "Reviewed manual exclusion apply overwrote owner content or failed (HTTP/curl status $FORCE_APPLY_CODE)"
    cat "$TEST_ROOT/force-apply.json" 2>/dev/null || true
    echo "--- .copilotignore ---"
    cat "$FORCE_TARGET/.copilotignore" 2>/dev/null || true
    echo "--- .aiexclude ---"
    cat "$FORCE_TARGET/.aiexclude" 2>/dev/null || true
    echo "--- Server log ---"
    cat "$LOG_FILE"
fi

FORCE_REVERSE_PREVIEW_CODE=$(curl -s --max-time 10 -o "$TEST_ROOT/force-reverse-preview.json" -w "%{http_code}" -X POST \
    "${AUTH_HEADER[@]}" \
    -H "Content-Type: application/json" \
    -d "{\"dir\":\"$FORCE_TARGET\",\"receipt_dir\":\"$FORCE_RECEIPT\"}" \
    "http://localhost:$PORT/api/manual-exclusions/reverse-preview" 2>/dev/null || echo "000")
FORCE_REVERSE_PREVIEW=$(cat "$TEST_ROOT/force-reverse-preview.json" 2>/dev/null || true)
FORCE_REVERSE_ID=$(python3 -c 'import json,sys; print(json.loads(sys.argv[1])["preview_id"])' "$FORCE_REVERSE_PREVIEW" 2>/dev/null || true)
if [[ "$FORCE_REVERSE_PREVIEW_CODE" == "200" ]] && [[ -n "$FORCE_REVERSE_ID" ]] \
    && python3 -c 'import json,sys; x=json.loads(sys.argv[1]); assert len(x["paths"])==2 and set(p.rsplit("/",1)[-1] for p in x["paths"])=={".copilotignore",".aiexclude"}' "$FORCE_REVERSE_PREVIEW"; then
    ok "Manual exclusion reverse preview is bound to exactly the two managed files"
else
    fail "Manual exclusion reverse preview widened or failed"
fi

FORCE_REVERSE_CODE=$(curl -s --max-time 15 -o "$TEST_ROOT/force-reverse.json" -w "%{http_code}" -X POST \
    "${AUTH_HEADER[@]}" \
    -H "Content-Type: application/json" \
    -d "{\"dir\":\"$FORCE_TARGET\",\"receipt_dir\":\"$FORCE_RECEIPT\",\"preview_id\":\"$FORCE_REVERSE_ID\"}" \
    "http://localhost:$PORT/api/manual-exclusions/reverse" 2>/dev/null || echo "000")
FORCE_REVERSE=$(cat "$TEST_ROOT/force-reverse.json" 2>/dev/null || true)
if [[ "$FORCE_REVERSE_CODE" == "200" ]] \
    && [[ "$(cat "$FORCE_TARGET/.copilotignore")" == "user/private/" ]] \
    && [[ "$(cat "$FORCE_TARGET/.aiexclude")" == "user/evidence/" ]] \
    && python3 -c 'import json,sys; x=json.loads(sys.argv[1]); assert x["success"] and x["reversed"]' "$FORCE_REVERSE"; then
    ok "Manual exclusion reverse restores both exact owner files and retains receipt history"
else
    fail "Manual exclusion reverse did not restore the exact two-file preimage (code $FORCE_REVERSE_CODE)"
    echo "Body: $FORCE_REVERSE"
    cat "$TEST_ROOT/force-reverse.json" 2>/dev/null || true
fi

# ── Security & parity audits ──────────────────────────────────────────────────
METHOD_BYPASS_CODE=$(curl -s -o /dev/null -w "%{http_code}" --max-time 5 "http://localhost:$PORT/api/optimize-vscode" 2>/dev/null || echo "000")
if [[ "$METHOD_BYPASS_CODE" == "405" ]]; then
    ok "GET /api/optimize-vscode is rejected with 405 Method Not Allowed"
else
    fail "GET /api/optimize-vscode returned $METHOD_BYPASS_CODE (expected 405)"
fi

UNAUTH_POST_CODE=$(curl -s -o /dev/null -w "%{http_code}" --max-time 5 -X POST -H "Content-Type: application/json" -d "{}" "http://localhost:$PORT/api/optimize-vscode" 2>/dev/null || echo "000")
if [[ "$UNAUTH_POST_CODE" == "403" ]]; then
    ok "POST /api/optimize-vscode without token is rejected with 403 Forbidden"
else
    fail "POST /api/optimize-vscode without token returned $UNAUTH_POST_CODE (expected 403)"
fi

RECORDS_501_CODE=$(curl -s -o "$TEST_ROOT/records-501.json" -w "%{http_code}" --max-time 5 "http://localhost:$PORT/api/repository-records" 2>/dev/null || echo "000")
if [[ "$RECORDS_501_CODE" == "501" ]] && python3 -c 'import json,sys; x=json.load(open(sys.argv[1])); assert x["supported"] is False and "PowerShell backend" in x["reason"]' "$TEST_ROOT/records-501.json"; then
    ok "GET /api/repository-records discloses PowerShell limitation truthfully with 501"
else
    fail "GET /api/repository-records did not return structured 501 limitation (got $RECORDS_501_CODE)"
fi

ONBOARDING_501_CODE=$(curl -s -o "$TEST_ROOT/onboarding-501.json" -w "%{http_code}" --max-time 5 "http://localhost:$PORT/api/repository-onboarding" 2>/dev/null || echo "000")
if [[ "$ONBOARDING_501_CODE" == "501" ]] && python3 -c 'import json,sys; x=json.load(open(sys.argv[1])); assert x["supported"] is False and "PowerShell backend" in x["reason"]' "$TEST_ROOT/onboarding-501.json"; then
    ok "GET /api/repository-onboarding discloses PowerShell limitation truthfully with 501"
else
    fail "GET /api/repository-onboarding did not return structured 501 limitation (got $ONBOARDING_501_CODE)"
fi

TRAVERSAL_CODE=$(curl -s -o /dev/null -w "%{http_code}" --max-time 5 "http://localhost:$PORT/..%2fserver.ps1" 2>/dev/null || echo "000")
if [[ "$TRAVERSAL_CODE" == "404" ]]; then
    ok "Static file path traversal attempt is safely rejected with 404"
else
    fail "Static file path traversal returned $TRAVERSAL_CODE (expected 404)"
fi

# ── Cleanup ───────────────────────────────────────────────────────────────────
rm -rf "$TMPDIR_SCAN"

echo ""
echo "=========================================="
echo " RESULTS: ${PASS} passed / ${FAIL} failed"
echo "=========================================="
if [[ $FAIL -gt 0 ]]; then
    echo -e "${RED} INTEGRATION FAILURES — do not ship to USB.${NC}"
    exit 1
else
    echo -e "${GREEN} ALL INTEGRATION CHECKS PASS.${NC}"
    exit 0
fi
