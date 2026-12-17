#!/usr/bin/env python3
"""Preview, install, or reverse the AnisGuard Antigravity 2.0 drop-in plugin.

Installs workspace-shield/plugins/anisguard-antigravity/ cleanly into
~/.gemini/config/plugins/anisguard/ with preimage backup & SHA-256 receipt.
"""

from __future__ import annotations

import argparse
import datetime
import hashlib
import json
import os
import shutil
import uuid
from pathlib import Path
from typing import Any

PLUGIN_SOURCE = Path(__file__).resolve().parent
REPO_ROOT = PLUGIN_SOURCE.parent.parent
DEFAULT_TARGET = Path.home() / ".gemini" / "config" / "plugins" / "anisguard"
FILES = ("plugin.json", "mcp_config.json", "mcp_app_server.py", "ui_app.html")
_TRUTHY_ENV = frozenset({"1", "true", "yes", "on"})


def _is_read_only_env() -> bool:
    return any(
        os.environ.get(key, "").strip().lower() in _TRUTHY_ENV
        for key in ("ANISGUARD_OBSERVER_MODE", "ANISGUARD_CONNECTED_SCOPE_READ_ONLY")
    )


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _validate_target_path(target: Path) -> None:
    if target.is_symlink():
        raise ValueError(f"Refusing symlink install target: {target}")
    for parent in target.parents:
        if parent.is_symlink() and parent == target.parent:
            raise ValueError(f"Refusing symlink parent directory: {parent}")


def preview_install(target: Path = DEFAULT_TARGET) -> dict[str, Any]:
    plan = []
    for name in FILES:
        src = PLUGIN_SOURCE / name
        plan.append(
            {"file": name, "bytes": src.stat().st_size, "sha256": _sha256_file(src)}
        )
    logo = REPO_ROOT / "ui" / "logo.png"
    if logo.is_file():
        plan.append(
            {
                "file": "assets/logo.png",
                "bytes": logo.stat().st_size,
                "sha256": _sha256_file(logo),
            }
        )
    payload = {
        "operation": "install_antigravity_plugin",
        "source": str(PLUGIN_SOURCE),
        "target": str(target),
        "target_exists": target.exists(),
        "files": plan,
    }
    digest = hashlib.sha256(
        json.dumps({"target": str(target), "files": plan}, sort_keys=True).encode(
            "utf-8"
        )
    ).hexdigest()
    payload["preview_sha256"] = digest
    return payload


def _stage_plugin_files(staging: Path) -> None:
    staging.mkdir(parents=True, exist_ok=False)
    (staging / "assets").mkdir(exist_ok=False)
    for name in FILES:
        src = PLUGIN_SOURCE / name
        dst = staging / name
        shutil.copy2(src, dst)
        if _sha256_file(dst) != _sha256_file(src):
            raise OSError(f"Staging checksum mismatch for {name}")
    logo = REPO_ROOT / "ui" / "logo.png"
    if logo.is_file() and not logo.is_symlink():
        dst_logo = staging / "assets" / "logo.png"
        shutil.copy2(logo, dst_logo)
        if _sha256_file(dst_logo) != _sha256_file(logo):
            raise OSError("Staging checksum mismatch for assets/logo.png")
    cfg_path = staging / "mcp_config.json"
    cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
    cfg["mcpServers"]["console"]["env"] = {"ANISGUARD_REPO_ROOT": str(REPO_ROOT)}
    cfg_path.write_text(json.dumps(cfg, indent=2) + "\n", encoding="utf-8")
    # Verify final staged JSON parses cleanly before swap
    json.loads(cfg_path.read_text(encoding="utf-8"))


def _swap_staged_target(staging: Path, target: Path, backup: Path | None) -> None:
    displaced = (
        target.parent / f".{target.name}.old-{os.getpid()}-{uuid.uuid4().hex[:6]}"
    )
    moved_old = False
    try:
        if target.exists():
            if backup is not None:
                shutil.copytree(target, backup, symlinks=False)
            os.replace(target, displaced)
            moved_old = True
        os.replace(staging, target)
    except Exception:
        if moved_old and displaced.exists() and not target.exists():
            os.replace(displaced, target)
        raise
    if moved_old and displaced.exists():
        shutil.rmtree(displaced, ignore_errors=True)


def apply_install(
    target: Path = DEFAULT_TARGET,
    *,
    expected_preview_sha256: str | None = None,
) -> dict[str, Any]:
    if _is_read_only_env():
        raise RuntimeError(
            "Refusing plugin install while ANISGUARD_OBSERVER_MODE or "
            "ANISGUARD_CONNECTED_SCOPE_READ_ONLY is active."
        )
    _validate_target_path(target)
    preview = preview_install(target)
    if expected_preview_sha256 and preview["preview_sha256"] != expected_preview_sha256:
        raise ValueError("Plugin install preview_sha256 mismatch; re-preview first.")
    ts = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    receipt_dir = REPO_ROOT / ".codex" / "recovery" / f"antigravity-plugin-{ts}"
    receipt_dir.mkdir(parents=True, exist_ok=True)
    target.parent.mkdir(parents=True, exist_ok=True)
    staging = (
        target.parent
        / f".{target.name}.staging-{ts}-{os.getpid()}-{uuid.uuid4().hex[:6]}"
    )
    backup = (receipt_dir / "preimage-plugin") if target.exists() else None
    try:
        _stage_plugin_files(staging)
        _swap_staged_target(staging, target, backup)
    finally:
        if staging.exists():
            shutil.rmtree(staging, ignore_errors=True)
    receipt = {
        "timestamp_utc": ts,
        "preview_sha256": preview["preview_sha256"],
        "target": str(target),
        "backup_path": str(backup) if backup else None,
        "installed_files": sorted(
            str(p.relative_to(target)) for p in target.rglob("*") if p.is_file()
        ),
    }
    (receipt_dir / "RECEIPT.json").write_text(
        json.dumps(receipt, indent=2) + "\n", encoding="utf-8"
    )
    return {
        "status": "installed",
        "receipt": str(receipt_dir / "RECEIPT.json"),
        **receipt,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("preview", "apply"))
    parser.add_argument("--target", type=Path, default=DEFAULT_TARGET)
    parser.add_argument("--preview-sha256", default=None)
    args = parser.parse_args(argv)
    if args.action == "preview":
        print(json.dumps(preview_install(args.target), indent=2))
    else:
        print(
            json.dumps(
                apply_install(args.target, expected_preview_sha256=args.preview_sha256),
                indent=2,
            )
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
