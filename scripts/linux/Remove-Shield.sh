#!/bin/bash
# Original reviewed plans bind file removal and a separate scheduler receipt.
set -eu
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
if [ "$(basename "$SCRIPT_DIR")" = "linux" ] && [ "$(basename "$(dirname "$SCRIPT_DIR")")" = "scripts" ] && [ -f "$SCRIPT_DIR/../../server.py" ]; then
  SCRIPT_DIR="$(cd -- "$SCRIPT_DIR/../.." && pwd -P)"
fi
read -r -d '' PYTHON_SOURCE <<'PY_DRIVER' || true
import argparse
import hashlib
import json
import os
import re
import stat
import sys
import tempfile
import tomllib
import uuid
from datetime import timedelta
from pathlib import Path

RUNTIME = Path(sys.argv.pop(1)).resolve(strict=True)
sys.path.insert(0, str(RUNTIME))
from anisguard.platform import hook_harnesses  # noqa: E402 -- fixed runtime import
from anisguard.platform import scheduler_transaction as scheduler  # noqa: E402 -- fixed runtime import

RECOVERY = ".anisguard-deactivation-recovery"
REVIEW_DIR = ".anisguard/scheduler-reviews-v1"
REVIEW_OWNER = "anisguard-cli-review-v1"
RECEIPT_OWNER = "anisguard-deactivation-receipt-v1"
MAX_JSON = 512 * 1024
MAX_REVIEWS = 128
RECENT_RECEIPT = None
MACHINE = "--review-stdin" in sys.argv[1:]
ACTION = "unknown"
FIELDS = {
    "generated_by",
    "schema_version",
    "kind",
    "runtime",
    "root",
    "user_root",
    "user_identity",
    "repos",
    "files",
    "scheduler_plan",
    "source_receipt",
    "source_receipt_hash",
    "sources",
    "created_at",
    "valid_until",
    "preview_id",
    "payload_hash",
    "sweep_strays",
}
MANIFESTS = (
    "package.json",
    "requirements.txt",
    "pyproject.toml",
    "Cargo.toml",
    "go.mod",
    "composer.json",
    "Gemfile",
    "pom.xml",
    "build.gradle",
)
SKIP = {
    "node_modules",
    "dist",
    "build",
    "out",
    "bin",
    "obj",
    "target",
    "vendor",
    "venv",
    "__pycache__",
    "webview",
    "webview-ui",
    "AppData",
    "Temp",
    "tmp",
    "Windows",
    "Program Files",
    "Program Files (x86)",
    "ProgramData",
    "archive",
    "bower_components",
}
BLOCKS = (
    ("AGENTS.md", "<!-- ANISGUARD:BEGIN -->", "<!-- ANISGUARD:END -->"),
    (".agents/AGENTS.md", "<!-- ANISGUARD:BEGIN -->", "<!-- ANISGUARD:END -->"),
    ("CLAUDE.md", "<!-- ANISGUARD:CLAUDE:BEGIN -->", "<!-- ANISGUARD:CLAUDE:END -->"),
    (
        ".copilotignore",
        "# ANISGUARD:COPILOTIGNORE:BEGIN",
        "# ANISGUARD:COPILOTIGNORE:END",
    ),
    (".aiexclude", "# ANISGUARD:AIEXCLUDE:BEGIN", "# ANISGUARD:AIEXCLUDE:END"),
)
CLIENT_FILES = (
    ".agents/mcp_config.json",
    ".mcp.json",
    ".claude/settings.local.json",
    ".codex/config.toml",
    ".codex/hooks.json",
    ".agents/hooks.json",
)
CODEX_BLOCK = ("# BEGIN ANISGUARD MANAGED MCP", "# END ANISGUARD MANAGED MCP")
MANAGED_FILES = (*(block[0] for block in BLOCKS), *CLIENT_FILES)
MAX_FILES = 32 * len(MANAGED_FILES)


def sha(data):
    return None if data is None else hashlib.sha256(data).hexdigest()


def encoded(value):
    try:
        raw = (
            json.dumps(
                value,
                sort_keys=True,
                separators=(",", ":"),
                ensure_ascii=False,
                allow_nan=False,
            )
            + "\n"
        ).encode("utf-8")
    except (ValueError, TypeError, UnicodeError, RecursionError) as exc:
        raise ValueError("Invalid bounded review JSON") from exc
    if len(raw) > MAX_JSON:
        raise ValueError("Review JSON exceeds its byte bound")
    return raw


def unique_object(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError("Ambiguous duplicate JSON key")
        obj[key] = value
    return obj


def parse_json(raw):
    if len(raw) > MAX_JSON:
        raise ValueError("Review JSON exceeds its byte bound")
    # Scan nesting before parsing; quoted brackets do not count.
    quoted = escaped = False
    depth = 0
    for byte in raw:
        if quoted:
            if escaped:
                escaped = False
            elif byte == 92:
                escaped = True
            elif byte == 34:
                quoted = False
        elif byte == 34:
            quoted = True
        elif byte in (123, 91):
            depth += 1
            if depth > 96:
                raise ValueError("Review JSON exceeds its depth bound")
        elif byte in (125, 93):
            depth -= 1

    def constant(value):
        raise ValueError("Nonfinite JSON refused")

    try:
        return json.loads(
            raw.decode("utf-8"),
            object_pairs_hook=unique_object,
            parse_constant=constant,
        )
    except (ValueError, UnicodeError, RecursionError) as exc:
        raise ValueError("Invalid strict review JSON") from exc


def emit(public, private=None):
    value = (
        {
            "packet_kind": "anisguard_deactivation_review",
            "schema_version": 1,
            "success": public.get("success") is True,
            "action": ACTION,
            "public": public,
            "private_plan": private,
        }
        if MACHINE
        else public
    )
    sys.stdout.buffer.write(
        (b"" if MACHINE else b"[DEACTIVATION_RESULT] ") + encoded(value)
    )
    sys.stdout.buffer.flush()


def safe(path, root=None):
    path = scheduler._path(path)
    if root is not None and not path.is_relative_to(root):
        raise ValueError("Outside the reviewed target")
    return path


def read(path, root):
    path = safe(path, root)
    return scheduler._read(path, scheduler.MAX_SOURCE_BYTES) if path.exists() else None


def atomic(path, payload, mode=0o600, expected=None):
    path = safe(path)
    if expected is not None and stat.S_IMODE(path.stat().st_mode) != mode:
        raise ValueError("Target mode drifted before atomic replacement")
    if read(path, path.parent) != expected:
        raise ValueError("Target drifted before atomic replacement")
    fd, temporary = tempfile.mkstemp(prefix=".anisguard-deactivate-", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(temporary, mode)
        safe(path)
        if expected is not None and stat.S_IMODE(path.stat().st_mode) != mode:
            raise ValueError("Target mode drifted during atomic replacement")
        if read(path, path.parent) != expected:
            raise ValueError("Target drifted during atomic replacement")
        if expected is None:
            os.link(temporary, path)
        else:
            os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def save_receipt(directory, receipt, expected):
    atomic(directory / "receipt.json", encoded(receipt), expected=expected)
    return encoded(receipt)


def sources():
    from anisguard.paths import resolve_runtime_script

    return {
        name: sha(
            scheduler._read(
                resolve_runtime_script(RUNTIME, name), scheduler.MAX_SOURCE_BYTES
            )
        )
        for name in (
            "Enable-AutoShield.sh",
            "Remove-Shield.sh",
            "anisguard/platform/scheduler_transaction.py",
            "anisguard/platform/deployment_transaction.py",
            "anisguard/platform/hook_harnesses.py",
            "working_set.py",
        )
    }


def digest(value):
    return sha(encoded(value))


def identity(value):
    fixed = {
        key: value[key]
        for key in (
            "kind",
            "runtime",
            "root",
            "user_root",
            "user_identity",
            "repos",
            "files",
            "source_receipt",
            "source_receipt_hash",
            "sources",
            "sweep_strays",
        )
    }
    fixed["scheduler_preview_id"] = (
        None
        if value["scheduler_plan"] is None
        else value["scheduler_plan"]["preview_id"]
    )
    return digest(fixed)


def record_for(
    kind, root, home, selected, files, schedule=None, receipt=None, sweep_strays=False
):
    now = scheduler._now()
    value = {
        "generated_by": REVIEW_OWNER,
        "schema_version": 1,
        "kind": kind,
        "runtime": str(RUNTIME),
        "root": str(root),
        "user_root": str(home),
        "user_identity": scheduler._identity(),
        "repos": [str(p) for p in selected],
        "files": files,
        "scheduler_plan": schedule,
        "source_receipt": None if receipt is None else str(receipt),
        "source_receipt_hash": None
        if receipt is None
        else sha(read(receipt / "receipt.json", receipt)),
        "sweep_strays": sweep_strays,
        "sources": sources(),
        "created_at": scheduler._stamp(now)
        if schedule is None
        else schedule["created_at"],
        "valid_until": scheduler._stamp(now + timedelta(seconds=600))
        if schedule is None
        else schedule["valid_until"],
    }
    value["preview_id"] = identity(value)
    value["payload_hash"] = digest(value)
    encoded(value)
    return value


def review_path(value, home):
    path = safe(value)
    base = safe(home / REVIEW_DIR)
    if path.parent != base or not re.fullmatch(r"[a-f0-9]{32}\.json", path.name):
        raise ValueError(
            "Private review requires the exact user scheduler-reviews-v1 namespace"
        )
    return path, base


def store_review(path, value, home):
    path, base = review_path(path, home)
    if base.exists() and (
        not base.is_dir()
        or base.stat().st_uid != os.getuid()
        or base.stat().st_mode & 0o077
    ):
        raise ValueError("Private review directory ownership or permissions unverified")
    if base.exists() and len(list(base.iterdir())) >= MAX_REVIEWS:
        raise ValueError("Review capacity reached; historical records preserved")
    base.mkdir(parents=True, exist_ok=True, mode=0o700)
    body = dict(value)
    body.pop("generated_by")
    raw = ('{"generated_by":"' + REVIEW_OWNER + '",\n').encode() + encoded(body)[1:]
    scheduler._create(path, raw)
    return str(path)


def load_review(value, home):
    path, _ = review_path(value, home)
    info = path.stat(follow_symlinks=False)
    if info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise ValueError("Private review permissions unverified")
    raw = scheduler._read(path, MAX_JSON)
    if not raw.startswith(('{"generated_by":"' + REVIEW_OWNER + '",\n').encode()):
        raise ValueError("Unknown private review collision preserved")
    return parse_json(raw)


def validate_record(value, expected, root, home):
    if (
        not isinstance(value, dict)
        or set(value) != FIELDS
        or value["generated_by"] != REVIEW_OWNER
        or type(value["schema_version"]) is not int
        or value["schema_version"] != 1
        or value["kind"] not in ("deactivation", "file_reverse")
    ):
        raise ValueError("Unknown helper review schema")
    if (
        value["runtime"] != str(RUNTIME)
        or value["root"] != str(root)
        or value["user_root"] != str(home)
        or value["user_identity"] != scheduler._identity()
    ):
        raise ValueError("Review scope differs from this caller")
    if (
        not isinstance(value["repos"], list)
        or not 1 <= len(value["repos"]) <= 32
        or len(set(value["repos"])) != len(value["repos"])
    ):
        raise ValueError("Invalid reviewed repository scope")
    if type(value["sweep_strays"]) is not bool:
        raise ValueError("Stray audit preference must be boolean")
    selected = [safe(p, root) for p in value["repos"]]
    if any(not p.is_dir() for p in selected):
        raise ValueError("Reviewed repository unavailable")
    allowed = {str(p / name) for p in selected for name in MANAGED_FILES}
    if not isinstance(value["files"], list) or len(value["files"]) > MAX_FILES:
        raise ValueError("Invalid reviewed file list")
    seen = set()
    for item in value["files"]:
        if (
            not isinstance(item, dict)
            or set(item) != {"path", "pre_hash", "post_hash", "mode", "changed"}
            or item["path"] not in allowed
            or item["path"] in seen
            or type(item["changed"]) is not bool
        ):
            raise ValueError("Invalid or duplicate reviewed file target")
        seen.add(item["path"])
        for key in ("pre_hash", "post_hash"):
            if item[key] is not None and (
                not isinstance(item[key], str)
                or not re.fullmatch(r"[a-f0-9]{64}", item[key])
            ):
                raise ValueError("Invalid reviewed file hash")
        if item["mode"] is not None and (
            type(item["mode"]) is not int or not 0 <= item["mode"] <= 0o777
        ):
            raise ValueError("Invalid reviewed file mode")
    if (
        expected != value["preview_id"]
        or value["preview_id"] != identity(value)
        or value["payload_hash"]
        != digest({k: v for k, v in value.items() if k != "payload_hash"})
    ):
        raise ValueError("Exact original helper review acknowledgement required")
    now = scheduler._now()
    created, until = (
        scheduler._time(value["created_at"]),
        scheduler._time(value["valid_until"]),
    )
    if until - created != timedelta(seconds=600) or now < created or now >= until:
        raise ValueError("Original helper review expired; issue a new preview")
    if sources() != value["sources"]:
        raise ValueError("Helper source changed after review")
    if value["kind"] == "deactivation":
        plan = value["scheduler_plan"]
        if (
            not isinstance(plan, dict)
            or plan.get("enable") is not False
            or any(
                plan.get(k) != value[k]
                for k in (
                    "runtime",
                    "user_root",
                    "user_identity",
                    "created_at",
                    "valid_until",
                )
            )
            or value["source_receipt"] is not None
            or value["source_receipt_hash"] is not None
        ):
            raise ValueError("Original disable plan scope or issuance drifted")
        scheduled_root, scheduled_repos = schedule_scope(
            plan["before"], home, root, selected
        )
        if plan.get("root") != str(scheduled_root) or plan.get("repos") != [
            str(p) for p in scheduled_repos
        ]:
            raise ValueError(
                "Original disable plan differs from validated ownership scope"
            )
    else:
        if value["scheduler_plan"] is not None:
            raise ValueError("File undo cannot include a scheduler operation")
        directory = receipt_directory(value["source_receipt"], root)
        if (
            sha(read(directory / "receipt.json", directory))
            != value["source_receipt_hash"]
        ):
            raise ValueError("Original restoration receipt changed")
    return selected


def is_project(path):
    return (path / ".git").exists() or any(
        (path / name).is_file() for name in MANIFESTS
    )


def projects(root, repo_list, force):
    if repo_list:
        listed = [
            line.strip()
            for line in scheduler._read(safe(repo_list), MAX_JSON)
            .decode("utf-8-sig")
            .splitlines()
            if line.strip()
        ]
        selected = sorted(set(safe(Path(line), root) for line in listed))
        if not selected or any(
            not path.is_dir() or not is_project(path) for path in selected
        ):
            raise ValueError(
                "Selected repositories must be projects inside the target."
            )
        return selected
    if force:
        return [root]
    found = []
    visited = 0
    for directory, children, _ in os.walk(root, followlinks=False):
        visited += 1
        if visited > 4096:
            raise ValueError(
                "Project discovery exceeds its bound; provide an explicit selected list"
            )
        path = Path(directory)
        children[:] = sorted(
            name
            for name in children
            if not name.startswith(".")
            and name not in SKIP
            and not (path / name).is_symlink()
        )
        if is_project(path):
            found.append(safe(path, root))
            if len(found) > 32:
                raise ValueError(
                    "Repository selection exceeds32; provide an explicit selected list"
                )
            children[:] = []
        elif len(path.relative_to(root).parts) >= 6:
            children[:] = []
    if not found:
        raise ValueError(
            "No coding projects found; no files or background schedules changed."
        )
    return sorted(found)


def strip_block(payload, begin, end, path):
    text = payload.decode("utf-8-sig")
    if begin not in text and end not in text:
        return payload
    if text.count(begin) != 1 or text.count(end) != 1:
        raise ValueError(f"Unbalanced or ambiguous managed markers: {path}")
    pattern = re.compile(
        r"(?m)^"
        + re.escape(begin)
        + r"\r?\n[\s\S]*?^"
        + re.escape(end)
        + r"(?:\r?\n|$)"
    )
    updated, count = pattern.subn("", text)
    if count != 1:
        raise ValueError(f"Malformed managed block requires manual review: {path}")
    return (
        b"\xef\xbb\xbf" if payload.startswith(b"\xef\xbb\xbf") else b""
    ) + updated.encode("utf-8")


def is_own_engine(entry):
    """Accept this installation's engine or a sealed release that it made."""
    command, env = Path(str(entry.get("command"))), entry.get("env")
    if command == RUNTIME / "gem-core":
        return True
    return (
        command.name == "gem-core"
        and command.parent.parent == RUNTIME / "runtime/releases"
        and isinstance(env, dict)
        and env.get("ANISGUARD_RUNTIME_ROOT") == str(command.parent)
    )


def json_bytes(config):
    return (json.dumps(config, indent=2, ensure_ascii=False) + "\n").encode("utf-8")


def runs_own_engine(server):
    """Report whether a server entry starts any part of this installation."""
    arguments = server.get("args")
    words = [server.get("command"), *(arguments if isinstance(arguments, list) else ())]
    for word in words:
        path = Path(word) if isinstance(word, str) else Path()
        named = path.name in ("gem-core", "context_controller_host.py")
        root = path.parent if named else path
        if root.parent == RUNTIME / "runtime/releases" or (named and root == RUNTIME):
            return True
    return False


def own_servers(servers):
    """Name the servers that start this installation.

    A server we cannot prove is ours is kept. It must not stop an emergency
    deactivation of everything else.
    """
    return {
        name
        for name, server in servers.items()
        if name.startswith("anisguard")
        and isinstance(server, dict)
        and runs_own_engine(server)
    }


def drop_extra_servers(servers):
    """Remove AnisGuard servers under any name but the standard one."""
    owned = own_servers(servers) - {"anisguard-memory"}
    for name in owned:
        del servers[name]
    return owned


def detach_mcp(payload, project, path):
    config = parse_json(payload.removeprefix(b"\xef\xbb\xbf"))
    if not isinstance(config, dict) or not isinstance(
        config.get("mcpServers", {}), dict
    ):
        raise ValueError(f"Invalid MCP object requires manual review: {path}")
    servers = config.get("mcpServers", {})
    extra = drop_extra_servers(servers)
    if "anisguard-memory" not in servers:
        return json_bytes(config) if extra else payload
    entry = servers["anisguard-memory"]
    if (
        not isinstance(entry, dict)
        or not is_own_engine(entry)
        or entry.get("args") != ["mcp"]
        or entry.get("cwd") != str(project)
        or not isinstance(entry.get("env"), dict)
        or entry["env"].get("ANISGUARD_REPO_ROOT") != str(project)
    ):
        raise ValueError(
            (
                "Unowned anisguard-memory binding preserved; review its command "
                f"and repository scope: {path}"
            )
        )
    del servers["anisguard-memory"]
    return json_bytes(config)


def client_config(payload, path):
    """Parse one client's JSON file, or return None for one that never named us.

    Projects keep these files for their own servers and settings. A broken one must
    not stop an emergency deactivation unless AnisGuard may be inside it.
    """
    raw = payload.removeprefix(b"\xef\xbb\xbf")
    names = (b"anisguard", b"hook_capture.py", b"ordinary_chat_context.py")
    if not any(name in raw.lower() for name in names):
        return None
    config = parse_json(raw)
    if not isinstance(config, dict):
        raise ValueError(f"Invalid client file requires manual review: {path}")
    return config


def detach_claude_server(payload, project, path):
    config = client_config(payload, path)
    servers = (config or {}).get("mcpServers", {})
    if not isinstance(servers, dict):
        raise ValueError(f"Invalid MCP object requires manual review: {path}")
    extra = drop_extra_servers(servers)
    if "anisguard-memory" not in servers:
        return json_bytes(config) if extra else payload
    if not hook_harnesses.is_managed_claude_server(
        servers["anisguard-memory"], project
    ):
        raise ValueError(
            "Unowned anisguard-memory binding preserved; review its command "
            f"and repository scope: {path}"
        )
    del servers["anisguard-memory"]
    return json_bytes(config)


def detach_claude_hooks(payload, project, path):
    config = client_config(payload, path)
    if not config or not hook_harnesses.has_managed_claude_hooks(config, project):
        return payload
    kept = hook_harnesses.merge_claude_hooks(config, {}, project)
    return json_bytes(kept)


def detach_hooks(payload, project, path, remove):
    config = client_config(payload, path)
    kept = remove(config, project) if config else config
    if kept == config:
        return payload
    return json_bytes(kept)


def detach_codex_hooks(payload, project, path):
    return detach_hooks(payload, project, path, hook_harnesses.detach_codex_hooks)


def detach_antigravity_hooks(payload, project, path):
    return detach_hooks(payload, project, path, hook_harnesses.detach_antigravity_hooks)


def codex_header(line):
    """Return the table named by one line, or None for any other line."""
    if not line.lstrip().startswith("["):
        return None
    try:
        table = tomllib.loads(line)
    except tomllib.TOMLDecodeError:
        return None  # silent-fallback-allow: part of a value, not a header
    names = []
    while table:
        name, table = next(iter(table.items()))
        names.append(name)
        table = table[0] if isinstance(table, list) else table
    return (*names, None)


def without_codex_tables(text, owned):
    """Drop whole server tables, keeping comments that introduce the next one."""
    kept, held, dropping = [], [], False
    for line in text.splitlines(keepends=True):
        header = codex_header(line)
        if header is not None:
            kept += held
            held = []
            dropping = header[:1] == ("mcp_servers",) and header[1] in owned
        if not dropping:
            kept.append(line)
        elif not line.strip() or line.lstrip().startswith("#"):
            held.append(line)
        else:
            held = []
    return "".join([*kept, *held])


def detach_codex_servers(payload, project, path):
    if b"anisguard" not in payload.lower():
        return payload
    text = payload.decode("utf-8-sig")
    before = tomllib.loads(text)
    servers = before.get("mcp_servers", {})
    if not isinstance(servers, dict):
        raise ValueError(f"Invalid Codex servers require manual review: {path}")
    # AnisGuard's markers show ownership, even if its folder has since moved.
    unmarked = strip_block(payload, *CODEX_BLOCK, path).decode("utf-8-sig")
    others = tomllib.loads(unmarked).get("mcp_servers", {})
    owned = own_servers(others) | {
        name for name in servers if name.startswith("anisguard") and name not in others
    }
    after = without_codex_tables(unmarked, owned)
    expected = {n: s for n, s in servers.items() if n not in owned}
    # The text edit must have removed those servers and changed nothing else.
    result = tomllib.loads(after)
    if {**result, "mcp_servers": result.get("mcp_servers", {})} != {
        **before,
        "mcp_servers": expected,
    }:
        raise ValueError(f"Codex servers require manual review: {path}")
    if after == text:
        return payload
    bom = b"\xef\xbb\xbf" if payload.startswith(b"\xef\xbb\xbf") else b""
    return bom + after.encode("utf-8")


def detach(relative, payload, project, path):
    """Return a managed file's bytes without anything AnisGuard added."""
    for name, begin, end in BLOCKS:
        if name == relative:
            return strip_block(payload, begin, end, path)
    remove = dict(
        zip(
            CLIENT_FILES,
            (
                detach_mcp,
                detach_claude_server,
                detach_claude_hooks,
                detach_codex_servers,
                detach_codex_hooks,
                detach_antigravity_hooks,
            ),
            strict=True,
        )
    )
    return remove[relative](payload, project, path)


def selected_projects(root, repos=None, repo_list=None, force=False):
    if repos is None:
        selected = projects(root, repo_list, force)
    else:
        if (
            not isinstance(repos, list)
            or not repos
            or len(repos) > 32
            or any(not isinstance(p, str) for p in repos)
        ):
            raise ValueError("A bounded explicit repository list is required")
        selected = sorted(set(safe(p, root) for p in repos))
        if len(selected) != len(repos) or any(
            not p.is_dir() or not is_project(p) for p in selected
        ):
            raise ValueError(
                "Selected repositories must be distinct projects inside the target"
            )
    if len(selected) > 32:
        raise ValueError(
            "Repository selection exceeds32; select an explicit bounded subset"
        )
    return selected


def file_plan(root, selected):
    snapshots, changes = [], []
    total = 0
    for project in selected:
        for relative in MANAGED_FILES:
            path = project / relative
            if relative in CLIENT_FILES[1:] and (
                path.is_symlink() or path.parent.is_symlink()
            ):
                # Shared client settings. AnisGuard never writes through a link, so
                # they cannot hold its entries and must not stop deactivation.
                continue
            before = read(path, root)
            total += len(before or b"")
            if total > 64 * 1024 * 1024:
                raise ValueError("Selected source bytes exceed the bounded plan")
            after = None if before is None else detach(relative, before, project, path)
            mode = None if before is None else stat.S_IMODE(path.stat().st_mode)
            item = {
                "path": str(path),
                "pre_hash": sha(before),
                "post_hash": sha(after),
                "mode": mode,
                "changed": before != after,
            }
            snapshots.append(item)
            if before != after:
                if not mode & 0o222 or not path.parent.stat().st_mode & 0o222:
                    raise ValueError("Read-only target requires manual review")
                changes.append({**item, "before": before, "after": after})
    return snapshots, changes


def public_preview(value):
    result = {
        "success": True,
        "schema_version": 1,
        "root": value["root"],
        "user_root": value["user_root"],
        "preview": True,
        "preview_id": value["preview_id"],
        "valid_until": value["valid_until"],
        "repos": value["repos"],
        "files": value["files"],
        "changed_files": sum(i["changed"] for i in value["files"]),
        "deactivated": False,
        "files_applied": False,
        "scheduler_applied": False,
        "outcome": "preview",
        "recovery_scope": "repository files only",
        "schedule_scope": "current user; separate scheduler receipt",
        "client_processes": "not terminated",
        "unmanaged_bindings": "preserved",
        "side_effects": "none",
        "real_os_acceptance": False,
    }
    result["sweep_strays"] = value["sweep_strays"]
    result["stray_audit"] = (
        audit(Path(value["root"]))
        if value["sweep_strays"]
        else {"requested": False, "artifacts": [], "deleted": False}
    )
    if value["kind"] == "deactivation":
        result["scheduler"] = scheduler.public_preview(value["scheduler_plan"])
    else:
        result.update(
            source_receipt=value["source_receipt"],
            schedule_restoration="not included; separately review schedulerUndo",
            schedulerUndo=scheduler_undo(
                load_receipt(Path(value["source_receipt"]), Path(value["root"]))[0]
            ),
        )
    return result


def schedule_scope(state, home, root, selected):
    scheduler._validate_snapshot(state, home)
    owner = scheduler._ownership_check(state, home)
    if owner is None:
        return root, selected
    scheduled_root = scheduler._path(owner["root"], directory=True)
    path = home / scheduler.BASE / "runs" / owner["run_id"] / "manifest.json"
    raw = scheduler._read(path)
    if sha(raw) != owner["manifest_hash"]:
        raise ValueError(
            "Owned manifest unavailable or drifted; schedule scope unverified"
        )
    manifest = scheduler._parse(raw)
    scheduler._validate_manifest(manifest)
    if any(
        manifest.get(key) != owner[key]
        for key in ("root", "runtime", "user_root", "user_identity", "run_id")
    ):
        raise ValueError("Owned scheduler manifest scope differs from ownership")
    return scheduled_root, [
        scheduler._path(p, directory=True) for p in manifest["repos"]
    ]


def preview(root, home, selected, sweep_strays=False):
    files, _ = file_plan(root, selected)
    state = scheduler._snapshot(home, scheduler.LinuxTransport())
    scheduled_root, scheduled_repos = schedule_scope(state, home, root, selected)
    schedule = scheduler.prepare(
        scheduled_root, scheduled_repos, {}, RUNTIME, home, enable=False
    )
    if schedule["before_hash"] != scheduler._digest(state):
        raise ValueError(
            "Scheduler state changed while preparing the exact scope review"
        )
    if (
        any(item["changed"] for item in files)
        or schedule["before"]["ownership"]["sha256"] is not None
    ):
        recovery_base(root, create=False)
    return record_for(
        "deactivation", root, home, selected, files, schedule, sweep_strays=sweep_strays
    )


def assert_unchanged(root, snapshots):
    for item in snapshots:
        path = safe(item["path"], root)
        current = read(path, root)
        mode = None if current is None else stat.S_IMODE(path.stat().st_mode)
        if sha(current) != item["pre_hash"] or mode != item["mode"]:
            raise ValueError("Target bytes or mode drifted after preview")


def receipt_directory(value, root):
    directory = safe(value, root)
    if (
        directory.parent != root / RECOVERY
        or not re.fullmatch(r"[a-f0-9]{32}", directory.name)
        or not directory.is_dir()
    ):
        raise ValueError("Receipt escaped the original deactivation recovery scope")
    return directory


def scheduler_undo(receipt):
    link = receipt.get("scheduler_followup")
    if link is None:
        return None
    checked = scheduler.files._scheduler_link(link, scheduler._path(link.get("root")))
    scope = receipt.get("scheduler_scope")
    if (
        not isinstance(scope, dict)
        or set(scope) != {"root", "repos", "user_root", "before_hash"}
        or scope["root"] != checked["root"]
        or scope["user_root"] != checked["user_root"]
        or not isinstance(scope["before_hash"], str)
        or not re.fullmatch(r"[a-f0-9]{64}", scope["before_hash"])
    ):
        raise ValueError("Separate scheduler scope is missing or inconsistent")
    if (
        not isinstance(scope["repos"], list)
        or not 1 <= len(scope["repos"]) <= 32
        or any(
            not scheduler._path(p).is_relative_to(Path(scope["root"]))
            for p in scope["repos"]
        )
    ):
        raise ValueError("Separate scheduler repository scope is invalid")
    return {
        "root": checked["root"],
        "user_root": checked["user_root"],
        "receipt_dir": checked["receipt_dir"],
        "state": checked["state"],
        "separate_review_required": True,
        "files_restore_schedules": False,
    }


def load_receipt(directory, root):
    directory = receipt_directory(directory, root)
    raw = read(directory / "receipt.json", directory)
    value = parse_json(raw or b"")
    required = {"schema", "operation", "state", "target", "preview_id", "files"}
    allowed = required | {
        "generated_by",
        "scheduler_followup",
        "scheduler_scope",
        "reason",
        "scheduler_outcome",
    }
    if (
        not isinstance(value, dict)
        or not required <= set(value) <= allowed
        or type(value["schema"]) is not int
        or value["schema"] != 1
        or value["operation"] != "deactivate"
        or value["target"] != str(root)
        or value["state"] not in ("pending", "applied", "failed", "reversed")
        or value.get("generated_by") != RECEIPT_OWNER
    ):
        raise ValueError("Unknown deactivation receipt preserved")
    if (
        not isinstance(value["files"], list)
        or len(value["files"]) > MAX_FILES
        or not isinstance(value["preview_id"], str)
        or not re.fullmatch(r"[a-f0-9]{64}", value["preview_id"])
    ):
        raise ValueError("Invalid deactivation receipt bounds")
    seen = set()
    for i, item in enumerate(value["files"]):
        fields = {
            "path",
            "pre_hash",
            "post_hash",
            "mode",
            "before_payload",
            "after_payload",
        }
        if (
            not isinstance(item, dict)
            or set(item) != fields
            or item["path"] in seen
            or item["before_payload"] != f"{i}.before"
            or item["after_payload"] != f"{i}.after"
            or type(item["mode"]) is not int
            or not 0 <= item["mode"] <= 0o777
        ):
            raise ValueError("Invalid deactivation recovery file record")
        path = safe(item["path"], root)
        if not any(str(path).endswith("/" + name) for name in MANAGED_FILES):
            raise ValueError(
                "Recovery target is not a managed instruction or binding file"
            )
        seen.add(item["path"])
        for key in ("pre_hash", "post_hash"):
            if not isinstance(item[key], str) or not re.fullmatch(
                r"[a-f0-9]{64}", item[key]
            ):
                raise ValueError("Invalid recovery hash")
        for payload, key in (
            ("before_payload", "pre_hash"),
            ("after_payload", "post_hash"),
        ):
            if sha(read(directory / item[payload], directory)) != item[key]:
                raise ValueError("Recovery payload hash mismatch")
    scheduler_undo(value)
    return value, raw


def reverse_files(root, directory):
    receipt, _ = load_receipt(directory, root)
    link = receipt.get("scheduler_followup")
    if link is not None and link["state"] == "pending":
        raise ValueError(
            "Scheduler work pending/unknown; inspect before file-only restoration"
        )
    restore, selected = [], set()
    for item in receipt["files"]:
        path = safe(item["path"], root)
        nested = path.parent.name in (".agents", ".claude", ".codex")
        project = path.parent.parent if nested else path.parent
        selected.add(project)
        current = read(path, root)
        current_hash = sha(current)
        if current_hash not in (item["pre_hash"], item["post_hash"]):
            raise ValueError("Target drifted after deactivation; file undo refused")
        mode = None if current is None else stat.S_IMODE(path.stat().st_mode)
        if mode != item["mode"]:
            raise ValueError("Target mode drifted after deactivation")
        restore.append(
            {
                "path": str(path),
                "pre_hash": current_hash,
                "post_hash": item["pre_hash"],
                "mode": mode,
                "changed": current_hash != item["pre_hash"],
            }
        )
    if not selected:
        selected.add(root)
    return sorted(selected), restore


def reverse_preview(root, home, directory):
    selected, files = reverse_files(root, directory)
    return record_for("file_reverse", root, home, selected, files, receipt=directory)


def preflight(value, expected, root, home):
    selected = validate_record(value, expected, root, home)
    assert_unchanged(root, value["files"])
    if value["kind"] == "deactivation":
        files, _ = file_plan(root, selected)
        if files != value["files"]:
            raise ValueError("Managed content changed after original review")
        schedule = value["scheduler_plan"]
        scheduler.preflight(schedule, schedule["preview_id"], current_config={})
        if (
            any(item["changed"] for item in files)
            or schedule["before"]["ownership"]["sha256"] is not None
        ):
            recovery_base(root, create=False)
    else:
        _, files = reverse_files(root, Path(value["source_receipt"]))
        if files != value["files"]:
            raise ValueError("File restoration changed after original review")
    return {
        "success": True,
        "outcome": "preflight",
        "preview_id": value["preview_id"],
        "valid_until": value["valid_until"],
        "files_applied": False,
        "scheduler_applied": False,
        "side_effects": "none_preflight_only",
    }


def link_for(plan, state):
    return scheduler.files._scheduler_link(
        {
            "schema_version": 1,
            "state": state,
            "root": plan["root"],
            "user_root": plan["user_root"],
            "preview_id": plan["preview_id"],
            "receipt_dir": plan["receipt_dir"],
        },
        Path(plan["root"]),
    )


def recovery_base(root, *, create=True):
    base = safe(root / RECOVERY, root)
    if base.exists() and (
        not base.is_dir()
        or base.stat().st_uid != os.getuid()
        or base.stat().st_mode & 0o022
    ):
        raise ValueError("Recovery directory ownership or write permissions unverified")
    if base.exists() and len(list(base.iterdir())) >= 256:
        raise ValueError("Recovery capacity reached; previous receipts preserved")
    if create:
        base.mkdir(mode=0o700, exist_ok=True)
    safe(base, root)
    return base


def apply(value, expected, root, home):
    global RECENT_RECEIPT
    preflight(value, expected, root, home)
    selected = [Path(p) for p in value["repos"]]
    _, changes = file_plan(root, selected)
    schedule = value["scheduler_plan"]
    owned = schedule["before"]["ownership"]["sha256"] is not None
    if not changes and not owned:
        return {
            "success": True,
            "outcome": "no_changes",
            "no_change": True,
            "files_applied": False,
            "scheduler_applied": False,
            "registered": False,
            "enabled": False,
            "running": False,
            "receipt_dir": None,
            "scheduler_receipt_dir": None,
            "source_only": True,
            "side_effects": "none",
            "real_os_acceptance": False,
        }
    base = recovery_base(root)
    with scheduler.working_set._transaction_lock(base / "lock", uuid.uuid4().hex):
        preflight(value, expected, root, home)
        directory = base / uuid.uuid4().hex
        directory.mkdir(mode=0o700)
        RECENT_RECEIPT = str(directory)
        receipt = {
            "generated_by": RECEIPT_OWNER,
            "schema": 1,
            "operation": "deactivate",
            "state": "pending",
            "target": str(root),
            "preview_id": expected,
            "files": [],
            "scheduler_followup": link_for(schedule, "not_started") if owned else None,
            "scheduler_scope": {
                "root": schedule["root"],
                "repos": schedule["repos"],
                "user_root": schedule["user_root"],
                "before_hash": schedule["before_hash"],
            },
        }
        for i, change in enumerate(changes):
            atomic(directory / f"{i}.before", change["before"])
            atomic(directory / f"{i}.after", change["after"])
            receipt["files"].append(
                {
                    k: v
                    for k, v in change.items()
                    if k not in ("before", "after", "changed")
                }
                | {"before_payload": f"{i}.before", "after_payload": f"{i}.after"}
            )
        receipt_raw = save_receipt(directory, receipt, None)
        try:
            assert_unchanged(root, value["files"])
            for change in changes:
                path = Path(change["path"])
                atomic(path, change["after"], change["mode"], expected=change["before"])
                if sha(read(path, root)) != change["post_hash"]:
                    raise ValueError("File post-write hash mismatch")
            receipt["state"] = "applied"
            if owned:
                receipt["scheduler_followup"] = link_for(schedule, "pending")
            receipt_raw = save_receipt(directory, receipt, receipt_raw)
            try:
                outcome = scheduler.apply(
                    schedule, schedule["preview_id"], current_config={}
                )
            except scheduler.SchedulerError as exc:
                receipt["scheduler_outcome"] = exc.outcome
                # Unreceipted failures retain pending/unknown recovery state.
                if (
                    owned
                    and exc.receipt_dir == schedule["receipt_dir"]
                    and exc.state in ("failed", "reverse_failed")
                ):
                    receipt["scheduler_followup"] = link_for(schedule, exc.state)
                elif owned and exc.receipt_dir is None and exc.state == "refused":
                    receipt["scheduler_followup"] = link_for(schedule, "not_started")
                receipt_raw = save_receipt(directory, receipt, receipt_raw)
                raise
            receipt["scheduler_outcome"] = outcome
            if owned:
                receipt["scheduler_followup"] = (
                    None if outcome.get("no_change") else link_for(schedule, "applied")
                )
            receipt_raw = save_receipt(directory, receipt, receipt_raw)
        except (ValueError, OSError) as exc:
            if receipt["state"] == "pending":
                receipt["state"] = "failed"
            receipt["reason"] = str(exc)
            save_receipt(directory, receipt, receipt_raw)
            raise
    return {
        "success": True,
        "outcome": "applied"
        if changes or outcome.get("scheduler_applied")
        else "no_changes",
        "deactivated": bool(changes),
        "files_applied": bool(changes),
        "scheduler_applied": outcome.get("scheduler_applied") is True,
        "changed_files": len(changes),
        "repos": value["repos"],
        "receipt_dir": str(directory),
        "scheduler_receipt_dir": outcome.get("receipt_dir"),
        "schedulerUndo": scheduler_undo(receipt),
        "schedule_restoration": "separate review required",
        "client_processes": "not terminated",
        "real_os_acceptance": False,
    }


def apply_reverse(value, expected, root, home):
    global RECENT_RECEIPT
    preflight(value, expected, root, home)
    directory = receipt_directory(value["source_receipt"], root)
    receipt, raw = load_receipt(directory, root)
    base = recovery_base(root)
    with scheduler.working_set._transaction_lock(base / "lock", uuid.uuid4().hex):
        preflight(value, expected, root, home)
        if len(list(directory.iterdir())) >= 640:
            raise ValueError(
                "File restoration capacity reached; historical receipts preserved"
            )
        recovery = directory / ("reverse-" + uuid.uuid4().hex)
        recovery.mkdir(mode=0o700)
        RECENT_RECEIPT = str(recovery)
        reverse_receipt = {
            "generated_by": RECEIPT_OWNER,
            "schema": 1,
            "operation": "reverse_deactivation",
            "state": "pending",
            "source_receipt": str(directory),
            "files": [],
        }
        changes = [item for item in value["files"] if item["changed"]]
        by_path = {item["path"]: item for item in receipt["files"]}
        for i, item in enumerate(changes):
            atomic(recovery / f"{i}.displaced", read(Path(item["path"]), root))
            reverse_receipt["files"].append(
                {
                    "path": item["path"],
                    "displaced_hash": item["pre_hash"],
                    "restored_hash": item["post_hash"],
                }
            )
        reverse_raw = save_receipt(recovery, reverse_receipt, None)
        try:
            for item in changes:
                path = Path(item["path"])
                before = read(
                    directory / by_path[item["path"]]["before_payload"], directory
                )
                if sha(before) != item["post_hash"]:
                    raise ValueError("Recovery preimage drifted before file undo")
                current = read(path, root)
                if sha(current) != item["pre_hash"]:
                    raise ValueError("Target drifted during file undo")
                atomic(path, before, item["mode"], expected=current)
                if sha(read(path, root)) != item["post_hash"]:
                    raise ValueError("File undo post-hash mismatch")
            reverse_receipt["state"] = "reversed"
            receipt["state"] = "reversed"
            save_receipt(directory, receipt, raw)
        except (ValueError, OSError) as exc:
            reverse_receipt.update(state="failed", reason=str(exc))
            raise
        finally:
            save_receipt(recovery, reverse_receipt, reverse_raw)
    return {
        "success": True,
        "outcome": "reversed",
        "preview": False,
        "reversed": True,
        "files_applied": bool(changes),
        "scheduler_applied": False,
        "changed_files": len(changes),
        "receipt_dir": str(directory),
        "reverse_receipt_dir": str(recovery),
        "schedule_restoration": "not included; separately review schedulerUndo",
        "schedulerUndo": scheduler_undo(receipt),
        "real_os_acceptance": False,
    }


def machine_main():
    global ACTION
    if sys.argv[1:] != ["--review-stdin"]:
        raise ValueError("Machine review uses only the fixed --review-stdin argument")
    request = parse_json(sys.stdin.buffer.read(MAX_JSON + 1))
    if not isinstance(request, dict):
        raise ValueError("Machine request must be an object")
    candidate = request.get("action", "unknown")
    ACTION = (
        candidate if isinstance(candidate, str) and len(candidate) <= 32 else "unknown"
    )
    fields = {
        "preview": ({"action", "target", "user_root"}, {"repos", "sweep_strays"}),
        "preflight": ({"action", "target", "user_root", "expected_id", "plan"}, set()),
        "apply": ({"action", "target", "user_root", "expected_id", "plan"}, set()),
        "reverse-preview": ({"action", "target", "user_root", "receipt_dir"}, set()),
        "reverse-apply": (
            {"action", "target", "user_root", "expected_id", "plan"},
            set(),
        ),
    }
    if not isinstance(ACTION, str) or ACTION not in fields:
        raise ValueError("Unknown machine review action")
    required, optional = fields[ACTION]
    if not required <= set(request) <= required | optional:
        raise ValueError("Unknown or missing machine review field")
    root = scheduler._path(request["target"], directory=True)
    home = scheduler._path(request["user_root"], directory=True)
    if ACTION == "preview":
        sweep = request.get("sweep_strays", False)
        if type(sweep) is not bool:
            raise ValueError("Stray audit preference must be boolean")
        value = preview(
            root, home, selected_projects(root, request.get("repos")), sweep
        )
        emit(public_preview(value), value)
    elif ACTION == "reverse-preview":
        value = reverse_preview(
            root, home, receipt_directory(request["receipt_dir"], root)
        )
        emit(public_preview(value), value)
    else:
        value = request["plan"]
        expected = request["expected_id"]
        if ACTION == "preflight":
            emit(preflight(value, expected, root, home))
        else:
            kind = "deactivation" if ACTION == "apply" else "file_reverse"
            if not isinstance(value, dict) or value.get("kind") != kind:
                raise ValueError("Original plan kind differs from this action")
            emit(
                apply(value, expected, root, home)
                if kind == "deactivation"
                else apply_reverse(value, expected, root, home)
            )


def audit(root):
    visited, total = 0, 0
    artifacts = []
    truncated = False
    for directory, children, files in os.walk(root, followlinks=False):
        visited += 1
        if visited > 4096:
            truncated = True
            break
        children[:] = sorted(
            name
            for name in children
            if name not in SKIP
            and name != RECOVERY
            and not (Path(directory) / name).is_symlink()
        )
        for name in sorted(files):
            if name in (
                ".copilotignore",
                ".aiexclude",
                "CLAUDE.md",
                ".copilot_rules.md",
                "shield_config.json",
                "skills.json",
                "Sync-GlobalMemory.sh",
                "Sync-GlobalMemory.ps1",
            ):
                candidate = str(Path(directory) / name)
                total += len(candidate.encode("utf-8"))
                if len(artifacts) >= 512 or total > 64 * 1024:
                    truncated = True
                    break
                artifacts.append(candidate)
        if truncated:
            break
    return {
        "requested": True,
        "artifacts": artifacts,
        "truncated": truncated,
        "deleted": False,
        "scope": str(root),
        "policy": "report_only; artifacts_preserved",
    }


def main():
    global ACTION
    if MACHINE:
        machine_main()
        return
    parser = argparse.ArgumentParser(
        description="Review deactivation; file and schedule undo stay separate."
    )
    parser.add_argument("-t", "--target", required=True)
    parser.add_argument("-n", action="store_true", dest="noninteractive")
    parser.add_argument("-s", action="store_true", dest="sweep")
    parser.add_argument("-d", action="store_true", dest="dry")
    parser.add_argument("-p", "--apply", dest="expected")
    parser.add_argument("-r", dest="repo_list")
    parser.add_argument("-f", action="store_true", dest="force")
    parser.add_argument("-R", "--reverse", dest="reverse_receipt")
    parser.add_argument("--plan-file")
    parser.add_argument("--user-root", default=str(Path.home()))
    args = parser.parse_args()
    root = scheduler._path(args.target, directory=True)
    home = scheduler._path(args.user_root, directory=True)
    if args.expected:
        if args.dry or not args.plan_file:
            raise ValueError(
                "Apply requires the original --plan-file and exact acknowledgement"
            )
        value = load_review(args.plan_file, home)
        ACTION = "reverse-apply" if value.get("kind") == "file_reverse" else "apply"
        if args.reverse_receipt and value.get("source_receipt") != str(
            safe(args.reverse_receipt)
        ):
            raise ValueError("Restoration receipt differs from original review")
        emit(
            apply_reverse(value, args.expected, root, home)
            if ACTION == "reverse-apply"
            else apply(value, args.expected, root, home)
        )
        return
    ACTION = "reverse-preview" if args.reverse_receipt else "preview"
    value = (
        reverse_preview(root, home, receipt_directory(args.reverse_receipt, root))
        if args.reverse_receipt
        else preview(
            root,
            home,
            selected_projects(root, repo_list=args.repo_list, force=args.force),
            args.sweep,
        )
    )
    retained = (
        None if args.plan_file is None else store_review(args.plan_file, value, home)
    )
    emit(
        {
            **public_preview(value),
            "plan_file": retained,
            "plan_retained": retained is not None,
            "side_effects": "none"
            if retained is None
            else "private_review_record_written",
            "policy": (
                "original_review_required; files_and_schedules_restore_separately"
            ),
        }
    )


try:
    main()
except (ValueError, OSError, TypeError, KeyError, AttributeError) as error:
    emit(
        {
            "success": False,
            "outcome": "refused_or_failed",
            "reason": str(error),
            "receipt_dir": RECENT_RECEIPT,
            "files_may_have_changed": bool(RECENT_RECEIPT),
            "scheduler_applied": False,
            "real_os_acceptance": False,
            "scheduler_failure": getattr(error, "outcome", None),
        }
    )
    raise SystemExit(1) from None
PY_DRIVER
exec python3 -c "$PYTHON_SOURCE" "$SCRIPT_DIR" "$@"
