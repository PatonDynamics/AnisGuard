"""Exercise the station through the authenticated application routes."""

import json
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

import pytest

import liaison
import server
from anisguard.liaison import liaison_host as host
from anisguard.liaison import liaison_station as station
from tests.test_liaison_host import _wait_until, update
from tests.test_liaison_host import agenda as host_agenda
from tests.test_liaison_station import _objective, _serve, _stop_process
from tests.test_server import live_server as http_live_server

pytestmark = pytest.mark.skipif(sys.platform != "linux", reason="Linux Liaison station")
agenda = host_agenda
live_server = http_live_server


@pytest.fixture
def station_http(live_server):
    url = live_server + "/api/liaison-station"

    def call(body=None, *, token=True, query="", hostname=None):
        headers = {"Content-Type": "application/json"}
        if token:
            headers["X-AnisGuard-Token"] = server.API_TOKEN
        if hostname:
            headers["Host"] = hostname
        data = None if body is None else json.dumps(body).encode()
        request = urllib.request.Request(url + query, data=data, headers=headers)
        try:
            with urllib.request.urlopen(request, timeout=5) as response:
                return response.status, json.load(response)
        except urllib.error.HTTPError as error:
            with error:
                return error.code, json.load(error)

    return call


def test_station_http_preview_authorization_and_controls(
    live_server, station_http, agenda
):
    repo, envelope, _ = agenda
    objective = _objective(repo, envelope)
    call = station_http
    scope = {"repo_scope": str(repo)}
    query = "?" + urllib.parse.urlencode({"dir": str(repo)})
    assert call(token=False, query=query)[0] == 403
    assert call(query=query, hostname="external.example")[0] == 403
    assert (
        call(
            {"operation": "preview", "objective": objective, **scope},
            hostname="external.example",
        )[0]
        == 403
    )
    page = urllib.request.Request(
        live_server + "/", headers={"Host": "external.example"}
    )
    with pytest.raises(urllib.error.HTTPError) as rejected:
        urllib.request.urlopen(page, timeout=5)
    with rejected.value as response:
        assert response.code == 403
        assert server.API_TOKEN.encode() not in response.read()
    assert call(query=query + "&dir=/foreign")[0] == 400
    assert call(query=query)[1]["station"]["objectives"] == []
    assert (
        call({"operation": "preview", "objective": objective, **scope}, token=False)[0]
        == 403
    )
    refused = call(
        {
            "operation": "preview",
            "objective": {**objective, "repo_scope": "/foreign"},
            **scope,
        }
    )
    assert refused[0] == 400
    status, response = call({"operation": "preview", "objective": objective, **scope})
    assert status == 200
    assert not (repo / station.STATE_RELATIVE).exists()
    arm = {"operation": "arm", "objective": objective, **scope}
    assert call({**arm, "acknowledge_preview_id": "wrong"})[0] == 400
    assert not (repo / station.STATE_RELATIVE).exists()
    status, response = call(
        {**arm, "acknowledge_preview_id": response["station"]["preview_id"]}
    )
    assert status == 200
    assert response["station"]["objectives"][0]["state"] == "armed"
    renew = {
        "operation": "renew",
        "objective_id": "proof",
        "lease_seconds": 900,
        **scope,
    }
    assert call(renew, token=False)[0] == 403
    assert call(renew, hostname="external.example")[0] == 403
    assert call({**renew, "repo_scope": "/foreign"})[0] == 400
    assert call({**renew, "lease_seconds": True})[0] == 400
    status, renewed = call(renew)
    assert status == 200
    row = renewed["station"]["objectives"][0]
    assert liaison._time(row["approved_expires_at"]) == liaison._time(
        objective["expires_at"]
    )
    assert liaison._time(row["expires_at"]) > liaison._time(row["approved_expires_at"])
    result_request = {
        "operation": "result",
        "objective_id": "proof",
        "request_id": envelope["request_id"],
        **scope,
    }
    assert call(result_request, token=False)[0] == 403
    assert call(result_request)[0] == 400
    assert call({**result_request, "request_id": []})[0] == 400
    for operation, hash_field, decision in (
        ("approve", "request_sha256", "decline"),
        ("review", "result_sha256", "needs_work"),
    ):
        action = {**result_request, "operation": operation, "decision": decision}
        assert (
            call(action)[0] == 400
        )  # A decision must bind an exact request or result.
        action[hash_field] = "a" * 64
        assert call(action, token=False)[0] == 403
        assert call(action, hostname="external.example")[0] == 403
        assert call({**action, "request_id": []})[0] == 400
        assert call({**action, "decision": "acceptForSession"})[0] == 400
        assert call(action)[0] == 400  # An armed objective has no live decision.
    pause = {
        "operation": "control",
        "objective_id": "proof",
        "action": "pause",
        **scope,
    }
    assert call(pause, token=False)[0] == 403
    assert call(pause)[0] == 200
    status, response = call(query=query)
    assert status == 200
    state = response["station"]
    assert state["repo_scope"] == str(repo)
    assert not state["worker_active"]
    assert state["objectives"][0]["state"] == "paused"
    assert state["events"][-1]["event"] == "pause"


@pytest.mark.parametrize(
    ("kind", "decision", "review_decision", "final_state"),
    [
        ("command", "accept", "accept", "completed"),
        ("file", "decline", "needs_work", "needs-work"),
    ],
)
def test_station_http_decisions_reach_original_worker(
    station_http, agenda, kind, decision, review_decision, final_state
):
    repo, envelope, _ = agenda
    objective = {
        **_objective(repo, envelope, behavior=f"{kind}-approval"),
        "review_between_steps": True,
    }
    scope = {"repo_scope": str(repo)}
    identity = {
        "objective_id": objective["objective_id"],
        "request_id": envelope["request_id"],
    }
    query = "?" + urllib.parse.urlencode({"dir": str(repo)})
    status, preview = station_http(
        {"operation": "preview", "objective": objective, **scope}
    )
    assert status == 200
    assert (
        station_http(
            {
                "operation": "arm",
                "objective": objective,
                "acknowledge_preview_id": preview["station"]["preview_id"],
                **scope,
            }
        )[0]
        == 200
    )
    worker = _serve(repo)

    def row():
        status, response = station_http(query=query)
        assert status == 200
        return response["station"]["objectives"][0]

    try:
        assert (
            station_http(
                {
                    "operation": "control",
                    "action": "wake",
                    "objective_id": objective["objective_id"],
                    **scope,
                }
            )[0]
            == 200
        )
        approval = _wait_until(
            lambda: row()["workers"][0].get("approval"), "No HTTP approval details"
        )
        assert approval["request_id"] == identity["request_id"]
        assert approval["details"]["kind"] == kind
        assert approval["allowed_decisions"] == ["accept", "decline"]
        if kind == "file":
            report = approval["validation"]
            assert report["schema"] == "managed_change_validation.v1"
            assert report["overall_status"] == "unknown"
            assert report["candidate_files"][0]["path"] == "proof.txt"
            assert liaison.HASH.fullmatch(report["report_sha256"])
            assert approval["details"]["files"] == [
                {
                    "path": "proof.txt",
                    "kind": {"type": "update", "move_path": None},
                    "diff": (
                        "@@ -1 +1 @@\n-inert source evidence\n+approved inert fixture\n"
                    ),
                }
            ]
        action = {"operation": "approve", "decision": decision, **identity, **scope}
        assert station_http({**action, "request_sha256": "0" * 64})[0] == 400
        assert not (repo / "approval-response.json").exists()
        assert (
            station_http({**action, "request_sha256": approval["request_sha256"]})[0]
            == 200
        )
        _wait_until(
            lambda: row()["state"] == "awaiting-review", "No HTTP result to review"
        )
        assert json.loads((repo / "approval-response.json").read_text()) == {
            "id": "approval-a",
            "result": {"decision": decision},
        }
        if kind == "file":
            assert (repo / "proof.txt").read_text() == "inert source evidence\n"
        status, response = station_http({"operation": "result", **identity, **scope})
        assert status == 200
        result_hash = response["station"]["result_sha256"]
        assert result_hash == row()["workers"][0]["result_sha256"]
        review = {
            "operation": "review",
            "decision": review_decision,
            **identity,
            **scope,
        }
        assert station_http({**review, "result_sha256": "0" * 64})[0] == 400
        assert station_http({**review, "result_sha256": result_hash})[0] == 200
        assert row()["state"] == final_state
    finally:
        _stop_process(worker)


@pytest.mark.parametrize(
    ("asserted", "gate_status", "final_state"),
    [(2, "pass", "completed"), (3, "fail", "needs-work")],
)
def test_http_audit_applies_only_exact_managed_station_result(
    live_server, station_http, agenda, asserted, gate_status, final_state
):
    repo, envelope, _ = agenda
    source, before, after = "candidate.py", "value = 1\n", "value = 2\n"
    test_name = "test_candidate.py"
    (repo / source).write_text(before)
    (repo / test_name).write_text(
        f"from candidate import value\n\ndef test_value():\n    assert value == {asserted}\n"
    )
    task_id = "audit-task"
    update(
        repo,
        "submit_task",
        task_id=task_id,
        title="Managed change",
        brief="Apply the bounded Python candidate",
        success_condition="The Station runs the named integration test",
        declared_files=[source, test_name],
        depends_on=[],
    )
    update(
        repo,
        "claim_task",
        actor="worker",
        client="codex",
        task_id=task_id,
        lease_seconds=600,
        files=[source, test_name],
    )
    binding = host.task_binding(repo, envelope["session_id"], task_id)
    envelope.update(
        task_id=task_id,
        allowed_paths=[source, test_name],
        **{
            key: binding[key]
            for key in (
                "brief_hash",
                "acceptance_hash",
                "task_fingerprint",
                "claim_fingerprint",
            )
        },
    )
    objective = _objective(
        repo, envelope, behavior="file-approval", managed_edit=(source, before, after)
    )
    objective["review_between_steps"] = True
    objective["workers"][0]["circuit_test_paths"] = [test_name]
    preview = station.preview(repo, objective)
    station.arm(repo, objective, preview["preview_id"])
    objective_id = objective["objective_id"]
    request_id = envelope["request_id"]
    station.control(repo, objective_id, "wake")
    worker = _serve(repo)

    def row():
        return station.inspect(repo, objective_id)["objectives"][0]

    def audit(body, *, token=True):
        headers = {"Content-Type": "application/json"}
        if token:
            headers["X-AnisGuard-Token"] = server.API_TOKEN
        request = urllib.request.Request(
            live_server + "/api/liaison/station/audit-objective",
            data=json.dumps(body).encode(),
            headers=headers,
        )
        try:
            with urllib.request.urlopen(request, timeout=40) as response:
                return response.status, json.load(response)
        except urllib.error.HTTPError as error:
            with error:
                return error.code, json.load(error)

    try:
        approval = _wait_until(
            lambda: row()["workers"][0].get("approval"), "No managed file approval"
        )
        station.approve(
            repo, objective_id, request_id, approval["request_sha256"], "accept"
        )
        _wait_until(lambda: row()["state"] == "awaiting-review", "No managed result")
        pending = row()
        body = {
            "repo_scope": str(repo),
            "objective_id": objective_id,
            "objective_sha256": pending["plan_sha256"],
            "request_id": request_id,
            "result_sha256": pending["workers"][0]["result_sha256"],
        }
        assert audit(body, token=False)[0] == 403
        assert audit({**body, "result_sha256": "0" * 64})[0] == 409
        assert not (repo / ".codex/recovery/circuit_breaker_runs").exists()
        with pytest.raises(station.StationError, match="four-gate audit"):
            station.review(
                repo, objective_id, request_id, body["result_sha256"], "accept"
            )
        code, response = audit(body)
        assert code == 200, response
        result = response["audit"]
        assert result["station_decision_applied"] is True
        assert result["new_state"] == final_state
        assert row()["state"] == final_state
        assert [gate["status"] for gate in result["gates"]] == [
            "pass",
            "pass",
            "pass",
            gate_status,
        ]
        if gate_status == "fail":
            assert result["gates"][3]["findings"]
        persisted = row()["workers"][0]["circuit_audit"]
        assert persisted["gates"] == result["gates"]
        assert persisted["report_sha256"] == result["report_sha256"]
        receipt = json.loads(Path(persisted["receipt_path"]).read_bytes())
        assert receipt["report_sha256"] == persisted["report_sha256"]
        assert audit(body)[0] == 409
        dialogue = {
            key: body[key] for key in ("repo_scope", "objective_id", "objective_sha256")
        }
        assert (
            station_http({**dialogue, "operation": "dialogue"}, token=False)[0] == 403
        )
        status, value = station_http({**dialogue, "operation": "dialogue"})
        assert status == 200, value
        assert any(
            message["role"] == "Circuit decision"
            for message in value["station"]["messages"]
        )
        reviewed = row()["workers"][0]
        if gate_status == "pass":
            assert "candidate_recovery_receipts" not in reviewed
            return

        [receipt_id] = reviewed["candidate_recovery_receipts"]
        reversal = {
            **dialogue,
            "request_id": request_id,
            "request_sha256": reviewed["request_sha256"],
            "receipt_id": receipt_id,
        }
        reverse_preview = {**reversal, "operation": "reverse_preview"}
        assert station_http(reverse_preview, token=False)[0] == 403
        assert station_http({**reverse_preview, "request_sha256": "0" * 64})[0] == 400
        code, preview_response = station_http(reverse_preview)
        assert code == 200, preview_response
        candidate = preview_response["station"]
        [target] = candidate["files"]
        assert target["path"] == source
        assert target["current"]["sha256"] == liaison._sha(after.encode())
        assert target["restore_sha256"] == liaison._sha(before.encode())
        candidate_path = repo / source
        assert candidate_path.read_text() == after
        apply = {
            **reversal,
            "operation": "reverse",
            "acknowledge_preview_id": candidate["preview_id"],
        }
        assert station_http({**apply, "acknowledge_preview_id": "0" * 64})[0] == 400
        assert candidate_path.read_text() == after
        candidate_path.write_text("later edit\n")
        assert station_http(apply)[0] == 400
        assert candidate_path.read_text() == "later edit\n"
        candidate_path.write_text(after)
        assert station_http(apply)[0] == 400
        code, fresh = station_http(reverse_preview)
        assert code == 200, fresh
        apply["acknowledge_preview_id"] = fresh["station"]["preview_id"]
        board_before = liaison._state(repo)[1]
        code, response = station_http(apply)
        assert code == 200, response
        assert candidate_path.read_text() == before
        assert response["station"]["preimages_verified"] is True
        journal_bytes = (repo / response["station"]["reversal_receipt"]).read_bytes()
        assert response["station"]["reversal_receipt_sha256"] == liaison._sha(
            journal_bytes
        )
        journal = json.loads(journal_bytes)
        assert journal["status"] == "applied"
        assert journal["files"][source]["restore_sha256"] == liaison._sha(
            before.encode()
        )
        assert journal["files"][source]["before_sha256"] == liaison._sha(after.encode())
        assert liaison._state(repo)[1] == board_before
        assert station_http(apply)[1]["station"]["already_restored"] is True
    finally:
        _stop_process(worker)
