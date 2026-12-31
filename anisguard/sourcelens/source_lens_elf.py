"""Resolve one exact ELF symbol and analyze its bytes with local Ghidra."""

from __future__ import annotations

import json
import mmap
import os
import signal
import stat
import struct
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path
from threading import Event

SYMBOL_LIMIT = 512
EXTENT_LIMIT = 65536
SELECTED_TIMEOUT = 85
RESULT_LIMIT = 512 * 1024
SCRIPT = "AnisGuardSelectedElfFunction.java"

_HEADER = struct.Struct("<16sHHIQQQIHHHHHH")
_PROGRAM = struct.Struct("<IIQQQQQQ")
_SECTION = struct.Struct("<IIQQQQIIQQ")
_SYMBOL = struct.Struct("<IBBHQQ")
_SECTION_LIMIT = 16384
_TABLE_ENTRY_LIMIT = 1000000


class SelectedElfError(ValueError):
    def __init__(self, code: str, message: str, status: int = 422):
        super().__init__(message)
        self.code = code
        self.status = status


@dataclass(frozen=True)
class _Section:
    kind: int
    flags: int
    address: int
    offset: int
    size: int
    link: int
    entry_size: int

    @classmethod
    def read(cls, image: mmap.mmap, offset: int) -> _Section:
        _, kind, flags, address, start, size, link, _, _, entry_size = (
            _SECTION.unpack_from(image, offset)
        )
        return cls(kind, flags, address, start, size, link, entry_size)

    def fits(self, length: int) -> bool:
        return self.offset + self.size <= length


def _check_time(cancel: Event, deadline: float) -> None:
    if cancel.is_set():
        raise SelectedElfError(
            "cancelled", "Selected function analysis was cancelled.", 409
        )
    if time.monotonic() >= deadline:
        raise SelectedElfError(
            "engine_timeout", "Ghidra exceeded the selected function time limit.", 504
        )


def _bad_elf() -> SelectedElfError:
    return SelectedElfError(
        "invalid_elf", "The ELF symbol or section data is malformed."
    )


def _has_executable_load(
    image: mmap.mmap, table: int, count: int, address: int, offset: int, extent: int
) -> bool:
    for index in range(count):
        kind, flags, start, virtual, _, file_size, memory_size, _ = (
            _PROGRAM.unpack_from(image, table + index * _PROGRAM.size)
        )
        relative = address - virtual
        if (
            kind == 1  # PT_LOAD
            and flags & 1  # PF_X
            and 0 <= relative <= file_size - extent
            and offset == start + relative
            and file_size <= memory_size
            and start + file_size <= len(image)
            and virtual + memory_size <= 1 << 64
        ):
            return True
    return False


def _elf_extent(
    image: mmap.mmap, symbol: str, cancel: Event, deadline: float
) -> tuple[int, int]:
    sections, program, program_count = _elf_tables(image)
    match, selected_extent = _elf_symbol_definition(
        image, sections, symbol, cancel, deadline
    )
    if match is None or not selected_extent:
        raise SelectedElfError(
            "symbol_missing",
            "No defined function has that exact ELF symbol and a nonzero size.",
            404,
        )
    section_index, value = match
    extent = selected_extent
    if extent > EXTENT_LIMIT:
        raise SelectedElfError(
            "extent_limit", "The selected function exceeds 64 KiB.", 413
        )
    if not 0 < section_index < min(len(sections), 0xFF00):
        raise _bad_elf()
    section = sections[section_index]
    relative = value - section.address
    if (
        section.kind != 1  # SHT_PROGBITS
        or section.flags & 6 != 6  # SHF_ALLOC | SHF_EXECINSTR
        or section.flags & 0x800  # SHF_COMPRESSED
        or not section.fits(len(image))
        or relative < 0
        or relative + extent > section.size
    ):
        raise _bad_elf()
    offset = section.offset + relative
    if not _has_executable_load(image, program, program_count, value, offset, extent):
        raise _bad_elf()
    return offset, extent


def _elf_tables(image):
    if len(image) < _HEADER.size:
        raise _bad_elf()
    (
        ident,
        kind,
        machine,
        version,
        _,
        program,
        table,
        _,
        size,
        program_entry,
        program_count,
        entry,
        count,
        _,
    ) = _HEADER.unpack_from(image)
    if (
        not ident.startswith(b"\x7fELF\x02\x01\x01")
        or kind not in (2, 3)  # ET_EXEC and ET_DYN
        or machine != 62  # EM_X86_64
    ):
        raise SelectedElfError(
            "selected_format",
            "Selected functions require an x86-64 ELF executable or shared library.",
            415,
        )
    if version != 1 or size != _HEADER.size:
        raise _bad_elf()
    if not table and not count:
        raise SelectedElfError(
            "symbol_missing", "The ELF has no usable symbol table.", 404
        )
    if entry != _SECTION.size or not _HEADER.size <= table <= len(image) - entry:
        raise _bad_elf()
    if not count:  # ELF extended section count is stored in section zero.
        count = _Section.read(image, table).size
    if not 0 < count <= _SECTION_LIMIT or table + entry * count > len(image):
        raise _bad_elf()
    if program_count == 0xFFFF:  # PN_XNUM is extended through section zero's sh_info.
        program_count = _SECTION.unpack_from(image, table)[7]
    if (
        program_entry != _PROGRAM.size
        or not 0 < program_count <= _SECTION_LIMIT
        or not _HEADER.size <= program <= len(image) - program_count * program_entry
    ):
        raise _bad_elf()
    sections = [_Section.read(image, table + index * entry) for index in range(count)]
    return sections, program, program_count


def _elf_symbol_definition(image, sections, symbol, cancel, deadline):
    needle = symbol.encode("ascii") + b"\0"
    match: tuple[int, int] | None = None
    selected_extent = 0
    for definition, extent in _elf_function_symbols(
        image, sections, needle, cancel, deadline
    ):
        # Both tables can describe one definition with different metadata.
        if match is not None and (
            match != definition
            or (selected_extent and extent and selected_extent != extent)
        ):
            raise SelectedElfError(
                "symbol_ambiguous",
                "The ELF contains multiple definitions of that exact function.",
                409,
            )
        match = definition
        selected_extent = selected_extent or extent
    return match, selected_extent


def _elf_function_symbols(image, sections, needle, cancel, deadline):
    scanned = 0
    count = len(sections)
    for section in sections:
        if section.kind not in (2, 11):  # SHT_SYMTAB and SHT_DYNSYM
            continue
        strings = _elf_symbol_strings(image, sections, section, count)
        scanned += section.size // _SYMBOL.size
        if scanned > _TABLE_ENTRY_LIMIT:
            raise SelectedElfError(
                "symbol_limit", "The ELF symbol table exceeds the scan limit."
            )
        for index in range(0, section.size, _SYMBOL.size):
            if index % (_SYMBOL.size * 4096) == 0:
                _check_time(cancel, deadline)
            name, info, _, section_index, value, extent = _SYMBOL.unpack_from(
                image, section.offset + index
            )
            if name >= strings.size:
                raise _bad_elf()
            if (
                info & 0xF == 2  # STT_FUNC
                and section_index != 0  # SHN_UNDEF
                and name + len(needle) <= strings.size
                and image[strings.offset + name : strings.offset + name + len(needle)]
                == needle
            ):
                yield (section_index, value), extent


def _elf_symbol_strings(image, sections, section, count):
    if (
        section.entry_size != _SYMBOL.size
        or section.size % _SYMBOL.size
        or not section.fits(len(image))
        or not 0 < section.link < count
    ):
        raise _bad_elf()
    strings = sections[section.link]
    if strings.kind != 3 or not strings.fits(len(image)):
        raise _bad_elf()
    return strings


def run_selected(
    private: Path,
    symbol: str,
    sha256: str,
    ghidra: Path,
    java: Path,
    script: Path,
    cancel: Event,
) -> dict:
    """Analyze the sealed private copy using an isolated headless process group."""
    deadline = time.monotonic() + SELECTED_TIMEOUT
    _check_time(cancel, deadline)
    with (
        private.open("rb") as stream,
        mmap.mmap(stream.fileno(), 0, access=mmap.ACCESS_READ) as image,
    ):
        offset, extent = _elf_extent(image, symbol, cancel, deadline)

    scratch = private.parent
    for directory in ("home", "tmp", "config", "cache", "data", "state", "scripts"):
        (scratch / directory).mkdir(mode=0o700)
    (scratch / "scripts" / SCRIPT).write_bytes(script.read_bytes())
    env = {
        "PATH": str(java / "bin") + os.pathsep + os.defpath,
        "JAVA_HOME": str(java),
        "HOME": str(scratch / "home"),
        "TMPDIR": str(scratch / "tmp"),
        "XDG_CONFIG_HOME": str(scratch / "config"),
        "XDG_CACHE_HOME": str(scratch / "cache"),
        "XDG_DATA_HOME": str(scratch / "data"),
        "XDG_STATE_HOME": str(scratch / "state"),
        "LANG": "C.UTF-8",
        "GHIDRA_HEADLESS_MAXMEM": "1G",
        "JDK_JAVA_OPTIONS": (
            f"-Duser.home={scratch / 'home'} -Djava.io.tmpdir={scratch / 'tmp'}"
        ),
    }
    result_path = scratch / "result.json"
    _check_time(cancel, deadline)
    process = subprocess.Popen(
        [
            "/bin/sh",
            "-c",
            'ulimit -f 524288 && ulimit -n 512 && exec "$@"',
            "source-lens-ghidra",
            str(ghidra / "support/analyzeHeadless"),
            str(scratch),
            "selected",
            "-import",
            str(private),
            "-readOnly",
            "-deleteProject",
            "-noanalysis",
            "-max-cpu",
            "2",
            "-loader",
            "ElfLoader",
            "-loader-loadLibraries",
            "false",
            "-loader-linkExistingProjectLibraries",
            "false",
            "-librarySearchPaths",
            str(scratch),
            "-log",
            str(scratch / "ghidra.log"),
            "-scriptlog",
            str(scratch / "script.log"),
            "-scriptPath",
            str(scratch / "scripts"),
            "-postScript",
            SCRIPT,
            symbol.encode("ascii").hex(),
            str(offset),
            str(extent),
            sha256,
            str(java),
            str(result_path),
        ],
        cwd=scratch,
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )
    try:
        while True:
            _check_time(cancel, deadline)
            try:
                status = process.wait(timeout=0.2)
                break
            except subprocess.TimeoutExpired:
                continue
    except BaseException:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        try:
            process.wait(timeout=2)
        except subprocess.TimeoutExpired:
            # The workbench checks the owned private environment before cleanup.
            pass
        raise
    if status or not result_path.exists():
        raise SelectedElfError(
            "engine_analysis",
            "Ghidra could not analyze the selected ELF function.",
            502,
        )

    return _read_selected_elf_result(result_path, offset, extent)


def _read_selected_elf_result(result_path, offset, extent):
    fd = os.open(result_path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise _bad_result()
        data = stream.read(RESULT_LIMIT + 1)
    if len(data) > RESULT_LIMIT:
        raise _bad_result()
    try:
        result = json.loads(data)
    except (ValueError, RecursionError) as exc:
        raise _bad_result() from exc
    if (
        not isinstance(result, dict)
        or result.get("offset") != offset
        or result.get("extent") != extent
    ):
        raise _bad_result()
    return result


def _bad_result() -> SelectedElfError:
    return SelectedElfError(
        "engine_protocol", "Ghidra returned an invalid selected function result.", 502
    )
