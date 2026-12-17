"""Exact-scope MCP bridge to the optional, shared repository library controls.

The native transport runs this bounded sidecar without changing its own binary
or memory index. HTTP and MCP use the same mode gates and library implementation.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

MAX_REQUEST_BYTES = 32768
MAX_RESPONSE_BYTES = 512 * 1024 - 1  # Native capture also includes the final newline.
PACKET_KIND = "bounded_repository_library"
OPERATIONS = {
    "repository_library_inspect": "inspect",
    "get_repository_dossier": "dossier",
    "query_repository_library": "query",
    "record_repository_library_usage": "record_usage",
    "list_repository_library_database_backups": "database_backups",
    "preview_repository_library_database_restore": "database_restore_preview",
    "apply_repository_library_database_restore": "database_restore_apply",
}
FIELDS = {
    "inspect": set(),
    "dossier": {"path"},
    "query": {"query", "active_path", "limit", "max_bytes", "offset"},
    "record_usage": {"packet_id", "used_paths", "evidence"},
    "database_backups": set(),
    "database_restore_preview": {"receipt_id"},
    "database_restore_apply": {"preview", "preview_ack"},
}

_RESTORE_ANNOTATIONS = {
    "list_repository_library_database_backups": {"readOnlyHint": True},
    "preview_repository_library_database_restore": {"readOnlyHint": True},
    "apply_repository_library_database_restore": {
        "readOnlyHint": False,
        "destructiveHint": True,
    },
}


def tool_definitions() -> list[dict]:
    scope = {
        "type": "string",
        "description": "Exact canonical process-bound repository.",
    }
    definitions = [
        (
            "repository_library_inspect",
            (
                "Inspect the optional repository dossier library, mode and "
                "source freshness; no build."
            ),
            {},
            [],
        ),
        (
            "get_repository_dossier",
            (
                "Read a current source-linked module/Markdown dossier with "
                "incoming, outgoing and REA-derived findings."
            ),
            {"path": {"type": "string"}},
            ["path"],
        ),
        (
            "query_repository_library",
            (
                "Retrieve compressed, source-linked library evidence. "
                "Five-to-ten is the normal allowance; verified "
                "neighborhoods may exceed ten. Returns byte/page omissions "
                "and records delivery lineage, not proof of source use."
            ),
            {
                "query": {"type": "string", "maxLength": 2000},
                "active_path": {"type": "string"},
                "limit": {"type": "integer", "minimum": 1, "maximum": 10},
                "max_bytes": {"type": "integer", "minimum": 2048, "maximum": 65536},
                "offset": {"type": "integer", "minimum": 0},
            },
            ["query"],
        ),
        (
            "record_repository_library_usage",
            (
                "Record explicitly attested use of sources from a "
                "previously delivered packet, with evidence. This does not "
                "prove correctness or train a model."
            ),
            {
                "packet_id": {"type": "string"},
                "used_paths": {
                    "type": "array",
                    "items": {"type": "string"},
                    "maxItems": 100,
                },
                "evidence": {
                    "type": "object",
                    "properties": {
                        "class": {
                            "type": "string",
                            "enum": ["user_reported", "attested"],
                        },
                        "note": {"type": "string", "maxLength": 1000},
                    },
                    "required": ["class", "note"],
                    "additionalProperties": False,
                },
            },
            ["packet_id", "used_paths", "evidence"],
        ),
        (
            "list_repository_library_database_backups",
            "List project Library database backup metadata and interrupted operations.",
            {},
            [],
        ),
        (
            "preview_repository_library_database_restore",
            "Review an applied Library database backup or reverse a previous restore using its receipt.",
            {"receipt_id": {"type": "string", "minLength": 36, "maxLength": 36}},
            ["receipt_id"],
        ),
        (
            "apply_repository_library_database_restore",
            "Restore the exact reviewed Library database backup and preserve the displaced database. Requires the primary writable project binding.",
            {
                "preview": {"type": "object"},
                "preview_ack": {"type": "string", "pattern": "^[0-9a-f]{64}$"},
            },
            ["preview", "preview_ack"],
        ),
    ]
    return [
        {
            "name": name,
            "description": description,
            **(
                {"annotations": _RESTORE_ANNOTATIONS[name]}
                if name in _RESTORE_ANNOTATIONS
                else {}
            ),
            "inputSchema": {
                "type": "object",
                "properties": {"repo_scope": scope, **properties},
                "required": ["repo_scope", *required],
                "additionalProperties": False,
            },
        }
        for name, description, properties, required in definitions
    ]


def _text(value, name, maximum=1024):
    if (
        not isinstance(value, str)
        or not value.strip()
        or len(value) > maximum
        or "\0" in value
    ):
        raise ValueError(f"Invalid {name}")
    return value


def dispatch(repo_scope: str, tool: str, arguments: dict) -> dict:
    root = Path(repo_scope)
    if (
        not root.is_absolute()
        or not root.is_dir()
        or str(root.resolve(strict=True)) != repo_scope
    ):
        raise ValueError("Use an exact canonical repository scope")
    if tool not in OPERATIONS or not isinstance(arguments, dict):
        raise ValueError("Unknown library tool or invalid arguments")
    operation = OPERATIONS[tool]
    if set(arguments) - FIELDS[operation] - {"repo_scope"}:
        raise ValueError("Unknown library argument")
    if arguments.get("repo_scope") != repo_scope:
        raise ValueError("Library scope differs from the bound repository")
    params = {key: value for key, value in arguments.items() if key != "repo_scope"}
    _validate_library_arguments(operation, params)

    # Keep tool discovery light and use the identical real gate as HTTP.
    from anisguard.core import repository_library_controls as controls

    result = (
        controls.inspect(repo_scope)
        if operation == "inspect"
        else controls.dispatch(repo_scope, operation, params)
    )
    return {
        "packet_kind": PACKET_KIND,
        "repo_scope": repo_scope,
        "tool": tool,
        "untrusted_data": True,
        "success": True,
        "result": result,
    }


def _validate_library_arguments(operation, params):
    if operation == "dossier":
        _text(params.get("path"), "path")
    elif operation == "query":
        _text(params.get("query"), "query", 2000)
        if params.get("active_path") is not None:
            _text(params["active_path"], "active_path")
        for key, low, high in (
            ("limit", 1, 10),
            ("max_bytes", 2048, 65536),
            ("offset", 0, 1_000_000),
        ):
            if key in params and (
                type(params[key]) is not int or not low <= params[key] <= high
            ):
                raise ValueError(f"Invalid {key}")
    elif operation == "record_usage":
        _validate_usage_evidence(params)


def _validate_usage_evidence(params):
    _text(params.get("packet_id"), "packet_id", 128)
    evidence = params.get("evidence")
    if (
        not isinstance(evidence, dict)
        or set(evidence) != {"class", "note"}
        or evidence["class"] not in {"user_reported", "attested"}
    ):
        raise ValueError("Usage requires explicit user_reported or attested evidence")
    _text(evidence["note"], "evidence note", 1000)
    paths = params.get("used_paths")
    if not isinstance(paths, list) or not 1 <= len(paths) <= 100:
        raise ValueError("Invalid used_paths")
    for path in paths:
        _text(path, "used path")
    if len(set(paths)) != len(paths):
        raise ValueError("Duplicate used path")


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON field")
        result[key] = value
    return result


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", required=True)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--request-hex")
    group.add_argument("--request-file")
    args = parser.parse_args(argv)
    tool = ""
    try:
        if args.request_hex is not None:
            if len(args.request_hex) > MAX_REQUEST_BYTES * 2:
                raise ValueError("Library request exceeds its byte limit")
            raw = bytes.fromhex(args.request_hex)
        else:
            with open(args.request_file, "rb") as handle:
                raw = handle.read(MAX_REQUEST_BYTES + 1)
        if len(raw) > MAX_REQUEST_BYTES:
            raise ValueError("Library request exceeds its byte limit")
        request = json.loads(
            raw,
            object_pairs_hook=_unique_object,
            parse_constant=lambda value: (_ for _ in ()).throw(
                ValueError("Non-finite JSON number")
            ),
        )
        if not isinstance(request, dict) or set(request) != {"tool", "arguments"}:
            raise ValueError("Invalid library request envelope")
        tool = request["tool"]
        response = dispatch(args.repo, tool, request["arguments"])
    except Exception as error:
        # A protocol boundary reports failure, never a fallback success. Expected
        # scoped errors may explain themselves; unexpected failures stay bounded.
        status = getattr(error, "http_status", 500)
        public = isinstance(error, (ValueError, OSError)) or status in {
            400,
            403,
            404,
            409,
            413,
            501,
            503,
        }
        response = {
            "packet_kind": PACKET_KIND,
            "repo_scope": args.repo,
            "tool": tool,
            "untrusted_data": True,
            "success": False,
            "state": "refused",
            "error": str(error)[:500] if public else type(error).__name__,
            "http_status": status,
        }
    encoded = json.dumps(
        response, ensure_ascii=False, allow_nan=False, separators=(",", ":")
    ).encode("utf-8")
    if len(encoded) > MAX_RESPONSE_BYTES:
        response = {
            "packet_kind": PACKET_KIND,
            "repo_scope": args.repo,
            "tool": tool,
            "untrusted_data": True,
            "success": False,
            "state": "refused",
            "error": (
                "Library response exceeds transport allowance; use the paginated query"
            ),
            "http_status": 413,
        }
        encoded = json.dumps(response).encode("utf-8")
    sys.stdout.buffer.write(encoded + b"\n")
    return 0 if response["success"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
