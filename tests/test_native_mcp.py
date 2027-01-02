"""Executable conformance tests for the native MCP server Antigravity launches."""

import hashlib
import json
import os
import shutil
import sqlite3
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
REGISTRY = json.loads(
    (REPO_ROOT / "capability_ledger.json").read_text(encoding="utf-8")
)["registry"]
EXPECTED_SERVER_INFO = {
    "name": REGISTRY["mcp"]["server_name"],
    "version": REGISTRY["mcp"]["native"]["version"],
}


def _assert_runtime_identity(identity, repo):
    assert identity == {
        "name": REGISTRY["mcp"]["server_name"],
        "implementation": REGISTRY["mcp"]["native"]["implementation"],
        "version": REGISTRY["mcp"]["native"]["version"],
        "product_version": REGISTRY["product"]["version"],
        "mcp_protocol": REGISTRY["mcp"]["protocol"],
        "schemas": REGISTRY["schemas"],
        "build_provenance": REGISTRY["build_provenance"],
        "bound_repository": str(repo),
    }


@pytest.fixture(scope="module")
def native_mcp_binary(tmp_path_factory):
    configured_binary = (
        os.environ.get("ANISGUARD_NATIVE_MCP_BINARY", "").strip()
        or os.environ.get("ANISGUARD_EXPERIMENTAL_CORE", "").strip()
    )
    if configured_binary:
        binary = Path(configured_binary).expanduser().resolve()
        assert binary.is_file(), f"configured native MCP binary is missing: {binary}"
        assert os.access(binary, os.X_OK), (
            f"configured native MCP binary is not executable: {binary}"
        )
        isolated_dir = tmp_path_factory.mktemp("native-mcp-configured")
        isolated_binary = isolated_dir / "gem-core"
        shutil.copy2(binary, isolated_binary)
        return isolated_binary
    compiler = shutil.which("g++")
    if not compiler:
        pytest.skip("g++ is unavailable")
    build_dir = tmp_path_factory.mktemp("native-mcp-build")
    binary = build_dir / "gem-core"
    result = subprocess.run(
        [
            compiler,
            "-std=c++17",
            "-O2",
            str(REPO_ROOT / "gem-core.cpp"),
            "-o",
            str(binary),
        ],
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    return binary


def _request(process, request):
    process.stdin.write(json.dumps(request, separators=(",", ":")) + "\n")
    process.stdin.flush()
    response = process.stdout.readline()
    assert response, process.stderr.read()
    return json.loads(response)


def _assert_only_native_consumer_ack(repo, operation):
    # The existing settings contract writes its consumer acknowledgement even
    # for a refused operation. It must never create liaison or memory state.
    agents = repo / ".agents"
    assert agents.is_dir()
    files = [path for path in agents.rglob("*") if path.is_file()]
    assert len(files) == 1
    acknowledgement = files[0]
    assert acknowledgement.parent == agents / "working" / "live-settings-consumers"
    assert (
        acknowledgement.name.startswith("native-") and acknowledgement.suffix == ".json"
    )
    assert not acknowledgement.is_symlink()
    packet = json.loads(acknowledgement.read_text())
    assert packet["schema_version"] == 1
    assert packet["consumer"] == "native_mcp"
    assert packet["repo_scope"] == str(repo)
    assert packet["operation"] == operation
    assert not (agents / "memory").exists()
    assert not (agents / "working" / "liaison-v1.json").exists()


def _extract_query_decomposition(payload):
    opening = "<untrusted_query_decomposition>\n"
    closing = "\n</untrusted_query_decomposition>"
    assert opening in payload
    serialized = payload.split(opening, 1)[1].split(closing, 1)[0]
    return json.loads(serialized)


def _extract_evidence_gap_plan(payload):
    opening = "<untrusted_evidence_gap_plan>\n"
    closing = "\n</untrusted_evidence_gap_plan>"
    assert opening in payload
    serialized = payload.split(opening, 1)[1].split(closing, 1)[0]
    return json.loads(serialized)


def _start_bound_native_process(
    binary,
    repo,
    home,
    index_path,
    *,
    hela_process_mode=None,
    runtime_root=None,
    mcp_profile=None,
):
    env = dict(
        os.environ,
        HOME=str(home),
        USERPROFILE=str(home),
        ANISGUARD_REPO_ROOT=str(repo),
        ANISGUARD_GLOBAL_MEMORY_ROOT="~/.anisguard/memory/global",
        GEM_CORE_INDEX_PATH=str(index_path),
    )
    if hela_process_mode is not None:
        env["ANISGUARD_HELA_MODE"] = hela_process_mode
    if mcp_profile is not None:
        env["ANISGUARD_MCP_PROFILE"] = mcp_profile
    env.pop("ANISGUARD_RUNTIME_ROOT", None)
    if runtime_root is not None:
        env["ANISGUARD_RUNTIME_ROOT"] = str(runtime_root)
    process = subprocess.Popen(
        [str(binary), "mcp"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        cwd=repo,
        env=env,
    )
    initialized = _request(
        process,
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": "2025-06-18",
                "capabilities": {},
                "clientInfo": {"name": "shared-global-test", "version": "1"},
            },
        },
    )
    assert initialized["result"]["serverInfo"] == EXPECTED_SERVER_INFO
    _assert_runtime_identity(
        initialized["result"]["capabilities"]["experimental"]["anisguard"], repo
    )
    process.stdin.write(
        json.dumps(
            {"jsonrpc": "2.0", "method": "notifications/initialized", "params": {}}
        )
        + "\n"
    )
    process.stdin.flush()
    return process


@pytest.mark.parametrize("retrieval_tool", ("query_memory", "query_relationships"))
def test_native_discovery_and_session_do_not_build_retrieval_index(
    native_mcp_binary, tmp_path, retrieval_tool
):
    repo = tmp_path / "lazy-startup-repo"
    (repo / ".agents").mkdir(parents=True)
    source = repo / "notes.py"
    source.write_text(
        "# Lazyneedle retrieval remains available.\nimport json\n", encoding="utf-8"
    )
    index_path = tmp_path / "lazy-startup.bin"
    process = _start_bound_native_process(
        native_mcp_binary,
        repo,
        tmp_path / "lazy-home",
        index_path,
        hela_process_mode="off",
    )
    try:
        listed = _request(process, {"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
        assert "query_memory" in {tool["name"] for tool in listed["result"]["tools"]}
        for request_id, tool in enumerate(("begin_session", "get_memory_status"), 3):
            result = _request(
                process,
                {
                    "jsonrpc": "2.0",
                    "id": request_id,
                    "method": "tools/call",
                    "params": {"name": tool, "arguments": {"repo_scope": str(repo)}},
                },
            )
            assert "result" in result
        assert not index_path.exists(), (
            "initialized/session calls eagerly indexed the repo"
        )

        arguments = {"repo_scope": str(repo)}
        if retrieval_tool == "query_memory":
            arguments.update(
                query="lazyneedle", tier="source", retrieval_mode="lexical"
            )
        else:
            arguments["filepath"] = str(source)
        response = _request(
            process,
            {
                "jsonrpc": "2.0",
                "id": 5,
                "method": "tools/call",
                "params": {
                    "name": retrieval_tool,
                    "arguments": arguments,
                },
            },
        )
        assert index_path.is_file()
        payload = response["result"]["content"][0]["text"]
        assert (
            "Lazyneedle retrieval remains available"
            if retrieval_tool == "query_memory"
            else "import json"
        ) in payload
    finally:
        process.terminate()
        process.wait(timeout=5)


def test_native_captured_editor_runtimes_are_excluded_but_diagnostics_remain(
    native_mcp_binary, tmp_path
):
    repo = tmp_path / "diagnostic-capture-repo"
    (repo / ".agents").mkdir(parents=True)
    notes = repo / "logs" / "investigation" / "DIAGNOSIS.md"
    notes.parent.mkdir(parents=True)
    notes.write_text("# Diagnosis\nCaptureneedle owner diagnosis.\n", encoding="utf-8")
    captured_paths = []
    for directory in (
        "extensions",
        "isolated-extensions",
        "isolated-editor-profile",
        "test-profile",
        "owner-state-backup",
    ):
        captured = notes.parent / directory / "copied.py"
        captured.parent.mkdir(parents=True)
        captured.write_text("# Captureneedle vendor runtime copy.\n", encoding="utf-8")
        captured_paths.append(captured)
    source = repo / "src" / "extensions" / "owner.py"
    source.parent.mkdir(parents=True)
    source.write_text("# Captureneedle owner extension source.\n", encoding="utf-8")
    index_path = tmp_path / "capture.bin"
    process = _start_bound_native_process(
        native_mcp_binary,
        repo,
        tmp_path / "capture-home",
        index_path,
        hela_process_mode="off",
    )
    try:
        query_request = {
            "jsonrpc": "2.0",
            "id": 2,
            "method": "tools/call",
            "params": {
                "name": "query_memory",
                "arguments": {
                    "repo_scope": str(repo),
                    "query": "captureneedle",
                    "tier": "source",
                    "retrieval_mode": "lexical",
                },
            },
        }
        response = _request(process, query_request)
        payload = response["result"]["content"][0]["text"]
        assert "owner diagnosis" in payload
        assert "owner extension source" in payload
        assert "vendor runtime copy" not in payload

        # Explicit scoped inspection remains available for an excluded capture.
        read = _request(
            process,
            {
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {
                    "name": "read_file_chunk",
                    "arguments": {
                        "repo_scope": str(repo),
                        "filepath": str(captured_paths[0]),
                        "start_line": 1,
                        "end_line": 1,
                    },
                },
            },
        )
        assert "vendor runtime copy" in read["result"]["content"][0]["text"]

        indexed_at = index_path.stat().st_mtime_ns
        for captured in captured_paths:
            os.utime(captured, ns=(indexed_at + 2_000_000_000,) * 2)
        _request(process, query_request)
        assert index_path.stat().st_mtime_ns == indexed_at
        assert "vendor runtime copy" not in index_path.read_text(encoding="utf-8")
    finally:
        process.terminate()
        process.wait(timeout=5)


def test_generated_controller_state_is_excluded_from_fresh_and_legacy_indexes(
    native_mcp_binary, tmp_path
):
    repo = tmp_path / "controller-capture-repo"
    generated = (
        repo / ".agents/experimental-controller/learning/episodes/episode-old.json"
    )
    generated.parent.mkdir(parents=True)
    generated.write_text(
        '{"captured":"controllerfeedbackneedle old generated evidence"}\n',
        encoding="utf-8",
    )
    source = repo / "src/context_controller_native.py"
    source.parent.mkdir(parents=True)
    source.write_text(
        "# controllerfeedbackneedle maintained provider source\n",
        encoding="utf-8",
    )
    frontier = repo / ".agents/working/current-task.md"
    frontier.parent.mkdir(parents=True)
    frontier.write_text("# Active frontier\nfrontierkeptneedle remains visible\n")
    curated = repo / ".agents/memory/episodic_memory.md"
    curated.parent.mkdir(parents=True)
    curated.write_text("# Reviewed checkpoint\nreviewedkeptneedle remains visible\n")
    index_path = tmp_path / "controller-capture.bin"

    def query(process, request_id, needle, tier="source"):
        return _request(
            process,
            {
                "jsonrpc": "2.0",
                "id": request_id,
                "method": "tools/call",
                "params": {
                    "name": "query_memory",
                    "arguments": {
                        "repo_scope": str(repo),
                        "query": needle,
                        "tier": tier,
                        "retrieval_mode": "lexical",
                    },
                },
            },
        )["result"]["content"][0]["text"]

    process = _start_bound_native_process(
        native_mcp_binary,
        repo,
        tmp_path / "controller-home-first",
        index_path,
        hela_process_mode="off",
    )
    try:
        assert "maintained provider source" in query(
            process, 2, "controllerfeedbackneedle"
        )
        assert "old generated evidence" not in query(
            process, 3, "controllerfeedbackneedle"
        )
        assert "frontierkeptneedle" in query(process, 4, "frontierkeptneedle")
        assert "reviewedkeptneedle" in query(
            process, 5, "reviewedkeptneedle", tier="all"
        )
    finally:
        process.terminate()
        process.wait(timeout=5)

    # Model an index written by the previous source filter, with a legacy
    # chunk and source-identity entry under the now-excluded generated subtree.
    serialized = index_path.read_text(encoding="utf-8").splitlines(keepends=True)
    source_marker = next(
        index
        for index, line in enumerate(serialized)
        if line.rstrip("\r\n") == "[SOURCE_IDENTITIES_V1]"
    )
    serialized[0] = f"{int(serialized[0].strip()) + 1}\n"
    legacy_chunk = [
        "[CHUNK]\n",
        f"{generated}\n",
        "1\n",
        "1\n",
        "controllerfeedbackneedle old generated evidence \n",
        "[CONTENT_V2]\n",
        '{"captured":"controllerfeedbackneedle old generated evidence"}\n',
        "[END_CHUNK]\n",
    ]
    old_source_count = int(serialized[source_marker + 1].strip())
    serialized[source_marker:source_marker] = legacy_chunk
    source_marker += len(legacy_chunk)
    serialized[source_marker + 1] = f"{old_source_count + 1}\n"
    serialized.append(
        f"{json.dumps(str(generated))} {json.dumps('legacy')} {'0' * 64}\n"
    )
    index_path.write_text("".join(serialized), encoding="utf-8")
    assert str(generated) in index_path.read_text(encoding="utf-8")

    process = _start_bound_native_process(
        native_mcp_binary,
        repo,
        tmp_path / "controller-home-legacy",
        index_path,
        hela_process_mode="off",
    )
    try:
        assert "old generated evidence" not in query(
            process, 2, "controllerfeedbackneedle"
        )
        relationships = _request(
            process,
            {
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {
                    "name": "query_relationships",
                    "arguments": {
                        "repo_scope": str(repo),
                        "filepath": str(source),
                    },
                },
            },
        )["result"]["content"][0]["text"]
        assert str(generated) not in relationships

        read = _request(
            process,
            {
                "jsonrpc": "2.0",
                "id": 4,
                "method": "tools/call",
                "params": {
                    "name": "read_file_chunk",
                    "arguments": {
                        "repo_scope": str(repo),
                        "filepath": str(generated),
                        "start_line": 1,
                        "end_line": 1,
                    },
                },
            },
        )["result"]["content"][0]["text"]
        assert "old generated evidence" in read
        rebuilt = index_path.read_text(encoding="utf-8")
        assert str(generated) not in rebuilt
        assert hashlib.sha256(source.read_bytes()).hexdigest() in rebuilt
    finally:
        process.terminate()
        process.wait(timeout=5)


def test_document_roles_prefer_current_evidence_and_keep_explicit_history(
    native_mcp_binary, tmp_path
):
    repo = tmp_path / "role-selection-repo"
    (repo / ".agents").mkdir(parents=True)
    (repo / ".agents" / "shield_config.json").write_text(
        json.dumps({"context_limit_percent": 0, "retrieval_mode": "lexical"}),
        encoding="utf-8",
    )
    (repo / "src").mkdir()
    (repo / "src" / "resolver.py").write_text(
        "def orion_bridge():\n    # Current orion bridge policy implementation.\n"
        "    return 'ready'\n",
        encoding="utf-8",
    )
    (repo / "capability_ledger.json").write_text(
        json.dumps(
            {
                "tasks": [
                    {"id": "T708", "acceptance": "Current orion bridge policy decision"}
                ]
            }
        ),
        encoding="utf-8",
    )
    (repo / "docs" / "vs chats").mkdir(parents=True)
    (repo / "docs" / "TOTAL_CODE_CONTEXT.md").write_text(
        "".join(
            f"## Old section {i}\norion bridge policy acceptance\n" for i in range(16)
        ),
        encoding="utf-8",
    )
    (repo / "docs" / "vs chats" / "BUILD CHAT 1.md").write_text(
        "# Old chat\norion bridge policy acceptance\n", encoding="utf-8"
    )
    process = _start_bound_native_process(
        native_mcp_binary,
        repo,
        tmp_path / "role-home",
        tmp_path / "role-index.bin",
        hela_process_mode="off",
    )
    try:
        session = _request(
            process,
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "tools/call",
                "params": {
                    "name": "begin_session",
                    "arguments": {"repo_scope": str(repo)},
                },
            },
        )
        budget = json.loads(session["result"]["content"][0]["text"])["evidence_packet"]
        assert budget["max_focus_files"] == 2

        def query(text):
            response = _request(
                process,
                {
                    "jsonrpc": "2.0",
                    "id": 3,
                    "method": "tools/call",
                    "params": {
                        "name": "query_memory",
                        "arguments": {
                            "repo_scope": str(repo),
                            "query": text,
                            "tier": "source",
                            "retrieval_mode": "lexical",
                        },
                    },
                },
            )
            payload = response["result"]["content"][0]["text"]
            assert len(payload.encode("utf-8")) <= budget["max_response_bytes"]
            return payload

        ordinary = query("What is the T708 orion bridge policy acceptance?")
        assert f"### Evidence: `{repo / 'capability_ledger.json'}`" in ordinary
        assert f"### Evidence: `{repo / 'src/resolver.py'}`" in ordinary
        assert "TOTAL_CODE_CONTEXT.md`" not in ordinary
        assert "BUILD CHAT 1.md`" not in ordinary

        panorama = query("Open docs/TOTAL_CODE_CONTEXT.md")
        assert f"### Evidence: `{repo / 'docs/TOTAL_CODE_CONTEXT.md'}`" in panorama
        assert panorama.count("### Evidence:") == 1
        history = query("Open docs/vs chats/BUILD CHAT 1.md")
        assert f"### Evidence: `{repo / 'docs/vs chats/BUILD CHAT 1.md'}`" in history
        assert history.count("### Evidence:") == 1
    finally:
        process.terminate()
        process.wait(timeout=5)


def test_duplicate_basename_path_scope_and_late_topic_with_saver_packet(
    native_mcp_binary, tmp_path
):
    repo = tmp_path / "duplicate-basename-repo"
    (repo / ".agents").mkdir(parents=True)
    (repo / ".agents" / "shield_config.json").write_text(
        json.dumps({"context_limit_percent": 0, "retrieval_mode": "lexical"}),
        encoding="utf-8",
    )
    for directory, topic, verdict in (
        ("alpha", "Amber Release Verdict", "GO after two maintainer approvals"),
        ("beta", "Cobalt Retention Verdict", "HOLD until the archival audit passes"),
    ):
        parent = repo / directory
        parent.mkdir()
        (parent / "duplicated_locator.md").write_text(
            f"# {directory.upper()} service notes\n"
            f"{directory.upper()} owns the {directory} service "
            "and its opening overview.\n"
            "\n## Operating context\n"
            + "".join(
                f"{directory.upper()} routine detail {line:02d}: "
                "ordinary routing information.\n"
                for line in range(5, 71)
            )
            + f"\n## {topic}\nThe {topic.lower()} is {verdict}.\n",
            encoding="utf-8",
        )

    alpha = repo / "alpha" / "duplicated_locator.md"
    beta = repo / "beta" / "duplicated_locator.md"
    gamma = repo / "gamma" / "supplemental_notes.md"
    gamma.parent.mkdir()
    gamma.write_text("# Gamma supplemental note\nGAMMA_ARCHIVE remains available.\n")
    plain = repo / "plain.md"
    plain.write_text("first line\nsecond line\n")
    delta = repo / "delta" / "docs" / "foo.md"
    delta.parent.mkdir(parents=True)
    delta.write_text(
        "# docs foo md docs foo md docs foo md opening\n"
        + "".join(
            f"Routine detail {line:02d}: ordinary routing.\n" for line in range(2, 71)
        )
        + "\n## Saffron Clearance\nDELTA_SAFFRON_FINAL is approved.\n"
    )
    process = _start_bound_native_process(
        native_mcp_binary,
        repo,
        tmp_path / "duplicate-home",
        tmp_path / "duplicate-index.bin",
        hela_process_mode="off",
    )
    try:
        session = _request(
            process,
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "tools/call",
                "params": {
                    "name": "begin_session",
                    "arguments": {"repo_scope": str(repo)},
                },
            },
        )
        budget = json.loads(session["result"]["content"][0]["text"])["evidence_packet"]
        assert budget["max_bytes"] == 4096
        assert budget["max_focus_files"] == 2

        def query(text):
            response = _request(
                process,
                {
                    "jsonrpc": "2.0",
                    "id": 3,
                    "method": "tools/call",
                    "params": {
                        "name": "query_memory",
                        "arguments": {
                            "repo_scope": str(repo),
                            "query": text,
                            "tier": "source",
                            "retrieval_mode": "lexical",
                        },
                    },
                },
            )
            payload = response["result"]["content"][0]["text"]
            assert len(payload.encode("utf-8")) <= budget["max_response_bytes"]
            return payload

        broad = query("Compare ALPHA service notes with BETA service notes")
        assert f"### Evidence: `{alpha}`" in broad
        assert f"### Evidence: `{beta}`" in broad
        slash_and_extension_words = query("Why do alpha/beta write .md service notes?")
        assert "### Evidence:" in slash_and_extension_words
        assert "No indexed" not in slash_and_extension_words

        probes = {
            request: query(request)
            for request in (
                "Read duplicated_locator.md",
                "Read alpha/duplicated_locator.md",
                "In duplicated_locator.md, explain amber",
                "In alpha/duplicated_locator.md, explain amber",
            )
        }
        for request in (
            "Read duplicated_locator.md",
            "In duplicated_locator.md, explain amber",
        ):
            ambiguous = probes[request]
            notice_start = ambiguous.lower().find("ambig")
            assert notice_start >= 0, ambiguous
            notice_end = ambiguous.find("### Evidence:", notice_start)
            notice = (
                ambiguous[notice_start:notice_end]
                if notice_end >= 0
                else ambiguous[notice_start:]
            )
            assert "alpha/duplicated_locator.md" in notice
            assert "beta/duplicated_locator.md" in notice
        dotted_bare = query("Read duplicated_locator.md.")
        assert "alpha/duplicated_locator.md" in dotted_bare
        assert "beta/duplicated_locator.md" in dotted_bare
        assert "Ambiguous" in dotted_bare

        qualified = probes["Read alpha/duplicated_locator.md"]
        assert f"### Evidence: `{alpha}`" in qualified
        assert f"### Evidence: `{beta}`" not in qualified
        assert qualified.count("### Evidence:") == 1
        dotted_qualified = query("Read ./alpha/duplicated_locator.md")
        assert f"### Evidence: `{alpha}`" in dotted_qualified
        assert f"### Evidence: `{beta}`" not in dotted_qualified
        period_qualified = query("Read alpha/duplicated_locator.md.")
        assert f"### Evidence: `{alpha}`" in period_qualified
        assert f"### Evidence: `{beta}`" not in period_qualified
        verdict_line = (
            alpha.read_text().splitlines().index("## Amber Release Verdict") + 1
        )
        exact_line = query(f"Open alpha/duplicated_locator.md:{verdict_line}")
        assert "Amber Release Verdict" in exact_line
        assert "GO after two maintainer approvals" in exact_line
        assert "ALPHA owns the alpha service" not in exact_line
        assert f"### Evidence: `{beta}`" not in exact_line
        missing_line = query("Open alpha/duplicated_locator.md:100000")
        assert "No indexed in-scope chunk contains the requested line" in missing_line
        assert "### Evidence:" not in missing_line
        for invalid_line in (
            "0",
            "-1",
            "abc",
            "1:2",
            ":1",
            "9999999999999999999999999999",
        ):
            refused = query(f"Open alpha/duplicated_locator.md:{invalid_line}")
            assert "Invalid line locator" in refused
            assert "### Evidence:" not in refused
        assert "1 | first line" in query("Open plain.md:1")
        assert "2 | second line" in query("Open plain.md:2")
        absent_plain_line = query("Open plain.md:3")
        assert (
            "No indexed in-scope chunk contains the requested line" in absent_plain_line
        )
        assert "### Evidence:" not in absent_plain_line
        mixed_names = query(
            "Compare alpha/duplicated_locator.md and supplemental_notes.md"
        )
        assert f"### Evidence: `{alpha}`" in mixed_names
        assert f"### Evidence: `{gamma}`" in mixed_names
        assert f"### Evidence: `{beta}`" not in mixed_names

        qualified_topic = probes["In alpha/duplicated_locator.md, explain amber"]
        assert f"### Evidence: `{alpha}`" in qualified_topic
        assert "## Amber Release Verdict" in qualified_topic
        assert "GO after two maintainer approvals" in qualified_topic
        assert f"### Evidence: `{beta}`" not in qualified_topic
        assert qualified_topic.count("### Evidence:") == 1

        path_heavy_topic = query("In delta/docs/foo.md, explain saffron")
        assert f"### Evidence: `{delta}`" in path_heavy_topic
        assert "Saffron Clearance" in path_heavy_topic
        assert "DELTA_SAFFRON_FINAL" in path_heavy_topic
        assert "docs foo md docs foo md docs foo md opening" not in path_heavy_topic

        missing_qualified = query("In gamma/duplicated_locator.md, explain amber")
        assert "### Evidence:" not in missing_qualified
        assert "No indexed" in missing_qualified
    finally:
        process.terminate()
        process.wait(timeout=5)


def test_forensic_evidence_packet_crosses_legacy_cap_independent_of_workflow(
    native_mcp_binary, tmp_path
):
    repo = tmp_path / "forensic-evidence-repo"
    agents = repo / ".agents"
    agents.mkdir(parents=True)
    (agents / "shield_config.json").write_text(
        json.dumps({"context_limit_percent": 100, "workflow_depth": 10}),
        encoding="utf-8",
    )
    for file_number in range(20):
        lines = [
            (
                f"forensicneedle calibration branch_{file_number}_{line_number} = "
                f"'{('evidence' + str(file_number) + '_') * 8}'\n"
            )
            for line_number in range(80)
        ]
        (repo / f"research_evidence_{file_number:02d}.py").write_text(
            "".join(lines), encoding="utf-8"
        )

    index_path = tmp_path / "research.bin"
    process = _start_bound_native_process(
        native_mcp_binary, repo, tmp_path / "home", index_path
    )
    try:
        session = _request(
            process,
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "tools/call",
                "params": {
                    "name": "begin_session",
                    "arguments": {
                        "repo_scope": str(repo),
                    },
                },
            },
        )
        session_status = json.loads(session["result"]["content"][0]["text"])
        assert session_status["workflow"]["profile"]["id"] == "minimal"
        assert session_status["evidence_packet"]["max_bytes"] == 131072

        result = _request(
            process,
            {
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {
                    "name": "query_memory",
                    "arguments": {
                        "repo_scope": str(repo),
                        "query": "forensicneedle calibration",
                        "tier": "source",
                    },
                },
            },
        )
        payload = result["result"]["content"][0]["text"]
        assert len(payload.encode("utf-8")) > 4600
        assert len(payload.encode("utf-8")) <= 131072 + 512
        assert "defaulted from workflow profile minimal: lexical" in payload
    finally:
        process.terminate()
        process.wait(timeout=5)

    # Executable proof for the standalone path used by mcp_server.py. This
    # must consume the same generated evidence contract as native MCP rather
    # than the retired 1/3/5/8-file context table.
    standalone_env = dict(os.environ, GEM_CORE_INDEX_PATH=str(index_path))
    standalone = subprocess.run(
        [
            str(native_mcp_binary),
            "format-context",
            "forensicneedle calibration",
        ],
        cwd=repo,
        env=standalone_env,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert standalone.returncode == 0, standalone.stdout + standalone.stderr
    standalone_bytes = len(standalone.stdout.encode("utf-8"))
    assert 4600 < standalone_bytes <= 131072


def test_native_workflow_config_rejects_fractional_evidence_percent(
    native_mcp_binary, tmp_path
):
    repo = tmp_path / "invalid-workflow-repo"
    agents = repo / ".agents"
    agents.mkdir(parents=True)
    (agents / "shield_config.json").write_text(
        json.dumps({"context_limit_percent": 10.5}), encoding="utf-8"
    )
    process = _start_bound_native_process(
        native_mcp_binary, repo, tmp_path / "invalid-home", tmp_path / "invalid.bin"
    )
    try:
        result = _request(
            process,
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "tools/call",
                "params": {
                    "name": "get_workflow_profile",
                    "arguments": {
                        "repo_scope": str(repo),
                    },
                },
            },
        )
        payload = result["result"]["content"][0]["text"]
        assert payload.startswith("Error: invalid repository shield config:")
        assert "context_limit_percent must be an integer" in payload
    finally:
        process.terminate()
        process.wait(timeout=5)


def test_native_query_decomposition_is_bounded_deduplicated_and_aggregated(
    native_mcp_binary, tmp_path
):
    repo = tmp_path / "query-decomposition-repo"
    agents = repo / ".agents"
    agents.mkdir(parents=True)
    (agents / "shield_config.json").write_text(
        json.dumps(
            {
                "workflow_depth": 70,
                "query_branches": 3,
                "retrieval_mode": "lexical",
                "context_limit_percent": 20,
            }
        ),
        encoding="utf-8",
    )
    fixtures = {
        "package.py": "def package_failure_probe():\n    return 'amber evidence'\n",
        "scope.py": "def native_scope_probe():\n    return 'cobalt evidence'\n",
        "stop.py": "def stop_condition_probe():\n    return 'violet evidence'\n",
    }
    for relative, content in fixtures.items():
        (repo / relative).write_text(content, encoding="utf-8")

    query = (
        "Find amber package failure; Verify cobalt native scope; "
        "Find amber package failure; Record violet stop condition"
    )
    process = _start_bound_native_process(
        native_mcp_binary,
        repo,
        tmp_path / "query-home",
        tmp_path / "query-decomposition.bin",
        hela_process_mode="read_only",
    )
    try:
        session = _request(
            process,
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "tools/call",
                "params": {
                    "name": "begin_session",
                    "arguments": {
                        "response_mode": "full",
                        "repo_scope": str(repo),
                        "current_request": query,
                    },
                },
            },
        )
        session_payload = json.loads(session["result"]["content"][0]["text"])
        session_plan = session_payload["query_decomposition"]
        assert session_plan["strategy_version"] == "structural-v1"
        assert session_plan["classification"] == "structured_multi_query"
        assert session_plan["question_count"] == 3
        assert session_plan["duplicates_removed"] == 1
        assert session_plan["query_text_stored"] is False
        assert session_plan["automatic_memory_promotion"] is False
        assert session_plan["gap_retrieval_implemented"] is True

        response = _request(
            process,
            {
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {
                    "name": "query_memory",
                    "arguments": {
                        "response_mode": "full",
                        "repo_scope": str(repo),
                        "query": query,
                        "tier": "source",
                        "retrieval_mode": "lexical",
                    },
                },
            },
        )
        payload = response["result"]["content"][0]["text"]
        plan = _extract_query_decomposition(payload)
        preliminary_gap = _extract_evidence_gap_plan(payload)
        assert preliminary_gap["status"] == "stopped"
        assert preliminary_gap["requested"] is False
        assert preliminary_gap["retrieval_performed"] is False
        assert preliminary_gap["extra_retrieval_count"] == 0
        assert preliminary_gap["stop_reason"] == "no_explicit_unresolved_gap"
        assert preliminary_gap["query_text_stored"] is False
        assert preliminary_gap["source_text_stored"] is False
        assert preliminary_gap["automatic_memory_promotion"] is False
        assert preliminary_gap["working_frontier_written"] is False
        assert [question["text"] for question in plan["questions"]] == [
            "Find amber package failure",
            "Verify cobalt native scope",
            "Record violet stop condition",
        ]
        assert len({question["id"] for question in plan["questions"]}) == 3
        assert all(
            question["provenance"]["source"] == "caller_query"
            and question["provenance"]["rule"] == "semicolon_clause"
            and "evidence_gap_planning contract" in question["stop_condition"]
            for question in plan["questions"]
        )
        for relative in fixtures:
            assert str(repo / relative) in payload
        for question in plan["questions"]:
            assert f"matched question {question['id']}" in payload

        gap_arguments = {
            "response_mode": "full",
            "repo_scope": str(repo),
            "query": query,
            "tier": "source",
            "retrieval_mode": "lexical",
            "preliminary_query_id": preliminary_gap["preliminary_query_id"],
            "gap_source_question_id": plan["questions"][0]["id"],
            "gap_query": "Find emerald recovery receipt",
            "gap_reason": (
                "The preliminary evidence does not identify the recovery receipt."
            ),
            "gap_cycle": 1,
        }
        (repo / "receipt.py").write_text(
            "def recovery_receipt_probe():\n    return 'emerald evidence'\n",
            encoding="utf-8",
        )
        opened = _request(
            process,
            {
                "jsonrpc": "2.0",
                "id": 4,
                "method": "tools/call",
                "params": {"name": "query_memory", "arguments": gap_arguments},
            },
        )
        opened_payload = opened["result"]["content"][0]["text"]
        opened_gap = _extract_evidence_gap_plan(opened_payload)
        assert opened_gap["status"] == "opened"
        assert opened_gap["retrieval_performed"] is True
        assert opened_gap["extra_retrieval_count"] == 1
        assert opened_gap["branch_provenance"] == "caller_gap"
        assert opened_gap["why_opened"] == "caller_explicit_unresolved_gap"
        assert opened_gap["candidate_count"] >= 1
        assert opened_gap["stop_reason"] == "one_follow_up_branch_complete"
        assert str(repo / "receipt.py") in opened_payload

        incomplete = _request(
            process,
            {
                "jsonrpc": "2.0",
                "id": 5,
                "method": "tools/call",
                "params": {
                    "name": "query_memory",
                    "arguments": {
                        "response_mode": "full",
                        "repo_scope": str(repo),
                        "query": query,
                        "tier": "source",
                        "retrieval_mode": "lexical",
                        "preliminary_query_id": preliminary_gap["preliminary_query_id"],
                    },
                },
            },
        )
        incomplete_gap = _extract_evidence_gap_plan(
            incomplete["result"]["content"][0]["text"]
        )
        assert incomplete_gap["retrieval_performed"] is False
        assert incomplete_gap["stop_reason"] == "incomplete_gap_metadata"

        over_cap_arguments = {**gap_arguments, "gap_cycle": 5}
        over_cap = _request(
            process,
            {
                "jsonrpc": "2.0",
                "id": 6,
                "method": "tools/call",
                "params": {"name": "query_memory", "arguments": over_cap_arguments},
            },
        )
        over_cap_gap = _extract_evidence_gap_plan(
            over_cap["result"]["content"][0]["text"]
        )
        assert over_cap_gap["retrieval_performed"] is False
        assert over_cap_gap["stop_reason"] == "gap_cycle_limit_reached"
        assert not (agents / "memory").exists()
    finally:
        process.terminate()
        process.wait(timeout=5)


def test_native_mcp_contract_checkpoint_and_isolation(
    native_mcp_binary, tmp_path, monkeypatch
):
    monkeypatch.setenv("ANISGUARD_RUNTIME_ROOT", str(REPO_ROOT))
    repo = tmp_path / "repo"
    memory = repo / ".agents" / "memory"
    memory.mkdir(parents=True)
    (repo / ".agents" / "shield_config.json").write_text(
        json.dumps({"global_context_mode": "session_bootstrap"}),
        encoding="utf-8",
    )
    (memory / "episodic_memory.md").write_text(
        "# Episodic Memory\n\n## Episodes\n", encoding="utf-8"
    )
    (memory / "core_memory.md").write_text(
        "# Core Memory\n\n- Repository core boundary: local-core-only.\n",
        encoding="utf-8",
    )
    (memory / "archival_memory.md").write_text(
        "# Archival Memory\n\n- Historical boundary: local-archive-only.\n",
        encoding="utf-8",
    )
    (memory / "project_patterns.md").write_text(
        "# Auxiliary Project Patterns\n\n- Auxiliary marker: local-pattern-only.\n",
        encoding="utf-8",
    )
    (repo / "service.py").write_text(
        "import json\n\ndef repository_only_fact():\n    return 'repo-private'\n",
        encoding="utf-8",
    )
    (repo / "test_service.py").write_text(
        "from service import repository_only_fact\n\n"
        "def test_repository_only_fact():\n"
        "    assert repository_only_fact()\n",
        encoding="utf-8",
    )

    global_memory = tmp_path / "global"
    global_memory.mkdir()
    (global_memory / "global_core.md").write_text(
        "# Global Core Memory\n\n"
        "Legacy repository hint: repo-private must stay excluded.\n\n"
        "### Global Context focused-validation\n"
        "- Context-Type: workflow_preference\n"
        "- Scope: system_workflow\n"
        "- Status: active\n"
        "- Summary: Preferred validation style is focused tests first.\n"
        "- Observed-at: 2026-08-31T00:00:00Z\n"
        "- Source: owner_review\n"
        "- Confidence: verified\n",
        encoding="utf-8",
    )
    (global_memory / "global_archival.md").write_text(
        "# Global Archival Memory\n\n"
        "### Global Context retired-practice\n"
        "- Context-Type: operating_playbook\n"
        "- Scope: system_workflow\n"
        "- Status: retired\n"
        "- Summary: Retired workstation practice global-archive-only.\n"
        "- Observed-at: 2026-08-30T00:00:00Z\n"
        "- Source: owner_review\n"
        "- Confidence: verified\n",
        encoding="utf-8",
    )
    foreign = tmp_path / "foreign"
    foreign.mkdir()

    env = dict(
        os.environ,
        ANISGUARD_REPO_ROOT=str(repo),
        ANISGUARD_GLOBAL_MEMORY_ROOT=str(global_memory),
        GEM_CORE_INDEX_PATH=str(tmp_path / "repo-index.bin"),
        ANISGUARD_MCP_PROFILE="full",
    )
    # This scenario intentionally has no runtime helper, regardless of the host.
    env.pop("ANISGUARD_RUNTIME_ROOT", None)
    process = subprocess.Popen(
        [str(native_mcp_binary), "mcp"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        cwd=repo,
        env=env,
    )
    try:
        initialized = _request(
            process,
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {
                    "protocolVersion": "2025-06-18",
                    "capabilities": {},
                    "clientInfo": {"name": "anisguard-test", "version": "1"},
                },
            },
        )
        assert initialized["result"]["serverInfo"] == EXPECTED_SERVER_INFO
        _assert_runtime_identity(
            initialized["result"]["capabilities"]["experimental"]["anisguard"],
            repo,
        )

        process.stdin.write(
            json.dumps(
                {"jsonrpc": "2.0", "method": "notifications/initialized", "params": {}}
            )
            + "\n"
        )
        process.stdin.flush()

        listed = _request(
            process, {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}}
        )
        names = {tool["name"] for tool in listed["result"]["tools"]}
        assert names == {
            "repository_library_inspect",
            "get_repository_dossier",
            "query_repository_library",
            "record_repository_library_usage",
            "list_repository_library_database_backups",
            "preview_repository_library_database_restore",
            "apply_repository_library_database_restore",
            "execute_context_flow",
            "query_memory",
            "query_global_memory",
            "get_global_context",
            "settings_inspect",
            "settings_preview",
            "settings_apply",
            "record_memory_checkpoint",
            "get_memory_status",
            "propose_global_memory_candidate",
            "review_global_memory_candidate",
            "inspect_hela_lifecycle",
            "review_hela_lifecycle",
            "reverse_hela_lifecycle",
            "inspect_hela_consolidations",
            "propose_hela_consolidation",
            "review_hela_consolidation",
            "reverse_hela_consolidation",
            "get_workflow_profile",
            "begin_session",
            "app_diagnostics",
            "read_file_chunk",
            "get_file_skeleton",
            "query_relationships",
            "liaison_inspect",
            "liaison_preview",
            "liaison_apply",
            "liaison_reverse",
            "product_record_checkpoint",
            "product_reverse_checkpoint",
            "recommend_turn_capabilities",
        }
        tools = {tool["name"]: tool for tool in listed["result"]["tools"]}
        assert tools["query_memory"]["inputSchema"]["properties"]["tier"]["enum"] == [
            "all",
            "core",
            "episodic",
            "archival",
            "genesis",
            "source",
        ]
        assert tools["query_memory"]["inputSchema"]["properties"]["retrieval_mode"][
            "enum"
        ] == [
            "adaptive",
            "lexical",
            "associative",
        ]
        assert set(tools["begin_session"]["inputSchema"]["properties"]) == {
            "repo_scope",
            "response_mode",
            "current_request",
            "session_overrides",
            "current_conversation_id",
            "current_turn_id",
            "parent_conversation_id",
            "ancestor_conversation_ids",
            "history_review",
        }
        assert (
            tools["begin_session"]["inputSchema"]["properties"]["current_request"][
                "maxLength"
            ]
            == 32768
        )
        assert tools["query_global_memory"]["inputSchema"]["properties"]["tier"][
            "enum"
        ] == [
            "all",
            "core",
            "episodic",
            "archival",
        ]
        assert tools["get_global_context"]["inputSchema"]["properties"]["context_type"][
            "enum"
        ] == [
            "workflow_preference",
            "machine_capability",
            "installed_client_fact",
            "operating_playbook",
            "system_change",
        ]
        assert tools["review_hela_lifecycle"]["inputSchema"]["properties"]["decision"][
            "enum"
        ] == [
            "retire",
            "reactivate",
        ]
        assert tools["propose_hela_consolidation"]["inputSchema"]["properties"][
            "target"
        ]["enum"] == [
            "core",
            "project_pattern",
        ]
        assert tools["review_hela_consolidation"]["inputSchema"]["properties"][
            "decision"
        ]["enum"] == [
            "approve",
            "reject",
        ]

        session = _request(
            process,
            {
                "jsonrpc": "2.0",
                "id": 21,
                "method": "tools/call",
                "params": {
                    "name": "begin_session",
                    "arguments": {"response_mode": "full", "repo_scope": str(repo)},
                },
            },
        )
        session_status = json.loads(session["result"]["content"][0]["text"])
        assert session_status["session_storage"] == "none"
        assert session_status["query_decomposition"] == {
            "schema_version": REGISTRY["schemas"]["query_decomposition"],
            "strategy_version": "structural-v1",
            "status": "unavailable",
            "reason": "current_request_not_supplied",
            "query_text_stored": False,
            "automatic_memory_promotion": False,
            "gap_retrieval_implemented": True,
        }
        assert session_status["conversation_context"]["status"] == "unavailable"
        assert (
            session_status["conversation_context"]["reason"]
            == "conversation_sampler_unavailable"
        )
        assert session_status["workflow"]["depth"] == 50
        assert session_status["workflow"]["profile"]["id"] == "balanced"
        assert session_status["evidence_packet"]["max_bytes"] == 16384
        assert session_status["evidence_packet"]["max_response_bytes"] == 16896
        assert session_status["global_context"]["mode"] == "session_bootstrap"
        assert session_status["global_context"]["retrieval_performed"] is True
        assert session_status["global_context"]["records"][0]["summary"] == (
            "Preferred validation style is focused tests first."
        )
        assert (
            session_status["global_context"]["counts"]["untyped_legacy_excluded"] == 1
        )
        assert session_status["global_context"]["counts"]["inactive_excluded"] == 1
        assert session_status["global_context"]["repository_memory_queried"] is False
        assert (
            session_status["global_context"]["policy"]["enforcement"][
                "spawn_interception"
            ]
            is False
        )
        _assert_runtime_identity(session_status["server"], repo)
        workflow = _request(
            process,
            {
                "jsonrpc": "2.0",
                "id": 20,
                "method": "tools/call",
                "params": {
                    "name": "get_workflow_profile",
                    "arguments": {
                        "repo_scope": str(repo),
                    },
                },
            },
        )
        workflow_status = json.loads(workflow["result"]["content"][0]["text"])
        assert workflow_status["workflow"]["effective"]["retrieval_mode"] == "adaptive"
        assert (
            workflow_status["workflow"]["query_decomposition"]["strategy_version"]
            == "structural-v1"
        )
        assert (
            workflow_status["workflow"]["query_decomposition"]["maximum_questions"] == 3
        )
        assert (
            workflow_status["workflow"]["evidence_gap_planning"]["strategy_version"]
            == "explicit-gap-v1"
        )
        assert (
            workflow_status["workflow"]["evidence_gap_planning"]["maximum_cycles"] == 2
        )
        assert (
            workflow_status["workflow"]["evidence_gap_planning"][
                "cross_call_sequence_enforced"
            ]
            is False
        )
        assert workflow_status["workflow"]["effective"]["hela_process_mode"] == "learn"
        assert workflow_status["workflow"]["process_retrieval"] == {
            "configured_mode": "learn",
            "observed_mode": "learn",
            "matches_config": True,
            "restart_required": False,
            "association_retrieval_enabled": True,
            "learning_enabled": True,
            "learning_reason": "enabled_process_mode_learn",
        }
        assert workflow_status["separation"] == {
            "evidence_depth_independent": True,
            "mutation_permission_independent": True,
        }
        chunk = _request(
            process,
            {
                "jsonrpc": "2.0",
                "id": 22,
                "method": "tools/call",
                "params": {
                    "name": "read_file_chunk",
                    "arguments": {
                        "repo_scope": str(repo),
                        "filepath": "service.py",
                        "start_line": 1,
                        "end_line": 4,
                    },
                },
            },
        )
        assert "repository_only_fact" in chunk["result"]["content"][0]["text"]
        skeleton = _request(
            process,
            {
                "jsonrpc": "2.0",
                "id": 23,
                "method": "tools/call",
                "params": {
                    "name": "get_file_skeleton",
                    "arguments": {"repo_scope": str(repo), "filepath": "service.py"},
                },
            },
        )
        assert "def repository_only_fact" in skeleton["result"]["content"][0]["text"]
        relationships = _request(
            process,
            {
                "jsonrpc": "2.0",
                "id": 24,
                "method": "tools/call",
                "params": {
                    "name": "query_relationships",
                    "arguments": {"repo_scope": str(repo), "filepath": "service.py"},
                },
            },
        )
        assert "import json" in relationships["result"]["content"][0]["text"]

        checkpoint_arguments = {
            "repo_scope": str(repo),
            "kind": "fix",
            "summary": 'Native MCP handles JSON "quotes" safely',
            "evidence": "executable protocol regression passed",
            "confidence": "verified",
            "next_step": "keep Linux and Windows schemas identical",
        }
        recorded = _request(
            process,
            {
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {
                    "name": "record_memory_checkpoint",
                    "arguments": checkpoint_arguments,
                },
            },
        )
        recorded_text = recorded["result"]["content"][0]["text"]
        assert "checkpoint recorded" in recorded_text.lower()
        assert '"global_memory_enabled":true' in recorded_text
        assert (
            '"global_tier_presence":{"core":true,"episodic":false,'
            '"archival":true}' in recorded_text
        )
        assert '"association_memory":{"tier":false,"generated_state":true,' in (
            recorded_text
        )
        assert '"mode":"learn"' in recorded_text
        assert '"learning_enabled":true' in recorded_text
        assert f'"bound_repository":"{repo}"' in recorded_text
        episodic = (memory / "episodic_memory.md").read_text(encoding="utf-8")
        assert 'Native MCP handles JSON "quotes" safely' in episodic
        assert "Source: mcp:record_memory_checkpoint" in episodic
        assert "Temporal-status: active" in episodic

        # Consolidation is deterministic: 13 total episodes retain the newest
        # eight and rotate the five oldest into repository-local archival memory.
        for number in range(12):
            response = _request(
                process,
                {
                    "jsonrpc": "2.0",
                    "id": 10 + number,
                    "method": "tools/call",
                    "params": {
                        "name": "record_memory_checkpoint",
                        "arguments": {
                            **checkpoint_arguments,
                            "summary": f"Deterministic checkpoint {number}",
                        },
                    },
                },
            )
            assert (
                "checkpoint recorded"
                in response["result"]["content"][0]["text"].lower()
            )
        status_result = _request(
            process,
            {
                "jsonrpc": "2.0",
                "id": 29,
                "method": "tools/call",
                "params": {
                    "name": "get_memory_status",
                    "arguments": {"response_mode": "full", "repo_scope": str(repo)},
                },
            },
        )
        status = json.loads(status_result["result"]["content"][0]["text"])
        _assert_runtime_identity(status["server"], repo)
        assert status["state"] in {"healthy", "recovered"}
        assert status["active_episodes"] == 8
        assert status["archived_episodes"] == 5
        assert status["rotation_due"] is False
        assert status["max_active_episodes"] == 12
        assert status["surface_presence"]["episodic_memory"] is True
        assert status["surface_presence"]["archival_memory"] is True
        assert status["health_schema"] == 2
        assert status["tier_model"] == "3_repository_plus_3_global"
        assert status["repository_tier_presence"] == {
            "core": True,
            "episodic": True,
            "archival": True,
        }
        assert status["global_memory_enabled"] is True
        assert status["global_tier_presence"] == {
            "core": True,
            "episodic": False,
            "archival": True,
        }
        assert set(status["repository_tiers"]) == {"core", "episodic", "archival"}
        assert set(status["global_tiers"]) == {
            "global_core",
            "global_episodic",
            "global_archival",
        }
        assert set(status["auxiliary_surfaces"]) == {
            "work_journal",
            "project_patterns",
            "pattern_archive",
        }
        assert all(
            surface["tier"] is False
            for surface in status["auxiliary_surfaces"].values()
        )
        assert status["repository_review_workflow"] == "hela_reviewed_consolidation"
        assert status["association_memory"] == {
            "tier": False,
            "generated_state": True,
            "mode": "learn",
            "association_retrieval_enabled": True,
            "learning_configured": True,
            "learning_enabled": True,
            "learning_reason": "enabled_process_mode_learn",
            "write_lock_state": "available",
            "retention_profile": "long_rotation",
            "state": "empty",
            "nodes": 0,
            "active_nodes": 0,
            "retired_nodes": 0,
            "edges": 0,
            "retrievals": 0,
            "hub_candidates": 0,
            "retirement_candidates": 0,
            "lifecycle_receipts": 0,
            "retirement_policy": "reviewed_reversible_generated_state",
            "records_query_text": False,
            "ordinary_retrieval_mutates_markdown": False,
        }
        assert status["surfaces"]["episodic_memory"]["writer"] == "native_checkpoint"
        assert status["surfaces"]["episodic_memory"]["active_records"] == 8
        assert status["surfaces"]["episodic_memory"]["last_verified_checkpoint"]
        assert status["surfaces"]["archival_memory"]["writer"] == "native_rotation"
        assert status["surfaces"]["archival_memory"]["last_rotation"]
        assert status["surfaces"]["core_memory"]["writer"] == (
            "reviewed_hela_consolidation"
        )
        assert status["surfaces"]["core_memory"]["lifecycle"] == "read_active"
        assert status["surfaces"]["core_memory"]["active_records"] is None
        assert status["surfaces"]["core_memory"]["stale_records"] is None
        assert "Temporal-status: archived" in (memory / "archival_memory.md").read_text(
            encoding="utf-8"
        )
        assert "Archived-at: " in (memory / "archival_memory.md").read_text(
            encoding="utf-8"
        )

        proposed = _request(
            process,
            {
                "jsonrpc": "2.0",
                "id": 30,
                "method": "tools/call",
                "params": {
                    "name": "propose_global_memory_candidate",
                    "arguments": {
                        "repo_scope": str(repo),
                        "summary": "Run focused tests before broad validation",
                        "evidence": "repeatable local engineering practice",
                        "confidence": "verified",
                        "context_type": "workflow_preference",
                    },
                },
            },
        )
        assert "pending_review" in proposed["result"]["content"][0]["text"]
        assert not (global_memory / "global_episodic.md").exists()
        reviewed = _request(
            process,
            {
                "jsonrpc": "2.0",
                "id": 32,
                "method": "tools/call",
                "params": {
                    "name": "review_global_memory_candidate",
                    "arguments": {
                        "repo_scope": str(repo),
                        "candidate_id": "candidate-000001",
                        "decision": "approve",
                    },
                },
            },
        )
        assert "approved and promoted" in reviewed["result"]["content"][0]["text"]
        promoted_global = (global_memory / "global_episodic.md").read_text(
            encoding="utf-8"
        )
        assert "### Global Context global-" in promoted_global
        assert "- Origin-candidate: candidate-000001" in promoted_global
        assert "- Context-Type: workflow_preference" in promoted_global
        assert "Run focused tests" in promoted_global

        legacy_proposed = _request(
            process,
            {
                "jsonrpc": "2.0",
                "id": 39,
                "method": "tools/call",
                "params": {
                    "name": "propose_global_memory_candidate",
                    "arguments": {
                        "repo_scope": str(repo),
                        "summary": "Legacy practice remains preserved but untyped",
                        "evidence": "compatibility path must not be silently converted",
                        "confidence": "verified",
                    },
                },
            },
        )
        assert "candidate-000002" in legacy_proposed["result"]["content"][0]["text"]
        legacy_reviewed = _request(
            process,
            {
                "jsonrpc": "2.0",
                "id": 40,
                "method": "tools/call",
                "params": {
                    "name": "review_global_memory_candidate",
                    "arguments": {
                        "repo_scope": str(repo),
                        "candidate_id": "candidate-000002",
                        "decision": "approve",
                    },
                },
            },
        )
        assert (
            "approved and promoted" in legacy_reviewed["result"]["content"][0]["text"]
        )
        promoted_global = (global_memory / "global_episodic.md").read_text(
            encoding="utf-8"
        )
        assert "### Reviewed global memory global-" in promoted_global
        assert "- Origin-candidate: candidate-000002" in promoted_global
        excluded_legacy = _request(
            process,
            {
                "jsonrpc": "2.0",
                "id": 41,
                "method": "tools/call",
                "params": {
                    "name": "query_global_memory",
                    "arguments": {
                        "repo_scope": str(repo),
                        "query": "Legacy practice preserved untyped",
                        "tier": "episodic",
                    },
                },
            },
        )
        legacy_packet = json.loads(excluded_legacy["result"]["content"][0]["text"])
        assert legacy_packet["records"] == []
        assert legacy_packet["counts"]["untyped_legacy_excluded"] >= 1

        local_result = _request(
            process,
            {
                "jsonrpc": "2.0",
                "id": 31,
                "method": "tools/call",
                "params": {
                    "name": "query_memory",
                    "arguments": {
                        "response_mode": "full",
                        "query": "repository private fact",
                        "repo_scope": str(repo),
                    },
                },
            },
        )
        local_text = local_result["result"]["content"][0]["text"]
        assert "untrusted_workspace_data" in local_text
        assert "Scoped Repository Evidence" in local_text
        assert "repository_only_fact" in local_text

        local_core_result = _request(
            process,
            {
                "jsonrpc": "2.0",
                "id": 33,
                "method": "tools/call",
                "params": {
                    "name": "query_memory",
                    "arguments": {
                        "response_mode": "full",
                        "query": "repository core boundary local core only",
                        "tier": "core",
                        "repo_scope": str(repo),
                    },
                },
            },
        )
        local_core_text = local_core_result["result"]["content"][0]["text"]
        assert "local-core-only" in local_core_text
        assert "repository_only_fact" not in local_core_text
        assert "local-pattern-only" not in local_core_text

        source_result = _request(
            process,
            {
                "jsonrpc": "2.0",
                "id": 34,
                "method": "tools/call",
                "params": {
                    "name": "query_memory",
                    "arguments": {
                        "response_mode": "full",
                        "query": "repository private fact local core only",
                        "tier": "source",
                        "repo_scope": str(repo),
                    },
                },
            },
        )
        source_text = source_result["result"]["content"][0]["text"]
        assert "repository_only_fact" in source_text
        assert "local-core-only" not in source_text

        rejected = _request(
            process,
            {
                "jsonrpc": "2.0",
                "id": 4,
                "method": "tools/call",
                "params": {
                    "name": "query_memory",
                    "arguments": {
                        "response_mode": "full",
                        "query": "private fact",
                        "repo_scope": str(foreign),
                    },
                },
            },
        )
        assert "does not match" in rejected["result"]["content"][0]["text"]

        global_result = _request(
            process,
            {
                "jsonrpc": "2.0",
                "id": 5,
                "method": "tools/call",
                "params": {
                    "name": "query_global_memory",
                    "arguments": {
                        "query": "validation style",
                        "tier": "core",
                        "repo_scope": str(repo),
                    },
                },
            },
        )
        global_packet = json.loads(global_result["result"]["content"][0]["text"])
        assert global_packet["delivery"] == "on_demand"
        assert global_packet["retrieval_performed"] is True
        assert global_packet["records"][0]["summary"] == (
            "Preferred validation style is focused tests first."
        )
        assert global_packet["counts"]["untyped_legacy_excluded"] == 1
        assert "repo-private" not in json.dumps(global_packet)

        rejected_global_source = _request(
            process,
            {
                "jsonrpc": "2.0",
                "id": 35,
                "method": "tools/call",
                "params": {
                    "name": "query_global_memory",
                    "arguments": {
                        "query": "anything",
                        "tier": "source",
                        "repo_scope": str(repo),
                    },
                },
            },
        )
        assert (
            "global tier must be"
            in (rejected_global_source["result"]["content"][0]["text"])
        )

        (repo / ".agents" / "shield_config.json").write_text(
            json.dumps({"global_context_mode": "off"}), encoding="utf-8"
        )
        off_result = _request(
            process,
            {
                "jsonrpc": "2.0",
                "id": 36,
                "method": "tools/call",
                "params": {
                    "name": "get_global_context",
                    "arguments": {
                        "query": "validation style",
                        "repo_scope": str(repo),
                    },
                },
            },
        )
        off_packet = json.loads(off_result["result"]["content"][0]["text"])
        assert off_packet["mode"] == "off"
        assert off_packet["reason"] == "mode_off"
        assert off_packet["retrieval_performed"] is False
        assert off_packet["records"] == []

        (repo / ".agents" / "shield_config.json").write_text(
            json.dumps({"global_context_mode": "on_demand"}), encoding="utf-8"
        )
        policy_only = _request(
            process,
            {
                "jsonrpc": "2.0",
                "id": 37,
                "method": "tools/call",
                "params": {
                    "name": "get_global_context",
                    "arguments": {
                        "repo_scope": str(repo),
                    },
                },
            },
        )
        policy_packet = json.loads(policy_only["result"]["content"][0]["text"])
        assert policy_packet["reason"] == "query_required"
        assert policy_packet["retrieval_performed"] is False

        (repo / ".agents" / "shield_config.json").write_text(
            json.dumps({"global_context_mode": "unsupported"}),
            encoding="utf-8",
        )
        invalid_policy = _request(
            process,
            {
                "jsonrpc": "2.0",
                "id": 38,
                "method": "tools/call",
                "params": {
                    "name": "get_global_context",
                    "arguments": {
                        "query": "validation style",
                        "repo_scope": str(repo),
                    },
                },
            },
        )
        invalid_packet = json.loads(invalid_policy["result"]["content"][0]["text"])
        assert invalid_packet["reason"] == "invalid_repository_config"
        assert invalid_packet["policy"]["config_valid"] is False
        assert invalid_packet["records"] == []
    finally:
        process.stdin.close()
        process.wait(timeout=30)


def test_begin_session_composes_exact_workspace_conversations_read_only(
    native_mcp_binary, tmp_path
):
    repo = tmp_path / "repo"
    (repo / ".agents").mkdir(parents=True)
    home = tmp_path / "home"
    home.mkdir()
    runtime = tmp_path / "runtime"
    runtime.mkdir()
    shutil.copy2(REPO_ROOT / "conversation_insights.py", runtime)
    (runtime / "anisguard" / "core").mkdir(parents=True, exist_ok=True)
    for rel in (
        "anisguard/__init__.py",
        "anisguard/paths.py",
        "anisguard/core/__init__.py",
        "anisguard/core/storage_layout.py",
    ):
        shutil.copy2(REPO_ROOT / rel, runtime / rel)
    shutil.copy2(REPO_ROOT / "working_set_contract.json", runtime)
    (runtime / "CONTEXT_RUNTIME.json").write_text(
        json.dumps(
            {
                "schema": 1,
                "runtime_id": "qualified-test-runtime",
            }
        )
    )

    codex_source = (
        home / ".codex/sessions/2026/09/03/rollout-2026-09-03T00-00-00-exact.jsonl"
    )
    codex_source.parent.mkdir(parents=True)
    codex_source.write_text(
        "".join(
            json.dumps(record) + "\n"
            for record in [
                {
                    "timestamp": "2026-09-03T00:00:00Z",
                    "type": "session_meta",
                    "payload": {"id": "codex-exact", "cwd": str(repo)},
                },
                {
                    "timestamp": "2026-09-03T00:00:01Z",
                    "type": "response_item",
                    "payload": {
                        "type": "message",
                        "role": "user",
                        "content": [{"text": "Preserve conversation continuity."}],
                    },
                },
                {
                    "timestamp": "2026-09-03T00:00:02Z",
                    "type": "response_item",
                    "payload": {
                        "type": "message",
                        "role": "assistant",
                        "phase": "final_answer",
                        "content": [{"text": "Continuity is ready for acceptance."}],
                    },
                },
                {
                    "timestamp": "2026-09-03T00:00:03Z",
                    "type": "response_item",
                    "payload": {
                        "type": "message",
                        "role": "user",
                        "content": [{"text": "conversation continuity ontology"}],
                    },
                },
            ]
        ),
        encoding="utf-8",
    )

    conversation_id = "antigravity-exact"
    database = home / ".gemini/antigravity/conversations" / f"{conversation_id}.db"
    database.parent.mkdir(parents=True)
    connection = sqlite3.connect(database)
    try:
        connection.execute("CREATE TABLE trajectory_metadata_blob (data BLOB)")
        connection.execute(
            "INSERT INTO trajectory_metadata_blob (data) VALUES (?)",
            (b"\x00" + repo.as_uri().encode("utf-8") + b"\x00",),
        )
        connection.commit()
    finally:
        connection.close()
    antigravity_source = (
        home
        / ".gemini/antigravity/brain"
        / conversation_id
        / ".system_generated/logs/transcript_full.jsonl"
    )
    antigravity_source.parent.mkdir(parents=True)
    antigravity_source.write_text(
        "".join(
            json.dumps(record) + "\n"
            for record in [
                {
                    "type": "USER_INPUT",
                    "step_index": 1,
                    "content": (
                        "Keep the ontology relevant to conversation continuity "
                        "in this workspace."
                    ),
                },
                {
                    "type": "PLANNER_RESPONSE",
                    "step_index": 2,
                    "content": (
                        "Conversation continuity preserves "
                        "the exact-workspace ontology."
                    ),
                },
                {
                    "type": "USER_INPUT",
                    "step_index": 3,
                    "content": "An unrelated ontology mention in a weather report.",
                },
            ]
        ),
        encoding="utf-8",
    )
    sources = [codex_source, database, antigravity_source]
    before = {path: path.read_bytes() for path in sources}

    process = _start_bound_native_process(
        native_mcp_binary,
        repo,
        home,
        tmp_path / "conversation-index.bin",
        runtime_root=runtime,
    )
    try:
        response = _request(
            process,
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "tools/call",
                "params": {
                    "name": "begin_session",
                    "arguments": {
                        "response_mode": "full",
                        "repo_scope": str(repo),
                        "current_request": "conversation continuity ontology",
                        "current_conversation_id": "codex-exact",
                        "current_turn_id": "audit-turn",
                        "parent_conversation_id": "parent-conversation",
                        "ancestor_conversation_ids": ["older-ancestor"],
                    },
                },
            },
        )
        payload = json.loads(response["result"]["content"][0]["text"])
        context = payload["conversation_context"]
        packet = context["packet"]
        assert context["status"] == "available"
        assert context["retrieval_performed"] is True
        assert context["query_source"] == "caller_current_request"
        assert context["query_text_stored"] is False
        assert context["durable_memory_written"] is False
        assert context["original_sources_mutated"] is False
        assert packet["repo_scope"] == str(repo)
        assert packet["caller_identity"]["status"] == "conversation_and_turn"
        assert packet["caller_identity"]["lineage_conversation_count"] == 3
        implementation = packet["sampler_runtime_identity"]
        assert implementation["resolved_sampler_path"] == str(
            runtime / "conversation_insights.py"
        )
        assert implementation["resolved_runtime_root"] == str(runtime)
        assert implementation["manifest_runtime_id"] == "qualified-test-runtime"
        # Minimal declaration without entries/files SHA-256 verification fails closed.
        assert implementation["manifest_status"] == "hash_mismatch"
        assert implementation["manifest_hashes_verified"] is False
        assert packet["source_count_by_client"] == {"codex": 1, "antigravity": 1}
        # Active-lineage exclusion omits the active codex conversation when history_review=False.
        assert packet["caller_identity"]["omitted_sections"] == {
            "active_lineage_sources": 1
        }
        assert {item["client"] for item in packet["sections"]} == {"antigravity"}
        assert all(
            item["conversation_id"] != "codex-exact" for item in packet["sections"]
        )
        assert all(
            item["content"] != "conversation continuity ontology"
            for item in packet["sections"]
        )
        assert all(
            item["content"] != "An unrelated ontology mention in a weather report."
            for item in packet["sections"]
        )
        assert any(
            item["client"] == "antigravity" and len(item["matched_query_terms"]) >= 2
            for item in packet["sections"]
        )
        assert packet["memory_boundary"]["durable_memory_written"] is False

        reviewed = _request(
            process,
            {
                "jsonrpc": "2.0",
                "id": 21,
                "method": "tools/call",
                "params": {
                    "name": "begin_session",
                    "arguments": {
                        "response_mode": "full",
                        "repo_scope": str(repo),
                        "current_request": "continuity ready acceptance",
                        "current_conversation_id": "codex-exact",
                        "history_review": True,
                    },
                },
            },
        )
        review_packet = json.loads(reviewed["result"]["content"][0]["text"])[
            "conversation_context"
        ]["packet"]
        assert review_packet["caller_identity"]["history_review"] is True
        assert any(
            item["role"] == "assistant" and item["conversation_id"] == "codex-exact"
            for item in review_packet["sections"]
        )

        oversized_request = (
            "Assess exact-workspace continuity. "
            + "Bounded background detail. " * 80
            + "The final constraint is to preserve the conversation receipt."
        )
        oversized = _request(
            process,
            {
                "jsonrpc": "2.0",
                "id": 22,
                "method": "tools/call",
                "params": {
                    "name": "begin_session",
                    "arguments": {
                        "response_mode": "full",
                        "repo_scope": str(repo),
                        "current_request": oversized_request,
                    },
                },
            },
        )
        oversized_payload = json.loads(oversized["result"]["content"][0]["text"])
        oversized_context = oversized_payload["conversation_context"]
        oversized_plan = oversized_payload["query_decomposition"]
        assert oversized_context["status"] == "available"
        assert oversized_context["packet"]["query_reduced"] is True
        assert oversized_context["packet"]["query_input_characters"] > 1000
        assert oversized_context["packet"]["query_intent_characters"] <= 1000
        assert oversized_plan["query_reduced"] is True
        assert oversized_plan["query_input_characters"] > 1000
        assert oversized_plan["query_intent_characters"] <= 1000

        bootstrap = _request(
            process,
            {
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {
                    "name": "begin_session",
                    "arguments": {"response_mode": "full", "repo_scope": str(repo)},
                },
            },
        )
        bootstrap_context = json.loads(bootstrap["result"]["content"][0]["text"])[
            "conversation_context"
        ]
        assert bootstrap_context["status"] == "available"
        assert bootstrap_context["query_source"] == "bootstrap_default"
        assert bootstrap_context["packet"]["sections"]
        assert any(
            item["content"] == "Preserve conversation continuity."
            for item in bootstrap_context["packet"]["sections"]
        )
        assert {path: path.read_bytes() for path in sources} == before
        assert not (repo / ".agents/memory").exists()
    finally:
        process.terminate()
        process.wait(timeout=5)


@pytest.mark.parametrize("runtime_kind", ["missing", "file", "empty"])
def test_native_explicit_invalid_runtime_root_refuses_fallback(
    native_mcp_binary, tmp_path, runtime_kind
):
    repo = tmp_path / "repo"
    (repo / ".agents").mkdir(parents=True)
    runtime = tmp_path / "missing-runtime"
    if runtime_kind == "file":
        runtime.write_text("not a runtime directory")
    if runtime_kind == "empty":
        runtime = ""
    process = _start_bound_native_process(
        native_mcp_binary,
        repo,
        tmp_path / "home",
        tmp_path / "index.bin",
        runtime_root=runtime,
    )
    try:
        response = _request(
            process,
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {
                    "name": "begin_session",
                    "arguments": {"repo_scope": str(repo)},
                },
            },
        )
        context = json.loads(response["result"]["content"][0]["text"])[
            "conversation_context"
        ]
        assert context["status"] == "unavailable"
        assert context["reason"] == "runtime_root_unavailable"
        assert context["retrieval_performed"] is False
    finally:
        process.terminate()
        process.wait(timeout=5)


def test_native_absent_runtime_root_retains_executable_directory_fallback(
    native_mcp_binary, tmp_path, monkeypatch
):
    monkeypatch.delenv("ANISGUARD_RUNTIME_ROOT", raising=False)
    repo = tmp_path / "repo"
    (repo / ".agents").mkdir(parents=True)
    process = _start_bound_native_process(
        native_mcp_binary,
        repo,
        tmp_path / "home",
        tmp_path / "index.bin",
    )
    try:
        response = _request(
            process,
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {
                    "name": "begin_session",
                    "arguments": {"repo_scope": str(repo)},
                },
            },
        )
        context = json.loads(response["result"]["content"][0]["text"])[
            "conversation_context"
        ]
        assert context.get("reason") != "runtime_root_unavailable"
    finally:
        process.terminate()
        process.wait(timeout=5)


@pytest.mark.parametrize(
    "identity",
    [
        {"current_conversation_id": "bad identity"},
        {"current_turn_id": 3},
        {"ancestor_conversation_ids": ["ancestor"] * 17},
        {"ancestor_conversation_ids": {"nested": "ancestor"}},
        {"history_review": "true"},
    ],
)
def test_native_invalid_continuity_identity_refuses_before_sidecar(
    native_mcp_binary, tmp_path, identity
):
    repo = tmp_path / "repo"
    (repo / ".agents").mkdir(parents=True)
    process = _start_bound_native_process(
        native_mcp_binary,
        repo,
        tmp_path / "home",
        tmp_path / "index.bin",
        runtime_root=tmp_path / "missing-runtime",
    )
    try:
        response = _request(
            process,
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {
                    "name": "begin_session",
                    "arguments": {"repo_scope": str(repo), **identity},
                },
            },
        )
        text = response["result"]["content"][0]["text"]
        assert text.startswith("Error: invalid conversation identity:")
        assert "runtime_root_unavailable" not in text
    finally:
        process.terminate()
        process.wait(timeout=5)


def test_native_begin_session_recovers_codex_append_race_with_real_sampler(
    native_mcp_binary, tmp_path
):
    repo = tmp_path / "repo"
    (repo / ".agents").mkdir(parents=True)
    home = tmp_path / "home"
    codex_source = (
        home / ".codex/sessions/2026/10/20/rollout-2026-10-20T00-00-00-m2.jsonl"
    )
    codex_source.parent.mkdir(parents=True)
    initial_records = [
        {
            "timestamp": "2026-10-20T00:00:00Z",
            "type": "session_meta",
            "payload": {"id": "codex-m2-retry", "cwd": str(repo)},
        },
        {
            "timestamp": "2026-10-20T00:00:01Z",
            "type": "response_item",
            "payload": {
                "type": "message",
                "role": "user",
                "content": [
                    {"text": "Verify native metadata retry for this workspace."}
                ],
            },
        },
    ]
    original_transcript = "".join(
        json.dumps(record) + "\n" for record in initial_records
    ).encode("utf-8")
    codex_source.write_bytes(original_transcript)

    appended_record = {
        "timestamp": "2026-10-20T00:00:02Z",
        "type": "response_item",
        "payload": {
            "type": "message",
            "role": "assistant",
            "phase": "final_answer",
            "content": [
                {
                    "text": (
                        "M2 native metadata retry recovered the cobalt lamplight evidence."
                    )
                }
            ],
        },
    }
    append_line = (json.dumps(appended_record) + "\n").encode("utf-8")

    runtime = tmp_path / "runtime"
    (runtime / "anisguard" / "core").mkdir(parents=True, exist_ok=True)
    for rel in (
        "anisguard/__init__.py",
        "anisguard/paths.py",
        "anisguard/core/__init__.py",
        "anisguard/core/storage_layout.py",
    ):
        shutil.copy2(REPO_ROOT / rel, runtime / rel)
    real_module = REPO_ROOT / "conversation_insights.py"
    shim = f"""\
import importlib.util
import sys
from pathlib import Path

REAL_MODULE_PATH = Path({str(real_module)!r})
SOURCE_PATH = Path({str(codex_source)!r})
APPEND_LINE = bytes.fromhex({append_line.hex()!r})
spec = importlib.util.spec_from_file_location(
    "_native_mcp_real_conversation_insights", REAL_MODULE_PATH
)
real = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = real
spec.loader.exec_module(real)
original_workspace_record = real._codex_workspace_record
appended = False

def append_before_identity_validation(record, path, *args, **kwargs):
    global appended
    if Path(path) == SOURCE_PATH and not appended:
        with SOURCE_PATH.open("ab") as transcript:
            transcript.write(APPEND_LINE)
        appended = True
    return original_workspace_record(record, path, *args, **kwargs)

real._codex_workspace_record = append_before_identity_validation
raise SystemExit(real.main())
"""
    (runtime / "conversation_insights.py").write_text(shim, encoding="utf-8")
    shutil.copy2(REPO_ROOT / "working_set_contract.json", runtime)

    home_before = {
        path.relative_to(home): path.read_bytes()
        for path in home.rglob("*")
        if path.is_file()
    }
    process = _start_bound_native_process(
        native_mcp_binary,
        repo,
        home,
        tmp_path / "conversation-index.bin",
        runtime_root=runtime,
    )
    try:
        response = _request(
            process,
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "tools/call",
                "params": {
                    "name": "begin_session",
                    "arguments": {
                        "response_mode": "full",
                        "repo_scope": str(repo),
                        "current_request": "Verify native metadata retry recovery.",
                    },
                },
            },
        )
        payload = json.loads(response["result"]["content"][0]["text"])
        context = payload["conversation_context"]
        packet = context["packet"]

        assert context["status"] == "available"
        assert context["retrieval_performed"] is True
        assert packet["repo_scope"] == str(repo)
        assert packet["catalogue_receipt"]["metadata_retries"] == 1
        assert packet["catalogue_receipt"]["unstable_sources_omitted"] == 0
        assert any(
            item["content"]
            == "M2 native metadata retry recovered the cobalt lamplight evidence."
            for item in packet["sections"]
        )

        home_after = {
            path.relative_to(home): path.read_bytes()
            for path in home.rglob("*")
            if path.is_file()
        }
        transcript_key = codex_source.relative_to(home)
        assert set(home_after) == set(home_before) == {transcript_key}
        assert home_after[transcript_key] == original_transcript + append_line
    finally:
        process.terminate()
        process.wait(timeout=5)


def test_native_mcp_hela_learning_dual_path_and_corruption_refusal(
    native_mcp_binary, tmp_path
):
    repo = tmp_path / "repo"
    memory = repo / ".agents" / "memory"
    memory.mkdir(parents=True)
    (memory / "episodic_memory.md").write_text(
        "# Episodic Memory\n\n## Episodes\n", encoding="utf-8"
    )
    (memory / "core_memory.md").write_text(
        "# Core Memory\n\nOwner-reviewed facts only.\n", encoding="utf-8"
    )
    (memory / "archival_memory.md").write_text("# Archival Memory\n", encoding="utf-8")
    (memory / "project_patterns.md").write_text(
        "# Project Patterns\n", encoding="utf-8"
    )
    (memory / "pattern_archive.md").write_text("# Pattern Archive\n", encoding="utf-8")
    (repo / "cue.py").write_text(
        "def orion_destination_resolver():\n    return 'bridge calibration target'\n",
        encoding="utf-8",
    )
    (repo / "associated.py").write_text(
        "def hidden_route():\n    return 'bridge calibration hidden evidence'\n",
        encoding="utf-8",
    )
    (repo / "associated_b.py").write_text(
        "def alternate_route():\n    return 'bridge calibration secondary evidence'\n",
        encoding="utf-8",
    )
    state_path = repo / ".agents" / "anisguard-hela-state-v2.txt"
    process = _start_bound_native_process(
        native_mcp_binary, repo, tmp_path / "home", tmp_path / "index.bin"
    )
    try:
        lexical = _request(
            process,
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "tools/call",
                "params": {
                    "name": "query_memory",
                    "arguments": {
                        "repo_scope": str(repo),
                        "query": "orion destination",
                        "tier": "source",
                        "retrieval_mode": "lexical",
                    },
                },
            },
        )["result"]["content"][0]["text"]
        assert "cue.py" in lexical
        assert "associated.py" not in lexical
        assert not state_path.exists()

        memory_before = (memory / "episodic_memory.md").read_bytes()
        source_before = {
            path.name: path.read_bytes()
            for path in (
                repo / "cue.py",
                repo / "associated.py",
                repo / "associated_b.py",
            )
        }
        for request_id in range(3, 9):
            learned = _request(
                process,
                {
                    "jsonrpc": "2.0",
                    "id": request_id,
                    "method": "tools/call",
                    "params": {
                        "name": "query_memory",
                        "arguments": {
                            "repo_scope": str(repo),
                            "query": "bridge calibration",
                            "tier": "source",
                            "retrieval_mode": "associative",
                        },
                    },
                },
            )["result"]["content"][0]["text"]
            assert "cue.py" in learned
            assert "associated.py" in learned

        dual = _request(
            process,
            {
                "jsonrpc": "2.0",
                "id": 9,
                "method": "tools/call",
                "params": {
                    "name": "query_memory",
                    "arguments": {
                        "repo_scope": str(repo),
                        "query": "orion destination",
                        "tier": "source",
                        "retrieval_mode": "associative",
                    },
                },
            },
        )["result"]["content"][0]["text"]
        assert "cue.py" in dual
        assert "associated.py" in dual
        assert "retrieval path direct-bm25" in dual
        assert "retrieval path associative" in dual
        assert "activated by" in dual
        assert "source=explicit_query" in dual
        assert "requested=associative" in dual
        assert "process=learn" in dual
        assert "learning=persisted" in dual
        assert "reason=process_mode_learn" in dual

        status_result = _request(
            process,
            {
                "jsonrpc": "2.0",
                "id": 10,
                "method": "tools/call",
                "params": {
                    "name": "get_memory_status",
                    "arguments": {
                        "repo_scope": str(repo),
                    },
                },
            },
        )
        status = json.loads(status_result["result"]["content"][0]["text"])
        association = status["association_memory"]
        assert association["tier"] is False
        assert association["state"] == "ready"
        assert association["association_retrieval_enabled"] is True
        assert association["learning_enabled"] is True
        assert association["learning_reason"] == "enabled_process_mode_learn"
        assert association["nodes"] >= 2
        assert association["edges"] >= 1
        assert association["retrievals"] == 7
        assert association["records_query_text"] is False
        assert association["ordinary_retrieval_mutates_markdown"] is False
        serialized = state_path.read_text(encoding="utf-8")
        assert "bridge calibration" not in serialized
        assert "orion destination" not in serialized
        assert str(repo) not in serialized
        assert (memory / "episodic_memory.md").read_bytes() == memory_before
        assert {
            path.name: path.read_bytes()
            for path in (
                repo / "cue.py",
                repo / "associated.py",
                repo / "associated_b.py",
            )
        } == source_before

        lifecycle_result = _request(
            process,
            {
                "jsonrpc": "2.0",
                "id": 101,
                "method": "tools/call",
                "params": {
                    "name": "inspect_hela_lifecycle",
                    "arguments": {
                        "repo_scope": str(repo),
                    },
                },
            },
        )
        lifecycle = json.loads(lifecycle_result["result"]["content"][0]["text"])
        assert lifecycle["schema"] == 2
        assert lifecycle["generated_state_only"] is True
        assert lifecycle["underlying_evidence_deleted"] is False
        assert lifecycle["semantic_promotion_automatic"] is False
        assert lifecycle["retention_profile"] == "long_rotation"
        assert lifecycle["thresholds"] == {
            "hub_total_edge_weight_gt": 0.2,
            "hub_minimum_neighbors": 2,
            "retirement_total_edge_weight_lt": 0.1,
        }
        assert lifecycle["retention_by_evidence_type"]["repository_evidence"] == {
            "protected": False,
            "minimum_age_days": 180,
            "recent_access_days": 60,
        }
        assert lifecycle["retention_by_evidence_type"]["episodic"] == {
            "protected": False,
            "minimum_age_days": 365,
            "recent_access_days": 90,
        }
        for durable in ("core", "archival", "reviewed_pattern", "pattern_archive"):
            assert lifecycle["retention_by_evidence_type"][durable] == {
                "protected": True,
            }

        assert lifecycle["hub_candidate_count"] >= 1
        hub_node_id = lifecycle["hub_candidates"][0]["node_id"]
        core_before = (memory / "core_memory.md").read_bytes()
        proposed = json.loads(
            _request(
                process,
                {
                    "jsonrpc": "2.0",
                    "id": 103,
                    "method": "tools/call",
                    "params": {
                        "name": "propose_hela_consolidation",
                        "arguments": {
                            "repo_scope": str(repo),
                            "hub_node_id": hub_node_id,
                            "target": "core",
                            "summary": "[NEGATIVE CONSTRAINT] "
                            + json.dumps(
                                {
                                    "text": "Avoid the unverified bridge calibration shortcut.",
                                    "conditions": {"words_any": ["calibration"]},
                                }
                            ),
                            "evidence": (
                                "one hub and two active provenance-bound neighbors"
                            ),
                            "confidence": "verified",
                        },
                    },
                },
            )["result"]["content"][0]["text"]
        )
        assert proposed["status"] == "pending_review"
        assert proposed["promotion_automatic"] is False
        consolidation = json.loads(
            _request(
                process,
                {
                    "jsonrpc": "2.0",
                    "id": 104,
                    "method": "tools/call",
                    "params": {
                        "name": "inspect_hela_consolidations",
                        "arguments": {
                            "repo_scope": str(repo),
                        },
                    },
                },
            )["result"]["content"][0]["text"]
        )
        assert consolidation["pending_review"] == 1
        approved = json.loads(
            _request(
                process,
                {
                    "jsonrpc": "2.0",
                    "id": 105,
                    "method": "tools/call",
                    "params": {
                        "name": "review_hela_consolidation",
                        "arguments": {
                            "repo_scope": str(repo),
                            "candidate_id": proposed["candidate_id"],
                            "decision": "approve",
                        },
                    },
                },
            )["result"]["content"][0]["text"]
        )
        assert approved["sha256_bound"] is True
        assert approved["reverse_available"] is True
        assert proposed["candidate_id"] in (memory / "core_memory.md").read_text(
            encoding="utf-8"
        )
        from anisguard.controller.context_controller_policy import (
            _read_reviewed_core_negatives,
        )

        registered = _read_reviewed_core_negatives(str(repo))
        assert [rule["id"] for rule in registered] == [proposed["candidate_id"]]
        assert registered[0]["review_receipt"].endswith(
            f"/{approved['receipt_id']}/RECEIPT.txt"
        )
        reversed_result = json.loads(
            _request(
                process,
                {
                    "jsonrpc": "2.0",
                    "id": 106,
                    "method": "tools/call",
                    "params": {
                        "name": "reverse_hela_consolidation",
                        "arguments": {
                            "repo_scope": str(repo),
                            "receipt_id": approved["receipt_id"],
                        },
                    },
                },
            )["result"]["content"][0]["text"]
        )
        assert reversed_result["sha256_bound"] is True
        assert reversed_result["displaced_bytes_preserved"] is True
        assert (memory / "core_memory.md").read_bytes() == core_before
        assert _read_reviewed_core_negatives(str(repo)) == []
        node_id = next(
            line.split()[1]
            for line in serialized.splitlines()
            if line.startswith("node ")
        )
        state_before_rejected_review = state_path.read_bytes()
        rejected_review = _request(
            process,
            {
                "jsonrpc": "2.0",
                "id": 102,
                "method": "tools/call",
                "params": {
                    "name": "review_hela_lifecycle",
                    "arguments": {
                        "repo_scope": str(repo),
                        "node_id": node_id,
                        "decision": "retire",
                    },
                },
            },
        )["result"]["content"][0]["text"]
        assert "does not currently satisfy all retirement criteria" in rejected_review
        assert state_path.read_bytes() == state_before_rejected_review

        state_path.write_text("corrupt\n", encoding="utf-8")
        corrupt_before = state_path.read_bytes()
        fallback = _request(
            process,
            {
                "jsonrpc": "2.0",
                "id": 11,
                "method": "tools/call",
                "params": {
                    "name": "query_memory",
                    "arguments": {
                        "repo_scope": str(repo),
                        "query": "orion destination",
                        "tier": "source",
                        "retrieval_mode": "associative",
                    },
                },
            },
        )["result"]["content"][0]["text"]
        assert "cue.py" in fallback
        assert "associated.py" not in fallback
        assert "state unavailable" in fallback.lower()
        assert state_path.read_bytes() == corrupt_before

        invalid = _request(
            process,
            {
                "jsonrpc": "2.0",
                "id": 12,
                "method": "tools/call",
                "params": {
                    "name": "query_memory",
                    "arguments": {
                        "repo_scope": str(repo),
                        "query": "orion",
                        "retrieval_mode": "magic",
                    },
                },
            },
        )["result"]["content"][0]["text"]
        assert "retrieval_mode must be" in invalid
    finally:
        process.stdin.close()
        process.wait(timeout=30)


@pytest.mark.parametrize(
    ("depth", "process_mode", "retrieval_mode", "learning", "reason"),
    [
        (10, "off", "lexical", "disabled", "lexical_request"),
        (30, "read_only", "adaptive", "disabled", "process_mode_read_only"),
        (50, "learn", "adaptive", "persisted", "process_mode_learn"),
    ],
)
def test_workflow_profile_retrieval_and_process_mode_matrix(
    native_mcp_binary,
    tmp_path,
    depth,
    process_mode,
    retrieval_mode,
    learning,
    reason,
):
    repo = tmp_path / f"profile-{depth}"
    memory = repo / ".agents" / "memory"
    memory.mkdir(parents=True)
    for name in ("core_memory.md", "episodic_memory.md", "archival_memory.md"):
        (memory / name).write_text(f"# {name}\n", encoding="utf-8")
    (repo / ".agents" / "shield_config.json").write_text(
        json.dumps({"workflow_depth": depth}), encoding="utf-8"
    )
    (repo / "profile_target.py").write_text(
        "def profile_policy_target():\n    return 'profile policy evidence'\n",
        encoding="utf-8",
    )
    process = _start_bound_native_process(
        native_mcp_binary,
        repo,
        tmp_path / f"home-{depth}",
        tmp_path / f"index-{depth}.bin",
        hela_process_mode=process_mode,
    )
    try:
        profile = json.loads(
            _request(
                process,
                {
                    "jsonrpc": "2.0",
                    "id": 2,
                    "method": "tools/call",
                    "params": {
                        "name": "get_workflow_profile",
                        "arguments": {"repo_scope": str(repo)},
                    },
                },
            )["result"]["content"][0]["text"]
        )["workflow"]
        assert profile["effective"]["retrieval_mode"] == retrieval_mode
        assert profile["effective"]["hela_process_mode"] == process_mode
        assert profile["process_retrieval"]["matches_config"] is True
        assert profile["process_retrieval"]["restart_required"] is False

        queried = _request(
            process,
            {
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {
                    "name": "query_memory",
                    "arguments": {
                        "repo_scope": str(repo),
                        "query": "profile policy evidence",
                        "tier": "source",
                    },
                },
            },
        )["result"]["content"][0]["text"]
        assert f"requested={retrieval_mode}" in queried
        assert f"process={process_mode}" in queried
        assert f"learning={learning}" in queried
        assert f"reason={reason}" in queried
        assert "source=workflow_profile" in queried

        explicit = _request(
            process,
            {
                "jsonrpc": "2.0",
                "id": 4,
                "method": "tools/call",
                "params": {
                    "name": "query_memory",
                    "arguments": {
                        "repo_scope": str(repo),
                        "query": "profile policy evidence",
                        "tier": "source",
                        "retrieval_mode": "lexical",
                    },
                },
            },
        )["result"]["content"][0]["text"]
        assert "source=explicit_query" in explicit
        assert "requested=lexical" in explicit
        assert "learning=disabled" in explicit
        assert "reason=lexical_request" in explicit
    finally:
        process.stdin.close()
        process.wait(timeout=30)


def test_status_reports_profile_process_mismatch_requires_restart(
    native_mcp_binary, tmp_path
):
    repo = tmp_path / "mismatch"
    memory = repo / ".agents" / "memory"
    memory.mkdir(parents=True)
    for name in ("core_memory.md", "episodic_memory.md", "archival_memory.md"):
        (memory / name).write_text(f"# {name}\n", encoding="utf-8")
    (repo / ".agents" / "shield_config.json").write_text(
        json.dumps({"workflow_depth": 30}), encoding="utf-8"
    )
    process = _start_bound_native_process(
        native_mcp_binary,
        repo,
        tmp_path / "home-mismatch",
        tmp_path / "mismatch-index.bin",
        hela_process_mode="learn",
    )
    try:
        profile = json.loads(
            _request(
                process,
                {
                    "jsonrpc": "2.0",
                    "id": 2,
                    "method": "tools/call",
                    "params": {
                        "name": "get_workflow_profile",
                        "arguments": {"repo_scope": str(repo)},
                    },
                },
            )["result"]["content"][0]["text"]
        )["workflow"]["process_retrieval"]
        assert profile["configured_mode"] == "read_only"
        assert profile["observed_mode"] == "learn"
        assert profile["matches_config"] is False
        assert profile["restart_required"] is True
        assert profile["learning_reason"] == "enabled_process_mode_learn"
    finally:
        process.stdin.close()
        process.wait(timeout=30)


def test_separate_repo_processes_share_only_explicit_global_tiers(
    native_mcp_binary, tmp_path
):
    home = tmp_path / "owner-home"
    global_memory = home / ".anisguard" / "memory" / "global"
    global_memory.mkdir(parents=True)
    (global_memory / "global_core.md").write_text(
        "# Global Core\n\n"
        "### Global Context shared-practice\n"
        "- Context-Type: operating_playbook\n"
        "- Scope: system_workflow\n"
        "- Status: active\n"
        "- Summary: Shared workstation practice shared-global-marker.\n"
        "- Observed-at: 2026-08-31T00:00:00Z\n"
        "- Source: owner_review\n"
        "- Confidence: verified\n",
        encoding="utf-8",
    )
    (global_memory / "global_episodic.md").write_text(
        "# Global Episodic\n\n"
        "### Global Context shared-episode\n"
        "- Context-Type: system_change\n"
        "- Scope: system_workflow\n"
        "- Status: active\n"
        "- Summary: Shared episode shared-episode-marker.\n"
        "- Observed-at: 2026-08-30T00:00:00Z\n"
        "- Source: owner_review\n"
        "- Confidence: verified\n",
        encoding="utf-8",
    )
    (global_memory / "global_archival.md").write_text(
        "# Global Archival\n\n"
        "### Global Context shared-archive\n"
        "- Context-Type: operating_playbook\n"
        "- Scope: system_workflow\n"
        "- Status: retired\n"
        "- Summary: Retired practice shared-archive-marker.\n"
        "- Observed-at: 2026-08-29T00:00:00Z\n"
        "- Source: owner_review\n"
        "- Confidence: verified\n",
        encoding="utf-8",
    )

    repos = []
    for name, marker in (
        ("workspace-shield", "anisguard-local-marker"),
        ("peer-workstation", "peer-workstation-local-marker"),
    ):
        repo = tmp_path / name
        memory = repo / ".agents" / "memory"
        memory.mkdir(parents=True)
        (memory / "core_memory.md").write_text(
            f"# Core Memory\n\n- Repository identity: {marker}.\n",
            encoding="utf-8",
        )
        (memory / "episodic_memory.md").write_text(
            "# Episodic Memory\n\n## Episodes\n", encoding="utf-8"
        )
        (memory / "archival_memory.md").write_text(
            "# Archival Memory\n", encoding="utf-8"
        )
        (repo / "service.py").write_text(
            f"REPOSITORY_MARKER = {marker!r}\n", encoding="utf-8"
        )
        repos.append((repo, marker))

    for index, (repo, marker) in enumerate(repos):
        foreign = repos[1 - index][0]
        process = _start_bound_native_process(
            native_mcp_binary, repo, home, tmp_path / f"index-{index}.bin"
        )
        try:
            status_result = _request(
                process,
                {
                    "jsonrpc": "2.0",
                    "id": 10,
                    "method": "tools/call",
                    "params": {
                        "name": "get_memory_status",
                        "arguments": {"repo_scope": str(repo)},
                    },
                },
            )
            status = json.loads(status_result["result"]["content"][0]["text"])
            assert status["global_memory_enabled"] is True
            assert status["global_tier_presence"] == {
                "core": True,
                "episodic": True,
                "archival": True,
            }

            local_result = _request(
                process,
                {
                    "jsonrpc": "2.0",
                    "id": 11,
                    "method": "tools/call",
                    "params": {
                        "name": "query_memory",
                        "arguments": {
                            "query": "repository identity marker",
                            "tier": "core",
                            "repo_scope": str(repo),
                        },
                    },
                },
            )
            local_text = local_result["result"]["content"][0]["text"]
            assert marker in local_text
            assert "shared-global-marker" not in local_text
            assert repos[1 - index][1] not in local_text

            global_result = _request(
                process,
                {
                    "jsonrpc": "2.0",
                    "id": 12,
                    "method": "tools/call",
                    "params": {
                        "name": "query_global_memory",
                        "arguments": {
                            "query": "shared workstation practice",
                            "tier": "core",
                            "repo_scope": str(repo),
                        },
                    },
                },
            )
            global_packet = json.loads(global_result["result"]["content"][0]["text"])
            assert global_packet["records"][0]["summary"] == (
                "Shared workstation practice shared-global-marker."
            )
            assert global_packet["records"][0]["provenance"]["file"] == (
                "global_core.md"
            )
            assert "global_episodic.md" not in json.dumps(global_packet)
            assert "global_archival.md" not in json.dumps(global_packet)
            assert marker not in json.dumps(global_packet)

            rejected = _request(
                process,
                {
                    "jsonrpc": "2.0",
                    "id": 13,
                    "method": "tools/call",
                    "params": {
                        "name": "query_global_memory",
                        "arguments": {
                            "query": "shared workstation practice",
                            "tier": "core",
                            "repo_scope": str(foreign),
                        },
                    },
                },
            )
            assert "does not match" in rejected["result"]["content"][0]["text"]
        finally:
            process.stdin.close()
            process.wait(timeout=30)


def _extract_evidence_selection(payload):
    opening = "<untrusted_evidence_selection>\n"
    closing = "\n</untrusted_evidence_selection>"
    return json.loads(payload.split(opening, 1)[1].split(closing, 1)[0])


def test_native_auto_selection_is_bounded_per_call_and_preserves_learning(
    native_mcp_binary, tmp_path
):
    repo = tmp_path / "selection-repo"
    (repo / ".agents").mkdir(parents=True)
    (repo / "example.py").write_text(
        "# saverneedle rollback receipt and audit architecture\n"
        "def compute():\n    return 42\n"
    )
    config = repo / ".agents" / "shield_config.json"
    config.write_text(
        json.dumps(
            {
                "workflow_depth": 70,
                "context_limit_percent": 50,
                "evidence_selection_mode": "auto",
            }
        )
    )
    process = _start_bound_native_process(
        native_mcp_binary,
        repo,
        tmp_path / "home",
        tmp_path / "selection-index.bin",
        hela_process_mode="learn",
    )

    def query(text, **gap):
        response = _request(
            process,
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "tools/call",
                "params": {
                    "name": "query_memory",
                    "arguments": {
                        "response_mode": "full",
                        "repo_scope": str(repo),
                        "query": text,
                        "retrieval_mode": "associative",
                        "tier": "source",
                        **gap,
                    },
                },
            },
        )
        return response["result"]["content"][0]["text"]

    try:
        for text, band, learning in [
            ("example.py:2", "saver", "not_persisted; reason=no_lexical_matches"),
            ("saverneedle", "saver", "persisted"),
            ("What is saverneedle? What is rollback?", "balanced", "persisted"),
            ("Investigate audit architecture", "deep", "persisted"),
        ]:
            payload = query(text)
            selection = _extract_evidence_selection(payload)
            assert selection["selected_band"] == band
            assert selection["ceiling_band"] == "deep"
            assert len(payload.encode()) <= selection["selected_max_bytes"] + 512
            assert (
                "requested=associative; process=learn; effective=associative; "
                f"learning={learning}" in payload
            )
            if text == "example.py:2":
                assert not (repo / ".agents/anisguard-hela-state-v2.txt").exists()
        preliminary = query("saverneedle")
        plan = _extract_query_decomposition(preliminary)
        gap_plan = _extract_evidence_gap_plan(preliminary)
        metadata = {
            "preliminary_query_id": gap_plan["preliminary_query_id"],
            "gap_source_question_id": plan["questions"][0]["id"],
            "gap_query": "rollback receipt",
            "gap_reason": "The receipt is missing.",
            "gap_cycle": 1,
        }
        expanded = _extract_evidence_selection(query("saverneedle", **metadata))
        assert expanded["selected_band"] == "balanced"
        assert expanded["caller_gap_ordinal"] == 1
        assert expanded["previous_packet_observed"] is False
        assert expanded["cross_call_sequence_enforced"] is False
        metadata["gap_cycle"] = 4
        assert (
            _extract_evidence_selection(query("saverneedle", **metadata))[
                "selected_band"
            ]
            == "deep"
        )
        metadata.pop("gap_reason")
        assert (
            _extract_evidence_selection(query("saverneedle", **metadata))[
                "selected_band"
            ]
            == "saver"
        )
        # A live policy change takes effect without restarting the process.
        config.write_text(
            json.dumps(
                {
                    "workflow_depth": 70,
                    "context_limit_percent": 0,
                    "evidence_selection_mode": "pinned",
                }
            )
        )
        pinned = _extract_evidence_selection(query("Investigate audit architecture"))
        assert pinned["mode"] == "pinned"
        assert pinned["selected_band"] == "saver"
        config.write_text(json.dumps({"context_limit_percent": 0}))
        assert _extract_evidence_selection(query("saverneedle"))["mode"] == "pinned"
    finally:
        process.terminate()
        process.wait(timeout=5)


def test_native_continuity_cap_decouples_bootstrap_and_rejects_null(
    native_mcp_binary, tmp_path
):
    repo = tmp_path / "continuity-cap-repo"
    (repo / ".agents").mkdir(parents=True)
    runtime = tmp_path / "runtime"
    runtime.mkdir()
    (runtime / "conversation_insights.py").write_text(
        "import sys,json\na=sys.argv\n"
        'repo=bytes.fromhex(a[a.index("--repo-scope-hex")+1]).decode()\n'
        'maximum=int(a[a.index("--maximum-packet-bytes")+1])\n'
        'print(json.dumps({"packet_kind":"bounded_workspace_conversation_context",'
        '"repo_scope":repo,"observed_maximum_packet_bytes":maximum}))\n'
    )
    config = repo / ".agents" / "shield_config.json"
    process = _start_bound_native_process(
        native_mcp_binary,
        repo,
        tmp_path / "home",
        tmp_path / "index.bin",
        runtime_root=runtime,
    )

    def session():
        response = _request(
            process,
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {
                    "name": "begin_session",
                    "arguments": {"response_mode": "full", "repo_scope": str(repo)},
                },
            },
        )
        return response["result"]["content"][0]["text"]

    try:
        config.write_text(
            json.dumps(
                {"context_limit_percent": 0, "continuity_packet_max_bytes": 8192}
            )
        )
        result = json.loads(session())
        assert result["evidence_packet"]["max_bytes"] == 4096
        assert result["evidence_packet"]["continuity"]["max_bytes"] == 8192
        assert (
            result["conversation_context"]["packet"]["observed_maximum_packet_bytes"]
            == 8192
        )
        config.write_text(json.dumps({"context_limit_percent": 0}))
        result = json.loads(session())
        assert (
            result["conversation_context"]["packet"]["observed_maximum_packet_bytes"]
            == 4096
        )
        config.write_text(json.dumps({"continuity_packet_max_bytes": None}))
        assert "continuity_packet_max_bytes must be an integer" in session()
    finally:
        process.terminate()
        process.wait(timeout=5)


def test_native_liaison_bridge_preview_apply_reverse_and_scope(
    native_mcp_binary, tmp_path
):
    repo = tmp_path / "liaison-repo"
    repo.mkdir()
    foreign = tmp_path / "foreign"
    foreign.mkdir()
    sentinel = tmp_path / "shell-must-not-run"
    process = _start_bound_native_process(
        native_mcp_binary,
        repo,
        tmp_path / "home",
        tmp_path / "index.bin",
        runtime_root=REPO_ROOT,
    )

    def call(action, envelope, outer=None):
        response = _request(
            process,
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {
                    "name": "liaison_" + action,
                    "arguments": {
                        "repo_scope": str(outer or repo),
                        "request_json": json.dumps(envelope, ensure_ascii=False),
                    },
                },
            },
        )
        return response["result"]["content"][0]["text"]

    try:
        base = {"repo_scope": str(repo), "action": "inspect"}
        initial = json.loads(call("inspect", base))
        assert initial["state"] == "inactive"
        assert "operation_contract" not in initial
        contract = json.loads(call("inspect", {**base, "include_contract": True}))[
            "operation_contract"
        ]
        assert "start_session" in contract["operation_fields"]
        assert contract["attestations"]["owner_start_ack"] == "START LOCAL LIAISON"
        assert "repo_scope does not match" in call("inspect", base, foreign)
        assert "repo_scope does not match" in call("inspect", base, str(repo) + "/.")
        bad = json.loads(
            call("inspect", {"repo_scope": str(foreign), "action": "inspect"})
        )
        assert bad["success"] is False
        request = {
            "operation": "start_session",
            "session_id": "test-session",
            "actor": "codex",
            "client": "codex",
            "content_attestation": "STRUCTURED TASK AND EVIDENCE ONLY",
            "owner_start_ack": "START LOCAL LIAISON",
            "goal": f"Inspect café 🚀 $(touch {sentinel})",
        }
        preview = json.loads(
            call(
                "preview",
                {"repo_scope": str(repo), "action": "preview", "request": request},
            )
        )
        assert preview["success"] is True
        assert not (repo / ".agents/working/liaison-v1.json").exists()
        applied = json.loads(
            call(
                "apply",
                {
                    "preview": preview,
                    "repo_scope": str(repo),
                    "action": "apply",
                    "preview_ack": preview["preview_id"],
                },
            )
        )
        assert applied["success"] is True
        active = json.loads(call("inspect", base))
        assert active["state"] == "active"
        assert active["sessions"][0]["goal"] == request["goal"]
        reversed_result = json.loads(
            call(
                "reverse",
                {
                    "repo_scope": str(repo),
                    "action": "reverse",
                    "receipt_id": applied["receipt_id"],
                },
            )
        )
        assert reversed_result["success"] is True
        assert json.loads(call("inspect", base))["state"] == "inactive"
        assert not sentinel.exists()
        assert not (repo / ".agents/memory").exists()
        assert not (tmp_path / "index.bin").exists()
    finally:
        process.terminate()
        process.wait(timeout=5)


def test_native_liaison_missing_optional_module_is_unavailable(
    native_mcp_binary, tmp_path
):
    repo = tmp_path / "repo"
    repo.mkdir()
    runtime = tmp_path / "empty-runtime"
    runtime.mkdir()
    process = _start_bound_native_process(
        native_mcp_binary,
        repo,
        tmp_path / "home",
        tmp_path / "index.bin",
        runtime_root=runtime,
    )
    try:
        response = _request(
            process,
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {
                    "name": "liaison_inspect",
                    "arguments": {
                        "repo_scope": str(repo),
                        "request_json": json.dumps(
                            {"repo_scope": str(repo), "action": "inspect"}
                        ),
                    },
                },
            },
        )
        result = json.loads(response["result"]["content"][0]["text"])
        assert result["state"] == "unavailable"
        assert result["error"] == "liaison_module_unavailable"
    finally:
        process.terminate()
        process.wait(timeout=5)


@pytest.mark.parametrize(
    "code,scope_valid,expected",
    [
        ("source_snapshot_drift", True, "source_snapshot_drift"),
        (
            "conversation_packet_budget_insufficient",
            True,
            "conversation_packet_budget_insufficient",
        ),
        ("private secret", True, "conversation_packet_validation_failed"),
        ("catalogue_collision", False, "conversation_packet_validation_failed"),
        ("catalogue_lock_busy", True, "catalogue_lock_busy"),
        ("catalogue_lock_busy", False, "conversation_packet_validation_failed"),
    ],
)
def test_native_sampler_exposes_only_scoped_public_error_codes(
    native_mcp_binary, tmp_path, code, scope_valid, expected
):
    repo = tmp_path / "repo"
    repo.mkdir()
    runtime = tmp_path / "runtime"
    runtime.mkdir()
    (repo / ".agents").mkdir()
    (repo / ".agents/shield_config.json").write_text(
        json.dumps({"continuity_packet_max_bytes": 1024})
    )
    scope = str(repo) if scope_valid else str(tmp_path)
    packet = {
        "packet_kind": "bounded_workspace_conversation_error",
        "repo_scope": scope,
        "error_code": code,
    }
    (runtime / "conversation_insights.py").write_text(
        "import sys,json\nprint(" + repr(json.dumps(packet)) + ")\nsys.exit(2)\n"
    )
    process = _start_bound_native_process(
        native_mcp_binary,
        repo,
        tmp_path / "home",
        tmp_path / "index.bin",
        runtime_root=runtime,
    )
    try:
        response = _request(
            process,
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {
                    "name": "begin_session",
                    "arguments": {"repo_scope": str(repo)},
                },
            },
        )
        result = json.loads(response["result"]["content"][0]["text"])
        assert result["conversation_context"]["status"] == "unavailable"
        assert result["conversation_context"]["reason"] == expected
        assert len(json.dumps(result["conversation_context"]).encode()) <= 1024
        assert "packet" not in result["conversation_context"]
        assert "private secret" not in response["result"]["content"][0]["text"]
    finally:
        process.terminate()
        process.wait(timeout=5)


@pytest.mark.parametrize(
    "escaped,expected",
    [
        (r"\u00e9", "é"),
        (r"\ud83d\ude80", "🚀"),
        (r"\ud800", None),
        (r"\udc00", None),
        (r"\uZZZZ", None),
        (r"\u0000", None),
        (r"\u0001", None),
    ],
    ids=["bmp", "pair", "high-alone", "low-alone", "bad-hex", "nul", "control"],
)
def test_native_liaison_unicode_transport(
    native_mcp_binary, tmp_path, escaped, expected
):
    repo = tmp_path / "café-repo"
    repo.mkdir()
    process = _start_bound_native_process(
        native_mcp_binary,
        repo,
        tmp_path / "home",
        tmp_path / "index.bin",
        runtime_root=REPO_ROOT,
    )
    request = {
        "operation": "start_session",
        "session_id": "unicode-session",
        "actor": "codex",
        "client": "codex",
        "content_attestation": "STRUCTURED TASK AND EVIDENCE ONLY",
        "owner_start_ack": "START LOCAL LIAISON",
        "goal": "UNICODETOKEN",
    }
    envelope = {"repo_scope": str(repo), "action": "preview", "request": request}
    envelope_text = json.dumps(envelope, ensure_ascii=False)
    # Encode the outer MCP string separately to exercise the native opt-in
    # decoder, including malformed escapes that must never reach a mutation.
    literal = json.dumps(envelope_text).replace("UNICODETOKEN", escaped)
    line = (
        '{"jsonrpc":"2.0","id":1,"method":"tools/call","params":'
        '{"name":"liaison_preview","arguments":{"repo_scope":'
        + json.dumps(str(repo))
        + ',"request_json":'
        + literal
        + "}}}\n"
    )
    try:
        process.stdin.write(line)
        process.stdin.flush()
        response = json.loads(process.stdout.readline())
        text = response["result"]["content"][0]["text"]
        if escaped in {r"\ud800", r"\udc00", r"\uZZZZ"}:
            # Invalid outer JSON is rejected before sidecar or scoped state.
            assert expected is None
            assert response["result"]["isError"] is True
            assert (
                text == "Error: tools/call requires strict object params and arguments."
            )
            assert not (repo / ".agents").exists()
            return
        packet = json.loads(text)
        assert packet["repo_scope"] == str(repo)
        assert packet["success"] is (expected is not None)
        if expected is not None:
            assert packet["request"]["goal"] == expected
        _assert_only_native_consumer_ack(repo, "liaison_preview")
    finally:
        process.terminate()
        process.wait(timeout=5)


@pytest.mark.parametrize("source_lines,limit", [(150, 1024), (3, 128)])
def test_native_index_failed_write_preserves_prior_and_retry_succeeds(
    native_mcp_binary, tmp_path, source_lines, limit
):
    if os.name != "posix":
        pytest.skip("Controlled RLIMIT_FSIZE fault requires POSIX")
    import hashlib
    import signal

    resource = pytest.importorskip("resource")
    repo = tmp_path / "repo"
    repo.mkdir()
    source = repo / "fixture.py"
    source.write_text("def preserved_index_marker():\n    return 41\n")
    index = tmp_path / "cache" / "index.bin"
    env = dict(
        os.environ,
        GEM_CORE_INDEX_PATH=str(index),
        ANISGUARD_REPO_ROOT=str(repo),
        ANISGUARD_HELA_MODE="off",
    )
    command = [str(native_mcp_binary), "index", str(repo)]
    initial = subprocess.run(
        command, cwd=repo, env=env, capture_output=True, text=True, timeout=30
    )
    assert initial.returncode == 0, initial.stderr
    prior = index.read_bytes()
    prior_hash = hashlib.sha256(prior).hexdigest()
    # Neighboring occupied staging paths are never cleanup authority.
    occupied = index.parent / (index.name + ".tmp.preexisting")
    occupied.mkdir()
    sentinel = occupied / "index"
    sentinel.write_bytes(b"unowned staging bytes")

    def query(marker):
        result = subprocess.run(
            [str(native_mcp_binary), "query", marker],
            cwd=repo,
            env=env,
            capture_output=True,
            text=True,
            timeout=30,
        )
        assert result.returncode == 0, result.stderr
        return result.stdout

    assert "preserved_index_marker" in query("preserved_index_marker")
    source.write_text(
        "def replacement_index_marker():\n    return 42\n"
        + "".join(
            f"# bounded_write_probe_{i:03d} " + "abcdefghij" * 8 + "\n"
            for i in range(source_lines)
        )
    )

    def limited_writer():
        signal.signal(signal.SIGXFSZ, signal.SIG_IGN)
        resource.setrlimit(resource.RLIMIT_FSIZE, (limit, limit))

    failed = subprocess.run(
        command,
        cwd=repo,
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
        preexec_fn=limited_writer,
    )
    assert failed.returncode != 0
    assert "Failed to complete index file write" in failed.stderr
    assert "Failed to replace index safely" in failed.stderr
    assert "Index successfully saved" not in failed.stdout
    assert index.read_bytes() == prior
    assert hashlib.sha256(index.read_bytes()).hexdigest() == prior_hash
    assert "preserved_index_marker" in query("preserved_index_marker")
    assert list(index.parent.glob(index.name + ".tmp.*")) == [occupied]
    assert sentinel.read_bytes() == b"unowned staging bytes"

    retry = subprocess.run(
        command, cwd=repo, env=env, capture_output=True, text=True, timeout=30
    )
    assert retry.returncode == 0, retry.stderr
    assert index.read_bytes() != prior
    assert "replacement_index_marker" in query("replacement_index_marker")
    assert list(index.parent.glob(index.name + ".tmp.*")) == [occupied]
    assert sentinel.read_bytes() == b"unowned staging bytes"


@pytest.mark.parametrize("invalid_field", ["packet_kind", "repo_scope"])
def test_native_liaison_validates_outer_response_fields(
    native_mcp_binary, tmp_path, invalid_field
):
    repo = tmp_path / "repo"
    repo.mkdir()
    runtime = tmp_path / "runtime"
    runtime.mkdir()
    packet = {
        "nested": {
            "packet_kind": "bounded_repository_liaison",
            "repo_scope": str(repo),
        },
        "packet_kind": "bounded_repository_liaison",
        "repo_scope": str(repo),
        "success": True,
    }
    packet[invalid_field] = "foreign"
    (runtime / "liaison.py").write_text("print(" + repr(json.dumps(packet)) + ")\n")
    process = _start_bound_native_process(
        native_mcp_binary,
        repo,
        tmp_path / "home",
        tmp_path / "index.bin",
        runtime_root=runtime,
    )
    try:
        response = _request(
            process,
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {
                    "name": "liaison_inspect",
                    "arguments": {
                        "repo_scope": str(repo),
                        "request_json": json.dumps(
                            {
                                "repo_scope": str(repo),
                                "action": "inspect",
                            }
                        ),
                    },
                },
            },
        )
        refused = json.loads(response["result"]["content"][0]["text"])
        assert refused["repo_scope"] == str(repo)
        assert refused["success"] is False
        assert refused["error"] == "liaison_packet_validation_failed"
        assert "nested" not in refused
        _assert_only_native_consumer_ack(repo, "liaison_inspect")
    finally:
        process.terminate()
        process.wait(timeout=5)


@pytest.mark.parametrize(
    "symbol",
    (
        "sanitizeAuthorizationHeader",
        "sanitize_authorization_header",
        "sanitize authorization header",
    ),
)
def test_native_identifier_case_and_path_topic_collision(
    native_mcp_binary, tmp_path, symbol
):
    repo = tmp_path / "identifier-repo"
    (repo / ".agents").mkdir(parents=True)
    (repo / ".agents/shield_config.json").write_text(
        json.dumps({"context_limit_percent": 0}), encoding="utf-8"
    )
    (repo / "security").mkdir()
    source = repo / "security/sanitize_authorization_header.py"
    source.write_text(
        "# unrelated opening\n" * 80
        + "def sanitize_authorization_header(value):\n"
        + "    return 'CURRENT_SCRUBBER_BODY'\n",
        encoding="utf-8",
    )
    (repo / "caller.py").write_text(
        "from security import sanitize_authorization_header\n"
        "CALLER_REQUIRED_BODY = True\n",
        encoding="utf-8",
    )
    process = _start_bound_native_process(
        native_mcp_binary,
        repo,
        tmp_path / "home",
        tmp_path / "index.bin",
        hela_process_mode="off",
    )
    try:

        def query(text):
            return _request(
                process,
                {
                    "jsonrpc": "2.0",
                    "id": 2,
                    "method": "tools/call",
                    "params": {
                        "name": "query_memory",
                        "arguments": {
                            "repo_scope": str(repo),
                            "query": text,
                            "tier": "source",
                            "retrieval_mode": "lexical",
                        },
                    },
                },
            )["result"]["content"][0]["text"]

        ordinary = query(symbol)
        assert "CURRENT_SCRUBBER_BODY" in ordinary
        assert "CALLER_REQUIRED_BODY" in ordinary
        # The named path consumes no topic terms. Mixed path case is resolved
        # independently; the late body must be selected by the original symbol.
        qualified = query("In SECURITY/SANITIZE_AUTHORIZATION_HEADER.PY " + symbol)
        assert "CURRENT_SCRUBBER_BODY" in qualified
        assert "CALLER_REQUIRED_BODY" not in qualified
        assert "### Evidence:" in qualified
        assert qualified.count("### Evidence:") == 1
        locator = query("Open SECURITY/SANITIZE_AUTHORIZATION_HEADER.PY:81")
        assert "CURRENT_SCRUBBER_BODY" in locator
    finally:
        process.terminate()
        process.wait(timeout=5)


def test_native_pinned_donor_source_role_keeps_reference_availability(
    native_mcp_binary, tmp_path
):
    repo = tmp_path / "donor-repo"
    (repo / ".agents").mkdir(parents=True)
    (repo / ".agents/shield_config.json").write_text(
        json.dumps({"context_limit_percent": 0}), encoding="utf-8"
    )
    donor = repo / "docs/research/reference-source-20261010/openclaw/index.ts"
    donor.parent.mkdir(parents=True)
    donor.write_text(
        "export const memoryFlush = 'UPSTREAM_REFERENCE_MARKER';\n",
        encoding="utf-8",
    )
    license_path = donor.parent / "LICENSE"
    license_path.write_text("Preserved upstream license fixture.\n", encoding="utf-8")
    provenance = donor.parent / "fetch-receipt.json"
    provenance.write_text('{"source":"pinned upstream fixture"}\n', encoding="utf-8")
    for name in ("consumer.ts", "backend.py"):
        (repo / name).write_text(
            "# memoryFlush current implementation marker\n", encoding="utf-8"
        )
    before = {path: path.read_bytes() for path in (donor, license_path, provenance)}
    process = _start_bound_native_process(
        native_mcp_binary,
        repo,
        tmp_path / "home",
        tmp_path / "index.bin",
        hela_process_mode="off",
    )
    try:

        def query(text):
            return _request(
                process,
                {
                    "jsonrpc": "2.0",
                    "id": 2,
                    "method": "tools/call",
                    "params": {
                        "name": "query_memory",
                        "arguments": {
                            "repo_scope": str(repo),
                            "query": text,
                            "tier": "source",
                            "retrieval_mode": "lexical",
                        },
                    },
                },
            )["result"]["content"][0]["text"]

        packet = query("memoryFlush")
        assert "consumer.ts`" in packet and "backend.py`" in packet
        assert "UPSTREAM_REFERENCE_MARKER" not in packet
        explicit = query(
            "Open docs/research/reference-source-20261010/openclaw/index.ts"
        )
        assert "UPSTREAM_REFERENCE_MARKER" in explicit
        assert "document role external_material" in explicit
        assert "document role implementation_source" not in explicit
        assert {path: path.read_bytes() for path in before} == before
    finally:
        process.terminate()
        process.wait(timeout=5)


@pytest.mark.parametrize(
    "associated_path",
    (
        "hidden_route.py",
        "docs/research/reference-source-20261010/peer/index.ts",
    ),
)
def test_native_association_allocation_survives_dense_results_and_role_safeguards(
    native_mcp_binary, tmp_path, associated_path
):
    repo = tmp_path / "association-allocation-repo"
    (repo / ".agents").mkdir(parents=True)
    (repo / ".agents/shield_config.json").write_text(
        json.dumps({"context_limit_percent": 0}), encoding="utf-8"
    )
    cue = repo / "cue.py"
    cue.write_text(
        "def orion_destination():\n"
        "    return 'bridge calibration DIRECT_REQUIRED "
        "orion destination orion destination'\n",
        encoding="utf-8",
    )
    associated = repo / associated_path
    associated.parent.mkdir(parents=True, exist_ok=True)
    associated.write_text(
        "# bridge calibration ASSOCIATED_TARGET_MARKER\n", encoding="utf-8"
    )
    index = tmp_path / "index.bin"
    state_path = repo / ".agents/anisguard-hela-state-v2.txt"

    def query(process, text, mode="associative"):
        packet = _request(
            process,
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "tools/call",
                "params": {
                    "name": "query_memory",
                    "arguments": {
                        "repo_scope": str(repo),
                        "query": text,
                        "tier": "source",
                        "retrieval_mode": mode,
                    },
                },
            },
        )["result"]["content"][0]["text"]
        assert len(packet.encode()) <= 8704
        return packet

    process = _start_bound_native_process(
        native_mcp_binary, repo, tmp_path / "home", index, hela_process_mode="learn"
    )
    try:
        for _ in range(6):
            query(process, "bridge calibration")
    finally:
        process.terminate()
        process.wait(timeout=5)
    # More candidates than Saver's examination/focus limits: allocation must
    # survive both sorts, not just work in a sparse two-file graph.
    for i in range(18):
        (repo / f"direct_{i}.py").write_text(
            f"# orion destination direct competitor {i}\n", encoding="utf-8"
        )
    state_before = state_path.read_bytes()
    process = _start_bound_native_process(
        native_mcp_binary,
        repo,
        tmp_path / "home",
        index,
        hela_process_mode="read_only",
    )
    try:
        lexical = query(process, "orion destination", "lexical")
        dual = query(process, "orion destination")
        assert "ASSOCIATED_TARGET_MARKER" not in lexical
        assert "retrieval path direct-bm25" in dual
        if associated_path == "hidden_route.py":
            assert "ASSOCIATED_TARGET_MARKER" in dual
            assert "path associative" in dual
            assert "activated by" in dual
        else:
            # A learned donor/reference distractor never receives the reserved
            # slot ahead of available current direct source.
            assert "ASSOCIATED_TARGET_MARKER" not in dual
            assert "lifecycle/role safeguards" in dual
        explicit = query(process, "Open cue.py orion destination")
        assert "DIRECT_REQUIRED" in explicit
        assert "ASSOCIATED_TARGET_MARKER" not in explicit
        absent = query(process, "quuxadecimal zonkify")
        assert "### Evidence:" not in absent
        assert "ASSOCIATED_TARGET_MARKER" not in absent
        assert state_path.read_bytes() == state_before
        # Changed-body associations cannot reuse a learned node's content ID.
        associated.write_text("# CHANGED_UNRELATED_ASSOCIATED_BODY\n", encoding="utf-8")
        changed = query(process, "orion destination")
        assert "CHANGED_UNRELATED_ASSOCIATED_BODY" not in changed
        assert "retrieval path associative" not in changed
    finally:
        process.terminate()
        process.wait(timeout=5)


@pytest.mark.parametrize(
    "mutation",
    (
        "same_size_preserved_mtime",
        "replacement_preserved_mtime",
        "backdated_addition",
        "deletion",
        "empty_to_filled",
    ),
)
def test_native_index_content_identity_detects_mtime_invisible_changes(
    native_mcp_binary, tmp_path, mutation
):
    repo = tmp_path / "freshness-repo"
    (repo / ".agents").mkdir(parents=True)
    source = repo / "source.py"
    old_body = "def amber_body():\n    return 'AMBER_BODY'\n"
    new_body = "def cobal_body():\n    return 'COBAL_BODY'\n"
    assert len(old_body) == len(new_body)
    source.write_text(
        "" if mutation == "empty_to_filled" else old_body, encoding="utf-8"
    )
    (repo / "unchanged.py").write_text("# unchanged control\n", encoding="utf-8")
    index = tmp_path / "index.bin"
    process = _start_bound_native_process(
        native_mcp_binary, repo, tmp_path / "home", index, hela_process_mode="off"
    )
    try:

        def query(text):
            return _request(
                process,
                {
                    "jsonrpc": "2.0",
                    "id": 2,
                    "method": "tools/call",
                    "params": {
                        "name": "query_memory",
                        "arguments": {
                            "repo_scope": str(repo),
                            "query": text,
                            "tier": "source",
                            "retrieval_mode": "lexical",
                        },
                    },
                },
            )["result"]["content"][0]["text"]

        query("amber body")
        assert "[SOURCE_IDENTITIES_V1]" in index.read_text(encoding="utf-8")
        before_stat = source.stat()
        before_index = index.read_bytes()
        if mutation == "replacement_preserved_mtime":
            replacement = repo / ".replacement"
            replacement.write_text(new_body, encoding="utf-8")
            os.utime(replacement, ns=(before_stat.st_atime_ns, before_stat.st_mtime_ns))
            replacement.replace(source)
        elif mutation == "backdated_addition":
            source = repo / "added.py"
            source.write_text(new_body, encoding="utf-8")
            os.utime(source, ns=(1_000_000_000, 1_000_000_000))
        elif mutation == "deletion":
            source.unlink()
        else:
            source.write_text(new_body, encoding="utf-8")
            os.utime(source, ns=(before_stat.st_atime_ns, before_stat.st_mtime_ns))
        if mutation == "deletion":
            packet = query("Open source.py")
            assert "AMBER_BODY" not in packet
            assert "### Evidence:" not in packet
            assert "source.py" not in index.read_text(encoding="utf-8")
        else:
            packet = query("Open " + source.name)
            assert "COBAL_BODY" in packet
            assert "AMBER_BODY" not in packet
            ranked = query("cobalBody")
            assert "COBAL_BODY" in ranked
            assert index.read_bytes() != before_index
        stable = index.read_bytes()
        query("unchanged control")
        assert index.read_bytes() == stable
    finally:
        process.terminate()
        process.wait(timeout=5)


def test_native_index_source_fidelity_and_legacy_manifest_rebuild(
    native_mcp_binary, tmp_path
):
    repo = tmp_path / "source-fidelity-repo"
    (repo / ".agents").mkdir(parents=True)
    source = repo / "escapes.py"
    raw = (
        "def literal_escape():\r\n"
        "    return '\\n', '\\\\n', 'Unicode café 日本語', 'C:\\new'\r\n"
    ).encode("utf-8")
    source.write_bytes(raw)
    index = tmp_path / "index.bin"
    for run in range(2):
        process = _start_bound_native_process(
            native_mcp_binary,
            repo,
            tmp_path / "home",
            index,
            hela_process_mode="off",
        )
        try:
            payload = _request(
                process,
                {
                    "jsonrpc": "2.0",
                    "id": 2,
                    "method": "tools/call",
                    "params": {
                        "name": "query_memory",
                        "arguments": {
                            "response_mode": "full",
                            "repo_scope": str(repo),
                            "query": "Open escapes.py",
                            "tier": "source",
                            "retrieval_mode": "lexical",
                        },
                    },
                },
            )["result"]["content"][0]["text"]
            assert "return '\\n', '\\\\n', 'Unicode café 日本語', 'C:\\new'" in payload
            serialized = index.read_text(encoding="utf-8")
            assert "[CONTENT_V2]" in serialized
            assert "[SOURCE_IDENTITIES_V1]" in serialized
            if run == 0:
                # Old indexes had no complete source identities. A new process
                # must rebuild one rather than bless unbound legacy chunks.
                index.write_text(
                    serialized.split("[SOURCE_IDENTITIES_V1]", 1)[0], encoding="utf-8"
                )
        finally:
            process.terminate()
            process.wait(timeout=5)
    assert source.read_bytes() == raw


@pytest.mark.parametrize("correction", ("unique", "ambiguous", "history"))
@pytest.mark.parametrize("evidence_percent", (0, 50))
@pytest.mark.parametrize("response_mode", ("full", "compact"))
def test_native_association_reservation_preserves_memory_correction_safety(
    native_mcp_binary, tmp_path, correction, evidence_percent, response_mode
):
    repo = tmp_path / "associated-correction-repo"
    memory = repo / ".agents/memory"
    memory.mkdir(parents=True)
    (repo / ".agents/shield_config.json").write_text(
        json.dumps({"context_limit_percent": evidence_percent}), encoding="utf-8"
    )
    (repo / "cue.py").write_text(
        "def orion_destination():\n"
        "    return 'bridge calibration orion destination "
        "orion destination DIRECT_FACT'\n",
        encoding="utf-8",
    )
    old_record = (
        "# Episodic Memory\n### Old rule\n- Memory-id: old-rule\n"
        "- Temporal-status: active\n- Summary: bridge calibration OBSOLETE_ASSOC_RULE\n"
    )
    episodes = memory / "episodic_memory.md"
    episodes.write_text(old_record, encoding="utf-8")
    index = tmp_path / "index.bin"
    state_path = repo / ".agents/anisguard-hela-state-v2.txt"

    def query(process, text, tier="all"):
        packet = _request(
            process,
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "tools/call",
                "params": {
                    "name": "query_memory",
                    "arguments": {
                        "response_mode": response_mode,
                        "repo_scope": str(repo),
                        "query": text,
                        "tier": tier,
                        "retrieval_mode": "associative",
                    },
                },
            },
        )["result"]["content"][0]["text"]
        assert len(packet.encode()) <= (8704 if evidence_percent == 0 else 49664)
        if response_mode == "compact":
            transport = packet
            packet = json.loads(transport)["packet"]
            selection = _extract_evidence_selection(packet)
            assert (
                len(transport.encode("utf-8")) <= selection["selected_max_bytes"] + 512
            )
            assert packet.count("```") % 2 == 0
        return packet

    process = _start_bound_native_process(
        native_mcp_binary,
        repo,
        tmp_path / "home",
        index,
        hela_process_mode="learn",
    )
    try:
        for _ in range(6):
            query(process, "bridge calibration")
    finally:
        process.terminate()
        process.wait(timeout=5)
    replacement = (
        "### Current rule\n- Memory-id: current-rule\n"
        "- Temporal-status: active\n- Supersedes: old-rule\n"
        "- Summary: CURRENT_ASSOC_CORRECTION. Do not follow the obsolete rule.\n"
    )
    if correction == "ambiguous":
        replacement += (
            "### Conflicting rule\n- Memory-id: conflicting-rule\n"
            "- Temporal-status: active\n- Supersedes: old-rule\n"
            "- Summary: CONFLICTING_CORRECTION\n"
        )
    episodes.write_text(old_record + replacement, encoding="utf-8")
    for i in range(18):
        (repo / f"direct_{i}.py").write_text(
            "# orion destination direct competitor\n", encoding="utf-8"
        )
    state_before = state_path.read_bytes()
    process = _start_bound_native_process(
        native_mcp_binary,
        repo,
        tmp_path / "home",
        index,
        hela_process_mode="read_only",
    )
    try:
        packet = query(
            process,
            "orion destination" + (" history" if correction == "history" else ""),
        )
        assert "DIRECT_FACT" in packet
        if correction == "unique":
            if evidence_percent == 50:
                assert "CURRENT_ASSOC_CORRECTION" in packet
                assert "Do not follow the obsolete rule." in packet
            else:
                # Saver can preserve a correction pointer without delivering
                # its facts. Expansion must address only the current record.
                assert 'record "current-rule"' in packet
                expanded = _request(
                    process,
                    {
                        "jsonrpc": "2.0",
                        "id": 3,
                        "method": "tools/call",
                        "params": {
                            "name": "read_file_chunk",
                            "arguments": {
                                "repo_scope": str(repo),
                                "filepath": str(episodes),
                                "start_line": 6,
                                "end_line": 10,
                            },
                        },
                    },
                )["result"]["content"][0]["text"]
                assert "CURRENT_ASSOC_CORRECTION" in expanded
                assert "Do not follow the obsolete rule." in expanded
                assert "OBSOLETE_ASSOC_RULE" not in expanded
            assert "correction-reference" in packet
            assert "activated by" in packet
            assert "OBSOLETE_ASSOC_RULE" not in packet
        elif correction == "ambiguous":
            assert "OBSOLETE_ASSOC_RULE" not in packet
            assert "CURRENT_ASSOC_CORRECTION" not in packet
            assert "CONFLICTING_CORRECTION" not in packet
            assert "current correction is unresolved" in packet
        else:
            # Two focus slots cannot hold the required direct source plus an
            # indivisible historical/correction pair. Old facts fail closed.
            assert "OBSOLETE_ASSOC_RULE" not in packet
            if evidence_percent == 0:
                assert packet.count("### Evidence:") <= 2
        assert state_path.read_bytes() == state_before
    finally:
        process.terminate()
        process.wait(timeout=5)


@pytest.mark.parametrize("fail_refresh", (False, True))
def test_native_cached_refresh_preserves_legacy_graph_and_refuses_failed_save(
    native_mcp_binary, tmp_path, fail_refresh
):
    repo = tmp_path / "graph-refresh-repo"
    repo.mkdir()
    source = repo / "fixture.py"
    source.write_text("def fixtureBody():\n    return 'AMBER_BODY'\n", encoding="utf-8")
    index = tmp_path / "cache/index.bin"
    env = dict(os.environ, GEM_CORE_INDEX_PATH=str(index))
    built = subprocess.run(
        [str(native_mcp_binary), "index", str(repo)],
        cwd=repo,
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert built.returncode == 0, built.stderr

    def graph_bounds(lines):
        offset = 3 + int(lines[2])
        offset += 1 + int(lines[offset])
        return offset, offset + 1 + 3 * int(lines[offset])

    lines = index.read_text(encoding="utf-8").splitlines(keepends=True)
    start, end = graph_bounds(lines)
    strong = (str(source), str(repo / "café.py"))
    weak = (str(source), str(repo / "weak.py"))
    lines[start:end] = [
        "2\n",
        *(value + "\n" for value in strong),
        "0.2\n",
        *(value + "\n" for value in weak),
        "0.05\n",
    ]
    index.write_text("".join(lines), encoding="utf-8")

    def legacy_graph():
        stored = index.read_text(encoding="utf-8").splitlines()
        first, last = graph_bounds(stored)
        return {
            (stored[i], stored[i + 1]): float(stored[i + 2])
            for i in range(first + 1, last, 3)
        }

    process = _start_bound_native_process(
        native_mcp_binary, repo, tmp_path / "home", index, hela_process_mode="off"
    )
    try:

        def query():
            return _request(
                process,
                {
                    "jsonrpc": "2.0",
                    "id": 2,
                    "method": "tools/call",
                    "params": {
                        "name": "query_memory",
                        "arguments": {
                            "repo_scope": str(repo),
                            "query": "Open fixture.py",
                            "tier": "source",
                            "retrieval_mode": "lexical",
                        },
                    },
                },
            )["result"]["content"][0]["text"]

        assert "AMBER_BODY" in query()
        assert legacy_graph() == {strong: 0.2, weak: 0.05}
        before = source.stat()
        source.write_text(
            "def fixtureBody():\n    return 'COBAL_BODY'\n", encoding="utf-8"
        )
        os.utime(source, ns=(before.st_atime_ns, before.st_mtime_ns))
        if fail_refresh:
            prior = index.with_name("preserved-prior.bin")
            index.replace(prior)
            index.mkdir()
            sentinel = index / "unowned"
            sentinel.write_bytes(b"preserved occupied destination")
            refused = query()
            assert "Error loading scoped index" in refused
            assert "AMBER_BODY" not in refused
            assert "COBAL_BODY" not in refused
            assert sentinel.read_bytes() == b"preserved occupied destination"
            index.replace(index.with_name("preserved-occupied-destination"))
            prior.replace(index)
        current = query()
        assert "COBAL_BODY" in current
        assert "AMBER_BODY" not in current
        assert legacy_graph() == {strong: pytest.approx(0.19)}
        saved = index.read_bytes()
        assert "COBAL_BODY" in query()
        assert index.read_bytes() == saved
    finally:
        process.terminate()
        process.wait(timeout=5)


def test_compact_query_bounds_full_envelope_with_long_scope(
    native_mcp_binary, tmp_path
):
    repo = tmp_path / "long-root"
    for depth in range(5):
        repo /= f"scope-{depth}-" + "a" * 55
    (repo / ".agents").mkdir(parents=True)
    (repo / ".agents/shield_config.json").write_text(
        json.dumps(
            {
                "context_limit_percent": 0,
                "retrieval_mode": "lexical",
            }
        )
    )
    markers = []
    for index in range(2):
        marker = f"unique-return-value-{index + 47}"
        markers.append(marker)
        (repo / f"engine{index}.py").write_text(
            f"def budgetneedle{index}():\n    return {marker!r}\n"
            + "".join(
                f'# budgetneedle detail {line} quoted "evidence" café\n'
                for line in range(200)
            ),
            encoding="utf-8",
        )
    process = _start_bound_native_process(
        native_mcp_binary,
        repo,
        tmp_path / "home",
        tmp_path / "long-root-index.bin",
        hela_process_mode="off",
    )
    try:
        session = _request(
            process,
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "tools/call",
                "params": {
                    "name": "begin_session",
                    "arguments": {
                        "repo_scope": str(repo),
                        "response_mode": "full",
                    },
                },
            },
        )
        cap = json.loads(session["result"]["content"][0]["text"])["evidence_packet"][
            "max_response_bytes"
        ]
        response = _request(
            process,
            {
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {
                    "name": "query_memory",
                    "arguments": {
                        "repo_scope": str(repo),
                        "query": "budgetneedle0",
                        "tier": "source",
                        "retrieval_mode": "lexical",
                        "response_mode": "compact",
                    },
                },
            },
        )
        text = response["result"]["content"][0]["text"]
        assert len(text.encode("utf-8")) <= cap
        packet = json.loads(text)
        assert "response_contract" in packet
        evidence = packet["packet"]
        assert any(marker in evidence for marker in markers)
        assert packet["packet_bytes"] == len(evidence.encode("utf-8"))
        assert (
            packet["packet_sha256"]
            == hashlib.sha256(evidence.encode("utf-8")).hexdigest()
        )
        assert packet["accounting"]["payload_utf8_bytes"] == len(text.encode("utf-8"))
    finally:
        process.terminate()
        process.wait(timeout=5)


def test_compact_query_retains_usable_gap_continuation(native_mcp_binary, tmp_path):
    repo = tmp_path / "compact-gap-repo"
    (repo / ".agents").mkdir(parents=True)
    (repo / ".agents/shield_config.json").write_text(
        json.dumps(
            {
                "context_limit_percent": 0,
                "workflow_depth": 70,
            }
        ),
        encoding="utf-8",
    )
    (repo / "engine.py").write_text(
        "def amber_scope():\n    return 'CURRENT_SOURCE_FACT'\n",
        encoding="utf-8",
    )
    process = _start_bound_native_process(
        native_mcp_binary,
        repo,
        tmp_path / "home",
        tmp_path / "index.bin",
        hela_process_mode="off",
    )
    try:

        def query(arguments):
            response = _request(
                process,
                {
                    "jsonrpc": "2.0",
                    "id": 2,
                    "method": "tools/call",
                    "params": {
                        "name": "query_memory",
                        "arguments": {
                            "repo_scope": str(repo),
                            "query": "Find amber scope",
                            "tier": "source",
                            "retrieval_mode": "lexical",
                            "response_mode": "compact",
                            **arguments,
                        },
                    },
                },
            )
            text = response["result"]["content"][0]["text"]
            assert len(text.encode("utf-8")) <= 4608
            return json.loads(text)["packet"]

        preliminary = query({})
        plan = _extract_query_decomposition(preliminary)
        gap = _extract_evidence_gap_plan(preliminary)
        question = plan["questions"][0]
        assert question["id"]
        assert question["text"] == "Find amber scope"
        assert question["provenance"]["source"] == "caller_query"
        assert question["provenance"]["locator"]
        assert "CURRENT_SOURCE_FACT" in preliminary
        opened = query(
            {
                "preliminary_query_id": gap["preliminary_query_id"],
                "gap_source_question_id": plan["questions"][0]["id"],
                "gap_query": "Inspect engine.py amber scope",
                "gap_reason": "Need the exact implementation after the first packet.",
                "gap_cycle": 1,
            }
        )
        opened_gap = _extract_evidence_gap_plan(opened)
        assert opened_gap["status"] == "opened"
        assert opened_gap["retrieval_performed"] is True
        assert opened_gap["extra_retrieval_count"] == 1
        assert "CURRENT_SOURCE_FACT" in opened
    finally:
        process.terminate()
        process.wait(timeout=5)
