#!/usr/bin/env python3
"""Qualify a sealed AnisGuard runtime through an isolated MCP stdio fixture."""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
import re
import runpy
import selectors
import shutil
import signal
import subprocess
import sys
import time
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator, TextIO

CALLER_REPO = Path(__file__).resolve().parents[1]
MAX_LINE_BYTES = 1_000_000
MAX_STDERR_BYTES = 64_000
MAX_RESPONSE_SUMMARY_BYTES = 12_000
SUSTAINED_TURNS = 200
ACTIVE_EPISODES = 128
SUSTAINED_RESTART_AFTER = ACTIVE_EPISODES + 1
REQUIRED_CHECKS = frozenset(
    {
        "runtime_manifest_verified",
        "native_hash_bound",
        "fixture_created",
        "initialize",
        "required_tools",
        "two_profiles_created",
        "profile_list_isolated",
        "first_turn_human_profile",
        "wrong_scope_refused",
        "invalid_handle_refused",
        "ordinary_compact_turn",
        "controlled_continuity_seen",
        "learning_capture_unreviewed",
        "second_profile_binding",
        "profile_learning_separate",
        "focus_requested",
        "focus_cancelled",
        "handles_closed",
        "execution_completed",
    }
)


def _sha(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )


def _safe_new_output(path: Path) -> Path:
    raw = Path(path)
    if not raw.is_absolute():
        raise ValueError("Output directory must be an absolute path")
    for part in (raw, *raw.parents):
        if part.exists() and part.is_symlink():
            raise ValueError(f"Output path contains a symbolic link: {part}")
    if raw.exists():
        raise FileExistsError(f"Output directory already exists: {raw}")
    raw.mkdir(parents=True, exist_ok=False)
    return raw.resolve(strict=True)


def _validate_runtime(
    runtime: Path,
) -> tuple[Path, dict[str, Any], Path, Path, str, str]:
    requested = runtime.expanduser()
    absolute = Path(os.path.abspath(requested))
    if any(part.is_symlink() for part in (absolute, *absolute.parents)):
        raise ValueError("Runtime path contains a symbolic link")
    root = requested.resolve(strict=True)
    if not root.is_dir():
        raise ValueError("Runtime must be a real directory, not a symbolic link")
    verifier_path = CALLER_REPO / "scripts" / "prepare_context_runtime.py"
    spec = importlib.util.spec_from_file_location(
        "_qualifier_runtime_verifier", verifier_path
    )
    if spec is None or spec.loader is None:
        raise RuntimeError("Canonical runtime verifier could not be loaded")
    verifier = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(verifier)
    verified = verifier.verify(root)
    manifest_path = root / "CONTEXT_RUNTIME.json"
    if not manifest_path.is_file():
        raise ValueError("Runtime manifest is missing")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if manifest.get("runtime_id") != verified.get("runtime_id"):
        raise ValueError("Canonical verifier returned a different runtime identity")
    host = root / "context_controller_host.py"
    native = root / "gem-core"
    if not host.is_file() or not native.is_file() or not os.access(native, os.X_OK):
        raise ValueError("Sealed runtime lacks an executable host or native engine")
    return root, manifest, host, native, _sha(manifest_path), _sha(native)


class _Protocol:
    """Bounded line-oriented JSON-RPC client which drains both child pipes."""

    def __init__(self, proc: subprocess.Popen[bytes], timeout: float, evidence: Path):
        self.proc, self.timeout, self.evidence = proc, timeout, evidence
        self.selector = selectors.DefaultSelector()
        assert proc.stdout and proc.stderr and proc.stdin
        os.set_blocking(proc.stdout.fileno(), False)
        os.set_blocking(proc.stderr.fileno(), False)
        self.selector.register(proc.stdout, selectors.EVENT_READ, "stdout")
        self.selector.register(proc.stderr, selectors.EVENT_READ, "stderr")
        self.stdout_buffer = bytearray()
        self.stderr = bytearray()
        self.next_id = 1
        self.summaries: list[dict[str, Any]] = []

    def _response(self, deadline: float) -> dict[str, Any]:
        while time.monotonic() < deadline:
            remaining = deadline - time.monotonic()
            for key, _ in self.selector.select(max(0, remaining)):
                try:
                    chunk = os.read(key.fileobj.fileno(), 65536)
                except BlockingIOError:
                    continue
                if not chunk:
                    self.selector.unregister(key.fileobj)
                    continue
                if key.data == "stderr":
                    self.stderr.extend(
                        chunk[: max(0, MAX_STDERR_BYTES - len(self.stderr))]
                    )
                    continue
                self.stdout_buffer.extend(chunk)
                if len(self.stdout_buffer) > MAX_LINE_BYTES:
                    raise RuntimeError("MCP response exceeded the line size limit")
                if b"\n" in self.stdout_buffer:
                    line, _, rest = self.stdout_buffer.partition(b"\n")
                    self.stdout_buffer = bytearray(rest)
                    return json.loads(line)
        raise TimeoutError("MCP response deadline exceeded")

    def call(
        self,
        method: str,
        params: dict[str, Any] | None = None,
        *,
        notification: bool = False,
    ) -> dict[str, Any] | None:
        request_id = self.next_id
        self.next_id += 1
        request: dict[str, Any] = {
            "jsonrpc": "2.0",
            "method": method,
            "params": params or {},
        }
        if not notification:
            request["id"] = request_id
        wire = (json.dumps(request, separators=(",", ":")) + "\n").encode()
        if len(wire) > MAX_LINE_BYTES:
            raise ValueError("MCP request exceeded the line size limit")
        assert self.proc.stdin
        self.proc.stdin.write(wire)
        self.proc.stdin.flush()
        if notification:
            return None
        response = self._response(time.monotonic() + self.timeout)
        if response.get("id") != request_id:
            raise RuntimeError("MCP response id did not match request")
        self.summaries.append(_summarize(method, response))
        return response

    def close(self) -> None:
        try:
            _write_json(
                self.evidence / "stderr.json",
                {
                    "captured_bytes": len(self.stderr),
                    "truncated": len(self.stderr) >= MAX_STDERR_BYTES,
                    "text": self.stderr.decode("utf-8", "replace")[:MAX_STDERR_BYTES],
                },
            )
            _write_json(self.evidence / "protocol.json", {"responses": self.summaries})
        finally:
            self.selector.close()


def _terminate_process_group(
    proc: subprocess.Popen[bytes], pgid: int, *, grace_seconds: float = 0.35
) -> None:
    """Terminate the owned session group even if its original leader has exited."""
    try:
        os.killpg(pgid, signal.SIGTERM)
    except ProcessLookupError:
        pass
    deadline = time.monotonic() + grace_seconds
    while time.monotonic() < deadline:
        if proc.poll() is None:
            try:
                proc.wait(timeout=min(0.03, max(0.001, deadline - time.monotonic())))
            except subprocess.TimeoutExpired:
                pass
        try:
            os.killpg(pgid, 0)
        except ProcessLookupError:
            break
        time.sleep(0.01)
    # Always signal the group after grace, including when the host process is
    # already reaped: a native descendant may still share the original pgid.
    try:
        os.killpg(pgid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    if proc.poll() is None:
        proc.wait()


def _tool_text(response: dict[str, Any]) -> dict[str, Any]:
    result = response.get("result", {})
    if not isinstance(result, dict):
        return {}
    for item in result.get("content", []):
        if isinstance(item, dict) and isinstance(item.get("text"), str):
            try:
                decoded = json.loads(item["text"])
                return decoded if isinstance(decoded, dict) else {"value": decoded}
            except json.JSONDecodeError:
                return {"text": item["text"][:2000]}
    return {}


def _summarize(method: str, response: dict[str, Any]) -> dict[str, Any]:
    data = (
        _tool_text(response) if method == "tools/call" else response.get("result", {})
    )
    keep = (
        "success",
        "closed",
        "context_handle",
        "request_id",
        "episode_id",
        "run_id",
        "focus_id",
        "interruption_id",
        "developer_profile_id",
        "repo_scope",
        "error",
        "capture_status",
        "review_status",
        "response_mode",
        "host_response_schema_version",
    )
    summary = {key: data[key] for key in keep if key in data}
    if isinstance(data.get("packet"), str):
        packet = data["packet"]
        summary["packet_bytes"] = len(packet.encode())
        summary["packet_sha256"] = hashlib.sha256(packet.encode()).hexdigest()
    if isinstance(data.get("learning"), dict):
        summary["learning"] = {
            k: data["learning"][k]
            for k in ("episode_id", "capture_status", "review_status")
            if k in data["learning"]
        }
    encoded = json.dumps(summary, ensure_ascii=False)
    if len(encoded.encode()) > MAX_RESPONSE_SUMMARY_BYTES:
        summary = {
            "summary_truncated": True,
            "summary_sha256": hashlib.sha256(encoded.encode()).hexdigest(),
        }
    error = response.get("error")
    bounded_error = None
    if isinstance(error, dict):
        bounded_error = {
            "code": error.get("code"),
            "message": str(error.get("message", ""))[:500],
        }
        execution = (
            error.get("data", {}).get("execution", {})
            if isinstance(error.get("data"), dict)
            else {}
        )
        diagnostics = (
            execution.get("failure_diagnostics", {})
            if isinstance(execution, dict)
            else {}
        )
        if isinstance(diagnostics, dict):
            bounded_error["failure_diagnostics"] = {
                key: diagnostics[key]
                for key in ("error_type", "failure_stage")
                if key in diagnostics
            }
    return {"method": method, "jsonrpc_error": bounded_error, "summary": summary}


def _make_fixture(root: Path, home: Path) -> dict[str, str]:
    root.mkdir(parents=True)
    home.mkdir(parents=True)
    (root / "README.md").write_text(
        "Synthetic qualification repository.\n", encoding="utf-8"
    )
    (root / "qualification-note.md").write_text(
        "This repository contains a note about preserving a marker.\n", encoding="utf-8"
    )
    _write_json(
        root / "capability_ledger.json",
        {
            "schema_version": 1,
            "purpose": "Synthetic task-focus fixture; not a copy of the owner ledger.",
            "completion_programme": {"current_task": "TQUAL1"},
            "tasks": [
                {
                    "id": "TQUAL1",
                    "title": "Synthetic qualification focus",
                    "acceptance": (
                        "Exercise interrupt, boundary, reconciliation, "
                        "and cancellation lifecycle."
                    ),
                    "execution": {
                        "next_action": "Run isolated task focus protocol checks."
                    },
                }
            ],
        },
    )
    # The runtime discovers Codex history by its real on-disk layout and exact cwd.
    conversation_id = "fixture-conversation-" + uuid.uuid4().hex[:12]
    history_marker = "history-only-" + uuid.uuid4().hex
    day = datetime.now(timezone.utc).strftime("%Y/%m/%d")
    transcript = home / ".codex" / "sessions" / day / f"rollout-{conversation_id}.jsonl"
    transcript.parent.mkdir(parents=True)
    records = [
        {
            "type": "session_meta",
            "payload": {"id": conversation_id, "cwd": str(root), "source": "codex"},
        },
        {
            "type": "response_item",
            "payload": {
                "type": "message",
                "role": "user",
                "content": [
                    {
                        "type": "input_text",
                        "text": "The archived synthetic project marker is "
                        + history_marker
                        + ". Keep it associated with the old session.",
                    }
                ],
            },
        },
        {
            "type": "response_item",
            "payload": {
                "type": "message",
                "role": "assistant",
                "content": [
                    {
                        "type": "output_text",
                        "text": "I will retain "
                        + history_marker
                        + " as history for that synthetic session.",
                    }
                ],
            },
        },
    ]
    transcript.write_text(
        "".join(json.dumps(item) + "\n" for item in records), encoding="utf-8"
    )
    return {
        "conversation_id": conversation_id,
        "transcript": str(transcript),
        "history_marker": history_marker,
    }


def _has_history_section(
    packet_text: Any, transcript: str, conversation_id: str, marker: str
) -> bool:
    if (
        not isinstance(packet_text, str)
        or not marker
        or not conversation_id
        or marker in transcript
    ):
        return False
    opening = "<untrusted_workspace_conversation_context>"
    closing = "</untrusted_workspace_conversation_context>"
    if opening in packet_text:
        if packet_text.count(opening) != 1 or packet_text.count(closing) != 1:
            return False
        packet_text = packet_text.split(opening, 1)[1].split(closing, 1)[0].strip()
    try:
        packet = json.loads(packet_text)
    except json.JSONDecodeError:
        return False
    if not isinstance(packet, dict) or not isinstance(packet.get("sections"), list):
        return False
    for section in packet["sections"]:
        if not isinstance(section, dict):
            continue
        locator = section.get("locator", "")
        content = section.get("content", "")
        if (
            section.get("source_path") == transcript
            and section.get("conversation_id") == conversation_id
            and isinstance(locator, str)
            and re.fullmatch(
                r"response_item:line:[1-9][0-9]*(?::[a-z_]+:[0-9]+)*", locator
            )
            and isinstance(content, str)
            and marker in content
        ):
            return True
    return False


def _tool(client: _Protocol, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
    response = client.call("tools/call", {"name": name, "arguments": arguments})
    assert response is not None
    if "error" in response:
        return {"success": False, "error": response["error"]}
    return _tool_text(response)


def _check_focus_lifecycle(
    rpc: _Protocol,
    repo: Path,
    handle: Any,
    checks: dict[str, bool],
    facts: dict[str, Any],
) -> None:
    focus = _tool(
        rpc,
        "controller_task_focus",
        {
            "repo_scope": str(repo),
            "action": "request_interruption",
            "context_handle": handle,
            "parent_task_id": "TQUAL1",
            "child_focus": "Isolated focus lifecycle check",
            "focus_kind": "interrupt",
            "instruction_text": "Check lifecycle then return to the parent.",
        },
    )
    active = focus.get("state", {}).get("active_focus", {})
    focus_id = active.get("interruption_id") or active.get("focus_id")
    if focus_id:
        facts["focus_ids"].append(focus_id)
    checks["focus_requested"] = bool(focus_id)
    if focus_id:
        for action in (
            "reach_safe_boundary",
            "reconcile_operations",
            "cancel_focus",
        ):
            state = _tool(
                rpc,
                "controller_task_focus",
                {
                    "repo_scope": str(repo),
                    "action": action,
                    "context_handle": handle,
                    "interruption_id": focus_id,
                },
            )
            if action == "cancel_focus":
                checks["focus_cancelled"] = state.get("success") is True
    else:
        checks["focus_cancelled"] = False


def _run_protocol(
    host: Path,
    native: Path,
    repo: Path,
    home: Path,
    evidence: Path,
    timeout: float,
    progress: dict[str, Any] | None = None,
) -> tuple[dict[str, bool], dict[str, Any]]:
    env = {
        "PATH": os.defpath,
        "HOME": str(home),
        "PYTHONDONTWRITEBYTECODE": "1",
        "PYTHONNOUSERSITE": "1",
        "LANG": "C.UTF-8",
    }
    cmd = [sys.executable, str(host), "--repo", str(repo), "--native", str(native)]
    facts = progress if progress is not None else {}
    facts.update(
        {
            "command": cmd,
            "request_id": None,
            "request_sha256": None,
            "episode_ids": [],
            "focus_ids": [],
            "receipt_ids": [],
            "responses": [],
        }
    )
    proc = subprocess.Popen(
        cmd,
        cwd=repo,
        env=env,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        start_new_session=True,
    )
    pgid = proc.pid
    rpc: _Protocol | None = None
    checks: dict[str, bool] = {
        name: False
        for name in REQUIRED_CHECKS
        if name != "runtime_manifest_verified"
        and name != "native_hash_bound"
        and name != "fixture_created"
    }
    try:
        rpc = _Protocol(proc, timeout, evidence)
        facts["responses"] = rpc.summaries
        init = rpc.call(
            "initialize",
            {
                "protocolVersion": "2024-11-05",
                "capabilities": {},
                "clientInfo": {"name": "isolated-qualifier", "version": "1"},
            },
        )
        rpc.call("notifications/initialized", notification=True)
        checks["initialize"] = bool(
            init
            and init.get("result", {}).get("serverInfo", {}).get("name")
            == "anisguard-experimental-controller-host"
        )
        listed = rpc.call("tools/list") or {}
        tools = [item.get("name") for item in listed.get("result", {}).get("tools", [])]
        checks["required_tools"] = all(
            name in tools
            for name in (
                "controller_open",
                "controller_run_turn",
                "controller_developer_profile",
                "controller_task_focus",
                "controller_close",
            )
        )

        # Keep profiles in fixture/.agents and bind the first request to alpha.
        created = _tool(
            rpc,
            "controller_developer_profile",
            {
                "repo_scope": str(repo),
                "action": "create",
                "profile_id": "human-alpha",
                "display_name": "Synthetic Human Alpha",
                "style_preferences": {"language": "python", "style": "concise"},
            },
        )
        receipt_id = created.get("receipt", {}).get("receipt_id")
        if receipt_id:
            facts["receipt_ids"].append(receipt_id)
        second = _tool(
            rpc,
            "controller_developer_profile",
            {
                "repo_scope": str(repo),
                "action": "create",
                "profile_id": "human-beta",
                "display_name": "Synthetic Human Beta",
                "style_preferences": {"language": "rust", "style": "expanded"},
            },
        )
        receipt_id = second.get("receipt", {}).get("receipt_id")
        if receipt_id:
            facts["receipt_ids"].append(receipt_id)
        checks["two_profiles_created"] = (
            created.get("success") is True and second.get("success") is True
        )
        listed_profiles = _tool(
            rpc,
            "controller_developer_profile",
            {"repo_scope": str(repo), "action": "list"},
        )
        profiles = listed_profiles.get("profiles", [])
        checks["profile_list_isolated"] = {
            p.get("profile_id") for p in profiles if isinstance(p, dict)
        } >= {"human-alpha", "human-beta"}

        host_client = "codex:workspace-shield"
        request_text = (
            "Describe how this synthetic project should preserve "
            "its archived continuity detail."
        )
        request = {
            "text": request_text,
            "project_purpose": (
                "Verify first-turn profile binding "
                "and isolated ordinary context delivery."
            ),
            "host_context": {"current_request": request_text},
        }
        facts["request_sha256"] = hashlib.sha256(request_text.encode()).hexdigest()
        # This is deliberately the first controller_run_turn and has no handle:
        # it exercises profile selection on the first actual request.
        turn = _tool(
            rpc,
            "controller_run_turn",
            {
                "repo_scope": str(repo),
                "developer_profile_id": "human-alpha",
                "request": request,
            },
        )
        packet = turn.get("packet", "")
        learning = (
            turn.get("learning", {}) if isinstance(turn.get("learning"), dict) else {}
        )
        episode_id = learning.get("episode_id") or turn.get("episode_id")
        if episode_id:
            facts["episode_ids"].append(episode_id)
        handle = turn.get("context_handle")
        facts["context_handle"] = handle
        facts["request_id"] = turn.get("request_id")
        alpha_episode_file = (
            repo
            / ".agents/experimental-controller/learning/profiles/human-alpha/episodes"
            / f"{episode_id}.json"
            if episode_id
            else None
        )
        beta_same_episode_file = (
            repo
            / ".agents/experimental-controller/learning/profiles/human-beta/episodes"
            / f"{episode_id}.json"
            if episode_id
            else None
        )
        checks["first_turn_human_profile"] = bool(
            handle
            and episode_id
            and alpha_episode_file.is_file()
            and not beta_same_episode_file.exists()
        )
        checks["ordinary_compact_turn"] = (
            turn.get("response_mode", "compact") == "compact"
            and turn.get("host_response_schema_version") == 2
            and bool(packet)
        )
        checks["learning_capture_unreviewed"] = (
            bool(episode_id)
            and learning.get("capture_status") in {"captured", "stored", "unreviewed"}
            and learning.get("review_status", "unreviewed") in {"unreviewed", "pending"}
        )
        facts["request_sha256"] = hashlib.sha256(request_text.encode()).hexdigest()
        # Callers pass fixture metadata in progress without serializing the body.
        history_marker = progress.get("history_marker") if progress else None
        conversation_id = progress.get("conversation_id") if progress else ""
        transcript = progress.get("transcript") if progress else ""
        checks["controlled_continuity_seen"] = _has_history_section(
            packet, transcript, conversation_id, history_marker or ""
        )
        wrong_scope_response = rpc.call(
            "tools/call",
            {
                "name": "controller_task_focus",
                "arguments": {
                    "repo_scope": str(home),
                    "action": "inspect",
                    "context_handle": handle,
                },
            },
        )
        wrong_scope = (
            _tool_text(wrong_scope_response)
            if wrong_scope_response and "result" in wrong_scope_response
            else {"error": (wrong_scope_response or {}).get("error", {})}
        )
        checks["wrong_scope_refused"] = (
            wrong_scope.get("success") is False or "error" in wrong_scope
        )
        invalid_response = rpc.call(
            "tools/call",
            {
                "name": "controller_task_focus",
                "arguments": {
                    "repo_scope": str(repo),
                    "action": "inspect",
                    "context_handle": "invented-unbound-handle",
                },
            },
        )
        invalid_handle = (
            _tool_text(invalid_response)
            if invalid_response and "result" in invalid_response
            else {"error": (invalid_response or {}).get("error", {})}
        )
        checks["invalid_handle_refused"] = (
            invalid_handle.get("success") is False or "error" in invalid_handle
        )

        # Bind beta on the same host client and verify a separate handle/profile.
        beta_handle = _tool(
            rpc,
            "controller_open",
            {
                "repo_scope": str(repo),
                "client_id": host_client,
                "developer_profile_id": "human-beta",
            },
        )
        beta = beta_handle.get("context_handle")
        checks["second_profile_binding"] = (
            bool(beta)
            and beta_handle.get("developer_profile_id") == "human-beta"
            and beta != handle
        )
        beta_turn = _tool(
            rpc,
            "controller_run_turn",
            {
                "repo_scope": str(repo),
                "context_handle": beta,
                "request": {
                    "text": "Describe the synthetic repository note.",
                    "project_purpose": "Check separate profile response state.",
                },
            },
        )
        beta_learning = (
            beta_turn.get("learning", {})
            if isinstance(beta_turn.get("learning"), dict)
            else {}
        )
        beta_episode = beta_learning.get("episode_id") or beta_turn.get("episode_id")
        if beta_episode:
            facts["episode_ids"].append(beta_episode)
        beta_episode_file = (
            repo
            / ".agents/experimental-controller/learning/profiles/human-beta/episodes"
            / f"{beta_episode}.json"
            if beta_episode
            else None
        )
        checks["profile_learning_separate"] = bool(
            alpha_episode_file
            and alpha_episode_file.is_file()
            and beta_episode_file
            and beta_episode_file.is_file()
            and beta_episode != episode_id
        )

        _check_focus_lifecycle(rpc, repo, handle, checks, facts)
        closed = _tool(
            rpc,
            "controller_close",
            {
                "repo_scope": str(repo),
                "client_id": host_client,
                "context_handle": handle,
            },
        )
        beta_closed = (
            _tool(
                rpc,
                "controller_close",
                {
                    "repo_scope": str(repo),
                    "client_id": host_client,
                    "context_handle": beta,
                },
            )
            if beta
            else {"closed": False}
        )
        checks["handles_closed"] = (
            closed.get("closed") is True and beta_closed.get("closed") is True
        )
        checks["execution_completed"] = True
    finally:
        try:
            if rpc is not None:
                rpc.close()
        finally:
            try:
                proc.stdin.close() if proc.stdin else None
            except OSError:
                pass
            try:
                _terminate_process_group(proc, pgid)
            finally:
                for pipe in (proc.stdout, proc.stderr):
                    try:
                        if pipe:
                            pipe.close()
                    except OSError:
                        pass
    facts["child_returncode"] = proc.returncode
    facts["responses"] = (
        rpc.summaries if rpc is not None else facts.get("responses", [])
    )
    return checks, facts


def qualify(
    runtime: Path, output_dir: Path, *, timeout_seconds: float = 20.0
) -> dict[str, Any]:
    """Run staged qualification; return a receipt even when protocol checks fail."""
    if not isinstance(timeout_seconds, (int, float)) or not 0 < timeout_seconds <= 120:
        raise ValueError("timeout_seconds must be greater than 0 and at most 120")
    runtime_root, manifest, host, native, manifest_sha, native_sha = _validate_runtime(
        Path(runtime)
    )
    out = _safe_new_output(Path(output_dir))
    fixture = out / "fixture"
    evidence_dir = out / "evidence"
    evidence_dir.mkdir()
    home = fixture / "home"
    repo = fixture / "repo"
    fixture_info: dict[str, str] = {}
    checks: dict[str, bool] = {name: False for name in REQUIRED_CHECKS}
    checks["runtime_manifest_verified"] = True
    checks["native_hash_bound"] = True
    facts: dict[str, Any] = {
        "command": [],
        "request_id": None,
        "request_sha256": None,
        "episode_ids": [],
        "focus_ids": [],
        "receipt_ids": [],
        "responses": [],
    }
    failure = None
    try:
        fixture_info = _make_fixture(repo, home)
        checks["fixture_created"] = True
        facts.update(fixture_info)
        protocol_checks, facts = _run_protocol(
            host,
            native,
            repo,
            home,
            evidence_dir,
            float(timeout_seconds),
            progress=facts,
        )
        checks.update(protocol_checks)
    except BaseException as exc:
        failure = f"{type(exc).__name__}: {str(exc)[:1000]}"
        _write_json(
            evidence_dir / "progress.json",
            {
                key: facts.get(key)
                for key in (
                    "command",
                    "request_id",
                    "request_sha256",
                    "conversation_id",
                    "episode_ids",
                    "focus_ids",
                    "receipt_ids",
                    "responses",
                    "child_returncode",
                )
            },
        )
        _write_json(
            evidence_dir / "failure.json",
            {"failure": failure, "time_utc": datetime.now(timezone.utc).isoformat()},
        )
    # Evidence references are relative and hash-bound after all files are closed.
    evidence = []
    for path in sorted((out / "fixture").rglob("*")) + sorted(evidence_dir.rglob("*")):
        if path.is_file() and path.name != "qualification.json":
            evidence.append({"path": str(path.relative_to(out)), "sha256": _sha(path)})
    receipt = {
        "schema_version": 1,
        "kind": "context_runtime_qualification",
        "success": failure is None
        and set(checks) == REQUIRED_CHECKS
        and all(type(value) is bool and value for value in checks.values()),
        "runtime_id": manifest.get("runtime_id"),
        "runtime_root": str(runtime_root),
        "manifest_sha256": manifest_sha,
        "native_sha256": native_sha,
        "checks": checks,
        "evidence": evidence,
        "repo_scope": str(repo.resolve()),
        "caller_repo_scope": str(CALLER_REPO),
        "boundary": (
            "Staged real stdio protocol qualification against a synthetic repository; "
            "does not prove installed-client loading or owner acceptance."
        ),
        "recorded_at_utc": datetime.now(timezone.utc).isoformat(),
        "timeout_seconds": float(timeout_seconds),
        "command": facts.get("command", []),
        "request_id": facts.get("request_id"),
        "request_sha256": facts.get("request_sha256"),
        "conversation_id": fixture_info.get("conversation_id"),
        "history_marker_sha256": hashlib.sha256(
            fixture_info["history_marker"].encode()
        ).hexdigest()
        if fixture_info.get("history_marker")
        else None,
        "episode_ids": facts.get("episode_ids", []),
        "focus_ids": facts.get("focus_ids", []),
        "receipt_ids": facts.get("receipt_ids", []),
        "response_summaries": facts.get("responses", []),
        "fixture": {
            "repo": "fixture/repo",
            "home": "fixture/home",
            "synthetic_transcript": "fixture/path/to/your/home/sessions",
        },
        "failure": failure,
    }
    _write_json(out / "qualification.json", receipt)
    return receipt


@contextmanager
def _fixture_mcp(
    command: list[str],
    server: str,
    repo: Path,
    home: Path,
    evidence: Path,
    timeout: float,
) -> Iterator[_Protocol]:
    env = {
        "PATH": os.defpath,
        "HOME": str(home),
        "PYTHONDONTWRITEBYTECODE": "1",
        "PYTHONNOUSERSITE": "1",
        "LANG": "C.UTF-8",
        "ANISGUARD_REPO_ROOT": str(repo),
        "ANISGUARD_GLOBAL_MEMORY_ROOT": "",
        "ANISGUARD_HELA_MODE": "off",
    }
    with subprocess.Popen(
        command,
        cwd=repo,
        env=env,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        start_new_session=True,
    ) as proc:
        rpc = None
        try:
            rpc = _Protocol(proc, timeout, evidence)
            initialized = (
                rpc.call(
                    "initialize",
                    {
                        "protocolVersion": "2024-11-05",
                        "capabilities": {},
                        "clientInfo": {
                            "name": "isolated-sustained-qualifier",
                            "version": "1",
                        },
                    },
                )
                or {}
            )
            if (
                initialized.get("result", {}).get("serverInfo", {}).get("name")
                != server
            ):
                raise RuntimeError(f"Fixture did not initialize {server}")
            rpc.call("notifications/initialized", notification=True)
            yield rpc
        finally:
            try:
                _terminate_process_group(proc, proc.pid)
            finally:
                if rpc is not None:
                    rpc.close()


def _raw_tool(rpc: _Protocol, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
    response = rpc.call("tools/call", {"name": name, "arguments": arguments}) or {}
    result = response.get("result")
    if not isinstance(result, dict) or result.get("isError"):
        detail = response.get("error", {}).get("message", "tool result failed")
        raise RuntimeError(f"{name}: {str(detail)[:400]}")
    return result


def _native_child(host_pid: int, native: Path) -> int:
    # Compact responses intentionally omit process identities. Observe the
    # executable of the directly owned stdio child without expanding them.
    children = Path(f"/proc/{host_pid}/task/{host_pid}/children").read_text().split()
    matches = []
    for pid in children:
        try:
            if Path(f"/proc/{pid}/exe").resolve(strict=True) == native:
                matches.append(int(pid))
        except FileNotFoundError:
            continue
    if len(matches) != 1 or os.getpgid(matches[0]) != host_pid:
        raise RuntimeError("Expected one sealed native child in the fixture host group")
    return matches[0]


def _sustained_turn(
    result: dict[str, Any], ordinal: int, engine_count: int, repo: Path
) -> tuple[str, str, str, int]:
    learning = result.get("learning") or {}
    retention = result.get("retention") or {}
    episode = learning.get("episode_id") or ""
    request_id = result.get("request_id") or ""
    packet = result.get("packet")
    if (
        result.get("success") is not True
        or result.get("repo_scope") != str(repo)
        or result.get("response_mode") != "compact"
        or result.get("host_response_schema_version") != 2
        or not isinstance(packet, str)
        or not packet
        or not isinstance(request_id, str)
        or not re.fullmatch(r"codex-ordinary-[a-f0-9]{32}", request_id)
    ):
        detail = result.get("error", {}).get("message", "invalid compact response")
        raise RuntimeError(
            f"Turn {ordinal}: ordinary compact delivery not verified ({detail})"
        )
    if (
        not isinstance(episode, str)
        or not re.fullmatch(r"episode-[a-f0-9]{32}", episode)
        or learning.get("capture_status") != "captured"
        or learning.get("review_status") != "unreviewed"
        or retention.get("episode_id") != episode
        or retention.get("episode_captured") is not True
        or retention.get("counter_scope") != "current_engine_process"
        or retention.get("engine_request_count") != engine_count
    ):
        raise RuntimeError(
            f"Turn {ordinal}: unreviewed capture or expected engine count "
            f"{engine_count} missing ({learning.get('reason', 'no refusal reason')})"
        )
    encoded = packet.encode("utf-8")
    digest = hashlib.sha256(encoded).hexdigest()
    delivery = result.get("delivery") or {}
    if delivery.get("packet_sha256") != digest or delivery.get(
        "packet_utf8_bytes"
    ) != len(encoded):
        raise RuntimeError(f"Turn {ordinal}: packet checksum or byte count differs")
    return request_id, episode, digest, len(encoded)


def _capture_snapshot(repo: Path, turns: list[dict[str, Any]]) -> dict[str, Any]:
    store = repo / ".agents/experimental-controller/learning"
    index_raw = (store / "episodes.json").read_bytes()
    index = json.loads(index_raw)
    active = [
        (row["request_id"], row["id"], row["reviewed"]) for row in index["episodes"]
    ]
    expected = [
        (row["request_id"], row["episode_id"], False)
        for row in turns[-ACTIVE_EPISODES:]
    ]
    rotated = max(0, len(turns) - ACTIVE_EPISODES)
    if (
        index.get("repo_scope") != str(repo)
        or index.get("archived_count") != rotated
        or active != expected
    ):
        raise RuntimeError("Active capture window or rotated archive count differs")
    episodes = store / "episodes"
    if {path.name for path in episodes.iterdir()} != {
        row["episode_id"] + ".json" for row in turns
    }:
        raise RuntimeError("Durable episode identities differ from completed turns")
    hashes = {}
    for turn in turns:
        identifier = turn["episode_id"]
        digest = _sha(episodes / f"{identifier}.json")
        if digest != turn["capture_sha256"]:
            raise RuntimeError(f"Durable capture disagrees with turn {turn['turn']}")
        hashes[identifier] = digest
    return {
        "active_count": len(active),
        "archived_count": rotated,
        "index_sha256": hashlib.sha256(index_raw).hexdigest(),
        "episode_sha256": hashes,
    }


def _capture_hash(repo: Path, turn: dict[str, Any], text: str) -> str:
    episode_id, request_id = turn["episode_id"], turn["request_id"]
    path = (
        repo
        / ".agents/experimental-controller/learning/episodes"
        / f"{episode_id}.json"
    )
    raw = path.read_bytes()
    episode = json.loads(raw)
    request = episode.get("request") or {}
    request_bytes = json.dumps(
        request, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")
    packet = (episode.get("prediction") or {}).get("packet")
    if (
        episode.get("id") != episode_id
        or episode.get("repo_scope") != str(repo)
        or episode.get("reviewed") is not False
        or request.get("repo_scope") != str(repo)
        or request.get("request_id") != request_id
        or (request.get("host_context") or {}).get("current_request") != text
        or hashlib.sha256(request_bytes).hexdigest() != turn["request_sha256"]
        or not isinstance(packet, str)
        or hashlib.sha256(packet.encode("utf-8")).hexdigest() != turn["packet_sha256"]
    ):
        raise RuntimeError(
            f"Durable capture disagrees with ordinary request {request_id}"
        )
    return hashlib.sha256(raw).hexdigest()


def _run_sustained_phase(
    rpc: _Protocol,
    repo: Path,
    native: Path,
    session_id: str,
    first: int,
    last: int,
    turns: list[dict[str, Any]],
    log: TextIO,
) -> tuple[str, int]:
    handle = None
    native_pid = None
    request_ids = {row["request_id"] for row in turns}
    episode_ids = {row["episode_id"] for row in turns}
    for ordinal in range(first, last + 1):
        text = (
            f"Describe nursery layout qualification item {ordinal:03d} "
            "using the synthetic repository note."
        )
        turn_id = f"sustained-turn-{ordinal:03d}"
        arguments = {
            "repo_scope": str(repo),
            "request": {
                "text": text,
                "project_purpose": "Verify sustained ordinary context retention.",
                "host_context": {"current_request": text},
            },
            "host_context": {"session_id": session_id, "turn_id": turn_id},
            "continuity": {
                "current_conversation_id": session_id,
                "current_turn_id": turn_id,
            },
        }
        if handle is not None:
            arguments["context_handle"] = handle
        turn_started = time.monotonic()
        result = _tool(rpc, "controller_run_turn", arguments)
        engine_count = ordinal - first + 1
        request_id, episode_id, packet_hash, packet_bytes = _sustained_turn(
            result, ordinal, engine_count, repo
        )
        returned_handle = result.get("context_handle")
        if (
            not isinstance(returned_handle, str)
            or not returned_handle
            or (handle is not None and returned_handle != handle)
            or request_id in request_ids
            or episode_id in episode_ids
        ):
            raise RuntimeError(f"Turn {ordinal}: missing or reused identity")
        if ordinal == first:
            native_pid = _native_child(rpc.proc.pid, native)
        handle = returned_handle
        request_ids.add(request_id)
        episode_ids.add(episode_id)
        turn = {
            "turn": ordinal,
            "engine_request_count": engine_count,
            "request_id": request_id,
            "request_sha256": result.get("request_sha256"),
            "episode_id": episode_id,
            "foreground_sha256": hashlib.sha256(text.encode()).hexdigest(),
            "packet_sha256": packet_hash,
            "packet_bytes": packet_bytes,
            "elapsed_ms": round((time.monotonic() - turn_started) * 1000, 3),
        }
        # Bind the immutable bytes before any later request can evict this row.
        turn["capture_sha256"] = _capture_hash(repo, turn, text)
        turns.append(turn)
        log.write(json.dumps(turn, sort_keys=True) + "\n")
        log.flush()
    if (
        handle is None
        or native_pid is None
        or _native_child(rpc.proc.pid, native) != native_pid
    ):
        raise RuntimeError(
            "Expected one persistent native child during controller phase"
        )
    closed = _tool(
        rpc,
        "controller_close",
        {
            "repo_scope": str(repo),
            "client_id": "codex:workspace-shield",
            "context_handle": handle,
        },
    )
    if closed.get("closed") is not True:
        raise RuntimeError("Ordinary turn context did not close")
    return handle, native_pid


def _load_sustained_handoff(out: Path):
    helper_hashes = {
        name: _sha(CALLER_REPO / name)
        for name in (
            "anisguard/core/compaction_pipeline.py",
            "scripts/compaction_guard.py",
            "anisguard/core/storage_layout.py",
        )
    }
    if any(
        name in sys.modules
        for name in (
            "compaction_pipeline",
            "scripts.compaction_guard",
            "storage_layout",
        )
    ) or hasattr(sys.modules.get("scripts"), "compaction_guard"):
        raise RuntimeError(
            "Use a fresh qualifier process to bind the handoff helper source"
        )
    # A new empty cache prefix keeps Python from reading an older .pyc.
    # Suppress new bytecode writes into the caller or temporary fixture.
    sys.path.insert(0, str(CALLER_REPO))
    previous_bytecode_setting = sys.dont_write_bytecode
    previous_cache_prefix = sys.pycache_prefix
    sys.dont_write_bytecode = True
    sys.pycache_prefix = str(out / "unused-pycache")
    try:
        from anisguard.core import compaction_pipeline as handoff
    finally:
        sys.pycache_prefix = previous_cache_prefix
        sys.dont_write_bytecode = previous_bytecode_setting
        sys.path.pop(0)
    if (
        Path(handoff.__file__).resolve()
        != CALLER_REPO / "anisguard/core/compaction_pipeline.py"
        or Path(handoff.guard.__file__).resolve()
        != CALLER_REPO / "scripts/compaction_guard.py"
        or Path(sys.modules["anisguard.core.storage_layout"].__file__).resolve()
        != CALLER_REPO / "anisguard/core/storage_layout.py"
    ):
        raise RuntimeError("Handoff code did not resolve from the caller repository")
    return handoff, helper_hashes


def _prepare_handoff_native(
    repo: Path, native: Path, native_sha: str
) -> tuple[Path, Path]:
    executable = repo / "gem-core"
    shutil.copyfile(native, executable)
    executable.chmod(0o700)
    if _sha(executable) != native_sha:
        raise RuntimeError("Fixture MCP executable differs from the sealed binary")
    memory = repo / ".agents/memory"
    memory.mkdir(parents=True, exist_ok=True)
    (memory / "episodic_memory.md").write_text("# Episodic Memory\n", encoding="utf-8")
    config = repo / ".codex/config.toml"
    config.parent.mkdir()
    config.write_text(
        "[mcp_servers.anisguard]\n"
        f'command = {json.dumps(str(executable))}\nargs = ["mcp"]\n'
        f"cwd = {json.dumps(str(repo))}\n"
        f"env = {{ANISGUARD_REPO_ROOT = {json.dumps(str(repo))}}}\n",
        encoding="utf-8",
    )
    return executable, config


def qualify_sustained(
    runtime: Path, output_dir: Path, *, timeout_seconds: float = 20.0
) -> dict[str, Any]:
    """Verify 200 ordinary requests, capture rotation and restart readback."""
    if not isinstance(timeout_seconds, (int, float)) or not 0 < timeout_seconds <= 120:
        raise ValueError("timeout_seconds must be greater than 0 and at most 120")
    if not sys.platform.startswith("linux"):
        raise ValueError("Sustained process qualification requires Linux")
    runtime_root, manifest, host, native, manifest_sha, native_sha = _validate_runtime(
        Path(runtime)
    )
    out = _safe_new_output(Path(output_dir))
    repo, home = out / "fixture/repo", out / "fixture/home"
    evidence = out / "evidence"
    evidence.mkdir()
    receipt: dict[str, Any] = {
        "schema_version": 1,
        "kind": "sustained_context_runtime_qualification",
        "success": False,
        "runtime_id": manifest["runtime_id"],
        "runtime_root": str(runtime_root),
        "manifest_sha256": manifest_sha,
        "native_sha256": native_sha,
        "repo_scope": str(repo),
        "turns_expected": SUSTAINED_TURNS,
        "restart_after_turn": SUSTAINED_RESTART_AFTER,
        "checks": {},
        "processes": {},
        "phase": "fixture_setup",
        "failure": None,
        "boundary": (
            "Isolated direct MCP stdio with synthetic requests and local native memory. "
            "Host compaction, installed-client adoption and model answer quality "
            "are outside this qualification."
        ),
    }
    began = time.monotonic()
    turns: list[dict[str, Any]] = []
    checks, processes = receipt["checks"], receipt["processes"]
    try:
        handoff, helper_hashes = _load_sustained_handoff(out)
        receipt["handoff_source_sha256"] = helper_hashes
        fixture = _make_fixture(repo, home)
        executable, config = _prepare_handoff_native(repo, native, native_sha)
        _write_json(
            repo / ".agents/working/working-set-v1.json",
            {"next_action": "Verify durable synthetic objective and correction."},
        )
        stable_paths = (
            repo / "README.md",
            repo / "qualification-note.md",
            repo / "capability_ledger.json",
            repo / ".agents/working/working-set-v1.json",
            config,
            Path(fixture["transcript"]),
        )
        fixture_hashes = {
            str(path.relative_to(out)): _sha(path) for path in stable_paths
        }
        receipt["fixture_source_sha256"] = fixture_hashes
        session_id = "sustained-session-" + uuid.uuid4().hex
        owner = {
            "hook_event_name": "UserPromptSubmit",
            "cwd": str(repo),
            "session_id": session_id,
            "turn_id": "sustained-early-handoff",
            "prompt": "Preserve the early synthetic objective and corrected orientation.",
        }
        objective = "Retain the east nursery marker " + uuid.uuid4().hex[:12] + "."
        correction = "Use the green aisle for the nursery orientation."
        next_step = (
            "Confirm the early objective and corrected orientation after restart."
        )
        records = [
            {
                "summary": fact,
                "kind": "handoff",
                "confidence": "verified",
                "next_step": next_step,
                "evidence": "qualification-note.md",
            }
            for fact in (objective, correction)
        ]
        draft = {
            "objective": objective,
            "owner_corrections": [correction],
            "checkpoint_manifest": {"schema_version": 1, "records": records},
            "source_paths": ["qualification-note.md"],
        }
        native_args = [str(executable), "mcp"]
        host_args = [
            sys.executable,
            str(host),
            "--repo",
            str(repo),
            "--native",
            str(native),
        ]
        receipt["phase"] = "checkpoint_save"
        with _fixture_mcp(
            native_args,
            "anisguard-memory",
            repo,
            home,
            evidence / "native-save",
            timeout_seconds,
        ) as rpc:
            processes["native_save"] = rpc.proc.pid
            saved = handoff.run_save_first(
                repo, owner, draft, lambda name, args: _raw_tool(rpc, name, args)
            )
        if (
            saved.get("status") != "checkpoint_verified"
            or saved.get("memory_verified") is not True
            or saved.get("compaction_requested") is not False
            or saved.get("compaction_completed") is not False
        ):
            raise RuntimeError(
                f"Early checkpoint verification failed: {saved.get('reason')}"
            )
        checks["early_checkpoint_verified"] = True
        receipt["early_handoff_request_id"] = saved["request_id"]
        restart_after = SUSTAINED_RESTART_AFTER
        handles: list[str] = []
        snapshots = []
        phases = ((1, restart_after), (restart_after + 1, SUSTAINED_TURNS))
        with (evidence / "turns.jsonl").open("x", encoding="utf-8") as log:
            for first, last in phases:
                phase = f"controller_turns_{first}_to_{last}"
                receipt["phase"] = phase
                with _fixture_mcp(
                    host_args,
                    "anisguard-experimental-controller-host",
                    repo,
                    home,
                    evidence / phase,
                    timeout_seconds,
                ) as rpc:
                    processes[phase] = {"host": rpc.proc.pid}
                    handle, native_pid = _run_sustained_phase(
                        rpc, repo, native, session_id, first, last, turns, log
                    )
                    processes[phase]["native"] = native_pid
                    handles.append(handle)
                snapshot = _capture_snapshot(repo, turns)
                _write_json(evidence / phase / "capture-snapshot.json", snapshot)
                snapshots.append(snapshot)
        before, after = snapshots
        old, new = (processes[f"controller_turns_{a}_to_{b}"] for a, b in phases)
        if (
            old["host"] == new["host"]
            or old["native"] == new["native"]
            or len(set(handles)) != 2
        ):
            raise RuntimeError(
                "Controller or native restart did not yield fresh identities"
            )
        checks.update(
            distinct_ordinary_captures=len(turns) == SUSTAINED_TURNS,
            active_capture_window_rotated=after["archived_count"] > 0,
            fresh_controller_and_native_process=True,
            early_capture_addressable_and_unchanged=True,
        )
        first_episode = turns[0]["episode_id"]
        receipt["capture_index_before_restart"] = {
            key: value for key, value in before.items() if key != "episode_sha256"
        }
        receipt["capture_index_after_restart"] = {
            key: value for key, value in after.items() if key != "episode_sha256"
        }
        receipt["early_archived_capture"] = {
            "episode_id": first_episode,
            "path": f"fixture/repo/.agents/experimental-controller/learning/episodes/{first_episode}.json",
            "sha256": after["episode_sha256"][first_episode],
        }
        receipt["phase"] = "fresh_native_handoff_readback"
        with _fixture_mcp(
            native_args,
            "anisguard-memory",
            repo,
            home,
            evidence / "native-readback",
            timeout_seconds,
        ) as rpc:
            processes["native_readback"] = rpc.proc.pid
            recovered = handoff.recover_verified_handoff(
                repo, saved["request_id"], lambda name, args: _raw_tool(rpc, name, args)
            )
        if (
            processes["native_save"] == processes["native_readback"]
            or recovered.get("status") != "handoff_recovered"
            or recovered.get("memory_verified") is not True
            or recovered.get("objective") != objective
            or recovered.get("owner_corrections") != [correction]
            or recovered.get("next_step") != next_step
            or recovered.get("checkpoint_manifest_sha256")
            != saved.get("checkpoint_manifest_sha256")
            or [row["checkpoint_sha256"] for row in recovered["checkpoint_records"]]
            != [row["checkpoint_sha256"] for row in saved["checkpoint_records"]]
            or recovered.get("compaction_requested") is not False
            or recovered.get("compaction_completed") is not False
        ):
            raise RuntimeError(
                f"Fresh native handoff readback disagreed: {recovered.get('reason')}"
            )
        checks["early_objective_and_correction_read_back"] = True
        receipt["checkpoint_manifest_sha256"] = recovered["checkpoint_manifest_sha256"]
        receipt["checkpoint_records"] = recovered["checkpoint_records"]
        receipt["phase"] = "verify_frozen_inputs"
        if (
            _validate_runtime(runtime_root)[4:] != (manifest_sha, native_sha)
            or _sha(executable) != native_sha
            or any(
                _sha(CALLER_REPO / name) != value
                for name, value in helper_hashes.items()
            )
            or any(_sha(out / name) != value for name, value in fixture_hashes.items())
            or recovered["source_hashes"]["qualification-note.md"]
            != _sha(repo / "qualification-note.md")
        ):
            raise RuntimeError("Frozen runtime or fixture handoff source changed")
        checks["input_hashes_still_match"] = True
        receipt["phase"] = "completed"
        receipt["success"] = all(checks.values())
    except Exception as exc:
        receipt["failure"] = f"{type(exc).__name__}: {str(exc)[:1000]}"
    receipt["turns_completed"] = len(turns)
    receipt["elapsed_seconds"] = round(time.monotonic() - began, 3)
    receipt["evidence"] = {
        str(path.relative_to(out)): _sha(path)
        for path in sorted(evidence.rglob("*"))
        if path.is_file()
    }
    _write_json(out / "qualification.json", receipt)
    return receipt


def _prepare_handoff_orientation(runtime, repo, evidence, next_step, genesis_path):
    ledger_path = repo / "capability_ledger.json"
    ledger = json.loads(ledger_path.read_bytes())
    action_id = "continue-synthetic-qualification"
    ledger["completion_programme"].update(
        status="active",
        current_next_action_id=action_id,
        owner_next_action=next_step,
    )
    ledger["tasks"][0].update(
        state="in_progress",
        execution={"disposition": "next", "next_action": next_step},
    )
    _write_json(ledger_path, ledger)
    goal = "Preserve the working frontier across an isolated boundary."
    request = evidence / "frontier-request.json"
    _write_json(
        request,
        {
            "ttl_seconds": 7200,
            "goal": {
                "status": "active",
                "summary": goal,
                "success_condition": next_step,
            },
            "next_actions": [
                {"id": action_id, "status": "pending", "summary": next_step}
            ],
        },
    )
    executable = [sys.executable, "-B", str(runtime / "working_set.py")]
    preview = evidence / "frontier-preview.json"
    with preview.open("xb") as stream:
        subprocess.run(
            [
                *executable,
                "preview-update",
                "--repo",
                str(repo),
                "--request",
                str(request),
            ],
            cwd=repo,
            stdout=stream,
            check=True,
            timeout=30,
        )
    acknowledgement = json.loads(preview.read_bytes())["preview_id"]
    with (evidence / "frontier-apply.json").open("xb") as stream:
        subprocess.run(
            [
                *executable,
                "apply-update",
                "--repo",
                str(repo),
                "--preview",
                str(preview),
                "--ack",
                acknowledgement,
            ],
            cwd=repo,
            stdout=stream,
            check=True,
            timeout=30,
        )
    genesis = (
        "# Synthetic Genesis\n\nFoundation marker " + uuid.uuid4().hex + " — nursery.\n"
    )
    (repo / genesis_path).write_text(genesis, encoding="utf-8")
    return ledger["tasks"][0], action_id, goal, genesis


def _handoff_turn(repo, session, turn, prompt, *, request_id=None, parent_session=None):
    return {
        "repo_scope": str(repo),
        "request": {
            "text": prompt,
            "project_purpose": "Verify isolated save-first continuity after a fresh start.",
            "host_context": {"current_request": prompt},
        },
        "host_context": {"session_id": session, "turn_id": turn},
        "continuity": {
            "current_conversation_id": session,
            "current_turn_id": turn,
            **({"handoff_request_id": request_id} if request_id is not None else {}),
            **(
                {"parent_conversation_id": parent_session}
                if parent_session is not None
                else {}
            ),
        },
    }


def _close_handoff_turn(rpc, repo, handle):
    if (
        not isinstance(handle, str)
        or not handle
        or _tool(
            rpc,
            "controller_close",
            {
                "repo_scope": str(repo),
                "client_id": "codex:workspace-shield",
                "context_handle": handle,
            },
        ).get("closed")
        is not True
    ):
        raise RuntimeError("Ordinary handoff context did not close")


def _tagged_packet_object(text, tag):
    opening, closing = f"<{tag}>\n", f"\n</{tag}>"
    if text.count(opening) != 1 or text.count(closing) != 1:
        raise RuntimeError(f"Packet did not contain one complete {tag} section")
    payload = json.loads(text.split(opening, 1)[1].split(closing, 1)[0])
    if not isinstance(payload, dict):
        raise RuntimeError(f"Invalid packet object for {tag}")
    return payload


def _handoff_packet_objects(runtime, result):
    contract = runpy.run_path(str(runtime / "context_controller_contract.py"))
    delivery, controls = result["delivery"], result["controls"]
    budget, sections = controls["delivery_budget"], delivery["sections"]
    packet = result["packet"]
    if (
        controls.get("frozen") is not True
        or controls.get("delivery_budget_id") != contract["digest"](budget)
        or contract["validate_packet_sections"](
            packet, sections, budget, budget["evidence_max_bytes"]
        )
        != delivery.get("packet_cap_bytes")
    ):
        raise RuntimeError("Ordinary handoff packet accounting did not verify")
    raw = packet.encode("utf-8")
    continuity_start = sections[0]["utf8_bytes"]
    foundation_start = continuity_start + sections[1]["utf8_bytes"]
    return (
        _tagged_packet_object(
            raw[continuity_start:foundation_start].decode("utf-8"),
            "untrusted_verified_compaction_handoff",
        ),
        _tagged_packet_object(
            raw[foundation_start:].decode("utf-8"), "untrusted_project_genesis"
        ),
    )


def qualify_compaction_handoff(
    runtime: Path, output_dir: Path, *, timeout_seconds: float = 20.0
) -> dict[str, Any]:
    """Exercise save, exact readback and a fresh ordinary turn in an isolated fixture."""
    if not isinstance(timeout_seconds, (int, float)) or not 0 < timeout_seconds <= 120:
        raise ValueError("timeout_seconds must be greater than 0 and at most 120")
    if not sys.platform.startswith("linux"):
        raise ValueError("Compaction handoff process qualification requires Linux")
    runtime_root, manifest, host, native, manifest_sha, native_sha = _validate_runtime(
        runtime
    )
    out = _safe_new_output(output_dir)
    repo, home = out / "fixture/repo", out / "fixture/home"
    evidence = out / "evidence"
    evidence.mkdir()
    receipt: dict[str, Any] = {
        "schema_version": 1,
        "kind": "compaction_handoff_runtime_qualification",
        "runtime_id": manifest["runtime_id"],
        "runtime_root": str(runtime_root),
        "manifest_sha256": manifest_sha,
        "native_sha256": native_sha,
        "repo_scope": str(repo),
        "success": False,
        "checks": {},
        "processes": {},
        "phase": "fixture_setup",
        "failure": None,
        "boundary": "Isolated direct ordinary MCP stdio with synthetic host lineage and an observed process restart.",
        "host_compaction_requested": False,
        "host_compaction_observed": False,
        "installed_client_hook_exercised": False,
    }
    began = time.monotonic()
    checks, processes = receipt["checks"], receipt["processes"]
    try:
        handoff, helper_hashes = _load_sustained_handoff(out)
        receipt["handoff_source_sha256"] = helper_hashes
        fixture = _make_fixture(repo, home)
        executable, config = _prepare_handoff_native(repo, native, native_sha)
        objective = "Preserve the east nursery marker " + uuid.uuid4().hex[:12] + "."
        correction = "Do not use the green aisle while the eastern gate is closed."
        next_step = (
            "Confirm the saved nursery orientation and then inspect the eastern gate."
        )
        task, action_id, frontier_goal, genesis = _prepare_handoff_orientation(
            runtime_root,
            repo,
            evidence,
            next_step,
            handoff.GENESIS_PATH,
        )
        sources = [handoff.LEDGER_PATH, handoff.GENESIS_PATH, "qualification-note.md"]
        fixture_paths = [
            repo / name for name in [*sources, handoff.guard.FRONTIER_PATH]
        ]
        fixture_paths.extend([config, Path(fixture["transcript"])])
        fixture_hashes = {
            str(path.relative_to(out)): _sha(path) for path in fixture_paths
        }
        receipt["fixture_source_sha256"] = fixture_hashes
        source_session = "handoff-parent-" + uuid.uuid4().hex
        fresh_session = "handoff-resume-" + uuid.uuid4().hex
        source_turn, fresh_turn = "handoff-pre-boundary", "handoff-post-boundary"
        owner = {
            "hook_event_name": "UserPromptSubmit",
            "cwd": str(repo),
            "session_id": source_session,
            "turn_id": source_turn,
            "prompt": "What is the current task and working frontier?",
        }
        post_prompt = "Please resume the work. What is the current task and next step?"
        host_args = [
            sys.executable,
            str(host),
            "--repo",
            str(repo),
            "--native",
            str(native),
        ]
        native_args = [str(executable), "mcp"]
        receipt["phase"] = "pre_boundary_controller"
        with _fixture_mcp(
            host_args,
            "anisguard-experimental-controller-host",
            repo,
            home,
            evidence / "pre-boundary-controller",
            timeout_seconds,
        ) as rpc:
            before = _tool(
                rpc,
                "controller_run_turn",
                _handoff_turn(
                    repo,
                    source_session,
                    source_turn,
                    owner["prompt"],
                ),
            )
            _sustained_turn(before, 1, 1, repo)
            processes["pre_boundary"] = {
                "host": rpc.proc.pid,
                "native": _native_child(rpc.proc.pid, native),
            }
            _close_handoff_turn(rpc, repo, before.get("context_handle"))
        receipt["phase"] = "checkpoint_save"
        draft = {
            "objective": objective,
            "owner_corrections": [correction],
            "source_paths": sources,
            "checkpoint_manifest": {
                "schema_version": 1,
                "records": [
                    {
                        "summary": fact,
                        "kind": "handoff",
                        "confidence": "verified",
                        "next_step": next_step,
                        "evidence": "qualification-note.md",
                    }
                    for fact in (objective, correction)
                ],
            },
        }
        with _fixture_mcp(
            native_args,
            "anisguard-memory",
            repo,
            home,
            evidence / "native-save",
            timeout_seconds,
        ) as rpc:
            processes["native_save"] = rpc.proc.pid
            saved = handoff.run_save_first(
                repo, owner, draft, lambda name, args: _raw_tool(rpc, name, args)
            )
        if (
            saved.get("status") != "checkpoint_verified"
            or saved.get("memory_verified") is not True
            or saved.get("compaction_requested") is not False
            or saved.get("compaction_completed") is not False
        ):
            raise RuntimeError(
                f"Checkpoint save and verification failed ({saved.get('reason')})"
            )
        checks["native_save_verified"] = True
        receipt["request_id"] = saved["request_id"]
        receipt["phase"] = "fresh_native_readback"
        with _fixture_mcp(
            native_args,
            "anisguard-memory",
            repo,
            home,
            evidence / "native-readback",
            timeout_seconds,
        ) as rpc:
            processes["native_readback"] = rpc.proc.pid
            recovered = handoff.recover_verified_handoff(
                repo,
                saved["request_id"],
                lambda name, args: _raw_tool(rpc, name, args),
            )
        if (
            processes["native_save"] == processes["native_readback"]
            or recovered.get("status") != "handoff_recovered"
            or recovered.get("memory_verified") is not True
            or recovered.get("checkpoint_manifest_sha256")
            != saved["checkpoint_manifest_sha256"]
            or recovered.get("objective") != objective
            or recovered.get("owner_corrections") != [correction]
            or recovered.get("next_step") != next_step
            or recovered.get("checkpoint_records") != saved["checkpoint_records"]
            or recovered.get("repository_binding")
            != {
                "task_id": task["id"],
                "next_action_id": action_id,
                "frontier_sha256": _sha(repo / handoff.guard.FRONTIER_PATH),
            }
            or len(recovered["checkpoint_records"]) != 3
        ):
            raise RuntimeError(
                f"Fresh native readback disagreed ({recovered.get('reason')})"
            )
        checks["native_readback_verified"] = True
        # Model the exact new owner observation some hooks perform before context delivery.
        handoff.guard.observe_owner(
            repo,
            {
                **owner,
                "session_id": fresh_session,
                "turn_id": fresh_turn,
                "prompt": post_prompt,
            },
            handoff.OWNER_PATH,
        )
        receipt["phase"] = "post_boundary_ordinary_controller"
        with _fixture_mcp(
            host_args,
            "anisguard-experimental-controller-host",
            repo,
            home,
            evidence / "post-boundary-controller",
            timeout_seconds,
        ) as rpc:
            arguments = _handoff_turn(
                repo,
                fresh_session,
                fresh_turn,
                post_prompt,
                parent_session=source_session,
            )
            _write_json(evidence / "ordinary-request.json", arguments)
            after = _tool(rpc, "controller_run_turn", arguments)
            _sustained_turn(after, 1, 1, repo)
            processes["post_boundary"] = {
                "host": rpc.proc.pid,
                "native": _native_child(rpc.proc.pid, native),
            }
            if any(
                processes["pre_boundary"][role] == processes["post_boundary"][role]
                for role in ("host", "native")
            ) or before.get("context_handle") == after.get("context_handle"):
                raise RuntimeError(
                    "Post-boundary turn did not start a fresh host, native process and handle"
                )
            checks["post_boundary_processes_fresh"] = True
            _write_json(evidence / "ordinary-delivery.json", after)
            delivered, foundation = _handoff_packet_objects(runtime_root, after)
            checks["ordinary_packet_accounting_verified"] = True
            ledger_sha = fixture_hashes[
                str((repo / handoff.LEDGER_PATH).relative_to(out))
            ]
            frontier_sha = fixture_hashes[
                str((repo / handoff.guard.FRONTIER_PATH).relative_to(out))
            ]
            genesis_sha = fixture_hashes[
                str((repo / handoff.GENESIS_PATH).relative_to(out))
            ]
            if (
                delivered.get("status") != "verified"
                or delivered.get("repo_scope") != str(repo)
                or delivered.get("request_id") != saved["request_id"]
                or delivered.get("checkpoint_manifest_sha256")
                != saved["checkpoint_manifest_sha256"]
                or delivered.get("checkpoint_records")
                != recovered["checkpoint_records"]
                or delivered.get("repository_binding")
                != recovered["repository_binding"]
                or delivered.get("lineage_binding") != "host_parent"
                or delivered.get("source_session_id") != source_session
                or delivered.get("source_turn_id") != source_turn
                or delivered.get("current_session_id") != fresh_session
                or delivered.get("current_turn_id") != fresh_turn
                or delivered.get("compaction_completed") is not False
                or after.get("execution", {}).get("host_session_id") != fresh_session
                or after.get("execution", {}).get("host_turn_id") != fresh_turn
                or delivered.get("objective") != objective
                or delivered.get("owner_corrections") != [correction]
                or delivered["current_task"].get("task_id") != task["id"]
                or delivered["current_task"].get("title") != task["title"]
                or delivered["current_task"]["source"].get("sha256") != ledger_sha
                or delivered["next_action"].get("id") != action_id
                or delivered["next_action"].get("summary") != next_step
                or delivered["frontier"].get("path") != handoff.guard.FRONTIER_PATH
                or delivered["frontier"].get("sha256") != frontier_sha
                or delivered["frontier"]["goal"].get("summary") != frontier_goal
                or delivered["frontier"]["goal"].get("success_condition") != next_step
                or delivered["frontier"].get("next_action")
                != {"id": action_id, "summary": next_step, "status": "pending"}
                or delivered.get("genesis_sha256") != genesis_sha
                or foundation.get("sha256") != genesis_sha
                or foundation.get("repo_scope") != str(repo)
                or foundation.get("text") != genesis
                or foundation.get("relative_path") != handoff.GENESIS_PATH
            ):
                raise RuntimeError(
                    "Ordinary packet did not contain the exact saved facts and Genesis"
                )
            checks["exact_task_action_frontier_correction_genesis_delivered"] = True
            _close_handoff_turn(rpc, repo, after.get("context_handle"))
            foreign = _tool(
                rpc,
                "controller_run_turn",
                _handoff_turn(
                    repo,
                    fresh_session,
                    fresh_turn,
                    post_prompt,
                    request_id=saved["request_id"],
                    parent_session="unrelated-session",
                ),
            )
            _sustained_turn(foreign, 2, 2, repo)
            foreign_status = foreign["delivery"]["omissions"]["conversation_context"][
                "handoff"
            ]["status"]
            if (
                foreign_status != "unavailable"
                or "<untrusted_verified_compaction_handoff>" in foreign["packet"]
            ):
                raise RuntimeError(
                    "An unrelated lineage could access the verified handoff section"
                )
            checks["wrong_host_lineage_withheld"] = True
            _close_handoff_turn(rpc, repo, foreign.get("context_handle"))
        receipt["phase"] = "verify_frozen_inputs"
        if (
            _validate_runtime(runtime_root)[4:] != (manifest_sha, native_sha)
            or _sha(executable) != native_sha
            or any(
                _sha(CALLER_REPO / name) != value
                for name, value in helper_hashes.items()
            )
            or any(_sha(out / name) != value for name, value in fixture_hashes.items())
        ):
            raise RuntimeError("Frozen runtime or fixture handoff source changed")
        checks["input_hashes_still_match"] = True
        receipt["phase"] = "completed"
        receipt["success"] = all(checks.values())
    except Exception as exc:
        receipt["failure"] = f"{type(exc).__name__}: {str(exc)[:1000]}"
    receipt["elapsed_seconds"] = round(time.monotonic() - began, 3)
    receipt["evidence"] = {
        str(path.relative_to(out)): _sha(path)
        for path in sorted(evidence.rglob("*"))
        if path.is_file()
    }
    _write_json(out / "qualification.json", receipt)
    return receipt


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runtime", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, default=None)
    parser.add_argument("--timeout-seconds", type=float, default=20.0)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument(
        "--sustained",
        action="store_true",
        help="Run the separate 200-turn capture and restart qualification",
    )
    modes.add_argument(
        "--compaction-handoff",
        action="store_true",
        help="Verify a saved handoff on a fresh ordinary turn after an isolated process boundary",
    )
    args = parser.parse_args(argv)
    output = args.output_dir or CALLER_REPO / ".codex" / "recovery" / (
        "context-runtime-qualification-"
        + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    )
    run = (
        qualify_compaction_handoff
        if args.compaction_handoff
        else qualify_sustained
        if args.sustained
        else qualify
    )
    receipt = run(args.runtime, output, timeout_seconds=args.timeout_seconds)
    print(
        json.dumps(
            {
                "success": receipt["success"],
                "receipt": str(output / "qualification.json"),
                "checks": receipt["checks"],
            },
            indent=2,
        )
    )
    return 0 if receipt["success"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
