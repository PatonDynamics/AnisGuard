"""Deployment orchestration contracts without launching real deployers."""

import io
import itertools
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

import server as srv

OPTION_KEYS = (
    "cb-aiexclude",
    "cb-copilotignore",
    "cb-claudemd",
    "identity",
    "cb-repomemory",
    "cb-globalmemory",
    "cb-reasoning",
)


@pytest.mark.parametrize("platform_name", ["linux", "win32"])
@pytest.mark.parametrize("enabled", tuple(itertools.product((False, True), repeat=7)))
def test_deployment_command_preserves_all_flag_combinations(
    monkeypatch, platform_name, enabled
):
    monkeypatch.setattr(srv.sys, "platform", platform_name)
    monkeypatch.setattr(srv, "find_script_path", lambda name: "/adapter/" + name)
    config = dict(zip(OPTION_KEYS, enabled))
    config["slider-context"] = 35
    command = srv._deployment_command(
        "/projects with spaces",
        "alpha beta",
        "/selected.txt",
        "/saved.json",
        config,
        config["identity"],
    )
    if platform_name == "win32":
        prefix = [
            "powershell.exe",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            "/adapter/Deploy-Shield.ps1",
            "-TargetDirectory",
            "/projects with spaces",
            "-AiKeywords",
            "alpha beta",
            "-NonInteractive",
            "-ContextLimitPercent",
            "35",
            "-RepoListFile",
            "/selected.txt",
            "-WorkflowConfigFile",
            "/saved.json",
        ]
        flags = [
            "-DropAiExclude",
            "-DropCopilotIgnore",
            "-DropClaudeMd",
            "-ApplyIdentityFirewall",
            "-DeployCognitiveMemory",
            "-EnableGlobalMemory",
            "-DeepReasoning",
        ]
        suffix = []
    else:
        prefix = [
            "/adapter/Deploy-Shield.sh",
            "-t",
            "/projects with spaces",
            "-k",
            "alpha beta",
            "-n",
            "-r",
            "/selected.txt",
            "-w",
            "/saved.json",
        ]
        flags = ["-a", "-c", "-d", "-f", "-m", "-g", "-e"]
        suffix = ["-l", "35"]
    assert command == prefix + [f for f, on in zip(flags, enabled) if on] + suffix


@pytest.mark.parametrize(
    "platform_name, memory_flag", [("linux", "-m"), ("win32", "-DeployCognitiveMemory")]
)
@pytest.mark.parametrize(
    "config, memory_enabled",
    [
        ({}, True),
        ({"cb-globalhook": False}, False),
        ({"cb-globalhook": True, "cb-repomemory": False}, False),
        ({"cb-globalhook": False, "cb-repomemory": True}, True),
    ],
)
def test_legacy_memory_preference_is_used_only_when_new_key_is_absent(
    monkeypatch, platform_name, memory_flag, config, memory_enabled
):
    monkeypatch.setattr(srv.sys, "platform", platform_name)
    command = srv._deployment_command("/repos", "", "/list", "/config", config, True)
    assert (memory_flag in command) is memory_enabled


class _Handler(srv.ShieldProHandler):
    def __init__(self):
        self.wfile = io.BytesIO()
        self.responses = []
        self.headers = []

    def send_json(self, payload, code=200):
        self.responses.append((code, payload))

    def send_response(self, code):
        self.responses.append((code, None))

    def send_header(self, key, value):
        self.headers.append((key, value))

    def end_headers(self):
        pass


class _Process:
    def __init__(self, state):
        self.stdout = io.StringIO("backend output\n")
        self.returncode = state.exit_code
        self.events = state.events

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        self.stdout.close()
        self.events.append("closed")
        self.wait()

    def wait(self):
        self.events.append("wait")
        return self.returncode


@pytest.fixture
def deployment(monkeypatch, tmp_path):
    selected = tmp_path / "selected"
    selected.mkdir()
    other = tmp_path / "not-selected"
    other.mkdir()
    state = SimpleNamespace(
        handler=_Handler(),
        config={},
        exit_code=0,
        launch_error=None,
        events=[],
        commands=[],
        selections=[],
        rotations=[],
        syncs=[],
        params={"dir": str(tmp_path), "repos": [str(selected), str(selected)]},
        config_file=tmp_path / "saved.json",
        root=tmp_path,
    )
    monkeypatch.setattr(srv.sys, "platform", "linux")
    monkeypatch.setattr(srv, "load_config", lambda: state.config.copy())
    monkeypatch.setattr(srv, "config_path", lambda: str(state.config_file))
    monkeypatch.setattr(srv, "find_script_path", lambda name: "/adapter/" + name)
    monkeypatch.setattr(
        srv,
        "detect_projects",
        lambda _target: [
            {"path": str(selected), "reason": "git"},
            {"path": str(other), "reason": "git"},
        ],
    )
    temporary_directory = srv.tempfile.TemporaryDirectory
    monkeypatch.setattr(
        srv.tempfile,
        "TemporaryDirectory",
        lambda **kwargs: temporary_directory(dir=tmp_path, **kwargs),
    )

    def popen(command, **kwargs):
        state.commands.append(command)
        list_flag = "-r" if "-r" in command else "-RepoListFile"
        path = Path(command[command.index(list_flag) + 1])
        state.selections.append(path.read_text().splitlines())
        assert kwargs == dict(
            stdout=srv.subprocess.PIPE,
            stderr=srv.subprocess.STDOUT,
            text=True,
            bufsize=1,
        )
        if state.launch_error:
            raise state.launch_error
        state.events.append("start")
        return _Process(state)

    def sync(target, enabled):
        state.events.append("sync")
        state.syncs.append((target, enabled))
        return True

    def rotate(projects, limit):
        state.events.append("rotation")
        state.rotations.append((projects, limit))
        return True

    monkeypatch.setattr(srv.subprocess, "Popen", popen)
    monkeypatch.setattr(state.handler, "_sync_auto_shield", sync)
    monkeypatch.setattr(state.handler, "_run_memory_rotation", rotate)
    return state


@pytest.mark.parametrize("platform_name", ["linux", "win32"])
def test_success_uses_exact_selection_saved_config_and_ordered_followup(
    deployment, monkeypatch, platform_name
):
    state = deployment
    monkeypatch.setattr(srv.sys, "platform", platform_name)
    state.config.update({"cb-autosweep": True, "slider-episodes": "7"})
    saved_choices = (
        '{"owner-key": "preserve bytes", "cb-autosweep": true, '
        '"slider-episodes": "7"}\n'
    )
    state.config_file.write_text(saved_choices)
    state.handler.handle_api_deploy(state.params)
    assert state.handler.responses == [(200, None)]
    assert state.selections == [[state.params["repos"][0]]]
    assert state.config_file.read_text() == saved_choices
    assert state.events == ["start", "wait", "closed", "wait", "sync", "rotation"]
    assert state.syncs == [(str(state.root), True)]
    assert state.rotations == [
        ([{"path": state.params["repos"][0], "reason": "git"}], 7)
    ]
    assert list(state.root.glob("anisguard_deploy_*")) == []


def test_failed_process_leaves_both_followups_untouched(deployment):
    state = deployment
    state.exit_code = 3
    state.handler.handle_api_deploy(state.params)
    assert state.events == ["start", "wait", "closed", "wait"]
    assert not state.syncs and not state.rotations
    assert b"[WARN] Deployment failed" in state.handler.wfile.getvalue()
    assert list(state.root.glob("anisguard_deploy_*")) == []


def deployment_result(handler):
    lines = handler.wfile.getvalue().decode().splitlines()
    prefix = "[DEPLOYMENT_RESULT] "
    results = [
        json.loads(line[len(prefix) :]) for line in lines if line.startswith(prefix)
    ]
    assert len(results) == 1
    assert lines[-1].startswith(prefix)
    return results[0]


@pytest.mark.parametrize("exit_code", [0, 3])
def test_deployment_emits_one_terminal_result(deployment, exit_code):
    deployment.exit_code = exit_code
    deployment.handler.handle_api_deploy(deployment.params)
    result = deployment_result(deployment.handler)
    assert result["schema_version"] == 1
    assert result["script_exit_code"] == exit_code
    assert result["success"] is (exit_code == 0)
    assert result["followups_completed"] is (exit_code == 0)
    assert result["running_client_verified"] is False


@pytest.mark.parametrize("followup", ["_sync_auto_shield", "_run_memory_rotation"])
def test_followup_failure_cannot_report_deployment_success(
    deployment, monkeypatch, followup
):
    monkeypatch.setattr(deployment.handler, followup, lambda *_args: False)
    deployment.handler.handle_api_deploy(deployment.params)
    result = deployment_result(deployment.handler)
    assert result["script_exit_code"] == 0
    assert result["success"] is False
    assert result["followups_completed"] is False


def test_launch_failure_has_no_successful_exit_code(deployment):
    deployment.launch_error = OSError("inert launch failure")
    deployment.handler.handle_api_deploy(deployment.params)
    result = deployment_result(deployment.handler)
    assert result["script_exit_code"] is None
    assert result["success"] is False


def test_cleanup_failure_invalidates_an_otherwise_successful_result(
    deployment, monkeypatch
):
    temporary_directory = srv.tempfile.TemporaryDirectory

    class FailedCleanup:
        def __init__(self, **kwargs):
            self.directory = temporary_directory(**kwargs)

        def __enter__(self):
            return self.directory.__enter__()

        def __exit__(self, *args):
            self.directory.__exit__(*args)
            raise OSError("inert cleanup failure")

    monkeypatch.setattr(srv.tempfile, "TemporaryDirectory", FailedCleanup)
    deployment.handler.handle_api_deploy(deployment.params)
    result = deployment_result(deployment.handler)
    assert result["script_exit_code"] == 0
    assert result["success"] is False


@pytest.mark.parametrize(
    "error", [OSError("cannot launch"), RuntimeError("unexpected")]
)
def test_launch_errors_remain_visible_and_release_selection(deployment, error):
    state = deployment
    state.launch_error = error
    state.handler.handle_api_deploy(state.params)
    assert (
        b"[ERROR] Failed to execute deployment script" in state.handler.wfile.getvalue()
    )
    assert str(error).encode() in state.handler.wfile.getvalue()
    assert not state.syncs and not state.rotations
    assert list(state.root.glob("anisguard_deploy_*")) == []


class _InterruptedStream(io.BytesIO):
    def __init__(self, marker):
        super().__init__()
        self.marker = marker
        self.failed = False

    def write(self, data):
        if self.marker in data and not self.failed:
            self.failed = True
            raise BrokenPipeError("stream interrupted")
        return super().write(data)


@pytest.mark.parametrize(
    "marker, events",
    [(b"[SELECTED]", []), (b"backend output", ["start", "closed", "wait"])],
)
def test_stream_failure_releases_selection_and_owned_child(deployment, marker, events):
    state = deployment
    state.handler.wfile = _InterruptedStream(marker)
    state.handler.handle_api_deploy(state.params)
    assert state.events == events
    assert not state.syncs and not state.rotations
    assert b"stream interrupted" in state.handler.wfile.getvalue()
    assert list(state.root.glob("anisguard_deploy_*")) == []


def test_interrupted_stream_waits_for_a_real_child(monkeypatch):
    # A tiny Python child exercises Popen's real cleanup, never a deployer.
    popen = srv.subprocess.Popen
    processes = []
    waits = []

    def start(command, **kwargs):
        process = popen(command, **kwargs)
        processes.append(process)
        wait = process.wait

        def tracked_wait(*args, **options):
            result = wait(*args, **options)
            waits.append(result)
            return result

        monkeypatch.setattr(process, "wait", tracked_wait)
        return process

    monkeypatch.setattr(srv.subprocess, "Popen", start)
    handler = _Handler()
    handler.wfile = _InterruptedStream(b"backend output")
    with pytest.raises(BrokenPipeError, match="stream interrupted"):
        handler._stream_deployment(
            [srv.sys.executable, "-c", "print('backend output', flush=True)"]
        )
    assert len(processes) == 1
    assert processes[0].stdout.closed
    assert processes[0].returncode == 0
    assert waits == [0]


def test_selection_write_failure_is_reported_and_cleans_up(deployment, monkeypatch):
    state = deployment

    def denied(*_args, **_kwargs):
        raise PermissionError("selection write denied")

    monkeypatch.setattr(srv, "open", denied, raising=False)
    state.handler.handle_api_deploy(state.params)
    assert not state.commands and not state.syncs and not state.rotations
    assert b"selection write denied" in state.handler.wfile.getvalue()
    assert list(state.root.glob("anisguard_deploy_*")) == []


@pytest.mark.parametrize("bad_selection", [[], ["/not-in-the-scan"]])
def test_invalid_selection_is_refused_before_preferences_or_stream(
    deployment, bad_selection
):
    state = deployment
    state.params["repos"] = bad_selection
    state.handler.handle_api_deploy(state.params)
    assert state.handler.responses[0][0] == 400
    assert not state.config_file.exists()
    assert not state.commands and not state.handler.headers


def test_preference_write_failure_is_json_error_before_stream(deployment, monkeypatch):
    state = deployment

    def denied(*_args, **_kwargs):
        raise PermissionError("preferences denied")

    monkeypatch.setattr(srv, "atomic_write_json", denied)
    state.handler.handle_api_deploy(state.params)
    assert state.handler.responses == [
        (
            500,
            {
                "success": False,
                "log": "Could not persist the workflow preference: preferences denied",
            },
        )
    ]
    assert not state.commands and not state.handler.headers


@pytest.mark.parametrize(
    "requested, configured, expected",
    [
        (False, True, False),
        (True, False, True),
        ("false", True, True),
        (None, False, False),
    ],
)
def test_firewall_override_and_disabled_rotation(
    deployment, requested, configured, expected
):
    state = deployment
    state.params["identityFirewall"] = requested
    state.config.update({"cb-metadev": configured, "cb-rotate": False})
    state.config_file.write_text(json.dumps(state.config) + "\n")
    state.handler.handle_api_deploy(state.params)
    assert ("-f" in state.commands[0]) is expected
    assert not state.rotations
    assert state.syncs == [(str(state.root), False)]
