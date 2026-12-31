"""Fresh-process coverage for the native ContextFlow consumer."""

from __future__ import annotations

import json
import os
import shlex
import shutil
import subprocess
from pathlib import Path

import pytest

import context_flow
from scripts import prepare_context_runtime

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def native_flow_workspace(tmp_path):
    repo = tmp_path / "source repo"
    repo.mkdir()
    (repo / ".git").mkdir()
    (repo / "sample.py").write_text(
        "def greet(name: str = 'world') -> str:\n    return 'hello ' + name\n",
        encoding="utf-8",
    )
    (repo / "target.txt").write_text("sample.py\n", encoding="utf-8")
    home = tmp_path / "home"
    home.mkdir()
    return repo, home


def _native_response(
    binary, workspace, method, arguments=None, *, scope=None, extra_env=None
):
    repo, home = workspace
    params = (
        {}
        if method == "tools/list"
        else {
            "name": "execute_context_flow",
            "arguments": {"repo_scope": str(scope or repo), **(arguments or {})},
        }
    )
    messages = [
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": "2024-11-05",
                "capabilities": {},
                "clientInfo": {"name": "contextflow-regression", "version": "1"},
            },
        },
        {"jsonrpc": "2.0", "method": "notifications/initialized", "params": {}},
        {"jsonrpc": "2.0", "id": 2, "method": method, "params": params},
    ]
    env = dict(os.environ)
    env.update(
        {
            "ANISGUARD_REPO_ROOT": str(repo),
            "ANISGUARD_RUNTIME_ROOT": str(ROOT),
            "ANISGUARD_USER_HOME": str(home),
            "ANISGUARD_STATE_DIR": str(home / ".anisguard"),
            "GEM_CORE_INDEX_PATH": str(home / "index.db"),
            "HOME": str(home),
            "USERPROFILE": str(home),
        }
    )
    env.update(extra_env or {})
    result = subprocess.run(
        [str(binary), "mcp"],
        input="\n".join(json.dumps(m) for m in messages) + "\n",
        capture_output=True,
        text=True,
        encoding="utf-8",
        cwd=repo,
        env=env,
        timeout=30,
    )
    assert result.returncode == 0, result.stderr
    replies = [json.loads(line) for line in result.stdout.splitlines() if line]
    return next(reply for reply in replies if reply.get("id") == 2)["result"]


def _packet(result):
    text = result["content"][0]["text"]
    opening, closing = "<untrusted_workspace_data>\n", "\n</untrusted_workspace_data>"
    payload = text[len(opening) : -len(closing)] if text.startswith(opening) else text
    return json.loads(payload), text


@pytest.fixture
def sealed_flow_runtime(tmp_path, experimental_core_binary):
    system_python = shutil.which("python3", path=os.defpath)
    if not system_python:
        pytest.skip("System Python is unavailable")
    source = tmp_path / "runtime-source"
    for relative, data in prepare_context_runtime.code_closure(ROOT).items():
        path = source / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    runtime = source / ".codex" / "recovery" / "runtime"
    prepare_context_runtime.prepare(source, experimental_core_binary, runtime)
    bin_dir = tmp_path / "system-bin"
    bin_dir.mkdir()
    python = bin_dir / "python3"
    python.write_text(f'#!/bin/sh\nexec {shlex.quote(system_python)} -S "$@"\n')
    python.chmod(0o755)
    try:
        yield runtime, bin_dir
    finally:
        for directory in runtime.rglob("*/"):
            directory.chmod(0o755)
        runtime.chmod(0o755)


@pytest.mark.skipif(os.name != "posix", reason="POSIX guarded source reads")
@pytest.mark.parametrize("limit, status", [(8192, "complete"), (1600, "partial")])
def test_sealed_native_flow_with_standard_library_only(
    sealed_flow_runtime, native_flow_workspace, limit, status
):
    runtime, bin_dir = sealed_flow_runtime
    repo, _ = native_flow_workspace
    (repo / "target.txt").write_text(
        "sample.py\n" + 'Garden "survey" 🎉. ' * 80 + "\n", encoding="utf-8"
    )
    result = _native_response(
        runtime / "gem-core",
        native_flow_workspace,
        "tools/call",
        {
            "compression": "none",
            "max_response_bytes": limit,
            "steps": [
                {
                    "id": "path",
                    "tool": "read_file_chunk",
                    "args": {"filepath": "target.txt", "end_line": 2},
                },
                {
                    "id": "read",
                    "tool": "read_file_chunk",
                    "args": {"filepath": "$steps.path.top_path", "end_line": 2},
                },
            ],
        },
        extra_env={"ANISGUARD_RUNTIME_ROOT": str(runtime), "PATH": str(bin_dir)},
    )
    packet, text = _packet(result)
    assert packet.get("status") == status, packet
    assert result["isError"] is (status == "partial")
    assert len(text.encode("utf-8")) <= limit
    assert packet["telemetry"].get("truncated_for_bound", False) == (
        status == "partial"
    )
    assert packet["results"]["path"]["status"] == status
    assert packet["results"]["read"]["status"] == "complete"
    assert "return 'hello ' + name" in packet["results"]["read"]["output"]


def test_native_flow_discovery_preserves_allowed_tools(
    experimental_core_binary, native_flow_workspace
):
    result = _native_response(
        experimental_core_binary, native_flow_workspace, "tools/list"
    )
    definition = next(t for t in result["tools"] if t["name"] == "execute_context_flow")
    schema = definition["inputSchema"]
    assert set(schema["required"]) == {"repo_scope", "steps"}
    step = schema["properties"]["steps"]["items"]
    assert set(step["properties"]["tool"]["enum"]) == context_flow.PERMITTED_FLOW_TOOLS
    assert set(step["required"]) == {"id", "tool", "args"}


def test_native_flow_reads_real_file_and_resolves_result(
    experimental_core_binary, native_flow_workspace
):
    repo, _ = native_flow_workspace
    result = _native_response(
        experimental_core_binary,
        native_flow_workspace,
        "tools/call",
        {
            "compression": "none",
            "steps": [
                {
                    "id": "path",
                    "tool": "read_file_chunk",
                    "args": {
                        "filepath": "target.txt",
                        "start_line": 1,
                        "end_line": 1,
                    },
                },
                {
                    "id": "skeleton",
                    "tool": "get_file_skeleton",
                    "args": {
                        "filepath": "$steps.path.top_path",
                    },
                },
                {
                    "id": "read",
                    "tool": "read_file_chunk",
                    "args": {
                        "filepath": "$steps.path.top_path",
                        "start_line": 1,
                        "end_line": 2,
                    },
                },
            ],
        },
    )
    packet, _ = _packet(result)
    assert packet["success"], packet
    assert result.get("isError") is False
    assert packet["repo_scope"] == str(repo)
    assert "return 'hello ' + name" in packet["results"]["read"]["output"]
    assert "greet" in packet["results"]["skeleton"]["output"]


def test_native_flow_propagates_library_failure(
    experimental_core_binary, native_flow_workspace
):
    result = _native_response(
        experimental_core_binary,
        native_flow_workspace,
        "tools/call",
        {
            "steps": [{"id": "invalid", "tool": "get_repository_dossier", "args": {}}],
        },
    )
    packet, _ = _packet(result)
    assert packet["success"] is False
    assert result["isError"] is True
    assert packet["results"]["invalid"]["success"] is False


def test_native_flow_bounds_irreducible_metadata(
    experimental_core_binary, native_flow_workspace
):
    result = _native_response(
        experimental_core_binary,
        native_flow_workspace,
        "tools/call",
        {
            "compression": "none",
            "max_response_bytes": 1024,
            "steps": [
                {
                    "id": f"s{i}",
                    "tool": "read_file_chunk",
                    "args": {
                        "filepath": "sample.py",
                        "start_line": 1,
                        "end_line": 2,
                    },
                }
                for i in range(10)
            ],
        },
    )
    packet, text = _packet(result)
    assert len(text.encode("utf-8")) <= 1024
    assert packet["success"] is False
    assert result["isError"] is True
    assert any(
        word in packet.get("error", "").lower()
        for word in ("metadata", "budget", "byte")
    )


def test_native_flow_refuses_foreign_repository(
    experimental_core_binary, native_flow_workspace, tmp_path
):
    other = tmp_path / "foreign"
    other.mkdir()
    result = _native_response(
        experimental_core_binary,
        native_flow_workspace,
        "tools/call",
        {
            "steps": [
                {
                    "id": "read",
                    "tool": "get_file_skeleton",
                    "args": {"filepath": "sample.py"},
                }
            ],
        },
        scope=other,
    )
    assert result["isError"] is True
    assert "does not match" in result["content"][0]["text"]


def test_native_flow_never_imports_target_dependencies(
    experimental_core_binary, native_flow_workspace
):
    repo, _ = native_flow_workspace
    marker = repo / "dependency-imported"
    (repo / "mcp.py").write_text(
        "from pathlib import Path\n"
        "Path(__file__).with_name('dependency-imported').write_text('executed')\n"
        "raise RuntimeError('target dependency must not execute')\n"
    )
    result = _native_response(
        experimental_core_binary,
        native_flow_workspace,
        "tools/call",
        {
            "steps": [
                {
                    "id": "skeleton",
                    "tool": "get_file_skeleton",
                    "args": {"filepath": "sample.py"},
                }
            ],
        },
        extra_env={"PYTHONPATH": str(repo)},
    )
    packet, _ = _packet(result)
    assert packet["success"], packet
    assert not marker.exists()


@pytest.mark.parametrize(
    "mode", ["malformed", "foreign_scope", "wrong_kind", "nonzero_success", "oversize"]
)
def test_native_flow_validates_helper_response(
    experimental_core_binary, native_flow_workspace, tmp_path, mode
):
    runtime = tmp_path / "runtime"
    runtime.mkdir()
    helper = runtime / "context_flow.py"
    helper.write_text(
        "import argparse, json\nfrom pathlib import Path\n"
        "parser=argparse.ArgumentParser()\n"
        "parser.add_argument('--repo')\nparser.add_argument('--request-hex')\n"
        "args=parser.parse_args()\n"
        f"mode={mode!r}\n"
        "Path(__file__).with_name('called').write_text('yes')\n"
        "packet={'packet_kind':'bounded_context_flow','repo_scope':args.repo,'success':True}\n"
        "if mode=='foreign_scope': packet['repo_scope']='/foreign/repository'\n"
        "if mode=='wrong_kind': packet['packet_kind']='another_packet'\n"
        "if mode=='oversize': packet['output']='x'*2000\n"
        "print('not json' if mode=='malformed' else json.dumps(packet))\n"
        "raise SystemExit(7 if mode=='nonzero_success' else 0)\n"
    )
    result = _native_response(
        experimental_core_binary,
        native_flow_workspace,
        "tools/call",
        {
            "max_response_bytes": 1024,
            "steps": [
                {
                    "id": "s",
                    "tool": "get_file_skeleton",
                    "args": {"filepath": "sample.py"},
                }
            ],
        },
        extra_env={"ANISGUARD_RUNTIME_ROOT": str(runtime)},
    )
    assert (runtime / "called").exists()
    packet, text = _packet(result)
    assert packet["success"] is False, packet
    assert result["isError"] is True
    assert len(text.encode("utf-8")) <= 1024
    assert any(word in packet["error"] for word in ("validation", "limit", "budget"))


def test_native_flow_reports_missing_helper(
    experimental_core_binary, native_flow_workspace, tmp_path
):
    runtime = tmp_path / "empty-runtime"
    runtime.mkdir()
    result = _native_response(
        experimental_core_binary,
        native_flow_workspace,
        "tools/call",
        {
            "steps": [
                {
                    "id": "s",
                    "tool": "get_file_skeleton",
                    "args": {"filepath": "sample.py"},
                }
            ],
        },
        extra_env={"ANISGUARD_RUNTIME_ROOT": str(runtime)},
    )
    packet, _ = _packet(result)
    assert packet["success"] is False
    assert packet["error"] == "context_flow_helper_unavailable"
    assert result["isError"] is True


def test_native_memory_search_to_skeleton(
    experimental_core_binary, native_flow_workspace
):
    result = _native_response(
        experimental_core_binary,
        native_flow_workspace,
        "tools/call",
        {
            "compression": "none",
            "max_response_bytes": 8192,
            "steps": [
                {
                    "id": "search",
                    "tool": "query_memory",
                    "args": {"query": "greet sample name"},
                },
                {
                    "id": "skeleton",
                    "tool": "get_file_skeleton",
                    "args": {
                        "filepath": "$steps.search.top_path",
                    },
                },
            ],
        },
    )
    packet, _ = _packet(result)
    assert packet["success"], packet
    assert result["isError"] is False
    assert "greet" in packet["results"]["skeleton"]["output"]


@pytest.mark.skipif(os.name == "nt", reason="POSIX executable fixture")
def test_native_flow_skips_workspace_interpreter(
    experimental_core_binary, native_flow_workspace, tmp_path
):
    repo, _ = native_flow_workspace
    runtime = tmp_path / "trusted-runtime"
    runtime.mkdir()
    (runtime / "context_flow.py").write_text(
        "import argparse,json\np=argparse.ArgumentParser()\n"
        "p.add_argument('--repo')\np.add_argument('--request-hex')\na=p.parse_args()\n"
        "print(json.dumps({'packet_kind':'bounded_context_flow','repo_scope':a.repo,'success':True}))\n"
    )
    trap = repo / "python3"
    trap.write_text(
        "#!/bin/sh\n"
        "printf imported > interpreter-trap-ran\n"
        'exec /usr/bin/python3 "$@"\n'
    )
    trap.chmod(0o755)
    result = _native_response(
        experimental_core_binary,
        native_flow_workspace,
        "tools/call",
        {
            "steps": [
                {
                    "id": "s",
                    "tool": "get_file_skeleton",
                    "args": {"filepath": "sample.py"},
                }
            ],
        },
        extra_env={
            "ANISGUARD_RUNTIME_ROOT": str(runtime),
            "PATH": str(repo) + os.pathsep + os.defpath,
        },
    )
    packet, _ = _packet(result)
    assert packet["success"], packet
    assert not (repo / "interpreter-trap-ran").exists()
