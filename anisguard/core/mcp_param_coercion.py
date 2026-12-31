"""Schema-driven tolerant MCP parameter coercion with fail-closed security guards.

Normalizes common client serialization quirks (stringified booleans/integers/floats,
JSON-encoded arrays/objects, single-item arrays, and camelCase -> snake_case
property aliases) strictly against a tool's declared JSON Schema while refusing
to loosen security-sensitive fields (`repo_scope`, hashes, approval tokens).
"""

from __future__ import annotations

import json
import math
import re
from typing import Any

_CAMEL_SPLIT_RE = re.compile(r"([a-z0-9])([A-Z])")
_NO_COERCE_FIELDS = frozenset(
    {
        "repo_scope",
        "preview_sha256",
        "expected_pre_hash",
        "expected_post_hash",
        "confirm_token",
        "runtime_id",
        "sha256",
        "gap_cycle",
        "preliminary_query_id",
        "gap_source_question_id",
        "gap_query",
        "gap_reason",
    }
)
_BOOL_TRUE = frozenset({"true", "1", "yes", "on"})
_BOOL_FALSE = frozenset({"false", "0", "no", "off"})


def _camel_to_snake(name: str) -> str:
    return _CAMEL_SPLIT_RE.sub(r"\1_\2", name).replace("-", "_").lower()


def _schema_types(prop_schema: dict[str, Any]) -> set[str]:
    raw_type = prop_schema.get("type")
    if isinstance(raw_type, str):
        return {raw_type}
    if isinstance(raw_type, list):
        return {str(t) for t in raw_type if isinstance(t, str)}
    return set()


def _coerce_bool(val: Any) -> tuple[Any, bool]:
    if isinstance(val, bool):
        return val, False
    if isinstance(val, str):
        low = val.strip().lower()
        if low in _BOOL_TRUE:
            return True, True
        if low in _BOOL_FALSE:
            return False, True
    if isinstance(val, int) and val in (0, 1):
        return bool(val), True
    return val, False


def _coerce_int(val: Any) -> tuple[Any, bool]:
    if isinstance(val, int) and not isinstance(val, bool):
        return val, False
    if isinstance(val, str):
        s = val.strip()
        if s and (s.isdigit() or (s[0] in "+-" and s[1:].isdigit())):
            return int(s), True
    return val, False


def _coerce_number(val: Any) -> tuple[Any, bool]:
    if isinstance(val, (int, float)) and not isinstance(val, bool):
        return val, False
    if isinstance(val, str):
        try:
            parsed = float(val.strip())
        except ValueError:
            return val, False
        if math.isfinite(parsed):
            return parsed, True
    return val, False


def _coerce_array(val: Any, prop_schema: dict[str, Any]) -> tuple[Any, bool]:
    if isinstance(val, list):
        return val, False
    if isinstance(val, str):
        stripped = val.strip()
        if stripped.startswith("[") and stripped.endswith("]"):
            try:
                parsed = json.loads(stripped)
            except json.JSONDecodeError:
                parsed = None
            if isinstance(parsed, list):
                return parsed, True
        item_schema = prop_schema.get("items")
        if (
            stripped
            and isinstance(item_schema, dict)
            and item_schema.get("type") == "string"
        ):
            return [stripped], True
    return val, False


def _coerce_object(val: Any) -> tuple[Any, bool]:
    if isinstance(val, dict):
        return val, False
    if isinstance(val, str):
        stripped = val.strip()
        if stripped.startswith("{") and stripped.endswith("}"):
            try:
                parsed = json.loads(stripped)
            except json.JSONDecodeError:
                parsed = None
            if isinstance(parsed, dict):
                return parsed, True
    return val, False


def _coerce_value(val: Any, prop_schema: dict[str, Any]) -> tuple[Any, bool]:
    if val is None or not isinstance(prop_schema, dict):
        return val, False
    types = _schema_types(prop_schema)
    handlers = (
        ("boolean", lambda v: _coerce_bool(v)),
        ("integer", lambda v: _coerce_int(v)),
        ("number", lambda v: _coerce_number(v)),
        ("array", lambda v: _coerce_array(v, prop_schema)),
        ("object", lambda v: _coerce_object(v)),
    )
    for type_name, fn in handlers:
        if type_name not in types:
            continue
        coerced, changed = fn(val)
        if changed:
            return coerced, True
    return val, False


def coerce_tool_arguments(
    arguments: Any,
    input_schema: dict[str, Any] | None,
) -> tuple[dict[str, Any], list[str]]:
    """Return `(coerced_arguments, notes)` normalized safely against `input_schema`."""
    if not isinstance(arguments, dict):
        return {}, []
    if not isinstance(input_schema, dict):
        return dict(arguments), []
    properties = input_schema.get("properties")
    if not isinstance(properties, dict) or not properties:
        return dict(arguments), []

    out: dict[str, Any] = {}
    notes: list[str] = []

    # Pass 1: resolve camelCase / kebab-case aliases when canonical key exists and is absent.
    for key, val in arguments.items():
        if key in properties:
            out[key] = val
            continue
        snake = _camel_to_snake(str(key))
        if snake in properties and snake not in arguments and snake not in out:
            out[snake] = val
            notes.append(f"alias:{key}->{snake}")
        else:
            out[key] = val

    # Pass 2: coerce scalar/container values strictly for declared non-security properties.
    for key, prop_schema in properties.items():
        if key not in out or key in _NO_COERCE_FIELDS:
            continue
        coerced, changed = _coerce_value(out[key], prop_schema)
        if changed:
            out[key] = coerced
            notes.append(f"coerced:{key}")

    return out, notes
