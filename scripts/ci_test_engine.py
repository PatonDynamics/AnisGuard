#!/usr/bin/env python3
"""Build and verify the current-source native engine used by CI tests."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
from pathlib import Path

MANIFEST_NAME = "gem-core-controller.build.json"
BINARY_NAME = "gem-core-controller"
RUNTIME_NAME = "gem-core.exe" if os.name == "nt" else "gem-core"
COMPILE_FLAGS = ("-std=c++17", "-O2", "-Wall", "-Wextra", "-Wpedantic")


def read_regular_bytes(path: Path) -> bytes:
    """Refuse links/special files before a bounded filesystem read can block."""
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    if path.is_symlink():
        raise ValueError(f"CI engine input is linked: {path}")
    with os.fdopen(os.open(path, flags), "rb") as handle:
        before = os.fstat(handle.fileno())
        if not stat.S_ISREG(before.st_mode):
            raise ValueError(f"CI engine input is not a regular file: {path}")
        data = handle.read()
        after = os.fstat(handle.fileno())
    fields = ("st_dev", "st_ino", "st_size", "st_mtime_ns", "st_ctime_ns")
    if any(getattr(before, field) != getattr(after, field) for field in fields):
        raise ValueError(f"CI engine input changed during read: {path}")
    return data


def sha256(path: Path) -> str:
    return hashlib.sha256(read_regular_bytes(path)).hexdigest()


def source_headers(source: Path) -> dict[str, str]:
    """Bind the complete local quoted-header closure used by this source."""
    root = source.parent.resolve(strict=True)
    pending = [source]
    result: dict[str, str] = {}
    pattern = re.compile(r'^\s*#\s*include\s*"([^"\n]+)"', re.MULTILINE)
    while pending:
        current = pending.pop()
        for reference in pattern.findall(read_regular_bytes(current).decode("utf-8")):
            header = current.parent / reference
            if header.is_symlink():
                raise ValueError(f"CI engine source header is linked: {header}")
            relative = header.resolve(strict=True).relative_to(root).as_posix()
            if relative not in result:
                result[relative] = sha256(header)
                pending.append(header)
    return dict(sorted(result.items()))


def compiler_identity(command: str) -> tuple[str, str]:
    executable = shutil.which(command)
    if executable is None:
        raise ValueError(f"Cannot resolve test-engine compiler: {command}")
    result = subprocess.run(
        [command, "--version"], check=True, capture_output=True, text=True
    )
    output = result.stdout or result.stderr
    version = output.splitlines()[0] if output.splitlines() else "unknown"
    return str(Path(executable).resolve()), version


def build_manifest(source: Path, binary: Path, compiler: str) -> dict[str, object]:
    source = source.absolute()
    binary = binary.absolute()
    executable, version = compiler_identity(compiler)
    return {
        "schema_version": 1,
        "kind": "anisguard_experimental_test_engine",
        "source_path": source.name,
        "source_sha256": sha256(source),
        "source_headers_sha256": source_headers(source),
        "compiler_command": compiler,
        "compiler_executable": executable,
        "compiler_version": version,
        "compile_flags": list(COMPILE_FLAGS),
        "binary_path": binary.name,
        "binary_sha256": sha256(binary),
        "binary_size_bytes": binary.stat().st_size,
    }


def write_manifest(path: Path, record: dict[str, object]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(record, handle, indent=2)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def build(source: Path, output_dir: Path, compiler: str) -> dict[str, object]:
    source = source.absolute()
    output_dir.mkdir(parents=True, exist_ok=True)
    binary = output_dir / BINARY_NAME
    manifest_path = output_dir / MANIFEST_NAME
    if (
        binary.exists()
        or binary.is_symlink()
        or manifest_path.exists()
        or manifest_path.is_symlink()
    ):
        raise ValueError(f"Refusing to overwrite test-engine artifacts in {output_dir}")
    compiler_identity(compiler)
    inputs_before = (sha256(source), source_headers(source))
    subprocess.run(
        [compiler, *COMPILE_FLAGS, str(source), "-o", str(binary)], check=True
    )
    record = build_manifest(source, binary, compiler)
    if inputs_before != (record["source_sha256"], record["source_headers_sha256"]):
        raise ValueError("CI test-engine source inputs changed during compilation")
    write_manifest(manifest_path, record)
    return record


def verify(
    source: Path, binary: Path, compiler: str, manifest_path: Path | None = None
) -> dict[str, object]:
    source = source.absolute()
    binary = binary.absolute()
    if not os.access(binary, os.X_OK):
        raise ValueError(f"CI test engine is not executable: {binary}")
    manifest_path = manifest_path or binary.parent / MANIFEST_NAME
    manifest_raw = read_regular_bytes(manifest_path)
    manifest = json.loads(manifest_raw)
    if not isinstance(manifest, dict):
        raise ValueError("CI test-engine manifest must be an object")
    executable, version = compiler_identity(compiler)
    checks = {
        "schema": manifest.get("schema_version") == 1,
        "kind": manifest.get("kind") == "anisguard_experimental_test_engine",
        "source_path": manifest.get("source_path") == source.name,
        "source_sha256": manifest.get("source_sha256") == sha256(source),
        "source_headers_sha256": manifest.get("source_headers_sha256")
        == source_headers(source),
        "compiler_command": manifest.get("compiler_command") == compiler,
        "compiler_executable": manifest.get("compiler_executable") == executable,
        "compiler_version": manifest.get("compiler_version") == version,
        "compile_flags": manifest.get("compile_flags") == list(COMPILE_FLAGS),
        "binary_path": manifest.get("binary_path") == binary.name,
        "binary_sha256": manifest.get("binary_sha256") == sha256(binary),
        "binary_size_bytes": manifest.get("binary_size_bytes") == binary.stat().st_size,
    }
    if not all(checks.values()):
        raise ValueError(f"CI test-engine manifest mismatch: {checks}")
    return {
        "verified": checks,
        "manifest": str(manifest_path.resolve()),
        "manifest_sha256": hashlib.sha256(manifest_raw).hexdigest(),
        "binary_sha256": manifest["binary_sha256"],
    }


def stage_runtime(
    source: Path, binary: Path, compiler: str, manifest_path: Path | None = None
) -> dict[str, object]:
    """Publish verified CI bytes only into an absent local application runtime."""
    source = source.absolute()
    binary = binary.absolute()
    verified = verify(source, binary, compiler, manifest_path)
    target = source.parent / RUNTIME_NAME
    if target.exists() or target.is_symlink():
        if (
            target.is_symlink()
            or not target.is_file()
            or not os.access(target, os.X_OK)
        ):
            raise ValueError(f"Refusing unsafe existing local runtime: {target}")
        return {
            "status": "existing_runtime_preserved",
            "target": str(target),
            "target_sha256": sha256(target),
        }

    # This private, newly owned directory retains all partial evidence. Never
    # remove the destination on failure: a concurrent actor may now own it.
    stage_dir = Path(tempfile.mkdtemp(prefix=".ci-runtime-stage-", dir=source.parent))
    staged = stage_dir / "gem-core"
    receipt_path = stage_dir / "receipt.json"
    receipt: dict[str, object] = {
        "schema_version": 1,
        "kind": "ci_local_runtime_publication",
        "status": "pending",
        "source": str(source),
        "shared_binary": str(binary),
        "target": str(target),
        "staged_binary": str(staged),
        "manifest": verified["manifest"],
        "manifest_sha256": verified["manifest_sha256"],
        "build_manifest": json.loads(
            read_regular_bytes(Path(str(verified["manifest"])))
        ),
        "expected_binary_sha256": verified["binary_sha256"],
    }
    write_manifest(receipt_path, receipt)
    try:
        shutil.copyfile(binary, staged)
        staged.chmod(0o755)
        if sha256(staged) != verified["binary_sha256"]:
            raise ValueError("CI runtime staging hash differs from verified engine")
        if verify(source, binary, compiler, manifest_path) != verified:
            raise ValueError("CI runtime inputs changed before publication")
        # A hard link is an atomic no-replace publication on the target's own
        # filesystem. EEXIST refuses a concurrent file without deleting it.
        os.link(staged, target)
        target_hash = sha256(target)
        if target_hash != verified["binary_sha256"]:
            raise ValueError("CI published runtime hash changed after publication")
        # Detach the retained staging evidence into its own inode so target
        # keeps st_nlink == 1 for hard-link safety checks in deployment/runtime.
        evidence_copy = stage_dir / "gem-core.evidence"
        shutil.copyfile(target, evidence_copy)
        evidence_copy.chmod(0o755)
        os.replace(evidence_copy, staged)
        receipt.update(status="published", target_sha256=target_hash)
        write_manifest(receipt_path, receipt)
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        receipt.update(status="failed", error=f"{type(error).__name__}: {error}")
        write_manifest(receipt_path, receipt)
        raise
    return {
        "status": "published",
        "target": str(target),
        "target_sha256": receipt["target_sha256"],
        "receipt": str(receipt_path),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    build_parser = commands.add_parser("build")
    build_parser.add_argument("--source", type=Path, required=True)
    build_parser.add_argument("--output-dir", type=Path, required=True)
    build_parser.add_argument("--compiler", default=os.environ.get("CXX", "g++"))
    verify_parser = commands.add_parser("verify")
    verify_parser.add_argument("--source", type=Path, required=True)
    verify_parser.add_argument("--binary", type=Path, required=True)
    verify_parser.add_argument("--manifest", type=Path)
    verify_parser.add_argument("--compiler", default=os.environ.get("CXX", "g++"))
    stage_parser = commands.add_parser("stage-runtime")
    stage_parser.add_argument("--source", type=Path, required=True)
    stage_parser.add_argument("--binary", type=Path, required=True)
    stage_parser.add_argument("--manifest", type=Path)
    stage_parser.add_argument("--compiler", default=os.environ.get("CXX", "g++"))
    args = parser.parse_args(argv)
    try:
        if args.command == "build":
            result = build(args.source, args.output_dir, args.compiler)
        elif args.command == "verify":
            result = verify(args.source, args.binary, args.compiler, args.manifest)
        else:
            result = stage_runtime(
                args.source, args.binary, args.compiler, args.manifest
            )
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        print(str(error), file=sys.stderr)
        return 1
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
