"""Receipt-bound Linux application installation; personal/project state is separate."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import stat
import subprocess
import tempfile
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def _hash(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def snapshot(root: Path, *, links: bool = False) -> list[dict[str, Any]] | None:
    if not root.exists():
        return None
    if root.is_symlink() or not root.is_dir():
        raise RuntimeError(f"Ordinary application directory required: {root}")
    entries = []
    for path in sorted(root.rglob("*")):
        mode = path.lstat().st_mode
        entry: dict[str, Any] = {
            "path": path.relative_to(root).as_posix(),
            "mode": stat.S_IMODE(mode),
        }
        if stat.S_ISLNK(mode) and links:
            entry.update(type="symlink", target=os.readlink(path))
        elif stat.S_ISDIR(mode):
            entry.update(type="directory")
        elif stat.S_ISREG(mode):
            entry.update(type="file", sha256=_hash(path.read_bytes()))
        else:
            raise RuntimeError(
                f"Unsupported or linked release entry requires review: {path}"
            )
        entries.append(entry)
    return entries


def _same(root: Path, expected: list[dict[str, Any]] | None) -> None:
    if snapshot(root, links=True) != expected:
        raise RuntimeError(f"Application inventory drift refused: {root}")


def _save(path: Path, receipt: dict[str, Any], previous_hash: str | None) -> str:
    current = _hash(path.read_bytes()) if path.is_file() else None
    if path.is_symlink() or current != previous_hash:
        raise RuntimeError(f"Install receipt drift refused: {path}")
    data = (json.dumps(receipt, indent=2) + "\n").encode()
    descriptor, temporary = tempfile.mkstemp(prefix=".receipt-", dir=path.parent)
    candidate = Path(temporary)
    with os.fdopen(descriptor, "wb") as stream:
        stream.write(data)
        stream.flush()
        os.fsync(stream.fileno())
    if previous_hash is None:
        os.link(candidate, path)
        candidate.unlink()
    else:
        if _hash(path.read_bytes()) != previous_hash:
            raise RuntimeError(f"Install receipt changed before write: {path}")
        os.replace(candidate, path)
    if path.read_bytes() != data:
        raise RuntimeError("Install receipt postwrite verification failed")
    return _hash(data)


def _move(source: Path, target: Path) -> None:
    if source.is_symlink() or target.exists() or target.is_symlink():
        raise RuntimeError(f"Non-merging move refused: {source} -> {target}")
    identity = source.stat()
    if identity.st_dev != target.parent.stat().st_dev:
        raise RuntimeError("Application/recovery moves require the same filesystem")
    subprocess.run(
        ["mv", "--no-clobber", "--no-target-directory", "--", str(source), str(target)],
        check=True,
    )
    if source.exists() or target.stat().st_ino != identity.st_ino:
        raise RuntimeError(f"Application move did not complete: {source} -> {target}")


def _locations(install: Path, backups: Path) -> tuple[Path, Path]:
    if install.name != "anisguard" or backups.name != "anisguard-upgrade-backups":
        raise RuntimeError("Expected AnisGuard application/recovery directory names")
    if install.parent.resolve() != backups.parent.resolve():
        raise RuntimeError("Application and recovery directories must share one parent")
    if install.is_symlink() or backups.is_symlink():
        raise RuntimeError(
            "Linked install/recovery directories require reviewed preservation"
        )
    return install.resolve(), backups.resolve()


def _paths(source: Path, install: Path, backups: Path) -> tuple[Path, Path, Path]:
    install, backups = _locations(install, backups)
    source = source.resolve()
    for left, right in ((source, install), (source, backups), (install, backups)):
        if left.is_relative_to(right) or right.is_relative_to(left):
            raise RuntimeError(
                "Release, installation and recovery paths must be disjoint"
            )
    for private in (".git", ".codex", ".venv", "node_modules", "release-bundle"):
        if (source / private).exists():
            raise RuntimeError(
                "Install an extracted runtime candidate, not a private checkout"
            )
    return source, install, backups


def _unfinished(backups: Path, install: Path) -> None:
    for path in backups.glob("Install-AnisGuard-*.json"):
        if path.is_symlink():
            raise RuntimeError(f"Linked install receipt requires review: {path}")
        receipt = json.loads(path.read_text())
        if receipt.get("install") == str(install) and receipt.get("status") not in {
            "complete",
            "rolled_back",
            "reversed",
            "failed_before_apply",
        }:
            raise RuntimeError(f"Unfinished installation requires inspection: {path}")


def _prepare(
    source: Path, install: Path, backups: Path
) -> tuple[Path, dict[str, Any], str]:
    before_source = snapshot(source)
    before_install = snapshot(install, links=True)
    install.parent.mkdir(parents=True, exist_ok=True)
    backups.mkdir(parents=True, exist_ok=True)
    _unfinished(backups, install)
    operation = uuid.uuid4().hex
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    stage = Path(tempfile.mkdtemp(prefix=".anisguard-install-", dir=install.parent))
    path = backups / f"Install-AnisGuard-{operation}.json"
    receipt = {
        "schema_version": 1,
        "kind": "anisguard_linux_app_install",
        "id": operation,
        "status": "preparing",
        "source": str(source),
        "install": str(install),
        "backups": str(backups),
        "stage": str(stage),
        "previous": str(backups / f"AnisGuard-{stamp}-{operation}"),
        "source_inventory": before_source,
        "before": before_install,
        "after": None,
        "shortcut_reversal": "manual_review",
    }
    receipt_hash = _save(path, receipt, None)
    shutil.copytree(source, stage, dirs_exist_ok=True)
    _same(source, before_source)
    _same(stage, before_source)
    for executable in [*stage.glob("*.sh"), *(stage / "scripts").glob("*.py")]:
        executable.chmod(executable.stat().st_mode | 0o111)
    receipt["after"] = snapshot(stage)
    receipt["status"] = "prepared"
    receipt_hash = _save(path, receipt, receipt_hash)
    return path, receipt, receipt_hash


def _restore_on_failure(receipt: dict[str, Any]) -> None:
    install = Path(receipt["install"])
    previous = Path(receipt["previous"])
    if receipt["status"] == "prior_moved" and not install.exists():
        _same(previous, receipt["before"])
        _move(previous, install)
        receipt["status"] = "rolled_back"
    elif receipt["status"] in {"preparing", "prepared"}:
        receipt["status"] = "failed_before_apply"
    else:
        receipt["status"] = "recovery_requires_inspection"


def install_application(source: Path, install: Path, backups: Path) -> Path:
    source, install, backups = _paths(source, install, backups)
    path, receipt, receipt_hash = _prepare(source, install, backups)
    stage, previous = Path(receipt["stage"]), Path(receipt["previous"])
    print(f"Install target: {install}\nRecovery receipt: {path}", flush=True)
    try:
        _same(install, receipt["before"])
        _same(stage, receipt["after"])
        if receipt["before"] is not None:
            _move(install, previous)
            _same(previous, receipt["before"])
            receipt["status"] = "prior_moved"
            receipt_hash = _save(path, receipt, receipt_hash)
        _move(stage, install)
        _same(install, receipt["after"])
        receipt["status"] = "installed"
        receipt_hash = _save(path, receipt, receipt_hash)
        subprocess.run([str(install / "Create-Desktop-Shortcuts.sh")], check=True)
        receipt["status"] = "complete"
        _save(path, receipt, receipt_hash)
    except Exception as error:
        receipt["error"] = str(error)
        _restore_on_failure(receipt)
        _save(path, receipt, receipt_hash)
        raise
    if receipt["before"] is not None:
        print(f"Previous AnisGuard install preserved at: {previous}")
    print(f"AnisGuard installed to: {install}")
    return path


def _load_receipt(path: Path) -> tuple[dict[str, Any], str]:
    if path.is_symlink() or not path.is_file():
        raise RuntimeError("An ordinary install receipt is required")
    data = path.read_bytes()
    receipt = json.loads(data)
    operation = receipt.get("id", "")
    if (
        receipt.get("schema_version") != 1
        or receipt.get("kind") != "anisguard_linux_app_install"
        or len(operation) != 32
        or any(character not in "0123456789abcdef" for character in operation)
    ):
        raise RuntimeError("Invalid Linux install receipt identity")
    install, backups = Path(receipt["install"]), Path(receipt["backups"])
    resolved_install, resolved_backups = _locations(install, backups)
    if install != resolved_install or backups != resolved_backups:
        raise RuntimeError(
            "Install receipt paths no longer resolve to their recorded scope"
        )
    if (
        path.resolve().parent != backups.resolve()
        or path.name != f"Install-AnisGuard-{operation}.json"
    ):
        raise RuntimeError("Install receipt scope mismatch")
    previous = Path(receipt["previous"])
    if (
        previous.parent != backups
        or not previous.name.startswith("AnisGuard-")
        or not previous.name.endswith(operation)
    ):
        raise RuntimeError("Previous install is outside the receipt scope")
    return receipt, _hash(data)


def reverse_application(path: Path) -> Path:
    receipt, original_hash = _load_receipt(path)
    if receipt.get("status") not in {
        "complete",
        "installed",
        "prior_moved",
        "recovery_requires_inspection",
        "reverse_pending",
    }:
        raise RuntimeError(
            "Only a completed Linux install receipt or matching installed "
            "candidate can be reversed"
        )
    install, backups = Path(receipt["install"]), Path(receipt["backups"])
    previous = Path(receipt["previous"])
    _same(install, receipt["after"])
    if receipt["before"] is not None:
        _same(previous, receipt["before"])
    displaced = backups / f"Reversed-AnisGuard-{receipt['id']}"
    receipt["status"] = "reverse_pending"
    receipt["displaced"] = str(displaced)
    receipt_hash = _save(path, receipt, original_hash)
    _move(install, displaced)
    if receipt["before"] is not None:
        _move(previous, install)
        _same(install, receipt["before"])
    receipt["status"] = "reversed"
    _save(path, receipt, receipt_hash)
    print(f"App directory reversed; displaced candidate retained at: {displaced}")
    print(
        "Review launcher paths separately; personal and project state "
        "is outside this operation."
    )
    return displaced


def _recover_reverse(path: Path, receipt: dict[str, Any], receipt_hash: str) -> None:
    install = Path(receipt["install"])
    displaced = Path(receipt["backups"]) / f"Reversed-AnisGuard-{receipt['id']}"
    if receipt.get("displaced") != str(displaced):
        raise RuntimeError("Displaced candidate is outside the reverse receipt scope")
    observed = snapshot(install, links=True)
    if observed == receipt["after"]:
        if displaced.exists() or displaced.is_symlink():
            raise RuntimeError("Reverse target occupied; retain all state for review")
        reverse_application(path)
        return
    _same(displaced, receipt["after"])
    if observed != receipt["before"]:
        if observed is not None or receipt["before"] is None:
            raise RuntimeError(
                "Interrupted reverse inventory differs; retain all state"
            )
        previous = Path(receipt["previous"])
        _same(previous, receipt["before"])
        _move(previous, install)
        _same(install, receipt["before"])
    receipt["status"] = "reversed"
    _save(path, receipt, receipt_hash)
    print(f"App reverse recovered; displaced candidate retained at: {displaced}")


def recover_application(path: Path) -> None:
    receipt, receipt_hash = _load_receipt(path)
    if receipt.get("status") == "reverse_pending":
        _recover_reverse(path, receipt, receipt_hash)
        return
    if receipt.get("status") in {
        "complete",
        "reversed",
        "rolled_back",
        "failed_before_apply",
    }:
        raise RuntimeError("Receipt has no interrupted installation to recover")
    install, previous = Path(receipt["install"]), Path(receipt["previous"])
    observed = snapshot(install, links=True)
    if receipt["after"] is not None and observed == receipt["after"]:
        reverse_application(path)
        return
    if observed == receipt["before"]:
        receipt["status"] = "failed_before_apply"
        _save(path, receipt, receipt_hash)
        return
    if observed is None and receipt["before"] is not None:
        _same(previous, receipt["before"])
        receipt["status"] = "recovery_pending"
        receipt_hash = _save(path, receipt, receipt_hash)
        _move(previous, install)
        _same(install, receipt["before"])
        receipt["status"] = "rolled_back"
        _save(path, receipt, receipt_hash)
        print(f"Prior app restored; stage and receipt retained: {path}")
        return
    raise RuntimeError(
        "Interrupted app/backup inventory differs; retain all state for review"
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=("install", "reverse", "recover"))
    parser.add_argument("--source", type=Path)
    parser.add_argument("--install", type=Path)
    parser.add_argument("--backups", type=Path)
    parser.add_argument("--receipt", type=Path)
    args = parser.parse_args()
    if args.operation in {"reverse", "recover"}:
        if args.receipt is None:
            parser.error("reverse/recover requires --receipt")
        if args.operation == "recover":
            recover_application(args.receipt)
        else:
            reverse_application(args.receipt)
    else:
        if None in (args.source, args.install, args.backups):
            parser.error("install requires --source, --install and --backups")
        install_application(args.source, args.install, args.backups)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
