#!/usr/bin/env python3
"""Pure-stdlib Model2Vec (`minishlab/potion-base-8M`) fetcher & INT8 AGM2V01 quantizer.

Downloads MIT-licensed `minishlab/potion-base-8M` (`model.safetensors` +
`tokenizer.json`) into an untracked cache, parses raw IEEE-754 float32
safetensors using Python stdlib (`struct` + `json` — ZERO torch/numpy/transformers),
applies symmetric per-row INT8 quantization, verifies cosine fidelity against
float32 on a sample of tokens, and atomically writes an 8-byte-aligned,
cross-platform mmap-ready `AGM2V01` table (~8.4 MB) to:
  ~/.anisguard/models/potion-base-8M-int8.agm2v
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import re
import struct
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

DEFAULT_MODEL_REPO = "minishlab/potion-base-8M"
DEFAULT_OUTPUT_PATH = (
    Path.home() / ".anisguard" / "models" / "potion-base-8M-int8.agm2v"
)
DEFAULT_RAW_CACHE = Path.home() / ".cache" / "anisguard-benchmarks" / "models"
MAX_DOWNLOAD_BYTES = 128 * 1024 * 1024
_MODEL_REPO_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*/[A-Za-z0-9][A-Za-z0-9._-]*$")
PINNED_MODEL_SHA256: dict[str, dict[str, str]] = {
    DEFAULT_MODEL_REPO: dict(
        [
            (
                "model.safetensors",
                "f65d0f325faadc1e121c319e2faa41170d3fa07d8c89abd48ca5358d9a223de2",
            ),
            (
                "tokenizer.json",
                "e67e803f624fb4d67dea1c730d06e1067e1b14d830e2c2202569e3ef0f70bb50",
            ),
        ]
    )
}
AGM2V_MAGIC = b"AGM2V01\x00"
AGM2V_VERSION = 1
HEADER_SIZE = 128
VOCAB_REC_SIZE = 16


def _validate_model_repo(model_repo: str) -> str:
    if not _MODEL_REPO_RE.fullmatch(model_repo) or ".." in model_repo:
        raise ValueError(f"Invalid HuggingFace model repo identifier: {model_repo!r}")
    return model_repo


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        while True:
            chunk = fh.read(1 << 18)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def _download_cached(
    url: str,
    dest: Path,
    timeout: int = 180,
    expected_sha256: str | None = None,
) -> Path:
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme != "https" or parsed.netloc != "huggingface.co":
        raise ValueError(f"Refusing non-HuggingFace HTTPS URL: {url!r}")
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.is_file() and dest.stat().st_size > 0:
        if expected_sha256 and _sha256_file(dest) != expected_sha256:
            raise ValueError(f"Cached model SHA-256 mismatch for {dest.name}")
        return dest
    tmp = dest.with_suffix(dest.suffix + f".{os.getpid()}.part")
    req = urllib.request.Request(url, headers={"User-Agent": "AnisGuard/3.5"})
    digest = hashlib.sha256()
    total = 0
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp, tmp.open("wb") as fh:
            final_scheme = urllib.parse.urlparse(resp.geturl()).scheme
            if final_scheme != "https":
                raise ValueError(f"Redirected to non-HTTPS scheme: {final_scheme!r}")
            while True:
                chunk = resp.read(1 << 18)
                if not chunk:
                    break
                total += len(chunk)
                if total > MAX_DOWNLOAD_BYTES:
                    raise ValueError(
                        f"Download exceeded {MAX_DOWNLOAD_BYTES} byte safety cap"
                    )
                digest.update(chunk)
                fh.write(chunk)
        if expected_sha256 and digest.hexdigest() != expected_sha256:
            raise ValueError(
                f"Downloaded {dest.name} SHA-256 mismatch: "
                f"got {digest.hexdigest()}, expected {expected_sha256}"
            )
        os.replace(tmp, dest)
    except Exception:
        tmp.unlink(missing_ok=True)
        raise
    return dest


def _align8(offset: int) -> int:
    return (offset + 7) & ~7


def _parse_safetensors_2d_f32(
    path: Path,
) -> tuple[int, int, bytes, str]:
    """Read the primary 2D F32 embedding tensor from a .safetensors file (pure stdlib)."""
    raw = path.read_bytes()
    if len(raw) < 16:
        raise ValueError("Truncated safetensors file")
    header_len = struct.unpack_from("<Q", raw, 0)[0]
    if header_len == 0 or 8 + header_len > len(raw):
        raise ValueError(f"Invalid safetensors header length: {header_len}")
    header = json.loads(raw[8 : 8 + header_len].decode("utf-8"))
    data_base = 8 + header_len

    chosen_meta: dict[str, Any] | None = None
    for key, meta in header.items():
        if key == "__metadata__" or not isinstance(meta, dict):
            continue
        shape = meta.get("shape", [])
        if len(shape) == 2 and str(meta.get("dtype", "")).upper() == "F32":
            chosen_meta = meta
            break
    if chosen_meta is None:
        raise ValueError("No 2D F32 embedding tensor found in safetensors header")

    vocab_size, dim = int(chosen_meta["shape"][0]), int(chosen_meta["shape"][1])
    start, end = chosen_meta["data_offsets"]
    blob = raw[data_base + int(start) : data_base + int(end)]
    expected = vocab_size * dim * 4
    if len(blob) != expected:
        raise ValueError(f"Tensor byte size mismatch: got {len(blob)}, want {expected}")
    sha = hashlib.sha256(raw).hexdigest()
    return vocab_size, dim, blob, sha


def _extract_vocab_entries(
    tokenizer_path: Path,
    vocab_size: int,
) -> tuple[list[tuple[bytes, int, int]], int, int, int]:
    """Extract sorted (utf8_bytes, token_id, flags) plus (pad_id, unk_id, hdr_flags)."""
    tok = json.loads(tokenizer_path.read_text(encoding="utf-8"))
    model = tok.get("model", {})
    vocab = model.get("vocab", {})
    if not isinstance(vocab, dict) or not vocab:
        raise ValueError("tokenizer.json missing model.vocab dictionary")

    special_ids: set[int] = set()
    for item in tok.get("added_tokens", []):
        if isinstance(item, dict) and item.get("special"):
            special_ids.add(int(item["id"]))

    pad_id = int(vocab.get("[PAD]", 0))
    unk_id = int(vocab.get("[UNK]", 1))
    norm = tok.get("normalizer") or {}
    hdr_flags = 0
    if norm.get("lowercase", True):
        hdr_flags |= 1
    if str(model.get("type", "")).lower() == "wordpiece":
        hdr_flags |= 2

    entries: list[tuple[bytes, int, int]] = []
    for token_str, tid_raw in vocab.items():
        tid = int(tid_raw)
        if 0 <= tid < vocab_size:
            tflags = (
                1
                if (
                    tid in special_ids
                    or token_str in ("[PAD]", "[UNK]", "[CLS]", "[SEP]", "[MASK]")
                )
                else 0
            )
            entries.append((str(token_str).encode("utf-8"), tid, tflags))
    entries.sort(key=lambda item: item[0])
    return entries, pad_id, unk_id, hdr_flags


def _quantize_rows_int8(
    f32_blob: bytes,
    vocab_size: int,
    dim: int,
) -> tuple[bytearray, bytearray, float]:
    """Quantize [vocab_size, dim] F32 rows symmetrically to int8 + float32 scales."""
    scales = bytearray(vocab_size * 4)
    weights = bytearray(vocab_size * dim)
    row_unpack = struct.Struct(f"<{dim}f").unpack_from
    scale_pack = struct.Struct("<f").pack_into
    row_pack = struct.Struct(f"<{dim}b").pack_into

    sample_cos_err = 0.0
    sample_n = 0
    stride = dim * 4
    for i in range(vocab_size):
        vals = row_unpack(f32_blob, i * stride)
        max_abs = max((abs(v) for v in vals), default=0.0)
        if not math.isfinite(max_abs) or max_abs < 1e-12:
            scale_pack(scales, i * 4, 0.0)
            continue
        scale = max_abs / 127.0
        inv = 127.0 / max_abs
        qvals = [max(-127, min(127, int(round(v * inv)))) for v in vals]
        scale_pack(scales, i * 4, scale)
        row_pack(weights, i * dim, *qvals)
        if i % 100 == 0 and sample_n < 200:
            sample_cos_err += _row_cosine_error(vals, qvals, scale)
            sample_n += 1
    mean_err = (sample_cos_err / sample_n) if sample_n else 0.0
    return scales, weights, mean_err


def _row_cosine_error(vals: tuple[float, ...], qvals: list[int], scale: float) -> float:
    dot = 0.0
    n1 = 0.0
    n2 = 0.0
    for f, q in zip(vals, qvals):
        dq = q * scale
        dot += f * dq
        n1 += f * f
        n2 += dq * dq
    if n1 <= 0.0 or n2 <= 0.0:
        return 0.0
    return abs(1.0 - dot / math.sqrt(n1 * n2))


def write_agm2v01(
    safetensors_path: Path,
    tokenizer_path: Path,
    output_path: Path,
) -> dict[str, Any]:
    """Build and atomically write an AGM2V01 quantized static embedding table."""
    vocab_size, dim, f32_blob, model_sha_hex = _parse_safetensors_2d_f32(
        safetensors_path
    )
    entries, pad_id, unk_id, hdr_flags = _extract_vocab_entries(
        tokenizer_path, vocab_size
    )
    scales, weights, mean_cos_err = _quantize_rows_int8(f32_blob, vocab_size, dim)

    str_pool = bytearray()
    vocab_recs = bytearray(len(entries) * VOCAB_REC_SIZE)
    rec_pack = struct.Struct("<IIII").pack_into
    for idx, (tok_bytes, tid, tflags) in enumerate(entries):
        off = len(str_pool)
        str_pool.extend(tok_bytes)
        rec_pack(vocab_recs, idx * VOCAB_REC_SIZE, off, len(tok_bytes), tid, tflags)

    entries_off = HEADER_SIZE
    scales_off = _align8(entries_off + len(vocab_recs))
    weights_off = _align8(scales_off + len(scales))
    str_pool_off = _align8(weights_off + len(weights))
    total_bytes = _align8(str_pool_off + len(str_pool))

    buf = bytearray(total_bytes)
    model_sha_bytes = bytes.fromhex(model_sha_hex)
    struct.pack_into(
        "<8sIIQIIIIIIQQQQQ32s8s",
        buf,
        0,
        AGM2V_MAGIC,
        AGM2V_VERSION,
        hdr_flags,
        total_bytes,
        vocab_size,
        len(entries),
        dim,
        unk_id,
        pad_id,
        0,
        entries_off,
        scales_off,
        weights_off,
        str_pool_off,
        len(str_pool),
        model_sha_bytes,
        b"\x00" * 8,
    )
    buf[entries_off : entries_off + len(vocab_recs)] = vocab_recs
    buf[scales_off : scales_off + len(scales)] = scales
    buf[weights_off : weights_off + len(weights)] = weights
    buf[str_pool_off : str_pool_off + len(str_pool)] = str_pool

    output_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = output_path.with_suffix(output_path.suffix + f".{os.getpid()}.tmp")
    tmp.write_bytes(buf)
    os.replace(tmp, output_path)
    out_sha = hashlib.sha256(buf).hexdigest()
    return {
        "status": "ok",
        "output_path": str(output_path),
        "output_bytes": len(buf),
        "output_sha256": out_sha,
        "source_safetensors_sha256": model_sha_hex,
        "vocab_size": vocab_size,
        "indexed_tokens": len(entries),
        "dim": dim,
        "mean_quantization_cosine_err": round(mean_cos_err, 6),
    }


def fetch_and_quantize_model(
    model_repo: str = DEFAULT_MODEL_REPO,
    output_path: Path = DEFAULT_OUTPUT_PATH,
    *,
    force: bool = False,
) -> dict[str, Any]:
    if output_path.is_file() and output_path.stat().st_size > HEADER_SIZE and not force:
        return {
            "status": "cached",
            "output_path": str(output_path),
            "output_bytes": output_path.stat().st_size,
            "output_sha256": hashlib.sha256(output_path.read_bytes()).hexdigest(),
        }
    model_repo = _validate_model_repo(model_repo)
    pinned = PINNED_MODEL_SHA256.get(model_repo, {})
    raw_dir = DEFAULT_RAW_CACHE / model_repo.replace("/", "__")
    base_url = f"https://huggingface.co/{model_repo}/resolve/main"
    st_path = _download_cached(
        f"{base_url}/model.safetensors",
        raw_dir / "model.safetensors",
        timeout=300,
        expected_sha256=pinned.get("model.safetensors"),
    )
    tok_path = _download_cached(
        f"{base_url}/tokenizer.json",
        raw_dir / "tokenizer.json",
        timeout=60,
        expected_sha256=pinned.get("tokenizer.json"),
    )
    return write_agm2v01(st_path, tok_path, output_path)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Fetch MIT-licensed Model2Vec and quantize to AGM2V01 INT8."
    )
    parser.add_argument("--model", default=DEFAULT_MODEL_REPO)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT_PATH)
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args(argv)
    res = fetch_and_quantize_model(args.model, args.output, force=args.force)
    print(json.dumps(res, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
