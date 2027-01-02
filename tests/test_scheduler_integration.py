"""Reviewed HTTP orchestration with real file receipts and inert OS adapters."""

import json
import shutil
import threading
import urllib.error
import urllib.request
from pathlib import Path

import pytest

import server
from anisguard.platform import deployment_transaction
from tests.test_scheduler_transaction import FakeTransport

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def backend(tmp_path, monkeypatch):
    home = tmp_path / "home"
    home.mkdir()
    runtime = tmp_path / "runtime"
    runtime.mkdir()
    # Only renderer-consumed source, no executable or installed runtime copies.
    names = set(server.scheduler_transaction.SOURCE_NAMES) | {
        "Deploy-Shield.ps1",
        "scripts/deployment_transaction.ps1",
        "scripts/compress_memory.py",
        "global_context_contract.json",
    }
    from anisguard.paths import resolve_runtime_script

    for name in names:
        source = resolve_runtime_script(ROOT, name)
        if name != "gem-core" and source.is_file():
            destination = runtime / name
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, destination)
    for source in ROOT.glob("*_contract.json"):
        shutil.copy2(source, runtime / source.name)
    root = tmp_path / "projects"
    repo = root / "selected"
    (repo / ".git").mkdir(parents=True)
    (repo / "AGENTS.md").write_text("Owner instructions\n")
    state = home / ".anisguard"
    state.mkdir()
    config = state / "config.json"
    config.write_text(json.dumps({"cb-autosweep": True, "cb-rotate": False}))
    monkeypatch.setenv("ANISGUARD_USER_HOME", str(home))
    monkeypatch.setenv("ANISGUARD_STATE_DIR", str(state))
    monkeypatch.setattr(server, "_base_dir", lambda: str(runtime))
    transport = FakeTransport(home)

    class Handler(server.ShieldProHandler):
        exit_code = 0

        def _scheduler_transport(self):
            return transport

        def _stream_deployment(self, command):
            self.wfile.write(b"inert native indexer\n")
            return self.exit_code

    httpd = server.ForkingHTTPServer(("127.0.0.1", 0), Handler)
    worker = threading.Thread(target=httpd.serve_forever, daemon=True)
    worker.start()
    try:
        yield httpd, Handler, root, repo, config, transport, home
    finally:
        httpd.shutdown()
        httpd.server_close()
        worker.join(5)


def request(backend, action, **fields):
    httpd, _, root, repo, *_ = backend
    data = {"dir": str(root), "repos": [str(repo)], "action": action, **fields}
    req = urllib.request.Request(
        f"http://127.0.0.1:{httpd.server_address[1]}/api/deployment-plan",
        json.dumps(data).encode(),
        {"X-AnisGuard-Token": server.API_TOKEN, "Content-Type": "application/json"},
    )
    try:
        response = urllib.request.urlopen(req, timeout=30)
    except urllib.error.HTTPError as exc:
        response = exc
    with response:
        text = response.read().decode()
        return response.status, json.loads(text.rsplit("[DEPLOYMENT_RESULT] ", 1)[-1])


def apply(backend, preview):
    return request(
        backend,
        "apply",
        preview_id=preview["preview_id"],
        scheduler_review_token=preview["scheduler_review_token"],
    )


def test_scheduler_review_apply_file_undo_then_separate_schedule_restore(backend):
    _, _, root, repo, _, transport, home = backend
    initial_cron = transport.cron
    initial = (repo / "AGENTS.md").read_bytes()
    status, preview = request(backend, "preview")
    assert status == 200, preview
    assert preview["scheduler"]["enable"] is True
    assert not (home / ".anisguard/scheduler-v1").exists()
    assert (repo / "AGENTS.md").read_bytes() == initial
    status, result = apply(backend, preview)
    assert status == 200 and result["success"], result
    assert result["scheduler_applied"] and result["scheduler_receipt_dir"]
    assert transport.enabled and transport.active
    status, reverse = request(
        backend, "reverse-preview", receipt_dir=result["receipt_dir"]
    )
    assert status == 200, reverse
    status, restored = request(
        backend,
        "reverse",
        receipt_dir=result["receipt_dir"],
        preview_id=reverse["preview_id"],
    )
    assert status == 200 and restored["reversed"], restored
    assert transport.enabled and transport.active  # file undo stays file-only
    assert (repo / "AGENTS.md").read_bytes() == initial
    status, schedule = request(
        backend, "scheduler-reverse-preview", receipt_dir=result["receipt_dir"]
    )
    assert status == 200, schedule
    assert schedule["restoration"]["prior_enabled"] is False
    assert "owner-command" not in json.dumps(schedule)
    status, final = request(
        backend,
        "scheduler-reverse",
        receipt_dir=result["receipt_dir"],
        preview_id=schedule["preview_id"],
        scheduler_review_token=schedule["scheduler_review_token"],
    )
    assert status == 200 and final["reversed"], final
    assert final["files_restored"] is False
    assert not transport.enabled and not transport.active
    assert transport.cron == initial_cron
    assert (
        json.loads((Path(result["receipt_dir"]) / "receipt.json").read_text())[
            "scheduler_followup"
        ]["state"]
        == "reversed"
    )


@pytest.mark.parametrize(
    "change", ["missing_token", "config", "format", "scheduler", "expired", "consumed"]
)
def test_stale_or_missing_scheduler_review_refuses_before_file_mutation(
    backend, change
):
    httpd, _, _, repo, config, transport, _ = backend
    status, preview = request(backend, "preview")
    assert status == 200, preview
    before = (repo / "AGENTS.md").read_bytes()
    if change == "missing_token":
        preview["scheduler_review_token"] = None
    elif change == "config":
        config.write_text(
            json.dumps({"cb-autosweep": True, "cb-rotate": False, "slider-context": 35})
        )
    elif change == "format":
        config.write_text(json.dumps(json.loads(config.read_text()), indent=4))
    elif change == "scheduler":
        transport.cron += "22 * * * * owner-new-task\n"
    elif change == "expired":
        httpd.scheduler_reviews[preview["scheduler_review_token"]]["expires"] = 0
    else:
        del httpd.scheduler_reviews[preview["scheduler_review_token"]]
    status, result = apply(backend, preview)
    assert status == 409, result
    assert (repo / "AGENTS.md").read_bytes() == before
    assert not transport.enabled and not transport.active


def test_failed_index_does_not_mutate_schedule_or_block_file_undo(backend):
    _, handler, root, _, _, transport, home = backend
    handler.exit_code = 7
    _, preview = request(backend, "preview")
    status, result = apply(backend, preview)
    assert status == 200 and result["success"] is False
    assert result["script_exit_code"] == 7
    assert not transport.enabled
    assert not result["scheduler_receipt_dir"]
    reverse = deployment_transaction.reverse(
        root, result["receipt_dir"], user_root=home
    )
    assert reverse["scheduler_followup"]["state"] == "not_started"


def test_scheduler_failure_retains_linked_receipt_for_separate_restore(backend):
    _, _, _, _, _, transport, _ = backend
    _, preview = request(backend, "preview")
    transport.failure = "start"
    status, result = apply(backend, preview)
    assert status == 200 and result["success"] is False, result
    assert result["files_applied"] and result["scheduler_receipt_dir"]
    receipt = json.loads((Path(result["receipt_dir"]) / "receipt.json").read_text())
    assert receipt["scheduler_followup"]["state"] == "failed"
    transport.failure = None
    status, restore = request(
        backend, "scheduler-reverse-preview", receipt_dir=result["receipt_dir"]
    )
    assert status == 200, restore


def test_initial_off_is_no_change_without_scheduler_receipt(backend):
    _, _, _, _, config, _, home = backend
    config.write_text(json.dumps({"cb-autosweep": False, "cb-rotate": False}))
    status, preview = request(backend, "preview")
    assert status == 200, preview
    status, result = apply(backend, preview)
    assert status == 200 and result["success"], result
    assert result["scheduler"]["no_change"] is True
    assert not result["scheduler_receipt_dir"]
    assert not (home / ".anisguard/scheduler-v1").exists()


@pytest.mark.parametrize(
    "contents",
    [
        "{bad",
        "[]",
        '{"cb-autosweep":true,"cb-autosweep":false}',
        '{"slider-context":NaN}',
    ],
)
def test_corrupt_durable_choices_refuse_without_defaulting_or_mutation(
    backend, contents
):
    _, _, _, repo, config, transport, _ = backend
    config.write_text(contents)
    before = (repo / "AGENTS.md").read_bytes()
    status, result = request(backend, "preview")
    assert status == 409, result
    assert not result["success"]
    assert (repo / "AGENTS.md").read_bytes() == before
    assert not transport.enabled and not transport.active
