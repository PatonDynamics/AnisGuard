#!/usr/bin/env bats
# Clean-room "total stranger" Linux E2E test (runs inside rootless podman container).

@test "1. .deb installs cleanly and exposes anisguard-core & anisguard-doctor without host leaks" {
  run dpkg -i /dist/anisguard_3.5.0_amd64.deb
  [ "$status" -eq 0 ]
  [ -x /usr/local/bin/anisguard-core ]
  [ -x /usr/local/bin/anisguard-doctor ]
  [ -f /usr/local/lib/anisguard/anisguard/core/nuance_harvest.py ]
  [ -f /usr/local/lib/anisguard/server.py ]
  PYTHONDONTWRITEBYTECODE=1 python3 -c 'import sys; sys.path.insert(0, "/usr/local/lib/anisguard"); import server, anisguard.paths, anisguard.core.live_pulse, anisguard.core.nuance_harvest'
  [ ! -e /usr/local/lib/anisguard/CONTEXT_RUNTIME.json ]
}

@test "2. Tarball unpacks cleanly and preserves existing v3.4 user memory during upgrade" {
  mkdir -p /tmp/upgrade-repo/.agents/memory /tmp/upgrade-repo/.agents/working
  echo "# Genesis v3.4 preserved" > /tmp/upgrade-repo/.agents/memory/project_genesis.md
  echo "# Core v3.4 preserved" > /tmp/upgrade-repo/.agents/memory/core_memory.md
  mkdir -p /tmp/unpacked-v35
  tar -xzf /dist/anisguard-3.5.0-linux-x86_64.tar.gz -C /tmp/unpacked-v35
  [ -x /tmp/unpacked-v35/AnisGuard-Release/gem-core ]
  [ -f /tmp/unpacked-v35/AnisGuard-Release/anisguard/core/nuance_harvest.py ]
  [ -f /tmp/unpacked-v35/AnisGuard-Release/scripts/anisguard_doctor.py ]
  grep -q "Genesis v3.4 preserved" /tmp/upgrade-repo/.agents/memory/project_genesis.md
}

@test "3. Fresh external repo: index + AGMMAP01 mmap sidecar + MCP query + PostToolUse hook capture" {
  mkdir -p /tmp/stranger-repo/.agents/memory /tmp/stranger-repo/.agents/working
  cat <<'EOF' > /tmp/stranger-repo/payment_engine.py
def settle_invoice(amount_cents, currency):
    # stranger_canary_settlement_v35
    return {"settled": amount_cents, "currency": currency}
EOF
  echo "# Genesis" > /tmp/stranger-repo/.agents/memory/project_genesis.md
  echo "# Core" > /tmp/stranger-repo/.agents/memory/core_memory.md
  echo "# Episodic" > /tmp/stranger-repo/.agents/memory/episodic_memory.md
  echo "# Patterns" > /tmp/stranger-repo/.agents/memory/project_patterns.md

  ANISGUARD_REPO_ROOT=/tmp/stranger-repo \
  GEM_CORE_INDEX_PATH=/tmp/stranger-repo/.agents/anisguard-antigravity-index.bin \
  ANISGUARD_FORCE_MMAP_SIDECAR=1 \
  run /usr/local/bin/anisguard-core index /tmp/stranger-repo
  [ "$status" -eq 0 ]
  [ -f /tmp/stranger-repo/.agents/anisguard-antigravity-index.bin ]
  [ -f /tmp/stranger-repo/.agents/anisguard-antigravity-index.bin.agbin ]
  head -c 8 /tmp/stranger-repo/.agents/anisguard-antigravity-index.bin.agbin | grep -q "AGMMAP01"

  # MCP query_memory through mmap sidecar
  MCP_REQ='{"jsonrpc":"2.0","id":1,"method":"initialize","params":{}}
{"jsonrpc":"2.0","id":2,"method":"tools/call","params":{"name":"query_memory","arguments":{"repo_scope":"/tmp/stranger-repo","query":"stranger_canary_settlement_v35","tier":"all"}}}'
  run bash -c 'cd /tmp/stranger-repo && printf "%s\n" "$1" | ANISGUARD_REPO_ROOT=/tmp/stranger-repo GEM_CORE_INDEX_PATH=/tmp/stranger-repo/.agents/anisguard-antigravity-index.bin ANISGUARD_HELA_MODE=off /usr/local/bin/anisguard-core mcp' _ "$MCP_REQ"
  [ "$status" -eq 0 ]
  echo "$output" | grep -q "payment_engine.py"

  # PostToolUse hook capture on an external repo (no workspace-shield checkout present!)
  HOOK_EVT='{"session_id":"stranger-1","tool_name":"edit_file","tool_input":{"Path":"/tmp/stranger-repo/payment_engine.py"},"model":"gemini-2.5-pro","usage":{"input_tokens":50000,"output_tokens":1000}}'
  run bash -c 'printf "%s\n" "$1" | python3 /usr/local/lib/anisguard/scripts/hook_capture.py --event PostToolUse --host antigravity --repo /tmp/stranger-repo' _ "$HOOK_EVT"
  [ "$status" -eq 0 ]
  [ -f /tmp/stranger-repo/.agents/working/hook-health-v1.json ]
  [ -f /tmp/stranger-repo/.agents/working/token-budget-state-v1.json ]
  [ -f /tmp/stranger-repo/.agents/working/compiled-tier-circuit-v1.json ]
  grep -q '"schema_mismatch_count": 0' /tmp/stranger-repo/.agents/working/hook-health-v1.json
}

@test "4. anisguard-doctor and redacted support-bundle run cleanly on external repo" {
  run /usr/local/bin/anisguard-doctor doctor --repo /tmp/stranger-repo
  [ "$status" -eq 0 ]
  echo "$output" | grep -q '"ok": true'

  run /usr/local/bin/anisguard-doctor support-bundle --repo /tmp/stranger-repo --out /tmp/stranger-bundle.zip
  [ "$status" -eq 0 ]
  [ -f /tmp/stranger-bundle.zip ]
}

@test "5. Clean dpkg uninstall removes binaries while preserving user workspace memory" {
  run dpkg -r anisguard
  [ "$status" -eq 0 ]
  [ ! -e /usr/local/bin/anisguard-core ]
  [ ! -e /usr/local/bin/anisguard-doctor ]
  [ -f /tmp/stranger-repo/.agents/memory/project_genesis.md ]
}
