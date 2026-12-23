"""Read how full a conversation is, for whichever AI client and model is in use.

Clients report token use in different shapes, and some never state the model's
limit. This module keeps those differences in one place:

- `usage_tokens` understands each provider's usage record.
- `read_transcript` finds the newest usage record, model and limit in a client's
  conversation log.
- `known_window` finds a model's limit from the owner's settings, then from what a
  client reported earlier, then from the published limits listed here.

A limit set by the owner always wins, then the one the client reports now. Reported
limits are remembered, so new models are learned from use. Nothing here contacts a
network service, and only model names and limits are stored.
"""

from __future__ import annotations

import json
import os
import re
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

FIRST_TAIL_BYTES = 64 * 1024
MAX_TAIL_BYTES = 4 * 1024 * 1024
MAX_SETTINGS_BYTES = 1024 * 1024
MAX_LEARNED_MODELS = 200
MIN_WINDOW = 2_048
MAX_WINDOW = 100_000_000
# Claude Code's default compaction size on models with a native 1M context.
CLAUDE_DEFAULT_COMPACT_WINDOW = 400_000

# Published context limits in tokens, by model family. The longest match wins, so
# a specific family can differ from its parent. Prefer a value the client reports;
# add an entry only from the provider's own documentation.
MODEL_CONTEXT_WINDOWS: dict[str, int] = {
    "gemini-2.5-pro": 1_000_000,
    "gemini-2.5-flash": 1_000_000,
    "gemini-3": 1_000_000,
    "gemini-4": 1_000_000,
    "carbon": 1_000_000,
    "hydrogen": 1_000_000,
    "neon": 1_000_000,
    "claude": 200_000,
    "claude-fable": 1_000_000,
    "claude-haiku-5-5": 1_000_000,
    "claude-opus-4-7": 1_000_000,
    "claude-opus-4-8": 1_000_000,
    "claude-opus-5": 1_000_000,
    "claude-sonnet-5": 1_000_000,
    "claude-sonnet-4": 200_000,
    "claude-opus-4": 200_000,
    "claude-3-7": 200_000,
    "claude-3-5": 200_000,
    "gpt-5-codex": 256_000,
    "gpt-5": 400_000,
    "gpt-4.1": 1_000_000,
    "gpt-4o": 128_000,
    "deepseek-flash": 1_000_000,
    "deepseek-v4": 1_000_000,
    "deepseek-r1": 128_000,
    "deepseek-chat": 128_000,
    "deepseek-reasoner": 128_000,
    "glm-4.5": 128_000,
    "qwen": 128_000,
    "llama": 128_000,
    "codex": 256_000,
    "o4-mini": 200_000,
    "o3": 200_000,
}
_SHORT_FAMILIES = frozenset({"o3", "o4-mini"})

# Where each client keeps the usage record of one reply. The empty path is a
# client that writes the counts directly on the record; `_ROOT_COUNTS` names the
# field that identifies it.
_USAGE_PATHS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("codex", ("payload", "info", "last_token_usage")),
    ("codex", ("info", "last_token_usage")),
    ("claude", ("message", "usage")),
    ("generic", ("response", "usage")),
    ("generic", ("usage",)),
    ("gemini", ("usageMetadata",)),
    ("antigravity", ()),
    ("ollama", ()),
)
_ROOT_COUNTS = {"antigravity": "output_tokens", "ollama": "prompt_eval_count"}
_MODEL_PATHS = (("message", "model"), ("payload", "model"), ("response", "model"))
_WINDOW_PATHS = (("payload", "info"), ("info",), ())


@dataclass(frozen=True)
class ContextReading:
    """One exact reading from a client's own record of a conversation."""

    used: int
    window: int | None
    model: str
    client: str


def positive_int(value: Any) -> int | None:
    if isinstance(value, int) and not isinstance(value, bool) and value > 0:
        return value
    return None


def valid_window(value: Any) -> int | None:
    number = positive_int(value)
    return number if number and MIN_WINDOW <= number <= MAX_WINDOW else None


def _first(usage: dict[str, Any], *names: str) -> int:
    return next((n for name in names if (n := positive_int(usage.get(name)))), 0)


def request_tokens(usage: Any) -> int | None:
    """Return the context a client says it sent, leaving out a reply in progress."""
    if not isinstance(usage, dict):
        return None
    replies = {"output_tokens", "completion_tokens"}
    sent = {name: value for name, value in usage.items() if name not in replies}
    return usage_tokens(sent) or usage_tokens(usage)


def usage_tokens(usage: Any) -> int | None:
    """Return the context one reply occupied, from any supported usage record."""
    if not isinstance(usage, dict):
        return None
    total = _first(usage, "total_tokens", "totalTokenCount", "total_token_count")
    if total:
        return total
    sent = _first(
        usage,
        "input_tokens",
        "prompt_tokens",
        "promptTokenCount",
        "prompt_token_count",
        "prompt_eval_count",
    )
    # Without a total, these providers count cached input apart from new input.
    cached = _first(usage, "cache_read_input_tokens", "cache_read_tokens") + _first(
        usage, "cache_creation_input_tokens", "cache_creation_tokens"
    )
    received = _first(
        usage,
        "output_tokens",
        "completion_tokens",
        "candidatesTokenCount",
        "candidates_token_count",
        "eval_count",
    ) + _first(usage, "thoughtsTokenCount", "thoughts_token_count")
    return (sent + cached + received) or None


def _at(record: Any, path: tuple[str, ...]) -> Any:
    for name in path:
        record = record.get(name) if isinstance(record, dict) else None
    return record


def _record_usage(record: dict[str, Any]) -> tuple[int, str] | None:
    # A subagent's replies and an owner's message are not this conversation's size.
    if record.get("isSidechain") or record.get("type") == "user":
        return None
    for client, path in _USAGE_PATHS:
        usage = _at(record, path)
        if not path and _ROOT_COUNTS[client] not in record:
            continue
        used = usage_tokens(usage)
        if used:
            return used, client
    return None


def _record_model(record: dict[str, Any]) -> str:
    for path in (*_MODEL_PATHS, ("model",)):
        model = _at(record, path)
        if isinstance(model, str) and model.strip() and not model.startswith("<"):
            return model.strip()[:120]
    return ""


def _newest_records(path: Path, base: int) -> Iterator[dict[str, Any]]:
    """Yield whole JSON records, newest first, reading only as much as needed."""
    size = path.stat().st_size
    base = base if 0 <= base <= size else 0
    span, end = FIRST_TAIL_BYTES, size
    pending = b""
    with open(path, "rb") as stream:
        while end > base and size - end < MAX_TAIL_BYTES:
            start = max(base, end - span)
            stream.seek(start)
            lines = (stream.read(end - start) + pending).split(b"\n")
            pending = b"" if start == base else lines.pop(0)
            for line in reversed(lines):
                try:
                    record = json.loads(line) if line.strip() else None
                except ValueError:
                    # silent-fallback-allow: the newest line may still be partial
                    continue
                if isinstance(record, dict):
                    yield record
            end, span = start, span * 2


def read_transcript(
    transcript_path: str | Path, *, baseline_bytes: int = 0
) -> ContextReading | None:
    """Return the newest exact reading since the last compaction, if there is one."""
    path = Path(transcript_path)
    found: tuple[int, str] | None = None
    window: int | None = None
    try:
        if path.is_symlink() or not path.is_file():
            return None
        for record in _newest_records(path, baseline_bytes):
            if found is None:
                found = _record_usage(record)
                if found is None:
                    continue
                window = next(
                    (
                        value
                        for where in _WINDOW_PATHS
                        if isinstance(at := _at(record, where), dict)
                        and (value := valid_window(at.get("model_context_window")))
                    ),
                    None,
                )
            model = _record_model(record)
            if model:
                return ContextReading(found[0], window, model, found[1])
    except OSError:
        # silent-fallback-allow: a transcript may be absent or rotated mid-turn
        return None
    return ContextReading(found[0], window, "", found[1]) if found else None


def normalize_model(name: str | None) -> str:
    """Reduce provider spellings of one model to a stable name."""
    text = str(name or "").strip().lower()
    text = re.sub(r"\[[^\]]*\]$|:[a-z0-9._-]+$", "", text)
    text = text.rsplit("/", 1)[-1]
    return re.sub(r"^(?:[a-z]{2,6}\.)?(?:anthropic|deepseek|meta|qwen)\.", "", text)


def _matches(family: str, name: str) -> bool:
    hyphenated = name.replace(".", "-")
    if family in _SHORT_FAMILIES:
        pattern = rf"(?:^|[^a-z0-9]){re.escape(family)}(?:$|[^a-z0-9])"
        return bool(re.search(pattern, name) or re.search(pattern, hyphenated))
    return family in name or family in hyphenated


def _longest_match(table: dict[str, int], name: str) -> str | None:
    return max((f for f in table if _matches(f, name)), key=len, default=None)


def registry_path() -> Path:
    override = os.environ.get("ANISGUARD_MODEL_WINDOWS_PATH", "").strip()
    if override:
        return Path(override).expanduser()
    home = Path(os.environ.get("ANISGUARD_USER_HOME") or Path.home())
    return home / ".anisguard" / "learning" / "model-windows-v1.json"


def _load_registry() -> dict[str, dict[str, Any]]:
    path = registry_path()
    empty: dict[str, dict[str, Any]] = {"owner": {}, "learned": {}}
    try:
        if path.is_symlink():
            return empty
        with open(path, "rb") as stream:
            data = json.loads(stream.read(MAX_SETTINGS_BYTES))
    except (OSError, ValueError):
        # silent-fallback-allow: no limits have been recorded on this computer yet
        return empty
    if not isinstance(data, dict):
        return empty
    return {
        key: value if isinstance(value := data.get(key), dict) else {} for key in empty
    }


def owner_window(model: str | None) -> tuple[int, str] | None:
    """Return the limit the owner set for this model, if there is one."""
    name = normalize_model(model)
    owner = {
        str(family).lower(): window
        for family, value in _load_registry()["owner"].items()
        if (window := valid_window(value))
    }
    family = _longest_match(owner, name) if name else None
    return (owner[family], f"owner:{family}") if family else None


def known_window(model: str | None, client: str = "") -> tuple[int, str] | None:
    """Return `(limit, source)` for a model whose client did not report one."""
    name = normalize_model(model)
    if not name:
        return None
    if chosen := owner_window(model):
        return chosen
    registry = _load_registry()
    learned = {
        key: window
        for key, value in registry["learned"].items()
        if isinstance(value, dict) and (window := valid_window(value.get("window")))
    }
    # The same model can have a different limit in each client.
    exact = f"{client}/{name}"
    others = [key for key in learned if key.rsplit("/", 1)[-1] == name]
    if exact in learned or others:
        key = exact if exact in learned else min(others, key=lambda k: learned[k])
        return learned[key], f"learned:{key}"
    family = _longest_match(MODEL_CONTEXT_WINDOWS, name)
    if family:
        return MODEL_CONTEXT_WINDOWS[family], f"model_table:{family}"
    return None


def learn_window(model: str | None, client: str, window: int | None) -> bool:
    """Remember a limit that a client reported, so other sessions can use it."""
    from anisguard.core.token_budget import (
        advisory_file_lock,
        atomic_write_json_secure,
    )

    name, limit = normalize_model(model), valid_window(window)
    if not name or limit is None:
        return False
    key = f"{client or 'unknown'}/{name}"[:160]
    current = _load_registry()["learned"].get(key)
    if isinstance(current, dict) and current.get("window") == limit:
        return False
    path = registry_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    with advisory_file_lock(path.with_name(f".{path.name}.lock")):
        registry = _load_registry()
        learned = {k: v for k, v in registry["learned"].items() if k != key}
        learned[key] = {
            "window": limit,
            "reported_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        }
        newest = sorted(learned, key=lambda k: str(learned[k].get("reported_at")))
        kept = {k: learned[k] for k in newest[-MAX_LEARNED_MODELS:]}
        atomic_write_json_secure(
            path, {"schema_version": 1, "owner": registry["owner"], "learned": kept}
        )
    return True


def _token_setting(value: Any) -> int | None:
    if isinstance(value, str):
        match = re.fullmatch(r"\s*(\d+)\s*([kKmM]?)\s*", value)
        if match is None:
            return None
        scale = {"": 1, "k": 1_000, "m": 1_000_000}[match.group(2).lower()]
        return positive_int(int(match.group(1)) * scale)
    return positive_int(value)


def _claude_compact_setting(path: Path, model: str) -> Any:
    """Return one settings file's compaction size for this model, or None."""
    try:
        with open(path, "rb") as stream:
            settings = json.loads(stream.read(MAX_SETTINGS_BYTES))
    except (OSError, ValueError):
        # silent-fallback-allow: every settings file is optional
        return None
    if not isinstance(settings, dict):
        return None
    models = settings.get("modelSettings")
    entry = models.get(model.split("[", 1)[0]) if isinstance(models, dict) else None
    for source in (entry, settings):
        if isinstance(source, dict) and source.get("autoCompactWindow") is not None:
            return source["autoCompactWindow"]
    return None


def claude_compact_window(
    model: str, window: int | None, repo: Path | None = None
) -> int | None:
    """Return the size at which Claude Code will compact, when it can be known.

    Claude Code uses the first of: its environment variable, the repository's local
    settings, the repository's shared settings, then the user's settings.
    """
    chosen = _token_setting(os.environ.get("CLAUDE_CODE_AUTO_COMPACT_WINDOW"))
    if chosen is not None:
        return chosen
    user = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")
    files = [user / "settings.json"]
    if repo is not None:
        project = Path(repo) / ".claude"
        files = [project / "settings.local.json", project / "settings.json", *files]
    for path in files:
        setting = _claude_compact_setting(path, model)
        if setting is not None:
            chosen = _token_setting(setting)
            break
    if chosen is None and (window or 0) >= 1_000_000:
        return CLAUDE_DEFAULT_COMPACT_WINDOW
    return chosen
