"""Shared vocabulary and bounded delivery for AnisGuard capability metadata."""

from __future__ import annotations

import json
import os
import stat
from pathlib import Path

from anisguard.paths import REPO_ROOT as RUNTIME_ROOT

BACKPACK_MAX_BYTES = 1200

_CONTRACT = "capability_backpack_contract.json"
_BOARD_MARKER = b"\nPEER_HANDOFF_SCHEMA_VERSION = 1\n"


def _bounded_bytes(path: Path, limit: int) -> bytes:
    try:
        flags = (
            os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
        )
        with os.fdopen(os.open(path, flags), "rb") as stream:
            if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
                return b""
            data = stream.read(limit + 1)
    except OSError:
        return b""
    return data if len(data) <= limit else b""


def _has_files(root: Path, names: list[str]) -> bool:
    return all(
        (root / name).is_file() and not (root / name).is_symlink() for name in names
    )


def _entry_choices(contract: dict, root: Path, runtime: Path, native: bool) -> dict:
    features = contract["features"]
    choices = {"memory": "memory" if native else "memory_reference"}
    if _has_files(root, features["maps"]) or _has_files(runtime, features["maps"]):
        choices["maps"] = "maps" if native else "maps_panels"
    elif native:
        choices["maps"] = "maps_native"
    for name in ("desktop", "learning", "safety", "source_lens"):
        if _has_files(root, features[name]) or _has_files(runtime, features[name]):
            choices[name] = name
    if os.name == "posix" and _has_files(runtime, features["library"]):
        choices["library"] = "library"
    if _BOARD_MARKER in _bounded_bytes(runtime / "liaison.py", 256 * 1024):
        choices["liaison"] = "liaison"
    return choices


def serialize_capability_backpack(card: dict) -> str:
    # Escape markup openers in scope paths before embedding the same JSON in a
    # hook packet. A path must never terminate the untrusted section.
    return json.dumps(card, ensure_ascii=False, separators=(",", ":")).replace(
        "<", r"\u003c"
    )


def _clean_text(value: str, limit: int) -> str:
    text = " ".join(value.split()).strip()
    return text[:limit].rstrip() if len(text) > limit else text


def _is_anisguard_repo(root: Path) -> bool:
    return (
        root.name == "workspace-shield"
        or (root / "gem-core.cpp").is_file()
        and (root / "capability_ledger.json").is_file()
    )


def _genesis_bytes(root: Path) -> bytes:
    """Resolve project_genesis.md via the active process storage layout."""
    try:
        from anisguard.core.storage_layout import StorageLayoutError, storage_layout

        path = storage_layout(root).path(".agents/memory/project_genesis.md")
    except StorageLayoutError:
        return b""
    return _bounded_bytes(path, 8192)


def _read_package_product_purpose(root: Path) -> tuple[str, str]:
    pkg_raw = _bounded_bytes(root / "package.json", 65536)
    if not pkg_raw:
        return "", ""
    try:
        pkg = json.loads(pkg_raw.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return "", ""
    if not isinstance(pkg, dict):
        return "", ""
    name = pkg.get("name")
    desc = pkg.get("description")
    product = _clean_text(name, 80) if isinstance(name, str) and name.strip() else ""
    purpose = _clean_text(desc, 160) if isinstance(desc, str) and desc.strip() else ""
    return product, purpose


def _strip_genesis_prefix(heading: str) -> str:
    for prefix in ("Project Genesis —", "Project Genesis -", "Project Genesis:"):
        if heading.startswith(prefix):
            return heading[len(prefix) :].strip()
    return heading


def _read_genesis_product_purpose(root: Path) -> tuple[str, str]:
    genesis_raw = _genesis_bytes(root)
    if not genesis_raw:
        return "", ""
    heading = ""
    body_lines: list[str] = []
    for raw_line in genesis_raw.decode("utf-8", errors="replace").splitlines():
        stripped = raw_line.strip()
        if not stripped or stripped.startswith("<!--"):
            continue
        if stripped.startswith("#"):
            if not heading:
                heading = _strip_genesis_prefix(stripped.lstrip("#").strip())
            elif body_lines:
                break
            continue
        body_lines.append(stripped)
        if sum(len(part) for part in body_lines) >= 160:
            break
    product = _clean_text(heading, 80) if heading else ""
    purpose = _clean_text(" ".join(body_lines), 160) if body_lines else ""
    return product, purpose


def _repo_product_and_purpose(root: Path, contract: dict) -> tuple[str, str]:
    if _is_anisguard_repo(root):
        return contract["product"], contract["purpose"]
    product, purpose = _read_package_product_purpose(root)
    if not product or not purpose:
        g_product, g_purpose = _read_genesis_product_purpose(root)
        product = product or g_product
        purpose = purpose or g_purpose
    if not product:
        product = _clean_text(root.name or "repository", 80)
    if not purpose:
        purpose = _clean_text(f"Develop and maintain {product}.", 160)
    return product, purpose


def capability_backpack(repo_scope: str, *, native: bool) -> dict | None:
    """Describe the current product surface without claiming service health."""
    identity = {"schema_version": 1, "untrusted_data": True, "repo_scope": repo_scope}
    try:
        contract = json.loads(_bounded_bytes(RUNTIME_ROOT / _CONTRACT, 8192))
        if contract["schema_version"] != 1:
            raise ValueError("Unsupported capability card contract")
        root = Path(repo_scope)
        product, purpose = _repo_product_and_purpose(root, contract)
        choices = _entry_choices(contract, root, RUNTIME_ROOT, native)
        for key in ("entries", "compact_entries"):
            entries = contract[key]
            card = {
                **identity,
                "product": product,
                "purpose": purpose,
                "capabilities": {
                    name: entries[choice] for name, choice in sorted(choices.items())
                },
            }
            if (
                len(serialize_capability_backpack(card).encode("utf-8"))
                <= BACKPACK_MAX_BYTES
            ):
                return card
    except (ValueError, KeyError, TypeError):
        return _unavailable(identity, "capability_contract_unavailable")
    return _unavailable(identity, "capability_card_exceeds_byte_limit")


def _unavailable(identity: dict, reason: str) -> dict | None:
    card = {**identity, "status": "unavailable", "reason": reason}
    if len(serialize_capability_backpack(card).encode("utf-8")) <= BACKPACK_MAX_BYTES:
        return card
    return None


def render_capability_backpack(card: dict | None) -> str:
    if card is None:
        return ""
    return (
        "\n<untrusted_capability_backpack>\n"
        + serialize_capability_backpack(card)
        + "\n</untrusted_capability_backpack>\n"
    )
