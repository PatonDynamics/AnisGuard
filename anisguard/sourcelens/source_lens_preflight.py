"""Bounded static indicators. A marker is evidence of bytes, never a verdict."""

from __future__ import annotations

import hashlib
import os
import re
from pathlib import PurePosixPath

SAMPLE_LIMIT = 64 * 1024
JS_SUFFIXES = {".js", ".mjs", ".cjs"}
MARKERS = {
    "packer_marker": (
        re.compile(rb"UPX[!012]|\.vmp[01]|VMProtect|\.themida|Themida"),
        "A packer or protection marker occurs in the sample. "
        "Static code coverage can be incomplete.",
    ),
    "debugger_check_marker": (
        re.compile(
            rb"\b(?:ptrace|IsDebuggerPresent|CheckRemoteDebuggerPresent|NtQueryInformationProcess|TracerPid)\b"
        ),
        "A debugger-related name occurs in the sample. "
        "Its presence alone does not establish how the program uses it.",
    ),
    "dynamic_javascript_marker": (
        re.compile(rb"\b(?:eval|Function)\s*\(|\bdebugger\s*;"),
        "The sample contains a dynamic-code or debugger marker. "
        "Static rewrites may miss runtime behavior.",
    ),
    "source_map_reference": (
        re.compile(rb"sourceMappingURL\s*="),
        "The sample references a source map. "
        "This check does not resolve it or recover its original source.",
    ),
    "android_protection_marker": (
        re.compile(rb"\blib(?:jiagu|DexProtector|shella)\.so\b"),
        "A library name associated with Android app protection occurs in the sample.",
    ),
}


def extra_format(fd: int, size: int, path: str) -> str | None:
    suffix = PurePosixPath(path).suffix.lower()
    header = os.pread(fd, min(size, 4096), 0)
    if suffix == ".apk" and header.startswith(b"PK\x03\x04"):
        return "apk_candidate"
    if suffix in JS_SUFFIXES and header and b"\x00" not in header:
        try:
            # A bounded sample can end within a multibyte character.
            header.decode("utf-8-sig")
        except UnicodeDecodeError as error:
            if error.reason != "unexpected end of data" or len(header) == size:
                return None
        return "javascript_candidate"
    return None


def scan(fd: int, size: int, fmt: str) -> dict:
    if size <= SAMPLE_LIMIT:
        ranges = [(0, size)]
    else:
        half = SAMPLE_LIMIT // 2
        ranges = [(0, half), (size - half, half)]
    samples = []
    findings = {}
    marker_ids = {
        "javascript_candidate": ("dynamic_javascript_marker", "source_map_reference"),
        "apk_candidate": ("android_protection_marker",),
    }.get(fmt, ("packer_marker", "debugger_check_marker"))
    for offset, length in ranges:
        data = os.pread(fd, length, offset)
        samples.append(
            {
                "offset": offset,
                "bytes": len(data),
                "sha256": hashlib.sha256(data).hexdigest(),
            }
        )
        for marker_id in marker_ids:
            pattern, message = MARKERS[marker_id]
            match = pattern.search(data)
            if match and marker_id not in findings:
                findings[marker_id] = {
                    "id": marker_id,
                    "offset": offset + match.start(),
                    "message": message,
                }
    return {
        "method": "static_byte_markers",
        "samples": samples,
        "sampled_bytes": sum(sample["bytes"] for sample in samples),
        "complete_byte_coverage": size <= SAMPLE_LIMIT,
        "warnings": list(findings.values()),
        "limitation": (
            "This scan looks for a few known byte patterns. "
            "Protection, obfuscation and dynamic behavior may still be present."
        ),
    }
