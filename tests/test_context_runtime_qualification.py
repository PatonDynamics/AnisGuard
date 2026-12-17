"""Isolation and failure-receipt tests for frozen-runtime qualification."""

from __future__ import annotations

import hashlib
import json
import shutil
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from scripts import qualify_context_runtime as qualification  # noqa: E402
from scripts.prepare_context_runtime import code_closure, prepare  # noqa: E402


@pytest.fixture(scope="module")
def runtime(tmp_path_factory, experimental_core_binary) -> Path:
    """Build from current code and the shared native fixture, including on CI."""
    source = tmp_path_factory.mktemp("qualification-source")
    for name, raw in code_closure(REPO).items():
        target = source / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(raw)
    frozen = source / ".codex/recovery/frozen"
    prepare(source, experimental_core_binary, frozen)
    try:
        yield frozen
    finally:
        # Only this fixture's directories are unsealed for pytest cleanup.
        for path in frozen.rglob("*"):
            if path.is_dir():
                path.chmod(0o755)
        frozen.chmod(0o755)


def assert_hashed_evidence(output: Path, receipt: dict) -> None:
    assert receipt["evidence"]
    for item in receipt["evidence"]:
        path = output / item["path"]
        assert path.is_file()
        assert hashlib.sha256(path.read_bytes()).hexdigest() == item["sha256"]


def assert_evidence_contains(receipt: dict, *relative_paths: str) -> None:
    paths = {item["path"] for item in receipt["evidence"]}
    assert set(relative_paths) <= paths


def test_preflight_rejects_modified_runtime_before_creating_output(tmp_path, runtime):
    broken = tmp_path / "tampered-runtime"
    shutil.copytree(runtime, broken)
    host = broken / "context_controller_host.py"
    host.chmod(0o644)
    host.write_bytes(host.read_bytes() + b"\n# modified after sealing\n")
    output = tmp_path / "qualification"

    with pytest.raises(ValueError, match="identity mismatch"):
        qualification.qualify(broken, output)

    assert not output.exists()


@pytest.mark.parametrize("destination_kind", ["existing", "linked"])
def test_output_must_be_a_new_unlinked_directory(tmp_path, runtime, destination_kind):
    destination = tmp_path / "qualification"
    if destination_kind == "existing":
        destination.mkdir()
        (destination / "owner-data.txt").write_text("preserve me", encoding="utf-8")
    else:
        target = tmp_path / "owner-target"
        target.mkdir()
        (target / "owner-data.txt").write_text("preserve me", encoding="utf-8")
        destination.symlink_to(target, target_is_directory=True)

    with pytest.raises((ValueError, FileExistsError)):
        qualification.qualify(runtime, destination)

    target = destination.resolve() if destination.is_symlink() else destination
    assert (target / "owner-data.txt").read_text(encoding="utf-8") == "preserve me"


def test_relative_output_path_is_rejected_without_creating_it(
    tmp_path, runtime, monkeypatch
):
    monkeypatch.chdir(tmp_path)
    destination = Path("relative-qualification")

    with pytest.raises(ValueError, match="absolute"):
        qualification.qualify(runtime, destination)

    assert not destination.exists()


def test_transport_failure_after_profile_mutations_writes_receipt_and_reaps_child(
    tmp_path, runtime, monkeypatch
):
    output = tmp_path / "failed-qualification"
    children = []
    real_popen = qualification.subprocess.Popen

    def record_child(*args, **kwargs):
        child = real_popen(*args, **kwargs)
        children.append(child)
        return child

    monkeypatch.setattr(qualification.subprocess, "Popen", record_child)
    real_call = qualification._Protocol.call
    created_profiles = 0

    def fail_after_two_profile_writes(
        client, method, params=None, *, notification=False
    ):
        nonlocal created_profiles
        result = real_call(client, method, params, notification=notification)
        if (
            method == "tools/call"
            and (params or {}).get("name") == "controller_developer_profile"
        ):
            args = (params or {}).get("arguments", {})
            if args.get("action") == "create":
                created_profiles += 1
                if created_profiles == 2:
                    raise TimeoutError("injected transport loss after profile writes")
        return result

    monkeypatch.setattr(qualification._Protocol, "call", fail_after_two_profile_writes)
    receipt = qualification.qualify(runtime, output, timeout_seconds=8)

    assert receipt["success"] is False
    assert receipt["checks"]["execution_completed"] is False
    assert "injected transport loss" in receipt["failure"]
    assert receipt["command"][1] == str(runtime / "context_controller_host.py")
    assert receipt["command"][2:4] == ["--repo", str(output / "fixture/repo")]
    assert receipt["receipt_ids"]
    assert receipt["response_summaries"]
    assert (output / "qualification.json").is_file()
    assert_hashed_evidence(output, receipt)
    fixture_repo = output / "fixture/repo"
    alpha = (
        fixture_repo / ".agents/experimental-controller/learning/profiles/human-alpha"
    )
    beta = fixture_repo / ".agents/experimental-controller/learning/profiles/human-beta"
    assert alpha.is_dir() and beta.is_dir()
    registry = json.loads(
        (fixture_repo / ".agents/working/developer-profiles-v1.json").read_text(
            encoding="utf-8"
        )
    )
    assert {"human-alpha", "human-beta"} <= set(registry["profiles"])
    assert registry["active_profile_id"] == "default"
    assert_evidence_contains(
        receipt,
        "fixture/repo/.agents/working/developer-profiles-v1.json",
        "evidence/progress.json",
    )
    assert children and all(child.poll() is not None for child in children)


def test_real_stdio_qualification_proves_fixture_isolation_and_default_route(
    tmp_path, runtime, monkeypatch
):
    ordinary_calls = []
    real_call = qualification._Protocol.call

    def observe_call(client, method, params=None, *, notification=False):
        if (
            method == "tools/call"
            and (params or {}).get("name") == "controller_run_turn"
        ):
            ordinary_calls.append(params["arguments"])
        return real_call(client, method, params, notification=notification)

    monkeypatch.setattr(qualification._Protocol, "call", observe_call)
    output = tmp_path / "successful-qualification"
    receipt = qualification.qualify(runtime, output, timeout_seconds=20)

    assert receipt["success"] is True
    assert receipt["schema_version"] == 1
    assert receipt["kind"] == "context_runtime_qualification"
    assert receipt["runtime_id"]
    assert len(receipt["manifest_sha256"]) == 64
    assert len(receipt["native_sha256"]) == 64
    assert receipt["checks"] and all(
        isinstance(value, bool) for value in receipt["checks"].values()
    )
    assert receipt["checks"]["ordinary_compact_turn"] is True
    assert receipt["checks"]["first_turn_human_profile"] is True
    assert receipt["checks"]["controlled_continuity_seen"] is True
    assert receipt["checks"]["wrong_scope_refused"] is True
    assert receipt["checks"]["invalid_handle_refused"] is True
    assert receipt["checks"]["profile_learning_separate"] is True
    assert receipt["checks"]["focus_cancelled"] is True
    assert receipt["checks"]["handles_closed"] is True
    assert receipt["repo_scope"] == str((output / "fixture/repo").resolve())
    assert receipt["caller_repo_scope"] == str(REPO)
    assert len(receipt["episode_ids"]) >= 2
    assert len(set(receipt["episode_ids"])) == len(receipt["episode_ids"])
    assert all(receipt["episode_ids"])
    assert ordinary_calls[0]["developer_profile_id"] == "human-alpha"
    assert "context_handle" not in ordinary_calls[0]
    assert "response_mode" not in ordinary_calls[0]
    assert_hashed_evidence(output, receipt)

    fixture_repo = output / "fixture/repo"
    profiles = fixture_repo / ".agents/experimental-controller/learning/profiles"
    alpha_index = profiles / "human-alpha/episodes.json"
    beta_index = profiles / "human-beta/episodes.json"
    assert alpha_index.is_file() and beta_index.is_file()
    alpha = json.loads(alpha_index.read_text(encoding="utf-8"))
    beta = json.loads(beta_index.read_text(encoding="utf-8"))
    assert alpha.get("episodes")
    assert beta.get("episodes")
    assert_evidence_contains(
        receipt,
        "fixture/repo/.agents/working/developer-profiles-v1.json",
        "fixture/repo/.agents/experimental-controller/learning/profiles/human-alpha/episodes.json",
        "fixture/repo/.agents/experimental-controller/learning/profiles/human-beta/episodes.json",
    )
    assert {row.get("id") for row in alpha["episodes"]} == {receipt["episode_ids"][0]}
    assert {row.get("id") for row in beta["episodes"]} == {receipt["episode_ids"][1]}
    first_episode = json.loads(
        (
            profiles / "human-alpha/episodes" / f"{receipt['episode_ids'][0]}.json"
        ).read_text()
    )
    assert receipt["request_id"] == first_episode["request"]["request_id"]
    transcript = next((output / "fixture/path/to/your/home/sessions").rglob("*.jsonl"))
    conversation = [json.loads(line) for line in transcript.read_text().splitlines()]
    history_text = conversation[1]["payload"]["content"][0]["text"]
    marker = next(
        word.rstrip(".")
        for word in history_text.split()
        if word.startswith("history-only-")
    )
    assert marker not in (fixture_repo / "qualification-note.md").read_text()
    assert marker not in ordinary_calls[0]["request"]["text"]
    assert qualification._has_history_section(
        first_episode["prediction"]["packet"],
        str(transcript),
        receipt["conversation_id"],
        marker,
    )
    registry = json.loads(
        (fixture_repo / ".agents/working/developer-profiles-v1.json").read_text(
            encoding="utf-8"
        )
    )
    assert registry["active_profile_id"] == "default"
    # The qualification must not create a shared/default learning store beside the
    # profile-specific stores; all learning belongs to its synthetic fixture.
    shared_store = (
        fixture_repo / ".agents/experimental-controller/learning/episodes.json"
    )
    assert not shared_store.exists()
