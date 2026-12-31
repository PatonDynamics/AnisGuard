"""Scale-invariant Rank-Space Reciprocal Rank Fusion (1 / (k + rank / d)).

Scaling effective rank by channel weight `d` instead of multiplying the
numerator guarantees every channel contribution at rank 1 stays bounded near
`1 / k` while low-weight channels decay much faster down the ranking tail.
This prevents raw score scale shifts across repositories from letting one
noisy channel crush another.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence

DEFAULT_RRF_K = 60.0
MIN_CHANNEL_WEIGHT = 0.05
MAX_CHANNEL_WEIGHT = 4.0


def clamp_channel_weight(weight: float) -> float:
    """Clamp a rank-space channel weight into a safe finite range."""
    try:
        val = float(weight)
    except (TypeError, ValueError):
        return 1.0
    if not math.isfinite(val):
        return 1.0
    return max(MIN_CHANNEL_WEIGHT, min(MAX_CHANNEL_WEIGHT, val))


def rank_space_rrf(
    channels: Mapping[str, Sequence[str]],
    *,
    weights: Mapping[str, float] | None = None,
    k: float = DEFAULT_RRF_K,
) -> list[tuple[str, float]]:
    """Fuse ranked ID lists via scale-invariant rank-space RRF: 1 / (k + rank / d)."""
    safe_k = max(1.0, float(k)) if math.isfinite(float(k)) else DEFAULT_RRF_K
    scores: dict[str, float] = {}
    best_eff_rank: dict[str, float] = {}
    weight_map = weights or {}

    for channel_name, ranked_ids in channels.items():
        if not ranked_ids:
            continue
        d = clamp_channel_weight(weight_map.get(channel_name, 1.0))
        seen_in_channel: set[str] = set()
        rank = 0
        for raw_id in ranked_ids:
            item_id = str(raw_id or "")
            if not item_id or item_id in seen_in_channel:
                continue
            seen_in_channel.add(item_id)
            rank += 1
            eff_rank = rank / d
            scores[item_id] = scores.get(item_id, 0.0) + (1.0 / (safe_k + eff_rank))
            prev_best = best_eff_rank.get(item_id)
            if prev_best is None or eff_rank < prev_best:
                best_eff_rank[item_id] = eff_rank

    ordered = sorted(
        scores.items(),
        key=lambda pair: (-pair[1], best_eff_rank.get(pair[0], 1e9), pair[0]),
    )
    return [(item_id, round(score, 8)) for item_id, score in ordered]


def fuse_scored_channels(
    scored_channels: Mapping[str, Sequence[tuple[float, str]]],
    *,
    weights: Mapping[str, float] | None = None,
    k: float = DEFAULT_RRF_K,
) -> list[tuple[str, float]]:
    """Sort each (score, id) channel descending and fuse with rank_space_rrf."""
    ranked: dict[str, list[str]] = {}
    for name, entries in scored_channels.items():
        sorted_entries = sorted(
            (
                (float(score), str(item_id))
                for score, item_id in entries
                if str(item_id) and math.isfinite(float(score))
            ),
            key=lambda pair: (-pair[0], pair[1]),
        )
        ranked[name] = [item_id for _, item_id in sorted_entries]
    return rank_space_rrf(ranked, weights=weights, k=k)
