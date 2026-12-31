"""HeLa Hebbian Association Network and Memory Graph Extractor.

Parses .agents/anisguard-hela-state-v2.txt to extract top memory nodes and coactivation
edges for interactive Cytoscape visualization, balancing everyday newcomer explanations
with exact mathematical weights, coactivation frequencies, and retention metrics.
"""

from __future__ import annotations

import collections
import errno
import hashlib
import itertools
import json
import math
import os
import re
import stat
import struct
import subprocess
import sys
import time
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from anisguard.core import repository_library, source_graph


def _validate_repo_path(repo_path: str | Path) -> Path:
    if not repo_path:
        raise ValueError("Repository path must not be empty.")
    path = Path(repo_path)
    if not path.is_absolute():
        raise ValueError("Repository path must be an absolute path.")
    if any(part.is_symlink() for part in (path, *path.parents)):
        raise ValueError("Repository path must not contain symlinks.")
    try:
        resolved = path.resolve(strict=True)
    except FileNotFoundError:
        raise ValueError(f"Repository directory does not exist: {path}") from None
    if not resolved.is_dir() or str(resolved) != str(repo_path):
        raise ValueError("Repository path must match its canonical directory.")
    return resolved


def _decode_hex_path(hex_str: str) -> str:
    try:
        return bytes.fromhex(hex_str).decode("utf-8", errors="replace")
    except Exception:
        return hex_str


@contextmanager
def _hela_state_lines(state_file: Path, scoped_read: bool):
    if not scoped_read or os.name != "posix":
        with state_file.open("r", encoding="utf-8", errors="replace") as source:
            yield source, os.fstat(source.fileno()).st_mtime_ns
        return
    content, identity = _read_scoped_graph(state_file)
    yield (
        (line.decode("utf-8", "replace") for line in content.split(b"\n")),
        identity.st_mtime_ns,
    )


def _read_scoped_graph(state_file):
    with source_graph._directory(state_file.parent) as directory:
        return _read_graph_at(directory, state_file.name)


def _resolve_hela_state_file(repo: Path) -> Path:
    """Resolve the active HeLa V2 state path honoring C++ env overrides."""
    explicit = os.environ.get("ANISGUARD_HELA_STATE_PATH", "").strip()
    if explicit:
        p = Path(explicit).expanduser()
        return p if p.is_absolute() else (repo / p)
    state_root = os.environ.get("ANISGUARD_STATE_ROOT", "").strip()
    if state_root:
        return Path(state_root).expanduser() / _STATE_NAME
    return repo / ".agents" / _STATE_NAME


def _active_graph_state(repo):
    explicit = os.environ.get("ANISGUARD_HELA_STATE_PATH", "").strip()
    state_root = os.environ.get("ANISGUARD_STATE_ROOT", "").strip()
    if explicit or state_root:
        override = _resolve_hela_state_file(repo)
        return override if override.is_file() else None
    parent = repo / ".agents"
    return next(
        (
            path
            for name in (_STATE_NAME, "anisguard-hela-state.txt")
            if (path := parent / name).is_file()
        ),
        None,
    )


def _graph_view_snapshot(state_file, snapshot, scoped_read):
    if (
        snapshot is not None
        or not scoped_read
        or os.name != "posix"
        or not hasattr(os, "O_NOFOLLOW")
    ):
        return snapshot, "unsupported", None
    snapshot, identity = _read_scoped_graph(state_file)
    mtime_ns = identity.st_mtime_ns
    if state_file.name != _STATE_NAME:
        return snapshot, "unsupported", mtime_ns
    if identity.st_uid != os.geteuid():
        return snapshot, "protected", mtime_ns
    try:
        _, rows = _read_native_rows(snapshot)
    except ReanchorConflict:
        return snapshot, "malformed", mtime_ns
    return snapshot, "available" if rows else "empty", mtime_ns


def _graph_timestamp(mtime_ns):
    if mtime_ns is None:
        return None
    seconds, nanoseconds = divmod(mtime_ns, 1_000_000_000)
    value = datetime.fromtimestamp(seconds, timezone.utc)
    return f"{value:%Y-%m-%dT%H:%M:%S}.{nanoseconds:09d}Z"


def _display_unsigned(value, default):
    return (
        int(value)
        if len(value) <= 20 and value.isascii() and value.isdigit()
        else default
    )


def _classify_tier(repo: Path, full_path: str, kind: str) -> tuple[str, str, str, str]:
    try:
        rel_path = str(Path(full_path).relative_to(repo))
    except ValueError:
        rel_path = Path(full_path).name
    low = rel_path.lower()
    if rel_path == _GENESIS_PATH and kind == "genesis":
        tier = "source"
        everyday_title = "Project Genesis"
        everyday_desc = "The reviewed repository foundation and developer context."
    elif "core" in low or kind == "core":
        tier = "core"
        everyday_title = "Core Memory Invariant"
        everyday_desc = (
            "Bedrock repository facts and permanent safety rules that never decay."
        )
    elif "episodic" in low or kind == "episodic":
        tier = "episodic"
        everyday_title = "Recent Episodic Memory"
        everyday_desc = "A recent conversation decision or verified task outcome."
    elif "archival" in low or kind == "archival":
        tier = "archival"
        everyday_title = "Archived Memory Record"
        everyday_desc = (
            "Preserved historical project milestone or verified older decision."
        )
    else:
        tier = "source"
        everyday_title = "Source Code Evidence"
        everyday_desc = (
            "An indexed source file chunk referenced during code generation."
        )
    return tier, rel_path, everyday_title, everyday_desc


def _hela_display_node(parts):
    try:
        retrievals = int(parts[7])
    except (IndexError, ValueError):
        retrievals = 1
    return {
        "id": parts[1],
        "path": _decode_hex_path(parts[2]),
        "line": _display_unsigned(parts[3], 1),
        "kind": parts[4],
        "retrievals": retrievals,
        "coactivations": 0,
    }


def _hela_display_edge(parts):
    try:
        weight = float(parts[3])
    except ValueError:
        weight = 0.01
    if not math.isfinite(weight):
        return None
    try:
        coactivations = int(parts[4])
    except ValueError:
        coactivations = 1
    return {
        "source": parts[1],
        "target": parts[2],
        "weight": weight,
        "coactivations": coactivations,
        "recorded_together_count": _display_unsigned(parts[4], None),
    }


def _read_hela_view_rows(lines):
    """Parse recoverable display rows without changing the strict writer parser."""
    nodes, edges = {}, []
    retrievals = 0
    for line in lines:
        line = line.strip()
        if line.startswith("retrievals "):
            retrievals = _display_unsigned(line.split()[1], 0)
        elif line.startswith("node "):
            parts = line.split()
            if len(parts) >= 8:
                node = _hela_display_node(parts)
                nodes[node["id"]] = node
        elif line.startswith("edge "):
            parts = line.split()
            if len(parts) >= 5 and (edge := _hela_display_edge(parts)) is not None:
                edges.append(edge)
    return nodes, edges, retrievals


def _edge_activity(raw_edges):
    edge_counts: collections.Counter[str] = collections.Counter()
    recorded = set()
    for edge in raw_edges:
        source, target = edge["source"], edge["target"]
        edge_counts[source] += edge["coactivations"]
        edge_counts[target] += edge["coactivations"]
        if edge["recorded_together_count"]:
            recorded.update((source, target))
    return edge_counts, recorded


def _select_hela_view_nodes(repo, raw_nodes, raw_edges, limit):
    """Rank nodes with the existing per-tier coverage and stable tie order."""
    edge_counts, recorded = _edge_activity(raw_edges)
    for node_id, node in raw_nodes.items():
        node["coactivations"] = edge_counts[node_id]
        node["has_recorded_links"] = node_id in recorded

    for node in raw_nodes.values():
        tier, rel_path, etitle, edesc = _classify_tier(repo, node["path"], node["kind"])
        node["tier"] = tier
        node["rel_path"] = rel_path
        node["everyday_title"] = etitle
        node["everyday_desc"] = edesc
        node["score"] = node["retrievals"] * 3 + node["coactivations"]

    # Stratified tier selection: ensure representation across Core, Archival, Source, and Episodic
    target_limit = max(10, min(limit, 250))
    by_tier: dict[str, list[dict[str, Any]]] = collections.defaultdict(list)
    for node in raw_nodes.values():
        by_tier[node["tier"]].append(node)
    for tier_list in by_tier.values():
        tier_list.sort(key=lambda n: n["score"], reverse=True)

    selected_nodes_list: list[dict[str, Any]] = []
    tier_quotas = {
        "core": min(len(by_tier["core"]), max(3, int(target_limit * 0.15))),
        "archival": min(len(by_tier["archival"]), max(4, int(target_limit * 0.20))),
        "source": min(len(by_tier["source"]), max(5, int(target_limit * 0.30))),
        "episodic": min(len(by_tier["episodic"]), max(5, int(target_limit * 0.35))),
    }
    for tier_name, quota in tier_quotas.items():
        selected_nodes_list.extend(by_tier[tier_name][:quota])

    # Fill remainder up to target_limit with highest scores across all tiers
    selected_node_ids = {n["id"] for n in selected_nodes_list}
    all_ranked = sorted(raw_nodes.values(), key=lambda n: n["score"], reverse=True)
    for n in all_ranked:
        if len(selected_nodes_list) >= target_limit:
            break
        if n["id"] not in selected_node_ids:
            selected_nodes_list.append(n)
            selected_node_ids.add(n["id"])

    # Rank selected nodes by score
    selected_nodes_list.sort(key=lambda n: n["score"], reverse=True)

    return selected_nodes_list, selected_node_ids


def _describe_record(data):
    """Describe the current in-scope record separately from legacy tier ranking."""
    tier = _DISPLAY_TIERS.get(data["path"], "source")
    data["display_tier"] = tier
    if not data["in_repository"]:
        data["record_role_hint"] = "A saved reference outside the current repository."
    elif tier == "archival" and data.get("has_recorded_links"):
        data["record_role_hint"] = (
            "An older record with saved links showing which project evidence was "
            "retrieved alongside it. It can help you revisit earlier decisions."
        )
    else:
        data["record_role_hint"] = _RECORD_ROLE_HINTS[tier]


def _format_hela_node(repo, node):
    path = Path(node["path"])
    data = {
        "id": node["id"],
        "label": f"{path.name}:{node['line']}",
        "path": node.get("rel_path") or path.name,
        "in_repository": path.is_relative_to(repo),
        "line": node["line"],
        "tier": node["tier"],
        "kind": node["kind"],
        "retrievals": node["retrievals"],
        "coactivations": node["coactivations"],
        "size": max(24, min(65, 22 + node["retrievals"] * 2 + node["coactivations"])),
        "everyday_title": node["everyday_title"],
        "everyday_desc": node["everyday_desc"],
        "has_recorded_links": node["has_recorded_links"],
        "plain_excerpt": None,
    }
    _describe_record(data)
    return {"data": data}


def parse_hela_state(
    repo_path: str | Path,
    limit: int = 80,
    *,
    scoped_read: bool = False,
    _snapshot: bytes | None = None,
) -> dict[str, Any]:
    """Parses native HeLa state or synthesizes memory tier graph if uninitialized."""
    repo = _validate_repo_path(repo_path)
    state_file = (
        _active_graph_state(repo)
        if _snapshot is None
        else repo / ".agents" / _STATE_NAME
    )
    if state_file is None:
        return _synthesize_baseline_graph(repo)

    try:
        _snapshot, maintenance, mtime_ns = _graph_view_snapshot(
            state_file, _snapshot, scoped_read
        )
        with _hela_snapshot_lines(state_file, scoped_read, _snapshot, mtime_ns) as (
            lines,
            mtime_ns,
        ):
            raw_nodes, raw_edges, total_retrievals = _read_hela_view_rows(lines)
    except OSError as err:
        raise ValueError(f"Failed to read HeLa state: {err}") from err

    selected_nodes_list, selected_node_ids = _select_hela_view_nodes(
        repo, raw_nodes, raw_edges, limit
    )

    cytoscape_nodes = [_format_hela_node(repo, node) for node in selected_nodes_list]

    # Filter edges connecting only selected nodes
    cytoscape_edges = []
    edge_idx = 0
    for e in raw_edges:
        if e["source"] in selected_node_ids and e["target"] in selected_node_ids:
            edge_idx += 1
            width = max(1.2, min(7.0, e["weight"] * 18.0 + (e["coactivations"] * 0.4)))
            cytoscape_edges.append(
                {
                    "data": {
                        "id": f"e-{edge_idx}",
                        "source": e["source"],
                        "target": e["target"],
                        "weight": round(e["weight"], 5),
                        "coactivations": e["coactivations"],
                        "recorded_together_count": e["recorded_together_count"],
                        "width": round(width, 2),
                    }
                }
            )

    return {
        "success": True,
        "repo_scope": str(repo),
        "state_updated_at": _graph_timestamp(mtime_ns),
        "anchor_maintenance": maintenance == "available",
        "anchor_maintenance_status": maintenance,
        "nodes": cytoscape_nodes,
        "edges": cytoscape_edges,
        "stats": {
            "total_nodes": len(raw_nodes),
            "total_edges": len(raw_edges),
            "rendered_nodes": len(cytoscape_nodes),
            "rendered_edges": len(cytoscape_edges),
            "total_retrievals": total_retrievals,
            "source": str(state_file.relative_to(repo)),
        },
    }


@contextmanager
def _hela_snapshot_lines(state_file, scoped_read, snapshot, mtime_ns):
    if snapshot is None:
        with _hela_state_lines(state_file, scoped_read) as lines:
            yield lines
    else:
        yield (
            (line.decode("utf-8", "replace") for line in snapshot.split(b"\n")),
            mtime_ns,
        )


def _synthesize_baseline_graph(repo: Path) -> dict[str, Any]:
    """Synthesizes an introductory memory graph when native HeLa state file is not yet created."""
    nodes = []
    edges = []

    ep_file = repo / ".agents" / "memory" / "episodic_memory.md"

    nodes.append(
        {
            "data": {
                "id": "node-core-1",
                "label": "core_memory.md:1",
                "path": ".agents/memory/core_memory.md",
                "line": 1,
                "tier": "core",
                "kind": "core",
                "retrievals": 5,
                "coactivations": 3,
                "size": 42,
                "everyday_title": "Core Memory Invariant",
                "everyday_desc": "Bedrock project identity and architecture rules.",
            }
        }
    )

    nodes.append(
        {
            "data": {
                "id": "node-patterns-1",
                "label": "project_patterns.md:1",
                "path": ".agents/memory/project_patterns.md",
                "line": 1,
                "tier": "core",
                "kind": "core",
                "retrievals": 3,
                "coactivations": 2,
                "size": 36,
                "everyday_title": "Project Patterns",
                "everyday_desc": "Verified engineering conventions and testing patterns.",
            }
        }
    )

    if ep_file.is_file():
        nodes.append(
            {
                "data": {
                    "id": "node-episodic-1",
                    "label": "episodic_memory.md:1",
                    "path": ".agents/memory/episodic_memory.md",
                    "line": 1,
                    "tier": "episodic",
                    "kind": "episodic",
                    "retrievals": 4,
                    "coactivations": 2,
                    "size": 38,
                    "everyday_title": "Recent Episodic Memory",
                    "everyday_desc": "Active task decisions and verified outcomes.",
                }
            }
        )
        edges.append(
            {
                "data": {
                    "id": "e-1",
                    "source": "node-core-1",
                    "target": "node-episodic-1",
                    "weight": 0.045,
                    "coactivations": 2,
                    "width": 2.5,
                }
            }
        )

    edges.append(
        {
            "data": {
                "id": "e-2",
                "source": "node-core-1",
                "target": "node-patterns-1",
                "weight": 0.062,
                "coactivations": 3,
                "width": 3.0,
            }
        }
    )

    return {
        "success": True,
        "repo_scope": str(repo),
        "state_updated_at": None,
        "anchor_maintenance": False,
        "anchor_maintenance_status": "empty",
        "nodes": nodes,
        "edges": edges,
        "stats": {
            "total_nodes": len(nodes),
            "total_edges": len(edges),
            "rendered_nodes": len(nodes),
            "rendered_edges": len(edges),
            "total_retrievals": 1,
            "source": "memory_baseline_synthesis",
        },
    }


# Spatial hints describe the current source passages selected for this map.
# The HeLa weights and retrieval counts remain historical measurements.
_MEMORY_FILES = frozenset(
    f".agents/memory/{name}.md"
    for name in (
        "core_memory",
        "episodic_memory",
        "archival_memory",
        "project_genesis",
        "project_patterns",
        "pattern_archive",
    )
)
_MEMORY_HEADING = re.compile(rb"^#{1,3}[ \t]+")
_GENESIS_PATH = ".agents/memory/project_genesis.md"
_EPISODIC_PATH = ".agents/memory/episodic_memory.md"
_ARCHIVAL_PATH = ".agents/memory/archival_memory.md"
_DISPLAY_TIERS = {
    ".agents/memory/core_memory.md": "core",
    ".agents/memory/project_patterns.md": "core",
    ".agents/memory/pattern_archive.md": "archival",
    _EPISODIC_PATH: "episodic",
    _ARCHIVAL_PATH: "archival",
    _GENESIS_PATH: "genesis",
}
_RECORD_ROLE_HINTS = {
    "core": "A project rule or fact kept for future work.",
    "episodic": "A record of recent work that helps pick up a decision or task.",
    "archival": "A saved milestone you can look up to understand earlier choices.",
    "source": "A file location in the saved retrieval history.",
    "genesis": "The reviewed project origin, purpose and boundaries.",
}
_REANCHOR_FILES = frozenset(
    {
        ".agents/memory/core_memory.md",
        _EPISODIC_PATH,
        _ARCHIVAL_PATH,
        _GENESIS_PATH,
    }
)
_SPATIAL_READ_BUDGET = 8 * 1024 * 1024
_MAX_SPATIAL_FILE_BYTES = 1024 * 1024
_MAX_WORK_TREE_PROOF_BYTES = 256 * 1024
_MAX_MEMORY_PASSAGE_BYTES = 4096  # Native memory-spatial-clusters input contract.
_MAX_EXCERPT_CHARS = 260
_SUMMARY_LINE = re.compile(r"^[ \t]*[-*][ \t]+Summary:[ \t]*(.+)", re.I | re.M)
_MARKDOWN_MARKER = re.compile(r"^(?:#{1,6}|[-*]|\d+\.)\s+")
_MEMORY_FIELD = re.compile(r"^[-*]\s+[A-Za-z][A-Za-z-]*:")
_CAMEL_BOUNDARY = re.compile(r"(?<=[a-z])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])")
_MAX_REANCHOR_HASH_BYTES = 32 * 1024 * 1024
_MAX_REANCHOR_SEPARATOR_LINES = 32
_MAX_HELA_SNAPSHOT_BYTES = 8 * 1024 * 1024
_STATE_NAME = "anisguard-hela-state-v2.txt"
_REANCHOR_LIMIT = 90  # The Memory Bubble Map requests this many records.
_NODE_ID = re.compile(r"node-[a-f0-9]{16}\Z")
_ROTATION_FIELDS = re.compile(
    rb"(?m)^- Temporal-status: archived\n- Archived-at: "
    rb"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z\n"
)

_CONTROL_BYTES = bytes.maketrans(
    bytes(range(32)),
    bytes(value if value in {9, 10, 13} else 32 for value in range(32)),
)


def _read_spatial_file(
    repo: Path, relative: str, remaining: int
) -> tuple[bytes, str | None, int]:
    parts = relative.split("/")
    memory = relative in _MEMORY_FILES
    if not memory and (
        not repository_library._file_kind(relative)
        or repository_library._safe_path_excluded(relative)
        or any(
            repository_library._reason_for_excluded(
                part, "/".join(parts[: index + 1]), index < len(parts) - 1
            )
            for index, part in enumerate(parts)
        )
    ):
        return b"", "excluded_source", 0
    limit = 8192 if relative == _GENESIS_PATH else _MAX_SPATIAL_FILE_BYTES
    charged = 0
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    try:
        with source_graph._directory(repo.joinpath(*parts[:-1])) as folder:
            with os.fdopen(os.open(parts[-1], flags, dir_fd=folder), "rb") as stream:
                before = os.fstat(stream.fileno())
                if not stat.S_ISREG(before.st_mode) or before.st_nlink != 1:
                    return b"", "unsafe_source", charged
                if before.st_size > min(remaining, limit):
                    return b"", "source_read_limit", charged
                charged = before.st_size
                raw = stream.read(before.st_size + 1)
                charged = len(raw)
                identity = source_graph._stat_key(before)
                opened = os.fstat(stream.fileno())
                named = os.stat(parts[-1], dir_fd=folder, follow_symlinks=False)
                if (
                    len(raw) != before.st_size
                    or source_graph._stat_key(opened) != identity
                    or source_graph._stat_key(named) != identity
                ):
                    return b"", "source_changed_during_read", charged
    except FileNotFoundError:
        return b"", "missing_source", charged
    except (OSError, ValueError):
        return b"", "unsafe_source", charged
    try:
        raw.decode("utf-8")
    except UnicodeDecodeError:
        return b"", "non_text_source", charged
    return (b"", "non_text_source", charged) if b"\0" in raw else (raw, None, charged)


def _memory_blocks(raw: bytes) -> dict[int, tuple[int, bytes]]:
    # Mirror the repository-memory branch of native parseMarkdown. The final
    # LF is not an extra line and native appends LF to a partial last line.
    lines = raw.split(b"\n")
    if lines[-1] == b"":
        lines.pop()
    anchors = [
        (index, line) for index, line in enumerate(lines) if _MEMORY_HEADING.match(line)
    ]
    blocks = {}
    first_anchor = anchors[0][0] if anchors else len(lines)
    if first_anchor:
        blocks[1] = (first_anchor, b"\n".join(lines[:first_anchor]) + b"\n")
    for ordinal, (start, heading) in enumerate(anchors):
        end = anchors[ordinal + 1][0] if ordinal + 1 < len(anchors) else len(lines)
        if end > start + 1:
            body = b"\n".join(lines[start + 1 : end])
            blocks[start + 1] = (end, heading + b"\n" + body + b"\n")
    return blocks


_FNV1A_64_OFFSET_BASIS = 14695981039346656037
_ROTATING_MEMORY_LOG_NAMES = frozenset(
    {
        "episodic_memory.md",
        "archival_memory.md",
        "global_episodic.md",
        "global_archival.md",
    }
)


def _is_rotating_memory_log_file(path: Path) -> bool:
    return path.name.lower() in _ROTATING_MEMORY_LOG_NAMES


def _native_memory_id(path: Path, line: int, block: bytes) -> str:
    # Match stableHeLaNodeId in gem-core.cpp: rotating memory logs hash
    # genericPath + "\n" + trimmed content without lineStart; non-rotating
    # files hash genericPath + "\n{line}\n" + exact block bytes.
    payload = block.rstrip(b"\n\r \t") if _is_rotating_memory_log_file(path) else block
    return f"node-{_fnv1a(payload, _native_node_prefix(path, line)):016x}"


def _native_node_prefix(path: Path, line: int) -> int:
    generic = path.as_posix().encode("utf-8", errors="surrogateescape")
    if _is_rotating_memory_log_file(path):
        return _fnv1a(generic + b"\n", _FNV1A_64_OFFSET_BASIS)
    return _fnv1a(generic + f"\n{line}\n".encode("ascii"), _FNV1A_64_OFFSET_BASIS)


def _fnv1a(raw: bytes, value: int) -> int:
    for byte in raw:
        value = ((value ^ byte) * 1099511628211) & 0xFFFFFFFFFFFFFFFF
    return value


def _spatial_path_eligible(data, relative):
    return bool(
        data.get("in_repository")
        and relative
        and all(part not in {"", ".", ".."} for part in relative.split("/"))
    )


def _verified_memory_passage(relative, data, line, bounds):
    end, block = bounds
    if (
        relative in {_EPISODIC_PATH, _ARCHIVAL_PATH}
        and b"[csm compaction]" in block.lower()
    ):
        data["placement_reason"] = "excluded_memory_block"
        return None
    data["memory_record_lines"] = [line, end]
    return block[:_MAX_MEMORY_PASSAGE_BYTES]


def _archived_episodic_preimages(block):
    # Native rotation changes these fields and may insert a blank separator.
    # A reconstruction is only a candidate until its old native ID matches.
    if not block.startswith(b"### Archived episode "):
        return ()
    matches = list(_ROTATION_FIELDS.finditer(block))
    if len(matches) != 1:
        return ()
    match = matches[0]
    before = b"### Episode " + block[len(b"### Archived episode ") : match.start()]
    after = block[match.end() :]
    if not after.startswith(b"- Source:") and after.strip(b"\n"):
        return ()
    return tuple(
        before + temporal + after for temporal in (b"- Temporal-status: active\n", b"")
    )


def _anchor_preimages(relative, target, block):
    if target != relative and not block.startswith(b"### Episode "):
        return _archived_episodic_preimages(block)
    if target == _EPISODIC_PATH and block.startswith(b"### Episode "):
        # Rotation can insert an active status into a retained legacy record.
        marker = b"\n- Temporal-status: active\n- Source:"
        if block.count(marker) == 1:
            return block, block.replace(marker, b"\n- Source:", 1)
    return (block,)


def _anchor_hash_work(original):
    body_bytes = len(original.rstrip(b"\n"))
    return max(len(original), body_bytes + _MAX_REANCHOR_SEPARATOR_LINES)


def _anchor_whitespace_ids(original, prefix, *, rotating=False):
    # Native rotation and appends can insert separator lines. Hash the body
    # once, then check exact native IDs for the rotating trimmed form and
    # bounded trailing-newline separator variants.
    if rotating:
        yield _fnv1a(original.rstrip(b"\n\r \t"), prefix)
    body = original.rstrip(b"\n")
    exact = len(original) - len(body)
    value = _fnv1a(body, prefix)
    for count in range(1, max(exact, _MAX_REANCHOR_SEPARATOR_LINES) + 1):
        value = ((value ^ 10) * 1099511628211) & 0xFFFFFFFFFFFFFFFF
        if count <= _MAX_REANCHOR_SEPARATOR_LINES or count == exact:
            yield value


class _MemoryAnchorResolver:
    def __init__(self, repo):
        self.repo = repo
        self.files = {}
        self.candidates = {}
        self.matches = {}
        self.read_remaining = _SPATIAL_READ_BUDGET
        self.hash_remaining = _MAX_REANCHOR_HASH_BYTES

    def _file(self, relative):
        if relative not in self.files:
            raw, reason, charged = _read_spatial_file(
                self.repo, relative, self.read_remaining
            )
            self.read_remaining -= charged
            self.files[relative] = (
                _memory_blocks(raw),
                reason,
                hashlib.sha256(raw).hexdigest(),
            )
        return self.files[relative]

    def _candidates(self, relative):
        if relative not in self.candidates:
            targets = (
                (relative, _ARCHIVAL_PATH)
                if relative == _EPISODIC_PATH
                else (relative,)
            )
            candidates = []
            for target in targets:
                blocks, reason, _ = self._file(target)
                if reason and reason != "missing_source":
                    self.candidates[relative] = ([], reason)
                    return self.candidates[relative]
                for line, bounds in blocks.items():
                    block = bounds[1]
                    candidates.extend(
                        (target, line, bounds, original)
                        for original in _anchor_preimages(relative, target, block)
                    )
            self.candidates[relative] = (candidates, None)
        return self.candidates[relative]

    def prepare(self, nodes):
        stale = collections.defaultdict(set)
        for node in nodes:
            data = node["data"]
            relative, line, node_id = data["path"], data["line"], data["id"]
            if relative not in _MEMORY_FILES or not _spatial_path_eligible(
                data, relative
            ):
                continue
            blocks, reason, _ = self._file(relative)
            bounds = blocks.get(line)
            if (
                bounds
                and _native_memory_id(self.repo / relative, line, bounds[1]) == node_id
            ):
                self.matches[node_id] = (relative, line, bounds)
            elif (
                relative in _REANCHOR_FILES
                and _NODE_ID.fullmatch(node_id)
                and reason in {None, "missing_source"}
            ):
                stale[(relative, line)].add(node_id)
            else:
                data["placement_reason"] = reason or "stale_memory_anchor"
        for (relative, line), node_ids in stale.items():
            self._find_moved(relative, line, node_ids)

    def _find_moved(self, relative, old_line, node_ids):
        candidates, reason = self._candidates(relative)
        cost = sum(_anchor_hash_work(row[3]) for row in candidates)
        if reason or cost > self.hash_remaining:
            reason = reason or "anchor_search_limit"
            for node_id in node_ids:
                self.matches[node_id] = reason
            return
        self.hash_remaining -= cost
        source_path = self.repo / relative
        rotating = _is_rotating_memory_log_file(source_path)
        prefix = _native_node_prefix(source_path, old_line)
        wanted = {int(node_id[5:], 16): node_id for node_id in node_ids}
        matches = collections.defaultdict(dict)
        for target, line, bounds, original in candidates:
            for candidate_id in _anchor_whitespace_ids(
                original, prefix, rotating=rotating
            ):
                matched = wanted.get(candidate_id)
                if matched:
                    matches[matched][target, line] = (target, line, bounds)
        for node_id in node_ids:
            found = matches[node_id]
            self.matches[node_id] = (
                next(iter(found.values()))
                if len(found) == 1
                else "ambiguous_memory_anchor"
                if found
                else "stale_memory_anchor"
            )

    def passage(self, data):
        match = self.matches.get(data["id"])
        if match is None:
            return None
        if isinstance(match, str):
            data["placement_reason"] = match
            return None
        relative, line, bounds = match
        block = _verified_memory_passage(relative, data, line, bounds)
        if block is not None and (relative, line) != (data["path"], data["line"]):
            data["recorded_anchor"] = {"path": data["path"], "line": data["line"]}
            data.update(
                path=relative,
                line=line,
                label=f"{Path(relative).name}:{line}",
                anchor_status="reanchored_read_view",
            )
            _describe_record(data)
        return block


class ReanchorConflict(ValueError):
    """The reviewed graph or its source proof no longer applies."""


def _read_graph_at(directory, name=_STATE_NAME, *, owner=False):
    if os.name != "posix":
        raise ReanchorConflict("Owned HeLa graph files require POSIX file handles.")
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    with os.fdopen(os.open(name, flags, dir_fd=directory), "rb") as stream:
        before = os.fstat(stream.fileno())
        if (
            not stat.S_ISREG(before.st_mode)
            or before.st_nlink != 1
            or before.st_size > _MAX_HELA_SNAPSHOT_BYTES
            or (owner and before.st_uid != os.geteuid())
        ):
            raise ReanchorConflict(
                "The HeLa state or recovery file is unsafe or too large."
            )
        raw = stream.read(_MAX_HELA_SNAPSHOT_BYTES + 1)
        if len(raw) != before.st_size or _changed_at(
            directory, name, before, stream.fileno()
        ):
            raise ReanchorConflict(
                "The HeLa state or recovery file changed during the read."
            )
        return raw, before


def _changed_at(directory, name, original, fd=None):
    expected = source_graph._stat_key(original)
    return (
        fd is not None and source_graph._stat_key(os.fstat(fd)) != expected
    ) or source_graph._stat_key(
        os.stat(name, dir_fd=directory, follow_symlinks=False)
    ) != expected


_NATIVE_SIZE_MAX = (1 << (8 * struct.calcsize("P"))) - 1
_NATIVE_TIME_MAX = (1 << 63) - 1
_NATIVE_NODE_ID = re.compile(rb"node-[0-9a-f]{16}\Z")
_NATIVE_NAME = re.compile(rb"[A-Za-z][A-Za-z0-9_-]*\Z")
_NATIVE_RECEIPT = re.compile(rb"hela-receipt-[0-9]+\Z")
_NATIVE_HEX = re.compile(rb"(?:[0-9a-fA-F]{2})+\Z")
_NATIVE_WEIGHT = re.compile(rb"(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?\Z")
_NATIVE_SECTION = {
    b"nodes": (b"node", 10),
    b"edges": (b"edge", 7),
    b"accesses": (b"access", 3),
    b"events": (b"event", 10),
}


def _native_unsigned(value, maximum=_NATIVE_SIZE_MAX):
    return len(value) <= 20 and value.isdigit() and int(value) <= maximum


def _native_hexdigest(value):
    return len(value) <= 8192 and bool(_NATIVE_HEX.fullmatch(value))


def _valid_native_node(row):
    return (
        _NATIVE_NODE_ID.fullmatch(row[1])
        and _native_hexdigest(row[2])
        and b"\0" not in bytes.fromhex(row[2].decode("ascii"))
        and _native_unsigned(row[3], (1 << 31) - 1)
        and int(row[3]) > 0
        and _NATIVE_NAME.fullmatch(row[4])
        and row[8] in {b"0", b"1"}
        and all(_native_unsigned(row[index], _NATIVE_TIME_MAX) for index in (5, 6, 9))
        and _native_unsigned(row[7])
    )


def _valid_native_event(row):
    return (
        _NATIVE_RECEIPT.fullmatch(row[1])
        and _NATIVE_NAME.fullmatch(row[3])
        and row[5] in {b"0", b"1"}
        and row[7] in {b"0", b"1"}
        and all(_native_unsigned(row[index], _NATIVE_TIME_MAX) for index in (4, 6, 8))
        and _native_hexdigest(row[9])
    )


def _valid_native_values(row):
    tag = row[0]
    if tag == b"node":
        return _valid_native_node(row)
    if tag == b"event":
        return _valid_native_event(row)
    if tag == b"access":
        return _native_unsigned(row[2])
    return (
        row[1] < row[2]
        and _NATIVE_WEIGHT.fullmatch(row[3])
        and 0 <= float(row[3]) <= 1
        and all(_native_unsigned(field) for field in row[4:])
    )


def _native_section_rows(lines, index, header, count):
    tag, width = _NATIVE_SECTION[header]
    end = index + 1 + count
    if end > len(lines):
        raise ReanchorConflict("The saved graph has an incomplete section.")
    rows = {}
    for row_index in range(index + 1, end):
        row = lines[row_index].split()
        if len(row) != width or row[0] != tag or not _valid_native_values(row):
            raise ReanchorConflict("The saved graph contains an invalid native record.")
        rows[row_index] = row
    return end, rows


def _check_native_references(rows):
    records = collections.defaultdict(list)
    for row in rows.values():
        tag, identifier = row[:2]
        records[tag].append((identifier, row[2]) if tag == b"edge" else identifier)
    if any(len(ids) != len(set(ids)) for ids in records.values()):
        raise ReanchorConflict("The saved graph contains duplicate identities.")
    known = set(records[b"node"])
    referenced = {node for edge in records[b"edge"] for node in edge}
    referenced.update(records[b"access"])
    referenced.update(row[2] for row in rows.values() if row[0] == b"event")
    if not referenced <= known:
        raise ReanchorConflict("The saved graph has inconsistent node references.")


def _read_native_rows(raw):
    lines = raw.split(b"\n")
    if len(lines) < 4 or lines[0].rstrip(b"\r") != b"ANISGUARD_HELA_STATE_V2":
        raise ReanchorConflict(
            "The saved graph is not a recognized native V2 snapshot."
        )
    retrievals = lines[1].split()
    if (
        len(retrievals) != 2
        or retrievals[0] != b"retrievals"
        or not _native_unsigned(retrievals[1])
    ):
        raise ReanchorConflict("The saved graph retrieval count is invalid.")
    index = 2
    rows = {}
    for header in _NATIVE_SECTION:
        fields = lines[index].split() if index < len(lines) else []
        if header in {b"accesses", b"events"} and (not fields or fields[0] != header):
            continue
        if len(fields) != 2 or fields[0] != header or not _native_unsigned(fields[1]):
            raise ReanchorConflict("The saved graph section headers are invalid.")
        index, section = _native_section_rows(lines, index, header, int(fields[1]))
        rows.update(section)
    if any(line.strip() for line in lines[index:]):
        raise ReanchorConflict("The saved graph has unrecognized trailing records.")
    _check_native_references(rows)
    return lines, rows


def _review_candidates(repo):
    try:
        with source_graph._directory(repo / ".agents" / "memory") as folder:
            data, _ = _read_graph_at(folder, "hela_consolidation_candidates.md")
    except FileNotFoundError:
        return b""
    return data


def _migration_blocks(rows, anchors, candidates):
    known = {row[1] for row in rows.values() if row[0] == b"node"}
    historical = {row[2] for row in rows.values() if row[0] == b"event"}
    # Existing native review records use node IDs as historical provenance.
    historical.update(re.findall(rb"node-[a-f0-9]{16}\b", candidates))
    targets = collections.Counter(move["new_id"] for move in anchors.values())
    blocked = {}
    for old, move in anchors.items():
        new = move["new_id"].encode("ascii")
        if old in historical:
            blocked[old] = "historical_reference"
        elif (new != old and new in known) or targets[move["new_id"]] != 1:
            blocked[old] = "occupied_graph_identity"
    return blocked


def _rewrite_graph(lines, rows, moves, repo):
    new_ids = {old: move["new_id"].encode("ascii") for old, move in moves.items()}
    for index, row in rows.items():
        tag = row[0]
        if tag == b"node" and row[1] in moves:
            move = moves[row[1]]
            target = move["to"]
            kind = b"archival" if target["path"] == _ARCHIVAL_PATH else row[4]
            row[1:5] = [
                new_ids[row[1]],
                os.fsencode(repo / target["path"]).hex().encode("ascii"),
                str(target["line"]).encode("ascii"),
                kind,
            ]
        elif tag == b"edge" and (row[1] in new_ids or row[2] in new_ids):
            row[1:3] = sorted(new_ids.get(node, node) for node in row[1:3])
        elif tag == b"access" and row[1] in new_ids:
            row[1] = new_ids[row[1]]
        else:
            continue
        lines[index] = b" ".join(row) + (b"\r" if lines[index].endswith(b"\r") else b"")
    return b"\n".join(lines)


def _reanchor_plan(repo, raw):
    lines, rows = _read_native_rows(raw)
    graph = parse_hela_state(repo, limit=_REANCHOR_LIMIT, _snapshot=raw)
    resolver = _MemoryAnchorResolver(repo)
    resolver.prepare(graph["nodes"])
    anchors = {}
    for node in graph["nodes"]:
        data = node["data"]
        resolver.passage(data)
        if data.get("anchor_status") != "reanchored_read_view":
            continue
        path, line, bounds = resolver.matches[data["id"]]
        anchors[data["id"].encode("ascii")] = {
            "old_id": data["id"],
            "new_id": _native_memory_id(repo / path, line, bounds[1]),
            "from": data["recorded_anchor"],
            "to": {"path": path, "line": line},
        }
    candidates = _review_candidates(repo)
    blocked = _migration_blocks(rows, anchors, candidates)
    changes = {key: move for key, move in anchors.items() if key not in blocked}
    result = _rewrite_graph(lines, rows, changes, repo)
    plan = {
        "repo_scope": str(repo),
        "target": f".agents/{_STATE_NAME}",
        "pre_sha256": hashlib.sha256(raw).hexdigest(),
        "post_sha256": hashlib.sha256(result).hexdigest(),
        "source_proofs": {
            key: [value[1], value[2]] for key, value in resolver.files.items()
        },
        "review_candidates_sha256": hashlib.sha256(candidates).hexdigest(),
        "moves": list(changes.values()),
        "held": [{**anchors[key], "reason": reason} for key, reason in blocked.items()],
        "unresolved": dict(
            collections.Counter(
                node["data"]["placement_reason"]
                for node in graph["nodes"]
                if "placement_reason" in node["data"]
            )
        ),
    }
    plan["preview_id"] = hashlib.sha256(
        json.dumps(plan, sort_keys=True).encode()
    ).hexdigest()
    return plan, result


def _inode(item):
    return item.st_dev, item.st_ino


def _require_directory(path, fd):
    with source_graph._directory(path) as named:
        if _inode(os.fstat(named)) != _inode(os.fstat(fd)):
            raise ReanchorConflict("The repository directory moved during the repair.")


def _flock_with_retry(
    fd: int, *, attempts: int, delay_s: float, raise_conflict: bool = False
) -> None:
    import fcntl

    retry_errnos = {errno.EINTR, errno.EWOULDBLOCK, errno.EAGAIN}
    for attempt in range(max(1, attempts)):
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return
        except BlockingIOError:
            if attempt + 1 >= attempts:
                if raise_conflict:
                    raise ReanchorConflict(
                        "HeLa state lock busy after retry budget."
                    ) from None
                raise
            time.sleep(delay_s)
        except OSError as exc:
            if exc.errno not in retry_errnos or attempt + 1 >= attempts:
                if raise_conflict and exc.errno in retry_errnos:
                    raise ReanchorConflict(
                        "HeLa state lock busy after retry budget."
                    ) from None
                raise
            time.sleep(delay_s)


def _check_safe_lock_fd(fd: int, message: str) -> os.stat_result:
    info = os.fstat(fd)
    if (
        not stat.S_ISREG(info.st_mode)
        or info.st_size != 0
        or info.st_nlink != 1
        or info.st_uid != os.geteuid()
    ):
        raise ReanchorConflict(message)
    return info


@contextmanager
def _native_graph_lock(repo, agents, *, attempts: int = 25, delay_s: float = 0.02):
    name = _STATE_NAME + ".lock"
    flags = os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK
    fd = os.open(name, flags, 0o600, dir_fd=agents)
    try:
        _flock_with_retry(fd, attempts=attempts, delay_s=delay_s, raise_conflict=False)
        lock = _check_safe_lock_fd(fd, "The native graph lock is unsafe.")

        def verify():
            _require_directory(repo / ".agents", agents)
            if _changed_at(agents, name, lock, fd):
                raise ReanchorConflict(
                    "The native graph lock changed during the repair."
                )

        verify()
        yield verify
    finally:
        os.close(fd)


@contextmanager
def _hela_lock_posix(parent: Path, lock_name: str, attempts: int, delay_s: float):
    with source_graph._directory(parent) as dir_fd:
        flags = (
            os.O_RDWR
            | os.O_CREAT
            | os.O_NOFOLLOW
            | os.O_NONBLOCK
            | getattr(os, "O_CLOEXEC", 0)
        )
        fd = os.open(lock_name, flags, 0o600, dir_fd=dir_fd)
        try:
            _flock_with_retry(
                fd, attempts=attempts, delay_s=delay_s, raise_conflict=True
            )
            _check_safe_lock_fd(fd, "HeLa state lock file is unsafe.")
            yield
        finally:
            os.close(fd)


@contextmanager
def _hela_lock_windows(lock_path: Path, attempts: int, delay_s: float):
    import msvcrt

    if lock_path.is_symlink():
        raise ReanchorConflict("HeLa state lock file is a symlink.")
    flags = os.O_RDWR | os.O_CREAT | getattr(os, "O_BINARY", 0)
    fd = os.open(lock_path, flags, 0o600)
    locked = False
    try:
        for attempt in range(max(1, attempts)):
            try:
                os.lseek(fd, 0, os.SEEK_SET)
                msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
                locked = True
                break
            except OSError:
                if attempt + 1 >= attempts:
                    raise ReanchorConflict(
                        "HeLa state lock busy after retry budget."
                    ) from None
                time.sleep(delay_s)
        yield
    finally:
        if locked:
            try:
                os.lseek(fd, 0, os.SEEK_SET)
                msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
            except OSError as exc:
                sys.stderr.write(f"[hela_graph] Windows lock release failed: {exc}\n")
        os.close(fd)


@contextmanager
def _hela_state_lock(state_file: Path, *, attempts: int = 25, delay_s: float = 0.02):
    """Cross-platform exclusive lock on <state_file>.lock matching C++ HeLaWriteLock."""
    parent = state_file.parent
    parent.mkdir(parents=True, exist_ok=True)
    lock_path = parent / f"{state_file.name}.lock"
    if os.name == "posix":
        with _hela_lock_posix(parent, lock_path.name, attempts, delay_s):
            yield
        return
    with _hela_lock_windows(lock_path, attempts, delay_s):
        yield


@contextmanager
def _memory_rotation_lock(repo):
    path = repo / ".agents" / "memory"
    name = ".checkpoint.lock"
    with source_graph._directory(path) as folder:
        os.mkdir(name, 0o700, dir_fd=folder)
        lock = os.stat(name, dir_fd=folder, follow_symlinks=False)
        try:

            def verify():
                _require_directory(path, folder)
                if _changed_at(folder, name, lock):
                    raise ReanchorConflict(
                        "The memory rotation lock changed during the repair."
                    )
                try:
                    os.stat(
                        ".memory-consolidation.pending",
                        dir_fd=folder,
                        follow_symlinks=False,
                    )
                except FileNotFoundError:
                    return
                raise ReanchorConflict(
                    "A memory rotation requires recovery before graph repair."
                )

            verify()
            yield verify
        finally:
            if not _changed_at(folder, name, lock):
                os.rmdir(name, dir_fd=folder)


@contextmanager
def _reanchor_receipt_scope(repo, receipt_id, *, create):
    # Refuse a redirected recovery path. Receipt data belongs to this repository only.
    relative = (".codex", "recovery", "hela-reanchor", receipt_id)
    path = repo
    for component in relative:
        with source_graph._directory(path) as parent:
            if create:
                try:
                    os.mkdir(component, 0o700, dir_fd=parent)
                except FileExistsError:
                    pass
                os.fsync(parent)
            path /= component
            if not stat.S_ISDIR(
                os.stat(component, dir_fd=parent, follow_symlinks=False).st_mode
            ):
                raise ReanchorConflict("The HeLa recovery directory is unsafe.")
    with source_graph._directory(path) as folder:
        if os.fstat(folder).st_uid != os.geteuid() or os.fstat(folder).st_mode & 0o077:
            raise ReanchorConflict(
                "The HeLa receipt directory must be private and owned by this user."
            )
        yield folder, str(path.relative_to(repo))


def _publish_bytes(directory, name, data, mode=0o600, *, verify=None, exclusive=False):
    stage = f".{name}.{uuid.uuid4().hex}.tmp"
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW
    fd = os.open(stage, flags, 0o600, dir_fd=directory)
    stage_inode = _inode(os.fstat(fd))
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fchmod(stream.fileno(), mode)
            os.fsync(stream.fileno())
            saved = os.fstat(stream.fileno())
            if verify is not None:
                verify()
            if _changed_at(directory, stage, saved, stream.fileno()):
                raise ReanchorConflict("The staged file changed before publication.")
            if exclusive:
                os.link(
                    stage,
                    name,
                    src_dir_fd=directory,
                    dst_dir_fd=directory,
                    follow_symlinks=False,
                )
            else:
                os.replace(stage, name, src_dir_fd=directory, dst_dir_fd=directory)
    finally:
        try:
            if (
                _inode(os.stat(stage, dir_fd=directory, follow_symlinks=False))
                == stage_inode
            ):
                os.unlink(stage, dir_fd=directory)
        except FileNotFoundError:
            pass
    os.fsync(directory)


def _write_reanchor_receipt(directory, plan, state, *, previous=None):
    content = json.dumps({**plan, "status": state}, indent=2).encode()

    def verify():
        if _changed_at(directory, "receipt.json", previous):
            raise ReanchorConflict(
                "The recovery receipt changed before its status update."
            )

    _publish_bytes(
        directory,
        "receipt.json",
        content,
        verify=verify if previous else None,
        exclusive=previous is None,
    )
    _, identity = _read_graph_at(directory, "receipt.json", owner=True)
    return identity


def _retain_reanchor_bytes(directory, name, data):
    try:
        kept, _ = _read_graph_at(directory, name, owner=True)
    except FileNotFoundError:
        _publish_bytes(directory, name, data, exclusive=True)
        return
    if kept != data:
        raise ReanchorConflict(
            "Existing recovery bytes disagree with the reviewed operation."
        )


def _read_reanchor_receipt(directory, repo, receipt_id):
    raw, identity = _read_graph_at(directory, "receipt.json", owner=True)
    plan = json.loads(raw)
    if not isinstance(plan, dict):
        raise ReanchorConflict("The HeLa recovery receipt is invalid.")
    state = plan.pop("status", None)
    recorded_id = plan.pop("preview_id", None)
    expected_id = hashlib.sha256(json.dumps(plan, sort_keys=True).encode()).hexdigest()
    if (
        recorded_id != receipt_id
        or expected_id != receipt_id
        or plan.get("repo_scope") != str(repo)
    ):
        raise ReanchorConflict(
            "The HeLa recovery receipt does not match this operation."
        )
    plan["preview_id"] = receipt_id
    try:
        original, _ = _read_graph_at(directory, "graph.before", owner=True)
    except FileNotFoundError:
        raise ReanchorConflict("The reviewed graph preimage is missing.") from None
    if hashlib.sha256(original).hexdigest() != plan.get("pre_sha256"):
        raise ReanchorConflict(
            "The graph preimage no longer matches its recovery receipt."
        )
    return plan, state, identity, original


def _source_still_matches(repo, proofs):
    for path, (expected_reason, expected_hash) in proofs.items():
        raw, reason, _ = _read_spatial_file(repo, path, _MAX_SPATIAL_FILE_BYTES)
        if (
            reason != expected_reason
            or hashlib.sha256(raw).hexdigest() != expected_hash
        ):
            raise ReanchorConflict(
                "A memory file changed after the anchor review. Refresh the preview."
            )


def reanchor_stale(repo_scope, action, review_id=None):
    """Preview exact moves, apply with a receipt, or restore a matching preimage."""
    if os.name != "posix" or not hasattr(os, "O_NOFOLLOW"):
        raise ReanchorConflict("This backend cannot safely repair saved HeLa anchors.")
    repo = _validate_repo_path(repo_scope)
    if action not in {"preview", "apply", "reverse"}:
        raise ValueError("Choose preview, apply, or reverse.")
    if action in {"apply", "reverse"} and _is_hela_write_disabled():
        raise ReanchorConflict(
            "HeLa graph mutations are disabled in observer or read-only mode."
        )
    if action != "preview" and (
        not isinstance(review_id, str) or not re.fullmatch(r"[a-f0-9]{64}", review_id)
    ):
        raise ValueError(
            "Review the exact anchor changes or supply a valid receipt ID first."
        )
    with source_graph._directory(repo / ".agents") as agents:
        if action == "preview":
            raw, _ = _read_graph_at(agents, owner=True)
            plan, _ = _reanchor_plan(repo, raw)
            return {"success": True, **plan}
        if action == "reverse":
            with _native_graph_lock(repo, agents) as verify_graph:
                return _reverse_reanchor(repo, agents, review_id, verify_graph)
        with (
            _memory_rotation_lock(repo) as verify_memory,
            _native_graph_lock(repo, agents) as verify_graph,
        ):
            return _apply_reanchor(repo, agents, review_id, verify_memory, verify_graph)


def _known_reanchor_receipt(repo, review_id):
    try:
        with _reanchor_receipt_scope(repo, review_id, create=False) as (receipt, _):
            return _read_reanchor_receipt(receipt, repo, review_id)
    except FileNotFoundError:
        return None


def _applied_reanchor(plan, relative):
    return {
        "success": True,
        "receipt_id": plan["preview_id"],
        "receipt": f"{relative}/receipt.json",
        "applied_count": len(plan["moves"]),
    }


def _reconcile_published_reanchor(repo, agents, plan, state, identity, verify_graph):
    with _reanchor_receipt_scope(repo, plan["preview_id"], create=False) as (
        receipt,
        relative,
    ):
        verify_graph()
        _verify_graph_hash(agents, plan["post_sha256"])
        os.fsync(agents)
        if state == "pending":
            _write_reanchor_receipt(receipt, plan, "applied", previous=identity)
        return _applied_reanchor(plan, relative)


def _apply_reanchor(repo, agents, review_id, verify_memory, verify_graph):
    raw, prior = _read_graph_at(agents, owner=True)
    live_hash = hashlib.sha256(raw).hexdigest()
    previous = _known_reanchor_receipt(repo, review_id)
    identity = None
    if previous:
        recorded, state, identity, _ = previous
        if state in {"pending", "applied"} and live_hash == recorded["post_sha256"]:
            return _reconcile_published_reanchor(
                repo, agents, recorded, state, identity, verify_graph
            )
        if state != "pending" or live_hash != recorded["pre_sha256"]:
            raise ReanchorConflict(
                "The retained receipt disagrees with the current graph or was closed."
            )

    plan, updated = _reanchor_plan(repo, raw)
    if plan["preview_id"] != review_id or not plan["moves"]:
        raise ReanchorConflict(
            "The saved graph or anchor proof changed. Refresh the preview."
        )

    def verify():
        _source_still_matches(repo, plan["source_proofs"])
        if (
            hashlib.sha256(_review_candidates(repo)).hexdigest()
            != plan["review_candidates_sha256"]
        ):
            raise ReanchorConflict(
                "HeLa review records changed before publication. Refresh the preview."
            )
        verify_memory()
        verify_graph()
        if _changed_at(agents, _STATE_NAME, prior):
            raise ReanchorConflict(
                "The saved graph changed before publication. Refresh the preview."
            )

    with _reanchor_receipt_scope(repo, review_id, create=True) as (receipt, relative):
        _retain_reanchor_bytes(receipt, "graph.before", raw)
        if identity is None:
            identity = _write_reanchor_receipt(receipt, plan, "pending")
        elif _changed_at(receipt, "receipt.json", identity):
            raise ReanchorConflict(
                "The pending receipt changed before the repair resumed."
            )
        os.fsync(receipt)
        _publish_bytes(
            agents, _STATE_NAME, updated, stat.S_IMODE(prior.st_mode), verify=verify
        )
        _verify_graph_hash(agents, plan["post_sha256"])
        _write_reanchor_receipt(receipt, plan, "applied", previous=identity)
        return _applied_reanchor(plan, relative)


def _verify_graph_hash(agents, expected):
    raw, _ = _read_graph_at(agents, owner=True)
    if hashlib.sha256(raw).hexdigest() != expected:
        raise ReanchorConflict(
            "The saved graph hash disagrees with the recovery receipt."
        )


def _reverse_reanchor(repo, agents, receipt_id, verify_graph):
    with _reanchor_receipt_scope(repo, receipt_id, create=False) as (receipt, relative):
        plan, state, identity, original = _read_reanchor_receipt(
            receipt, repo, receipt_id
        )
        current, prior = _read_graph_at(agents, owner=True)
        current_hash = hashlib.sha256(current).hexdigest()
        result = {
            "success": True,
            "receipt_id": receipt_id,
            "receipt": f"{relative}/receipt.json",
        }
        if current_hash == plan["pre_sha256"] and state in {"pending", "cancelled"}:
            if state == "pending":
                verify_graph()
                _verify_graph_hash(agents, plan["pre_sha256"])
                _write_reanchor_receipt(receipt, plan, "cancelled", previous=identity)
            return {**result, "reversed": False, "cancelled": True}
        if current_hash == plan["pre_sha256"] and state in {
            "reverse_pending",
            "reversed",
        }:
            displaced, _ = _read_graph_at(receipt, "graph.reverse-before", owner=True)
            if hashlib.sha256(displaced).hexdigest() != plan["post_sha256"]:
                raise ReanchorConflict(
                    "The displaced graph no longer matches the recovery receipt."
                )
            os.fsync(agents)
        elif current_hash == plan["post_sha256"] and state in {
            "pending",
            "applied",
            "reverse_pending",
        }:

            def verify():
                verify_graph()
                if _changed_at(agents, _STATE_NAME, prior):
                    raise ReanchorConflict("The saved graph changed before reversal.")

            _retain_reanchor_bytes(receipt, "graph.reverse-before", current)
            if state != "reverse_pending":
                identity = _write_reanchor_receipt(
                    receipt, plan, "reverse_pending", previous=identity
                )
            os.fsync(receipt)
            _publish_bytes(
                agents,
                _STATE_NAME,
                original,
                stat.S_IMODE(prior.st_mode),
                verify=verify,
            )
            _verify_graph_hash(agents, plan["pre_sha256"])
        else:
            raise ReanchorConflict(
                "The graph has changed since the repair or the receipt was closed."
            )
        if state != "reversed":
            _write_reanchor_receipt(receipt, plan, "reversed", previous=identity)
        return {**result, "reversed": True}


def _spatial_file_content(repo, relative, remaining):
    raw, reason, charged = _read_spatial_file(repo, relative, remaining)
    proof = (
        hashlib.sha256(raw).hexdigest()
        if 0 < len(raw) <= _MAX_WORK_TREE_PROOF_BYTES
        else None
    )
    lines = raw.split(b"\n")
    if lines[-1] == b"":
        lines.pop()
    return (lines, proof, reason), charged


def _preview_text(text):
    text = " ".join(text.split())
    if len(text) <= _MAX_EXCERPT_CHARS:
        return text or None
    return text[: _MAX_EXCERPT_CHARS - 1].rstrip() + "…"


def _memory_excerpt(text):
    summary = _SUMMARY_LINE.search(text)
    if summary is not None:
        excerpt = summary.group(1)
    else:
        lines = [
            _MARKDOWN_MARKER.sub("", line)
            for raw in text.splitlines()
            if (line := raw.strip()) and not _MEMORY_FIELD.match(line)
        ]
        excerpt = " — ".join(lines[:2])
    sentences = re.split(r"(?<=[.!?])\s+", excerpt, maxsplit=2)
    return _preview_text(" ".join(sentences[:2]))


def _source_window(content, line):
    anchor = content[line - 1][:2048]
    before = b"\n".join(content[max(0, line - 4) : line - 1])[-384:]
    after = b"\n".join(content[line : line + 6])[:640]
    excerpt = next(
        (
            row
            for row in (anchor, *after.splitlines(), *reversed(before.splitlines()))
            if row.strip()
        ),
        b"",
    )
    return b"\n".join((before, anchor, after)), excerpt


def _append_spatial_passage(passages, data, passage, proof=None, *, excerpt=None):
    if passage is None:
        return
    text = passage.translate(_CONTROL_BYTES).decode("utf-8", "ignore")
    if not text.strip():
        data["placement_reason"] = "empty_passage"
        return
    passages.append((data, text))
    data["plain_excerpt"] = (
        _memory_excerpt(text)
        if excerpt is None
        else _preview_text(excerpt.translate(_CONTROL_BYTES).decode("utf-8", "ignore"))
    )
    if proof is not None:
        data["source_sha256"] = proof


def _spatial_passages(repo, nodes):
    passages, file_cache = [], {}
    anchors = _MemoryAnchorResolver(repo)
    anchors.prepare(nodes)
    remaining = anchors.read_remaining
    for node in nodes:
        data = node["data"]
        relative = data["path"]
        if not _spatial_path_eligible(data, relative):
            data["placement_reason"] = "outside_repository"
            continue
        if relative in _MEMORY_FILES:
            _append_spatial_passage(passages, data, anchors.passage(data))
            continue
        if relative not in file_cache:
            file_cache[relative], charged = _spatial_file_content(
                repo, relative, remaining
            )
            remaining -= charged
        content, proof, reason = file_cache[relative]
        line = data["line"]
        if reason is not None:
            data["placement_reason"] = reason
            continue
        if 1 <= line <= len(content):
            passage, excerpt = _source_window(content, line)
        else:
            data["placement_reason"] = "missing_source_anchor"
            continue
        _append_spatial_passage(passages, data, passage, proof, excerpt=excerpt)
    return passages


def _tree_distance(left: str, right: str) -> int:
    a, b = left.split("/"), right.split("/")
    common = len(list(itertools.takewhile(lambda pair: pair[0] == pair[1], zip(a, b))))
    return len(a) + len(b) - 2 * common


def _member_cluster_words(keywords, members, passages):
    terms = {
        row["index"]: set(
            re.findall(
                r"[a-z0-9]+",
                _CAMEL_BOUNDARY.sub(" ", passages[row["index"]][1]).lower(),
            )
        )
        for _, row in members
    }
    counts = collections.Counter(
        word for words in terms.values() for word in keywords if word in words
    )
    return {
        index: [word for word in keywords if counts[word] > 1 and word in words]
        for index, words in terms.items()
    }


def _cluster_reason(member_count, similarity):
    if member_count == 1:
        return "This record forms its own topic group."
    return (
        f"The map compared its text with other records. Its text has {similarity:.0%} "
        "similarity to this group's combined topic."
    )


def _place_spatial_clusters(native, passages):
    groups = []
    used = set()
    for cluster in native["clusters"]:
        members = []
        for row in cluster["members"]:
            index = row["index"]
            if not 0 <= index < len(passages) or index in used:
                raise ValueError("Invalid native cluster member index.")
            used.add(index)
            members.append((passages[index][0], row))
        members.sort(
            key=lambda member: (member[0]["path"], member[0]["line"], member[0]["id"])
        )
        groups.append((cluster, members))

    largest = max(len(members) for _, members in groups)
    max_side = math.ceil(math.sqrt(largest))
    group_columns = math.ceil(math.sqrt(len(groups)))
    stride = (max_side + 1) * 84
    clusters, placed = [], []
    for ordinal, (cluster, members) in enumerate(groups):
        cluster_id = f"cluster-{cluster['id']}"
        keywords = [word for word in cluster["keywords"] if 3 <= len(word) <= 36]
        shared = _member_cluster_words(keywords, members, passages)
        label = " · ".join(keywords) or f"Cluster {cluster['id']}"
        x_origin = (ordinal % group_columns) * stride
        y_origin = (ordinal // group_columns) * stride
        columns = math.ceil(math.sqrt(len(members)))
        clusters.append({"id": cluster_id, "label": label, "size": len(members)})
        for index, (data, member) in enumerate(members):
            data.update(
                cluster_id=cluster_id,
                cluster_label=label,
                cluster_similarity=round(member["similarity"], 4),
                spatial_drift=round(max(0.0, 1.0 - float(member["similarity"])), 4),
                hidden_gem_count=0,
                drift_edge_count=0,
                cluster_reason=_cluster_reason(len(members), member["similarity"]),
                cluster_keywords=keywords,
                cluster_shared_keywords=shared[member["index"]],
                placement_basis="memory_record"
                if "memory_record_lines" in data
                else "source_line",
                spatial_x=x_origin + index % columns * 84,
                spatial_y=y_origin + index // columns * 84,
                tree_distance_neighbor_count=0,
            )
            placed.append((data, member["vector"]))
    return clusters, placed


def _spatial_links(placed, seen_ids):
    links = []
    for index, (left, vector) in enumerate(placed):
        cosine_links, tree_links = [], []
        for right, other in placed[index + 1 :]:
            distance = _tree_distance(left["path"], right["path"])
            if distance <= 2:
                left["tree_distance_neighbor_count"] += 1
                right["tree_distance_neighbor_count"] += 1
                tree_links.append((distance, right))
            if left["cluster_id"] == right["cluster_id"]:
                cosine = max(-1.0, min(1.0, sum(a * b for a, b in zip(vector, other))))
                if cosine >= 0.55:
                    cosine_links.append((-cosine, right))
        options = (
            ("spatial_cosine", cosine_links, "similarity", -1),
            ("topological", tree_links, "tree_distance", 1),
        )
        for kind, matches, metric, sign in options:
            for value, right in sorted(
                matches, key=lambda match: (match[0], match[1]["id"])
            )[:3]:
                edge_id = f"ag-map-{kind}-{len(links)}"
                while edge_id in seen_ids:
                    edge_id += "_"
                seen_ids.add(edge_id)
                links.append(
                    {
                        "data": {
                            "id": edge_id,
                            "source": left["id"],
                            "target": right["id"],
                            "edge_kind": kind,
                            metric: round(sign * value, 4),
                            "width": 1.8,
                        }
                    }
                )
    return links


def _build_overlay_edge(
    kind: str,
    left_id: str,
    right_id: str,
    cosine: float,
    seen_ids: set[str],
    ordinal: int,
) -> dict[str, Any]:
    edge_id = f"ag-map-{kind}-{ordinal}"
    while edge_id in seen_ids:
        edge_id += "_"
    seen_ids.add(edge_id)
    payload: dict[str, Any] = {
        "id": edge_id,
        "source": left_id,
        "target": right_id,
        "edge_kind": kind,
        "similarity": round(cosine, 4),
        "width": 2.1,
    }
    if kind == "spatial_drift":
        payload["drift"] = round(max(0.0, 1.0 - cosine), 4)
    return {"data": payload}


def _collect_drift_and_gem_candidates(
    placed: list[tuple[dict[str, Any], list[float]]],
    hebbian_pairs: set[frozenset[str]],
) -> tuple[
    list[tuple[float, dict[str, Any], dict[str, Any]]],
    list[tuple[float, dict[str, Any], dict[str, Any]]],
]:
    gem_candidates: list[tuple[float, dict[str, Any], dict[str, Any]]] = []
    drift_candidates: list[tuple[float, dict[str, Any], dict[str, Any]]] = []
    for index, (left, vector) in enumerate(placed):
        for right, other in placed[index + 1 :]:
            cosine = max(-1.0, min(1.0, sum(a * b for a, b in zip(vector, other))))
            pair = frozenset((left["id"], right["id"]))
            if pair in hebbian_pairs:
                is_drifted = cosine < 0.35 or (
                    left["cluster_id"] != right["cluster_id"] and cosine < 0.42
                )
                if is_drifted:
                    drift_candidates.append((cosine, left, right))
            elif left["path"] != right["path"] and cosine >= 0.58:
                distant = (
                    left["cluster_id"] != right["cluster_id"]
                    or _tree_distance(left["path"], right["path"]) >= 2
                )
                if distant:
                    gem_candidates.append((-cosine, left, right))
    return gem_candidates, drift_candidates


def _select_bounded_overlay_edges(
    candidates: list[tuple[float, dict[str, Any], dict[str, Any]]],
    kind: str,
    seen_ids: set[str],
    *,
    negated_cosine: bool,
    max_edges: int = 18,
    max_per_node: int = 2,
) -> list[dict[str, Any]]:
    edges: list[dict[str, Any]] = []
    per_node: collections.Counter[str] = collections.Counter()
    count_field = "hidden_gem_count" if kind == "hidden_gem" else "drift_edge_count"
    for score, left, right in sorted(
        candidates, key=lambda item: (item[0], item[1]["id"], item[2]["id"])
    ):
        if len(edges) >= max_edges:
            break
        if (
            per_node[left["id"]] >= max_per_node
            or per_node[right["id"]] >= max_per_node
        ):
            continue
        cosine = -score if negated_cosine else score
        edges.append(
            _build_overlay_edge(
                kind, left["id"], right["id"], cosine, seen_ids, len(edges)
            )
        )
        per_node[left["id"]] += 1
        per_node[right["id"]] += 1
        left[count_field] = int(left.get(count_field) or 0) + 1
        right[count_field] = int(right.get(count_field) or 0) + 1
    return edges


def _spatial_drift_and_hidden_gem_links(
    placed: list[tuple[dict[str, Any], list[float]]],
    existing_edges: list[dict[str, Any]],
    seen_ids: set[str],
) -> tuple[list[dict[str, Any]], dict[str, int]]:
    hebbian_pairs = {
        frozenset((edge["data"]["source"], edge["data"]["target"]))
        for edge in existing_edges
        if edge["data"].get("edge_kind") == "hebbian"
    }
    gem_candidates, drift_candidates = _collect_drift_and_gem_candidates(
        placed, hebbian_pairs
    )
    gem_edges = _select_bounded_overlay_edges(
        gem_candidates, "hidden_gem", seen_ids, negated_cosine=True
    )
    drift_edges = _select_bounded_overlay_edges(
        drift_candidates, "spatial_drift", seen_ids, negated_cosine=False
    )
    drift_outliers = sum(
        1 for data, _ in placed if float(data.get("spatial_drift") or 0.0) >= 0.52
    )
    return (
        [*gem_edges, *drift_edges],
        {
            "hidden_gem_count": len(gem_edges),
            "drift_edge_count": len(drift_edges),
            "drift_outlier_nodes": drift_outliers,
        },
    )


def _spatial_coverage(nodes, placed):
    unplaced_reasons = collections.Counter()
    for node in nodes:
        data = node["data"]
        if "placement_basis" not in data:
            unplaced_reasons[
                data.setdefault("placement_reason", "no_native_vector")
            ] += 1
    return {
        "qualified_nodes": len(placed),
        "unplaced_nodes": len(nodes) - len(placed),
        "placement_bases": dict(
            collections.Counter(data["placement_basis"] for data, _ in placed)
        ),
        "unplaced_reasons": dict(unplaced_reasons),
    }


def add_spatial_view(graph: dict[str, Any], native_binary: Path | None) -> None:
    """Enrich a graph with verified scoped passages and native 64-D clustering."""
    graph["clusters"] = []
    for edge in graph["edges"]:
        edge["data"]["edge_kind"] = "hebbian"
    graph["spatial"] = {"status": "unavailable", "dimensions": 64}
    if graph["stats"]["source"] == "memory_baseline_synthesis":
        graph["spatial"]["reason"] = (
            "No native HeLa records are available to place yet."
        )
        return
    if not native_binary or native_binary.is_symlink():
        graph["spatial"]["reason"] = (
            "Native 64-D clustering is unavailable. The Hebbian view is available."
        )
        return
    if os.name != "posix" or not hasattr(os, "O_NOFOLLOW"):
        graph["spatial"]["reason"] = (
            "Scoped spatial source access is unavailable on this backend."
        )
        return

    repo = Path(graph["repo_scope"])
    passages = _spatial_passages(repo, graph["nodes"])
    if not passages:
        graph["spatial"].update(
            reason="No in-scope source passages are available for these records.",
            **_spatial_coverage(graph["nodes"], []),
        )
        return
    try:
        result = subprocess.run(
            [str(native_binary), "memory-spatial-clusters"],
            input=json.dumps([text for _, text in passages], ensure_ascii=False).encode(
                "utf-8"
            ),
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=3,
            check=True,
        )
        native = json.loads(result.stdout)
        if native["dimensions"] != 64:
            raise ValueError("No native clustering was returned.")
        if not native["clusters"]:
            graph["spatial"].update(
                reason="No current passage yielded a native content vector.",
                **_spatial_coverage(graph["nodes"], []),
            )
            return
        clusters, placed = _place_spatial_clusters(native, passages)
    except (
        OSError,
        subprocess.SubprocessError,
        ValueError,
        KeyError,
        IndexError,
        TypeError,
    ):
        graph["spatial"]["reason"] = (
            "Native 64-D clustering is unavailable. The Hebbian view is available."
        )
        return

    seen_ids = {element["data"]["id"] for element in graph["nodes"] + graph["edges"]}
    graph["clusters"] = clusters
    graph["edges"].extend(_spatial_links(placed, seen_ids))
    overlay_edges, overlay_metrics = _spatial_drift_and_hidden_gem_links(
        placed, graph["edges"], seen_ids
    )
    graph["edges"].extend(overlay_edges)
    graph["spatial"].update(
        status="available",
        **_spatial_coverage(graph["nodes"], placed),
        **overlay_metrics,
        placement="clustered_grid",
        source="current_repository_passages",
    )


_HELA_EXCLUDED_SUBTREES = (
    "release-bundle/",
    "logs/",
    ".codex/",
    ".git/",
    ".tandem/inbox/",
    "runtime/",
    "node_modules/",
    ".venv/",
    ".agents/experimental-controller/",
    ".agents/working/",
    "dist/",
    "build/",
)
_COEDIT_SOURCE_EXTS = frozenset(
    {
        ".py",
        ".cpp",
        ".hpp",
        ".h",
        ".c",
        ".ts",
        ".tsx",
        ".js",
        ".jsx",
        ".mjs",
        ".cjs",
        ".wgsl",
        ".glsl",
        ".ps1",
        ".sh",
    }
)


_TRUTHY_ENV_VALUES = frozenset({"1", "true", "yes", "on"})


def _is_hela_write_disabled() -> bool:
    if (
        os.environ.get("ANISGUARD_OBSERVER_MODE", "").strip().lower()
        in _TRUTHY_ENV_VALUES
    ):
        return True
    if (
        os.environ.get("ANISGUARD_CONNECTED_SCOPE_READ_ONLY", "").strip().lower()
        in _TRUTHY_ENV_VALUES
    ):
        return True
    mode = os.environ.get("ANISGUARD_HELA_MODE", "").strip().lower()
    # Fail closed on any unknown ANISGUARD_HELA_MODE value (matching gem-core.cpp).
    return mode not in {"", "learn"}


def _stable_source_file_node_id(abs_path: Path) -> str:
    """Compute C++ gem-core compatible FNV-1a 64-bit node ID for line-1 source chunk."""
    generic = abs_path.as_posix().encode("utf-8", errors="surrogateescape")
    try:
        raw_bytes = abs_path.read_bytes()
    except OSError:
        raw_bytes = b""
    if raw_bytes:
        raw_lines = raw_bytes.split(b"\n")
        if raw_lines and raw_lines[-1] == b"":
            raw_lines.pop()
        if os.name == "nt":
            raw_lines = [
                line[:-1] if line.endswith(b"\r") else line for line in raw_lines
            ]
        snippet = b"".join(line + b"\n" for line in raw_lines[:50])
    else:
        snippet = b""
    h = _fnv1a(generic + b"\n1\n" + snippet, _FNV1A_64_OFFSET_BASIS)
    return f"node-{h:016x}"


def _parse_hela_v2_line(parts: list[str], state: dict[str, Any]) -> None:
    kind = parts[0]
    if kind == "retrievals" and len(parts) >= 2 and parts[1].isdigit():
        state["retrievals"] = int(parts[1])
    elif kind == "node" and len(parts) >= 10:
        try:
            fpath = os.fsdecode(bytes.fromhex(parts[2]))
        except ValueError:
            return
        state["nodes"][parts[1]] = {
            "id": parts[1],
            "file_path": fpath,
            "line_start": int(parts[3]) if parts[3].isdigit() else 1,
            "evidence_type": parts[4],
            "created_at": int(parts[5]) if parts[5].isdigit() else 0,
            "last_access_at": int(parts[6]) if parts[6].isdigit() else 0,
            "access_count": int(parts[7]) if parts[7].isdigit() else 1,
            "active": 1 if parts[8] == "1" else 0,
            "retired_at": int(parts[9]) if parts[9].isdigit() else 0,
        }
    elif kind == "edge" and len(parts) >= 7:
        a, b = (parts[1], parts[2]) if parts[1] <= parts[2] else (parts[2], parts[1])
        if a == b:
            return
        try:
            raw_weight = float(parts[3])
        except ValueError:
            return
        if not math.isfinite(raw_weight):
            return
        weight = max(0.0, min(1.0, raw_weight))
        state["edges"][(a, b)] = {
            "node_a": a,
            "node_b": b,
            "weight": weight,
            "reinforcement_count": int(parts[4]) if parts[4].isdigit() else 1,
            "first_retrieval": int(parts[5]) if parts[5].isdigit() else 0,
            "last_retrieval": int(parts[6]) if parts[6].isdigit() else 0,
        }
    elif kind == "access" and len(parts) >= 3 and parts[2].isdigit():
        state["accesses"][parts[1]] = int(parts[2])
    elif kind == "event" and len(parts) >= 10:
        state["events"].append(
            {
                "id": parts[1],
                "node_id": parts[2],
                "action": parts[3],
                "at": int(parts[4]) if parts[4].isdigit() else 0,
                "before_active": 1 if parts[5] == "1" else 0,
                "before_retired_at": int(parts[6]) if parts[6].isdigit() else 0,
                "after_active": 1 if parts[7] == "1" else 0,
                "after_retired_at": int(parts[8]) if parts[8].isdigit() else 0,
                "source_hex": parts[9],
            }
        )


_HELA_COUNT_HEADERS = frozenset({"nodes", "edges", "accesses", "events"})
_HELA_RECORD_TAGS = frozenset({"retrievals", "node", "edge", "access", "event"})


def _parse_hela_v2_body(lines: list[str], state: dict[str, Any]) -> dict[str, int]:
    declared: dict[str, int] = {}
    for raw_line in lines:
        parts = raw_line.split()
        tag = parts[0]
        if tag in _HELA_COUNT_HEADERS:
            if len(parts) != 2 or not parts[1].isdigit():
                raise ValueError(f"Corrupt HeLa {tag} count.")
            declared[tag] = int(parts[1])
            continue
        if tag not in _HELA_RECORD_TAGS:
            raise ValueError(f"Unrecognized HeLa state record: {tag!r}")
        _parse_hela_v2_line(parts, state)
    return declared


def _parse_hela_v2_structured(state_file: Path) -> dict[str, Any]:
    """Parse ANISGUARD_HELA_STATE_V2 fail-closed into mutable dicts."""
    state: dict[str, Any] = {
        "retrievals": 0,
        "nodes": {},
        "edges": {},
        "accesses": {},
        "events": [],
    }
    if not state_file.is_file():
        return state
    if state_file.is_symlink():
        raise ValueError(f"Refusing to parse symlinked HeLa state: {state_file}")
    lines = [
        line.strip()
        for line in state_file.read_text(
            encoding="utf-8", errors="replace"
        ).splitlines()
        if line.strip()
    ]
    if not lines:
        return state
    if lines[0] not in {"ANISGUARD_HELA_STATE_V2", "ANISGUARD_HELA_STATE_V1"}:
        raise ValueError("Corrupt HeLa state header.")
    if (
        len(lines) < 2
        or lines[1].split()[:1] != ["retrievals"]
        or len(lines[1].split()) != 2
        or not lines[1].split()[1].isdigit()
    ):
        raise ValueError("Corrupt HeLa retrievals line.")
    declared = _parse_hela_v2_body(lines[1:], state)
    for key in ("nodes", "edges"):
        if key in declared and len(state[key]) != declared[key]:
            raise ValueError(
                f"HeLa {key} count mismatch: header={declared[key]} parsed={len(state[key])}"
            )
    return state


def _serialize_hela_v2(state: dict[str, Any]) -> str:
    """Serialize structured HeLa state into exact C++ loadHeLaState-compatible V2 text."""
    nodes = state["nodes"]
    edges = state["edges"]
    accesses = state["accesses"]
    events = [ev for ev in state["events"] if ev["node_id"] in nodes]
    out: list[str] = [
        "ANISGUARD_HELA_STATE_V2",
        f"retrievals {int(state['retrievals'])}",
        f"nodes {len(nodes)}",
    ]
    for nid in sorted(nodes):
        n = nodes[nid]
        hex_path = os.fsencode(n["file_path"]).hex()
        out.append(
            f"node {nid} {hex_path} {int(n['line_start'])} {n['evidence_type']} "
            f"{int(n['created_at'])} {int(n['last_access_at'])} {int(n['access_count'])} "
            f"{1 if n['active'] else 0} {int(n['retired_at'])}"
        )
    valid_edges = {
        pair: e
        for pair, e in edges.items()
        if pair[0] in nodes and pair[1] in nodes and pair[0] < pair[1]
    }
    out.append(f"edges {len(valid_edges)}")
    for pair in sorted(valid_edges):
        e = valid_edges[pair]
        raw_w = float(e["weight"])
        w = max(0.0, min(1.0, raw_w if math.isfinite(raw_w) else 0.0))
        out.append(
            f"edge {pair[0]} {pair[1]} {w:.17g} {int(e['reinforcement_count'])} "
            f"{int(e['first_retrieval'])} {int(e['last_retrieval'])}"
        )
    out.append(f"accesses {len(nodes)}")
    for nid in sorted(nodes):
        out.append(f"access {nid} {int(accesses.get(nid, 0))}")
    out.append(f"events {len(events)}")
    for ev in events:
        out.append(
            f"event {ev['id']} {ev['node_id']} {ev['action']} {int(ev['at'])} "
            f"{int(ev['before_active'])} {int(ev['before_retired_at'])} "
            f"{int(ev['after_active'])} {int(ev['after_retired_at'])} {ev['source_hex']}"
        )
    return "\n".join(out) + "\n"


def _atomic_write_hela_file(state_file: Path, content: str) -> None:
    if state_file.is_symlink():
        raise OSError(f"Refusing to overwrite symlinked HeLa state: {state_file}")
    state_file.parent.mkdir(parents=True, exist_ok=True)
    tmp = state_file.parent / f".{state_file.name}.{uuid.uuid4().hex}.tmp"
    flags = (
        os.O_WRONLY
        | os.O_CREAT
        | os.O_EXCL
        | getattr(os, "O_NOFOLLOW", 0)
        | getattr(os, "O_BINARY", 0)
    )
    fd = os.open(tmp, flags, 0o600)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(content.encode("utf-8"))
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, state_file)
        if os.name == "posix":
            dir_fd = os.open(
                state_file.parent, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0)
            )
            try:
                os.fsync(dir_fd)
            finally:
                os.close(dir_fd)
    finally:
        try:
            tmp.unlink()
        except FileNotFoundError:
            pass


def _live_episodic_ids(repo: Path) -> set[str]:
    ep_path = repo / ".agents" / "memory" / "episodic_memory.md"
    if not ep_path.is_file():
        return set()
    raw = ep_path.read_bytes()
    blocks = _memory_blocks(raw)
    live_ids: set[str] = set()
    for line_no, (_, block_bytes) in blocks.items():
        live_ids.add(_native_memory_id(ep_path, line_no, block_bytes))
    return live_ids


def _is_coedit_source_path(repo: Path, raw_line: str) -> str | None:
    rel = raw_line.replace("\\", "/")
    while rel.startswith("./"):
        rel = rel[2:]
    rel = rel.lstrip("/")
    if (
        not rel
        or rel.startswith(".agents/")
        or any(rel.startswith(p) for p in _HELA_EXCLUDED_SUBTREES)
    ):
        return None
    p = repo / rel
    return rel if (p.suffix.lower() in _COEDIT_SOURCE_EXTS and p.is_file()) else None


def _record_commit_coedits(
    files: list[str],
    ts: int,
    pair_counts: collections.Counter[tuple[str, str]],
    pair_last_ts: dict[tuple[str, str], int],
) -> None:
    uniq = sorted(set(files))
    if not (2 <= len(uniq) <= 12):
        return
    for i in range(len(uniq)):
        for j in range(i + 1, len(uniq)):
            pair = (uniq[i], uniq[j])
            pair_counts[pair] += 1
            if ts > pair_last_ts.get(pair, 0):
                pair_last_ts[pair] = ts


def _git_coedit_pairs(
    repo: Path, *, max_commits: int = 200, min_coedits: int = 2, max_pairs: int = 250
) -> list[tuple[str, str, int, int]]:
    """Mine real pairwise file co-edit frequencies from git log."""
    proc = subprocess.run(
        [
            "git",
            "-C",
            str(repo),
            "log",
            f"-n{max(1, int(max_commits))}",
            "--no-merges",
            "--name-only",
            "--format=__COMMIT__:%ct",
        ],
        capture_output=True,
        text=True,
        timeout=15,
        check=False,
    )
    if proc.returncode != 0 or not proc.stdout:
        return []
    pair_counts: collections.Counter[tuple[str, str]] = collections.Counter()
    pair_last_ts: dict[tuple[str, str], int] = {}
    cur_ts, cur_files = int(time.time()), []
    for raw_line in proc.stdout.splitlines():
        line = raw_line.strip()
        if line.startswith("__COMMIT__:"):
            _record_commit_coedits(cur_files, cur_ts, pair_counts, pair_last_ts)
            ts_str = line.split(":", 1)[1].strip()
            cur_ts = int(ts_str) if ts_str.isdigit() else int(time.time())
            cur_files = []
        elif rel := _is_coedit_source_path(repo, line):
            cur_files.append(rel)
    _record_commit_coedits(cur_files, cur_ts, pair_counts, pair_last_ts)
    return [
        (a, b, cnt, pair_last_ts.get((a, b), int(time.time())))
        for (a, b), cnt in pair_counts.most_common()
        if cnt >= min_coedits
    ][:max_pairs]


def _backup_hela_preimage(
    state_file: Path, backup_dir: str | Path | None
) -> str | None:
    if backup_dir is None or not state_file.is_file():
        return None
    bdir = Path(backup_dir)
    bdir.mkdir(parents=True, exist_ok=True)
    pre_bytes = state_file.read_bytes()
    pre_copy = bdir / f"{_STATE_NAME}.preimage"
    pre_copy.write_bytes(pre_bytes)
    receipt = {
        "target": str(state_file),
        "preimage": str(pre_copy),
        "pre_sha256": hashlib.sha256(pre_bytes).hexdigest(),
        "bytes": len(pre_bytes),
        "timestamp_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }
    rfile = bdir / "RECEIPT.json"
    rfile.write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
    return str(rfile)


def _prune_hela_nodes(
    repo: Path, raw_nodes: dict[str, dict[str, Any]], live_ep_ids: set[str]
) -> tuple[dict[str, dict[str, Any]], dict[str, str], dict[str, int]]:
    line_cache: dict[str, int] = {}
    counts = {"missing": 0, "excluded": 0, "oob": 0, "orphan_ep": 0}
    kept: dict[str, dict[str, Any]] = {}
    file_to_node: dict[str, str] = {}
    for nid, node in raw_nodes.items():
        fpath = Path(node["file_path"])
        try:
            rel = fpath.resolve().relative_to(repo).as_posix()
        except (OSError, ValueError):
            counts["missing"] += 1
            continue
        if not fpath.is_file():
            counts["missing"] += 1
            continue
        if any(rel.startswith(p) for p in _HELA_EXCLUDED_SUBTREES):
            counts["excluded"] += 1
            continue
        key = str(fpath)
        if key not in line_cache:
            try:
                line_cache[key] = len(
                    fpath.read_text(encoding="utf-8", errors="replace").splitlines()
                )
            except OSError:
                line_cache[key] = 0
        if line_cache[key] <= 0 or int(node["line_start"]) > line_cache[key]:
            counts["oob"] += 1
            continue
        if (
            rel == ".agents/memory/episodic_memory.md"
            and live_ep_ids
            and nid not in live_ep_ids
        ):
            counts["orphan_ep"] += 1
            continue
        kept[nid] = node
        if rel not in file_to_node and not rel.startswith(".agents/memory/"):
            file_to_node[rel] = nid
    return kept, file_to_node, counts


def _seed_coedit_edges(
    repo: Path,
    coedits: list[tuple[str, str, int, int]],
    kept_nodes: dict[str, dict[str, Any]],
    kept_edges: dict[tuple[str, str], dict[str, Any]],
    kept_accesses: dict[str, int],
    file_to_node: dict[str, str],
    retrievals: int,
) -> tuple[int, int]:
    seeded_nodes, seeded_edges = 0, 0
    for rel_a, rel_b, count, last_ts in coedits:
        nids: list[str] = []
        for rel in (rel_a, rel_b):
            if rel in file_to_node and file_to_node[rel] in kept_nodes:
                nids.append(file_to_node[rel])
                continue
            abs_p = (repo / rel).resolve()
            nid = _stable_source_file_node_id(abs_p)
            if nid not in kept_nodes:
                kept_nodes[nid] = {
                    "id": nid,
                    "file_path": abs_p.as_posix(),
                    "line_start": 1,
                    "evidence_type": "coedit_file",
                    "created_at": last_ts,
                    "last_access_at": last_ts,
                    "access_count": 1,
                    "active": 1,
                    "retired_at": 0,
                }
                kept_accesses[nid] = retrievals
                seeded_nodes += 1
            file_to_node[rel] = nid
            nids.append(nid)
        if nids[0] == nids[1]:
            continue
        a, b = (nids[0], nids[1]) if nids[0] < nids[1] else (nids[1], nids[0])
        weight = round(min(0.85, 0.28 + 0.14 * math.log1p(count)), 6)
        existing = kept_edges.get((a, b))
        if existing is None:
            kept_edges[(a, b)] = {
                "node_a": a,
                "node_b": b,
                "weight": weight,
                "reinforcement_count": count,
                "first_retrieval": retrievals,
                "last_retrieval": retrievals,
            }
            seeded_edges += 1
        else:
            existing["weight"] = max(float(existing["weight"]), weight)
            existing["reinforcement_count"] = max(
                int(existing["reinforcement_count"]), count
            )
            existing["last_retrieval"] = retrievals
    return seeded_nodes, seeded_edges


def prune_and_backfill_hela_state(
    repo_path: str | Path,
    *,
    backfill_git_commits: int = 200,
    min_coedits: int = 2,
    backup_dir: str | Path | None = None,
) -> dict[str, Any]:
    """Prune all dead HeLa ghost nodes and seed real git co-edit Hebbian edges."""
    if _is_hela_write_disabled():
        return {"status": "skipped_read_only"}
    repo = _validate_repo_path(repo_path)
    state_file = _resolve_hela_state_file(repo)
    coedits = _git_coedit_pairs(
        repo, max_commits=backfill_git_commits, min_coedits=min_coedits
    )
    live_ep_ids = _live_episodic_ids(repo)
    try:
        with _hela_state_lock(state_file):
            receipt_path = _backup_hela_preimage(state_file, backup_dir)
            try:
                state = _parse_hela_v2_structured(state_file)
            except ValueError as exc:
                sys.stderr.write(
                    f"[hela_graph] prune_and_backfill refused corrupt HeLa state: {exc}\n"
                )
                return {
                    "status": "corrupt_state",
                    "error": str(exc),
                    "backup_receipt": receipt_path,
                }
            before_nodes, before_edges = len(state["nodes"]), len(state["edges"])
            kept_nodes, file_to_node, pruned = _prune_hela_nodes(
                repo, state["nodes"], live_ep_ids
            )
            kept_edges = {
                p: e
                for p, e in state["edges"].items()
                if p[0] in kept_nodes and p[1] in kept_nodes and p[0] < p[1]
            }
            kept_accesses = {
                nid: val for nid, val in state["accesses"].items() if nid in kept_nodes
            }
            kept_events = [ev for ev in state["events"] if ev["node_id"] in kept_nodes]
            retrievals = max(1, int(state["retrievals"]))
            seeded_nodes, seeded_edges = _seed_coedit_edges(
                repo,
                coedits,
                kept_nodes,
                kept_edges,
                kept_accesses,
                file_to_node,
                retrievals,
            )
            _atomic_write_hela_file(
                state_file,
                _serialize_hela_v2(
                    {
                        "retrievals": retrievals,
                        "nodes": kept_nodes,
                        "edges": kept_edges,
                        "accesses": kept_accesses,
                        "events": kept_events,
                    }
                ),
            )
    except ReanchorConflict as exc:
        sys.stderr.write(f"[hela_graph] prune_and_backfill lock conflict: {exc}\n")
        return {"status": "lock_busy", "error": str(exc)}
    return {
        "status": "ok",
        "before_nodes": before_nodes,
        "after_nodes": len(kept_nodes),
        "before_edges": before_edges,
        "after_edges": len(kept_edges),
        "pruned_missing": pruned["missing"],
        "pruned_excluded": pruned["excluded"],
        "pruned_oob": pruned["oob"],
        "pruned_orphan_ep": pruned["orphan_ep"],
        "seeded_nodes": seeded_nodes,
        "seeded_edges": seeded_edges,
        "coedit_pairs_found": len(coedits),
        "backup_receipt": receipt_path,
        "updated_at": int(time.time()),
    }


def _clean_coedit_rel_paths(repo: Path, rel_paths: list[str]) -> list[str]:
    clean: list[str] = []
    for raw in rel_paths[:10]:
        rel = _is_coedit_source_path(repo, str(raw).strip())
        if not rel or rel in clean:
            continue
        p = (repo / rel).resolve()
        if repo in p.parents:
            clean.append(rel)
    return clean


_HELA_EDGE_RETENTION = 0.995


def _apply_pairwise_reinforcement(
    active_nids: list[str],
    edges: dict[tuple[str, str], dict[str, Any]],
    ret: int,
    delta_weight: float,
) -> int:
    # Apply global retention decay matching C++ gem-core.cpp (0.995 per retrieval tick).
    for edge in edges.values():
        cur_w = float(edge["weight"])
        edge["weight"] = (
            max(0.0, min(1.0, cur_w * _HELA_EDGE_RETENTION))
            if math.isfinite(cur_w)
            else 0.0
        )
    safe_delta = (
        max(0.0, min(0.5, float(delta_weight)))
        if math.isfinite(float(delta_weight))
        else 0.08
    )
    updated = 0
    for i in range(len(active_nids)):
        for j in range(i + 1, len(active_nids)):
            a, b = active_nids[i], active_nids[j]
            if a == b:
                continue
            if a > b:
                a, b = b, a
            existing = edges.get((a, b))
            if existing is None:
                edges[(a, b)] = {
                    "node_a": a,
                    "node_b": b,
                    "weight": min(1.0, max(0.12, safe_delta * 1.5)),
                    "reinforcement_count": 1,
                    "first_retrieval": ret,
                    "last_retrieval": ret,
                }
            else:
                cur_w = float(existing["weight"])
                existing["weight"] = min(1.0, cur_w + safe_delta * (1.0 - cur_w))
                existing["reinforcement_count"] = (
                    int(existing["reinforcement_count"]) + 1
                )
                existing["last_retrieval"] = ret
            updated += 1
    return updated


def reinforce_coedit_files(
    repo_path: str | Path, rel_paths: list[str], *, delta_weight: float = 0.08
) -> dict[str, Any]:
    """Strengthen pairwise HeLa co-edit edges when >=2 live source files change together."""
    if _is_hela_write_disabled():
        return {"status": "skipped_read_only", "updated_edges": 0}
    repo = _validate_repo_path(repo_path)
    clean_rels = _clean_coedit_rel_paths(repo, rel_paths)
    if len(clean_rels) < 2:
        return {"status": "insufficient_files", "updated_edges": 0}

    state_file = _resolve_hela_state_file(repo)
    try:
        with _hela_state_lock(state_file):
            try:
                state = _parse_hela_v2_structured(state_file)
            except ValueError as exc:
                sys.stderr.write(
                    f"[hela_graph] reinforce_coedit_files refused corrupt HeLa state: {exc}\n"
                )
                return {
                    "status": "corrupt_state",
                    "updated_edges": 0,
                    "error": str(exc),
                }
            nodes, edges, accesses = state["nodes"], state["edges"], state["accesses"]
            now_ts = int(time.time())
            state["retrievals"] = int(state["retrievals"]) + 1
            ret = state["retrievals"]
            path_to_nid = {
                n["file_path"]: nid for nid, n in nodes.items() if n.get("active")
            }

            active_nids: list[str] = []
            for rel in clean_rels:
                abs_p = (repo / rel).resolve()
                abs_str = abs_p.as_posix()
                nid = path_to_nid.get(abs_str) or _stable_source_file_node_id(abs_p)
                if nid not in nodes:
                    nodes[nid] = {
                        "id": nid,
                        "file_path": abs_str,
                        "line_start": 1,
                        "evidence_type": "coedit_file",
                        "created_at": now_ts,
                        "last_access_at": now_ts,
                        "access_count": 1,
                        "active": 1,
                        "retired_at": 0,
                    }
                else:
                    nodes[nid]["last_access_at"] = now_ts
                    nodes[nid]["access_count"] = int(nodes[nid]["access_count"]) + 1
                path_to_nid[abs_str] = nid
                accesses[nid] = ret
                active_nids.append(nid)

            updated = _apply_pairwise_reinforcement(
                active_nids, edges, ret, delta_weight
            )
            if updated > 0:
                _atomic_write_hela_file(state_file, _serialize_hela_v2(state))
    except ReanchorConflict as exc:
        sys.stderr.write(f"[hela_graph] reinforce_coedit_files lock conflict: {exc}\n")
        return {"status": "lock_busy", "updated_edges": 0, "error": str(exc)}
    return {"status": "ok", "updated_edges": updated, "files": clean_rels}


LIAISON_HELA_DELTA = 0.035
LIAISON_HELA_INIT_WEIGHT = 0.08
LIAISON_HELA_MAX_WEIGHT = 0.45
LIAISON_HELA_REJECT_DAMP = 0.02
LIAISON_HELA_MAX_FILES = 8


def _build_liaison_pairs(
    primary_nids: list[str], linked_nids: list[str]
) -> list[tuple[str, str]]:
    pairs: list[tuple[str, str]] = []
    seen: set[tuple[str, str]] = set()
    for i in range(len(primary_nids)):
        for j in range(i + 1, len(primary_nids)):
            a, b = sorted((primary_nids[i], primary_nids[j]))
            if a != b and (a, b) not in seen:
                seen.add((a, b))
                pairs.append((a, b))
    for left in linked_nids:
        for right in primary_nids:
            a, b = sorted((left, right))
            if a != b and (a, b) not in seen:
                seen.add((a, b))
                pairs.append((a, b))
    return pairs[:36]


def _ensure_liaison_file_nodes(
    repo: Path,
    rel_paths: list[str],
    nodes: dict[str, dict[str, Any]],
    accesses: dict[str, int],
    path_to_nid: dict[str, str],
    *,
    now_ts: int,
    ret: int,
    create_missing: bool,
) -> tuple[list[str], list[str]]:
    nids: list[str] = []
    created_nids: list[str] = []
    for rel in rel_paths:
        abs_p = (repo / rel).resolve()
        abs_str = abs_p.as_posix()
        nid = path_to_nid.get(abs_str)
        if nid is None:
            if not create_missing:
                continue
            nid = _stable_source_file_node_id(abs_p)
            if nid not in nodes:
                nodes[nid] = {
                    "id": nid,
                    "file_path": abs_str,
                    "line_start": 1,
                    "evidence_type": "coedit_file",
                    "created_at": now_ts,
                    "last_access_at": now_ts,
                    "access_count": 1,
                    "active": 1,
                    "retired_at": 0,
                }
                created_nids.append(nid)
            path_to_nid[abs_str] = nid
        else:
            nodes[nid]["last_access_at"] = now_ts
            nodes[nid]["access_count"] = int(nodes[nid]["access_count"]) + 1
        accesses[nid] = ret
        nids.append(nid)
    return nids, created_nids


def _decay_incident_liaison_edges(
    edges: dict[tuple[str, str], dict[str, Any]],
    pair_set: set[tuple[str, str]],
    touched_nodes: set[str],
) -> None:
    for key, edge in edges.items():
        if key in pair_set:
            continue
        if key[0] not in touched_nodes and key[1] not in touched_nodes:
            continue
        cur_w = float(edge["weight"])
        edge["weight"] = (
            round(max(0.0, min(1.0, cur_w * _HELA_EDGE_RETENTION)), 6)
            if math.isfinite(cur_w)
            else 0.0
        )


def _apply_liaison_edge_step(
    edges: dict[tuple[str, str], dict[str, Any]],
    pairs: list[tuple[str, str]],
    *,
    ret: int,
    outcome: str,
) -> list[dict[str, Any]]:
    applied: list[dict[str, Any]] = []
    if not pairs:
        return applied
    pair_set = set(pairs)
    touched_nodes = {nid for pair in pairs for nid in pair}
    for a, b in pairs:
        existing = edges.get((a, b))
        if outcome == "completed":
            if existing is None:
                edges[(a, b)] = {
                    "node_a": a,
                    "node_b": b,
                    "weight": LIAISON_HELA_INIT_WEIGHT,
                    "reinforcement_count": 1,
                    "first_retrieval": ret,
                    "last_retrieval": ret,
                }
                applied.append(
                    {
                        "pair": [a, b],
                        "created": True,
                        "before": 0.0,
                        "after": LIAISON_HELA_INIT_WEIGHT,
                        "delta": LIAISON_HELA_INIT_WEIGHT,
                    }
                )
            else:
                before = float(existing["weight"])
                if before >= LIAISON_HELA_MAX_WEIGHT:
                    continue
                step = LIAISON_HELA_DELTA * (1.0 - before / LIAISON_HELA_MAX_WEIGHT)
                after = round(
                    min(LIAISON_HELA_MAX_WEIGHT, before + max(0.005, step)), 6
                )
                existing["weight"] = after
                existing["reinforcement_count"] = (
                    int(existing["reinforcement_count"]) + 1
                )
                existing["last_retrieval"] = ret
                applied.append(
                    {
                        "pair": [a, b],
                        "created": False,
                        "before": round(before, 6),
                        "after": after,
                        "delta": round(after - before, 6),
                    }
                )
        elif existing is not None:
            before = float(existing["weight"])
            after = round(max(0.0, before - LIAISON_HELA_REJECT_DAMP), 6)
            if after == before:
                continue
            existing["weight"] = after
            existing["last_retrieval"] = ret
            applied.append(
                {
                    "pair": [a, b],
                    "created": False,
                    "before": round(before, 6),
                    "after": after,
                    "delta": round(after - before, 6),
                }
            )
    # Apply bounded retention decay ONLY to non-reinforced incident edges of the
    # touched Liaison nodes, and ONLY when this step actually reinforced an edge.
    # Unrelated core HeLa edges stay intact and saturated Liaison pairs never oscillate.
    if outcome == "completed" and applied:
        _decay_incident_liaison_edges(edges, pair_set, touched_nodes)
    return applied


def reinforce_liaison_handoff_edges(
    repo_path: str | Path,
    rel_paths: list[str],
    *,
    linked_paths: list[str] | tuple[str, ...] = (),
    outcome: str = "completed",
    receipt_id: str = "",
) -> dict[str, Any]:
    """Record bounded, saturation-capped, reversible HeLa co-work edges from Liaison receipts."""
    if _is_hela_write_disabled():
        return {"status": "skipped_read_only", "updated_edges": 0, "applied_edges": []}
    if outcome not in {"completed", "rejected"}:
        return {"status": "skipped_outcome", "updated_edges": 0, "applied_edges": []}
    repo = _validate_repo_path(repo_path)
    primary_rels = _clean_coedit_rel_paths(repo, list(rel_paths))[
        :LIAISON_HELA_MAX_FILES
    ]
    linked_rels = [
        r
        for r in _clean_coedit_rel_paths(repo, list(linked_paths))[:4]
        if r not in primary_rels
    ]
    if len(primary_rels) + len(linked_rels) < 2 or not primary_rels:
        return {"status": "insufficient_files", "updated_edges": 0, "applied_edges": []}

    state_file = _resolve_hela_state_file(repo)
    try:
        with _hela_state_lock(state_file):
            try:
                state = _parse_hela_v2_structured(state_file)
            except ValueError as exc:
                sys.stderr.write(
                    f"[hela_graph] reinforce_liaison_handoff_edges refused corrupt state: {exc}\n"
                )
                return {
                    "status": "corrupt_state",
                    "updated_edges": 0,
                    "applied_edges": [],
                    "error": str(exc),
                }
            nodes, edges, accesses = state["nodes"], state["edges"], state["accesses"]
            now_ts = int(time.time())
            ret = int(state["retrievals"]) + 1
            path_to_nid = {
                n["file_path"]: nid for nid, n in nodes.items() if n.get("active")
            }
            create_missing = outcome == "completed"
            primary_nids, created_p = _ensure_liaison_file_nodes(
                repo,
                primary_rels,
                nodes,
                accesses,
                path_to_nid,
                now_ts=now_ts,
                ret=ret,
                create_missing=create_missing,
            )
            linked_nids, created_l = _ensure_liaison_file_nodes(
                repo,
                linked_rels,
                nodes,
                accesses,
                path_to_nid,
                now_ts=now_ts,
                ret=ret,
                create_missing=create_missing,
            )
            pairs = _build_liaison_pairs(primary_nids, linked_nids)
            applied = _apply_liaison_edge_step(edges, pairs, ret=ret, outcome=outcome)
            if applied:
                state["retrievals"] = ret
                _atomic_write_hela_file(state_file, _serialize_hela_v2(state))
    except ReanchorConflict as exc:
        sys.stderr.write(
            f"[hela_graph] reinforce_liaison_handoff_edges lock conflict: {exc}\n"
        )
        return {
            "status": "lock_busy",
            "updated_edges": 0,
            "applied_edges": [],
            "error": str(exc),
        }
    return {
        "status": "ok" if applied else "saturated_or_unchanged",
        "origin": "liaison_verified_handoff",
        "receipt_id": str(receipt_id or "")[:64],
        "outcome": outcome,
        "updated_edges": len(applied),
        "applied_edges": applied,
        "created_nodes": (created_p + created_l) if applied else [],
        "files": primary_rels,
    }


def _reverse_single_liaison_edge(
    edges: dict[tuple[str, str], dict[str, Any]], item: dict[str, Any]
) -> bool:
    pair = item.get("pair")
    if not isinstance(pair, list) or len(pair) != 2:
        return False
    key = (str(pair[0]), str(pair[1]))
    edge = edges.get(key)
    if edge is None:
        return False
    delta = float(item.get("delta") or 0.0)
    if item.get("created") and int(edge["reinforcement_count"]) <= 1:
        edges.pop(key, None)
        return True
    cur_w = float(edge["weight"])
    next_w = round(max(0.0, min(1.0, cur_w - delta)), 6)
    if next_w <= 0.0:
        edges.pop(key, None)
    else:
        edge["weight"] = next_w
        if delta > 0:
            edge["reinforcement_count"] = max(1, int(edge["reinforcement_count"]) - 1)
    return True


def reverse_liaison_handoff_edges(
    repo_path: str | Path, receipt_record: dict[str, Any]
) -> dict[str, Any]:
    """Deterministically undo Liaison HeLa edge deltas recorded by one receipt."""
    if _is_hela_write_disabled():
        return {"status": "skipped_read_only", "reversed_edges": 0}
    applied = receipt_record.get("applied_edges")
    if not isinstance(applied, list) or not applied:
        return {"status": "nothing_to_reverse", "reversed_edges": 0}
    repo = _validate_repo_path(repo_path)
    state_file = _resolve_hela_state_file(repo)
    reversed_count = 0
    try:
        with _hela_state_lock(state_file):
            state = _parse_hela_v2_structured(state_file)
            edges = state["edges"]
            for item in applied:
                if _reverse_single_liaison_edge(edges, item):
                    reversed_count += 1
            if reversed_count > 0:
                _atomic_write_hela_file(state_file, _serialize_hela_v2(state))
    except (ReanchorConflict, ValueError) as exc:
        sys.stderr.write(f"[hela_graph] reverse_liaison_handoff_edges skipped: {exc}\n")
        return {"status": "error", "reversed_edges": 0, "error": str(exc)}
    return {"status": "reversed", "reversed_edges": reversed_count}
