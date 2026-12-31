"""Exercise Source Lens permissions and scope through the real HTTP server."""

import hashlib
import json
import shutil
import struct
import subprocess
import sys
import urllib.error
import urllib.request
import zipfile

import pytest

import server
from tests.test_server import live_server  # noqa: F401


def _source_lens_request(origin, repo, operation, **fields):
    request = urllib.request.Request(
        origin + "/api/source-lens-workbench",
        json.dumps(
            {"operation": operation, "repo_scope": str(repo), **fields}
        ).encode(),
        {"Content-Type": "application/json", "X-AnisGuard-Token": server.API_TOKEN},
    )
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            return response.status, json.load(response)
    except urllib.error.HTTPError as error:
        with error:
            return error.code, json.load(error)


@pytest.mark.skipif(sys.platform != "linux", reason="Linux Source Lens backend")
def test_preflight_reports_static_evidence_and_bounded_sample(live_server, tmp_path):  # noqa: F811
    repo = tmp_path / "preflight-project"
    repo.mkdir()
    (repo / "package.json").write_text("{}")
    script = repo / "opaque.js"
    script.write_bytes(
        b"const f=Function('return 1');\n"
        + b" " * (2 * 1024 * 1024)
        + b"\n//# sourceMappingURL=never-read-this.map\n"
    )
    original = script.read_bytes()
    status, response = _source_lens_request(
        live_server, repo, "preflight", path=script.name
    )
    assert status == 200
    result = response["result"]
    assert result["artifact"]["format"] == "javascript_candidate"
    assert result["sampled_bytes"] == 65536
    assert not result["complete_byte_coverage"]
    assert {warning["id"] for warning in result["warnings"]} == {
        "dynamic_javascript_marker",
        "source_map_reference",
    }
    for sample in result["samples"]:
        start = sample["offset"]
        assert (
            sample["sha256"]
            == hashlib.sha256(original[start : start + sample["bytes"]]).hexdigest()
        )
    assert "never-read-this.map" not in json.dumps(result)
    assert script.read_bytes() == original
    (repo / "linked.js").symlink_to(script)
    status, result = _source_lens_request(
        live_server, repo, "preflight", path="linked.js"
    )
    assert status == 422
    assert result["code"] == "invalid_target"


@pytest.mark.skipif(sys.platform != "linux", reason="Linux standalone providers")
def test_optional_engine_contracts_through_authenticated_http(
    live_server,  # noqa: F811
    tmp_path,
    monkeypatch,
):
    from anisguard.sourcelens import source_lens_http
    from anisguard.sourcelens.source_lens_workbench import SourceLensWorkbench

    compiler = shutil.which("cc")
    sandbox = shutil.which("bwrap")
    if not compiler or not sandbox or not shutil.which("prlimit"):
        pytest.skip("Requires cc, bwrap and prlimit")
    probe = subprocess.run(
        [
            sandbox,
            "--unshare-user",
            "--disable-userns",
            "--ro-bind",
            "/",
            "/",
            "/usr/bin/true",
        ],
        capture_output=True,
        timeout=3,
        check=False,
    )
    if probe.returncode:
        pytest.skip("Bubblewrap user namespaces are unavailable")
    repo = tmp_path / "provider-project"
    runtime = tmp_path / "fixture-runtime"
    repo.mkdir()
    runtime.mkdir()
    (repo / "package.json").write_text("{}")
    (tmp_path / "private-sentinel").write_text("not shared")
    outside = json.dumps(str(tmp_path / "private-sentinel"))
    source = tmp_path / "fixture.c"
    source.write_text(f"""
        #include <stdio.h>
        int main(int argc, char **argv) {{
            if (fopen({outside}, "r")) return 42;
            for (int i = 1; i < argc; i++) puts(argv[i]);
            return 0;
        }}
    """)
    executable = runtime / "kuna"
    subprocess.run(
        [compiler, str(source), "-o", str(executable)], timeout=10, check=True
    )
    executable.chmod(0o500)
    shutil.copy2(executable, runtime / "rust_ASC")
    shutil.copy2(executable, runtime / "wakaru")
    native = repo / "fixture.elf"
    shutil.copy2(executable, native)
    javascript = repo / "fixture.cjs"
    javascript.write_text("module.exports=function(){return 7};\n")
    apk = repo / "fixture.apk"
    dex = bytearray(112)
    dex[:8] = b"dex\n035\0"
    struct.pack_into("<III", dex, 32, len(dex), 112, 0x12345678)
    with zipfile.ZipFile(apk, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("AndroidManifest.xml", b"fixture placeholder")
        archive.writestr("classes.dex", dex)

    def workbench(root):
        wb = SourceLensWorkbench(root)
        wb.provider_runtime = runtime
        return wb

    monkeypatch.setattr(source_lens_http, "SourceLensWorkbench", workbench)
    status, response = _source_lens_request(live_server, repo, "availability")
    assert status == 200
    optional = response["result"]["optional_providers"]
    assert {entry["id"] for entry in optional if entry["available"]} == {
        "kuna",
        "rust_asc",
        "wakaru",
    }
    cases = [
        ("kuna", native, {"selector": "main"}, ["decompile", "/input.elf", "main"]),
        (
            "rust_asc",
            apk,
            {"selector": "com.example.Probe"},
            ["getclass", "--thread", "1", "/input.apk", "com.example.Probe"],
        ),
        (
            "wakaru",
            javascript,
            {},
            ["/input.cjs", "--level", "minimal", "--diagnostics"],
        ),
    ]
    for provider, target, fields, command in cases:
        original = target.read_bytes()
        digest = hashlib.sha256(original).hexdigest()
        status, response = _source_lens_request(
            live_server,
            repo,
            "run_provider",
            path=target.name,
            provider=provider,
            expected_sha256=digest,
            **fields,
        )
        assert status == 200, response
        result = response["result"]
        assert result["provider"]["id"] == provider
        assert (
            result["provider"]["executable_sha256"]
            == hashlib.sha256(executable.read_bytes()).hexdigest()
        )
        assert result["artifact"]["sha256"] == digest
        assert result["output"]["text"].splitlines() == command
        assert (
            result["output"]["sha256"]
            == hashlib.sha256(result["output"]["text"].encode()).hexdigest()
        )
        assert target.read_bytes() == original

    for fields, expected_status, code in [
        (
            {"provider": "kuna", "path": javascript.name, "selector": "main"},
            415,
            "provider_format",
        ),
        (
            {"provider": "kuna", "path": native.name, "selector": "--addr"},
            400,
            "invalid_selector",
        ),
        (
            {
                "provider": "wakaru",
                "path": javascript.name,
                "expected_sha256": "0" * 64,
            },
            409,
            "artifact_changed",
        ),
        (
            {"provider": "rust_asc", "path": apk.name, "selector": "com.example.*"},
            400,
            "invalid_selector",
        ),
    ]:
        status, response = _source_lens_request(
            live_server, repo, "run_provider", **fields
        )
        assert status == expected_status
        assert response["code"] == code
    (runtime / "wakaru").unlink()
    status, response = _source_lens_request(
        live_server, repo, "run_provider", provider="wakaru", path=javascript.name
    )
    assert status == 503
    assert response["code"] == "provider_unavailable"


@pytest.mark.skipif(sys.platform != "linux", reason="Linux native workbench")
def test_source_lens_requires_loopback_token_and_exact_project(live_server, tmp_path):  # noqa: F811
    repo = tmp_path / "workspace"
    repo.mkdir()
    (repo / "package.json").write_text("{}")
    root_url = live_server + "/api/source-lens-workbench"

    def call(body, *, authorized=True, host=None):
        headers = {"Content-Type": "application/json"}
        if authorized:
            headers["X-AnisGuard-Token"] = server.API_TOKEN
        if host:
            headers["Host"] = host
        req = urllib.request.Request(root_url, json.dumps(body).encode(), headers)
        try:
            with urllib.request.urlopen(req, timeout=5) as response:
                return response.status, json.load(response)
        except urllib.error.HTTPError as error:
            with error:
                return error.code, json.load(error)

    request = {"operation": "availability", "repo_scope": str(repo)}
    assert call(request, authorized=False)[0] == 403
    assert call(request, host="foreign.example")[0] == 403
    assert call({**request, "repo_scope": "/"})[0] == 400
    assert call({**request, "repo_scope": str(tmp_path)})[0] == 400
    assert call({**request, "repo_scope": str(repo) + "/"})[0] == 400
    foreign = urllib.request.Request(
        live_server + "/source-lens-console.html", headers={"Host": "foreign.example"}
    )
    with pytest.raises(urllib.error.HTTPError) as rejected:
        urllib.request.urlopen(foreign, timeout=5)
    with rejected.value as response:
        assert response.code == 403
        assert server.API_TOKEN.encode() not in response.read()

    status, available = call(request)
    assert status == 200
    assert available["repo_scope"] == str(repo)
    assert isinstance(available["result"]["available"], bool)
    status, invalid = call(
        {**request, "operation": "open", "path": "sample.elf", "symbol": None}
    )
    assert status == 400
    assert invalid["code"] == "invalid_symbol"
    assert call({**request, "operation": "current"})[1]["result"]["session"] is None
    status, stale = call(
        {**request, "operation": "status", "session_id": "a" * 32, "generation": 1}
    )
    assert status == 404
    assert stale["code"] == "stale_session"
    status, forged = call(
        {
            **request,
            "operation": "preview_reuse",
            "analysis": {"pseudocode": "forged"},
            "review": {},
        }
    )
    assert status == 400
    assert "exact function" in forged["error"]


def test_selected_analysis_cannot_supply_recovered_export(tmp_path, monkeypatch):
    from anisguard.sourcelens import source_lens_http

    monkeypatch.setattr(
        source_lens_http,
        "_session",
        lambda *_: {
            "analysis_scope": "selected_function",
            "pseudocode": "void probe(){}",
        },
    )
    with pytest.raises(source_lens_http.WorkbenchError) as error:
        source_lens_http._recovered(tmp_path, {})
    assert error.value.code == "analysis_scope"
    assert error.value.status == 422


def test_moved_workspace_can_release_its_registered_engine(tmp_path, monkeypatch):
    from anisguard.sourcelens import source_lens_http

    workspace = tmp_path / "old"
    workspace.mkdir()
    workspace.rename(tmp_path / "moved")
    session_id = "b" * 32

    class RegisteredWorkbench:
        active = True

        def scope_current(self):
            return False

        def has_active_sessions(self):
            return self.active

        def active_session(self):
            return {"session_id": session_id, "generation": 1} if self.active else None

        def close(self, session_id, generation):
            assert (session_id, generation) == ("b" * 32, 1)
            self.active = False
            return {
                "session_id": session_id,
                "generation": generation,
                "status": "closed",
            }

        def shutdown(self):
            assert not self.active

    class NewWorkbench:
        def __init__(self, repo):
            assert repo == tmp_path / "moved"

        def open(self, path):
            return {"path": path, "status": "queued"}

    workbench = RegisteredWorkbench()
    monkeypatch.setattr(source_lens_http, "_WORKBENCHES", {workspace: workbench})
    monkeypatch.setattr(source_lens_http, "SourceLensWorkbench", NewWorkbench)
    response, status = source_lens_http.dispatch(
        {
            "operation": "close",
            "repo_scope": str(workspace),
            "session_id": session_id,
            "generation": 1,
        },
        eligible=lambda scope: False,
    )
    assert status == 200
    assert response["result"]["status"] == "closed"

    workbench.active = True
    moved = tmp_path / "moved"
    response, status = source_lens_http.dispatch(
        {"operation": "open", "repo_scope": str(moved), "path": "fixture.so"},
        eligible=lambda scope: scope == str(moved),
    )
    assert status == 200
    assert response["result"]["status"] == "queued"
    assert not workbench.active


def test_recovered_export_binds_quality_to_exact_pseudocode_bytes(
    tmp_path, monkeypatch
):
    from anisguard.sourcelens import source_lens_http

    code = "int fixture(void) { return 11; }"
    quality = {
        "pseudocode_sha256": hashlib.sha256(code.encode()).hexdigest(),
        "status": "no_known_markers",
        "warnings": [],
    }
    dossier = {
        "address": "0x1000",
        "name": "fixture",
        "artifact": {"sha256": "a" * 64},
        "engine": {"ghidra": "12.2"},
        "evidence_id": "ev_" + "b" * 64,
        "limitations": [],
        "coverage": {"pseudocode": {"available": True, "truncated": False}},
        "pseudocode": code,
        "pseudocode_quality": quality,
    }
    monkeypatch.setattr(source_lens_http, "_session", lambda *_: dossier)
    analysis, recovered = source_lens_http._recovered(tmp_path, {})
    assert recovered == code.encode()
    assert analysis["pseudocode_quality"] == quality
    dossier["pseudocode"] = code.replace("11", "22")
    with pytest.raises(ValueError, match="does not match the recovered bytes"):
        source_lens_http._recovered(tmp_path, {})
