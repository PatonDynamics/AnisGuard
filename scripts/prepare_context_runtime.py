#!/usr/bin/env python3
"""Build and verify a separate, content-addressed context runtime.

This copies code and contracts only. It does not deploy, register a client, copy
repository memory, or change an installed binary. Local imports are resolved
statically, including imports inside optional branches, without executing them.
"""

from __future__ import annotations

import argparse
import ast
import hashlib
import itertools
import json
import os
import platform
import shutil
import stat
import sys
import tempfile
from pathlib import Path

ENTRIES = (
    "anisguard/core/adaptive_lod.py",
    "capability_broker.py",
    "cold_archive.py",
    "anisguard/controller/context_controller_circuit.py",
    "context_controller_host.py",
    "context_flow.py",
    "conversation_insights.py",
    "liaison.py",
    "anisguard/core/nuance_harvest.py",
    "repository_library_mcp.py",
    "anisguard/core/skill_vault.py",
    "anisguard/core/token_budget.py",
    "anisguard/core/turn_router.py",
    "unified_learning.py",
    "desktop_diagnostics.py",
    "scripts/anisguard_doctor.py",
    "scripts/hook_capture.py",
    "scripts/live_settings.py",
    "scripts/ordinary_chat_context.py",
    "scripts/prepare_context_runtime.py",
)
MANIFEST = "CONTEXT_RUNTIME.json"
HOOK_ADAPTER = "scripts/ordinary_chat_context.py"
HOOK_VERIFIER = "scripts/prepare_context_runtime.py"
SNAPSHOT_POLICY = "SOURCE_SNAPSHOT_POLICY.json"
COMPACT_POLICY = b'{"source_snapshot":"compact_v4"}\n'
ADAPTIVE_LOD_POLICY = "ADAPTIVE_LOD_POLICY.json"
ADAPTIVE_LOD_POLICY_BYTES = b'{"startup_packet_mode":"adaptive_lod"}\n'
MAX_MANIFEST_BYTES = 512 * 1024
MAX_RUNTIME_MEMBERS = 1024
MAX_RUNTIME_MEMBER_BYTES = 32 * 1024 * 1024
# This small launcher runs from the reviewed hook command. It checks both files
# before importing either, and executes exactly the bytes it checked.
HOOK_LAUNCHER = """\
import hashlib
import json
import os
import stat
import sys
import types
from pathlib import Path

def load(name, expected):
    path = Path(name)
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
            raise ValueError("Startup hook code is not a regular file")
        code = stream.read(262145)
    if len(code) > 262144 or hashlib.sha256(code).hexdigest() != expected:
        raise ValueError("Startup hook code changed")
    return compile(code, str(path), "exec")

def failure(host):
    message = "AnisGuard startup context unavailable. The trusted hook files changed."
    return {"systemMessage": message} if host == "codex" else {
        "injectSteps": [{"ephemeralMessage": message}]
    }

adapter_path, adapter_hash, verifier_path, verifier_hash = sys.argv[1:5]
host, repo, runtime, runtime_id, *options = sys.argv[5:]
try:
    adapter_code = load(adapter_path, adapter_hash)
    verifier_code = load(verifier_path, verifier_hash)
    module = types.ModuleType("prepare_context_runtime")
    module.__file__ = verifier_path
    exec(verifier_code, module.__dict__)
    # The verified adapter checks the whole closure after it reads the hook
    # event, immediately before starting any other runtime member.
except (OSError, ValueError, KeyError, TypeError, SyntaxError, RecursionError):
    print(json.dumps(failure(host)))
    raise SystemExit(0)
sys.modules[module.__name__] = module
sys.argv = [
    adapter_path, host, "--repo", repo, "--runtime", runtime, "--runtime-id", runtime_id,
    *options,
]
exec(adapter_code, {"__name__": "__main__", "__file__": adapter_path})
"""
# Registered Codex and Antigravity hooks are compared with HOOK_LAUNCHER byte for
# byte, so Claude Code gets a variant instead of a change to the shared text.
CLAUDE_HOOK_LAUNCHER = HOOK_LAUNCHER.replace(
    'if host == "codex" else', 'if host == "claude_code" else'
)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def encoded(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":")).encode()


def safe_file(root, name):
    relative = Path(name)
    if relative.is_absolute() or ".." in relative.parts:
        raise ValueError("Invalid runtime path")
    path = root / relative
    if any(part.is_symlink() for part in (path, *path.parents) if part != root):
        raise ValueError(f"Symlinked runtime source: {name}")
    if not path.is_file() or root not in path.resolve().parents:
        raise ValueError(f"Missing or escaping runtime source: {name}")
    return path


def _runtime_import_names(node):
    """Collect names from static imports and literal dynamic imports."""
    modules = []
    if isinstance(node, ast.Import):
        modules = [alias.name for alias in node.names]
    elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
        modules = [
            node.module,
            *(node.module + "." + alias.name for alias in node.names),
        ]
    elif (
        isinstance(node, ast.Call)
        and node.args
        and isinstance(node.args[0], ast.Constant)
    ):
        function = node.func
        if (
            isinstance(function, ast.Attribute) and function.attr == "import_module"
        ) or (isinstance(function, ast.Name) and function.id == "__import__"):
            if isinstance(node.args[0].value, str):
                modules = [node.args[0].value]
    return modules


def _queue_package_ancestors(repo, relative, found, pending):
    parts = Path(relative).parts[:-1]
    for depth in range(1, len(parts) + 1):
        init_rel = "/".join((*parts[:depth], "__init__.py"))
        if (repo / init_rel).is_file() and init_rel not in found:
            pending.append(init_rel)


# Scripts loaded dynamically via importlib.util.spec_from_file_location from REPO_ROOT/scripts/
# (by managed_change_validation.py, check_call_invariants.py, and prepare_context_runtime.py).
DYNAMIC_RUNTIME_SCRIPTS = (
    "scripts/check_mcp_schema_safety.py",
    "scripts/shield_dependency_guard.py",
    "scripts/shield_migration_guard.py",
    "scripts/shield_negative_invariants.py",
    "scripts/shield_route_auth.py",
    "scripts/shield_shell_injection.py",
    "scripts/shield_socket_guard.py",
)


def code_closure(repo):
    pending = list(ENTRIES)
    for dynamic_script in DYNAMIC_RUNTIME_SCRIPTS:
        if (repo / dynamic_script).is_file() and dynamic_script not in pending:
            pending.append(dynamic_script)
    found = {}
    while pending:
        name = pending.pop()
        if name in found:
            continue
        path = safe_file(repo, name)
        raw = path.read_bytes()
        found[name] = raw
        _queue_package_ancestors(repo, name, found, pending)
        tree = ast.parse(raw, filename=name)
        for node in ast.walk(tree):
            for module in _runtime_import_names(node):
                base = module.replace(".", "/")
                for candidate in (base + ".py", base + "/__init__.py"):
                    if (repo / candidate).is_file() and candidate not in found:
                        pending.append(candidate)
    # These are executable contracts/presets, never a repository's captured data.
    assets = [*repo.glob("*_contract.json"), repo / "context_controller_presets.json"]
    for path in assets:
        path = safe_file(repo, path.name)
        raw = path.read_bytes()
        json.loads(raw)
        found[path.name] = raw
    return found


def _read_runtime_file(path, maximum):
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    with os.fdopen(os.open(path, flags), "rb") as stream:
        before = os.fstat(stream.fileno())
        if not stat.S_ISREG(before.st_mode) or before.st_size > maximum:
            raise ValueError(f"Runtime file identity mismatch: {path.name}")
        data = stream.read(maximum + 1)
        after = os.fstat(stream.fileno())
        if len(data) > maximum or (
            before.st_size,
            before.st_mtime_ns,
        ) != (after.st_size, after.st_mtime_ns):
            raise ValueError(f"Runtime file identity mismatch: {path.name}")
    return data


_VERIFIED_RUNTIME_RECEIPTS: dict[tuple[str, int, int], str] = {}


def get_verified_runtime_receipt(
    root_str: str, manifest_mtime_ns: int, manifest_size: int
) -> str | None:
    """Return runtime_id already SHA-256 verified in this exact Python process."""
    return _VERIFIED_RUNTIME_RECEIPTS.get((root_str, manifest_mtime_ns, manifest_size))


def _record_verified_runtime_receipt(root: Path, runtime_id: str) -> None:
    try:
        st = (root / MANIFEST).stat()
    except OSError:
        return
    if len(_VERIFIED_RUNTIME_RECEIPTS) >= 8:
        _VERIFIED_RUNTIME_RECEIPTS.clear()
    _VERIFIED_RUNTIME_RECEIPTS[(str(root), st.st_mtime_ns, st.st_size)] = runtime_id


def _verify_runtime(root, expected_runtime_id):
    root = Path(root).resolve(strict=True)
    manifest = json.loads(
        _read_runtime_file(safe_file(root, MANIFEST), MAX_MANIFEST_BYTES)
    )
    if (
        not isinstance(manifest, dict)
        or manifest.get("schema") != 1
        or not isinstance(manifest.get("entries"), list)
        or not isinstance(manifest.get("files"), dict)
        or len(manifest["files"]) > MAX_RUNTIME_MEMBERS
    ):
        raise ValueError("Invalid runtime manifest schema")
    identity = {key: manifest[key] for key in ("schema", "entries", "files")}
    runtime_id = sha(encoded(identity))
    if manifest.get("runtime_id") != runtime_id or (
        expected_runtime_id is not None and runtime_id != expected_runtime_id
    ):
        raise ValueError("Runtime manifest identity mismatch")
    files = manifest["files"]
    expected = set(files) | {MANIFEST}
    entries = list(itertools.islice(root.rglob("*"), MAX_RUNTIME_MEMBERS + 1))
    if len(entries) > MAX_RUNTIME_MEMBERS:
        raise ValueError("Runtime closure exceeds its member limit")
    if any(path.is_symlink() for path in entries):
        raise ValueError("Symlinked runtime closure")
    actual = {p.relative_to(root).as_posix() for p in entries if not p.is_dir()}
    if actual != expected:
        raise ValueError("Runtime closure has missing or unmanifested files")
    for name, record in files.items():
        size = record.get("bytes") if isinstance(record, dict) else None
        if type(size) is not int or not 0 <= size <= MAX_RUNTIME_MEMBER_BYTES:
            raise ValueError(f"Invalid runtime file size: {name}")
        data = _read_runtime_file(safe_file(root, name), size)
        if len(data) != size or sha(data) != record.get("sha256"):
            raise ValueError(f"Runtime file identity mismatch: {name}")
    _record_verified_runtime_receipt(root, runtime_id)
    return {
        "runtime_id": runtime_id,
        "root": str(root),
        "files": len(files),
        "verified": True,
    }, files


def verify(root, *, expected_runtime_id=None):
    return _verify_runtime(root, expected_runtime_id)[0]


def _profile_hook_options(
    host, allow_pre_invocation, antigravity_cli_data_root, antigravity_desktop_data_root
):
    """Freeze exact Antigravity transcript roots supplied by the registrar."""
    options, roots = [], set()
    if allow_pre_invocation:
        if host != "antigravity":
            raise ValueError("PreInvocation context requires the Antigravity host")
        options.append("--allow-pre-invocation")
    for surface, root in (
        ("cli", antigravity_cli_data_root),
        ("desktop", antigravity_desktop_data_root),
    ):
        if root is None:
            continue
        if host != "antigravity":
            raise ValueError(
                "Antigravity transcript roots require the Antigravity host"
            )
        root = Path(root)
        if root.anchor != "/" or len(root.parts) == 1 or ".." in root.parts:
            raise ValueError("Use an absolute Antigravity profile path")
        if root in roots:
            raise ValueError(
                "Antigravity CLI and desktop transcript roots must be distinct"
            )
        roots.add(root)
        options.extend((f"--antigravity-{surface}-data-root", str(root)))
    return options


def hook_argv(
    runtime,
    repo,
    host,
    *,
    antigravity_cli_data_root=None,
    antigravity_desktop_data_root=None,
    allow_pre_invocation=False,
    compact_source_snapshot=None,
    adaptive_lod=None,
):
    """Produce an exact command for a separately reviewed host registration."""
    if not sys.platform.startswith("linux"):
        raise ValueError("The startup hook launcher requires Linux")
    runtime = Path(runtime).resolve(strict=True)
    repo = Path(repo).resolve(strict=True)
    if host not in {"codex", "antigravity", "claude_code"}:
        raise ValueError("Unsupported startup hook host")
    if (
        compact_source_snapshot is not None
        and type(compact_source_snapshot) is not bool
    ):
        raise ValueError("Compact source snapshot selection must be boolean")
    if adaptive_lod is not None and type(adaptive_lod) is not bool:
        raise ValueError("Adaptive LOD selection must be boolean")
    options = _profile_hook_options(
        host,
        allow_pre_invocation,
        antigravity_cli_data_root,
        antigravity_desktop_data_root,
    )
    verified, files = _verify_runtime(runtime, None)
    if (
        host == "claude_code"
        and b'"claude_code"' not in (runtime / HOOK_ADAPTER).read_bytes()
    ):
        # An older adapter rejects this host with exit code 2, which Claude Code
        # would treat as an instruction to block every prompt.
        raise ValueError("This sealed runtime predates Claude Code startup context")
    policy = files.get(SNAPSHOT_POLICY)
    if policy is not None and policy != {
        "sha256": sha(COMPACT_POLICY),
        "bytes": len(COMPACT_POLICY),
    }:
        raise ValueError("Unsupported sealed source snapshot policy")
    compact = (
        policy is not None
        if compact_source_snapshot is None
        else compact_source_snapshot
    )
    if compact:
        options.append("--compact-source-snapshot")
    lod_policy = files.get(ADAPTIVE_LOD_POLICY)
    if lod_policy is not None and lod_policy != {
        "sha256": sha(ADAPTIVE_LOD_POLICY_BYTES),
        "bytes": len(ADAPTIVE_LOD_POLICY_BYTES),
    }:
        raise ValueError("Unsupported sealed adaptive LOD policy")
    use_adaptive_lod = lod_policy is not None if adaptive_lod is None else adaptive_lod
    if use_adaptive_lod:
        options.append("--adaptive-lod")
    return [
        str(Path(sys.executable).resolve()),
        "-I",
        "-S",
        "-B",
        "-c",
        CLAUDE_HOOK_LAUNCHER if host == "claude_code" else HOOK_LAUNCHER,
        str(runtime / HOOK_ADAPTER),
        files[HOOK_ADAPTER]["sha256"],
        str(runtime / HOOK_VERIFIER),
        files[HOOK_VERIFIER]["sha256"],
        host,
        str(repo),
        str(runtime),
        verified["runtime_id"],
        *options,
    ]


def _snapshot_policy_members(compact):
    if type(compact) is not bool:
        raise ValueError("Compact source snapshot selection must be boolean")
    return {SNAPSHOT_POLICY: COMPACT_POLICY} if compact else {}


def _adaptive_lod_policy_members(adaptive_lod):
    if type(adaptive_lod) is not bool:
        raise ValueError("Adaptive LOD selection must be boolean")
    return {ADAPTIVE_LOD_POLICY: ADAPTIVE_LOD_POLICY_BYTES} if adaptive_lod else {}


def _verify_native_schema_gate(repo: Path, native: Path, native_bytes: bytes) -> None:
    schema_gate = repo / "scripts" / "check_mcp_schema_safety.py"
    if not native_bytes.startswith(b"\x7fELF") or not schema_gate.is_file():
        return
    import importlib.util

    spec = importlib.util.spec_from_file_location(
        "_anisguard_schema_safety_gate", schema_gate
    )
    if spec and spec.loader:
        gate = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(gate)
        report = gate.verify_native_mcp_schemas(native, repo)
        if not report.get("passed"):
            raise ValueError(
                "Candidate native MCP schema failed ReDoS safety gate: "
                + json.dumps(report.get("findings", []))
            )


def prepare(
    repo,
    native,
    destination,
    *,
    compact_source_snapshot=False,
    adaptive_lod=False,
):
    snapshot_members = _snapshot_policy_members(compact_source_snapshot)
    lod_members = _adaptive_lod_policy_members(adaptive_lod)
    repo = Path(repo).resolve(strict=True)
    native = Path(native).resolve(strict=True)
    destination = Path(destination)
    if (
        not destination.is_absolute()
        or destination.exists()
        or destination.is_symlink()
    ):
        raise ValueError("Use a new absolute destination")
    allowed_roots = (repo / "runtime" / "releases", repo / ".codex" / "recovery")
    resolved_destination = destination.resolve()
    if (
        not any(root in resolved_destination.parents for root in allowed_roots)
        or resolved_destination != destination
    ):
        raise ValueError(
            "Runtime destination must be inside this repository's "
            "runtime/releases or .codex/recovery"
        )
    if not native.is_file() or not os.access(native, os.X_OK):
        raise ValueError("Candidate native must be an executable regular file")
    payload = code_closure(repo)
    native_bytes = native.read_bytes()
    _verify_native_schema_gate(repo, native, native_bytes)
    payload["gem-core"] = native_bytes
    payload.update(snapshot_members)
    payload.update(lod_members)
    files = {
        name: {"sha256": sha(raw), "bytes": len(raw)}
        for name, raw in sorted(payload.items())
    }
    identity = {"schema": 1, "entries": list(ENTRIES), "files": files}
    manifest = {
        **identity,
        "runtime_id": sha(encoded(identity)),
        "source_repo": str(repo),
        "native_source": str(native),
        "python_observed": {
            "executable": sys.executable,
            "version": platform.python_version(),
        },
        "data_policy": (
            "Writable state stays in the explicit caller repository; "
            "no memory or captured data copied."
        ),
    }
    destination.parent.mkdir(parents=True, exist_ok=True)
    stage = Path(tempfile.mkdtemp(prefix=".context-runtime-", dir=destination.parent))
    try:
        for name, raw in payload.items():
            target = stage / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(raw)
            target.chmod(0o555 if name == "gem-core" else 0o444)
        (stage / MANIFEST).write_text(json.dumps(manifest, indent=2) + "\n")
        (stage / MANIFEST).chmod(0o444)
        # Refuse a source that moved while the complete closure was copied.
        current = code_closure(repo)
        if (
            current
            != {
                k: v
                for k, v in payload.items()
                if k not in {"gem-core", SNAPSHOT_POLICY, ADAPTIVE_LOD_POLICY}
            }
            or native.read_bytes() != native_bytes
        ):
            raise ValueError("Runtime source changed during preparation")
        verify(stage)
        os.replace(stage, destination)
        for directory in sorted(
            (p for p in destination.rglob("*") if p.is_dir()), reverse=True
        ):
            directory.chmod(0o555)
        destination.chmod(0o555)
    except BaseException:
        if stage.exists():
            shutil.rmtree(stage)
        raise
    return verify(destination)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    build = commands.add_parser("prepare")
    build.add_argument("--repo", required=True)
    build.add_argument("--native", required=True)
    build.add_argument("--destination", required=True)
    build.add_argument("--compact-source-snapshot", action="store_true")
    build.add_argument("--adaptive-lod", action="store_true")
    check = commands.add_parser("verify")
    check.add_argument("--runtime", required=True)
    args = parser.parse_args()
    result = (
        verify(args.runtime)
        if args.command == "verify"
        else prepare(
            args.repo,
            args.native,
            args.destination,
            compact_source_snapshot=args.compact_source_snapshot,
            adaptive_lod=args.adaptive_lod,
        )
    )
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
