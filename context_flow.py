"""AnisGuard ContextFlow: Hybrid MCP Execution & Token Compression Engine.

Implements a composite tool execution pipeline combining:
1. Declarative Execution DAG (FlowMCP Trajectory Execution) — executing multi-step
   tool chains in a single round-trip without intermediate context history bloat.
2. Local Orchestration Gateway — keeping intermediate verbose JSON out of the prompt.
3. Hybrid AST Skeletonization & Extractive Query-Overlap Selection — extracting function and class
   signatures with type annotations, defaults, and return types; selecting query-salient sentences.
4. Safe In-Block Prose Compression — condensing prose without dropping context-dependent
   fields across distinct structured records.
5. Bidirectional Boundary & Quarantine Isolation (arXiv:2605.07836 safeguard).
6. Recursive Schema Minification — reducing schema description bloat while preserving
   nested object/array validation contracts.
"""

from __future__ import annotations

import argparse
import ast
import copy
import json
import math
import re
import sys
import time
import uuid
from pathlib import Path
from typing import Any, Callable

# Authorized tools permitted within a ContextFlow pipeline
PERMITTED_FLOW_TOOLS = {
    "query_memory",
    "get_file_skeleton",
    "read_file_chunk",
    "query_relationships",
    "get_workflow_profile",
    "repository_library_inspect",
    "get_repository_dossier",
    "query_repository_library",
}

_WORD_RE = re.compile(r"[A-Za-z0-9_]{2,}")
_CODE_FENCE_RE = re.compile(r"```[a-zA-Z]*\n?(.*?)\n?```", re.DOTALL)
_PATH_TRAVERSAL_RE = re.compile(r"(?:^|[\\/])\.\.(?:[\\/]|$)")
_SOURCE_LOCATOR_RE = re.compile(
    r"^[ \t]*(?:[-*][ \t]+)?\**(?:path|source(?:[ _-]path|[ _-]locator)?|"
    r"provenance|lines?|line[ _-](?:start|end|range)):\**[ \t]*\S"
    r"|^[ \t]*\d+[ \t]*\|"
    r"|\b[\w./\\-]+\.[a-z][a-z0-9]*(?::\d+|#L\d+)"
    r"|\bLines? \d+(?:-\d+)?\b",
    re.IGNORECASE | re.MULTILINE,
)
_TOOL_DESCRIPTION_BYTES = 512
_SCHEMA_DESCRIPTION_BYTES = 256

FLOW_TOOL_DEFINITION = {
    "name": "execute_context_flow",
    "description": (
        "Execute a flow through the native gateway under its 60-second whole-flow "
        "deadline, returning one consolidated, quarantined evidence packet. Direct "
        "Python calls are not subject to this gateway deadline; timeout returns a "
        "bounded failure response. Guarded source-file steps currently require "
        "POSIX; Windows source-file steps refuse."
    ),
    "inputSchema": {
        "type": "object",
        "properties": {
            "repo_scope": {
                "type": "string",
                "description": "Exact canonical process-bound repository path.",
            },
            "steps": {
                "type": "array",
                "minItems": 1,
                "maxItems": 10,
                "description": "Ordered pipeline steps to execute.",
                "items": {
                    "type": "object",
                    "properties": {
                        "id": {
                            "type": "string",
                            "minLength": 1,
                            "maxLength": 64,
                            "description": "Step identifier (e.g. 'search', 's1').",
                        },
                        "tool": {
                            "type": "string",
                            "enum": sorted(list(PERMITTED_FLOW_TOOLS)),
                            "description": "Target tool to execute.",
                        },
                        "args": {
                            "type": "object",
                            "description": "Tool parameters; supports $steps.<id>.<field> references.",
                        },
                    },
                    "required": ["id", "tool", "args"],
                },
            },
            "compression": {
                "type": "string",
                "enum": ["hybrid", "skeleton", "extractive", "none"],
                "default": "hybrid",
                "description": (
                    "Strategies: 'hybrid' folds code and extracts prose, 'skeleton' "
                    "folds code, 'extractive' extracts prose, and 'none' skips "
                    "optional compression; tool policies and the flow byte limit still apply."
                ),
            },
            "query_focus": {
                "type": "string",
                "maxLength": 500,
                "description": "Optional focus query used to guide extractive sentence scoring across steps.",
            },
            "max_response_bytes": {
                "type": "integer",
                "minimum": 1024,
                "maximum": 32768,
                "default": 8192,
                "description": "Strict UTF-8 byte ceiling for the consolidated response.",
            },
        },
        "required": ["repo_scope", "steps"],
    },
}


# ── AST Code Skeletonization ───────────────────────────────────────────


def skeletonize_python(code: str) -> str:
    """Extract structural Python AST signatures, preserving annotations, defaults, and return types."""
    try:
        tree = ast.parse(code)
        new_body = []
        for node in tree.body:
            if isinstance(node, ast.ClassDef):
                class_body = []
                doc = ast.get_docstring(node)
                if doc:
                    class_body.append(
                        ast.Expr(value=ast.Constant(value=doc.splitlines()[0][:100]))
                    )
                for item in node.body:
                    if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                        fdoc = ast.get_docstring(item)
                        if fdoc:
                            item.body = [
                                ast.Expr(
                                    value=ast.Constant(value=fdoc.splitlines()[0][:80])
                                ),
                                ast.Expr(value=ast.Constant(value=Ellipsis)),
                            ]
                        else:
                            item.body = [ast.Expr(value=ast.Constant(value=Ellipsis))]
                        class_body.append(item)
                node.body = class_body or [ast.Pass()]
                new_body.append(node)
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                fdoc = ast.get_docstring(node)
                if fdoc:
                    node.body = [
                        ast.Expr(value=ast.Constant(value=fdoc.splitlines()[0][:80])),
                        ast.Expr(value=ast.Constant(value=Ellipsis)),
                    ]
                else:
                    node.body = [ast.Expr(value=ast.Constant(value=Ellipsis))]
                new_body.append(node)
        tree.body = new_body
        ast.fix_missing_locations(tree)
        unparsed = ast.unparse(tree)
        return unparsed if unparsed.strip() else "# No top-level declarations found."
    except Exception:
        return skeletonize_regex(code)


def skeletonize_regex(code: str) -> str:
    """Regex structural skeletonizer for JS/TS/C++/generic source code."""
    skeletons = []
    pattern = re.compile(
        r"^(?:export\s+)?(?:async\s+)?(?:class|struct|interface|function|def|fn|const|let|var)\s+[a-zA-Z0-9_]+\b[^{;]*",
        re.MULTILINE,
    )
    for match in pattern.finditer(code):
        skeletons.append(match.group(0).strip() + " { ... }")
    return "\n".join(skeletons) if skeletons else "# No structural declarations found."


def compress_code_blocks(text: str) -> str:
    """Fold code blocks within text to their structural signatures."""

    def _replacer(m: re.Match) -> str:
        code = m.group(1)
        if "def " in code or "class " in code:
            skel = skeletonize_python(code)
        else:
            skel = skeletonize_regex(code)
        return f"```\n[AST SKELETONIZED]\n{skel}\n```"

    return _CODE_FENCE_RE.sub(_replacer, text)


# ── Extractive Term-Overlap Sieve ──────────────────────────────────────


def tokenize(text: str) -> list[str]:
    return [w.lower() for w in _WORD_RE.findall(text)]


def score_sentences(
    sentences: list[str], query_tokens: list[str]
) -> list[tuple[float, str]]:
    """Score sentences using query term-overlap with square-root length normalization."""
    if not query_tokens:
        return [(1.0, s) for s in sentences]
    q_set = set(query_tokens)
    scored = []
    for s in sentences:
        s_tokens = tokenize(s)
        if not s_tokens:
            continue
        overlap = sum(1 for t in s_tokens if t in q_set)
        score = overlap / (math.sqrt(len(s_tokens)) + 1.0)
        scored.append((score, s))
    scored.sort(key=lambda x: x[0], reverse=True)
    return scored


def has_source_locators(text: str) -> bool:
    """Recognize source metadata or numbered evidence that must stay together."""
    return _SOURCE_LOCATOR_RE.search(text) is not None


def compress_prose(text: str, query: str, max_sentences: int = 4) -> str:
    """Select top-K informative sentences based on query term-overlap."""
    if "```" in text or "<untrusted_" in text or has_source_locators(text):
        return text
    try:
        json.loads(text)
        return text
    except (TypeError, ValueError):
        pass
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    keyed_lines = [
        line for line in lines if re.match(r"^[-*]?\s*[\w][\w ./-]{0,63}:\s+\S", line)
    ]
    if len(keyed_lines) >= 2:
        return text
    if sum("|" in line for line in lines) >= 2:
        return text
    if len(lines) <= max_sentences:
        return text
    q_tokens = tokenize(query)
    scored = score_sentences(lines, q_tokens)
    remaining = [sentence for _, sentence in scored[:max_sentences]]
    selected = []
    for line in lines:
        if line in remaining:
            selected.append(line)
            remaining.remove(line)
    return "\n".join(selected)


def _path_mentions(text: str) -> list[tuple[int, str]]:
    """Find complete quoted paths before considering overlapping plain matches."""
    from anisguard.core.source_graph import _SOURCE_EXTENSIONS

    document_extensions = {".json", ".md", ".txt", ".html", ".css", ".sh"}
    extensions = sorted(_SOURCE_EXTENSIONS | document_extensions, key=len, reverse=True)
    extension_pattern = "(?:" + "|".join(re.escape(ext) for ext in extensions) + ")"
    quoted_pattern = re.compile(
        rf"(?P<quote>[\"'`])(?P<quoted>(?:(?!(?P=quote))[^\r\n])*?{extension_pattern})(?P=quote)"
    )
    plain_pattern = re.compile(
        rf"(?<![\w])(?P<plain>(?:[A-Za-z]:)?[/\\\w.-]+{extension_pattern})(?![\w])"
    )

    matches = []
    quoted_ranges = []
    for match in quoted_pattern.finditer(text):
        matches.append((match.start(), match.group("quoted")))
        quoted_ranges.append((match.start(), match.end()))
    quote_index = 0
    for match in plain_pattern.finditer(text):
        while (
            quote_index < len(quoted_ranges)
            and quoted_ranges[quote_index][1] <= match.start()
        ):
            quote_index += 1
        if (
            quote_index < len(quoted_ranges)
            and quoted_ranges[quote_index][0]
            <= match.start()
            < quoted_ranges[quote_index][1]
        ):
            continue
        matches.append((match.start(), match.group("plain")))

    return matches


def extract_candidate_paths(text: str, scope_root: str = "") -> list[str]:
    """Extract eligible scoped paths from prose, accepting quoted names with spaces."""
    seen: set[str] = set()
    paths: list[str] = []
    scope = Path(scope_root).resolve() if scope_root else None
    for _, captured in sorted(_path_mentions(text), key=lambda item: item[0]):
        raw_path = captured.replace("\\", "/")
        if (
            "://" in raw_path
            or _PATH_TRAVERSAL_RE.search(raw_path)
            or ".git/" in raw_path
        ):
            continue

        if scope is None:
            # Preserve the legacy no-scope result shape for existing callers.
            rel = raw_path.lstrip("./")
        else:
            candidate = Path(raw_path)
            if not candidate.is_absolute():
                candidate = scope / candidate
            try:
                resolved = candidate.resolve()
                rel = resolved.relative_to(scope).as_posix()
            except (OSError, ValueError, RuntimeError):
                continue
            if not resolved.is_file():
                continue

        if rel and rel not in seen:
            seen.add(rel)
            paths.append(rel)
    return paths


# ── Parameter Templating & Resolution ──────────────────────────────────


class ContextFlowExecutionError(ValueError):
    pass


class ByteLimitedToolEvidence(str):
    """Trusted gateway marker that a tool's text reached its own byte cap."""


def resolve_parameter(value: Any, state: dict[str, Any]) -> Any:
    """Resolve dynamic $steps.<step_id>.<key> references from previous outputs.

    Raises ContextFlowExecutionError if a referenced step or attribute cannot be resolved.
    """
    if isinstance(value, str):
        if value.startswith("$steps."):
            parts = value[7:].split(".")
            curr = state.get("steps", {})
            for p in parts:
                if isinstance(curr, dict):
                    if p not in curr:
                        raise ContextFlowExecutionError(
                            f"Unresolved step reference: field '{p}' not found in '{value}'"
                        )
                    curr = curr.get(p)
                elif isinstance(curr, list) and p.isdigit():
                    idx = int(p)
                    if idx >= len(curr):
                        raise ContextFlowExecutionError(
                            f"Unresolved step reference: index {idx} out of range in '{value}'"
                        )
                    curr = curr[idx]
                else:
                    raise ContextFlowExecutionError(
                        f"Unresolved step reference: cannot navigate '{p}' in '{value}'"
                    )
            return curr
        return value
    elif isinstance(value, dict):
        return {k: resolve_parameter(v, state) for k, v in value.items()}
    elif isinstance(value, list):
        return [resolve_parameter(item, state) for item in value]
    return value


def _utf8_truncate(text: str, max_bytes: int) -> str:
    """Truncate text so its UTF-8 encoded length is <= max_bytes without breaking multibyte chars."""
    if max_bytes <= 0:
        return ""
    encoded = text.encode("utf-8", errors="replace")
    if len(encoded) <= max_bytes:
        return text
    return encoded[:max_bytes].decode("utf-8", errors="ignore")


def _wrapped_json(packet: dict[str, Any]) -> tuple[str, str, int]:
    raw_json = json.dumps(packet, ensure_ascii=False, separators=(",", ":"))
    try:
        raw_json.encode("utf-8")
    except UnicodeEncodeError:
        # Escaping preserves valid JSON bytes for an unpaired surrogate supplied
        # in untrusted data; ordinary Unicode remains readable in the packet.
        raw_json = json.dumps(packet, ensure_ascii=True, separators=(",", ":"))
    safe_json = raw_json.replace("<", "\\u003c").replace(">", "\\u003e")
    isolated = f"<untrusted_workspace_data>\n{safe_json}\n</untrusted_workspace_data>"
    return safe_json, isolated, len(isolated.encode("utf-8"))


def _sync_packet_telemetry(packet: dict[str, Any]) -> None:
    results = packet.get("results")
    telemetry = packet.get("telemetry")
    if not isinstance(results, dict) or not isinstance(telemetry, dict):
        return
    compressed_total = 0
    for result in results.values():
        if not isinstance(result, dict):
            continue
        output = result.get("output")
        if isinstance(output, str) and "compressed_bytes" in result:
            result["compressed_bytes"] = len(output.encode("utf-8", errors="replace"))
            compressed_total += result["compressed_bytes"]
    raw_total = telemetry.get("uncompressed_bytes", 0)
    telemetry["compressed_bytes"] = compressed_total
    telemetry["saved_bytes"] = max(0, raw_total - compressed_total)
    telemetry["saved_tokens_approx"] = telemetry["saved_bytes"] // 4
    telemetry["savings_percent"] = (
        round((telemetry["saved_bytes"] / raw_total) * 100, 1) if raw_total else 0.0
    )


def _refusal_packet(packet: dict[str, Any], max_bytes: int) -> dict[str, Any]:
    refusal: dict[str, Any] = {
        "packet_kind": "bounded_context_flow",
        "success": False,
        "status": "failed",
        "error": (
            f"Response metadata exceeds max_response_bytes ({max_bytes}); "
            "details were omitted."
        ),
    }
    for key in ("flow_id", "repo_scope"):
        value = packet.get(key)
        if isinstance(value, str) and value:
            refusal[key] = value
    if _wrapped_json(refusal)[2] > max_bytes:
        refusal.pop("repo_scope", None)
    if _wrapped_json(refusal)[2] > max_bytes:
        refusal.pop("flow_id", None)
    if _wrapped_json(refusal)[2] > max_bytes:
        refusal["error"] = "Response exceeds max_response_bytes."
    return refusal


def _apply_output_quota(
    outputs: list[tuple[dict[str, Any], str, bool]], quota: int
) -> None:
    for result, original, completed in outputs:
        result["output"] = prefix = _utf8_truncate(original, quota)
        if completed:
            # "partial"/false and "complete"/true occupy the same JSON bytes.
            # Status therefore cannot reverse the prefix search's size order.
            result["success"] = prefix == original
            result["status"] = "complete" if result["success"] else "partial"


def _clear_oversized_fields(packet):
    """Separate restorable strings from irreducible packet metadata."""
    truncatable: list[tuple[dict[str, Any], str, str]] = []
    results = packet.get("results")
    if isinstance(results, dict):
        for result in results.values():
            if not isinstance(result, dict):
                continue
            for key in ("output", "error", "reason"):
                value = result.get(key)
                if isinstance(value, str) and value:
                    truncatable.append((result, key, value))
    for key in ("error",):
        value = packet.get(key)
        if isinstance(value, str) and value:
            truncatable.append((packet, key, value))

    for target, key, _ in truncatable:
        target[key] = ""

    return truncatable


def _restore_step_outputs(packet, truncatable, max_bytes):
    # Give every step output the same UTF-8 prefix budget first. This prevents
    # an early large retrieval from consuming all space and starving later steps.
    output_fields = [
        (target, original, target.get("status") == "complete")
        for target, key, original in truncatable
        if key == "output"
    ]
    output_quota = 0
    if output_fields:
        low = 0
        high = min(
            max_bytes,
            max(
                len(original.encode("utf-8", errors="replace"))
                for _, original, _ in output_fields
            ),
        )
        while low <= high:
            mid = (low + high) // 2
            _apply_output_quota(output_fields, mid)
            _sync_packet_telemetry(packet)
            _, _, candidate_size = _wrapped_json(packet)
            if candidate_size <= max_bytes:
                output_quota = mid
                low = mid + 1
            else:
                high = mid - 1
        _apply_output_quota(output_fields, output_quota)
        _sync_packet_telemetry(packet)


def _restore_diagnostic_fields(packet, truncatable, max_bytes):
    other_fields = [entry for entry in truncatable if entry[1] != "output"]
    # Spend remaining space on error/reason details. Each trial measures the
    # complete escaped JSON, so quotes, control chars and Unicode remain bounded.
    for target, key, original in other_fields:
        low, high = 0, len(original.encode("utf-8", errors="replace"))
        best = ""
        while low <= high:
            mid = (low + high) // 2
            candidate = _utf8_truncate(original, mid)
            target[key] = candidate
            _sync_packet_telemetry(packet)
            _, _, candidate_size = _wrapped_json(packet)
            if candidate_size <= max_bytes:
                best = candidate
                low = mid + 1
            else:
                high = mid - 1
        target[key] = best


def _bounded_packet(
    packet: dict[str, Any], max_bytes: int
) -> tuple[dict[str, Any], str, str]:
    """Bound the complete wrapped JSON, including metadata and escaping overhead."""
    _sync_packet_telemetry(packet)
    raw_json, isolated, size = _wrapped_json(packet)
    if size <= max_bytes:
        return packet, raw_json, isolated

    telemetry = packet.get("telemetry")
    if isinstance(telemetry, dict):
        telemetry["truncated_for_bound"] = True
    if packet["status"] == "complete":
        packet["status"] = "partial"
        packet["success"] = False
        packet["error"] = "Response evidence exceeded max_response_bytes."

    # Long user/tool strings are content, not irreducible packet structure. Clear
    # them first, then restore safe prefixes against the exact JSON byte count.
    truncatable = _clear_oversized_fields(packet)

    _sync_packet_telemetry(packet)
    raw_json, isolated, size = _wrapped_json(packet)
    if size > max_bytes:
        refusal = _refusal_packet(packet, max_bytes)
        raw_json, isolated, size = _wrapped_json(refusal)
        return refusal, raw_json, isolated

    _restore_step_outputs(packet, truncatable, max_bytes)
    _restore_diagnostic_fields(packet, truncatable, max_bytes)

    _sync_packet_telemetry(packet)
    raw_json, isolated, size = _wrapped_json(packet)
    if size > max_bytes:
        # This should be unreachable because every restored field was measured
        # against the same serializer. Fail closed if serialization ever drifts.
        refusal = _refusal_packet(packet, max_bytes)
        raw_json, isolated, _ = _wrapped_json(refusal)
        return refusal, raw_json, isolated
    return packet, raw_json, isolated


def _iter_step_references(value: Any):
    if isinstance(value, str) and value.startswith("$steps."):
        yield value
    elif isinstance(value, dict):
        for child in value.values():
            yield from _iter_step_references(child)
    elif isinstance(value, list):
        for child in value:
            yield from _iter_step_references(child)


def _validate_step_shape(step, idx, seen):
    if not isinstance(step, dict):
        raise ContextFlowExecutionError(f"Step {idx} is invalid.")
    step_id = step.get("id", f"step_{idx}")
    tool_name = step.get("tool", "")
    raw_args = step.get("args", {})
    if not isinstance(step_id, str) or not (1 <= len(step_id.strip()) <= 64):
        raise ContextFlowExecutionError(
            f"Step {idx} id must be a non-empty string of at most 64 characters."
        )
    step_id = step_id.strip()
    if step_id in seen:
        raise ContextFlowExecutionError(f"Step id '{step_id}' is duplicate.")
    if not isinstance(tool_name, str) or not tool_name.strip():
        raise ContextFlowExecutionError(f"Step '{step_id}' tool must be a string.")
    tool_name = tool_name.strip()
    if tool_name not in PERMITTED_FLOW_TOOLS:
        raise ContextFlowExecutionError(
            f"Tool '{tool_name}' in step '{step_id}' is not authorized for flow execution."
        )
    if not isinstance(raw_args, dict):
        raise ContextFlowExecutionError(f"Step '{step_id}' args must be an object.")
    return step_id, tool_name, raw_args


def _validate_steps(steps: list[Any]) -> list[tuple[str, str, dict[str, Any]]]:
    """Validate all step identities and reference ordering before dispatch."""
    validated = []
    seen: set[str] = set()
    for idx, step in enumerate(steps):
        step_id, tool_name, raw_args = _validate_step_shape(step, idx, seen)
        seen.add(step_id)
        validated.append((step_id, tool_name, raw_args))

    earlier: set[str] = set()
    for step_id, _, raw_args in validated:
        for reference in _iter_step_references(raw_args):
            parts = reference[7:].split(".")
            if len(parts) < 2 or not parts[0]:
                raise ContextFlowExecutionError(
                    f"Malformed step reference '{reference}'."
                )
            if parts[0] not in earlier:
                raise ContextFlowExecutionError(
                    f"Step '{step_id}' reference '{reference}' must reference an earlier step."
                )
        earlier.add(step_id)
    return validated


# ── Pipeline Execution Engine ─────────────────────────────────────────


def _step_payload(raw_output: Any) -> tuple[str, Any]:
    if isinstance(raw_output, (dict, list)):
        return json.dumps(raw_output, ensure_ascii=False), raw_output
    text = str(raw_output)
    try:
        return text, json.loads(text)
    except (ValueError, RecursionError):
        return text, None


def _step_status(text: str, parsed: Any) -> tuple[str, str]:
    if isinstance(parsed, dict):
        if parsed.get("success") is False or parsed.get("isError") is True:
            return "failed", str(parsed.get("error") or "Step reported a failure.")
        if "error" in parsed and parsed.get("success") is not True:
            return "failed", str(parsed["error"])
        result = parsed.get("result")
        if parsed.get("packet_kind") == "bounded_repository_library" and isinstance(
            result, dict
        ):
            parsed = result
        status = parsed.get("status")
        if status in ("failed", "error", "refused"):
            return "failed", str(parsed.get("error") or parsed.get("reason") or status)
        if status == "partial":
            return "partial", str(
                parsed.get("reason") or "Step returned partial evidence."
            )
    if text.lstrip().startswith(("Error:", "[ERROR", "[TIMEOUT]")):
        return "failed", text.strip()
    return "complete", ""


def _step_outcome(raw_output: Any) -> tuple[str, Any, str, str]:
    text, parsed = _step_payload(raw_output)
    if isinstance(raw_output, ByteLimitedToolEvidence):
        # Retain the evidence text and locators for dependent flow steps.
        return text, None, "partial", "Tool evidence exceeded its outbound byte limit."
    status, detail = _step_status(text, parsed)
    return text, parsed, status, detail


def _flow_step_state(text: str, parsed: Any, scope_root: str) -> dict[str, Any]:
    state = dict(parsed) if isinstance(parsed, dict) else {}
    state["raw_text"] = text
    paths = extract_candidate_paths(text, scope_root)
    state["matched_paths"] = paths
    if paths:
        state.setdefault("top_path", paths[0])
        state.setdefault("filepath", paths[0])
    return state


def _compress_step_output(
    text: str, parsed: Any, tool: str, compression: str, query: str
) -> str:
    # The source-read tool owns its line layout. Retrieval packets with source
    # metadata and structured results must also survive any outer compression.
    if (
        compression == "none"
        or parsed is not None
        or tool in {"read_file_chunk", "get_file_skeleton"}
        or has_source_locators(text)
    ):
        return text
    if compression in ("hybrid", "skeleton"):
        text = compress_code_blocks(text)
    if compression in ("hybrid", "extractive") and query:
        text = compress_prose(text, query, max_sentences=5)
    return text


def _validated_flow_options(flow_spec, scope_root):
    """Bind the full flow to its canonical repository and frozen limits."""
    if not isinstance(flow_spec, dict):
        raise ContextFlowExecutionError("Flow specification must be a JSON object.")

    req_scope = flow_spec.get("repo_scope")
    if (
        not isinstance(req_scope, str)
        or not req_scope
        or not isinstance(scope_root, str)
        or Path(req_scope).resolve() != Path(scope_root).resolve()
    ):
        raise ContextFlowExecutionError(
            "repo_scope must match the exact canonical process-bound repository."
        )

    steps = flow_spec.get("steps")
    if not isinstance(steps, list) or not steps:
        raise ContextFlowExecutionError("Flow must contain between 1 and 10 steps.")
    if len(steps) > 10:
        raise ContextFlowExecutionError("Flow exceeds maximum of 10 steps.")
    validated_steps = _validate_steps(steps)

    compression = flow_spec.get("compression", "hybrid")
    if compression not in ("hybrid", "skeleton", "extractive", "none"):
        compression = "hybrid"

    query_focus = str(flow_spec.get("query_focus", "")).strip()
    max_bytes = flow_spec.get("max_response_bytes", 8192)
    if isinstance(max_bytes, bool) or not isinstance(max_bytes, int):
        raise ContextFlowExecutionError("max_response_bytes must be an integer.")
    max_bytes = max(1024, min(32768, max_bytes))

    return validated_steps, compression, query_focus, max_bytes


def _run_flow_step(tool_name, raw_args, state, scope_root, tool_dispatcher):
    step_start = time.monotonic()
    try:
        args = resolve_parameter(raw_args, state)
        args["repo_scope"] = scope_root
        if tool_name in ("get_file_skeleton", "read_file_chunk"):
            if "path" in args and "filepath" not in args:
                args["filepath"] = args.pop("path")
        text, parsed, status, detail = _step_outcome(
            tool_dispatcher(tool_name, args, scope_root)
        )
    except Exception as exc:
        status, detail = "failed", f"Step exception: {exc}"
        text, parsed = "", None
    step_ms = round((time.monotonic() - step_start) * 1000, 2)

    return text, parsed, status, detail, step_ms


def execute_context_flow(
    flow_spec: dict[str, Any],
    scope_root: str,
    tool_dispatcher: Callable[[str, dict[str, Any], str], Any],
) -> dict[str, Any]:
    """Execute a validated composite pipeline locally with hybrid compression and strict byte bounds."""
    start_time = time.monotonic()
    flow_id = str(uuid.uuid4())

    validated_steps, compression, query_focus, max_bytes = _validated_flow_options(
        flow_spec, scope_root
    )

    state: dict[str, Any] = {"steps": {}}
    step_results: dict[str, Any] = {}
    total_uncompressed_bytes = 0
    flow_status = "complete"
    flow_error = ""

    for idx, (step_id, tool_name, raw_args) in enumerate(validated_steps):
        text, parsed, status, detail, step_ms = _run_flow_step(
            tool_name, raw_args, state, scope_root, tool_dispatcher
        )

        raw_bytes = len(text.encode("utf-8", errors="replace"))
        total_uncompressed_bytes += raw_bytes
        result = step_results[step_id] = {
            "tool": tool_name,
            "success": status == "complete",
            "status": status,
            "execution_ms": step_ms,
            "raw_bytes": raw_bytes,
            # _bounded_packet measures the actual delivered output bytes.
            "compressed_bytes": 0,
            "output": text,
        }
        if status == "failed" or (status == "partial" and flow_status == "complete"):
            flow_status = status
            flow_error = f"Step '{step_id}' ({tool_name}) returned {status}: {detail}"
        if status == "failed":
            result["error"] = detail
            for rem_id, rem_tool, _ in validated_steps[idx + 1 :]:
                step_results[rem_id] = {
                    "tool": rem_tool,
                    "success": False,
                    "status": "skipped",
                    "reason": f"Aborted due to failure in step '{step_id}'",
                }
            break

        state["steps"][step_id] = _flow_step_state(text, parsed, scope_root)
        if status == "partial":
            result["reason"] = detail
        else:
            result["output"] = _compress_step_output(
                text, parsed, tool_name, compression, query_focus
            )

    # Format isolated packet with untrusted workspace data wrapper (arXiv:2605.07836)
    packet = {
        "packet_kind": "bounded_context_flow",
        "flow_id": flow_id,
        "success": flow_status == "complete",
        "status": flow_status,
        "repo_scope": scope_root,
        "steps_executed": len(
            [r for r in step_results.values() if r.get("status") != "skipped"]
        ),
        "compression_applied": compression,
        "telemetry": {
            "uncompressed_bytes": total_uncompressed_bytes,
            "execution_ms": round((time.monotonic() - start_time) * 1000, 2),
        },
        "results": step_results,
    }
    if flow_error:
        packet["error"] = flow_error

    packet, raw_json, isolated_output = _bounded_packet(packet, max_bytes)

    return {
        "raw_json": raw_json,
        "isolated_output": isolated_output,
        "packet": packet,
    }


# ── Schema Minification & Recursive Schema Preservation (F06) ─────────


def _compact_description(value: str, limit: int) -> str:
    first, separator, _ = value.strip().partition(". ")
    return _utf8_truncate(first + separator.rstrip(), limit)


def _compress_schema_node(node: Any) -> Any:
    if not isinstance(node, dict):
        return copy.deepcopy(node)

    # JSON Schema has a broad and extensible keyword set. Copy unknown keywords
    # verbatim so newer validation rules survive minification; recurse only at
    # known subschema positions, and shorten descriptions alone.
    map_schema_keys = {
        "$defs",
        "definitions",
        "properties",
        "patternProperties",
        "dependentSchemas",
        "dependencies",
    }
    list_schema_keys = {"allOf", "anyOf", "oneOf", "prefixItems", "items"}
    single_schema_keys = {
        "items",
        "additionalProperties",
        "additionalItems",
        "unevaluatedProperties",
        "unevaluatedItems",
        "propertyNames",
        "contains",
        "not",
        "if",
        "then",
        "else",
        "contentSchema",
    }
    compressed: dict[str, Any] = {}
    for key, value in node.items():
        if key == "description" and isinstance(value, str):
            compressed[key] = _compact_description(value, _SCHEMA_DESCRIPTION_BYTES)
        elif key in map_schema_keys and isinstance(value, dict):
            compressed[key] = {
                child_key: _compress_schema_node(child)
                for child_key, child in value.items()
            }
        elif key in list_schema_keys and isinstance(value, list):
            compressed[key] = [_compress_schema_node(child) for child in value]
        elif key in single_schema_keys and isinstance(value, dict):
            compressed[key] = _compress_schema_node(value)
        else:
            compressed[key] = copy.deepcopy(value)
    return compressed


def compress_tool_schema(
    tool_def: dict[str, Any], level: str = "compact"
) -> dict[str, Any]:
    """Compress an MCP tool definition into a token-efficient compact schema, preserving nested contracts."""
    compressed = copy.deepcopy(tool_def)
    desc = compressed.get("description")
    if isinstance(desc, str):
        # Tool-level instructions describe behavior that may not be expressible
        # in JSON Schema, including platform limits and failure semantics.
        compressed["description"] = _utf8_truncate(
            desc.strip(), _TOOL_DESCRIPTION_BYTES
        )
    raw_schema = tool_def.get("inputSchema")
    if isinstance(raw_schema, dict):
        compressed["inputSchema"] = _compress_schema_node(raw_schema)
    return compressed


def compress_tool_schemas(
    tools: list[dict[str, Any]], level: str = "compact"
) -> dict[str, Any]:
    """Minify an array of MCP tool definitions and calculate token savings."""
    raw_str = json.dumps(tools, ensure_ascii=False)
    compressed_tools = [compress_tool_schema(t, level=level) for t in tools]
    comp_str = json.dumps(compressed_tools, ensure_ascii=False)

    raw_bytes = len(raw_str.encode("utf-8"))
    comp_bytes = len(comp_str.encode("utf-8"))
    saved_bytes = max(0, raw_bytes - comp_bytes)
    savings_pct = round((saved_bytes / raw_bytes) * 100, 1) if raw_bytes > 0 else 0.0

    return {
        "tools": compressed_tools,
        "raw_bytes": raw_bytes,
        "compressed_bytes": comp_bytes,
        "saved_bytes": saved_bytes,
        "saved_tokens_approx": saved_bytes // 4,
        "savings_percent": savings_pct,
    }


# ── CLI Transport Entrypoint for Native Gateway (F09) ──────────────────


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", required=True)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--request-hex")
    group.add_argument("--request-file")
    args = parser.parse_args(argv)

    request = None
    try:
        if args.request_hex is not None:
            raw = bytes.fromhex(args.request_hex)
        else:
            with open(args.request_file, "rb") as handle:
                raw = handle.read(65536)
        request = json.loads(raw.decode("utf-8"))

        # Import from the interpreter selected by the trusted launcher. Never
        # add a caller-controlled repository's virtualenv to executable imports.
        helper_dir = str(Path(__file__).resolve().parent)
        if helper_dir not in sys.path:
            sys.path.insert(0, helper_dir)
        import mcp_server

        res = mcp_server._context_flow_output(request, args.repo)
        sys.stdout.write(res["raw_json"] + "\n")
        return 0 if res["packet"]["success"] else 1
    except Exception as exc:
        response_limit = 8192
        if isinstance(request, dict):
            requested_limit = request.get("max_response_bytes", response_limit)
            if isinstance(requested_limit, int) and not isinstance(
                requested_limit, bool
            ):
                response_limit = max(1024, min(32768, requested_limit))
        err_packet = {
            "packet_kind": "bounded_context_flow",
            "success": False,
            "status": "failed",
            "error": str(exc),
            "repo_scope": args.repo,
        }
        _, raw_json, _ = _bounded_packet(err_packet, response_limit)
        sys.stdout.write(raw_json + "\n")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
