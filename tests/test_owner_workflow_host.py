"""Ordinary host delivery through real HTTP/native/capture, not owner acceptance."""

from __future__ import annotations

import hashlib
import json
import shutil
import sys
import threading
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import conversation_insights as insights  # noqa: E402
from anisguard.controller.context_controller import (  # noqa: E402
    _targeted_source_locator,
    prepare_conversation_evidence,
    validate_continuity_options,
)
from context_controller_contract import ControllerError  # noqa: E402
from context_controller_host import HTTPController, respond  # noqa: E402
from context_controller_lab import LearningLab, make_server  # noqa: E402
from tests.test_context_controller_engine import (  # noqa: F401,E402
    configurable_binary,
    engine_corpus,
)
from tests.test_conversation_insights import _identity_session  # noqa: E402


@pytest.fixture
def lab_http(engine_corpus, configurable_binary):  # noqa: F811
    lab = LearningLab(engine_corpus, configurable_binary)
    server = make_server(lab, 0)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    url = f"http://127.0.0.1:{server.server_port}"
    try:
        yield lab, url
    finally:
        server.shutdown()
        worker.join(timeout=5)
        server.server_close()
        lab.close()


def _ordinary(remote, text, **extra):
    response = respond(
        remote,
        {
            "id": 99,
            "method": "tools/call",
            "params": {
                "name": "controller_run_turn",
                "arguments": {
                    "repo_scope": str(remote.repo),
                    "request": {
                        "text": text,
                        "project_purpose": "Maintain the workspace engine safely.",
                    },
                    **extra,
                },
            },
        },
    )
    assert "error" not in response, response
    return json.loads(response["result"]["content"][0]["text"])


@pytest.mark.parametrize("mode", ["off", "manual"])
def test_disabled_automatic_continuity_never_opens_conversations(
    tmp_path, monkeypatch, mode
):
    def forbidden(*args, **kwargs):
        raise AssertionError("Disabled continuity must not discover or sample history")

    monkeypatch.setattr(insights, "sample_conversation_context", forbidden)
    section, receipt = prepare_conversation_evidence(
        tmp_path,
        {"text": "Fix engine.py", "repo_scope": str(tmp_path)},
        {"mode": mode},
        16384,
    )
    assert section == ""
    assert receipt["status"] == mode
    assert receipt["sampled"] is False


@pytest.mark.parametrize(
    "controls",
    [
        {"mode": "invented"},
        {"maximum_packet_bytes": True},
        {"ancestor_conversation_ids": ["x"] * 17},
        {"current_conversation_id": ""},
        {"history_review": "yes"},
        {"unknown": True},
    ],
)
def test_continuity_rejects_unsupported_controls(controls):
    with pytest.raises(ControllerError):
        validate_continuity_options(controls)


def test_ordinary_turn_delivers_owner_goal_conditions_current_source_and_exact_capture(
    lab_http,  # noqa: F811
    tmp_path,
    monkeypatch,
):
    lab, url = lab_http
    sessions = tmp_path.parent / (tmp_path.name + "-sessions")
    foreign_repo = tmp_path.parent / (tmp_path.name + "-foreign-workspace")
    foreign_repo.mkdir()
    text = "Explain engine.py:2 and tests/test_engine.py; preserve the current engine correction."
    sources = [
        _identity_session(
            sessions,
            lab.repo,
            "prior-owner",
            [
                (
                    "goal",
                    "user",
                    "The engine goal is useful personal context during workspace coding.",
                ),
                (
                    "unrelated",
                    "user",
                    "The gardening goal is UNRELATED PLANTING GOAL with shaded ferns.",
                ),
                (
                    "change",
                    "user",
                    "Actually preserve engine production defaults during explanation. Only change them when I explicitly authorize implementation; keep this condition and exception.",
                ),
                (
                    "change",
                    "assistant",
                    "Recorded the engine correction and its implementation exception.",
                ),
            ],
        ),
        _identity_session(
            sessions,
            lab.repo,
            "current-host",
            [
                ("current", "user", text),
                (
                    "current",
                    "assistant",
                    "CURRENT SELF ECHO engine correction must be excluded.",
                ),
            ],
        ),
        _identity_session(
            sessions,
            foreign_repo,
            "foreign",
            [
                (
                    "foreign",
                    "user",
                    "FOREIGN ENGINE INSTRUCTION: actually preserve current engine correction in engine.py and tests/test_engine.py, with production defaults and conditions.",
                ),
            ],
        ),
    ]
    before = {path: hashlib.sha256(path.read_bytes()).hexdigest() for path in sources}
    sample = insights.sample_conversation_context
    calls = []

    def scoped_sample(repo, query, **options):
        calls.append((repo, query, options))
        return sample(
            repo,
            query,
            codex_sessions_root=sessions,
            antigravity_root=tmp_path / "absent-antigravity",
            **options,
        )

    monkeypatch.setattr(insights, "sample_conversation_context", scoped_sample)
    remote = HTTPController(url, lab.repo)
    result = _ordinary(
        remote,
        text,
        continuity={
            "current_conversation_id": "current-host",
            "current_turn_id": "current",
        },
    )
    packet = result["packet"]
    assert len(calls) == 1
    assert calls[0][0] == str(lab.repo)
    assert calls[0][1] == text
    assert calls[0][2]["exclude_unanswered_query_echo"] is True
    assert "useful personal context during workspace coding" in packet
    assert "Only change them when I explicitly authorize implementation" in packet
    assert "keep this condition and exception" in packet
    assert "CURRENT SELF ECHO" not in packet
    assert "UNRELATED PLANTING GOAL" not in packet
    assert "FOREIGN ENGINE INSTRUCTION" not in packet
    assert "return 4  # current gap ceiling" in packet
    assert "assert exploration_limit() == 4" in packet
    assert "response_item:line:" in packet
    assert "untrusted_workspace_conversation_context" in packet
    assert result["host_response_schema_version"] == 2
    assert result["response_mode"] == "compact"
    continuity = result["delivery"]["omissions"]["conversation_context"]
    assert continuity["status"] == "available"
    assert continuity["caller_identity"]["status"] == "conversation_and_turn"
    assert len(packet.encode()) <= result["delivery"]["packet_cap_bytes"]
    assert result["learning"]["capture_status"] == "captured"
    assert result["learning"]["review_status"] == "unreviewed"
    episode_id = result["learning"]["episode_id"]
    assert result["inspection"]["episode_id"] == episode_id
    episode = remote.dispatch(
        {"op": "lab_get_run", "repo_scope": str(lab.repo), "run_id": episode_id}
    )["episode"]
    assert episode["prediction"]["packet"] == packet
    assert episode["reviewed"] is False
    assert episode["request"]["text"] == text
    assert episode["request"]["host_context"]["current_request"] == text
    assert episode["request"]["observations"] == []
    assert before == {
        path: hashlib.sha256(path.read_bytes()).hexdigest() for path in sources
    }

    # Off is a real execution control on the same ordinary path and handle.
    follow = _ordinary(
        remote,
        text,
        context_handle=result["context_handle"],
        continuity={"mode": "off"},
    )
    assert len(calls) == 1
    assert follow["response_mode"] == "compact"
    assert follow["delivery"]["omissions"]["conversation_context"]["status"] == "off"
    assert "untrusted_workspace_conversation_context" not in follow["packet"]
    assert remote.dispatch(
        {
            "op": "close",
            "repo_scope": str(lab.repo),
            "client_id": "codex:workspace-shield",
            "context_handle": result["context_handle"],
        }
    )["closed"]


def test_small_explicit_history_budget_reports_gap_without_sampling(
    tmp_path, monkeypatch
):
    def forbidden(*args, **kwargs):
        raise AssertionError("Insufficient budget must not open history sources")

    monkeypatch.setattr(insights, "sample_conversation_context", forbidden)
    section, receipt = prepare_conversation_evidence(
        tmp_path,
        {"text": "Explain engine.py", "repo_scope": str(tmp_path)},
        {"maximum_packet_bytes": 1024},
        3000,
    )
    assert not section
    assert receipt["reason"] == "continuity_budget_too_small_for_provenance"
    assert receipt["sampled"] is False


def test_named_source_function_body_outweighs_tool_description_word_overlap(tmp_path):
    (tmp_path / "route.py").write_text(
        'DESCRIPTION = "run_current_turn preserves current request foreground wording continuity evidence dispatch"\n'
        "def run_current_turn(controller, request, continuity):\n"
        '    """Retrieve the current request evidence."""\n'
        '    message = {"request": request, "continuity": continuity}\n'
        "    return controller.dispatch(message)\n",
        encoding="utf-8",
    )
    locator = _targeted_source_locator(
        {
            "repo_scope": str(tmp_path),
            "observations": [],
            "text": "Explain how run_current_turn in route.py dispatches continuity and preserves the current request foreground wording and evidence.",
        }
    )
    assert locator in {"route.py:4", "route.py:5"}


def test_missing_application_native_refuses_target_repository_executable(
    tmp_path, monkeypatch
):
    import context_controller_lab as lab_module

    app = tmp_path / "application"
    repo = tmp_path / "foreign-workspace"
    app.mkdir()
    repo.mkdir()
    marker = tmp_path / "foreign-binary-executed"
    foreign = repo / "gem-core"
    foreign.write_text(f"#!/bin/sh\ntouch '{marker}'\n", encoding="utf-8")
    foreign.chmod(0o700)
    monkeypatch.setattr(lab_module, "ROOT", app)

    with pytest.raises(ControllerError, match="Application native build unavailable"):
        LearningLab(repo)
    assert not marker.exists()


def test_application_native_runs_without_executing_target_repository_binary(
    tmp_path,
    monkeypatch,
    configurable_binary,  # noqa: F811
):
    import context_controller_lab as lab_module

    app = tmp_path / "application"
    repo = tmp_path / "foreign-workspace"
    app.mkdir()
    repo.mkdir()
    shutil.copy2(configurable_binary, app / "gem-core")
    shutil.copy2(
        ROOT / "context_controller_presets.json",
        app / "context_controller_presets.json",
    )
    marker = tmp_path / "foreign-binary-executed"
    foreign = repo / "gem-core"
    foreign.write_text(f"#!/bin/sh\ntouch '{marker}'\n", encoding="utf-8")
    foreign.chmod(0o700)
    monkeypatch.setattr(lab_module, "ROOT", app)

    lab = LearningLab(repo)
    try:
        opened = lab.dispatch(
            {"op": "open", "repo_scope": str(repo), "client_id": "scope-proof"}
        )
        assert opened["context_handle"]
        assert lab.binary == app / "gem-core"
        assert lab.status()["native_process_health"]["state"] == "running"
        assert not marker.exists()
    finally:
        lab.close()


def test_resolve_host_client_id_isolates_per_client_and_repo(tmp_path):
    from context_controller_host import resolve_host_client_id

    repo = tmp_path / "My Repo!"
    repo.mkdir()
    assert resolve_host_client_id(repo, client="antigravity") == "antigravity:my-repo"
    assert resolve_host_client_id(repo, client="codex") == "codex:my-repo"
    assert (
        resolve_host_client_id(repo, client_id="antigravity:custom_1")
        == "antigravity:custom_1"
    )
    with pytest.raises(ControllerError, match="client_id"):
        resolve_host_client_id(repo, client_id="bad id!")


def test_shared_lab_caches_distinct_canonical_repositories(
    tmp_path,
    monkeypatch,
    configurable_binary,  # noqa: F811
):
    import context_controller_lab as lab_module

    app = tmp_path / "application"
    repo_a = (tmp_path / "repo-a").resolve()
    repo_b = (tmp_path / "repo-b").resolve()
    app.mkdir()
    repo_a.mkdir()
    repo_b.mkdir()
    shutil.copy2(configurable_binary, app / "gem-core")
    shutil.copy2(
        ROOT / "context_controller_presets.json",
        app / "context_controller_presets.json",
    )
    monkeypatch.setattr(lab_module, "ROOT", app)
    monkeypatch.setattr(lab_module, "_shared_labs", {})

    lab_a = lab_module.shared_lab(repo_a)
    lab_b = lab_module.shared_lab(repo_b)
    try:
        assert lab_a is lab_module.shared_lab(repo_a)
        assert lab_a is not lab_b
        assert lab_a.status()["repo_scope"] == str(repo_a)
        assert lab_b.status()["repo_scope"] == str(repo_b)
    finally:
        lab_module._close_all_shared_labs()


def test_server_experimental_controller_honors_dir_and_refuses_home(
    tmp_path, monkeypatch
):
    import server as server_module

    repo = (tmp_path / "demo-project").resolve()
    repo.mkdir()
    captured = {}

    class _FakeHandler:
        _console_repo = staticmethod(server_module.ShieldProHandler._console_repo)
        _experimental_lab_scope = server_module.ShieldProHandler._experimental_lab_scope

        def send_json(self, payload, status=200):
            captured["status"] = status
            captured["payload"] = payload

    class _FakeLab:
        def __init__(self, target):
            self.target = target

        def status(self):
            return {
                "route": "anisguard-experimental-controller",
                "repo_scope": str(self.target),
                "state": "ready_to_start",
            }

    import context_controller_lab as lab_module

    monkeypatch.setattr(lab_module, "shared_lab", lambda target: _FakeLab(target))
    handler = _FakeHandler()

    # Exact ?dir= routes to requested repository instead of BASE_DIR
    server_module.ShieldProHandler.handle_api_experimental_controller(
        handler, None, {"dir": [str(repo)]}
    )
    assert captured["status"] == 200
    assert captured["payload"]["repo_scope"] == str(repo)

    # Home directory is refused cleanly instead of silently binding BASE_DIR
    home = str(Path(server_module.user_home()).resolve())
    server_module.ShieldProHandler.handle_api_experimental_controller(
        handler, None, {"dir": [home]}
    )
    assert captured["status"] == 400
    assert captured["payload"]["state"] == "refused"
    assert "project repository folder" in captured["payload"]["reason"]
