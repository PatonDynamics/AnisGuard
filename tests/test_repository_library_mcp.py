"""Real native and Python MCP consumers of the shared optional library."""

import importlib.util
import json
from pathlib import Path

import pytest

import repository_library_mcp as bridge

_SPEC = importlib.util.spec_from_file_location(
    "library_native_shared", Path(__file__).with_name("test_native_mcp.py")
)
_SHARED = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(_SHARED)
native_mcp_binary = _SHARED.native_mcp_binary
LIST_BACKUPS = "list_repository_library_database_backups"
PREVIEW_RESTORE = "preview_repository_library_database_restore"
APPLY_RESTORE = "apply_repository_library_database_restore"


def _tool_result(process, root, name, **args):
    response = _SHARED._request(
        process,
        {
            "jsonrpc": "2.0",
            "id": 21,
            "method": "tools/call",
            "params": {"name": name, "arguments": {"repo_scope": str(root), **args}},
        },
    )
    return response["result"]


def _call(process, root, name, **args):
    return _tool_result(process, root, name, **args)["content"][0]["text"]


def _restore_fixture(root, home, monkeypatch):
    from anisguard.core import repository_library as library

    root.mkdir()
    (root / ".git").mkdir()
    agents = root / ".agents"
    agents.mkdir()
    (agents / "shield_config.json").write_text('{"repository_library_mode":"manual"}')
    state = home / ".anisguard"
    state.mkdir(parents=True)
    (state / "config.json").write_text('{"repository-library-mode":"manual"}')
    monkeypatch.setenv("ANISGUARD_USER_HOME", str(home))
    monkeypatch.setenv("ANISGUARD_STATE_DIR", str(state))
    monkeypatch.setenv("ANISGUARD_REPO_ROOT", str(root))

    (root / "README.md").write_text("A restore test project.\n")
    original = library.preview_build(str(root))
    library.apply_build(str(root), original, original["preview_id"])
    database = agents / "library/repository.sqlite3"
    original_bytes = database.read_bytes()
    (root / "added.md").write_text("A source added after the first build.\n")
    preview = library.preview_build(str(root))
    current = library.apply_build(str(root), preview, preview["preview_id"])
    return database, original_bytes, current["receipt_id"]


def test_native_library_discovery_off_gate_exact_scope_and_real_query(
    native_mcp_binary, tmp_path, monkeypatch
):
    root = tmp_path / "source repo"
    root.mkdir()
    (root / ".git").mkdir()
    (root / "main.py").write_text("def fetch_context():\n    return 12\n")
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("ANISGUARD_USER_HOME", str(home))
    monkeypatch.setenv("ANISGUARD_STATE_DIR", str(home / ".anisguard"))
    process = _SHARED._start_bound_native_process(
        native_mcp_binary,
        root,
        home,
        tmp_path / "index.db",
        runtime_root=_SHARED.REPO_ROOT,
        mcp_profile="full",
    )
    try:
        listed = _SHARED._request(
            process, {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}}
        )
        names = {tool["name"] for tool in listed["result"]["tools"]}
        assert set(bridge.OPERATIONS) <= names
        native_tools = {tool["name"]: tool for tool in listed["result"]["tools"]}
        for definition in bridge.tool_definitions():
            assert native_tools[definition["name"]] == definition
        off = json.loads(_call(process, root, "repository_library_inspect"))
        assert off["success"] and off["result"]["effective_mode"] == "off"
        denied = json.loads(
            _call(process, root, "query_repository_library", query="fetch_context")
        )
        assert not denied["success"] and denied["http_status"] == 403
        assert not (root / ".agents/library/repository.sqlite3").exists()
        assert "does not match" in _call(
            process, tmp_path, "repository_library_inspect"
        )
        from anisguard.core import repository_library as library

        (root / ".agents").mkdir(exist_ok=True)
        (root / ".agents/shield_config.json").write_text(
            json.dumps({"repository_library_mode": "manual"})
        )
        (home / ".anisguard").mkdir(exist_ok=True)
        (home / ".anisguard/config.json").write_text(
            json.dumps({"repository-library-mode": "manual"})
        )
        preview = library.preview_build(str(root))
        library.apply_build(str(root), preview, preview["preview_id"])
        dossier = json.loads(
            _call(process, root, "get_repository_dossier", path="main.py")
        )
        assert dossier["success"], dossier
        assert "fetch_context" in json.dumps(dossier)
        packet = json.loads(
            _call(
                process,
                root,
                "query_repository_library",
                query="fetch_context",
                active_path="main.py",
            )
        )
        assert packet["success"], packet
        assert "main.py" in json.dumps(packet["result"])
        usage = json.loads(
            _call(
                process,
                root,
                "record_repository_library_usage",
                packet_id=packet["result"]["packet_id"],
                used_paths=["main.py"],
                evidence={
                    "class": "attested",
                    "note": (
                        "Disposable conformance fixture: source read through the "
                        "actual dossier tool."
                    ),
                },
            )
        )
        assert usage["success"], usage
        malformed = json.loads(
            _call(
                process, root, "get_repository_dossier", path="main.py", extra="refuse"
            )
        )
        assert not malformed["success"]
        assert "Unknown library argument" in malformed["error"]
    finally:
        process.stdin.close()
        process.wait(timeout=10)


def test_bridge_rejects_foreign_scope_and_malformed_queries(tmp_path):
    for arguments in (
        {"repo_scope": "/other", "query": "x"},
        {"repo_scope": str(tmp_path), "query": "x", "limit": True},
        {"repo_scope": str(tmp_path), "query": "x", "offset": -1},
    ):
        with pytest.raises(ValueError):
            bridge.dispatch(str(tmp_path), "query_repository_library", arguments)


@pytest.mark.parametrize("read_only", (False, True))
def test_native_database_restore_respects_exact_scope_ack_and_read_only_binding(
    native_mcp_binary, tmp_path, monkeypatch, read_only
):
    root, home = tmp_path / "repo", tmp_path / "home"
    database, original_bytes, receipt_id = _restore_fixture(root, home, monkeypatch)
    live = database.read_bytes()
    if read_only:
        monkeypatch.setenv("ANISGUARD_CONNECTED_SCOPE_READ_ONLY", "1")
    process = _SHARED._start_bound_native_process(
        native_mcp_binary,
        root,
        home,
        tmp_path / "index.bin",
        runtime_root=_SHARED.REPO_ROOT,
    )
    try:
        listed = json.loads(_call(process, root, LIST_BACKUPS))
        assert listed["success"]
        assert [row["receipt_id"] for row in listed["result"]["backups"]] == [
            receipt_id
        ]
        reviewed = json.loads(
            _call(process, root, PREVIEW_RESTORE, receipt_id=receipt_id)
        )
        assert reviewed["success"], reviewed
        preview = reviewed["result"]
        assert database.read_bytes() == live

        wrong_scope = _tool_result(
            process,
            home,
            APPLY_RESTORE,
            preview=preview,
            preview_ack=preview["preview_id"],
        )
        assert (
            wrong_scope["isError"]
            and "does not match" in wrong_scope["content"][0]["text"]
        )
        if not read_only:
            missing_ack = _tool_result(process, root, APPLY_RESTORE, preview=preview)
            assert missing_ack["isError"]
            assert json.loads(missing_ack["content"][0]["text"])["http_status"] == 403
        assert database.read_bytes() == live

        result = _tool_result(
            process,
            root,
            APPLY_RESTORE,
            preview=preview,
            preview_ack=preview["preview_id"],
        )
        payload = result["content"][0]["text"]
        if read_only:
            assert result["isError"] and "read-only" in payload
            assert database.read_bytes() == live
        else:
            assert not result["isError"], payload
            assert json.loads(payload)["result"]["status"] == "applied"
            assert database.read_bytes() == original_bytes
    finally:
        process.stdin.close()
        process.wait(timeout=10)


def test_python_mcp_restore_uses_primary_binding_and_stays_outside_context_flow(
    tmp_path, monkeypatch
):
    import asyncio

    import mcp_server

    root, home = tmp_path / "repo", tmp_path / "home"
    database, original_bytes, receipt_id = _restore_fixture(root, home, monkeypatch)
    live = database.read_bytes()
    scope = {"repo_scope": str(root)}

    def call(tool, **args):
        return asyncio.run(mcp_server.call_tool(tool, {**scope, **args}))

    reviewed = call(PREVIEW_RESTORE, receipt_id=receipt_id)
    assert reviewed.isError is False
    preview = json.loads(reviewed.content[0].text)["result"]
    apply_args = {"preview": preview, "preview_ack": preview["preview_id"]}
    with pytest.raises(
        mcp_server.context_flow.ContextFlowExecutionError, match=APPLY_RESTORE
    ):
        call(
            "execute_context_flow",
            steps=[{"id": "restore", "tool": APPLY_RESTORE, "args": apply_args}],
        )
    with monkeypatch.context() as environment:
        environment.setenv("ANISGUARD_CONNECTED_SCOPE_READ_ONLY", "1")
        denied = call(APPLY_RESTORE, **apply_args)
    assert denied.isError is True
    assert json.loads(denied.content[0].text)["http_status"] == 403
    assert database.read_bytes() == live

    applied = call(APPLY_RESTORE, **apply_args)
    assert applied.isError is False
    assert database.read_bytes() == original_bytes


def test_python_mcp_uses_same_mode_boundary(tmp_path, monkeypatch):
    import asyncio

    import mcp_server

    monkeypatch.setenv("ANISGUARD_USER_HOME", str(tmp_path / "profile"))
    monkeypatch.setenv("ANISGUARD_STATE_DIR", str(tmp_path / "profile/.anisguard"))
    monkeypatch.setenv("ANISGUARD_REPO_ROOT", str(tmp_path))
    result = asyncio.run(
        mcp_server.call_tool(
            "query_repository_library",
            {"repo_scope": str(tmp_path), "query": "context"},
        )
    )
    packet = json.loads(result.content[0].text)
    assert result.isError is True
    assert packet["success"] is False and packet["http_status"] == 403


def test_python_sdk_handler_preserves_library_refusal_protocol_flag(
    tmp_path, monkeypatch
):
    import asyncio

    from mcp.types import CallToolRequest, CallToolRequestParams

    import mcp_server

    monkeypatch.setenv("ANISGUARD_USER_HOME", str(tmp_path / "profile"))
    monkeypatch.setenv("ANISGUARD_STATE_DIR", str(tmp_path / "profile/.anisguard"))
    monkeypatch.setenv("ANISGUARD_REPO_ROOT", str(tmp_path))
    request = CallToolRequest(
        params=CallToolRequestParams(
            name="query_repository_library",
            arguments={"repo_scope": str(tmp_path), "query": "context"},
        )
    )
    response = asyncio.run(mcp_server.app.request_handlers[CallToolRequest](request))
    assert response.root.isError is True
    assert json.loads(response.root.content[0].text)["http_status"] == 403


def test_generated_library_receipts_are_not_ordinary_source(
    native_mcp_binary, tmp_path
):
    root = tmp_path / "repo"
    root.mkdir()
    (root / "maintained.py").write_text("def maintainedsourcemarker(): return 1\n")
    generated = root / ".agents" / "library"
    generated.mkdir(parents=True)
    receipt = generated / "build.receipt.json"
    receipt.write_text('{"note":"librarygeneratedpoison maintainedsourcemarker"}\n')
    controls = root / ".agents" / "repository-library-control" / "receipts"
    controls.mkdir(parents=True)
    (controls / "mode.json").write_text(
        '{"note":"librarygeneratedpoison maintainedsourcemarker"}\n'
    )
    process = _SHARED._start_bound_native_process(
        native_mcp_binary,
        root,
        tmp_path / "home",
        tmp_path / "index.bin",
        hela_process_mode="off",
        runtime_root=_SHARED.REPO_ROOT,
    )
    try:
        payload = _call(
            process,
            root,
            "query_memory",
            query="maintainedsourcemarker librarygeneratedpoison",
            tier="source",
            retrieval_mode="lexical",
        )
        assert str(root / "maintained.py") in payload
        assert str(receipt) not in payload
        assert str(controls / "mode.json") not in payload
    finally:
        process.stdin.close()
        process.wait(timeout=10)


def test_python_fingerprint_and_evidence_filter_exclude_generated_library_state(
    tmp_path,
):
    import mcp_server

    (tmp_path / "maintained.py").write_text("def marker(): return 1\n")
    before = mcp_server._repository_fingerprint(str(tmp_path))
    generated = tmp_path / ".agents" / "library"
    generated.mkdir(parents=True)
    receipt = generated / "build.receipt.json"
    receipt.write_text('{"note":"generated context"}\n')
    controls = tmp_path / ".agents" / "repository-library-control" / "receipts"
    controls.mkdir(parents=True)
    control_receipt = controls / "mode.json"
    control_receipt.write_text("{}\n")
    assert mcp_server._context_path_excluded(str(receipt))
    assert mcp_server._context_path_excluded(str(control_receipt))
    assert mcp_server._repository_fingerprint(str(tmp_path)) == before
