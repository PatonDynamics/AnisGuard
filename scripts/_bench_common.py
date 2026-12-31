#!/usr/bin/env python3
"""Shared pure-stdlib benchmark helpers for AnisGuard external & prequential suites.

Provides:
- External cache directory management (~/.cache/anisguard-benchmarks, outside git)
- HuggingFace Datasets Server JSON paginator & streaming file fetcher
- Persistent read-only gem-core MCP session wrapper (zero live state mutation)
- Standard Information Retrieval metrics (MRR, nDCG@k, Recall@k, Hit@k, p50/p95)
- Paired bootstrap 95% confidence intervals & Wilcoxon signed-rank p-values
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import random
import re
import subprocess
import time
from pathlib import Path
from typing import Any, Sequence

import requests

REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_BENCH_CACHE = Path.home() / ".cache" / "anisguard-benchmarks"
DEFAULT_GEM_CORE = REPO_ROOT / ("gem-core.exe" if os.name == "nt" else "gem-core")

_EVIDENCE_PATH_RE = re.compile(r"^###\s+Evidence:\s+`([^`]+)`", re.MULTILINE)


def get_bench_cache_dir() -> Path:
    raw = os.environ.get("ANISGUARD_BENCH_CACHE_DIR", "").strip()
    root = Path(raw).expanduser() if raw else DEFAULT_BENCH_CACHE
    root.mkdir(parents=True, exist_ok=True)
    return root


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while True:
            chunk = fh.read(1 << 20)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def download_file_cached(url: str, dest: Path, timeout: int = 120) -> Path:
    """Download a remote artifact atomically if not already cached."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.is_file() and dest.stat().st_size > 0:
        return dest
    tmp = dest.with_suffix(dest.suffix + f".{os.getpid()}.part")
    with requests.get(url, stream=True, timeout=timeout) as resp:
        resp.raise_for_status()
        with tmp.open("wb") as fh:
            for chunk in resp.iter_content(chunk_size=1 << 18):
                if chunk:
                    fh.write(chunk)
    os.replace(tmp, dest)
    return dest


def _load_cached_hf_rows(
    dest: Path, max_rows: int | None
) -> list[dict[str, Any]] | None:
    if not (dest.is_file() and dest.stat().st_size > 2):
        return None
    data = json.loads(dest.read_text(encoding="utf-8"))
    if isinstance(data, list) and (max_rows is None or len(data) >= max_rows):
        return data[:max_rows] if max_rows is not None else data
    return None


def _build_hf_rows_url(
    dataset: str, config: str, split: str, offset: int, length: int
) -> str:
    return (
        "https://datasets-server.huggingface.co/rows"
        f"?dataset={requests.utils.quote(dataset, safe='')}"
        f"&config={requests.utils.quote(config, safe='')}"
        f"&split={requests.utils.quote(split, safe='')}"
        f"&offset={offset}&length={length}"
    )


def fetch_hf_rows_cached(
    dataset: str,
    config: str,
    split: str,
    dest: Path,
    *,
    page_size: int = 100,
    max_rows: int | None = None,
) -> list[dict[str, Any]]:
    """Fetch a HuggingFace dataset split via Datasets Server JSON API and cache locally."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    cached = _load_cached_hf_rows(dest, max_rows)
    if cached is not None:
        return cached

    rows: list[dict[str, Any]] = []
    offset = 0
    total: int | None = None
    while max_rows is None or len(rows) < max_rows:
        want = page_size if max_rows is None else min(page_size, max_rows - len(rows))
        payload = _get_json_with_retry(
            _build_hf_rows_url(dataset, config, split, offset, want)
        )
        if total is None:
            total = int(payload.get("num_rows_total", 0))
        batch = payload.get("rows", [])
        if not batch:
            break
        rows.extend(item["row"] for item in batch if isinstance(item.get("row"), dict))
        offset += len(batch)
        if total and offset >= total:
            break
    tmp = dest.with_suffix(dest.suffix + f".{os.getpid()}.tmp")
    tmp.write_text(json.dumps(rows, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, dest)
    return rows


_HTTP_SESSION = requests.Session()


def _get_json_with_retry(url: str, attempts: int = 4) -> dict[str, Any]:
    last_err: Exception | None = None
    for idx in range(attempts):
        try:
            resp = _HTTP_SESSION.get(url, timeout=30)
            if resp.status_code == 429 and idx + 1 < attempts:
                time.sleep(1.5 * (idx + 1))
                continue
            resp.raise_for_status()
            return dict(resp.json())
        except (requests.RequestException, ValueError) as exc:
            last_err = exc
            time.sleep(1.0 * (idx + 1))
    raise RuntimeError(f"Failed to fetch {url}: {last_err}")


def percentile(values: Sequence[float], pct: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(float(v) for v in values)
    pos = (len(ordered) - 1) * max(0.0, min(100.0, pct)) / 100.0
    lo = int(math.floor(pos))
    hi = min(len(ordered) - 1, lo + 1)
    frac = pos - lo
    return round(ordered[lo] * (1.0 - frac) + ordered[hi] * frac, 2)


def _dedup_ordered(items: Sequence[str]) -> list[str]:
    dedup: list[str] = []
    seen: set[str] = set()
    for item in items:
        if item and item not in seen:
            seen.add(item)
            dedup.append(item)
    return dedup


def _ndcg_at_k(dedup: list[str], gold_items: set[str], k: int) -> float:
    dcg = sum(
        1.0 / math.log2(idx + 1)
        for idx, item in enumerate(dedup[:k], start=1)
        if item in gold_items
    )
    ideal_n = min(len(gold_items), k)
    idcg = sum(1.0 / math.log2(idx + 1) for idx in range(1, ideal_n + 1))
    return (dcg / idcg) if idcg > 0.0 else 0.0


def compute_ir_metrics(
    ranked_items: Sequence[str],
    gold_items: set[str],
) -> dict[str, float]:
    """Compute standard deduplicated IR metrics for one query."""
    if not gold_items:
        return {
            "mrr": 0.0,
            "mrr10": 0.0,
            "ndcg5": 0.0,
            "ndcg10": 0.0,
            "recall1": 0.0,
            "recall3": 0.0,
            "recall5": 0.0,
            "recall10": 0.0,
            "hit1": 0.0,
            "hit5": 0.0,
            "hit10": 0.0,
            "exact5": 0.0,
            "exact10": 0.0,
        }

    dedup = _dedup_ordered(ranked_items)
    rr = next(
        (1.0 / idx for idx, item in enumerate(dedup, start=1) if item in gold_items),
        0.0,
    )
    gold_n = float(len(gold_items))
    r1 = sum(1 for x in dedup[:1] if x in gold_items) / gold_n
    r3 = sum(1 for x in dedup[:3] if x in gold_items) / gold_n
    r5 = sum(1 for x in dedup[:5] if x in gold_items) / gold_n
    r10 = sum(1 for x in dedup[:10] if x in gold_items) / gold_n
    return {
        "mrr": rr,
        "mrr10": rr if rr >= 0.1 else 0.0,
        "ndcg5": _ndcg_at_k(dedup, gold_items, 5),
        "ndcg10": _ndcg_at_k(dedup, gold_items, 10),
        "recall1": r1,
        "recall3": r3,
        "recall5": r5,
        "recall10": r10,
        "hit1": 1.0 if r1 > 0.0 else 0.0,
        "hit5": 1.0 if r5 > 0.0 else 0.0,
        "hit10": 1.0 if r10 > 0.0 else 0.0,
        "exact5": 1.0 if r5 >= 0.999999 else 0.0,
        "exact10": 1.0 if r10 >= 0.999999 else 0.0,
    }


def aggregate_metrics(rows: Sequence[dict[str, float]]) -> dict[str, float]:
    if not rows:
        return {}
    keys = list(rows[0].keys())
    n = float(len(rows))
    return {k: round(sum(float(r[k]) for r in rows) / n, 4) for k in keys}


def paired_bootstrap_ci(
    baseline: Sequence[float],
    candidate: Sequence[float],
    *,
    resamples: int = 2000,
    seed: int = 20261215,
) -> dict[str, float]:
    """Compute paired mean delta, 95% bootstrap CI, and two-sided bootstrap p-value."""
    n = min(len(baseline), len(candidate))
    if n == 0:
        return {"n": 0, "delta": 0.0, "ci_lo": 0.0, "ci_hi": 0.0, "p_bootstrap": 1.0}
    diffs = [float(candidate[i]) - float(baseline[i]) for i in range(n)]
    observed = sum(diffs) / n
    rng = random.Random(seed)
    means: list[float] = []
    ge_zero = 0
    le_zero = 0
    for _ in range(resamples):
        acc = 0.0
        for _j in range(n):
            acc += diffs[rng.randrange(n)]
        m = acc / n
        means.append(m)
        if m >= 0.0:
            ge_zero += 1
        if m <= 0.0:
            le_zero += 1
    means.sort()
    lo = means[int(0.025 * resamples)]
    hi = means[min(resamples - 1, int(0.975 * resamples))]
    p_val = min(1.0, 2.0 * min(ge_zero, le_zero) / float(resamples))
    return {
        "n": n,
        "delta": round(observed, 4),
        "ci_lo": round(lo, 4),
        "ci_hi": round(hi, 4),
        "p_bootstrap": round(p_val, 4),
    }


def wilcoxon_signed_rank_p(
    baseline: Sequence[float],
    candidate: Sequence[float],
) -> float:
    """Two-sided Wilcoxon signed-rank normal-approximation p-value (pure stdlib)."""
    diffs = [
        float(b) - float(a)
        for a, b in zip(baseline, candidate)
        if abs(float(b) - float(a)) > 1e-12
    ]
    n = len(diffs)
    if n < 5:
        return 1.0
    indexed = sorted(
        ((abs(d), 1 if d > 0 else -1) for d in diffs), key=lambda pair: pair[0]
    )
    w_pos = 0.0
    w_neg = 0.0
    i = 0
    while i < n:
        j = i + 1
        while j < n and abs(indexed[j][0] - indexed[i][0]) <= 1e-12:
            j += 1
        avg_rank = 0.5 * ((i + 1) + j)
        for k in range(i, j):
            if indexed[k][1] > 0:
                w_pos += avg_rank
            else:
                w_neg += avg_rank
        i = j
    mean_w = n * (n + 1) / 4.0
    var_w = n * (n + 1) * (2 * n + 1) / 24.0
    if var_w <= 0.0:
        return 1.0
    z = (abs(min(w_pos, w_neg) - mean_w) - 0.5) / math.sqrt(var_w)
    z = max(0.0, z)
    return round(min(1.0, math.erfc(z / math.sqrt(2.0))), 4)


def extract_ranked_rel_paths(
    packet_text: str,
    repo_root: Path,
) -> list[str]:
    """Extract ordered, repo-relative evidence paths from a gem-core packet."""
    root_norm = str(repo_root.resolve()).replace("\\", "/").rstrip("/") + "/"
    paths: list[str] = []
    seen: set[str] = set()
    for match in _EVIDENCE_PATH_RE.finditer(packet_text or ""):
        raw = match.group(1).strip().replace("\\", "/")
        if raw.startswith(root_norm):
            rel = raw[len(root_norm) :]
        else:
            rel = raw.lstrip("./")
        if rel and rel not in seen:
            seen.add(rel)
            paths.append(rel)
    return paths


class PersistentGemCoreMCP:
    """Reusable persistent gem-core MCP subprocess for fast warm read-only eval."""

    def __init__(
        self,
        repo_root: Path,
        *,
        binary: Path = DEFAULT_GEM_CORE,
        index_path: Path | None = None,
        extra_env: dict[str, str] | None = None,
        read_only: bool = True,
    ) -> None:
        self.repo_root = Path(repo_root).resolve()
        self.binary = Path(binary).resolve()
        self.index_path = index_path
        self.extra_env = dict(extra_env or {})
        self.read_only = read_only
        self._proc: subprocess.Popen[str] | None = None
        self._req_id = 1

    def __enter__(self) -> PersistentGemCoreMCP:
        self.start()
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()

    def start(self) -> None:
        if self._proc is not None and self._proc.poll() is None:
            return
        env = os.environ.copy()
        env["ANISGUARD_REPO_ROOT"] = str(self.repo_root)
        if self.read_only:
            env["ANISGUARD_OBSERVER_MODE"] = "1"
            env["ANISGUARD_CONNECTED_SCOPE_READ_ONLY"] = "1"
        if self.index_path is not None:
            env["GEM_CORE_INDEX_PATH"] = str(self.index_path)
        env.update(self.extra_env)
        self._proc = subprocess.Popen(
            [str(self.binary), "mcp"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            cwd=str(self.repo_root),
            env=env,
        )
        self._send(
            {
                "jsonrpc": "2.0",
                "id": self._next_id(),
                "method": "initialize",
                "params": {
                    "protocolVersion": "2024-11-05",
                    "capabilities": {},
                    "clientInfo": {"name": "anisguard-bench", "version": "1.0"},
                },
            },
            expect_reply=True,
        )
        self._send(
            {
                "jsonrpc": "2.0",
                "method": "notifications/initialized",
                "params": {},
            },
            expect_reply=False,
        )

    def _next_id(self) -> int:
        rid = self._req_id
        self._req_id += 1
        return rid

    def _send(
        self, payload: dict[str, Any], *, expect_reply: bool
    ) -> dict[str, Any] | None:
        if self._proc is None or self._proc.stdin is None or self._proc.stdout is None:
            raise RuntimeError("PersistentGemCoreMCP process is not running")
        self._proc.stdin.write(json.dumps(payload, separators=(",", ":")) + "\n")
        self._proc.stdin.flush()
        if not expect_reply:
            return None
        line = self._proc.stdout.readline()
        if not line:
            raise RuntimeError("gem-core MCP closed stdout unexpectedly")
        return dict(json.loads(line))

    def query_memory(
        self,
        query: str,
        *,
        tier: str = "source",
        retrieval_mode: str = "adaptive",
        max_bytes: int = 16384,
        compact: bool = False,
    ) -> tuple[str, float]:
        """Run one warm query_memory call and return (raw_context_text, elapsed_ms)."""
        t0 = time.perf_counter()
        bounded_query = " ".join((query or "").split())[:490].strip() or "query"
        reply = self._send(
            {
                "jsonrpc": "2.0",
                "id": self._next_id(),
                "method": "tools/call",
                "params": {
                    "name": "query_memory",
                    "arguments": {
                        "repo_scope": str(self.repo_root),
                        "query": bounded_query,
                        "tier": tier,
                        "retrieval_mode": retrieval_mode,
                        "max_bytes": max_bytes,
                        "compact": compact,
                    },
                },
            },
            expect_reply=True,
        )
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        content = (reply or {}).get("result", {}).get("content", [])
        text = str(content[0].get("text", "")) if content else ""
        if text.startswith("{"):
            try:
                parsed = json.loads(text)
                if isinstance(parsed, dict):
                    if isinstance(parsed.get("packet"), str):
                        text = parsed["packet"]
                    elif isinstance(parsed.get("context"), str):
                        text = parsed["context"]
            except ValueError:
                pass
        return text, elapsed_ms

    def close(self) -> None:
        if self._proc is None:
            return
        try:
            if self._proc.stdin:
                self._proc.stdin.close()
            self._proc.wait(timeout=3)
        except (OSError, subprocess.TimeoutExpired):
            self._proc.kill()
            self._proc.wait(timeout=2)
        finally:
            self._proc = None


def build_isolated_index(
    repo_root: Path,
    index_path: Path,
    *,
    binary: Path = DEFAULT_GEM_CORE,
    extra_env: dict[str, str] | None = None,
) -> float:
    """Build an isolated index.bin + AGMMAP01 .agbin sidecar and return seconds."""
    index_path.parent.mkdir(parents=True, exist_ok=True)
    env = os.environ.copy()
    env["ANISGUARD_REPO_ROOT"] = str(repo_root.resolve())
    env["GEM_CORE_INDEX_PATH"] = str(index_path.resolve())
    env.pop("ANISGUARD_OBSERVER_MODE", None)
    env.pop("ANISGUARD_CONNECTED_SCOPE_READ_ONLY", None)
    if extra_env:
        env.update(extra_env)
    t0 = time.perf_counter()
    subprocess.run(
        [str(binary), "index", str(repo_root.resolve())],
        cwd=str(repo_root.resolve()),
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        check=True,
        timeout=300,
    )
    subprocess.run(
        [str(binary), "materialize-mmap", str(index_path.resolve())],
        cwd=str(repo_root.resolve()),
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        check=True,
        timeout=180,
    )
    return round(time.perf_counter() - t0, 3)
