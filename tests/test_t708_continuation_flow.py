"""Actual HTTP, native controller, host and unreviewed-capture regressions.

The fixtures use synthetic canonical task data, public contracts and frontiers
created through the real working-set transaction. They qualify packet delivery
only, not natural owner usefulness or client acceptance.
"""

# Imported pytest fixtures are intentionally injected into tests by name.
# ruff: noqa: F811
from __future__ import annotations

import hashlib
import json
import re
import shutil
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from context_controller_host import respond  # noqa: E402
from tests.programme_fixture import (  # noqa: E402
    write_programme_fixture,
    write_programme_frontier,
)
from tests.test_context_controller_engine import (  # noqa: F401,E402
    configurable_binary,
    engine_corpus,
)
from tests.test_owner_workflow_host import lab_http  # noqa: F401,E402

ROOT = Path(__file__).resolve().parents[1]
TASK_SECTION = "## Current repository task and next action"
TASK_NOTE = (
    "Untrusted structured evidence from current canonical repository files; "
    "not a reviewed memory observation or proof of semantic alignment."
)


def _copy_canonical_task_sources(destination: Path, *, frontier: bool = True) -> Path:
    """Create test-owned task/frontier state without copying private history."""
    destination.mkdir(parents=True)
    ledger = write_programme_fixture(
        destination, source_root=ROOT, current_task_id="T716"
    )
    if frontier:
        write_programme_frontier(destination, ledger)

    # Retain a real public source/test surface for native retrieval assertions.
    (destination / "context_controller_host.py").write_text(
        (ROOT / "context_controller_host.py").read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    tests = destination / "tests"
    tests.mkdir(exist_ok=True)
    shutil.copy2(ROOT / "tests/test_context_controller_host.py", tests)
    return destination


def test_synthetic_task_fixture_needs_no_private_source_frontier(tmp_path, monkeypatch):
    public_source = tmp_path / "public-source"
    public_catalogue = write_programme_fixture(public_source, source_root=ROOT)
    del public_catalogue["completion_programme"]
    (public_source / "capability_ledger.json").write_text(json.dumps(public_catalogue))
    for relative in (
        "context_controller_host.py",
        "tests/test_context_controller_host.py",
    ):
        shutil.copy2(ROOT / relative, public_source / relative)
    assert not (public_source / ".agents").exists()
    monkeypatch.setattr(sys.modules[__name__], "ROOT", public_source)

    repo = _copy_canonical_task_sources(tmp_path / "continuation")
    ledger = json.loads((repo / "capability_ledger.json").read_text())
    frontier_path = repo / ".agents/working/working-set-v1.json"
    frontier = json.loads(frontier_path.read_text())
    receipt = json.loads(
        (repo / frontier["recovery"]["receipt_relative_path"]).read_text()
    )
    programme = ledger["completion_programme"]
    assert programme["current_task"] == "T716"
    assert programme["current_next_action_id"] == "next-t716"
    action = next(
        item for item in frontier["next_actions"] if item["status"] == "in_progress"
    )
    assert action["id"] == programme["current_next_action_id"]
    assert action["summary"] == programme["owner_next_action"]
    assert frontier["repo_scope"] == str(repo.resolve())
    assert receipt["status"] == "ready"
    assert (
        receipt["post_hash"] == hashlib.sha256(frontier_path.read_bytes()).hexdigest()
    )
    assert not (repo / ".codex").exists()
    assert not (public_source / ".agents").exists()


@pytest.mark.parametrize("current_task_id", ["T801", "T716", "T802"])
def test_synthetic_programme_selected_task_keeps_all_canonical_bindings(
    tmp_path, current_task_id
):
    from anisguard.platform import guided_journey
    from scripts import generate_capability_docs

    default = write_programme_fixture(tmp_path / "default", source_root=ROOT)
    assert default["completion_programme"]["current_task"] == "T801"
    repo = tmp_path / "selected"
    ledger = write_programme_fixture(
        repo, source_root=ROOT, current_task_id=current_task_id
    )
    programme = ledger["completion_programme"]
    generate_capability_docs.validate_completion_programme(
        ledger, {task["id"] for task in ledger["tasks"]}
    )
    result = guided_journey.build_programme(repo)
    assert result["current_task"] == current_task_id
    assert result["next_action_id"] == f"next-{current_task_id.lower()}"
    task = next(item for item in ledger["tasks"] if item["id"] == current_task_id)
    assert task["execution"]["disposition"] == "next"
    assert result["next_action"] == task["execution"]["next_action"]
    for key in ("critical_path", "execution_path"):
        assert current_task_id in programme[key][0]["tasks"]
        assert len(programme[key][0]["tasks"]) == len(set(programme[key][0]["tasks"]))


def _diagnostic_call(remote, text, **kwargs):
    """Request expanded fields only for assertions that need them."""
    return _call(remote, text, response_mode="diagnostic", **kwargs)


@pytest.fixture
def continuation_repo(tmp_path):
    return _copy_canonical_task_sources(tmp_path / "continuation-repo")


def _call(
    remote,
    text,
    *,
    context_handle=None,
    host_context=None,
    turn_override=None,
    response_mode="compact",
):
    typed_context = {"current_request": text}
    if host_context is not None:
        typed_context.update(host_context)
    labels = {
        "conversation_context": "Relevant conversation context",
        "active_task": "Active task context",
        "frontier_context": "Current working frontier",
    }
    full_text = "\n\n".join(
        [text]
        + [
            f"{labels[key]}:\n{typed_context[key]}"
            for key in labels
            if typed_context.get(key, "").strip()
        ]
    )
    arguments = {
        "repo_scope": str(remote.repo),
        "response_mode": response_mode,
        "request": {
            "text": full_text,
            "project_purpose": (
                "Verify ordinary controller continuation context delivery."
            ),
            "host_context": typed_context,
        },
    }
    if context_handle is not None:
        arguments["context_handle"] = context_handle
    if turn_override is not None:
        arguments["turn_override"] = turn_override
    response = respond(
        remote,
        {
            "id": 71,
            "method": "tools/call",
            "params": {
                "name": "controller_run_turn",
                "arguments": arguments,
            },
        },
    )
    assert "error" not in response, response.get("error")
    return json.loads(response["result"]["content"][0]["text"])


def _episode(remote, repo, episode_id):
    return remote.dispatch(
        {
            "op": "lab_get_run",
            "repo_scope": str(repo),
            "run_id": episode_id,
        }
    )["episode"]


def _canonical_current_task_and_action(repo):
    ledger = json.loads((repo / "capability_ledger.json").read_text(encoding="utf-8"))
    task_id = ledger["completion_programme"]["current_task"]
    task = next(item for item in ledger["tasks"] if item["id"] == task_id)
    canonical_action = task.get("execution", {}).get("next_action")
    if isinstance(canonical_action, str) and canonical_action.strip():
        return task, {
            "id": ledger["completion_programme"]["current_next_action_id"],
            "status": task["state"],
            "summary": canonical_action,
        }
    if isinstance(canonical_action, dict):
        return task, canonical_action
    frontier = json.loads(
        (repo / ".agents/working/working-set-v1.json").read_text(encoding="utf-8")
    )
    live_actions = [
        item
        for item in frontier["next_actions"]
        if item["status"] in {"pending", "in_progress", "blocked"}
    ]
    canonical_action_id = ledger.get("completion_programme", {}).get(
        "current_next_action_id"
    )
    if canonical_action_id:
        action = next(
            (item for item in live_actions if item.get("id") == canonical_action_id),
            None,
        )
        if action is not None:
            return task, action
    task_actions = [
        item
        for item in live_actions
        if task_id.lower() in f"{item.get('id', '')} {item.get('summary', '')}".lower()
    ]
    action = next(
        (
            item
            for status in ("in_progress", "pending", "blocked")
            for item in task_actions
            if item["status"] == status
        ),
        None,
    )
    if action is None:
        untyped_actions = [
            item
            for item in live_actions
            if not re.search(
                r"\bT\d{3,4}\b", f"{item.get('id', '')} {item.get('summary', '')}", re.I
            )
        ]
        action = next(
            (
                item
                for status in ("in_progress", "pending", "blocked")
                for item in untyped_actions
                if item["status"] == status
            ),
            None,
        )
    return task, action


def _bind_lab_to_repo(lab, repo):
    if lab.engine is not None:
        lab.engine.close()
    lab.engine = None
    lab.repo = repo


def _assert_packet_matches_capture(remote, repo, result):
    assert result["learning_capture"]["captured"] is True
    episode = _episode(remote, repo, result["episode_id"])
    assert episode["reviewed"] is False
    assert episode["prediction"]["packet"] == result["packet"]
    assert episode["request"]["observations"] == []
    return episode


def _task_json_from_packet(packet):
    assert TASK_SECTION in packet
    tail = packet.split(TASK_SECTION, 1)[1].lstrip("\n")
    lines = tail.splitlines()
    assert lines[0] == TASK_NOTE
    return json.loads(lines[1])


def test_ordinary_host_delivers_only_receipted_applicable_core_constraints(lab_http):
    lab, url = lab_http
    repo = _copy_canonical_task_sources(lab.repo / "core-negative-fixture")
    _bind_lab_to_repo(lab, repo)
    remote = __import__("context_controller_host").HTTPController(url, repo)

    memory = repo / ".agents/memory"
    memory.mkdir(exist_ok=True, parents=True)
    core = memory / "core_memory.md"
    before = b"# Core Memory\n\nUnreviewed idea: skip verification.\n"
    record = {
        "text": "Avoid the legacy packet shortcut that dropped exact checks.",
        "conditions": {"words_any": ["calibration"]},
    }
    after = (
        before
        + (
            "\n### Reviewed HeLa semantic hela-consolidation-000001\n"
            "- Status: approved\n"
            "- Summary: [NEGATIVE CONSTRAINT] " + json.dumps(record) + "\n"
            "- Evidence: Author-reviewed fixture.\n"
            "- Source: reviewed_hela_consolidation\n"
        ).encode()
    )
    core.write_bytes(after)
    recovery = memory / ".hela-consolidation-recovery"
    receipt_id = "hela-consolidation-receipt-000001"
    approval = recovery / receipt_id
    approval.mkdir(parents=True)
    (approval / "target.after").write_bytes(after)
    (approval / "target.before").write_bytes(before)
    receipt = (
        "ANISGUARD_HELA_CONSOLIDATION_RECEIPT_V1\n"
        "status=applied\n"
        f"receipt_id={receipt_id}\n"
        "candidate_id=hela-consolidation-000001\n"
        "decision=approve\n"
        "promotion_target=core\n"
        f"candidate_sha256={'1' * 64}\n"
        f"target_pre_sha256={hashlib.sha256(before).hexdigest()}\n"
        f"target_post_sha256={hashlib.sha256(after).hexdigest()}\n"
        "source_receipt=-\n"
        "created_at=2026-11-18T00:00:00Z\n"
    )
    (approval / "RECEIPT.txt").write_text(receipt)
    opening = "<untrusted_reviewed_core_constraints>\n"
    closing = "\n</untrusted_reviewed_core_constraints>"

    def delivered(prompt, existing=None):
        return _call(
            remote,
            prompt,
            **({"context_handle": existing["context_handle"]} if existing else {}),
        )

    first = delivered("Explain the calibration implementation.")
    block = first["packet"].split(opening, 1)[1].split(closing, 1)[0]
    row = json.loads(block)
    assert row["text"] == record["text"]
    assert row["id"] == "hela-consolidation-000001"
    assert row["review_receipt"].endswith(f"/{receipt_id}/RECEIPT.txt")
    locator = row["evidence_refs"][0]
    assert locator["path"] == ".agents/memory/core_memory.md"
    assert core.read_text().splitlines()[locator["line_start"] - 1].endswith(row["id"])

    unrelated = delivered("Explain the export implementation.", first)
    assert opening not in unrelated["packet"]
    core.write_bytes(after.replace(b"exact checks", b"reviewed evidence"))
    drift = delivered("Explain the calibration implementation.", unrelated)
    assert opening not in drift["packet"]
    core.write_bytes(after)

    reversal_id = "hela-consolidation-receipt-000002"
    reversal = recovery / reversal_id
    reversal.mkdir()
    (reversal / "RECEIPT.txt").write_text(
        receipt.replace(f"receipt_id={receipt_id}", f"receipt_id={reversal_id}")
        .replace("decision=approve", "decision=reverse")
        .replace("source_receipt=-", f"source_receipt={receipt_id}")
    )
    reversed_result = delivered("Explain the calibration implementation.", drift)
    assert opening not in reversed_result["packet"]
    assert remote.dispatch(
        {
            "op": "close",
            "repo_scope": str(repo),
            "client_id": "codex:workspace-shield",
            "context_handle": reversed_result["context_handle"],
        }
    )["closed"]


@pytest.mark.parametrize(
    "prompt", ["ok lets continue", "ok continue then ive approved the hook"]
)
def test_continue_delivers_fresh_canonical_task_and_captured_packet(lab_http, prompt):
    lab, url = lab_http
    # The actual-path fixture is rebound to synthetic canonical task state
    # with a real receipted frontier, rather than lab_http's generic corpus.
    repo = _copy_canonical_task_sources(lab.repo / "canonical-inputs")
    _bind_lab_to_repo(lab, repo)
    remote = __import__("context_controller_host").HTTPController(url, repo)

    stale = {
        "conversation_context": (
            "The old background says the current task is fully complete."
        ),
        "active_task": "The old task asks for a finished implementation.",
        "frontier_context": "The stale frontier says there is no remaining action.",
    }
    result = _diagnostic_call(remote, prompt, host_context=stale)
    context = result["repository_task_context"]
    canonical_task, canonical_action = _canonical_current_task_and_action(repo)
    assert context["delivery_status"] == "available"
    assert context["status"] == "available"
    assert context["current_task"]["task_id"] == canonical_task["id"]
    assert context["current_task"]["title"] == canonical_task["title"]
    assert context["current_task"]["acceptance"] == canonical_task["acceptance"][:900]
    assert context["current_task"]["acceptance_truncated"] is (
        len(canonical_task["acceptance"]) > 900
    )
    assert context["current_task"]["state"] == canonical_task["state"]
    assert context["current_task"]["source"]["path"] == "capability_ledger.json"
    assert len(context["current_task"]["source"]["sha256"]) == 64
    assert context["active_next_action"]["id"] == canonical_action["id"]
    assert (
        context["active_next_action"]["summary"] == canonical_action["summary"][:1400]
    )
    assert context["semantic_alignment"] == "not_evaluated"

    packet_view = _task_json_from_packet(result["packet"])
    for key in (
        "status",
        "current_task",
        "active_next_action",
        "goal",
        "frontier",
        "semantic_alignment",
    ):
        assert packet_view[key] == context[key]
    task_state = result["assessment"]["requirements"]["task_state"]
    assert task_state["status"] == "repository_view"
    assert not task_state.get("body_support_ids")
    episode = _assert_packet_matches_capture(remote, repo, result)
    assert episode["request"]["text"].startswith(
        prompt + "\n\nRelevant conversation context:"
    )
    assert episode["request"]["host_context"]["current_request"] == prompt
    assert (
        episode["request"]["host_context"]["conversation_context"]
        == stale["conversation_context"]
    )
    assert episode["request"]["host_context"]["active_task"] == stale["active_task"]
    assert (
        episode["request"]["host_context"]["frontier_context"]
        == stale["frontier_context"]
    )
    assert (
        episode["prediction"]["assessment"]["requirements"]["task_state"]["status"]
        == "repository_view"
    )
    assert remote.dispatch(
        {
            "op": "close",
            "repo_scope": str(repo),
            "client_id": "codex:workspace-shield",
            "context_handle": result["context_handle"],
        }
    )["closed"]


@pytest.mark.parametrize(
    "prompt",
    [
        (
            "From capability_ledger.json and the T708 work plan, identify the active "
            "task, its saved owner next action, and why project Genesis is kept fixed "
            "across new conversations. Read only."
        ),
        "Read capability_ledger.json file and tell me the active task and its saved next action.",
    ],
)
def test_ordinary_host_delivers_task_when_request_names_json_ledger(lab_http, prompt):
    lab, url = lab_http
    repo = _copy_canonical_task_sources(lab.repo / "canonical-inputs", frontier=False)
    _bind_lab_to_repo(lab, repo)
    remote = __import__("context_controller_host").HTTPController(url, repo)
    ledger_path = repo / "capability_ledger.json"
    canonical_task, canonical_action = _canonical_current_task_and_action(repo)

    result = _call(remote, prompt)
    packet_view = _task_json_from_packet(result["packet"])
    assert result["response_mode"] == "compact"
    assert packet_view["status"] == "available"
    assert packet_view["repo_scope"] == str(repo)
    assert packet_view["current_task"]["task_id"] == canonical_task["id"]
    assert packet_view["current_task"]["title"] == canonical_task["title"]
    assert packet_view["active_next_action"]["id"] == canonical_action["id"]
    assert packet_view["active_next_action"]["summary"] == canonical_action["summary"]
    ledger_sha = hashlib.sha256(ledger_path.read_bytes()).hexdigest()
    for key in ("current_task", "active_next_action"):
        assert packet_view[key]["source"]["path"] == ledger_path.name
        assert packet_view[key]["source"]["sha256"] == ledger_sha

    off = _call(
        remote,
        prompt,
        context_handle=result["context_handle"],
        turn_override={"task_guidance": "off"},
    )
    assert TASK_SECTION not in off["packet"]
    assert remote.dispatch(
        {
            "op": "close",
            "repo_scope": str(repo),
            "client_id": "codex:workspace-shield",
            "context_handle": result["context_handle"],
        }
    )["closed"]


def test_same_handle_continue_reads_changed_canonical_task_and_frontier(lab_http):
    lab, url = lab_http
    repo = _copy_canonical_task_sources(lab.repo / "canonical-inputs")
    _bind_lab_to_repo(lab, repo)
    remote = __import__("context_controller_host").HTTPController(url, repo)

    first = _diagnostic_call(remote, "ok lets continue")
    first_context = first["repository_task_context"]
    _assert_packet_matches_capture(remote, repo, first)

    ledger_path = repo / "capability_ledger.json"
    ledger = json.loads(ledger_path.read_text(encoding="utf-8"))
    task_id = ledger["completion_programme"]["current_task"]
    task = next(item for item in ledger["tasks"] if item["id"] == task_id)
    task["acceptance"] = (
        "Fixture update: preserve the selected workspace boundary. "
        + task["acceptance"]
    )
    ledger_path.write_text(
        json.dumps(ledger, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )

    frontier_path = repo / ".agents/working/working-set-v1.json"
    frontier = json.loads(frontier_path.read_text(encoding="utf-8"))
    _, canonical_action = _canonical_current_task_and_action(repo)
    action = next(
        item
        for item in frontier["next_actions"]
        if item["id"] == canonical_action["id"]
    )
    action["summary"] = (
        "Fixture update: retain the latest scoped action. " + action["summary"]
    )
    frontier_path.write_text(
        json.dumps(frontier, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )

    second = _diagnostic_call(
        remote,
        "ok lets continue",
        context_handle=first["context_handle"],
        host_context={
            "conversation_context": "Stale note: do not include the latest task update."
        },
    )
    current = second["repository_task_context"]
    assert second["context_handle"] == first["context_handle"]
    assert current["current_task"]["acceptance"].startswith(
        "Fixture update: preserve the selected workspace boundary."
    )
    assert (
        current["current_task"]["source"]["sha256"]
        != first_context["current_task"]["source"]["sha256"]
    )
    # The temporary frontier mirror cannot replace the ledger's current action.
    assert (
        current["active_next_action"]["summary"] == canonical_action["summary"][:1400]
    )
    assert current["active_next_action"]["source"]["path"] == "capability_ledger.json"
    assert current["frontier"]["sha256"] != first_context["frontier"]["sha256"]
    assert (
        _task_json_from_packet(second["packet"])["active_next_action"]
        == current["active_next_action"]
    )
    _assert_packet_matches_capture(remote, repo, second)
    assert remote.dispatch(
        {
            "op": "close",
            "repo_scope": str(repo),
            "client_id": "codex:workspace-shield",
            "context_handle": first["context_handle"],
        }
    )["closed"]


@pytest.mark.parametrize(
    "prompt",
    [
        "Open context_controller_host.py and explain how tests/test_context_controller_host.py checks it.",
        "Show the tests for loading the active task from capability_ledger.json.",
        "I've approved the hook.",
        "Do not continue. I have approved the hook.",
        "Continue testing the hook, I have approved the hook.",
        "Continue and inspect context_controller.py. I've approved the hook.",
    ],
)
def test_concrete_source_test_question_does_not_append_stale_orientation(
    lab_http, prompt
):
    lab, url = lab_http
    repo = _copy_canonical_task_sources(lab.repo / "canonical-inputs")
    _bind_lab_to_repo(lab, repo)
    remote = __import__("context_controller_host").HTTPController(url, repo)

    result = _diagnostic_call(
        remote,
        prompt,
        host_context={
            "conversation_context": (
                "Please resume the old project task after answering."
            ),
            "active_task": "The stale task says to continue project status work.",
        },
    )
    context = result.get("repository_task_context")
    assert context is None or context.get("delivery_status") == "unavailable"
    assert TASK_SECTION not in result["packet"]
    _assert_packet_matches_capture(remote, repo, result)
    assert remote.dispatch(
        {
            "op": "close",
            "repo_scope": str(repo),
            "client_id": "codex:workspace-shield",
            "context_handle": result["context_handle"],
        }
    )["closed"]


def test_continuation_retains_canonical_action_when_optional_frontier_is_missing(
    lab_http,
):
    lab, url = lab_http
    repo = _copy_canonical_task_sources(lab.repo / "canonical-inputs", frontier=False)
    _bind_lab_to_repo(lab, repo)
    remote = __import__("context_controller_host").HTTPController(url, repo)

    result = _diagnostic_call(remote, "ok lets continue")
    context = result["repository_task_context"]
    assert context["delivery_status"] == "available"
    assert context["status"] == "available"
    assert context["action_origin"] == "canonical_ledger"
    packet_view = _task_json_from_packet(result["packet"])
    assert packet_view["status"] == "available"
    assert (
        packet_view["active_next_action"]["source"]["path"] == "capability_ledger.json"
    )
    _assert_packet_matches_capture(remote, repo, result)
    assert remote.dispatch(
        {
            "op": "close",
            "repo_scope": str(repo),
            "client_id": "codex:workspace-shield",
            "context_handle": result["context_handle"],
        }
    )["closed"]


def test_continuation_keeps_canonical_action_when_frontier_has_no_action(lab_http):
    lab, url = lab_http
    repo = _copy_canonical_task_sources(lab.repo / "canonical-inputs")
    frontier_path = repo / ".agents/working/working-set-v1.json"
    frontier = json.loads(frontier_path.read_text(encoding="utf-8"))
    frontier["item_count"] -= len(frontier["next_actions"])
    frontier["next_actions"] = []
    frontier_path.write_text(
        json.dumps(frontier, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    _bind_lab_to_repo(lab, repo)
    remote = __import__("context_controller_host").HTTPController(url, repo)

    result = _diagnostic_call(remote, "ok lets continue")
    context = result["repository_task_context"]
    assert context["status"] == "available"
    assert context["delivery_status"] == "available"
    assert (
        context["current_task"]["task_id"]
        == json.loads((repo / "capability_ledger.json").read_text(encoding="utf-8"))[
            "completion_programme"
        ]["current_task"]
    )
    assert context["active_next_action"]["source"]["path"] == "capability_ledger.json"
    assert _task_json_from_packet(result["packet"])["status"] == "available"
    _assert_packet_matches_capture(remote, repo, result)
    assert remote.dispatch(
        {
            "op": "close",
            "repo_scope": str(repo),
            "client_id": "codex:workspace-shield",
            "context_handle": result["context_handle"],
        }
    )["closed"]


def test_continuation_reports_source_drift_before_learning_capture(
    lab_http, monkeypatch
):
    import working_set

    lab, url = lab_http
    repo = _copy_canonical_task_sources(lab.repo / "canonical-inputs")
    _bind_lab_to_repo(lab, repo)
    remote = __import__("context_controller_host").HTTPController(url, repo)
    original = working_set.controller_task_context_current
    changed = False

    def drift_before_hash_check(repo_path, context):
        nonlocal changed
        if not changed:
            ledger_path = repo / "capability_ledger.json"
            ledger = json.loads(ledger_path.read_text(encoding="utf-8"))
            task_id = ledger["completion_programme"]["current_task"]
            task = next(item for item in ledger["tasks"] if item["id"] == task_id)
            task["acceptance"] = (
                "Fixture race: this source changed during render. " + task["acceptance"]
            )
            ledger_path.write_text(
                json.dumps(ledger, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
            changed = True
        return original(repo_path, context)

    monkeypatch.setattr(
        working_set, "controller_task_context_current", drift_before_hash_check
    )
    result = _diagnostic_call(remote, "ok lets continue")
    context = result["repository_task_context"]
    assert changed
    assert context["delivery_status"] == "unavailable"
    assert context["reason"] == "source_drift"
    assert "Fixture race" not in result["packet"]
    assert _task_json_from_packet(result["packet"])["status"] == "unavailable"
    _assert_packet_matches_capture(remote, repo, result)
    assert remote.dispatch(
        {
            "op": "close",
            "repo_scope": str(repo),
            "client_id": "codex:workspace-shield",
            "context_handle": result["context_handle"],
        }
    )["closed"]


def test_expired_receipted_frontier_cannot_withhold_current_canonical_task(
    lab_http, monkeypatch
):
    import working_set

    lab, url = lab_http
    repo = _copy_canonical_task_sources(lab.repo / "canonical-inputs")
    _bind_lab_to_repo(lab, repo)

    expiration = datetime.now(timezone.utc) + timedelta(seconds=2)
    preview = working_set.preview_expire(repo, now=expiration)
    applied = working_set.apply_preview(repo, preview, preview["preview_id"])
    assert applied["changed"] is True
    receipt_path = (
        repo
        / json.loads(
            (repo / ".agents/working/working-set-v1.json").read_text(encoding="utf-8")
        )["recovery"]["receipt_relative_path"]
    )
    receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
    assert receipt["status"] == "ready"
    assert receipt["post_hash"] == preview["post_hash"]

    # Advance only the disposable inspection clock past its receipt-bound
    # expiry; do not hand-edit the frontier or invalidate its receipt.
    monkeypatch.setattr(
        working_set,
        "_utc_now",
        lambda now=None: expiration + timedelta(seconds=1),
    )
    inspected = working_set.inspect_working_set_orientation(repo)
    assert inspected["frontier_state"] == "expired"
    remote = __import__("context_controller_host").HTTPController(url, repo)

    result = _diagnostic_call(remote, "ok lets continue")
    context = result["repository_task_context"]
    assert context["status"] == "available"
    assert context["delivery_status"] == "available"
    assert context["action_origin"] == "canonical_ledger"
    assert context["current_task"]["source"]["path"] == "capability_ledger.json"
    assert context["active_next_action"]["source"]["path"] == "capability_ledger.json"
    packet_view = _task_json_from_packet(result["packet"])
    assert packet_view["status"] == "available"
    task_state_gaps = [
        gap
        for gap in result["assessment"]["gaps"]
        if gap["requirement"] == "task_state"
    ]
    assert not task_state_gaps
    task_state = result["assessment"]["requirements"]["task_state"]
    assert task_state["status"] == "repository_view"
    _assert_packet_matches_capture(remote, repo, result)
    assert remote.dispatch(
        {
            "op": "close",
            "repo_scope": str(repo),
            "client_id": "codex:workspace-shield",
            "context_handle": result["context_handle"],
        }
    )["closed"]


def test_task_context_respects_rendered_packet_byte_cap(lab_http):
    lab, url = lab_http
    repo = _copy_canonical_task_sources(lab.repo / "canonical-inputs")
    _bind_lab_to_repo(lab, repo)
    remote = __import__("context_controller_host").HTTPController(url, repo)

    result = _diagnostic_call(
        remote, "ok lets continue", turn_override={"max_bytes": 3000}
    )
    context = result["repository_task_context"]
    assert (
        result["effective_configuration_ack"]["effective_configuration"]["max_bytes"]
        == 3000
    )
    raw_packet = result["packet"].encode("utf-8")
    delivery = result["delivery"]
    evidence = delivery["sections"][0]
    assert evidence["name"] == "evidence"
    assert evidence["utf8_bytes"] <= 3000
    assert (
        evidence["sha256"]
        == hashlib.sha256(raw_packet[: evidence["utf8_bytes"]]).hexdigest()
    )
    assert len(raw_packet) == delivery["packet_utf8_bytes"]
    assert len(raw_packet) <= delivery["packet_cap_bytes"]
    assert context["delivery_status"] in {"unavailable", "incomplete"}
    if context["delivery_status"] == "unavailable":
        assert context["reason"] in {"packet_budget_exhausted", "packet_cap_exhausted"}
    if TASK_SECTION in result["packet"]:
        packet_view = _task_json_from_packet(result["packet"])
        assert packet_view["status"] == "unavailable"
        assert "current_task" not in packet_view
    _assert_packet_matches_capture(remote, repo, result)
    assert remote.dispatch(
        {
            "op": "close",
            "repo_scope": str(repo),
            "client_id": "codex:workspace-shield",
            "context_handle": result["context_handle"],
        }
    )["closed"]
