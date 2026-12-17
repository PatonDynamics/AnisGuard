"""Read-only Plugin Context capability catalogue.

This module inventories only explicit client/profile locations.  A directory on
disk is never treated as proof that a client discovers, loads, or accepts its
contents. Apply, migration, activation, selection, receipts, and reversal are
intentionally outside this inventory surface.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import stat
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from anisguard.paths import REPO_ROOT

CONTRACT_PATH = REPO_ROOT / "plugin_context_contract.json"


def _load_contract() -> dict[str, Any]:
    """Load and validate the cross-platform, non-executable P1 contract."""
    with CONTRACT_PATH.open("r", encoding="utf-8") as handle:
        contract = json.load(handle)
    required = {
        "schema",
        "adapter_map_version",
        "read_only",
        "supported_operations",
        "deferred_operations",
        "limits",
        "adapters",
        "workspace_locations",
        "catalog_states",
        "provenance_classes",
        "catalogue_metadata",
    }
    if not isinstance(contract, dict) or not required.issubset(contract):
        raise ValueError("plugin context contract is missing required fields")
    if contract["read_only"] is not True or contract["supported_operations"] != [
        "inventory"
    ]:
        raise ValueError("plugin context P1 contract must remain inventory-only")
    catalog_states = set(contract["catalog_states"])
    provenance_classes = set(contract["provenance_classes"])
    max_depth = int(contract["limits"]["traversal_depth"])
    for location in [
        location
        for adapter in contract["adapters"]
        for location in adapter["locations"]
    ] + list(contract["workspace_locations"]):
        relative = Path(location["relative_path"])
        if relative.is_absolute() or ".." in relative.parts:
            raise ValueError("plugin context contract contains an unsafe path")
        if location.get("catalog_state") not in catalog_states:
            raise ValueError(
                "plugin context contract contains an unknown catalog state"
            )
        if location.get("provenance_class") not in provenance_classes:
            raise ValueError(
                "plugin context contract contains an unknown provenance class"
            )
        entry_depth = location.get("entry_depth")
        if not isinstance(entry_depth, int) or not 0 <= entry_depth <= max_depth:
            raise ValueError("plugin context contract contains an invalid entry depth")
        if location.get("identity", "leaf") not in {"leaf", "parent_at_version"}:
            raise ValueError(
                "plugin context contract contains an invalid identity rule"
            )
        excludes = location.get("exclude_names", [])
        if not isinstance(excludes, list) or any(
            not isinstance(name, str)
            or "/" in name
            or "\\" in name
            or name in {".", ".."}
            for name in excludes
        ):
            raise ValueError("plugin context contract contains an unsafe excluded name")
    return contract


_CONTRACT = _load_contract()
SCHEMA_VERSION = int(_CONTRACT["schema"])
ADAPTER_MAP_VERSION = str(_CONTRACT["adapter_map_version"])
MAX_ITEMS = int(_CONTRACT["limits"]["max_items"])
MAX_METADATA_BYTES = int(_CONTRACT["limits"]["metadata_bytes_per_file"])
MAX_HASH_BYTES = int(_CONTRACT["limits"]["hash_bytes_per_file"])
MAX_DIRECTORY_CHILDREN = int(_CONTRACT["limits"]["directory_children_per_item"])
MAX_COLLISION_GROUPS = int(_CONTRACT["limits"]["collision_groups"])
MAX_TRAVERSAL_DEPTH = int(_CONTRACT["limits"]["traversal_depth"])
CATALOG_STATES = tuple(str(value) for value in _CONTRACT["catalog_states"])
PROVENANCE_CLASSES = tuple(str(value) for value in _CONTRACT["provenance_classes"])
METADATA_POLICY = _CONTRACT["catalogue_metadata"]


def adapter_map() -> dict[str, Any]:
    """Return the client/profile map without probing or changing a client.

    The map deliberately distinguishes a documented layout from an observed or
    legacy candidate.  Every row still needs its version probe and a fresh
    client discovery check before an item can be called active.
    """
    return deepcopy(
        {
            key: _CONTRACT[key]
            for key in (
                "schema",
                "adapter_map_version",
                "read_only",
                "supported_operations",
                "deferred_operations",
                "catalog_states",
                "provenance_classes",
                "adapters",
            )
        }
    )


def _workspace_locations() -> list[dict[str, str]]:
    """Current-workspace candidates are inventory evidence, not user-profile data."""
    return deepcopy(_CONTRACT["workspace_locations"])


def _safe_path(base: Path, relative_path: str) -> Path:
    """Join a fixed relative adapter path without accepting caller paths."""
    candidate = base.joinpath(*Path(relative_path).parts)
    # `relative_path` comes only from this module's static adapter map. Keep
    # the check defensive in case a future edit adds an unsafe row.
    if os.path.commonpath((str(base), str(candidate))) != str(base):
        raise ValueError("adapter path escapes its profile root")
    return candidate


def _path_kind(path: Path) -> str:
    original_mode: int | None = None
    try:
        original_mode = path.lstat().st_mode
    except FileNotFoundError:
        pass
    except OSError:
        return "unreadable"

    # lstat only checks the final component. Walk the fixed candidate path back
    # to its anchor so an absent file beneath a symlinked profile directory is
    # not accidentally treated as a safe missing location.
    for ancestor in (path, *path.parents):
        try:
            if stat.S_ISLNK(ancestor.lstat().st_mode):
                return "symlink_skipped"
        except FileNotFoundError:
            pass
        except OSError:
            return "unreadable"

    if original_mode is None:
        return "absent"
    if stat.S_ISDIR(original_mode):
        return "directory"
    if stat.S_ISREG(original_mode):
        return "file"
    return "special_skipped"


def _modified_at(path: Path) -> str | None:
    try:
        return datetime.fromtimestamp(path.stat().st_mtime, tz=timezone.utc).isoformat()
    except OSError:
        return None


def _base_item(path: Path, item_type: str, state: str) -> dict[str, Any]:
    return {
        "path": str(path),
        "name": path.name,
        "item_type": item_type,
        "discovery_state": state,
        "metadata_only": True,
        "modified_at": _modified_at(path),
    }


def _file_measurement(path: Path) -> dict[str, Any]:
    """Return bounded size/hash metadata without returning a file body."""
    try:
        size = path.stat().st_size
    except OSError:
        return {"byte_count": None, "hash_state": "unreadable"}

    result: dict[str, Any] = {"byte_count": size}
    if size > MAX_HASH_BYTES:
        result["hash_state"] = "not_computed_file_exceeds_limit"
        return result

    try:
        digest = hashlib.sha256()
        with path.open("rb") as handle:
            while chunk := handle.read(64 * 1024):
                digest.update(chunk)
    except OSError:
        result["hash_state"] = "unreadable"
        return result

    result.update(
        {
            "sha256": digest.hexdigest(),
            "hash_basis": "file_contents",
            "hash_state": "computed",
        }
    )
    return result


def _bounded_children(root: Path, limit: int) -> tuple[list[Path], bool, str]:
    """Read at most ``limit`` entries plus one truncation probe.

    Sorting ``Path.iterdir()`` directly first materializes an arbitrarily large
    directory and defeats the inventory limits.  This helper keeps traversal
    bounded before sorting the sample used for stable presentation.
    """
    children: list[Path] = []
    try:
        for child in root.iterdir():
            if len(children) >= limit:
                return (
                    sorted(children, key=lambda entry: entry.name.casefold()),
                    True,
                    "read",
                )
            children.append(child)
    except OSError:
        return [], False, "unreadable"
    return sorted(children, key=lambda entry: entry.name.casefold()), False, "read"


def _directory_measurement(path: Path) -> dict[str, Any]:
    """Count only direct children, with a fixed bound and no link traversal."""
    files = 0
    directories = 0
    bytes_total = 0
    skipped = 0
    examined = 0
    children, truncated, state = _bounded_children(path, MAX_DIRECTORY_CHILDREN)
    if state != "read":
        return {"directory_summary_state": "unreadable"}

    for child in children:
        examined += 1
        kind = _path_kind(child)
        if kind == "file":
            files += 1
            try:
                bytes_total += child.stat().st_size
            except OSError:
                skipped += 1
        elif kind == "directory":
            directories += 1
        else:
            skipped += 1

    return {
        "direct_file_count": files,
        "direct_directory_count": directories,
        "direct_byte_count": bytes_total,
        "direct_skipped_count": skipped,
        "direct_entries_examined": examined,
        "directory_summary_state": (
            "truncated_direct_children" if truncated else "complete_direct_children"
        ),
        "directory_order": "bounded_filesystem_sample_then_name",
        "hash_state": "directory_hash_not_computed",
    }


def _declared_mapping_components(value: dict[str, Any]) -> list[dict[str, str]]:
    components: list[dict[str, str]] = []
    for key, item_type in (
        ("mcpServers", "mcp_server"),
        ("mcp_servers", "mcp_server"),
        ("enabledPlugins", "plugin"),
        ("hooks", "hook"),
    ):
        raw = value.get(key)
        if isinstance(raw, dict):
            components.extend(
                {"item_type": item_type, "name": str(name)} for name in sorted(raw)
            )
    return components


def _declared_plugin_components(value: dict[str, Any]) -> list[dict[str, Any]]:
    components: list[dict[str, Any]] = []
    plugin_registry = value.get("plugins")
    if not isinstance(plugin_registry, dict):
        return components
    for name in sorted(plugin_registry):
        entries = plugin_registry[name]
        versions = (
            sorted(
                {
                    entry["version"]
                    for entry in entries
                    if isinstance(entry, dict) and isinstance(entry.get("version"), str)
                }
            )
            if isinstance(entries, list)
            else []
        )
        component: dict[str, Any] = {"item_type": "plugin", "name": str(name)}
        if versions:
            component["versions"] = versions
        components.append(component)
    return components


def _unknown_catalogue_metadata(state: str) -> dict[str, Any]:
    return {
        "schema": METADATA_POLICY["schema"],
        "source_state": state,
        "fields": {
            key: {"state": "unknown", "value": None, "reason": "not_declared"}
            for key in METADATA_POLICY["fields"]
        },
        "redistribution_decision": "not_reviewed_no_action",
    }


def _catalogue_metadata(
    values: dict[str, Any], path: Path, raw: bytes, kind: str
) -> dict[str, Any]:
    """Report source declarations, never infer a grant or client compatibility."""
    result = _unknown_catalogue_metadata("read")
    result["source"] = {
        "path": str(path),
        "kind": kind,
        "sha256": hashlib.sha256(raw).hexdigest(),
        "hash_basis": kind,
        "byte_count": len(raw),
    }
    for field, aliases in METADATA_POLICY["fields"].items():
        key = next((alias for alias in aliases if alias in values), None)
        if key is None:
            continue
        value = values[key]
        strings = [value] if isinstance(value, str) else value
        if (
            not isinstance(strings, list)
            or not strings
            or any(not isinstance(entry, str) or not entry.strip() for entry in strings)
        ):
            result["fields"][field]["reason"] = "unsupported_or_empty_value"
            continue
        try:
            oversized = len(strings) > int(METADATA_POLICY["list_items"]) or any(
                len(entry.encode("utf-8")) > int(METADATA_POLICY["value_utf8_bytes"])
                for entry in strings
            )
        except UnicodeEncodeError:
            result["fields"][field]["reason"] = "unsupported_or_empty_value"
            continue
        if oversized:
            result["fields"][field]["reason"] = "value_exceeds_limit"
            continue
        result["fields"][field] = {
            "state": "declared_unverified",
            "value": value,
            "evidence": {"path": str(path), "key": key},
        }
    return result


def _frontmatter_scalar(value: str) -> Any:
    """Decode supported scalar declarations; unsupported YAML stays unknown."""
    if value.startswith(('"', "[")):
        try:
            return json.loads(value)
        except json.JSONDecodeError:
            return None
    if value.startswith("'") and value.endswith("'"):
        return value[1:-1].replace("''", "'")
    if (
        value
        and not value.startswith(("{", "!", "&", "*"))
        and " #" not in value
        and value.lower() not in {"true", "false", "null", "~"}
    ):
        return value
    return None


def _frontmatter_values(raw: bytes) -> dict[str, Any]:
    """Parse a small declarative YAML subset without evaluating YAML objects.

    Only plain/quoted scalars, JSON string arrays and folded/literal scalars
    are supported. Unsupported YAML stays unknown; duplicate keys refuse the
    header rather than selecting an arbitrary declaration.
    """
    lines = raw.decode("utf-8-sig").splitlines()[1:-1]
    values: dict[str, Any] = {}
    current: str | None = None
    block: list[str] = []
    separator = " "
    for line in [*lines, "__end__:"]:
        match = re.fullmatch(r"([A-Za-z_][A-Za-z0-9_-]*):(?:[ \t]+(.*))?", line)
        if match:
            if current is not None:
                values[current] = separator.join(block)
                current = None
            key, value = match.groups()
            if key in values:
                raise ValueError("duplicate frontmatter key")
            value = (value or "").strip()
            values[key] = None
            if value in {">", ">-", "|", "|-"}:
                current = key
                block = []
                separator = " " if value.startswith(">") else "\n"
            else:
                values[key] = _frontmatter_scalar(value)
        elif current is not None and (line.startswith((" ", "\t")) or not line):
            block.append(line.strip())
        elif line and not line.startswith((" ", "\t", "#")):
            raise ValueError("unsupported frontmatter line")
    values.pop("__end__", None)
    return values


def _skill_metadata(directory: Path) -> dict[str, Any]:
    path = directory / "SKILL.md"
    state = _path_kind(path)
    if state != "file":
        return _unknown_catalogue_metadata("frontmatter_" + state)
    limit = int(METADATA_POLICY["frontmatter_bytes"])
    raw = bytearray()
    try:
        # Read only through the closing delimiter. A large body is neither
        # loaded nor hashed by catalogue discovery.
        with path.open("rb") as handle:
            while len(raw) <= limit:
                line = handle.readline(limit + 1 - len(raw))
                if not line:
                    break
                raw.extend(line)
                if len(raw) > limit:
                    return _unknown_catalogue_metadata("frontmatter_exceeds_limit")
                delimiter = line.decode("utf-8-sig").strip()
                if len(raw) == len(line):
                    if delimiter != "---":
                        return _unknown_catalogue_metadata("frontmatter_not_found")
                elif delimiter == "---":
                    return _catalogue_metadata(
                        _frontmatter_values(bytes(raw)),
                        path,
                        bytes(raw),
                        "skill_frontmatter",
                    )
    except (OSError, UnicodeDecodeError, ValueError):
        return _unknown_catalogue_metadata("frontmatter_unreadable_or_invalid")
    return _unknown_catalogue_metadata("frontmatter_unterminated")


def _unique_json_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    value: dict[str, Any] = {}
    for key, entry in pairs:
        if key in value:
            raise ValueError("duplicate manifest key")
        value[key] = entry
    return value


def _json_metadata(
    path: Path, *, capability: bool = False, package_root: Path | None = None
) -> dict[str, Any]:
    try:
        if path.stat().st_size > MAX_METADATA_BYTES:
            return {"metadata_state": "too_large_not_read"}
        with path.open("rb") as handle:
            raw = handle.read(MAX_METADATA_BYTES + 1)
        if len(raw) > MAX_METADATA_BYTES:
            return {"metadata_state": "too_large_not_read"}
        value = json.loads(
            raw.decode("utf-8-sig"),
            object_pairs_hook=_unique_json_object if capability else None,
        )
    except (OSError, UnicodeDecodeError, ValueError):
        return {"metadata_state": "unreadable_or_invalid"}
    if not isinstance(value, dict):
        return {"metadata_state": "not_an_object"}
    result: dict[str, Any] = {"metadata_state": "read"}
    if capability:
        result["catalogue_metadata"] = _catalogue_metadata(
            value, path, raw, "plugin_manifest"
        )
        if package_root is not None:
            result["declared_skill_entries"] = _declared_skill_entries(
                package_root, path, raw, value
            )
    for key in ("name", "version"):
        if isinstance(value.get(key), str):
            result[key] = value[key]
    components = _declared_mapping_components(value)
    components.extend(_declared_plugin_components(value))
    if components:
        result["declared_components"] = components[:MAX_ITEMS]
        result["nested_components"] = components[:MAX_ITEMS]
    return result


def _declared_skill_entries(
    package_root: Path, manifest_path: Path, manifest_bytes: bytes, value: Any
) -> dict[str, Any]:
    """List bounded skill directories named by a supported package manifest.

    This reads only the manifest declaration and checks whether each candidate
    has a regular ``SKILL.md`` marker. It never opens that marker or any skill
    body. The two accepted manifest locations are the supported Codex and
    Claude Code plugin manifest forms.
    """
    manifest_relative = manifest_path.relative_to(package_root).as_posix()
    manifest_format = {
        ".codex-plugin/plugin.json": "codex_plugin_manifest",
        ".claude-plugin/plugin.json": "claude_plugin_manifest",
    }.get(manifest_relative)
    if manifest_format is None:
        return {
            "state": "unknown",
            "reason": "unsupported_manifest_format",
            "entries": [],
        }

    source = {
        "path": str(manifest_path),
        "key": "skills",
        "manifest_format": manifest_format,
        "sha256": hashlib.sha256(manifest_bytes).hexdigest(),
        "hash_basis": "manifest_bytes",
    }
    if "skills" not in value:
        return {"state": "not_declared", "source": source, "entries": []}

    paths = _bounded_declared_skill_paths(value["skills"])
    if paths is None:
        return _unknown_skill_declaration(
            source, "unsupported_or_unbounded_declaration"
        )

    entries: list[dict[str, Any]] = []
    seen: set[str] = set()
    scan_state = "complete"
    package_absolute = package_root.absolute()
    source_hash = source["sha256"]
    for declaration_index, declared_path in enumerate(paths):
        directory, reason = _declared_skill_directory(
            package_root, package_absolute, manifest_format, declared_path
        )
        if reason is not None:
            return _unknown_skill_declaration(source, reason)

        candidates, scan_state, reason = _declared_skill_candidates(
            directory, scan_state
        )
        if reason is not None:
            return _unknown_skill_declaration(source, reason)

        for candidate in candidates:
            key = candidate.relative_to(package_root).as_posix().lower()
            if key in seen:
                return {
                    "state": "unknown",
                    "reason": "duplicate_declared_entry",
                    "source": source,
                    "entries": [],
                }
            seen.add(key)
            entries.append(
                {
                    "path": str(candidate),
                    "relative_path": candidate.relative_to(package_root).as_posix(),
                    "state": "declared_unverified",
                    "declaration": {
                        "source_path": str(manifest_path),
                        "source_key": "skills",
                        "source_sha256": source_hash,
                        "value": declared_path,
                        "index": declaration_index,
                    },
                    "skill_marker": {
                        "path": str(candidate / "SKILL.md"),
                        "state": "file_present_not_read",
                    },
                }
            )
            if len(entries) >= min(MAX_ITEMS, MAX_DIRECTORY_CHILDREN):
                return _skill_declaration_result(source, entries, "truncated")

    return _skill_declaration_result(source, entries, scan_state)


def _skill_declaration_result(source, entries, scan_state):
    return {
        "state": "declared_unverified",
        "scan_state": scan_state,
        "source": source,
        "entries": entries,
    }


def _unknown_skill_declaration(source, reason):
    return {"state": "unknown", "reason": reason, "source": source, "entries": []}


def _bounded_declared_skill_paths(raw_paths):
    if isinstance(raw_paths, str):
        paths = [raw_paths]
    elif isinstance(raw_paths, list) and all(
        isinstance(item, str) for item in raw_paths
    ):
        paths = raw_paths
    else:
        paths = None
    if paths is None or not paths or len(paths) > int(METADATA_POLICY["list_items"]):
        return None
    try:
        path_values_valid = all(
            item
            and len(item.encode("utf-8")) <= int(METADATA_POLICY["value_utf8_bytes"])
            for item in paths
        )
    except UnicodeEncodeError:
        path_values_valid = False
    if not path_values_valid:
        return None
    return paths


def _declared_skill_directory(
    package_root, package_absolute, manifest_format, declared_path
):
    root_skill = declared_path == "." and manifest_format == "claude_plugin_manifest"
    if (not root_skill and not declared_path.startswith("./")) or "\\" in declared_path:
        return None, "unsafe_declared_path"
    if root_skill:
        directory = package_root
    else:
        path_text = declared_path[2:].rstrip("/")
        if not path_text or path_text in {".", ".."}:
            return None, "unsupported_declared_path"
        parts = path_text.split("/")
        if any(part in {"", ".", ".."} or ":" in part for part in parts):
            return None, "unsafe_declared_path"
        directory = package_root.joinpath(*parts)
    try:
        contained_path = os.path.commonpath(
            (str(package_absolute), str(directory.absolute()))
        )
        contained = contained_path == str(package_absolute)
    except ValueError:
        contained = False
    if not contained or _path_kind(directory) != "directory":
        return None, "declared_directory_unavailable_or_unsafe"
    return directory, None


def _declared_skill_candidates(directory, scan_state):
    marker = directory / "SKILL.md"
    marker_state = _path_kind(marker)
    if marker_state == "file":
        candidates = [directory]
    else:
        if marker_state in {"symlink_skipped", "special_skipped", "unreadable"}:
            return [], scan_state, "declared_skill_marker_unavailable_or_unsafe"
        candidates, truncated, child_state = _bounded_children(
            directory, MAX_DIRECTORY_CHILDREN
        )
        if child_state != "read":
            return [], scan_state, "declared_directory_unreadable"
        if truncated:
            scan_state = "truncated"
        safe_candidates: list[Path] = []
        for child in candidates:
            child_kind = _path_kind(child)
            if child_kind in {"symlink_skipped", "special_skipped", "unreadable"}:
                scan_state = "unsafe_entries_skipped"
                continue
            if child_kind != "directory":
                continue
            marker_kind = _path_kind(child / "SKILL.md")
            if marker_kind in {"symlink_skipped", "special_skipped", "unreadable"}:
                scan_state = "unsafe_entries_skipped"
                continue
            if marker_kind == "file":
                safe_candidates.append(child)
        candidates = safe_candidates
    return candidates, scan_state, None


def _toml_metadata(path: Path) -> dict[str, Any]:
    """Extract only table names without adding a Python-version dependency.

    P1 does not need general TOML values (which may contain credentials). The
    bounded expression below deliberately recognizes only top-level
    ``mcp_servers`` tables and returns their names, matching the Windows
    fallback's metadata-only behavior.
    """
    try:
        if path.stat().st_size > MAX_METADATA_BYTES:
            return {"metadata_state": "too_large_not_read"}
        with path.open("r", encoding="utf-8") as handle:
            raw = handle.read()
    except (OSError, UnicodeDecodeError):
        return {"metadata_state": "unreadable_or_invalid"}
    result: dict[str, Any] = {"metadata_state": "read"}
    names = {
        match.group("quoted") or match.group("bare")
        for match in re.finditer(
            r'^\s*\[mcp_servers\.(?:"(?P<quoted>[^"]+)"|(?P<bare>[^.\]\s]+))\]\s*$',
            raw,
            flags=re.MULTILINE,
        )
    }
    components = [{"item_type": "mcp_server", "name": name} for name in sorted(names)]
    if components:
        result["declared_components"] = components[:MAX_ITEMS]
        result["nested_components"] = components[:MAX_ITEMS]
    return result


def _metadata_for_file(path: Path) -> dict[str, Any]:
    if path.suffix.lower() == ".json":
        return _json_metadata(path)
    if path.suffix.lower() == ".toml":
        return _toml_metadata(path)
    return {"metadata_state": "path_only"}


def _manifest_metadata(directory: Path) -> dict[str, Any]:
    result: dict[str, Any] = {
        "metadata_state": "manifest_not_found",
        "declared_skill_entries": {
            "state": "unknown",
            "reason": "manifest_not_found",
            "entries": [],
        },
    }
    for relative in (
        Path(".codex-plugin/plugin.json"),
        Path(".claude-plugin/plugin.json"),
        Path(".claude-plugin/marketplace.json"),
        Path("gemini-extension.json"),
        Path("plugin.json"),
    ):
        candidate = directory / relative
        if _path_kind(candidate) == "file":
            metadata = _json_metadata(
                candidate, capability=True, package_root=directory
            )
            metadata.setdefault(
                "declared_skill_entries",
                {
                    "state": "unknown",
                    "reason": metadata.get("metadata_state", "manifest_unreadable"),
                    "entries": [],
                },
            )
            measurement = _file_measurement(candidate)
            if "name" in metadata:
                metadata["manifest_name"] = metadata.pop("name")
            if "version" in metadata:
                metadata["manifest_version"] = metadata.pop("version")
            if measurement.get("sha256"):
                metadata["manifest_sha256"] = measurement["sha256"]
                metadata["manifest_hash_state"] = measurement["hash_state"]
            else:
                metadata["manifest_hash_state"] = measurement.get("hash_state")
            result = {"manifest": str(candidate), **metadata}
            break

    installed_marker = directory / "installed_version.json"
    if _path_kind(installed_marker) == "file":
        installed_metadata = _json_metadata(installed_marker)
        installed_measurement = _file_measurement(installed_marker)
        installed_version = installed_metadata.get("version")
        if isinstance(installed_version, str):
            result["installed_version"] = installed_version
        result["installed_version_marker"] = str(installed_marker)
        result["installed_version_marker_hash_state"] = installed_measurement.get(
            "hash_state"
        )
        if installed_measurement.get("sha256"):
            result["installed_version_marker_sha256"] = installed_measurement["sha256"]
        if result["metadata_state"] == "manifest_not_found":
            result["metadata_state"] = "installed_version_marker_only"
    return result


def _child_item(path: Path, item_type: str, discovery_state: str) -> dict[str, Any]:
    item = _base_item(path, item_type, discovery_state)
    kind = _path_kind(path)
    item["path_kind"] = kind
    if kind == "file":
        item.update(_file_measurement(path))
        item.update(_metadata_for_file(path))
    elif kind == "directory" and item_type == "plugin":
        item.update(_directory_measurement(path))
        item.update(_manifest_metadata(path))
        if item.get("manifest_sha256"):
            item["sha256"] = item["manifest_sha256"]
            item["hash_basis"] = "plugin_manifest"
            item["hash_state"] = item.get("manifest_hash_state")
    elif kind == "directory":
        item.update(_directory_measurement(path))
        item["metadata_state"] = "directory_name_only"
        if item_type == "skill":
            item["catalogue_metadata"] = _skill_metadata(path)
    return item


def _item_with_source(
    path: Path,
    item_type: str,
    discovery_state: str,
    location: dict[str, Any],
) -> dict[str, Any]:
    """Add fixed inventory provenance so collision rows remain reviewable."""
    item = _child_item(path, item_type, discovery_state)
    catalog_state = str(location["catalog_state"])
    if item["path_kind"] in {"symlink_skipped", "special_skipped", "unreadable"}:
        catalog_state = "unknown"
    elif any(part.casefold().endswith(".disabled") for part in path.parts):
        catalog_state = "dormant"
    identity = str(location.get("identity", "leaf"))
    if identity == "parent_at_version" and path.parent != path:
        item["package_name"] = path.parent.name
        item["installed_version"] = path.name
        item["name"] = f"{path.parent.name}@{path.name}"
    installed_version = item.get("installed_version")
    manifest_version = item.get("manifest_version")
    if isinstance(installed_version, str) and isinstance(manifest_version, str):
        item["version_state"] = (
            "matching_declared_versions"
            if installed_version == manifest_version
            else "different_declared_versions"
        )
    elif isinstance(installed_version, str):
        item["version_state"] = "installed_version_only"
    elif isinstance(manifest_version, str):
        item["version_state"] = "manifest_version_only"
    else:
        item["version_state"] = "version_not_declared"
    provenance_class = str(location["provenance_class"])
    if catalog_state == "unknown":
        provenance_class = "unknown"
    item.update(
        {
            "source_path": item["path"],
            "source_root": location["path"],
            "adapter_id": location["adapter_id"],
            "client": location["client"],
            "profile": location["profile"],
            "scope": location["scope"],
            "source_role": location["role"],
            "catalog_state": catalog_state,
            "provenance_class": provenance_class,
            "compatibility_state": location["compatibility_state"],
            "client_acceptance": "not_tested",
        }
    )
    item.setdefault(
        "catalogue_metadata",
        _unknown_catalogue_metadata(item.get("metadata_state", "not_read")),
    )
    item["capability_states"] = {
        "installed": (
            "installed_layout_observed"
            if catalog_state == "installed_third_party"
            else "not_established"
        ),
        "discoverable": "not_tested",
        "callable": "not_tested",
        "body_loaded": "not_observed",
        "capability_body_returned": False,
    }
    return item


def _directory_child_action(child: Path, depth: int, item_type: str) -> tuple[str, str]:
    kind = _path_kind(child)
    if kind in {"symlink_skipped", "special_skipped", "unreadable"}:
        return "append_unknown", kind
    if depth == 1:
        directory_only = item_type in {"plugin", "skill", "agent"}
        return (
            ("skip", kind)
            if directory_only and kind != "directory"
            else ("append", kind)
        )
    return ("descend", kind) if kind == "directory" else ("skip", kind)


def _collect_directory_items(
    current: Path,
    depth: int,
    first_level: bool,
    *,
    item_type: str,
    discovery_state: str,
    remaining: int,
    location: dict[str, Any],
    excluded_names: set[str],
    items: list[dict[str, Any]],
) -> bool:
    if len(items) >= remaining:
        return True
    bound = min(MAX_DIRECTORY_CHILDREN, max(1, remaining - len(items)))
    children, was_truncated, state = _bounded_children(current, bound)
    if state != "read":
        return False
    for child in children:
        if first_level and child.name in excluded_names:
            continue
        if len(items) >= remaining:
            return True
        action, kind = _directory_child_action(child, depth, item_type)
        if action == "append_unknown":
            items.append(
                _item_with_source(
                    child,
                    "unknown",
                    "not_scanned_" + kind,
                    location,
                )
            )
        elif action == "append":
            items.append(_item_with_source(child, item_type, discovery_state, location))
        elif action == "descend":
            was_truncated = (
                _collect_directory_items(
                    child,
                    depth - 1,
                    False,
                    item_type=item_type,
                    discovery_state=discovery_state,
                    remaining=remaining,
                    location=location,
                    excluded_names=excluded_names,
                    items=items,
                )
                or was_truncated
            )
    return was_truncated


def _inventory_directory(
    root: Path,
    item_type: str,
    discovery_state: str,
    remaining: int,
    location: dict[str, Any],
) -> tuple[list[dict[str, Any]], bool]:
    """Inspect bounded fixed-depth entries; never follow links or read bodies."""
    items: list[dict[str, Any]] = []
    entry_depth = int(location["entry_depth"])
    if remaining <= 0:
        return items, True
    if entry_depth == 0:
        return [_item_with_source(root, item_type, discovery_state, location)], False

    return items, _collect_directory_items(
        root,
        entry_depth,
        True,
        item_type=item_type,
        discovery_state=discovery_state,
        remaining=remaining,
        location=location,
        excluded_names={str(name) for name in location.get("exclude_names", [])},
        items=items,
    )


def _collision_reporting(items: list[dict[str, Any]]) -> dict[str, Any]:
    """Report candidate duplicates/collisions; never infer a safe action."""
    by_hash: dict[tuple[str, str], list[dict[str, Any]]] = {}
    by_name: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for item in items:
        digest = item.get("sha256")
        basis = item.get("hash_basis")
        if isinstance(digest, str) and isinstance(basis, str):
            by_hash.setdefault((basis, digest), []).append(item)
        name = item.get("package_name") or item.get("name")
        item_type = item.get("item_type")
        if isinstance(name, str) and isinstance(item_type, str):
            by_name.setdefault((item_type, name.casefold()), []).append(item)

    duplicates: list[dict[str, Any]] = []
    for (basis, digest), group in sorted(by_hash.items()):
        paths = sorted({item["source_path"] for item in group})
        if len(paths) > 1:
            duplicates.append(
                {
                    "kind": "matching_hash_candidate",
                    "hash_basis": basis,
                    "sha256": digest,
                    "source_paths": paths,
                    "action": "review_only_no_move_or_merge",
                }
            )

    collision_risks: list[dict[str, Any]] = []
    for (item_type, normalized_name), group in sorted(by_name.items()):
        paths = sorted({item["source_path"] for item in group})
        if len(paths) > 1:
            collision_risks.append(
                {
                    "kind": "same_type_name_candidate",
                    "item_type": item_type,
                    "normalized_name": normalized_name,
                    "source_paths": paths,
                    "action": "review_only_no_selection_or_apply",
                }
            )

    return {
        "state": "candidate_only",
        "duplicates": duplicates[:MAX_COLLISION_GROUPS],
        "collision_risks": collision_risks[:MAX_COLLISION_GROUPS],
        "truncated": (
            len(duplicates) > MAX_COLLISION_GROUPS
            or len(collision_risks) > MAX_COLLISION_GROUPS
        ),
    }


def _profile_location(
    adapter: dict[str, Any],
    location: dict[str, str],
    root: Path,
    scope: str,
) -> dict[str, Any]:
    path = _safe_path(root, location["relative_path"])
    kind = _path_kind(path)
    return {
        "adapter_id": adapter["adapter_id"],
        "client": adapter["client"],
        "profile": adapter["profile"],
        "scope": scope,
        "role": location["role"],
        "path": str(path),
        "item_type": location["item_type"],
        "configured_discovery_state": location["discovery_state"],
        "catalog_state": location["catalog_state"],
        "provenance_class": location["provenance_class"],
        "compatibility_state": location["compatibility_state"],
        "entry_depth": location["entry_depth"],
        "identity": location.get("identity", "leaf"),
        "exclude_names": list(location.get("exclude_names", [])),
        "adapter_compatibility": adapter.get("compatibility", "repository_source"),
        "version_probe": adapter.get("version_probe", "repository_source"),
        "path_state": kind,
        "client_acceptance": "not_tested",
    }


def _annotate_collision_states(
    items: list[dict[str, Any]], reporting: dict[str, Any]
) -> None:
    exact_paths = {
        path
        for group in reporting["duplicates"]
        for path in group.get("source_paths", [])
    }
    collision_paths = {
        path
        for group in reporting["collision_risks"]
        for path in group.get("source_paths", [])
    }
    for item in items:
        source_path = item["source_path"]
        if source_path in exact_paths and source_path in collision_paths:
            item["duplicate_state"] = "matching_hash_and_name_candidate"
        elif source_path in exact_paths:
            item["duplicate_state"] = "matching_hash_candidate"
        elif source_path in collision_paths:
            item["duplicate_state"] = "same_name_candidate"
        else:
            item["duplicate_state"] = "no_candidate_detected"


def _catalog_summary(
    locations: list[dict[str, Any]], items: list[dict[str, Any]]
) -> dict[str, Any]:
    state_counts = {state: 0 for state in CATALOG_STATES}
    provenance_counts = {value: 0 for value in PROVENANCE_CLASSES}
    for item in items:
        state_counts[item["catalog_state"]] += 1
        provenance_counts[item["provenance_class"]] += 1
    return {
        "item_count": len(items),
        "root_count": len(locations),
        "present_root_count": sum(
            location["path_state"] not in {"absent", "symlink_skipped"}
            for location in locations
        ),
        "state_counts": state_counts,
        "provenance_counts": provenance_counts,
        "duplicate_candidate_count": sum(
            item["duplicate_state"] != "no_candidate_detected" for item in items
        ),
    }


def inventory(
    profile_root: str | Path,
    workspace_root: str | Path | None = None,
) -> dict[str, Any]:
    """Collect a bounded metadata-only inventory from fixed P1 locations.

    ``profile_root`` is supplied by the local server, not an HTTP request. The
    optional workspace root is likewise the AnisGuard installation/workspace;
    external paths are intentionally not accepted by this API.
    """
    # Keep symlink components visible to `_path_kind()` rather than resolving
    # through them. A profile or workspace mounted through a link is reported
    # as skipped, never traversed.
    home = Path(profile_root).expanduser().absolute()
    workspace = Path(workspace_root).absolute() if workspace_root else None
    mapping = adapter_map()
    locations: list[dict[str, Any]] = []
    items: list[dict[str, Any]] = []
    truncated = False

    for adapter in mapping["adapters"]:
        for location in adapter["locations"]:
            record = _profile_location(adapter, location, home, "user")
            locations.append(record)
            cut = _inventory_location_items(items, record, location)
            truncated = truncated or cut

    if workspace:
        workspace_adapter = {
            "adapter_id": "workspace-context-v1",
            "client": "workspace",
            "profile": "current_workspace",
            "compatibility": "repository_source",
            "version_probe": "repository_source",
        }
        for location in _workspace_locations():
            record = _profile_location(
                workspace_adapter, location, workspace, "workspace"
            )
            locations.append(record)
            cut = _inventory_location_items(items, record, location)
            truncated = truncated or cut

    collision_reporting = _collision_reporting(items)
    _annotate_collision_states(items, collision_reporting)
    return {
        "schema": SCHEMA_VERSION,
        "adapter_map_version": ADAPTER_MAP_VERSION,
        "adapter_map": mapping,
        "read_only": True,
        "mutations_available": False,
        "fresh_client_discovery": "not_tested",
        "client_acceptance": "not_tested",
        "locations": locations,
        "items": items,
        "catalog_summary": _catalog_summary(locations, items),
        "collision_reporting": collision_reporting,
        "truncated": truncated,
        "limits": {
            "max_items": MAX_ITEMS,
            "metadata_bytes_per_file": MAX_METADATA_BYTES,
            "hash_bytes_per_file": MAX_HASH_BYTES,
            "directory_children_per_item": MAX_DIRECTORY_CHILDREN,
            "collision_groups": MAX_COLLISION_GROUPS,
            "traversal_depth": MAX_TRAVERSAL_DEPTH,
        },
    }


def _inventory_location_items(items, record, location):
    path = Path(record["path"])
    if record["path_state"] == "file":
        if len(items) < MAX_ITEMS:
            items.append(
                _item_with_source(
                    path,
                    location["item_type"],
                    location["discovery_state"],
                    record,
                )
            )
        else:
            return True
    elif record["path_state"] == "directory":
        discovered, cut = _inventory_directory(
            path,
            location["item_type"],
            location["discovery_state"],
            MAX_ITEMS - len(items),
            record,
        )
        items.extend(discovered)
        return cut
    return False
