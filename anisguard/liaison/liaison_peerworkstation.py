"""Supplied-evidence peer adapter. Real peer transport remains unqualified/disabled.

The station can use this versioned contract with an injected inert peer transport.
Local reservation precedes accept/run. Recovery NEVER accepts or runs another job.
"""

from __future__ import annotations

import copy
import hashlib
import json
import os
import re
import stat
import time
from contextlib import contextmanager, nullcontext

import liaison
from anisguard.liaison import liaison_antigravity as evidence
from anisguard.liaison import liaison_host as host
from anisguard.liaison import liaison_peer_launch as launch
from anisguard.platform import deployment_transaction

OWNER = "anisguard-liaison-peerworkstation-v1"
START_ACK = "START ISOLATED PEER WORKSTATION PEER"
JOURNAL_RELATIVE = ".agents/working/liaison-peerworkstation-v1.json"
STATES = {
    "sent-uncertain",
    "cancel-requested",
    "reconciliation-required",
    "completed",
    "cancelled",
}
REQUEST_FIELDS = evidence.REQUEST_FIELDS
MAX_BYTES = 1024 * 1024


class TransportError(liaison.LiaisonError):
    pass


def _connect(envelope, *, recovery=False):
    """No implicit launcher, settings path, credential read or provider call."""
    if "launch_binding" not in envelope["executable"]:
        raise TransportError("Peer Workstation peer launch binding is unavailable")
    return launch.connect(envelope, recovery=recovery)


def _request(repo, value):
    value = copy.deepcopy(
        liaison._keys(value, REQUEST_FIELDS, "Peer Workstation request")
    )
    if value["repo_scope"] != str(repo) or value["owner_start_ack"] != START_ACK:
        raise TransportError(
            "Exact repository and Peer Workstation start acknowledgement required"
        )
    for key in ("session_id", "task_id", "request_id", "lead"):
        liaison._id(value[key], key)
    if "." in value["request_id"]:
        raise TransportError("Peer job identifier cannot contain dots")
    host._validate_allowed_paths(value["allowed_paths"])
    if (
        value["model"] not in {"deepseek-flash", "deepseek-v4-pro"}
        or value["effort"] != "none"
    ):
        raise TransportError(
            "Explicit supported model and no configurable effort required"
        )
    liaison._int(value["timeout_seconds"], 5, 120, "timeout_seconds")
    liaison._int(value["output_max_bytes"], 256, 8192, "output_max_bytes")
    return value


def _preview(envelope):
    digest = host._hash(envelope)
    return {
        "preview_id": "peerworkstation-" + digest[:32],
        "repo_scope": envelope["repo_scope"],
        "request_id": envelope["request_id"],
        "envelope_hash": digest,
        "task_binding_hash": evidence._task_identity(envelope),
        "provider_network": True,
        "tool_execution": "denied",
        "automatic_retry": False,
        "board_result_accepted": False,
        "real_transport_qualified": False,
    }


def _packet(repo, request, *, locked=False, now=None, launch_binding=None):
    request = _request(repo, request)
    binding, frame, task = evidence._task_packet(
        repo, request, now, stable_board=not locked, client="peerworkstation"
    )
    if "coordinator_binding" not in binding:
        raise TransportError(
            "Peer Workstation requires an explicit coordinator contract"
        )
    # Protocol identity, not a discovered executable or authenticated model.
    envelope = {
        **request,
        **binding,
        "executable": {
            "protocol": "peer-workstation-peer-v1",
            "real_transport_qualified": False,
        },
    }
    if launch_binding is not None:
        envelope["executable"]["launch_binding"] = launch.validate(launch_binding)
    return (
        {"generated_by": OWNER, "envelope": envelope, "preview": _preview(envelope)},
        frame,
        task,
    )


def prepare(repo_scope, request, *, launch_binding=None):
    repo = liaison._repo(repo_scope)
    packet = _packet(repo, request, launch_binding=launch_binding)[0]
    _unused(_load(repo), packet["envelope"])
    return packet


def _prepared(repo, value):
    packet = copy.deepcopy(
        liaison._keys(
            value, {"generated_by", "envelope", "preview"}, "Peer Workstation packet"
        )
    )
    if packet["generated_by"] != OWNER or len(liaison._json(packet)) > 32768:
        raise TransportError("Unknown or oversized Peer Workstation packet")
    env = liaison._keys(
        packet["envelope"],
        REQUEST_FIELDS
        | {
            "coordinator_binding",
            "initiator",
            "task_fingerprint",
            "claim_fingerprint",
            "artifacts",
            "input_sha256",
            "executable",
        },
        "Peer Workstation envelope",
    )
    _request(repo, {key: env[key] for key in REQUEST_FIELDS})
    executable = dict(env["executable"])
    if "launch_binding" in executable:
        launch.validate(executable.pop("launch_binding"), verify_files=False)
    if executable != {
        "protocol": "peer-workstation-peer-v1",
        "real_transport_qualified": False,
    } or packet["preview"] != _preview(env):
        raise TransportError("Peer Workstation preview or protocol binding differs")
    return packet


def _preview_start_bound(repo, envelope, now):
    packet, _, task = _packet(
        repo,
        {key: envelope[key] for key in REQUEST_FIELDS},
        now=now,
        launch_binding=envelope["executable"].get("launch_binding"),
    )
    _unused(_load(repo), envelope)
    if packet["envelope"] != envelope:
        raise TransportError("Prepared Peer Workstation binding drifted")
    return packet["preview"], task


@contextmanager
def _lock(repo):
    path = liaison._safe(repo, repo / (JOURNAL_RELATIVE + ".lock"))
    path.parent.mkdir(parents=True, exist_ok=True)
    marker = (OWNER + "\n").encode()
    try:
        host._new_file(repo, path, marker)
    except FileExistsError:
        pass
    fd = os.open(path, os.O_RDWR | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        info = os.fstat(fd)
        if (
            not stat.S_ISREG(info.st_mode)
            or info.st_uid != os.geteuid()
            or info.st_nlink != 1
            or os.read(fd, 128) != marker
        ):
            raise TransportError("Unknown peer adapter lock preserved")
        host._acquire_lock(fd, 2)
        live = path.stat(follow_symlinks=False)
        if (info.st_dev, info.st_ino) != (live.st_dev, live.st_ino):
            raise TransportError("Peer adapter lock drifted")
        yield
    finally:
        os.close(fd)


def _validate_peer_record(repo, key, row):
    liaison._keys(
        row,
        {
            "request_id",
            "state",
            "dispatch_reserved",
            "envelope",
            "envelope_hash",
            "task_binding_hash",
            "peer_request_hash",
            "cancel_requested",
            "result",
            "model_metadata",
            "owned_process_pid",
            "failure",
        },
        "peer record",
    )
    env = row["envelope"]
    _prepared(repo, {"generated_by": OWNER, "envelope": env, "preview": _preview(env)})
    if row["envelope_hash"] != host._hash(env) or row[
        "task_binding_hash"
    ] != evidence._task_identity(env):
        raise TransportError("Peer record binding drifted")
    if (
        key != row["request_id"]
        or key != env["request_id"]
        or row["state"] not in STATES
        or row["owned_process_pid"] is not None
        or row["failure"] is not None
        or row["dispatch_reserved"] is not True
        or type(row["cancel_requested"]) is not bool
        or not isinstance(row["peer_request_hash"], str)
        or not liaison.HASH.fullmatch(row["peer_request_hash"])
    ):
        raise TransportError("Invalid peer record preserved")
    if (row["result"] is not None) != (row["state"] == "completed"):
        raise TransportError("Invalid peer result state")
    metadata = liaison._keys(
        row["model_metadata"],
        {"requested_model", "observed_model"},
        "peer model metadata",
    )
    if metadata["requested_model"] != env["model"]:
        raise TransportError("Peer model selection drifted")
    if metadata["observed_model"] is not None:
        host._token(metadata["observed_model"], "observed model", 128)
    if row["result"] is not None:
        host._validate_result(row["result"], env["output_max_bytes"])


def _load(repo):
    path = liaison._safe(repo, repo / JOURNAL_RELATIVE)
    if not path.exists():
        return {}
    info = path.stat(follow_symlinks=False)
    if (
        not stat.S_ISREG(info.st_mode)
        or info.st_uid != os.geteuid()
        or info.st_nlink != 1
        or info.st_mode & 0o022
    ):
        raise TransportError("Unsafe peer journal preserved")
    data = liaison._parse_json(liaison._read(path, MAX_BYTES))
    liaison._keys(data, {"generated_by", "repo_scope", "records"}, "peer journal")
    if (
        data["generated_by"] != OWNER
        or data["repo_scope"] != str(repo)
        or not isinstance(data["records"], dict)
        or len(data["records"]) > 32
    ):
        raise TransportError("Unknown peer journal preserved")
    for key, row in data["records"].items():
        _validate_peer_record(repo, key, row)
    return data["records"]


def _store(repo, records):
    path = liaison._safe(repo, repo / JOURNAL_RELATIVE)
    raw = liaison._json(
        {"generated_by": OWNER, "repo_scope": str(repo), "records": records}
    )
    if len(raw) > MAX_BYTES:
        raise TransportError("Peer journal full")
    deployment_transaction.atomic(path, raw)
    host._sync_directory(path.parent)


def _unused(records, env):
    if (
        len(records) >= 32
        or env["request_id"] in records
        or any(
            evidence._task_identity(row["envelope"]) == evidence._task_identity(env)
            for row in records.values()
        )
    ):
        raise TransportError("Peer request or task reserved; inspect only")


def _peer_request(env, frame):
    c = env["coordinator_binding"]
    return {
        "version": 1,
        "jobId": env["request_id"],
        "taskId": env["task_id"],
        "repository": env["repo_scope"],
        "input": liaison._parse_json(frame)["message"]["content"],
        "sourceHash": env["input_sha256"],
        "provider": "deepseek",
        "requestedModel": env["model"],
        "coordinator": {key: c[key] for key in ("actor", "client", "generation")},
        "timeoutMs": env["timeout_seconds"] * 1000,
        "maxOutputBytes": env["output_max_bytes"],
    }


def _exchange(peer, operation, request_id, request=None):
    message = {"version": 1, "operation": operation}
    message.update(
        {"request": request} if request is not None else {"jobId": request_id}
    )
    response = peer.request(message)
    if (
        not isinstance(response, dict)
        or response.get("version") != 1
        or response.get("ok") is not True
    ):
        raise TransportError("Peer reply unavailable")
    if len(liaison._json(response)) > 256 * 1024 + 1024:
        raise TransportError("Peer reply oversized")
    return response.get("record")


def _observe_terminal_peer(row, state, record):
    if row["state"] == "completed":
        if (
            state != "completed"
            or not isinstance(record.get("result"), dict)
            or record["result"].get("text") != row["result"]["answer"]
            or record["result"].get("observedModel")
            != row["model_metadata"]["observed_model"]
        ):
            raise TransportError("Peer terminal result drifted")
        return True
    if row["state"] == "cancelled":
        if state != "cancelled-before-send":
            raise TransportError("Peer cancellation drifted")
        return True
    return False


def _observe(repo, request_id, record):
    with _lock(repo):
        records = _load(repo)
        row = records[request_id]
        if (
            not isinstance(record, dict)
            or record.get("version") != 1
            or host._hash(record.get("request")) != row["peer_request_hash"]
        ):
            raise TransportError("Peer job identity differs or is unavailable")
        state = record.get("state")
        if _observe_terminal_peer(row, state, record):
            return inspect(repo, request_id)
        if state == "completed":
            value = liaison._keys(
                record.get("result"),
                {"text", "observedModel"}
                | ({"usage"} if "usage" in record.get("result", {}) else set()),
                "peer result",
            )
            if (
                not isinstance(value["text"], str)
                or len(value["text"].encode()) > row["envelope"]["output_max_bytes"]
            ):
                raise TransportError("Invalid peer answer")
            observed = value["observedModel"]
            if observed is not None:
                host._token(observed, "observed model", 128)
            row["result"] = evidence._result(
                repo, row["envelope"], value["text"], client="peerworkstation"
            )
            row["state"] = "completed"
            row["model_metadata"]["observed_model"] = observed
        elif state == "cancelled-before-send":
            row["state"] = "cancelled"
        elif state == "reconciliation-required":
            row["state"] = "reconciliation-required"
        elif state not in {"accepted", "send-reserved"}:
            raise TransportError("Unknown peer state")
        _store(repo, records)
    return inspect(repo, request_id)


def _uncertain(repo, request_id):
    with _lock(repo):
        records = _load(repo)
        row = records[request_id]
        if row["state"] not in {"completed", "cancelled"}:
            row["state"] = "reconciliation-required"
            _store(repo, records)
    return inspect(repo, request_id)


def start(repo_scope, prepared, acknowledge_preview_id, *, _dispatch_guard=None):
    repo = liaison._repo(repo_scope)
    packet = _prepared(repo, prepared)
    env = packet["envelope"]
    if acknowledge_preview_id != packet["preview"]["preview_id"]:
        raise TransportError("Exact peer preview acknowledgement required")
    request = {key: env[key] for key in REQUEST_FIELDS}
    with (
        _dispatch_guard() if _dispatch_guard else nullcontext(),
        evidence._coordinator_admission(repo, env["request_id"]),
        _lock(repo),
    ):
        records = _load(repo)
        _unused(records, env)
        expected, frame, _ = _packet(
            repo,
            request,
            locked=True,
            launch_binding=env["executable"].get("launch_binding"),
        )
        if expected != packet:
            raise TransportError("Prepared Peer Workstation binding drifted")
        peer_request = _peer_request(env, frame)
        records[env["request_id"]] = {
            "request_id": env["request_id"],
            "state": "sent-uncertain",
            "dispatch_reserved": True,
            "envelope": env,
            "envelope_hash": host._hash(env),
            "task_binding_hash": evidence._task_identity(env),
            "peer_request_hash": host._hash(peer_request),
            "cancel_requested": False,
            "result": None,
            "owned_process_pid": None,
            "failure": None,
            "model_metadata": {"requested_model": env["model"], "observed_model": None},
        }
        _store(repo, records)
    try:
        # Transfers preserve admitted work; relevant task/source drift does not.
        binding, _, _ = evidence._task_packet(
            repo, request, admitted=True, client="peerworkstation"
        )
        if any(env[k] != v for k, v in binding.items() if k != "coordinator_binding"):
            raise TransportError("Peer source binding drifted before send")
        with _connect(env) as peer:
            _observe(
                repo,
                env["request_id"],
                _exchange(peer, "accept", env["request_id"], peer_request),
            )
            if _load(repo)[env["request_id"]]["cancel_requested"]:
                return _observe(
                    repo,
                    env["request_id"],
                    _exchange(peer, "cancel", env["request_id"]),
                )
            _observe(repo, env["request_id"], _exchange(peer, "run", env["request_id"]))
            deadline = time.monotonic() + env["timeout_seconds"] + 1
            while time.monotonic() < deadline:
                row = _load(repo)[env["request_id"]]
                if row["state"] in {
                    "completed",
                    "cancelled",
                    "reconciliation-required",
                }:
                    return inspect(repo, env["request_id"])
                operation = "cancel" if row["cancel_requested"] else "get"
                _observe(
                    repo,
                    env["request_id"],
                    _exchange(peer, operation, env["request_id"]),
                )
                time.sleep(0.02)
    except (liaison.LiaisonError, OSError, ValueError):
        pass
    return _uncertain(repo, env["request_id"])


def inspect(repo_scope, request_id=None):
    repo = liaison._repo(repo_scope)
    records = _load(repo)
    if request_id is not None:
        liaison._id(request_id, "request ID")
        records = {key: value for key, value in records.items() if key == request_id}
    return {
        "repo_scope": str(repo),
        "records": list(records.values()),
        "automatic_retry": False,
    }


def reconcile(repo_scope, request_id):
    repo = liaison._repo(repo_scope)
    row = _load(repo).get(request_id)
    if row is None:
        raise TransportError("Peer reservation unavailable")
    try:
        with _connect(row["envelope"], recovery=True) as peer:
            return _observe(repo, request_id, _exchange(peer, "get", request_id))
    except (liaison.LiaisonError, OSError, ValueError):
        return _uncertain(repo, request_id)


def cancel(repo_scope, request_id):
    repo = liaison._repo(repo_scope)
    with _lock(repo):
        records = _load(repo)
        row = records.get(request_id)
        if row is None:
            raise TransportError("Peer reservation unavailable")
        if row["state"] in {"completed", "cancelled"}:
            return inspect(repo, request_id)
        row.update(cancel_requested=True, state="cancel-requested")
        _store(repo, records)
    try:
        with _connect(row["envelope"], recovery=True) as peer:
            return _observe(repo, request_id, _exchange(peer, "cancel", request_id))
    except (liaison.LiaisonError, OSError, ValueError):
        return _uncertain(repo, request_id)


def result_for_review(repo_scope, request_id):
    repo = liaison._repo(repo_scope)
    row = _load(repo).get(request_id)
    if row is None or row["state"] != "completed":
        raise TransportError("Peer result unavailable")
    result = evidence._result(
        repo, row["envelope"], row["result"]["answer"] or "", client="peerworkstation"
    )
    if not result["board_reporting_eligible"]:
        raise TransportError("Peer result binding drifted before caller review")
    return {"repo_scope": str(repo), "request_id": request_id, "result": result}


IDENTITY_CARD_CONTRACT = "anisguard-liaison-identity-v1"
ALLOWED_IDENTITY_AVENUES = frozenset(
    {
        "deepseek_official",
        "runpod_pod",
        "runpod_serverless",
        "local_gateway",
        "local_runtime",
        "mcp_bridge",
        "phone_companion",
        "cli_liaison",
    }
)
_IDENTITY_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:-]{1,79}$")
_SHA256_HEX_RE = re.compile(r"^[a-f0-9]{64}$")
_FORBIDDEN_SECRET_KEYS = frozenset(
    {
        "apikey",
        "api_key",
        "token",
        "secret",
        "password",
        "authorization",
        "privatekey",
        "private_key",
    }
)


def _find_forbidden_secret_key(value):
    if isinstance(value, list):
        for item in value:
            hit = _find_forbidden_secret_key(item)
            if hit:
                return hit
        return None
    if isinstance(value, dict):
        for key, nested in value.items():
            if str(key).lower() in _FORBIDDEN_SECRET_KEYS:
                return str(key)
            hit = _find_forbidden_secret_key(nested)
            if hit:
                return hit
    return None


def canonical_identity_json(card):
    """Canonical compact sorted-key JSON matching Peer Workstation TypeScript byte-for-byte."""
    unsigned = {
        k: v for k, v in card.items() if k != "canonicalSha256" and v is not None
    }
    return json.dumps(
        unsigned, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    )


def _validate_identity_transformer_state(card: dict, avenues: list) -> None:
    ts = card.get("transformerState")
    if (
        not isinstance(ts, dict)
        or ts.get("schemaVersion") != 1
        or not isinstance(ts.get("modelId"), str)
        or not ts["modelId"].strip()
        or ts.get("thinking") not in {"enabled", "disabled"}
    ):
        raise TransportError("Invalid transformerState on Liaison identity card")
    if (
        "deepseek_official" in avenues
        and ts.get("thinking") == "enabled"
        and ("temperature" in ts or "topP" in ts)
    ):
        raise TransportError(
            "Conflicting DeepSeek thinking state: strip temperature/topP when thinking is enabled"
        )


def _validate_identity_card_header(card: dict) -> list:
    card_id = card.get("id")
    if not isinstance(card_id, str) or not _IDENTITY_ID_RE.fullmatch(card_id):
        raise TransportError("Invalid Liaison identity id")
    role = card.get("role")
    if not isinstance(role, str) or not role.strip() or len(role) > 80:
        raise TransportError("Invalid Liaison identity role")
    if card.get("ownerProfile") not in {"private-owner", "public-family"}:
        raise TransportError("Invalid ownerProfile on Liaison identity card")
    avenues = card.get("allowedAvenues")
    if (
        not isinstance(avenues, list)
        or not avenues
        or any(
            not isinstance(item, str) or item not in ALLOWED_IDENTITY_AVENUES
            for item in avenues
        )
    ):
        raise TransportError("Invalid allowedAvenues on Liaison identity card")
    if card.get("domainPin") not in {"auto", "coding", "finance", "general"}:
        raise TransportError("Invalid domainPin on Liaison identity card")
    return avenues


def _validate_identity_card_fields(card):
    if not isinstance(card, dict):
        raise TransportError("Liaison identity card must be a JSON object")
    secret_key = _find_forbidden_secret_key(card)
    if secret_key:
        raise TransportError(
            f"Liaison identity card must never contain secret field {secret_key!r}"
        )
    if (
        card.get("schemaVersion") != 1
        or card.get("cardContract") != IDENTITY_CARD_CONTRACT
    ):
        raise TransportError("Unsupported Liaison identity card contract")
    avenues = _validate_identity_card_header(card)
    policy = card.get("approvalPolicy")
    if (
        not isinstance(policy, dict)
        or policy.get("requireOwnerApprovalForPaidCloud") is not True
        or type(policy.get("allowWorkspaceWrite")) is not bool
        or type(policy.get("allowCommand")) is not bool
        or type(policy.get("allowExternalWrite")) is not bool
    ):
        raise TransportError("Invalid approvalPolicy on Liaison identity card")
    _validate_identity_transformer_state(card, avenues)
    issued_at = card.get("issuedAt")
    if not isinstance(issued_at, str) or not issued_at.strip():
        raise TransportError("Missing issuedAt timestamp on Liaison identity card")


def build_liaison_identity_card(
    *,
    card_id,
    role,
    owner_profile,
    allowed_avenues,
    domain_pin,
    approval_policy,
    transformer_state,
    issued_at,
):
    """Build and sign a cross-repo LiaisonIdentityCard matching Peer Workstation's schema."""
    unsigned = {
        "schemaVersion": 1,
        "cardContract": IDENTITY_CARD_CONTRACT,
        "id": card_id,
        "role": role,
        "ownerProfile": owner_profile,
        "allowedAvenues": list(allowed_avenues),
        "domainPin": domain_pin,
        "approvalPolicy": copy.deepcopy(approval_policy),
        "transformerState": copy.deepcopy(transformer_state),
        "issuedAt": issued_at,
    }
    _validate_identity_card_fields(unsigned)
    digest = hashlib.sha256(
        canonical_identity_json(unsigned).encode("utf-8")
    ).hexdigest()
    return {**unsigned, "canonicalSha256": digest}


def verify_liaison_identity_card(card):
    """Validate structure, reject secret leakage, and verify canonicalSha256 digest."""
    _validate_identity_card_fields(card)
    supplied = card.get("canonicalSha256")
    if not isinstance(supplied, str) or not _SHA256_HEX_RE.fullmatch(supplied):
        raise TransportError("Missing or malformed canonicalSha256 digest")
    expected = hashlib.sha256(canonical_identity_json(card).encode("utf-8")).hexdigest()
    if supplied != expected:
        raise TransportError(
            "Liaison identity card digest mismatch (card drifted or tampered)"
        )
    return copy.deepcopy(card)
