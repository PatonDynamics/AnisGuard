"""Actual authenticated removal IPC with disposable files and inert OS transport."""

import json
import threading
import urllib.error
import urllib.request

import pytest

import server
from tests.test_scheduler_helpers import Harness


@pytest.fixture
def backend(tmp_path, monkeypatch):
    harness = Harness(tmp_path)
    for key, value in harness.environment.items():
        if key in ("PATH", "HOME") or key.startswith("ANISGUARD_HELPER_TEST_"):
            monkeypatch.setenv(key, value)
    monkeypatch.setenv("ANISGUARD_USER_HOME", str(harness.home))
    monkeypatch.setenv("ANISGUARD_STATE_DIR", str(harness.home / ".anisguard"))
    monkeypatch.setattr(server, "_base_dir", lambda: str(harness.runtime))
    httpd = server.ForkingHTTPServer(("127.0.0.1", 0), server.ShieldProHandler)
    worker = threading.Thread(target=httpd.serve_forever, daemon=True)
    worker.start()
    try:
        yield httpd, harness
    finally:
        httpd.shutdown()
        httpd.server_close()
        worker.join(5)


def request(backend, **fields):
    httpd, harness = backend
    payload = {"dir": str(harness.root), **fields}
    req = urllib.request.Request(
        f"http://127.0.0.1:{httpd.server_address[1]}/api/remove",
        json.dumps(payload).encode(),
        {"Content-Type": "application/json", "X-AnisGuard-Token": server.API_TOKEN},
    )
    try:
        response = urllib.request.urlopen(req, timeout=45)
    except urllib.error.HTTPError as exc:
        response = exc
    with response:
        text = response.read().decode()
        return (
            response.status,
            json.loads(text.rsplit("[DEACTIVATION_RESULT] ", 1)[-1]),
            text,
        )


def test_preview_apply_and_explicit_file_reverse_use_original_reviews(backend):
    _, h = backend
    status, preview, raw = request(backend, preview=True)
    assert status == 200 and preview["success"], preview
    assert "owner-command" not in raw and "private_plan" not in raw
    assert (h.repo / "AGENTS.md").read_bytes() == h.before
    assert not (h.root / ".anisguard-deactivation-recovery").exists()
    assert not h.mutations()
    status, applied, _ = request(
        backend, previewId=preview["preview_id"], review_token=preview["review_token"]
    )
    assert status == 200 and applied["success"] and applied["files_applied"], applied
    assert not applied["scheduler_applied"]
    assert (h.repo / "AGENTS.md").read_bytes() == b"Owner prose\nKeep this.\n"
    assert not h.mutations()
    status, undo, raw = request(
        backend, action="reverse-preview", receipt_dir=applied["receipt_dir"]
    )
    assert status == 200 and undo["success"], undo
    assert "private_plan" not in raw
    status, restored, _ = request(
        backend,
        action="reverse-apply",
        receipt_dir=applied["receipt_dir"],
        previewId=undo["preview_id"],
        review_token=undo["review_token"],
    )
    assert (
        status == 200 and restored["reversed"] and not restored["scheduler_applied"]
    ), restored
    assert (h.repo / "AGENTS.md").read_bytes() == h.before
    assert not h.mutations()


def test_file_drift_refuses_before_scheduler_or_file_mutation(backend):
    _, h = backend
    _, preview, _ = request(backend, preview=True)
    changed = h.before + b"Owner edit after review\n"
    (h.repo / "AGENTS.md").write_bytes(changed)
    status, refused, _ = request(
        backend, previewId=preview["preview_id"], review_token=preview["review_token"]
    )
    assert status == 409 and not refused["success"], refused
    assert (h.repo / "AGENTS.md").read_bytes() == changed
    assert not (h.root / ".anisguard-deactivation-recovery").exists()
    assert not h.mutations()


def test_missing_private_review_and_reuse_refuse_before_helpers(backend):
    httpd, h = backend
    _, preview, _ = request(backend, preview=True)
    calls = len(h.calls())
    status, missing, _ = request(backend, previewId=preview["preview_id"])
    assert status == 409 and not missing["success"]
    assert len(h.calls()) == calls
    del httpd.scheduler_reviews[preview["review_token"]]
    status, used, _ = request(
        backend, previewId=preview["preview_id"], review_token=preview["review_token"]
    )
    assert status == 409 and not used["success"]
    assert len(h.calls()) == calls
