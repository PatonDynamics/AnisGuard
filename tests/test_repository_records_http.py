"""Real HTTP and native repository-record browse/review/save/recall checks."""

import hashlib
import json
import os
import threading
import urllib.error
import urllib.parse
import urllib.request

import pytest

import conversation_insights
import memory_lifecycle
import server as srv
from anisguard.platform import repository_records


@pytest.fixture
def records_http(tmp_path, monkeypatch, experimental_core_binary):
    native = experimental_core_binary
    assert native.is_file(), "The qualified native candidate is required"
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("ANISGUARD_USER_HOME", str(home))
    monkeypatch.setenv("ANISGUARD_GLOBAL_MEMORY_ROOT", str(home / "global"))
    binary_name = "gem-core.exe" if os.name == "nt" else "gem-core"
    exe_dir = native.parent
    if native.name != binary_name:
        exe_dir = tmp_path / "native-bin"
        exe_dir.mkdir()
        os.link(native, exe_dir / binary_name)
    monkeypatch.setattr(srv, "_exe_dir", lambda: str(exe_dir))
    assert srv.ShieldProHandler._repository_records_binary().samefile(native), (
        "The HTTP handler must select the configured native test candidate"
    )
    httpd = srv.ForkingHTTPServer(("localhost", 0), srv.ShieldProHandler)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    yield f"http://localhost:{httpd.server_address[1]}"
    httpd.shutdown()
    httpd.server_close()
    thread.join(timeout=2)


@pytest.fixture
def repo(tmp_path):
    root = tmp_path / "selected repo"
    memory = root / ".agents/memory"
    memory.mkdir(parents=True)
    (root / ".agents/shield_config.json").write_text(
        json.dumps({"repository_library_mode": "off"})
    )
    (memory / "core_memory.md").write_text(
        "## Local policy\n- Kind: decision\n"
        "- Summary: Keep the existing renderer.\n- Temporal-status: active\n"
    )
    (memory / "episodic_memory.md").write_text("# Episodic Memory\n")
    (memory / "archival_memory.md").write_text(
        "### Archived decision\n- Summary: Previous local renderer.\n"
        "- Temporal-status: archived\n"
    )
    return root


def request(base, path, payload=None, *, token=True):
    if payload is None:
        req = urllib.request.Request(base + path)
    else:
        headers = {"Content-Type": "application/json"}
        if token:
            headers["X-AnisGuard-Token"] = srv.API_TOKEN
        req = urllib.request.Request(
            base + path,
            data=json.dumps(payload).encode(),
            headers=headers,
            method="POST",
        )
    try:
        with urllib.request.urlopen(req, timeout=30) as response:
            return response.status, json.load(response)
    except urllib.error.HTTPError as error:
        return error.code, json.load(error)


def browse(base, repo, **options):
    return request(
        base,
        "/api/repository-records?"
        + urllib.parse.urlencode({"repo_scope": str(repo), **options}),
    )


def note():
    return {
        "kind": "decision",
        "summary": "Use the local renderer ONLY IF it is available.",
        "evidence": "EXCEPTION: preserve the remote path if local rendering fails.",
        "confidence": "verified",
        "next_step": "Verify the selected renderer.",
        "reviewer": "actual test owner",
    }


def preview(base, repo, value=None):
    return request(
        base,
        "/api/repository-records/preview",
        {"repo_scope": str(repo), "note": note() if value is None else value},
    )


def test_browse_detail_page_hashes_and_scope_are_real(records_http, repo):
    status, listing = browse(records_http, repo, limit=1)
    assert status == 200
    assert listing["memory_enabled"] is True
    assert listing["source_library_controls_independent"] is True
    assert listing["omitted_count"] > 0
    assert listing["next_offset"] == 1
    row = listing["records"][0]
    path = repo / row["source"]["path"]
    assert row["source"]["sha256"] == hashlib.sha256(path.read_bytes()).hexdigest()
    params = {
        "repo_scope": str(repo),
        "tier": row["tier"],
        "record_id": row["record_id"],
        "record_sha256": row["sha256"],
        "source_sha256": row["source"]["sha256"],
    }
    status, selected = request(
        records_http, "/api/repository-records/detail?" + urllib.parse.urlencode(params)
    )
    assert status == 200
    assert "Keep the existing renderer" in selected["record"]["content"]
    path.write_text(path.read_text() + "\nOwner correction\n")
    assert (
        request(
            records_http,
            "/api/repository-records/detail?" + urllib.parse.urlencode(params),
        )[0]
        == 400
    )
    assert (
        request(
            records_http,
            "/api/repository-records/detail?"
            + urllib.parse.urlencode({"repo_scope": str(repo), "path": "/etc/passwd"}),
        )[0]
        == 400
    )


def test_explicit_note_roundtrip_native_recall_and_idempotent_retry(records_http, repo):
    config = repo / ".agents/shield_config.json"
    before = config.read_bytes()
    status, proposed = preview(records_http, repo)
    assert status == 200
    review = proposed["preview"]
    payload = {
        "repo_scope": str(repo),
        "preview": review,
        "preview_ack": review["preview_id"],
    }
    status, applied = request(records_http, "/api/repository-records/apply", payload)
    assert status == 200 and applied["result"]["repository_memory_written"] is True
    assert applied["result"]["native_acknowledgement"]["operation_success"] is True
    status, recalled = request(
        records_http,
        "/api/repository-records/query",
        {"repo_scope": str(repo), "query": "local renderer", "tier": "episodic"},
    )
    assert status == 200
    assert note()["summary"] in recalled["native_result"]
    assert note()["evidence"] in recalled["native_result"]
    assert config.read_bytes() == before
    status, repeated = request(records_http, "/api/repository-records/apply", payload)
    assert status == 200 and repeated["result"]["changed"] is False
    assert repeated["result"]["durable_equivalence"] is True


def test_ordinary_browse_review_save_query_and_durable_detail(
    records_http, repo, record_property
):
    """Exercise the existing notes workflow with one authored benign note."""
    config = repo / ".agents/shield_config.json"
    source = repo / "renderer.py"
    source.write_text("def render_local():\n    return 'local renderer'\n")
    memory = repo / ".agents/memory"
    preserved = {
        path: path.read_bytes()
        for path in (
            config,
            source,
            memory / "core_memory.md",
            memory / "archival_memory.md",
        )
    }
    status, before = browse(records_http, repo)
    assert status == 200 and before["memory_enabled"] is True
    assert before["total_count"] == 2
    assert {item["tier"] for item in before["records"]} == {"core", "archival"}
    episodic_before = (memory / "episodic_memory.md").read_bytes()

    value = note()
    status, proposed = preview(records_http, repo, value)
    assert status == 200
    reviewed = proposed["preview"]
    assert reviewed["reviewer"] == value["reviewer"]
    assert reviewed["review_required"] is True
    assert reviewed["arguments"] == {
        key: text for key, text in value.items() if key != "reviewer"
    } | {"repo_scope": str(repo)}
    assert (memory / "episodic_memory.md").read_bytes() == episodic_before
    payload = {
        "repo_scope": str(repo),
        "preview": reviewed,
        "preview_ack": reviewed["preview_id"],
    }
    status, response = request(records_http, "/api/repository-records/apply", payload)
    assert status == 200 and response["success"] is True
    applied = response["result"]
    assert applied["repository_memory_written"] is True
    acknowledgement = applied["native_acknowledgement"]
    assert acknowledgement["repo_scope"] == str(repo)
    assert acknowledgement["operation"] == "record_memory_checkpoint"
    assert acknowledgement["operation_success"] is True
    receipt_path = repo / ".agents/working/receipts" / (applied["receipt_id"] + ".json")
    receipt = json.loads(receipt_path.read_text())
    assert receipt["state"] == "applied"
    assert receipt["reviewer"] == value["reviewer"]
    assert receipt["native_call"]["arguments"] == reviewed["arguments"]

    status, listing = browse(
        records_http, repo, tier="episodic", kind="decision", status="active"
    )
    assert status == 200 and listing["total_count"] == 1
    saved = listing["records"][0]
    assert saved["durable"] is True and saved["summary"] == value["summary"]
    params = urllib.parse.urlencode(
        {
            "repo_scope": str(repo),
            "tier": saved["tier"],
            "record_id": saved["record_id"],
            "record_sha256": saved["sha256"],
            "source_sha256": saved["source"]["sha256"],
        }
    )
    status, detail = request(records_http, "/api/repository-records/detail?" + params)
    assert status == 200
    body = detail["record"]["content"]
    for field, key in (
        ("Kind", "kind"),
        ("Summary", "summary"),
        ("Evidence", "evidence"),
        ("Confidence", "confidence"),
        ("Next-step", "next_step"),
    ):
        assert f"- {field}: {value[key]}\n" in body
    assert detail["record"]["source"] == saved["source"]
    status, recalled = request(
        records_http,
        "/api/repository-records/query",
        {"repo_scope": str(repo), "query": "local renderer", "tier": "episodic"},
    )
    assert status == 200
    assert recalled["native_acknowledgement"]["operation_success"] is True
    assert recalled["native_acknowledgement"]["repo_scope"] == str(repo)
    assert saved["record_id"] in {item["record_id"] for item in recalled["records"]}
    for key in ("summary", "evidence", "next_step"):
        assert value[key] in recalled["native_result"]

    saved_bytes = (memory / "episodic_memory.md").read_bytes()
    status, retried = request(records_http, "/api/repository-records/apply", payload)
    assert status == 200 and retried["result"]["changed"] is False
    assert retried["result"]["durable_equivalence"] is True
    assert (memory / "episodic_memory.md").read_bytes() == saved_bytes
    assert all(path.read_bytes() == content for path, content in preserved.items())
    record_property("repo_scope", str(repo))
    record_property("preview_id", reviewed["preview_id"])
    record_property("receipt_id", applied["receipt_id"])
    record_property("native_save_acknowledgement", json.dumps(acknowledgement))
    record_property("saved_record_locator", json.dumps(saved))
    record_property(
        "native_query_acknowledgement",
        json.dumps(recalled["native_acknowledgement"]),
    )
    record_property(
        "preserved_source_sha256",
        json.dumps(
            {
                str(path.relative_to(repo)): hashlib.sha256(content).hexdigest()
                for path, content in preserved.items()
            }
        ),
    )


def test_review_ack_tampering_scope_and_source_drift_refuse_before_write(
    records_http, repo, tmp_path
):
    _, proposed = preview(records_http, repo)
    review = proposed["preview"]
    changed = json.loads(json.dumps(review))
    changed["arguments"]["summary"] = "Unreviewed replacement"
    endpoint = "/api/repository-records/apply"
    payload = {
        "repo_scope": str(repo),
        "preview": changed,
        "preview_ack": review["preview_id"],
    }
    assert request(records_http, endpoint, payload)[0] == 400
    payload["preview"] = review
    payload["preview_ack"] = "wrong"
    assert request(records_http, endpoint, payload)[0] == 400
    payload["preview_ack"] = review["preview_id"]
    payload["repo_scope"] = str(tmp_path)
    assert request(records_http, endpoint, payload)[0] == 400
    payload["repo_scope"] = str(repo)
    episodic = repo / ".agents/memory/episodic_memory.md"
    episodic.write_text(episodic.read_text() + "Changed after review\n")
    before = episodic.read_bytes()
    assert request(records_http, endpoint, payload)[0] == 400
    assert episodic.read_bytes() == before


def test_limits_auth_symlinks_and_arbitrary_binary_are_refused(
    records_http, repo, tmp_path
):
    too_long = note() | {"summary": "x" * 501}
    status, rejected = preview(records_http, repo, too_long)
    assert status == 400 and "capacity" in rejected["error"]
    assert too_long["summary"] == "x" * 501
    assert (
        request(
            records_http,
            "/api/repository-records/preview",
            {"repo_scope": str(repo), "note": note()},
            token=False,
        )[0]
        == 403
    )
    assert (
        request(
            records_http,
            "/api/repository-records/query",
            {"repo_scope": str(repo), "query": "renderer", "binary_path": "/bin/echo"},
        )[0]
        == 400
    )
    alias = tmp_path / "alias"
    alias.symlink_to(repo, target_is_directory=True)
    assert browse(records_http, alias)[0] == 400
    path = repo / ".agents/memory/core_memory.md"
    content = path.read_bytes()
    path.unlink()
    target = tmp_path / "outside.md"
    target.write_bytes(content)
    path.symlink_to(target)
    assert browse(records_http, repo)[0] == 400


def test_pending_candidate_detail_preserves_authentic_full_provenance(
    records_http, repo, tmp_path
):
    source = tmp_path / "reviewed-source.txt"
    source.write_text("Owner: keep the full condition and exception.\n")
    raw = {
        "source": {
            "path": str(source),
            "kind": "chat_export",
            "observed_at": "2026-10-23T10:00:00Z",
            "locators": ["owner:message-1"],
        },
        "review": {
            "owner_reviewed": True,
            "reviewer": "actual test owner",
            "reviewed_at": "2026-10-23T11:00:00Z",
        },
        "insights": [
            {
                "id": "pending-goal",
                "type": "hypothesis",
                "scope": "repository",
                "summary": "Preserve this goal ONLY IF the owner selects it.",
                "details": "EXCEPTION: do not infer a general preference.",
            }
        ],
    }
    proposed = conversation_insights.preview_import(repo, raw)
    conversation_insights.apply_import(repo, proposed, proposed["preview_id"])
    status, listing = browse(records_http, repo, include_pending="true")
    assert status == 200 and listing["pending_total_count"] == 1
    candidate = listing["pending_candidates"][0]
    assert candidate["durable"] is False
    params = urllib.parse.urlencode(
        {"repo_scope": str(repo), "candidate_id": candidate["candidate_id"]}
    )
    status, selected = request(records_http, "/api/repository-records/detail?" + params)
    assert status == 200 and selected["durable"] is False
    assert selected["reviewed_candidate"]["source"]["source_locators"] == [
        "owner:message-1"
    ]
    assert (
        selected["reviewed_candidate"]["insights"][0]["details"]
        == raw["insights"][0]["details"]
    )


def test_archival_tier_query_and_get_query_filtering(records_http, repo):
    status, filtered = browse(records_http, repo, query="Previous")
    assert status == 200
    assert filtered["total_count"] == 1
    assert filtered["records"][0]["tier"] == "archival"
    assert "Previous local renderer" in filtered["records"][0]["summary"]

    status, archival_recalled = request(
        records_http,
        "/api/repository-records/query",
        {"repo_scope": str(repo), "query": "renderer", "tier": "archival"},
    )
    assert status == 200
    assert archival_recalled["native_acknowledgement"]["operation_success"] is True
    assert archival_recalled["native_acknowledgement"]["repo_scope"] == str(repo)
    assert len(archival_recalled["records"]) >= 1
    assert any(
        "Previous local renderer" in rec["summary"]
        for rec in archival_recalled["records"]
    )


def test_realistic_archive_browse_and_detail_do_not_inherit_mutation_size_cap(
    records_http, repo
):
    archive = repo / ".agents/memory/archival_memory.md"
    content = (
        "".join(
            f"### Archived decision {i}\n- Kind: decision\n"
            f"- Summary: Preserved decision {i}.\n- Temporal-status: archived\n"
            f"- Evidence: {'x' * 1200}\n\n"
            for i in range(250)
        )
        + "### Archived late decision\n- Summary: Large archive late marker.\n"
        "- Temporal-status: archived\n"
    )
    archive.write_text(content)
    original = archive.read_bytes()
    maximum = memory_lifecycle.load_memory_lifecycle_contract()["limits"][
        "maximum_file_bytes"
    ]
    assert len(original) > maximum
    with pytest.raises(memory_lifecycle.MemoryLifecycleError, match="size cap"):
        memory_lifecycle._read_regular(archive, maximum, "mutation source")

    status, listing = browse(records_http, repo, limit=3)
    assert status == 200
    assert len(listing["records"]) == 3
    assert listing["next_offset"] == 3
    assert listing["source_hashes"]["archival"] == hashlib.sha256(original).hexdigest()
    status, filtered = browse(
        records_http, repo, tier="archival", query="Large archive late marker"
    )
    assert status == 200 and filtered["total_count"] == 1
    record = filtered["records"][0]
    status, detail = request(
        records_http,
        "/api/repository-records/detail?"
        + urllib.parse.urlencode(
            {
                "repo_scope": str(repo),
                "tier": "archival",
                "record_id": record["record_id"],
                "record_sha256": record["sha256"],
                "source_sha256": record["source"]["sha256"],
            }
        ),
    )
    assert status == 200
    assert "Large archive late marker" in detail["record"]["content"]
    assert archive.read_bytes() == original


def test_records_read_limit_still_refuses_oversized_memory(repo):
    archive = repo / ".agents/memory/archival_memory.md"
    archive.write_bytes(b"x" * (4 * 1024 * 1024 + 1))
    with pytest.raises(ValueError, match="size cap|read limit"):
        repository_records.browse(str(repo), tier="archival")


@pytest.mark.parametrize("invalid", ["symlink", "non_utf8", "fifo"])
def test_records_bounded_reader_refuses_unsafe_sources(repo, invalid):
    archive = repo / ".agents/memory/archival_memory.md"
    if invalid == "symlink":
        target = archive.with_suffix(".preserved")
        archive.rename(target)
        archive.symlink_to(target)
    elif invalid == "non_utf8":
        archive.write_bytes(b"\xff")
    else:
        if not hasattr(os, "mkfifo"):
            pytest.skip("This platform has no FIFO constructor.")
        archive.rename(archive.with_suffix(".preserved"))
        os.mkfifo(archive)
    with pytest.raises(ValueError, match="regular|UTF-8"):
        repository_records._read_memory_file(archive)


def test_records_reader_refuses_path_replacement_during_read(repo, monkeypatch):
    archive = repo / ".agents/memory/archival_memory.md"
    original = archive.read_bytes()
    fstat = os.fstat
    calls = 0

    def replace_after_read(fd):
        nonlocal calls
        calls += 1
        result = fstat(fd)
        if calls == 2:
            archive.rename(archive.with_suffix(".preserved"))
            archive.write_bytes(original)
        return result

    monkeypatch.setattr(repository_records.os, "fstat", replace_after_read)
    with pytest.raises(ValueError, match="changed during the read"):
        repository_records._read_memory_file(archive)
