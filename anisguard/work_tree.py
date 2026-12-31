"""Bounded, symlink-safe POSIX Work Tree scanner and saved-graph link counter."""

from __future__ import annotations

import hashlib
import json
import os
import re
import stat
import time
from pathlib import Path

import working_set
from anisguard.core import repository_library, source_graph
from anisguard.platform import guided_journey

_WORK_TREE_LINE_BYTES = 2 * 1024 * 1024
_WORK_TREE_FILE_BYTES = 256 * 1024
_WORK_TREE_RESPONSE_BYTES = 512 * 1024
_WORK_TREE_CONFIG_EXTENSIONS = {".json", ".toml", ".ini", ".cfg", ".yml", ".yaml"}


def _work_tree_role(relative):
    path = Path(relative)
    suffix, name = path.suffix.lower(), path.name.lower()
    if suffix in _WORK_TREE_CONFIG_EXTENSIONS or name in {"makefile", "dockerfile"}:
        return "config"
    if suffix in {".md", ".rst", ".adoc", ".txt"}:
        return "doc"
    if suffix not in repository_library.SOURCE_EXTENSIONS | {
        ".go",
        ".java",
        ".cs",
        ".c",
    }:
        return "other"
    if (
        any(part.lower() in {"test", "tests", "__tests__"} for part in path.parts[:-1])
        or name.startswith("test_")
        or path.stem.lower().endswith(("_test", ".test", ".spec"))
    ):
        return "test"
    return "implementation"


def _bounded_display_read(directory_fd, name, expected, maximum):
    """Read a bounded, stable regular file held beneath an open directory."""
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    with os.fdopen(os.open(name, flags, dir_fd=directory_fd), "rb") as stream:
        opened = os.fstat(stream.fileno())
        if not stat.S_ISREG(opened.st_mode) or opened.st_nlink != 1:
            raise ValueError("Only unlinked regular files can be measured.")
        identity = source_graph._stat_key(opened)
        if identity != source_graph._stat_key(expected):
            raise ValueError("File changed before measurement.")
        if opened.st_size > maximum:
            raise ValueError("File exceeds the measurement limit.")
        content = stream.read(opened.st_size + 1)
        if (
            len(content) != opened.st_size
            or source_graph._stat_key(os.fstat(stream.fileno())) != identity
            or source_graph._stat_key(
                os.stat(name, dir_fd=directory_fd, follow_symlinks=False)
            )
            != identity
        ):
            raise ValueError("File changed during measurement.")
        return content


def _work_tree_file(directory_fd, child, relative, info, budget):
    role = _work_tree_role(relative)
    item = {
        "role": role,
        "bytes": info.st_size,
        "lines": None,
        "line_state": "not_text",
        "dossier": repository_library._file_kind(relative) is not None
        and info.st_nlink == 1,
        "incoming": None,
        "outgoing": None,
        "source_sha256": None,
    }
    if role == "other":
        return item
    if info.st_size > _WORK_TREE_FILE_BYTES or info.st_size + 1 > budget["line_bytes"]:
        item["line_state"] = "byte_limit"
        return item
    # Even a refused read gets charged so concurrent replacements cannot extend the budget.
    budget["line_bytes"] -= info.st_size + 1
    try:
        content = _bounded_display_read(directory_fd, child.name, info, info.st_size)
        content.decode("utf-8")
        if b"\0" not in content:
            item["lines"] = content.count(b"\n") + bool(
                content and not content.endswith(b"\n")
            )
            item["line_state"] = "observed"
            item["_observed_sha256"] = hashlib.sha256(content).hexdigest()
            if role in {"implementation", "test", "doc"}:
                item["source_sha256"] = item["_observed_sha256"]
    except UnicodeDecodeError:
        pass
    except (OSError, ValueError):
        item["line_state"] = "unreadable_or_changed"
    return item


def _work_tree_graph(repo, entries, deadline):
    """Read bounded saved-graph counts for the exact file bytes already observed."""
    import sqlite3

    paths = [
        (item, digest)
        for item in entries
        if (digest := item.pop("_observed_sha256", None))
    ]
    if not paths or time.monotonic() >= deadline:
        return "link_counts_deferred"
    try:
        with repository_library._library_directory(repo) as library_fd:
            with repository_library._library_lock(library_fd, read_only=True):
                return _read_work_tree_graph(library_fd, repo, paths, deadline)
    except (repository_library.LibraryError, OSError, sqlite3.DatabaseError):
        return "link_counts_deferred"


def _read_work_tree_graph(library_fd, repo, paths, deadline):
    from contextlib import closing

    db = repository_library._open_database_fd(library_fd)
    try:
        before = repository_library._stat_key(os.fstat(db))
        with closing(repository_library._connect_readonly(db)) as conn:
            conn.set_progress_handler(lambda: int(time.monotonic() >= deadline), 500)
            repository_library._validate_database(conn, repo, check_integrity=False)
            status, links = _work_tree_links(conn, paths, deadline)
        named = os.stat(
            repository_library.DATABASE_NAME, dir_fd=library_fd, follow_symlinks=False
        )
        if before != repository_library._stat_key(
            named
        ) or before != repository_library._stat_key(os.fstat(db)):
            return "link_counts_deferred"
        for item, _digest, incoming, outgoing in links:
            item.update(incoming=incoming, outgoing=outgoing)
        return status
    finally:
        os.close(db)


def _work_tree_links(conn, paths, deadline):
    import sqlite3

    graph = repository_library._materialized_graph_id(conn)
    if graph is None:
        return "saved_graph_unavailable", []
    statement = """
        SELECT
            (SELECT COUNT(*) FROM relations
             WHERE graph_id=? AND target_path=p.path AND target_sha256=v.sha256),
            (SELECT COUNT(*) FROM relations
             WHERE graph_id=? AND source_path=p.path AND source_sha256=v.sha256)
        FROM current_files AS p JOIN file_versions AS v ON v.id=p.version_id
        WHERE p.path=? AND v.graph_member=1 AND v.sha256=?
    """
    links = []
    for item, digest in paths:
        if time.monotonic() >= deadline:
            break
        try:
            row = conn.execute(
                statement, (graph, graph, item["path"], digest)
            ).fetchone()
        except sqlite3.OperationalError as error:
            if getattr(error, "sqlite_errorcode", None) != sqlite3.SQLITE_INTERRUPT:
                raise
            break
        if row is not None:
            links.append((item, digest, row[0], row[1]))
    else:
        return (
            "saved_graph_links" if links else "no_matching_saved_graph_paths"
        ), links
    return ("partial_saved_graph_links" if links else "link_counts_deferred"), links


def _work_tree_children(directory_fd, parent, budget):
    children = []
    try:
        with os.scandir(directory_fd) as scan:
            for child in scan:
                if time.monotonic() >= budget["deadline"]:
                    budget["reason"] = "time_limit"
                    break
                if not budget["visits"]:
                    budget["reason"] = "entry_limit"
                    break
                budget["visits"] -= 1
                relative = child.name if parent == "." else parent + "/" + child.name
                if not source_graph._path_text(relative) or any(
                    ord(character) < 32 for character in child.name
                ):
                    continue
                excluded = (
                    child.name in guided_journey.PROJECT_MAP_EXCLUDED_NAMES
                    or repository_library._safe_path_excluded(relative)
                )
                if not excluded or budget["show_ignored"]:
                    children.append((child, relative, excluded))
    except OSError:
        budget["reason"] = "entry_unreadable"
    return sorted(children, key=lambda row: (row[1].casefold(), row[1]))


def _work_tree_entry(directory_fd, child, relative, parent, depth, excluded, budget):
    try:
        info = child.stat(follow_symlinks=False)
    except OSError:
        budget["reason"] = budget["reason"] or "entry_unreadable"
        return None
    kind = {
        stat.S_IFLNK: "symlink",
        stat.S_IFDIR: "directory",
        stat.S_IFREG: "file",
    }.get(stat.S_IFMT(info.st_mode), "special")
    item = {
        "name": child.name,
        "path": relative,
        "parent": parent,
        "depth": depth,
        "kind": kind,
        "scan_state": "excluded_by_policy" if excluded else "observed",
    }
    if not excluded and kind == "file":
        item.update(_work_tree_file(directory_fd, child, relative, info, budget))
    elif not excluded and kind in {"symlink", "special"}:
        item["scan_state"] = f"skipped_{kind}"
    return item


def _work_tree_subdirectory(directory_fd, name, item, entries, budget):
    if item["depth"] >= budget["depth"]:
        item["scan_state"] = "depth_limit_reached"
        budget["reason"] = budget["reason"] or "depth_limit"
        return
    if not budget["visits"]:
        budget["reason"] = budget["reason"] or "entry_limit"
        return
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    try:
        child_fd = os.open(name, flags, dir_fd=directory_fd)
    except OSError:
        item["scan_state"] = "directory_unreadable"
        return
    try:
        _scan_work_tree(child_fd, item["path"], item["depth"] + 1, entries, budget)
    finally:
        os.close(child_fd)


def _scan_work_tree(directory_fd, parent, depth, entries, budget):
    for child, relative, excluded in _work_tree_children(directory_fd, parent, budget):
        if time.monotonic() >= budget["deadline"]:
            budget["reason"] = "time_limit"
            return
        item = _work_tree_entry(
            directory_fd, child, relative, parent, depth, excluded, budget
        )
        if item is None:
            continue
        # Reserve space for delimiters and the graph fields added later.
        budget["response_bytes"] -= len(json.dumps(item).encode()) + 160
        if budget["response_bytes"] < 0:
            budget["reason"] = "response_byte_limit"
            return
        entries.append(item)
        if not excluded and item["kind"] == "directory":
            _work_tree_subdirectory(directory_fd, child.name, item, entries, budget)
        if budget["reason"] in {"response_byte_limit", "time_limit"}:
            return


def _work_tree_source_allowed(relative):
    return (
        relative != "."
        and not repository_library._safe_path_excluded(relative)
        and not any(
            part in guided_journey.PROJECT_MAP_EXCLUDED_NAMES
            for part in relative.split("/")
        )
        and _work_tree_role(relative) in {"implementation", "test", "doc"}
    )


def _work_tree_slice(repo_scope, relative, expected, anchor=None):
    repo = source_graph._scope(repo_scope)
    relative = source_graph._selection(relative)
    if not _work_tree_source_allowed(relative) or not re.fullmatch(
        r"[0-9a-f]{64}", expected
    ):
        raise source_graph.SourceGraphError(
            "Choose one observed source or document.", 403
        )
    target = repo / relative
    with source_graph._directory(target.parent) as parent:
        info = os.stat(target.name, dir_fd=parent, follow_symlinks=False)
        content = _bounded_display_read(
            parent, target.name, info, _WORK_TREE_FILE_BYTES
        )
    if hashlib.sha256(content).hexdigest() != expected:
        raise source_graph.SourceGraphError("File changed; refresh the Work Tree.", 409)
    text = content.decode("utf-8")
    if "\0" in text:
        raise source_graph.SourceGraphError("Binary source is excluded.", 403)
    lines = text.split("\n") if text else []
    if anchor is not None:
        if not re.fullmatch(r"[1-9][0-9]{0,7}", anchor) or int(anchor) > len(lines):
            raise source_graph.SourceGraphError(
                "Choose a line in the verified file.", 400
            )
    start = max(1, int(anchor or 1) - 20)
    end = min(len(lines), start + 60)
    return {
        "repo_scope": str(repo),
        "path": relative,
        "sha256": expected,
        "start_line": start,
        "end_line": end,
        "text": "\n".join(lines[start - 1 : end]),
    }


def _work_tree_frontier(repo, entries):
    unavailable = {"state": "unavailable", "paths": []}
    try:
        paths = _frontier_manifest_paths(repo)
    except (
        working_set.WorkingSetError,
        OSError,
        ValueError,
        TypeError,
        KeyError,
        IndexError,
        AttributeError,
        RecursionError,
    ):
        return unavailable
    if paths is None:
        return unavailable
    matches, remaining = [], 2048
    for item in entries:
        name = item["path"]
        if name in paths:
            remaining -= len(json.dumps(name)) + 1
            if remaining < 0:
                break
            matches.append(name)
    return {"state": "latest_current_task_work_log", "paths": matches}


def _frontier_manifest_paths(repo):
    contract = working_set.load_working_set_contract()
    locations = working_set._paths(repo, contract)
    if locations["lock"].exists() or locations["lock"].is_symlink():
        return None
    target = locations["target"]
    with source_graph._directory(target.parent) as parent:
        info = os.stat(target.name, dir_fd=parent, follow_symlinks=False)
        frontier = json.loads(
            _bounded_display_read(
                parent,
                target.name,
                info,
                contract["capacity"]["maximum_document_bytes"],
            )
        )
    working_set._validate_stored_document(frontier, repo, contract)
    if frontier[
        "status"
    ] != "active" or working_set._utc_now() >= working_set._parse_timestamp(
        frontier["expires_at"], "expires_at"
    ):
        return None
    with source_graph._directory(repo) as parent:
        name = "capability_ledger.json"
        info = os.stat(name, dir_fd=parent, follow_symlinks=False)
        ledger = json.loads(_bounded_display_read(parent, name, info, 1048576))
    action = working_set.validate_programme_next_action(ledger)
    if not action or not any(
        row["id"] == action["id"]
        and row["summary"] == action["summary"]
        and row["status"] in {"pending", "in_progress"}
        for row in frontier["next_actions"]
    ):
        return None
    programme = ledger["completion_programme"]
    entry = programme["progress_tracking"]["work_log"][-1]
    milestone = programme["current_implementation_tranche"][
        "last_verified_engineering_milestone"
    ]
    if entry["entry_id"].lower() not in milestone.lower():
        return None
    return {path for path in entry.get("changed_paths", []) if isinstance(path, str)}


def _build_work_tree(repo_scope, query):
    repo = source_graph._scope(repo_scope)
    maximum_depth = guided_journey._bounded_integer(
        query.get("maximum_depth", [None])[0], 8, 8, "maximum_depth"
    )
    maximum_entries = guided_journey._bounded_integer(
        query.get("maximum_entries", [None])[0], 1500, 1500, "maximum_entries"
    )
    started = time.monotonic()
    budget = {
        "depth": maximum_depth,
        "visits": maximum_entries - 1,
        "line_bytes": _WORK_TREE_LINE_BYTES,
        "response_bytes": _WORK_TREE_RESPONSE_BYTES - 4096,
        "deadline": started + 1.0,
        "show_ignored": query.get("show_ignored", ["false"])[0].lower() == "true",
        "reason": None,
    }
    entries = [
        {
            "path": ".",
            "name": repo.name,
            "kind": "directory",
            "parent": None,
            "depth": 0,
            "scan_state": "observed",
        }
    ]
    with source_graph._directory(repo) as directory_fd:
        _scan_work_tree(directory_fd, ".", 1, entries, budget)
    graph_state = _work_tree_graph(repo, entries, budget["deadline"])
    frontier = _work_tree_frontier(repo, entries)
    return {
        "success": True,
        "schema_version": 1,
        "repo_scope": str(repo),
        "generated_at": guided_journey._timestamp(),
        "read_only": True,
        "state": "truncated" if budget["reason"] else "complete",
        "truncated": bool(budget["reason"]),
        "truncation_reason": budget["reason"],
        "scanned_entries": maximum_entries - budget["visits"],
        "maximum_entries": maximum_entries,
        "maximum_depth": maximum_depth,
        "maximum_response_bytes": _WORK_TREE_RESPONSE_BYTES,
        "line_probe_bytes_reserved": _WORK_TREE_LINE_BYTES - budget["line_bytes"],
        "maximum_line_probe_bytes": _WORK_TREE_LINE_BYTES,
        "elapsed_ms": round((time.monotonic() - started) * 1000, 2),
        "source_graph_state": graph_state,
        "exclusion_policy": "project_map_and_source_graph_private_paths",
        "active_frontier": frontier,
        "entries": entries,
    }
