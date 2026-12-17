import hashlib
import mmap
import os
import struct
import sys
import time
from threading import Event
from types import SimpleNamespace

import pytest

from anisguard.sourcelens import source_lens_elf as selected_elf
from anisguard.sourcelens import source_lens_workbench as lens

pytestmark = pytest.mark.skipif(
    sys.platform != "linux", reason="Linux native workbench"
)
FAKE = r"""
import hashlib
import json
import os
import stat
import sys

assert sys.argv[1:] == ["rea", "--mcp"]
target = None
digest = None
pending = None
rows = [
    {"address": address, "value": name,
     "procedure": {"thunk": False, "external": False}}
    for address, name in [("0x1000", "helper"), ("0x1010", "entry")]
]
for raw in sys.stdin:
    request = json.loads(raw)
    method = request["method"]
    if method == "notifications/cancelled":
        assert request["params"]["requestId"] == pending
        continue
    if method == "initialize":
        result = {"protocolVersion": "2024-11-05",
                  "serverInfo": {"name": "rea", "version": "7.1.0"}}
    elif method == "tools/call":
        operation = request["params"]["name"]
        args = request["params"]["arguments"]
        mode = os.environ.get("TEST_MODE")
        if operation == "open_binary":
            assert args["provider_id"] == "ghidra"
            target = args["path"]
            assert os.path.dirname(target) == os.getcwd()
            assert stat.S_IMODE(os.stat(target).st_mode) == 0o400
            with open(target, "rb") as binary:
                digest = hashlib.sha256(binary.read()).hexdigest()
            result = {"result": {
                "path": target, "sha256": digest, "format": "elf",
                "architecture": "x86_64",
            }}
        elif operation == "close_binary":
            assert args == {}
            result = {"result": None}
        else:
            provider = {"id": "ghidra", "version": "12.2"}
            if operation == "list_procedures":
                assert args == {"detail": "complete"}
                if mode == "provider_timeout":
                    reply = {
                        "jsonrpc": "2.0", "id": request["id"],
                        "result": {"isError": True, "content": [{
                            "type": "text",
                            "text": json.dumps({"error": {"code": "provider_timeout"}}),
                        }]},
                    }
                    print(json.dumps(reply), flush=True)
                    continue
                if mode == "stalled":
                    token = request["params"]["_meta"]["progressToken"]
                    print(json.dumps({
                        "jsonrpc": "2.0", "method": "notifications/progress",
                        "params": {"progressToken": token,
                                   "message": "ghidra_startup: waiting"},
                    }), flush=True)
                    pending = request["id"]
                    continue
                if mode == "wrong_provider":
                    provider["version"] = "12.1.3"
                value = rows
            elif operation == "analyze_function":
                assert args == {"procedure": "0x1000", "detail": "complete"}
                if mode == "disconnect":
                    sys.exit(0)
                if mode == "overflow":
                    print("z" * 40000, flush=True)
                    continue
                if mode == "malformed":
                    print("not-json", flush=True)
                    continue
                if mode == "query_stalled":
                    pending = request["id"]
                    continue
                value = {
                    "procedure": rows[0],
                    "pseudocode": "int helper(void) { return 7; }",
                    "assembly": ["0x1000: RET"], "callees": [],
                    "callers": [rows[1]],
                    "basic_blocks": [
                        {"start": "0x1000", "end": "0x1001", "successors": []},
                    ],
                    "incoming_references": [{
                        "source_address": "0x1011", "target_address": "0x1000",
                        "source_procedure": rows[1], "target_procedure": rows[0],
                        "kind": {"available": True, "type": "UNCONDITIONAL_CALL",
                                 "call": True},
                    }],
                    "facet_availability": {
                        "strings_names": {"available": False, "reason": "unavailable"},
                    },
                }
            elif operation == "xrefs":
                assert args == {"address": "0x1000", "detail": "complete"}
                value = ["0x1011"]
            elif operation == "list_strings":
                assert args == {"detail": "complete"}
                value = [{"address": "0x2000", "value": "<script>example</script>"}]
            elif operation == "list_segments":
                assert args == {}
                value = [{"name": "text", "start": "0x1000", "end": "0x1100",
                          "readable": True, "writable": False, "executable": True}]
            else:
                raise AssertionError(operation)
            result = {
                "evidence_format": 2,
                "provider": provider,
                "subject": {"identity": {"sha256": digest}},
                "operation": operation,
                "evidence_id": f"ev_{request['id']:064x}",
                "normalized_result": value,
            }
        result = {"structuredContent": result}
    else:
        assert method == "notifications/initialized"
        continue
    response = {"jsonrpc": "2.0", "id": request["id"], "result": result}
    print(json.dumps(response), flush=True)
"""


def _elf() -> bytes:
    return b"\x7fELF\x02\x01\x01" + b"\0" * 9 + b"\x02\x00" + b"\0" * 46


def _symbol_elf(definitions):
    """Build a small ELF with an executable segment and a symbol table."""
    image = bytearray(768)
    image[:7] = b"\x7fELF\x02\x01\x01"
    struct.pack_into(
        "<HHIQQQIHHHHHH",
        image,
        16,
        3,
        62,
        1,
        0,
        64,
        512,
        0,
        64,
        56,
        1,
        64,
        4,
        0,
    )
    struct.pack_into("<IIQQQQQQ", image, 64, 1, 5, 128, 4096, 0, 8, 8, 1)
    image[128:136] = b"\x90\xc3" * 4
    strings = bytearray(b"\0")
    for index, (name, address, extent) in enumerate(definitions, 1):
        struct.pack_into(
            "<IBBHQQ",
            image,
            256 + 24 * index,
            len(strings),
            0x12,
            0,
            1,
            address,
            extent,
        )
        strings.extend(name.encode("ascii") + b"\0")
    image[160 : 160 + len(strings)] = strings
    struct.pack_into("<IIQQQQIIQQ", image, 576, 0, 1, 6, 4096, 128, 8, 0, 0, 1, 0)
    struct.pack_into(
        "<IIQQQQIIQQ", image, 640, 0, 3, 0, 0, 160, len(strings), 0, 0, 1, 0
    )
    struct.pack_into(
        "<IIQQQQIIQQ",
        image,
        704,
        0,
        2,
        0,
        0,
        256,
        (1 + len(definitions)) * 24,
        2,
        1,
        8,
        24,
    )
    return bytes(image)


def _wait(workbench, keys, predicate):
    deadline = time.monotonic() + 6
    while time.monotonic() < deadline:
        state = workbench.status(*keys)
        if predicate(state):
            return state
        time.sleep(0.01)
    pytest.fail(f"Source Lens did not settle: {state}")


def _open(workbench, path="fixture.elf", expected=None):
    state = workbench.open(path, expected)
    return state["session_id"], state["generation"]


def _terminal(workbench, keys):
    return _wait(workbench, keys, lambda state: state["status"] not in lens.ACTIVE)


@pytest.fixture
def fake_runtime(tmp_path, monkeypatch):
    script = tmp_path / "fake-rea"
    script.write_text("#!" + sys.executable + "\n" + FAKE)
    script.chmod(0o700)
    mode = {"value": ""}
    original_wire = lens._ReaWire

    def start_wire(_, scratch):
        return original_wire(script, scratch, {"TEST_MODE": mode["value"]})

    monkeypatch.setattr(lens.SourceLensWorkbench, "_wire", start_wire)
    monkeypatch.setattr(
        lens.SourceLensWorkbench,
        "availability",
        lambda _: {"available": True, "selected_function": {"available": True}},
    )
    repo = tmp_path / "project"
    repo.mkdir()
    (repo / "fixture.elf").write_bytes(_elf())
    workbench = lens.SourceLensWorkbench(repo)
    try:
        yield workbench, repo, mode
    finally:
        workbench.shutdown()


@pytest.mark.parametrize(
    ("definitions", "symbol", "expected"),
    [
        ([("probe.cold", 4096, 2), ("probe", 4098, 2)], "probe", (130, 2)),
        ([("probe.cold", 4096, 2)], "probe", "symbol_missing"),
        ([("probe", 4096, 0)], "probe", "symbol_missing"),
        ([("probe", 4096, 2), ("probe", 4096, 0)], "probe", (128, 2)),
        ([("probe", 4096, 2), ("probe", 4098, 2)], "probe", "symbol_ambiguous"),
        ([("probe", 4096, 2), ("probe", 4098, 0)], "probe", "symbol_ambiguous"),
        ([("probe", 4096, 2), ("probe", 4096, 3)], "probe", "symbol_ambiguous"),
        ([("probe", 4102, 4)], "probe", "invalid_elf"),
        ([("probe", 4096, 65537)], "probe", "extent_limit"),
    ],
)
def test_selected_elf_resolves_only_exact_bounded_definitions(
    tmp_path, definitions, symbol, expected
):
    artifact = tmp_path / "fixture.elf"
    artifact.write_bytes(_symbol_elf(definitions))
    with (
        artifact.open("rb") as stream,
        mmap.mmap(stream.fileno(), 0, access=mmap.ACCESS_READ) as image,
    ):
        if isinstance(expected, tuple):
            assert (
                selected_elf._elf_extent(image, symbol, Event(), time.monotonic() + 5)
                == expected
            )
        else:
            with pytest.raises(selected_elf.SelectedElfError) as error:
                selected_elf._elf_extent(image, symbol, Event(), time.monotonic() + 5)
            assert error.value.code == expected


def test_selected_elf_dossier_is_partial_and_drift_closes_session(
    fake_runtime, monkeypatch
):
    workbench, repo, _ = fake_runtime
    original = repo / "fixture.elf"
    binary = _symbol_elf([("probe", 4096, 2)])
    original.write_bytes(binary)
    sha = hashlib.sha256(binary).hexdigest()

    def analyze(private, symbol, sha256, *_):
        assert symbol == "probe" and sha256 == sha
        assert private != original and private.read_bytes() == binary
        assert private.stat().st_mode & 0o777 == 0o400
        return {
            "symbol": symbol,
            "sha256": sha,
            "ghidra": lens.GHIDRA_VERSION,
            "address": "0x100000",
            "extent": 2,
            "decoded_bytes": 2,
            "assembly": ["0x100000  RET"],
            "assembly_total": 1,
            "assembly_truncated": False,
            "is_thunk": False,
            "pseudocode": "void probe(void) { return; }",
            "pseudocode_truncated": False,
        }

    monkeypatch.setattr(selected_elf, "run_selected", analyze)
    opened = workbench.open("fixture.elf", sha, "probe")
    keys = opened["session_id"], opened["generation"]
    status = _wait(workbench, keys, lambda state: state["status"] == "ready")
    assert status["analysis_scope"] == "selected_function"
    assert status["artifact"]["sha256"] == sha
    page = workbench.procedures(*keys)
    assert [row["name"] for row in page["procedures"]] == ["probe"]
    assert workbench.procedures(*keys, query="probe.cold")["total"] == 0
    address = page["procedures"][0]["address"]
    dossier = workbench.function(*keys, address)
    assert dossier["pseudocode"] and dossier["assembly"]
    assert dossier["coverage"]["assembly"]["extent_bytes"] == 2
    quality = dossier["pseudocode_quality"]
    assert quality["status"] == "limited"
    assert quality["warnings"][0]["id"] == "stub_like_body"
    assert (
        quality["pseudocode_sha256"]
        == hashlib.sha256(dossier["pseudocode"].encode()).hexdigest()
    )
    assert not dossier["coverage"]["basic_blocks"]["available"]
    assert not workbench.strings(*keys)["coverage"]["available"]
    assert not workbench.segments(*keys)["coverage"]["available"]
    assert not workbench.xrefs(*keys, address)["coverage"]["available"]
    with pytest.raises(lens.WorkbenchError) as wrong_address:
        workbench.function(*keys, "0x100001")
    assert wrong_address.value.code == "function_unavailable"
    original.write_bytes(binary + b"changed")
    assert _terminal(workbench, keys)["error"]["code"] == "artifact_changed"


def test_native_flow_uses_artifact_bound_evidence_and_fixed_operations(fake_runtime):
    engine, repo, _ = fake_runtime
    original = repo / "fixture.elf"
    digest = hashlib.sha256(original.read_bytes()).hexdigest()
    keys = _open(engine, str(original), digest)
    status = _wait(engine, keys, lambda state: state["status"] == "ready")
    assert status["artifact"] == {
        "path": "fixture.elf",
        "sha256": digest,
        "bytes": 64,
        "format": "elf",
        "architecture": "x86_64",
    }
    assert status["engine"] == {"rea": "7.1.0", "ghidra": "12.2"}

    first = engine.procedures(*keys, limit=1)
    assert first["total"] == 2 and first["next_offset"] == 1
    assert first["procedures"][0] == {
        "address": "0x1000",
        "name": "helper",
        "is_external": False,
        "is_thunk": False,
    }
    assert (
        engine.procedures(*keys, query="ENTRY")["procedures"][0]["address"] == "0x1010"
    )

    details = engine.function(*keys, "0x1000")
    assert "return 7;" in details["pseudocode"]
    assert details["assembly"] == ["0x1000: RET"]
    assert details["pseudocode_quality"]["status"] == "no_known_markers"
    assert details["pseudocode_quality"]["warnings"] == []
    assert details["callers"][0]["address"] == "0x1010"
    assert details["basic_blocks"][0]["start"] == "0x1000"
    assert details["incoming_references"][0]["kind"]["type"] == "UNCONDITIONAL_CALL"
    assert details["referenced_strings"] is None
    assert details["coverage"]["referenced_strings"] == {
        "available": False,
        "reason": "unavailable",
    }
    details["assembly"].append("local caller change")
    reread = engine.function(*keys, "0x1000")
    assert reread["evidence_id"] == details["evidence_id"]
    assert reread["assembly"] == ["0x1000: RET"]
    assert engine.xrefs(*keys, "0x1000")["references"] == [{"address": "0x1011"}]
    assert engine.strings(*keys)["strings"][0]["value"] == "<script>example</script>"
    assert engine.segments(*keys)["segments"][0]["permissions"] == "r-x"

    scratch = engine.sessions[keys[0]].scratch
    assert engine.close(*keys)["status"] == "closing"
    assert _terminal(engine, keys)["status"] == "closed"
    assert not scratch.exists()
    assert original.read_bytes() == _elf()


def test_rejects_scope_escape_links_and_special_files(fake_runtime, tmp_path):
    engine, repo, _ = fake_runtime
    foreign = tmp_path / "outside"
    foreign.mkdir()
    binary = foreign / "fixture.elf"
    binary.write_bytes(_elf())
    (repo / "link.elf").symlink_to(binary)
    (repo / "linked-dir").symlink_to(foreign, target_is_directory=True)
    os.link(binary, repo / "hardlink.elf")
    os.mkfifo(repo / "pipe")
    for path in ("link.elf", "linked-dir/fixture.elf", "hardlink.elf", "pipe"):
        keys = _open(engine, path)
        state = _terminal(engine, keys)
        assert state["error"]["code"] == "invalid_target"
        assert engine.sessions[keys[0]].wire is None
    for path, code in (
        ("../outside/fixture.elf", "invalid_path"),
        (str(binary), "outside_scope"),
    ):
        with pytest.raises(lens.WorkbenchError) as caught:
            engine.open(path)
        assert caught.value.code == code


def test_rejects_unsupported_input_and_wrong_sha_before_launch(fake_runtime):
    engine, repo, _ = fake_runtime
    (repo / "text.exe").write_text("MZ is not a native PE.")
    invalid = _open(engine, "text.exe")
    assert _terminal(engine, invalid)["error"]["code"] == "unsupported_format"
    stale = _open(engine, expected="0" * 64)
    assert _terminal(engine, stale)["error"]["code"] == "artifact_changed"
    assert engine.sessions[stale[0]].wire is None


def test_generation_scope_and_original_drift_are_refused(fake_runtime, tmp_path):
    engine, repo, _ = fake_runtime
    keys = _open(engine)
    _wait(engine, keys, lambda state: state["status"] == "ready")
    with pytest.raises(lens.WorkbenchError, match="expired"):
        engine.status(keys[0], keys[1] + 1)
    other = lens.SourceLensWorkbench(tmp_path)
    with pytest.raises(lens.WorkbenchError, match="expired"):
        other.status(*keys)
    with pytest.raises(lens.WorkbenchError, match="Close the current"):
        engine.open("fixture.elf")
    with pytest.raises(lens.WorkbenchError, match="Ghidra address"):
        engine.function(*keys, "0x1000\nclose_binary")
    (repo / "fixture.elf").write_bytes(_elf() + b"changed")
    with pytest.raises(lens.WorkbenchError) as caught:
        engine.procedures(*keys)
    assert caught.value.code == "artifact_changed"
    assert _terminal(engine, keys)["error"]["code"] == "artifact_changed"


def test_refuses_replaced_repository_root(fake_runtime, tmp_path):
    engine, repo, _ = fake_runtime
    repo.rename(tmp_path / "original")
    repo.mkdir()
    (repo / "fixture.elf").write_bytes(_elf())
    assert not engine.scope_current()
    keys = _open(engine)
    assert _terminal(engine, keys)["error"]["code"] == "scope_changed"


def test_current_status_detects_original_drift_before_more_reads(fake_runtime):
    engine, repo, _ = fake_runtime
    assert engine.active_session() is None
    keys = _open(engine)
    _wait(engine, keys, lambda state: state["status"] == "ready")
    assert engine.active_session()["session_id"] == keys[0]
    (repo / "fixture.elf").unlink()
    assert engine.active_session()["status"] == "closing"
    assert _terminal(engine, keys)["error"]["code"] == "artifact_changed"
    assert engine.active_session() is None


def test_unconfirmed_cleanup_keeps_the_slot_and_close_retries(
    fake_runtime, monkeypatch
):
    engine, _, _ = fake_runtime
    keys = _open(engine)
    _wait(engine, keys, lambda state: state["status"] == "ready")
    wire = engine.sessions[keys[0]].wire
    actual = wire.stop
    monkeypatch.setattr(wire, "stop", lambda: False)
    engine.close(*keys)
    state = _wait(engine, keys, lambda state: state["status"] == "cleanup_pending")
    assert state["error"]["code"] == "cleanup_unconfirmed"
    assert engine.has_active_sessions()
    with pytest.raises(lens.WorkbenchError, match="Close the current"):
        engine.open("fixture.elf")
    monkeypatch.setattr(wire, "stop", actual)
    engine.close(*keys)
    assert _terminal(engine, keys)["status"] == "closed"
    assert not engine.has_active_sessions()


def test_provider_addresses_round_trip_encoded_address_spaces():
    address = ("source~%20" * 8) + ":0x0000AB"
    assert lens._provider_address(address) == ("source~%20" * 8) + ":0xab"
    with pytest.raises(lens.WorkbenchError, match="Ghidra address"):
        lens._address("space%ZZ:0x80")
    limit = "0x10000000000000000"
    assert lens._provider_address(limit, exclusive=True) == limit
    with pytest.raises(lens.WorkbenchError, match="Ghidra address"):
        lens._address(limit)


def test_stop_retry_never_reuses_closed_pipe_descriptors():
    wire = object.__new__(lens._ReaWire)
    wire.usable = True
    wire.process = SimpleNamespace(
        poll=lambda: None,
        wait=lambda **_: None,
        stdin=SimpleNamespace(close=lambda: None),
        stdout=SimpleNamespace(close=lambda: None),
    )
    calls = []

    def close_binary(operation, *_):
        calls.append(operation)
        return {"result": None}

    wire.call = close_binary
    wire._stop_detached_provider = lambda: False
    assert not wire.stop()
    assert not wire.stop()
    assert calls == ["close_binary"]


def test_cancels_active_import_and_allows_a_new_generation(fake_runtime):
    engine, _, mode = fake_runtime
    mode["value"] = "stalled"
    keys = _open(engine)
    _wait(engine, keys, lambda state: state["phase"] == "ghidra_startup")
    session = engine.sessions[keys[0]]
    assert engine.close(*keys)["status"] == "cancelling"
    assert _terminal(engine, keys)["status"] == "cancelled"
    assert not session.scratch.exists()
    assert not engine.has_active_sessions()
    mode["value"] = ""
    next_keys = _open(engine)
    assert next_keys[0] != keys[0] and next_keys[1] == keys[1] + 1
    _wait(engine, next_keys, lambda state: state["status"] == "ready")
    assert engine.status(*keys)["status"] == "cancelled"


def test_provider_version_mismatch_fails_the_import(fake_runtime):
    engine, _, mode = fake_runtime
    mode["value"] = "wrong_provider"
    keys = _open(engine)
    assert _terminal(engine, keys)["error"]["code"] == "engine_binding"


@pytest.mark.parametrize(
    ("failure", "code"),
    [
        ("disconnect", "engine_disconnected"),
        ("overflow", "response_limit"),
        ("malformed", "engine_protocol"),
    ],
)
def test_transport_failure_closes_session(fake_runtime, monkeypatch, failure, code):
    engine, _, mode = fake_runtime
    monkeypatch.setattr(lens, "MAX_WIRE_BYTES", 8192)
    mode["value"] = failure
    keys = _open(engine)
    _wait(engine, keys, lambda state: state["status"] == "ready")
    with pytest.raises(lens.WorkbenchError) as caught:
        engine.function(*keys, "0x1000")
    assert caught.value.code == code
    assert _terminal(engine, keys)["error"]["code"] == code


def test_query_timeout_cancels_wire_and_clears_session(fake_runtime, monkeypatch):
    engine, _, mode = fake_runtime
    mode["value"] = "query_stalled"
    original = lens._ReaWire.call

    def bounded_query(wire, operation, args, timeout, cancel, progress=None):
        timeout = 0.1 if operation == "analyze_function" else timeout
        return original(wire, operation, args, timeout, cancel, progress)

    monkeypatch.setattr(lens._ReaWire, "call", bounded_query)
    keys = _open(engine)
    _wait(engine, keys, lambda state: state["status"] == "ready")
    with pytest.raises(lens.WorkbenchError) as caught:
        engine.function(*keys, "0x1000")
    assert caught.value.code == "engine_timeout"
    assert _terminal(engine, keys)["error"]["code"] == "engine_timeout"


def test_provider_import_timeout_reports_analysis_deadline(fake_runtime):
    engine, _, mode = fake_runtime
    mode["value"] = "provider_timeout"
    status = _terminal(engine, _open(engine))
    assert status["status"] == "failed"
    assert status["error"]["code"] == "engine_timeout"
    assert not engine.sessions[next(iter(engine.sessions))].scratch.exists()


def test_engine_startup_timeout_is_distinct_from_analysis_timeout(
    fake_runtime, monkeypatch
):
    engine, _, _ = fake_runtime

    def stalled_start(_wire, _cancel):
        raise lens.WorkbenchError("engine_timeout", "request deadline", 504)

    monkeypatch.setattr(lens._ReaWire, "initialize", stalled_start)
    status = _terminal(engine, _open(engine))
    assert status["error"]["code"] == "engine_start_timeout"
    assert status["message"] == "The local REA engine did not finish starting in time."
    assert not engine.sessions[next(iter(engine.sessions))].scratch.exists()


def test_pseudocode_cues_distinguish_provider_artifacts_from_quoted_text():
    code = (
        "void fixture(void) {\n"
        '  puts("halt_baddata() and unaff_RAX"); // goto *pointer\n'
        "  /* WARNING: Could not recover jumptable */\n"
        "  goto *unaff_RBX;\n"
        "  halt_baddata();\n"
        "}\n"
    )
    cues = lens._pseudocode_cues(code, thunk=False)
    assert {item["id"]: item["line"] for item in cues} == {
        "decompiler_flow_warning": 3,
        "unresolved_indirect_jump": 4,
        "unresolved_register": 4,
        "halt_baddata": 5,
    }
    clean = 'int fixture(void) { puts("goto *ptr"); return 7; }'
    assert lens._pseudocode_cues(clean, thunk=False) == []
    assert lens._pseudocode_cues("void wrapper(void) { return; }", thunk=True) == []
