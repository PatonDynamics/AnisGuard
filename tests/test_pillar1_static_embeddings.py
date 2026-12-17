"""Contract & integration tests for Pillar 1 zero-daemon static semantic embeddings."""

from __future__ import annotations

import json
import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(ROOT / "scripts"))

import fetch_static_embeddings  # noqa: E402

import cold_archive  # noqa: E402
from anisguard.core import static_embeddings_py  # noqa: E402
from scripts import anisguard_doctor  # noqa: E402


def _write_synthetic_model(tmp_path: Path, dim: int = 16) -> Path:
    """Build a tiny valid safetensors + tokenizer.json and quantize to AGM2V01."""
    vocab = {
        "[PAD]": 0,
        "[UNK]": 1,
        "secret": 2,
        "credential": 3,
        "token": 4,
        "redact": 5,
        "css": 6,
        "border": 7,
        "##ing": 8,
    }
    rows: list[list[float]] = [[0.0] * dim for _ in range(len(vocab))]
    # Put security terms in the same semantic direction, CSS terms orthogonal.
    for tid in (2, 3, 4, 5):
        rows[tid][0] = 0.9
        rows[tid][1] = 0.4
    for tid in (6, 7):
        rows[tid][8] = 0.9
        rows[tid][9] = 0.4
    rows[8][0] = 0.2

    flat = bytearray()
    for row in rows:
        flat.extend(struct.pack(f"<{dim}f", *row))
    header_json = json.dumps(
        {
            "embeddings": {
                "dtype": "F32",
                "shape": [len(vocab), dim],
                "data_offsets": [0, len(flat)],
            }
        }
    ).encode("utf-8")
    st_path = tmp_path / "model.safetensors"
    st_path.write_bytes(struct.pack("<Q", len(header_json)) + header_json + flat)

    tok_path = tmp_path / "tokenizer.json"
    tok_path.write_text(
        json.dumps(
            {
                "added_tokens": [
                    {"id": 0, "content": "[PAD]", "special": True},
                    {"id": 1, "content": "[UNK]", "special": True},
                ],
                "normalizer": {"type": "BertNormalizer", "lowercase": True},
                "model": {"type": "WordPiece", "vocab": vocab},
            }
        ),
        encoding="utf-8",
    )
    out = tmp_path / "synthetic.agm2v"
    meta = fetch_static_embeddings.write_agm2v01(st_path, tok_path, out)
    assert meta["status"] == "ok"
    assert meta["mean_quantization_cosine_err"] < 0.005
    return out


def test_agm2v01_quantizer_roundtrip_and_semantic_separation(
    tmp_path: Path, monkeypatch
) -> None:
    model_path = _write_synthetic_model(tmp_path)
    monkeypatch.setenv("ANISGUARD_SEMANTIC_MODEL_PATH", str(model_path))
    monkeypatch.setenv("ANISGUARD_SEMANTIC_EMBED", "on")

    table = static_embeddings_py.load_static_embedding_table()
    assert table is not None
    assert table.dim == 16
    assert table.vocab_size == 9

    vq = table.encode_text("prevent secret leaking")
    v_rel = table.encode_text("redactCredentialToken")
    v_irr = table.encode_text("css border layout")
    assert vq is not None and v_rel is not None and v_irr is not None
    sim_rel = static_embeddings_py.cosine_similarity(vq, v_rel)
    sim_irr = static_embeddings_py.cosine_similarity(vq, v_irr)
    assert sim_rel > 0.90
    assert sim_irr < 0.15


def test_graceful_fallback_when_disabled_or_missing(
    tmp_path: Path, monkeypatch
) -> None:
    missing = tmp_path / "does_not_exist.agm2v"
    monkeypatch.setenv("ANISGUARD_SEMANTIC_MODEL_PATH", str(missing))
    monkeypatch.delenv("ANISGUARD_SEMANTIC_EMBED", raising=False)
    status = static_embeddings_py.inspect_static_embedding_status(tmp_path)
    assert status["enabled"] is True
    assert status["available"] is False
    assert status["mode"] == "flyhash_fallback"

    monkeypatch.setenv("ANISGUARD_SEMANTIC_EMBED", "off")
    disabled_status = static_embeddings_py.inspect_static_embedding_status(tmp_path)
    assert disabled_status["enabled"] is False
    assert disabled_status["mode"] == "disabled"


def test_corrupt_agm2v01_rejected_cleanly(tmp_path: Path, monkeypatch) -> None:
    bad = tmp_path / "corrupt.agm2v"
    bad.write_bytes(b"AGM2V01\x00" + b"\xff" * 40)
    monkeypatch.setenv("ANISGUARD_SEMANTIC_MODEL_PATH", str(bad))
    monkeypatch.setenv("ANISGUARD_SEMANTIC_EMBED", "on")
    assert static_embeddings_py.load_static_embedding_table() is None


def test_cold_archive_semantic_rescue_finds_zero_overlap_record(
    tmp_path: Path, monkeypatch
) -> None:
    model_path = _write_synthetic_model(tmp_path)
    monkeypatch.setenv("ANISGUARD_SEMANTIC_MODEL_PATH", str(model_path))
    monkeypatch.setenv("ANISGUARD_SEMANTIC_EMBED", "on")

    mem = tmp_path / ".agents" / "memory"
    mem.mkdir(parents=True)
    (mem / "archival_memory.md").write_text(
        "# Archival Memory\n\n"
        "### Decision: Credential Redaction\n"
        "- Observed-at: 2026-01-01T00:00:00Z\n"
        "- Summary: Always redact token payload before disk receipt write.\n\n"
        "### Decision: Panel Styling\n"
        "- Observed-at: 2026-01-02T00:00:00Z\n"
        "- Summary: Update css border width on narrow panels.\n",
        encoding="utf-8",
    )
    packed = cold_archive.pack_archival_to_cold_store(tmp_path, keep_recent_hot=0)
    assert packed.get("status") == "packed"

    res = cold_archive.search_cold_archive(
        tmp_path, "secret protection", limit=3, include_bodies=True
    )
    assert res["status"] == "ok"
    assert res["matches"][0]["heading"] == "### Decision: Credential Redaction"


def test_doctor_transparency_reports_static_embeddings(
    tmp_path: Path, monkeypatch
) -> None:
    model_path = _write_synthetic_model(tmp_path)
    monkeypatch.setenv("ANISGUARD_SEMANTIC_MODEL_PATH", str(model_path))
    monkeypatch.setenv("ANISGUARD_SEMANTIC_EMBED", "on")
    (tmp_path / ".agents" / "working").mkdir(parents=True)
    snap = anisguard_doctor.collect_transparency_snapshot(tmp_path)
    sem = snap.get("static_embeddings", {})
    assert sem.get("available") is True
    assert sem.get("mode") == "agm2v01_int8"
    assert sem.get("dim") == 16


def test_fetch_static_embeddings_rejects_unsafe_repo_and_bad_cache_hash(
    tmp_path: Path,
) -> None:
    import pytest

    for bad in ("../evil/repo", "https://evil.example/a/b", "onlyone", "a/b?x=1"):
        with pytest.raises(ValueError):
            fetch_static_embeddings._validate_model_repo(bad)
    assert (
        fetch_static_embeddings._validate_model_repo("minishlab/potion-base-8M")
        == "minishlab/potion-base-8M"
    )
    with pytest.raises(ValueError, match="non-HuggingFace"):
        fetch_static_embeddings._download_cached(
            "file:///etc/passwd", tmp_path / "x.bin"
        )
    tampered = tmp_path / "model.safetensors"
    tampered.write_bytes(b"tampered")
    with pytest.raises(ValueError, match="SHA-256 mismatch"):
        fetch_static_embeddings._download_cached(
            "https://huggingface.co/minishlab/potion-base-8M/resolve/main/model.safetensors",
            tampered,
            expected_sha256="0" * 64,
        )
