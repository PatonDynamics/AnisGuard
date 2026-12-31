"""Focused behavior tests for the scoped source/Markdown dossier library."""

import fcntl
import hashlib
import json
import os
import shutil
import threading

import pytest

from anisguard.controller.context_controller_library import prepare_relation_scope
from anisguard.controller.context_controller_native import _validated_source_plan
from anisguard.core import repository_library as library


def _repo(tmp_path, name="project"):
    root = tmp_path / name
    (root / ".git").mkdir(parents=True)
    (root / ".agents").mkdir()
    return root


def _graph_for(root, *, derived=False, application=False):
    source_rows = []
    nodes = []
    path_to_id = {}
    for path in sorted(root.rglob("*")):
        if (
            not path.is_file()
            or library._file_kind(path.relative_to(root).as_posix()) != "source"
        ):
            continue
        relative = path.relative_to(root).as_posix()
        raw = path.read_bytes()
        try:
            lines = max(1, len(raw.decode("utf-8-sig").splitlines()))
        except UnicodeDecodeError:
            lines = 0
        digest = hashlib.sha256(raw).hexdigest()
        node_id = "file:" + relative
        path_to_id[relative] = node_id
        nodes.append(
            {
                "id": node_id,
                "kind": "file",
                "path": relative,
                "sha256": digest,
                "parsed": True,
            }
        )
        source_rows.append({"path": relative, "sha256": digest, "line_count": lines})
    active_sha = next(
        row["sha256"] for row in source_rows if row["path"] == "active.py"
    )
    active_id = path_to_id["active.py"]
    edges = []
    for relative, node_id in sorted(path_to_id.items()):
        if relative in {"active.py", "unrelated.py"}:
            continue
        digest = next(row["sha256"] for row in source_rows if row["path"] == relative)
        edges.append(
            {
                "id": "edge:" + relative,
                "source": active_id,
                "target": node_id,
                "kind": "imports",
                "confidence": "static",
                "evidence": [
                    {
                        "path": "active.py",
                        "sha256": active_sha,
                        "line": 1,
                        "end_line": 1,
                    }
                ],
            }
        )
    graph_id = hashlib.sha256(
        repr([(row["path"], row["sha256"]) for row in source_rows]).encode()
    ).hexdigest()
    graph = {
        "schema_version": 1,
        "repo_scope": str(root),
        "graph_id": graph_id,
        "status": "ready",
        "freshness": "current",
        "source_manifest": source_rows,
        "nodes": nodes,
        "edges": edges,
        "derived_packets": [],
        "application_analysis": [],
    }
    if derived:
        graph["derived_packets"].append(
            {
                "id": "fact-1",
                "path": "active.py",
                "sha256": active_sha,
                "line": 1,
                "end_line": 1,
                "kind": "literal",
                "category": "application",
                "name": "declared marker",
                "mechanism": "source literal",
                "value": "marker",
                "metadata": {"runtime_verified": False},
                "engine": "rea-static",
                "pin": "test-pin",
            }
        )
    if application:
        graph["application_analysis"].append(
            {
                "path": "active.py",
                "sha256": active_sha,
                "line": 1,
                "end_line": 2,
                "engine": "rea-static",
                "pin": "test-pin",
                "status": "partial",
                "inspectedSteps": 1,
                "parseErrors": [],
                "omittedFindings": 0,
                "limitations": ["static only"],
            }
        )
    return graph


def _install_graph(monkeypatch, root, **kwargs):
    graph = _graph_for(root, **kwargs)
    monkeypatch.setattr(
        library.source_graph, "inspect", lambda _scope, _selection=".": graph
    )
    monkeypatch.setattr(
        library.source_graph,
        "inspect_identity",
        lambda _scope, selection=".": {
            "schema_version": graph["schema_version"],
            "repo_scope": graph["repo_scope"],
            "selection": selection,
            "status": graph["status"],
            "freshness": graph["freshness"],
            "graph_id": graph["graph_id"],
            "edge_count": len(graph["edges"]),
            "derived_count": len(graph["derived_packets"]),
        },
    )
    return graph


def _build(root):
    preview = library.preview_build(str(root))
    result = library.apply_build(str(root), preview, preview["preview_id"])
    assert result["status"] == "applied"
    return preview, result


@pytest.mark.parametrize("mutation", [None, "replace", "in_place"])
@pytest.mark.parametrize("connected", [False, True])
def test_retrieval_validates_database_without_unused_digest(
    tmp_path, monkeypatch, mutation, connected
):
    root = _repo(tmp_path)
    (root / "active.py").write_text("value = 1\n")
    _build(root)
    if connected:
        monkeypatch.setenv("ANISGUARD_CONNECTED_SCOPE_READ_ONLY", "1")
    else:
        monkeypatch.delenv("ANISGUARD_CONNECTED_SCOPE_READ_ONLY", raising=False)
    database = root / library._DB_PATH
    original_validate = library._validate_database
    checks = []

    def validate(connection, scope, *, check_integrity=True):
        checks.append(check_integrity)
        return original_validate(connection, scope, check_integrity=check_integrity)

    def unexpected_hash(*args, **kwargs):
        pytest.fail("retrieval did not consume the recovery digest")

    monkeypatch.setattr(library, "_validate_database", validate)
    monkeypatch.setattr(library, "_hash_fd", unexpected_hash)

    def read():
        with library._retrieval_database(root) as (connection, persist):
            assert not persist
            assert (
                connection.execute("SELECT count(*) FROM current_files").fetchone()[0]
                == 1
            )
            if mutation == "replace":
                replacement = database.with_name("replacement.sqlite3")
                shutil.copy2(database, replacement)
                os.replace(replacement, database)
            elif mutation == "in_place":
                with database.open("ab") as stream:
                    stream.write(b"changed")

    if mutation is None:
        read()
    else:
        with pytest.raises(
            library.LibraryError, match="changed while being read"
        ) as error:
            read()
        assert error.value.http_status == 409
    assert checks == [True]


@pytest.mark.parametrize("connected", [False, True])
@pytest.mark.parametrize("replace_at_final_graph_check", [False, True])
def test_relation_scope_checks_one_database_publication(
    tmp_path, monkeypatch, connected, replace_at_final_graph_check
):
    root = _repo(tmp_path)
    active = root / "active.py"
    active.write_text("def active(): return 1\n")
    (root / "dependency.py").write_text("def dependency(): return 2\n")
    seed = {
        "path": active.name,
        "sha256": hashlib.sha256(active.read_bytes()).hexdigest(),
    }
    _install_graph(monkeypatch, root)
    _build(root)
    if connected:
        monkeypatch.setenv("ANISGUARD_CONNECTED_SCOPE_READ_ONLY", "1")
    else:
        monkeypatch.delenv("ANISGUARD_CONNECTED_SCOPE_READ_ONLY", raising=False)

    integrity_checks = []
    original_validate = library._validate_database

    def validate(connection, scope, *, check_integrity=True):
        integrity_checks.append(check_integrity)
        return original_validate(connection, scope, check_integrity=check_integrity)

    graph_checks = []
    original_inspect = library.source_graph.inspect_identity

    def inspect_graph(scope, selection):
        graph_checks.append(selection)
        if replace_at_final_graph_check and len(graph_checks) == 2:
            database = root / library._DB_PATH
            replacement = database.with_name("replacement.sqlite3")
            shutil.copy2(database, replacement)
            os.replace(replacement, database)
        return original_inspect(scope, selection)

    monkeypatch.setattr(library, "_validate_database", validate)
    monkeypatch.setattr(library.source_graph, "inspect_identity", inspect_graph)
    if replace_at_final_graph_check:
        with pytest.raises(
            library.LibraryError, match="changed while being read"
        ) as error:
            library.relation_scope(str(root), [seed])
        assert error.value.http_status == 409
    else:
        result = library.relation_scope(str(root), [seed])
        assert result["status"] == "ready"
        assert result["freshness"] == "current"
        assert {row["path"] for row in result["paths"]} == {
            "active.py",
            "dependency.py",
        }
    assert graph_checks == [".", "."]
    assert integrity_checks == [True]


@pytest.mark.parametrize(
    "edit_during_integrity_check",
    [False, True],
    ids=["stale-before-preflight", "drift-during-integrity-check"],
)
def test_relation_scope_rejects_stale_inventory_before_and_after_integrity_check(
    tmp_path, monkeypatch, edit_during_integrity_check
):
    root = _repo(tmp_path)
    active = root / "active.py"
    active.write_text("def active(): return 1\n")
    (root / "dependency.py").write_text("def dependency(): return 2\n")
    guide = root / "guide.md"
    guide.write_text("# Original\n")
    seed = {
        "path": active.name,
        "sha256": hashlib.sha256(active.read_bytes()).hexdigest(),
    }
    _install_graph(monkeypatch, root)
    _build(root)

    if not edit_during_integrity_check:
        guide.write_text("# Revised Markdown outside the source graph\n")

    checks = []
    original_validate = library._validate_database
    original_inspect = library.source_graph.inspect_identity

    def validate(connection, scope, *, check_integrity=True):
        checks.append("integrity")
        assert check_integrity is True
        if edit_during_integrity_check:
            guide.write_text("# Revised Markdown outside the source graph\n")
        return original_validate(connection, scope, check_integrity=check_integrity)

    def inspect_identity(scope, selection):
        checks.append("graph")
        return original_inspect(scope, selection)

    monkeypatch.setattr(library, "_validate_database", validate)
    monkeypatch.setattr(library.source_graph, "inspect_identity", inspect_identity)
    result = library.relation_scope(str(root), [seed])
    assert result["status"] == "unavailable"
    assert result["reason"] == "library_snapshot_not_current"
    assert result["paths"] == result["relations"] == []
    if edit_during_integrity_check:
        assert checks.count("integrity") == 1
    else:
        assert checks == []


def _restore_fixture(tmp_path, monkeypatch):
    root = _repo(tmp_path)
    source = root / "guide.md"
    source.write_text("# Original\n\nOriginal procedure.\n")
    _build(root)
    database = root / library._DB_PATH
    original = database.read_bytes()
    monkeypatch.setattr(library, "_ZSTD", "/missing-zstd")
    source.write_text("# Revised\n\nRevised procedure.\n")
    _, build = _build(root)
    return root, database, original, build


def test_reviewed_database_restore_and_reverse_exact_bytes(tmp_path, monkeypatch):
    root, database, original, build = _restore_fixture(tmp_path, monkeypatch)
    scope = str(root)
    # Ordinary packet delivery can change the bytes after the build receipt.
    assert library.query(scope, "revised")["side_effects"]["packet_lineage_persisted"]
    latest = database.read_bytes()
    preview = library.preview_database_restore(scope, build["receipt_id"])
    assert preview["format"] == "sqlite"
    assert preview["destination"] == str(database)
    assert all(isinstance(part, str) for part in preview["destination_identity"])
    assert preview["live_sha256"] == hashlib.sha256(latest).hexdigest()
    assert preview["live_sha256"] != preview["postimage_sha256"]
    with pytest.raises(library.LibraryError, match="acknowledgement"):
        library.apply_database_restore(scope, preview, "wrong")
    with pytest.raises(library.LibraryError, match="scope"):
        library.apply_database_restore(
            str(_repo(tmp_path, "other")), preview, preview["preview_id"]
        )
    result = library.apply_database_restore(scope, preview, preview["preview_id"])
    assert result["status"] == "applied"
    assert (root / result["preimage"]).read_bytes() == latest
    assert database.read_bytes() == original
    assert library.automatic_build_hold(scope) == "database_restore_cooldown"
    assert not library.query(scope, "original")["side_effects"][
        "packet_lineage_persisted"
    ]
    with pytest.raises(library.LibraryError, match="cooldown"):
        library.record_usage(
            scope, "old-packet", ["guide.md"], {"class": "user_reported"}
        )
    assert database.read_bytes() == original
    assert (
        library.apply_database_restore(scope, preview, preview["preview_id"]) == result
    )
    reverse = library.preview_database_restore(scope, result["receipt_id"])
    assert reverse["source_kind"] == "restore"
    library.apply_database_restore(scope, reverse, reverse["preview_id"])
    assert database.read_bytes() == latest
    fresh = library.preview_database_restore(scope, build["receipt_id"])
    assert fresh["preview_id"] != preview["preview_id"]
    assert (
        library.apply_database_restore(scope, fresh, fresh["preview_id"])["receipt_id"]
        != result["receipt_id"]
    )
    assert database.read_bytes() == original


def test_database_restore_refuses_live_backup_and_receipt_drift(tmp_path, monkeypatch):
    root, database, _, build = _restore_fixture(tmp_path, monkeypatch)
    scope = str(root)
    receipt_path = root / build["receipt_path"]
    receipt = json.loads(receipt_path.read_text())
    backup = root / receipt["preimage"]
    saved = backup.read_bytes()
    preview = library.preview_database_restore(scope, build["receipt_id"])
    library.query(scope, "revised")
    live = database.read_bytes()
    with pytest.raises(library.LibraryError, match="drifted"):
        library.apply_database_restore(scope, preview, preview["preview_id"])
    preview = library.preview_database_restore(scope, build["receipt_id"])
    backup.write_bytes(saved[:-1] + bytes([saved[-1] ^ 1]))
    with pytest.raises(library.LibraryError, match="receipt hash"):
        library.apply_database_restore(scope, preview, preview["preview_id"])
    backup.write_bytes(saved)
    receipt_path.write_text(json.dumps({**receipt, "created_at": "changed"}))
    with pytest.raises(library.LibraryError, match="drifted"):
        library.apply_database_restore(scope, preview, preview["preview_id"])
    assert database.read_bytes() == live


def test_restore_preview_cannot_switch_to_another_state_directory(
    tmp_path, monkeypatch
):
    root, database, _, build = _restore_fixture(tmp_path, monkeypatch)
    scope = str(root)
    preview = library.preview_database_restore(scope, build["receipt_id"])
    alternate = tmp_path / "alternate"
    shutil.copytree(database.parent, alternate / "library")

    def alternate_state_path(_root, path=".agents"):
        return alternate.joinpath(*library.Path(path).parts[1:])

    monkeypatch.setattr(library, "state_path", alternate_state_path)
    with pytest.raises(library.LibraryError, match="destination changed"):
        library.apply_database_restore(scope, preview, preview["preview_id"])


def test_conflicting_applied_and_pending_restore_receipts_are_not_eligible(
    tmp_path, monkeypatch
):
    root, database, _, build = _restore_fixture(tmp_path, monkeypatch)
    scope = str(root)
    preview = library.preview_database_restore(scope, build["receipt_id"])
    restored = library.apply_database_restore(scope, preview, preview["preview_id"])
    receipt = library.Path(restored["receipt_path"])
    pending = receipt.with_name(receipt.name + ".pending")
    pending.write_text(
        json.dumps(
            {
                **json.loads(receipt.read_text()),
                "status": "ready_to_publish",
                "postimage_sha256": "f" * 64,
            }
        )
    )
    pending.chmod(0o600)
    report = library.list_database_backups(scope)
    assert restored["receipt_id"] not in {
        item["receipt_id"] for item in report["backups"]
    }
    assert report["pending"][0]["receipt_id"] == restored["receipt_id"]
    with pytest.raises(library.LibraryError, match="receipts disagree"):
        library.apply_database_restore(scope, preview, preview["preview_id"])
    assert (
        hashlib.sha256(database.read_bytes()).hexdigest()
        == restored["postimage_sha256"]
    )


@pytest.mark.parametrize("interrupt", ["stage", "switch", "final_receipt"])
def test_database_restore_recovers_exact_ack_after_interrupt(
    tmp_path, monkeypatch, interrupt
):
    root, database, original, build = _restore_fixture(tmp_path, monkeypatch)
    scope = str(root)
    live = database.read_bytes()
    preview = library.preview_database_restore(scope, build["receipt_id"])
    stage_snapshot = library._stage_snapshot
    replace = library.os.replace
    write_receipt = library._write_receipt

    def interrupted_stage(fd, source, stage):
        library._write_new_file(fd, stage, b"incomplete scratch")
        raise InterruptedError("stage")

    def interrupted_switch(source, target, **kwargs):
        if target == library.DATABASE_NAME:
            raise InterruptedError("switch")
        return replace(source, target, **kwargs)

    def interrupted_final(fd, name, value):
        if name.startswith("restore-") and value["status"] == "applied":
            raise InterruptedError("final_receipt")
        return write_receipt(fd, name, value)

    with monkeypatch.context() as failed:
        if interrupt == "stage":
            failed.setattr(library, "_stage_snapshot", interrupted_stage)
        elif interrupt == "switch":
            failed.setattr(library.os, "replace", interrupted_switch)
        else:
            failed.setattr(library, "_write_receipt", interrupted_final)
        with pytest.raises(InterruptedError, match=interrupt):
            library.apply_database_restore(scope, preview, preview["preview_id"])
    assert library._stage_snapshot is stage_snapshot
    before_retry = original if interrupt == "final_receipt" else live
    assert database.read_bytes() == before_retry
    assert library.automatic_build_hold(scope) == "database_restore_pending"
    assert not library.query(scope, "procedure")["side_effects"][
        "packet_lineage_persisted"
    ]
    assert database.read_bytes() == before_retry
    pending = library.list_database_backups(scope)["pending"]
    assert len(pending) == 1
    with pytest.raises(library.LibraryError, match="pending"):
        library.preview_database_restore(scope, pending[0]["receipt_id"])
    recovered_preview = library.preview_database_restore(scope, build["receipt_id"])
    assert recovered_preview == preview
    result = library.apply_database_restore(
        scope, recovered_preview, recovered_preview["preview_id"]
    )
    assert result["receipt_id"] == pending[0]["receipt_id"]
    assert database.read_bytes() == original
    assert (root / result["preimage"]).read_bytes() == live
    assert library.list_database_backups(scope)["pending"] == []


@pytest.mark.skipif(not os.access("/usr/bin/zstd", os.X_OK), reason="needs native zstd")
def test_compressed_restore_and_pending_quarantine(tmp_path, monkeypatch):
    root, database, original, build = _restore_fixture(tmp_path, monkeypatch)
    scope = str(root)
    receipt_path = root / build["receipt_path"]
    receipt_bytes = receipt_path.read_bytes()
    backup = root / build["preimage_path"]
    pending_id = "1db3d71f-661a-487e-967f-14dbfdf73b32"
    pending_name = f"build-{pending_id}"
    pending_backup = backup.with_name(pending_name + ".preimage.sqlite3")
    shutil.copyfile(backup, pending_backup)
    pending_backup.chmod(0o600)
    pending_receipt = backup.with_name(pending_name + ".receipt.json.pending")
    pending_receipt.write_text(
        json.dumps(
            {
                **json.loads(receipt_bytes),
                "receipt_id": pending_id,
                "status": "ready_to_publish",
                "preimage": ".agents/library/" + pending_backup.name,
            }
        )
    )
    pending_receipt.chmod(0o600)
    pending_bytes = pending_receipt.read_bytes()
    monkeypatch.setattr(library, "_ZSTD", "/usr/bin/zstd")
    migration = library.compress_database_backups(scope)
    assert set(migration["sources"]) == {receipt_path.name}
    with pytest.raises(library.LibraryError, match="preview"):
        library.compress_database_backups(scope, migration, "wrong")
    write = library._write_receipt

    def interrupt_before_recording_progress(fd, name, value):
        if (
            name.startswith("compression-")
            and value["status"] == "pending"
            and value["completed"]
        ):
            raise InterruptedError("snapshot retired before progress receipt")
        return write(fd, name, value)

    with monkeypatch.context() as failure:
        failure.setattr(library, "_write_receipt", interrupt_before_recording_progress)
        with pytest.raises(InterruptedError, match="snapshot retired"):
            library.compress_database_backups(scope, migration, migration["preview_id"])
    assert not backup.exists()
    converted = library.compress_database_backups(
        scope, migration, migration["preview_id"]
    )
    assert converted["completed"] == [build["receipt_id"]]
    assert (
        library.compress_database_backups(scope, migration, migration["preview_id"])
        == converted
    )
    assert receipt_path.read_bytes() == receipt_bytes
    assert not backup.exists()
    assert pending_receipt.read_bytes() == pending_bytes
    assert pending_backup.read_bytes() == original
    report = library.list_database_backups(scope)
    assert report["backups"][0]["format"] == "zstd"
    assert report["pending"][0]["receipt_id"] == pending_id
    with pytest.raises(library.LibraryError, match="pending"):
        library.preview_database_restore(scope, pending_id)
    restore = library.preview_database_restore(scope, build["receipt_id"])
    assert restore["format"] == "zstd"
    library.apply_database_restore(scope, restore, restore["preview_id"])
    assert database.read_bytes() == original


def test_backup_limits_and_automatic_cooldown_preserve_live_database(
    tmp_path, monkeypatch
):
    root, database, _, _ = _restore_fixture(tmp_path, monkeypatch)
    scope = str(root)
    live = database.read_bytes()
    (root / "guide.md").write_text("# Third revision\n")
    preview = library.preview_build(scope)
    held = library.apply_build(scope, preview, preview["preview_id"], automatic=True)
    assert held["reason"] == "automatic_build_cooldown"
    monkeypatch.setattr(library, "AUTO_BUILD_COOLDOWN_SECONDS", 0)
    monkeypatch.setattr(library, "MAX_BACKUP_COUNT", 2)
    assert library.automatic_build_hold(scope) == "backup_retention_limit"
    with pytest.raises(library.LibraryError, match="retention"):
        library.apply_build(scope, preview, preview["preview_id"])
    monkeypatch.setattr(library, "MAX_BACKUP_COUNT", 64)
    monkeypatch.setattr(library, "MAX_BACKUP_BYTES", database.stat().st_size)
    assert library.automatic_build_hold(scope) == "backup_retention_limit"
    assert database.read_bytes() == live


def test_build_query_dossier_and_usage_keep_source_identity_and_explicit_provenance(
    tmp_path, monkeypatch
):
    root = _repo(tmp_path)
    (root / "active.py").write_text(
        "from dep00 import run\ndef main(): return run()\n", encoding="utf-8"
    )
    (root / "dep00.py").write_text("def run():\n    return 42\n", encoding="utf-8")
    (root / "README.md").write_text(
        "# Decision notes\n\nDo not delete 42 archived source files.\n",
        encoding="utf-8",
    )
    (root / "unrelated.py").write_text(
        "# delete archived sources 42\n", encoding="utf-8"
    )
    _install_graph(monkeypatch, root, derived=True, application=True)

    preview, applied = _build(root)
    assert (preview["source_count"], preview["markdown_count"]) == (3, 1)
    assert applied["receipt_path"].endswith(".receipt.json")
    assert library.inspect(str(root))["database_state"] == "recognized"

    dossier = library.dossier(str(root), "README.md")
    assert "content" not in dossier
    assert "Do not delete 42 archived source files." in "".join(
        item["text"] for item in dossier["source_excerpts"]
    )
    assert dossier["excerpted_source_bytes"] <= library.MAX_DOSSIER_EXCERPT_BYTES
    assert (
        dossier["omitted_source_bytes"]
        == dossier["bytes"] - dossier["excerpted_source_bytes"]
    )
    assert (
        len(json.dumps(dossier, ensure_ascii=False).encode("utf-8"))
        <= library.MAX_DOSSIER_RESPONSE_BYTES
    )
    assert "Do not delete 42 archived source files." in dossier["summary"]
    assert dossier["source_locators"][0] == {
        "path": "README.md",
        "sha256": dossier["sha256"],
        "line": 1,
        "end_line": 1,
        "kind": "heading",
        "text": "Decision notes",
    }

    packet = library.query(
        str(root), "delete archived sources", active_path="active.py"
    )
    assert packet["status"] == "ready"
    assert {item["path"] for item in packet["items"]} == {"active.py", "dep00.py"}
    active = next(item for item in packet["items"] if item["path"] == "active.py")
    assert active["graph_member"] is True
    assert active["derived_packet_coverage"]["engine_pins"] == ["rea-static@test-pin"]
    assert active["derived_packets"][0]["runtime_use"] is False
    assert active["application_analysis"]["metadata"]["status"] == "partial"

    dep = next(item for item in packet["items"] if item["path"] == "dep00.py")
    assert dep["graph_member"] is True
    with pytest.raises(library.LibraryError) as rejected:
        library.record_usage(
            str(root),
            packet["packet_id"],
            ["unrelated.py"],
            {"class": "user_reported", "note": "not emitted"},
        )
    assert rejected.value.http_status == 403
    usage = library.record_usage(
        str(root),
        packet["packet_id"],
        ["dep00.py"],
        {"class": "user_reported", "note": "used while editing active.py"},
    )
    assert usage["used_paths"] == [{"path": "dep00.py", "sha256": dep["sha256"]}]
    with pytest.raises(library.LibraryError) as duplicate:
        library.record_usage(
            str(root),
            packet["packet_id"],
            ["dep00.py"],
            {"class": "user_reported", "note": "duplicate report"},
        )
    assert duplicate.value.http_status == 409
    next_packet = library.query(str(root), "run", active_path="active.py")
    dep_after = next(
        item for item in next_packet["items"] if item["path"] == "dep00.py"
    )
    history = dep_after["historical_packet_evidence"]["items"]
    assert any(item["evidence_class"] == "user_reported" for item in history)


def test_active_path_expands_past_normal_limit_only_to_verified_neighbors(
    tmp_path, monkeypatch
):
    root = _repo(tmp_path)
    (root / "active.py").write_text(
        "import dep00\n# use route semantic needle\n", encoding="utf-8"
    )
    for index in range(12):
        (root / f"dep{index:02}.py").write_text(
            f"# route semantic needle {index}\n", encoding="utf-8"
        )
    (root / "unrelated.py").write_text(
        "# route semantic needle route semantic needle\n", encoding="utf-8"
    )
    _install_graph(monkeypatch, root)
    _build(root)

    first_page = library.query(
        str(root), "route semantic needle", active_path="active.py", limit=5
    )
    assert len(first_page["items"]) < 13
    assert first_page["next_offset"] is not None
    assert first_page["omitted_count"] > 0
    packet = library.query(
        str(root),
        "route semantic needle",
        active_path="active.py",
        limit=5,
        max_bytes=library.MAX_PACKET_BYTES,
    )
    paths = {item["path"] for item in packet["items"]}
    assert paths == {"active.py", *(f"dep{index:02}.py" for index in range(12))}
    assert "unrelated.py" not in paths
    assert packet["normal_limit"] == 5
    assert packet["effective_limit"] == 13
    assert packet["dependency_manifest"]["outgoing_edge_count"] == 12
    assert packet["dependency_manifest"]["eligible_path_count"] == 13
    assert packet["dependency_manifest"]["expansion_basis"].startswith(
        "current_hash_bound_static_edges"
    )
    assert packet["next_offset"] is None


def test_unsupported_sources_remain_visible_with_unknown_coverage(tmp_path):
    root = _repo(tmp_path)
    (root / "active.py").write_text("def f(): return 1\n", encoding="utf-8")
    (root / "Deploy-Shield.sh").write_text("#!/bin/sh\necho shield\n", encoding="utf-8")
    (root / "server.ps1").write_text("Write-Output 'shield'\n", encoding="utf-8")
    (root / "ui").mkdir()
    (root / "ui" / "index.html").write_text("<main>Shield</main>\n", encoding="utf-8")
    (root / "ui" / "style.css").write_text("body { color: navy; }\n", encoding="utf-8")
    (root / "large.py").write_bytes(b"x" * (library.MAX_FILE_BYTES + 1))
    (root / "binary.py").write_bytes(b"x\x00y")
    (root / "node_modules").mkdir()
    (root / "node_modules" / "third_party.py").write_text(
        "secret dependency", encoding="utf-8"
    )
    private = root / ".agents" / "private.md"
    private.write_text("private", encoding="utf-8")
    outside = tmp_path / "outside.py"
    outside.write_text("outside", encoding="utf-8")
    (root / "linked.py").symlink_to(outside)

    preview, _ = _build(root)
    assert preview["source_count"] == 7
    assert preview["skipped"]["coverage_unknown"] == 2
    assert preview["skipped"]["dependency_or_environment"] >= 1
    assert preview["skipped"]["symbolic_link"] == 1
    for path, content_state in (("large.py", "oversized"), ("binary.py", "binary")):
        result = library.dossier(str(root), path)
        assert result["content_state"] == content_state
        assert result["sha256"] is None
        assert "content" not in result
        assert result["source_excerpts"] == []
        assert result["freshness"] == "unknown_content_coverage"
        assert (
            "coverage are unknown" in result["summary"]
            or "coverage is unknown" in result["summary"]
        )
    for path in ("ui/index.html", "ui/style.css"):
        result = library.dossier(str(root), path)
        assert result["graph_member"] is False
        assert result["analysis_coverage"]["state"] == "unsupported"
        assert result["content_state"] == "stored"
    for path in ("Deploy-Shield.sh", "server.ps1"):
        result = library.dossier(str(root), path)
        assert result["graph_member"] is False
        assert result["analysis_coverage"]["state"] == "unknown"
        assert result["content_state"] == "stored"


def test_preview_ack_and_live_source_hashes_refuse_drift(tmp_path):
    root = _repo(tmp_path)
    (root / "main.py").write_text("def main(): return 1\n", encoding="utf-8")
    preview = library.preview_build(str(root))
    (root / "main.py").write_text("def main(): return 2\n", encoding="utf-8")
    with pytest.raises(library.LibraryError) as changed:
        library.apply_build(str(root), preview, preview["preview_id"])
    assert changed.value.http_status == 409
    assert library.inspect(str(root))["database_state"] == "absent"

    _, _ = _build(root)
    (root / "main.py").write_text("def main(): return 3\n", encoding="utf-8")
    with pytest.raises(library.LibraryError) as stale:
        library.dossier(str(root), "main.py")
    assert stale.value.http_status == 409
    with pytest.raises(library.LibraryError) as stale_active:
        library.query(str(root), "main", active_path="main.py")
    assert stale_active.value.http_status == 409
    (root / "main.py").unlink()
    with pytest.raises(library.LibraryError) as removed:
        library.dossier(str(root), "main.py")
    assert removed.value.http_status == 409


def test_same_database_copy_is_not_claimed_by_another_repository(tmp_path):
    first = _repo(tmp_path, "first")
    second = _repo(tmp_path, "second")
    (first / "main.py").write_text("def main(): return 1\n", encoding="utf-8")
    _build(first)
    destination = second / ".agents" / "library"
    destination.mkdir(mode=0o700)
    shutil.copyfile(
        first / ".agents" / "library" / "repository.sqlite3",
        destination / "repository.sqlite3",
    )
    with pytest.raises(library.LibraryError) as foreign:
        library.preview_build(str(second))
    assert foreign.value.http_status == 409
    assert library.inspect(str(second))["database_state"] == "unrecognized"


def test_dossier_preserves_packet_history_for_prior_source_hashes(tmp_path):
    root = _repo(tmp_path)
    source = root / "main.py"
    source.write_text("def main(): return 'before'\n", encoding="utf-8")
    _build(root)
    old_packet = library.query(str(root), "main")
    old_hash = old_packet["items"][0]["sha256"]
    source.write_text("def main(): return 'after'\n", encoding="utf-8")
    _build(root)

    current = library.dossier(str(root), "main.py")
    assert current["sha256"] != old_hash
    history = current["historical_packet_evidence"]
    assert any(item["source_sha256"] == old_hash for item in history["items"])
    assert all(
        item["claim_boundary"] == "delivery_is_not_usage; usage_is_explicit_report_only"
        for item in history["items"]
    )


def test_actual_source_graph_static_dependencies_rea_dossiers_and_source_readback(
    tmp_path, monkeypatch
):
    root = _repo(tmp_path)
    (root / "main.py").write_text(
        "".join(
            f"from dep{index:02} import run as run{index:02}\n" for index in range(12)
        )
        + "def main():\n    return ["
        + ", ".join(f"run{index:02}()" for index in range(12))
        + "]\n",
        encoding="utf-8",
    )
    for index in range(12):
        (root / f"dep{index:02}.py").write_text(
            f"def run():\n    return {index}\n", encoding="utf-8"
        )
    (root / "main.js").write_text(
        "export async function load(){ return "
        "fetch('https://example.test/api/items'); }\n"
        "load();\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(
        library.source_graph, "CACHE_DIR", tmp_path / "source-graph-cache"
    )
    graph = library.source_graph.analyze(str(root), ".")
    assert graph["freshness"] == "current"
    assert graph["status"] in {"ready", "partial"}
    assert sum(1 for edge in graph["edges"] if edge.get("confidence") == "static") >= 12

    _build(root)
    state_dir = tmp_path / "owner-state"
    state_dir.mkdir()
    (state_dir / "config.json").write_text(
        json.dumps({"repository-library-mode": "auto"}), encoding="utf-8"
    )
    (root / ".agents" / "shield_config.json").write_text(
        json.dumps({"repository_library_mode": "auto"}), encoding="utf-8"
    )
    monkeypatch.setenv("ANISGUARD_STATE_DIR", str(state_dir))
    monkeypatch.setenv("ANISGUARD_USER_HOME", str(tmp_path / "owner-home"))
    main_hash = hashlib.sha256((root / "main.py").read_bytes()).hexdigest()
    prepared = prepare_relation_scope(
        str(root), [{"path": "main.py", "sha256": main_hash}], max_paths=12
    )
    assert prepared["status"] == "ready"
    assert prepared["relation_scope"]["freshness"] == "current"
    assert prepared["relation_scope"]["coverage"]["state"] == "partial"
    assert prepared["relation_scope"]["coverage"]["completeness"] == "partial"
    assert len(prepared["relation_scope"]["paths"]) <= 12
    assert prepared["relation_scope"]["locator_coverage"]
    assert all(
        set(edge)
        == {"source_path", "source_sha256", "target_path", "target_sha256", "kind"}
        for edge in prepared["source_plan"]["relations"]
    )
    validated_plan = _validated_source_plan(prepared["source_plan"], None)
    assert validated_plan == prepared["source_plan"]
    assert all(anchor["required"] is True for anchor in validated_plan["anchors"])
    assert all(anchor["line_start"] > 0 for anchor in validated_plan["anchors"])
    callee_paths = {
        anchor["path"]
        for anchor in validated_plan["anchors"]
        if anchor["role"] == "callee"
    }
    called_targets = {
        relation["target_path"]
        for relation in prepared["relation_scope"]["relations"]
        if relation["kind"] == "calls"
    }
    assert callee_paths == called_targets
    assert callee_paths
    assert callee_paths <= {f"dep{index:02}.py" for index in range(12)}
    assert not any(
        item.get("role") == "callee" for item in prepared["missing_locators"]
    )
    assert {anchor["path"] for anchor in validated_plan["anchors"]} == {
        path["path"]
        for path in prepared["relation_scope"]["paths"]
        if path["path"]
        in {edge["source_path"] for edge in prepared["source_plan"]["relations"]}
        | {edge["target_path"] for edge in prepared["source_plan"]["relations"]}
    }
    with pytest.raises(library.LibraryError, match="smaller than its seed"):
        library.relation_scope(
            str(root),
            [
                {"path": "main.py", "sha256": main_hash},
                {
                    "path": "dep00.py",
                    "sha256": hashlib.sha256(
                        (root / "dep00.py").read_bytes()
                    ).hexdigest(),
                },
            ],
            max_paths=1,
        )
    bounded = library.relation_scope(
        str(root),
        [{"path": "main.py", "sha256": main_hash}],
        max_paths=2,
        max_depth=1,
    )
    assert len(bounded["paths"]) == 2
    assert bounded["coverage"]["state"] == "partial"
    assert bounded["coverage"]["omitted_paths"] > 0

    packet = library.query(
        str(root),
        "dependency run",
        active_path="main.py",
        limit=5,
        max_bytes=library.MAX_PACKET_BYTES,
    )
    paths = {item["path"] for item in packet["items"]}
    assert paths == {"main.py", *(f"dep{index:02}.py" for index in range(12))}
    assert packet["effective_limit"] == 13
    assert all(item["graph_member"] for item in packet["items"])

    js_dossier = library.dossier(str(root), "main.js")
    assert js_dossier["graph_member"] is True
    assert js_dossier["analysis_coverage"]["state"] == "source_manifest_member"
    assert js_dossier["derived_packet_coverage"]["state"] == "recorded_for_path"
    assert all(row["runtime_use"] is False for row in js_dossier["derived_packets"])
    locator = next(row for row in js_dossier["source_locators"] if row.get("line"))
    readback = library.source_graph.read_source(
        str(root), locator["path"], locator["sha256"], locator["line"], "."
    )
    assert readback["sha256"] == js_dossier["sha256"]
    assert readback["path"] == "main.js"


def test_relation_plan_anchors_the_exact_called_symbol_not_first_declaration(
    tmp_path, monkeypatch
):
    root = _repo(tmp_path)
    (root / "main.py").write_text(
        "from endpoint import actual\n\ndef caller():\n    return actual()\n",
        encoding="utf-8",
    )
    endpoint = (
        "def unrelated():\n    return 0\n"
        + "\n" * 300
        + ("def actual():\n    return 42\n")
    )
    (root / "endpoint.py").write_text(endpoint, encoding="utf-8")
    monkeypatch.setattr(
        library.source_graph, "CACHE_DIR", tmp_path / "source-graph-cache"
    )
    graph = library.source_graph.analyze(str(root), ".")
    actual = next(
        node
        for node in graph["nodes"]
        if node.get("path") == "endpoint.py"
        and node.get("kind") == "symbol"
        and node.get("label") == "actual"
    )
    assert any(
        edge.get("kind") == "calls" and edge.get("target") == actual["id"]
        for edge in graph["edges"]
    )
    _build(root)

    state_dir = tmp_path / "owner-state"
    state_dir.mkdir()
    (state_dir / "config.json").write_text(
        json.dumps({"repository-library-mode": "auto"}), encoding="utf-8"
    )
    (root / ".agents" / "shield_config.json").write_text(
        json.dumps({"repository_library_mode": "auto"}), encoding="utf-8"
    )
    monkeypatch.setenv("ANISGUARD_STATE_DIR", str(state_dir))
    monkeypatch.setenv("ANISGUARD_USER_HOME", str(tmp_path / "owner-home"))
    seed_hash = hashlib.sha256((root / "main.py").read_bytes()).hexdigest()
    prepared = prepare_relation_scope(
        str(root), [{"path": "main.py", "sha256": seed_hash}]
    )
    plan = _validated_source_plan(prepared["source_plan"], None)
    exact = [
        anchor
        for anchor in plan["anchors"]
        if anchor["path"] == "endpoint.py" and anchor["role"] == "callee"
    ]
    assert any(
        anchor["line_start"] == 303
        and anchor["line_end"] == 304
        and anchor["required"] is True
        for anchor in exact
    )
    assert not any(anchor["line_start"] == 1 for anchor in exact)
    relation = next(
        item
        for item in prepared["relation_scope"]["relations"]
        if item["target_path"] == "endpoint.py" and item["kind"] == "calls"
    )
    target_locator = next(
        evidence
        for evidence in relation["evidence"]
        if evidence.get("locator_type") == "target_declaration"
    )
    assert target_locator["name"] == "actual"
    assert target_locator["line"] == 303 and target_locator["end_line"] == 304


def test_research_register_labels_and_history_intent(tmp_path):
    root = _repo(tmp_path)
    (root / "docs" / "research" / "reference-source-20261010" / "vendor").mkdir(
        parents=True
    )
    (root / "docs" / "research" / "evidence").mkdir()
    (root / "docs" / "research" / "current-plan.md").write_text(
        "# Current plan needle\n\nLibrary review needle.\n", encoding="utf-8"
    )
    (root / "docs" / "research" / "old-plan.md").write_text(
        "# Old plan needle\n\nLibrary review needle.\n", encoding="utf-8"
    )
    (root / "docs" / "research" / "reference-source-20261010" / "README.md").write_text(
        "# Reference list\n", encoding="utf-8"
    )
    (
        root / "docs" / "research" / "reference-source-20261010" / "vendor" / "copy.md"
    ).write_text("# Vendor copy needle\n", encoding="utf-8")
    (root / "docs" / "research" / "evidence" / "raw.md").write_text(
        "# Raw evidence needle\n", encoding="utf-8"
    )
    (root / "docs" / "ANISGUARD_DOCUMENT_REGISTER.md").write_text(
        "| Document | Role | Purpose | Authority |\n"
        "| --- | --- | --- | --- |\n"
        "| `docs/research/current-plan.md` | `current_plan` | "
        "current review | ledger |\n"
        "| `docs/research/old-plan.md` | `historical_evidence` | old review | none |\n",
        encoding="utf-8",
    )
    _build(root)
    current = library.dossier(str(root), "docs/research/current-plan.md")
    old = library.dossier(str(root), "docs/research/old-plan.md")
    assert (
        current["document_classification"]["currentness"]
        == "current_document_role_not_capability_state"
    )
    assert old["document_classification"]["currentness"] == "historical_evidence"
    packet = library.query(str(root), "library review")
    assert "docs/research/current-plan.md" in {item["path"] for item in packet["items"]}
    assert "docs/research/old-plan.md" not in {item["path"] for item in packet["items"]}
    historical = library.query(str(root), "old library review")
    assert "docs/research/old-plan.md" in {item["path"] for item in historical["items"]}
    assert historical["historical_requested"] is True
    assert "docs/research/reference-source-20261010/README.md" in {
        item["path"] for item in library._walk_files(root)[0]
    }
    included = {item["path"] for item in library._walk_files(root)[0]}
    assert "docs/research/reference-source-20261010/vendor/copy.md" not in included
    assert "docs/research/evidence/raw.md" not in included


def test_library_lock_refuses_contention_without_waiting(tmp_path):
    root = _repo(tmp_path)
    (root / "main.py").write_text("def main(): return 1\n", encoding="utf-8")
    _build(root)
    with library._library_directory(root) as library_fd:
        lock_fd = os.open(".repository-library.lock", os.O_RDWR, dir_fd=library_fd)
        try:
            fcntl.flock(lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            with pytest.raises(library.LibraryError) as busy:
                library.query(str(root), "main")
            assert busy.value.http_status == 503
            assert "busy" in str(busy.value)
        finally:
            fcntl.flock(lock_fd, fcntl.LOCK_UN)
            os.close(lock_fd)


def test_graph_snapshot_reports_busy_without_waiting_for_source_graph_analysis(
    tmp_path,
):
    root = _repo(tmp_path)
    lock = library.source_graph._lock(root)
    locked = threading.Event()
    release = threading.Event()

    def hold_graph_lock():
        with lock:
            locked.set()
            release.wait(timeout=2)

    worker = threading.Thread(target=hold_graph_lock)
    worker.start()
    assert locked.wait(timeout=1)
    try:
        result = library._graph_snapshot(root)
        assert result["state"] == "unavailable"
        assert result["unknown_reason"] == "graph_busy"
    finally:
        release.set()
        worker.join(timeout=2)
        assert not worker.is_alive()


def test_aggregate_content_budget_refuses_inventory_before_reading_or_database_write(
    tmp_path, monkeypatch
):
    root = _repo(tmp_path)
    (root / "a.py").write_bytes(b"1234")
    (root / "b.md").write_bytes(b"5678")
    monkeypatch.setattr(library, "MAX_TOTAL_CONTENT_BYTES", 5)
    monkeypatch.setattr(
        library,
        "_safe_read",
        lambda *_args, **_kwargs: pytest.fail(
            "aggregate limit must precede body reads"
        ),
    )

    with pytest.raises(library.LibraryError) as over_budget:
        library.preview_build(str(root))

    assert over_budget.value.http_status == 413
    assert "aggregate content budget" in str(over_budget.value)
    inspected = library.inspect(str(root))
    assert inspected["database_state"] == "absent"
    assert inspected["limits"]["max_aggregate_content_bytes"] == 5


def test_repository_library_refuses_unsupported_platform_explicitly(
    tmp_path, monkeypatch
):
    monkeypatch.setattr(library, "_PLATFORM_SUPPORTED", False)
    with pytest.raises(library.LibraryError) as unsupported:
        library.inspect(str(tmp_path))
    assert unsupported.value.http_status == 501
    assert "requires Linux" in str(unsupported.value)


def test_incremental_rebuild_reuses_unchanged_and_excludes_deleted_path(
    tmp_path, monkeypatch
):
    root = _repo(tmp_path)
    (root / "unchanged.md").write_text(
        "# Keep\n\nStable invariant specification.\n", encoding="utf-8"
    )
    (root / "changed.md").write_text("# Old\n\nInitial version.\n", encoding="utf-8")
    (root / "obsolete.md").write_text(
        "# Gone\n\nZirconium retired module token.\n", encoding="utf-8"
    )

    first = library.preview_build(str(root))
    library.apply_build(str(root), first, first["preview_id"])

    (root / "changed.md").write_text("# New\n\nUpdated revision.\n", encoding="utf-8")
    (root / "obsolete.md").unlink()

    summarized = []
    compressed_inputs = []
    orig_summary = library._markdown_summary
    orig_compress = library.zlib.compress

    def track_summary(text: str):
        summarized.append(text)
        return orig_summary(text)

    def track_compress(data: bytes, level: int = 6):
        compressed_inputs.append(data)
        return orig_compress(data, level=level)

    monkeypatch.setattr(library, "_markdown_summary", track_summary)
    monkeypatch.setattr(library.zlib, "compress", track_compress)

    second = library.preview_build(str(root))
    applied = library.apply_build(str(root), second, second["preview_id"])
    assert applied["status"] == "applied"
    assert not any("Stable invariant specification." in item for item in summarized)
    assert not any(
        b"Stable invariant specification." in raw for raw in compressed_inputs
    )
    assert any("Updated revision." in item for item in summarized)

    kept = library.dossier(str(root), "unchanged.md")
    assert "Stable invariant specification." in kept["summary"]
    with pytest.raises(library.LibraryError) as deleted_err:
        library.dossier(str(root), "obsolete.md")
    assert deleted_err.value.http_status == 404
    fts_hits = library.query(str(root), "Zirconium retired")["items"]
    assert all(item["path"] != "obsolete.md" for item in fts_hits)


def test_dossier_includes_bounded_git_cochanges_and_fails_soft(tmp_path, monkeypatch):
    import subprocess

    root = tmp_path / "gitrepo"
    (root / ".agents").mkdir(parents=True)
    subprocess.run(["git", "init", str(root)], check=True, capture_output=True)
    subprocess.run(
        ["git", "-C", str(root), "config", "user.email", "test@example.com"],
        check=True,
        capture_output=True,
    )
    subprocess.run(
        ["git", "-C", str(root), "config", "user.name", "Test"],
        check=True,
        capture_output=True,
    )
    (root / "alpha.py").write_text("VALUE = 1\n", encoding="utf-8")
    (root / "beta.py").write_text("BETA = 1\n", encoding="utf-8")
    subprocess.run(
        ["git", "-C", str(root), "add", "alpha.py", "beta.py"],
        check=True,
        capture_output=True,
    )
    subprocess.run(
        ["git", "-C", str(root), "commit", "-m", "init"],
        check=True,
        capture_output=True,
    )
    (root / "alpha.py").write_text("VALUE = 2\n", encoding="utf-8")
    (root / "beta.py").write_text("BETA = 2\n", encoding="utf-8")
    subprocess.run(
        ["git", "-C", str(root), "add", "alpha.py", "beta.py"],
        check=True,
        capture_output=True,
    )
    subprocess.run(
        ["git", "-C", str(root), "commit", "-m", "pair"],
        check=True,
        capture_output=True,
    )

    preview = library.preview_build(str(root))
    library.apply_build(str(root), preview, preview["preview_id"])
    dossier = library.dossier(str(root), "alpha.py")
    assert dossier["cochanges"] == [
        {
            "path": "beta.py",
            "cochange_count": 2,
            "provenance": "git_history_statistical_cochange",
        }
    ]

    def timeout_run(*_args, **_kwargs):
        raise subprocess.TimeoutExpired("git", 0.18)

    monkeypatch.setattr(library.subprocess, "run", timeout_run)
    degraded = library.dossier(str(root), "alpha.py")
    assert degraded["cochanges"] == []
