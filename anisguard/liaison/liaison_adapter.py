#!/usr/bin/env python3
"""Reusable, explicit adapter from a claimed liaison task to the local Codex host.

``prepare(repo_scope, request)`` derives binding hashes and the local executable/
MCP snapshot, returning a bounded frozen packet containing the host preview.
The strict request fields are REQUEST_FIELDS; task origin is derived, while lead
and origin labels remain caller attestations. Preparation opens only the host's
configuration preflight: it starts no thread/turn and changes no board or journal.

``start(repo_scope, prepared, acknowledge_preview_id)`` checks that exact packet,
task, source and execution environment, then delegates one host start. A lost or
uncertain dispatch is inspect/reconcile/cancel only. Those operations and review
use the existing host journal, which survives board reversal. The adapter has no
journal, automatic retries, board acceptance or durable memory of its own.

CLI: prepare --repo PATH --request scoped.json [--codex-path PATH]; retain its
JSON stdout in the repository, then start --repo PATH --prepared scoped.json
--acknowledge-preview ID. inspect/reconcile/cancel/review take --request-id.
The executable is selected by --codex-path or PATH at preparation and frozen for
start/recovery. Requested/configured model echoes do not prove provider identity.
"""

from __future__ import annotations

import argparse
import copy
import json
from contextlib import AbstractContextManager
from pathlib import Path
from typing import Any, Callable

if __package__ in (None, ""):
    import sys as _sys
    from pathlib import Path as _Path

    _sys.path.insert(0, str(_Path(__file__).resolve().parents[2]))

import liaison  # noqa: E402
from anisguard.liaison import liaison_host as host  # noqa: E402

OWNER = "anisguard-liaison-adapter-v1"
MAX_REQUEST_BYTES = 16384
MAX_PREPARED_BYTES = 32768
BINDING_FIELDS = (
    "brief_hash",
    "acceptance_hash",
    "task_fingerprint",
    "claim_fingerprint",
)
ENVIRONMENT_FIELDS = (
    "codex_executable",
    "codex_executable_sha256",
    "disabled_mcp_servers",
)
REQUEST_FIELDS = {
    "request_id",
    "repo_scope",
    "session_id",
    "task_id",
    "lead",
    "allowed_paths",
    "owner_start_ack",
    "model",
    "effort",
    "timeout_seconds",
    "output_max_bytes",
}
PREPARED_FIELDS = {
    "generated_by",
    "schema_version",
    "repo_scope",
    "envelope",
    "preview",
}


def _bounded(value: Any, maximum: int, label: str) -> None:
    if len(liaison._json(value)) > maximum:
        raise host.HostError(f"{label} exceeds its byte bound")


def _request(repo: Path, value: Any) -> dict[str, Any]:
    liaison._keys(value, REQUEST_FIELDS, "adapter request")
    _bounded(value, MAX_REQUEST_BYTES, "Adapter request")
    request = copy.deepcopy(value)
    if request["repo_scope"] != str(repo):
        raise host.HostError("Adapter request repository scope differs")
    for field in ("request_id", "session_id", "task_id", "lead"):
        liaison._id(request[field], field)
    if request["owner_start_ack"] != host.START_ACK:
        raise host.HostError("Explicit local Codex start acknowledgement required")
    host._token(request["model"], "model")
    host._token(request["effort"], "effort", 32)
    host._validate_allowed_paths(request["allowed_paths"])
    liaison._int(request["timeout_seconds"], 5, 600, "timeout_seconds")
    liaison._int(request["output_max_bytes"], 256, 8192, "output_max_bytes")
    return request


def prepare(
    repo_scope: str | Path,
    request: dict[str, Any],
    *,
    codex_path: str | None = None,
    _transport_factory: Callable | None = None,
) -> dict[str, Any]:
    """Read-only preparation; private transport injection is for inert tests."""
    repo = liaison._repo(repo_scope)
    values = _request(repo, request)
    binding = host.task_binding(repo, values["session_id"], values["task_id"])
    if binding["claim_client"] != "codex":
        raise host.HostError("A cooperative Codex task claim is required")
    environment = host.execution_environment(
        repo, codex_path=codex_path, _transport_factory=_transport_factory
    )
    envelope = host._envelope(
        repo,
        {
            **values,
            "initiator": binding["initiator"],
            **{key: binding[key] for key in BINDING_FIELDS},
            **(
                {"coordinator_binding": binding["coordinator_binding"]}
                if "coordinator_binding" in binding
                else {}
            ),
            **environment,
        },
    )
    prepared = {
        "generated_by": OWNER,
        "schema_version": 1,
        "repo_scope": str(repo),
        "envelope": envelope,
        "preview": host.preview_start(repo, envelope),
    }
    _bounded(prepared, MAX_PREPARED_BYTES, "Prepared adapter packet")
    return prepared


def _prepared(repo: Path, value: Any) -> dict[str, Any]:
    liaison._keys(value, PREPARED_FIELDS, "prepared adapter packet")
    _bounded(value, MAX_PREPARED_BYTES, "Prepared adapter packet")
    if value["generated_by"] != OWNER or (
        type(value["schema_version"]) is not int or value["schema_version"] != 1
    ):
        raise host.HostError("Unowned or unsupported prepared adapter packet")
    if value["repo_scope"] != str(repo):
        raise host.HostError("Prepared adapter repository scope differs")
    if not isinstance(value["preview"], dict):
        raise host.HostError("Prepared adapter requires the retained host preview")
    prepared = copy.deepcopy(value)
    prepared["envelope"] = host._envelope(repo, prepared["envelope"])
    return prepared


def start(
    repo_scope: str | Path,
    prepared: dict[str, Any],
    acknowledge_preview_id: str,
    *,
    codex_path: str | None = None,
    _transport_factory: Callable | None = None,
    _dispatch_guard: Callable[[], AbstractContextManager[None]] | None = None,
    _allow_approvals: bool = False,
) -> dict[str, Any]:
    """Validate the frozen preview/environment and perform one explicit host start."""
    repo = liaison._repo(repo_scope)
    packet = _prepared(repo, prepared)
    envelope = packet["envelope"]
    preview = host.preview_start(repo, envelope)
    if liaison._json(packet["preview"]) != liaison._json(preview):
        raise host.HostError("Frozen host preview drifted")
    if acknowledge_preview_id != preview["preview_id"]:
        raise host.HostError("Exact retained host preview acknowledgement required")
    selected = codex_path or envelope["codex_executable"]
    expected_binary = {key: envelope[key] for key in ENVIRONMENT_FIELDS[:2]}
    if host.executable_binding(selected) != expected_binary:
        raise host.HostError("Codex executable differs from prepared adapter packet")
    environment = host.execution_environment(
        repo, codex_path=selected, _transport_factory=_transport_factory
    )
    if environment != {key: envelope[key] for key in ENVIRONMENT_FIELDS}:
        raise host.HostError("Prepared execution environment drifted")
    # Host rechecks the live binding under its reservation lock and before send.
    return host.start(
        repo,
        envelope,
        acknowledge_preview_id,
        codex_path=selected,
        _transport_factory=_transport_factory,
        _dispatch_guard=_dispatch_guard,
        _allow_approvals=_allow_approvals,
    )


# Recovery delegates deliberately accept the journal identity, not a prepared
# packet: expired/reversed board state must not block inspection or cancellation.
inspect = host.inspect
reconcile = host.reconcile
cancel = host.cancel
result_for_review = host.result_for_review
respond_approval = host.respond_approval


def _input(repo: Path, name: str | None, option: str, maximum: int) -> Any:
    if not name:
        raise host.HostError(f"{option} required")
    path = Path(name)
    if not path.is_absolute():
        path = repo / path
    return liaison._parse_json(liaison._read(liaison._safe(repo, path), maximum))


def _cli_operation(repo: Path, args: argparse.Namespace) -> dict[str, Any]:
    if args.action == "prepare":
        return prepare(
            repo,
            _input(repo, args.request, "--request", MAX_REQUEST_BYTES),
            codex_path=args.codex_path,
        )
    if args.action == "start":
        return start(
            repo,
            _input(repo, args.prepared, "--prepared", MAX_PREPARED_BYTES),
            args.acknowledge_preview,
            codex_path=args.codex_path,
        )
    if args.action == "inspect":
        return inspect(repo, args.request_id)
    if not args.request_id:
        raise host.HostError("--request-id required")
    if args.action == "review":
        return result_for_review(repo, args.request_id)
    operation = {"reconcile": reconcile, "cancel": cancel}[args.action]
    return operation(repo, args.request_id, codex_path=args.codex_path)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "action",
        choices=["prepare", "start", "inspect", "reconcile", "cancel", "review"],
    )
    parser.add_argument("--repo", required=True)
    parser.add_argument("--request", help="Bounded request JSON file inside repository")
    parser.add_argument(
        "--prepared", help="Exact retained prepared JSON inside repository"
    )
    parser.add_argument("--request-id")
    parser.add_argument("--acknowledge-preview")
    parser.add_argument("--codex-path")
    args = parser.parse_args(argv)
    try:
        value = _cli_operation(liaison._repo(args.repo), args)
        print(json.dumps(value, indent=2, sort_keys=True))
        if args.action in {"start", "reconcile", "cancel"}:
            state = value["records"][0]["state"]
            return 0 if state in {"completed", "cancelled"} else 2
        return 0
    except (liaison.LiaisonError, OSError, TypeError) as exc:
        print(json.dumps({"error": str(exc), "automatic_retry": False}))
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
