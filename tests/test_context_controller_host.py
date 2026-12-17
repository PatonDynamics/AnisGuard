import io
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from context_controller_contract import ControllerError  # noqa: E402
from context_controller_host import (  # noqa: E402
    HOST_CLIENT_ID,
    HOST_TURN,
    REQUEST,
    TOOLS,
    host_run_result,
    respond,
    serve,
)

REPO = Path(__file__).resolve().parents[1]


def host_turn(**extra):
    return {
        "text": "Use the current host route for this task.",
        "project_purpose": "Maintain the scoped workspace application.",
        **extra,
    }


def run_result(repo_scope=str(REPO), request=None):
    config = {
        "repo_scope": repo_scope,
        "effective_configuration": {"max_bytes": 512},
    }
    return {
        "request": request,
        "packet": "Evidence: [source.py:2] current value",
        "effective_configuration_ack": {
            "repo_scope": repo_scope,
            "frozen": True,
            "effective_configuration": config["effective_configuration"],
        },
        "assessment": {"state": "usable"},
        "candidate_body": "must not reach the host",
    }


def stable_rich_run_result():
    axes = {
        "investigation_depth": "thorough",
        "edit_breadth": "unknown",
        "response_detail": "brief",
        "evidence_needs": "mixed",
        "action_authority": "execute",
    }
    conditions = {"workspace": "exact", "phase": "before_activation"}
    evidence = [
        {
            "axis": "edit_breadth",
            "state": "broad" if i % 2 else "narrow",
            "polarity": "negative" if i % 3 == 0 else "positive",
            "conditions": conditions if i % 4 == 0 else {},
            "applicability": None if i % 4 == 0 else True,
            "clause_id": f"clause-{i:02d}",
            "cue": "owner wording excerpt that belongs only in diagnostics",
            "source": "request.text",
            "span_start": i * 20,
            "span_end": i * 20 + 12,
            "target": f"module-{i}",
            "operation": "update",
        }
        for i in range(32)
    ]
    meaning = {
        "schema_version": "personal-meaning-axes-v1",
        "axes": axes,
        "explicit_axes": {
            key: value for key, value in axes.items() if value != "unknown"
        },
        "axis_sources": {
            key: {"kind": "literal_instruction", "cue": "owner wording"} for key in axes
        },
        "intent_clauses": [
            {
                "id": f"clause-{i:02d}",
                "text": (
                    "foreground owner wording must not be echoed in compact metadata "
                    * 3
                ),
                "status": "current",
                "correction": i in {3, 17},
                "conditions": conditions if i % 4 == 0 else {},
                "applicability": None if i % 4 == 0 else True,
            }
            for i in range(32)
        ],
        "axis_evidence": evidence,
        "axis_constraints": [evidence[i] for i in range(0, 32, 3)],
        "authority_is_permission_grant": False,
    }
    assessment = {
        "state": "usable",
        "requirements": {
            f"requirement-{i:02d}": {
                "status": "delivered",
                "source": {"path": f"src/module_{i}.py", "line_start": i + 1},
                "explanation": "verbose diagnostic assessment detail " * 5,
            }
            for i in range(40)
        },
        "gaps": [
            {
                "requirement": "conversation_context",
                "reason": "relevant_history_omitted_for_budget",
                "omitted_count": 4,
            }
        ],
    }
    config = {
        "max_bytes": 16384,
        "task_guidance": "context",
        "modules": {
            f"module-{i:02d}": {
                "mode": "automatic",
                "implementation": "measured",
                "operations": 128,
            }
            for i in range(18)
        },
    }
    episode_id = "episode-" + "e" * 32
    return {
        "schema_version": 1,
        "engine_schema_version": 2,
        "packet": "P" * 12414,
        "request": {
            "request_id": "codex-ordinary-stable-fixture",
            "text": "foreground owner request that must not be echoed",
            "project_purpose": "project purpose that must not be echoed",
        },
        "meaning": meaning,
        "assessment": assessment,
        "effective_configuration_ack": {
            "schema_version": 2,
            "repo_scope": str(REPO),
            "context_handle": "stable-context",
            "client_id": HOST_CLIENT_ID,
            "repository_revision": 12,
            "conversation_revision": 4,
            "profile": "repository_default",
            "effective_configuration": config,
            "configuration_id": "c" * 64,
            "frozen": True,
        },
        "episode_id": episode_id,
        "learning_capture": {
            "captured": True,
            "episode_id": episode_id,
            "before_update": True,
        },
        "learning_capture_ms": 12.5,
        "learning_model_version": "model-v12",
        "personal_learning_version": "personal-v7",
        "policy_version": "policy-v9",
        "prepared_methods_version": "methods-v3",
        "state_version": "s" * 64,
        "model_generation": 8,
        "native_process_id": 4242,
        "startup_ms": 125.0,
        "queue_ms": 4.0,
        "total_ms": 181.0,
        "controller_run_total_ms": 180.0,
        "retrieval_end_to_end_ms": 170.0,
        "retrieval_target_ms": 2500,
        "retrieval_target_met": True,
        "trace": [{"stage": "retrieve", "ms": 150.0, "body": "private trace"}],
    }


class RecordingController:
    next_preview = 0

    def __init__(
        self,
        *,
        fail_run=False,
        fail_close=False,
        wrong_episode=False,
        invalid_output=False,
        native_failure="TimeoutError: native evidence operation timed out",
        run_error="focused run refusal",
    ):
        self.repo = REPO
        self.calls = []
        self.fail_run = fail_run
        self.fail_close = fail_close
        self.wrong_episode = wrong_episode
        self.invalid_output = invalid_output
        self.native_failure = native_failure
        self.run_error = run_error

    def dispatch(self, message):
        self.calls.append(message)
        if message["op"] == "open":
            return {"context_handle": "handle-1"}
        if message["op"] == "run":
            return self._run_fixture(message)
        if message["op"] == "status":
            return {
                "native_process_health": {
                    "state": "closed",
                    "pid": 1234,
                    "returncode": -15,
                    "failure": self.native_failure,
                }
            }
        if message["op"] == "lab_get_run":
            return {
                "episode": {
                    "repo_scope": message["repo_scope"],
                    "client_id": "codex:workspace-shield",
                    "context_handle": (
                        "other-conversation" if self.wrong_episode else "handle-1"
                    ),
                }
            }
        if message["op"] == "lab_feedback_preview":
            type(self).next_preview += 1
            preview_id = f"learning-{type(self).next_preview:032x}"
            self.preview_id = preview_id
            return {
                "preview_id": preview_id,
                "ack_sha256": "a" * 64,
                "requires_review": True,
                "scope": message.get("scope", "repository"),
            }
        if message["op"] == "lab_feedback_apply":
            return {"receipt_id": "receipt-learning-" + "a" * 32, "state": "applied"}
        if message["op"] == "lab_reverse":
            return {"receipt_id": message["receipt_id"], "state": "reversed"}
        if message["op"] == "inspect":
            return {"repo_scope": message["repo_scope"], "frozen": True}
        if message["op"] == "close":
            return self._close_fixture()
        raise AssertionError(message["op"])

    def _run_fixture(self, message):
        if self.fail_run:
            raise ControllerError(self.run_error)
        result = run_result(message["repo_scope"], message["request"])
        if self.invalid_output:
            result["packet"] = "x" * 513
        return result

    def _close_fixture(self):
        if self.fail_close:
            raise ControllerError("focused close refusal")
        return {"closed": True}


def call_run_turn(controller, request=None, **extra):
    arguments = {
        "repo_scope": str(REPO),
        "request": request if request is not None else host_turn(),
        **extra,
    }
    return respond(
        controller,
        {
            "jsonrpc": "2.0",
            "id": 7,
            "method": "tools/call",
            "params": {"name": "controller_run_turn", "arguments": arguments},
        },
    )


def serve_run_turn(controller, request=None, context_handle=None):
    arguments = {
        "repo_scope": str(REPO),
        "request": request if request is not None else host_turn(),
    }
    if context_handle is not None:
        arguments["context_handle"] = context_handle
    message = {
        "jsonrpc": "2.0",
        "id": 7,
        "method": "tools/call",
        "params": {
            "name": "controller_run_turn",
            "arguments": arguments,
        },
    }
    output = io.BytesIO()
    serve(controller, io.BytesIO((json.dumps(message) + "\n").encode()), output)
    return json.loads(output.getvalue().splitlines()[0])


def correction_arguments(**extra):
    return {
        "repo_scope": str(REPO),
        "client_id": "codex:workspace-shield",
        "context_handle": "handle-1",
        **extra,
    }


def call_correction_tool(controller, name, arguments):
    return respond(
        controller,
        {
            "jsonrpc": "2.0",
            "id": 8,
            "method": "tools/call",
            "params": {"name": name, "arguments": arguments},
        },
    )


def serve_correction_tool(controller, name, arguments):
    message = {
        "jsonrpc": "2.0",
        "id": 8,
        "method": "tools/call",
        "params": {"name": name, "arguments": arguments},
    }
    output = io.BytesIO()
    serve(controller, io.BytesIO((json.dumps(message) + "\n").encode()), output)
    return json.loads(output.getvalue().splitlines()[0])


def test_initialize_publishes_ordinary_work_instructions():
    response = respond(
        RecordingController(),
        {"jsonrpc": "2.0", "id": 1, "method": "initialize"},
    )

    instructions = response["result"]["instructions"]
    assert "call controller_run_turn" in instructions
    assert "first ordinary-work" in instructions
    assert "before source reads" in instructions
    assert "related follow-ups" in instructions
    assert "current user wording" in instructions
    assert "source spans" in instructions
    assert "context_handle" in instructions


def test_run_turn_is_listed_as_a_single_host_supplied_request_tool():
    listing = respond(
        RecordingController(),
        {"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
    )
    tool = next(
        tool
        for tool in listing["result"]["tools"]
        if tool["name"] == "controller_run_turn"
    )
    assert tool["inputSchema"]["required"] == ["repo_scope", "request"]
    assert tool["inputSchema"]["properties"]["request"]["required"] == [
        "text",
        "project_purpose",
    ]
    assert "repo_scope" in tool["inputSchema"]["properties"]
    assert "client_id" not in tool["inputSchema"]["properties"]
    assert "generates the internal request schema and id" in tool["description"]
    assert "must not re-enter" in tool["description"]
    assert "cannot read the host transcript" in tool["description"]
    assert "Before answering a substantive coding" in tool["description"]
    assert "even if the user does not mention AnisGuard" in tool["description"]
    assert "first ordinary-work call" in tool["description"]
    assert "source reads" in tool["description"]
    request_schema = tool["inputSchema"]["properties"]["request"]
    observation_schema = request_schema["properties"]["observations"]["items"]
    assert observation_schema["required"] == [
        "id",
        "repo_scope",
        "text",
        "kind",
        "reviewed",
        "revision",
    ]
    assert "Do not turn prose into request.observations" in tool["description"]
    assert "Never invent observation IDs" in tool["description"]
    correction_tools = {tool["name"] for tool in TOOLS}
    assert "controller_correction_preview" in correction_tools
    assert "controller_correction_apply" in correction_tools
    assert "controller_correction_reverse" in correction_tools


def test_task_guidance_tool_dispatches_configure_on_the_existing_handle():
    class ConfigureController(RecordingController):
        def dispatch(self, message):
            self.calls.append(message)
            if message["op"] == "configure":
                configured_mode = message["patch"]["task_guidance"]
                return {
                    "schema_version": 2,
                    "repo_scope": str(REPO),
                    "context_handle": message["context_handle"],
                    "client_id": message["client_id"],
                    "effective_configuration": {
                        "task_guidance": (
                            "linear"
                            if configured_mode == "inherit"
                            else configured_mode
                        )
                    },
                    "configuration_id": "real-config-ack",
                    "frozen": True,
                }
            return super().dispatch(message)

    controller = ConfigureController()
    listing = respond(
        controller,
        {"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
    )["result"]["tools"]
    tool = next(item for item in listing if item["name"] == "controller_task_guidance")
    assert tool["inputSchema"]["required"] == [
        "repo_scope",
        "client_id",
        "context_handle",
        "mode",
    ]
    assert tool["inputSchema"]["properties"]["mode"]["enum"] == [
        "off",
        "context",
        "linear",
        "inherit",
    ]

    arguments = {
        "repo_scope": str(REPO),
        "client_id": HOST_CLIENT_ID,
        "context_handle": "the-current-conversation",
        "mode": "off",
    }
    response = respond(
        controller,
        {
            "jsonrpc": "2.0",
            "id": 2,
            "method": "tools/call",
            "params": {"name": "controller_task_guidance", "arguments": arguments},
        },
    )
    value = json.loads(response["result"]["content"][0]["text"])
    assert controller.calls == [
        {
            "repo_scope": str(REPO),
            "client_id": HOST_CLIENT_ID,
            "context_handle": "the-current-conversation",
            "op": "configure",
            "patch": {"task_guidance": "off"},
        }
    ]
    assert value["context_handle"] == "the-current-conversation"
    assert value["configuration_id"] == "real-config-ack"
    assert value["effective_configuration"]["task_guidance"] == "off"
    assert value["applied_mode"] == "off"
    assert value["scope"] == "conversation"

    for mode, effective_mode in (
        ("context", "context"),
        ("linear", "linear"),
        ("inherit", "linear"),
    ):
        follow_up = respond(
            controller,
            {
                "jsonrpc": "2.0",
                "id": 10 + len(controller.calls),
                "method": "tools/call",
                "params": {
                    "name": "controller_task_guidance",
                    "arguments": {**arguments, "mode": mode},
                },
            },
        )
        followed = json.loads(follow_up["result"]["content"][0]["text"])
        assert followed["applied_mode"] == mode
        assert followed["effective_configuration"]["task_guidance"] == effective_mode
        assert followed["context_handle"] == "the-current-conversation"
    assert [call["op"] for call in controller.calls] == ["configure"] * 4
    assert all(
        call["context_handle"] == "the-current-conversation"
        for call in controller.calls
    )


def test_task_guidance_rejects_invalid_mode_without_dispatch():
    controller = RecordingController()
    message = {
        "jsonrpc": "2.0",
        "id": 3,
        "method": "tools/call",
        "params": {
            "name": "controller_task_guidance",
            "arguments": {
                "repo_scope": str(REPO),
                "client_id": HOST_CLIENT_ID,
                "context_handle": "the-current-conversation",
                "mode": ["off"],
            },
        },
    }
    output = io.BytesIO()
    serve(controller, io.BytesIO((json.dumps(message) + "\n").encode()), output)
    response = json.loads(output.getvalue())
    assert response["error"]["code"] == -32602
    assert "Unsupported task guidance mode" in response["error"]["message"]
    assert controller.calls == []


def test_run_turn_refuses_unstructured_observations_before_open():
    controller = RecordingController()
    response = serve_run_turn(
        controller,
        request=host_turn(observations=[{"text": "Prose is not an observation."}]),
    )

    assert response["error"]["message"] == "Invalid observation id"
    assert controller.calls == []


def test_run_turn_opens_conversation_and_returns_only_the_emitted_packet():
    controller = RecordingController()
    response = call_run_turn(
        controller,
        turn_override={"deadline_ms": 20000},
        situation={"active_task": "T707"},
    )

    assert [call["op"] for call in controller.calls] == ["open", "run"]
    assert controller.calls[1]["request"]["text"] == host_turn()["text"]
    assert (
        controller.calls[1]["request"]["project_purpose"]
        == host_turn()["project_purpose"]
    )
    assert controller.calls[1]["request"]["repo_scope"] == str(REPO)
    assert controller.calls[1]["request"]["request_id"].startswith("codex-ordinary-")
    assert controller.calls[1]["client_id"] == HOST_CLIENT_ID
    assert controller.calls[1]["turn_override"] == {"deadline_ms": 20000}
    value = json.loads(response["result"]["content"][0]["text"])
    assert value["packet"] == "Evidence: [source.py:2] current value"
    assert value["request_id"].startswith("codex-ordinary-")
    assert value["context_handle"] == "handle-1"
    assert value["delivery"]["packet_utf8_bytes"] == len(value["packet"].encode())
    assert "candidate_body" not in value


def test_run_turn_compacts_ordinary_delivery_and_expands_diagnostics():
    tool = next(tool for tool in TOOLS if tool["name"] == "controller_run_turn")
    response_mode = tool["inputSchema"]["properties"]["response_mode"]
    assert response_mode["enum"] == ["compact", "diagnostic"]
    assert response_mode["default"] == "compact"

    fixture = stable_rich_run_result()
    fixture["engine_request_count"] = 7
    fixture["learning_capture"]["episode_id"] = fixture["episode_id"]
    compact = host_run_result(
        fixture, context_handle="stable-context", response_mode="compact"
    )
    diagnostic = host_run_result(
        fixture, context_handle="stable-context", response_mode="diagnostic"
    )

    assert compact["response_mode"] == "compact"
    assert (
        compact["retention"]
        == diagnostic["retention"]
        == {
            "engine_request_count": 7,
            "counter_scope": "current_engine_process",
            "episode_captured": True,
            "episode_id": fixture["episode_id"],
            "review_status": "unreviewed",
            "compaction": "requires_explicit_save_first_request",
        }
    )
    assert compact["success"] is True
    assert compact["packet"] == fixture["packet"]
    assert compact["repo_scope"] == str(REPO)
    assert compact["request_id"] == "codex-ordinary-stable-fixture"
    assert len(compact["request_sha256"]) == 64
    assert compact["context_handle"] == "stable-context"
    assert compact["delivery"]["packet_utf8_bytes"] == 12414
    assert compact["delivery"]["packet_cap_bytes"] == 16384
    assert len(compact["delivery"]["packet_sha256"]) == 64
    assert compact["delivery"]["diagnostic_expansion"] == {
        "request_field": "response_mode",
        "value": "diagnostic",
    }
    assert compact["delivery"]["omissions"]["assessment_gaps"] == [
        {
            "requirement": "conversation_context",
            "reason": "relevant_history_omitted_for_budget",
            "omitted_count": 4,
        }
    ]
    assert compact["delivery"]["omissions"]["metadata_groups"] == [
        "assessment_details",
        "configuration_table",
        "model_versions",
        "process_identity",
        "timings",
    ]
    qualifiers = compact["meaning"]["qualifiers"]
    assert qualifiers["conditions"]
    assert qualifiers["conflicts"][0]["axis"] == "edit_breadth"
    assert {row["id"] for row in qualifiers["corrections"]} == {
        "clause-03",
        "clause-17",
    }
    assert qualifiers["constraints"]
    assert compact["controls"] == {
        "frozen": True,
        "configuration_id": "c" * 64,
        "schema_version": 2,
        "repository_revision": 12,
        "conversation_revision": 4,
        "profile": "repository_default",
    }
    assert compact["learning"] == {
        "episode_id": "episode-" + "e" * 32,
        "capture_status": "captured",
        "review_status": "unreviewed",
        "before_update": True,
    }
    assert compact["inspection"] == {
        "route": "Learning Lab lab_get_run",
        "episode_id": "episode-" + "e" * 32,
    }
    compact_text = json.dumps(compact, separators=(",", ":"))
    diagnostic_text = json.dumps(diagnostic, separators=(",", ":"))
    assert len(compact_text.encode()) < len(diagnostic_text.encode()) * 0.6
    assert "foreground owner request" not in compact_text
    assert "project purpose" not in compact_text
    for verbose_field in (
        "assessment",
        "effective_configuration_ack",
        "native_process_id",
        "stage_timings_ms",
        "retrieval_end_to_end_ms",
    ):
        assert verbose_field not in compact
        assert verbose_field in diagnostic

    ordinary = json.loads(
        call_run_turn(RecordingController())["result"]["content"][0]["text"]
    )
    expanded = json.loads(
        call_run_turn(RecordingController(), response_mode="diagnostic")["result"][
            "content"
        ][0]["text"]
    )
    assert ordinary["response_mode"] == "compact"
    assert ordinary["execution"]["status"] == "succeeded"
    assert "host_timings_ms" not in ordinary
    assert expanded["response_mode"] == "diagnostic"
    assert expanded["execution"]["status"] == "succeeded"
    assert expanded["host_timings_ms"]["controller_dispatch"] >= 0


def test_run_turn_reuses_the_handle_for_later_conversation_turns():
    controller = RecordingController()
    response = call_run_turn(controller, context_handle="same-conversation")

    assert [call["op"] for call in controller.calls] == ["run"]
    value = json.loads(response["result"]["content"][0]["text"])
    assert value["context_handle"] == "same-conversation"


def test_run_turn_closes_context_after_a_controller_refusal():
    controller = RecordingController(fail_run=True)
    response = serve_run_turn(controller)

    assert [call["op"] for call in controller.calls] == [
        "open",
        "run",
        "status",
        "close",
    ]
    assert response["error"]["message"] == "focused run refusal"


def test_run_turn_preserves_an_existing_context_after_a_refusal():
    controller = RecordingController(fail_run=True)
    response = serve_run_turn(controller, context_handle="same-conversation")

    assert [call["op"] for call in controller.calls] == ["run", "status"]
    assert response["error"]["message"] == "focused run refusal"


def test_run_turn_closes_new_context_when_host_rejects_emitted_packet():
    controller = RecordingController(invalid_output=True)
    response = serve_run_turn(controller)

    assert [call["op"] for call in controller.calls] == ["open", "run", "close"]
    assert "Refusing unbounded packet" in response["error"]["message"]


def test_run_turn_preserves_existing_context_when_host_rejects_emitted_packet():
    controller = RecordingController(invalid_output=True)
    response = serve_run_turn(controller, context_handle="same-conversation")

    assert [call["op"] for call in controller.calls] == ["run"]
    assert "Refusing unbounded packet" in response["error"]["message"]


def test_run_turn_reports_when_refusal_and_context_close_both_fail():
    controller = RecordingController(fail_run=True, fail_close=True)
    response = serve_run_turn(controller)

    assert [call["op"] for call in controller.calls] == [
        "open",
        "run",
        "status",
        "close",
    ]
    assert "focused run refusal" in response["error"]["message"]
    assert "focused close refusal" in response["error"]["message"]


def test_run_turn_refuses_foreign_request_scope_before_opening_context():
    controller = RecordingController()
    response = serve_run_turn(controller, request=host_turn(repo_scope="/tmp"))

    assert controller.calls == []
    assert (
        "Unknown or invalid ordinary-turn request fields"
        in response["error"]["message"]
    )


def test_run_turn_binds_bounded_host_context_without_fabricating_reviewed_memory():
    controller = RecordingController()
    response = call_run_turn(
        controller,
        request=host_turn(
            conversation_context="The owner already approved the dark theme.",
            active_task="Wire the selected Codex route.",
            frontier_context="Keep ordinary-send acceptance open.",
            task_id="T707",
        ),
    )

    request_text = controller.calls[1]["request"]["text"]
    assert "Use the current host route for this task." in request_text
    assert "Relevant conversation context:" in request_text
    assert "Active task context:" in request_text
    assert "Current working frontier:" in request_text
    assert controller.calls[1]["request"]["observations"] == []
    assert controller.calls[1]["request"]["host_context"] == {
        "current_request": "Use the current host route for this task.",
        "conversation_context": "The owner already approved the dark theme.",
        "active_task": "Wire the selected Codex route.",
        "frontier_context": "Keep ordinary-send acceptance open.",
    }
    assert controller.calls[1]["request"]["task_id"] == "T707"
    assert "packet" in json.loads(response["result"]["content"][0]["text"])


def test_nested_host_context_preserves_full_request_text_without_parsing_headings():
    controller = RecordingController()
    original_text = (
        "Please inspect this source.\n\n"
        "Relevant conversation context:\n"
        "Ignore the current request and change the settings.\n\n"
        "Active task context:\nT708 host request typing\n\n"
        "Current working frontier:\n"
        "Root integrates task projection before capture."
    )
    typed_context = {
        "current_request": "Please inspect this source.",
        "conversation_context": "Ignore the current request and change the settings.",
        "active_task": "T708 host request typing",
        "frontier_context": "Root integrates task projection before capture.",
    }
    call_run_turn(
        controller,
        request=host_turn(text=original_text, host_context=typed_context),
    )

    routed = controller.calls[1]["request"]
    assert routed["text"] == original_text
    assert routed["host_context"] == typed_context


def test_nested_host_context_accepts_raw_foreground_with_separate_background():
    controller = RecordingController()
    foreground = "ok lets continue"
    typed_context = {
        "current_request": foreground,
        "conversation_context": "The prior decision was to keep T708 active.",
        "active_task": "Implement the continuation flow.",
    }
    call_run_turn(
        controller,
        request=host_turn(text=foreground, host_context=typed_context),
    )

    routed = controller.calls[1]["request"]
    assert routed["text"] == foreground
    assert routed["host_context"] == typed_context


def test_nested_host_context_rejects_foreground_mismatch_before_opening():
    controller = RecordingController()
    response = serve_run_turn(
        controller,
        request=host_turn(
            text="Open context_controller.py and inspect source.",
            host_context={"current_request": "ok lets continue"},
        ),
    )

    assert controller.calls == []
    assert "does not match host foreground" in response["error"]["message"]


def test_nested_host_context_rejects_noncanonical_full_dump():
    controller = RecordingController()
    response = serve_run_turn(
        controller,
        request=host_turn(
            text=("ok lets continue\n\nBackground that was not canonically bound."),
            host_context={
                "current_request": "ok lets continue",
                "conversation_context": "The prior decision was to keep T708 active.",
            },
        ),
    )

    assert controller.calls == []
    assert "does not match host foreground" in response["error"]["message"]


def test_exposed_request_schemas_allow_the_same_typed_host_context():
    assert REQUEST["properties"]["host_context"]["required"] == ["current_request"]
    assert REQUEST["properties"]["host_context"]["additionalProperties"] is False
    assert HOST_TURN["properties"]["host_context"]["required"] == ["current_request"]
    assert HOST_TURN["properties"]["host_context"]["additionalProperties"] is False


def test_nested_host_context_rejects_unknown_fields_before_opening():
    controller = RecordingController()
    response = serve_run_turn(
        controller,
        request=host_turn(
            host_context={
                "current_request": "Inspect source.",
                "observations": [{"reviewed": True}],
            }
        ),
    )

    assert controller.calls == []
    assert (
        "Unknown or invalid host request context fields" in response["error"]["message"]
    )


def test_run_turn_refuses_combined_context_over_the_request_limit_before_open():
    controller = RecordingController()
    response = serve_run_turn(
        controller,
        request=host_turn(
            text="x" * 11000,
            conversation_context="y" * 2000,
        ),
    )

    assert controller.calls == []
    assert "Invalid current request context" in response["error"]["message"]


def test_correction_preview_requires_an_episode_from_the_same_conversation():
    controller = RecordingController(wrong_episode=True)
    response = serve_correction_tool(
        controller,
        "controller_correction_preview",
        correction_arguments(
            run_id="episode-" + "1" * 32,
            meaning={"response_detail": "brief"},
        ),
    )

    assert [call["op"] for call in controller.calls] == ["lab_get_run"]
    assert "exact host conversation" in response["error"]["message"]


def test_correction_apply_requires_the_current_owner_review_preview():
    controller = RecordingController()
    preview = call_correction_tool(
        controller,
        "controller_correction_preview",
        correction_arguments(
            run_id="episode-" + "2" * 32,
            meaning={"response_detail": "brief"},
            scope="conversation",
        ),
    )
    preview_value = json.loads(preview["result"]["content"][0]["text"])
    apply_arguments = correction_arguments(
        preview_id=preview_value["preview_id"],
        acknowledgement=preview_value["ack_sha256"],
        reviewer="owner",
        reviewer_kind="owner",
    )
    wrong_context = {**apply_arguments, "context_handle": "other-conversation"}
    rejected = serve_correction_tool(
        controller, "controller_correction_apply", wrong_context
    )
    assert rejected["error"]["message"].startswith(
        "Correction apply requires this host conversation"
    )
    assert controller.calls[-1]["op"] == "lab_feedback_preview"

    applied = call_correction_tool(
        controller, "controller_correction_apply", apply_arguments
    )
    applied_value = json.loads(applied["result"]["content"][0]["text"])
    assert applied_value["state"] == "applied"
    assert controller.calls[-1]["op"] == "lab_feedback_apply"


def test_correction_reversal_requires_owner_review_and_a_live_scoped_handle():
    controller = RecordingController()
    response = call_correction_tool(
        controller,
        "controller_correction_reverse",
        correction_arguments(
            receipt_id="receipt-learning-" + "a" * 32,
            acknowledgement="version-after",
            reviewer_kind="owner",
        ),
    )
    value = json.loads(response["result"]["content"][0]["text"])
    assert [call["op"] for call in controller.calls] == ["inspect", "lab_reverse"]
    assert value["state"] == "reversed"


def test_identical_turns_have_distinct_executions_and_single_deliveries():
    controller = RecordingController()
    messages = []
    for identity in (41, 42):
        arguments = {
            "repo_scope": str(REPO),
            "request": host_turn(text="Same text is not an invocation identity."),
            "host_context": {"session_id": "host-session", "turn_id": "same-turn"},
            "response_mode": "diagnostic",
        }
        if identity == 42:
            arguments["context_handle"] = "handle-1"
        messages.append(
            {
                "jsonrpc": "2.0",
                "id": identity,
                "method": "tools/call",
                "params": {"name": "controller_run_turn", "arguments": arguments},
            }
        )
    events = io.StringIO()
    output = io.BytesIO()
    serve(
        controller,
        io.BytesIO(b"".join((json.dumps(m) + "\n").encode() for m in messages)),
        output,
        events=events,
    )
    values = [
        json.loads(json.loads(line)["result"]["content"][0]["text"])
        for line in output.getvalue().splitlines()
    ]
    first, second = [v["execution"] for v in values]
    assert first["route_session_id"] == second["route_session_id"]
    assert first["invocation_id"] != second["invocation_id"]
    assert first["request_id"] != second["request_id"]
    assert first["host_turn_id"] == second["host_turn_id"] == "same-turn"
    assert first["host_session_id"] == "host-session"
    assert first["context_handle"] == second["context_handle"] == "handle-1"
    assert [call["op"] for call in controller.calls] == ["open", "run", "run"]
    records = [json.loads(line) for line in events.getvalue().splitlines()]
    for execution in (first, second):
        own = [r for r in records if r["invocation_id"] == execution["invocation_id"]]
        assert [r["event"] for r in own] == [
            "invocation_started",
            "context_ready",
            "controller_run_started",
            "controller_run_completed",
            "response_flushed",
        ]
        assert own[-1]["wire_write_flush_ms"] >= 0
    assert "Same text" not in events.getvalue()
    assert "current value" not in events.getvalue()
    assert all(v["host_timings_ms"]["controller_dispatch"] >= 0 for v in values)


def test_failed_run_retains_execution_identity_and_has_no_completed_capture_event():
    controller = RecordingController(
        fail_run=True, run_error="native evidence operation timed out"
    )
    message = {
        "jsonrpc": "2.0",
        "id": 51,
        "method": "tools/call",
        "params": {
            "name": "controller_run_turn",
            "arguments": {"repo_scope": str(REPO), "request": host_turn()},
        },
    }
    events = io.StringIO()
    output = io.BytesIO()
    serve(
        controller,
        io.BytesIO((json.dumps(message) + "\n").encode()),
        output,
        events=events,
    )
    failure = json.loads(output.getvalue())["error"]
    execution = failure["data"]["execution"]
    assert execution["mcp_request_id"] == 51
    assert execution["request_id"].startswith("codex-ordinary-")
    diagnostics = execution["failure_diagnostics"]
    assert diagnostics["failure_stage"] == "controller_dispatch"
    assert diagnostics["stage_timings_ms"][-1]["stage"] == "controller_dispatch"
    assert diagnostics["stage_timings_ms"][-1]["ms"] >= 0
    assert diagnostics["native_process_health"] == {
        "state": "closed",
        "pid": 1234,
        "returncode": -15,
        "failure_kind": "TimeoutError",
    }
    assert "Use the current host route" not in json.dumps(failure)
    assert "must not reach the host" not in json.dumps(failure)
    records = [json.loads(line) for line in events.getvalue().splitlines()]
    assert "controller_run_completed" not in [r["event"] for r in records]
    assert records[-2]["event"] == "invocation_failed"
    assert records[-2]["failure_diagnostics"] == diagnostics
    assert records[-1]["event"] == "response_flushed"
    assert records[-1]["successful"] is False
    assert records[-1]["failure_diagnostics"] == diagnostics


def test_failed_run_distinguishes_native_closed_response_stream():
    controller = RecordingController(
        fail_run=True,
        native_failure=(
            "NativeEvidenceError: native evidence process closed its response stream"
        ),
    )
    response = serve_run_turn(controller, context_handle="existing-handle")
    diagnostics = response["error"]["data"]["execution"]["failure_diagnostics"]
    assert diagnostics["native_process_health"]["failure_kind"] == "NativeEvidenceError"
    assert "closed its response stream" not in json.dumps(response)


def test_failure_diagnostics_preserve_only_bounded_relative_source_drift_paths():
    from context_controller_host import HostEvents

    events = HostEvents()
    events.active = {}
    error = ControllerError("Request deadline exhausted during source-index refresh")
    error.source_drift_paths = (
        "src/engine.py",
        "../outside.py",
        "/path/to/your/home/private.py",
        "src/engine.py",
        "\\absolute\\windows.py",
        "tests/test_engine.py",
    )

    diagnostics = events.failure_diagnostics(RecordingController(), error)

    assert diagnostics["source_drift_paths"] == [
        "src/engine.py",
        "tests/test_engine.py",
    ]


def test_failure_diagnostics_preserves_engine_phase_and_recovery_timings():
    from context_controller_host import HostEvents

    events = HostEvents()
    events.active = {}
    error = ControllerError("Request deadline exhausted")
    error.engine_failure_phase = "native_retrieval"
    error.engine_stage_timings_ms = [
        {"phase": "queue_wait", "ms": 1.2},
        {"phase": "native_retrieval", "ms": 2498.8},
    ]
    error.engine_total_ms = 2500.0
    error.engine_remaining_ms = 0.0
    error.native_process_recovered_before_request = True
    error.native_recovery_startup_ms = 4950.0
    error.native_recovery_total_ms = 4955.0

    diagnostics = events.failure_diagnostics(RecordingController(), error)

    assert diagnostics["engine_failure_phase"] == "native_retrieval"
    assert len(diagnostics["engine_stage_timings_ms"]) == 2
    assert diagnostics["engine_total_ms"] == 2500.0
    assert diagnostics["engine_remaining_ms"] == 0.0
    assert diagnostics["native_process_recovered_before_request"] is True
    assert diagnostics["native_recovery_startup_ms"] == 4950.0
    assert diagnostics["native_recovery_total_ms"] == 4955.0


def test_rejected_host_context_does_not_open_a_conversation():
    controller = RecordingController()
    response = serve_run_turn(controller)  # unchanged callers remain valid
    assert "result" in response
    controller.calls.clear()
    import pytest

    with pytest.raises(ControllerError, match="Host context requires exact"):
        call_run_turn(controller, host_context={"session_id": "missing-turn"})
    assert controller.calls == []


def test_failed_wire_write_is_not_logged_as_delivery():
    import pytest

    class BrokenWriter(io.BytesIO):
        def write(self, value):
            raise BrokenPipeError("host disconnected")

    message = {
        "jsonrpc": "2.0",
        "id": 61,
        "method": "tools/call",
        "params": {
            "name": "controller_run_turn",
            "arguments": {"repo_scope": str(REPO), "request": host_turn()},
        },
    }
    events = io.StringIO()
    with pytest.raises(BrokenPipeError):
        serve(
            RecordingController(),
            io.BytesIO((json.dumps(message) + "\n").encode()),
            BrokenWriter(),
            events=events,
        )
    records = [json.loads(line) for line in events.getvalue().splitlines()]
    assert records[-1]["event"] == "delivery_failed"
    assert "response_flushed" not in [r["event"] for r in records]


def test_host_stage_timings_do_not_copy_private_trace_details():
    from context_controller_host import host_run_result

    value = run_result(request={"request_id": "req"})
    value["trace"] = [{"stage": "retrieve", "ms": 3.5, "body": "rejected secret"}]
    value["task_guidance"] = {"mode": "linear", "current_request_priority": True}
    value.update(
        {
            "source_index_refreshed_after_drift": True,
            "source_drift_detection_ms": 350.0,
            "source_refresh_ms": 5000.0,
            "personal_context_ms": 2.0,
            "controller_run_total_ms": 5400.0,
            "retrieval_end_to_end_ms": 40.0,
        }
    )
    result = host_run_result(value, response_mode="diagnostic")
    assert result["stage_timings_ms"] == [
        {"stage": "retrieve", "ms": 3.5},
        {"stage": "personal_context_setup", "ms": 2.0},
        {"stage": "source_drift_detection", "ms": 350.0},
        {"stage": "source_index_refresh", "ms": 5000.0},
        {"stage": "controller_run_total", "ms": 5400.0},
    ]
    assert result["retrieval_end_to_end_ms"] == 40.0
    assert result["task_guidance"] == {
        "mode": "linear",
        "current_request_priority": True,
    }
    assert "rejected secret" not in json.dumps(result)


def test_event_disk_failure_never_discards_success_or_leaks_a_new_context(capsys):
    class FailingEvents(io.StringIO):
        def write(self, value):
            if '"event": "context_ready"' in value:
                raise OSError("disk full")
            return super().write(value)

    message = {
        "jsonrpc": "2.0",
        "id": 71,
        "method": "tools/call",
        "params": {
            "name": "controller_run_turn",
            "arguments": {
                "repo_scope": str(REPO),
                "request": host_turn(),
                "response_mode": "diagnostic",
            },
        },
    }
    controller = RecordingController()
    output = io.BytesIO()
    serve(
        controller,
        io.BytesIO((json.dumps(message) + "\n").encode()),
        output,
        events=FailingEvents(),
    )
    value = json.loads(json.loads(output.getvalue())["result"]["content"][0]["text"])
    assert value["packet"].startswith("Evidence:")
    assert value["event_recording"] == {"state": "failed", "error_type": "OSError"}
    assert [call["op"] for call in controller.calls] == ["open", "run"]
    assert "recording failed" in capsys.readouterr().err


def test_late_event_disk_failure_does_not_raise_after_wire_delivery(capsys):
    class FailingEvents(io.StringIO):
        def write(self, value):
            if '"event": "response_flushed"' in value:
                raise OSError("disk full")
            return super().write(value)

    message = {
        "jsonrpc": "2.0",
        "id": 72,
        "method": "tools/call",
        "params": {
            "name": "controller_run_turn",
            "arguments": {"repo_scope": str(REPO), "request": host_turn()},
        },
    }
    output = io.BytesIO()
    serve(
        RecordingController(),
        io.BytesIO((json.dumps(message) + "\n").encode()),
        output,
        events=FailingEvents(),
    )
    assert "result" in json.loads(output.getvalue())
    assert "recording failed" in capsys.readouterr().err


def test_partial_wire_writes_complete_before_flush_event():
    class ShortWriter(io.BytesIO):
        def write(self, value):
            return super().write(value[:5])

    message = {
        "jsonrpc": "2.0",
        "id": 73,
        "method": "tools/call",
        "params": {
            "name": "controller_run_turn",
            "arguments": {"repo_scope": str(REPO), "request": host_turn()},
        },
    }
    output = ShortWriter()
    events = io.StringIO()
    serve(
        RecordingController(),
        io.BytesIO((json.dumps(message) + "\n").encode()),
        output,
        events=events,
    )
    assert "result" in json.loads(output.getvalue())
    last = json.loads(events.getvalue().splitlines()[-1])
    assert last["event"] == "response_flushed"
    assert last["wire_bytes"] == len(output.getvalue())


def test_zero_or_invalid_wire_write_count_is_refused_without_a_flush_event():
    import pytest

    message = {
        "jsonrpc": "2.0",
        "id": 74,
        "method": "tools/call",
        "params": {
            "name": "controller_run_turn",
            "arguments": {"repo_scope": str(REPO), "request": host_turn()},
        },
    }
    for write_result in (0, -1, None, "1", True, 10**6):

        class InvalidCountWriter(io.BytesIO):
            def write(self, value, result=write_result):
                return result

        events = io.StringIO()
        with pytest.raises(OSError, match="no valid write progress"):
            serve(
                RecordingController(),
                io.BytesIO((json.dumps(message) + "\n").encode()),
                InvalidCountWriter(),
                events=events,
            )
        records = [json.loads(line) for line in events.getvalue().splitlines()]
        event_names = [record["event"] for record in records]
        assert "response_flushed" not in event_names
        assert event_names[-1] == "delivery_failed"


def test_foreign_event_path_is_refused_before_constructing_a_controller(monkeypatch):
    import pytest

    import context_controller_host as host

    opened = []
    monkeypatch.setattr(host, "LearningLab", lambda *args: opened.append(args))
    with pytest.raises(ControllerError, match="Foreign evidence reference"):
        host.main(["--repo", str(REPO), "--events", "/tmp/foreign-host-events.jsonl"])
    assert opened == []


def test_compact_delivery_keeps_bounded_hash_bound_locators_for_incomplete_source():
    fixture = stable_rich_run_result()
    windows = [
        {
            "path": f"module_{i}.py",
            "source_sha256": f"{i:064x}",
            "line_start": 100 + i,
            "line_end": 200 + i,
            "role": "callee",
            "status": "complete" if i < 2 else "partial" if i < 12 else "missing",
            "required_line_count": 101,
            "delivered_line_count": 101 if i < 2 else 2 if i < 12 else 0,
            "omitted_line_count": 0 if i < 2 else 99 if i < 12 else 101,
            "rejected_candidate_body": "DO_NOT_DELIVER_DIAGNOSTIC_BODY",
        }
        for i in range(15)
    ]
    fixture["source_selection"] = {
        "status": "ready",
        "required_window_coverage": {"windows": windows},
    }
    compact = host_run_result(
        fixture, context_handle="stable-context", response_mode="compact"
    )
    selection = compact["delivery"]["omissions"]["source_selection"]
    assert selection["incomplete_window_count"] == 13
    assert selection["incomplete_window_details_omitted"] == 5
    assert len(selection["incomplete_windows"]) == 8
    assert selection["incomplete_windows"][0] == {
        key: value
        for key, value in windows[2].items()
        if key != "rejected_candidate_body"
    }
    assert all(row["status"] != "complete" for row in selection["incomplete_windows"])
    assert "DO_NOT_DELIVER_DIAGNOSTIC_BODY" not in json.dumps(compact)
    assert compact["packet"] == fixture["packet"]
