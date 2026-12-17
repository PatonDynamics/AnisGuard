from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from scripts import generate_capability_docs, verify


def test_research_execution_and_complete_register_remain_visible():
    ledger = json.loads((verify.ROOT / "capability_ledger.json").read_text())
    if "completion_programme" not in ledger:
        pytest.skip(
            "private owner completion_programme omitted in developer-source export"
        )
    research = ledger["completion_programme"]["research_hybrid_execution"]
    step = research["steps"][0]
    step["status"] = "source_verified_owner_acceptance_unmeasured"
    step["next"] = "Preserve negation | then compare actual task use."
    rendered = generate_capability_docs.render_todo(ledger)
    visible = rendered.split("## Complete task register", 1)[0]
    assert "### Research execution" in visible
    assert step["id"] in visible
    assert step["status"] in visible
    assert "Preserve negation \\| then compare actual task use." in visible
    assert "Implementation and owner/task acceptance" in visible
    assert "Normal continuation stops here" not in rendered
    for task in ledger["tasks"]:
        assert f"**{task['id']} — {task['title']}**" in rendered
        if task["state"] != "done":
            assert f"`{task['id']}` — {task['title']}" in visible
            assert task["execution"]["next_action"].replace("|", "\\|") in visible


def test_fast_ci_group_is_bounded_and_non_packaging() -> None:
    script = (verify.ROOT / "scripts" / "ci.sh").read_text(encoding="utf-8")
    fast = script.split("run_fast() {", 1)[1].split("\n}", 1)[0]
    for expected in (
        "generate_capability_docs.py --check",
        "ruff format --check",
        "ruff check",
        "check_complexity.py",
        "check_release_metadata.py",
        "git diff --check",
    ):
        assert expected in fast
    for forbidden in ("pytest", "pip_audit", "npm", "Package-", "test-core"):
        assert forbidden not in fast


def test_fast_group_runs_one_bounded_command_and_records_evidence(
    monkeypatch, tmp_path: Path
) -> None:
    calls: list[tuple[str, ...]] = []
    monkeypatch.setattr(verify.shutil, "which", lambda tool: f"/tools/{tool}")

    def fake_run(command, **kwargs):
        calls.append(tuple(command))
        return subprocess.CompletedProcess(command, 0)

    monkeypatch.setattr(verify.subprocess, "run", fake_run)
    report, exit_code = verify.run_group("fast", tmp_path)

    assert exit_code == 0
    assert report["status"] == "passed"
    assert report["publishes"] is False
    assert calls == [("bash", "scripts/ci.sh", "fast")]
    stored = json.loads((tmp_path / "verification-fast-latest.json").read_text())
    assert stored["components"][0]["status"] == "passed"


def test_full_group_reports_unavailable_platform_components_as_partial(
    monkeypatch, tmp_path: Path
) -> None:
    unavailable = {"pwsh", "shellcheck", "x86_64-w64-mingw32-g++"}
    monkeypatch.setattr(
        verify.shutil,
        "which",
        lambda tool: None if tool in unavailable else f"/tools/{tool}",
    )
    calls: list[tuple[str, ...]] = []

    def fake_run(command, **kwargs):
        calls.append(tuple(command))
        return subprocess.CompletedProcess(command, 0)

    monkeypatch.setattr(verify.subprocess, "run", fake_run)
    report, exit_code = verify.run_group("full", tmp_path)

    assert exit_code == 2
    assert report["status"] == "partial"
    statuses = {item["component"]: item["status"] for item in report["components"]}
    assert statuses == {
        "python": "passed",
        "frontend": "passed",
        "native": "passed",
        "portable": "skipped_unavailable",
        "analysis": "skipped_unavailable",
    }
    assert len(calls) == 3


def test_release_never_runs_after_a_failed_fast_preflight(
    monkeypatch, tmp_path: Path
) -> None:
    calls: list[tuple[str, ...]] = []
    monkeypatch.setattr(verify.shutil, "which", lambda tool: f"/tools/{tool}")

    def fake_run(command, **kwargs):
        calls.append(tuple(command))
        return subprocess.CompletedProcess(command, 1)

    monkeypatch.setattr(verify.subprocess, "run", fake_run)
    report, exit_code = verify.run_group("release", tmp_path)

    assert exit_code == 1
    assert calls == [("bash", "scripts/ci.sh", "fast")]
    assert report["components"][1]["status"] == "blocked_by_failed_preflight"


def test_verification_plans_contain_no_publication_command() -> None:
    commands = [
        " ".join(component.command)
        for group in verify.GROUPS.values()
        for component in group
    ]
    assert "bash scripts/ci.sh release" in commands
    assert all("gh release" not in command for command in commands)
    assert all("publish" not in command for command in commands)


def test_owner_next_action_is_visible_and_comes_from_canonical_programme():
    ledger = json.loads((verify.ROOT / "capability_ledger.json").read_text())
    if "completion_programme" not in ledger:
        pytest.skip(
            "private owner completion_programme omitted in developer-source export"
        )
    programme = ledger["completion_programme"]
    programme["owner_next_action"] = "Review failed gates before another upgrade."
    rendered = generate_capability_docs.render_todo(ledger)
    visible = rendered.split("### Active critical path", 1)[0]
    assert "**Next action:** Review failed gates before another upgrade." in visible
    assert programme["current_priority_rationale"] in visible
    current = next(t for t in ledger["tasks"] if t["id"] == programme["current_task"])
    assert current["title"] in visible
