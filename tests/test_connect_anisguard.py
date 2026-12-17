"""The connection command proves fresh stdio protocol, scope and disk bindings."""

import hashlib
import json
import os
import shlex
import sys
from pathlib import Path

import pytest

from scripts import connect_anisguard as connector
from scripts.prepare_context_runtime import encoded, hook_argv


def _runtime(base, behavior="ok", expected_environment=None):
    base.mkdir()
    script = r"""#!__PYTHON__
import hashlib,json,os,stat,sys,time
from pathlib import Path
BEHAVIOR = __BEHAVIOR__
EXPECTED_ENVIRONMENT = __EXPECTED_ENVIRONMENT__


def project_genesis():
    packet = {'schema_version':1,'repo_scope':os.getcwd(),
              'relative_path':'.agents/memory/project_genesis.md',
              'automatic_rotation':False,'authority':'repository_reference'}
    state = Path(os.environ.get('ANISGUARD_STATE_ROOT', str(Path.cwd()/'.agents')))
    path = state/'memory/project_genesis.md'
    try:
        if not state.is_absolute() or state.resolve() != state:
            raise ValueError('invalid namespace')
        if any(p.is_symlink() for p in (path,*path.parents)):
            raise ValueError('linked foundation')
        info = path.lstat()
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise ValueError('nonregular foundation')
        fd = os.open(path,os.O_RDONLY|os.O_NONBLOCK|os.O_NOFOLLOW)
        with os.fdopen(fd,'rb') as stream:
            content = stream.read(2501)
        if len(content)>2500:
            raise ValueError('oversized foundation')
        text = content.decode('utf-8')
    except FileNotFoundError:
        return {**packet,'status':'missing'}
    except (OSError,ValueError):
        return {**packet,'status':'unavailable','reason':'fixture_foundation_unavailable'}
    return {**packet,'status':'available','text':text,'utf8_bytes':len(content),
            'sha256':hashlib.sha256(content).hexdigest()}


for line in sys.stdin:
    request=json.loads(line)
    if request['method']=='notifications/initialized':
        continue
    if BEHAVIOR=='timeout':
        time.sleep(2)
    if BEHAVIOR=='exit':
        sys.exit(3)
    if request['method']=='initialize':
        result={'protocolVersion':request['params']['protocolVersion'],
                'serverInfo':{'name':'anisguard-memory','version':'test-native'},
                'capabilities':{'tools':{},'experimental':{
                    'anisguard':{'bound_repository':os.getcwd()}}}}
        if BEHAVIOR=='bad_initialize':
            result.pop('protocolVersion')
        if BEHAVIOR=='bad_capability':
            result['capabilities']['experimental']=[]
        if BEHAVIOR=='foreign_initialize':
            result['capabilities']['experimental']['anisguard']['bound_repository']='/foreign'
    else:
        arguments=request['params']['arguments']
        assert arguments['repo_scope']==os.getcwd()
        for key,expected in EXPECTED_ENVIRONMENT.items():
            assert os.environ.get(key)==expected, key
        assert os.environ['ANISGUARD_HELA_MODE'] in ('read_only','off')
        scope='/foreign' if BEHAVIOR=='foreign' else os.getcwd()
        foundation=project_genesis()
        if BEHAVIOR=='missing_genesis':
            foundation={'status':'missing','repo_scope':os.getcwd(),
                        'relative_path':'.agents/memory/project_genesis.md'}
        if BEHAVIOR=='unavailable_genesis':
            foundation={'status':'unavailable','repo_scope':os.getcwd(),
                        'relative_path':'.agents/memory/project_genesis.md',
                        'reason':'fixture_stale_foundation'}
        if BEHAVIOR=='wrong_genesis_hash':
            foundation['sha256']='0'*64
        if BEHAVIOR=='stale_genesis_length':
            foundation['utf8_bytes']+=1
        if BEHAVIOR=='foreign_genesis_scope':
            foundation['repo_scope']='/foreign'
        if BEHAVIOR=='foreign_genesis_path':
            foundation['relative_path']='.agents/memory/core_memory.md'
        if BEHAVIOR=='oversized_genesis':
            foundation['text']='é'*1300
            raw=foundation['text'].encode('utf-8')
            foundation.update(utf8_bytes=len(raw),sha256=hashlib.sha256(raw).hexdigest())
        if BEHAVIOR=='invalid_genesis_utf8':
            foundation['text']='\ud800'
        memory_state='recovery_required' if BEHAVIOR=='unhealthy_memory' else 'healthy'
        value={'server':{'name':'anisguard-memory','bound_repository':scope,'version':'test-native'},
               'memory':{'state':memory_state},'conversation_context':{'status':'unavailable'},
               'project_genesis':foundation}
        if BEHAVIOR=='omitted_genesis':
            value.pop('project_genesis')
        result={'content':[{'type':'text','text':json.dumps(value)}]}
        if BEHAVIOR=='tool_error':
            result['isError']=True
    print(json.dumps({'jsonrpc':'2.0','id':request['id'],'result':result}),flush=True)
"""
    script = (
        script.replace("__PYTHON__", sys.executable)
        .replace("__BEHAVIOR__", repr(behavior))
        .replace("__EXPECTED_ENVIRONMENT__", repr(expected_environment or {}))
    )
    payload = {
        "gem-core": script.encode(),
        "context_controller_host.py": b"# Fixture controller\n",
        "scripts/ordinary_chat_context.py": b"# Fixture hook\n",
        "scripts/prepare_context_runtime.py": b"# Fixture verifier\n",
    }
    for name, raw in payload.items():
        path = base / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(raw)
    (base / "gem-core").chmod(0o755)
    identity = {
        "schema": 1,
        "entries": [],
        "files": {
            name: {"bytes": len(raw), "sha256": hashlib.sha256(raw).hexdigest()}
            for name, raw in payload.items()
        },
    }
    (base / "CONTEXT_RUNTIME.json").write_text(
        json.dumps(
            {**identity, "runtime_id": hashlib.sha256(encoded(identity)).hexdigest()}
        )
    )
    return base


@pytest.fixture
def connected(tmp_path):
    repo, home = tmp_path / "repo", tmp_path / "home"
    repo.mkdir()
    home.mkdir()
    (repo / ".codex").mkdir()
    (home / ".codex").mkdir()
    memory = repo / ".agents/memory"
    memory.mkdir(parents=True)
    (memory / "project_genesis.md").write_text("Fixture foundation.")
    (repo / "capability_ledger.json").write_text(
        json.dumps(
            {
                "completion_programme": {"current_task": "T716"},
                "tasks": [{"id": "T716", "state": "in_progress"}],
            }
        )
    )
    runtime = _runtime(tmp_path / "runtime")

    def configure(
        native=runtime,
        controller=runtime,
        hook=runtime,
        *,
        native_env=None,
        controller_command=sys.executable,
        controller_env=None,
    ):
        env = {
            "ANISGUARD_REPO_ROOT": str(repo),
            "ANISGUARD_RUNTIME_ROOT": str(native),
            **(native_env or {}),
        }
        env_toml = ",".join(f"{key}={json.dumps(value)}" for key, value in env.items())
        (home / ".codex/config.toml").write_text(
            "[mcp_servers.anisguard]\n"
            f'command={json.dumps(str(native / "gem-core"))}\nargs=["mcp"]\n'
            f"cwd={json.dumps(str(repo))}\n"
            f"env={{{env_toml}}}\n"
        )
        (repo / ".codex/config.toml").write_text(
            "[mcp_servers.anisguard-experimental-controller-host]\n"
            f"command={json.dumps(str(controller_command))}\n"
            f"args={json.dumps([str(controller / 'context_controller_host.py'), '--repo', str(repo), '--native', str(controller / 'gem-core')])}\n"
            f"cwd={json.dumps(str(repo))}\n"
            + (
                "env={"
                + ",".join(
                    f"{key}={json.dumps(value)}"
                    for key, value in controller_env.items()
                )
                + "}\n"
                if controller_env
                else ""
            )
        )
        command = shlex.join(hook_argv(hook, repo, "codex"))
        (repo / ".codex/hooks.json").write_text(
            json.dumps(
                {
                    "hooks": {
                        "UserPromptSubmit": [
                            {"hooks": [{"type": "command", "command": command}]}
                        ]
                    }
                }
            )
        )

    configure()
    return repo, home, runtime, configure


def _check(connected, **kwargs):
    repo, home, _, _ = connected
    return connector.check_anisguard_connection(repo, home=home, **kwargs)


def test_fresh_protocol_scope_optional_library_and_real_task(connected, capsys):
    repo, _, _, _ = connected
    before = {p: p.read_bytes() for p in repo.rglob("*") if p.is_file()}
    result = _check(connected)
    assert result["connected"] is True
    assert result["protocol_connected"] is True
    assert result["checks"]["ledger"]["active_task"] == "T716 (in_progress)"
    assert result["checks"]["repository_library"]["status"] == "not_built_optional"
    assert not (repo / ".agents/library/repository.sqlite3").exists()
    assert result["checks"]["current_client"]["status"] == "unverified"
    assert result["checks"]["gem_core_engine"]["memory_state"] == "healthy"
    assert result["checks"]["genesis_tier"]["status"] == "available"
    assert (
        result["checks"]["genesis_tier"]["sha256"]
        == hashlib.sha256(b"Fixture foundation.").hexdigest()
    )
    assert "Fixture foundation." not in json.dumps(result)
    assert all(p.read_bytes() == raw for p, raw in before.items())
    connector.print_connection_banner(result)
    banner = capsys.readouterr().out
    assert "current client" in banner.lower()
    for claim in (
        "SYSTEM FULLY ONLINE",
        "Zero Drift",
        "Offline Portability Verified",
        "All 6",
    ):
        assert claim not in banner


@pytest.mark.parametrize(
    "behavior",
    [
        "exit",
        "foreign",
        "tool_error",
        "timeout",
        "bad_initialize",
        "foreign_initialize",
        "bad_capability",
    ],
)
def test_protocol_failures_cannot_be_reported_connected(connected, tmp_path, behavior):
    bad = _runtime(tmp_path / "bad", behavior)
    connected[3](bad, bad, bad)
    result = _check(connected, timeout=0.15)
    assert result["connected"] is False
    assert result["protocol_connected"] is False
    assert result["failures"]


@pytest.mark.parametrize("route", ["controller", "hook"])
def test_drift_between_native_controller_and_hook_is_explicit(
    connected, tmp_path, route
):
    other = _runtime(tmp_path / "other")
    connected[3](**{route: other})
    result = _check(connected)
    assert result["protocol_connected"] is True
    assert result["connected"] is False
    assert any("binding" in failure.lower() for failure in result["failures"])


def test_config_word_is_not_registration_and_does_not_run_checkout_binary(connected):
    repo, home, _, _ = connected
    (home / ".codex/config.toml").write_text("# anisguard runtime-v9\n")
    result = _check(connected)
    assert result["connected"] is False
    assert result["protocol_connected"] is False
    assert result["checks"]["runtime_registration"]["status"] == "error"


def test_explicit_foreign_repo_registration_is_refused(connected):
    _, home, _, _ = connected
    path = home / ".codex/config.toml"
    path.write_text(path.read_text().replace("ANISGUARD_REPO_ROOT=", "FOREIGN_ROOT="))
    result = _check(connected)
    assert result["connected"] is False
    assert result["protocol_connected"] is False


def test_stale_hook_receipt_is_refused(connected):
    repo, _, _, _ = connected
    path = repo / ".codex/hooks.json"
    path.write_text(path.read_text().replace("Fixture", "wrong") + " ")
    data = json.loads(path.read_text())
    entry = data["hooks"]["UserPromptSubmit"][0]["hooks"][0]
    entry["command"] += " --unreviewed"
    path.write_text(json.dumps(data))
    result = _check(connected)
    assert result["connected"] is False
    assert result["checks"]["startup_hook"]["status"] == "error"


def test_checkout_change_after_runtime_sealing_is_reported(connected):
    (connected[2] / "context_controller_host.py").write_text("# Changed\n")
    result = _check(connected)
    assert result["connected"] is False
    assert result["protocol_connected"] is False


def test_caller_scope_is_used_and_special_genesis_file_does_not_block(connected):
    repo, _, _, _ = connected
    path = repo / ".agents/memory/project_genesis.md"
    path.unlink()
    os.mkfifo(path)
    result = _check(connected)
    assert result["connected"] is False
    assert result["checks"]["genesis_tier"]["status"] == "unavailable"


def test_no_secret_configuration_values_in_failure_diagnostic(connected):
    repo, _, _, _ = connected
    (repo / ".codex/config.toml").write_text('secret = "private-token"\ninvalid [')
    result = _check(connected)
    assert result["connected"] is False
    assert "private-token" not in json.dumps(result)


@pytest.mark.parametrize(
    "body",
    [
        "[]",
        '{"hooks":[]}',
        '{"hooks":{"UserPromptSubmit":[[]]}}',
        '{"hooks":{"UserPromptSubmit":{}}}',
    ],
)
def test_malformed_hook_shapes_return_failure_instead_of_crashing(connected, body):
    repo, _, _, _ = connected
    (repo / ".codex/hooks.json").write_text(body)
    result = _check(connected)
    assert result["connected"] is False
    assert result["checks"]["startup_hook"]["status"] == "error"


def test_malformed_ledger_shape_returns_failure_instead_of_crashing(connected):
    repo, _, _, _ = connected
    (repo / "capability_ledger.json").write_text("[]")
    result = _check(connected)
    assert result["connected"] is False
    assert result["checks"]["ledger"]["status"] == "error"


@pytest.mark.parametrize(
    "registered_mode,probe_mode",
    [("learn", "read_only"), ("read_only", "read_only"), ("off", "off")],
)
def test_registered_namespace_reaches_fresh_process_and_hela_mode_is_qualified(
    connected, tmp_path, capsys, registered_mode, probe_mode
):
    repo, _, _, configure = connected
    namespace = tmp_path / "private-state"
    (namespace / "memory").mkdir(parents=True)
    content = (
        "Explicit namespace foundation — separate from repository defaults.".encode()
    )
    (namespace / "memory/project_genesis.md").write_bytes(content)
    global_memory = tmp_path / "global-memory"
    global_memory.mkdir()
    native = tmp_path / "namespace-runtime"
    environment = {
        "ANISGUARD_STATE_ROOT": str(namespace),
        "ANISGUARD_GLOBAL_MEMORY_ROOT": str(global_memory),
        "GEM_CORE_INDEX_PATH": str(namespace / "probe-index.bin"),
        "ANISGUARD_HELA_STATE_PATH": str(namespace / "hela-state.txt"),
        "ANISGUARD_HELA_RETENTION_PROFILE": "long_rotation",
        "ANISGUARD_RUNTIME_ROOT": str(native),
        "ANISGUARD_HELA_MODE": registered_mode,
    }
    expected = {**environment, "ANISGUARD_HELA_MODE": probe_mode}
    runtime = _runtime(native, expected_environment=expected)
    configure(runtime, runtime, runtime, native_env=environment)
    result = _check(connected)
    assert result["connected"] is True
    assert result["protocol_connected"] is True
    assert result["checks"]["gem_core_engine"]["probe_hela_mode"] == probe_mode
    foundation = result["checks"]["genesis_tier"]
    assert foundation["status"] == "available"
    assert foundation["sha256"] == hashlib.sha256(content).hexdigest()
    assert foundation["utf8_bytes"] == len(content)
    assert "text" not in foundation
    assert content.decode() not in json.dumps(result)
    assert "probe_environment" not in json.dumps(result)
    assert (repo / ".agents/memory/project_genesis.md").read_bytes() != content
    connector.print_connection_banner(result)
    banner = capsys.readouterr().out
    assert probe_mode in banner
    assert "probe" in banner.lower()


@pytest.mark.parametrize("failure", ["missing", "fifo", "oversized", "invalid_utf8"])
def test_explicit_namespace_foundation_failure_cannot_fall_back_to_default_repo(
    connected, tmp_path, failure
):
    repo, _, runtime, configure = connected
    namespace = tmp_path / "explicit-state"
    (namespace / "memory").mkdir(parents=True)
    target = namespace / "memory/project_genesis.md"
    if failure == "fifo":
        os.mkfifo(target)
    elif failure == "oversized":
        target.write_bytes(b"x" * 2501)
    elif failure == "invalid_utf8":
        target.write_bytes(b"\xff")
    configure(
        runtime, runtime, runtime, native_env={"ANISGUARD_STATE_ROOT": str(namespace)}
    )
    result = _check(connected, timeout=0.5)
    assert result["connected"] is False
    assert result["failures"]
    assert (
        repo / ".agents/memory/project_genesis.md"
    ).read_text() == "Fixture foundation."
    assert result["checks"]["genesis_tier"]["status"] in {"missing", "unavailable"}


@pytest.mark.parametrize(
    "behavior",
    [
        "omitted_genesis",
        "missing_genesis",
        "unavailable_genesis",
        "wrong_genesis_hash",
        "stale_genesis_length",
        "foreign_genesis_scope",
        "foreign_genesis_path",
        "oversized_genesis",
        "invalid_genesis_utf8",
        "unhealthy_memory",
    ],
)
def test_native_foundation_and_memory_health_cannot_be_replaced_by_parent_file_check(
    connected, tmp_path, behavior
):
    runtime = _runtime(tmp_path / "unhealthy-runtime", behavior)
    connected[3](runtime, runtime, runtime)
    result = _check(connected)
    assert result["connected"] is False
    assert result["failures"]


def test_native_genesis_byte_limit_accepts_exact_multibyte_boundary(connected):
    repo, _, _, _ = connected
    content = "é" * 1250
    assert len(content.encode()) == 2500
    (repo / ".agents/memory/project_genesis.md").write_text(content)
    result = _check(connected)
    assert result["connected"] is True
    assert result["checks"]["genesis_tier"]["utf8_bytes"] == 2500
    assert content not in json.dumps(result)


@pytest.mark.parametrize("mode", ["missing", "nonexecutable"])
def test_invalid_controller_executable_prevents_connection(connected, tmp_path, mode):
    command = tmp_path / "controller-python"
    if mode == "nonexecutable":
        command.write_text("#!/bin/sh\nexit 0\n")
        command.chmod(0o644)
    connected[3](controller_command=command)
    result = _check(connected)
    assert result["connected"] is False
    assert result["checks"]["controller_registration"]["status"] == "error"


def test_valid_system_python_symlink_is_a_supported_controller(connected):
    command = Path("/usr/bin/python3")
    assert command.is_symlink() and os.access(command, os.X_OK)
    connected[3](controller_command=command)
    assert _check(connected)["connected"] is True


def test_controller_path_lookup_uses_its_configured_search_path(connected, tmp_path):
    commands = tmp_path / "bin"
    commands.mkdir()
    (commands / "fixture-python").symlink_to(Path(sys.executable).resolve())
    connected[3](
        controller_command="fixture-python", controller_env={"PATH": str(commands)}
    )
    assert _check(connected)["connected"] is True


def test_unknown_native_environment_refuses_namespace_certification_without_values(
    connected,
):
    connected[3](
        native_env={"ANISGUARD_UNRECOGNIZED_BOUNDARY": "private-value-must-not-leak"}
    )
    result = _check(connected)
    assert result["connected"] is False
    public = json.dumps(result)
    assert "ANISGUARD_UNRECOGNIZED_BOUNDARY" in public
    assert "private-value-must-not-leak" not in public
