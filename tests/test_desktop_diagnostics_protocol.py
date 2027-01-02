"""Fixed-schema native MCP coverage for bounded desktop diagnostics."""

import base64
import importlib.util
import json
import shutil
import struct
import zlib
from pathlib import Path

import pytest

_SPEC = importlib.util.spec_from_file_location(
    "diagnostics_native_shared", Path(__file__).with_name("test_native_mcp.py")
)
_SHARED = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(_SHARED)
native_mcp_binary = _SHARED.native_mcp_binary


def _png_chunk(kind, data):
    return (
        struct.pack(">I", len(data))
        + kind
        + data
        + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
    )


PNG_HEADER = (
    b"\x89PNG\r\n\x1a\n"
    + _png_chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 6, 0, 0, 0))
    + _png_chunk(b"IDAT", zlib.compress(b"\x00\x00\x00\x00\xff"))
    + _png_chunk(b"IEND", b"")
)


def _install_fake_sidecar(runtime, repo, *, screenshot_success=True, invalid_png=False):
    runtime.mkdir()
    screenshot = PNG_HEADER[:-12] if invalid_png else PNG_HEADER
    (runtime / "desktop_diagnostics.py").write_text(
        """import argparse, json, sys
p = argparse.ArgumentParser()
p.add_argument('--repo', required=True)
p.add_argument('--request-hex')
p.add_argument('--request-file')
a = p.parse_args()
raw = bytes.fromhex(a.request_hex).decode() if a.request_hex else open(a.request_file).read()
request = json.loads(raw)
args = request['arguments']
action = args['action']
from pathlib import Path
import time
if (Path(a.repo) / '.timeout').exists(): time.sleep(30)
if (Path(a.repo) / '.oversize').exists():
    sys.stdout.write('x' * (2 * 1024 * 1024 + 100))
    sys.stdout.flush()
    time.sleep(30)
packet = {'packet_kind':'bounded_app_diagnostics','repo_scope':a.repo,
          'tool':'app_diagnostics','action':action,'success':action != 'snapshot' and %r,
          'state':'visible_window_attached','entries':[]}
if action == 'screenshot':
    import base64
    packet['image'] = {'mime_type':'image/png','data':base64.b64encode(bytes(%r)).decode()}
if action == 'snapshot': packet['error'] = 'desktop_window_unavailable'
print(json.dumps(packet, separators=(',', ':')))
"""
        % (screenshot_success, list(screenshot)),
        encoding="utf-8",
    )


def _start(
    native_mcp_binary, repo, tmp_path, *, screenshot_success=True, invalid_png=False
):
    home = tmp_path / "home"
    home.mkdir()
    runtime = tmp_path / "runtime"
    _install_fake_sidecar(
        runtime, repo, screenshot_success=screenshot_success, invalid_png=invalid_png
    )
    return _SHARED._start_bound_native_process(
        native_mcp_binary,
        repo,
        home,
        tmp_path / "index.bin",
        runtime_root=runtime,
        mcp_profile="full",
    )


def _call(process, name, arguments):
    return _SHARED._request(
        process,
        {
            "jsonrpc": "2.0",
            "id": 44,
            "method": "tools/call",
            "params": {"name": name, "arguments": arguments},
        },
    )["result"]


def test_real_sidecar_unavailable_packet_survives_native_validation(
    native_mcp_binary, tmp_path
):
    repo = tmp_path / "repo"
    home = tmp_path / "home"
    runtime = tmp_path / "runtime"
    for folder in (repo, home, runtime):
        folder.mkdir()
    shutil.copyfile(
        Path(__file__).resolve().parents[1] / "desktop_diagnostics.py",
        runtime / "desktop_diagnostics.py",
    )
    process = _SHARED._start_bound_native_process(
        native_mcp_binary, repo, home, tmp_path / "index.bin", runtime_root=runtime
    )
    try:
        for action in ("status", "snapshot", "console", "screenshot"):
            result = _call(
                process,
                "app_diagnostics",
                {
                    "repo_scope": str(repo),
                    "action": action,
                },
            )
            assert result["isError"] is True
            assert [part["type"] for part in result["content"]] == ["text"]
            packet = json.loads(result["content"][0]["text"])
            assert packet["action"] == action
            assert packet["error"] == "desktop_diagnostic_unavailable"
            assert "message" in packet
    finally:
        process.stdin.close()
        process.wait(timeout=10)


def test_native_desktop_diagnostics_fixed_schema_and_screenshot_content(
    native_mcp_binary, tmp_path
):
    repo = tmp_path / "repo"
    repo.mkdir()
    process = _start(native_mcp_binary, repo, tmp_path)
    try:
        listed = _SHARED._request(
            process, {"jsonrpc": "2.0", "id": 2, "method": "tools/list"}
        )["result"]["tools"]
        definition = next(tool for tool in listed if tool["name"] == "app_diagnostics")
        assert definition["inputSchema"]["additionalProperties"] is False
        assert definition["inputSchema"]["properties"]["action"]["enum"] == [
            "status",
            "snapshot",
            "console",
            "screenshot",
        ]

        status = _call(
            process,
            "app_diagnostics",
            {"repo_scope": str(repo), "action": "status"},
        )
        assert status["isError"] is False
        assert (
            json.loads(status["content"][0]["text"])["state"]
            == "visible_window_attached"
        )

        screenshot = _call(
            process,
            "app_diagnostics",
            {"repo_scope": str(repo), "action": "screenshot"},
        )
        assert [part["type"] for part in screenshot["content"]] == ["text", "image"]
        metadata = json.loads(screenshot["content"][0]["text"])
        assert "image" not in metadata and "data" not in metadata
        image = screenshot["content"][1]
        assert image["mimeType"] == "image/png"
        assert base64.b64decode(image["data"]) == PNG_HEADER

        failure = _call(
            process,
            "app_diagnostics",
            {"repo_scope": str(repo), "action": "snapshot"},
        )
        assert failure["isError"] is True
        assert (
            json.loads(failure["content"][0]["text"])["error"]
            == "desktop_window_unavailable"
        )
    finally:
        process.stdin.close()
        process.wait(timeout=10)


@pytest.mark.parametrize(
    "arguments",
    [
        {"repo_scope": "/foreign", "action": "status"},
        {"repo_scope": "/repo", "action": "status", "extra": "refuse"},
        {"repo_scope": "/repo", "action": "console", "limit": True},
        {"repo_scope": "/repo", "action": "snapshot", "limit": 1},
        {"repo_scope": "/repo", "action": "console", "limit": 101},
    ],
)
def test_native_desktop_diagnostics_refuses_scope_and_invalid_arguments(
    native_mcp_binary, tmp_path, arguments
):
    repo = tmp_path / "repo"
    repo.mkdir()
    process = _start(native_mcp_binary, repo, tmp_path)
    try:
        supplied = dict(arguments)
        if supplied.get("repo_scope") == "/repo":
            supplied["repo_scope"] = str(repo)
        result = _call(process, "app_diagnostics", supplied)
        assert result["isError"] is True
        assert result["content"][0]["type"] == "text"
    finally:
        process.stdin.close()
        process.wait(timeout=10)


@pytest.mark.parametrize(
    ("screenshot_success", "invalid_png"), [(True, True), (False, False)]
)
def test_native_desktop_diagnostics_never_emits_invalid_or_failed_image(
    native_mcp_binary, tmp_path, screenshot_success, invalid_png
):
    repo = tmp_path / "repo"
    repo.mkdir()
    process = _start(
        native_mcp_binary,
        repo,
        tmp_path,
        screenshot_success=screenshot_success,
        invalid_png=invalid_png,
    )
    try:
        result = _call(
            process,
            "app_diagnostics",
            {"repo_scope": str(repo), "action": "screenshot"},
        )
        assert result["isError"] is True
        assert [part["type"] for part in result["content"]] == ["text"]
    finally:
        process.stdin.close()
        process.wait(timeout=10)


@pytest.mark.parametrize("marker", [".timeout", ".oversize"])
def test_native_desktop_diagnostics_kills_unbounded_sidecar(
    native_mcp_binary, tmp_path, marker
):
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / marker).touch()
    process = _start(native_mcp_binary, repo, tmp_path)
    try:
        result = _call(
            process,
            "app_diagnostics",
            {"repo_scope": str(repo), "action": "status"},
        )
        assert result["isError"] is True
        packet = json.loads(result["content"][0]["text"])
        assert packet["error"] in {
            "diagnostics_deadline_exceeded",
            "diagnostics_output_limit_exceeded",
        }
    finally:
        process.stdin.close()
        process.wait(timeout=10)
