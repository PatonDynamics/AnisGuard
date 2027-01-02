"""Preview the existing deployer's output, then apply exact receipted bytes.

Only known project files are mirrored. The renderer runs with a temporary home
and explicit logical-path mapping; it cannot index the real repository in this
mode. No second set of instruction/configuration templates lives here.
"""

from __future__ import annotations

import difflib
import hashlib
import json
import os
import re
import stat
import subprocess
import tempfile
import uuid
from contextlib import contextmanager
from pathlib import Path

PROJECT_FILES = (
    "AGENTS.md",
    "CLAUDE.md",
    ".copilotignore",
    ".aiexclude",
    ".gitignore",
    ".agents/shield_config.json",
    ".agents/mcp_config.json",
    *(
        f".agents/memory/{name}.md"
        for name in (
            "core_memory",
            "episodic_memory",
            "archival_memory",
            "work_journal",
            "project_patterns",
            "pattern_archive",
        )
    ),
)
GLOBAL_FILES = ("global_core.md", "global_episodic.md", "global_archival.md")
RECOVERY = ".anisguard-deployment-recovery"
MAX_FILE_BYTES = 8 * 1024 * 1024
MARKERS = {
    "AGENTS.md": ("<!-- ANISGUARD:BEGIN -->", "<!-- ANISGUARD:END -->"),
    "CLAUDE.md": ("<!-- ANISGUARD:CLAUDE:BEGIN -->", "<!-- ANISGUARD:CLAUDE:END -->"),
    ".copilotignore": (
        "# ANISGUARD:COPILOTIGNORE:BEGIN",
        "# ANISGUARD:COPILOTIGNORE:END",
    ),
    ".aiexclude": ("# ANISGUARD:AIEXCLUDE:BEGIN", "# ANISGUARD:AIEXCLUDE:END"),
}
MANUAL_EXCLUSION_FILES = (
    (
        ".copilotignore",
        "# ANISGUARD:COPILOTIGNORE:BEGIN",
        "# ANISGUARD:COPILOTIGNORE:END",
        "# AnisGuard - Neutral Workspace Protocol\n"
        ".git/\nnode_modules/\ndist/\nbuild/\narchive/\n.agents/\n*.log\n",
    ),
    (
        ".aiexclude",
        "# ANISGUARD:AIEXCLUDE:BEGIN",
        "# ANISGUARD:AIEXCLUDE:END",
        "# AnisGuard - AI Exclusion Rules\n"
        ".git/\nnode_modules/\ndist/\nbuild/\narchive/\n"
        ".agents/memory/work_journal.md\n.agents/memory/dev_vault.md\n*.log\n",
    ),
)
MAX_MANUAL_EXCLUSION_FILE_BYTES = 256 * 1024


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"Ambiguous duplicate JSON key: {key}")
        result[key] = value
    return result


def validate_merge(path, before):
    if before is None:
        return
    path = Path(path)
    if path.suffix == ".json":
        json.loads(before.decode("utf-8-sig"), object_pairs_hook=unique_object)
    markers = MARKERS.get(path.name)
    if markers is None:
        return
    content = before.decode("utf-8-sig")
    begin, end = markers
    if begin not in content and end not in content:
        return
    if (
        content.count(begin) != 1
        or content.count(end) != 1
        or content.index(begin) > content.index(end)
    ):
        raise ValueError(f"Ambiguous managed markers; manual review required: {path}")


def digest(content):
    return hashlib.sha256(content).hexdigest() if content is not None else None


def encoded(value):
    return (json.dumps(value, sort_keys=True, separators=(",", ":")) + "\n").encode()


def safe(path):
    path = Path(os.path.abspath(path))
    for candidate in (path, *path.parents):
        if candidate.is_symlink():
            raise ValueError(f"Linked path requires manual review: {candidate}")
    if path.is_file() and path.stat().st_nlink != 1:
        raise ValueError(f"Hard-linked file requires manual review: {path}")
    return path


def snapshot(path):
    path = safe(path)
    if not path.exists():
        return {"sha256": None, "mode": None}, None
    if not path.is_file() or path.stat().st_size > MAX_FILE_BYTES:
        raise ValueError(f"Expected a regular file of at most 8 MiB: {path}")
    content = path.read_bytes()
    return {
        "sha256": digest(content),
        "mode": stat.S_IMODE(path.stat().st_mode),
    }, content


def atomic(path, content, mode=0o600, *, pre_replace=None):
    path = safe(path)
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    safe(path)
    fd, temporary = tempfile.mkstemp(prefix=".anisguard-deploy-", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(temporary, mode)
        safe(path)
        if pre_replace is not None:
            pre_replace()
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def source_identity(runtime):
    names = (
        "Deploy-Shield.sh",
        "Deploy-Shield.ps1",
        "anisguard/platform/deployment_transaction.py",
        "anisguard/platform/scheduler_transaction.py",
        "scripts/scheduler_transaction.ps1",
        "Enable-AutoShield.sh",
        "Enable-AutoShield.ps1",
        "scripts/librarian.py",
        "anisguard/core/workflow_profiles.py",
        "agent_launch.py",
        "anisguard/core/global_context.py",
        "gem-core",
        "gem-core.exe",
        "server.py",
        "scripts/compress_memory.py",
    )
    from anisguard.paths import resolve_runtime_script

    paths = [resolve_runtime_script(runtime, name) for name in names]
    paths.extend(sorted(runtime.glob("*_contract.json")))
    return {p.name: digest(p.read_bytes()) for p in paths if p.is_file()}


def _copy_input(source, destination, entries, scope):
    state, content = snapshot(source)
    entries.append(
        {
            "path": str(source),
            "scope": scope,
            "before": state,
            "before_bytes": content,
            "staged": destination,
        }
    )
    if content is not None:
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(content)


def _render(
    root,
    repos,
    config,
    keywords,
    firewall,
    runtime,
    command_builder,
    scratch,
    user_root,
):
    projects = scratch / "projects"
    projects.mkdir()
    home = scratch / "home"
    home.mkdir()
    global_root = safe(user_root / ".anisguard/memory/global")
    entries, mapping, selected = [], {}, []
    for ordinal, repo in enumerate(repos):
        mirror = projects / str(ordinal)
        mirror.mkdir()
        if (repo / ".git").exists():
            (mirror / ".git").mkdir()
        mapping[str(mirror)] = str(repo)
        selected.append(str(mirror))
        for name in PROJECT_FILES:
            _copy_input(repo / name, mirror / name, entries, "project")
    if config.get("cb-globalmemory", False):
        for name in GLOBAL_FILES:
            _copy_input(
                global_root / name,
                home / ".anisguard/memory/global" / name,
                entries,
                "shared_workstation_memory",
            )
    selection = scratch / "selected.txt"
    selection.write_text("".join(path + "\n" for path in selected), encoding="utf-8")
    saved = scratch / "config.json"
    saved.write_bytes(encoded(config))
    map_path = scratch / "logical-paths.json"
    map_path.write_bytes(
        encoded({"repositories": mapping, "global_root": str(global_root)})
    )
    command = command_builder(
        str(projects), keywords, str(selection), str(saved), config, firewall
    )
    windows = any(str(arg).endswith("Deploy-Shield.ps1") for arg in command)
    command += ["-RenderMap" if windows else "-z", str(map_path)]
    result = subprocess.run(
        command,
        capture_output=True,
        text=True,
        timeout=60,
        env=dict(
            os.environ,
            HOME=str(home),
            USERPROFILE=str(home),
            XDG_CONFIG_HOME=str(home / ".config"),
            XDG_CACHE_HOME=str(home / ".cache"),
            XDG_DATA_HOME=str(home / ".local/share"),
        ),
    )
    if result.returncode:
        raise ValueError(
            "Deployment preview renderer failed; project files were preserved.\n"
            + result.stdout[-4000:]
            + result.stderr[-4000:]
        )
    if config.get("cb-rotate", True):
        from scripts.compress_memory import stage_rotation

        for mirror in selected:
            stage_rotation(mirror, config.get("slider-episodes", 50))
    # Publish the archive first; the receipt preserves both sides of an
    # interrupted pair, and the shared native checkpoint lock excludes writers.
    entries.sort(key=lambda e: e["path"].endswith("/episodic_memory.md"))
    return _read_rendered_entries(entries)


def _read_rendered_entries(entries):
    for entry in entries:
        after, content = snapshot(entry.pop("staged"))
        if content is None and entry["before_bytes"] is not None:
            raise ValueError(f"Unexpected deletion in renderer: {entry['path']}")
        # Preserve original permissions for ordinary files. Shared memory has an
        # explicit private-file mode; its separate scope is shown in the preview.
        if content is not None:
            after["mode"] = (
                0o600
                if entry["scope"] != "project"
                else entry["before"]["mode"] or 0o644
            )
        entry.update(after=after, after_bytes=content)
        if entry["before"] != after:
            validate_merge(entry["path"], entry["before_bytes"])
    return entries


def prepare(
    root, repos, config, keywords, firewall, runtime, command_builder, user_root=None
):
    root, runtime = safe(root), safe(runtime)
    repos = sorted({safe(repo) for repo in repos})
    if not repos or any(
        not repo.is_dir() or (repo != root and root not in repo.parents)
        for repo in repos
    ):
        raise ValueError(
            "Every selected project must exist inside the reviewed target."
        )
    sources = source_identity(runtime)
    with tempfile.TemporaryDirectory(prefix="anisguard-preview-") as scratch:
        entries = _render(
            root,
            repos,
            config,
            keywords,
            firewall,
            runtime,
            command_builder,
            Path(scratch),
            safe(user_root or Path.home()),
        )
    if source_identity(runtime) != sources:
        raise ValueError("Deployment source changed while preparing preview; retry.")
    plan = {
        "schema_version": 1,
        "root": str(root),
        "repos": [str(p) for p in repos],
        "sources": sources,
        "runtime": str(runtime),
        "config": config,
        "keywords": keywords,
        "identity_firewall": firewall,
        "files": entries,
    }
    identity = {
        **plan,
        "files": [
            {k: v for k, v in e.items() if not k.endswith("_bytes")} for e in entries
        ],
    }
    plan["preview_id"] = digest(encoded(identity))
    return plan


def public_preview(plan):
    changes = []
    for entry in plan["files"]:
        if entry["before"] == entry["after"]:
            continue
        before = (entry["before_bytes"] or b"").decode("utf-8-sig")
        after = (entry["after_bytes"] or b"").decode("utf-8-sig")
        changes.append(
            {
                "path": entry["path"],
                "scope": entry["scope"],
                "before": entry["before"],
                "after": entry["after"],
                "diff": "".join(
                    difflib.unified_diff(
                        before.splitlines(True),
                        after.splitlines(True),
                        fromfile=entry["path"],
                        tofile=entry["path"],
                        n=0,
                    )
                ),
            }
        )
    config = plan["config"]
    return {
        "success": True,
        "schema_version": 1,
        "preview_id": plan["preview_id"],
        "repos": plan["repos"],
        "changes": changes,
        "receipt_root": str(Path(plan["root"]) / RECOVERY),
        "recovery_scope": (
            "Previewed text files including reviewed memory rotation; "
            "indexes, schedules and running clients are separate."
        ),
        "followups": {
            "indexing": (
                "Rebuild eligible indexes; repositories at least 500 MB are skipped"
            ),
            "scheduler": "Enable hourly Auto-Shield for the parent"
            if config.get("cb-autosweep", False)
            else "Disable the current user's Auto-Shield schedule",
            "rotation": bool(config.get("cb-rotate", True)),
            "rotation_in_file_receipt": True,
            "running_client_verified": False,
        },
    }


def merge_managed_content(existing, begin_marker, end_marker, managed_body):
    """Merge one exact managed block while retaining the surrounding text."""
    pattern = re.compile(
        re.escape(begin_marker) + r".*?" + re.escape(end_marker) + r"\s*",
        re.DOTALL,
    )
    remaining = pattern.sub("", existing).lstrip("\n")
    content = f"{begin_marker}\n{managed_body.rstrip()}\n{end_marker}\n"
    if remaining:
        content += "\n" + remaining
    return content


def prepare_manual_exclusions(root, *, runtime=None):
    """Build a bounded two-file preview using the normal deployment receipt."""
    root = safe(root)
    if not root.is_dir():
        raise ValueError("Manual exclusion target must be an existing directory.")
    from anisguard.paths import REPO_ROOT

    runtime = safe(runtime or REPO_ROOT)
    sources = source_identity(runtime)
    entries = []
    for name, begin, end, body in MANUAL_EXCLUSION_FILES:
        path = safe(root / name)
        before, before_bytes = snapshot(path)
        if (
            before_bytes is not None
            and len(before_bytes) > MAX_MANUAL_EXCLUSION_FILE_BYTES
        ):
            raise ValueError(
                f"Manual exclusion review is limited to "
                f"{MAX_MANUAL_EXCLUSION_FILE_BYTES} bytes per file: {path}"
            )
        validate_merge(path, before_bytes)
        existing = before_bytes.decode("utf-8") if before_bytes is not None else ""
        after_bytes = merge_managed_content(existing, begin, end, body).encode("utf-8")
        after = {
            "sha256": digest(after_bytes),
            "mode": before["mode"] if before["mode"] is not None else 0o644,
        }
        entries.append(
            {
                "path": str(path),
                "scope": "project",
                "before": before,
                "before_bytes": before_bytes,
                "after": after,
                "after_bytes": after_bytes,
            }
        )
    identity = {
        "schema_version": 1,
        "operation": "manual_exclusions",
        "root": str(root),
        "repos": [str(root)],
        "sources": sources,
        "files": [
            {key: value for key, value in entry.items() if not key.endswith("_bytes")}
            for entry in entries
        ],
    }
    return {
        "schema_version": 1,
        "operation": "manual_exclusions",
        "root": str(root),
        "repos": [str(root)],
        "runtime": str(runtime),
        "sources": sources,
        "files": entries,
        "preview_id": digest(encoded(identity)),
    }


def public_manual_exclusions_preview(plan):
    changes = []
    for entry in plan["files"]:
        if entry["before"] == entry["after"]:
            continue
        before = (entry["before_bytes"] or b"").decode("utf-8")
        after = entry["after_bytes"].decode("utf-8")
        changes.append(
            {
                "path": entry["path"],
                "before": entry["before"],
                "after": entry["after"],
                "diff": "".join(
                    difflib.unified_diff(
                        before.splitlines(True),
                        after.splitlines(True),
                        fromfile=entry["path"],
                        tofile=entry["path"],
                        n=0,
                    )
                ),
            }
        )
    return {
        "success": True,
        "schema_version": 1,
        "operation": "manual_exclusions",
        "repo": plan["root"],
        "preview_id": plan["preview_id"],
        "changes": changes,
        "receipt_root": str(Path(plan["root"]) / RECOVERY),
        "recovery_scope": "Only the reviewed .copilotignore and .aiexclude bytes.",
        "git_initialization": "separate_action_not_included",
    }


def _check_before(entries):
    for entry in entries:
        state, _ = snapshot(entry["path"])
        if state != entry["before"]:
            raise ValueError(f"Changed since preview; preserved: {entry['path']}")
        if (
            state != entry["after"]
            and state["mode"] is not None
            and not state["mode"] & 0o222
        ):
            raise ValueError(
                f"Read-only target requires manual review: {entry['path']}"
            )


@contextmanager
def checkpoint_locks(entries):
    """Coordinate memory file changes with the native checkpoint writer."""
    directories = sorted(
        {
            safe(Path(e["path"]).parent)
            for e in entries
            if "/.agents/memory/" in Path(e["path"]).as_posix()
            and e["before"] != e["after"]
        }
    )
    acquired = []
    try:
        for directory in directories:
            directory.mkdir(parents=True, exist_ok=True)
            lock = safe(directory / ".checkpoint.lock")
            try:
                lock.mkdir()
            except FileExistsError as exc:
                raise ValueError(
                    f"Memory checkpoint busy or recovery required: {lock}"
                ) from exc
            acquired.append(lock)
            if (directory / ".memory-consolidation.pending").exists():
                raise ValueError(f"Native memory recovery required: {directory}")
        yield
    finally:
        for lock in reversed(acquired):
            lock.rmdir()


def apply(plan, expected_id, **options):
    with checkpoint_locks(plan["files"]):
        return _apply(plan, expected_id, **options)


def _apply(
    plan,
    expected_id,
    *,
    operation="deploy_project_files",
    recovery=RECOVERY,
    source_reader=source_identity,
):
    if not expected_id or expected_id != plan["preview_id"]:
        raise ValueError(
            "Preview no longer matches selections, saved choices, "
            "source or files; review again."
        )
    if source_reader(Path(plan["runtime"])) != plan["sources"]:
        raise ValueError("Deployment source changed after preview; review again.")
    _check_before(plan["files"])
    root = safe(plan["root"])
    parent = safe(root / recovery)
    parent.mkdir(mode=0o700, exist_ok=True)
    directory = parent / uuid.uuid4().hex
    directory.mkdir(mode=0o700)
    receipt = {
        "schema_version": 1,
        "operation": operation,
        "state": "pending",
        "root": str(root),
        "repos": plan["repos"],
        "preview_id": expected_id,
        "files": [],
    }
    _stage_apply_receipt(plan, root, directory, receipt)
    try:
        _check_before(plan["files"])
        for entry in plan["files"]:
            if entry["before"] != entry["after"]:
                _check_before([entry])
                atomic(
                    Path(entry["path"]),
                    entry["after_bytes"],
                    entry["after"]["mode"],
                    pre_replace=lambda entry=entry: _check_before([entry]),
                )
                if snapshot(entry["path"])[0] != entry["after"]:
                    raise ValueError(f"Post-write verification failed: {entry['path']}")
        receipt["state"] = "applied"
    except Exception as exc:
        receipt.update(state="failed", reason=str(exc))
        raise ValueError(
            f"Apply incomplete; recovery receipt: {directory}: {exc}"
        ) from exc
    finally:
        atomic(directory / "receipt.json", encoded(receipt))
    return str(directory)


def apply_manual_exclusions(root, preview_id, *, runtime=None):
    """Apply the complete reviewed exclusion pair through the file receipt."""
    plan = prepare_manual_exclusions(root, runtime=runtime)
    if not preview_id or preview_id != plan["preview_id"]:
        raise ValueError("Manual exclusion files changed since preview; review again.")
    if all(entry["before"] == entry["after"] for entry in plan["files"]):
        return {
            "success": True,
            "state": "unchanged",
            "files_applied": False,
            "repo": plan["root"],
            "preview_id": preview_id,
            "receipt_dir": None,
        }
    receipt_dir = _apply(
        plan,
        preview_id,
        operation="manual_exclusions",
        source_reader=source_identity,
    )
    return {
        "success": True,
        "state": "applied",
        "files_applied": True,
        "repo": plan["root"],
        "preview_id": preview_id,
        "receipt_dir": receipt_dir,
        "running_client_verified": False,
    }


def preview_manual_exclusions_reverse(root, receipt_dir):
    return reverse(
        root,
        receipt_dir,
        operation="manual_exclusions",
        project_files=tuple(name for name, *_ in MANUAL_EXCLUSION_FILES),
        global_files=(),
    )


def reverse_manual_exclusions(root, receipt_dir, preview_id):
    return reverse(
        root,
        receipt_dir,
        preview_id,
        operation="manual_exclusions",
        project_files=tuple(name for name, *_ in MANUAL_EXCLUSION_FILES),
        global_files=(),
    )


def _stage_apply_receipt(plan, root, directory, receipt):
    if "scheduler_followup" in plan:
        receipt["scheduler_followup"] = _scheduler_link(
            plan["scheduler_followup"], root
        )
    for ordinal, entry in enumerate(plan["files"]):
        if entry["before"] == entry["after"]:
            continue
        item = {k: entry[k] for k in ("path", "scope", "before", "after")}
        item["payload"] = str(ordinal)
        receipt["files"].append(item)
        if entry["before_bytes"] is not None:
            atomic(directory / (str(ordinal) + ".before"), entry["before_bytes"])
        atomic(directory / (str(ordinal) + ".after"), entry["after_bytes"])
    atomic(directory / "receipt.json", encoded(receipt))


def _scheduler_link(link, root):
    fields = {
        "schema_version",
        "state",
        "root",
        "user_root",
        "preview_id",
        "receipt_dir",
    }
    if (
        not isinstance(link, dict)
        or set(link) != fields
        or type(link["schema_version"]) is not int
        or link["schema_version"] != 1
        or link["root"] != str(root)
        or not isinstance(link["user_root"], str)
        or not link["user_root"]
        or not isinstance(link["receipt_dir"], str)
        or not link["receipt_dir"]
        or link["state"]
        not in (
            "pending",
            "not_started",
            "applied",
            "failed",
            "reversed",
            "reverse_failed",
        )
        or not isinstance(link["preview_id"], str)
        or not re.fullmatch(r"[a-f0-9]{64}", link["preview_id"])
    ):
        raise ValueError("Invalid linked scheduler receipt metadata.")
    home = safe(link["user_root"])
    directory = safe(link["receipt_dir"])
    if (
        directory.parent != home / ".anisguard/scheduler-v1/receipts"
        or not re.fullmatch(r"[a-f0-9]{32}", directory.name)
    ):
        raise ValueError("Linked scheduler receipt escaped its exact user scope.")
    return dict(link)


def set_scheduler_followup(root, directory, link):
    """Link separate scheduler recovery without widening file restoration."""
    root, directory = safe(root), safe(directory)
    if directory.parent != root / RECOVERY:
        raise ValueError("Follow-up link must belong to this deployment receipt.")
    path = directory / "receipt.json"
    state, _ = snapshot(path)
    receipt = _load_receipt(
        root, directory, "deploy_project_files", allow_reversed=True
    )
    if snapshot(path)[0] != state:
        raise ValueError("Deployment receipt changed while linking recovery.")
    link = _scheduler_link(link, root)
    previous = receipt.get("scheduler_followup")
    if previous is not None:
        previous = _scheduler_link(previous, root)
        if any(previous[key] != link[key] for key in link if key != "state"):
            raise ValueError("Scheduler recovery link drifted; preserved.")
    receipt["scheduler_followup"] = link
    if snapshot(path)[0] != state:
        raise ValueError("Deployment receipt changed before linking recovery.")
    atomic(path, encoded(receipt), state["mode"])
    return link


def scheduler_followup(root, directory, user_root=None):
    """Read only the exact scheduler link, including after file restoration."""
    root, directory = safe(root), safe(directory)
    if directory.parent != root / RECOVERY:
        raise ValueError("Scheduler link must belong to this deployment receipt.")
    state, _ = snapshot(directory / "receipt.json")
    receipt = _load_receipt(
        root, directory, "deploy_project_files", allow_reversed=True
    )
    if snapshot(directory / "receipt.json")[0] != state:
        raise ValueError("Deployment receipt changed while reading scheduler recovery.")
    link = _scheduler_link(receipt.get("scheduler_followup"), root)
    if link["user_root"] != str(safe(user_root or Path.home())):
        raise ValueError("Scheduler recovery belongs to another user root.")
    if link["state"] not in ("applied", "failed", "reverse_failed"):
        raise ValueError("No unfinished scheduler changes are linked to this receipt.")
    return {"link": link, "receipt_hash": state["sha256"]}


def _validated_restore(receipt, directory, allowed):
    restore, seen = [], set()
    for entry in receipt["files"]:
        if not isinstance(entry, dict):
            raise ValueError("Malformed receipt entry.")
        if not isinstance(entry.get("payload"), str) or not isinstance(
            entry.get("path"), str
        ):
            raise ValueError("Malformed receipt entry.")
        _validate_file_state(entry.get("before"))
        _validate_file_state(entry.get("after"))
        if (
            entry["path"] not in allowed
            or entry["path"] in seen
            or not str(entry["payload"]).isdigit()
        ):
            raise ValueError("Unexpected receipt target or payload.")
        seen.add(entry["path"])
        before_path = safe(directory / (entry["payload"] + ".before"))
        before = (
            before_path.read_bytes() if entry["before"]["sha256"] is not None else None
        )
        after = safe(directory / (entry["payload"] + ".after")).read_bytes()
        if (
            digest(before) != entry["before"]["sha256"]
            or digest(after) != entry["after"]["sha256"]
        ):
            raise ValueError("Receipt payload hash mismatch; reverse refused.")
        state, current = snapshot(entry["path"])
        if state == entry["before"] and receipt["state"] != "applied":
            continue
        if state != entry["after"]:
            raise ValueError(f"Changed after apply; reverse refused: {entry['path']}")
        restore.append((entry, before, current))
    return restore


def _validate_file_state(state):
    if not isinstance(state, dict) or set(state) != {"sha256", "mode"}:
        raise ValueError("Malformed receipt file state.")
    if state["sha256"] is None:
        if state["mode"] is not None:
            raise ValueError("Absent receipt file cannot have permissions.")
        return
    if not isinstance(state["sha256"], str) or not re.fullmatch(
        r"[a-f0-9]{64}", state["sha256"]
    ):
        raise ValueError("Malformed receipt hash.")
    if type(state["mode"]) is not int or not 0 <= state["mode"] <= 0o7777:
        raise ValueError("Malformed receipt permissions.")


def _restore_files(directory, receipt, restore, reverse_id):
    displaced = directory / ("reverse-" + uuid.uuid4().hex)
    displaced.mkdir(mode=0o700)
    atomic(
        displaced / "receipt.json",
        encoded(
            {"state": "pending", "source": str(directory), "preview_id": reverse_id}
        ),
    )
    receipt["state"] = "reversing"
    atomic(directory / "receipt.json", encoded(receipt))
    try:
        for entry, before, current in restore:
            if snapshot(entry["path"])[0] != entry["after"]:
                raise ValueError(f"Target drifted during reversal: {entry['path']}")
            atomic(displaced / entry["payload"], current)
            if before is None:
                # The preserved copy may live on another filesystem (for
                # example a USB project plus workstation memory). Remove only
                # the receipt-owned creation after rechecking both copies.
                if (
                    digest((displaced / entry["payload"]).read_bytes())
                    != entry["after"]["sha256"]
                    or snapshot(entry["path"])[0] != entry["after"]
                ):
                    raise ValueError(
                        "Displaced bytes or target changed during reverse."
                    )
                safe(entry["path"]).unlink()
            else:
                atomic(Path(entry["path"]), before, entry["before"]["mode"])
            if snapshot(entry["path"])[0] != entry["before"]:
                raise ValueError(f"Reverse verification failed: {entry['path']}")
        receipt["state"] = "reversed"
    except Exception as exc:
        receipt.update(state="reverse_failed", reason=str(exc))
        raise
    finally:
        atomic(directory / "receipt.json", encoded(receipt))
        atomic(
            displaced / "receipt.json",
            encoded(
                {
                    "state": receipt["state"],
                    "source": str(directory),
                    "preview_id": reverse_id,
                }
            ),
        )


def _load_receipt(root, directory, operation, *, allow_reversed=False):
    _, receipt_bytes = snapshot(directory / "receipt.json")
    if receipt_bytes is None:
        raise ValueError("Receipt is missing.")
    receipt = json.loads(receipt_bytes, object_pairs_hook=unique_object)
    if not isinstance(receipt, dict):
        raise ValueError("Malformed receipt.")
    if not isinstance(receipt.get("repos"), list) or not isinstance(
        receipt.get("files"), list
    ):
        raise ValueError("Malformed receipt selection or file list.")
    if (
        receipt.get("schema_version") != 1
        or receipt.get("operation") != operation
        or receipt.get("root") != str(root)
        or receipt.get("state")
        not in (
            "pending",
            "applied",
            "failed",
            "reversing",
            "reverse_failed",
            *(("reversed",) if allow_reversed else ()),
        )
    ):
        raise ValueError("Receipt is not eligible for reversal.")
    return receipt


def _restoration_scope(root, receipt, user_root, project_files, global_files):
    """Validate linked recovery and derive the exact eligible file set."""
    scheduler_link = receipt.get("scheduler_followup")
    if scheduler_link is not None:
        scheduler_link = _scheduler_link(scheduler_link, root)
        if scheduler_link["user_root"] != str(safe(user_root or Path.home())):
            raise ValueError("Scheduler recovery belongs to another user root.")
        if scheduler_link["state"] == "pending":
            raise ValueError(
                "Scheduler follow-up is pending; review recovery after it finishes."
            )
    allowed = set()
    for repo in receipt["repos"]:
        if not isinstance(repo, str):
            raise ValueError("Malformed receipt repository.")
        repo = safe(repo)
        if repo != root and root not in repo.parents:
            raise ValueError("Receipt project outside reviewed target.")
        allowed.update(str(repo / name) for name in project_files)
    allowed.update(
        str(safe(Path(user_root or Path.home()) / ".anisguard/memory/global") / name)
        for name in global_files
    )
    return scheduler_link, allowed


def reverse(
    root,
    directory,
    expected_id=None,
    user_root=None,
    *,
    operation="deploy_project_files",
    recovery=RECOVERY,
    project_files=PROJECT_FILES,
    global_files=GLOBAL_FILES,
):
    root, directory = safe(root), safe(directory)
    if directory.parent != root / recovery:
        raise ValueError("Receipt must belong to this exact deployment target.")
    receipt = _load_receipt(root, directory, operation)
    scheduler_link, allowed = _restoration_scope(
        root, receipt, user_root, project_files, global_files
    )
    restore = _validated_restore(receipt, directory, allowed)
    reverse_id = digest(encoded(receipt))
    result = {
        "success": True,
        "preview_id": reverse_id,
        "receipt_dir": str(directory),
        "paths": [entry["path"] for entry, _, _ in restore],
        "reversed": False,
        "scope": (
            "Restore reviewed file bytes, including rotation in this receipt; "
            "indexes, schedules, later memory changes and clients are not restored."
        ),
    }
    if scheduler_link is not None:
        result["scheduler_followup"] = scheduler_link
    if expected_id is None:
        return result
    if expected_id != reverse_id:
        raise ValueError("Reverse receipt changed after preview.")
    with checkpoint_locks([entry for entry, _, _ in restore]):
        restore = _validated_restore(receipt, directory, allowed)
        _restore_files(directory, receipt, restore, reverse_id)
    return {**result, "reversed": True}


def _summarize_receipt_dir(entry, operation):
    """Return a safe summary dict for one receipt folder, or None to skip."""
    if not entry.is_dir(follow_symlinks=False):
        return None
    receipt_file = Path(entry.path) / "receipt.json"
    if receipt_file.is_symlink() or not receipt_file.is_file():
        return None
    try:
        raw = receipt_file.read_bytes()
        if len(raw) > MAX_FILE_BYTES:
            return None
        data = json.loads(raw.decode("utf-8"), object_pairs_hook=unique_object)
        mtime = receipt_file.stat(follow_symlinks=False).st_mtime
    except (OSError, UnicodeDecodeError, ValueError):
        return None
    if not isinstance(data, dict) or data.get("operation") != operation:
        return None
    files = data.get("files") if isinstance(data.get("files"), list) else []
    sched = data.get("scheduler_followup")
    return {
        "receipt_dir": str(Path(entry.path)),
        "name": entry.name,
        "state": str(data.get("state") or "unknown"),
        "file_count": len(files),
        "has_scheduler": isinstance(sched, dict) and bool(sched.get("receipt_dir")),
        "mtime": mtime,
    }


def list_receipts(
    root,
    *,
    operation="deploy_project_files",
    recovery=RECOVERY,
    limit=12,
):
    """List recent deployment recovery receipt directories for *root*."""
    root_path = safe(root)
    recovery_dir = root_path / recovery
    if recovery_dir.is_symlink() or not recovery_dir.is_dir():
        return []
    items = []
    with os.scandir(recovery_dir) as entries:
        for entry in entries:
            summary = _summarize_receipt_dir(entry, operation)
            if summary is not None:
                items.append(summary)
    items.sort(key=lambda item: item["mtime"], reverse=True)
    return [
        {k: v for k, v in item.items() if k != "mtime"}
        for item in items[: max(1, int(limit))]
    ]
