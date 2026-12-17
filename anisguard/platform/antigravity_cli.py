"""Optional, pinned CLI installation and offline diagnostics. Never sends a prompt."""

from __future__ import annotations

import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
import tarfile
import tempfile
import urllib.request
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, cast

from anisguard.platform import deployment_transaction

safe = cast(Callable[[str | Path], Path], deployment_transaction.safe)
atomic = cast(Callable[[Path, bytes], None], deployment_transaction.atomic)

VERSION = "1.4.2"
URL = (
    "https://storage.googleapis.com/antigravity-public/antigravity-cli/"
    "1.4.2-4835981233356800/linux-x64/cli_linux_x64.tar.gz"
)
PAYLOAD_SHA512 = (
    "4a393afc1369cee94e817c1b430c9128d02b12ebd4d5703ace5cd47b2333e216d673f"
    "b0097cbf7195f757b110163ba9850e9eea3fdbbaddd4b25668b82c03f05"
)
BINARY_SHA256 = "085f43e0d0628a8a8dabe1e547067818fa2c0adc86cfac98a3c4492918f455ef"
BINARY_BYTES = 221286656
MAX_DOWNLOAD = 96 * 1024 * 1024


def binary(root: str | Path) -> Path:
    return safe(
        Path(root).resolve() / ".agents/runtime/antigravity-cli" / VERSION / "agy"
    )


def supported() -> bool:
    return platform.system() == "Linux" and platform.machine() in ("x86_64", "amd64")


def status(root: str | Path, enabled: bool = False) -> dict[str, Any]:
    path = binary(root)
    return {
        "success": True,
        "enabled": enabled is True,
        "supported": supported(),
        "installed": path.is_file(),
        "path": str(path),
        "pinned_version": VERSION,
        "binary_verified": False,
        "probe_available": bool(shutil.which("bwrap")) and supported(),
        "authentication": "not_checked",
        "dispatch": "not_connected",
        "approval_forwarding": "not_connected",
        "note": "Optional install/checks only; no model task or account change.",
    }


def _verify(path: Path) -> None:
    safe(path)
    if not path.is_file() or path.stat().st_size != BINARY_BYTES:
        raise ValueError(
            "CLI is missing or differs from the pinned binary; no execution allowed."
        )
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(1024 * 1024):
            digest.update(chunk)
    if digest.hexdigest() != BINARY_SHA256:
        raise ValueError("CLI hash changed; review the installation before execution.")


def probe(root: str | Path, enabled: bool) -> dict[str, Any]:
    if enabled is not True:
        raise ValueError("Enable optional CLI checks first.")
    if not supported() or not shutil.which("bwrap"):
        raise ValueError("Offline CLI checks require Linux x64 and bubblewrap.")
    path = binary(root)
    _verify(path)
    # The entire host is read-only and networking is absent, including updates.
    prefix = [
        "bwrap",
        "--unshare-net",
        "--ro-bind",
        "/",
        "/",
        "--dev",
        "/dev",
        "--proc",
        "/proc",
        "--tmpfs",
        "/tmp",
        "--",
    ]
    outputs = []
    for flag in ("--version", "--help"):
        result = subprocess.run(
            [*prefix, str(path), flag],
            cwd=Path(root).resolve(),
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        if (
            result.returncode
            or len(result.stdout) > 32768
            or len(result.stderr) > 32768
        ):
            raise ValueError(
                "Offline probe failed; account and runtime readiness remain unknown."
            )
        outputs.append(result.stdout + result.stderr)
    _verify(path)
    if outputs[0].strip() != VERSION:
        raise ValueError("CLI version does not match the pinned release.")
    required = ["--input-format", "--output-format", "--model", "--sandbox"]
    if not all(flag in outputs[1] for flag in required):
        raise ValueError("CLI does not advertise the required command flags.")
    return {
        **status(root, enabled),
        "binary_verified": True,
        "version_observed": VERSION,
        "offline_probe": "passed",
        "commands_observed": required,
        "model_requests": 0,
    }


def _catalogue(text: str) -> list[dict[str, str]]:
    rows = []
    for line in text.splitlines():
        fields = line.split("\t")
        if len(fields) == 2 and re.fullmatch(
            r"(?:gemini|claude|gpt)-[a-z0-9.-]{1,64}", fields[0]
        ):
            if len(fields[1]) <= 100:
                rows.append({"id": fields[0], "label": fields[1]})
    if not rows or len(rows) > 64:
        raise ValueError("CLI model catalogue format was not recognised.")
    return rows


def _quotas(text: str) -> list[dict[str, Any]]:
    rows = []
    group_pattern = re.compile(
        r"^(?:Gemini(?:\s+[A-Za-z0-9.-]+){1,4}|Claude and GPT models)$"
    )
    period_pattern = re.compile(
        r"^(?:(?:Gemini\s+[A-Za-z0-9.-]+(?:\s+[A-Za-z0-9.-]+)?\s+)?(?:Weekly|Five Hour|Daily)\s+Limit(?:\s+Remaining)?)$"
    )
    for line in text.splitlines():
        fields = line.split("\t")
        if (
            len(fields) != 4
            or not group_pattern.fullmatch(fields[0])
            or not period_pattern.fullmatch(fields[1])
        ):
            continue
        if not re.fullmatch(r"(?:100|[0-9]{1,2})%", fields[2]):
            continue
        try:
            datetime.fromisoformat(fields[3].replace("Z", "+00:00"))
        except ValueError:
            continue
        rows.append(
            {
                "group": fields[0],
                "period": fields[1],
                "remaining_percent": int(fields[2][:-1]),
                "resets_at": fields[3],
            }
        )
    if not rows:
        raise ValueError(
            "CLI did not return recognised quota metadata; sign-in may be required."
        )
    return rows


def connection_probe(root: str | Path, enabled: bool) -> dict[str, Any]:
    """Run fixed metadata commands, never a generation prompt or caller arguments."""
    if enabled is not True:
        raise ValueError("Enable optional CLI checks first.")
    if not supported() or not shutil.which("bwrap"):
        raise ValueError("Connection checks require Linux x64 and bubblewrap.")
    path = binary(root)
    _verify(path)
    environment = {
        k: v
        for k, v in os.environ.items()
        if k in {"PATH", "HOME", "USER", "LOGNAME", "LANG", "TZ"}
    }
    environment["BROWSER"] = "/bin/false"
    with tempfile.TemporaryDirectory(prefix="metadata-", dir=path.parent) as work:
        profile = Path(work)
        (profile / "settings.json").write_text(
            json.dumps(
                {
                    "enableTelemetry": False,
                    "useG1Credits": False,
                    "toolPermission": "strict",
                    "allowNonWorkspaceAccess": False,
                    "enableTerminalSandbox": True,
                }
            )
        )
        # Keep HOME unchanged. Only the namespaced CLI profile is writable;
        # desktop state and the real user profile remain read-only and unmoved.
        prefix = [
            "bwrap",
            "--die-with-parent",
            "--unshare-pid",
            "--ro-bind",
            "/",
            "/",
            "--dev",
            "/dev",
            "--proc",
            "/proc",
            "--tmpfs",
            "/tmp",
            "--tmpfs",
            str(Path.home() / ".gemini"),
            "--bind",
            str(profile),
            str(Path.home() / ".gemini/antigravity-cli"),
            "--",
            str(path),
            "--log-file",
            "/tmp/agy-metadata.log",
        ]
        outputs = []
        for command in (["models"], ["-p", "/usage"]):
            result = subprocess.run(
                prefix + command,
                cwd=Path(root).resolve(),
                env=environment,
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                timeout=20,
                check=False,
            )
            if result.returncode or len(result.stdout) + len(result.stderr) > 32768:
                raise ValueError(
                    "CLI metadata unavailable; review authentication and connectivity."
                )
            outputs.append(result.stdout)
    _verify(path)
    return {
        **status(root, enabled),
        "binary_verified": True,
        "connection_metadata": "observed",
        "models": _catalogue(outputs[0]),
        "quotas": _quotas(outputs[1]),
        "model_requests": 0,
        "authentication": "quota_response_observed_identity_unverified",
    }


def install_preview(root: str | Path) -> dict[str, Any]:
    path = binary(root)
    if not supported():
        raise ValueError(
            "Managed CLI installation is currently qualified for Linux x64 only."
        )
    if path.exists():
        _verify(path)
        before = BINARY_SHA256
    else:
        before = None
    plan = {
        "target": str(path),
        "version": VERSION,
        "url": URL,
        "sha512": PAYLOAD_SHA512,
        "before_sha256": before,
        "scope": "Application only; no shell/profile edits or automatic updates",
    }
    plan["preview_id"] = (
        "agy-" + hashlib.sha256(json.dumps(plan, sort_keys=True).encode()).hexdigest()
    )
    return plan


def _download(payload: Path) -> None:
    digest = hashlib.sha512()
    total = 0
    with (
        urllib.request.urlopen(URL, timeout=30) as response,
        payload.open("xb") as handle,
    ):
        if response.url != URL:
            raise ValueError("Unexpected CLI download redirect.")
        while chunk := response.read(1024 * 1024):
            total += len(chunk)
            if total > MAX_DOWNLOAD:
                raise ValueError("CLI download exceeds its bounded size.")
            digest.update(chunk)
            handle.write(chunk)
    if digest.hexdigest() != PAYLOAD_SHA512:
        raise ValueError("CLI download does not match the official pinned checksum.")


def _extract(payload: Path, candidate: Path) -> None:
    with tarfile.open(payload, "r:gz") as archive:
        members = archive.getmembers()
        if (
            len(members) != 1
            or members[0].name != "antigravity"
            or not members[0].isfile()
            or members[0].size != BINARY_BYTES
        ):
            raise ValueError("Unexpected CLI archive layout.")
        source = archive.extractfile(members[0])
        if source is None:
            raise ValueError("CLI archive has no regular executable.")
        with source, candidate.open("xb") as handle:
            shutil.copyfileobj(source, handle)
    _verify(candidate)
    candidate.chmod(0o700)


def install(root: str | Path, preview_id: str | None) -> dict[str, Any]:
    plan = install_preview(root)
    if preview_id != plan["preview_id"]:
        raise ValueError("CLI installation changed; review a fresh preview.")
    if plan["before_sha256"]:
        return {
            **status(root),
            "binary_verified": True,
            "installation": "already_verified",
        }
    path = binary(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    receipt = safe(path.parent / "install-receipt.json")
    if receipt.exists():
        raise ValueError(
            "Existing installation receipt requires review; no retry or replacement."
        )
    with receipt.open("xb") as handle:
        handle.write(
            (json.dumps({**plan, "state": "pending"}, indent=2) + "\n").encode()
        )
        handle.flush()
        os.fsync(handle.fileno())
    # Keep staging and recovery inside the application. Never run the bootstrap
    # install command: it can edit shell setup and user cache outside this scope.
    with tempfile.TemporaryDirectory(prefix="download-", dir=path.parent) as work:
        payload = Path(work) / "cli.tar.gz"
        _download(payload)
        candidate = Path(work) / "agy"
        _extract(payload, candidate)
        safe(path)
        os.link(candidate, path)  # Exclusive publication refuses a competing install.
    _verify(path)
    atomic(
        receipt,
        (
            json.dumps(
                {
                    **plan,
                    "state": "installed_hash_verified",
                    "binary_sha256": BINARY_SHA256,
                },
                indent=2,
            )
            + "\n"
        ).encode(),
    )
    return {
        **status(root),
        "binary_verified": True,
        "installation": "installed_hash_verified",
    }
