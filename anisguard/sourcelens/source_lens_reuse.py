"""Review a selected source component and stage an exact local export."""

from __future__ import annotations

import hmac
import io
import os
import re
import secrets
import stat
import zipfile
from contextlib import contextmanager
from pathlib import Path
from unicodedata import normalize
from urllib.parse import urlsplit

from anisguard.core.source_graph import _directory
from anisguard.platform.deployment_transaction import digest, encoded

RECOVERY = (".codex", "recovery", "source-lens-reuse")
MAX_FILES = 24
MAX_FILE_BYTES = 8 * 1024 * 1024
MAX_TOTAL_BYTES = 16 * 1024 * 1024
SOURCE_EXCERPT_BYTES = 4096
NOTICE_BYTES = 32768
_PREVIEW_KEY = secrets.token_bytes(32)
_REVISION = re.compile(r"(?:[a-fA-F0-9]{40}|[a-fA-F0-9]{64})\Z")
_SHA256 = re.compile(r"[a-fA-F0-9]{64}\Z")
_UNSAFE_PART = re.compile(r'[\\:<>"|?*\x00-\x1f\x7f]')
_WINDOWS_DEVICE = re.compile(r"(?:CON|PRN|AUX|NUL|COM[0-9¹²³]|LPT[0-9¹²³])$", re.I)
_REQUIRED_REVIEW_FIELDS = (
    "dependencies",
    "assets",
    "destination",
    "adaptation",
    "verification",
)
_LINK_FIELDS = ("artifact_digest", "evidence_locator", "procedure")
RECOVERED_MEMBER = "function.pseudocode.c"
_LICENSE_EVIDENCE = (
    "License names and notices are optional and recorded as supplied. The review "
    "checks the selected local bytes and records your permission basis."
)


class ReuseError(ValueError):
    """The selected files or reviewed export could not be verified safely."""


def _text(value, label, limit=4000):
    if not isinstance(value, str) or len(value) > limit or "\0" in value:
        raise ReuseError(f"{label} must be bounded text.")
    try:
        value.encode("utf-8")
    except UnicodeError:
        raise ReuseError(f"{label} must be valid UTF-8 text.") from None
    return value.strip()


def _source_path(value):
    trimmed = _text(value, "Selected file path", 1024)
    parts = trimmed.split("/")
    if value != trimmed or any(
        not part
        or part.endswith((".", " "))
        or _UNSAFE_PART.search(part)
        or _WINDOWS_DEVICE.fullmatch(part.split(".", 1)[0])
        for part in parts
    ):
        raise ReuseError(
            "Use a portable workspace-relative path for each selected file."
        )
    folded = tuple(part.casefold() for part in parts)
    if (
        ".git" in folded
        or folded[:2] == (".agents", "memory")
        or (folded[0] == ".codex" and folded[:2] != (".codex", "recovery"))
        or folded[:3] == RECOVERY
    ):
        raise ReuseError("Choose component files outside private metadata and exports.")
    return value


def _selection(review, key):
    values = review.get(key, [])
    if not isinstance(values, list) or len(values) > MAX_FILES:
        raise ReuseError(f"{key} must be a list of at most {MAX_FILES} paths.")
    return [_source_path(value) for value in values]


def _portable_key(path):
    return normalize("NFC", path.casefold())


def _validate_archive_paths(paths):
    files = {_portable_key(path) for path in paths}
    prefixes = {}
    for path in paths:
        parts = path.split("/")
        for depth in range(1, len(parts)):
            parent = "/".join(parts[:depth])
            key = _portable_key(parent)
            if key in files or prefixes.setdefault(key, parent) != parent:
                raise ReuseError(
                    "Selected archive paths collide on other file systems."
                )


def _upstream_url(value):
    value = _text(value, "Upstream URL", 2048)
    try:
        parsed = urlsplit(value)
        usable = parsed.scheme == "https" and parsed.hostname and parsed.path.strip("/")
        if parsed.port is not None and not 0 < parsed.port < 65536:
            usable = False
    except ValueError:
        usable = False
    if not usable or re.search(r"\s|\\|@|[?#]", value):
        raise ReuseError("Use an HTTPS upstream URL without credentials or query data.")
    return value


def _review(request, *, has_recovered=False):
    if not isinstance(request, dict):
        raise ReuseError("Supply a review object for the selected component.")
    files = _selection(request, "files")
    notices = _selection(request, "notices")
    paths = [_portable_key(path) for path in (*files, *notices)]
    if (
        (not files and not has_recovered)
        or len(paths) + int(has_recovered) > MAX_FILES
        or len(paths) != len(set(paths))
    ):
        raise ReuseError(f"Select up to {MAX_FILES} distinct files, including source.")
    _validate_archive_paths(files)
    _validate_archive_paths(notices)
    revision = _text(request.get("upstream_revision"), "Upstream revision", 64)
    if not _REVISION.fullmatch(revision):
        raise ReuseError("Use a full upstream commit hash for the revision.")
    permission = request.get("permission", "unknown")
    if permission not in ("unknown", "confirmed"):
        raise ReuseError("Permission must be unknown or explicitly confirmed.")
    review = {
        "upstream_url": _upstream_url(request.get("upstream_url")),
        "upstream_revision": revision.lower(),
        "files": files,
        "notices": notices,
        "permission": permission,
        "permission_basis": _text(
            request.get("permission_basis", ""), "permission_basis"
        ),
        "license_label": _text(request.get("license_label", ""), "license_label"),
    }
    for key in _REQUIRED_REVIEW_FIELDS:
        review[key] = _text(request.get(key, ""), key)
    for key in () if has_recovered else _LINK_FIELDS:
        link = _text(request.get(key, ""), key)
        if link:
            review[key] = link
    if "artifact_digest" in review:
        if not _SHA256.fullmatch(review["artifact_digest"]):
            raise ReuseError("An artifact digest must be a SHA-256 value.")
        review["artifact_digest"] = review["artifact_digest"].lower()
    return review


def _file_key(info, *, selected):
    identity = info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_mode
    # Linking then unlinking a verified stage can change ctime during a retry.
    return (*identity, info.st_ctime_ns) if selected else identity


def _read_regular(directory, name, limit, *, selected):
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    with os.fdopen(os.open(name, flags, dir_fd=directory), "rb") as stream:
        before = os.fstat(stream.fileno())
        if not stat.S_ISREG(before.st_mode) or (selected and before.st_nlink != 1):
            raise ReuseError("Review requires regular files without links.")
        if before.st_size > limit:
            raise ReuseError(
                "The selected file or combined review exceeds its size limit."
            )
        data = stream.read(limit + 1)
        after = os.fstat(stream.fileno())
    current = os.stat(name, dir_fd=directory, follow_symlinks=False)
    after_key = _file_key(after, selected=selected)
    if len(data) != before.st_size or _file_key(before, selected=selected) != after_key:
        raise ReuseError("A selected file changed while being read. Review again.")
    if after_key != _file_key(current, selected=selected):
        raise ReuseError("A selected file moved while being read. Review again.")
    return data, stat.S_IMODE(after.st_mode)


@contextmanager
def _folder(root, parts, *, create=False):
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    directory = os.dup(root)
    try:
        for part in parts:
            if create:
                try:
                    os.mkdir(part, mode=0o700, dir_fd=directory)
                except FileExistsError:
                    pass
            child = os.open(part, flags, dir_fd=directory)
            os.close(directory)
            directory = child
        yield directory
    finally:
        os.close(directory)


def _snapshot(root, review):
    entries, contents, remaining = [], {}, MAX_TOTAL_BYTES
    for group, role in (("files", "source"), ("notices", "notice")):
        for relative in review[group]:
            *parents, name = relative.split("/")
            limit = NOTICE_BYTES if role == "notice" else MAX_FILE_BYTES
            try:
                with _folder(root, parents) as directory:
                    data, _ = _read_regular(
                        directory, name, min(limit, remaining), selected=True
                    )
            except OSError:
                raise ReuseError(
                    f"Cannot open an unlinked workspace file: {relative}"
                ) from None
            entries.append(
                {
                    "path": relative,
                    "role": role,
                    "bytes": len(data),
                    "sha256": digest(data),
                }
            )
            contents[role, relative] = data
            remaining -= len(data)
    return entries, contents


def _text_excerpt(entry, data):
    limit = NOTICE_BYTES if entry["role"] == "notice" else SOURCE_EXCERPT_BYTES
    text = None
    if b"\0" not in data[:limit]:
        try:
            # A source excerpt can stop inside a multibyte character.
            excerpt = data[:limit]
            text = excerpt.decode(
                "utf-8", errors="replace" if len(data) > limit else "strict"
            )
        except UnicodeError:
            pass
    return {**entry, "text_preview": text, "text_truncated": len(data) > limit}


def _export_reason(review, files):
    if not files:
        return "Select at least one source file to export."
    if review["permission"] != "confirmed" or not review["permission_basis"]:
        return (
            "Reuse permission is unresolved. Confirm permission and record its basis."
        )
    if any(
        item["role"] == "notice" and not (item["text_preview"] or "").strip()
        for item in files
    ):
        return "Each selected notice must contain readable, non-empty UTF-8 text."
    missing = [field for field in _REQUIRED_REVIEW_FIELDS if not review[field]]
    if missing:
        return f"Complete the review fields: {', '.join(missing)}."
    return None


@contextmanager
def _workspace_directory(repo):
    if (
        os.name != "posix"
        or os.open not in os.supports_dir_fd
        or not hasattr(os, "O_NOFOLLOW")
    ):
        raise ReuseError("Safe source reuse access is unavailable on this platform.")
    if repo.anchor != "/" or len(repo.parts) < 2 or ".." in repo.parts:
        raise ReuseError("Use an exact absolute workspace directory.")
    try:
        with _directory(repo) as directory:
            yield directory
    except OSError:
        raise ReuseError(
            "The workspace is unavailable or contains a linked path."
        ) from None


def _workspace_identity(repo, directory):
    info = os.fstat(directory)
    return str(repo), info.st_dev, info.st_ino


def _preview(repo, request, recovered=None):
    review = _review(request, has_recovered=recovered is not None)
    with _workspace_directory(repo) as root:
        workspace = _workspace_identity(repo, root)
        entries, contents = _snapshot(root, review)
    analysis = None
    if recovered is not None:
        analysis, data = recovered()
        if len(data) + sum(entry["bytes"] for entry in entries) > MAX_TOTAL_BYTES:
            raise ReuseError(
                "The recovered code and selected files exceed the export size limit."
            )
        entries.append(
            {
                "path": RECOVERED_MEMBER,
                "role": "decompiled",
                "bytes": len(data),
                "sha256": digest(data),
            }
        )
        contents["decompiled", RECOVERED_MEMBER] = data
    with _workspace_directory(repo) as current:
        if _workspace_identity(repo, current) != workspace:
            raise ReuseError("The workspace changed during preview. Review again.")
    files = [
        _text_excerpt(entry, contents[entry["role"], entry["path"]])
        for entry in entries
    ]
    reason = _export_reason(review, files)
    preview_id = hmac.digest(
        _PREVIEW_KEY, encoded([workspace, review, analysis, entries]), "sha256"
    ).hex()
    report = {
        "preview_id": preview_id,
        "export_allowed": reason is None,
        "reason": reason,
        "license_evidence": _LICENSE_EVIDENCE,
        "files": files,
        "review": review,
    }
    if analysis is not None:
        report["analysis"] = analysis
    return report, contents, workspace


def preview_reuse(repo: Path, review: dict, *, recovered=None) -> dict:
    """Inspect selected local evidence without changing the workspace."""
    return _preview(repo, review, recovered)[0]


def _archive(report, contents):
    manifest = {
        "schema_version": 1,
        "preview_id": report["preview_id"],
        "review": report["review"],
        "license_evidence": _LICENSE_EVIDENCE,
        "verification_state": "planned",
        "files": [],
    }
    if any(key in report["review"] for key in _LINK_FIELDS):
        manifest["analysis_link_evidence"] = "Supplied reference to an analysis result."
    if "analysis" in report:
        manifest["analysis"] = report["analysis"]
    prefixes = {"notice": "notices", "source": "source", "decompiled": "decompiled"}
    for item in report["files"]:
        prefix = prefixes[item["role"]]
        entry = {key: item[key] for key in ("path", "role", "bytes", "sha256")}
        manifest["files"].append({**entry, "bundle_path": f"{prefix}/{item['path']}"})
    manifest["payload_verification"] = {
        "status": "verified",
        "scope": "archive_member_bytes",
        "file_count": len(manifest["files"]),
        "file_inventory_sha256": digest(encoded(manifest["files"])),
    }
    provenance = encoded(manifest)
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w") as bundle:
        # ZIP's default current timestamp would make identical retries differ.
        members = [("provenance.json", provenance)]
        members.extend(
            (item["bundle_path"], contents[item["role"], item["path"]])
            for item in manifest["files"]
        )
        for name, data in members:
            entry = zipfile.ZipInfo(name)
            entry.external_attr = (stat.S_IFREG | 0o600) << 16
            bundle.writestr(
                entry, data, compress_type=zipfile.ZIP_DEFLATED, compresslevel=3
            )
    _verify_archive_bytes(output, provenance, manifest["files"])
    return output.getvalue()


def _verify_archive_bytes(output, provenance, files):
    """Verify assembled ZIP bytes before publishing the receipt."""
    try:
        with zipfile.ZipFile(output, "r") as archive:
            expected = ["provenance.json", *(entry["bundle_path"] for entry in files)]
            if archive.namelist() != expected:
                raise ReuseError(
                    "Archived member names differ from the reviewed manifest."
                )
            if archive.read("provenance.json") != provenance:
                raise ReuseError(
                    "Archived provenance differs from the reviewed manifest."
                )
            for member in files:
                data = archive.read(member["bundle_path"])
                if len(data) != member["bytes"] or digest(data) != member["sha256"]:
                    raise ReuseError("Archived bytes differ from a reviewed member.")
    except (KeyError, zipfile.BadZipFile) as exc:
        raise ReuseError(
            "The assembled component archive could not be verified."
        ) from exc


@contextmanager
def _recovery_directory(repo, workspace):
    with _directory(repo) as root:
        if _workspace_identity(repo, root) != workspace:
            raise ReuseError("The workspace changed during export. Review again.")
        with _folder(root, RECOVERY, create=True) as directory:
            info = os.fstat(directory)
            if info.st_uid != os.geteuid() or stat.S_IMODE(info.st_mode) & 0o077:
                raise ReuseError("The export directory must be private and user-owned.")
            yield directory
            try:
                with _directory(repo) as current_root:
                    if _workspace_identity(repo, current_root) == workspace:
                        with _folder(current_root, RECOVERY) as current:
                            if os.path.samestat(info, os.fstat(current)):
                                return
            except OSError:
                pass
            raise ReuseError(
                "The verified export directory moved. Its original path is unavailable."
            )


def _publish(directory, name, data):
    temporary = f".source-lens-{secrets.token_hex(16)}"
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW
    descriptor = os.open(temporary, flags, 0o600, dir_fd=directory)
    try:
        with os.fdopen(descriptor, "wb") as stream:
            os.fchmod(stream.fileno(), 0o600)
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        try:
            os.link(temporary, name, src_dir_fd=directory, dst_dir_fd=directory)
        except FileExistsError:
            pass
    finally:
        os.unlink(temporary, dir_fd=directory)
    try:
        existing, mode = _read_regular(directory, name, len(data), selected=False)
    except (OSError, ReuseError):
        raise ReuseError(
            "Bundle verification failed. Existing output was preserved."
        ) from None
    if existing != data or mode != 0o600:
        raise ReuseError("Bundle verification failed. Existing output was preserved.")
    os.fsync(directory)


def apply_reuse(repo: Path, review: dict, preview_id: str, *, recovered=None) -> dict:
    """Recheck the preview and publish its reviewed bytes in a private ZIP."""
    if not isinstance(preview_id, str) or not _SHA256.fullmatch(preview_id):
        raise ReuseError("Choose an exact reuse preview before exporting.")
    report, contents, workspace = _preview(repo, review, recovered)
    if not hmac.compare_digest(report["preview_id"], preview_id):
        raise ReuseError(
            "The review or selected files changed. Create a fresh preview."
        )
    if not report["export_allowed"]:
        raise ReuseError(report["reason"])
    data = _archive(report, contents)
    current, _, identity = _preview(repo, review, recovered)
    if current["preview_id"] != preview_id or identity != workspace:
        raise ReuseError(
            "The review or selected files changed. Create a fresh preview."
        )
    name = f"component-{preview_id}.zip"
    try:
        with _recovery_directory(repo, workspace) as directory:
            _publish(directory, name, data)
    except OSError:
        raise ReuseError("The private export path is unavailable or linked.") from None
    return {
        "bundle": "/".join((*RECOVERY, name)),
        "sha256": digest(data),
        "bytes": len(data),
        "preview_id": preview_id,
    }
