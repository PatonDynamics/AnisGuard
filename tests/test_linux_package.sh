#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ARCHIVE="${1:-$ROOT/AnisGuard-Linux.tar.gz}"
TEMP_DIR="$(mktemp -d /tmp/anisguard-linux-package.XXXXXX)"
trap 'rm -rf -- "$TEMP_DIR"' EXIT

tar -xzf "$ARCHIVE" -C "$TEMP_DIR"
PACKAGE="$TEMP_DIR/AnisGuard-Release"

clear_context_files=(
    ".agents/skills/clear-context/SKILL.md"
    ".agents/skills/clear-context/references/finite-context.md"
    ".agents/skills/clear-context/references/save-before-compaction.md"
    ".agents/skills/clear-context/references/UPSTREAM_LICENSE.txt"
    ".agents/skills/clear-context/agents/openai.yaml"
)

required=(
    "${clear_context_files[@]}"
    "Setup-AnisGuard.sh"
    "scripts/linux_install_transaction.py"
    "Workspace-Shield-Pro.sh"
    "Create-Desktop-Shortcuts.sh"
    "Deploy-Shield.sh"
    "Remove-Shield.sh"
    "Enable-AutoShield.sh"
    "gem-core"
    "server.py"
    "anisguard/platform/preference_transaction.py"
    "RELEASE_MANIFEST.json"
    "docs/REPOSITORY_GUIDE.md"
    "docs/RELEASE_MODEL.md"
    "docs/ATTENTION_KIND_STYLE.md"
    "capability_ledger.json"
    "anisguard_contract.py"
    "workflow_contract.json"
    "anisguard/platform/client_context.py"
    "agent_launch_contract.json"
    "agent_launch.py"
    "working_set_contract.json"
    "working_set.py"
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
    "anisguard/platform/antigravity_hooks.py"
    "anisguard/platform/plugin_context.py"
    "plugin_context_contract.json"
    "scripts/local_acceptance.py"
    "scripts/evaluate_anisguard.py"
    "scripts/evaluate_conversation_continuity.py"
    "scripts/audit_codex_session_context.py"
    "scripts/antigravity_hook_guard.py"
    "scripts/antigravity_workflow_guard_v2.py"
    "anisguard/platform/runtime_resolver.py"
    "ui/index.html"
    "ui/app.js"
    "ui/style.css"
    "README.md"
    "RELEASE_README.txt"
    "docs/LINUX_INSTALL_GUIDE.md"
    "docs/ANISGUARD_RELEVANCE_MODEL.md"
    "docs/ANISGUARD_CAPABILITIES.md"
    "docs/ANISGUARD_DOCUMENT_REGISTER.md"
    "conversation_insights.py"
    "liaison.py"
    "anisguard/liaison/liaison_host.py"
    "scripts/liaison_host.py"
    "anisguard/liaison/liaison_adapter.py"
    "scripts/liaison_adapter.py"
    "docs/ANISGUARD_LOCAL_LIAISON_HOST.md"
)

for relative in "${required[@]}"; do
    test -f "$PACKAGE/$relative" || {
        echo "Linux package missing: $relative" >&2
        exit 1
    }
done

WORKING_REPO="$TEMP_DIR/working-repo"
mkdir -p "$WORKING_REPO"
(
cd "$PACKAGE"
PYTHONPATH="$PACKAGE" python3 -S -c 'import sys, agent_launch, conversation_insights, memory_lifecycle, server, working_set; from anisguard.core import global_context, workflow_profiles; from anisguard.platform import antigravity_hooks, guided_journey, plugin_context, relevance_gold; catalogue=plugin_context.adapter_map(); assert catalogue["read_only"] is True and catalogue["schema"] == 3 and {"active_repository","installed_third_party","dormant","preserved_historical","incompatible","unknown"} <= set(catalogue["catalog_states"]); assert antigravity_hooks.MANAGED_HOOK == "anisguard-owner-control-v1"; workflow=workflow_profiles.load_workflow_contract(); assert workflow["depth"]["default_profile"] == "balanced" and [profile["settings"]["hela_process_mode"] for profile in workflow["profiles"]] == ["off","read_only","learn","learn","learn"] and workflow["evidence_gap_planning"]["strategy_version"] == "explicit-gap-v1"; assert agent_launch.load_agent_launch_contract()["default_fork_turns"] == "none"; assert global_context.load_global_context_contract()["default_mode"] == "on_demand"; lifecycle=memory_lifecycle.load_memory_lifecycle_contract(); assert lifecycle["is_memory_tier"] is False and lifecycle["record_contract"]["automatic_transition"] is False; gold=relevance_gold.coverage_report(relevance_gold.load_gold_set()); assert gold["task_count"] == 22 and gold["execution_stage_counts"]["query_decomposition"] == 2 and gold["execution_stage_counts"]["evidence_gap_plan"] == 3 and gold["automatic_personalization_implemented"] is False and gold["capability_claims_allowed"] is False; assert conversation_insights.load_conversation_insight_policy()["source_policy"]["content_parsed"] is False; project_map=guided_journey.build_project_map(sys.argv[1], maximum_entries=10); assert project_map["read_only"] is True and project_map["file_contents_read"] is False; base={"repo_scope":sys.argv[1],"agent_id":"package-audit","task":"Verify the extracted launch contract."}; default=agent_launch.build_launch_preview(base); assert default["manifest"]["fork_turns"] == "none"; all_preview=agent_launch.build_launch_preview({**base,"fork_mode":"all"}); approved=agent_launch.build_launch_preview({**base,"fork_mode":"all","owner_approved_all_context":True,"context_cost_preview_ack":all_preview["manifest"]["manifest_id"]}); assert all_preview["launch_ready"] is False and approved["launch_ready"] is True and approved["manifest"]["owner_approval"]["preview_ack_matches"] is True; request={"goal":{"summary":"Package working state","success_condition":"Exact transaction passes","status":"active"}}; preview=working_set.preview_update(sys.argv[2],request); applied=working_set.apply_preview(sys.argv[2],preview,preview["preview_id"]); assert applied["changed"] is True; inspected=working_set.inspect_working_set(sys.argv[2]); assert inspected["is_memory_tier"] is False and "recovery" not in inspected["editable_request"]; expiry=working_set.preview_expire(sys.argv[2]); expired=working_set.apply_preview(sys.argv[2],expiry,expiry["preview_id"]); proposal=working_set.propose_memory_checkpoint(sys.argv[2]); assert proposal["native_call"]["tool"] == "record_memory_checkpoint" and proposal["repository_state_written"] is False; assert working_set.reverse(sys.argv[2],expired["receipt_id"])["success"] is True; clear=working_set.preview_clear(sys.argv[2]); cleared=working_set.apply_preview(sys.argv[2],clear,clear["preview_id"],clear_confirmation="CLEAR AUXILIARY WORKING SET"); assert working_set.reverse(sys.argv[2],cleared["receipt_id"])["success"] is True' "$PACKAGE" "$WORKING_REPO"
)
grep -q 'id="plugin-context-state-filter"' "$PACKAGE/ui/index.html"
grep -q 'Capability catalogue:' "$PACKAGE/ui/app.js"
grep -q "api/hela-status" "$PACKAGE/server.py"
grep -q 'id="hela-inspection-panel"' "$PACKAGE/ui/index.html"
grep -q 'id="codex-context-panel"' "$PACKAGE/ui/index.html"
grep -q "/api/codex-context-contract" "$PACKAGE/server.py"
grep -q 'preset_thresholds.*\[\]' "$PACKAGE/anisguard/platform/client_context.py"
grep -q "inspect_hela_consolidations" "$PACKAGE/server.py"
grep -q 'id="guided-journey"' "$PACKAGE/ui/index.html"
grep -q 'id="card-project-map"' "$PACKAGE/ui/index.html"
grep -q 'anisguard_active_view' "$PACKAGE/ui/app.js"
grep -q 'id="product-story"' "$PACKAGE/ui/index.html"
grep -q 'id="research-capability-map"' "$PACKAGE/ui/index.html"
grep -q 'https://arxiv.org/abs/2604.16839' "$PACKAGE/ui/index.html"
for path in "$PACKAGE/ui/index.html" "$PACKAGE/ui/app.js" "$PACKAGE/server.py"; do
    if grep -q '/api/arxiv-search' "$path"; then
        echo "Deprecated route remains in Linux package: $path" >&2
        exit 1
    fi
done
for endpoint in "api/client-capabilities" "api/context-health" "api/project-map" "api/client-launch/preview" "api/client-launch/launch"; do
    grep -q "$endpoint" "$PACKAGE/server.py"
done
strings "$PACKAGE/gem-core" | grep -F 'ANISGUARD_HELA_STATE_V2' >/dev/null
strings "$PACKAGE/gem-core" | grep -F 'retrieval path associative' >/dev/null
strings "$PACKAGE/gem-core" | grep -F 'records_query_text' >/dev/null
strings "$PACKAGE/gem-core" | grep -F 'inspect_hela_lifecycle' >/dev/null
strings "$PACKAGE/gem-core" | grep -F 'reviewed_reversible_generated_state' >/dev/null
strings "$PACKAGE/gem-core" | grep -F 'reverse_hela_lifecycle' >/dev/null
strings "$PACKAGE/gem-core" | grep -F 'long_rotation' >/dev/null
strings "$PACKAGE/gem-core" | grep -F 'propose_hela_consolidation' >/dev/null
strings "$PACKAGE/gem-core" | grep -F 'review_hela_consolidation' >/dev/null
strings "$PACKAGE/gem-core" | grep -F 'reverse_hela_consolidation' >/dev/null
strings "$PACKAGE/gem-core" | grep -F 'get_workflow_profile' >/dev/null
strings "$PACKAGE/gem-core" | grep -F 'process_retrieval' >/dev/null
strings "$PACKAGE/gem-core" | grep -F 'learning_reason' >/dev/null
strings "$PACKAGE/gem-core" | grep -F 'checkpoint_interval' >/dev/null
strings "$PACKAGE/gem-core" | grep -F 'outer_envelope_allowance_bytes' >/dev/null
strings "$PACKAGE/gem-core" | grep -F 'max_response_bytes' >/dev/null
strings "$PACKAGE/gem-core" | grep -F 'forensic' >/dev/null
strings "$PACKAGE/gem-core" | grep -F 'agent_launch_manifest' >/dev/null
strings "$PACKAGE/gem-core" | grep -F 'working_set' >/dev/null
strings "$PACKAGE/gem-core" | grep -F 'get_global_context' >/dev/null
strings "$PACKAGE/gem-core" | grep -F 'memory_lifecycle' >/dev/null
EXPECTED_BUILD_PROVENANCE="$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1], encoding="utf-8"))["registry"]["build_provenance"])' "$PACKAGE/capability_ledger.json")"
strings "$PACKAGE/gem-core" | grep -F "$EXPECTED_BUILD_PROVENANCE" >/dev/null
strings "$PACKAGE/gem-core" | grep -F 'conversation_context' >/dev/null
strings "$PACKAGE/gem-core" | grep -F 'current_request' >/dev/null
strings "$PACKAGE/gem-core" | grep -F 'query_decomposition' >/dev/null
strings "$PACKAGE/gem-core" | grep -F 'structural-v1' >/dev/null
strings "$PACKAGE/gem-core" | grep -F 'evidence_gap_plan' >/dev/null
strings "$PACKAGE/gem-core" | grep -F 'explicit-gap-v1' >/dev/null
strings "$PACKAGE/gem-core" | grep -F 'preliminary_query_id' >/dev/null

# The preserved Clear Context skill is public; repository state is excluded.
python3 - "$PACKAGE" "${clear_context_files[@]}" <<'PY'
from pathlib import Path, PurePosixPath
import stat
import sys

package = Path(sys.argv[1])
allowed_files = set(sys.argv[2:])
allowed_directories = {
    str(parent)
    for relative in allowed_files
    for parent in PurePosixPath(relative).parents
    if str(parent) != "."
}
pending = [package / ".agents"]
while pending:
    entry = pending.pop()
    relative = entry.relative_to(package).as_posix()
    mode = entry.lstat().st_mode
    if stat.S_ISREG(mode) and relative in allowed_files:
        continue
    if stat.S_ISDIR(mode) and relative in allowed_directories:
        pending.extend(entry.iterdir())
        continue
    raise SystemExit(f"Linux package contains forbidden .agents artifact: {relative}")
PY

for forbidden in \
    ".vscode" ".codex" "tests" "node_modules" \
    "docs/NEXT_CONVERSATION_HANDOFF.md" "docs/WINDOWS_INSTALL_GUIDE.md" \
    "Setup-AnisGuard.ps1" "gem-core.exe"; do
    test ! -e "$PACKAGE/$forbidden" || {
        echo "Linux package contains forbidden public artifact: $forbidden" >&2
        exit 1
    }
done

FAKE_HOME="$TEMP_DIR/home"
FAKE_DATA="$TEMP_DIR/data"
mkdir -p "$FAKE_HOME/.local/share/applications" "$FAKE_HOME/Desktop" "$FAKE_DATA"

for _ in 1 2; do
    HOME="$FAKE_HOME" XDG_DATA_HOME="$FAKE_DATA" \
        bash "$PACKAGE/Setup-AnisGuard.sh" >/dev/null
done

test -x "$FAKE_DATA/anisguard/Workspace-Shield-Pro.sh"
test -f "$FAKE_HOME/.local/share/applications/anisguard.desktop"
test ! -e "$FAKE_DATA/.anisguard-previous"
if find "$FAKE_DATA" -maxdepth 1 -name ".anisguard-install.*" -print -quit | grep -q .; then
    echo "Linux installer left a staging directory behind." >&2
    exit 1
fi

echo "Linux release package passed: ${#required[@]} required files and idempotent install."
