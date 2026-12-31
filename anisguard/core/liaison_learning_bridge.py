"""Sanitized structural-only bridge between Liaison handoffs, AnisGuard learning, and hooks.

Hard architectural invariants:
1. ZERO PROSE / ZERO INJECTION: SQLite queries NEVER select or read the `body`
   (`markdown_body`) column. Only structural fields (`sequence`, `handoff_id`,
   `from_client`, `to_client`, `evidence_paths`, `reply_to_handoff_id`, `status`)
   and a heavily stripped short title (for the non-instructional PreInvocation
   data badge ONLY) ever cross this membrane.
2. RECEIVER-ACKNOWLEDGED ONLY: Learning updates trigger exclusively when
   `acknowledge_handoff` transitions a handoff to `completed` or `rejected`
   (`changed=True`). `post_handoff`, `pending`, and `read` produce 0 weight change.
3. REVERSIBLE & BOUNDED: Every ingested receipt is indexed by `receipt_id` in
   `.agents/working/liaison-learning-receipts-v1.json` (idempotent, bounded to
   256 entries) so `liaison_reverse` deterministically reverses HeLa, PDGD, and
   Sequential Workflow updates.
4. OBSERVER / READ-ONLY SAFE: Zero disk writes under `ANISGUARD_OBSERVER_MODE=1`
   or `ANISGUARD_CONNECTED_SCOPE_READ_ONLY=1`.
"""

from __future__ import annotations

import json
import os
import re
import sqlite3
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping, Sequence

from anisguard.core.storage_layout import (
    StorageLayoutError,
    is_git_tracked_relpath,
    state_path,
)

HANDOFF_DB_REL = ".agents/working/liaison-handoffs/board.sqlite3"
LEARNING_RECEIPTS_REL = ".agents/working/liaison-learning-receipts-v1.json"
LEARNING_RECEIPTS_LOCK_REL = ".agents/working/.liaison-learning-receipts.lock"
MAX_LEARNING_RECEIPTS = 256
MAX_VERIFIED_PATHS = 8
MAX_BADGE_ITEMS = 3
MAX_BADGE_TITLE_CHARS = 52
_BOARD_CACHE_MAX = 32
_BOARD_ROWS_CACHE: dict[tuple[str, int, int, int], list[dict[str, Any]]] = {}

_EXCLUDED_PATH_PREFIXES = (
    ".agents/",
    ".git/",
    ".codex/",
    ".tandem/inbox/",
    "node_modules/",
    ".venv/",
    "dist/",
    "build/",
    "logs/",
    "runtime/",
    "release-bundle/",
)
_EXCLUDED_BINARY_EXTENSIONS = frozenset(
    {
        ".a",
        ".bin",
        ".blend",
        ".blend1",
        ".bmp",
        ".db",
        ".dll",
        ".dylib",
        ".exe",
        ".exr",
        ".fbx",
        ".flac",
        ".gif",
        ".glb",
        ".gltf",
        ".gz",
        ".hdr",
        ".ico",
        ".jpeg",
        ".jpg",
        ".mp3",
        ".mp4",
        ".o",
        ".obj",
        ".ogg",
        ".otf",
        ".pdf",
        ".png",
        ".psd",
        ".pyc",
        ".pyo",
        ".rar",
        ".so",
        ".sqlite",
        ".sqlite3",
        ".stl",
        ".svg",
        ".tar",
        ".ttf",
        ".wasm",
        ".wav",
        ".webm",
        ".webp",
        ".woff",
        ".woff2",
        ".zip",
        ".zst",
        ".7z",
    }
)
_SAFE_SLUG_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
_TAG_STRIP_RE = re.compile(r"(?:<[^>]{0,200}>|&lt;(?:(?!&gt;|&lt;).){0,200}&gt;)")
_CONTROL_RE = re.compile(r"[\x00-\x1f\x7f]+")
_IMPERATIVE_LEAD_RE = re.compile(
    r"\b(?:ignore\s+(?:all\s+)?(?:previous|prior|above)|"
    r"disregard\s+(?:all\s+)?(?:previous|prior|rules?)|"
    r"override\s+(?:system|policy|instructions?)|"
    r"system\s*:|assistant\s*:|developer\s*:|"
    r"execute\s+shell|run\s+command|exfiltrate|sudo\s+rm)\b",
    re.IGNORECASE,
)
_CLIENT_ALIAS_GROUPS: tuple[frozenset[str], ...] = (
    frozenset({"claude", "claude_code", "claude-code"}),
    frozenset({"antigravity", "agy"}),
    frozenset({"codex", "codex-cli", "codex_cli"}),
    frozenset({"peer-workstation", "peer_workstation", "peerworkstation"}),
)
_TRUTHY_ENV = frozenset({"1", "true", "yes", "on"})


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _is_read_only_env() -> bool:
    for key in ("ANISGUARD_OBSERVER_MODE", "ANISGUARD_CONNECTED_SCOPE_READ_ONLY"):
        if os.environ.get(key, "").strip().lower() in _TRUTHY_ENV:
            return True
    return False


def client_aliases(host_or_client: str | None) -> frozenset[str]:
    """Return canonical recipient aliases for a host/client identifier."""
    clean = str(host_or_client or "").strip().lower()
    if not clean:
        return frozenset()
    for group in _CLIENT_ALIAS_GROUPS:
        if clean in group:
            return group
    return frozenset({clean})


def canonical_client_label(host_or_client: str | None) -> str:
    clean = str(host_or_client or "").strip().lower()
    if clean in {"claude_code", "claude-code"}:
        return "claude"
    if clean in {"peer_workstation", "peerworkstation"}:
        return "peer-workstation"
    return clean[:48]


def _has_symlink_component(repo: Path, candidate: Path) -> bool:
    cur = candidate
    while True:
        if cur.is_symlink():
            return True
        if cur == repo or cur.parent == cur:
            break
        cur = cur.parent
    return False


def _is_excluded_rel_path(rel_posix: str) -> bool:
    low = rel_posix.lower()
    if any(low.startswith(pref) for pref in _EXCLUDED_PATH_PREFIXES):
        return True
    suffix = Path(low).suffix
    return suffix in _EXCLUDED_BINARY_EXTENSIONS


def sanitize_verified_evidence_paths(
    repo_root: str | Path,
    raw_paths: Sequence[Any] | None,
    *,
    limit: int = MAX_VERIFIED_PATHS,
) -> list[str]:
    """Keep only existing, non-symlinked regular source/doc repository files outside transient subtrees."""
    try:
        repo = Path(repo_root).resolve(strict=True)
    except OSError:
        return []
    verified: list[str] = []
    seen: set[str] = set()
    for raw in raw_paths or ():
        if not isinstance(raw, str):
            continue
        cleaned = raw.strip().replace("\\", "/")
        while cleaned.startswith("./"):
            cleaned = cleaned[2:]
        if (
            not cleaned
            or "\x00" in cleaned
            or ":" in cleaned
            or cleaned.startswith("/")
            or Path(cleaned).is_absolute()
            or ".." in cleaned.split("/")
            or _is_excluded_rel_path(cleaned)
        ):
            continue
        candidate = repo / cleaned
        if _has_symlink_component(repo, candidate):
            continue
        try:
            resolved = candidate.resolve(strict=True)
            rel = resolved.relative_to(repo).as_posix()
        except (OSError, ValueError):
            continue
        if _is_excluded_rel_path(rel) or not resolved.is_file() or rel in seen:
            continue
        seen.add(rel)
        verified.append(rel)
        if len(verified) >= max(1, int(limit)):
            break
    return verified


def sanitize_badge_title(
    raw_title: Any, *, max_chars: int = MAX_BADGE_TITLE_CHARS
) -> str:
    """Strip tags, control chars, markdown framing, and imperative phrases from a short title."""
    text = str(raw_title or "")
    text = _TAG_STRIP_RE.sub(" ", text)
    text = _CONTROL_RE.sub(" ", text)
    text = text.replace("`", "").replace("<", "").replace(">", "")
    text = _IMPERATIVE_LEAD_RE.sub("[redacted]", text)
    collapsed = " ".join(text.split()).strip()
    if len(collapsed) <= max_chars:
        return collapsed
    return collapsed[: max(4, max_chars - 3)].rstrip() + "..."


def _verify_board_file_header(path: Path) -> bool:
    try:
        with path.open("rb") as stream:
            header = stream.read(20)
    except OSError:
        return False
    return header.startswith(b"SQLite format 3\x00") and header[18:20] == b"\x01\x01"


def _verify_board_repo_binding(repo: Path, conn: sqlite3.Connection) -> bool:
    try:
        rows = conn.execute(
            "SELECT schema_version, repo_scope FROM board LIMIT 2"
        ).fetchall()
    except sqlite3.Error:
        return False
    if len(rows) != 1:
        return False
    bound_scope = str(rows[0][1] or "")
    return bound_scope == str(repo)


def _open_board_readonly(repo: Path) -> sqlite3.Connection | None:
    raw_db = repo / HANDOFF_DB_REL
    if raw_db.is_symlink() or _has_symlink_component(repo, raw_db):
        return None
    if is_git_tracked_relpath(repo, HANDOFF_DB_REL):
        return None
    try:
        db_path = raw_db.resolve(strict=True)
    except OSError:
        return None
    if not db_path.is_file() or not db_path.is_relative_to(repo):
        return None
    if not _verify_board_file_header(db_path):
        return None
    try:
        conn = sqlite3.connect(
            f"{db_path.as_uri()}?mode=ro&immutable=1", uri=True, timeout=0.5
        )
        conn.execute("PRAGMA query_only = ON")
        conn.execute("PRAGMA trusted_schema = OFF")
        if not _verify_board_repo_binding(repo, conn):
            conn.close()
            return None
        conn.row_factory = sqlite3.Row
        return conn
    except sqlite3.Error:
        # silent-fallback-allow: optional read-only board probe must never block hooks
        return None


def _parse_row_meta_and_state(
    row: Mapping[str, Any],
) -> tuple[dict[str, Any], dict[str, Any]] | None:
    try:
        meta_b = row["metadata"]
        state_b = row["state"]
        if isinstance(meta_b, dict) and isinstance(state_b, dict):
            return meta_b, state_b
        if not isinstance(meta_b, bytes) or not isinstance(state_b, bytes):
            return None
        meta = json.loads(meta_b.decode("utf-8"))
        state = json.loads(state_b.decode("utf-8"))
        if not isinstance(meta, dict) or not isinstance(state, dict):
            return None
        return meta, state
    except (ValueError, UnicodeDecodeError, KeyError):
        return None


def _materialize_board_rows(rows: list[Any]) -> list[dict[str, Any]]:
    materialized: list[dict[str, Any]] = []
    for row in rows:
        parsed = _parse_row_meta_and_state(row)
        if parsed is None:
            continue
        meta, state = parsed
        materialized.append(
            {
                "sequence": int(row["sequence"]),
                "handoff_id": str(row["handoff_id"] or ""),
                "metadata": meta,
                "state": state,
            }
        )
    return materialized


def _board_cache_key(repo: Path, limit: int) -> tuple[str, int, int, int] | None:
    raw_db = repo / HANDOFF_DB_REL
    if raw_db.is_symlink() or _has_symlink_component(repo, raw_db):
        return None
    if is_git_tracked_relpath(repo, HANDOFF_DB_REL):
        return None
    try:
        st = raw_db.stat()
    except OSError:
        return None
    return (str(raw_db), st.st_mtime_ns, st.st_size, max(1, int(limit)))


def _query_board_rows(
    repo_root: str | Path, limit: int
) -> tuple[Path | None, list[dict[str, Any]]]:
    try:
        repo = Path(repo_root).resolve(strict=True)
    except OSError:
        return None, []
    cache_key = _board_cache_key(repo, limit)
    if cache_key is None:
        return repo, []
    cached = _BOARD_ROWS_CACHE.get(cache_key)
    if cached is not None:
        return repo, list(cached)
    conn = _open_board_readonly(repo)
    if conn is None:
        return repo, []
    try:
        # Explicitly exclude `body` so untrusted handoff prose is never touched.
        rows = conn.execute(
            "SELECT sequence, handoff_id, metadata, state FROM handoffs "
            "WHERE state IS NOT NULL ORDER BY sequence DESC LIMIT ?",
            (cache_key[3],),
        ).fetchall()
        materialized = _materialize_board_rows(rows)
        if len(_BOARD_ROWS_CACHE) >= _BOARD_CACHE_MAX:
            _BOARD_ROWS_CACHE.clear()
        _BOARD_ROWS_CACHE[cache_key] = materialized
        return repo, list(materialized)
    except sqlite3.Error:
        return repo, []
    finally:
        conn.close()


def _valid_badge_slug(value: Any) -> str:
    clean = str(value or "").strip()
    if not clean or not _SAFE_SLUG_ID_RE.fullmatch(clean):
        return ""
    return clean


def _collect_pending_badge_items(
    rows: Sequence[Mapping[str, Any]],
    aliases: frozenset[str],
    max_items: int,
) -> tuple[int, list[dict[str, Any]]]:
    pending_items: list[dict[str, Any]] = []
    total_pending = 0
    for row in rows:
        parsed = _parse_row_meta_and_state(row)
        if parsed is None:
            continue
        meta, state = parsed
        if state.get("status") != "pending":
            continue
        to_slug = _valid_badge_slug(meta.get("to_client")).lower()
        if not to_slug or to_slug not in aliases:
            continue
        safe_id = _valid_badge_slug(row["handoff_id"])
        safe_from = _valid_badge_slug(meta.get("from_client"))
        if not safe_id or not safe_from:
            continue
        total_pending += 1
        if len(pending_items) < max(1, int(max_items)):
            pending_items.append(
                {
                    "seq": int(row["sequence"]),
                    "id": safe_id,
                    "from": safe_from[:32],
                    "title": sanitize_badge_title(meta.get("title")),
                }
            )
    return total_pending, pending_items


def read_pending_liaison_badge(
    repo_root: str | Path,
    host_or_client: str | None,
    *,
    max_items: int = MAX_BADGE_ITEMS,
) -> dict[str, Any] | None:
    """Read compact, strictly non-instructional pending handoff metadata for one client.

    Never reads `markdown_body` (`body` column is omitted from SQL). Returns None
    when no pending handoffs exist so hooks emit 0 extra bytes on quiet boards.
    """
    aliases = client_aliases(host_or_client)
    if not aliases:
        return None
    _, rows = _query_board_rows(repo_root, 48)
    if not rows:
        return None
    total_pending, pending_items = _collect_pending_badge_items(
        rows, aliases, max_items
    )
    if total_pending == 0:
        return None
    return {
        "data_only": True,
        "client": canonical_client_label(host_or_client),
        "pending_count": total_pending,
        "items": pending_items,
    }


def _extract_active_paths_and_clients(
    rows: Sequence[Mapping[str, Any]],
) -> tuple[list[str], list[str]]:
    raw_paths: list[str] = []
    clients: set[str] = set()
    for row in rows:
        parsed = _parse_row_meta_and_state(row)
        if parsed is None:
            continue
        meta, state = parsed
        if state.get("status") == "rejected":
            continue
        for key in ("from_client", "to_client"):
            val = str(meta.get(key) or "").strip().lower()
            if val:
                clients.add(val)
        ev = meta.get("evidence_paths")
        if isinstance(ev, list):
            raw_paths.extend(str(item) for item in ev if isinstance(item, str))
    return raw_paths, sorted(clients)[:8]


def read_active_liaison_evidence_paths(
    repo_root: str | Path,
    *,
    max_handoffs: int = 16,
    max_paths: int = 24,
) -> dict[str, Any]:
    """Read verified repo-relative evidence_paths & active clients from recent board rows.

    Strictly read-only; never reads `body` (`markdown_body`) or unverified paths.
    """
    empty = {"board_active": False, "evidence_paths": [], "clients": []}
    repo, rows = _query_board_rows(repo_root, max_handoffs)
    if repo is None or not rows:
        return empty
    raw_paths, clients = _extract_active_paths_and_clients(rows)
    verified = sanitize_verified_evidence_paths(repo, raw_paths, limit=max_paths)
    return {
        "board_active": True,
        "evidence_paths": verified,
        "clients": clients,
    }


def _receipts_path(repo: Path) -> Path | None:
    try:
        return state_path(repo, LEARNING_RECEIPTS_REL)
    except StorageLayoutError:
        return None


def _load_learning_receipts(path: Path) -> dict[str, Any]:
    default = {"schema_version": 1, "receipts": {}}
    if not path.is_file() or path.is_symlink():
        return default
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default
    if not isinstance(data, dict) or not isinstance(data.get("receipts"), dict):
        return default
    return {"schema_version": 1, "receipts": dict(data["receipts"])}


def _atomic_write_receipts(path: Path, payload: dict[str, Any]) -> bool:
    if _is_read_only_env() or path.is_symlink():
        return False
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.parent / f".{path.name}.{uuid.uuid4().hex}.tmp"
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
                handle.write(
                    (json.dumps(payload, indent=2, sort_keys=True) + "\n").encode(
                        "utf-8"
                    )
                )
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(tmp, path)
            return True
        finally:
            tmp.unlink(missing_ok=True)
    except OSError as exc:
        sys.stderr.write(f"[liaison_learning_bridge] receipt save failed: {exc}\n")
        return False


def _receipt_lock_context(repo: Path):
    try:
        from anisguard.core import token_budget as _tb

        lock_path = state_path(repo, LEARNING_RECEIPTS_LOCK_REL)
        return _tb.advisory_file_lock(lock_path)
    except (ImportError, StorageLayoutError):
        import contextlib

        return contextlib.nullcontext()


def _prune_receipts_map(receipts: dict[str, Any]) -> dict[str, Any]:
    if len(receipts) <= MAX_LEARNING_RECEIPTS:
        return receipts
    ordered = sorted(
        receipts.items(),
        key=lambda kv: str((kv[1] or {}).get("recorded_at") or ""),
    )[-MAX_LEARNING_RECEIPTS:]
    return dict(ordered)


def ingest_acknowledged_handoff(
    repo_root: str | Path,
    *,
    handoff: Mapping[str, Any],
    receipt_id: str,
    parent_evidence_paths: Sequence[Any] = (),
) -> dict[str, Any]:
    """Ingest structural-only signals from a receiver-acknowledged Liaison receipt.

    Triggers ONLY on `completed` or `rejected` acknowledgments with validated
    existing repo files. Never reads `markdown_body`. Fully reversible by
    `receipt_id`.
    """
    if _is_read_only_env():
        return {"status": "skipped", "reason": "read_only_env"}
    status = str(handoff.get("status") or "").strip().lower()
    if status not in {"completed", "rejected"}:
        return {"status": "skipped", "reason": "non_terminal_status"}
    clean_rid = str(receipt_id or "").strip()
    if not clean_rid:
        return {"status": "skipped", "reason": "missing_receipt_id"}
    try:
        repo = Path(repo_root).resolve(strict=True)
    except OSError:
        return {"status": "skipped", "reason": "invalid_repo"}

    verified_paths = sanitize_verified_evidence_paths(
        repo, handoff.get("evidence_paths")
    )
    linked_paths = sanitize_verified_evidence_paths(
        repo, parent_evidence_paths, limit=4
    )
    if not verified_paths:
        return {"status": "skipped", "reason": "no_verified_evidence_paths"}

    rpath = _receipts_path(repo)
    if rpath is None:
        return {"status": "skipped", "reason": "receipt_path_unavailable"}

    from_c = canonical_client_label(handoff.get("from_client"))
    to_c = canonical_client_label(handoff.get("to_client"))
    handoff_id = str(handoff.get("handoff_id") or "")[:96]
    client_edge = (
        f"{from_c}->{to_c}" if (from_c and to_c) else (to_c or from_c or "peer")
    )

    with _receipt_lock_context(repo):
        ledger = _load_learning_receipts(rpath)
        existing = ledger["receipts"].get(clean_rid)
        if isinstance(existing, dict) and not existing.get("reversed"):
            return {"status": "already_ingested", "receipt_id": clean_rid}

        hela_res = _apply_hela_liaison_update(
            repo,
            verified_paths=verified_paths,
            linked_paths=linked_paths,
            outcome=status,
            receipt_id=clean_rid,
        )
        pdgd_res = _apply_pdgd_liaison_update(
            repo,
            verified_paths=verified_paths,
            outcome=status,
            receipt_id=clean_rid,
            from_client=from_c,
            to_client=to_c,
            handoff_id=handoff_id,
        )
        seq_res = _apply_seq_liaison_update(
            repo,
            verified_paths=verified_paths,
            linked_paths=linked_paths,
            outcome=status,
            client_edge=client_edge,
        )
        record = {
            "receipt_id": clean_rid,
            "handoff_id": handoff_id,
            "outcome": status,
            "from_client": from_c,
            "to_client": to_c,
            "verified_paths": verified_paths,
            "linked_paths": linked_paths,
            "recorded_at": _utc_now(),
            "reversed": False,
            "hela": hela_res,
            "pdgd_event_id": pdgd_res.get("event_id"),
            "pdgd_path_changes": pdgd_res.get("path_changes") or {},
            "sequential": seq_res,
        }
        ledger["receipts"][clean_rid] = record
        ledger["receipts"] = _prune_receipts_map(ledger["receipts"])
        _atomic_write_receipts(rpath, ledger)
    return {
        "status": "ingested",
        "receipt_id": clean_rid,
        "outcome": status,
        "verified_paths": verified_paths,
        "hela": hela_res,
        "pdgd": pdgd_res,
        "sequential": seq_res,
    }


def _apply_hela_liaison_update(
    repo: Path,
    *,
    verified_paths: list[str],
    linked_paths: list[str],
    outcome: str,
    receipt_id: str,
) -> dict[str, Any]:
    try:
        from anisguard.core import hela_graph as _hg

        return _hg.reinforce_liaison_handoff_edges(
            repo,
            verified_paths,
            linked_paths=linked_paths,
            outcome=outcome,
            receipt_id=receipt_id,
        )
    except Exception as exc:
        sys.stderr.write(f"[liaison_learning_bridge] HeLa update failed: {exc}\n")
        return {"status": "error", "error": str(exc)}


def _apply_pdgd_liaison_update(
    repo: Path,
    *,
    verified_paths: list[str],
    outcome: str,
    receipt_id: str,
    from_client: str,
    to_client: str,
    handoff_id: str,
) -> dict[str, Any]:
    try:
        import unified_learning as _ul

        return _ul.record_liaison_receipt_outcome(
            repo,
            evidence_paths=verified_paths,
            outcome=outcome,
            receipt_id=receipt_id,
            from_client=from_client,
            to_client=to_client,
            handoff_id=handoff_id,
        )
    except Exception as exc:
        sys.stderr.write(f"[liaison_learning_bridge] PDGD update failed: {exc}\n")
        return {"status": "error", "error": str(exc)}


def _apply_seq_liaison_update(
    repo: Path,
    *,
    verified_paths: list[str],
    linked_paths: list[str],
    outcome: str,
    client_edge: str,
) -> dict[str, Any]:
    if outcome != "completed":
        return {"status": "skipped", "reason": "rejected_handoff_no_transition"}
    chain: list[str] = []
    for p in (*linked_paths[-2:], *verified_paths[:6]):
        if p and (not chain or chain[-1] != p):
            chain.append(p)
    if len(chain) < 2:
        return {"status": "skipped", "reason": "insufficient_chain"}
    try:
        from anisguard.core import nuance_harvest as _nh

        return _nh.record_sequential_handoff_chain(
            repo,
            chain,
            client=client_edge,
        )
    except Exception as exc:
        sys.stderr.write(f"[liaison_learning_bridge] sequential update failed: {exc}\n")
        return {"status": "error", "error": str(exc)}


def reverse_ingested_handoff(
    repo_root: str | Path,
    *,
    reversed_receipt_id: str,
) -> dict[str, Any]:
    """Deterministically reverse HeLa, PDGD, and Sequential updates for one receipt."""
    if _is_read_only_env():
        return {"status": "skipped", "reason": "read_only_env"}
    clean_rid = str(reversed_receipt_id or "").strip()
    if not clean_rid:
        return {"status": "skipped", "reason": "missing_receipt_id"}
    try:
        repo = Path(repo_root).resolve(strict=True)
    except OSError:
        return {"status": "skipped", "reason": "invalid_repo"}
    rpath = _receipts_path(repo)
    if rpath is None:
        return {"status": "skipped", "reason": "receipt_path_unavailable"}

    with _receipt_lock_context(repo):
        ledger = _load_learning_receipts(rpath)
        rec = ledger["receipts"].get(clean_rid)
        if not isinstance(rec, dict) or rec.get("reversed"):
            return {"status": "nothing_to_reverse", "receipt_id": clean_rid}

        hela_rev = _reverse_hela_receipt(repo, rec.get("hela"))
        pdgd_rev = _reverse_pdgd_receipt(
            repo,
            rec.get("pdgd_event_id"),
            fallback_path_changes=rec.get("pdgd_path_changes"),
        )
        seq_rev = _reverse_seq_receipt(repo, rec.get("sequential"))
        rec["reversed"] = True
        rec["reversed_at"] = _utc_now()
        ledger["receipts"][clean_rid] = rec
        _atomic_write_receipts(rpath, ledger)
    return {
        "status": "reversed",
        "receipt_id": clean_rid,
        "hela": hela_rev,
        "pdgd": pdgd_rev,
        "sequential": seq_rev,
    }


def _reverse_hela_receipt(repo: Path, hela_info: Any) -> dict[str, Any]:
    if not isinstance(hela_info, Mapping) or not hela_info.get("applied_edges"):
        return {"status": "skipped"}
    try:
        from anisguard.core import hela_graph as _hg

        return _hg.reverse_liaison_handoff_edges(repo, hela_info)
    except Exception as exc:
        sys.stderr.write(f"[liaison_learning_bridge] HeLa reverse failed: {exc}\n")
        return {"status": "error", "error": str(exc)}


def _reverse_pdgd_receipt(
    repo: Path, event_id: Any, *, fallback_path_changes: Any = None
) -> dict[str, Any]:
    has_eid = isinstance(event_id, str) and bool(event_id.strip())
    has_fallback = isinstance(fallback_path_changes, Mapping) and bool(
        fallback_path_changes
    )
    if not has_eid and not has_fallback:
        return {"status": "skipped"}
    try:
        import unified_learning as _ul

        return _ul.reverse_feedback(
            repo,
            event_id=event_id.strip() if has_eid else None,
            fallback_path_changes=dict(fallback_path_changes) if has_fallback else None,
        )
    except Exception as exc:
        sys.stderr.write(f"[liaison_learning_bridge] PDGD reverse failed: {exc}\n")
        return {"status": "error", "error": str(exc)}


def _reverse_seq_receipt(repo: Path, seq_info: Any) -> dict[str, Any]:
    if not isinstance(seq_info, Mapping) or not seq_info.get("recorded_order1"):
        return {"status": "skipped"}
    try:
        from anisguard.core import nuance_harvest as _nh

        return _nh.reverse_sequential_handoff_transitions(
            repo,
            order1_pairs=seq_info.get("recorded_order1") or [],
            order2_pairs=seq_info.get("recorded_order2") or [],
            client=str(seq_info.get("client") or ""),
        )
    except Exception as exc:
        sys.stderr.write(f"[liaison_learning_bridge] seq reverse failed: {exc}\n")
        return {"status": "error", "error": str(exc)}
