"""Focused safety and evidence tests for the staged runtime qualifier."""

from __future__ import annotations

import hashlib
import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts import qualify_context_runtime as qualifier


def test_required_checks_are_frozen_and_boolean_contract_is_explicit():
    assert isinstance(qualifier.REQUIRED_CHECKS, frozenset)
    assert len(qualifier.REQUIRED_CHECKS) == 19
    assert "first_turn_human_profile" in qualifier.REQUIRED_CHECKS
    assert "controlled_continuity_seen" in qualifier.REQUIRED_CHECKS


def test_genesis_drift_withholds_only_the_handoff_and_reaccounts_history():
    from anisguard.controller.context_controller import _withhold_handoff_for_genesis

    handoff = "Verified synthetic handoff — nursery.\n"
    history = "Independent workspace history.\n"
    receipt = {
        "status": "available",
        "handoff": {
            "status": "verified",
            "request_id": "compact-" + "a" * 24,
            "genesis_sha256": "old-genesis-sha",
            "packet_utf8_bytes": len(handoff.encode()),
            "packet_sha256": hashlib.sha256(handoff.encode()).hexdigest(),
        },
    }
    section, delivered = _withhold_handoff_for_genesis(
        handoff + history, receipt, {"status": "available", "sha256": "different-sha"}
    )
    assert section == history
    assert delivered["status"] == "available"
    assert delivered["handoff"]["reason"] == "handoff_genesis_unavailable_or_changed"
    assert delivered["packet_utf8_bytes"] == len(history.encode())
    assert delivered["packet_sha256"] == hashlib.sha256(history.encode()).hexdigest()


def test_history_evidence_requires_history_source_locator_and_body():
    marker = "history-only-unique-marker"
    transcript = "/isolated/path/to/your/home/sessions/rollout-fixture-id.jsonl"
    packet = json.dumps(
        {
            "sections": [
                {
                    "conversation_id": "fixture-id",
                    "source_path": transcript,
                    "locator": "response_item:line:3:part:0",
                    "content": f"Archived synthetic marker {marker}.",
                }
            ]
        }
    )
    assert qualifier._has_history_section(packet, transcript, "fixture-id", marker)
    missing_locator = json.dumps(
        {
            "sections": [
                {
                    "conversation_id": "fixture-id",
                    "source_path": transcript,
                    "locator": "step:2",
                    "content": marker,
                }
            ]
        }
    )
    assert not qualifier._has_history_section(
        missing_locator, transcript, "fixture-id", marker
    )
    other_source = json.dumps(
        {
            "sections": [
                {
                    "conversation_id": "other",
                    "source_path": "/repo/note.md",
                    "locator": "response_item:line:3:part:0",
                    "content": marker,
                }
            ]
        }
    )
    assert not qualifier._has_history_section(
        other_source, transcript, "fixture-id", marker
    )
    assert not qualifier._has_history_section(
        packet, transcript + marker, "fixture-id", marker
    )


@pytest.mark.parametrize("kind", ["unstructured", "foreign_source", "metadata_only"])
def test_history_evidence_refuses_marker_cooccurrence_without_matching_source(kind):
    marker = "history-only-unique-marker"
    transcript = "/isolated/path/to/your/home/sessions/rollout-fixture-id.jsonl"
    if kind == "unstructured":
        packet = marker + " fixture-id locator"
    else:
        packet = json.dumps(
            {
                "marker": marker,
                "sections": [
                    {
                        "conversation_id": "fixture-id",
                        "source_path": (
                            "/foreign/repo/fixture-id.md"
                            if kind == "foreign_source"
                            else transcript
                        ),
                        "locator": "response_item:line:3:part:0",
                        "content": marker
                        if kind == "foreign_source"
                        else "No marker here.",
                    }
                ],
            }
        )
    assert not qualifier._has_history_section(packet, transcript, "fixture-id", marker)


def _process_state(pid: int) -> str | None:
    try:
        fields = Path(f"/proc/{pid}/stat").read_text().split()
        return fields[2]
    except (FileNotFoundError, ProcessLookupError):
        return None


@pytest.mark.parametrize("parent_mode", ["exit", "ignore-term"])
def test_run_protocol_kills_descendants_even_after_host_exits(
    tmp_path, monkeypatch, parent_mode
):
    host = tmp_path / "fake_host.py"
    pid_file = tmp_path / "descendant.pid"
    host.write_text(
        "import os, signal, subprocess, sys, time\n"
        "from pathlib import Path\n"
        "child = subprocess.Popen([sys.executable, '-c', "
        '"import signal,time; '
        'signal.signal(signal.SIGTERM, signal.SIG_IGN); time.sleep(60)"])\n'
        f"Path({str(pid_file)!r}).write_text(str(child.pid))\n"
        + (
            "signal.signal(signal.SIGTERM, signal.SIG_IGN)\n"
            if parent_mode == "ignore-term"
            else ""
        )
        + ("time.sleep(60)\n" if parent_mode == "ignore-term" else ""),
        encoding="utf-8",
    )
    repo = tmp_path / "repo"
    repo.mkdir()
    home = tmp_path / "home"
    home.mkdir()
    evidence = tmp_path / "evidence"
    evidence.mkdir()
    launched: list[subprocess.Popen] = []
    real_popen = subprocess.Popen

    def tracked_popen(*args, **kwargs):
        proc = real_popen(*args, **kwargs)
        launched.append(proc)
        return proc

    monkeypatch.setattr(qualifier.subprocess, "Popen", tracked_popen)
    child_pid = None
    try:
        with pytest.raises(TimeoutError):
            qualifier._run_protocol(
                host, tmp_path / "unused-native", repo, home, evidence, 0.12
            )
        child_pid = int(pid_file.read_text())
        assert launched and launched[0].poll() is not None
        deadline = time.monotonic() + 2
        while time.monotonic() < deadline and _process_state(child_pid) not in {
            None,
            "Z",
        }:
            time.sleep(0.02)
        assert _process_state(child_pid) in {None, "Z"}
    finally:
        if launched:
            try:
                os.killpg(launched[0].pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            if launched[0].poll() is None:
                launched[0].wait(timeout=2)
        if child_pid:
            try:
                os.kill(child_pid, signal.SIGKILL)
            except ProcessLookupError:
                pass


def test_execution_failure_receipt_keeps_protocol_progress_and_hashed_evidence(
    tmp_path, monkeypatch
):
    runtime = tmp_path / "runtime"
    runtime.mkdir()
    host, native = runtime / "host.py", runtime / "gem-core"
    host.write_text("pass\n", encoding="utf-8")
    native.write_bytes(b"native")
    native.chmod(0o755)
    manifest = {"runtime_id": "fixture-runtime"}
    monkeypatch.setattr(
        qualifier,
        "_validate_runtime",
        lambda _runtime: (
            runtime,
            manifest,
            host,
            native,
            "manifest-hash",
            "native-hash",
        ),
    )

    def interrupted(_host, _native, repo, _home, evidence, _timeout, progress=None):
        assert progress is not None
        progress.update(
            {
                "command": [
                    "python",
                    str(_host),
                    "--repo",
                    str(repo),
                    "--native",
                    str(_native),
                ],
                "request_id": "codex-ordinary-fixture",
                "request_sha256": "request-hash",
                "episode_ids": ["episode-fixture"],
                "receipt_ids": ["receipt-profile-fixture"],
                "focus_ids": [],
                "responses": [{"method": "tools/call", "summary": {"success": True}}],
            }
        )
        raise TimeoutError("failure after profile creation")

    monkeypatch.setattr(qualifier, "_run_protocol", interrupted)
    output = tmp_path / "output"
    receipt = qualifier.qualify(runtime, output)
    assert receipt["success"] is False
    assert set(receipt["checks"]) == qualifier.REQUIRED_CHECKS
    assert receipt["checks"]["execution_completed"] is False
    assert all(type(value) is bool for value in receipt["checks"].values())
    assert receipt["command"] and receipt["request_id"] == "codex-ordinary-fixture"
    assert receipt["episode_ids"] == ["episode-fixture"]
    assert receipt["receipt_ids"] == ["receipt-profile-fixture"]
    progress_file = output / "evidence/progress.json"
    assert progress_file.is_file()
    progress = json.loads(progress_file.read_text())
    assert progress["receipt_ids"] == ["receipt-profile-fixture"]
    assert any(item["path"] == "evidence/progress.json" for item in receipt["evidence"])


def test_sustained_turn_requires_matching_capture_counter_and_packet(tmp_path):
    packet = "qualified UTF-8 proof λ"
    digest = hashlib.sha256(packet.encode()).hexdigest()
    request_id, episode_id = "codex-ordinary-" + "1" * 32, "episode-" + "2" * 32
    payload = {
        "success": True,
        "repo_scope": str(tmp_path),
        "response_mode": "compact",
        "host_response_schema_version": 2,
        "request_id": request_id,
        "packet": packet,
        "learning": {
            "episode_id": episode_id,
            "capture_status": "captured",
            "review_status": "unreviewed",
        },
        "retention": {
            "episode_id": episode_id,
            "episode_captured": True,
            "counter_scope": "current_engine_process",
            "engine_request_count": 1,
        },
        "delivery": {
            "packet_sha256": digest,
            "packet_utf8_bytes": len(packet.encode()),
        },
    }
    assert qualifier._sustained_turn(payload, 130, 1, tmp_path) == (
        request_id,
        episode_id,
        digest,
        len(packet.encode()),
    )
    with pytest.raises(RuntimeError, match="expected engine count 130"):
        qualifier._sustained_turn(payload, 130, 130, tmp_path)
    payload["delivery"]["packet_utf8_bytes"] = len(packet)
    with pytest.raises(RuntimeError, match="byte count differs"):
        qualifier._sustained_turn(payload, 130, 1, tmp_path)
    payload["learning"]["capture_status"] = "not_captured"
    with pytest.raises(RuntimeError, match="unreviewed capture"):
        qualifier._sustained_turn(payload, 130, 1, tmp_path)


def test_capture_snapshot_rejects_missing_or_changed_rotated_episode(
    tmp_path, monkeypatch
):
    monkeypatch.setattr(qualifier, "ACTIVE_EPISODES", 2)
    store = tmp_path / ".agents/experimental-controller/learning"
    records = store / "episodes"
    records.mkdir(parents=True)
    turns = []
    for ordinal in (1, 2, 3):
        identifier = f"episode-{ordinal:032d}"
        request_id, text = f"request-{ordinal}", f"synthetic turn {ordinal}"
        request = {
            "request_id": request_id,
            "repo_scope": str(tmp_path),
            "host_context": {"current_request": text},
        }
        packet = "Fixture evidence."
        request_bytes = json.dumps(
            request, ensure_ascii=False, sort_keys=True, separators=(",", ":")
        ).encode()
        turn = {
            "turn": ordinal,
            "episode_id": identifier,
            "request_id": request_id,
            "request_sha256": hashlib.sha256(request_bytes).hexdigest(),
            "packet_sha256": hashlib.sha256(packet.encode()).hexdigest(),
        }
        qualifier._write_json(
            records / f"{identifier}.json",
            {
                "id": identifier,
                "repo_scope": str(tmp_path),
                "reviewed": False,
                "request": request,
                "prediction": {"packet": packet},
            },
        )
        turn["capture_sha256"] = qualifier._capture_hash(tmp_path, turn, text)
        turns.append(turn)
    index = {
        "repo_scope": str(tmp_path),
        "archived_count": 1,
        "episodes": [
            {
                "id": row["episode_id"],
                "request_id": row["request_id"],
                "reviewed": False,
            }
            for row in turns[1:]
        ],
    }
    qualifier._write_json(store / "episodes.json", index)
    first_id = turns[0]["episode_id"]
    first = records / f"{first_id}.json"
    snapshot = qualifier._capture_snapshot(tmp_path, turns)
    assert snapshot["active_count"] == 2
    assert snapshot["archived_count"] == 1
    assert snapshot["episode_sha256"][first_id] == qualifier._sha(first)
    original = json.loads(first.read_bytes())
    original["prediction"]["packet"] = "Replaced archived packet."
    qualifier._write_json(first, original)
    with pytest.raises(RuntimeError, match="disagrees with ordinary request request-1"):
        qualifier._capture_hash(tmp_path, turns[0], "synthetic turn 1")
    with pytest.raises(RuntimeError, match="Durable capture disagrees with turn 1"):
        qualifier._capture_snapshot(tmp_path, turns)
    first.unlink()
    with pytest.raises(RuntimeError, match="Durable episode identities differ"):
        qualifier._capture_snapshot(tmp_path, turns)
