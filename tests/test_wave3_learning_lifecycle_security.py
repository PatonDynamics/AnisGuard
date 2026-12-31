"""Wave 3 regression tests: learning integrity, lifecycle/compaction isolation, trust boundaries, and truthful diagnostics."""

from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import unified_learning  # noqa: E402
import working_set  # noqa: E402
from anisguard.core import (  # noqa: E402
    adaptive_lod,
    elastic_budget,
    hela_graph,
    live_pulse,
    repository_library,
    secret_guard,
    token_budget,
    turn_router,
)
from anisguard.platform import hook_harnesses  # noqa: E402
from scripts import hook_capture, ordinary_chat_context  # noqa: E402

GEM_CORE = ROOT / "gem-core"


def _load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# --- AG-05: Learning Integrity, Isolation, Reversibility, Concurrency ---


def test_ag05_turn_router_ignores_dirty_git_and_isolates_sessions_and_caps_rate(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.delenv("ANISGUARD_OBSERVER_MODE", raising=False)
    monkeypatch.delenv("ANISGUARD_CONNECTED_SCOPE_READ_ONLY", raising=False)
    repo = tmp_path / "repo"
    (repo / ".agents" / "working").mkdir(parents=True)
    (repo / "dirty_unrelated.py").write_text("x = 1\n", encoding="utf-8")
    (repo / "sess_a.py").write_text("a = 1\n", encoding="utf-8")
    (repo / "sess_b.py").write_text("b = 1\n", encoding="utf-8")

    # Initialize git and leave dirty_unrelated.py modified in working tree
    subprocess.run(["git", "init"], cwd=repo, check=True, capture_output=True)
    subprocess.run(
        ["git", "config", "user.email", "test@example.com"],
        cwd=repo,
        check=True,
        capture_output=True,
    )
    subprocess.run(
        ["git", "config", "user.name", "Test"],
        cwd=repo,
        check=True,
        capture_output=True,
    )
    subprocess.run(["git", "add", "."], cwd=repo, check=True, capture_output=True)
    subprocess.run(
        ["git", "commit", "-m", "init"], cwd=repo, check=True, capture_output=True
    )
    (repo / "dirty_unrelated.py").write_text("x = 2\n", encoding="utf-8")

    now_epoch = time.time()
    obs_path = repo / ".agents" / "working" / "hook-observations-v1.jsonl"
    obs_path.write_text(
        "\n".join(
            [
                json.dumps(
                    {
                        "ts_epoch": now_epoch,
                        "session_id": "sess-A",
                        "is_edit": False,
                        "paths": ["sess_a.py"],
                    }
                ),
                json.dumps(
                    {
                        "ts_epoch": now_epoch,
                        "session_id": "sess-B",
                        "is_edit": True,
                        "paths": ["sess_b.py"],
                    }
                ),
            ]
        )
        + "\n",
        encoding="utf-8",
    )

    used_a, edited_a = turn_router._collect_observed_used_paths(
        repo, [], session_id="sess-A"
    )
    assert "dirty_unrelated.py" not in used_a
    assert "sess_b.py" not in used_a
    assert "sess_a.py" in used_a
    assert edited_a is False

    used_b, edited_b = turn_router._collect_observed_used_paths(
        repo, [], session_id="sess-B"
    )
    assert "sess_b.py" in used_b
    assert "sess_a.py" not in used_b
    assert edited_b is True

    # Rate-cap bypass closed: passing query_sha256 suppresses duplicate read updates
    qsha = "abcd1234ef567890"
    r1 = unified_learning.record_implicit_retrieval_feedback(
        repo,
        retrieved_paths=["sess_a.py", "sess_b.py"],
        used_paths=["sess_a.py"],
        query_sha256=qsha,
        is_edit=False,
    )
    assert r1.get("status") == "recorded"
    r2 = unified_learning.record_implicit_retrieval_feedback(
        repo,
        retrieved_paths=["sess_a.py", "sess_b.py"],
        used_paths=["sess_a.py"],
        query_sha256=qsha,
        is_edit=False,
    )
    assert r2.get("status") == "duplicate_query_skipped"
    assert r2.get("reason") == "already_updated_for_query"


def test_ag05_hela_edit_isolation_eval_origin_and_suffix_replay_reversal(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.delenv("ANISGUARD_OBSERVER_MODE", raising=False)
    monkeypatch.delenv("ANISGUARD_CONNECTED_SCOPE_READ_ONLY", raising=False)
    global_root = tmp_path / "global_mem"
    monkeypatch.setenv("ANISGUARD_GLOBAL_MEMORY_ROOT", str(global_root))

    repo = tmp_path / "repo"
    (repo / ".agents" / "working").mkdir(parents=True)
    now_epoch = time.time()
    obs_path = repo / ".agents" / "working" / "hook-observations-v1.jsonl"
    obs_path.write_text(
        json.dumps(
            {
                "ts_epoch": now_epoch,
                "session_id": "sess-other",
                "is_edit": True,
                "paths": ["other_file.py"],
            }
        )
        + "\n",
        encoding="utf-8",
    )
    # Session isolation: sess-mine must NOT pair with sess-other's recent edits
    reinforced = hook_capture._reinforce_recent_hela_edits(
        repo, ["my_file.py"], session_id="sess-mine"
    )
    assert reinforced == 0
    hela_path = repo / ".agents" / "memory" / "hela_state.dat"
    assert (
        not hela_path.exists() or len(hela_graph.parse_hela_state(hela_path).edges) == 0
    )

    # Eval/shadow origin must NEVER mutate global PDGD prior
    res_eval = unified_learning.record_pdgd_outcome(
        repo,
        winner_features=[[0.9, 0.2, 0.2, 0.1, 0.1, 0.8, 0.1, 0.0]],
        loser_features=[[0.2, 0.9, 0.2, 0.1, 0.1, 0.8, 0.1, 0.0]],
        winner_paths=["a.py"],
        loser_paths=["b.py"],
        origin="eval",
    )
    assert res_eval["status"] == "recorded"
    assert res_eval["origin"] == "eval"
    assert res_eval["global_prior"].get("reason") == "non_operational_origin:eval"
    assert not (global_root / "global-pdgd-prior-v1.json").exists()

    # Mid-history reversal (A -> B -> C, reverse B) preserves C's delta
    repo2 = tmp_path / "repo2"
    (repo2 / ".agents" / "working").mkdir(parents=True)
    for fname in ("a.py", "b.py", "c.py", "d.py", "e.py", "f.py"):
        (repo2 / fname).write_text("# test\n", encoding="utf-8")
    ev_a = unified_learning.record_pdgd_outcome(
        repo2,
        winner_features=[[0.9, 0.1, 0.1, 0.1, 0.1, 0.5, 0.1, 0.0]],
        loser_features=[[0.1, 0.9, 0.1, 0.1, 0.1, 0.5, 0.1, 0.0]],
        winner_paths=["a.py"],
        loser_paths=["b.py"],
    )
    ev_b = unified_learning.record_pdgd_outcome(
        repo2,
        winner_features=[[0.1, 0.1, 0.9, 0.1, 0.1, 0.5, 0.1, 0.0]],
        loser_features=[[0.1, 0.1, 0.1, 0.9, 0.1, 0.5, 0.1, 0.0]],
        winner_paths=["c.py"],
        loser_paths=["d.py"],
    )
    ev_c = unified_learning.record_pdgd_outcome(
        repo2,
        winner_features=[[0.1, 0.1, 0.1, 0.1, 0.9, 0.5, 0.1, 0.0]],
        loser_features=[[0.1, 0.1, 0.1, 0.1, 0.1, 0.5, 0.9, 0.0]],
        winner_paths=["e.py"],
        loser_paths=["f.py"],
    )
    w_after_a = ev_a["pdgd_after"]
    w_after_b = ev_b["pdgd_after"]
    w_after_c = ev_c["pdgd_after"]
    delta_c_dim4 = w_after_c[4] - w_after_b[4]
    assert delta_c_dim4 > 0

    rev = unified_learning.reverse_feedback(repo2, ev_b["event_id"])
    assert rev["status"] == "reversed"
    assert rev["replayed_suffix_events"] == 1
    state_after = unified_learning.load_state(repo2)
    # Dimension 4 must still reflect C's positive delta on top of A (not reverted to pre-B)
    assert state_after["pdgd_weights"][4] > w_after_a[4]
    assert "e.py" in state_after["path_boosts"]
    assert "c.py" not in state_after["path_boosts"]

    # Observer mode refuses mutations
    monkeypatch.setenv("ANISGUARD_OBSERVER_MODE", "1")
    blocked = unified_learning.record_feedback(
        repo2, paths=["x.py"], outcome="helpful", reason="blocked"
    )
    assert blocked.get("status") == "skipped"
    assert blocked.get("reason") == "read_only_or_disabled"


# --- AG-06: Strict Byte Cap & Delivered Snapshot Accounting ---


def test_ag06_trim_strict_byte_cap_and_refitted_snapshot_hashes(tmp_path: Path) -> None:
    # Reproduce the exact fence-opening boundary that previously returned 515 > 512 bytes
    body = ("a" * 505) + "\n```python\nprint('hi')\n```"
    trimmed = adaptive_lod._trim_at_line_boundary(body, 512)
    assert len(trimmed.encode("utf-8")) <= 512

    # Stress across tight caps with multibyte UTF-8 + code fences
    md = "# Header\n```python\n" + ("é" * 40 + "\n") * 20 + "```\n"
    for cap in (16, 32, 64, 128, 256, 512):
        out = adaptive_lod._trim_at_line_boundary(md, cap)
        assert len(out.encode("utf-8")) <= cap

    # Snapshot builder detects when _combine_lod_and_native clamped the LOD packet
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "src_mod.py").write_text("def hello():\n    return 1\n", encoding="utf-8")
    fake_lod = SimpleNamespace(
        packet="## Full LOD Packet\n" + ("line\n" * 40),
        static_sha256="aaa111",
        timeline_sha256="bbb222",
        delta_sha256="ccc333",
        episode_sigs=("ep1",),
    )
    clamped_snap = ordinary_chat_context._build_delivered_lod_snapshot(
        repo,
        fake_lod,
        "## Full LOD Packet\nline",
        "### Evidence: `src_mod.py` (line 1)\ndef hello():",
        None,
        4096,
        0,
    )
    assert clamped_snap["lod_clamped"] is True
    assert clamped_snap["static_sha256"].startswith("clamped:")
    assert "src_mod.py" in clamped_snap["delivered_file_hashes"]


# --- AG-07: Per-Session Compaction Isolation, Truthful PreCompact & Prototype B Wiring ---


def test_ag07_session_isolated_epochs_lod_reset_truthful_failure_and_budget_isolation(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.delenv("ANISGUARD_OBSERVER_MODE", raising=False)
    monkeypatch.delenv("ANISGUARD_CONNECTED_SCOPE_READ_ONLY", raising=False)
    repo = tmp_path / "repo"
    act_dir = repo / ".agents" / "working" / "ordinary-activity"
    act_dir.mkdir(parents=True)

    # Seed ordinary-lod-state-v1.json with two sessions
    lod_state_path = act_dir / "ordinary-lod-state-v1.json"
    lod_state_path.write_text(
        json.dumps(
            {
                "sess-A": {"static_sha256": "sA", "cache_epoch": 0},
                "sess-B": {"static_sha256": "sB", "cache_epoch": 0},
            }
        ),
        encoding="utf-8",
    )

    # Record a 1M token window on sess-A only
    token_budget.evaluate_and_record_token_budget(
        repo,
        session_id="sess-A",
        event_name="PostToolUse",
        payload={"model_context_window": 1_000_000, "total_tokens": 50_000},
    )
    # sess-B must NOT inherit sess-A's 1M window
    tb_b = token_budget.summarize_token_budget(repo, session_id="sess-B")
    assert tb_b["active"] is False
    assert tb_b["window_tokens"] == token_budget.DEFAULT_MODEL_WINDOW

    # Crossing 80% on PostToolUse must NOT prematurely bump cache_epoch before host PreCompact
    hook_capture._update_post_tool_budget(
        repo,
        {"model_context_window": 1_000_000, "total_tokens": 850_000},
        session_id="sess-A",
        host="codex",
    )
    assert token_budget.read_cache_epoch(repo, session_id="sess-A")["epoch"] == 0

    # Real host PreCompact bumps ONLY sess-A's epoch and clears ONLY sess-A from ordinary-lod-state-v1.json
    hook_capture.handle_precompact_or_stop(
        repo,
        {
            "session_id": "sess-A",
            "model_context_window": 1_000_000,
            "total_tokens": 850_000,
        },
        event_name="PreCompact",
        host="codex",
    )
    assert token_budget.read_cache_epoch(repo, session_id="sess-A")["epoch"] == 1
    assert token_budget.read_cache_epoch(repo, session_id="sess-B")["epoch"] == 0
    lod_after = json.loads(lod_state_path.read_text(encoding="utf-8"))
    assert "sess-A" not in lod_after
    assert "sess-B" in lod_after

    # Post-compaction Turn 1 resets sess-A utilization cleanly and enables Prototype B burst check
    reset = token_budget.reset_post_compaction_session_budget(
        repo, session_id="sess-A", cache_epoch=1
    )
    assert reset["reset"] is True
    assert reset["ratio"] == 0.0
    assert reset["compact_flushed"] is False

    # Canonical gear alignment in elastic_budget (trivial short bug_investigation guarded)
    assert elastic_budget._is_high_scope_prompt("short", "architecture_design") is True
    assert elastic_budget._is_high_scope_prompt("short", "bug_investigation") is False
    assert (
        elastic_budget._is_high_scope_prompt(
            "Investigate compaction race across token_budget.py, hook_capture.py, and adaptive_lod.py",
            "bug_investigation",
        )
        is True
    )
    assert elastic_budget._is_high_scope_prompt("short", "surgical_fix") is False

    # Truthful failure message when snapshot write fails
    def _boom(*_a, **_kw):
        raise OSError("disk full")

    monkeypatch.setattr(hook_capture, "_atomic_write_text", _boom)
    out = hook_capture.handle_precompact_or_stop(
        repo,
        {"session_id": "sess-A"},
        event_name="PreCompact",
        host="codex",
    )
    msg = out.get("systemMessage", "")
    assert "write failed" in msg.lower()
    assert "snapshot saved" not in msg.lower()


def test_ag07_stale_file_markers_wired_and_traversal_rejected(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    target = repo / "app.py"
    target.write_text("v = 1\n", encoding="utf-8")
    outside = tmp_path / "outside.txt"
    outside.write_text("secret\n", encoding="utf-8")

    hashes = ordinary_chat_context._extract_delivered_file_hashes(
        repo, "### Evidence: `app.py` (line 1)\nv = 1"
    )
    assert "app.py" in hashes
    assert elastic_budget.detect_stale_delivered_files(repo, hashes) == []

    # Modify file -> stale detected; traversal path also flagged stale without reading outside
    target.write_text("v = 2\n", encoding="utf-8")
    stale = elastic_budget.detect_stale_delivered_files(
        repo, {**hashes, "../outside.txt": "deadbeef"}
    )
    assert "app.py" in stale
    assert "../outside.txt" in stale

    out = ordinary_chat_context._append_elastic_stale_markers(
        "## Existing Delta",
        {"mode": "on", "stale_files": ["app.py"]},
        is_turn1=False,
    )
    assert "[stale]" in out and "app.py" in out


# --- AG-09: Secret Coverage, Unsay Gate, Native Read-Only & Plugin Boundaries ---


def test_ag09_secret_guard_json_keys_and_code_exclusions() -> None:
    # JSON quoted password MUST be redacted
    red_json, hits_json = secret_guard.redact_secrets(
        '{"password": "supersecretvalue123"}'
    )
    assert "supersecretvalue123" not in red_json
    assert "generic_secret_assignment" in hits_json
    assert json.loads(red_json) == {"password": "[REDACTED]"}

    # Python code expressions must NOT false-positive
    code_1 = "password = cfg.get_val"
    cleaned_1, hits_1 = secret_guard.redact_secrets(code_1)
    assert cleaned_1 == code_1 and hits_1 == []

    code_2 = 'password = os.environ.get("DB_PW")'
    cleaned_2, hits_2 = secret_guard.redact_secrets(code_2)
    assert cleaned_2 == code_2 and hits_2 == []


def test_ag09_working_set_blocks_secret_before_pending_receipt(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    (repo / ".agents" / "memory").mkdir(parents=True)
    (repo / ".agents" / "memory" / "episodic_memory.md").write_text(
        "# Episodic Memory\n", encoding="utf-8"
    )
    fake_tok = "ghp_" + "A" * 36
    args = {
        "repo_scope": str(repo),
        "kind": "fix",
        "summary": "Updated token flow",
        "evidence": f"used {fake_tok}",
        "next_step": "verify",
        "confidence": "verified",
    }
    with pytest.raises(working_set.WorkingSetError, match="secret"):
        working_set.execute_checkpoint_transaction(
            repo,
            args,
            proposal_id="prop-secret-1",
            acknowledgement="prop-secret-1",
            source={"kind": "test"},
            reviewer="test",
            validate_source=lambda: None,
        )
    receipts_dir = repo / ".agents" / "working" / "receipts"
    if receipts_dir.exists():
        for f in receipts_dir.rglob("*"):
            if f.is_file():
                assert fake_tok not in f.read_text(encoding="utf-8", errors="replace")


@pytest.mark.skipif(not GEM_CORE.is_file(), reason="gem-core binary not built")
def test_ag09_native_blocks_secret_in_tool_trace_and_readonly_materialize_mmap(
    tmp_path: Path,
) -> None:
    repo = tmp_path / "repo"
    (repo / ".agents" / "memory").mkdir(parents=True)
    (repo / ".agents" / "memory" / "episodic_memory.md").write_text(
        "# Episodic Memory\n", encoding="utf-8"
    )
    fake_tok = "ghp_" + "B" * 36
    req = (
        json.dumps(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {
                    "name": "record_memory_checkpoint",
                    "arguments": {
                        "repo_scope": str(repo),
                        "kind": "fix",
                        "summary": "Safe summary text",
                        "evidence": "Safe evidence text",
                        "confidence": "verified",
                        "tool_trace": f"ran curl with {fake_tok}",
                    },
                },
            }
        )
        + "\n"
    )
    env = {**os.environ, "ANISGUARD_REPO_ROOT": str(repo)}
    env.pop("ANISGUARD_OBSERVER_MODE", None)
    env.pop("ANISGUARD_CONNECTED_SCOPE_READ_ONLY", None)
    proc = subprocess.run(
        [str(GEM_CORE), "mcp"],
        input=req,
        text=True,
        capture_output=True,
        env=env,
        timeout=15,
        check=False,
    )
    assert "credential or secret" in proc.stdout.lower()
    assert fake_tok not in (
        repo / ".agents" / "memory" / "episodic_memory.md"
    ).read_text(encoding="utf-8")

    # materialize-mmap must refuse under ANISGUARD_OBSERVER_MODE=1
    ro_env = {**env, "ANISGUARD_OBSERVER_MODE": "1"}
    ro_proc = subprocess.run(
        [str(GEM_CORE), "materialize-mmap", str(repo / "index.bin")],
        text=True,
        capture_output=True,
        env=ro_env,
        timeout=10,
        check=False,
    )
    assert ro_proc.returncode != 0
    assert "refuses persistence" in ro_proc.stderr.lower()


def test_ag09_unsay_regex_markdown_retraction_and_sync(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.delenv("ANISGUARD_OBSERVER_MODE", raising=False)
    monkeypatch.delenv("ANISGUARD_CONNECTED_SCOPE_READ_ONLY", raising=False)
    # Regex catches 'retracted: ...' without false-positiving on 'never rolled back'
    assert (
        repository_library._RETRACT_PHRASE_RE.search("retracted: bad patch") is not None
    )
    assert (
        repository_library._RETRACT_PHRASE_RE.search("Never rolled back in prod")
        is None
    )
    assert (
        repository_library._RETRACT_PHRASE_RE.search("This was not rolled back") is None
    )

    repo = tmp_path / "repo"
    (repo / ".agents" / "memory").mkdir(parents=True)
    (repo / "mod.py").write_text(
        "def fix_handler():\n    return True\n", encoding="utf-8"
    )
    (repo / ".agents" / "memory" / "project_patterns.md").write_text(
        "# Project Patterns\n\n"
        "### Fix Auth Handler\n"
        "- Problem: auth timeout on retry\n"
        "- Fix: Implemented `fix_handler` in mod.py with bounded retry.\n"
        "- Anchor: mod.py\n"
        "- Verify: pytest tests/test_mod.py\n",
        encoding="utf-8",
    )
    # Build minimal library DB via official preview/apply path, then sync playbooks
    (repo / "pyproject.toml").write_text(
        '[project]\nname = "demo-repo"\n', encoding="utf-8"
    )
    preview = repository_library.preview_build(str(repo))
    build = repository_library.apply_build(str(repo), preview, preview["preview_id"])
    assert build["status"] == "applied"
    sync = repository_library.sync_markdown_playbooks_to_sqlite(str(repo))
    assert sync["status"] == "ok"
    assert sync["synced"] == 1

    # Retract the playbook in SQLite -> Markdown copy MUST also be suppressed!
    retracted_before = repository_library.list_retracted_playbook_titles(str(repo))
    assert retracted_before == set()
    rows = repository_library.query_verified_playbooks(str(repo), "auth timeout retry")
    playbooks = rows.get("playbooks") or []
    assert len(playbooks) == 1
    repository_library.retract_verified_playbook(
        str(repo), playbooks[0]["playbook_id"], reason="manual_test_retract"
    )
    assert "fix auth handler" in repository_library.list_retracted_playbook_titles(
        str(repo)
    )
    md_out = adaptive_lod.query_playbooks_for_prompt(
        repo, "auth timeout retry fix_handler"
    )
    assert "Fix Auth Handler" not in md_out


def test_ag09_plugin_installer_and_mcp_app_boundaries(
    tmp_path: Path, monkeypatch
) -> None:
    install_plugin = _load_module(
        "ag_install_plugin",
        ROOT / "plugins" / "anisguard-antigravity" / "install_plugin.py",
    )
    mcp_app = _load_module(
        "ag_mcp_app",
        ROOT / "plugins" / "anisguard-antigravity" / "mcp_app_server.py",
    )

    target = tmp_path / "plugin_dest"
    preview = install_plugin.preview_install(target)
    assert len(preview["preview_sha256"]) == 64

    # Observer mode blocks apply_install
    monkeypatch.setenv("ANISGUARD_OBSERVER_MODE", "1")
    with pytest.raises(RuntimeError, match="OBSERVER"):
        install_plugin.apply_install(target)
    monkeypatch.delenv("ANISGUARD_OBSERVER_MODE", raising=False)

    # Symlink target rejected
    sym = tmp_path / "sym_target"
    sym.symlink_to(tmp_path)
    with pytest.raises(ValueError, match="symlink"):
        install_plugin.apply_install(sym)

    # Preview hash mismatch rejected without modifying existing target
    target.mkdir()
    (target / "marker.txt").write_text("keep", encoding="utf-8")
    with pytest.raises(ValueError, match="preview_sha256"):
        install_plugin.apply_install(target, expected_preview_sha256="0" * 64)
    assert (target / "marker.txt").read_text(encoding="utf-8") == "keep"

    # mcp_app _resolve_repo refuses arbitrary non-repo dirs and symlinks
    non_repo = tmp_path / "plain_dir"
    non_repo.mkdir()
    resolved = mcp_app._resolve_repo(str(non_repo))
    assert resolved != non_repo.resolve()
    resolved_sym = mcp_app._resolve_repo(str(sym))
    assert resolved_sym != sym.resolve()


# --- AG-10: Truthful Statusline & Harness Maturity ---


def test_ag10_statusline_states_length_cap_and_harness_maturity(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.delenv("ANISGUARD_DISABLED", raising=False)

    # Empty folder without .agents -> UNKNOWN (never OK!)
    empty_repo = tmp_path / "empty_repo"
    empty_repo.mkdir()
    st_unknown = live_pulse.collect_statusline(empty_repo)
    assert st_unknown["health"] == "UNKNOWN"

    # Disabled -> OFF
    monkeypatch.setenv("ANISGUARD_DISABLED", "1")
    assert live_pulse.collect_statusline(empty_repo)["health"] == "OFF"
    monkeypatch.delenv("ANISGUARD_DISABLED", raising=False)

    # Stale (>7d old) -> STALE
    stale_repo = tmp_path / "stale_repo"
    (stale_repo / ".agents" / "working").mkdir(parents=True)
    old_ts = (datetime.now(timezone.utc) - timedelta(days=10)).strftime(
        "%Y-%m-%dT%H:%M:%SZ"
    )
    (stale_repo / ".agents" / "working" / "hook-health-v1.json").write_text(
        json.dumps(
            {"total_events": 3, "schema_mismatch_count": 0, "updated_at": old_ts}
        ),
        encoding="utf-8",
    )
    assert live_pulse.collect_statusline(stale_repo)["health"] == "STALE"

    # Active fresh telemetry -> OK, and format_statusline strictly <= 96 chars
    now_ts = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    (stale_repo / ".agents" / "working" / "hook-health-v1.json").write_text(
        json.dumps(
            {"total_events": 12, "schema_mismatch_count": 0, "updated_at": now_ts}
        ),
        encoding="utf-8",
    )
    st_ok = live_pulse.collect_statusline(stale_repo)
    assert st_ok["health"] == "OK"
    long_line = live_pulse.format_statusline(
        {
            **st_ok,
            "gear": "very_long_architecture_design_gear",
            "elastic_regime": "turn2_surgical_clamp_extra",
            "seq_hit_percent": 94.0,
            "hook_events": 99999,
            "cache_epoch": 42,
        }
    )
    assert len(long_line) <= 96 and "\n" not in long_line
    exp = live_pulse.explain_last_turn(stale_repo)
    assert exp["health"] == "OK" and len(exp["statusline"]) <= 96

    # Harness maturity + hookEventName + Codex additionalContextLimit: 0
    by_id = {item["harness_id"]: item for item in hook_harnesses.list_harnesses()}
    assert by_id["antigravity"]["maturity"] == "verified"
    assert by_id["codex"]["maturity"] == "verified"
    assert by_id["claude_code"]["maturity"] == "experimental"
    assert by_id["gemini_cli"]["maturity"] == "experimental"
    assert by_id["roo_code"]["maturity"] == "legacy_archived"

    cc_out = hook_harnesses.format_startup_output("claude_code", "ctx")
    assert cc_out["hookSpecificOutput"]["hookEventName"] == "UserPromptSubmit"
    gc_out = hook_harnesses.format_startup_output("gemini_cli", "ctx")
    assert gc_out["hookSpecificOutput"]["hookEventName"] == "BeforeAgent"

    codex_doc = hook_harnesses.render_harness_hooks(
        "codex", tmp_path, tmp_path, startup_command="python3 start.py"
    )
    assert (
        codex_doc["hooks"]["UserPromptSubmit"][0]["hooks"][0]["additionalContextLimit"]
        == 0
    )
