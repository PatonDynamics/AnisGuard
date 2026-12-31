"""PowerShell route transport with inert installed helper and isolated profile."""

import json
import shutil
import urllib.error
import urllib.parse
import urllib.request
from types import SimpleNamespace

import pytest

from tests import test_deployment_http as http_fixtures

backend = http_fixtures.backend


@pytest.fixture
def powershell_backend(backend):
    if backend[0] != "powershell":
        pytest.skip("PowerShell wrapper only")
    return backend


@pytest.fixture
def powershell_without_python(tmp_path, monkeypatch):
    pwsh = shutil.which("pwsh")
    if not pwsh:
        pytest.skip("PowerShell unavailable")
    host_bin = tmp_path / "host-bin"
    host_bin.mkdir()
    (host_bin / "pwsh").symlink_to(pwsh)
    monkeypatch.setenv("PATH", str(host_bin))
    fake_request = SimpleNamespace(param="powershell")
    yield from http_fixtures.backend.__wrapped__(fake_request, tmp_path, monkeypatch)


def request(backend, path, body=None, token=True, method=None):
    _, url, auth, _, _, _ = backend
    headers = {"Content-Type": "application/json"}
    if token:
        headers["X-AnisGuard-Token"] = auth
    req = urllib.request.Request(
        url + path,
        data=None if body is None else json.dumps(body, ensure_ascii=False).encode(),
        headers=headers,
        method=method,
    )
    try:
        response = urllib.request.urlopen(req, timeout=15)
    except urllib.error.HTTPError as exc:
        response = exc
    with response:
        return response.status, json.load(response)


def inert_helper(backend):
    runtime = backend[3]
    helper = runtime / "scripts/live_settings.py"
    helper.write_text(
        "import argparse,json,pathlib,sys\n"
        "p=argparse.ArgumentParser();p.add_argument('--repo');p.add_argument('--saved-config');a=p.parse_args()\n"
        "r=json.load(sys.stdin);root=pathlib.Path(__file__).parents[1]\n"
        "(root/'live-request.json').write_text(json.dumps({'request':r,'repo':a.repo,'config':a.saved_config}))\n"
        "scope='foreign-project' if (root/'foreign-result').exists() else a.repo\n"
        "print(json.dumps({'success':True,'repo_scope':scope,'operation':r['operation'],'request':r}))\n"
    )
    return helper


def test_installed_helper_gets_exact_scope_utf8_and_trusted_template_path(
    powershell_backend,
):
    backend = powershell_backend
    _, _, _, runtime, original_project, state = backend
    project = original_project.parent / "workspace with café ☀"
    project.mkdir()
    inert_helper(backend)
    long_value = "Queensland café ☀ " + ("a" * 50000)
    patch = {"response_detail": long_value, "context_limit_percent": 70}
    status, report = request(
        backend, "/api/live-settings/preview", {"dir": str(project), "patch": patch}
    )
    assert status == 200, report
    received = json.loads((runtime / "live-request.json").read_text())
    assert received == {
        "repo": str(project),
        "config": str(state / "config.json"),
        "request": {"repo_scope": str(project), "operation": "preview", "patch": patch},
    }
    status, report = request(
        backend, "/api/live-settings?dir=" + urllib.parse.quote(str(project))
    )
    assert status == 200 and report["operation"] == "inspect", report
    assert not (runtime / "deployment-started").exists()
    assert not (runtime / "scheduler-calls").exists()


def test_reverse_routes_forward_one_exact_receipt_and_preview(powershell_backend):
    backend = powershell_backend
    _, _, _, runtime, project, _ = backend
    inert_helper(backend)
    receipt_id = "a" * 32
    status, report = request(
        backend,
        "/api/live-settings/reverse-preview",
        {"dir": str(project), "receipt_id": receipt_id},
    )
    assert status == 200 and report["operation"] == "reverse_preview", report
    received = json.loads((runtime / "live-request.json").read_text())
    assert received["request"] == {
        "repo_scope": str(project),
        "operation": "reverse_preview",
        "receipt_id": receipt_id,
    }
    preview = {
        "schema_version": 1,
        "repo_scope": str(project),
        "receipt_id": receipt_id,
        "preview_id": "b" * 64,
        "paths": [str(project / ".agents/shield_config.json")],
        "scope": "single exact file",
    }
    status, report = request(
        backend,
        "/api/live-settings/reverse",
        {"dir": str(project), "preview": preview, "preview_id": "b" * 64},
    )
    assert status == 200 and report["operation"] == "reverse", report
    received = json.loads((runtime / "live-request.json").read_text())
    assert received["request"] == {
        "repo_scope": str(project),
        "operation": "reverse",
        "preview": preview,
        "preview_id": "b" * 64,
    }


def test_methods_token_unknown_fields_and_foreign_results_are_refused(
    powershell_backend,
):
    backend = powershell_backend
    _, _, _, runtime, project, _ = backend
    inert_helper(backend)
    body = {"dir": str(project), "use_saved": True}
    assert request(backend, "/api/live-settings/preview", body, token=False)[0] == 403
    assert request(backend, "/api/live-settings/preview", method="GET")[0] == 405
    assert request(backend, "/api/live-settings", body)[0] == 405
    status, report = request(
        backend, "/api/live-settings/preview", {**body, "runtime": "/foreign/runtime"}
    )
    assert status == 409 and not report["success"], report
    assert not (runtime / "live-request.json").exists()
    (runtime / "foreign-result").write_text("foreign")
    status, report = request(backend, "/api/live-settings/preview", body)
    assert status == 409 and "unverified result" in report["error"], report


def test_missing_packaged_helper_is_honestly_unavailable(powershell_backend):
    backend = powershell_backend
    project = backend[4]
    before = (project / ".agents/memory/episodic_memory.md").read_bytes()
    status, report = request(
        backend, "/api/live-settings/preview", {"dir": str(project), "use_saved": True}
    )
    assert status == 501 and report["state"] == "unavailable", report
    assert report["repository_written"] is False
    assert (project / ".agents/memory/episodic_memory.md").read_bytes() == before


def test_present_helper_without_python_is_honestly_unavailable(
    powershell_without_python,
):
    backend = powershell_without_python
    _, _, _, runtime, project, _ = backend
    before = (project / ".agents/memory/episodic_memory.md").read_bytes()
    inert_helper(backend)
    status, report = request(
        backend, "/api/live-settings/preview", {"dir": str(project), "use_saved": True}
    )
    assert status == 501 and report["state"] == "unavailable", report
    assert "require Python" in report["error"]
    assert report["repository_written"] is False
    assert (project / ".agents/memory/episodic_memory.md").read_bytes() == before
    assert not (runtime / "live-request.json").exists()
