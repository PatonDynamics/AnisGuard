"""Exercise the real HTTP boundary without analysing the owner's repositories."""

import json
import threading
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

import pytest

import server as srv
from anisguard.core import source_graph


@pytest.fixture
def flow_server(monkeypatch, tmp_path):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("ANISGUARD_USER_HOME", str(tmp_path))
    httpd = srv.ForkingHTTPServer(("localhost", 0), srv.ShieldProHandler)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    yield f"http://localhost:{httpd.server_address[1]}"
    httpd.shutdown()
    httpd.server_close()
    thread.join()


def test_inspection_preserves_exact_scope_and_selection(flow_server, monkeypatch):
    received = []

    def inspect(scope, selection):
        received.append((scope, selection))
        return {"repo_scope": scope, "selection": selection, "status": "not_analyzed"}

    monkeypatch.setattr(source_graph, "inspect", inspect)
    query = urllib.parse.urlencode({"dir": "/exact/project root", "selection": "src"})
    with urllib.request.urlopen(flow_server + "/api/project-flow?" + query) as reply:
        report = json.load(reply)
    assert report["repo_scope"] == "/exact/project root"
    assert report["selection"] == "src"
    assert received == [("/exact/project root", "src")]


def test_analysis_requires_token_and_keeps_selection(flow_server, monkeypatch):
    received = []

    def analyze(scope, selection):
        received.append((scope, selection))
        return {"repo_scope": scope, "selection": selection, "status": "partial"}

    monkeypatch.setattr(source_graph, "analyze", analyze)
    payload = json.dumps({"dir": "/exact/project", "selection": "ui/app.js"}).encode()
    endpoint = flow_server + "/api/project-flow/analyze"
    request = urllib.request.Request(
        endpoint, data=payload, headers={"Content-Type": "application/json"}
    )
    with pytest.raises(urllib.error.HTTPError) as failure:
        urllib.request.urlopen(request)
    assert failure.value.code == 403
    assert received == []
    request.add_header("X-AnisGuard-Token", srv.API_TOKEN)
    with urllib.request.urlopen(request) as reply:
        assert json.load(reply)["status"] == "partial"
    assert received == [("/exact/project", "ui/app.js")]


def test_source_drift_is_a_conflict_without_source_body(flow_server, monkeypatch):
    received = []

    def read(scope, path, sha, line, selection):
        received.append((scope, path, sha, line, selection))
        raise source_graph.SourceGraphError("Source changed; analyse again.", 409)

    monkeypatch.setattr(source_graph, "read_source", read)
    query = urllib.parse.urlencode(
        {
            "dir": "/exact/project",
            "path": "src/main.py",
            "sha256": "a" * 64,
            "line": 12,
            "selection": "src",
        }
    )
    with pytest.raises(urllib.error.HTTPError) as unauth:
        urllib.request.urlopen(flow_server + "/api/project-flow/source?" + query)
    assert unauth.value.code == 403
    req = urllib.request.Request(
        flow_server + "/api/project-flow/source?" + query,
        headers={"X-AnisGuard-Token": srv.API_TOKEN},
    )
    with pytest.raises(urllib.error.HTTPError) as failure:
        urllib.request.urlopen(req)
    assert failure.value.code == 409
    assert json.load(failure.value) == {"error": "Source changed; analyse again."}
    assert received == [("/exact/project", "src/main.py", "a" * 64, 12, "src")]


def test_invalid_source_line_is_rejected_before_source_access(flow_server, monkeypatch):
    def read(*_args):
        pytest.fail("Invalid line must not reach the source reader")

    monkeypatch.setattr(source_graph, "read_source", read)
    req = urllib.request.Request(
        flow_server + "/api/project-flow/source?line=invalid",
        headers={"X-AnisGuard-Token": srv.API_TOKEN},
    )
    with pytest.raises(urllib.error.HTTPError) as failure:
        urllib.request.urlopen(req)
    assert failure.value.code == 400


def test_flow_assets_are_local_and_main_page_exposes_action(flow_server):
    with urllib.request.urlopen(flow_server + "/") as reply:
        html = reply.read().decode()
    assert 'id="btn-project-flow-open"' in html
    for asset in (
        "project-flow.js",
        "project-flow.css",
        "vendor/cytoscape/cytoscape.min.js",
    ):
        with urllib.request.urlopen(flow_server + "/" + asset) as reply:
            assert reply.status == 200
            assert reply.read()


def test_powershell_fallback_reports_unavailable_instead_of_fake_graph():
    source = (Path(srv.BASE_DIR) / "server.ps1").read_text(encoding="utf-8")
    assert '"/api/project-flow/analyze"' in source
    assert "unavailable_on_powershell_fallback" in source
