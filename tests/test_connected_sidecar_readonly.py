"""Connected sidecars retrieve real fixture sources without changing repo state."""

import fcntl
import hashlib
import json
import sqlite3
from pathlib import Path
from types import SimpleNamespace

import pytest

import conversation_insights as insights
import mcp_server as gateway
from anisguard.core import repository_library as library
from anisguard.core import repository_library_controls as controls
from anisguard.core import storage_layout

FLAG = "ANISGUARD_CONNECTED_SCOPE_READ_ONLY"
PROJECT_ROOT = Path(__file__).resolve().parents[1]


def _tree(root):
    result = {}
    for path in [root, *sorted(root.rglob("*"))]:
        stat = path.lstat()
        result[str(path.relative_to(root))] = (
            stat.st_mode,
            stat.st_size,
            stat.st_mtime_ns,
            hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else None,
        )
    return result


@pytest.fixture
def repo(tmp_path, monkeypatch):
    monkeypatch.setattr(storage_layout, "_PROCESS_STATE_ROOT", None)
    root = tmp_path / "connected"
    (root / ".git").mkdir(parents=True)
    (root / ".agents").mkdir()
    (root / "active.py").write_text(
        'def connected_needle():\n    """Preserved connected source evidence."""\n    return 73\n'
    )
    return root


def _sample(root, sessions):
    return insights.sample_conversation_context(
        root,
        "connected needle source",
        contract_path=PROJECT_ROOT / "working_set_contract.json",
        codex_sessions_root=sessions,
        codex_archived_sessions_root=sessions.parent / "absent-archive",
        antigravity_root=sessions.parent / "absent-antigravity",
    )


def _sessions(tmp_path, root):
    sessions = tmp_path / "sessions"
    sessions.mkdir()
    records = [
        {
            "type": "session_meta",
            "payload": {"id": "fixture-conversation", "cwd": str(root)},
        },
        {
            "type": "response_item",
            "payload": {
                "type": "message",
                "role": "user",
                "content": [
                    {
                        "type": "input_text",
                        "text": "Preserve connected needle source evidence.",
                    }
                ],
            },
        },
    ]
    for index, record in enumerate(records):
        record["timestamp"] = f"2026-11-09T00:00:0{index}Z"
    dated = sessions / "2026/11/09"
    dated.mkdir(parents=True)
    (dated / "rollout-fixture.jsonl").write_text(
        "".join(json.dumps(item) + "\n" for item in records)
    )
    return sessions


@pytest.mark.parametrize("existing_catalogue", [False, True])
def test_sampler_leaves_entire_connected_tree_unchanged(
    repo, tmp_path, monkeypatch, existing_catalogue
):
    sessions = _sessions(tmp_path, repo)
    if existing_catalogue:
        primary = _sample(repo, sessions)
        assert primary["catalogue_receipt"]["catalogue_generated_state_written"]
    before_repo, before_sessions = _tree(repo), _tree(sessions)
    monkeypatch.setenv(FLAG, "1")
    packet = _sample(repo, sessions)
    assert packet["source_count"] == 1
    assert any(
        "connected needle" in section["content"] for section in packet["sections"]
    )
    assert packet["catalogue_receipt"]["catalogue_generated_state_written"] is False
    assert _tree(repo) == before_repo
    assert _tree(sessions) == before_sessions


def _build(root):
    preview = library.preview_build(str(root))
    library.apply_build(str(root), preview, preview["preview_id"])


@pytest.mark.parametrize("existing_library", ["absent", "current", "stale"])
def test_library_real_query_and_dossier_do_not_persist(
    repo, monkeypatch, existing_library
):
    if existing_library != "absent":
        _build(repo)
    if existing_library == "stale":
        with (repo / "active.py").open("a") as handle:
            handle.write("# newer source version\n")
    before = _tree(repo)
    monkeypatch.setenv(FLAG, "1")
    packet = library.query(str(repo), "connected_needle", active_path="active.py")
    assert packet["items"][0]["path"] == "active.py"
    assert (
        packet["items"][0]["sha256"]
        == hashlib.sha256((repo / "active.py").read_bytes()).hexdigest()
    )
    assert packet["side_effects"]["packet_lineage_persisted"] is False
    dossier = library.dossier(str(repo), "active.py")
    assert any("return 73" in item["text"] for item in dossier["source_excerpts"])
    assert _tree(repo) == before


def test_primary_library_still_records_delivery(repo):
    _build(repo)
    packet = library.query(str(repo), "connected_needle", active_path="active.py")
    assert packet["side_effects"]["packet_lineage_persisted"] is True
    with sqlite3.connect(repo / ".agents/library/repository.sqlite3") as connection:
        assert (
            connection.execute(
                "SELECT count(*) FROM packets WHERE packet_id=?", (packet["packet_id"],)
            ).fetchone()[0]
            == 1
        )


def test_connected_library_refuses_mutation_and_unsafe_db(repo, monkeypatch):
    preview = library.preview_build(str(repo))
    monkeypatch.setenv(FLAG, "1")
    before = _tree(repo)
    with pytest.raises(library.LibraryError, match="read-only"):
        library.apply_build(str(repo), preview, preview["preview_id"])
    with pytest.raises(library.LibraryError, match="read-only"):
        library.record_usage(str(repo), "none", ["active.py"], {"class": "attested"})
    assert _tree(repo) == before
    directory = repo / ".agents/library"
    directory.mkdir(mode=0o700)
    (directory / "repository.sqlite3").symlink_to(repo / "active.py")
    before = _tree(repo)
    with pytest.raises(library.LibraryError, match="unsafe or unavailable"):
        library.query(str(repo), "connected_needle")
    assert _tree(repo) == before


def test_auto_controls_skip_persisted_build(repo, monkeypatch):
    monkeypatch.setenv(FLAG, "1")
    monkeypatch.setattr(
        controls, "_require_mode", lambda *args: {"effective_mode": "auto"}
    )

    def forbidden(*args, **kwargs):
        raise AssertionError("persisted automatic build attempted")

    monkeypatch.setattr(library, "apply_build", forbidden)
    before = _tree(repo)
    packet = controls.dispatch(
        str(repo), "query", {"query": "connected_needle", "active_path": "active.py"}
    )
    assert packet["items"][0]["path"] == "active.py"
    assert _tree(repo) == before


def test_native_query_inherits_restriction_without_refresh(repo, tmp_path, monkeypatch):
    monkeypatch.setenv(FLAG, "1")
    trusted = tmp_path / "trusted"
    trusted.mkdir()
    (trusted / "gem-core").write_text("fixture engine")
    monkeypatch.setattr(gateway, "__file__", str(trusted / "mcp_server.py"))

    def forbidden(*args):
        raise AssertionError("connected index refresh attempted")

    monkeypatch.setattr(gateway, "_ensure_index_fresh", forbidden)

    def run(args, **options):
        assert args[1] == "format-context"
        assert options["env"][FLAG] == "1"
        assert options["cwd"] == str(repo)
        return SimpleNamespace(returncode=0, stdout="source evidence", stderr="")

    monkeypatch.setattr(gateway.subprocess, "run", run)
    before = _tree(repo)
    ok, output = gateway._run_native_query(
        str(repo),
        "needle",
        False,
        dict.fromkeys(
            [
                "preliminary_query_id",
                "gap_source_question_id",
                "gap_query",
                "gap_reason",
                "gap_cycle",
            ]
        ),
    )
    assert ok and output == "source evidence"
    assert _tree(repo) == before
    monkeypatch.setattr(
        gateway.subprocess,
        "run",
        lambda *args, **kwargs: SimpleNamespace(
            returncode=1, stdout="", stderr="guard refused"
        ),
    )
    ok, output = gateway._run_native_query(
        str(repo),
        "needle",
        False,
        dict.fromkeys(
            [
                "preliminary_query_id",
                "gap_source_question_id",
                "gap_query",
                "gap_reason",
                "gap_cycle",
            ]
        ),
    )
    assert ok is False and "guard refused" in output
    assert _tree(repo) == before


def test_connected_existing_library_respects_writer_lock(repo, monkeypatch):
    _build(repo)
    monkeypatch.setenv(FLAG, "1")
    lock = repo / ".agents/library/.repository-library.lock"
    before = _tree(repo)
    with lock.open("rb") as handle:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        with pytest.raises(library.LibraryError, match="busy"):
            library.query(str(repo), "connected_needle", active_path="active.py")
    assert _tree(repo) == before


def test_connected_python_metadata_helpers_leave_all_state_unchanged(
    repo, tmp_path, monkeypatch
):
    monkeypatch.setenv(FLAG, "1")
    telemetry = tmp_path / "user-state/rag_telemetry.json"
    monkeypatch.setattr(gateway.os.path, "expanduser", lambda _path: str(telemetry))
    before = _tree(tmp_path)
    gateway.update_rag_telemetry(1000, 100)
    gateway._append_work_journal("query_memory", str(repo))
    assert _tree(tmp_path) == before
