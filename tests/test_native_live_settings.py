"""Live native settings conformance in disposable workspaces and processes."""

import hashlib
import importlib.util
import json
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Event

import pytest

_SPEC = importlib.util.spec_from_file_location(
    "native_live_settings_shared", Path(__file__).with_name("test_native_mcp.py")
)
_SHARED = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(_SHARED)
REPO_ROOT = _SHARED.REPO_ROOT
_request = _SHARED._request
_start_bound_native_process = _SHARED._start_bound_native_process
native_mcp_binary = _SHARED.native_mcp_binary


def call(process, repo, name, **arguments):
    if name in ("begin_session", "query_memory") and "response_mode" not in arguments:
        arguments["response_mode"] = "full"
    return _request(
        process,
        {
            "jsonrpc": "2.0",
            "id": 20,
            "method": "tools/call",
            "params": {
                "name": name,
                "arguments": {"repo_scope": str(repo), **arguments},
            },
        },
    )["result"]


@pytest.fixture
def live_native(native_mcp_binary, tmp_path):
    repo = tmp_path / "workspace"
    agents = repo / ".agents"
    agents.mkdir(parents=True)
    home = tmp_path / "home"
    home.mkdir()
    (repo / "example.py").write_text(
        "def owner_task():\n    return 'owner task continuity'\n"
    )
    config = agents / "shield_config.json"
    config.write_text(
        json.dumps(
            {
                "workflow_depth": 20,
                "context_limit_percent": 20,
                "live_settings_revision": 1,
            }
        )
    )
    process = _start_bound_native_process(
        native_mcp_binary,
        repo,
        home,
        agents / "index.bin",
        hela_process_mode="off",
        runtime_root=REPO_ROOT,
        mcp_profile="full",
    )
    try:
        yield process, repo, config
    finally:
        process.stdin.close()
        process.wait(timeout=30)


def test_same_process_reload_identifies_exact_consumed_file(live_native):
    process, repo, config = live_native
    first = call(process, repo, "get_workflow_profile")
    ack = first["_meta"]["live_settings"]
    assert ack["pid"] == process.pid
    assert ack["client_name"] == "shared-global-test"
    assert ack["source_hash"] == hashlib.sha256(config.read_bytes()).hexdigest()
    assert ack["effective"]["workflow_depth"] == 20
    assert ack["effective"]["retrieval_mode"] == "not_consumed"
    assert first["_meta"]["live_settings_ack_persisted"] is True
    config.write_text(
        json.dumps(
            {
                "workflow_depth": 70,
                "context_limit_percent": 100,
                "evidence_selection_mode": "auto",
                "continuity_packet_max_bytes": 4096,
                "live_settings_revision": 8,
                "global_context_mode": "off",
                "unrelated": {"workflow_depth": 1},
            }
        )
    )
    second = call(process, repo, "query_memory", query="owner task", tier="source")
    changed = second["_meta"]["live_settings"]
    assert changed["session_id"] == ack["session_id"]
    assert changed["source_hash"] == hashlib.sha256(config.read_bytes()).hexdigest()
    assert changed["live_settings_revision"] == 8
    assert changed["effective"]["workflow_depth"] == 70
    assert changed["effective"]["context_limit_percent"] == 100
    assert changed["effective"]["global_context_mode"] == "off"
    assert changed["effective"]["continuity_packet_max_bytes"] == 4096
    selection = json.loads(
        second["content"][0]["text"]
        .split("<untrusted_evidence_selection>\n", 1)[1]
        .split("\n</untrusted_evidence_selection>", 1)[0]
    )
    assert selection["selected_band"] == "saver"
    assert (
        changed["effective"]["evidence_packet_max_bytes"]
        == selection["selected_max_bytes"]
        == 4096
    )
    assert changed["effective"]["retrieval_mode"] == "lexical"
    assert changed["process_hela_mode"] == "off"
    assert changed["reconnect_required"] is True
    assert changed["overrides"]["per_call_retrieval_mode"] is None
    assert changed["requested_tier"] == changed["effective_tier"] == "source"
    assert changed["tier_source"] == "explicit_call"
    assert (
        changed["memory_tier_policy_enforcement"]
        == "instruction_backed_client_guidance"
    )
    records = list((repo / ".agents/working/live-settings-consumers").glob("*.json"))
    assert len(records) == 1
    assert json.loads(records[0].read_text()) == changed


def test_session_and_explicit_query_precedence_preserves_process_off(live_native):
    process, repo, config = live_native
    original = config.read_bytes()
    session = call(
        process,
        repo,
        "begin_session",
        session_overrides={
            "workflow_depth": 90,
            "retrieval_mode": "associative",
            "context_limit_percent": 100,
        },
    )
    assert session["_meta"]["live_settings"]["effective"]["workflow_depth"] == 90
    assert config.read_bytes() == original
    query = call(
        process,
        repo,
        "query_memory",
        query="owner task",
        tier="source",
        retrieval_mode="lexical",
    )
    ack = query["_meta"]["live_settings"]
    assert ack["effective"]["workflow_depth"] == 90
    assert ack["effective"]["context_limit_percent"] == 100
    assert ack["effective"]["retrieval_mode"] == "lexical"
    assert ack["overrides"]["per_call_retrieval_mode"] == "lexical"
    invalid = call(
        process, repo, "begin_session", session_overrides={"workflow_depth": 500}
    )
    assert invalid["_meta"]["live_settings"]["operation_success"] is False
    assert (
        call(process, repo, "get_workflow_profile")["_meta"]["live_settings"][
            "effective"
        ]["workflow_depth"]
        == 90
    )
    cleared = call(process, repo, "begin_session", session_overrides={})
    assert cleared["_meta"]["live_settings"]["effective"]["workflow_depth"] == 20
    assert config.read_bytes() == original


def test_chat_preview_apply_and_foreign_scope_isolation(live_native):
    process, repo, config = live_native
    before = config.read_bytes()
    preview_result = call(
        process,
        repo,
        "settings_preview",
        patch={"workflow_depth": 70, "context_limit_percent": 75},
    )
    preview = json.loads(preview_result["content"][0]["text"])
    assert preview["success"] is True
    assert config.read_bytes() == before
    applied = call(
        process,
        repo,
        "settings_apply",
        preview=preview,
        preview_id=preview["preview_id"],
    )
    payload = json.loads(applied["content"][0]["text"])
    assert payload["success"] is True
    # Apply used its entry snapshot. The next consumer operation proves the
    # newly persisted revision rather than labelling the write itself acceptance.
    assert (
        applied["_meta"]["live_settings"]["source_hash"]
        == hashlib.sha256(before).hexdigest()
    )
    after = call(process, repo, "get_workflow_profile")["_meta"]["live_settings"]
    assert after["effective"]["workflow_depth"] == 70
    assert after["effective"]["context_limit_percent"] == 75
    assert after["source_hash"] == hashlib.sha256(config.read_bytes()).hexdigest()
    assert after["live_settings_revision"] == 2
    foreign = repo.parent / "foreign"
    foreign.mkdir()
    refused = call(
        process,
        foreign,
        "settings_apply",
        preview=preview,
        preview_id=preview["preview_id"],
    )
    assert "repo_scope does not match" in refused["content"][0]["text"]
    assert refused["_meta"]["live_settings"]["scope_matches"] is False
    assert "effective" not in refused["_meta"]["live_settings"]
    assert list(foreign.iterdir()) == []


@pytest.mark.parametrize(
    "invalid",
    [
        '{"context_limit_percent":20,}',
        '{"workflow_depth":20,"workflow_depth":70}',
        '{"context_limit_percent":101}',
    ],
)
def test_invalid_disk_config_cannot_be_hidden_by_session_override(live_native, invalid):
    process, repo, config = live_native
    config.write_text(invalid)
    result = call(
        process, repo, "begin_session", session_overrides={"context_limit_percent": 20}
    )
    assert result["content"][0]["text"].startswith(
        "Error: invalid repository shield config:"
    )
    assert result["_meta"]["live_settings"]["config_valid"] is False
    assert result["_meta"]["live_settings"]["operation_success"] is False
    assert result["isError"] is True
    assert result["_meta"]["live_settings"]["config_error"]


def helper(repo, operation, **arguments):
    request = {"repo_scope": str(repo), "operation": operation, **arguments}
    result = subprocess.run(
        [
            sys.executable,
            str(REPO_ROOT / "scripts/live_settings.py"),
            "--repo",
            str(repo),
            "--request-hex",
            json.dumps(request).encode().hex(),
        ],
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 0, result.stderr + result.stdout
    return json.loads(result.stdout)


def test_initialized_connection_consumes_helper_apply_on_next_query(live_native):
    process, repo, config = live_native
    first = call(
        process,
        repo,
        "query_memory",
        query="owner task",
        tier="source",
        retrieval_mode="lexical",
    )["_meta"]["live_settings"]
    assert first["live_settings_revision"] == 1
    preview = helper(
        repo, "preview", patch={"workflow_depth": 70, "context_limit_percent": 75}
    )
    applied = helper(repo, "apply", preview=preview, preview_id=preview["preview_id"])
    assert applied["success"] is True
    second = call(
        process,
        repo,
        "query_memory",
        query="owner task",
        tier="source",
        retrieval_mode="lexical",
    )["_meta"]["live_settings"]
    assert (first["pid"], first["session_id"], first["client_name"]) == (
        second["pid"],
        second["session_id"],
        second["client_name"],
    )
    assert second["live_settings_revision"] == 2
    assert second["effective"]["workflow_depth"] == 70
    assert second["overrides"]["per_call_retrieval_mode"] == "lexical"
    assert second["source_hash"] == hashlib.sha256(config.read_bytes()).hexdigest()
    inspection = helper(repo, "inspect")
    assert len(inspection["clients"]) == 1
    assert inspection["clients"][0]["configuration_state"] == "current"
    assert inspection["clients"][0]["effective_tier"] == "source"


def test_two_clients_reload_independently_without_session_or_scope_leak(
    live_native, native_mcp_binary, tmp_path
):
    first, repo, config = live_native
    second = _start_bound_native_process(
        native_mcp_binary,
        repo,
        tmp_path / "second-home",
        repo / ".agents/second-index.bin",
        hela_process_mode="off",
        runtime_root=REPO_ROOT,
    )
    try:
        call(
            first,
            repo,
            "begin_session",
            session_overrides={
                "workflow_depth": 90,
                "retrieval_mode": "associative",
                "global_context_mode": "off",
            },
        )
        for depth in (40, 70, 20):
            plan = helper(repo, "preview", patch={"workflow_depth": depth})
            assert helper(repo, "apply", preview=plan, preview_id=plan["preview_id"])[
                "success"
            ]
            one = call(first, repo, "query_memory", query="owner task", tier="source")[
                "_meta"
            ]["live_settings"]
            two = call(second, repo, "query_memory", query="owner task", tier="source")[
                "_meta"
            ]["live_settings"]
            assert (
                one["source_hash"]
                == two["source_hash"]
                == hashlib.sha256(config.read_bytes()).hexdigest()
            )
            assert one["live_settings_revision"] == two["live_settings_revision"]
            assert one["effective"]["workflow_depth"] == 90
            assert two["effective"]["workflow_depth"] == depth
            assert one["overrides"]["session"]["retrieval_mode"] == "associative"
            assert two["overrides"]["session"] == {}
            assert (
                one["effective"]["retrieval_mode"]
                == two["effective"]["retrieval_mode"]
                == "lexical"
            )
            assert one["pid"] != two["pid"] and one["session_id"] != two["session_id"]
        foreign = tmp_path / "foreign-client"
        foreign.mkdir()
        before = config.read_bytes()
        refused = call(
            first, foreign, "begin_session", session_overrides={"workflow_depth": 10}
        )
        assert refused["isError"] is True
        assert refused["_meta"]["live_settings"] == {
            "schema_version": 1,
            "operation_success": False,
            "scope_matches": False,
        }
        assert config.read_bytes() == before and list(foreign.iterdir()) == []
        assert (
            call(first, repo, "get_workflow_profile")["_meta"]["live_settings"][
                "effective"
            ]["workflow_depth"]
            == 90
        )
        assert len(helper(repo, "inspect")["clients"]) == 2
    finally:
        second.stdin.close()
        second.wait(timeout=30)


def test_rapid_atomic_updates_retain_one_coherent_snapshot(live_native):
    process, repo, config = live_native
    started = Event()
    identities = {
        hashlib.sha256(config.read_bytes()).hexdigest(): (1, 20, 20, "on_demand")
    }

    def update():
        started.wait(timeout=10)
        for revision in range(2, 42):
            value = {
                "workflow_depth": 70 if revision % 2 else 20,
                "context_limit_percent": 75 if revision % 2 else 20,
                "global_context_mode": "off" if revision % 2 else "on_demand",
                "live_settings_revision": revision,
            }
            raw = json.dumps(value).encode()
            identities[hashlib.sha256(raw).hexdigest()] = (
                revision,
                value["workflow_depth"],
                value["context_limit_percent"],
                value["global_context_mode"],
            )
            stage = config.with_suffix(".next")
            stage.write_bytes(raw)
            stage.replace(config)

    with ThreadPoolExecutor(max_workers=1) as executor:
        writer = executor.submit(update)
        started.set()
        acks = [
            call(process, repo, "query_memory", query="owner task", tier="source")[
                "_meta"
            ]["live_settings"]
            for _ in range(12)
        ]
        writer.result(timeout=10)
    final_ack = call(process, repo, "query_memory", query="owner task", tier="source")[
        "_meta"
    ]["live_settings"]
    for ack in [*acks, final_ack]:
        assert ack["operation_success"] is True
        assert (
            ack["live_settings_revision"],
            ack["effective"]["workflow_depth"],
            ack["effective"]["context_limit_percent"],
            ack["effective"]["global_context_mode"],
        ) == identities[ack["source_hash"]]
    assert final_ack["live_settings_revision"] == 41


def test_session_validation_without_applied_file_and_truthful_failure(live_native):
    process, repo, config = live_native
    config.unlink()
    rejected = call(
        process, repo, "begin_session", session_overrides={"workflow_depth": 500}
    )
    assert (
        rejected["isError"] and not rejected["_meta"]["live_settings"]["config_valid"]
    )
    accepted = call(
        process,
        repo,
        "begin_session",
        session_overrides={"workflow_depth": 90, "global_context_mode": "off"},
    )
    ack = accepted["_meta"]["live_settings"]
    assert ack["effective"]["workflow_depth"] == 90
    assert ack["effective"]["global_context_mode"] == "off"
    assert ack["source_hash"] is None and ack["config_present"] is False
    assert not config.exists()
    failed = call(process, repo, "query_memory", query="owner task", tier="invalid")
    assert failed["isError"] is True
    assert failed["_meta"]["live_settings"]["requested_tier"] == "invalid"
    assert failed["_meta"]["live_settings"]["effective_tier"] is None
    assert (
        failed["_meta"]["live_settings"]["effective"]["retrieval_mode"]
        == "not_consumed"
    )


def test_invalid_global_config_is_not_hidden_by_valid_session_override(live_native):
    process, repo, config = live_native
    config.write_text('{"global_context_mode":"invalid"}')
    rejected = call(
        process, repo, "begin_session", session_overrides={"global_context_mode": "off"}
    )
    assert rejected["isError"] is True
    assert rejected["_meta"]["live_settings"]["config_valid"] is False
    assert "global_context_mode" in rejected["_meta"]["live_settings"]["config_error"]


def test_unset_tier_remains_all_and_policy_is_only_guidance(live_native):
    process, repo, _config = live_native
    call(
        process,
        repo,
        "begin_session",
        session_overrides={"memory_tier_policy": "core_then_source"},
    )
    result = call(process, repo, "query_memory", query="owner task")
    ack = result["_meta"]["live_settings"]
    assert ack["requested_tier"] == ack["effective_tier"] == "all"
    assert ack["tier_source"] == "default_all"
    assert "owner_task" in result["content"][0]["text"]
    assert ack["memory_tier_policy_enforcement"] == "instruction_backed_client_guidance"


def test_helper_refusal_is_error_and_preserves_reason_and_settings(live_native):
    process, repo, config = live_native
    before = config.read_bytes()
    rejected = call(process, repo, "settings_preview", patch={"workflow_depth": 500})
    payload = json.loads(rejected["content"][0]["text"])
    assert rejected["isError"] is True
    assert payload["success"] is False
    assert payload["repo_scope"] == str(repo)
    assert "settings_helper_refused" in payload["error"]
    assert "500" in payload["error"] or "depth" in payload["error"]
    assert rejected["_meta"]["live_settings"]["operation_success"] is False
    assert config.read_bytes() == before


def test_tools_list_framing_and_acknowledgements_do_not_invalidate_index(live_native):
    process, repo, _config = live_native
    listed = _request(
        process, {"jsonrpc": "2.0", "id": 31, "method": "tools/list", "params": {}}
    )
    names = {tool["name"] for tool in listed["result"]["tools"]}
    assert {"settings_inspect", "settings_preview", "settings_apply"} <= names
    first = call(process, repo, "query_memory", query="owner task", tier="source")
    index = repo / ".agents/index.bin"
    saved = index.read_bytes()
    ack_paths = list((repo / ".agents/working/live-settings-consumers").glob("*.json"))
    assert len(ack_paths) == 1
    assert str(ack_paths[0]).encode() not in saved
    for _ in range(3):
        following = call(
            process, repo, "query_memory", query="owner task", tier="source"
        )
        assert following["content"] == first["content"]
        assert index.read_bytes() == saved


def test_connected_scopes_enable_live_read_only_cross_repo_retrieval_without_restart(
    live_native, tmp_path
):
    process, repo, _config = live_native
    connected = tmp_path / "connected-sibling"
    (connected / ".agents/memory").mkdir(parents=True)
    (connected / "grid_buffer.py").write_text(
        "def grid_lattice_bridge():\n    return 'lattice bridge active'\n"
    )
    (connected / ".agents/memory/episodic_memory.md").write_text(
        "# Episodic Memory\n\n"
        "### Episode 2026-11-09T00:00:00Z [discovery]\n"
        "- Record-ID: record-11112222333344445555\n"
        "- Temporal-status: active\n"
        "- Observed-at: 2026-11-09T00:00:00Z\n"
        "- Origin: test\n"
        "- Confidence: verified\n"
        "- Summary: Grid lattice recovery checkpoint verified.\n"
        "- Evidence: grid_buffer.py:1\n"
    )
    unlisted = tmp_path / "unlisted-repo"
    unlisted.mkdir()

    before_tree = {
        p.relative_to(connected): p.read_bytes()
        for p in connected.rglob("*")
        if p.is_file()
    }

    refused_before = call(
        process, connected, "query_memory", query="lattice bridge", tier="source"
    )
    assert refused_before["isError"] is True
    assert refused_before["_meta"]["live_settings"]["scope_matches"] is False

    preview_res = call(
        process,
        repo,
        "settings_preview",
        patch={"connected_scopes": [str(connected)]},
    )
    preview = json.loads(preview_res["content"][0]["text"])
    assert preview["success"] is True
    apply_res = call(
        process,
        repo,
        "settings_apply",
        preview=preview,
        preview_id=preview["preview_id"],
    )
    assert json.loads(apply_res["content"][0]["text"])["success"] is True

    source_res = call(
        process,
        connected,
        "query_memory",
        query="grid_lattice_bridge",
        tier="source",
        response_mode="full",
    )
    assert source_res["isError"] is False
    assert "grid_lattice_bridge" in source_res["content"][0]["text"]
    ack = source_res["_meta"]["live_settings"]
    assert ack["pid"] == process.pid
    assert ack["effective"]["connected_scopes"] == [str(connected)]

    episodic_res = call(
        process,
        connected,
        "query_memory",
        query="Grid lattice recovery checkpoint",
        tier="episodic",
    )
    assert episodic_res["isError"] is False
    assert "Grid lattice recovery checkpoint" in episodic_res["content"][0]["text"]

    chunk_res = call(
        process,
        connected,
        "read_file_chunk",
        filepath="grid_buffer.py",
        start_line=1,
        end_line=2,
    )
    assert chunk_res["isError"] is False
    assert "lattice bridge active" in chunk_res["content"][0]["text"]

    mutation_refused = call(
        process,
        connected,
        "record_memory_checkpoint",
        kind="discovery",
        summary="Attempted write to connected scope",
        evidence="grid_buffer.py:1",
        confidence="verified",
    )
    assert mutation_refused["isError"] is True
    assert (
        "connected repository scope is read-only"
        in mutation_refused["content"][0]["text"]
    )

    unlisted_refused = call(
        process, unlisted, "query_memory", query="anything", tier="source"
    )
    assert unlisted_refused["isError"] is True
    assert unlisted_refused["_meta"]["live_settings"]["scope_matches"] is False

    after_tree = {
        p.relative_to(connected): p.read_bytes()
        for p in connected.rglob("*")
        if p.is_file()
    }
    assert after_tree == before_tree


def test_binary_hot_exec_upgrades_in_place_preserving_pid_and_session(
    native_mcp_binary, tmp_path
):
    import os
    import shutil

    from anisguard.platform import settings_state as state

    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    upgradable_binary = bin_dir / "gem-core"
    shutil.copy2(native_mcp_binary, upgradable_binary)

    repo = tmp_path / "hotexec-repo"
    (repo / ".agents").mkdir(parents=True)
    (repo / "module.py").write_text("def hot_exec_probe():\n    return 'ready'\n")
    home = tmp_path / "home"
    home.mkdir()

    process = _start_bound_native_process(
        upgradable_binary,
        repo,
        home,
        repo / ".agents/index.bin",
        hela_process_mode="learn",
        runtime_root=REPO_ROOT,
    )
    try:
        session = call(
            process,
            repo,
            "begin_session",
            session_overrides={"workflow_depth": 90},
        )
        first_ack = session["_meta"]["live_settings"]
        assert first_ack["pid"] == process.pid
        assert first_ack["effective"]["workflow_depth"] == 90

        staged = bin_dir / "gem-core.next"
        shutil.copy2(native_mcp_binary, staged)
        stat_before = upgradable_binary.stat()
        os.utime(staged, (stat_before.st_atime + 10, stat_before.st_mtime + 10))
        staged.replace(upgradable_binary)

        after = call(
            process,
            repo,
            "query_memory",
            query="hot_exec_probe",
            tier="source",
            response_mode="full",
        )
        assert after["isError"] is False
        second_ack = after["_meta"]["live_settings"]
        assert second_ack["pid"] == first_ack["pid"]
        assert second_ack["session_id"] == first_ack["session_id"]
        assert second_ack["client_name"] == first_ack["client_name"]
        assert second_ack["effective"]["workflow_depth"] == 90

        observed = state.observe_workers(repo, upgradable_binary)
        if observed["workers"]:
            assert observed["workers"][0]["pid"] == process.pid
            assert observed["workers"][0]["runtime_matches"] is True
    finally:
        process.stdin.close()
        process.wait(timeout=30)
