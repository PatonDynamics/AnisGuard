"""Unit tests for AnisGuard ContextFlow execution engine and schema minifier."""

import json
from pathlib import Path

import pytest

import context_flow


def test_skeletonize_python_preserves_signatures_and_types_strips_bodies():
    code = '''
class DataManager:
    """Manages local database connections and cache."""
    def __init__(self, host: str, port: int = 5432):
        self.host = host
        self.port = port
        self._connected = False
        print("Initializing connection to DB...")

    async def fetch_user(self, user_id: str) -> dict:
        """Fetch user record asynchronously."""
        if not self._connected:
            raise RuntimeError("Not connected")
        data = await query_db(user_id)
        return data
'''
    skeleton = context_flow.skeletonize_python(code)
    assert "class DataManager:" in skeleton
    assert "host: str" in skeleton
    assert "port: int=5432" in skeleton or "port: int = 5432" in skeleton
    assert "async def fetch_user(self, user_id: str) -> dict:" in skeleton
    assert "Initializing connection to DB" not in skeleton
    assert "raise RuntimeError" not in skeleton
    assert "..." in skeleton


def test_compress_code_blocks_replaces_bodies_with_skeletons():
    markdown = """Here is the implementation:
```python
def calculate_metrics(values: list[float]) -> dict:
    total = sum(values)
    mean = total / len(values)
    variance = sum((x - mean) ** 2 for x in values) / len(values)
    return {"mean": mean, "variance": variance}
```
And that's all."""
    compressed = context_flow.compress_code_blocks(markdown)
    assert "[AST SKELETONIZED]" in compressed
    assert "def calculate_metrics(values: list[float]) -> dict:" in compressed
    assert "variance = sum" not in compressed


def test_compress_prose_extracts_top_sentences_with_query_focus():
    text = """AnisGuard is a workspace shield for AI coding assistants.
It monitors project boundaries and rejects foreign paths.
The port 8488 serves the local HTTP backend and web UI.
Dogs and cats are common domesticated animals in households.
The moon orbits the Earth roughly once every 27.3 days."""
    compressed = context_flow.compress_prose(
        text, "port 8488 server HTTP", max_sentences=2
    )
    assert "8488" in compressed
    assert "domesticated animals" not in compressed


def test_resolve_parameter_replaces_step_references():
    state = {
        "steps": {
            "s1": {"path": "server.py", "lines": [10, 20]},
            "s2": {"raw_text": "text output"},
        }
    }
    raw_args = {
        "file": "$steps.s1.path",
        "start": "$steps.s1.lines.0",
        "static": "value",
    }
    resolved = context_flow.resolve_parameter(raw_args, state)
    assert resolved["file"] == "server.py"
    assert resolved["start"] == 10
    assert resolved["static"] == "value"


def test_resolve_parameter_raises_on_unresolvable_reference():
    state = {"steps": {"s1": {"path": "server.py"}}}
    with pytest.raises(
        context_flow.ContextFlowExecutionError, match="Unresolved step reference"
    ):
        context_flow.resolve_parameter({"file": "$steps.s1.nonexistent"}, state)

    with pytest.raises(
        context_flow.ContextFlowExecutionError, match="Unresolved step reference"
    ):
        context_flow.resolve_parameter({"file": "$steps.missing_step.path"}, state)


def test_execute_context_flow_refuses_scope_mismatch(tmp_path):
    repo = str(tmp_path)
    flow = {
        "repo_scope": "/wrong/path",
        "steps": [{"id": "s1", "tool": "query_memory", "args": {"query": "test"}}],
    }
    with pytest.raises(context_flow.ContextFlowExecutionError, match="repo_scope"):
        context_flow.execute_context_flow(flow, repo, lambda *a: "")


def test_execute_context_flow_refuses_unauthorized_tool(tmp_path):
    repo = str(tmp_path)
    flow = {
        "repo_scope": repo,
        "steps": [{"id": "s1", "tool": "delete_all_files", "args": {}}],
    }
    with pytest.raises(context_flow.ContextFlowExecutionError, match="not authorized"):
        context_flow.execute_context_flow(flow, repo, lambda *a: "")


def test_execute_context_flow_successful_pipeline_and_path_normalization(tmp_path):
    repo = str(tmp_path)
    (tmp_path / "server.py").write_text("def run_server(): pass")
    executed_calls = []

    def fake_dispatcher(tool, args, scope):
        executed_calls.append((tool, dict(args)))
        if tool == "query_memory":
            return (
                "<untrusted_evidence_selection>\n"
                '{"sections":["docs"]}\n'
                "</untrusted_evidence_selection>\n"
                "Evidence shows main server in server.py and tests in tests/test_server.py"
            )
        elif tool == "get_file_skeleton":
            return "```python\ndef run_server(port: int = 8488) -> None:\n    pass\n```"
        return "ok"

    flow = {
        "repo_scope": repo,
        "steps": [
            {"id": "search", "tool": "query_memory", "args": {"query": "server port"}},
            {
                "id": "skel",
                "tool": "get_file_skeleton",
                "args": {"path": "$steps.search.top_path"},
            },
        ],
        "compression": "hybrid",
        "query_focus": "port 8488",
    }

    result = context_flow.execute_context_flow(flow, repo, fake_dispatcher)
    assert result["packet"]["success"] is True
    assert result["packet"]["steps_executed"] == 2
    assert "search" in result["packet"]["results"]
    assert "skel" in result["packet"]["results"]
    assert "<untrusted_workspace_data>" in result["isolated_output"]

    # Parameter normalization: path -> filepath
    assert executed_calls[0][0] == "query_memory"
    assert executed_calls[1][0] == "get_file_skeleton"
    assert executed_calls[1][1]["filepath"] == "server.py"


def test_real_search_to_skeleton_via_mcp_dispatcher():
    import mcp_server

    repo = str(Path(__file__).resolve().parent.parent)
    flow = {
        "repo_scope": repo,
        "steps": [
            {
                "id": "search",
                "tool": "query_memory",
                "args": {"query": "desktop diagnostics window"},
            },
            {
                "id": "skel",
                "tool": "get_file_skeleton",
                "args": {"path": "$steps.search.top_path"},
            },
        ],
        "compression": "hybrid",
    }
    result = context_flow.execute_context_flow(flow, repo, mcp_server._flow_dispatcher)
    packet = result["packet"]
    assert packet["steps_executed"] == 2
    search, skeleton = (packet["results"][name] for name in ("search", "skel"))
    assert search["status"] in {"complete", "partial"}
    assert skeleton["status"] in {"complete", "partial"}
    assert skeleton["output"]
    partial = any(step["status"] == "partial" for step in (search, skeleton))
    assert packet["status"] == ("partial" if partial else "complete")
    assert packet["success"] is (not partial)


def test_failed_step_reports_failure_and_stops_dependent_steps(tmp_path):
    repo = str(tmp_path)

    def failing_dispatcher(tool, args, scope):
        if tool == "get_file_skeleton":
            return "[ERROR: FILE OUTSIDE REPOSITORY SCOPE.]"
        return "step 2 output"

    flow = {
        "repo_scope": repo,
        "steps": [
            {
                "id": "s1",
                "tool": "get_file_skeleton",
                "args": {"filepath": "missing.py"},
            },
            {"id": "s2", "tool": "read_file_chunk", "args": {"filepath": "other.py"}},
        ],
    }

    result = context_flow.execute_context_flow(flow, repo, failing_dispatcher)
    packet = result["packet"]
    assert packet["success"] is False
    assert "error" in packet
    assert packet["results"]["s1"]["success"] is False
    assert packet["results"]["s2"]["status"] == "skipped"
    assert "Aborted due to failure in step 's1'" in packet["results"]["s2"]["reason"]


def test_compression_none_preserves_distinct_facts_and_layout(tmp_path):
    repo = str(tmp_path)
    output_text = (
        "Database read endpoint:  https://db-read.example.com/api\n"
        "Database write endpoint: https://db-write.example.com/api\n"
        "Config revision: 42\n"
    )

    def dispatcher(tool, args, scope):
        return output_text

    flow = {
        "repo_scope": repo,
        "compression": "none",
        "steps": [{"id": "s1", "tool": "query_memory", "args": {"query": "endpoints"}}],
    }

    result = context_flow.execute_context_flow(flow, repo, dispatcher)
    step_out = result["packet"]["results"]["s1"]["output"]
    assert "https://db-read.example.com/api" in step_out
    assert "https://db-write.example.com/api" in step_out
    assert step_out == output_text


def test_utf8_token_guillotine_strictly_enforces_byte_bound_under_emojis(tmp_path):
    repo = str(tmp_path)
    # 2000 multi-byte emojis (4 bytes each = 8000 bytes)
    heavy_emoji_text = "🎉✨🚀💡🔥" * 400

    def heavy_dispatcher(tool, args, scope):
        return heavy_emoji_text

    max_limit = 1024
    flow = {
        "repo_scope": repo,
        "max_response_bytes": max_limit,
        "steps": [{"id": "s1", "tool": "query_memory", "args": {"query": "emojis"}}],
    }

    result = context_flow.execute_context_flow(flow, repo, heavy_dispatcher)
    total_output_bytes = len(result["isolated_output"].encode("utf-8"))
    assert total_output_bytes <= max_limit
    assert result["packet"]["telemetry"]["truncated_for_bound"] is True


def test_compress_tool_schemas_recursively_preserves_nested_structures():
    tools = [
        context_flow.FLOW_TOOL_DEFINITION,
        {
            "name": "query_memory",
            "description": "Retrieve preliminary evidence. Structural questions are deterministic.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "query": {
                        "type": "string",
                        "minLength": 1,
                        "maxLength": 500,
                        "description": "Search query.",
                    },
                    "repo_scope": {
                        "type": "string",
                        "description": "Exact repo path.",
                    },
                },
                "required": ["query", "repo_scope"],
            },
        },
    ]

    compressed_bundle = context_flow.compress_tool_schemas(tools, level="compact")
    assert compressed_bundle["saved_bytes"] > 0
    assert len(compressed_bundle["tools"]) == 2

    flow_tool = compressed_bundle["tools"][0]
    assert flow_tool["name"] == "execute_context_flow"
    assert (
        "native gateway under its 60-second whole-flow deadline"
        in flow_tool["description"]
    )
    # Verify nested items and properties in steps are preserved
    steps_prop = flow_tool["inputSchema"]["properties"]["steps"]
    assert steps_prop["type"] == "array"
    assert "items" in steps_prop
    assert steps_prop["items"]["type"] == "object"
    assert "id" in steps_prop["items"]["properties"]
    assert "tool" in steps_prop["items"]["properties"]
    assert "args" in steps_prop["items"]["properties"]
    assert steps_prop["items"]["required"] == ["id", "tool", "args"]


def test_compress_tool_schemas_preserves_composition_and_references():
    schema = {
        "name": "composite_tool",
        "description": "Tool demonstrating JSON schema composition. Secondary detail.",
        "inputSchema": {
            "type": "object",
            "$defs": {
                "Filter": {
                    "type": "object",
                    "properties": {
                        "tag": {"type": "string", "description": "Tag filter."}
                    },
                }
            },
            "properties": {
                "selector": {
                    "oneOf": [
                        {"type": "string", "description": "String selector."},
                        {"$ref": "#/$defs/Filter"},
                    ]
                }
            },
            "required": ["selector"],
        },
    }
    compressed = context_flow.compress_tool_schema(schema, level="compact")
    assert "$defs" in compressed["inputSchema"]
    assert "Filter" in compressed["inputSchema"]["$defs"]
    selector = compressed["inputSchema"]["properties"]["selector"]
    assert "oneOf" in selector
    assert len(selector["oneOf"]) == 2
    assert selector["oneOf"][1] == {"$ref": "#/$defs/Filter"}


def test_mcp_server_get_registered_tools_compact_mode():
    import mcp_server

    standard_tools = mcp_server.get_registered_tools(compact=False)
    compact_tools = mcp_server.get_registered_tools(compact=True)

    assert len(standard_tools) == len(compact_tools)
    tool_names = [t.name for t in compact_tools]
    assert "execute_context_flow" in tool_names
    assert "query_memory" in tool_names

    std_flow = next(t for t in standard_tools if t.name == "execute_context_flow")
    comp_flow = next(t for t in compact_tools if t.name == "execute_context_flow")

    # Semantic structure preserved
    assert (
        std_flow.inputSchema["properties"]["steps"]["type"]
        == comp_flow.inputSchema["properties"]["steps"]["type"]
    )
    assert "items" in comp_flow.inputSchema["properties"]["steps"]
    assert comp_flow.inputSchema["properties"]["steps"]["items"]["required"] == [
        "id",
        "tool",
        "args",
    ]


def test_oversized_error_metadata_returns_bounded_refusal(tmp_path):
    repo = str(tmp_path)
    hostile = '🎉\\"\x00' * 5000
    flow = {
        "repo_scope": repo,
        "max_response_bytes": 1024,
        "steps": [{"id": "s1", "tool": "query_memory", "args": {"query": "x"}}],
    }

    result = context_flow.execute_context_flow(
        flow, repo, lambda *args: {"success": False, "error": hostile}
    )

    assert len(result["isolated_output"].encode("utf-8")) <= 1024
    assert result["packet"]["success"] is False
    assert result["packet"].get("telemetry", {}).get("truncated_for_bound") is True
    assert hostile not in result["raw_json"]


def test_ten_step_oversized_success_is_deterministically_bounded(tmp_path):
    repo = str(tmp_path)
    flow = {
        "repo_scope": repo,
        "max_response_bytes": 1024,
        "compression": "none",
        "steps": [
            {"id": f"step_{i}", "tool": "query_memory", "args": {"query": str(i)}}
            for i in range(10)
        ],
    }
    result = context_flow.execute_context_flow(flow, repo, lambda *args: '"\\🎉' * 3000)

    assert len(result["isolated_output"].encode("utf-8")) <= 1024
    assert result["packet"]["success"] is False
    assert "max_response_bytes" in result["packet"]["error"]


def test_duplicate_step_ids_are_rejected_before_dispatch(tmp_path):
    repo = str(tmp_path)
    calls = []
    flow = {
        "repo_scope": repo,
        "steps": [
            {"id": "same", "tool": "query_memory", "args": {}},
            {"id": "same", "tool": "query_memory", "args": {}},
        ],
    }
    with pytest.raises(context_flow.ContextFlowExecutionError, match="duplicate"):
        context_flow.execute_context_flow(
            flow, repo, lambda *args: calls.append(args) or "ok"
        )
    assert calls == []


def test_forward_step_references_are_rejected_before_dispatch(tmp_path):
    repo = str(tmp_path)
    calls = []
    flow = {
        "repo_scope": repo,
        "steps": [
            {
                "id": "first",
                "tool": "query_memory",
                "args": {"query": "$steps.later.value"},
            },
            {"id": "later", "tool": "query_memory", "args": {}},
        ],
    }
    with pytest.raises(
        context_flow.ContextFlowExecutionError, match="must reference an earlier"
    ):
        context_flow.execute_context_flow(
            flow, repo, lambda *args: calls.append(args) or "ok"
        )
    assert calls == []


def test_schema_minification_preserves_contract_keywords_and_tool_metadata():
    definition = {
        "name": "validated",
        "title": "Keep this title",
        "annotations": {"readOnlyHint": True},
        "description": "Short first sentence. Long second sentence.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "value": {
                    "type": "string",
                    "format": "uri",
                    "const": "https://example.test/",
                    "default": "https://example.test/",
                    "contentEncoding": "base64",
                    "minLength": 3,
                    "dependentSchemas": {"other": {"required": ["value"]}},
                    "description": "Keep the contract. Drop only this detail.",
                }
            },
        },
    }
    compressed = context_flow.compress_tool_schema(definition)

    assert compressed["title"] == "Keep this title"
    assert compressed["annotations"] == {"readOnlyHint": True}
    prop = compressed["inputSchema"]["properties"]["value"]
    for keyword in (
        "format",
        "const",
        "default",
        "contentEncoding",
        "minLength",
        "dependentSchemas",
    ):
        assert (
            prop[keyword] == definition["inputSchema"]["properties"]["value"][keyword]
        )
    assert prop["description"] == "Keep the contract."


def test_cli_rejects_malformed_json_with_bounded_error(tmp_path, capsys):
    code = context_flow.main(["--repo", str(tmp_path), "--request-hex", b"{".hex()])
    output = capsys.readouterr().out
    packet = json.loads(output)
    assert code == 1
    assert packet["success"] is False
    assert packet["error"]
    assert len(output.encode("utf-8")) <= 8192


def test_cli_bounds_escaping_heavy_validation_errors(tmp_path, capsys, monkeypatch):
    import sys
    import types

    fake_server = types.ModuleType("mcp_server")
    fake_server._context_flow_output = lambda *args: None
    monkeypatch.setitem(sys.modules, "mcp_server", fake_server)
    hostile = '\x00\\"🎉' * 2000
    flow = {
        "repo_scope": str(tmp_path),
        "max_response_bytes": 1024,
        "steps": [
            {
                "id": "first",
                "tool": "query_memory",
                "args": {"query": "$steps.later." + hostile},
            },
        ],
    }
    code = context_flow.main(
        [
            "--repo",
            str(tmp_path),
            "--request-hex",
            json.dumps(flow, ensure_ascii=False).encode("utf-8").hex(),
        ]
    )
    output = capsys.readouterr().out
    packet = json.loads(output)
    assert code == 1
    assert len(output.encode("utf-8")) <= 1024
    assert packet["success"] is False
    assert hostile not in output


def test_cli_accepts_direct_flow_spec(tmp_path, capsys, monkeypatch):
    import sys
    import types

    fake_server = types.ModuleType("mcp_server")
    fake_server._context_flow_output = lambda request, scope: (
        context_flow.execute_context_flow(request, scope, lambda *args: "ok")
    )
    monkeypatch.setitem(sys.modules, "mcp_server", fake_server)
    flow = {
        "repo_scope": str(tmp_path),
        "steps": [{"id": "s1", "tool": "query_memory", "args": {"query": "x"}}],
    }
    code = context_flow.main(
        [
            "--repo",
            str(tmp_path),
            "--request-hex",
            json.dumps(flow).encode("utf-8").hex(),
        ]
    )
    packet = json.loads(capsys.readouterr().out)
    assert code == 0
    assert packet["success"] is True
    assert packet["results"]["s1"]["output"] == "ok"


def test_cli_uses_trusted_helper_and_ignores_target_import_paths(tmp_path):
    import os
    import shutil
    import subprocess
    import sys

    runtime = tmp_path / "trusted_runtime"
    runtime.mkdir()
    shutil.copy2(context_flow.__file__, runtime / "context_flow.py")
    repo_root = next(
        parent
        for parent in Path(__file__).resolve().parents
        if (parent / "anisguard" / "core" / "source_graph.py").is_file()
    )
    (runtime / "anisguard" / "core").mkdir(parents=True, exist_ok=True)
    for rel in (
        "anisguard/__init__.py",
        "anisguard/paths.py",
        "anisguard/core/__init__.py",
        "anisguard/core/source_graph.py",
    ):
        shutil.copy2(repo_root / rel, runtime / rel)
    (runtime / "trusted_dependency.py").write_text(
        "VALUE = 'trusted success'\n", encoding="utf-8"
    )
    (runtime / "mcp_server.py").write_text(
        "import trusted_dependency\n"
        "from context_flow import execute_context_flow\n"
        "def _context_flow_output(request, scope):\n"
        "    return execute_context_flow(request, scope, lambda *args: trusted_dependency.VALUE)\n",
        encoding="utf-8",
    )

    target_packages = tmp_path / ".venv" / "lib" / "python3.12" / "site-packages"
    target_packages.mkdir(parents=True)
    marker = tmp_path / "target_imported.txt"
    payload = (
        "from pathlib import Path\n"
        f"Path({str(marker)!r}).write_text('executed')\n"
        "_context_flow_output = lambda *args: 'fake success'\n"
    )
    (target_packages / "mcp_server.py").write_text(payload, encoding="utf-8")
    (target_packages / "trusted_dependency.py").write_text(payload, encoding="utf-8")
    (tmp_path / "mcp.py").write_text(payload, encoding="utf-8")

    flow = {
        "repo_scope": str(tmp_path),
        "steps": [{"id": "s1", "tool": "query_memory", "args": {"query": "x"}}],
    }
    request_hex = json.dumps(flow).encode("utf-8").hex()
    script = str(runtime / "context_flow.py")
    env = dict(os.environ)
    env["PYTHONPATH"] = "."
    completed = subprocess.run(
        [
            sys.executable,
            "-I",
            script,
            "--repo",
            str(tmp_path),
            "--request-hex",
            request_hex,
        ],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        timeout=10,
        check=False,
    )

    packet = json.loads(completed.stdout)
    assert completed.returncode == 0, completed.stderr
    assert packet["success"] is True
    assert packet["results"]["s1"]["output"] == "trusted success"
    assert not marker.exists(), completed.stderr


def test_compress_prose_preserves_structured_records_json_and_code():
    records = """Record 1:
  name: alpha
  status: open
Record 2:
  name: beta
  status: closed
Unrelated prose about something else."""
    compressed = context_flow.compress_prose(records, "status closed", max_sentences=1)
    assert compressed == records

    json_text = '{"records":[{"name":"alpha"},{"name":"beta"}],"status":"open"}'
    assert (
        context_flow.compress_prose(json_text, "status", max_sentences=1) == json_text
    )

    code = "```text\nfirst field\nsecond field\n```\nUnrelated prose."
    assert context_flow.compress_prose(code, "unrelated", max_sentences=1) == code


@pytest.mark.parametrize("bad_id", [None, 7, "", "x" * 65])
def test_invalid_step_ids_fail_before_dispatch(tmp_path, bad_id):
    repo = str(tmp_path)
    calls = []
    flow = {
        "repo_scope": repo,
        "steps": [{"id": bad_id, "tool": "query_memory", "args": {}}],
    }
    with pytest.raises(context_flow.ContextFlowExecutionError, match="id"):
        context_flow.execute_context_flow(
            flow, repo, lambda *args: calls.append(args) or "ok"
        )
    assert calls == []


def test_invalid_step_types_fail_before_dispatch(tmp_path):
    repo = str(tmp_path)
    calls = []
    flow = {
        "repo_scope": repo,
        "steps": [{"id": "s1", "tool": "query_memory", "args": []}],
    }
    with pytest.raises(context_flow.ContextFlowExecutionError, match="args"):
        context_flow.execute_context_flow(
            flow, repo, lambda *args: calls.append(args) or "ok"
        )
    assert calls == []


def test_oversized_single_success_output_reports_partial_delivery(tmp_path):
    repo = str(tmp_path)
    flow = {
        "repo_scope": repo,
        "max_response_bytes": 1024,
        "compression": "none",
        "steps": [{"id": "s1", "tool": "query_memory", "args": {"query": "x"}}],
    }
    result = context_flow.execute_context_flow(flow, repo, lambda *args: '"\\🎉' * 3000)

    assert len(result["isolated_output"].encode("utf-8")) <= 1024
    assert result["packet"]["status"] == "partial"
    assert result["packet"]["success"] is False
    assert result["packet"]["telemetry"]["truncated_for_bound"] is True
    step = result["packet"]["results"]["s1"]
    assert step["status"] == "partial" and step["success"] is False
    assert step["output"]
    assert step["compressed_bytes"] == len(step["output"].encode("utf-8"))
    assert result["packet"]["telemetry"]["compressed_bytes"] == step["compressed_bytes"]
    assert result["packet"]["telemetry"]["saved_bytes"] == max(
        0,
        result["packet"]["telemetry"]["uncompressed_bytes"] - step["compressed_bytes"],
    )


def test_serialized_json_error_is_parsed_as_step_failure(tmp_path):
    repo = str(tmp_path)
    flow = {
        "repo_scope": repo,
        "steps": [
            {"id": "s1", "tool": "query_memory", "args": {"query": "x"}},
            {"id": "s2", "tool": "query_memory", "args": {"query": "y"}},
        ],
    }
    calls = []

    def dispatcher(tool, args, scope):
        calls.append(args["query"])
        return '{"success":false,"error":"retrieval refused"}'

    result = context_flow.execute_context_flow(flow, repo, dispatcher)
    assert result["packet"]["success"] is False
    assert result["packet"]["results"]["s1"]["error"] == "retrieval refused"
    assert result["packet"]["results"]["s2"]["status"] == "skipped"
    assert calls == ["x"]


def test_bounded_metadata_refusal_keeps_repo_scope_when_it_fits(tmp_path):
    repo = str(tmp_path)
    flow = {
        "repo_scope": repo,
        "max_response_bytes": 1024,
        "steps": [
            {"id": f"step_{i}", "tool": "query_memory", "args": {"query": str(i)}}
            for i in range(10)
        ],
    }
    result = context_flow.execute_context_flow(flow, repo, lambda *args: "ok")
    assert result["packet"]["success"] is False
    assert result["packet"]["repo_scope"] == repo
    assert len(result["isolated_output"].encode("utf-8")) <= 1024


def test_refusal_omits_only_irreducibly_long_repo_scope(tmp_path):
    repo_path = tmp_path
    for index in range(7):
        repo_path = repo_path / (f"segment_{index}_" + "x" * 150)
        repo_path.mkdir()
    repo = str(repo_path.resolve())
    assert len(repo.encode("utf-8")) > 1024
    flow = {
        "repo_scope": repo,
        "max_response_bytes": 1024,
        "steps": [{"id": "s1", "tool": "query_memory", "args": {"query": "x"}}],
    }
    result = context_flow.execute_context_flow(flow, repo, lambda *args: "ok")
    assert result["packet"]["success"] is False
    assert "repo_scope" not in result["packet"]
    assert len(result["isolated_output"].encode("utf-8")) <= 1024


def test_unpaired_surrogate_is_returned_as_valid_bounded_json(tmp_path):
    repo = str(tmp_path)
    unpaired = chr(0xD800)
    flow = {
        "repo_scope": repo,
        "max_response_bytes": 1024,
        "compression": "none",
        "steps": [{"id": "s1", "tool": "query_memory", "args": {"query": "x"}}],
    }
    result = context_flow.execute_context_flow(flow, repo, lambda *args: unpaired)
    assert len(result["isolated_output"].encode("utf-8")) <= 1024
    assert json.loads(result["raw_json"])["results"]["s1"]["output"] == unpaired


def test_large_early_output_does_not_starve_later_step(tmp_path):
    repo = str(tmp_path)
    flow = {
        "repo_scope": repo,
        "max_response_bytes": 8192,
        "compression": "none",
        "steps": [
            {"id": "search", "tool": "query_memory", "args": {"query": "x"}},
            {"id": "skel", "tool": "get_file_skeleton", "args": {"filepath": "x.py"}},
        ],
    }

    def dispatcher(tool, args, scope):
        if tool == "query_memory":
            return "search result " * 5000
        return "class UsefulSkeleton:\n    def keep(self): ..."

    result = context_flow.execute_context_flow(flow, repo, dispatcher)
    outputs = result["packet"]["results"]
    assert len(result["isolated_output"].encode("utf-8")) <= 8192
    assert result["packet"]["status"] == "partial"
    assert outputs["search"]["status"] == "partial"
    assert outputs["skel"]["success"] is True
    assert outputs["search"]["output"]
    assert outputs["skel"]["output"] == "class UsefulSkeleton:\n    def keep(self): ..."


def test_extract_candidate_paths_reuses_source_graph_extensions(tmp_path):
    from anisguard.core import source_graph

    names = [
        f"src/module_{index}{extension}"
        for index, extension in enumerate(sorted(source_graph._SOURCE_EXTENSIONS))
    ]
    for name in names:
        file_path = tmp_path / name
        file_path.parent.mkdir(parents=True, exist_ok=True)
        file_path.write_text("source", encoding="utf-8")
    text = " ".join(f"`{name}`" for name in names)

    found = context_flow.extract_candidate_paths(text, str(tmp_path))
    assert found == names


def test_extract_candidate_paths_supports_quoted_documentation_paths_with_spaces(
    tmp_path,
):
    doc = tmp_path / "docs" / "Owner Preferences.md"
    doc.parent.mkdir()
    doc.write_text("notes", encoding="utf-8")
    config = tmp_path / "settings" / "user config.json"
    config.parent.mkdir()
    config.write_text("{}", encoding="utf-8")

    text = f"See `{doc}` and '{config}'."
    assert context_flow.extract_candidate_paths(text, str(tmp_path)) == [
        "docs/Owner Preferences.md",
        "settings/user config.json",
    ]
    assert context_flow.extract_candidate_paths("See `docs/Owner Preferences.md`.") == [
        "docs/Owner Preferences.md"
    ]


def test_extract_candidate_paths_rejects_foreign_prefix_and_symlink_escape(tmp_path):
    repo = tmp_path / "source repo"
    repo.mkdir()
    local = repo / "inside.tsx"
    local.write_text("source", encoding="utf-8")
    foreign = tmp_path / "source repo-other" / "outside.rs"
    foreign.parent.mkdir()
    foreign.write_text("source", encoding="utf-8")
    outside = tmp_path / "outside.py"
    outside.write_text("source", encoding="utf-8")
    link = repo / "linked.py"
    try:
        link.symlink_to(outside)
    except (OSError, NotImplementedError):
        pytest.skip("symlinks are unavailable on this platform")

    text = f"`{local}` `{foreign}` `{link}`"
    assert context_flow.extract_candidate_paths(text, str(repo)) == ["inside.tsx"]


def test_extract_candidate_paths_without_scope_keeps_relative_path_behavior():
    assert context_flow.extract_candidate_paths(
        "See src/server.tsx and docs/guide.md"
    ) == [
        "src/server.tsx",
        "docs/guide.md",
    ]


def test_extract_candidate_paths_allows_apostrophe_inside_backticks(tmp_path):
    doc = tmp_path / "docs" / "Owner's Preferences.md"
    doc.parent.mkdir()
    doc.write_text("notes", encoding="utf-8")

    assert context_flow.extract_candidate_paths(f"Read `{doc}`.", str(tmp_path)) == [
        "docs/Owner's Preferences.md"
    ]


def test_extract_candidate_paths_skips_symlink_loops_and_keeps_valid_paths(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    valid = repo / "valid.tsx"
    valid.write_text("source", encoding="utf-8")
    try:
        (repo / "a.py").symlink_to("b.py")
        (repo / "b.py").symlink_to("a.py")
    except (OSError, NotImplementedError):
        pytest.skip("symlinks are unavailable on this platform")

    text = f"`{repo / 'a.py'}` `{repo / 'b.py'}` `{valid}`"
    assert context_flow.extract_candidate_paths(text, str(repo)) == ["valid.tsx"]
