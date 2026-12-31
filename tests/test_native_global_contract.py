"""Existing native global review/readback and static memory write boundaries."""

from __future__ import annotations

import hashlib
import json
import os
import re
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from working_set import WorkingSetError, invoke_native_tool  # noqa: E402


def _snapshot(folder):
    return {
        str(path.relative_to(folder)): (
            path.stat().st_ino,
            hashlib.sha256(path.read_bytes()).hexdigest(),
        )
        for path in folder.rglob("*")
        if path.is_file()
    }


def _field(block, name):
    match = re.search(r"^- " + re.escape(name) + r": (.*)$", block, re.M)
    assert match, (name, block)
    return match.group(1)


def _candidate_blocks(repo):
    text = (repo / ".agents/memory/global_memory_candidates.md").read_text()
    blocks = re.split(r"(?=^### Candidate candidate-\d{6}\s*$)", text, flags=re.M)
    return {
        re.match(r"### Candidate (candidate-\d{6})", block).group(1): block
        for block in blocks
        if block.startswith("### Candidate ")
    }


@pytest.fixture
def native_world(tmp_path, monkeypatch, experimental_core_binary):
    global_root = tmp_path / "global"
    global_root.mkdir()
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("ANISGUARD_GLOBAL_MEMORY_ROOT", str(global_root))

    def make_repo(name):
        repo = tmp_path / name
        memory = repo / ".agents/memory"
        memory.mkdir(parents=True)
        for tier in ("core", "episodic", "archival"):
            (memory / f"{tier}_memory.md").write_text(f"# Authored {name} {tier}\n")
        return repo

    def call(repo, tool, **arguments):
        return invoke_native_tool(
            repo,
            tool,
            arguments,
            binary_path=experimental_core_binary,
            home=home,
            index_path=repo / ".agents/test-index.bin",
        )

    return SimpleNamespace(
        root=tmp_path,
        global_root=global_root,
        make_repo=make_repo,
        call=call,
    )


def _propose(world, repo, **patch):
    fields = {
        "summary": "Globalproofanchor preserve explicit approval conditions.",
        "evidence": "Authored source locator and unchanged condition/exception.",
        "confidence": "verified",
        "context_type": "operating_playbook",
        **patch,
    }
    response = world.call(repo, "propose_global_memory_candidate", **fields)
    assert response["success"], response["content"]
    matches = [
        (identifier, block)
        for identifier, block in _candidate_blocks(repo).items()
        if all(
            _field(block, key) == value
            for key, value in (
                ("Summary", fields["summary"]),
                ("Evidence", fields["evidence"]),
                ("Confidence", fields["confidence"]),
                ("Context-Type", fields["context_type"]),
            )
        )
    ]
    assert len(matches) == 1, response["content"]
    identifier, block = matches[0]
    payload_hash = _field(block, "Payload-sha256")
    assert re.fullmatch(r"[a-f0-9]{64}", payload_hash)
    payload = "\n".join(
        json.dumps(_field(block, name), ensure_ascii=False)
        for name in (
            "Summary",
            "Evidence",
            "Confidence",
            "Context-Type",
        )
    )
    assert payload_hash == hashlib.sha256(payload.encode("utf-8")).hexdigest()
    return identifier, payload_hash


def _approve(world, repo, identifier, payload_hash):
    response = world.call(
        repo,
        "review_global_memory_candidate",
        candidate_id=identifier,
        decision="approve",
        candidate_payload_sha256=payload_hash,
    )
    assert response["success"], response["content"]
    assert "durable global record verified" in response["content"]
    return response


def _records(world, repo):
    response = world.call(repo, "get_global_context", query="Globalproofanchor")
    assert response["success"], response["content"]
    packet = json.loads(response["content"])
    assert packet["retrieval_performed"] is True
    return packet["records"]


def test_proposal_deduplicates_complete_payload_and_preserves_changed_fields(
    native_world,
):
    world = native_world
    repo = world.make_repo("repo")
    first = _propose(world, repo)
    before = (repo / ".agents/memory/global_memory_candidates.md").read_bytes()
    assert _propose(world, repo) == first
    assert (repo / ".agents/memory/global_memory_candidates.md").read_bytes() == before
    changed = [
        _propose(world, repo, evidence="A different explicit evidence condition."),
        _propose(world, repo, confidence="likely"),
        _propose(world, repo, context_type="workflow_preference"),
    ]
    assert len(set([first, *changed])) == 4
    assert len(_candidate_blocks(repo)) == 4
    assert _snapshot(world.global_root) == {}


def test_same_local_id_and_payload_from_two_repositories_keep_distinct_global_origins(
    native_world,
):
    world = native_world
    repos = [world.make_repo("repo-a"), world.make_repo("repo-b")]
    origins = {}
    for repo in repos:
        identifier, payload_hash = _propose(world, repo)
        assert identifier == "candidate-000001"
        _approve(world, repo, identifier, payload_hash)
        origins[str(repo)] = (identifier, payload_hash)
    records = _records(world, repos[0])
    assert len(records) == 2
    assert len({record["id"] for record in records}) == 2
    for record in records:
        assert re.fullmatch(r"global-[a-f0-9]{24}", record["id"])
        assert (
            record["evidence"]
            == "Authored source locator and unchanged condition/exception."
        )
        provenance = record["provenance"]
        identifier, payload_hash = origins[provenance["origin_repository"]]
        assert provenance["origin_candidate"] == identifier
        assert provenance["origin_payload_sha256"] == payload_hash


@pytest.mark.parametrize("tamper", [False, True])
def test_review_refuses_stale_hash_or_changed_candidate_without_global_write(
    native_world, tamper
):
    world = native_world
    repo = world.make_repo("repo")
    identifier, payload_hash = _propose(world, repo)
    candidate_path = repo / ".agents/memory/global_memory_candidates.md"
    if tamper:
        candidate_path.write_text(
            candidate_path.read_text().replace(
                "Authored source locator and unchanged condition/exception.",
                "Altered evidence.",
            )
        )
    before = _snapshot(world.global_root)
    current = candidate_path.read_bytes()
    response = world.call(
        repo,
        "review_global_memory_candidate",
        candidate_id=identifier,
        decision="approve",
        candidate_payload_sha256=payload_hash if tamper else "0" * 64,
    )
    assert response["success"] is False
    assert "payload" in response["content"].lower()
    assert _snapshot(world.global_root) == before
    assert candidate_path.read_bytes() == current


@pytest.mark.parametrize("invalid_hash", [None, 17, "", "short"])
def test_supplied_malformed_review_hash_is_not_treated_as_omitted(
    native_world, invalid_hash
):
    world = native_world
    repo = world.make_repo("repo")
    identifier, _ = _propose(world, repo)
    candidate = (repo / ".agents/memory/global_memory_candidates.md").read_bytes()
    response = world.call(
        repo,
        "review_global_memory_candidate",
        candidate_id=identifier,
        decision="approve",
        candidate_payload_sha256=invalid_hash,
    )
    assert response["success"] is False
    assert _snapshot(world.global_root) == {}
    assert (
        repo / ".agents/memory/global_memory_candidates.md"
    ).read_bytes() == candidate


def test_repeated_approval_verifies_readback_and_restores_missing_unchanged_record(
    native_world,
):
    world = native_world
    repo = world.make_repo("repo")
    identifier, payload_hash = _propose(world, repo)
    _approve(world, repo, identifier, payload_hash)
    original = _records(world, repo)
    global_path = world.global_root / "global_episodic.md"
    before = _snapshot(world.global_root)
    _approve(world, repo, identifier, payload_hash)
    assert _snapshot(world.global_root) == before
    global_path.write_text("# Global Episodic Memory\n")
    assert _records(world, repo) == []
    response = _approve(world, repo, identifier, payload_hash)
    assert "restored" in response["content"]
    restored = _records(world, repo)
    assert restored == original


def test_existing_review_without_optional_hash_still_verifies_durable_record(
    native_world,
):
    world = native_world
    repo = world.make_repo("repo")
    identifier, _ = _propose(world, repo)
    response = world.call(
        repo,
        "review_global_memory_candidate",
        candidate_id=identifier,
        decision="approve",
    )
    assert response["success"], response["content"]
    assert "durable global record verified" in response["content"]
    assert len(_records(world, repo)) == 1


def test_approved_candidate_refuses_changed_global_destination(
    native_world, monkeypatch
):
    world = native_world
    repo = world.make_repo("repo")
    identifier, payload_hash = _propose(world, repo)
    _approve(world, repo, identifier, payload_hash)
    original = _snapshot(world.global_root)
    candidate = (repo / ".agents/memory/global_memory_candidates.md").read_bytes()
    other_global = world.root / "other-global"
    other_global.mkdir()
    monkeypatch.setenv("ANISGUARD_GLOBAL_MEMORY_ROOT", str(other_global))
    response = world.call(
        repo,
        "review_global_memory_candidate",
        candidate_id=identifier,
        decision="approve",
        candidate_payload_sha256=payload_hash,
    )
    assert response["success"] is False
    assert "destination" in response["content"]
    assert _snapshot(world.global_root) == original
    assert _snapshot(other_global) == {}
    assert (
        repo / ".agents/memory/global_memory_candidates.md"
    ).read_bytes() == candidate


@pytest.mark.skipif(os.name != "posix", reason="POSIX filesystem alias coverage")
def test_approval_refuses_symlinked_global_memory_root_without_foreign_write(
    native_world, monkeypatch
):
    world = native_world
    repo = world.make_repo("repo")
    identifier, payload_hash = _propose(world, repo)
    foreign = world.root / "foreign-global"
    foreign.mkdir()
    sentinel = foreign / "global_episodic.md"
    sentinel.write_text("# Foreign global sentinel\n")
    before = _snapshot(foreign)
    candidate_path = repo / ".agents/memory/global_memory_candidates.md"
    candidate_before = candidate_path.read_bytes()
    alias = world.root / "global-alias"
    alias.symlink_to(foreign, target_is_directory=True)
    monkeypatch.setenv("ANISGUARD_GLOBAL_MEMORY_ROOT", str(alias))

    response = world.call(
        repo,
        "review_global_memory_candidate",
        candidate_id=identifier,
        decision="approve",
        candidate_payload_sha256=payload_hash,
    )

    assert response["success"] is False
    assert "global memory" in response["content"].lower()
    assert _snapshot(foreign) == before
    assert alias.is_symlink()
    assert candidate_path.read_bytes() == candidate_before


@pytest.mark.skipif(os.name != "posix", reason="POSIX filesystem alias coverage")
def test_approval_refuses_hardlinked_global_record_without_foreign_write(native_world):
    world = native_world
    repo = world.make_repo("repo")
    identifier, payload_hash = _propose(world, repo)
    foreign_dir = world.root / "foreign-global"
    foreign_dir.mkdir()
    foreign = foreign_dir / "global_episodic.md"
    foreign.write_text("# Foreign global sentinel\n")
    target = world.global_root / "global_episodic.md"
    os.link(foreign, target)
    before_foreign = _snapshot(foreign_dir)
    before_global = _snapshot(world.global_root)
    candidate_path = repo / ".agents/memory/global_memory_candidates.md"
    candidate_before = candidate_path.read_bytes()

    response = world.call(
        repo,
        "review_global_memory_candidate",
        candidate_id=identifier,
        decision="approve",
        candidate_payload_sha256=payload_hash,
    )

    assert response["success"] is False
    assert "global memory" in response["content"].lower()
    assert _snapshot(foreign_dir) == before_foreign
    assert _snapshot(world.global_root) == before_global
    assert target.stat().st_ino == foreign.stat().st_ino
    assert candidate_path.read_bytes() == candidate_before


def test_rejected_candidate_does_not_report_conflicting_approval_as_success(
    native_world,
):
    world = native_world
    repo = world.make_repo("repo")
    identifier, payload_hash = _propose(world, repo)
    response = world.call(
        repo,
        "review_global_memory_candidate",
        candidate_id=identifier,
        decision="reject",
        candidate_payload_sha256=payload_hash,
    )
    assert response["success"]
    before = _snapshot(world.global_root)
    conflict = world.call(
        repo,
        "review_global_memory_candidate",
        candidate_id=identifier,
        decision="approve",
        candidate_payload_sha256=payload_hash,
    )
    assert conflict["success"] is False
    assert _snapshot(world.global_root) == before == {}


@pytest.mark.parametrize(
    "field,value",
    [
        ("Summary", "Altered summary"),
        ("Evidence", "Altered evidence"),
        ("Confidence", "likely"),
        ("Context-Type", "workflow_preference"),
        ("Origin-repository", "/unrelated-repository"),
        ("Origin-candidate", "candidate-999999"),
        ("Origin-payload-sha256", "0" * 64),
        ("Status", "retired"),
        ("Scope", "repository"),
        ("Source", ""),
        ("Observed-at", "invalid-timestamp"),
        ("Observed-at", "2000-01-01T00:00:00Z"),
    ],
)
def test_approved_global_record_drift_is_refused_without_rewriting(
    native_world, field, value
):
    world = native_world
    repo = world.make_repo("repo")
    identifier, payload_hash = _propose(world, repo)
    _approve(world, repo, identifier, payload_hash)
    path = world.global_root / "global_episodic.md"
    text, count = re.subn(
        r"(?m)^- " + re.escape(field) + r":.*$", f"- {field}: {value}", path.read_text()
    )
    assert count == 1
    path.write_text(text)
    before = _snapshot(world.global_root)
    response = world.call(
        repo,
        "review_global_memory_candidate",
        candidate_id=identifier,
        decision="approve",
        candidate_payload_sha256=payload_hash,
    )
    assert response["success"] is False
    assert _snapshot(world.global_root) == before


def test_approved_record_heading_drift_does_not_create_second_global_identity(
    native_world,
):
    world = native_world
    repo = world.make_repo("repo")
    identifier, payload_hash = _propose(world, repo)
    _approve(world, repo, identifier, payload_hash)
    path = world.global_root / "global_episodic.md"
    text, count = re.subn(
        r"(?m)^### Global Context (global-[a-f0-9]{24})$",
        r"### Reviewed global memory \1",
        path.read_text(),
    )
    assert count == 1
    path.write_text(text)
    before = _snapshot(world.global_root)
    candidate = (repo / ".agents/memory/global_memory_candidates.md").read_bytes()
    response = world.call(
        repo,
        "review_global_memory_candidate",
        candidate_id=identifier,
        decision="approve",
        candidate_payload_sha256=payload_hash,
    )
    assert response["success"] is False
    assert _snapshot(world.global_root) == before
    assert (
        repo / ".agents/memory/global_memory_candidates.md"
    ).read_bytes() == candidate


@pytest.mark.parametrize(
    "operation",
    [
        "record_memory_checkpoint",
        "propose_global_memory_candidate",
        "review_global_memory_candidate",
    ],
)
@pytest.mark.parametrize("alias", ["memory_directory", "agents_directory"])
def test_existing_memory_writers_refuse_foreign_directory_aliases(
    native_world, operation, alias
):
    world = native_world
    repo = world.root / "repo"
    foreign = world.root / "foreign"
    foreign.mkdir()
    repo.mkdir()
    if alias == "agents_directory":
        memory = foreign / "memory"
        memory.mkdir()
        (repo / ".agents").symlink_to(foreign, target_is_directory=True)
    else:
        memory = foreign
        (repo / ".agents").mkdir()
        (repo / ".agents/memory").symlink_to(memory, target_is_directory=True)
    for tier in ("core", "episodic", "archival"):
        (memory / f"{tier}_memory.md").write_text(f"# Foreign {tier} sentinel\n")
    (memory / "global_memory_candidates.md").write_text(
        "# Global Memory Candidates\n\n### Candidate candidate-000001\n"
        "- Status: pending_review\n- Context-Type: operating_playbook\n"
        "- Summary: Authored foreign candidate\n- Evidence: Foreign sentinel\n"
        "- Confidence: verified\n- Proposed-at: 2026-10-23T00:00:00Z\n- Source: authored_test\n"
    )
    arguments = {
        "summary": "Authored memory write",
        "evidence": "Authored local test",
        "confidence": "verified",
    }
    if operation == "record_memory_checkpoint":
        arguments["kind"] = "discovery"
    elif operation == "propose_global_memory_candidate":
        arguments["context_type"] = "operating_playbook"
    else:
        arguments = {"candidate_id": "candidate-000001", "decision": "approve"}
    before = _snapshot(foreign)
    global_before = _snapshot(world.global_root)
    if alias == "agents_directory":
        # A foreign state root prevents native MCP initialization.
        with pytest.raises(WorkingSetError, match="Native MCP did not complete"):
            world.call(repo, operation, **arguments)
    else:
        response = world.call(repo, operation, **arguments)
        assert response["success"] is False, response["content"]
    assert _snapshot(foreign) == before
    assert _snapshot(world.global_root) == global_before


@pytest.mark.parametrize(
    "operation",
    [
        "record_memory_checkpoint",
        "propose_global_memory_candidate",
        "review_global_memory_candidate",
    ],
)
@pytest.mark.parametrize("link_kind", ["symlink", "hardlink"])
def test_existing_memory_writers_refuse_foreign_file_aliases(
    native_world, operation, link_kind
):
    world = native_world
    repo = world.make_repo("repo")
    foreign = world.root / "foreign"
    foreign.mkdir()
    checkpoint = operation == "record_memory_checkpoint"
    name = "episodic_memory.md" if checkpoint else "global_memory_candidates.md"
    source = foreign / name
    source.write_text(
        "# Foreign episodic sentinel\n"
        if checkpoint
        else "# Global Memory Candidates\n\n### Candidate candidate-000001\n"
        "- Status: pending_review\n- Context-Type: operating_playbook\n"
        "- Summary: Authored foreign candidate\n- Evidence: Foreign sentinel\n"
        "- Confidence: verified\n- Proposed-at: 2026-10-23T00:00:00Z\n- Source: authored_test\n"
    )
    target = repo / ".agents/memory" / name
    target.unlink(missing_ok=True)
    if link_kind == "symlink":
        target.symlink_to(source)
    else:
        os.link(source, target)
    target_inode = target.lstat().st_ino
    arguments = {
        "summary": "Authored memory write",
        "evidence": "Authored local test",
        "confidence": "verified",
    }
    if checkpoint:
        arguments["kind"] = "discovery"
    elif operation == "propose_global_memory_candidate":
        arguments["context_type"] = "operating_playbook"
    else:
        arguments = {"candidate_id": "candidate-000001", "decision": "approve"}
    before = _snapshot(foreign)
    global_before = _snapshot(world.global_root)
    response = world.call(repo, operation, **arguments)
    assert response["success"] is False, response["content"]
    assert _snapshot(foreign) == before
    assert _snapshot(world.global_root) == global_before
    assert target.lstat().st_ino == target_inode
    assert target.is_symlink() is (link_kind == "symlink")
