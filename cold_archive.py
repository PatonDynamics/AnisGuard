#!/usr/bin/env python3
"""Bi-temporal Zstd-compressed cold archive for aged and superseded AnisGuard memory.

Keeps active Markdown memory small while preserving 100% of superseded and aged
records in a compressed cold store (.agents/memory/cold_archive.jsonl.zst) with a
tiny searchable index unpacked only on explicit historical recall.
"""

from __future__ import annotations

import argparse
import array
import base64
import contextlib
import datetime
import errno
import hashlib
import json
import math
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import time
import zlib
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

try:
    import fcntl
except ImportError:
    fcntl = None  # type: ignore[assignment]
try:
    import msvcrt
except ImportError:
    msvcrt = None  # type: ignore[assignment]

COLD_ARCHIVE_ZST = "cold_archive.jsonl.zst"
COLD_ARCHIVE_ZLIB = "cold_archive.jsonl.zlib"
COLD_INDEX_NAME = "cold_archive_index.json"
TOKEN_RE = re.compile(r"[a-z0-9_]{2,40}")
AUTO_PACK_MAX_HOT_BYTES = 48 * 1024
AUTO_PACK_KEEP_RECENT_HOT = 20

# 1024-bit FlyHash WTA constants — exact parity with src/core/flyhash_experiment.hpp
FLY_DIMS = 1024
FLY_BYTES = FLY_DIMS // 8
FLY_ACTIVE_BITS = 48
FLY_PROJECTIONS = 8
_MASK64 = 0xFFFFFFFFFFFFFFFF
_STOPWORDS = frozenset(
    {
        "the",
        "and",
        "for",
        "with",
        "that",
        "this",
        "from",
        "into",
        "were",
        "have",
        "has",
        "had",
        "not",
        "but",
        "are",
        "was",
        "will",
        "can",
        "all",
        "its",
        "our",
        "your",
        "you",
        "they",
        "them",
        "been",
        "being",
        "than",
        "then",
        "also",
        "only",
        "just",
        "more",
        "some",
        "when",
        "where",
        "which",
        "what",
        "how",
        "why",
        "who",
        "summary",
        "evidence",
        "observed",
        "valid",
        "status",
        "active",
        "archived",
        "memory",
        "episode",
        "record",
        "temporal",
        "scope",
        "repo",
        "true",
        "false",
    }
)


def _fnv1a64(text: str, seed: int = 14695981039346656037) -> int:
    h = seed & _MASK64
    for b in text.encode("utf-8", errors="ignore"):
        h ^= b
        h = (h * 1099511628211) & _MASK64
    return h


def _splitmix64(x: int) -> int:
    x = (x + 0x9E3779B97F4A7C15) & _MASK64
    x = ((x ^ (x >> 30)) * 0xBF58476D1CE4E5B9) & _MASK64
    x = ((x ^ (x >> 27)) * 0x94D049BB133111EB) & _MASK64
    return (x ^ (x >> 31)) & _MASK64


_TOKEN_DELIMS = frozenset(b" \t\r\n\v\f_-/\\.,(){}[];:\"'")


def tokenize_for_flyhash(text: str) -> list[str]:
    """Exact byte-level parity with gem-core.cpp::tokenize() (ASCII camelCase + acronym boundaries)."""
    raw = text.encode("utf-8", errors="ignore")
    n = len(raw)
    tokens: list[str] = []
    word = bytearray()
    for i, c in enumerate(raw):
        prev = raw[i - 1] if i > 0 else 0
        if (
            i > 0
            and (65 <= c <= 90)
            and (
                (97 <= prev <= 122)
                or ((65 <= prev <= 90) and i + 1 < n and (97 <= raw[i + 1] <= 122))
            )
        ):
            if word:
                tokens.append(word.decode("ascii"))
                word.clear()
        if c in _TOKEN_DELIMS:
            if word:
                tokens.append(word.decode("ascii"))
                word.clear()
        elif (48 <= c <= 57) or (65 <= c <= 90) or (97 <= c <= 122):
            word.append(c + 32 if (65 <= c <= 90) else c)
    if word:
        tokens.append(word.decode("ascii"))
    return tokens


def _f32(val: float) -> float:
    return struct.unpack("<f", struct.pack("<f", val))[0]


def _flyhash_accum(activations: array.array, feat_hash: int, weight: float) -> None:
    w32 = _f32(weight)
    state = feat_hash
    for _ in range(FLY_PROJECTIONS):
        state = _splitmix64(state)
        cell = state & (FLY_DIMS - 1)
        activations[cell] = activations[cell] + w32


def _accum_flyhash_path_hint(activations: array.array, path_hint: str) -> bool:
    if not path_hint:
        return False
    hint_bytes = path_hint.encode("utf-8", errors="ignore")
    part = bytearray()
    any_signal = False
    for i in range(len(hint_bytes) + 1):
        c = hint_bytes[i] if i < len(hint_bytes) else 47  # '/'
        if (48 <= c <= 57) or (65 <= c <= 90) or (97 <= c <= 122):
            part.append(c + 32 if (65 <= c <= 90) else c)
            continue
        if len(part) >= 3:
            pstr = part.decode("ascii")
            _flyhash_accum(activations, _fnv1a64(pstr, 0xA5A5A5A512345678), 2.2)
            for g in range(min(max(0, len(pstr) - 2), 16) if len(pstr) >= 4 else 0):
                _flyhash_accum(
                    activations, _fnv1a64(pstr[g : g + 3], 0x3C6EF372FE94F82B), 0.45
                )
            any_signal = True
        part.clear()
    return any_signal


def _accum_flyhash_tokens(
    activations: array.array,
    tokens: list[str],
    idf_lookup: Callable[[str], float] | None,
    max_tokens: int,
) -> bool:
    any_signal = False
    for tok in tokens[: max(0, int(max_tokens))]:
        if len(tok) < 2:
            continue
        w = 1.0
        if idf_lookup is not None:
            idf_val = float(idf_lookup(tok))
            if math.isfinite(idf_val) and idf_val > 0.0:
                w = min(6.0, idf_val)
        w32 = _f32(w)
        _flyhash_accum(activations, _fnv1a64(tok), w32)
        if len(tok) >= 4:
            tri_w = _f32(w32 * _f32(0.25))
            for g in range(min(len(tok) - 2, 12)):
                _flyhash_accum(
                    activations, _fnv1a64(tok[g : g + 3], 0x3C6EF372FE94F82B), tri_w
                )
        any_signal = True
    return any_signal


def _pack_flyhash_wta(activations: array.array) -> bytes:
    mean = sum(float(v) for v in activations if math.isfinite(v)) / float(FLY_DIMS)
    ranked = [
        (_f32((float(v) if math.isfinite(v) else 0.0) - mean), idx)
        for idx, v in enumerate(activations)
    ]
    # Exact C++ tie-breaker: higher score first, smallest index breaks ties.
    ranked.sort(key=lambda item: (-item[0], item[1]))
    buf = bytearray(FLY_BYTES)
    has_bits = False
    for val, idx in ranked[:FLY_ACTIVE_BITS]:
        if val <= 0.0:
            continue
        buf[idx >> 3] |= 1 << (idx & 7)
        has_bits = True
    return bytes(buf) if has_bits else b""


def flyhash_1024_from_tokens(
    tokens: list[str],
    *,
    idf_lookup: Callable[[str], float] | None = None,
    path_hint: str = "",
    max_tokens: int = 160,
) -> bytes:
    """Bit-for-bit parity with C++ anisguard_flyhash::encodeTokensAndTrigramsWithLookup."""
    activations = array.array("f", [0.0] * FLY_DIMS)
    sig_path = _accum_flyhash_path_hint(activations, path_hint)
    sig_tok = _accum_flyhash_tokens(activations, tokens, idf_lookup, max_tokens)
    if not (sig_path or sig_tok):
        return b""
    return _pack_flyhash_wta(activations)


def flyhash_1024_bytes(
    text: str,
    heading: str = "",
    *,
    max_tokens: int = 160,
    idf_lookup: Callable[[str], float] | None = None,
) -> bytes:
    """Compute a 128-byte (1024-bit, K=48) FlyHash WTA fingerprint with exact C++ parity."""
    return flyhash_1024_from_tokens(
        tokenize_for_flyhash(text),
        idf_lookup=idf_lookup,
        path_hint=heading,
        max_tokens=max_tokens,
    )


def flyhash_1024_b64(text: str, heading: str = "") -> str:
    raw = flyhash_1024_bytes(text, heading)
    return base64.b64encode(raw).decode("ascii") if raw else ""


def decode_flyhash_1024_b64(encoded: str) -> bytes:
    if not encoded or encoded == "-":
        return b""
    try:
        raw = base64.b64decode(encoded, validate=True)
    except (ValueError, TypeError):
        return b""
    return raw if len(raw) == FLY_BYTES else b""


def flyhash_1024_similarity(raw_a: bytes, raw_b: bytes) -> float:
    if len(raw_a) != FLY_BYTES or len(raw_b) != FLY_BYTES:
        return 0.0
    int_a = int.from_bytes(raw_a, "little")
    int_b = int.from_bytes(raw_b, "little")
    return (int_a & int_b).bit_count() / float(FLY_ACTIVE_BITS)


def _compact_rare_tokens(raw_text: str, limit: int = 128) -> list[str]:
    """Select compact high-signal tokens (recurring entities + distinctive identifiers)."""
    counts: dict[str, int] = {}
    for tok in TOKEN_RE.findall(raw_text.lower()):
        if len(tok) >= 3 and tok not in _STOPWORDS and not tok.isdigit():
            counts[tok] = counts.get(tok, 0) + 1
    ordered = sorted(
        counts.keys(),
        key=lambda t: (-min(counts[t], 4), -min(len(t), 12), t),
    )
    return ordered[:limit]


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _utc_now() -> str:
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _extract_field(body: str, names: tuple[str, ...]) -> str:
    for line in body.splitlines():
        stripped = line.strip()
        if not stripped.startswith("-"):
            continue
        inner = stripped[1:].strip()
        low = inner.lower()
        for name in names:
            prefix = name.lower() + ":"
            if low.startswith(prefix):
                return inner[len(prefix) :].strip()
    return ""


def _parse_markdown_records(markdown_text: str) -> tuple[str, list[dict[str, Any]]]:
    """Split a curated memory Markdown file into preamble + ### (or ##) record blocks."""
    lines = markdown_text.splitlines(keepends=True)
    has_h3 = any(line.startswith("### ") for line in lines)
    marker = "### " if has_h3 else "## "
    preamble_lines: list[str] = []
    blocks: list[list[str]] = []
    current: list[str] | None = None
    for line in lines:
        if line.startswith(marker):
            if current is not None:
                blocks.append(current)
            current = [line]
        elif current is None:
            preamble_lines.append(line)
        else:
            current.append(line)
    if current is not None:
        blocks.append(current)

    records: list[dict[str, Any]] = []
    for block in blocks:
        raw = "".join(block)
        heading = block[0].strip()
        rec_id = _extract_field(raw, ("Memory-id", "Record-id"))
        if not rec_id:
            rec_id = "cold-" + _sha256_bytes(raw.encode("utf-8"))[:16]
        observed_at = _extract_field(raw, ("Observed-at", "Date"))
        if not observed_at:
            m = re.search(r"\b(\d{4}-\d{2}-\d{2}(?:T[0-9:.]+Z)?)\b", heading)
            observed_at = m.group(1) if m else ""
        valid_from = _extract_field(raw, ("Valid-from", "valid_from")) or observed_at
        valid_until = _extract_field(raw, ("Valid-until", "valid_until"))
        superseded_by = _extract_field(
            raw, ("Superseded-by", "superseded_by", "Contradicted-by", "Replacement-id")
        )
        status = (
            _extract_field(raw, ("Temporal-status", "Status")).lower() or "archived"
        )
        tokens = _compact_rare_tokens(raw, limit=128)
        fly1024 = flyhash_1024_b64(raw, heading)
        records.append(
            {
                "id": rec_id,
                "heading": heading,
                "status": status,
                "observed_at": observed_at,
                "valid_from": valid_from,
                "valid_until": valid_until,
                "superseded_by": superseded_by,
                "sha256": _sha256_bytes(raw.encode("utf-8")),
                "utf8_bytes": len(raw.encode("utf-8")),
                "tokens": tokens,
                "fly1024": fly1024,
                "body": raw,
            }
        )
    return "".join(preamble_lines), records


MAX_COLD_ARCHIVE_COMPRESSED_BYTES = 16 * 1024 * 1024
MAX_COLD_ARCHIVE_DECOMPRESSED_BYTES = 32 * 1024 * 1024
ZSTD_SUBPROCESS_TIMEOUT_S = 15.0


def _read_bounded_regular_file(path: Path, max_bytes: int) -> bytes:
    """Read at most max_bytes from a regular non-symlink file, refusing bombs/symlinks."""
    if path.is_symlink() or not path.is_file():
        raise ValueError(f"Refusing missing or symlinked archive file: {path.name}")
    size = path.stat().st_size
    if size > max_bytes:
        raise ValueError(
            f"Archive file {path.name} exceeds safety cap ({size} > {max_bytes} bytes)"
        )
    return path.read_bytes()


def _compress_payload(raw_bytes: bytes) -> tuple[bytes, str]:
    zstd_bin = shutil.which("zstd")
    if zstd_bin:
        proc = subprocess.run(
            [zstd_bin, "-10", "-c", "-"],
            input=raw_bytes,
            capture_output=True,
            timeout=ZSTD_SUBPROCESS_TIMEOUT_S,
            check=False,
        )
        if proc.returncode == 0 and proc.stdout:
            return proc.stdout, "zstd"
    return zlib.compress(raw_bytes, level=9), "zlib"


def _decompress_zstd_bounded(zstd_bin: str, blob: bytes, max_bytes: int) -> bytes:
    """Stream-decompress zstd with strict output byte cap and timeout (blocks zip bombs)."""
    proc = subprocess.Popen(
        [zstd_bin, "-dc", "-"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    assert (
        proc.stdin is not None and proc.stdout is not None and proc.stderr is not None
    )
    try:
        try:
            proc.stdin.write(blob)
            proc.stdin.close()
        except BrokenPipeError:
            pass
        chunks: list[bytes] = []
        total = 0
        deadline = time.monotonic() + ZSTD_SUBPROCESS_TIMEOUT_S
        while True:
            if time.monotonic() > deadline:
                proc.kill()
                raise RuntimeError("zstd decompression timed out")
            piece = proc.stdout.read(65_536)
            if not piece:
                break
            total += len(piece)
            if total > max_bytes:
                proc.kill()
                raise ValueError(
                    f"Cold archive decompressed output exceeds {max_bytes} byte safety limit"
                )
            chunks.append(piece)
        rc = proc.wait(timeout=max(1.0, deadline - time.monotonic()))
        if rc != 0:
            err_msg = proc.stderr.read(512).decode("utf-8", errors="replace").strip()
            raise RuntimeError(f"zstd decompression failed (rc={rc}): {err_msg}")
        return b"".join(chunks)
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=2.0)


def _decompress_payload(
    blob: bytes,
    codec: str,
    *,
    max_output_bytes: int = MAX_COLD_ARCHIVE_DECOMPRESSED_BYTES,
) -> bytes:
    if len(blob) > MAX_COLD_ARCHIVE_COMPRESSED_BYTES:
        raise ValueError("Compressed cold archive payload exceeds size cap")
    if codec == "zstd":
        zstd_bin = shutil.which("zstd")
        if not zstd_bin:
            raise RuntimeError("zstd binary unavailable for cold archive decompression")
        return _decompress_zstd_bounded(zstd_bin, blob, max_output_bytes)
    decompressor = zlib.decompressobj()
    out = decompressor.decompress(blob, max_output_bytes + 1)
    if len(out) > max_output_bytes or decompressor.unconsumed_tail:
        raise ValueError(
            f"Cold archive zlib decompressed output exceeds {max_output_bytes} byte safety limit"
        )
    tail = decompressor.flush()
    if len(out) + len(tail) > max_output_bytes:
        raise ValueError(
            f"Cold archive zlib decompressed output exceeds {max_output_bytes} byte safety limit"
        )
    return out + tail


def _fsync_directory(directory: Path) -> None:
    if not hasattr(os, "O_DIRECTORY"):
        return
    flags = os.O_RDONLY | os.O_DIRECTORY | getattr(os, "O_NOFOLLOW", 0)
    try:
        dir_fd = os.open(directory, flags)
    except OSError as exc:
        if exc.errno in {errno.EINVAL, errno.EACCES, errno.EPERM}:
            return
        raise
    try:
        os.fsync(dir_fd)
    except OSError as exc:
        if exc.errno not in {errno.EINVAL, errno.EBADF, errno.EROFS}:
            raise
    finally:
        os.close(dir_fd)


def _atomic_write_bytes(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=str(path.parent))
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_name, path)
        _fsync_directory(path.parent)
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def _is_observer_or_readonly() -> bool:
    for key in ("ANISGUARD_OBSERVER_MODE", "ANISGUARD_CONNECTED_SCOPE_READ_ONLY"):
        if os.environ.get(key, "").strip().lower() in {"1", "true", "yes", "on"}:
            return True
    return False


@contextlib.contextmanager
def _cold_archive_lock(mem_dir: Path) -> Iterator[None]:
    """Serialize cold-archive mutations across processes on POSIX and Windows."""
    mem_dir.mkdir(parents=True, exist_ok=True)
    lock_path = mem_dir / ".cold_archive.lock"
    flags = os.O_RDWR | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0)
    fd = os.open(lock_path, flags, 0o600)
    locked = False
    try:
        if fcntl is not None:
            fcntl.flock(fd, fcntl.LOCK_EX)
            locked = True
        elif msvcrt is not None:
            msvcrt.locking(fd, msvcrt.LK_LOCK, 1)
            locked = True
        yield
    finally:
        if locked:
            try:
                if fcntl is not None:
                    fcntl.flock(fd, fcntl.LOCK_UN)
                elif msvcrt is not None:
                    os.lseek(fd, 0, os.SEEK_SET)
                    msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
            except OSError as exc:
                sys.stderr.write(f"[cold_archive] lock release warning: {exc}\n")
        os.close(fd)


def _is_safe_archive_filename(name: Any) -> bool:
    return (
        isinstance(name, str)
        and bool(name)
        and name not in {".", ".."}
        and "/" not in name
        and "\\" not in name
        and Path(name).name == name
    )


def _parse_existing_index_file(
    mem_dir: Path,
) -> tuple[str, dict[str, Any] | None, dict[str, Any]]:
    idx_path = mem_dir / COLD_INDEX_NAME
    zst_path = mem_dir / COLD_ARCHIVE_ZST
    zlib_path = mem_dir / COLD_ARCHIVE_ZLIB
    idx_exists = idx_path.exists() or idx_path.is_symlink()
    blob_exists = (
        zst_path.exists()
        or zst_path.is_symlink()
        or zlib_path.exists()
        or zlib_path.is_symlink()
    )
    if not idx_exists:
        if blob_exists:
            return (
                "index_missing",
                None,
                {"reason": "Cold archive data exists without cold_archive_index.json"},
            )
        return "absent", None, {}
    if idx_path.is_symlink() or not idx_path.is_file():
        return (
            "unreadable_index",
            None,
            {"reason": f"Cold archive index is not a regular file: {idx_path.name}"},
        )
    try:
        idx_bytes = idx_path.read_bytes()
        idx = json.loads(idx_bytes.decode("utf-8"))
    except (OSError, UnicodeDecodeError, ValueError) as exc:
        return "corrupt_index", None, {"reason": f"Unreadable cold index: {exc}"}
    if not isinstance(idx, dict):
        return (
            "corrupt_index",
            None,
            {"reason": "Cold archive index is not a JSON object"},
        )
    return _validate_index_target(mem_dir, idx_path, idx_bytes, idx)


def _validate_index_target(
    mem_dir: Path, idx_path: Path, idx_bytes: bytes, idx: dict[str, Any]
) -> tuple[str, dict[str, Any] | None, dict[str, Any]]:
    archive_file = idx.get("archive_file")
    if not _is_safe_archive_filename(archive_file):
        return "corrupt_index", None, {"reason": "Invalid archive_file in cold index"}
    codec = idx.get("codec")
    if codec not in {"zstd", "zlib"}:
        return "corrupt_index", None, {"reason": f"Unsupported cold codec: {codec!r}"}
    archive_path = mem_dir / archive_file
    if archive_path.is_symlink() or not archive_path.is_file():
        return (
            "missing_archive",
            None,
            {
                "reason": f"Referenced cold archive missing or non-regular: {archive_file}"
            },
        )
    return (
        "ok",
        idx,
        {
            "idx_path": idx_path,
            "idx_bytes": idx_bytes,
            "idx_sha256": _sha256_bytes(idx_bytes),
            "archive_path": archive_path,
            "archive_file": archive_file,
            "codec": codec,
        },
    )


def _decode_jsonl_records(raw: bytes) -> tuple[str, list[dict[str, Any]], str]:
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        return "corrupt_archive", [], f"Cold archive is not valid UTF-8: {exc}"
    records: list[dict[str, Any]] = []
    for line_no, line in enumerate(text.splitlines(), start=1):
        if not line.strip():
            continue
        try:
            rec = json.loads(line)
        except ValueError as exc:
            return (
                "corrupt_archive",
                [],
                f"Corrupt cold archive JSONL at line {line_no}: {exc}",
            )
        if (
            not isinstance(rec, dict)
            or not isinstance(rec.get("sha256"), str)
            or not rec["sha256"]
            or not isinstance(rec.get("body"), str)
        ):
            return (
                "corrupt_archive",
                [],
                f"Malformed cold archive record at line {line_no}",
            )
        if _sha256_bytes(rec["body"].encode("utf-8")) != rec["sha256"]:
            return (
                "corrupt_archive",
                [],
                f"Cold archive record checksum mismatch at line {line_no}",
            )
        records.append(rec)
    return "ok", records, ""


def _check_index_record_consistency(
    idx: dict[str, Any], records: list[dict[str, Any]]
) -> str | None:
    declared_count = idx.get("record_count")
    if isinstance(declared_count, int) and declared_count != len(records):
        return f"Cold index record_count ({declared_count}) != archive lines ({len(records)})"
    idx_records = idx.get("records")
    if isinstance(idx_records, list):
        if len(idx_records) != len(records):
            return f"Cold index entries ({len(idx_records)}) != archive lines ({len(records)})"
        idx_shas = {
            entry.get("sha256") for entry in idx_records if isinstance(entry, dict)
        }
        rec_shas = {rec["sha256"] for rec in records}
        if idx_shas != rec_shas:
            return "Cold index record SHA-256 set disagrees with compressed archive"
    return None


def _inspect_existing_cold_store(
    mem_dir: Path,
) -> tuple[str, list[dict[str, Any]], dict[str, Any]]:
    """Inspect existing cold store strictly: absent | valid | <failure_code>."""
    idx_state, idx, meta = _parse_existing_index_file(mem_dir)
    if idx_state != "ok" or idx is None:
        return idx_state, [], meta
    try:
        archive_bytes = meta["archive_path"].read_bytes()
    except OSError as exc:
        return "unreadable_archive", [], {"reason": f"Cannot read cold archive: {exc}"}
    actual_sha = _sha256_bytes(archive_bytes)
    expected_sha = idx.get("archive_sha256")
    if isinstance(expected_sha, str) and expected_sha:
        if expected_sha != actual_sha:
            return (
                "archive_sha_mismatch",
                [],
                {
                    "reason": "Cold archive SHA-256 does not match cold_archive_index.json"
                },
            )
    elif int(idx.get("schema_version") or 1) >= 2:
        return (
            "corrupt_index",
            [],
            {"reason": "Schema v2 cold index missing archive_sha256"},
        )
    try:
        raw = _decompress_payload(archive_bytes, meta["codec"])
    except (
        OSError,
        ValueError,
        RuntimeError,
        zlib.error,
        subprocess.SubprocessError,
    ) as exc:
        return (
            "unreadable_archive",
            [],
            {"reason": f"Cold archive decompression failed: {exc}"},
        )
    dec_state, records, dec_reason = _decode_jsonl_records(raw)
    if dec_state != "ok":
        return dec_state, [], {"reason": dec_reason}
    mismatch = _check_index_record_consistency(idx, records)
    if mismatch:
        return "index_archive_mismatch", [], {"reason": mismatch}
    meta["archive_bytes"] = archive_bytes
    meta["archive_sha256"] = actual_sha
    meta["record_count"] = len(records)
    return "valid", records, meta


def _read_archival_source(archival_path: Path) -> tuple[str, bytes, str]:
    if not archival_path.exists() and not archival_path.is_symlink():
        return "no_archival_file", b"", ""
    if archival_path.is_symlink() or not archival_path.is_file():
        return (
            "refused_unreadable_archival",
            b"",
            "archival_memory.md is not a regular file",
        )
    try:
        return "ok", archival_path.read_bytes(), ""
    except OSError as exc:
        return (
            "refused_unreadable_archival",
            b"",
            f"Cannot read archival_memory.md: {exc}",
        )


def _merge_cold_records(
    existing_cold: list[dict[str, Any]], cold_new: list[dict[str, Any]]
) -> tuple[list[dict[str, Any]], set[str]]:
    merged_by_sha: dict[str, dict[str, Any]] = {}
    existing_shas: set[str] = set()
    for rec in existing_cold:
        sha_key = rec.get("sha256")
        if not isinstance(sha_key, str) or not sha_key:
            continue
        existing_shas.add(sha_key)
        body = str(rec.get("body", ""))
        heading = str(rec.get("heading", ""))
        updated_rec = dict(rec)
        if not updated_rec.get("fly1024") and body:
            updated_rec["fly1024"] = flyhash_1024_b64(body, heading)
        if body:
            updated_rec["tokens"] = _compact_rare_tokens(body, limit=128)
        merged_by_sha[sha_key] = updated_rec
    for rec in cold_new:
        merged_by_sha[rec["sha256"]] = rec
    all_cold = sorted(
        merged_by_sha.values(),
        key=lambda r: (r.get("observed_at", ""), r.get("id", "")),
    )
    return all_cold, existing_shas


def _verify_packed_payload(
    compressed: bytes,
    codec: str,
    expected_raw: bytes,
    all_cold: list[dict[str, Any]],
    existing_shas: set[str],
) -> None:
    final_shas = {rec["sha256"] for rec in all_cold}
    if not existing_shas.issubset(final_shas):
        raise RuntimeError("Cold archive merge violated non-loss invariant")
    roundtrip = _decompress_payload(compressed, codec)
    if _sha256_bytes(roundtrip) != _sha256_bytes(expected_raw):
        raise RuntimeError(
            "Compressed cold archive roundtrip SHA-256 verification failed"
        )


def _resolve_state_path(repo: Path, relative: str) -> Path:
    """Resolve an .agents/* state path via storage_layout (honoring ANISGUARD_STATE_ROOT)."""
    try:
        from anisguard.core import storage_layout as _sl
    except ImportError:
        # silent-fallback-allow: standalone cold_archive fixture without anisguard.core package
        parts = Path(relative).parts
        if parts and parts[0] == ".agents":
            return repo.joinpath(*parts)
        raise ValueError(f"Expected .agents state path: {relative}") from None
    return _sl.state_path(repo, relative)


def _resolve_memory_dir(repo: Path) -> Path:
    return _resolve_state_path(repo, ".agents/memory")


def _resolve_recovery_root(repo: Path) -> Path:
    try:
        from anisguard.core import storage_layout as _sl

        if _sl.process_state_root_configured():
            return _sl.state_path(repo, ".agents/recovery")
    except ImportError:
        # silent-fallback-allow: standalone cold_archive fixture without anisguard.core package
        pass
    return repo / ".codex" / "recovery"


def _write_pack_preimages(
    repo: Path,
    archival_raw: bytes,
    existing_meta: dict[str, Any],
) -> tuple[Path, dict[str, Any]]:
    stamp = _utc_now().replace(":", "").replace("-", "")
    receipt_dir = (
        _resolve_recovery_root(repo)
        / f"cold-archive-{stamp}-{os.getpid()}-{_sha256_bytes(archival_raw)[:8]}"
    )
    receipt_dir.mkdir(parents=True, exist_ok=True)
    preimage_path = receipt_dir / "archival_memory.md.preimage"
    _atomic_write_bytes(preimage_path, archival_raw)
    preimage_info: dict[str, Any] = {
        "preimage_path": str(preimage_path),
        "preimage_sha256": _sha256_bytes(archival_raw),
        "cold_index_preimage_path": "",
        "cold_index_preimage_sha256": "",
        "cold_archive_preimage_path": "",
        "cold_archive_preimage_sha256": "",
        "previous_archive_file": "",
    }
    artifacts: list[dict[str, str]] = [
        {
            "role": "archival_memory",
            "live_relpath": ".agents/memory/archival_memory.md",
            "preimage_file": preimage_path.name,
            "sha256": preimage_info["preimage_sha256"],
        }
    ]
    if "idx_bytes" in existing_meta:
        idx_pre = receipt_dir / f"{COLD_INDEX_NAME}.preimage"
        _atomic_write_bytes(idx_pre, existing_meta["idx_bytes"])
        preimage_info["cold_index_preimage_path"] = str(idx_pre)
        preimage_info["cold_index_preimage_sha256"] = existing_meta["idx_sha256"]
        artifacts.append(
            {
                "role": "cold_index",
                "live_relpath": f".agents/memory/{COLD_INDEX_NAME}",
                "preimage_file": idx_pre.name,
                "sha256": existing_meta["idx_sha256"],
            }
        )
    if "archive_bytes" in existing_meta:
        prev_name = str(existing_meta["archive_file"])
        arc_pre = receipt_dir / f"{prev_name}.preimage"
        _atomic_write_bytes(arc_pre, existing_meta["archive_bytes"])
        preimage_info["cold_archive_preimage_path"] = str(arc_pre)
        preimage_info["cold_archive_preimage_sha256"] = existing_meta["archive_sha256"]
        preimage_info["previous_archive_file"] = prev_name
        artifacts.append(
            {
                "role": "cold_archive",
                "live_relpath": f".agents/memory/{prev_name}",
                "preimage_file": arc_pre.name,
                "sha256": existing_meta["archive_sha256"],
            }
        )
    manifest_path = receipt_dir / "PREIMAGE_MANIFEST.json"
    manifest = {
        "schema_version": 1,
        "timestamp_utc": _utc_now(),
        "repo_scope": str(repo),
        "had_existing_cold_store": bool(existing_meta),
        "artifacts": artifacts,
    }
    _atomic_write_bytes(
        manifest_path, (json.dumps(manifest, indent=2) + "\n").encode("utf-8")
    )
    preimage_info["preimage_manifest_path"] = str(manifest_path)
    return receipt_dir, preimage_info


def _build_pack_bundle(
    repo: Path,
    preamble: str,
    hot_records: list[dict[str, Any]],
    all_cold: list[dict[str, Any]],
) -> tuple[bytes, str, str, bytes, dict[str, Any], bytes, bytes]:
    jsonl_raw = (
        "\n".join(
            json.dumps(rec, ensure_ascii=False, sort_keys=True) for rec in all_cold
        )
        + "\n"
    ).encode("utf-8")
    compressed, codec = _compress_payload(jsonl_raw)
    archive_filename = COLD_ARCHIVE_ZST if codec == "zstd" else COLD_ARCHIVE_ZLIB
    new_hot_text = preamble
    if not new_hot_text.endswith("\n") and new_hot_text:
        new_hot_text += "\n"
    new_hot_text += "".join(rec["body"] for rec in hot_records)
    new_hot_bytes = new_hot_text.encode("utf-8")
    sem_table = _load_optional_semantic_table()
    sem_sha16 = sem_table.model_sha256[:16] if sem_table is not None else ""
    index_records: list[dict[str, Any]] = []
    for rec in all_cold:
        entry: dict[str, Any] = {
            "id": rec["id"],
            "heading": rec["heading"][:160],
            "status": rec["status"],
            "observed_at": rec["observed_at"],
            "valid_from": rec["valid_from"],
            "valid_until": rec["valid_until"],
            "superseded_by": rec["superseded_by"],
            "sha256": rec["sha256"],
            "utf8_bytes": rec["utf8_bytes"],
            "tokens": rec.get("tokens", [])[:128],
            "fly1024": rec.get("fly1024", ""),
        }
        if sem_table is not None:
            sem_source = str(rec.get("body") or "") or (
                f"{entry['heading']} " + " ".join(str(t) for t in entry["tokens"])
            )
            qsem = sem_table.encode_text_quantized_i8(
                sem_source, max_chars=2400, max_tokens=256
            )
            if qsem is not None:
                entry["sem_scale"] = qsem[0]
                entry["sem256_i8"] = qsem[1]
        index_records.append(entry)
    index_payload: dict[str, Any] = {
        "schema_version": 2,
        "flyhash_bits": FLY_DIMS,
        "flyhash_active_bits": FLY_ACTIVE_BITS,
        "updated_at": _utc_now(),
        "repo_scope": str(repo),
        "codec": codec,
        "archive_file": archive_filename,
        "archive_sha256": _sha256_bytes(compressed),
        "uncompressed_bytes": len(jsonl_raw),
        "compressed_bytes": len(compressed),
        "compression_ratio": round(len(jsonl_raw) / max(1, len(compressed)), 2),
        "record_count": len(all_cold),
        **({"sem_model_sha16": sem_sha16} if sem_sha16 else {}),
        "records": index_records,
    }
    index_bytes = (
        json.dumps(index_payload, separators=(",", ":"), ensure_ascii=False) + "\n"
    ).encode("utf-8")
    return (
        jsonl_raw,
        codec,
        archive_filename,
        compressed,
        index_payload,
        index_bytes,
        new_hot_bytes,
    )


def _pack_archival_locked(
    repo: Path,
    *,
    keep_recent_hot: int,
    dry_run: bool,
    reindex_existing: bool,
) -> dict[str, Any]:
    mem_dir = _resolve_memory_dir(repo)
    archival_path = mem_dir / "archival_memory.md"
    src_state, archival_raw, src_reason = _read_archival_source(archival_path)
    if src_state != "ok":
        out: dict[str, Any] = {"status": src_state, "repo_scope": str(repo)}
        if src_reason:
            out["reason"] = src_reason
        return out

    original_text = archival_raw.decode("utf-8", errors="replace")
    original_bytes = len(archival_raw)
    preamble, records = _parse_markdown_records(original_text)
    keep_n = max(1, int(keep_recent_hot))
    # Avoid decompressing & SHA-256-verifying the cold store on every startup turn
    # when archival_memory.md already has <= keep_n records and no reindex was requested.
    if len(records) <= keep_n and not reindex_existing:
        return {
            "status": "already_compact",
            "repo_scope": str(repo),
            "hot_records": len(records),
            "packed_records": 0,
            "original_bytes": original_bytes,
        }

    load_state, existing_cold, existing_meta = _inspect_existing_cold_store(mem_dir)
    if load_state not in {"absent", "valid"}:
        reason = str(existing_meta.get("reason") or load_state)
        sys.stderr.write(
            f"[cold_archive] refusing repack ({load_state}) in {mem_dir}: {reason}\n"
        )
        return {
            "status": "refused_corrupt_cold_store",
            "error_code": load_state,
            "reason": reason,
            "repo_scope": str(repo),
            "packed": False,
        }

    if len(records) <= keep_n and not existing_cold:
        return {
            "status": "already_compact",
            "repo_scope": str(repo),
            "hot_records": len(records),
            "packed_records": 0,
            "original_bytes": original_bytes,
        }

    indexed = list(enumerate(records))
    newest_indices = {
        idx
        for idx, _ in sorted(
            indexed,
            key=lambda pair: (pair[1]["observed_at"], pair[0]),
            reverse=True,
        )[:keep_n]
    }
    hot_records = [rec for idx, rec in indexed if idx in newest_indices]
    cold_new = [rec for idx, rec in indexed if idx not in newest_indices]
    all_cold, existing_shas = _merge_cold_records(existing_cold, cold_new)
    (
        jsonl_raw,
        codec,
        archive_filename,
        compressed,
        index_payload,
        index_bytes,
        new_hot_bytes,
    ) = _build_pack_bundle(repo, preamble, hot_records, all_cold)

    if dry_run:
        return {
            "status": "preview",
            "repo_scope": str(repo),
            "hot_records_after": len(hot_records),
            "cold_records_total": len(all_cold),
            "archival_bytes_before": original_bytes,
            "archival_bytes_after": len(new_hot_bytes),
            "cold_uncompressed_bytes": len(jsonl_raw),
            "cold_compressed_bytes": len(compressed),
            "compression_ratio": index_payload["compression_ratio"],
            "codec": codec,
        }

    _verify_packed_payload(compressed, codec, jsonl_raw, all_cold, existing_shas)
    receipt_dir, preimage_info = _write_pack_preimages(
        repo, archival_raw, existing_meta
    )
    _atomic_write_bytes(mem_dir / archive_filename, compressed)
    _atomic_write_bytes(mem_dir / COLD_INDEX_NAME, index_bytes)
    verify_state, verified_records, verified_meta = _inspect_existing_cold_store(
        mem_dir
    )
    if (
        verify_state != "valid"
        or len(verified_records) != len(all_cold)
        or verified_meta.get("archive_sha256") != index_payload["archive_sha256"]
    ):
        raise RuntimeError(
            f"Post-write cold store verification failed ({verify_state}); "
            "archival_memory.md left untouched"
        )
    _atomic_write_bytes(archival_path, new_hot_bytes)
    prev_archive = preimage_info.get("previous_archive_file")
    if prev_archive and prev_archive != archive_filename:
        stale_blob = mem_dir / prev_archive
        if stale_blob.is_file() and not stale_blob.is_symlink():
            stale_blob.unlink()

    receipt = {
        "schema_version": 3,
        "timestamp_utc": _utc_now(),
        "operation": "pack_archival_to_cold_store",
        **preimage_info,
        "postimage_sha256": _sha256_bytes(new_hot_bytes),
        "archive_path": str(mem_dir / archive_filename),
        "archive_sha256": index_payload["archive_sha256"],
        "index_sha256": _sha256_bytes(index_bytes),
        "index_bytes": len(index_bytes),
        "hot_records_after": len(hot_records),
        "cold_records_total": len(all_cold),
        "archival_bytes_before": original_bytes,
        "archival_bytes_after": len(new_hot_bytes),
        "cold_compressed_bytes": len(compressed),
        "compression_ratio": index_payload["compression_ratio"],
        "codec": codec,
    }
    _atomic_write_bytes(
        receipt_dir / "RECEIPT.json",
        (json.dumps(receipt, indent=2) + "\n").encode("utf-8"),
    )
    return {"status": "packed", **receipt}


def pack_archival_to_cold_store(
    repo_root: str | Path,
    *,
    keep_recent_hot: int = 30,
    dry_run: bool = False,
    reindex_existing: bool = False,
) -> dict[str, Any]:
    """Move aged archival_memory.md entries beyond `keep_recent_hot` into Zstd cold archive."""
    repo = Path(repo_root).resolve()
    if not dry_run and _is_observer_or_readonly():
        return {
            "status": "refused_observer_mode",
            "repo_scope": str(repo),
            "packed": False,
        }
    if dry_run:
        return _pack_archival_locked(
            repo,
            keep_recent_hot=keep_recent_hot,
            dry_run=True,
            reindex_existing=reindex_existing,
        )
    mem_dir = _resolve_memory_dir(repo)
    if (
        not (mem_dir / "archival_memory.md").exists()
        and not (mem_dir / "archival_memory.md").is_symlink()
    ):
        return {"status": "no_archival_file", "repo_scope": str(repo)}
    with _cold_archive_lock(mem_dir):
        return _pack_archival_locked(
            repo,
            keep_recent_hot=keep_recent_hot,
            dry_run=False,
            reindex_existing=reindex_existing,
        )


def _load_verified_preimages(
    repo: Path, rdir: Path, artifacts: list[Any]
) -> tuple[str | None, list[tuple[Path, bytes]], dict[str, Any]]:
    verified: list[tuple[Path, bytes]] = []
    for item in artifacts:
        if not isinstance(item, dict):
            return "invalid_manifest", [], {"repo_scope": str(repo)}
        live_rel = str(item.get("live_relpath") or "")
        pre_name = str(item.get("preimage_file") or "")
        expected_sha = str(item.get("sha256") or "")
        if not live_rel.startswith(".agents/memory/") or not _is_safe_archive_filename(
            pre_name
        ):
            return "invalid_manifest", [], {"repo_scope": str(repo)}
        pre_path = rdir / pre_name
        if not pre_path.is_file() or pre_path.is_symlink():
            return "missing_preimage", [], {"preimage_file": pre_name}
        data = pre_path.read_bytes()
        if _sha256_bytes(data) != expected_sha:
            return "preimage_sha_mismatch", [], {"preimage_file": pre_name}
        verified.append((_resolve_state_path(repo, live_rel), data))
    return None, verified, {}


def _cleanup_new_cold_files(mem_dir: Path, restored_names: set[str]) -> None:
    for fname in (COLD_INDEX_NAME, COLD_ARCHIVE_ZST, COLD_ARCHIVE_ZLIB):
        if fname in restored_names:
            continue
        candidate = mem_dir / fname
        if candidate.is_file() and not candidate.is_symlink():
            candidate.unlink()


def restore_cold_archive_from_receipt(
    repo_root: str | Path, receipt_dir: str | Path
) -> dict[str, Any]:
    """Restore archival_memory.md and cold-store artifacts from a verified preimage manifest."""
    repo = Path(repo_root).resolve()
    if _is_observer_or_readonly():
        return {"status": "refused_observer_mode", "repo_scope": str(repo)}
    rdir = Path(receipt_dir).resolve()
    manifest_path = rdir / "PREIMAGE_MANIFEST.json"
    if not manifest_path.is_file() or manifest_path.is_symlink():
        return {"status": "missing_manifest", "repo_scope": str(repo)}
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    artifacts = manifest.get("artifacts")
    if not isinstance(artifacts, list) or not artifacts:
        return {"status": "invalid_manifest", "repo_scope": str(repo)}
    err, verified, detail = _load_verified_preimages(repo, rdir, artifacts)
    if err is not None:
        return {"status": err, **detail}
    mem_dir = _resolve_memory_dir(repo)
    with _cold_archive_lock(mem_dir):
        for target, data in verified:
            _atomic_write_bytes(target, data)
        if not manifest.get("had_existing_cold_store"):
            _cleanup_new_cold_files(mem_dir, {target.name for target, _ in verified})
    return {
        "status": "restored",
        "repo_scope": str(repo),
        "restored_files": [
            str(target.relative_to(repo))
            if target.is_relative_to(repo)
            else f".agents/memory/{target.name}"
            for target, _ in verified
        ],
    }


def auto_pack_archival_if_needed(
    repo_root: str | Path,
    *,
    max_hot_bytes: int = AUTO_PACK_MAX_HOT_BYTES,
    keep_recent_hot: int = AUTO_PACK_KEEP_RECENT_HOT,
) -> dict[str, Any]:
    """Fast stat-only check; packs aged archival_memory.md into Zstd iceberg when oversized."""
    if _is_observer_or_readonly():
        return {"status": "refused_observer_mode", "packed": False}
    repo = Path(repo_root).resolve()
    archival_path = _resolve_memory_dir(repo) / "archival_memory.md"
    try:
        size = archival_path.stat().st_size
    except OSError:
        return {"status": "no_archival_file", "packed": False}
    if size <= max(4096, int(max_hot_bytes)):
        return {"status": "within_budget", "packed": False, "archival_bytes": size}
    result = pack_archival_to_cold_store(repo, keep_recent_hot=keep_recent_hot)
    return {"packed": result.get("status") == "packed", **result}


_INACTIVE_COLD_STATUSES = frozenset(
    {"superseded", "expired", "retired", "inactive", "quarantined"}
)
_PROCEDURAL_COLD_HEADING_RE = re.compile(
    r"(?:\[\s*csm\s+compaction\s*\]|automated\s+experience\s+packet|"
    r"latest\s+owner\s+request:\s*save\s+only|"
    r"required\s+codex[- ]antigravity\s+liaison|"
    r"lifecycle\s+archive\s+record-|"
    r"^\s*(?:#{1,6}\s+)?\d{1,2}\.\s+)",
    re.I,
)
_PROCEDURAL_COLD_BODY_RE = re.compile(
    r"(?:latest\s+owner\s+request:\s*save\s+only|"
    r"do\s+not\s+treat\s+this\s+save\s+as\s+permission|"
    r"solely\s+to\s+save\s+substantial\s+context|"
    r"owner\s+requested\s+save\s+only|"
    r"no\s+implementation,\s*installation,\s*configuration\s+change|"
    r"do\s+not\s+resume\s+execution|"
    r"codex\s+handles\s+(?:the\s+)?backend|"
    r"antigravity\s+(?:and\s+its\s+bots\s+)?handle(?:s)?\s+(?:disjoint\s+)?frontend|"
    r"-\s*\*\*tool\s+call\s*\[\d{2}:\d{2}:\d{2}\]\*\*)",
    re.I,
)


def is_hook_safe_cold_record(
    entry: dict[str, Any],
    body: str = "",
    *,
    exclude_superseded: bool = True,
    exclude_procedural: bool = True,
    now_iso: str | None = None,
) -> bool:
    """Return True when a cold-archive record is safe factual history for hook recall."""
    today = now_iso or _utc_now()[:10]
    if exclude_superseded:
        status = str(entry.get("status") or "").strip().lower()
        if status in _INACTIVE_COLD_STATUSES:
            return False
        if str(entry.get("superseded_by") or "").strip():
            return False
        valid_until = str(entry.get("valid_until") or "").strip()
        if valid_until and len(valid_until) >= 10 and valid_until[:10] < today:
            return False
    if exclude_procedural:
        heading = str(entry.get("heading") or "")
        if _PROCEDURAL_COLD_HEADING_RE.search(heading):
            return False
        if body and _PROCEDURAL_COLD_BODY_RE.search(body):
            return False
    return True


_COLD_GENERIC_QUERY_TOKENS = frozenset(
    {
        "critical",
        "high",
        "low",
        "bug",
        "bugs",
        "fix",
        "fixed",
        "file",
        "files",
        "code",
        "hook",
        "hooks",
        "issue",
        "issues",
        "check",
        "test",
        "tests",
        "task",
        "update",
        "updated",
        "decision",
        "implemented",
        "verified",
        "confidence",
        "evidence",
        "working",
        "system",
        "current",
        "earlier",
        "before",
        "after",
        "save",
        "only",
        "handle",
        "happened",
        "state",
        "clean",
        "build",
    }
)


def _load_cold_min_sim(repo_root: str | Path) -> float:
    try:
        import unified_learning as _ul

        factors = _ul.load_memory_factors(repo_root)
        val = float(factors.get("cold_archive_min_sim", 0.25))
        if math.isfinite(val):
            return max(0.08, min(0.40, val))
    except (ImportError, OSError, ValueError, TypeError) as exc:
        sys.stderr.write(f"[cold_archive] memory factor load fallback: {exc}\n")
    return 0.25


_SEM_ENTRY_CACHE: dict[tuple[str, str], Any] = {}
_SEM_ENTRY_CACHE_MAX = 4096


def _load_optional_semantic_table() -> Any | None:
    try:
        from anisguard.core import static_embeddings_py as _sem

        return _sem.load_static_embedding_table()
    except ImportError:
        # silent-fallback-allow: optional static embedding reader in minimal bundles
        return None


def _load_optional_semantic_context(
    query: str,
) -> tuple[Any | None, list[float] | None]:
    table = _load_optional_semantic_table()
    if table is None:
        return None, None
    return table, table.encode_text(query, max_chars=400, max_tokens=64)


def _put_sem_cache(cache_key: tuple[str, str] | None, item: Any) -> None:
    if cache_key is None:
        return
    if len(_SEM_ENTRY_CACHE) >= _SEM_ENTRY_CACHE_MAX:
        _SEM_ENTRY_CACHE.clear()
    _SEM_ENTRY_CACHE[cache_key] = item


def _try_precomputed_sem_i8(
    sem_mod: Any,
    sem_table: Any,
    q_sem_vec: list[float],
    entry: dict[str, Any],
    *,
    model_sha16: str,
    idx_sem_sha16: str,
    cache_key: tuple[str, str] | None,
) -> float | None:
    sem_b64 = entry.get("sem256_i8")
    sem_scale = entry.get("sem_scale")
    if (
        not isinstance(sem_b64, str)
        or not sem_b64
        or not isinstance(sem_scale, (int, float))
        or sem_scale <= 0.0
        or (idx_sem_sha16 and idx_sem_sha16 != model_sha16)
    ):
        return None
    q_i8 = sem_mod.decode_quantized_i8(sem_b64, sem_table.dim)
    if q_i8 is None:
        return None
    e_tuple = tuple(q_i8)
    _put_sem_cache(cache_key, ("i8", (float(sem_scale), e_tuple)))
    return max(0.0, sem_mod.cosine_i8(q_sem_vec, q_i8, float(sem_scale)))


def _entry_semantic_sim(
    sem_table: Any | None,
    q_sem_vec: list[float] | None,
    entry: dict[str, Any],
    *,
    idx_sem_sha16: str = "",
    sem_mod: Any | None = None,
    q_sem_i8: tuple[tuple[int, ...], float] | None = None,
) -> float:
    if sem_table is None or not q_sem_vec:
        return 0.0
    if sem_mod is None:
        from anisguard.core import static_embeddings_py as sem_mod

    model_sha16 = sem_table.model_sha256[:16]
    entry_key = str(entry.get("sha256") or "") or str(entry.get("id") or "")
    cache_key = (model_sha16, entry_key) if entry_key else None
    cached = _SEM_ENTRY_CACHE.get(cache_key) if cache_key is not None else None
    if cached is not None:
        kind, payload = cached
        if kind == "i8":
            if q_sem_i8 is not None:
                score = sem_mod.cosine_i8_int_tuple(
                    q_sem_i8[0], q_sem_i8[1], payload[1], payload[0]
                )
            else:
                score = sem_mod.cosine_i8(q_sem_vec, payload[1], payload[0])
        else:
            score = sem_mod.cosine_similarity(q_sem_vec, payload)
        return max(0.0, score)

    pre = _try_precomputed_sem_i8(
        sem_mod,
        sem_table,
        q_sem_vec,
        entry,
        model_sha16=model_sha16,
        idx_sem_sha16=idx_sem_sha16,
        cache_key=cache_key,
    )
    if pre is not None:
        return pre

    heading = str(entry.get("heading", ""))
    toks = " ".join(str(t) for t in entry.get("tokens", [])[:128])
    evec = sem_table.encode_text(f"{heading} {toks}", max_chars=1200, max_tokens=160)
    if not evec:
        return 0.0
    _put_sem_cache(cache_key, ("f32", evec))
    return max(0.0, sem_mod.cosine_similarity(q_sem_vec, evec))


_COLD_INDEX_CACHE: dict[
    str, tuple[tuple[int, int, int, int, int], dict[str, Any], list[dict[str, Any]]]
] = {}
_COLD_INDEX_CACHE_MAX = 8


def _prepare_cold_entry_cache(entry: dict[str, Any]) -> dict[str, Any]:
    entry_tokens = frozenset(entry.get("tokens", []))
    heading_tokens = frozenset(
        tok
        for tok in TOKEN_RE.findall(str(entry.get("heading", "")).lower())
        if len(tok) >= 3 and tok not in _STOPWORDS and not tok.isdigit()
    )
    fly_b64 = entry.get("fly1024")
    raw_fly: bytes | None = None
    fly_malformed = False
    if isinstance(fly_b64, str) and fly_b64 and fly_b64 != "-":
        raw_fly = decode_flyhash_1024_b64(fly_b64)
        fly_malformed = raw_fly is None
    return {
        "entry": entry,
        "entry_tokens": entry_tokens,
        "heading_tokens": heading_tokens,
        "all_tokens": entry_tokens | heading_tokens,
        "raw_fly": raw_fly,
        "fly_malformed": fly_malformed,
    }


def _compute_cold_token_idfs(
    rows: list[dict[str, Any]], q_tokens: set[str]
) -> dict[str, float]:
    total_docs = max(2, len(rows))
    df_counts = {tok: 0 for tok in q_tokens}
    for prep in rows:
        all_toks = prep["all_tokens"]
        for tok in q_tokens:
            if tok in all_toks:
                df_counts[tok] += 1
    return {
        tok: max(0.35, math.log1p((total_docs - df + 0.5) / (df + 0.5)))
        for tok, df in df_counts.items()
    }


def _score_cold_entry(
    entry: dict[str, Any],
    q_tokens: set[str],
    q_domain: set[str],
    q_fly: bytes | None,
    *,
    eff_min_score: float,
    eff_min_domain: int,
    cold_min_sim: float = 0.25,
    sem_sim: float = 0.0,
    prepared: dict[str, Any] | None = None,
    token_idfs: dict[str, float] | None = None,
) -> float | None:
    if prepared is not None:
        entry_tokens = prepared["entry_tokens"]
        heading_tokens = prepared["heading_tokens"]
        all_tokens = prepared["all_tokens"]
        raw_fly = prepared["raw_fly"]
        fly_malformed = prepared["fly_malformed"]
    else:
        prep = _prepare_cold_entry_cache(entry)
        entry_tokens = prep["entry_tokens"]
        heading_tokens = prep["heading_tokens"]
        all_tokens = prep["all_tokens"]
        raw_fly = prep["raw_fly"]
        fly_malformed = prep["fly_malformed"]
    if token_idfs:
        overlap = sum(token_idfs.get(t, 1.0) for t in (q_tokens & entry_tokens)) + (
            1.5 * sum(token_idfs.get(t, 1.0) for t in (q_tokens & heading_tokens))
        )
    else:
        overlap = len(q_tokens & entry_tokens) + 1.5 * len(q_tokens & heading_tokens)
    domain_hits = q_domain & all_tokens
    fly_sim = 0.0
    if q_fly:
        if raw_fly:
            fly_sim = flyhash_1024_similarity(q_fly, raw_fly)
        elif fly_malformed:
            sys.stderr.write("[cold_archive] malformed flyhash_b64 entry skipped\n")
            fly_sim = 0.0
    sem_norm = max(0.0, min(1.0, (sem_sim - 0.28) / 0.34)) if sem_sim > 0.28 else 0.0
    if overlap > 0:
        score = overlap + 2.5 * fly_sim + 1.8 * sem_norm
    elif fly_sim >= cold_min_sim or sem_sim >= 0.38:
        score = max(2.0 * fly_sim, 2.2 * sem_norm)
    else:
        return None
    domain_bypass_sim = min(0.45, cold_min_sim + 0.05)
    if (
        eff_min_domain > 0
        and len(domain_hits) < eff_min_domain
        and fly_sim < domain_bypass_sim
        and sem_sim < 0.44
    ):
        return None
    if eff_min_score > 0.0 and score < eff_min_score:
        return None
    return score


def _load_cold_archive_index_prepared(
    idx_path: Path,
) -> tuple[dict[str, Any] | None, list[dict[str, Any]], str]:
    if not idx_path.is_file():
        _COLD_INDEX_CACHE.pop(str(idx_path), None)
        return None, [], "empty"
    try:
        st = idx_path.stat()
    except OSError:
        return None, [], "corrupt_index"
    skey = (st.st_dev, st.st_ino, st.st_mtime_ns, st.st_ctime_ns, st.st_size)
    cache_key = str(idx_path)
    cached = _COLD_INDEX_CACHE.get(cache_key)
    if cached is not None and cached[0] == skey:
        return cached[1], cached[2], "ok"
    try:
        idx = json.loads(idx_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        _COLD_INDEX_CACHE.pop(cache_key, None)
        return None, [], "corrupt_index"
    if not isinstance(idx, dict):
        _COLD_INDEX_CACHE.pop(cache_key, None)
        return None, [], "corrupt_index"
    prepared = [
        _prepare_cold_entry_cache(entry)
        for entry in idx.get("records", [])
        if isinstance(entry, dict)
    ]
    if len(_COLD_INDEX_CACHE) >= _COLD_INDEX_CACHE_MAX:
        _COLD_INDEX_CACHE.clear()
    _COLD_INDEX_CACHE[cache_key] = (skey, idx, prepared)
    return idx, prepared, "ok"


def _load_cold_archive_index(idx_path: Path) -> tuple[dict[str, Any] | None, str]:
    idx, _, status = _load_cold_archive_index_prepared(idx_path)
    return idx, status


def _score_cold_archive_candidates(
    idx: dict[str, Any],
    q_tokens: set[str],
    q_domain: set[str],
    q_fly: bytes,
    *,
    exclude_superseded: bool,
    exclude_procedural: bool,
    today_iso: str,
    eff_min_score: float,
    eff_min_domain: int,
    cold_min_sim: float = 0.25,
    sem_table: Any | None = None,
    q_sem_vec: list[float] | None = None,
    prepared_entries: list[dict[str, Any]] | None = None,
) -> list[tuple[float, dict[str, Any]]]:
    scored: list[tuple[float, dict[str, Any]]] = []
    idx_sem_sha16 = str(idx.get("sem_model_sha16") or "")
    sem_mod = None
    q_sem_i8 = None
    if sem_table is not None and q_sem_vec:
        from anisguard.core import static_embeddings_py as sem_mod

        q_sem_i8 = sem_mod.quantize_vec_i8_tuple(q_sem_vec)
    rows = (
        prepared_entries
        if prepared_entries is not None
        else [
            _prepare_cold_entry_cache(entry)
            for entry in idx.get("records", [])
            if isinstance(entry, dict)
        ]
    )
    token_idfs = _compute_cold_token_idfs(rows, q_tokens)
    for prep in rows:
        entry = prep["entry"]
        if (exclude_superseded or exclude_procedural) and not is_hook_safe_cold_record(
            entry,
            exclude_superseded=exclude_superseded,
            exclude_procedural=exclude_procedural,
            now_iso=today_iso,
        ):
            continue
        sem_sim = _entry_semantic_sim(
            sem_table,
            q_sem_vec,
            entry,
            idx_sem_sha16=idx_sem_sha16,
            sem_mod=sem_mod,
            q_sem_i8=q_sem_i8,
        )
        score = _score_cold_entry(
            entry,
            q_tokens,
            q_domain,
            q_fly,
            eff_min_score=eff_min_score,
            eff_min_domain=eff_min_domain,
            cold_min_sim=cold_min_sim,
            sem_sim=sem_sim,
            prepared=prep,
            token_idfs=token_idfs,
        )
        if score is not None:
            scored.append((score, entry))
    scored.sort(
        key=lambda pair: (pair[0], pair[1].get("observed_at", "")), reverse=True
    )
    return scored


def _decompress_cold_bodies(
    mem_dir: Path, idx: dict[str, Any], wanted: set[str]
) -> tuple[dict[str, str], bool, str]:
    bodies_by_sha: dict[str, str] = {}
    archive_name = idx.get("archive_file")
    if not isinstance(archive_name, str) or not archive_name:
        return bodies_by_sha, False, "missing_archive_file_field"
    archive_path = mem_dir / archive_name
    try:
        resolved_archive = archive_path.resolve()
        if not resolved_archive.is_relative_to(mem_dir.resolve()):
            return bodies_by_sha, False, "archive_path_outside_memory_dir"
        blob = _read_bounded_regular_file(
            archive_path, MAX_COLD_ARCHIVE_COMPRESSED_BYTES
        )
        raw = _decompress_payload(blob, idx.get("codec", "zstd"))
    except (
        OSError,
        ValueError,
        RuntimeError,
        zlib.error,
        subprocess.SubprocessError,
    ) as exc:
        return bodies_by_sha, False, str(exc)[:200]
    for line in raw.decode("utf-8", errors="replace").splitlines():
        if not line.strip():
            continue
        try:
            rec = json.loads(line)
        except ValueError:
            continue
        if isinstance(rec, dict) and rec.get("sha256") in wanted:
            bodies_by_sha[rec["sha256"]] = rec.get("body", "")
    return bodies_by_sha, True, ""


def _assemble_cold_matches(
    candidate_pool: list[tuple[float, dict[str, Any]]],
    bodies_by_sha: dict[str, str],
    *,
    include_bodies: bool,
    exclude_superseded: bool,
    exclude_procedural: bool,
    today_iso: str,
    req_limit: int,
) -> list[dict[str, Any]]:
    matches: list[dict[str, Any]] = []
    for score, entry in candidate_pool:
        body_text = bodies_by_sha.get(entry["sha256"], "") if include_bodies else ""
        if (
            exclude_procedural
            and body_text
            and not is_hook_safe_cold_record(
                entry,
                body_text,
                exclude_superseded=exclude_superseded,
                exclude_procedural=True,
                now_iso=today_iso,
            )
        ):
            continue
        item = {
            "id": entry["id"],
            "heading": entry["heading"],
            "status": entry["status"],
            "observed_at": entry["observed_at"],
            "valid_from": entry.get("valid_from", ""),
            "valid_until": entry.get("valid_until", ""),
            "superseded_by": entry.get("superseded_by", ""),
            "score": round(score, 2),
        }
        if include_bodies:
            item["body"] = body_text
        matches.append(item)
        if len(matches) >= req_limit:
            break
    return matches


def _compute_cold_confidence(
    prepared_entries: list[dict[str, Any]],
    candidate_pool: list[tuple[float, dict[str, Any]]],
    q_tokens: set[str],
) -> tuple[float, bool]:
    """Compute IDF-weighted query coverage across retrieved cold candidates."""
    if not q_tokens or not candidate_pool:
        return 0.0, True
    total_docs = max(2, len(prepared_entries))
    df_counts = {tok: 0 for tok in q_tokens}
    for prep in prepared_entries:
        toks = prep["all_tokens"]
        for tok in q_tokens:
            if tok in toks:
                df_counts[tok] += 1
    oov_idf = max(1.5, math.log1p(total_docs))
    weights = {
        tok: (
            max(0.25, math.log1p((total_docs - df + 0.5) / (df + 0.5)))
            if df > 0
            else oov_idf
        )
        for tok, df in df_counts.items()
    }
    total_w = sum(weights.values()) or 1.0
    by_sha = {
        str(p["entry"].get("sha256") or ""): p["all_tokens"] for p in prepared_entries
    }
    best_cov = 0.0
    for _, entry in candidate_pool:
        toks = by_sha.get(str(entry.get("sha256") or ""), frozenset())
        cov = sum(w for tok, w in weights.items() if tok in toks) / total_w
        if cov > best_cov:
            best_cov = cov
    low_conf = len(q_tokens) >= 2 and best_cov < 0.36
    return round(best_cov, 4), low_conf


def search_cold_archive(
    repo_root: str | Path,
    query: str,
    *,
    limit: int = 5,
    include_bodies: bool = True,
    exclude_superseded: bool = False,
    exclude_procedural: bool = False,
    min_score: float = 0.0,
    min_domain_overlap: int = 0,
) -> dict[str, Any]:
    """Search the tiny index first; decompress cold archive ONLY if matches exist."""
    mem_dir = _resolve_memory_dir(Path(repo_root).resolve())
    idx, prepared_entries, status = _load_cold_archive_index_prepared(
        mem_dir / COLD_INDEX_NAME
    )
    if idx is None:
        return {"status": status, "matches": [], "decompressed": False}
    q_tokens = {
        tok
        for tok in TOKEN_RE.findall(query.lower())
        if len(tok) >= 3 and tok not in _STOPWORDS and not tok.isdigit()
    }
    if not q_tokens:
        return {"status": "no_query_tokens", "matches": [], "decompressed": False}
    q_domain = {tok for tok in q_tokens if tok not in _COLD_GENERIC_QUERY_TOKENS}
    today_iso = _utc_now()[:10]
    req_limit = max(1, int(limit))
    cold_min_sim = _load_cold_min_sim(repo_root)
    sem_table, q_sem_vec = _load_optional_semantic_context(query)
    scored = _score_cold_archive_candidates(
        idx,
        q_tokens,
        q_domain,
        flyhash_1024_bytes(query),
        exclude_superseded=exclude_superseded,
        exclude_procedural=exclude_procedural,
        today_iso=today_iso,
        eff_min_score=max(0.0, float(min_score)),
        eff_min_domain=max(0, int(min_domain_overlap)),
        cold_min_sim=cold_min_sim,
        sem_table=sem_table,
        q_sem_vec=q_sem_vec,
        prepared_entries=prepared_entries,
    )
    pool_size = (
        max(req_limit * 4, req_limit + 6)
        if exclude_procedural and include_bodies
        else req_limit
    )
    candidate_pool = scored[:pool_size]
    if not candidate_pool:
        return {
            "status": "no_matches",
            "matches": [],
            "decompressed": False,
            "cold_record_count": idx.get("record_count", 0),
        }
    bodies_by_sha, decompressed, decompress_error = (
        _decompress_cold_bodies(
            mem_dir,
            idx,
            {entry["sha256"] for _, entry in candidate_pool if entry.get("sha256")},
        )
        if include_bodies
        else ({}, False, "")
    )
    matches = _assemble_cold_matches(
        candidate_pool,
        bodies_by_sha,
        include_bodies=include_bodies,
        exclude_superseded=exclude_superseded,
        exclude_procedural=exclude_procedural,
        today_iso=today_iso,
        req_limit=req_limit,
    )
    max_idf_qcov, cold_low_conf = _compute_cold_confidence(
        prepared_entries, candidate_pool, q_tokens
    )
    degraded = bool(include_bodies and not decompressed)
    out: dict[str, Any] = {
        "status": "degraded" if degraded else ("ok" if matches else "no_matches"),
        "decompressed": decompressed,
        "codec": idx.get("codec"),
        "cold_record_count": idx.get("record_count", 0),
        "compression_ratio": idx.get("compression_ratio"),
        "max_idf_qcov": max_idf_qcov,
        "low_confidence": cold_low_conf,
        "matches": matches,
    }
    if degraded:
        out["degraded_reason"] = decompress_error or "decompression_failed"
    return out


def _corrupt_status(error_code: str, reason: str = "") -> dict[str, Any]:
    return {
        "present": True,
        "corrupt": True,
        "error_code": error_code,
        "reason": reason,
        "record_count": 0,
        "compressed_bytes": 0,
        "uncompressed_bytes": 0,
    }


def cold_archive_status(repo_root: str | Path) -> dict[str, Any]:
    repo = Path(repo_root).resolve()
    mem_dir = _resolve_memory_dir(repo)
    idx_state, idx, meta = _parse_existing_index_file(mem_dir)
    if idx_state == "absent":
        return {
            "present": False,
            "record_count": 0,
            "compressed_bytes": 0,
            "uncompressed_bytes": 0,
        }
    if idx_state != "ok" or idx is None:
        return _corrupt_status(idx_state, str(meta.get("reason") or ""))
    expected_sha = idx.get("archive_sha256")
    if isinstance(expected_sha, str) and expected_sha:
        try:
            actual_sha = _sha256_bytes(meta["archive_path"].read_bytes())
        except OSError as exc:
            return _corrupt_status("unreadable_archive", str(exc))
        if actual_sha != expected_sha:
            return _corrupt_status(
                "archive_sha_mismatch",
                "Cold archive SHA-256 does not match cold_archive_index.json",
            )
    return {
        "present": True,
        "codec": idx.get("codec"),
        "record_count": idx.get("record_count", 0),
        "uncompressed_bytes": idx.get("uncompressed_bytes", 0),
        "compressed_bytes": idx.get("compressed_bytes", 0),
        "compression_ratio": idx.get("compression_ratio", 1.0),
        "updated_at": idx.get("updated_at"),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="cmd", required=True)
    p_pack = sub.add_parser("pack")
    p_pack.add_argument("--repo", default=str(Path.cwd()))
    p_pack.add_argument("--keep-hot", type=int, default=30)
    p_pack.add_argument("--dry-run", action="store_true")
    p_pack.add_argument("--reindex", action="store_true")
    p_search = sub.add_parser("search")
    p_search.add_argument("--repo", default=str(Path.cwd()))
    p_search.add_argument("--query", required=True)
    p_search.add_argument("--limit", type=int, default=5)
    p_stat = sub.add_parser("status")
    p_stat.add_argument("--repo", default=str(Path.cwd()))
    args = parser.parse_args(argv)
    if args.cmd == "pack":
        print(
            json.dumps(
                pack_archival_to_cold_store(
                    args.repo,
                    keep_recent_hot=args.keep_hot,
                    dry_run=args.dry_run,
                    reindex_existing=args.reindex,
                ),
                indent=2,
            )
        )
    elif args.cmd == "search":
        print(
            json.dumps(
                search_cold_archive(args.repo, args.query, limit=args.limit), indent=2
            )
        )
    else:
        print(json.dumps(cold_archive_status(args.repo), indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
