"""Prototype A: Unified Laplacian Heat Diffusion + Confidence-Driven Tail Temperature.

Hybridizes directly onto AnisGuard's existing SourceLens graph sidecar
(`.agents/library/graph-ppr-v1.tsv`) and Adaptive LOD retrieval pipeline while
enforcing four anti-footgun invariants:
1. Shadow-first gate (`ANISGUARD_EXPLORATORY_DIFFUSION=off|shadow|on`, default `shadow`).
2. Locked deterministic core (Top-N core hits are never reordered or displaced).
3. Confidence-driven aperture: high confidence stays strict-compiler (t=0, 0 B tail);
   low confidence opens a 4-step Poisson heat kernel + hash-seeded Gumbel-Max tail.
4. Zero PDGD contamination: exploratory candidates carry `source="exploratory_tail"`
   and Observer/read-only environments perform zero disk writes.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import sqlite3
from collections.abc import Sequence
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

GRAPH_SIDECAR_REL = ".agents/library/graph-ppr-v1.tsv"
GRAPH_GENERATION_REL = ".agents/library/graph-ppr-generation-v1.json"
GRAPH_DB_REL = ".agents/library/repository.sqlite3"
SHADOW_LOG_REL = ".agents/working/exploratory-shadow-v1.jsonl"
MAX_SHADOW_LINES = 200
MAX_GRAPH_BYTES = 16 * 1024 * 1024
HIGH_CONFIDENCE_FLOOR = 0.78
MAX_DIFFUSION_TIME = 1.60
MIN_TEMPERATURE = 0.05
MAX_TEMPERATURE = 1.00
DEFAULT_CORE_LOCK = 3
MAX_EXPLORATORY_TAIL = 2

_TOKEN_RE = re.compile(r"[a-z0-9_]{3,}")
_FACTORIALS = (1.0, 1.0, 2.0, 6.0, 24.0)


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _is_read_only_env() -> bool:
    for key in ("ANISGUARD_OBSERVER_MODE", "ANISGUARD_CONNECTED_SCOPE_READ_ONLY"):
        if os.environ.get(key, "").strip().lower() in {"1", "true", "yes", "on"}:
            return True
    return False


def resolve_diffusion_mode(cfg_obj: dict[str, Any] | None = None) -> str:
    """Resolve `off | shadow | on` gate (defaults safely to `shadow`)."""
    raw = os.environ.get("ANISGUARD_EXPLORATORY_DIFFUSION", "").strip().lower()
    if raw in {"off", "0", "false", "disabled"}:
        return "off"
    if raw in {"on", "1", "true", "enabled"}:
        return "on"
    if raw == "shadow":
        return "shadow"
    if isinstance(cfg_obj, dict):
        cfg_val = str(cfg_obj.get("exploratory_diffusion_mode") or "").strip().lower()
        if cfg_val in {"off", "shadow", "on"}:
            return cfg_val
    return "shadow"


def _parse_graph_edge_line(line: str) -> tuple[str, str, float] | None:
    if not line or line.startswith("#") or len(line) > 8192:
        return None
    parts = line.split("\t")
    if len(parts) < 4:
        return None
    src, dst = parts[0].strip(), parts[1].strip()
    if not src or not dst or src == dst:
        return None
    try:
        weight = float(parts[3])
    except ValueError:
        weight = 1.0
    if not math.isfinite(weight) or weight <= 0.0:
        return None
    return src, dst, min(weight, 12.0)


def _parse_graph_header_metadata(raw: str) -> dict[str, str]:
    meta: dict[str, str] = {"graph_id": "", "provenance": "", "db_sha256": ""}
    first_line = raw.split("\n", 1)[0].strip()
    if not first_line.startswith("# anisguard-graph-ppr-v1\t"):
        return meta
    fields = first_line[len("# anisguard-graph-ppr-v1\t") :].split("\t")
    if fields:
        meta["graph_id"] = fields[0].strip()
    for field in fields[1:]:
        if "=" in field:
            k, v = field.split("=", 1)
            meta[k.strip()] = v.strip()
    return meta


def _read_expected_graph_id(repo: Path) -> str:
    stamp = Path(repo) / GRAPH_GENERATION_REL
    if stamp.is_file() and not stamp.is_symlink():
        try:
            data = json.loads(stamp.read_text(encoding="utf-8"))
            if isinstance(data, dict) and isinstance(data.get("graph_id"), str):
                return data["graph_id"].strip()
        except (OSError, ValueError):
            # silent-fallback-allow: optional generation stamp may be absent or mid-write
            pass
    db_path = Path(repo) / GRAPH_DB_REL
    if db_path.is_file() and not db_path.is_symlink():
        try:
            conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=0.5)
            try:
                row = conn.execute(
                    "SELECT value FROM meta WHERE key='current_graph_id'"
                ).fetchone()
                if row and isinstance(row[0], str):
                    return row[0].strip()
            finally:
                conn.close()
        except (OSError, sqlite3.Error):
            # silent-fallback-allow: optional SQLite meta lookup falls back when DB unavailable
            pass
    return ""


def load_ast_graph_metadata(repo: Path) -> dict[str, Any]:
    """Read sidecar provenance and verify generation match against library DB/stamp."""
    sidecar = Path(repo) / GRAPH_SIDECAR_REL
    if not sidecar.is_file() or sidecar.is_symlink():
        return {"present": False, "generation_match": False}
    try:
        with sidecar.open("rb") as fh:
            first = fh.readline(8192).decode("utf-8", errors="replace")
    except OSError:
        # silent-fallback-allow: optional sidecar may be absent/unreadable on fresh repos
        return {"present": False, "generation_match": False}
    meta = _parse_graph_header_metadata(first)
    expected_id = _read_expected_graph_id(repo)
    gen_match = (
        True
        if not expected_id
        else (bool(meta.get("graph_id")) and meta["graph_id"] == expected_id)
    )
    return {
        "present": True,
        "graph_id": meta.get("graph_id", ""),
        "expected_graph_id": expected_id,
        "provenance": meta.get("provenance", ""),
        "db_sha256": meta.get("db_sha256", ""),
        "generation_match": gen_match,
    }


def load_ast_graph_adjacency(
    repo: Path,
) -> tuple[dict[str, list[tuple[str, float]]], dict[str, float]]:
    """Read bidirectional weighted edges + hub damping from `.agents/library/graph-ppr-v1.tsv`."""
    sidecar = Path(repo) / GRAPH_SIDECAR_REL
    if not sidecar.is_file() or sidecar.is_symlink():
        return {}, {}
    try:
        if sidecar.stat().st_size > MAX_GRAPH_BYTES:
            return {}, {}
        raw = sidecar.read_text(encoding="utf-8", errors="replace")
    except OSError:
        # silent-fallback-allow: optional SourceLens sidecar may be absent on fresh repos
        return {}, {}

    header_meta = _parse_graph_header_metadata(raw)
    expected_id = _read_expected_graph_id(repo)
    if expected_id and header_meta.get("graph_id") != expected_id:
        return {}, {}

    adj: dict[str, list[tuple[str, float]]] = {}
    edge_count = 0
    for line in raw.splitlines():
        if edge_count >= 65536:
            break
        parsed = _parse_graph_edge_line(line)
        if parsed is None:
            continue
        src, dst, w = parsed
        adj.setdefault(src, []).append((dst, w))
        adj.setdefault(dst, []).append((src, w * 0.75))
        edge_count += 1

    hub_damping = {
        node: 1.0 / math.log2(3.0 + len(edges) * 0.25) for node, edges in adj.items()
    }
    return adj, hub_damping


def _matches_word_boundary(prompt_low: str, needle: str) -> bool:
    clean = needle.strip().lower()
    if not clean:
        return False
    return bool(
        re.search(rf"(?<![a-z0-9_]){re.escape(clean)}(?![a-z0-9_])", prompt_low)
    )


def _has_explicit_file_mention(prompt_low: str, core_paths: Sequence[str]) -> bool:
    for rel in core_paths[:2]:
        p = Path(rel)
        if _matches_word_boundary(prompt_low, rel) or _matches_word_boundary(
            prompt_low, p.name
        ):
            return True
        stem = p.stem.lower()
        if len(stem) >= 4 and _matches_word_boundary(prompt_low, stem):
            return True
    return False


def estimate_retrieval_confidence(
    prompt: str,
    core_paths: Sequence[str],
    core_scores: Sequence[float] | None = None,
) -> float:
    """Estimate smooth retrieval confidence C in [0.0, 1.0] without LLM calls."""
    if not core_paths:
        return 0.0
    prompt_low = (prompt or "").lower()
    p_tokens = set(_TOKEN_RE.findall(prompt_low))
    path_tokens = set(_TOKEN_RE.findall(" ".join(core_paths[:3]).lower()))
    overlap = len(p_tokens & path_tokens) / max(1, min(len(p_tokens), 6))
    explicit_hit = 1.0 if _has_explicit_file_mention(prompt_low, core_paths) else 0.0

    if core_scores and len(core_scores) >= 1:
        s1 = max(0.0, float(core_scores[0]))
        s2 = max(0.0, float(core_scores[1])) if len(core_scores) >= 2 else 0.0
        margin = (
            (s1 - s2) / max(s1, 1e-6) if (s1 > 0.0 and len(core_scores) >= 2) else 0.0
        )
        strength = min(1.0, s1)
        conf = (
            0.42 * explicit_hit
            + 0.28 * min(1.0, margin * 1.4)
            + 0.18 * strength
            + 0.12 * min(1.0, overlap * 1.5)
        )
    else:
        hit_strength = min(1.0, len(core_paths) / 3.0)
        conf = (
            0.55 * explicit_hit + 0.30 * min(1.0, overlap * 1.4) + 0.15 * hit_strength
        )
    return round(max(0.0, min(1.0, conf)), 4)


def compute_aperture_schedule(confidence: float) -> tuple[str, float, float]:
    """Map retrieval confidence C to `(regime, diffusion_time_t, temperature_tau)`."""
    c = max(0.0, min(1.0, float(confidence)))
    if c >= HIGH_CONFIDENCE_FLOOR:
        return "strict_compiler", 0.0, MIN_TEMPERATURE
    uncertainty = 1.0 - c
    t = round(MAX_DIFFUSION_TIME * (uncertainty**2), 4)
    tau = round(MIN_TEMPERATURE + (MAX_TEMPERATURE - MIN_TEMPERATURE) * uncertainty, 4)
    return "exploratory_tail", t, tau


def compute_poisson_heat_diffusion(
    adj: dict[str, list[tuple[str, float]]],
    hub_damping: dict[str, float],
    seed_weights: dict[str, float],
    *,
    diffusion_time: float,
    max_steps: int = 4,
) -> dict[str, float]:
    """Truncated K-step Poisson random-walk heat kernel: sum_{k=0}^{K-1} e^{-t} t^k/k! (P^T)^k s."""
    if not adj or not seed_weights or diffusion_time <= 0.0:
        return {}
    steps = max(1, min(int(max_steps), 4))
    out_sum = {node: sum(w for _, w in edges) for node, edges in adj.items() if edges}
    total_seed = sum(
        v for k, v in seed_weights.items() if k in adj and math.isfinite(v) and v > 0.0
    )
    if total_seed <= 0.0:
        return {}

    current: dict[str, float] = {
        k: v / total_seed
        for k, v in seed_weights.items()
        if k in adj and math.isfinite(v) and v > 0.0
    }
    heat: dict[str, float] = {}
    exp_neg_t = math.exp(-diffusion_time)

    for k in range(steps):
        coeff = exp_neg_t * (diffusion_time**k) / _FACTORIALS[k]
        for node, mass in current.items():
            heat[node] = heat.get(node, 0.0) + coeff * mass
        if k + 1 == steps:
            break
        nxt: dict[str, float] = {}
        for node, mass in current.items():
            denom = out_sum.get(node, 0.0)
            if denom <= 0.0 or mass <= 1e-12:
                continue
            for dst, w in adj.get(node, ()):
                nxt[dst] = nxt.get(dst, 0.0) + mass * (w / denom)
        current = nxt

    return {
        node: score * hub_damping.get(node, 1.0)
        for node, score in heat.items()
        if score > 1e-9
    }


def _deterministic_gumbel(seed_key: str) -> float:
    digest = hashlib.sha256(seed_key.encode("utf-8")).digest()
    raw_int = int.from_bytes(digest[:8], "big")
    u = (raw_int / float(1 << 64)) * (1.0 - 2e-6) + 1e-6
    return -math.log(-math.log(u))


def _matches_negated(path: str, negated_targets: Sequence[str]) -> bool:
    low = path.lower()
    for target in negated_targets:
        needle = str(target or "").strip().lower()
        if needle and needle in low:
            return True
    return False


def select_exploratory_tail(
    repo: Path,
    *,
    prompt: str,
    core_paths: Sequence[str],
    core_scores: Sequence[float] | None = None,
    negated_targets: Sequence[str] = (),
    exclude_paths: Sequence[str] = (),
    cache_epoch: int = 0,
    core_lock: int = DEFAULT_CORE_LOCK,
    max_tail: int = MAX_EXPLORATORY_TAIL,
    adj_cache: tuple[dict[str, list[tuple[str, float]]], dict[str, float]]
    | None = None,
) -> dict[str, Any]:
    """Compute locked-core + confidence-driven diffused exploratory tail (pure & replayable)."""
    locked = list(dict.fromkeys(str(p) for p in core_paths if p))[: max(1, core_lock)]
    excluded_set = set(locked) | {str(p) for p in exclude_paths if p}
    confidence = estimate_retrieval_confidence(prompt, locked, core_scores)
    regime, diffusion_t, tau = compute_aperture_schedule(confidence)
    query_sha = hashlib.sha256((prompt or "").encode("utf-8")).hexdigest()[:16]

    base_result: dict[str, Any] = {
        "regime": regime,
        "confidence": confidence,
        "diffusion_time": diffusion_t,
        "temperature": tau,
        "query_sha": query_sha,
        "locked_core": locked,
        "tail": [],
    }
    if regime == "strict_compiler" or not locked or max_tail <= 0:
        return base_result

    adj, hub_damping = (
        adj_cache if adj_cache is not None else load_ast_graph_adjacency(repo)
    )
    if not adj:
        return base_result

    seeds = {path: 1.0 / (idx + 1) for idx, path in enumerate(locked)}
    diffused = compute_poisson_heat_diffusion(
        adj, hub_damping, seeds, diffusion_time=diffusion_t, max_steps=4
    )
    scored_candidates: list[tuple[float, float, str]] = []
    repo_root = Path(repo).resolve()
    for path, heat_mass in diffused.items():
        if path in excluded_set or _matches_negated(path, negated_targets):
            continue
        candidate_file = repo_root / path
        if not candidate_file.is_file() or candidate_file.is_symlink():
            continue
        g_noise = _deterministic_gumbel(
            f"{repo_root.name}|{query_sha}|{cache_epoch}|{path}"
        )
        perturbed = math.log(max(heat_mass, 1e-9)) + (tau * 0.35) * g_noise
        scored_candidates.append((perturbed, heat_mass, path))

    scored_candidates.sort(key=lambda item: (-item[0], -item[1], item[2]))
    cap = min(MAX_EXPLORATORY_TAIL, max(1, int(max_tail)))
    base_result["tail"] = [
        {
            "path": path,
            "heat_mass": round(heat_mass, 6),
            "source": "exploratory_tail",
        }
        for _, heat_mass, path in scored_candidates[:cap]
    ]
    return base_result


def _atomic_write_shadow_lines(path: Path, text: str) -> None:
    import uuid as _uuid

    if path.is_symlink():
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.parent / f".{path.name}.{_uuid.uuid4().hex}.tmp"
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
            handle.write(text.encode("utf-8"))
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def _append_shadow_log(repo: Path, record: dict[str, Any]) -> None:
    if _is_read_only_env():
        return
    path = Path(repo) / SHADOW_LOG_REL
    try:
        from anisguard.core import token_budget as _tb

        with _tb.advisory_file_lock(path.with_name(".exploratory-shadow.lock")):
            existing: list[str] = []
            if path.is_file() and not path.is_symlink():
                existing = path.read_text(
                    encoding="utf-8", errors="replace"
                ).splitlines()
            existing.append(json.dumps(record, separators=(",", ":")))
            trimmed = existing[-MAX_SHADOW_LINES:]
            _atomic_write_shadow_lines(path, "\n".join(trimmed) + "\n")
    except OSError:
        # silent-fallback-allow: shadow telemetry log is strictly best-effort and non-blocking
        pass


def format_exploratory_tail_section(
    decision: dict[str, Any],
    *,
    max_bytes: int = 320,
) -> str:
    """Render an explicitly labelled exploratory tail block for `on` mode."""
    tail = decision.get("tail") or []
    if not tail or max_bytes < 120:
        return ""
    header = (
        f"### Exploratory Neighbors (t={decision.get('diffusion_time', 0):.2f}, "
        f"tau={decision.get('temperature', 0):.2f} — verify before editing)"
    )
    lines = [header]
    used = len((header + "\n").encode("utf-8"))
    for item in tail[:MAX_EXPLORATORY_TAIL]:
        line = f"- `{item['path']}` (heat={item['heat_mass']:.4f}, exploratory_tail)"
        need = len((line + "\n").encode("utf-8"))
        if used + need > max_bytes:
            break
        lines.append(line)
        used += need
    return "\n".join(lines) if len(lines) > 1 else ""


def evaluate_exploratory_tail(
    repo: Path,
    *,
    prompt: str | None,
    core_paths: Sequence[str],
    core_scores: Sequence[float] | None = None,
    negated_targets: Sequence[str] = (),
    exclude_paths: Sequence[str] = (),
    cache_epoch: int = 0,
    max_bytes: int = 320,
    cfg_obj: dict[str, Any] | None = None,
) -> tuple[str, dict[str, Any]]:
    """Run Prototype A under `off | shadow | on` gate; returns `(rendered_block, decision)`."""
    mode = resolve_diffusion_mode(cfg_obj)
    if mode == "off" or not prompt or not core_paths:
        return "", {"mode": mode, "regime": "disabled", "tail": []}
    decision = select_exploratory_tail(
        repo,
        prompt=prompt,
        core_paths=core_paths,
        core_scores=core_scores,
        negated_targets=negated_targets,
        exclude_paths=exclude_paths,
        cache_epoch=cache_epoch,
    )
    decision["mode"] = mode
    decision["timestamp_utc"] = _utc_now()
    _append_shadow_log(
        repo,
        {
            "timestamp_utc": decision["timestamp_utc"],
            "mode": mode,
            "regime": decision["regime"],
            "confidence": decision["confidence"],
            "diffusion_time": decision["diffusion_time"],
            "temperature": decision["temperature"],
            "query_sha": decision["query_sha"],
            "locked_core": decision["locked_core"],
            "tail_paths": [x["path"] for x in decision["tail"]],
        },
    )
    if mode != "on":
        return "", decision
    return format_exploratory_tail_section(decision, max_bytes=max_bytes), decision
