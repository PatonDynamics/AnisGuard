"""Selective capability activation, structural verification, and drift-safe reverse.

Provides the Goldilocks zone for capability management:
- Automatic Mode: autonomous, safe activation with zero developer friction and
  quiet, hash-bound transaction undo receipts on disk.
- Manual Mode: preview inspection and explicit preview_id acknowledgement before
  any filesystem mutations occur.
- Drift Safety: enforces exact pre-image verification before apply and exact
  post-image verification before reversal, refusing unexpected external drift.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping

from anisguard.paths import REPO_ROOT
from anisguard.platform import plugin_context

CONTRACT_PATH = REPO_ROOT / "capability_activation_contract.json"


class ActivationError(Exception):
    """Base error for capability activation failures."""


class DriftError(ActivationError):
    """Target directory or file changed unexpectedly since preview or apply."""


class CollisionError(ActivationError):
    """Target path already exists with conflicting content."""


def load_contract(path: str | Path = CONTRACT_PATH) -> dict[str, Any]:
    with Path(path).open("r", encoding="utf-8") as handle:
        return json.load(handle)


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _hash_file(path: Path) -> str:
    hasher = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(65536):
            hasher.update(chunk)
    return hasher.hexdigest()


def hash_path_tree(path: Path) -> str | None:
    """Compute a deterministic hash of a file or directory tree.

    Returns None if the path does not exist.
    Fails closed if any symlink is detected.
    """
    if not path.exists():
        return None
    if path.is_symlink():
        raise ActivationError(f"Symlinks are not supported in activation: {path}")
    if path.is_file():
        return f"file:{_hash_file(path)}"
    if path.is_dir():
        hasher = hashlib.sha256()
        entries = sorted(
            list(path.rglob("*")),
            key=lambda p: str(p.relative_to(path)),
        )
        for entry in entries:
            if entry.is_symlink():
                raise ActivationError(
                    f"Symlinks are not supported in activation payload: {entry}"
                )
            rel = str(entry.relative_to(path)).replace("\\", "/")
            hasher.update(rel.encode("utf-8"))
            if entry.is_file():
                hasher.update(b":file:")
                hasher.update(_hash_file(entry).encode("utf-8"))
            elif entry.is_dir():
                hasher.update(b":dir:")
        return f"tree:{hasher.hexdigest()}"
    return None


def resolve_target_root(client: str, profile: str, item_type: str, home: Path) -> Path:
    """Resolve the destination directory for a capability based on client and profile."""
    if client in ("codex", "antigravity"):
        display_name = "Codex" if client == "codex" else "Antigravity"
        if profile not in {"user", "local"}:
            raise ActivationError(f"Unsupported profile for {display_name}: {profile}")
        if client == "codex":
            base = home / ".codex"
            plugin_root = base / "plugins" / "cache" / "openai-curated-remote"
        else:
            base = home / ".gemini" / "config"
            plugin_root = base / "plugins"
        if item_type == "skill":
            return base / "skills"
        if item_type == "plugin":
            return plugin_root
        if item_type == "rule":
            return base
    raise ActivationError(
        f"Unsupported client/type combination for activation: {client}/{item_type} (profile: {profile})"
    )


def _detect_item_name_and_type(source_path: Path) -> tuple[str, str]:
    if source_path.is_file():
        name = source_path.name
        if source_path.name in {"AGENTS.md", "CLAUDE.md", "GEMINI.md"}:
            return name, "rule"
        if source_path.suffix == ".json":
            return name, "hook" if "hook" in source_path.name else "profile_config"
        return name, "unknown"
    if (source_path / "SKILL.md").is_file():
        return source_path.name, "skill"
    if (source_path / "plugin.json").is_file() or (
        source_path / "gemini-extension.json"
    ).is_file():
        return source_path.name, "plugin"
    return source_path.name, "skill"


def _validate_activation_target(
    contract: Mapping[str, Any], target_client: str, item_type: str
) -> None:
    if target_client not in contract.get("supported_clients", ()):
        raise ActivationError(f"Unsupported client for activation: {target_client}")
    if item_type not in contract.get("supported_item_types", ()):
        raise ActivationError(f"Unsupported item_type for activation: {item_type}")


def preview_activation(
    source_path: str | Path,
    target_client: str,
    target_profile: str = "user",
    *,
    home: Path | None = None,
    repo_root: Path | None = None,
    mode: str = "manual",
) -> dict[str, Any]:
    """Prepare an exact, non-mutating activation preview."""
    contract = load_contract()
    if mode not in contract["supported_modes"]:
        raise ActivationError(f"Unsupported mode: {mode}")

    source = Path(source_path).resolve()
    if not source.exists():
        raise ActivationError(f"Source path does not exist: {source}")

    user_home = (home or Path.home()).resolve()
    repo = (repo_root or Path.cwd()).resolve()

    item_name, item_type = _detect_item_name_and_type(source)
    _validate_activation_target(contract, target_client, item_type)
    source_hash = hash_path_tree(source)

    target_root = resolve_target_root(
        target_client, target_profile, item_type, user_home
    )
    target_path = target_root / item_name

    pre_hash = hash_path_tree(target_path)
    collision_detected = False
    collision_reason = "none"
    action = "activate"

    if pre_hash is not None:
        if pre_hash == source_hash:
            collision_detected = False
            collision_reason = "already_installed_exact_content"
            action = "unchanged"
        else:
            collision_detected = True
            collision_reason = "target_exists_with_conflicting_content"
            action = "conflict"

    preview_seed = f"{source}:{target_path}:{source_hash}:{pre_hash}:{mode}"
    preview_id = "prev-" + hashlib.sha256(preview_seed.encode("utf-8")).hexdigest()[:24]

    recovery_dir = repo / contract["recovery_root"] / f"activation-preview-{preview_id}"
    recovery_dir.mkdir(parents=True, exist_ok=True)

    preview = {
        "schema_version": 1,
        "preview_id": preview_id,
        "action": action,
        "status": action,
        "mode": mode,
        "created_at": _utc_now(),
        "item": {
            "name": item_name,
            "item_type": item_type,
            "source_path": str(source),
            "source_hash": source_hash,
        },
        "target": {
            "client": target_client,
            "profile": target_profile,
            "target_root": str(target_root),
            "target_path": str(target_path),
        },
        "collision_plan": {
            "collision_detected": collision_detected,
            "reason": collision_reason,
            "strategy": "refuse_on_conflict",
        },
        "pre_hash": pre_hash,
        "expected_post_hash": source_hash,
        "side_effects": "none_preview_only",
        "preview_artifact_path": str(recovery_dir / "preview.json"),
    }

    (recovery_dir / "preview.json").write_text(
        json.dumps(preview, indent=2) + "\n", encoding="utf-8"
    )
    return preview


def _stage_activation(
    source_path: Path, temp_dest: Path, preview: Mapping[str, Any]
) -> str:
    if source_path.is_dir():
        shutil.copytree(source_path, temp_dest, symlinks=False)
    else:
        shutil.copy2(source_path, temp_dest)

    staged_hash = hash_path_tree(temp_dest)
    if staged_hash != preview["expected_post_hash"]:
        raise ActivationError(
            f"Staging hash mismatch: expected {preview['expected_post_hash']}, observed {staged_hash}"
        )

    if preview["item"]["item_type"] == "skill":
        skill_marker = temp_dest / "SKILL.md"
        if not skill_marker.is_file():
            raise ActivationError(f"Missing required SKILL.md marker at {skill_marker}")
    return staged_hash


def _check_activation_drift(
    target_path: Path,
    preview: Mapping[str, Any],
    receipt: dict[str, Any],
    receipt_file: Path,
) -> None:
    current_target_hash = hash_path_tree(target_path)
    if current_target_hash != preview["pre_hash"]:
        receipt["status"] = "failed"
        receipt["failure_reason"] = (
            f"Target path drifted before apply: expected {preview['pre_hash']}, observed {current_target_hash}"
        )
        receipt_file.write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
        raise DriftError(
            f"Target path drifted before apply: expected {preview['pre_hash']}, observed {current_target_hash}"
        )

    # Refuse publication if target exists but preview was for absent target
    if preview["pre_hash"] is None and target_path.exists():
        receipt["status"] = "failed"
        receipt["failure_reason"] = "Target path was created concurrently after preview"
        receipt_file.write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
        raise DriftError(
            "Target path was created concurrently after preview; refusing unmanaged overwrite/deletion"
        )


def _verify_activation(
    target_path: Path,
    preview: Mapping[str, Any],
    receipt: dict[str, Any],
    receipt_file: Path,
    home: Path | None,
    repo: Path,
) -> str:
    observed_post_hash = hash_path_tree(target_path)
    if observed_post_hash != preview["expected_post_hash"]:
        receipt["status"] = "failed"
        receipt["failure_reason"] = (
            f"Post-apply hash mismatch: expected {preview['expected_post_hash']}, observed {observed_post_hash}"
        )
        receipt_file.write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
        raise ActivationError(
            f"Post-apply hash mismatch: expected {preview['expected_post_hash']}, observed {observed_post_hash}"
        )

    # 5. Fresh-client Discovery Verification
    user_home = (home or Path.home()).resolve()
    inv = plugin_context.inventory(user_home, repo)
    discovered = any(
        item.get("path") == str(target_path)
        or item.get("source_path") == str(target_path)
        for item in inv.get("items", [])
    )
    if not discovered:
        receipt["status"] = "failed"
        receipt["failure_reason"] = (
            f"Target client discovery failed: {target_path} not found in fresh inventory"
        )
        receipt_file.write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
        raise ActivationError(
            f"Target client discovery failed: {target_path} not found in fresh inventory"
        )
    return observed_post_hash


def apply_activation(
    preview: Mapping[str, Any],
    ack: str | None = None,
    *,
    home: Path | None = None,
    repo_root: Path | None = None,
) -> dict[str, Any]:
    """Atomically apply an activation preview, verify discovery, and write receipt."""
    preview_id = preview["preview_id"]
    mode = preview["mode"]
    if mode == "manual" and ack != preview_id:
        raise ActivationError(
            f"Manual mode requires explicit acknowledgement matching preview_id: {preview_id}"
        )

    target_path = Path(preview["target"]["target_path"])
    source_path = Path(preview["item"]["source_path"])

    if preview.get("action") == "unchanged" or preview.get("status") == "unchanged":
        return {
            "success": True,
            "status": "unchanged",
            "receipt_id": "none",
            "preview_id": preview_id,
            "target_path": str(target_path),
            "post_hash": preview["expected_post_hash"],
            "discovered": True,
            "message": "Target is already installed with identical content.",
        }

    if preview["collision_plan"]["collision_detected"]:
        raise CollisionError(f"Cannot activate: {preview['collision_plan']['reason']}")

    # Verify destination ancestry has no symlinks
    ancestor = target_path
    while True:
        if ancestor.is_symlink():
            raise ActivationError(f"Destination ancestry contains symlink: {ancestor}")
        if ancestor == ancestor.parent:
            break
        ancestor = ancestor.parent

    target_path.parent.mkdir(parents=True, exist_ok=True)

    # 1. Staging copy and staging validation
    temp_dir = tempfile.mkdtemp(dir=target_path.parent, prefix=".tmp-activate-")
    try:
        temp_dest = Path(temp_dir) / target_path.name
        staged_hash = _stage_activation(source_path, temp_dest, preview)

        # 2. Write pending receipt before touching target
        receipt_seed = f"{preview_id}:{staged_hash}:{_utc_now()}"
        receipt_id = (
            "rcpt-" + hashlib.sha256(receipt_seed.encode("utf-8")).hexdigest()[:24]
        )

        repo = (repo_root or Path.cwd()).resolve()
        contract = load_contract()
        recovery_root = repo / contract["recovery_root"]
        receipt_dir = recovery_root / f"activation-{receipt_id}"
        receipt_dir.mkdir(parents=True, exist_ok=True)
        receipt_file = receipt_dir / "RECEIPT.json"

        receipt = {
            "schema_version": 1,
            "receipt_id": receipt_id,
            "preview_id": preview_id,
            "applied_at": _utc_now(),
            "status": "pending",
            "item": preview["item"],
            "target": preview["target"],
            "pre_hash": preview["pre_hash"],
            "post_hash": staged_hash,
            "receipt_artifact_path": str(receipt_file),
        }
        receipt_file.write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")

        _check_activation_drift(target_path, preview, receipt, receipt_file)

        # Move atomically
        temp_dest.rename(target_path)

        observed_post_hash = _verify_activation(
            target_path, preview, receipt, receipt_file, home, repo
        )

        # Finalize receipt to applied
        receipt["status"] = "applied"
        receipt["post_hash"] = observed_post_hash
        receipt_file.write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")

        return {
            "success": True,
            "status": "applied",
            "receipt_id": receipt_id,
            "preview_id": preview_id,
            "target_path": str(target_path),
            "post_hash": observed_post_hash,
            "discovered": True,
            "receipt_path": str(receipt_file),
        }
    finally:
        if os.path.exists(temp_dir):
            shutil.rmtree(temp_dir, ignore_errors=True)


def reverse_activation(
    receipt: Mapping[str, Any],
    *,
    home: Path | None = None,
    repo_root: Path | None = None,
) -> dict[str, Any]:
    """Reverse an applied activation back to its exact pre-image state."""
    target_path = Path(receipt["target"]["target_path"])
    expected_post_hash = receipt["post_hash"]
    expected_pre_hash = receipt["pre_hash"]

    # 1. Drift Check before reverse
    current_hash = hash_path_tree(target_path)
    if current_hash != expected_post_hash:
        raise DriftError(
            f"Cannot reverse: target path drifted from applied state. Expected {expected_post_hash}, observed {current_hash}"
        )

    # 2. Reversal
    if expected_pre_hash is None:
        # Was newly installed; remove completely
        if target_path.is_dir():
            shutil.rmtree(target_path)
        elif target_path.exists():
            target_path.unlink()
    else:
        raise ActivationError(
            "Pre-existing target replacement reversal not supported yet"
        )

    # 3. Post-reversal Verification
    observed_pre_hash = hash_path_tree(target_path)
    if observed_pre_hash != expected_pre_hash:
        raise ActivationError(
            f"Reversal failed to restore preimage: expected {expected_pre_hash}, observed {observed_pre_hash}"
        )

    # 4. Fresh-client Non-Discovery Verification
    user_home = (home or Path.home()).resolve()
    repo = (repo_root or Path.cwd()).resolve()
    inv = plugin_context.inventory(user_home, repo)
    still_discovered = any(
        item.get("path") == str(target_path)
        or item.get("source_path") == str(target_path)
        for item in inv.get("items", [])
    )
    if still_discovered:
        raise ActivationError(
            f"Reversal discovery verification failed: {target_path} still observed in inventory"
        )

    receipt_path = Path(receipt["receipt_artifact_path"])
    reversal_receipt = {
        **dict(receipt),
        "status": "reversed",
        "reversed_at": _utc_now(),
    }
    receipt_path.write_text(
        json.dumps(reversal_receipt, indent=2) + "\n", encoding="utf-8"
    )

    return {
        "success": True,
        "status": "reversed",
        "receipt_id": receipt["receipt_id"],
        "target_path": str(target_path),
        "restored_pre_hash": observed_pre_hash,
        "clean": True,
    }


def activate_automatic(
    source_path: str | Path,
    target_client: str,
    target_profile: str = "user",
    *,
    home: Path | None = None,
    repo_root: Path | None = None,
) -> dict[str, Any]:
    """Autonomous activation (Goldilocks zone): preview, atomic apply, and discovery in one call."""
    preview = preview_activation(
        source_path,
        target_client,
        target_profile,
        home=home,
        repo_root=repo_root,
        mode="automatic",
    )
    result = apply_activation(preview, home=home, repo_root=repo_root)
    return {
        "success": True,
        "mode": "automatic",
        "preview": preview,
        "result": result,
    }
