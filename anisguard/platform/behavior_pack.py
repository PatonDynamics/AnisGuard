"""AnisGuard Portable Behavior Pack Engine.

Implements Task T506: Design portable AnisGuard behavior packs without cross-project
identity leakage. Ensures that packs adapt licensed ideas, remain task-triggered,
declare explicit scope and permissions, and never leak local repository identities,
machine-specific absolute paths, or unsafe imperative authority overrides.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from pathlib import Path
from typing import Any

if __package__ in (None, ""):
    import sys as _sys
    from pathlib import Path as _Path

    _sys.path.insert(0, str(_Path(__file__).resolve().parents[2]))

from anisguard.paths import REPO_ROOT

CONTRACT_PATH = REPO_ROOT / "behavior_pack_contract.json"


class BehaviorPackError(Exception):
    """Raised when a behavior pack violates structural or security invariants."""


def load_behavior_pack_contract(contract_path: Path | None = None) -> dict[str, Any]:
    """Load the behavior pack contract schema and security rules."""
    path = contract_path or CONTRACT_PATH
    if not path.is_file():
        raise BehaviorPackError(f"Contract file not found at {path}")
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def _scan_text_for_forbidden_patterns(
    text: str,
    patterns: list[dict[str, str]],
    field_context: str,
) -> list[str]:
    """Scan arbitrary text against forbidden regexes (paths, overrides, destructive commands)."""
    errors: list[str] = []
    for pat in patterns:
        regex = re.compile(pat["regex"], re.IGNORECASE)
        match = regex.search(text)
        if match:
            matched_str = match.group(0)
            errors.append(
                f"Field '{field_context}' violates security rule '{pat['id']}': "
                f"found '{matched_str}'. Reason: {pat['reason']}"
            )
    return errors


def validate_behavior_pack(
    manifest_or_path: dict[str, Any] | str | Path,
    repo_root: Path | None = None,
    contract_path: Path | None = None,
) -> dict[str, Any]:
    """Validate a behavior pack manifest against contract schemas and security invariants."""
    contract = load_behavior_pack_contract(contract_path)
    base_dir = repo_root or Path.cwd()

    manifest, failure = _read_manifest(manifest_or_path, contract)
    if failure is not None:
        return failure

    errors: list[str] = []
    warnings: list[str] = []

    # 1. Required fields
    required_fields = contract["required_manifest_fields"]
    for field in required_fields:
        if field not in manifest or manifest[field] is None:
            errors.append(f"Missing required manifest field: '{field}'")

    if errors:
        return {
            "valid": False,
            "pack_id": manifest.get("pack_id", "unknown"),
            "errors": errors,
            "warnings": warnings,
            "component_count": 0,
            "total_bytes": 0,
        }

    pack_id = _validate_pack_metadata(manifest, contract, errors)

    component_count, total_component_bytes, validated_components = (
        _validate_pack_components(manifest, base_dir, contract, errors)
    )

    return {
        "valid": len(errors) == 0,
        "pack_id": pack_id,
        "errors": errors,
        "warnings": warnings,
        "component_count": component_count,
        "total_bytes": total_component_bytes,
        "validated_components": validated_components if len(errors) == 0 else [],
    }


def _read_manifest(manifest_or_path, contract):
    if not isinstance(manifest_or_path, (str, Path)):
        return manifest_or_path, None
    manifest_file = Path(manifest_or_path)
    if not manifest_file.is_file():
        return None, _unreadable_manifest(f"Manifest file not found: {manifest_file}")
    content = manifest_file.read_text(encoding="utf-8")
    size = len(content.encode("utf-8"))
    if size > contract["limits"]["max_manifest_bytes"]:
        error = f"Manifest size exceeds limit of {contract['limits']['max_manifest_bytes']} bytes"
        return None, _unreadable_manifest(error, size)
    try:
        manifest = json.loads(content)
    except json.JSONDecodeError as exc:
        return None, _unreadable_manifest(f"Invalid JSON in manifest: {exc}", size)
    return manifest, None


def _unreadable_manifest(error, size=0):
    return {
        "valid": False,
        "pack_id": "unknown",
        "errors": [error],
        "warnings": [],
        "component_count": 0,
        "total_bytes": size,
    }


def _validate_pack_metadata(manifest, contract, errors):
    pack_id = str(manifest["pack_id"]).strip()
    if not re.fullmatch(r"^[a-z0-9][a-z0-9_.-]{2,64}$", pack_id):
        errors.append(
            f"pack_id '{pack_id}' is invalid; must match '^[a-z0-9][a-z0-9_.-]{{2,64}}$'"
        )

    # 2. Check supported clients
    supported_clients = set(contract["supported_clients"])
    target_clients = manifest.get("target_clients", [])
    if not isinstance(target_clients, list) or not target_clients:
        errors.append("target_clients must be a non-empty list")
    else:
        unknown_clients = set(target_clients) - supported_clients
        if unknown_clients:
            errors.append(
                f"target_clients contains unsupported clients: {sorted(unknown_clients)}"
            )

    # 3. Check Task-Triggered requirement
    trigger = str(manifest.get("trigger", "")).strip()
    if not trigger:
        errors.append("trigger must not be empty; packs must be task-triggered")
    elif trigger.lower() in {"always", "unconditional", "true", "all", "none"}:
        errors.append(
            f"trigger '{trigger}' is invalid; behavior packs must not be unconditionally active"
        )

    # 4. Permissions declaration
    permissions = manifest.get("permissions", [])
    if not isinstance(permissions, list) or not permissions:
        errors.append(
            "permissions must be a non-empty list declaring requested authorities"
        )

    # 5. Stop conditions
    stop_conditions = manifest.get("stop_conditions", "")
    if not isinstance(stop_conditions, str) or not stop_conditions.strip():
        errors.append(
            "stop_conditions must be a non-empty description of exit criteria"
        )

    _validate_pack_text(manifest, contract["forbidden_patterns"], errors)
    return pack_id


def _validate_pack_text(manifest, forbidden_patterns, errors):
    # 6. Licensing & Provenance
    license_id = str(manifest.get("license", "")).strip()
    if not license_id or license_id.lower() in {"unknown", "none"}:
        errors.append("license must declare a valid SPDX license identifier")
    license_notice = str(manifest.get("license_notice", "")).strip()
    if not license_notice:
        errors.append("license_notice must include attribution or copyright statement")

    # 7. Scan text fields for forbidden patterns
    text_fields = [
        "name",
        "description",
        "origin",
        "license_notice",
        "trigger",
        "stop_conditions",
    ]
    for field_name in text_fields:
        val = str(manifest.get(field_name, ""))
        pattern_errors = _scan_text_for_forbidden_patterns(
            val, forbidden_patterns, field_name
        )
        errors.extend(pattern_errors)


def _validate_pack_components(manifest, base_dir, contract, errors):
    # 8. Components validation
    components = manifest.get("components", [])
    if not isinstance(components, list):
        errors.append("components must be a list")
        components = []
    elif len(components) > contract["limits"]["max_components_per_pack"]:
        errors.append(
            f"components count ({len(components)}) exceeds maximum limit of "
            f"{contract['limits']['max_components_per_pack']}"
        )

    total_component_bytes = 0
    supported_types = set(contract["supported_component_types"])
    seen_comp_ids: set[str] = set()
    seen_destinations: set[str] = set()
    validated_components: list[dict[str, Any]] = []

    for idx, comp in enumerate(components):
        if not isinstance(comp, dict):
            errors.append(f"components[{idx}] must be an object")
            continue

        comp_id_str, comp_type, rel_dest = _validate_component_identity(
            comp, idx, supported_types, seen_comp_ids, seen_destinations, errors
        )
        body = _component_body(comp, idx, comp_id_str, base_dir, errors)
        body_bytes = len(body.encode("utf-8"))
        total_component_bytes += body_bytes
        _validate_component_text(
            comp, idx, comp_id_str, body, body_bytes, contract, errors
        )

        validated_components.append(
            {
                "id": comp_id_str,
                "type": comp_type,
                "title": comp.get("title", comp_id_str),
                "description": comp.get("description", comp.get("title", comp_id_str)),
                "trigger": comp.get("trigger", ""),
                "body": body,
                "rel_dest": rel_dest,
            }
        )

    if total_component_bytes > contract["limits"]["max_total_pack_bytes"]:
        errors.append(
            f"Total pack component size ({total_component_bytes} bytes) exceeds limit of "
            f"{contract['limits']['max_total_pack_bytes']} bytes"
        )
    return len(components), total_component_bytes, validated_components


def _validate_component_identity(
    comp, idx, supported_types, seen_comp_ids, seen_destinations, errors
):
    comp_id = comp.get("id")
    if not comp_id or not isinstance(comp_id, str):
        errors.append(f"components[{idx}] missing 'id'")
        comp_id_str = f"idx_{idx}"
    else:
        comp_id_str = comp_id
        if not re.fullmatch(r"^[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}$", comp_id):
            errors.append(
                f"components[{idx}] ('{comp_id}') invalid 'id': must match '^[a-zA-Z0-9][a-zA-Z0-9_-]{{0,63}}$' and cannot traverse paths"
            )
        if comp_id in seen_comp_ids:
            errors.append(f"Duplicate component id: '{comp_id}'")
        seen_comp_ids.add(comp_id)

    comp_type = comp.get("type")
    if comp_type not in supported_types:
        errors.append(
            f"components[{idx}] ('{comp_id_str}') type '{comp_type}' not in supported types: {sorted(supported_types)}"
        )

    rel_dest = _component_destination(comp_type, comp_id_str)
    if rel_dest in seen_destinations:
        errors.append(
            f"Destination path collision: '{rel_dest}' mapped by multiple components"
        )
    seen_destinations.add(rel_dest)
    return comp_id_str, comp_type, rel_dest


def _component_destination(comp_type, comp_id_str):
    # Destination path collision tracking
    if comp_type == "skill":
        return f"skills/{comp_id_str}/SKILL.md"
    elif comp_type == "rule":
        return f"rules/{comp_id_str}.md"
    elif comp_type == "agent":
        return f"agents/{comp_id_str}.json"
    else:
        return f"{comp_type}/{comp_id_str}.txt"


def _component_body(comp, idx, comp_id_str, base_dir, errors):
    raw_body = comp.get("body")
    if raw_body is not None and not isinstance(raw_body, str):
        errors.append(
            f"components[{idx}] ('{comp_id_str}') 'body' must be a string, got {type(raw_body).__name__}"
        )
        body = ""
    else:
        body = raw_body or ""

    if body:
        return body
    return _component_file_body(
        comp.get("source_path"), idx, comp_id_str, base_dir, errors
    )


def _component_file_body(source_path, idx, comp_id_str, base_dir, errors):
    if source_path:
        if not isinstance(source_path, str) or not source_path.strip():
            errors.append(
                f"components[{idx}] ('{comp_id_str}') source_path must be non-empty string"
            )
        elif (
            "\\" in source_path
            or Path(source_path).is_absolute()
            or ".." in Path(source_path).parts
        ):
            errors.append(
                f"components[{idx}] ('{comp_id_str}') source_path must be a safe relative path: '{source_path}'"
            )
        else:
            raw_file_path = base_dir / source_path
            try:
                file_path = raw_file_path.resolve(strict=True)
                if not file_path.is_relative_to(base_dir.resolve()):
                    errors.append(
                        f"components[{idx}] ('{comp_id_str}') source_path escapes repository root: '{source_path}'"
                    )
                elif file_path.is_symlink() or raw_file_path.is_symlink():
                    errors.append(
                        f"components[{idx}] ('{comp_id_str}') source_path cannot be a symlink: '{source_path}'"
                    )
                elif not file_path.is_file():
                    errors.append(
                        f"components[{idx}] source file not found: {raw_file_path}"
                    )
                else:
                    return file_path.read_text(encoding="utf-8")
            except (OSError, ValueError) as exc:
                errors.append(
                    f"components[{idx}] source file inaccessible '{source_path}': {exc}"
                )

    return ""


def _validate_component_text(
    comp, idx, comp_id_str, body, body_bytes, contract, errors
):
    if body_bytes > contract["limits"]["max_component_bytes"]:
        errors.append(
            f"components[{idx}] ('{comp_id_str}') body exceeds component limit of "
            f"{contract['limits']['max_component_bytes']} bytes"
        )

    forbidden_patterns = contract["forbidden_patterns"]
    # Scan component body and descriptions for leaks
    comp_context = f"component[{comp_id_str}]"
    for field in ("title", "description", "trigger"):
        if field in comp:
            errors.extend(
                _scan_text_for_forbidden_patterns(
                    str(comp[field]), forbidden_patterns, f"{comp_context}.{field}"
                )
            )

    errors.extend(
        _scan_text_for_forbidden_patterns(
            body, forbidden_patterns, f"{comp_context}.body"
        )
    )


def export_behavior_pack(
    manifest_or_path: dict[str, Any] | str | Path,
    output_dir: Path | str,
    target_client: str,
    workspace_root: Path | str = ".",
    repo_root: Path | None = None,
    contract_path: Path | None = None,
) -> dict[str, Any]:
    """Export a portable behavior pack to a client destination, resolving portable template variables."""
    validation = validate_behavior_pack(manifest_or_path, repo_root, contract_path)
    if not validation["valid"]:
        raise BehaviorPackError(
            f"Cannot export invalid behavior pack: {validation['errors']}"
        )

    if isinstance(manifest_or_path, (str, Path)):
        manifest = json.loads(Path(manifest_or_path).read_text(encoding="utf-8"))
    else:
        manifest = manifest_or_path

    if target_client not in manifest.get("target_clients", []):
        raise BehaviorPackError(
            f"Target client '{target_client}' is not supported by pack '{manifest.get('pack_id')}'. "
            f"Supported: {manifest.get('target_clients')}"
        )

    out_path = Path(output_dir).resolve()
    out_path.mkdir(parents=True, exist_ok=True)

    # Substitution mapping
    workspace_str = str(Path(workspace_root).resolve())
    replacements = {
        "{{WORKSPACE_ROOT}}": workspace_str,
        "{{TARGET_CLIENT}}": target_client,
        "{{PROJECT_NAME}}": Path(workspace_str).name,
        "{{ACTIVE_SCOPE}}": workspace_str,
    }

    def _substitute(text: str) -> str:
        res = text
        for var, val in replacements.items():
            res = res.replace(var, val)
        return res

    # 1. Pre-render all components in memory before writing to disk
    planned_writes: list[dict[str, Any]] = []
    for comp in validation["validated_components"]:
        comp_id = comp["id"]
        comp_type = comp["type"]
        body = comp["body"]
        rendered_body = _substitute(body)

        # For skills, guarantee standard frontmatter if missing
        if comp_type == "skill" and not rendered_body.strip().startswith("---"):
            comp_desc = comp.get("description") or comp_id
            frontmatter = f"---\nname: {comp_id}\ndescription: {comp_desc}\n---\n\n"
            rendered_body = frontmatter + rendered_body

        rel_dest = comp["rel_dest"]
        target_sub = (out_path / rel_dest).resolve()
        if not target_sub.is_relative_to(out_path):
            raise BehaviorPackError(
                f"Export target escapes output directory: {target_sub}"
            )

        planned_writes.append(
            {
                "component_id": comp_id,
                "type": comp_type,
                "target_path": target_sub,
                "rendered_body": rendered_body,
            }
        )

    # 2. Write all validated files atomically
    exported_files: list[dict[str, Any]] = []
    for item in planned_writes:
        target_sub = item["target_path"]
        rendered_body = item["rendered_body"]
        target_sub.parent.mkdir(parents=True, exist_ok=True)
        target_sub.write_text(rendered_body, encoding="utf-8")

        sha256 = hashlib.sha256(rendered_body.encode("utf-8")).hexdigest()
        exported_files.append(
            {
                "component_id": item["component_id"],
                "type": item["type"],
                "path": str(target_sub),
                "sha256": sha256,
                "bytes": len(rendered_body.encode("utf-8")),
            }
        )

    # Write export metadata preserving full discovery contract, conditions, and permissions
    meta = {
        "schema_version": 1,
        "pack_id": manifest["pack_id"],
        "name": manifest.get("name", manifest["pack_id"]),
        "version": manifest["version"],
        "description": manifest.get("description", ""),
        "target_client": target_client,
        "license": manifest["license"],
        "license_notice": manifest.get("license_notice", ""),
        "origin": manifest["origin"],
        "trigger": manifest.get("trigger", ""),
        "permissions": manifest.get("permissions", []),
        "stop_conditions": manifest.get("stop_conditions", ""),
        "conditions": manifest.get("conditions", {}),
        "exported_files": exported_files,
    }
    meta_path = out_path / "PACK_EXPORT.json"
    meta_path.write_text(json.dumps(meta, indent=2), encoding="utf-8")

    return {
        "success": True,
        "pack_id": manifest["pack_id"],
        "target_client": target_client,
        "output_dir": str(out_path),
        "exported_files": exported_files,
        "meta_file": str(meta_path),
    }


def main() -> int:
    """CLI entrypoint for behavior pack management."""
    parser = argparse.ArgumentParser(description="AnisGuard Behavior Pack Tool")
    subparsers = parser.add_subparsers(dest="command", required=True)

    validate_parser = subparsers.add_parser(
        "validate", help="Validate a behavior pack manifest"
    )
    validate_parser.add_argument("manifest", help="Path to behavior pack manifest JSON")

    export_parser = subparsers.add_parser(
        "export", help="Export a behavior pack to destination"
    )
    export_parser.add_argument("manifest", help="Path to behavior pack manifest JSON")
    export_parser.add_argument("--out", required=True, help="Output directory")
    export_parser.add_argument("--client", required=True, help="Target client")
    export_parser.add_argument("--workspace", default=".", help="Workspace root")

    args = parser.parse_args()

    if args.command == "validate":
        res = validate_behavior_pack(args.manifest)
        print(json.dumps(res, indent=2))
        return 0 if res["valid"] else 1
    elif args.command == "export":
        try:
            res = export_behavior_pack(
                args.manifest,
                output_dir=args.out,
                target_client=args.client,
                workspace_root=args.workspace,
            )
            print(json.dumps(res, indent=2))
            return 0
        except Exception as exc:
            print(f"Export error: {exc}")
            return 1

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
