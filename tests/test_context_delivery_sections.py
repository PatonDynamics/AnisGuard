"""Separate continuity, current evidence and stable foundation on the real host path."""

from __future__ import annotations

import copy
import hashlib
import json

import pytest

import conversation_insights as insights
from anisguard.controller.context_controller import prepare_conversation_evidence
from anisguard.core.storage_layout import read_project_genesis
from context_controller_contract import (
    ControllerError,
    delivery_budget,
    digest,
    packet_sections,
)
from context_controller_host import host_run_result
from tests.test_context_controller_engine import (  # noqa: F401
    configurable_binary,
    engine_corpus,
)
from tests.test_owner_workflow_host import _ordinary, lab_http  # noqa: F401


def test_history_allowance_does_not_shrink_with_source_budget(tmp_path, monkeypatch):
    observed = []

    def sample(repo, query, **options):
        observed.append(options)
        return {"repo_scope": repo, "sections": [{"text": "engine history " * 1800}]}

    monkeypatch.setattr(insights, "sample_conversation_context", sample)
    section, receipt = prepare_conversation_evidence(
        tmp_path,
        {"repo_scope": str(tmp_path), "text": "Explain engine.py"},
        {"maximum_packet_bytes": 65536},
        2048,
    )
    assert len(section.encode()) > 16384
    assert receipt["effective_maximum_packet_bytes"] == 65536
    assert observed[0]["maximum_packet_bytes"] > 64000


def _sectioned_result():
    parts = {
        "evidence": "current source é\n",
        "continuity": "earlier owner condition\n",
        "foundation": "stable project origin\n",
    }
    budget = delivery_budget(4096, 32768)
    packet, sections = packet_sections(parts, budget)
    return {
        "packet": packet,
        "packet_sections": sections,
        "request": {"request_id": "sections"},
        "trace": [],
        "effective_configuration_ack": {
            "repo_scope": "/repo",
            "frozen": True,
            "effective_configuration": {"max_bytes": 4096},
            "delivery_budget": budget,
            "delivery_budget_id": digest(budget),
        },
    }


def test_host_validates_each_section_and_the_derived_total():
    value = _sectioned_result()
    result = host_run_result(value)
    assert result["delivery"]["packet_cap_bytes"] == 4096 + 32768 + 12288
    assert result["delivery"]["sections"] == value["packet_sections"]
    for mutate in (
        lambda x: x["packet_sections"][0].update(utf8_bytes=1),
        lambda x: x["packet_sections"][1].update(sha256="0" * 64),
        lambda x: x["effective_configuration_ack"]["delivery_budget"].update(
            total_max_bytes=999999
        ),
        lambda x: x.update(packet=x["packet"] + "unaccounted bytes"),
        lambda x: x["packet_sections"].reverse(),
        lambda x: x["effective_configuration_ack"].update(delivery_budget_id="0" * 64),
    ):
        broken = copy.deepcopy(value)
        mutate(broken)
        with pytest.raises(ControllerError):
            host_run_result(broken)


def test_genesis_is_scoped_bounded_and_never_silently_truncated(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    path = root / ".agents/memory/project_genesis.md"
    assert read_project_genesis(root)["status"] == "missing"
    path.parent.mkdir(parents=True)
    text = "# Genesis\nOwner-reviewed stable project foundation.\n"
    path.write_text(text)
    value = read_project_genesis(root)
    assert value["text"] == text
    assert value["sha256"] == hashlib.sha256(text.encode()).hexdigest()
    assert value["automatic_rotation"] is False
    path.write_bytes(b"x" * 8193)
    assert read_project_genesis(root)["reason"] == "foundation_exceeds_content_limit"
    assert path.stat().st_size == 8193
    path.write_bytes(b"\xff")
    assert read_project_genesis(root)["reason"] == "foundation_invalid_utf8"
    path.unlink()
    foreign = tmp_path / "foreign.md"
    foreign.write_text("foreign repository foundation")
    path.symlink_to(foreign)
    assert read_project_genesis(root)["status"] == "unavailable"
    assert "text" not in read_project_genesis(root)


@pytest.mark.parametrize("saved_cap", [32768, 65536])
def test_saved_history_cap_source_and_genesis_survive_real_http_host(
    lab_http,  # noqa: F811
    tmp_path,
    monkeypatch,
    saved_cap,  # noqa: F811
):
    lab, url = lab_http
    from context_controller_host import HTTPController

    memory = lab.repo / ".agents/memory"
    memory.mkdir(parents=True, exist_ok=True)
    genesis = memory / "project_genesis.md"
    genesis.write_text(
        "# Genesis\nSTABLE FOUNDATION: preserve the owner's project origin.\n"
    )
    (lab.repo / ".agents/shield_config.json").write_text(
        json.dumps({"continuity_packet_max_bytes": saved_cap})
    )
    from tests.test_conversation_insights import _identity_session

    sessions = tmp_path.parent / (tmp_path.name + "-history")
    originals = []
    for number in range(12):
        text = (
            f"Preserve historical engine condition {number} in engine.py and tests/test_engine.py, "
            "read-only source explanation. " + "🌿" * 1800
        )
        originals.append(
            _identity_session(
                sessions,
                lab.repo,
                f"prior-{number}",
                [(f"turn-{number}", "user", text)],
            )
        )
    preimages = {
        path: hashlib.sha256(path.read_bytes()).hexdigest() for path in originals
    }
    observed = []
    actual_sample = insights.sample_conversation_context

    def sample(repo, query, **options):
        observed.append(options)
        return actual_sample(
            repo,
            query,
            codex_sessions_root=sessions,
            codex_archived_sessions_root=tmp_path / "no-archive",
            antigravity_root=tmp_path / "no-antigravity",
            **options,
        )

    monkeypatch.setattr(insights, "sample_conversation_context", sample)
    remote = HTTPController(url, lab.repo)
    result = _ordinary(
        remote,
        "Explain engine.py:2 and tests/test_engine.py; read-only.",
        turn_override={"max_bytes": 8192, "task_guidance": "off"},
        continuity={"current_conversation_id": "current", "current_turn_id": "turn"},
        response_mode="diagnostic",
    )
    try:
        packet = result["packet"]
        assert "return 4  # current gap ceiling" in packet
        assert "assert exploration_limit() == 4" in packet
        assert "historical engine condition" in packet
        assert "STABLE FOUNDATION" in packet
        assert len(packet.encode()) > 16384
        assert result["packet_sections"][1]["utf8_bytes"] > saved_cap // 2
        assert preimages == {
            path: hashlib.sha256(path.read_bytes()).hexdigest() for path in originals
        }
        assert (
            result["conversation_context"]["effective_maximum_packet_bytes"]
            == saved_cap
        )
        assert observed[0]["maximum_packet_bytes"] > saved_cap - 200
        assert result["genesis"]["status"] == "available"
        assert result["effective_configuration_ack"][
            "delivery_budget"
        ] == delivery_budget(8192, saved_cap)
        assert [p["name"] for p in result["packet_sections"]] == [
            "evidence",
            "continuity",
            "foundation",
        ]
        assert result["delivery"]["sections"] == result["packet_sections"]
        assert result["effective_configuration_ack"]["delivery_budget_id"] == digest(
            delivery_budget(8192, saved_cap)
        )
        compact = _ordinary(
            remote,
            "Explain engine.py:2 and tests/test_engine.py; read-only.",
            context_handle=result["context_handle"],
            turn_override={"max_bytes": 8192, "task_guidance": "off"},
            continuity={
                "current_conversation_id": "current",
                "current_turn_id": "turn-compact",
            },
        )
        assert compact["controls"]["delivery_budget_id"] == digest(
            delivery_budget(8192, saved_cap)
        )
        assert compact["controls"]["continuity_control_source"] == "repository_saved"
    finally:
        remote.dispatch(
            {
                "op": "close",
                "repo_scope": str(lab.repo),
                "client_id": "codex:workspace-shield",
                "context_handle": result["context_handle"],
            }
        )


def test_genesis_refuses_fifo_without_opening_it(tmp_path, monkeypatch):
    import os

    from anisguard.core import storage_layout

    path = tmp_path / ".agents/memory/project_genesis.md"
    path.parent.mkdir(parents=True)
    os.mkfifo(path)

    def forbidden(*args, **kwargs):
        raise AssertionError("Special-file path must be rejected before open")

    monkeypatch.setattr(storage_layout.os, "open", forbidden)
    result = read_project_genesis(tmp_path)
    assert result["status"] == "unavailable"
    assert result["reason"] == "foundation_path_unavailable"


def test_bounded_state_read_refuses_fifo_and_oversized_reads(tmp_path):
    import os

    from anisguard.core.storage_layout import StorageLayoutError, storage_layout

    path = tmp_path / ".agents/shield_config.json"
    path.parent.mkdir()
    os.mkfifo(path)
    with pytest.raises(StorageLayoutError, match="regular file"):
        storage_layout(tmp_path).read_bytes(".agents/shield_config.json", 262144)
    path.unlink()
    path.write_bytes(b"x" * 100)
    assert (
        len(storage_layout(tmp_path).read_bytes(".agents/shield_config.json", 20)) == 21
    )


@pytest.mark.parametrize("saved_cap", [1024, 2048])
def test_small_saved_history_cap_preserves_source_and_foundation(
    lab_http,  # noqa: F811
    monkeypatch,
    saved_cap,  # noqa: F811
):  # noqa: F811
    from context_controller_host import HTTPController

    lab, url = lab_http
    memory = lab.repo / ".agents/memory"
    memory.mkdir(parents=True, exist_ok=True)
    (memory / "project_genesis.md").write_text("Stable project foundation")
    (lab.repo / ".agents/shield_config.json").write_text(
        json.dumps({"continuity_packet_max_bytes": saved_cap})
    )

    def forbidden(*args, **kwargs):
        raise AssertionError("Known-insufficient history cap must not sample")

    monkeypatch.setattr(insights, "sample_conversation_context", forbidden)
    remote = HTTPController(url, lab.repo)
    result = _ordinary(
        remote,
        "Explain engine.py:2 and tests/test_engine.py; read-only.",
        continuity={},
        response_mode="diagnostic",
    )
    try:
        assert "return 4  # current gap ceiling" in result["packet"]
        assert "Stable project foundation" in result["packet"]
        assert (
            result["conversation_context"]["reason"]
            == "continuity_budget_too_small_for_provenance"
        )
        assert result["packet_sections"][1]["utf8_bytes"] == 0
    finally:
        remote.dispatch(
            {
                "op": "close",
                "repo_scope": str(lab.repo),
                "client_id": "codex:workspace-shield",
                "context_handle": result["context_handle"],
            }
        )
