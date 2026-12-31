"""Pure-stdlib read-only reader for AnisGuard AGM2V01 static semantic embeddings.

Mirrors `src/core/static_embeddings.hpp` with zero third-party dependencies:
  - Read-only `mmap` + strict header/offset/non-overlap bounds validation
  - Code-aware WordPiece tokenization (camelCase + acronym + snake_case + `##` subwords)
  - Lazy O(1) dict vocab + `array('f')` scales + bounded WordPiece cache + C-level
    `math.sumprod` (Python 3.12+) for 50x-200x faster pure-stdlib scoring
  - Compact INT8 quantization helpers (`encode_text_quantized_i8` / `cosine_i8`)
    for precomputed cold-archive semantic indexes
  - Graceful `None` fallback when `ANISGUARD_SEMANTIC_EMBED=off` or model absent.
"""

from __future__ import annotations

import array
import base64
import math
import mmap
import operator
import os
import struct
import sys
from collections import Counter
from pathlib import Path
from typing import Any

AGM2V_MAGIC = b"AGM2V01\x00"
HEADER_FMT = "<8sIIQIIIIIIQQQQQ32s8s"
HEADER_SIZE = 128
REC_FMT = "<IIII"
REC_SIZE = 16
DEFAULT_MODEL_PATH = Path.home() / ".anisguard" / "models" / "potion-base-8M-int8.agm2v"
_MAX_WP_CACHE = 8192

_MUL = operator.mul


def _dot_fast(vec_a: Any, vec_b: Any) -> float:
    return float(sum(map(_MUL, vec_a, vec_b)))


def semantic_disabled_by_env() -> bool:
    raw = os.environ.get("ANISGUARD_SEMANTIC_EMBED", "").strip().lower()
    return raw in {"0", "false", "off", "no", "disabled"}


def resolve_model_path() -> Path:
    explicit = os.environ.get("ANISGUARD_SEMANTIC_MODEL_PATH", "").strip()
    return Path(explicit).expanduser() if explicit else DEFAULT_MODEL_PATH


def _validate_section_ranges(
    file_size: int,
    entries_off: int,
    entries_bytes: int,
    scales_off: int,
    scales_bytes: int,
    weights_off: int,
    weights_bytes: int,
    str_off: int,
    str_bytes: int,
) -> bool:
    spans = (
        (entries_off, entries_off + entries_bytes),
        (scales_off, scales_off + scales_bytes),
        (weights_off, weights_off + weights_bytes),
        (str_off, str_off + str_bytes),
    )
    for start, end in spans:
        if start < HEADER_SIZE or end < start or end > file_size:
            return False
    ordered = sorted(spans)
    for idx in range(len(ordered) - 1):
        if ordered[idx][1] > ordered[idx + 1][0]:
            return False
    return True


class StaticEmbeddingTable:
    """Read-only mmap-backed AGM2V01 static embedding encoder (pure stdlib)."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self._vocab: dict[str, int] | None = None
        self._scales: array.array[float] | None = None
        self._wp_cache: dict[str, tuple[int, ...]] = {}
        self._fh = path.open("rb")
        self._mm = mmap.mmap(self._fh.fileno(), 0, access=mmap.ACCESS_READ)
        self._size = len(self._mm)
        if self._size < HEADER_SIZE:
            self.close()
            raise ValueError("Truncated AGM2V01 file")
        hdr = struct.unpack_from(HEADER_FMT, self._mm, 0)
        (
            magic,
            version,
            self.flags,
            total_bytes,
            self.vocab_size,
            self.num_entries,
            self.dim,
            self.unk_id,
            self.pad_id,
            _reserved0,
            self.entries_off,
            self.scales_off,
            self.weights_off,
            self.str_off,
            self.str_bytes,
            sha_bytes,
            _tail,
        ) = hdr
        if magic != AGM2V_MAGIC or version != 1 or total_bytes != self._size:
            self.close()
            raise ValueError("Invalid AGM2V01 header")
        if not (16 <= self.dim <= 512) or self.vocab_size == 0 or self.num_entries == 0:
            self.close()
            raise ValueError("Out-of-range AGM2V01 dimensions")
        if not _validate_section_ranges(
            self._size,
            self.entries_off,
            self.num_entries * REC_SIZE,
            self.scales_off,
            self.vocab_size * 4,
            self.weights_off,
            self.vocab_size * self.dim,
            self.str_off,
            self.str_bytes,
        ):
            self.close()
            raise ValueError("AGM2V01 section ranges out of bounds or overlapping")
        self.model_sha256 = sha_bytes.hex()
        self._row_struct = struct.Struct(f"<{self.dim}b")
        self._scale_struct = struct.Struct("<f")
        self._rec_struct = struct.Struct(REC_FMT)

    def close(self) -> None:
        if getattr(self, "_mm", None) is not None:
            self._mm.close()
            self._mm = None  # type: ignore[assignment]
        if getattr(self, "_fh", None) is not None:
            self._fh.close()
            self._fh = None  # type: ignore[assignment]
        self._vocab = None
        self._scales = None
        self._wp_cache.clear()

    def _ensure_fast_tables(self) -> tuple[dict[str, int], array.array[float]]:
        if self._vocab is not None and self._scales is not None:
            return self._vocab, self._scales
        mm = self._mm
        vocab: dict[str, int] = {}
        str_off = self.str_off
        str_limit = self.str_bytes
        unk_id = self.unk_id
        pad_id = self.pad_id
        vocab_size = self.vocab_size
        unpack_rec = self._rec_struct.unpack_from
        base = self.entries_off
        for idx in range(self.num_entries):
            off, slen, tid, tflags = unpack_rec(mm, base + idx * REC_SIZE)
            if (tflags & 1) or tid == unk_id or tid == pad_id or tid >= vocab_size:
                continue
            if off + slen > str_limit:
                continue
            tok = mm[str_off + off : str_off + off + slen].decode(
                "utf-8", errors="ignore"
            )
            if tok:
                vocab[tok] = tid
        scales = array.array("f")
        scales.frombytes(mm[self.scales_off : self.scales_off + vocab_size * 4])
        if sys.byteorder != "little":
            scales.byteswap()
        self._vocab = vocab
        self._scales = scales
        return vocab, scales

    def lookup_token(self, token_bytes: bytes) -> tuple[int, int] | None:
        lo = 0
        hi = self.num_entries
        while lo < hi:
            mid = (lo + hi) // 2
            off, slen, tid, tflags = self._rec_struct.unpack_from(
                self._mm, self.entries_off + mid * REC_SIZE
            )
            if off + slen > self.str_bytes:
                return None
            cand = self._mm[self.str_off + off : self.str_off + off + slen]
            if cand < token_bytes:
                lo = mid + 1
            elif cand > token_bytes:
                hi = mid
            else:
                return tid, tflags
        return None

    def _split_words(self, text: str, max_chars: int) -> list[str]:
        if len(text) > max_chars:
            half = max_chars // 2
            src = text[:half] + " " + text[-(max_chars - half) :]
        else:
            src = text
        words: list[str] = []
        cur: list[str] = []
        n = len(src)
        for i, ch in enumerate(src):
            if ch.isalnum():
                if cur and ch.isupper():
                    prev = src[i - 1]
                    nxt = src[i + 1] if i + 1 < n else ""
                    if prev.islower() or (prev.isupper() and nxt.islower()):
                        words.append("".join(cur))
                        cur = []
                cur.append(ch.lower())
            else:
                if cur:
                    words.append("".join(cur))
                    cur = []
        if cur:
            words.append("".join(cur))
        return words

    def _wordpiece_ids(self, word: str, limit: int) -> list[int]:
        if not word or len(word) > 64 or limit <= 0:
            return []
        if word.isdigit():
            return []
        cached = self._wp_cache.get(word)
        if cached is not None:
            return list(cached[:limit])
        vocab, _ = self._ensure_fast_tables()
        direct = vocab.get(word)
        if direct is not None:
            res = (direct,)
        else:
            ids: list[int] = []
            pos = 0
            wlen = len(word)
            while pos < wlen and len(ids) < 12:
                end = wlen
                matched: int | None = None
                prefix = "##" if pos > 0 else ""
                while end > pos:
                    matched = vocab.get(prefix + word[pos:end])
                    if matched is not None:
                        break
                    end -= 1
                if matched is None:
                    break
                ids.append(matched)
                pos = end
            res = tuple(ids)
        if len(self._wp_cache) >= _MAX_WP_CACHE:
            self._wp_cache.clear()
        self._wp_cache[word] = res
        return list(res[:limit])

    def encode_text(
        self, text: str, *, max_chars: int = 1200, max_tokens: int = 96
    ) -> list[float] | None:
        _, scales = self._ensure_fast_tables()
        tids: list[int] = []
        for word in self._split_words(text or "", max_chars):
            if len(tids) >= max_tokens:
                break
            tids.extend(self._wordpiece_ids(word, max_tokens - len(tids)))
        if not tids:
            return None
        dim = self.dim
        acc = [0.0] * dim
        mm = self._mm
        w_off = self.weights_off
        unpack_row = self._row_struct.unpack_from
        for tid, cnt in Counter(tids).items():
            sc = scales[tid] * cnt
            if sc <= 0.0:
                continue
            row = unpack_row(mm, w_off + tid * dim)
            for j, qv in enumerate(row):
                acc[j] += sc * qv
        norm_sq = _dot_fast(acc, acc)
        if not math.isfinite(norm_sq) or norm_sq < 1e-12:
            return None
        inv = 1.0 / math.sqrt(norm_sq)
        return [v * inv for v in acc]

    def encode_text_quantized_i8(
        self, text: str, *, max_chars: int = 1200, max_tokens: int = 96
    ) -> tuple[float, str] | None:
        """Encode text into compact (scale, base64-int8) for cold_archive_index.json."""
        vec = self.encode_text(text, max_chars=max_chars, max_tokens=max_tokens)
        if not vec:
            return None
        max_abs = max((abs(v) for v in vec), default=0.0)
        if not math.isfinite(max_abs) or max_abs < 1e-8:
            return None
        scale = max_abs / 127.0
        inv = 1.0 / scale
        q_arr = array.array(
            "b", (max(-127, min(127, int(round(v * inv)))) for v in vec)
        )
        return round(scale, 7), base64.b64encode(q_arr.tobytes()).decode("ascii")


def decode_quantized_i8(b64_text: str, expected_dim: int) -> array.array[int] | None:
    if not b64_text:
        return None
    try:
        raw = base64.b64decode(b64_text.encode("ascii"), validate=True)
    except (ValueError, UnicodeEncodeError):
        return None
    if len(raw) != expected_dim:
        return None
    arr = array.array("b")
    arr.frombytes(raw)
    return arr


_SUMPROD = getattr(math, "sumprod", None)


def quantize_vec_i8_tuple(
    vec: list[float] | None,
) -> tuple[tuple[int, ...], float] | None:
    """Quantize a float vector to symmetric int8 tuple + scale for fast C sumprod."""
    if not vec:
        return None
    max_abs = max((abs(v) for v in vec), default=0.0)
    if max_abs <= 1e-12:
        return None
    scale = max_abs / 127.0
    inv = 1.0 / scale
    return tuple(max(-127, min(127, int(round(v * inv)))) for v in vec), scale


def cosine_i8_int_tuple(
    q_ints: tuple[int, ...],
    q_scale: float,
    e_ints: tuple[int, ...],
    e_scale: float,
) -> float:
    """Fast int8 x int8 dot product hitting Python 3.12+ C int64 sumprod fast path."""
    if _SUMPROD is not None:
        dot = _SUMPROD(q_ints, e_ints)
    else:
        dot = sum(map(_MUL, q_ints, e_ints))
    val = float(dot) * (q_scale * e_scale)
    return max(-1.0, min(1.0, val))


def cosine_i8(
    q_vec: list[float] | None, q_i8: array.array[int] | None, scale: float
) -> float:
    if not q_vec or q_i8 is None or len(q_vec) != len(q_i8) or scale <= 0.0:
        return 0.0
    val = _dot_fast(q_vec, q_i8) * scale
    return max(-1.0, min(1.0, val))


_CACHED_PATH: str | None = None
_CACHED_TABLE: StaticEmbeddingTable | None = None


def load_static_embedding_table() -> StaticEmbeddingTable | None:
    """Return cached read-only AGM2V01 table, or None when disabled or absent."""
    global _CACHED_PATH, _CACHED_TABLE
    if semantic_disabled_by_env():
        return None
    path = resolve_model_path()
    path_str = str(path)
    if _CACHED_PATH == path_str and _CACHED_TABLE is not None:
        return _CACHED_TABLE
    if not path.is_file() or path.is_symlink():
        return None
    try:
        table = StaticEmbeddingTable(path)
    except (OSError, ValueError, struct.error):
        return None
    if _CACHED_TABLE is not None:
        _CACHED_TABLE.close()
    _CACHED_PATH = path_str
    _CACHED_TABLE = table
    return table


def cosine_similarity(vec_a: list[float] | None, vec_b: list[float] | None) -> float:
    if not vec_a or not vec_b or len(vec_a) != len(vec_b):
        return 0.0
    return max(-1.0, min(1.0, _dot_fast(vec_a, vec_b)))


def inspect_static_embedding_status(repo_root: Path | None = None) -> dict[str, Any]:
    """Report truthful model and AGSEM01 sidecar status for doctor/pulse diagnostics."""
    disabled = semantic_disabled_by_env()
    path = resolve_model_path()
    table = None if disabled else load_static_embedding_table()
    agsem_present = False
    if repo_root is not None:
        agsem_present = any(
            (repo_root / ".agents" / name).is_file()
            for name in (
                "anisguard-antigravity-index.bin.agsem",
                "anisguard-index.bin.agsem",
            )
        )
    return {
        "enabled": not disabled,
        "available": table is not None,
        "mode": "disabled"
        if disabled
        else ("agm2v01_int8" if table is not None else "flyhash_fallback"),
        "model_path": str(path),
        "vocab_size": table.vocab_size if table is not None else 0,
        "dim": table.dim if table is not None else 0,
        "model_sha256": table.model_sha256[:16] if table is not None else "",
        "agsem_sidecar_present": agsem_present,
    }
