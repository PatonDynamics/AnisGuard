"""Explicit, bounded contracts for optional standalone Source Lens engines."""

from __future__ import annotations

import hashlib
import io
import os
import re
import selectors
import shutil
import stat
import subprocess
import sys
import time
import zipfile
import zlib
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from threading import Lock

TIMEOUT_SECONDS = 15
CPU_SECONDS = 10
MEMORY_BYTES = 1024**3
OUTPUT_BYTES = 64 * 1024
EXECUTABLE_BYTES = 96 * 1024 * 1024
TEMP_BYTES = 96 * 1024 * 1024
FILE_BYTES = 32 * 1024 * 1024
PROCESS_LIMIT = 64
RUNTIME_DIRECTORY = Path("tools/source-lens/engines/.runtime")
_INVOCATION = Lock()
_APK_CLASSES = re.compile(r"[A-Za-z_$][A-Za-z0-9_$]*(?:\.[A-Za-z_$][A-Za-z0-9_$]*)*\Z")
_ELF_SYMBOL = re.compile(r"[A-Za-z_.$][A-Za-z0-9_.$@]*\Z")


class ProviderError(ValueError):
    def __init__(self, code: str, message: str, status: int):
        super().__init__(message)
        self.code = code
        self.status = status


@dataclass(frozen=True)
class Provider:
    id: str
    label: str
    repository: str
    reviewed_revision: str
    executable: str
    format: str
    format_label: str
    operation: str
    selector_label: str | None
    output_kind: str
    max_input_bytes: int


PROVIDERS = {
    provider.id: provider
    for provider in (
        Provider(
            "kuna",
            "Kuna",
            "https://github.com/Noelo-Lab/kuna",
            "9ce03fa874c298db4dc284da1bed54c6b7348d8f",
            "kuna",
            "x86_64_elf",
            "x86-64 ELF",
            "decompile_selected_symbol",
            "Exact ELF symbol",
            "c_pseudocode",
            4 * 1024 * 1024,
        ),
        Provider(
            "rust_asc",
            "rust_ASC",
            "https://github.com/MG1937/rust_ASC",
            "0daddfb832b24bd0e43e76a9365eab4673db0cec",
            "rust_ASC",
            "single_dex_apk",
            "APK with one classes.dex (DEX 035, 037–040)",
            "decompile_selected_class",
            "Exact dotted Android class",
            "java_pseudocode",
            4 * 1024 * 1024,
        ),
        Provider(
            "wakaru",
            "Wakaru",
            "https://github.com/pionxzh/wakaru",
            "0e4e3fd671b88cb565e5434b872ac6780f7b1074",
            "wakaru",
            "utf8_javascript_file",
            "UTF-8 .js, .mjs or .cjs",
            "rewrite_single_file",
            None,
            "rewritten_javascript",
            512 * 1024,
        ),
    )
}


def _identity(provider: Provider) -> dict:
    return {
        "id": provider.id,
        "label": provider.label,
        "repository": provider.repository,
        "reviewed_contract_revision": provider.reviewed_revision,
        "upstream_license": "Apache-2.0",
        "operation": provider.operation,
        "format": provider.format,
        "format_label": provider.format_label,
        "output_kind": provider.output_kind,
    }


def _runtime_tools() -> tuple[str, str] | None:
    if sys.platform != "linux":
        return None
    sandbox = shutil.which("bwrap", path=os.defpath)
    limits = shutil.which("prlimit", path=os.defpath)
    return (limits, sandbox) if sandbox and limits else None


def _executable(root: Path, provider: Provider) -> Path:
    return root / provider.executable


def _executable_allowed(info: os.stat_result) -> bool:
    return (
        os.name == "posix"
        and stat.S_ISREG(info.st_mode)
        and 0 < info.st_size <= EXECUTABLE_BYTES
        and info.st_uid in {0, os.getuid()}
        and bool(info.st_mode & 0o111)
        and not info.st_mode & 0o6022
    )


def _open_executable(root: Path, provider: Provider):
    fd = os.open(
        _executable(root, provider), os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    )
    binary = os.fdopen(fd, "rb")
    try:
        if not _executable_allowed(os.fstat(fd)) or os.pread(fd, 4, 0) != b"\x7fELF":
            raise OSError("Invalid standalone ELF executable.")
    except OSError:
        binary.close()
        raise
    return binary


def catalogue(root: Path) -> list[dict]:
    tools = _runtime_tools()
    result = []
    for provider in PROVIDERS.values():
        available = False
        if tools:
            try:
                with _open_executable(root, provider):
                    available = True
            except OSError:
                pass
        result.append(
            {
                **_identity(provider),
                "available": available,
                "status": "configured" if available else "unavailable",
                "message": (
                    "Standalone executable and isolation tools found."
                    if available
                    else "Requires a standalone executable and Linux bwrap/prlimit."
                ),
                "selector_label": provider.selector_label,
                "runtime_path": str(RUNTIME_DIRECTORY / provider.executable),
                "limits": {
                    "input_bytes": provider.max_input_bytes,
                    "output_bytes": OUTPUT_BYTES,
                    "wall_seconds": TIMEOUT_SECONDS,
                    "cpu_seconds_per_process": CPU_SECONDS,
                    "address_space_bytes_per_process": MEMORY_BYTES,
                    "processes_and_threads": PROCESS_LIMIT,
                    "temporary_bytes": TEMP_BYTES,
                },
            }
        )
    return result


def choose(provider_id: str, selector: str | None) -> Provider:
    if not isinstance(provider_id, str) or provider_id not in PROVIDERS:
        raise ProviderError(
            "unknown_provider", "Choose a supported optional provider.", 400
        )
    provider = PROVIDERS[provider_id]
    if provider.selector_label is None:
        valid = selector is None
    else:
        pattern = _ELF_SYMBOL if provider.id == "kuna" else _APK_CLASSES
        valid = (
            isinstance(selector, str)
            and len(selector) <= 256
            and pattern.fullmatch(selector)
        )
    if not valid:
        raise ProviderError(
            "invalid_selector",
            f"Provide {provider.selector_label.lower()}."
            if provider.selector_label
            else "Wakaru accepts a JavaScript file without a selector.",
            400,
        )
    return provider


def _valid_apk(data: bytes, limit: int) -> bool:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            entries = archive.infolist()
            names = {entry.filename for entry in entries}
            dex = [
                entry for entry in entries if entry.filename.lower().endswith(".dex")
            ]
            if (
                len(entries) > 256
                or len(names) != len(entries)
                or "AndroidManifest.xml" not in names
                or len(dex) != 1
                or dex[0].filename != "classes.dex"
                or not 112 <= dex[0].file_size <= limit
                or dex[0].flag_bits & 1
                or dex[0].compress_type
                not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED)
            ):
                return False
            with archive.open(dex[0]) as entry:
                header = entry.read(112)
            return (
                len(header) == 112
                and re.fullmatch(rb"dex\n0(?:35|37|38|39|40)\0", header[:8]) is not None
                and int.from_bytes(header[32:36], "little") == dex[0].file_size
                and header[36:44] == b"\x70\x00\x00\x00\x78\x56\x34\x12"
            )
    except (
        zipfile.BadZipFile,
        OSError,
        RuntimeError,
        ValueError,
        EOFError,
        zlib.error,
    ):
        return False


def validate_input(
    provider: Provider, detected: str, fd: int, size: int, path: str
) -> tuple[str, str]:
    if provider.id == "kuna" and detected == "elf":
        header = os.pread(fd, 64, 0)
        if header[4:6] == b"\x02\x01" and header[18:20] == b"\x3e\x00":
            return provider.format, ".elf"
    if provider.id == "rust_asc" and detected == "apk_candidate":
        if _valid_apk(os.pread(fd, size, 0), provider.max_input_bytes):
            return provider.format, ".apk"
    if provider.id == "wakaru" and detected == "javascript_candidate":
        data = os.pread(fd, size, 0)
        try:
            source = data.decode("utf-8-sig")
        except UnicodeDecodeError:
            source = ""
        if source.strip() and "\0" not in source:
            return provider.format, PurePosixPath(path).suffix.lower()
    raise ProviderError(
        "provider_format",
        f"{provider.label} requires {provider.format_label} in this workbench.",
        415,
    )


@contextmanager
def reserve(root: Path, provider: Provider):
    tools = _runtime_tools()
    unavailable = ProviderError(
        "provider_unavailable",
        f"{provider.label} requires its standalone executable and Linux bwrap/prlimit.",
        503,
    )
    if tools is None:
        raise unavailable
    if not _INVOCATION.acquire(blocking=False):
        raise ProviderError(
            "provider_busy", "An optional Source Lens engine is running.", 409
        )
    try:
        try:
            binary = _open_executable(root, provider)
        except OSError as error:
            raise unavailable from error
        with binary:
            yield (*tools, binary)
    finally:
        _INVOCATION.release()


def _arguments(provider: Provider, source: str, selector: str | None) -> list[str]:
    if provider.id == "kuna":
        return ["decompile", source, selector]
    if provider.id == "rust_asc":
        return ["getclass", "--thread", "1", source, selector]
    return [source, "--level", "minimal", "--diagnostics"]


def _collect(process: subprocess.Popen) -> tuple[bytes, bool]:
    deadline = time.monotonic() + TIMEOUT_SECONDS
    output = bytearray()
    diagnostics = bytearray()
    with selectors.DefaultSelector() as poll:
        poll.register(process.stdout, selectors.EVENT_READ, output)
        poll.register(process.stderr, selectors.EVENT_READ, diagnostics)
        while poll.get_map():
            ready = poll.select(max(0, deadline - time.monotonic()))
            if not ready:
                raise subprocess.TimeoutExpired(process.args, TIMEOUT_SECONDS)
            for stream, _ in ready:
                data = stream.data
                chunk = os.read(stream.fd, min(8192, OUTPUT_BYTES + 1 - len(data)))
                if not chunk:
                    poll.unregister(stream.fileobj)
                else:
                    data.extend(chunk)
                    if len(data) > OUTPUT_BYTES:
                        raise ProviderError(
                            "provider_output_limit",
                            "The optional engine exceeded its output limit.",
                            413,
                        )
            if time.monotonic() >= deadline:
                raise subprocess.TimeoutExpired(process.args, TIMEOUT_SECONDS)
    process.wait(timeout=max(0, deadline - time.monotonic()))
    return bytes(output), bool(diagnostics)


def invoke(
    provider: Provider,
    runtime: tuple,
    private: Path,
    artifact: dict,
    selector: str | None,
) -> dict:
    limits, sandbox, binary = runtime
    executable_info = os.fstat(binary.fileno())
    executable_hash = hashlib.sha256()
    for offset in range(0, executable_info.st_size, 1024**2):
        executable_hash.update(
            binary.read(min(1024**2, executable_info.st_size - offset))
        )
    digest = executable_hash.hexdigest()
    source = "/" + private.name
    command = [
        sandbox,
        "--unshare-all",
        "--unshare-user",
        "--disable-userns",
        "--new-session",
        "--die-with-parent",
        "--cap-drop",
        "ALL",
        "--clearenv",
        "--setenv",
        "LANG",
        "C.UTF-8",
        "--setenv",
        "RAYON_NUM_THREADS",
        "1",
        "--ro-bind",
        "/usr/lib",
        "/usr/lib",
        "--ro-bind",
        "/lib",
        "/lib",
        "--ro-bind-try",
        "/lib64",
        "/lib64",
        "--dev",
        "/dev",
        # Standalone Kuna re-execs itself via /proc/self/exe.
        "--proc",
        "/proc",
        "--remount-ro",
        "/proc",
        "--size",
        str(TEMP_BYTES),
        "--tmpfs",
        "/tmp",
        "--ro-bind",
        f"/proc/self/fd/{binary.fileno()}",
        "/provider",
        "--ro-bind",
        str(private),
        source,
        "--ro-bind",
        limits,
        "/prlimit",
        "--remount-ro",
        "/",
        "--chdir",
        "/tmp",
        "--",
        # Apply the task count inside the fresh user namespace.
        "/prlimit",
        f"--cpu={CPU_SECONDS}",
        f"--as={MEMORY_BYTES}",
        f"--fsize={FILE_BYTES}",
        f"--nproc={PROCESS_LIMIT}",
        "--core=0",
        "--",
        "/provider",
        *_arguments(provider, source, selector),
    ]
    try:
        with subprocess.Popen(
            command,
            cwd=private.parent,
            env={},
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            pass_fds=(binary.fileno(),),
            start_new_session=True,
        ) as process:
            try:
                data, diagnostic = _collect(process)
            finally:
                if process.poll() is None:
                    process.kill()
            if process.returncode:
                raise ProviderError(
                    "provider_failed",
                    "The isolated engine did not produce a successful result.",
                    502,
                )
    except subprocess.TimeoutExpired as error:
        raise ProviderError(
            "provider_timeout", "The optional engine exceeded its time limit.", 504
        ) from error
    except OSError as error:
        raise ProviderError(
            "provider_start", "The isolated engine could not start.", 503
        ) from error
    current = os.fstat(binary.fileno())
    if (current.st_size, current.st_mtime_ns, current.st_ctime_ns) != (
        executable_info.st_size,
        executable_info.st_mtime_ns,
        executable_info.st_ctime_ns,
    ):
        raise ProviderError(
            "provider_changed",
            "The standalone executable changed during analysis.",
            409,
        )
    try:
        output = data.decode("utf-8")
    except UnicodeDecodeError as error:
        raise ProviderError(
            "provider_output", "The optional engine returned non-UTF-8 output.", 502
        ) from error
    if not output.strip():
        raise ProviderError(
            "provider_output", "The optional engine returned no readable output.", 502
        )
    return {
        "provider": {**_identity(provider), "executable_sha256": digest},
        "artifact": artifact,
        "selector": selector,
        "output": {
            "text": output,
            "sha256": hashlib.sha256(data).hexdigest(),
            "bytes": len(data),
        },
        "diagnostic_output_present": diagnostic,
        "limitation": (
            "Engine-generated approximation. "
            "Original source, behavior, and reuse rights are unverified."
        ),
    }
