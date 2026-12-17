"""Focused tests for T304 reviewed memory lifecycle transactions."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

import pytest

import memory_lifecycle as lifecycle

NOW = "2026-09-01T00:00:00Z"
REVERSE_NOW = datetime(2026, 9, 1, 1, 0, tzinfo=timezone.utc)


def _episode(summary: str, observed: str) -> str:
    return f"""### Episode {observed}
- Kind: decision
- Summary: {summary}
- Evidence: focused test
- Confidence: verified
- Temporal-status: active
- Source: test
- Observed-at: {observed}
"""


def _global(
    record_id: str, summary: str, context_type: str = "workflow_preference"
) -> str:
    return f"""### Global Context {record_id}
- Context-Type: {context_type}
- Scope: system_workflow
- Status: active
- Summary: {summary}
- Observed-at: 2026-09-01T00:00:00Z
- Source: reviewed-test
- Confidence: verified
"""


@pytest.fixture
def repository(tmp_path: Path) -> Path:
    memory = tmp_path / ".agents" / "memory"
    memory.mkdir(parents=True)
    (memory / "core_memory.md").write_text(
        "# Core\n\n## Current architecture\n- Summary: Current architecture fact.\n",
        encoding="utf-8",
    )
    (memory / "episodic_memory.md").write_text(
        "# Episodic\n\n"
        + _episode("Old decision that is now wrong.", "2026-08-01T00:00:00Z")
        + "\n"
        + _episode(
            "Replacement decision with current evidence.", "2026-09-01T00:00:00Z"
        ),
        encoding="utf-8",
    )
    (memory / "archival_memory.md").write_text("# Archival\n", encoding="utf-8")
    (memory / "project_patterns.md").write_text(
        "# Project Patterns\n\n"
        "### Reviewed HeLa pattern hela-consolidation-000001\n"
        "- Status: approved\n"
        "- Summary: Reviewed pattern.\n"
        "- Temporal-status: active\n",
        encoding="utf-8",
    )
    (memory / "pattern_archive.md").write_text("# Pattern Archive\n", encoding="utf-8")
    return tmp_path


@pytest.fixture
def global_root(tmp_path: Path) -> Path:
    root = tmp_path / "global"
    root.mkdir()
    (root / "global_core.md").write_text(
        "# Global Core\n\n"
        + _global("old-workflow", "Old shared workflow.")
        + "\n"
        + _global("new-workflow", "New shared workflow."),
        encoding="utf-8",
    )
    (root / "global_episodic.md").write_text(
        "# Global Episodic\n\n"
        + _global(
            "machine-change", "Machine capability changed.", "machine_capability"
        ),
        encoding="utf-8",
    )
    (root / "global_archival.md").write_text("# Global Archival\n", encoding="utf-8")
    return root


def _inventory(repo: Path, tier: str = "episodic") -> list[dict[str, str]]:
    return lifecycle.inspect_lifecycle(repo)["inventory"][tier]["records"]


def _record(repo: Path, index: int, tier: str = "episodic") -> dict[str, str]:
    return _inventory(repo, tier)[index]


def _request(
    repo: Path,
    *,
    transition: str = "contradict",
    source_index: int = 0,
    replacement_index: int | None = 1,
    tier: str = "episodic",
) -> dict[str, object]:
    source = _record(repo, source_index, tier)
    request: dict[str, object] = {
        "scope": "repository",
        "source_tier": tier,
        "record_id": source["record_id"],
        "record_sha256": source["sha256"],
        "transition": transition,
        "reason": "Owner reviewed current evidence and selected this transition.",
        "reviewer": "repository owner",
        "reviewed_at": NOW,
    }
    if replacement_index is not None:
        replacement = _record(repo, replacement_index, tier)
        request.update(
            replacement_tier=tier,
            replacement_id=replacement["record_id"],
            replacement_sha256=replacement["sha256"],
        )
    return request


def test_generated_contract_keeps_three_plus_three_and_review_boundaries():
    contract = lifecycle.load_memory_lifecycle_contract()

    assert contract["is_memory_tier"] is False
    assert contract["repository_tier_routes"] == {
        "core": "archival",
        "episodic": "archival",
        "project_pattern": "pattern_archive",
    }
    assert contract["global_tier_routes"] == {
        "global_core": "global_archival",
        "global_episodic": "global_archival",
    }
    assert contract["replacement_required_for"] == ["contradict", "supersede"]
    assert contract["librarian"]["mode"] == "report_only"
    assert contract["enforcement"]["native_mcp_transaction_tools"] == "unavailable"
    assert contract["enforcement"]["host_interception"] is False


def test_inspect_is_read_only_and_reports_working_set_boundary(repository: Path):
    before = {
        path: path.read_bytes()
        for path in (repository / ".agents" / "memory").iterdir()
    }

    result = lifecycle.inspect_lifecycle(repository)

    after = {
        path: path.read_bytes()
        for path in (repository / ".agents" / "memory").iterdir()
    }
    assert result["is_memory_tier"] is False
    assert result["automatic_transition"] is False
    assert result["librarian_mode"] == "report_only"
    assert len(result["inventory"]["episodic"]["records"]) == 2
    assert result["working_set"]["state"] == "absent"
    assert before == after


def test_preview_is_bounded_and_side_effect_free(repository: Path):
    memory = repository / ".agents" / "memory"
    before = {path.name: path.read_bytes() for path in memory.iterdir()}

    preview = lifecycle.preview_transition(repository, _request(repository))

    after = {path.name: path.read_bytes() for path in memory.iterdir()}
    assert preview["state_written"] is False
    assert preview["side_effects"] == "none_preview_only"
    assert preview["archive_tier"] == "archival"
    assert preview["evidence_deleted"] is False
    assert preview["archive_written_before_source_removal"] is True
    assert "content" not in preview["record"]
    assert before == after
    assert not (memory / ".memory-lifecycle-recovery").exists()


def test_inspect_covers_rotated_and_legacy_records_without_rewriting(repository: Path):
    memory = repository / ".agents" / "memory"
    archival = memory / "archival_memory.md"
    archival.write_text(
        "# Archival\n\n## Entries\n\n"
        "### Archived episode 2026-08-01T00:00:00Z\n"
        "- Summary: Rotated factual checkpoint.\n"
        "- Observed-at: 2026-08-01T00:00:00Z\n"
        "- Temporal-status: archived\n\n"
        "### Legacy heading\n- Summary: Earlier legacy fact.\n\n"
        "### Legacy heading\n- Summary: Different legacy fact.\n\n"
        "### Legacy heading\n- Summary: Different legacy fact.\n\n"
        "# Legacy standalone fact\n- Summary: Historical standalone section.\n",
        encoding="utf-8",
    )
    patterns = memory / "project_patterns.md"
    patterns.write_text(
        "# Project Patterns\n\n## Legacy pattern\n"
        "- Summary: Reviewed project convention.\n",
        encoding="utf-8",
    )
    pattern_archive = memory / "pattern_archive.md"
    pattern_archive.write_text(
        "# Pattern Archive\n\n### Retired pattern\n- Summary: Old convention.\n",
        encoding="utf-8",
    )
    before = {path.name: path.read_bytes() for path in memory.iterdir()}
    inspected = lifecycle.inspect_lifecycle(repository)
    records = inspected["inventory"]["archival"]["records"]
    assert len(records) == 5
    assert len({record["record_id"] for record in records}) == 5
    assert records[0]["observed_at"] == "2026-08-01T00:00:00Z"
    assert all(record["status"] == "archived" for record in records)
    assert (
        records
        == lifecycle.inspect_lifecycle(repository)["inventory"]["archival"]["records"]
    )
    assert len(inspected["inventory"]["project_pattern"]["records"]) == 1
    assert len(inspected["inventory"]["pattern_archive"]["records"]) == 1
    assert (
        inspected["inventory"]["project_pattern"]["records"][0]["transition_supported"]
        is False
    )
    assert all(record["transition_supported"] is False for record in records)
    assert before == {path.name: path.read_bytes() for path in memory.iterdir()}


def test_inspect_preserves_relationships_and_rejects_duplicate_explicit_ids(
    repository: Path,
):
    path = repository / ".agents" / "memory" / "episodic_memory.md"
    path.write_text(
        "# Episodic\n\n### Episode old\n- Memory-id: old-decision\n"
        "- Summary: Obsolete instruction.\n- Temporal-status: superseded\n"
        "- Superseded-by: replacement-decision\n- Source: reviewed-evidence\n",
        encoding="utf-8",
    )
    record = _record(repository, 0)
    assert record["record_id"] == "old-decision"
    assert record["superseded_by"] == "replacement-decision"
    assert record["source"] == "reviewed-evidence"
    path.write_text(
        path.read_text(encoding="utf-8")
        + "\n### Episode duplicate\n- Memory-id: old-decision\n"
        "- Summary: Duplicate ID.\n",
        encoding="utf-8",
    )
    with pytest.raises(
        lifecycle.MemoryLifecycleError, match="Duplicate memory record ID"
    ):
        lifecycle.inspect_lifecycle(repository)


def test_episode_transition_does_not_capture_adjacent_non_record_heading(
    repository: Path,
):
    path = repository / ".agents" / "memory" / "episodic_memory.md"
    path.write_text(
        "# Episodic\n\n"
        + _episode("Old decision that is now wrong.", "2026-08-01T00:00:00Z")
        + "\n### Compacted Episodes\n- preserved neighbouring evidence\n\n"
        + _episode(
            "Replacement decision with current evidence.",
            "2026-09-01T00:00:00Z",
        ),
        encoding="utf-8",
    )
    compacted = _record(repository, 1)
    assert compacted["transition_supported"] is False
    with pytest.raises(lifecycle.MemoryLifecycleError, match="not found exactly once"):
        lifecycle.preview_transition(
            repository, _request(repository, source_index=1, replacement_index=2)
        )
    preview = lifecycle.preview_transition(
        repository, _request(repository, replacement_index=2)
    )
    assert preview["replacement"]["record_id"] == _record(repository, 2)["record_id"]

    lifecycle.apply_transition(repository, preview, preview["preview_id"])

    source = path.read_text(encoding="utf-8")
    archive = (repository / ".agents" / "memory" / "archival_memory.md").read_text(
        encoding="utf-8"
    )
    assert "### Compacted Episodes" in source
    assert "preserved neighbouring evidence" in source
    assert "### Compacted Episodes" not in archive


def test_contradiction_requires_replacement(repository: Path):
    with pytest.raises(lifecycle.MemoryLifecycleError, match="requires replacement"):
        lifecycle.preview_transition(
            repository,
            _request(repository, replacement_index=None),
        )


@pytest.mark.parametrize("transition", ["expire", "stale", "archive"])
def test_non_relationship_transitions_allow_no_replacement(
    repository: Path, transition: str
):
    preview = lifecycle.preview_transition(
        repository,
        _request(
            repository,
            transition=transition,
            replacement_index=None,
        ),
    )

    assert preview["request"]["transition"] == transition
    assert preview["replacement"] is None


def test_apply_moves_exact_record_to_existing_archive_with_receipt(repository: Path):
    old = _record(repository, 0)
    preview = lifecycle.preview_transition(repository, _request(repository))

    result = lifecycle.apply_transition(repository, preview, preview["preview_id"])

    memory = repository / ".agents" / "memory"
    episodic = (memory / "episodic_memory.md").read_text(encoding="utf-8")
    archival = (memory / "archival_memory.md").read_text(encoding="utf-8")
    receipt = json.loads(
        (
            memory
            / ".memory-lifecycle-recovery"
            / result["receipt_id"]
            / "receipt.json"
        ).read_text(encoding="utf-8")
    )
    assert "Old decision that is now wrong." not in episodic
    assert "Replacement decision with current evidence." in episodic
    assert f"### Lifecycle archive {old['record_id']}" in archival
    assert "- Lifecycle-transition: contradict" in archival
    assert "- Contradicted-by:" in archival
    assert f"- Preserved-record-sha256: {old['sha256']}" in archival
    archived_record = _inventory(repository, "archival")[0]
    assert archived_record["observed_at"] == "2026-08-01T00:00:00Z"
    assert archived_record["source"] == "test"
    assert archived_record["status"] == "contradicted"
    assert "    - Summary: Old decision that is now wrong." in archival
    assert receipt["state"] == "applied"
    assert receipt["operation"] == "transition"
    assert result["evidence_deleted"] is False
    assert result["reverse_available"] is True


def test_legacy_episodic_preamble_can_be_superseded_and_reversed(tmp_path: Path):
    memory = tmp_path / ".agents" / "memory"
    memory.mkdir(parents=True)
    source = memory / "episodic_memory.md"
    old_preamble = (
        "# Episodic Memory: Workspace Shield Pro\n"
        "- Implementations:\n"
        "  - This old note incorrectly ties telemetry to token-credit use.\n"
        "\n"
    )
    current = _episode(
        "Current correction: credit continuation is separate from telemetry and caching.",
        "2026-09-01T00:00:00Z",
    )
    source.write_text(old_preamble + current, encoding="utf-8")
    (memory / "core_memory.md").write_text("# Core\n", encoding="utf-8")
    (memory / "archival_memory.md").write_text("# Archive\n", encoding="utf-8")
    (memory / "project_patterns.md").write_text("# Patterns\n", encoding="utf-8")
    (memory / "pattern_archive.md").write_text("# Pattern Archive\n", encoding="utf-8")
    old = lifecycle.inspect_lifecycle(tmp_path)["inventory"]["episodic"]["records"][0]
    replacement = lifecycle.inspect_lifecycle(tmp_path)["inventory"]["episodic"][
        "records"
    ][1]
    request = {
        "scope": "repository",
        "source_tier": "episodic",
        "record_id": old["record_id"],
        "record_sha256": old["sha256"],
        "transition": "supersede",
        "replacement_tier": "episodic",
        "replacement_id": replacement["record_id"],
        "replacement_sha256": replacement["sha256"],
        "reason": "Owner reviewed the current correction against retained evidence.",
        "reviewer": "repository owner",
        "reviewed_at": NOW,
    }
    before = source.read_bytes()
    preview = lifecycle.preview_transition(tmp_path, request)
    applied = lifecycle.apply_transition(tmp_path, preview, preview["preview_id"])

    assert old_preamble not in source.read_text(encoding="utf-8")
    archive = (memory / "archival_memory.md").read_text(encoding="utf-8")
    assert "This old note incorrectly ties telemetry to token-credit use." in archive
    assert f"- Superseded-by: {replacement['record_id']}" in archive
    reversed_result = lifecycle.reverse_transition(
        tmp_path, applied["receipt_id"], now=REVERSE_NOW
    )
    assert reversed_result["displaced_bytes_preserved"] is True
    assert source.read_bytes() == before


def test_exact_ack_and_source_drift_are_refused(repository: Path):
    preview = lifecycle.preview_transition(repository, _request(repository))
    with pytest.raises(lifecycle.MemoryLifecycleError, match="acknowledgement"):
        lifecycle.apply_transition(repository, preview, "wrong")

    path = repository / ".agents" / "memory" / "episodic_memory.md"
    path.write_text(
        path.read_text(encoding="utf-8") + "\nuser drift\n", encoding="utf-8"
    )
    with pytest.raises(lifecycle.MemoryLifecycleError, match="drifted"):
        lifecycle.apply_transition(repository, preview, preview["preview_id"])


def test_stale_lock_refuses_without_mutation(repository: Path):
    preview = lifecycle.preview_transition(repository, _request(repository))
    memory = repository / ".agents" / "memory"
    (memory / ".memory-lifecycle.lock").mkdir()
    before = (memory / "episodic_memory.md").read_bytes()

    with pytest.raises(lifecycle.MemoryLifecycleError, match="stale lock"):
        lifecycle.apply_transition(repository, preview, preview["preview_id"])

    assert (memory / "episodic_memory.md").read_bytes() == before


def test_interrupted_apply_preserves_pending_receipt_and_resumes(
    repository: Path, monkeypatch: pytest.MonkeyPatch
):
    preview = lifecycle.preview_transition(repository, _request(repository))
    source = repository / ".agents" / "memory" / "episodic_memory.md"
    original_replace = lifecycle._atomic_replace
    failed = False

    def fail_source_once(path: Path, content: bytes) -> None:
        nonlocal failed
        if path == source and not failed:
            failed = True
            raise OSError("simulated source replace interruption")
        original_replace(path, content)

    monkeypatch.setattr(lifecycle, "_atomic_replace", fail_source_once)
    with pytest.raises(OSError, match="simulated"):
        lifecycle.apply_transition(repository, preview, preview["preview_id"])

    receipt_path = (
        repository
        / ".agents"
        / "memory"
        / ".memory-lifecycle-recovery"
        / preview["receipt_id"]
        / "receipt.json"
    )
    assert json.loads(receipt_path.read_text(encoding="utf-8"))["state"] == "pending"
    assert lifecycle.inspect_lifecycle(repository)["recovery_required"] is True

    monkeypatch.setattr(lifecycle, "_atomic_replace", original_replace)
    resumed = lifecycle.apply_transition(repository, preview, preview["preview_id"])
    assert resumed["success"] is True
    assert json.loads(receipt_path.read_text(encoding="utf-8"))["state"] == "applied"


def test_reverse_restores_exact_preimages_and_refuses_repeat(repository: Path):
    memory = repository / ".agents" / "memory"
    source = memory / "episodic_memory.md"
    archive = memory / "archival_memory.md"
    source_before = source.read_bytes()
    archive_before = archive.read_bytes()
    preview = lifecycle.preview_transition(repository, _request(repository))
    applied = lifecycle.apply_transition(repository, preview, preview["preview_id"])

    reversed_result = lifecycle.reverse_transition(
        repository, applied["receipt_id"], now=REVERSE_NOW
    )

    assert source.read_bytes() == source_before
    assert archive.read_bytes() == archive_before
    assert reversed_result["reversed_receipt_id"] == applied["receipt_id"]
    assert reversed_result["displaced_bytes_preserved"] is True
    with pytest.raises(lifecycle.MemoryLifecycleError, match="already reversed"):
        lifecycle.reverse_transition(repository, applied["receipt_id"], now=REVERSE_NOW)


def test_reverse_refuses_archive_drift(repository: Path):
    preview = lifecycle.preview_transition(repository, _request(repository))
    applied = lifecycle.apply_transition(repository, preview, preview["preview_id"])
    archive = repository / ".agents" / "memory" / "archival_memory.md"
    archive.write_text(
        archive.read_text(encoding="utf-8") + "\nowner change\n", encoding="utf-8"
    )

    with pytest.raises(lifecycle.MemoryLifecycleError, match="target drift"):
        lifecycle.reverse_transition(repository, applied["receipt_id"])


def test_interrupted_reverse_resumes_from_pending_receipt(
    repository: Path, monkeypatch: pytest.MonkeyPatch
):
    memory = repository / ".agents" / "memory"
    source = memory / "episodic_memory.md"
    archive = memory / "archival_memory.md"
    source_before = source.read_bytes()
    archive_before = archive.read_bytes()
    preview = lifecycle.preview_transition(repository, _request(repository))
    applied = lifecycle.apply_transition(repository, preview, preview["preview_id"])
    original_replace = lifecycle._atomic_replace
    failed = False

    def fail_archive_once(path: Path, content: bytes) -> None:
        nonlocal failed
        if path == archive and not failed:
            failed = True
            raise OSError("simulated archive reverse interruption")
        original_replace(path, content)

    monkeypatch.setattr(lifecycle, "_atomic_replace", fail_archive_once)
    with pytest.raises(OSError, match="simulated archive"):
        lifecycle.reverse_transition(repository, applied["receipt_id"], now=REVERSE_NOW)
    assert source.read_bytes() == source_before
    assert archive.read_bytes() != archive_before
    assert lifecycle.inspect_lifecycle(repository)["recovery_required"] is True

    monkeypatch.setattr(lifecycle, "_atomic_replace", original_replace)
    resumed = lifecycle.reverse_transition(
        repository, applied["receipt_id"], now=REVERSE_NOW
    )
    assert source.read_bytes() == source_before
    assert archive.read_bytes() == archive_before
    assert resumed["reversed_receipt_id"] == applied["receipt_id"]


def _global_request(
    repo: Path, root: Path, *, attestation: str | None
) -> dict[str, object]:
    inspected = lifecycle.inspect_lifecycle(
        repo, scope="global_system_workflow", global_memory_root=root
    )
    old, new = inspected["inventory"]["global_core"]["records"]
    request: dict[str, object] = {
        "scope": "global_system_workflow",
        "source_tier": "global_core",
        "record_id": old["record_id"],
        "record_sha256": old["sha256"],
        "transition": "supersede",
        "replacement_tier": "global_core",
        "replacement_id": new["record_id"],
        "replacement_sha256": new["sha256"],
        "reason": "Owner reviewed the newer shared workflow evidence.",
        "reviewer": "workstation owner",
        "reviewed_at": NOW,
    }
    if attestation is not None:
        request["global_scope_attestation"] = attestation
    return request


def test_global_transition_requires_exact_attestation_and_explicit_root(
    repository: Path, global_root: Path
):
    with pytest.raises(lifecycle.MemoryLifecycleError, match="attestation"):
        lifecycle.preview_transition(
            repository,
            _global_request(repository, global_root, attestation=None),
            global_memory_root=global_root,
        )
    request = _global_request(
        repository, global_root, attestation="GLOBAL SYSTEM WORKFLOW ONLY"
    )
    with pytest.raises(lifecycle.MemoryLifecycleError, match="global_memory_root"):
        lifecycle.preview_transition(repository, request)


def test_global_transition_preserves_typed_inactive_archive(
    repository: Path, global_root: Path
):
    request = _global_request(
        repository, global_root, attestation="GLOBAL SYSTEM WORKFLOW ONLY"
    )
    preview = lifecycle.preview_transition(
        repository, request, global_memory_root=global_root
    )

    result = lifecycle.apply_transition(
        repository,
        preview,
        preview["preview_id"],
        global_memory_root=global_root,
    )

    core = (global_root / "global_core.md").read_text(encoding="utf-8")
    archival = (global_root / "global_archival.md").read_text(encoding="utf-8")
    assert "### Global Context old-workflow" not in core
    assert "### Global Context new-workflow" in core
    assert "### Global Context old-workflow" in archival
    assert "- Scope: system_workflow" in archival
    assert "- Status: superseded" in archival
    assert "- Lifecycle-transition: supersede" in archival
    assert result["scope"] == "global_system_workflow"


def test_global_replacement_type_must_match(repository: Path, global_root: Path):
    inspected = lifecycle.inspect_lifecycle(
        repository, scope="global_system_workflow", global_memory_root=global_root
    )
    old = inspected["inventory"]["global_core"]["records"][0]
    replacement = inspected["inventory"]["global_episodic"]["records"][0]
    request = {
        "scope": "global_system_workflow",
        "source_tier": "global_core",
        "record_id": old["record_id"],
        "record_sha256": old["sha256"],
        "transition": "supersede",
        "replacement_tier": "global_episodic",
        "replacement_id": replacement["record_id"],
        "replacement_sha256": replacement["sha256"],
        "reason": "Owner reviewed the record types.",
        "reviewer": "workstation owner",
        "reviewed_at": NOW,
        "global_scope_attestation": "GLOBAL SYSTEM WORKFLOW ONLY",
    }

    with pytest.raises(lifecycle.MemoryLifecycleError, match="context type"):
        lifecycle.preview_transition(
            repository, request, global_memory_root=global_root
        )
