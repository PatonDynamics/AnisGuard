"""Reviewed HTTP boundary retains original private plans and validates fixed IPC."""

import io
import json
import threading
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

import server as srv


@pytest.fixture
def handler(tmp_path, monkeypatch):
    value = object.__new__(srv.ShieldProHandler)
    value.wfile = io.BytesIO()
    value.send_json = Mock()
    value.send_response = Mock()
    value.send_header = Mock()
    value.end_headers = Mock()
    value.server = SimpleNamespace(
        scheduler_reviews={}, scheduler_review_lock=threading.Lock()
    )
    value._sync_auto_shield = Mock(
        side_effect=AssertionError("Never repeat scheduler mutations")
    )
    monkeypatch.setattr(srv, "user_home", lambda: str(tmp_path))
    return value


def terminal(handler):
    lines = handler.wfile.getvalue().decode().splitlines()
    results = [line for line in lines if line.startswith("[DEACTIVATION_RESULT] ")]
    assert len(results) == 1
    return json.loads(results[0].split(" ", 1)[1])


def envelope(action, success=True, public=None, private=None):
    return {
        "packet_kind": "anisguard_deactivation_review",
        "schema_version": 1,
        "success": success,
        "action": action,
        "public": public or {"success": success},
        "private_plan": private,
    }


def issue(handler, tmp_path):
    private = {
        "preview_id": "b" * 64,
        "private_prior_state": "Owner cron and private ACL",
    }
    helper = Mock(
        return_value=(
            {"success": True, "preview_id": private["preview_id"], "preview": True},
            private,
            0,
        )
    )
    handler._deactivation_review = helper
    handler.handle_api_remove({"dir": str(tmp_path), "preview": True})
    result = terminal(handler)
    assert "Owner cron" not in handler.wfile.getvalue().decode()
    assert "private_prior_state" not in handler.wfile.getvalue().decode()
    assert len(result["review_token"]) == 48
    handler.wfile = io.BytesIO()
    return result, private, helper


@pytest.mark.parametrize("preview_id", [None, "", "stale", ["a" * 64]])
def test_requires_exact_preview_before_process(
    handler, monkeypatch, tmp_path, preview_id
):
    launch = Mock(side_effect=AssertionError("Refuse before any helper invocation"))
    monkeypatch.setattr(srv.subprocess, "run", launch)
    handler.handle_api_remove({"dir": str(tmp_path), "previewId": preview_id})
    assert handler.send_json.call_args.args[1] == 400
    launch.assert_not_called()


def test_apply_passes_original_private_review_to_preflight_and_apply(handler, tmp_path):
    review, original, helper = issue(handler, tmp_path)
    helper.side_effect = [
        ({"success": True}, None, 0),
        ({"success": True, "files_applied": True, "scheduler_applied": False}, None, 0),
    ]
    helper.reset_mock()
    handler.handle_api_remove(
        {
            "dir": str(tmp_path),
            "previewId": review["preview_id"],
            "review_token": review["review_token"],
        }
    )
    assert terminal(handler)["success"]
    assert [call.args[0]["action"] for call in helper.call_args_list] == [
        "preflight",
        "apply",
    ]
    assert all(call.args[0]["plan"] == original for call in helper.call_args_list)
    assert all(
        call.args[0]["expected_id"] == review["preview_id"]
        for call in helper.call_args_list
    )
    assert not handler.server.scheduler_reviews
    handler._sync_auto_shield.assert_not_called()


@pytest.mark.parametrize(
    "drift", ["missing", "expiry", "scope", "audit", "action", "used"]
)
def test_invalid_review_refuses_before_helper(handler, tmp_path, drift):
    review, _, helper = issue(handler, tmp_path)
    params = {
        "dir": str(tmp_path),
        "previewId": review["preview_id"],
        "review_token": review["review_token"],
    }
    if drift == "missing":
        params.pop("review_token")
    elif drift == "expiry":
        handler.server.scheduler_reviews[review["review_token"]]["expires"] = 0
    elif drift == "scope":
        other = tmp_path / "other"
        other.mkdir()
        params["dir"] = str(other)
    elif drift == "audit":
        params["sweepStrays"] = True
    elif drift == "action":
        params.update(action="reverse-apply", receipt_dir="different")
    else:
        handler.server.scheduler_reviews.clear()
    helper.reset_mock()
    handler.handle_api_remove(params)
    assert handler.send_json.call_args.args[1] == 409
    helper.assert_not_called()


def test_preflight_failure_refuses_apply(handler, tmp_path):
    review, _, helper = issue(handler, tmp_path)
    helper.reset_mock()
    helper.return_value = ({"success": False, "reason": "File hash drift"}, None, 1)
    handler.handle_api_remove(
        {
            "dir": str(tmp_path),
            "previewId": review["preview_id"],
            "review_token": review["review_token"],
        }
    )
    assert handler.send_json.call_args.args[1] == 409
    assert helper.call_count == 1 and helper.call_args.args[0]["action"] == "preflight"
    assert not handler.server.scheduler_reviews


def test_partial_failure_retains_public_recovery_evidence(handler, tmp_path):
    review, _, helper = issue(handler, tmp_path)
    helper.side_effect = [
        ({"success": True}, None, 0),
        (
            {
                "success": False,
                "receipt_dir": str(tmp_path / "receipt"),
                "scheduler_failure": {"state": "failed", "recovery_required": True},
            },
            None,
            1,
        ),
    ]
    handler.handle_api_remove(
        {
            "dir": str(tmp_path),
            "previewId": review["preview_id"],
            "review_token": review["review_token"],
        }
    )
    result = terminal(handler)
    assert not result["success"] and result["script_exit_code"] == 1
    assert result["scheduler_failure"]["recovery_required"]
    assert result["receipt_dir"]


@pytest.mark.parametrize(
    "platform, flag", [("linux", "--review-stdin"), ("win32", "-ReviewJsonStdin")]
)
def test_ipc_uses_fixed_argv_and_one_closed_packet(
    handler, monkeypatch, tmp_path, platform, flag
):
    packet = envelope("preview", private={"bounded": "private"})
    launch = Mock(
        return_value=SimpleNamespace(
            stdout=json.dumps(packet).encode(), stderr=b"", returncode=0
        )
    )
    monkeypatch.setattr(srv.subprocess, "run", launch)
    monkeypatch.setattr(srv.sys, "platform", platform)
    monkeypatch.setattr(srv, "find_script_path", lambda name: "/isolated/" + name)
    request = {
        "action": "preview",
        "target": str(tmp_path / "literal $(text)"),
        "user_root": str(tmp_path),
    }
    result, private, code = handler._deactivation_review(request)
    command = launch.call_args.args[0]
    assert command[-1] == flag and request["target"] not in command
    assert json.loads(launch.call_args.kwargs["input"]) == request
    assert result["success"] and private == packet["private_plan"] and code == 0


@pytest.mark.parametrize(
    "case",
    [
        "extra",
        "duplicate",
        "wrong_action",
        "wrong_type",
        "nonobject",
        "trailing",
        "oversize",
        "private_apply",
    ],
)
def test_ipc_refuses_unverified_output(handler, monkeypatch, tmp_path, case):
    action = "apply" if case == "private_apply" else "preview"
    packet = envelope(action)
    if case == "extra":
        packet["unexpected"] = "ignored?"
    elif case == "wrong_action":
        packet["action"] = "different"
    elif case == "wrong_type":
        packet["schema_version"] = True
    elif case == "private_apply":
        packet["private_plan"] = {"secret": "must not leak"}
    raw = json.dumps(packet).encode()
    if case == "duplicate":
        raw = raw[:-1] + b', "success":true}'
    elif case == "nonobject":
        raw = b"[]"
    elif case == "trailing":
        raw += b"\ntrailing logs"
    elif case == "oversize":
        raw = b" " * (512 * 1024 + 1)
    monkeypatch.setattr(
        srv.subprocess,
        "run",
        Mock(return_value=SimpleNamespace(stdout=raw, stderr=b"", returncode=0)),
    )
    with pytest.raises(ValueError):
        handler._deactivation_review(
            {"action": action, "target": str(tmp_path), "user_root": str(tmp_path)}
        )


def test_nonzero_exit_cannot_become_success(handler, monkeypatch, tmp_path):
    packet = envelope(
        "apply", public={"success": True, "receipt_dir": "receipt-for-inspection"}
    )
    monkeypatch.setattr(
        srv.subprocess,
        "run",
        Mock(
            return_value=SimpleNamespace(
                stdout=json.dumps(packet).encode(), stderr=b"", returncode=1
            )
        ),
    )
    result, private, code = handler._deactivation_review({"action": "apply"})
    assert not result["success"] and result["receipt_dir"] == "receipt-for-inspection"
    assert code == 1 and private is None


def test_false_only_refused_packet_preserves_recovery_evidence(handler, monkeypatch):
    packet = envelope(
        "refused",
        success=False,
        public={
            "success": False,
            "receipt_dir": "public-recovery",
            "reason": "partial apply refused",
        },
    )
    monkeypatch.setattr(
        srv.subprocess,
        "run",
        Mock(
            return_value=SimpleNamespace(
                stdout=json.dumps(packet).encode(), stderr=b"", returncode=1
            )
        ),
    )
    public, private, code = handler._deactivation_review({"action": "apply"})
    assert public["receipt_dir"] == "public-recovery" and public["success"] is False
    assert private is None and code == 1
    packet["success"] = packet["public"]["success"] = True
    srv.subprocess.run.return_value.stdout = json.dumps(packet).encode()
    with pytest.raises(ValueError):
        handler._deactivation_review({"action": "apply"})
