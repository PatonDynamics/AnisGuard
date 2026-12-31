"""Phase 5 regression locks: HTTP security headers, DNS-rebinding Host guard,
PowerShell server.ps1 parity & redaction, Boundary 6 contracts, and doctor index discovery.
"""

from __future__ import annotations

import http.client
import json
import os
import re
import shutil
import socket
import subprocess
import threading
import time
from http.server import ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest

import anisguard_contract
import server
from anisguard.platform import capability_activation
from scripts import anisguard_doctor

ROOT = Path(__file__).resolve().parent.parent


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _raw_http_request(
    port: int,
    method: str,
    path: str,
    *,
    headers: dict[str, str] | None = None,
    body: bytes | None = None,
) -> tuple[int, dict[str, str], bytes]:
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    try:
        req_headers = dict(headers or {})
        conn.request(method, path, body=body, headers=req_headers)
        resp = conn.getresponse()
        data = resp.read()
        resp_headers = {k.lower(): v for k, v in resp.getheaders()}
        return resp.status, resp_headers, data
    finally:
        conn.close()


def _assert_security_headers(headers: dict[str, str]) -> None:
    assert headers.get("x-content-type-options") == "nosniff"
    assert headers.get("x-frame-options") == "DENY"
    assert headers.get("referrer-policy") == "no-referrer"
    csp = headers.get("content-security-policy", "")
    assert "default-src 'self'" in csp
    assert "frame-ancestors 'none'" in csp


def _extract_injected_token(html_bytes: bytes) -> str:
    html = html_bytes.decode("utf-8")
    match = re.search(
        r'window\.__ANISGUARD_TOKEN__\s*=\s*["\']([A-Za-z0-9_-]{16,})["\']', html
    )
    assert match is not None, "Expected injected window.__ANISGUARD_TOKEN__ in HTML"
    return match.group(1)


def test_server_py_live_host_dns_rebinding_security_headers_and_csrf():
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.ShieldProHandler)
    port = httpd.server_address[1]
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        # B7-06: Global loopback Host header guard on GET & POST routes
        for method, path in (
            ("GET", "/index.html"),
            ("GET", "/api/fs-browse?path=/etc"),
            ("GET", "/api/get-config"),
            ("GET", "/api/support-bundle"),
            ("POST", "/api/memory-factors"),
        ):
            status, headers, _ = _raw_http_request(
                port, method, path, headers={"Host": f"evil.example:{port}"}
            )
            assert status == 403, (
                f"Expected 403 DNS-rebinding block for {method} {path}"
            )
            _assert_security_headers(headers)

        # B7-07 & B7-15: Security headers + no-store + injected token + UTF-8 JSON
        status, headers, html_body = _raw_http_request(
            port, "GET", "/index.html", headers={"Host": f"127.0.0.1:{port}"}
        )
        assert status == 200
        _assert_security_headers(headers)
        assert "no-store" in headers.get("cache-control", "")
        token = _extract_injected_token(html_body)
        assert token == server.API_TOKEN

        status, headers, id_body = _raw_http_request(
            port, "GET", "/api/identity", headers={"Host": f"localhost:{port}"}
        )
        assert status == 200
        _assert_security_headers(headers)
        assert "application/json" in headers.get("content-type", "")
        assert "charset=utf-8" in headers.get("content-type", "").lower()
        assert json.loads(id_body.decode("utf-8"))["product"].lower() == "anisguard"

        # B7-16: CSRF token enforcement + constant-time helper
        handler = server.ShieldProHandler.__new__(server.ShieldProHandler)
        assert handler._valid_api_token(server.API_TOKEN) is True
        assert handler._valid_api_token("wrong-token") is False
        assert handler._valid_api_token(None) is False
        status, _, _ = _raw_http_request(
            port,
            "POST",
            "/api/memory-factors",
            headers={
                "Host": f"127.0.0.1:{port}",
                "Content-Type": "application/json",
                "X-AnisGuard-Token": "wrong-token",
            },
            body=b'{"memory_factors": {}}',
        )
        assert status == 403

        # Path traversal refusal
        for traversal in ("/%2e%2e/server.py", "/../server.py"):
            status, _, body = _raw_http_request(
                port, "GET", traversal, headers={"Host": f"127.0.0.1:{port}"}
            )
            assert status in (400, 403, 404)
            assert b"ShieldHandler" not in body
    finally:
        httpd.shutdown()
        httpd.server_close()
        thread.join(timeout=5)


def _start_ps_server(port: int, repo_root: Path) -> subprocess.Popen[str]:
    env = dict(os.environ)
    env["SHIELD_PORT"] = str(port)
    env["ANISGUARD_OBSERVER_MODE"] = "0"
    env["ANISGUARD_NO_BROWSER"] = "1"
    proc = subprocess.Popen(
        ["pwsh", "-NoProfile", "-File", str(ROOT / "server.ps1")],
        cwd=str(ROOT),
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        text=True,
    )
    deadline = time.time() + 20.0
    while time.time() < deadline:
        try:
            status, _, _ = _raw_http_request(
                port,
                "GET",
                "/mini-companion.html",
                headers={"Host": f"127.0.0.1:{port}"},
            )
            if status == 200:
                return proc
        except OSError:
            time.sleep(0.25)
    stderr_out = proc.stderr.read() if proc.stderr else ""
    proc.kill()
    raise AssertionError(f"server.ps1 did not start on port {port}: {stderr_out}")


def _verify_ps_read_endpoints(port: int, repo: Path) -> str:
    host = {"Host": f"127.0.0.1:{port}"}

    # B7-03, B7-07, B7-15: mini-companion token injection, no-store, Expires, security headers
    status, headers, body = _raw_http_request(
        port, "GET", "/mini-companion.html", headers=host
    )
    assert status == 200
    _assert_security_headers(headers)
    assert "no-store" in headers.get("cache-control", "")
    assert headers.get("expires") == "0"
    token = _extract_injected_token(body)

    # B7-13: HEAD omits response body
    status, headers, head_body = _raw_http_request(
        port, "HEAD", "/index.html", headers=host
    )
    assert status == 200
    assert head_body == b""

    # B7-01 & B7-08: Omitted `dir` succeeds (no $baseDir null crash) with full schema keys
    status, _, trans_body = _raw_http_request(
        port, "GET", "/api/transparency", headers=host
    )
    assert status == 200
    trans = json.loads(trans_body.decode("utf-8"))
    for key in ("mmap_index", "playbooks", "hela", "token_budget", "pdgd"):
        assert key in trans, f"Missing /api/transparency key: {key}"
    assert "sidecar_fresh" in trans["mmap_index"]
    assert "index_bytes" in trans["mmap_index"]
    assert "pdgd_weights" in trans["pdgd"]

    # B6-05 & B7-01: /api/doctor resolves gem_index.bin in target repo
    encoded_repo = str(repo).replace(" ", "%20")
    status, _, doc_body = _raw_http_request(
        port, "GET", f"/api/doctor?dir={encoded_repo}", headers=host
    )
    assert status == 200
    doc = json.loads(doc_body.decode("utf-8"))
    checks_by_name = {c["name"]: c for c in doc["checks"]}
    assert checks_by_name["index_present"]["ok"] is True
    assert doc["ok"] is True

    # B7-02: /api/support-bundle requires X-AnisGuard-Token and redacts paths & secrets
    unauth_status, _, _ = _raw_http_request(
        port, "GET", f"/api/support-bundle?dir={encoded_repo}", headers=host
    )
    assert unauth_status == 403
    status, _, bundle_body = _raw_http_request(
        port,
        "GET",
        f"/api/support-bundle?dir={encoded_repo}",
        headers={**host, "X-AnisGuard-Token": token},
    )
    assert status == 200
    bundle_text = bundle_body.decode("utf-8")
    bundle = json.loads(bundle_text)
    assert bundle["redacted"] is True
    assert "sk-secret-live-token-1234567890" not in bundle_text
    assert str(Path.home()) not in bundle_text
    return token


def _verify_ps_write_endpoints(port: int, repo: Path, token: str) -> None:
    headers = {
        "Host": f"127.0.0.1:{port}",
        "Content-Type": "application/json",
        "X-AnisGuard-Token": token,
    }

    # B7-05: Oversized >64 KiB payload rejected with 413
    oversized = json.dumps({"dir": str(repo), "pad": "x" * 70000}).encode("utf-8")
    status, _, _ = _raw_http_request(
        port, "POST", "/api/memory-factors", headers=headers, body=oversized
    )
    assert status == 413

    # B7-05: Valid factors written atomically & clamped; unknown keys dropped
    valid_payload = json.dumps(
        {
            "dir": str(repo),
            "memory_factors": {
                "cold_archive_min_sim": 0.95,
                "unknown_injected_key": 999,
            },
        }
    ).encode("utf-8")
    status, _, save_body = _raw_http_request(
        port, "POST", "/api/memory-factors", headers=headers, body=valid_payload
    )
    assert status == 200
    saved = json.loads(save_body.decode("utf-8"))
    assert saved["success"] is True
    disk = json.loads(
        (repo / ".agents" / "working" / "unified-learning-v1.json").read_text("utf-8")
    )
    assert disk["memory_factors"]["cold_archive_min_sim"] == pytest.approx(0.40)
    assert "unknown_injected_key" not in disk["memory_factors"]

    # B7-08: /api/hela-graph/reanchor-stale returns structured 501 JSON (not bare 405)
    status, _, reanchor_body = _raw_http_request(
        port,
        "POST",
        "/api/hela-graph/reanchor-stale",
        headers=headers,
        body=json.dumps({"dir": str(repo)}).encode("utf-8"),
    )
    assert status == 501
    reanchor = json.loads(reanchor_body.decode("utf-8"))
    assert reanchor["success"] is False


def test_server_ps1_live_pwsh_parity_security_and_redaction(tmp_path: Path):
    if shutil.which("pwsh") is None:
        pytest.skip("pwsh not available")
    repo = tmp_path / "ps-parity-repo"
    agents = repo / ".agents"
    agents.mkdir(parents=True)
    (agents / "gem_index.bin").write_bytes(b"GEMIDX_FAKE_TEST_BYTES" * 16)
    (agents / "shield_config.json").write_text(
        json.dumps(
            {
                "repo_path": str(repo),
                "user_home": str(Path.home()),
                "leaked_key": "sk-secret-live-token-1234567890",
            }
        ),
        encoding="utf-8",
    )
    port = _free_port()
    proc = _start_ps_server(port, repo)
    try:
        token = _verify_ps_read_endpoints(port, repo)
        _verify_ps_write_endpoints(port, repo, token)
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()


def test_boundary6_contracts_provenance_and_doctor_index_resolution(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    # B6-01: Activation contract strictly matches implemented clients & item types
    act_contract = capability_activation.load_contract()
    assert act_contract["supported_clients"] == ["antigravity", "codex"]
    assert act_contract["supported_item_types"] == ["skill", "rule", "plugin"]
    skill_dir = tmp_path / "demo-skill"
    skill_dir.mkdir()
    (skill_dir / "SKILL.md").write_text("# Demo\n", encoding="utf-8")
    with pytest.raises(
        capability_activation.ActivationError, match="Unsupported client"
    ):
        capability_activation.preview_activation(
            skill_dir, "gemini", "user", home=tmp_path, repo_root=tmp_path
        )

    # B6-02, B6-03, B6-04, B6-06, B6-08: Ledger, workflow, plugin_context, client contracts
    ledger: dict[str, Any] = json.loads(
        (ROOT / "capability_ledger.json").read_text(encoding="utf-8")
    )
    expected_prov = f"generated_from_capability_ledger@{ledger['ledger_revision']}"
    assert ledger["registry"]["build_provenance"] == expected_prov
    assert anisguard_contract.BUILD_PROVENANCE == expected_prov

    client_contract = json.loads(
        (ROOT / "client_capability_contract.json").read_text(encoding="utf-8")
    )
    assert client_contract["anisguard_build"]["build_provenance"] == expected_prov

    wf_contract = json.loads(
        (ROOT / "workflow_contract.json").read_text(encoding="utf-8")
    )
    assert wf_contract["frontend_element_id"] == "slider-workflow-depth"
    assert (
        "vscode-generic"
        not in wf_contract["codex_auto_compaction"]["unsupported_clients"]
    )
    assert (
        "vscode_copilot" in wf_contract["codex_auto_compaction"]["unsupported_clients"]
    )

    plugin_contract = json.loads(
        (ROOT / "plugin_context_contract.json").read_text(encoding="utf-8")
    )
    assert plugin_contract["schema"] == plugin_contract["schema_version"] == 3

    missing_docs = [
        d["path"]
        for d in ledger.get("documents", [])
        if not (ROOT / d["path"]).exists()
    ]
    assert missing_docs == []

    # B6-05: Doctor index discovery across gem_index.bin, ANISGUARD_STATE_ROOT, GEM_CORE_INDEX_PATH
    repo = tmp_path / "doc-repo"
    (repo / ".agents").mkdir(parents=True)
    gem_idx = repo / ".agents" / "gem_index.bin"
    gem_idx.write_bytes(b"12345678")
    monkeypatch.delenv("GEM_CORE_INDEX_PATH", raising=False)
    monkeypatch.delenv("ANISGUARD_STATE_ROOT", raising=False)
    assert anisguard_doctor._resolve_active_index_path(repo) == gem_idx

    custom_idx = tmp_path / "custom-index.bin"
    custom_idx.write_bytes(b"999999")
    monkeypatch.setenv("GEM_CORE_INDEX_PATH", str(custom_idx))
    assert anisguard_doctor._resolve_active_index_path(repo) == custom_idx

    # B2-4: Plain English guide no longer calls FlyHash "64-D"
    guide = (ROOT / "docs" / "ANISGUARD_PLAIN_ENGLISH_GUIDE.md").read_text(
        encoding="utf-8"
    )
    assert "64-D FlyHash" not in guide
