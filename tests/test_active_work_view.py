from __future__ import annotations

from pathlib import Path
from urllib.parse import unquote, urlsplit

from scripts import generate_capability_docs
from tests import programme_fixture

portable_ledger = programme_fixture.portable_ledger


def test_immediate_work_prioritizes_canonical_task_action_status_and_score(
    portable_ledger,
):
    ledger = portable_ledger
    programme = ledger["completion_programme"]
    current = next(
        task for task in ledger["tasks"] if task["id"] == programme["current_task"]
    )
    programme["current_task_status"] = "Stale status from a legacy ledger."

    rendered = generate_capability_docs.render_todo(ledger)
    immediate = rendered.split("## Immediate work\n", 1)[1].split(
        "## Owner completion contract", 1
    )[0]

    assert "## Immediate work" in rendered
    assert f"`{current['id']}` — {current['title']}" in immediate
    assert programme["owner_next_action"] in immediate
    assert f"**Current task state:** `{current['state']}`" in immediate
    assert programme["current_task_status"] not in immediate
    metric = programme["progress_tracking"]["metric"]
    assert f"{metric['accepted']}/{metric['total']} ({metric['percent']}%)" in immediate
    assert "denominator is the four outcomes T707–T710" in immediate
    assert rendered.index("## Immediate work") < rendered.index(
        "## Complete task register"
    )


def test_done_tasks_are_in_collapsed_history_and_open_tasks_stay_visible(
    portable_ledger,
):
    ledger = portable_ledger
    rendered = generate_capability_docs.render_todo(ledger)
    register = rendered.split("## Complete task register", 1)[1]
    open_tasks, history = register.split("<details>", 1)

    assert "<summary>Completed tasks remain retained (" in history
    assert "</details>" in history
    for task in ledger["tasks"]:
        task_line = f"**{task['id']} — {task['title']}**"
        if task["state"] == "done":
            assert task_line not in open_tasks
            assert task_line in history
            assert task["acceptance"] in history
        else:
            assert task_line in open_tasks
            assert task["acceptance"] in open_tasks


def test_done_history_links_to_receipt_from_generated_document_parent(portable_ledger):
    ledger = portable_ledger
    task = next(task for task in ledger["tasks"] if task["state"] == "done")
    receipt_path = ".codex/recovery/T001 close #1.json"
    task["closure_receipt"] = receipt_path
    task["closure_source_revision"] = "rev-before-close"

    rendered = generate_capability_docs.render_todo(ledger)

    link = rendered.split("[open packet](", 1)[1].split(")", 1)[0]
    parsed = urlsplit(link)
    assert parsed.scheme == ""
    assert parsed.netloc == ""
    assert parsed.fragment == ""
    assert "%20" in parsed.path and "%23" in parsed.path
    document_parent = (
        generate_capability_docs.ROOT / Path(ledger["generated_outputs"]["todo"])
    ).parent
    assert (document_parent / unquote(parsed.path)).resolve() == (
        generate_capability_docs.ROOT / receipt_path
    ).resolve()
    assert "Pre-close ledger revision: `rev-before-close`" in rendered


def test_complete_task_register_retains_every_task_id_and_acceptance(portable_ledger):
    ledger = portable_ledger
    register = generate_capability_docs.render_todo(ledger).split(
        "## Complete task register", 1
    )[1]

    for task in ledger["tasks"]:
        assert f"**{task['id']} — {task['title']}**" in register
        assert task["acceptance"] in register
