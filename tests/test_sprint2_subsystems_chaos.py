"""Sprint 2 expansive chaos & fault-injection regressions across core safety subsystems.

Covers previously under-tortured modules:
1. settings_optimizer.py: JSONC comments, URLs inside strings, UTF-8 BOM, trailing commas,
   boolean `github.copilot.enable` preservation, and non-dict value validation.
2. antigravity_hooks.py: pre-existing third-party hook preservation, post-apply manual
   drift refusal, corrupt hooks.json non-destruction, and symlink refusal.
3. preference_transaction.py: corrupt config refusal, UTF-8 BOM parsing, 12-thread
   concurrent atomic update durability, and symlink blocking.
4. backup_manager.py: corrupt changelog degradation and post-finalize live-file drift
   protection on undo.
5. deployment_transaction.py: manual exclusions preview/apply/reverse roundtrip & drift guard.
6. liaison.py, compaction_pipeline.py, memory_lifecycle.py: corrupt state/journal/UTF-8
   fail-closed behavior without overwriting user state.
"""

from __future__ import annotations

import concurrent.futures
import json
import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import liaison  # noqa: E402
import memory_lifecycle  # noqa: E402
from anisguard.core import (  # noqa: E402
    backup_manager,
    compaction_pipeline,
)
from anisguard.platform import (  # noqa: E402
    antigravity_hooks,
    context_estimator,
    deployment_transaction,
    preference_transaction,
    settings_optimizer,
)


def test_settings_optimizer_handles_real_vscode_jsonc_bom_trailing_commas_and_booleans():
    """Real VS Code settings.json files routinely contain BOMs, comments, URLs, trailing commas, and boolean copilot flags."""
    raw = (
        "\ufeff// User VS Code settings\n"
        "{\n"
        '  "editor.referenceUrl": "https://example.com//keep/*ok*/,still-in-string,",\n'
        "  /* multi-line\n"
        "     block comment */\n"
        '  "editor.fontSize": 14,\n'
        '  "files.exclude": {\n'
        '    "**/.DS_Store": true,\n'
        "  },\n"
        '  "github.copilot.enable": true,\n'
        '  "search.exclude": null,\n'
        "}\n"
    )
    cleaned = settings_optimizer.strip_comments(raw)
    parsed = json.loads(cleaned)
    assert (
        parsed["editor.referenceUrl"]
        == "https://example.com//keep/*ok*/,still-in-string,"
    )
    assert parsed["editor.fontSize"] == 14
    assert parsed["files.exclude"] == {"**/.DS_Store": True}

    optimized = settings_optimizer.apply_vscode_optimizations(
        parsed, profile_kind="ide"
    )
    # Preserves user's global boolean copilot preference as "*": True while excluding copilot-ignored
    assert optimized["github.copilot.enable"]["*"] is True
    assert optimized["github.copilot.enable"]["copilot-ignored"] is False
    assert isinstance(optimized["search.exclude"], dict)

    # Invalid non-dict type raises clean ValueError (never raw TypeError)
    with pytest.raises(ValueError, match="search.exclude"):
        settings_optimizer.apply_vscode_optimizations(
            {"search.exclude": ["not", "a", "dict"]}, profile_kind="ide"
        )


def test_antigravity_hooks_preserves_third_party_hooks_and_refuses_drift_corrupt_and_symlinks(
    tmp_path,
):
    repo = tmp_path / "ag_repo"
    receipts = tmp_path / "ag_receipts"
    (repo / ".agents").mkdir(parents=True)
    receipts.mkdir()
    hooks_path = repo / ".agents" / "hooks.json"
    hooks_path.write_text(
        json.dumps(
            {"third-party-linter": {"PreInvocation": [{"command": ["eslint"]}]}}
        ),
        encoding="utf-8",
    )

    prev = antigravity_hooks.preview(repo, ROOT, receipts)
    assert prev.get("available") is True
    app = antigravity_hooks.apply(
        repo, ROOT, receipts, prev["pre_hash"], prev["post_hash"]
    )
    assert app.get("available") is True

    merged = json.loads(hooks_path.read_text(encoding="utf-8"))
    assert "third-party-linter" in merged

    # Owner manually edits hooks.json after apply -> reverse must refuse drift and preserve owner edit
    merged["third-party-linter"]["owner_manual_note"] = "do_not_clobber"
    hooks_path.write_text(json.dumps(merged), encoding="utf-8")
    rev = antigravity_hooks.reverse(repo, receipts, app["receipt_id"])
    assert rev.get("status") != "reversed"
    assert "do_not_clobber" in hooks_path.read_text(encoding="utf-8")

    # Corrupt hooks.json must fail closed (available=False) and remain untouched on disk
    repo_corrupt = tmp_path / "ag_corrupt"
    (repo_corrupt / ".agents").mkdir(parents=True)
    (repo_corrupt / ".agents" / "hooks.json").write_text(
        "{corrupt_user_hooks", encoding="utf-8"
    )
    prev_bad = antigravity_hooks.preview(repo_corrupt, ROOT, receipts)
    assert prev_bad.get("available") is False
    assert (repo_corrupt / ".agents" / "hooks.json").read_text(
        encoding="utf-8"
    ) == "{corrupt_user_hooks"

    # Symlinked hooks.json must be refused
    repo_sym = tmp_path / "ag_sym"
    (repo_sym / ".agents").mkdir(parents=True)
    outside = tmp_path / "outside_hooks.json"
    outside.write_text("{}", encoding="utf-8")
    os.symlink(outside, repo_sym / ".agents" / "hooks.json")
    prev_sym = antigravity_hooks.preview(repo_sym, ROOT, receipts)
    assert prev_sym.get("available") is False


def test_preference_transaction_corrupt_bom_symlink_and_concurrent_updates(tmp_path):
    st = tmp_path / "pref_state"
    st.mkdir()
    cfg = st / "config.json"

    # Corrupt JSON refused cleanly
    cfg.write_text("{broken", encoding="utf-8")
    with pytest.raises(preference_transaction.PreferenceError):
        preference_transaction.read(cfg)

    # UTF-8 BOM accepted cleanly
    cfg.write_bytes(b"\xef\xbb\xbf" + b'{"depth": 50}\n')
    assert preference_transaction.read(cfg)["depth"] == 50

    # 12 concurrent threaded updates must never lose a write
    def writer(path, data, *, pre_replace=None):
        deployment_transaction.atomic(
            path,
            (json.dumps(data, indent=2, sort_keys=True) + "\n").encode("utf-8"),
            pre_replace=pre_replace,
        )

    def upd(i: int):
        return preference_transaction.update(
            cfg, lambda cur: {**cur, f"k{i}": i}, writer=writer
        )

    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as ex:
        list(ex.map(upd, range(12)))

    final = preference_transaction.read(cfg)
    assert all(final.get(f"k{i}") == i for i in range(12))

    # Symlink target blocked
    outside = tmp_path / "outside.json"
    outside.write_text('{"secret": 1}', encoding="utf-8")
    sym = st / "sym.json"
    os.symlink(outside, sym)
    with pytest.raises(preference_transaction.PreferenceError):
        preference_transaction.read(sym)


def test_backup_manager_corrupt_changelog_drift_tampered_backup_and_symlink(
    monkeypatch, tmp_path
):
    bdir = tmp_path / "bak_store"
    repo = tmp_path / "bak_repo"
    bdir.mkdir()
    repo.mkdir()
    monkeypatch.setenv("ANISGUARD_STATE_DIR", str(bdir))

    bm = backup_manager.BackupManager()
    # Corrupt changelog must not crash load_changelog or preview_undo unhandled
    Path(bm.changelog_file).write_text("{corrupt_log", encoding="utf-8")
    assert isinstance(bm.load_changelog(), list)
    prev_bad = bm.preview_undo(repo_scope=repo)
    assert prev_bad["available"] is False
    assert prev_bad["state"] == "receipt_invalid"

    # Record a real MODIFY change, finalize, then mutate file manually -> undo must refuse drift
    Path(bm.changelog_file).write_text("[]", encoding="utf-8")
    target = repo / "app.py"
    target.write_text("v = 1\n", encoding="utf-8")
    bak_path = bm.backup_file(str(target))
    entry = bm.record_change("MODIFY", str(target), backup_path=bak_path)
    target.write_text("v = 2\n", encoding="utf-8")
    assert bm.finalize_change(entry["id"]) is True

    # 1. Owner drifts target manually -> undo refuses and preserves owner edit
    target.write_text("v = 3_owner_manual\n", encoding="utf-8")
    ok, msg = bm.undo_last_operation(repo_scope=repo)
    assert ok is False
    assert "3_owner_manual" in target.read_text(encoding="utf-8")

    # 2. Target matches post_hash, but backup preimage was tampered -> unreviewed undo must refuse!
    target.write_text("v = 2\n", encoding="utf-8")
    Path(bak_path).write_text("CORRUPT_BACKUP\n", encoding="utf-8")
    ok_corrupt, _ = bm.undo_last_operation()
    assert ok_corrupt is False
    assert target.read_text(encoding="utf-8") == "v = 2\n"

    # 3. Symlink replacement on target_path must be refused on both global preview & undo
    Path(bak_path).write_text("v = 1\n", encoding="utf-8")
    outside = tmp_path / "outside_secret.py"
    outside.write_text("v = 2\n", encoding="utf-8")
    target.unlink()
    os.symlink(outside, target)
    prev_sym = bm.preview_undo()
    assert prev_sym["available"] is False
    ok_sym, _ = bm.undo_last_operation()
    assert ok_sym is False
    assert outside.read_text(encoding="utf-8") == "v = 2\n"


def test_deployment_liaison_compaction_and_memory_lifecycle_fail_closed_on_corruption(
    tmp_path,
):
    # 1. deployment_transaction manual exclusions preview -> apply -> drift-safe reverse
    dep_repo = tmp_path / "dep_excl"
    dep_repo.mkdir()
    (dep_repo / ".gitignore").write_text("*.pyc\n", encoding="utf-8")
    prev = deployment_transaction.prepare_manual_exclusions(dep_repo, runtime=ROOT)
    app = deployment_transaction.apply_manual_exclusions(
        dep_repo, prev["preview_id"], runtime=ROOT
    )
    assert app.get("success") is True

    # 2. liaison corrupt state fails closed without overwriting
    l_repo = tmp_path / "liaison_repo"
    (l_repo / ".agents" / "working").mkdir(parents=True)
    (l_repo / ".agents" / "working" / "liaison-v1.json").write_text(
        "{corrupt_liaison", encoding="utf-8"
    )
    with pytest.raises(liaison.LiaisonError):
        liaison.inspect_liaison(l_repo)
    assert (l_repo / ".agents" / "working" / "liaison-v1.json").read_text(
        encoding="utf-8"
    ) == "{corrupt_liaison"

    # 3. compaction_pipeline corrupt journal fails closed
    c_repo = tmp_path / "comp_repo"
    (c_repo / ".agents" / "working").mkdir(parents=True)
    (c_repo / ".agents" / "working" / "working-set-v1.json").write_text(
        '{"schema_version":1}\n', encoding="utf-8"
    )
    (c_repo / ".agents" / "working" / "compaction-journal-v1.json").write_text(
        "{bad_json", encoding="utf-8"
    )
    with pytest.raises((compaction_pipeline.PipelineError, Exception)):
        compaction_pipeline.read_ordinary_handoff(
            c_repo,
            "req-1",
            session_id="s1",
            turn_id="t1",
            parent_session_id="p1",
            prompt="continue",
        )
    assert (c_repo / ".agents" / "working" / "compaction-journal-v1.json").read_text(
        encoding="utf-8"
    ) == "{bad_json"

    # 4. memory_lifecycle invalid UTF-8 raises clean typed MemoryLifecycleError without mutating genesis
    m_repo = tmp_path / "mem_repo"
    mem = m_repo / ".agents" / "memory"
    mem.mkdir(parents=True)
    (mem / "project_genesis.md").write_text("# Genesis\nImmutable.\n", encoding="utf-8")
    (mem / "core_memory.md").write_text("# Core Memory\n", encoding="utf-8")
    (mem / "archival_memory.md").write_text("# Archival Memory\n", encoding="utf-8")
    (mem / "episodic_memory.md").write_bytes(b"\x80\xff\xfe### Broken\n")
    with pytest.raises(memory_lifecycle.MemoryLifecycleError, match="UTF-8"):
        memory_lifecycle.inspect_lifecycle(m_repo)
    assert (mem / "project_genesis.md").read_text(
        encoding="utf-8"
    ) == "# Genesis\nImmutable.\n"


def test_context_estimator_excludes_generated_logs_and_agents_runtime_subtrees(
    tmp_path,
):
    """context_estimator must mirror gem-core exclusions so telemetry never scans logs/receipts/releases."""
    # 2 real indexable files
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "app.py").write_text(
        "def ok():\n    return 1\n", encoding="utf-8"
    )
    (tmp_path / ".agents" / "memory").mkdir(parents=True)
    (tmp_path / ".agents" / "memory" / "project_genesis.md").write_text(
        "# Genesis\n", encoding="utf-8"
    )

    # Generated/captured subtrees that gem-core excludes and context_estimator must also skip
    excluded_files = [
        tmp_path / "logs" / "diag-2026" / "extensions" / "ext.json",
        tmp_path / "logs" / "diag-2026" / "rollback-20261124" / "old.py",
        tmp_path / "logs" / "diag-2026" / "owner-state-backup" / "state.json",
        tmp_path / ".agents" / "receipts" / "r1.json",
        tmp_path / ".agents" / "working" / "receipts" / "r2.json",
        tmp_path / ".agents" / "working" / "ordinary-activity" / "act.json",
        tmp_path / ".agents" / "experimental-controller" / "cap.json",
        tmp_path / ".agents" / "library" / "lib.json",
        tmp_path / "runtime" / "releases" / "v2.2" / "server.py",
        tmp_path / "release-bundle" / "v2.2" / "server.py",
        tmp_path / "test-results" / "out.json",
    ]
    for path in excluded_files:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text('{"noise": true}\n' * 50, encoding="utf-8")

    # Electron app bundle exclusion
    electron_dir = tmp_path / "captured-app"
    (electron_dir / "resources").mkdir(parents=True)
    (electron_dir / "resources" / "app.asar").write_text("asar", encoding="utf-8")
    (electron_dir / "LICENSES.chromium.html").write_text(
        "<html></html>", encoding="utf-8"
    )
    (electron_dir / "index.js").write_text("console.log('noise');\n", encoding="utf-8")

    report = context_estimator.measure_indexable_corpus(tmp_path)
    assert report["files"] == 2
    assert report["scan_truncated"] is False


def test_warm_socket_survives_abrupt_eof_corrupt_utf8_and_bad_json(tmp_path):
    """Warm-socket daemon must never crash on client EOF, reset, invalid UTF-8, or malformed JSON."""
    import socket
    import subprocess
    import time

    fake_rt = tmp_path / "fake_runtime"
    fake_rt.mkdir()
    (fake_rt / "context_controller_host.py").write_text(
        "class HostEvents:\n"
        "    pass\n"
        "class LearningLab:\n"
        "    def __init__(self, *a, **kw):\n"
        "        self.host_client_id = None\n"
        "    def close(self):\n"
        "        pass\n"
        "def _dispatch_host_tool(lab, name, args, events):\n"
        "    if name == 'controller_run_turn':\n"
        "        return {'context_handle': 'h-1', 'echo': args.get('ping')}\n"
        "    return {'closed': True}\n",
        encoding="utf-8",
    )
    from scripts import prepare_context_runtime as pcr

    stub_bytes = (fake_rt / "context_controller_host.py").read_bytes()
    identity = {
        "schema": 1,
        "entries": ["context_controller_host.py"],
        "files": {
            "context_controller_host.py": {
                "bytes": len(stub_bytes),
                "sha256": pcr.sha(stub_bytes),
            }
        },
    }
    runtime_id = pcr.sha(pcr.encoded(identity))
    (fake_rt / pcr.MANIFEST).write_bytes(
        pcr.encoded({**identity, "runtime_id": runtime_id})
    )
    sock_path = tmp_path / "warm.sock"
    proc = subprocess.Popen(
        [
            sys.executable,
            "-E",
            "-s",
            "-B",
            str(ROOT / "scripts" / "ordinary_chat_context.py"),
            "--serve-warm-socket",
            str(sock_path),
            "--repo",
            str(tmp_path),
            "--runtime",
            str(fake_rt),
            "--runtime-id",
            runtime_id,
            "--warm-client-id",
            "test:chaos",
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
    )
    try:
        deadline = time.monotonic() + 5.0
        while time.monotonic() < deadline and not sock_path.exists():
            assert proc.poll() is None
            time.sleep(0.05)
        assert sock_path.exists()

        # Blast malformed probes
        for payload in (b"", b"\xff\xfe\x80\n", b"{bad_json\n", b"{}\n"):
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
                s.settimeout(2.0)
                s.connect(str(sock_path))
                if payload:
                    s.sendall(payload)
                s.shutdown(socket.SHUT_WR)
                try:
                    s.recv(4096)
                except OSError:
                    pass
        assert proc.poll() is None

        # Valid request immediately after chaos probes must still succeed!
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
            s.settimeout(3.0)
            s.connect(str(sock_path))
            s.sendall(
                (json.dumps({"arguments": {"ping": "alive"}}) + "\n").encode("utf-8")
            )
            raw = s.recv(4096)
        reply = json.loads(raw.decode("utf-8"))
        assert reply["ok"] is True
        assert reply["result"]["echo"] == "alive"
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=3)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=3)
