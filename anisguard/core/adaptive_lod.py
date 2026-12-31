#!/usr/bin/env python3
"""Adaptive Level-of-Detail (LOD) startup context builder for AnisGuard.

Combines five compact, deterministic context-engineering mechanisms:
1. Stable static prefix (Genesis + active Core facts) placed at the top with
   append-only episodic rows below (no closing footer) for prompt-cache prefix
   stability.
2. Bi-temporal active filtering: excludes entries explicitly marked superseded
   or inactive from startup context.
3. ACT-R power-law activation ranking with a protected recency head so
   repeatedly reinforced architectural truths climb back into view without
   displacing the latest milestones.
4. Lossless 3-tier LOD degradation (LOD-2 full -> LOD-1 causal -> LOD-0 index)
   with fair water-filling row handles and binary-search prefix fitting so no
   entry is ever sliced mid-sentence.
5. Prompt-salient tail expansion and delta-only session snapshots so unchanged
   subsequent invocations emit zero redundant bytes.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import subprocess
import sys
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping

DEFAULT_LOD_BUDGET_BYTES = 10_240
DEFAULT_LOD_DELTA_BUDGET_BYTES = 12_288
MIN_LOD_BUDGET_BYTES = 1_024
MAX_LOD_BUDGET_BYTES = 32_768
MAX_PROMPT_DELTA_BYTES = 2_560
MAX_NATIVE_DELTA_BYTES = 4_600
MAX_NATIVE_DELTA_TIMEOUT_S = 12.0
MAX_BACKPACK_BYTES = 520
MAX_GLOBAL_BOOTSTRAP_BYTES = 420
MAX_READ_FILE_BYTES = 256 * 1024
ACT_R_DECAY = 0.5
ACT_R_ALPHA = 1.0
CAUSAL_SURPRISE_BONUS = 0.25
_TRUTHY_ENV_VALUES = frozenset({"1", "true", "yes", "on"})

_CASUAL_PHRASE = (
    r"(?:ok(?:ay)?|yes|yep|yeah|no|nope|thanks|thank you|thx|cool|great|"
    r"awesome|nice|sweet|perfect|all good|looks good|looks great|sounds good|"
    r"go ahead|continue|proceed|let'?s go|do it|approved|hi|hello|hey|morning|"
    r"good morning|got it|makes sense|see you tomorrow|see you later|"
    r"see you soon|see you|catch you later|bye|goodnight|take care|cheers)"
)
_CASUAL_PROMPT_RE = re.compile(
    rf"^\s*{_CASUAL_PHRASE}(?:[\s,!.-]+{_CASUAL_PHRASE}){{0,4}}[.!?\s]*$",
    re.IGNORECASE,
)
_CAMEL_CASE_RE = re.compile(r"\b[a-z]+[A-Z][a-zA-Z0-9]*\b")
_TECHNICAL_CUE_RE = re.compile(
    r"(?:[a-z0-9_]+\.[a-z]{1,4}\b|/[a-z0-9_.-]+|[a-z]+_[a-z]+|"
    r"\b(?:fix|bug|error|fail|crash|test|build|compile|refactor|implement|wire|"
    r"hook|mcp|hela|pdgd|flyhash|sourcelens|api|ipc|css|sql|sqlite|json|yaml|"
    r"diff|git|commit|runtime|timeout|latency|memory|cache|socket|port|tunnel|"
    r"rate.?limit|cycler|soak|scanner|audit|schema|config|parser|index)\b)",
    re.IGNORECASE,
)

_STOP_WORDS = frozenset(
    {
        "the",
        "and",
        "for",
        "that",
        "this",
        "with",
        "from",
        "have",
        "what",
        "when",
        "where",
        "which",
        "about",
        "into",
        "your",
        "their",
        "there",
        "would",
        "could",
        "should",
        "been",
        "were",
        "will",
        "just",
        "also",
        "more",
        "some",
        "than",
        "then",
        "them",
        "they",
        "only",
        "make",
        "need",
        "want",
        "like",
        "does",
        "done",
        "file",
        "files",
        "code",
        "work",
        "repo",
    }
)
_TOKEN_RE = re.compile(r"[a-z0-9_./-]{3,}")
_EPISODE_HEADER_RE = re.compile(r"^###\s+Episode\s+(.+?)\s*$")
_FIELD_RE = re.compile(r"^-\s+([A-Za-z0-9_-]+):\s*(.*)$")
_PREAMBLE_EPISODE_RE = re.compile(rb"(?m)^###\s+Episode\b")
_PREAMBLE_H3_RE = re.compile(rb"(?m)^###\s+")
_TAIL_ALIGN_EPISODE_RE = re.compile(rb"\r?\n(?=###\s+Episode\b)")
_TAIL_ALIGN_H3_RE = re.compile(rb"\r?\n(?=###\s+)")
_SECTION_SPLIT_RE = re.compile(r"(?m)^(?=###\s+)")
_UNTRUSTED_PLAN_TAG_RE = re.compile(
    r"<(untrusted_evidence_selection|untrusted_query_decomposition|untrusted_evidence_gap_plan)>.*?</\1>\s*",
    re.DOTALL,
)
_UNTRUSTED_WORKSPACE_TAG_RE = re.compile(r"</?untrusted_workspace_data>\s*")
_RETRIEVAL_POLICY_FOOTER_RE = re.compile(r"\n?\[Retrieval policy:[^\]]*\]\s*$")
_EVIDENCE_SPLIT_RE = re.compile(r"(?m)^(?=###\s+Evidence:)")
_EPOCH_UTC = datetime(1970, 1, 1, tzinfo=timezone.utc)


@dataclass(frozen=True)
class EpisodeRecord:
    """Structured episodic checkpoint parsed from episodic_memory.md."""

    header_ts: str
    observed_at: str
    kind: str
    summary: str
    evidence: str = ""
    confidence: str = ""
    temporal_status: str = "active"
    next_step: str = ""
    anchor_paths: tuple[str, ...] = ()
    verify_cmd: str = ""
    why_root_cause: str = ""
    rejected_paths: str = ""
    owner_intent: str = ""
    open_micro_threads: str = ""
    reinforced_dates: tuple[str, ...] = ()
    record_id: str = ""
    superseded_by: str = ""
    supersedes: tuple[str, ...] = ()
    valid_until: str = ""
    git_branch: str = ""
    git_head: str = ""
    order_index: int = 0
    observed_dt: datetime | None = field(default=None, compare=False, repr=False)
    valid_until_dt: datetime | None = field(default=None, compare=False, repr=False)

    def is_active_at(self, ref_now: datetime) -> bool:
        if self.temporal_status.strip().lower() in {
            "superseded",
            "inactive",
            "retired",
            "archived",
            "expired",
        }:
            return False
        if self.superseded_by.strip():
            return False
        if self.valid_until_dt is not None and self.valid_until_dt < ref_now:
            return False
        return True

    @property
    def is_active(self) -> bool:
        return self.is_active_at(datetime.now(timezone.utc))

    @property
    def has_causal_surprise(self) -> bool:
        return bool(
            self.why_root_cause
            or self.rejected_paths
            or self.owner_intent
            or self.open_micro_threads
        )

    @property
    def short_date(self) -> str:
        raw = self.observed_at or self.header_ts
        return raw[:10] if len(raw) >= 10 else raw


@dataclass(frozen=True)
class AdaptiveLodResult:
    """Rendered Adaptive LOD context with byte accounting and cache hashes."""

    packet: str
    budget_bytes: int
    used_bytes: int
    static_sha256: str
    timeline_sha256: str
    delta_sha256: str
    mode: str
    lod_profile: dict[str, int] = field(default_factory=dict)
    unchanged: bool = False
    episode_sigs: tuple[str, ...] = ()


def _is_truthy_env(name: str) -> bool:
    return os.environ.get(name, "").strip().lower() in _TRUTHY_ENV_VALUES


def _read_bounded_bytes(
    path: Path, max_bytes: int = MAX_READ_FILE_BYTES
) -> bytes | None:
    if path.is_symlink():
        sys.stderr.write(f"[adaptive_lod] refusing symlinked file {path}\n")
        return None
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
    try:
        fd = os.open(path, flags)
    except FileNotFoundError:
        # silent-fallback-allow: optional memory or config file may not exist on fresh repos
        return None
    except OSError as exc:
        sys.stderr.write(f"[adaptive_lod] could not read {path}: {exc}\n")
        return None
    try:
        with os.fdopen(fd, "rb") as stream:
            raw = stream.read(max_bytes + 1)
    except OSError as exc:
        sys.stderr.write(f"[adaptive_lod] could not read {path}: {exc}\n")
        return None
    if len(raw) > max_bytes:
        raw = raw[:max_bytes]
    return raw


def _read_bounded_text(path: Path, max_bytes: int = MAX_READ_FILE_BYTES) -> str:
    raw = _read_bounded_bytes(path, max_bytes)
    if raw is None:
        return ""
    return raw.decode("utf-8", errors="replace")


def load_shield_config_with_raw(
    repo: Path,
) -> tuple[dict[str, Any], bytes | None]:
    """Load .agents/shield_config.json once per turn with explicit error warnings."""
    cfg_path = repo / ".agents" / "shield_config.json"
    raw = _read_bounded_bytes(cfg_path, 64 * 1024)
    if raw is None or not raw:
        return {}, raw
    try:
        decoded = raw.decode("utf-8")
        parsed = json.loads(decoded)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        sys.stderr.write(f"[adaptive_lod] invalid shield_config.json: {exc}\n")
        return {}, raw
    if not isinstance(parsed, dict):
        sys.stderr.write(
            "[adaptive_lod] invalid shield_config.json: root must be a JSON object\n"
        )
        return {}, raw
    return parsed, raw


def load_shield_config(repo: Path) -> dict[str, Any]:
    """Load .agents/shield_config.json as a validated dict (empty dict when absent/invalid)."""
    cfg_obj, _ = load_shield_config_with_raw(repo)
    return cfg_obj


def _extract_markdown_preamble(head_raw: bytes) -> bytes:
    """Extract top header/compacted preamble up to the first episode or section heading."""
    m_ep = _PREAMBLE_EPISODE_RE.search(head_raw)
    if m_ep:
        return head_raw[: m_ep.start()].rstrip(b"\r\n")
    m_h3 = _PREAMBLE_H3_RE.search(head_raw)
    if m_h3:
        return head_raw[: m_h3.start()].rstrip(b"\r\n") if m_h3.start() > 0 else b""
    last_nl = head_raw.rfind(b"\n")
    return head_raw[:last_nl].rstrip(b"\r\n") if last_nl >= 0 else b""


def _align_markdown_tail(tail_raw: bytes, *, had_prefix_cut: bool) -> bytes:
    """Align a seeked tail chunk to the first complete episode/section/line boundary."""
    if not had_prefix_cut:
        return tail_raw
    m_ep = _TAIL_ALIGN_EPISODE_RE.search(tail_raw)
    if m_ep:
        return tail_raw[m_ep.end() :]
    m_h3 = _TAIL_ALIGN_H3_RE.search(tail_raw)
    if m_h3:
        return tail_raw[m_h3.end() :]
    first_nl = tail_raw.find(b"\n")
    if first_nl >= 0:
        return tail_raw[first_nl + 1 :]
    # Single oversized line with no newline: drop the 1-byte peek and partial UTF-8 lead bytes.
    trimmed = tail_raw[1:]
    idx = 0
    while idx < len(trimmed) and (trimmed[idx] & 0xC0) == 0x80:
        idx += 1
    return trimmed[idx:]


def read_bounded_markdown_tail(
    path: Path,
    max_bytes: int = MAX_READ_FILE_BYTES,
    *,
    prefix_cap: int = 8192,
) -> str:
    """Read an append-only markdown tier keeping its top preamble AND newest tail blocks.

    When file_size <= max_bytes, reads the full file verbatim. When larger, keeps up
    to prefix_cap (capped at max_bytes // 8) of top preamble/header plus the bounded
    tail aligned cleanly to an episode/heading/newline boundary so newest episodes
    are never front-truncated away.
    """
    if max_bytes <= 0:
        return ""
    if path.is_symlink():
        sys.stderr.write(f"[adaptive_lod] refusing symlinked markdown file {path}\n")
        return ""
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
    try:
        fd = os.open(path, flags)
    except FileNotFoundError:
        # silent-fallback-allow: optional memory tier file may not exist on fresh repos
        return ""
    except OSError as exc:
        sys.stderr.write(f"[adaptive_lod] could not read {path}: {exc}\n")
        return ""

    try:
        with os.fdopen(fd, "rb") as stream:
            stream.seek(0, os.SEEK_END)
            file_size = stream.tell()
            if file_size <= max_bytes:
                stream.seek(0)
                return stream.read(max_bytes).decode("utf-8", errors="replace")

            eff_prefix_cap = min(prefix_cap, max(0, max_bytes // 8))
            stream.seek(0)
            head_raw = stream.read(eff_prefix_cap) if eff_prefix_cap > 0 else b""
            preamble = _extract_markdown_preamble(head_raw)
            sep = b"\n\n" if preamble else b""
            tail_budget = max_bytes - len(preamble) - len(sep)
            if tail_budget <= 0:
                return preamble[:max_bytes].decode("utf-8", errors="replace")

            tail_start = max(len(preamble), file_size - tail_budget)
            seek_pos = tail_start - 1 if tail_start > 0 else 0
            stream.seek(seek_pos)
            raw_tail = stream.read(tail_budget + (1 if tail_start > 0 else 0))
            aligned = _align_markdown_tail(raw_tail, had_prefix_cut=(tail_start > 0))
            if len(aligned) > tail_budget:
                aligned = aligned[-tail_budget:]
            return (preamble + sep + aligned).decode("utf-8", errors="replace")
    except OSError as exc:
        sys.stderr.write(f"[adaptive_lod] error reading tail of {path}: {exc}\n")
        return ""


def _parse_iso_timestamp(value: str) -> datetime | None:
    text = value.strip()
    if not text:
        return None
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        # silent-fallback-allow: legacy episode header may contain non-ISO label text
        return None
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _age_days_from_dt(parsed: datetime | None, now: datetime) -> float:
    if parsed is None:
        return 30.0
    delta_days = (now - parsed).total_seconds() / 86_400.0
    return max(1.0, delta_days)


def _age_days(timestamp_text: str, now: datetime) -> float:
    return _age_days_from_dt(_parse_iso_timestamp(timestamp_text), now)


def _cached_parse_iso(
    timestamp_text: str, ts_cache: dict[str, datetime | None]
) -> datetime | None:
    if timestamp_text in ts_cache:
        return ts_cache[timestamp_text]
    parsed = _parse_iso_timestamp(timestamp_text)
    ts_cache[timestamp_text] = parsed
    return parsed


def _record_observed_dt(
    rec: EpisodeRecord, ts_cache: dict[str, datetime | None]
) -> datetime | None:
    if rec.observed_dt is not None:
        ts_cache.setdefault(rec.observed_at, rec.observed_dt)
        return rec.observed_dt
    return _cached_parse_iso(rec.observed_at, ts_cache)


def _safe_decay(decay: float) -> float:
    if not isinstance(decay, (int, float)) or isinstance(decay, bool):
        return ACT_R_DECAY
    val = float(decay)
    if not math.isfinite(val) or val <= 0.0:
        return ACT_R_DECAY
    return min(5.0, val)


def _age_term(
    timestamp_text: str,
    ref_now: datetime,
    ts_cache: dict[str, datetime | None],
    age_term_cache: dict[str, float],
    decay: float = ACT_R_DECAY,
) -> float:
    cached = age_term_cache.get(timestamp_text)
    if cached is not None:
        return cached
    eff_decay = _safe_decay(decay)
    term = _age_days_from_dt(_cached_parse_iso(timestamp_text, ts_cache), ref_now) ** (
        -eff_decay
    )
    age_term_cache[timestamp_text] = term
    return term


def parse_episodic_records(text: str) -> list[EpisodeRecord]:
    """Parse markdown episode blocks, preserving causal compaction-loss fields."""
    if not text.strip():
        return []
    records: list[EpisodeRecord] = []
    current_header: str | None = None
    fields: dict[str, str] = {}

    def flush() -> None:
        if current_header is None:
            return
        summary = fields.get("summary", "").strip()
        if not summary:
            return
        anchors_raw = fields.get("anchor-paths", "")
        anchors = tuple(part.strip() for part in anchors_raw.split(",") if part.strip())
        reinforced_raw = fields.get("reinforced-at", "")
        reinforced = tuple(
            part.strip() for part in reinforced_raw.split(",") if part.strip()
        )
        observed_at = fields.get("observed-at", current_header).strip()
        superseded_by = (
            fields.get("superseded-by")
            or fields.get("contradicted-by")
            or fields.get("replacement-id")
            or ""
        ).strip()
        supersedes_raw = fields.get("supersedes", "")
        supersedes = tuple(
            part.strip() for part in supersedes_raw.split(",") if part.strip()
        )
        valid_until = (
            fields.get("valid-until")
            or fields.get("valid_until")
            or fields.get("invalid-at")
            or fields.get("invalid_at")
            or ""
        ).strip()
        observed_at = (
            fields.get("observed-at")
            or fields.get("valid-at")
            or fields.get("valid_at")
            or current_header
        ).strip()
        record_id = (fields.get("record-id") or fields.get("memory-id") or "").strip()
        records.append(
            EpisodeRecord(
                header_ts=current_header,
                observed_at=observed_at,
                kind=fields.get("kind", "note").strip(),
                summary=summary,
                evidence=fields.get("evidence", "").strip(),
                confidence=fields.get("confidence", "").strip(),
                temporal_status=fields.get("temporal-status", "active").strip(),
                next_step=fields.get("next-step", "").strip(),
                anchor_paths=anchors,
                verify_cmd=fields.get("verify-cmd", "").strip(),
                why_root_cause=fields.get("why-root-cause", "").strip(),
                rejected_paths=fields.get("rejected-paths", "").strip(),
                owner_intent=fields.get("owner-intent", "").strip(),
                open_micro_threads=fields.get("open-micro-threads", "").strip(),
                reinforced_dates=reinforced,
                record_id=record_id,
                superseded_by=superseded_by,
                supersedes=supersedes,
                valid_until=valid_until,
                git_branch=fields.get("git-branch", "").strip(),
                git_head=fields.get("git-head", "").strip(),
                order_index=len(records),
                observed_dt=_parse_iso_timestamp(observed_at) if observed_at else None,
                valid_until_dt=(
                    _parse_iso_timestamp(valid_until) if valid_until else None
                ),
            )
        )

    for raw_line in text.splitlines():
        line = raw_line.strip()
        match = _EPISODE_HEADER_RE.match(line)
        if match:
            flush()
            current_header = match.group(1).strip()
            fields = {}
            continue
        if current_header is None:
            continue
        fmatch = _FIELD_RE.match(line)
        if fmatch:
            fields[fmatch.group(1).strip().lower()] = fmatch.group(2).strip()
    flush()
    return records


def _trim_clean_clause(text: str, max_chars: int) -> str:
    """Trim markdown text cleanly on a word boundary and keep inline backticks balanced."""
    cleaned = text.strip()
    if len(cleaned) <= max_chars:
        return cleaned
    budget = max(16, max_chars - 3)
    cut = cleaned[:budget]
    # Prefer cutting at a sentence/clause boundary or last whitespace rather than mid-word.
    split_pos = max(cut.rfind(". "), cut.rfind("; "), cut.rfind(" "))
    if split_pos >= budget // 2:
        cut = cut[:split_pos].rstrip(" ,;:-(")
    else:
        cut = cut.rstrip(" ,;:-(")
    if cut.count("`") % 2 == 1:
        # Close or drop the dangling unclosed inline code span cleanly.
        last_tick = cut.rfind("`")
        if last_tick >= budget // 2:
            cut = cut[:last_tick].rstrip(" ,;:-(")
        else:
            cut = f"{cut}`"
    return f"{cut}..."


def _filter_active_block_lines(block: str, *, compact: bool) -> list[str]:
    lower = block.lower()
    if (
        "temporal-status: superseded" in lower
        or "temporal-status: inactive" in lower
        or "temporal-status: retired" in lower
    ):
        return []
    kept: list[str] = []
    for raw_line in block.splitlines():
        line = raw_line.strip()
        if not line or line.startswith(("<!--", "# ", "## ")) or line == "---":
            continue
        if line.lower().startswith(
            (
                "- source:",
                "- observed-at:",
                "- temporal-status:",
                "- confidence:",
                "- record-id:",
            )
        ):
            continue
        if not compact:
            kept.append(line)
        elif line.startswith("### "):
            kept.append(_trim_clean_clause(line[4:], 140))
        elif line.startswith("- "):
            kept.append(_trim_clean_clause(line, 180))
    return kept


def _extract_active_markdown_lines(text: str, *, compact: bool = False) -> list[str]:
    """Filter out superseded/inactive blocks and verbose dividers from static tiers."""
    if not text.strip():
        return []
    kept_lines: list[str] = []
    for block in _SECTION_SPLIT_RE.split(text):
        kept_lines.extend(_filter_active_block_lines(block, compact=compact))
    return kept_lines


def _episode_activation(
    rec: EpisodeRecord,
    ref_now: datetime,
    anchor_terms: dict[str, list[tuple[str, float]]],
    alpha: float,
    *,
    decay: float = ACT_R_DECAY,
    ts_cache: dict[str, datetime | None] | None = None,
    age_term_cache: dict[str, float] | None = None,
) -> float:
    local_ts = ts_cache if ts_cache is not None else {}
    local_ages = age_term_cache if age_term_cache is not None else {}
    eff_decay = _safe_decay(decay)
    eff_alpha = (
        float(alpha)
        if isinstance(alpha, (int, float))
        and not isinstance(alpha, bool)
        and math.isfinite(float(alpha))
        and float(alpha) >= 0.0
        else 0.0
    )
    created_term = local_ages.get(rec.observed_at)
    if created_term is None:
        obs_dt = _record_observed_dt(rec, local_ts)
        created_term = _age_days_from_dt(obs_dt, ref_now) ** (-eff_decay)
        local_ages[rec.observed_at] = created_term
    reinforcement_sum = 0.0
    seen_days: set[str] = {rec.short_date}
    for rdate in rec.reinforced_dates:
        day = rdate[:10]
        if day and day not in seen_days:
            seen_days.add(day)
            reinforcement_sum += _age_term(
                rdate, ref_now, local_ts, local_ages, decay=eff_decay
            )
    for anchor in rec.anchor_paths:
        for co_day, co_term in anchor_terms.get(anchor, ()):
            if co_day and co_day not in seen_days:
                seen_days.add(co_day)
                reinforcement_sum += 0.5 * co_term
    score = math.log(1.0 + created_term + eff_alpha * reinforcement_sum)
    if rec.has_causal_surprise:
        score += CAUSAL_SURPRISE_BONUS
    return score


_RESOLUTION_CUE_RE = re.compile(
    r"\b(?:fixed\s+all|resolved\s+all|fixed|resolved|shipped|cleared|repaired|closed)\b",
    re.I,
)
_DISCOVERY_OPEN_CUE_RE = re.compile(
    r"\b(?:exposed|open\s+bugs|unfixed|hidden\s+under|critical\s*\+?\s*\d*\s*high\s+bugs)\b",
    re.I,
)
_DEFECT_COUNT_SIG_RE = re.compile(r"\b(\d+)\s+(?:critical|high|p0|p1|severe)\b", re.I)


def _is_discovery_superseded(
    rec: EpisodeRecord,
    dt: datetime,
    idx: int,
    kept: list[tuple[datetime, int, EpisodeRecord]],
) -> bool:
    is_discovery = rec.kind.strip().lower() == "discovery" or bool(
        _DISCOVERY_OPEN_CUE_RE.search(rec.summary)
    )
    if not is_discovery:
        return False
    old_anchors = {a.strip().lower() for a in rec.anchor_paths if a.strip()}
    old_counts = set(_DEFECT_COUNT_SIG_RE.findall(rec.summary))
    old_tokens = _tokenize_salient(rec.summary)
    for newer_dt, newer_idx, newer in kept:
        if (newer_dt, newer_idx) <= (dt, idx):
            continue
        if newer.kind.strip().lower() not in {"fix", "handoff", "decision"}:
            continue
        if not _RESOLUTION_CUE_RE.search(newer.summary):
            continue
        new_anchors = {a.strip().lower() for a in newer.anchor_paths if a.strip()}
        shared_anchors = old_anchors & new_anchors
        shared_counts = old_counts & set(_DEFECT_COUNT_SIG_RE.findall(newer.summary))
        shared_tokens = old_tokens & _tokenize_salient(newer.summary)
        if (shared_counts and (shared_anchors or len(shared_tokens) >= 3)) or (
            len(shared_anchors) >= 2
            and (
                len(shared_anchors) >= max(2, len(old_anchors) // 2)
                or len(shared_tokens) >= 4
            )
        ):
            return True
    return False


def _filter_superseded_episodes(
    records: list[EpisodeRecord],
    ref_now: datetime,
    ts_cache: dict[str, datetime | None] | None = None,
) -> list[EpisodeRecord]:
    """Exclude bi-temporally inactive, explicitly superseded, and resolved discovery episodes."""
    local_ts = ts_cache if ts_cache is not None else {}
    active = [rec for rec in records if rec.is_active_at(ref_now)]
    if len(active) <= 1:
        return active
    ordered = sorted(
        (
            (_record_observed_dt(rec, local_ts) or _EPOCH_UTC, rec.order_index, rec)
            for rec in active
        ),
        key=lambda item: (item[0], item[1]),
        reverse=True,
    )
    explicitly_superseded = {
        ref.strip().lower() for _, _, rec in ordered for ref in rec.supersedes
    }
    kept: list[tuple[datetime, int, EpisodeRecord]] = []
    for dt, idx, rec in ordered:
        ids = {
            v.strip().lower()
            for v in (rec.header_ts, rec.observed_at, rec.record_id)
            if v and v.strip()
        }
        if (ids & explicitly_superseded) or _is_discovery_superseded(
            rec, dt, idx, kept
        ):
            continue
        kept.append((dt, idx, rec))
    return [rec for _, _, rec in kept]


_GIT_REF_SAFE_RE = re.compile(r"^[A-Za-z0-9._/-]{1,80}$")
_GIT_HEX_RE = re.compile(r"^[0-9a-fA-F]{7,40}$")
_DEFAULT_TRUNK_BRANCHES = frozenset({"main", "master"})


def _resolve_git_dirs(repo: Path) -> tuple[Path | None, Path | None]:
    dot_git = repo / ".git"
    if dot_git.is_symlink():
        return None, None
    if dot_git.is_dir():
        return dot_git, dot_git
    if not dot_git.is_file():
        return None, None
    raw = _read_bounded_text(dot_git, 4096).strip()
    if not raw.startswith("gitdir:"):
        return None, None
    target = raw[7:].strip()
    if not target:
        return None, None
    git_dir = Path(target)
    if not git_dir.is_absolute():
        git_dir = (repo / git_dir).resolve()
    common_dir = git_dir
    common_raw = _read_bounded_text(git_dir / "commondir", 4096).strip()
    if common_raw:
        cpath = Path(common_raw)
        common_dir = cpath if cpath.is_absolute() else (git_dir / cpath).resolve()
    return git_dir, common_dir


def _resolve_git_ref_sha(git_dir: Path, common_dir: Path, ref_name: str) -> str:
    if not ref_name or ".." in ref_name:
        return ""
    for base in (git_dir, common_dir):
        val = _read_bounded_text(base / ref_name, 256).strip()
        if _GIT_HEX_RE.match(val):
            return val[:7].lower()
    packed = _read_bounded_text(common_dir / "packed-refs", 256 * 1024)
    for line in packed.splitlines():
        if not line or line.startswith(("#", "^")):
            continue
        parts = line.split(" ", 1)
        if (
            len(parts) == 2
            and parts[1].strip() == ref_name
            and _GIT_HEX_RE.match(parts[0])
        ):
            return parts[0][:7].lower()
    return ""


def _read_git_branch_and_head(repo: Path) -> tuple[str, str]:
    git_dir, common_dir = _resolve_git_dirs(repo)
    if git_dir is None or common_dir is None:
        return "", ""
    head_raw = _read_bounded_text(git_dir / "HEAD", 4096).strip()
    if not head_raw:
        return "", ""
    if head_raw.startswith("ref:"):
        ref_name = head_raw[4:].strip()
        branch = (
            ref_name.removeprefix("refs/heads/")
            if ref_name.startswith("refs/heads/")
            else ref_name
        )
        if not _GIT_REF_SAFE_RE.match(branch) or ".." in branch:
            return "", ""
        return branch, _resolve_git_ref_sha(git_dir, common_dir, ref_name)
    if _GIT_HEX_RE.match(head_raw):
        return "detached", head_raw[:7].lower()
    return "", ""


def _resolve_git_branch_context(
    repo: Path, cfg_obj: Mapping[str, Any] | None = None
) -> dict[str, Any]:
    """Read active branch, HEAD SHA, and bounded ancestor SHA set for branch-aware precedence."""
    branch, head = _read_git_branch_and_head(repo)
    trunks = set(_DEFAULT_TRUNK_BRANCHES)
    if isinstance(cfg_obj, Mapping):
        primary = str(cfg_obj.get("primary_branch") or "").strip()
        if primary and _GIT_REF_SAFE_RE.match(primary):
            trunks.add(primary)
    ancestors: set[str] = set()
    if head:
        ancestors.add(head[:7].lower())
        try:
            proc = subprocess.run(
                [
                    "git",
                    "-C",
                    str(repo),
                    "rev-list",
                    "--max-count=300",
                    "--abbrev-commit",
                    "--abbrev=7",
                    "HEAD",
                ],
                capture_output=True,
                text=True,
                timeout=0.8,
                check=False,
            )
            if proc.returncode == 0:
                for ln in proc.stdout.splitlines():
                    tok = ln.strip().lower()
                    if len(tok) >= 7:
                        ancestors.add(tok[:7])
        except (OSError, subprocess.SubprocessError):
            pass
    return {
        "branch": branch,
        "head": head,
        "ancestors": frozenset(ancestors),
        "trunk_branches": frozenset(trunks),
    }


def _episode_branch_tier(
    rec: EpisodeRecord, branch_ctx: Mapping[str, Any] | None
) -> str:
    """Classify an episode as 'active', 'inherited', or 'diverged' relative to current HEAD."""
    if not branch_ctx or not rec.git_branch:
        return "inherited"
    cur_branch = str(branch_ctx.get("branch") or "")
    if cur_branch and cur_branch != "detached" and rec.git_branch == cur_branch:
        return "active"
    ancestors = branch_ctx.get("ancestors") or frozenset()
    if rec.git_head and rec.git_head[:7].lower() in ancestors:
        return "inherited"
    trunks = branch_ctx.get("trunk_branches") or _DEFAULT_TRUNK_BRANCHES
    if rec.git_branch in trunks:
        return "inherited"
    return "diverged"


def _branch_tier_multiplier(tier: str) -> float:
    if tier == "active":
        return 1.35
    if tier == "diverged":
        return 0.45
    return 1.0


def _format_branch_tag(rec: EpisodeRecord, branch_ctx: Mapping[str, Any] | None) -> str:
    if not rec.git_branch:
        return ""
    tier = _episode_branch_tier(rec, branch_ctx)
    cur_branch = str((branch_ctx or {}).get("branch") or "")
    if tier == "diverged":
        return f" [other-branch:{rec.git_branch}]"
    if cur_branch and rec.git_branch != cur_branch:
        return f" [from:{rec.git_branch}]"
    return f" [{rec.git_branch}]"


def rank_episodes_act_r(
    records: list[EpisodeRecord],
    *,
    limit: int = 12,
    alpha: float = ACT_R_ALPHA,
    decay: float = ACT_R_DECAY,
    now: datetime | None = None,
    branch_ctx: Mapping[str, Any] | None = None,
) -> list[EpisodeRecord]:
    """Rank active episodes using ACT-R power-law activation with a recency head.

    - Excludes superseded/inactive/expired episodes and discovery episodes
      already resolved by a newer active fix/handoff (bi-temporal filter).
    - Protects the newest ceil(limit / 4) episodes (prioritizing the active git
      branch when branch provenance is present so trunk volume never drowns out
      active-branch decisions).
    - Scores older episodes by ln(1 + age_created^-d + alpha * sum(age_r^-d))
      plus a causal-surprise bonus, weighted by branch tier (active > inherited >
      diverged).
    - Returns selected episodes ordered newest-first for append-only rendering.
    """
    ref_now = now or datetime.now(timezone.utc)
    ts_cache: dict[str, datetime | None] = {}
    active = _filter_superseded_episodes(records, ref_now, ts_cache)
    if not active or limit <= 0:
        return []

    # Parse each record's observed_at once before sorting & scoring.
    ordered_pairs = sorted(
        (
            (_record_observed_dt(rec, ts_cache) or _EPOCH_UTC, rec.order_index, rec)
            for rec in active
        ),
        key=lambda item: (item[0], item[1]),
        reverse=True,
    )
    if len(ordered_pairs) <= limit:
        return [rec for _, _, rec in ordered_pairs]

    # Precompute cross-episode reinforcement day terms once per episode.
    age_term_cache: dict[str, float] = {}
    anchor_terms: dict[str, list[tuple[str, float]]] = {}
    safe_decay = _safe_decay(decay)
    for _, _, rec in ordered_pairs:
        rec_term = age_term_cache.get(rec.observed_at)
        if rec_term is None:
            rec_term = _age_days_from_dt(
                _record_observed_dt(rec, ts_cache), ref_now
            ) ** (-safe_decay)
            age_term_cache[rec.observed_at] = rec_term
        for anchor in rec.anchor_paths:
            anchor_terms.setdefault(anchor, []).append((rec.observed_at[:10], rec_term))

    head_count = min(limit, max(1, math.ceil(limit / 4)))
    if branch_ctx and branch_ctx.get("branch"):
        active_branch_pairs = [
            p
            for p in ordered_pairs
            if _episode_branch_tier(p[2], branch_ctx) == "active"
        ]
        other_pairs = [
            p
            for p in ordered_pairs
            if _episode_branch_tier(p[2], branch_ctx) != "active"
        ]
        head = active_branch_pairs[:head_count]
        if len(head) < head_count:
            head.extend(other_pairs[: head_count - len(head)])
        head_keys = {(p[0], p[1]) for p in head}
        tail = [p for p in ordered_pairs if (p[0], p[1]) not in head_keys]
    else:
        head = ordered_pairs[:head_count]
        tail = ordered_pairs[head_count:]

    scored_tail = sorted(
        enumerate(tail),
        key=lambda pair: (
            _episode_activation(
                pair[1][2],
                ref_now,
                anchor_terms,
                alpha,
                decay=decay,
                ts_cache=ts_cache,
                age_term_cache=age_term_cache,
            )
            * _branch_tier_multiplier(_episode_branch_tier(pair[1][2], branch_ctx)),
            -pair[0],
        ),
        reverse=True,
    )
    chosen = list(head) + [pair[1] for pair in scored_tail[: limit - head_count]]
    chosen.sort(key=lambda item: (item[0], item[1]), reverse=True)
    return [rec for _, _, rec in chosen]


def _format_episode(
    rec: EpisodeRecord,
    lod: int,
    branch_ctx: Mapping[str, Any] | None = None,
) -> str:
    """Render one episode cleanly at LOD 0 (1-line), LOD 1 (causal), or LOD 2 (full)."""
    branch_tag = _format_branch_tag(rec, branch_ctx)
    anchors_tag = f" [{', '.join(rec.anchor_paths[:3])}]" if rec.anchor_paths else ""
    if lod <= 0:
        headline = rec.summary
        if len(headline) > 150:
            headline = headline[:147].rstrip() + "..."
        return f"- {rec.short_date} | {rec.kind}{branch_tag} | {headline}{anchors_tag}"

    lines = [
        f"- {rec.short_date} | {rec.kind}{branch_tag} | {rec.summary}{anchors_tag}"
    ]
    fields = [
        ("why", rec.why_root_cause),
        ("rejected", rec.rejected_paths),
        ("owner_intent", rec.owner_intent),
        ("open_threads", rec.open_micro_threads),
        ("next", rec.next_step),
    ]
    if lod >= 2:
        fields.extend((("evidence", rec.evidence), ("verify", rec.verify_cmd)))
    for label, value in fields:
        if value:
            lines.append(f"  {label}: {value}")
    return "\n".join(lines)


def _pack_tight_lod0_rows(
    records: list[EpisodeRecord], prefixes: list[str], byte_budget: int
) -> list[str]:
    rows: list[str] = []
    used = 0
    for rec, prefix in zip(records, prefixes):
        line = f"{prefix}{rec.summary[:40]}"
        need = len((line + "\n").encode("utf-8"))
        if used + need > byte_budget:
            break
        rows.append(line)
        used += need
    return rows


def waterfill_lod0_rows(records: list[EpisodeRecord], byte_budget: int) -> list[str]:
    """Fair water-filling for LOD-0 timeline rows so every entry retains its handle.

    Reserves compact date|kind handles first, then allocates description space
    round-robin across rows so a single verbose episode never starves others.
    """
    if not records or byte_budget <= 0:
        return []
    prefixes = [f"- {rec.short_date} | {rec.kind} | " for rec in records]
    base_bytes = sum(len((p + "\n").encode("utf-8")) for p in prefixes)
    if base_bytes >= byte_budget:
        return _pack_tight_lod0_rows(records, prefixes, byte_budget)

    remaining = byte_budget - base_bytes
    summaries = [rec.summary for rec in records]
    alloc = [0] * len(records)
    active = list(range(len(records)))
    while active and remaining > 0:
        next_active: list[int] = []
        for idx in active:
            if alloc[idx] >= len(summaries[idx]):
                continue
            ch = summaries[idx][alloc[idx]]
            ch_bytes = len(ch.encode("utf-8"))
            if ch_bytes <= remaining:
                alloc[idx] += 1
                remaining -= ch_bytes
                if alloc[idx] < len(summaries[idx]):
                    next_active.append(idx)
        active = next_active

    rows = []
    for rec, prefix, chars in zip(records, prefixes, alloc):
        snippet = rec.summary[:chars]
        if chars < len(rec.summary) and len(snippet) > 3:
            snippet = snippet[:-3].rstrip() + "..."
        rows.append(f"{prefix}{snippet}")
    return rows


def _build_compact_backpack(repo: Path, max_bytes: int = MAX_BACKPACK_BYTES) -> str:
    """Build a compact capability summary so Turn-1 LOD keeps full briefcase awareness."""
    try:
        from anisguard.core import capability_backpack as _cb
    except ImportError:
        # silent-fallback-allow: optional module in isolated test fixtures
        return ""
    try:
        card = _cb.capability_backpack(str(repo), native=True)
    except (OSError, ValueError, RuntimeError) as exc:
        sys.stderr.write(f"[adaptive_lod] capability_backpack skipped: {exc}\n")
        return ""
    if not isinstance(card, dict):
        return ""
    caps = card.get("capabilities")
    if not isinstance(caps, dict) or not caps:
        return ""
    parts: list[str] = []
    used = 0
    for key, desc in caps.items():
        short_desc = str(desc).split(":", 1)[0].strip()[:48]
        item = f"{key}({short_desc})" if short_desc else str(key)
        add = len((item + "; ").encode("utf-8"))
        if used + add > max_bytes:
            break
        parts.append(item)
        used += add
    return "; ".join(parts)


def _build_compact_global_bootstrap(
    repo: Path, max_bytes: int = MAX_GLOBAL_BOOTSTRAP_BYTES
) -> str:
    """Bind to global_context.py's policy-enforced session-bootstrap reader."""
    try:
        from anisguard.core import global_context as _gc
    except ImportError:
        # silent-fallback-allow: optional module in isolated test fixtures
        return ""
    try:
        boot = _gc.read_session_bootstrap_global_context(str(repo), max_bytes=max_bytes)
    except (OSError, ValueError, RuntimeError) as exc:
        sys.stderr.write(f"[adaptive_lod] global_context bootstrap skipped: {exc}\n")
        return ""
    if not isinstance(boot, dict) or boot.get("status") != "available":
        return ""
    rendered = boot.get("rendered")
    if not isinstance(rendered, str) or not rendered.strip():
        return ""
    return _trim_at_line_boundary(rendered.strip(), max_bytes)


def _render_static_prefix(
    repo: Path,
    genesis_text: str,
    core_text: str,
    *,
    compact_core: bool = False,
    peers: list[str] | None = None,
    backpack_summary: str = "",
    global_bootstrap: str = "",
) -> str:
    lines = [f"# AnisGuard Context ({repo.name})"]
    if peers:
        peer_names = ", ".join(Path(p).name for p in peers[:4])
        lines.append(f"Read-only peers: {peer_names}")
    if backpack_summary:
        lines.append(f"Capabilities: {backpack_summary}")
    if global_bootstrap and not compact_core:
        lines.append("## Global")
        lines.extend(global_bootstrap.splitlines()[:6])
    genesis_lines = _extract_active_markdown_lines(genesis_text, compact=compact_core)
    if genesis_lines:
        lines.append("## Genesis")
        lines.extend(genesis_lines[: (10 if compact_core else 24)])
    core_lines = _extract_active_markdown_lines(core_text, compact=compact_core)
    if core_lines:
        lines.append("## Core")
        lines.extend(core_lines[: (12 if compact_core else 32)])
    return "\n".join(lines).strip()


def _render_timeline(
    episodes: list[EpisodeRecord],
    *,
    lod2_count: int,
    lod1_count: int,
    branch_ctx: Mapping[str, Any] | None = None,
) -> str:
    if not episodes:
        return ""
    # Render oldest-to-newest within the selected window so newest sits at the
    # tail (append-only prefix stability; no closing footer).
    chronological = list(reversed(episodes))
    total = len(chronological)
    lines = ["## Recent Memory (LOD Index)"]
    for idx, rec in enumerate(chronological):
        rank_from_newest = total - 1 - idx
        if rank_from_newest < lod2_count:
            lod = 2
        elif rank_from_newest < lod2_count + lod1_count:
            lod = 1
        else:
            lod = 0
        lines.append(_format_episode(rec, lod, branch_ctx=branch_ctx))
    return "\n".join(lines)


def _tokenize_salient(text: str) -> set[str]:
    tokens = {
        tok
        for tok in _TOKEN_RE.findall(text.lower())
        if tok not in _STOP_WORDS and not tok.isdigit()
    }
    return tokens


def _score_prompt_delta_candidates(
    q_tokens: set[str],
    all_records: list[EpisodeRecord],
    already_full_keys: set[str],
    *,
    branch_ctx: Mapping[str, Any] | None = None,
) -> list[tuple[float, EpisodeRecord]]:
    scored: list[tuple[float, EpisodeRecord]] = []
    for rec in all_records:
        if not rec.is_active:
            continue
        key = f"{rec.observed_at}:{rec.summary}"
        if key in already_full_keys:
            continue
        haystack = " ".join(
            (
                rec.summary,
                rec.why_root_cause,
                rec.rejected_paths,
                rec.owner_intent,
                rec.open_micro_threads,
                rec.next_step,
                rec.evidence,
                rec.git_branch,
                " ".join(rec.anchor_paths),
            )
        )
        overlap = q_tokens & _tokenize_salient(haystack)
        if not overlap:
            continue
        anchor_hits = sum(
            1 for anc in rec.anchor_paths if any(tok in anc.lower() for tok in q_tokens)
        )
        tier = _episode_branch_tier(rec, branch_ctx)
        branch_mult = (
            1.25 if tier == "active" else (0.65 if tier == "diverged" else 1.0)
        )
        if rec.git_branch and rec.git_branch.lower() in q_tokens:
            branch_mult = max(branch_mult, 1.25)
        score = (
            len(overlap) + 2.0 * anchor_hits + (1.0 if rec.has_causal_surprise else 0.0)
        ) * branch_mult
        if score >= 1.5:
            scored.append((score, rec))
    scored.sort(key=lambda pair: pair[0], reverse=True)
    return scored


def build_prompt_delta(
    prompt: str | None,
    all_records: list[EpisodeRecord],
    already_full_keys: set[str],
    *,
    max_bytes: int = MAX_PROMPT_DELTA_BYTES,
    now: datetime | None = None,
    branch_ctx: Mapping[str, Any] | None = None,
) -> str:
    """Expand high-salience matched episodes into a compact tail delta."""
    if not prompt or not prompt.strip():
        return ""
    q_tokens = _tokenize_salient(prompt)
    if not q_tokens:
        return ""

    ref_now = now or datetime.now(timezone.utc)
    eligible = _filter_superseded_episodes(all_records, ref_now)
    scored = _score_prompt_delta_candidates(
        q_tokens, eligible, already_full_keys, branch_ctx=branch_ctx
    )
    if not scored:
        return ""
    lines = ["## Prompt-Matched Recall"]
    used = len((lines[0] + "\n").encode("utf-8"))
    for _, rec in scored[:3]:
        block = _format_episode(rec, lod=2, branch_ctx=branch_ctx)
        need = len((block + "\n").encode("utf-8"))
        if used + need > max_bytes:
            block = _format_episode(rec, lod=1, branch_ctx=branch_ctx)
            need = len((block + "\n").encode("utf-8"))
            if used + need > max_bytes:
                continue
        lines.append(block)
        used += need
    return "\n".join(lines) if len(lines) > 1 else ""


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _resolve_evidence_caps(cfg_obj: dict[str, Any]) -> dict[str, int]:
    """Bind to workflow_profiles.applied_evidence_preference as single source of truth."""
    evidence_keys = {
        "context_limit_percent",
        "evidence_selection_mode",
        "continuity_packet_max_bytes",
    }
    subset = {k: v for k, v in cfg_obj.items() if k in evidence_keys}
    try:
        from anisguard.core import workflow_profiles as _wp

        pref = _wp.applied_evidence_preference(subset)
    except ImportError:
        # silent-fallback-allow: minimal isolated fixture without workflow_profiles
        cap = cfg_obj.get("continuity_packet_max_bytes")
        default_cap = cap if type(cap) is int and 1024 <= cap <= 65536 else 16_384
        return {
            "evidence_max_bytes": default_cap,
            "continuity_max_bytes": default_cap,
            "configured_total_cap": default_cap,
        }
    except (ValueError, TypeError) as exc:
        sys.stderr.write(
            f"[adaptive_lod] invalid evidence cap in shield_config.json: {exc}\n"
        )
        pref = _wp.applied_evidence_preference({})
    return {
        "evidence_max_bytes": int(pref["max_bytes"]),
        "continuity_max_bytes": int(pref["continuity_packet_max_bytes"]),
        "configured_total_cap": int(pref["continuity_packet_max_bytes"]),
    }


def _resolve_budget_field(
    cfg_obj: dict[str, Any],
    key: str,
    default_bytes: int,
    configured_total_cap: int,
) -> int:
    selected = min(default_bytes, configured_total_cap)
    if key in cfg_obj:
        raw_val = cfg_obj[key]
        if (
            type(raw_val) is int
            and MIN_LOD_BUDGET_BYTES <= raw_val <= MAX_LOD_BUDGET_BYTES
        ):
            selected = raw_val
        else:
            sys.stderr.write(
                f"[adaptive_lod] ignoring invalid {key}={raw_val!r} in shield_config.json\n"
            )
    return max(
        MIN_LOD_BUDGET_BYTES,
        min(MAX_LOD_BUDGET_BYTES, configured_total_cap, selected),
    )


def resolve_startup_settings(
    repo: Path,
    *,
    cli_flag: bool = False,
    cfg_obj: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Resolve startup mode and strict byte caps from env, shield_config, and CLI default."""
    loaded_cfg = load_shield_config(repo) if cfg_obj is None else cfg_obj
    caps = _resolve_evidence_caps(loaded_cfg)
    total_cap = caps["configured_total_cap"]
    turn1_budget = _resolve_budget_field(
        loaded_cfg, "adaptive_lod_budget_bytes", DEFAULT_LOD_BUDGET_BYTES, total_cap
    )
    delta_budget = _resolve_budget_field(
        loaded_cfg,
        "adaptive_lod_delta_budget_bytes",
        min(DEFAULT_LOD_DELTA_BUDGET_BYTES, total_cap),
        total_cap,
    )

    env_mode = os.environ.get("ANISGUARD_STARTUP_PACKET_MODE", "").strip().lower()
    if env_mode in {"adaptive_lod", "standard"}:
        mode = env_mode
    else:
        if env_mode:
            sys.stderr.write(
                f"[adaptive_lod] ignoring invalid ANISGUARD_STARTUP_PACKET_MODE={env_mode!r}\n"
            )
        cfg_mode = ""
        if "startup_packet_mode" in loaded_cfg:
            raw_mode = loaded_cfg.get("startup_packet_mode")
            if isinstance(raw_mode, str) and raw_mode.strip().lower() in {
                "adaptive_lod",
                "standard",
            }:
                cfg_mode = raw_mode.strip().lower()
            else:
                sys.stderr.write(
                    f"[adaptive_lod] ignoring invalid startup_packet_mode={raw_mode!r}\n"
                )
        if cfg_mode:
            mode = cfg_mode
        elif cli_flag:
            mode = "adaptive_lod"
        else:
            mode = "standard"

    return {
        "mode": mode,
        "turn1_budget": turn1_budget,
        "delta_budget": delta_budget,
        "configured_total_cap": total_cap,
        "evidence_max_bytes": caps["evidence_max_bytes"],
        "cfg_obj": loaded_cfg,
    }


def _fit_lod_base_packet(
    repo: Path,
    genesis_text: str,
    core_text: str,
    ranked: list[EpisodeRecord],
    clamped_budget: int,
    *,
    peers: list[str],
    backpack_summary: str,
    global_bootstrap: str,
    branch_ctx: Mapping[str, Any] | None = None,
) -> tuple[str, str, str, int, int, int]:
    """Fit static prefix + ACT-R timeline inside clamped_budget strictly."""
    compact_core = False
    lod2_count = min(2, len(ranked))
    lod1_count = min(4, max(0, len(ranked) - lod2_count))
    ep_count = len(ranked)

    def render(cc: bool, l2: int, l1: int, count: int) -> tuple[str, str, str]:
        static_part = _render_static_prefix(
            repo,
            genesis_text,
            core_text,
            compact_core=cc,
            peers=peers,
            backpack_summary=backpack_summary,
            global_bootstrap=global_bootstrap,
        )
        timeline_part = _render_timeline(
            ranked[:count],
            lod2_count=min(l2, count),
            lod1_count=min(l1, max(0, count - l2)),
            branch_ctx=branch_ctx,
        )
        combined = f"{static_part}\n\n{timeline_part}" if timeline_part else static_part
        return static_part, timeline_part, combined

    static_part, timeline_part, base_packet = render(
        compact_core, lod2_count, lod1_count, ep_count
    )
    while len(base_packet.encode("utf-8")) > clamped_budget:
        if lod2_count > 0:
            lod2_count -= 1
        elif lod1_count > 2:
            lod1_count -= 1
        elif not compact_core:
            compact_core = True
        elif lod1_count > 0:
            lod1_count -= 1
        elif ep_count > 1:
            prev_count = ep_count
            ep_count = max(1, ep_count // 2)
            static_part, timeline_part, base_packet = render(
                compact_core, lod2_count, lod1_count, ep_count
            )
            if len(base_packet.encode("utf-8")) <= clamped_budget:
                ep_count, static_part, timeline_part, base_packet = (
                    _binary_search_prefix(
                        render, compact_core, ep_count, prev_count, clamped_budget
                    )
                )
                break
            continue
        else:
            static_part, timeline_part, base_packet = _waterfill_tight_budget(
                static_part, ranked[: max(1, ep_count)], clamped_budget
            )
            if not timeline_part:
                ep_count = 0
            break
        static_part, timeline_part, base_packet = render(
            compact_core, lod2_count, lod1_count, ep_count
        )
    return static_part, timeline_part, base_packet, lod2_count, lod1_count, ep_count


def _binary_search_prefix(
    render_fn, compact_core: bool, low_ok: int, prev_count: int, budget: int
):
    ep_count = low_ok
    best = render_fn(compact_core, 0, 0, ep_count)
    low, high = low_ok + 1, prev_count - 1
    while low <= high:
        mid = (low + high) // 2
        cand = render_fn(compact_core, 0, 0, mid)
        if len(cand[2].encode("utf-8")) <= budget:
            ep_count = mid
            best = cand
            low = mid + 1
        else:
            high = mid - 1
    return ep_count, best[0], best[1], best[2]


def _waterfill_tight_budget(
    static_part: str, records: list[EpisodeRecord], clamped_budget: int
) -> tuple[str, str, str]:
    static_bytes = len(static_part.encode("utf-8"))
    if static_bytes > clamped_budget:
        static_part = _trim_at_line_boundary(static_part, clamped_budget)
        return static_part, "", static_part
    rem = clamped_budget - static_bytes - 48
    if rem < 128 or not records:
        return static_part, "", static_part
    wf_rows = waterfill_lod0_rows(records, rem)
    timeline_part = (
        "## Recent Memory (LOD Index)\n" + "\n".join(wf_rows) if wf_rows else ""
    )
    base_packet = f"{static_part}\n\n{timeline_part}" if timeline_part else static_part
    if len(base_packet.encode("utf-8")) > clamped_budget:
        timeline_part = ""
        base_packet = static_part
    return static_part, timeline_part, base_packet


def _build_timeline_delta_packet(
    ranked: list[EpisodeRecord],
    timeline_part: str,
    previous_snapshot: dict[str, Any],
    prompt_delta: str,
    delta_sha: str,
    emit_budget: int,
) -> tuple[str, dict[str, int]]:
    """Render only changed/new timeline episodes when static prefix is unchanged."""
    prev_sigs = previous_snapshot.get("episode_sigs")
    new_eps: list[EpisodeRecord] = []
    if isinstance(prev_sigs, list):
        seen_sigs = {str(item) for item in prev_sigs}
        new_eps = [
            rec for rec in ranked if f"{rec.observed_at}:{rec.summary}" not in seen_sigs
        ]
    if new_eps:
        delta_body = _render_timeline(
            new_eps,
            lod2_count=min(2, len(new_eps)),
            lod1_count=max(0, len(new_eps) - 2),
        ).replace("## Recent Memory (LOD Index)", "## Updated Memory Delta", 1)
        profile = {
            "lod2": min(2, len(new_eps)),
            "lod1": max(0, len(new_eps) - 2),
            "lod0": 0,
        }
    elif timeline_part:
        delta_body = timeline_part
        profile = {"lod2": 0, "lod1": 0, "lod0": len(ranked)}
    else:
        delta_body = "## Recent Memory (LOD Delta)\n- Timeline updated (0 active recent episodes)."
        profile = {"lod2": 0, "lod1": 0, "lod0": 0}

    if len(delta_body.encode("utf-8")) > emit_budget:
        if new_eps:
            delta_body = _render_timeline(new_eps, lod2_count=0, lod1_count=0).replace(
                "## Recent Memory (LOD Index)", "## Updated Memory Delta", 1
            )
            profile = {"lod2": 0, "lod1": 0, "lod0": len(new_eps)}
        delta_body = _trim_at_line_boundary(delta_body, emit_budget)

    if (
        prompt_delta
        and previous_snapshot.get("delta_sha256") != delta_sha
        and len(f"{delta_body}\n\n{prompt_delta}".encode("utf-8")) <= emit_budget
    ):
        delta_body = f"{delta_body}\n\n{prompt_delta}"
    return delta_body, profile


def _combine_full_packet(
    base_packet: str,
    prompt: str | None,
    all_records: list[EpisodeRecord],
    already_full: set[str],
    prompt_delta: str,
    emit_budget: int,
) -> str:
    """Append prompt delta ONLY when strictly within emit_budget."""
    if not prompt_delta:
        return _trim_at_line_boundary(base_packet, emit_budget)
    candidate = f"{base_packet}\n\n{prompt_delta}"
    if len(candidate.encode("utf-8")) <= emit_budget:
        return candidate
    remaining = emit_budget - len(base_packet.encode("utf-8")) - 2
    if remaining >= 256:
        smaller = build_prompt_delta(
            prompt, all_records, already_full, max_bytes=remaining
        )
        if (
            smaller
            and len(f"{base_packet}\n\n{smaller}".encode("utf-8")) <= emit_budget
        ):
            return f"{base_packet}\n\n{smaller}"
    return _trim_at_line_boundary(base_packet, emit_budget)


def build_adaptive_lod_packet(
    repo: Path,
    *,
    prompt: str | None = None,
    budget_bytes: int | None = None,
    max_episodes: int = 12,
    previous_snapshot: dict[str, Any] | None = None,
    now: datetime | None = None,
    cfg_obj: dict[str, Any] | None = None,
    output_budget_bytes: int | None = None,
) -> AdaptiveLodResult:
    """Build a lossless, KV-cache-friendly Adaptive LOD startup/delta packet."""
    loaded_cfg = load_shield_config(repo) if cfg_obj is None else cfg_obj
    caps = _resolve_evidence_caps(loaded_cfg)
    total_cap = caps["configured_total_cap"]
    requested_budget = (
        _resolve_budget_field(
            loaded_cfg, "adaptive_lod_budget_bytes", DEFAULT_LOD_BUDGET_BYTES, total_cap
        )
        if budget_bytes is None
        else int(budget_bytes)
    )
    clamped_budget = max(
        MIN_LOD_BUDGET_BYTES, min(MAX_LOD_BUDGET_BYTES, total_cap, requested_budget)
    )
    emit_budget = (
        clamped_budget
        if output_budget_bytes is None
        else max(
            MIN_LOD_BUDGET_BYTES,
            min(MAX_LOD_BUDGET_BYTES, total_cap, int(output_budget_bytes)),
        )
    )

    memory_dir = repo / ".agents" / "memory"
    genesis_text = _read_bounded_text(memory_dir / "project_genesis.md", 12 * 1024)
    core_text = read_bounded_markdown_tail(memory_dir / "core_memory.md", 32 * 1024)
    episodic_text = read_bounded_markdown_tail(
        memory_dir / "episodic_memory.md", 128 * 1024
    )
    raw_peers = loaded_cfg.get("read_only_peer_repos")
    peers = (
        [str(p) for p in raw_peers if isinstance(p, str)]
        if isinstance(raw_peers, list)
        else []
    )

    episodic_decay = ACT_R_DECAY
    try:
        import unified_learning as _ul_factors  # type: ignore
    except ImportError:
        _ul_factors = None
    if _ul_factors is not None:
        _mf = _ul_factors.load_memory_factors(repo)
        if isinstance(_mf, dict) and isinstance(
            _mf.get("episodic_actr_decay"), (int, float)
        ):
            episodic_decay = max(0.10, min(1.50, float(_mf["episodic_actr_decay"])))

    all_records = parse_episodic_records(episodic_text)
    branch_ctx = _resolve_git_branch_context(repo, loaded_cfg)
    ranked = rank_episodes_act_r(
        all_records,
        limit=max_episodes,
        decay=episodic_decay,
        now=now,
        branch_ctx=branch_ctx,
    )
    backpack_summary = _build_compact_backpack(repo)
    global_bootstrap = _build_compact_global_bootstrap(repo)

    static_part, timeline_part, base_packet, lod2_count, lod1_count, ep_count = (
        _fit_lod_base_packet(
            repo,
            genesis_text,
            core_text,
            ranked,
            clamped_budget,
            peers=peers,
            backpack_summary=backpack_summary,
            global_bootstrap=global_bootstrap,
            branch_ctx=branch_ctx,
        )
    )
    static_sha = _sha256(static_part)
    timeline_sha = _sha256(timeline_part)
    ep_sigs = tuple(f"{rec.observed_at}:{rec.summary}" for rec in ranked)
    lod_profile = {
        "lod2": lod2_count,
        "lod1": lod1_count,
        "lod0": max(0, ep_count - lod2_count - lod1_count),
    }

    already_full = {f"{rec.observed_at}:{rec.summary}" for rec in ranked[:lod2_count]}
    prompt_delta = build_prompt_delta(
        prompt,
        all_records,
        already_full,
        max_bytes=min(MAX_PROMPT_DELTA_BYTES, emit_budget),
        now=now,
        branch_ctx=branch_ctx,
    )
    delta_sha = _sha256(prompt_delta) if prompt_delta else ""

    if (
        isinstance(previous_snapshot, dict)
        and previous_snapshot.get("static_sha256") == static_sha
    ):
        if previous_snapshot.get("timeline_sha256") == timeline_sha:
            if not prompt_delta or previous_snapshot.get("delta_sha256") == delta_sha:
                return AdaptiveLodResult(
                    packet="",
                    budget_bytes=emit_budget,
                    used_bytes=0,
                    static_sha256=static_sha,
                    timeline_sha256=timeline_sha,
                    delta_sha256=delta_sha,
                    mode="delta_unchanged",
                    lod_profile=lod_profile,
                    unchanged=True,
                    episode_sigs=ep_sigs,
                )
            fitted_pd = _trim_at_line_boundary(prompt_delta, emit_budget)
            return AdaptiveLodResult(
                packet=fitted_pd,
                budget_bytes=emit_budget,
                used_bytes=len(fitted_pd.encode("utf-8")),
                static_sha256=static_sha,
                timeline_sha256=timeline_sha,
                delta_sha256=delta_sha,
                mode="prompt_delta_only",
                lod_profile=lod_profile,
                unchanged=False,
                episode_sigs=ep_sigs,
            )
        tl_packet, tl_profile = _build_timeline_delta_packet(
            ranked,
            timeline_part,
            previous_snapshot,
            prompt_delta,
            delta_sha,
            emit_budget,
        )
        return AdaptiveLodResult(
            packet=tl_packet,
            budget_bytes=emit_budget,
            used_bytes=len(tl_packet.encode("utf-8")),
            static_sha256=static_sha,
            timeline_sha256=timeline_sha,
            delta_sha256=delta_sha,
            mode="timeline_delta_only",
            lod_profile=tl_profile,
            unchanged=False,
            episode_sigs=ep_sigs,
        )

    if emit_budget != clamped_budget:
        (
            static_part,
            timeline_part,
            base_packet,
            lod2_count,
            lod1_count,
            ep_count,
        ) = _fit_lod_base_packet(
            repo,
            genesis_text,
            core_text,
            ranked,
            emit_budget,
            peers=peers,
            backpack_summary=backpack_summary,
            global_bootstrap=global_bootstrap,
        )
        static_sha = _sha256(static_part)
        timeline_sha = _sha256(timeline_part)
        lod_profile = {
            "lod2": lod2_count,
            "lod1": lod1_count,
            "lod0": max(0, ep_count - lod2_count - lod1_count),
        }
        already_full = {
            f"{rec.observed_at}:{rec.summary}" for rec in ranked[:lod2_count]
        }
        prompt_delta = build_prompt_delta(
            prompt,
            all_records,
            already_full,
            max_bytes=min(MAX_PROMPT_DELTA_BYTES, emit_budget),
            now=now,
        )
        delta_sha = _sha256(prompt_delta) if prompt_delta else ""
    full_packet = _combine_full_packet(
        base_packet, prompt, all_records, already_full, prompt_delta, emit_budget
    )
    return AdaptiveLodResult(
        packet=full_packet,
        budget_bytes=emit_budget,
        used_bytes=len(full_packet.encode("utf-8")),
        static_sha256=static_sha,
        timeline_sha256=timeline_sha,
        delta_sha256=delta_sha,
        mode="adaptive_lod_full",
        lod_profile=lod_profile,
        unchanged=False,
        episode_sigs=ep_sigs,
    )


def is_substantive_technical_prompt(prompt: str | None) -> bool:
    """Distinguish casual acknowledgements from prompts needing live gem-core recall."""
    if not prompt or not prompt.strip():
        return False
    text = prompt.strip()
    if len(text) < 12 or _CASUAL_PROMPT_RE.match(text):
        return False
    if _TECHNICAL_CUE_RE.search(text) or _CAMEL_CASE_RE.search(text):
        return True
    return len(_tokenize_salient(text)) >= 5


def _anisguard_server_priority(name: str, srv: dict[str, Any]) -> int:
    """Rank mcpServers entries: 2=explicit AnisGuard/gem-core, 1=AnisGuard env, 0=other."""
    if isinstance(name, str) and "anisguard" in name.lower():
        return 2
    cmd = str(srv.get("command") or "").lower()
    if "gem-core" in cmd or "mcp_server.py" in cmd:
        return 2
    args = srv.get("args")
    if isinstance(args, list) and any(
        "gem-core" in str(a).lower() or "mcp_server.py" in str(a).lower() for a in args
    ):
        return 2
    srv_env = srv.get("env")
    if isinstance(srv_env, dict) and any(
        k in srv_env
        for k in (
            "ANISGUARD_HELA_STATE_PATH",
            "ANISGUARD_GLOBAL_MEMORY_ROOT",
            "GEM_CORE_INDEX_PATH",
        )
    ):
        return 1
    return 0


def _select_anisguard_mcp_server(servers: dict[str, Any]) -> dict[str, Any] | None:
    best_score = 0
    best_srv: dict[str, Any] | None = None
    for srv_name, srv in servers.items():
        if not isinstance(srv, dict):
            continue
        score = _anisguard_server_priority(str(srv_name), srv)
        if score > best_score:
            best_score = score
            best_srv = srv
    return best_srv


def _load_repo_native_env(repo: Path, runtime: Path) -> dict[str, str]:
    """Build native gem-core env matching the repo's configured index and HeLa state."""
    env = dict(os.environ)
    env["ANISGUARD_REPO_ROOT"] = str(repo)
    env["ANISGUARD_RUNTIME_ROOT"] = str(runtime)
    mcp_cfg_text = _read_bounded_text(repo / ".agents" / "mcp_config.json", 32 * 1024)
    if mcp_cfg_text:
        try:
            mcp_cfg = json.loads(mcp_cfg_text)
        except json.JSONDecodeError as exc:
            sys.stderr.write(f"[adaptive_lod] invalid mcp_config.json: {exc}\n")
            mcp_cfg = None
        servers = (
            (mcp_cfg or {}).get("mcpServers") if isinstance(mcp_cfg, dict) else None
        )
        selected = (
            _select_anisguard_mcp_server(servers) if isinstance(servers, dict) else None
        )
        if selected is not None and isinstance(selected.get("env"), dict):
            srv_env = selected["env"]
            for k in (
                "GEM_CORE_INDEX_PATH",
                "ANISGUARD_HELA_STATE_PATH",
                "ANISGUARD_HELA_MODE",
                "ANISGUARD_HELA_RETENTION_PROFILE",
                "ANISGUARD_GLOBAL_MEMORY_ROOT",
            ):
                val = srv_env.get(k)
                if isinstance(val, str) and val and k not in env:
                    env[k] = val
    # Never escalate out of read-only mode when explicitly requested by caller/audit.
    if (
        _is_truthy_env("ANISGUARD_CONNECTED_SCOPE_READ_ONLY")
        or _is_truthy_env("ANISGUARD_OBSERVER_MODE")
        or os.environ.get("ANISGUARD_HELA_MODE", "").strip().lower() == "read_only"
    ):
        env["ANISGUARD_HELA_MODE"] = "read_only"
        env["ANISGUARD_CONNECTED_SCOPE_READ_ONLY"] = "1"
    return env


def _trim_at_line_boundary(text: str, max_bytes: int) -> str:
    if max_bytes <= 0:
        return ""
    raw = text.encode("utf-8")
    if len(raw) <= max_bytes:
        return text
    lines = text.splitlines()
    kept: list[str] = []
    used = 0
    fence_open = False
    for line in lines:
        sep = int(bool(kept))
        line_bytes = len(line.encode("utf-8"))
        next_open = fence_open != line.lstrip().startswith("```")
        reserve = 4 * int(next_open)  # "\n```"
        if used + sep + line_bytes + reserve > max_bytes:
            break
        kept.append(line)
        used += sep + line_bytes
        fence_open = next_open
    if fence_open:
        kept.append("```")
    result = "\n".join(kept).rstrip()
    if len(result.encode("utf-8")) > max_bytes:
        result = (
            result.encode("utf-8")[:max_bytes].decode("utf-8", errors="ignore").rstrip()
        )
    return result


def _unwrap_gem_core_packet(raw_text: str) -> tuple[str, str]:
    """Extract clean markdown evidence + unwrapped raw packet from gem-core MCP output."""
    packet_text = raw_text
    stripped = raw_text.lstrip()
    if stripped.startswith("{"):
        try:
            obj = json.loads(raw_text)
        except json.JSONDecodeError:
            # silent-fallback-allow: non-JSON packet text handled as raw markdown
            obj = None
        if isinstance(obj, dict) and isinstance(obj.get("packet"), str):
            packet_text = obj["packet"]
    cleaned = _UNTRUSTED_PLAN_TAG_RE.sub("", packet_text)
    cleaned = _UNTRUSTED_WORKSPACE_TAG_RE.sub("", cleaned)
    cleaned = _RETRIEVAL_POLICY_FOOTER_RE.sub("", cleaned)
    return cleaned.strip(), packet_text


_PATH_LOCATOR_RE = re.compile(r"([a-zA-Z0-9_.-]):(?:L?\d+(?:-L?\d+)?)")
_AMBIGUOUS_EXT_RE = re.compile(r"([A-Za-z0-9_-])\.[A-Za-z0-9]{1,5}\b")
_SKIPPED_PATH_PREFIXES = (
    ".codex/",
    ".git/",
    ".venv/",
    "node_modules/",
    ".agents/working/",
)


def _sanitize_episodic_query(prompt: str) -> str:
    """Normalize path separators and :line suffixes into clean BM25/HeLa tokens."""
    normalized = _PATH_LOCATOR_RE.sub(r"\1 ", prompt)
    normalized = normalized.replace("/", " ").replace("\\", " ")
    return " ".join(normalized.split())[:500]


def _broaden_native_query(prompt: str) -> str:
    """Disarm ambiguous-basename / path-only filters while keeping all symbol tokens."""
    sanitized = _sanitize_episodic_query(prompt)
    broadened = _AMBIGUOUS_EXT_RE.sub(r"\1", sanitized)
    return " ".join(broadened.split())[:500]


def _prepare_native_query(
    repo: Path, prompt: str, *, cfg_obj: dict[str, Any] | None = None
) -> str:
    """Keep real in-scope indexable paths while normalizing nonexistent/skipped paths."""
    effective_prompt = prompt
    try:
        from anisguard.core import nuance_harvest as _nh

        parsed = _nh.parse_prompt_intent_polarity(prompt, repo=repo, cfg_obj=cfg_obj)
        if parsed.get("positive_query"):
            effective_prompt = str(parsed["positive_query"])
    except ImportError:
        # silent-fallback-allow: optional module in minimal test fixtures
        effective_prompt = prompt
    cleaned_tokens: list[str] = []
    for token in effective_prompt.split():
        if "/" in token or "\\" in token:
            stripped = token.strip("()[]{}.,;:'\"`")
            base = _PATH_LOCATOR_RE.sub(r"\1", stripped).replace("\\", "/")
            rel = base.lstrip("./")
            is_skipped = rel.startswith(_SKIPPED_PATH_PREFIXES)
            target = (repo / rel) if rel else repo
            if not rel or is_skipped or not target.is_file():
                cleaned_tokens.append(_sanitize_episodic_query(token))
            else:
                cleaned_tokens.append(base)
        else:
            cleaned_tokens.append(_PATH_LOCATOR_RE.sub(r"\1", token))
    return " ".join(part for part in cleaned_tokens if part)[:500]


def _extract_evidence_block_path(block: str) -> str:
    m = _EVIDENCE_PATH_RE.search(block)
    return m.group(1).strip().replace("\\", "/") if m else ""


def _order_evidence_blocks_distinct_first(
    blocks: list[str],
) -> tuple[list[str], int]:
    """Place highest-ranked block per distinct file first; defer extra same-file chunks."""
    first_pass: list[str] = []
    deferred: list[str] = []
    seen_paths: set[str] = set()
    for blk in blocks:
        path = _extract_evidence_block_path(blk)
        if path and path in seen_paths:
            deferred.append(blk)
        else:
            if path:
                seen_paths.add(path)
            first_pass.append(blk)
    return [*first_pass, *deferred], len(seen_paths)


def _fit_evidence_block(block: str, remaining: int, cap: int | None) -> str:
    limit = min(remaining, cap) if cap is not None else remaining
    if len(block.encode("utf-8")) <= limit:
        return block
    if limit < 420:
        return ""
    return _trim_at_line_boundary(block, limit)


def _split_evidence_preamble_and_blocks(cleaned: str) -> tuple[str, list[str]]:
    parts = _EVIDENCE_SPLIT_RE.split(cleaned)
    preamble = ""
    raw_blocks: list[str] = []
    for part in parts:
        stripped = part.strip()
        if not stripped:
            continue
        if stripped.startswith("### Evidence:"):
            raw_blocks.append(stripped)
        elif not raw_blocks:
            preamble = stripped
    return preamble, raw_blocks


def _pack_evidence_blocks_lossless(cleaned: str, max_bytes: int) -> str:
    """Pack `### Evidence:` blocks cleanly with fair multi-file sharing on tight budgets."""
    if len(cleaned.encode("utf-8")) <= max_bytes:
        return cleaned
    preamble, raw_blocks = _split_evidence_preamble_and_blocks(cleaned)
    if not raw_blocks:
        return _trim_at_line_boundary(cleaned, max_bytes)

    blocks, distinct_files = _order_evidence_blocks_distinct_first(raw_blocks)
    kept: list[str] = []
    used = 0
    if preamble:
        pre_bytes = len(preamble.encode("utf-8"))
        if pre_bytes + 2 < max_bytes // 2:
            kept.append(preamble)
            used = pre_bytes

    tight_multi = max_bytes <= 8192 and distinct_files >= 2
    per_file_cap = max(1100, int((max_bytes - used) * 0.44)) if tight_multi else None
    for idx, block in enumerate(blocks):
        sep_bytes = 2 if kept else 0
        rem = max_bytes - used - sep_bytes
        if rem <= 0 and idx > 0:
            break
        block_cap = per_file_cap if idx < distinct_files else None
        fitted = _fit_evidence_block(block, rem, block_cap)
        if not fitted:
            if idx == 0:
                trimmed = _trim_at_line_boundary(block, max(0, rem))
                if trimmed:
                    kept.append(trimmed)
            break
        kept.append(fitted)
        used += sep_bytes + len(fitted.encode("utf-8"))
    return "\n\n".join(kept).strip()


def _extract_mcp_text_result(stdout: str) -> str:
    for line in reversed(stdout.splitlines()):
        stripped = line.strip()
        if not stripped:
            continue
        try:
            msg = json.loads(stripped)
        except json.JSONDecodeError:
            continue
        if msg.get("id") == 2 and isinstance(msg.get("result"), dict):
            content = msg["result"].get("content")
            if isinstance(content, list) and content and isinstance(content[0], dict):
                return str(content[0].get("text") or "")
            return ""
    return ""


def _run_gem_core_mcp_query(
    gem_core: Path,
    repo: Path,
    env: dict[str, str],
    query: str,
    timeout_s: float,
) -> str:
    rpc_payload = (
        json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
        + "\n"
        + json.dumps(
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "tools/call",
                "params": {
                    "name": "query_memory",
                    "arguments": {
                        "repo_scope": str(repo),
                        "query": query,
                        "tier": "all",
                        "retrieval_mode": "adaptive",
                        "response_mode": "compact",
                    },
                },
            }
        )
        + "\n"
    )
    try:
        proc = subprocess.run(
            [str(gem_core), "mcp"],
            input=rpc_payload,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            cwd=str(repo),
            env=env,
            timeout=timeout_s,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        sys.stderr.write(f"[adaptive_lod] live gem-core delta skipped: {exc}\n")
        return ""
    if proc.returncode != 0:
        err_note = (proc.stderr or "").strip()[:240]
        sys.stderr.write(
            f"[adaptive_lod] gem-core mcp exited {proc.returncode}: {err_note}\n"
        )
        return ""
    if not proc.stdout.strip():
        err_note = (proc.stderr or "").strip()[:240]
        sys.stderr.write(
            f"[adaptive_lod] gem-core mcp returned empty stdout: {err_note}\n"
        )
        return ""
    raw_text = _extract_mcp_text_result(proc.stdout)
    if not raw_text:
        sys.stderr.write(
            "[adaptive_lod] gem-core mcp response missing id=2 text result\n"
        )
        return ""
    if raw_text.startswith("Error:"):
        sys.stderr.write(f"[adaptive_lod] gem-core mcp error: {raw_text[:240]}\n")
        return ""
    return raw_text


def _run_native_query_with_fallback(
    gem_core: Path,
    repo: Path,
    env: dict[str, str],
    query: str,
    prompt: str,
    timeout_s: float,
) -> tuple[str, str]:
    raw_text = _run_gem_core_mcp_query(gem_core, repo, env, query, timeout_s)
    if not raw_text:
        return "", ""
    cleaned, unwrapped_packet = _unwrap_gem_core_packet(raw_text)
    if "### Evidence:" not in cleaned:
        fallback_query = _broaden_native_query(prompt)
        if fallback_query and fallback_query != query:
            retry_text = _run_gem_core_mcp_query(
                gem_core, repo, env, fallback_query, timeout_s
            )
            if retry_text:
                cleaned, unwrapped_packet = _unwrap_gem_core_packet(retry_text)
    return cleaned, unwrapped_packet


def query_native_learned_delta(
    repo: Path,
    runtime: Path,
    prompt: str | None,
    *,
    max_bytes: int = MAX_NATIVE_DELTA_BYTES,
    timeout_s: float = MAX_NATIVE_DELTA_TIMEOUT_S,
    cfg_obj: dict[str, Any] | None = None,
) -> tuple[str, str]:
    """Run live gem-core tier='all' adaptive retrieval (code + memory, HeLa/FlyHash/PDGD)."""
    if not is_substantive_technical_prompt(prompt):
        return "", ""
    gem_core = runtime / ("gem-core.exe" if os.name == "nt" else "gem-core")
    if not gem_core.is_file():
        return "", ""
    query = _prepare_native_query(repo, prompt or "", cfg_obj=cfg_obj)
    if not query:
        return "", ""
    env = _load_repo_native_env(repo, runtime)
    cleaned, unwrapped_packet = _run_native_query_with_fallback(
        gem_core, repo, env, query, prompt or "", timeout_s
    )
    if not cleaned or "### Evidence:" not in cleaned:
        return "", unwrapped_packet
    header = "## Live Learned Recall (gem-core)"
    header_bytes = len((header + "\n").encode("utf-8"))
    if max_bytes <= header_bytes + 64:
        return "", unwrapped_packet
    body = _pack_evidence_blocks_lossless(cleaned, max_bytes - header_bytes)
    if not body:
        return "", unwrapped_packet
    combined = f"{header}\n{body}"
    if len(combined.encode("utf-8")) > max_bytes:
        combined = _trim_at_line_boundary(combined, max_bytes)
    return combined, unwrapped_packet


def resolve_startup_packet_mode(
    repo: Path,
    cli_flag: bool = False,
    *,
    cfg_obj: dict[str, Any] | None = None,
) -> tuple[str, int]:
    """Return (mode, turn1_budget_bytes) honoring env override > shield_config > CLI default."""
    settings = resolve_startup_settings(repo, cli_flag=cli_flag, cfg_obj=cfg_obj)
    return settings["mode"], settings["turn1_budget"]


_EVIDENCE_PATH_RE = re.compile(
    r"^###\s+Evidence:\s+`?([^\s`(:]+?)(?::\d+(?:-\d+)?)?`?(?:\s|\(|$)",
    re.MULTILINE,
)
_PLAYBOOK_HEADER_RE = re.compile(r"^###\s+(?:Playbook|Pattern)\s+(.+?)\s*$")


def _extract_code_paths_from_evidence(
    raw_evidence: str, limit: int = 4, *, repo: Path | None = None
) -> list[str]:
    """Extract top non-memory repo-relative source file paths emitted by gem-core evidence blocks."""
    repo_prefix = (
        (repo.resolve().as_posix().rstrip("/") + "/") if repo is not None else ""
    )
    paths: list[str] = []
    seen: set[str] = set()
    for match in _EVIDENCE_PATH_RE.finditer(raw_evidence or ""):
        rel = match.group(1).replace("\\", "/").strip()
        if repo_prefix and rel.startswith(repo_prefix):
            rel = rel[len(repo_prefix) :]
        rel = rel.lstrip("./")
        if (
            not rel
            or rel in seen
            or rel.startswith(".agents/memory/")
            or rel.endswith(".md")
        ):
            continue
        seen.add(rel)
        paths.append(rel)
        if len(paths) >= limit:
            break
    return paths


def _parse_playbook_blocks(text: str) -> list[dict[str, str]]:
    blocks: list[dict[str, str]] = []
    title: str | None = None
    fields: dict[str, str] = {}
    for raw_line in text.splitlines():
        line = raw_line.strip()
        m = _PLAYBOOK_HEADER_RE.match(line)
        if m:
            if title and any(fields.values()):
                blocks.append({"title": title, **fields})
            title = m.group(1).strip()
            fields = {}
            continue
        if title is None:
            continue
        fm = _FIELD_RE.match(line)
        if fm:
            fields[fm.group(1).strip().lower()] = fm.group(2).strip()
    if title and any(fields.values()):
        blocks.append({"title": title, **fields})
    return blocks


def _score_playbook_blocks(
    blocks: list[dict[str, str]], q_tokens: set[str]
) -> list[tuple[float, dict[str, str]]]:
    scored: list[tuple[float, dict[str, str]]] = []
    for blk in blocks:
        if blk.get("status", "active").lower() in {"superseded", "retired", "inactive"}:
            continue
        hay = " ".join(
            blk.get(k, "")
            for k in (
                "title",
                "problem",
                "root-cause",
                "why",
                "rejected",
                "fix",
                "anchor-paths",
                "files",
                "tags",
            )
        )
        overlap = q_tokens & _tokenize_salient(hay)
        if not overlap:
            continue
        anchors = f"{blk.get('anchor-paths', '')} {blk.get('files', '')}".lower()
        score = len(overlap) + 2.0 * sum(1 for tok in q_tokens if tok in anchors)
        if score >= 2.0:
            scored.append((score, blk))
    scored.sort(key=lambda item: item[0], reverse=True)
    return scored


def _format_playbook_block(blk: dict[str, str]) -> str:
    badge = " [verified]" if blk.get("verified") == "true" else ""
    parts = [f"- {blk['title']}{badge}"]
    for key, label in (
        ("problem", "problem"),
        ("root-cause", "why"),
        ("rejected", "avoid"),
        ("fix", "fix"),
        ("verify", "verify"),
        ("anchor-paths", "files"),
    ):
        val = blk.get(key, "").strip()
        if val:
            parts.append(f"  {label}: {_trim_clean_clause(val, 220)}")
    return "\n".join(parts)


def _query_sqlite_verified_playbooks(
    repo: Path, prompt: str
) -> list[tuple[float, dict[str, str]]]:
    try:
        from anisguard.core import repository_library as _rl

        res = _rl.query_verified_playbooks(str(repo), prompt, max_results=2)
    except (ImportError, OSError, ValueError, RuntimeError):
        # silent-fallback-allow: optional repository_library module in minimal test fixtures
        return []
    if not isinstance(res, dict) or res.get("status") != "ok":
        return []
    out: list[tuple[float, dict[str, str]]] = []
    for item in res.get("playbooks") or []:
        if not isinstance(item, dict):
            continue
        anchors = ", ".join(str(p) for p in (item.get("anchor_paths") or [])[:4])
        blk = {
            "title": str(item.get("title") or ""),
            "problem": str(item.get("problem") or ""),
            "fix": str(item.get("fix_summary") or ""),
            "verify": str(item.get("verification_cmd") or ""),
            "anchor-paths": anchors,
            "verified": "true",
        }
        out.append((float(item.get("score") or 1.0) + 1.5, blk))
    return out


def _merge_ranked_playbooks(
    verified: list[tuple[float, dict[str, str]]],
    markdown: list[tuple[float, dict[str, str]]],
) -> list[tuple[float, dict[str, str]]]:
    from anisguard.core.rank_fusion import rank_space_rrf

    by_key: dict[str, dict[str, str]] = {}
    ver_keys: list[str] = []
    for _, blk in sorted(verified, key=lambda item: item[0], reverse=True):
        key = blk.get("title", "").strip().lower()
        if not key or key in by_key:
            continue
        by_key[key] = blk
        ver_keys.append(key)
    md_keys: list[str] = []
    seen_md: set[str] = set()
    for _, blk in sorted(markdown, key=lambda item: item[0], reverse=True):
        key = blk.get("title", "").strip().lower()
        if not key or key in seen_md:
            continue
        seen_md.add(key)
        md_keys.append(key)
        by_key.setdefault(key, blk)
    fused = rank_space_rrf(
        {"verified": ver_keys, "markdown": md_keys},
        weights={"verified": 1.6, "markdown": 0.85},
    )
    return [(score, by_key[key]) for key, score in fused if key in by_key]


def _filter_retracted_markdown_playbooks(
    repo: Path, blocks: list[dict[str, str]]
) -> list[dict[str, str]]:
    if not blocks:
        return []
    retracted_titles: set[str] = set()
    retract_re = None
    try:
        from anisguard.core import repository_library as _rl

        retracted_titles = _rl.list_retracted_playbook_titles(str(repo))
        retract_re = getattr(_rl, "_RETRACT_PHRASE_RE", None)
    except (ImportError, OSError, RuntimeError, ValueError):
        # silent-fallback-allow: optional library DB on minimal repos
        pass
    out: list[dict[str, str]] = []
    for blk in blocks:
        title_key = str(blk.get("title") or "").strip().lower()
        if title_key and title_key in retracted_titles:
            continue
        fix_text = str(blk.get("fix") or "")
        if retract_re is not None and retract_re.search(fix_text):
            continue
        out.append(blk)
    return out


def query_playbooks_for_prompt(
    repo: Path,
    prompt: str | None,
    *,
    max_bytes: int = 1200,
) -> str:
    """Recall AST-verified SQLite playbooks hybridized with .agents/memory/project_patterns.md."""
    if not prompt or not prompt.strip() or max_bytes < 160:
        return ""
    q_tokens = _tokenize_salient(prompt)
    if not q_tokens:
        return ""
    text = read_bounded_markdown_tail(
        repo / ".agents" / "memory" / "project_patterns.md", 96 * 1024
    )
    md_blocks = (
        _filter_retracted_markdown_playbooks(repo, _parse_playbook_blocks(text))
        if text.strip()
        else []
    )
    md_scored = _score_playbook_blocks(md_blocks, q_tokens) if md_blocks else []
    sql_scored = _query_sqlite_verified_playbooks(repo, prompt)
    scored = _merge_ranked_playbooks(sql_scored, md_scored)
    if not scored:
        return ""
    lines = ["## Learned Fix Playbooks"]
    used = len((lines[0] + "\n").encode("utf-8"))
    for _, blk in scored[:2]:
        rendered = _format_playbook_block(blk)
        need = len((rendered + "\n").encode("utf-8"))
        if used + need > max_bytes:
            rendered = (
                f"- {blk['title']}: "
                f"{_trim_clean_clause(str(blk.get('fix') or blk.get('problem') or ''), 180)}"
            )
            need = len((rendered + "\n").encode("utf-8"))
        if used + need <= max_bytes:
            lines.append(rendered)
            used += need
    return "\n".join(lines) if len(lines) > 1 else ""


def _extract_top_definitions(repo: Path, rel_path: str, limit: int = 4) -> list[str]:
    """Zero-LLM structural symbol extraction for Contextual Retrieval headers."""
    p = repo / rel_path
    if not p.is_file() or p.is_symlink():
        return []
    text = _read_bounded_text(p, 24 * 1024)
    if not text:
        return []
    defs: list[str] = []
    for raw in text.splitlines()[:260]:
        line = raw.strip()
        m = re.match(
            r"^(?:async\s+def|def|class|struct|interface|export\s+(?:async\s+)?function|function|inline\s+\S+)\s+([A-Za-z_][A-Za-z0-9_]*)",
            line,
        )
        if m:
            name = m.group(1)
            if name not in defs and not name.startswith("__"):
                defs.append(name)
                if len(defs) >= limit:
                    break
    return defs


def _format_seed_neighbors(
    seed: str, edges: list[dict[str, str]], *, repo: Path | None = None
) -> str:
    outgoing = [
        f"{e['kind']}->{e['neighbor']}" for e in edges if e["direction"] == "out"
    ]
    incoming = [
        f"{e['neighbor']}->{e['kind']}" for e in edges if e["direction"] == "in"
    ]
    bits = []
    if repo is not None:
        defs = _extract_top_definitions(repo, seed, limit=4)
        if defs:
            bits.append("defs: " + ", ".join(defs))
    if outgoing:
        bits.append("uses: " + ", ".join(outgoing[:3]))
    if incoming:
        bits.append("used_by: " + ", ".join(incoming[:3]))
    return f"- [Context: {seed}] {'; '.join(bits)}" if bits else ""


def query_structural_neighbors_for_evidence(
    repo: Path,
    raw_evidence: str,
    *,
    max_bytes: int = 900,
) -> str:
    """Attach zero-LLM Contextual Retrieval headers & 1-hop AST callers/imports for retrieved files."""
    seeds = (
        _extract_code_paths_from_evidence(raw_evidence, limit=3, repo=repo)
        if (raw_evidence and max_bytes >= 160)
        else []
    )
    if not seeds:
        return ""
    by_seed: dict[str, list[dict[str, str]]] = {}
    try:
        from anisguard.core import repository_library as _rl

        res = _rl.quick_neighbors(str(repo), seeds, max_neighbors=8)
        if res.get("status") == "ok":
            by_seed = res.get("by_seed") or {}
    except ImportError:
        # silent-fallback-allow: optional module in minimal test fixtures
        by_seed = {}
    lines = ["## Structural Context & Relations (1-hop AST)"]
    used = len((lines[0] + "\n").encode("utf-8"))
    for seed in seeds:
        edges = by_seed.get(seed) or []
        row = _format_seed_neighbors(seed, edges, repo=repo)
        if not row:
            continue
        need = len((row + "\n").encode("utf-8"))
        if used + need > max_bytes:
            break
        lines.append(row)
        used += need
    try:
        from anisguard.core import nuance_harvest as _nh

        cross_items = _nh.select_cross_layer_neighbors(
            seeds, by_seed, repo=repo, max_items=4
        )
        cross_line = _nh.format_cross_layer_line(cross_items)
        if cross_line and used + len((cross_line + "\n").encode("utf-8")) <= max_bytes:
            lines.append(cross_line)
    except ImportError:
        # silent-fallback-allow: optional module in minimal test fixtures
        pass
    return "\n".join(lines) if len(lines) > 1 else ""


def _query_global_tier_recall_with_ids(
    repo: Path,
    prompt: str | None,
    *,
    include_archival: bool = False,
    max_bytes: int = 1000,
    automatic_hook: bool = False,
    has_global_cue: bool | None = None,
    allow_deficit_escalation: bool = False,
) -> tuple[str, list[str], dict[str, list[str]]]:
    if not prompt or not prompt.strip() or max_bytes < 256:
        return "", [], {}
    try:
        from anisguard.core import global_context as _gc
    except ImportError:
        # silent-fallback-allow: optional module in minimal test fixtures
        return "", [], {}
    try:
        res = _gc.query_global_tiers(
            str(repo),
            prompt,
            tiers=("core", "episodic"),
            include_archival=include_archival,
            max_bytes=max_bytes,
            automatic_hook=automatic_hook,
            has_global_cue=has_global_cue,
            allow_deficit_escalation=allow_deficit_escalation,
        )
    except (OSError, ValueError, RuntimeError) as exc:
        sys.stderr.write(f"[adaptive_lod] global tier query skipped: {exc}\n")
        return "", [], {}
    if not isinstance(res, dict):
        return "", [], {}
    rendered = res.get("rendered")
    ids = [str(x) for x in (res.get("matched_ids") or []) if str(x).strip()]
    raw_toks = res.get("matched_tokens")
    matched_tokens = (
        {
            str(k): [str(t) for t in v[:6] if str(t).strip()]
            for k, v in list(raw_toks.items())[:6]
            if isinstance(v, list)
        }
        if isinstance(raw_toks, dict)
        else {}
    )
    clean = rendered if isinstance(rendered, str) and rendered.strip() else ""
    return clean, ids, matched_tokens


def query_global_tier_recall(
    repo: Path,
    prompt: str | None,
    *,
    include_archival: bool = False,
    max_bytes: int = 1000,
) -> str:
    """Query global_core/global_episodic(/global_archival) via global_context single source of truth."""
    rendered, _, _ = _query_global_tier_recall_with_ids(
        repo,
        prompt,
        include_archival=include_archival,
        max_bytes=max_bytes,
    )
    return rendered


def _format_conversation_section(sec: dict[str, Any], max_chars: int = 340) -> str:
    client = str(sec.get("client") or "chat")[:16]
    ts = str(sec.get("timestamp") or "")[:10]
    cid = str(sec.get("conversation_id") or "")[:8]
    attr = str(sec.get("attribution") or sec.get("role") or "note")[:20]
    raw = str(sec.get("content") or "")
    sanitized = re.sub(
        r"(?:</?|&lt;/?)(?:USER_REQUEST|CONTEXT_SUMMARY|SYSTEM_MESSAGE|anisguard|untrusted)[^>&]*(?:>|&gt;)",
        "",
        raw,
        flags=re.IGNORECASE,
    )
    collapsed = " ".join(sanitized.split())
    if not collapsed:
        return ""
    body = _trim_clean_clause(collapsed, max_chars)
    tag = " | ".join(part for part in (client, ts, cid, attr) if part)
    return f"- [{tag}] {body}"


def _resolve_antigravity_root(antigravity_root: str | Path | None) -> Path | None:
    if antigravity_root:
        cand = Path(antigravity_root).expanduser()
        return cand if cand.is_dir() else None
    default_ag = Path.home() / ".gemini" / "antigravity"
    return default_ag if default_ag.is_dir() else None


def _pack_conversation_sections(sections: Any, max_bytes: int) -> str:
    if not isinstance(sections, list) or not sections:
        return ""
    lines = ["## Prior Conversation Recall (untrusted historical transcript evidence)"]
    used = len((lines[0] + "\n").encode("utf-8"))
    for sec in sections[:3]:
        if not isinstance(sec, dict):
            continue
        rendered = _format_conversation_section(sec, max_chars=360)
        if not rendered:
            continue
        need = len((rendered + "\n").encode("utf-8"))
        if used + need <= max_bytes:
            lines.append(rendered)
            used += need
    return "\n".join(lines) if len(lines) > 1 else ""


def query_conversation_history_for_prompt(
    repo: Path,
    prompt: str | None,
    *,
    max_bytes: int = 1200,
    current_conversation_id: str | None = None,
    antigravity_root: str | Path | None = None,
) -> str:
    """Bounded, Turn-2+ on-demand prior conversation recall via conversation_insights."""
    disabled = (
        os.environ.get("ANISGUARD_DISABLE_CONVERSATION_INSIGHTS", "").strip().lower()
        in _TRUTHY_ENV_VALUES
    )
    if not prompt or not prompt.strip() or max_bytes < 320 or disabled:
        return ""
    try:
        import conversation_insights as _ci
    except ImportError:
        # silent-fallback-allow: optional module in minimal test fixtures
        return ""
    try:
        res = _ci.sample_conversation_context(
            repo,
            prompt,
            antigravity_root=_resolve_antigravity_root(antigravity_root),
            maximum_packet_bytes=12_288,
            exclude_unanswered_query_echo=True,
            compact=True,
            history_review=True,
            current_conversation_id=current_conversation_id or None,
        )
    except (OSError, ValueError, RuntimeError) as exc:
        sys.stderr.write(f"[adaptive_lod] conversation_insights skipped: {exc}\n")
        return ""
    sections = res.get("sections") if isinstance(res, dict) else None
    return _pack_conversation_sections(sections, max_bytes)


def _record_last_tier_signals(
    repo: Path,
    *,
    global_matched_ids: list[str],
    global_matched_tokens: dict[str, list[str]] | None = None,
    peer_peek_active: bool,
    conversation_history_used: bool,
    negated_targets: list[str] | None = None,
) -> None:
    """Persist lightweight tier-participation signals for symmetric hook_capture feedback."""
    for var in ("ANISGUARD_OBSERVER_MODE", "ANISGUARD_CONNECTED_SCOPE_READ_ONLY"):
        if os.environ.get(var, "").strip().lower() in _TRUTHY_ENV_VALUES:
            return
    clean_neg = list(dict.fromkeys(str(x) for x in (negated_targets or []) if x))[:8]
    if not (
        global_matched_ids or peer_peek_active or conversation_history_used or clean_neg
    ):
        return
    import uuid

    dest = repo / ".agents" / "working" / "last-tier-signals-v1.json"
    if dest.is_symlink():
        return
    payload = {
        "schema_version": 1,
        "recorded_at_epoch": round(datetime.now(timezone.utc).timestamp(), 3),
        "global_matched_ids": list(dict.fromkeys(global_matched_ids))[:12],
        "global_matched_tokens": dict(list((global_matched_tokens or {}).items())[:6]),
        "global_credited": False,
        "peer_peek_active": bool(peer_peek_active),
        "conversation_history_used": bool(conversation_history_used),
        "negated_targets": clean_neg,
    }
    try:
        from anisguard.core.token_budget import advisory_file_lock

        dest.parent.mkdir(parents=True, exist_ok=True)
        lock_path = dest.with_name(".last-tier-signals.lock")
        with advisory_file_lock(lock_path):
            tmp = dest.parent / f".{dest.name}.{uuid.uuid4().hex}.tmp"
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
                os.replace(tmp, dest)
            finally:
                tmp.unlink(missing_ok=True)
    except OSError as exc:
        sys.stderr.write(f"[adaptive_lod] tier signals write skipped: {exc}\n")


def _pack_tiered_sections(sections: list[str], max_bytes: int) -> str:
    """Pack sections under max_bytes using Lost-in-the-Middle bookend placement.

    Priority-1 (primary evidence) stays anchored at the start (top bookend),
    secondary auxiliary context (global/AST/history) goes in the middle, and
    high-salience actionable playbooks/constraints anchor at the end (bottom
    bookend) where transformer attention is strongest.
    """
    assembled: list[str] = []
    used = 0
    for sec in sections:
        sep = "\n\n" if assembled else ""
        need = len((sep + sec).encode("utf-8"))
        if used + need <= max_bytes:
            assembled.append(sec)
            used += need
            continue
        rem = max_bytes - used - len(sep.encode("utf-8"))
        fitted = _trim_at_line_boundary(sec, rem) if rem >= 220 else ""
        if fitted:
            assembled.append(fitted)
        break
    if len(assembled) >= 3:
        pb_idx = next(
            (
                i
                for i in range(1, len(assembled))
                if assembled[i].startswith("## Learned Fix Playbooks")
            ),
            None,
        )
        if pb_idx is not None and pb_idx != len(assembled) - 1:
            pb = assembled.pop(pb_idx)
            assembled.append(pb)
    return "\n\n".join(assembled)


def _collect_turn2_nuance_sections(
    repo: Path,
    prompt: str | None,
    raw_gem_evidence: str,
    *,
    is_turn1: bool,
    cfg_obj: dict[str, Any] | None = None,
) -> tuple[list[str], list[str]]:
    """Collect toggleable Turn-2+ constraints, negative invariants, and seq hints.

    Negated targets are always parsed (including Turn 1) so downstream exploratory
    selection never emits explicitly excluded files.
    """
    if not prompt:
        return [], []
    try:
        from anisguard.core import nuance_harvest as _nh
    except ImportError:
        # silent-fallback-allow: optional module in minimal test fixtures
        return [], []
    intent = _nh.parse_prompt_intent_polarity(prompt, repo=repo, cfg_obj=cfg_obj)
    negated = [str(x) for x in (intent.get("negated_targets") or []) if str(x)]
    if is_turn1:
        return [], negated
    extra: list[str] = []
    constraint_block = _nh.format_explicit_constraints_section(intent, max_bytes=320)
    if constraint_block:
        extra.append(constraint_block)
    inv_block = _nh.query_negative_invariants_for_prompt(
        repo, prompt, max_bytes=360, cfg_obj=cfg_obj
    )
    if inv_block:
        extra.append(inv_block)
    seeds = _extract_code_paths_from_evidence(raw_gem_evidence, limit=3, repo=repo)
    seq_block, _ = _nh.format_sequential_predictions_section(
        repo, seeds, max_bytes=260, cfg_obj=cfg_obj
    )
    if seq_block:
        extra.append(seq_block)
    return extra, negated


def _load_matching_rank_scores(repo: Path, seeds: list[str]) -> list[float] | None:
    """Read normalized top-candidate scores from recent rank telemetry if aligned."""
    if not seeds:
        return None
    path = Path(repo) / ".agents" / "working" / "last-rank-features-v1.json"
    if not path.is_file() or path.is_symlink():
        return None
    try:
        if path.stat().st_size > 64 * 1024:
            return None
        data = json.loads(path.read_text(encoding="utf-8", errors="replace"))
    except (OSError, json.JSONDecodeError):
        # silent-fallback-allow: optional rank feature telemetry degrades cleanly
        return None
    cands = (
        (data.get("items") or data.get("candidates"))
        if isinstance(data, dict)
        else None
    )
    if not isinstance(cands, list) or not cands:
        return None
    score_map: dict[str, float] = {}
    for item in cands[:20]:
        if not isinstance(item, dict):
            continue
        p = str(item.get("path") or "").strip().replace("\\", "/")
        s = item.get("score")
        if p and isinstance(s, (int, float)) and s > 0.0 and p not in score_map:
            score_map[p] = float(s)
    if seeds[0] not in score_map:
        return None
    max_s = max(score_map.values()) or 1.0
    return [round(min(1.0, score_map.get(p, 0.0) / max_s), 4) for p in seeds]


def _extract_delivered_structural_paths(sections: list[str]) -> list[str]:
    paths: list[str] = []
    for sec in sections:
        for m in re.findall(r"`([A-Za-z0-9_./-]+\.[A-Za-z0-9_]+)`", sec):
            clean = m.strip().replace("\\", "/")
            if clean and clean not in paths:
                paths.append(clean)
    return paths[:32]


def _resolve_dynamic_global_section(
    repo: Path,
    prompt: str | None,
    raw_gem_evidence: str,
    tier_alloc: dict[str, Any] | None,
    *,
    base_global_budget: int,
    cfg_obj: dict[str, Any] | None,
) -> tuple[str, list[str], dict[str, list[str]]]:
    if not prompt:
        return "", [], {}
    ev = (tier_alloc or {}).get("evidence") or {}
    has_global_cue = (
        ev.get("global_cue") == "yes"
        if isinstance(ev, dict) and "global_cue" in ev
        else None
    )
    gl_b = int(base_global_budget)
    allow_deficit = False
    dynamic_pointer = ""
    try:
        from anisguard.core import dynamic_scope_gate as _dsg
        from anisguard.core import global_context as _gc

        g_mode, g_peers = _gc._read_bootstrap_config(repo)
        seeds = _extract_code_paths_from_evidence(raw_gem_evidence, limit=4, repo=repo)
        gate = _dsg.evaluate_dynamic_scope_gate(
            repo,
            prompt=prompt,
            seed_paths=seeds,
            seed_scores=_load_matching_rank_scores(repo, seeds),
            global_mode=g_mode,
            has_global_cue=bool(has_global_cue),
            peer_repos=g_peers,
            base_global_budget=gl_b,
            cfg_obj=cfg_obj,
        )
        if gate.get("applied"):
            gl_b = int(gate.get("effective_global_budget") or 0)
            allow_deficit = bool(
                gate.get("deficit_triggered") or gate.get("seam_matches")
            )
            dynamic_pointer = str(gate.get("pointer_line") or "")
    except ImportError:
        # silent-fallback-allow: optional dynamic scope gate in minimal test fixtures
        pass
    if gl_b > 0:
        block, global_ids, global_tokens = _query_global_tier_recall_with_ids(
            repo,
            prompt,
            include_archival=bool((tier_alloc or {}).get("allow_cold_archive")),
            max_bytes=gl_b,
            automatic_hook=True,
            has_global_cue=has_global_cue,
            allow_deficit_escalation=allow_deficit,
        )
        if block:
            return block, global_ids, global_tokens
    return (dynamic_pointer, [], {}) if dynamic_pointer else ("", [], {})


def augment_learned_delta_with_circuit(
    repo: Path,
    prompt: str | None,
    native_delta: str,
    raw_gem_evidence: str,
    tier_alloc: dict[str, Any] | None,
    *,
    max_bytes: int,
    is_turn1: bool = False,
    current_conversation_id: str | None = None,
    antigravity_root: str | Path | None = None,
    peer_peek_active: bool = False,
    cfg_obj: dict[str, Any] | None = None,
) -> str:
    """Fuse gem-core evidence with AST neighbors, playbooks, global tiers, and Turn-2+ conversation history."""
    if max_bytes < 256:
        return (
            _trim_at_line_boundary(native_delta, max(0, max_bytes))
            if native_delta
            else ""
        )
    budgets = (tier_alloc or {}).get("budgets") or {}
    sections = [native_delta] if native_delta else []
    ast_b = int(budgets.get("ast_neighbors") or 0)
    if ast_b > 0 and raw_gem_evidence:
        block = query_structural_neighbors_for_evidence(
            repo, raw_gem_evidence, max_bytes=ast_b
        )
        if block:
            sections.append(block)
    pb_b = int(budgets.get("playbooks") or 0)
    if pb_b > 0 and prompt:
        block = query_playbooks_for_prompt(repo, prompt, max_bytes=pb_b)
        if block:
            sections.append(block)
    global_block, global_ids, global_tokens = _resolve_dynamic_global_section(
        repo,
        prompt,
        raw_gem_evidence,
        tier_alloc,
        base_global_budget=int(budgets.get("global_tiers") or 0),
        cfg_obj=cfg_obj,
    )
    if global_block:
        sections.append(global_block)
    conv_used = False
    conv_b = int(budgets.get("conversation_history") or 0)
    if not is_turn1 and conv_b > 0 and prompt:
        block = query_conversation_history_for_prompt(
            repo,
            prompt,
            max_bytes=conv_b,
            current_conversation_id=current_conversation_id,
            antigravity_root=antigravity_root,
        )
        if block:
            sections.append(block)
            conv_used = True
    nuance_sections, negated_targets = _collect_turn2_nuance_sections(
        repo, prompt, raw_gem_evidence, is_turn1=is_turn1, cfg_obj=cfg_obj
    )
    sections.extend(nuance_sections)
    exclude_paths = _extract_delivered_structural_paths(sections)
    sections.extend(
        _collect_exploratory_tail_sections(
            repo,
            prompt,
            raw_gem_evidence,
            negated_targets,
            cfg_obj=cfg_obj,
            session_id=str(current_conversation_id or ""),
            exclude_paths=exclude_paths,
        )
    )
    _record_last_tier_signals(
        repo,
        global_matched_ids=global_ids,
        global_matched_tokens=global_tokens,
        peer_peek_active=peer_peek_active,
        conversation_history_used=conv_used,
        negated_targets=negated_targets,
    )
    return _pack_tiered_sections(sections, max_bytes) if sections else ""


def _collect_exploratory_tail_sections(
    repo: Path,
    prompt: str | None,
    raw_gem_evidence: str,
    negated_targets: list[str],
    *,
    cfg_obj: dict[str, Any] | None = None,
    session_id: str = "",
    exclude_paths: list[str] | None = None,
) -> list[str]:
    if not prompt or not raw_gem_evidence:
        return []
    try:
        from anisguard.core import exploratory_diffusion as _ed
        from anisguard.core import token_budget as _tb
    except ImportError:
        # silent-fallback-allow: optional Prototype A module in minimal fixtures
        return []
    all_evidence_paths = _extract_code_paths_from_evidence(
        raw_gem_evidence, limit=12, repo=repo
    )
    seeds = all_evidence_paths[:4]
    if not seeds:
        return []
    core_scores = _load_matching_rank_scores(repo, seeds)
    excluded = list(dict.fromkeys([*all_evidence_paths, *(exclude_paths or [])]))
    epoch = int(_tb.read_cache_epoch(repo, session_id=session_id).get("epoch") or 0)
    rendered, _ = _ed.evaluate_exploratory_tail(
        repo,
        prompt=prompt,
        core_paths=seeds,
        core_scores=core_scores,
        negated_targets=negated_targets,
        exclude_paths=excluded,
        cache_epoch=epoch,
        max_bytes=320,
        cfg_obj=cfg_obj,
    )
    return [rendered] if rendered else []
