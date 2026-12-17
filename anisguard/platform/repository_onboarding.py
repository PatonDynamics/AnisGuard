"""Repository Context Onboarding: Standardized First-Run Context Seeding.

Provides a clean, intuitive setup workflow for initializing repository context:
1. inspect_repository: Non-invasive heuristic sweep (manifests, README, .env.example)
   to pre-populate 3 simple cards:
   - Card 1: What is this repository? (Identity, purpose, entrypoints)
   - Card 2: What does it connect to? (External APIs, databases, protected paths, sensitive env keys)
   - Card 3: What should the AI know before changing code? (Test command, build command, coding invariants)
2. preview_onboarding: Deterministic hash-bound diff calculation targeting
   .agents/memory/core_memory.md and .agents/memory/project_patterns.md.
3. apply_onboarding: Drift-checked, atomic write with cryptographic recovery receipt.
4. reverse_onboarding: Drift-checked reversal restoring exact pre-images.
"""

from __future__ import annotations

import difflib
import hashlib
import html
import json
import os
import re
from collections import deque
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping

from anisguard.platform import deployment_transaction as transaction

_MEMORY_TARGETS = (
    ".agents/memory/core_memory.md",
    ".agents/memory/project_patterns.md",
)
_BLOCK_START = "<!-- ANISGUARD:REPOSITORY-ONBOARDING:BEGIN -->"
_BLOCK_END = "<!-- ANISGUARD:REPOSITORY-ONBOARDING:END -->"
_RECEIPT_OVERHEAD = (
    64 * 1024
)  # Reserve space for failure details and the reversal record.
_ENTRYPOINTS = (
    "server.py",
    "main.py",
    "app.py",
    "cli.py",
    "manage.py",
    "__main__.py",
    "index.js",
    "server.js",
    "app.js",
    "main.js",
    "index.html",
    "ui/index.html",
    "public/index.html",
    "src/index.js",
    "src/index.ts",
    "src/index.tsx",
    "src/main.js",
    "src/main.ts",
    "src/main.tsx",
    "src/App.tsx",
    "src/main.rs",
    "main.go",
    "cmd/main.go",
    "Program.cs",
    "main.c",
    "main.cpp",
)


class ApplyIncompleteError(ValueError):
    """An apply stopped after its pending recovery receipt was saved."""

    def __init__(self, receipt_id: str, cause: Exception):
        self.receipt_id = receipt_id
        super().__init__(
            f"Apply incomplete. Use Undo setup to restore the previous files. {cause}"
        )


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _hash_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _validate_repo_path(repo_path: str | Path) -> Path:
    if not repo_path:
        raise ValueError("Repository path must not be empty.")
    path = Path(repo_path)
    if not path.is_absolute():
        raise ValueError("Repository path must be an absolute path.")
    if any(part.is_symlink() for part in (path, *path.parents)):
        raise ValueError("Repository path must not contain symlinks.")
    try:
        resolved = path.resolve(strict=True)
    except FileNotFoundError:
        raise ValueError(f"Repository directory does not exist: {path}") from None
    if not resolved.is_dir() or str(resolved) != str(repo_path):
        raise ValueError("Repository path must match its canonical directory.")
    return resolved


def _source_path(repo: Path, relative: Any) -> Path | None:
    if not isinstance(relative, str) or not relative or "\x00" in relative:
        return None
    path = Path(relative)
    if path.is_absolute() or path.drive or ".." in path.parts:
        return None
    path = repo / path
    if any(part.is_symlink() for part in (path, *path.parents) if part != repo):
        return None
    return path if path.is_file() else None


def _read_source(repo: Path, relative: str) -> str | None:
    path = _source_path(repo, relative)
    if path is None:
        return None
    try:
        with path.open("rb") as handle:
            content = handle.read(256 * 1024 + 1)
    except OSError:
        return None
    return (
        content.decode("utf-8-sig", errors="replace")
        if len(content) <= 256 * 1024
        else None
    )


def _markdown_paths(repo: Path) -> tuple[list[str], bool]:
    """List filenames in the root and docs, without following links or reading contents."""
    paths: list[str] = []
    limited = False
    queue = deque(((repo, 0), (repo / "docs", 1)))
    examined = 0
    while queue and examined < 2048:
        directory, depth = queue.popleft()
        if directory.is_symlink() or not directory.is_dir():
            continue
        try:
            with os.scandir(directory) as entries:
                for entry in entries:
                    if examined == 2048:
                        limited = True
                        break
                    examined += 1
                    if entry.name.startswith("."):
                        continue
                    if depth and entry.is_dir(follow_symlinks=False):
                        if depth < 4:
                            queue.append((Path(entry.path), depth + 1))
                        else:
                            limited = True
                        continue
                    if Path(entry.name).suffix.casefold() in {
                        ".md",
                        ".markdown",
                        ".mdx",
                    } and entry.is_file(follow_symlinks=False):
                        paths.append(Path(entry.path).relative_to(repo).as_posix())
        except OSError:
            limited = True
    paths.sort(key=lambda path: ("/" in path, path.casefold(), path))
    return paths[:24], limited or bool(queue) or len(paths) > 24


def inspect_repository(repo_path: str | Path) -> dict[str, Any]:
    """Inspects the repository structure and manifests to pre-fill the 3 cards."""
    repo = _validate_repo_path(repo_path)
    sources_consulted: list[str] = []

    entrypoints: list[str] = []
    external_services: list[str] = []
    databases: list[str] = []
    protected_paths: list[str] = [".git", ".env*", ".agents"]
    markdown_files, markdown_limited = _markdown_paths(repo)

    def add_entrypoint(relative: Any) -> None:
        path = _source_path(repo, relative)
        if path is not None:
            relative = path.relative_to(repo).as_posix()
            if relative not in entrypoints:
                entrypoints.append(relative)

    repo_name, purpose = _readme_identity(repo, markdown_files, sources_consulted)
    repo_name, purpose, test_command, build_command = _inspect_node_manifest(
        repo, repo_name, purpose, sources_consulted, add_entrypoint
    )
    repo_name, purpose, test_command = _inspect_python_manifest(
        repo, repo_name, purpose, test_command, sources_consulted, add_entrypoint
    )

    for candidate in _ENTRYPOINTS:
        add_entrypoint(candidate)

    test_command, build_command = _inspect_local_build_tools(
        repo, test_command, build_command, sources_consulted
    )
    sensitive_env_keys = _declared_environment_keys(repo, sources_consulted)

    # Check existing core memory if present
    is_new_setup = _source_path(repo, _MEMORY_TARGETS[0]) is None

    cards = {
        "identity": {
            "name": repo_name,
            "purpose": purpose,
            "entrypoints": entrypoints,
        },
        "connections": {
            "external_services": external_services,
            "databases": databases,
            "protected_paths": protected_paths,
            "sensitive_env_keys": sensitive_env_keys,
        },
        "invariants": {
            "test_command": test_command,
            "build_command": build_command,
            "rules": [],
        },
    }

    return {
        "success": True,
        "repo_scope": str(repo),
        "is_new_setup": is_new_setup,
        "cards": cards,
        "sources_consulted": sorted(sources_consulted),
        "markdown_files": markdown_files,
        "markdown_scan_limited": markdown_limited,
    }


def _readme_identity(repo, markdown_files, sources_consulted):
    repo_name, purpose = repo.name, ""
    readme_names = dict.fromkeys(
        (
            "README.md",
            "readme.md",
            "README.txt",
            "README",
            *(
                path
                for path in markdown_files
                if Path(path).stem.casefold() == "readme"
            ),
        )
    )
    for readme_name in readme_names:
        content = _read_source(repo, readme_name)
        if content is None:
            continue
        sources_consulted.append(readme_name)
        lines = [line.strip() for line in content.splitlines() if line.strip()]
        repo_name = next(
            (line[2:].strip() for line in lines[:10] if line.startswith("# ")),
            repo_name,
        )
        purpose = next(
            (
                line
                for line in lines[:10]
                if not line.startswith(("#", "[", "!", "<", "```"))
            ),
            "",
        )
        if purpose:
            purpose = re.sub(r"^\*\*([^*]+)\*\*$", r"\1", purpose).strip()
            purpose = re.sub(r"^__([^_]+)__$", r"\1", purpose).strip()
            break
    return repo_name, purpose


def _inspect_node_manifest(repo, repo_name, purpose, sources_consulted, add_entrypoint):
    test_command = build_command = ""
    # 2. Package manifests
    # package.json
    pkg_text = _read_source(repo, "package.json")
    if pkg_text is not None:
        sources_consulted.append("package.json")
        try:
            pkg_data = json.loads(pkg_text)
            if isinstance(pkg_data, dict):
                if repo_name == repo.name and isinstance(pkg_data.get("name"), str):
                    repo_name = pkg_data["name"]
                if not purpose and isinstance(pkg_data.get("description"), str):
                    purpose = pkg_data["description"]
                test_command, build_command = _node_manifest_routes(
                    pkg_data, add_entrypoint
                )
        except json.JSONDecodeError:
            pass
    return repo_name, purpose, test_command, build_command


def _node_manifest_routes(pkg_data, add_entrypoint):
    for key in ("main", "module"):
        add_entrypoint(pkg_data.get(key, ""))
    bin_paths = pkg_data.get("bin")
    if isinstance(bin_paths, dict):
        for path in bin_paths.values():
            add_entrypoint(path)
    elif isinstance(bin_paths, str):
        add_entrypoint(bin_paths)
    test_command = build_command = ""
    scripts = pkg_data.get("scripts", {})
    if isinstance(scripts, dict):
        if scripts.get("test"):
            test_command = "npm test"
        if scripts.get("build"):
            build_command = "npm run build"
    return test_command, build_command


def _inspect_python_manifest(
    repo, repo_name, purpose, test_command, sources_consulted, add_entrypoint
):
    # pyproject.toml / requirements.txt / setup.py
    pyproject_text = _read_source(repo, "pyproject.toml")
    if pyproject_text is not None:
        sources_consulted.append("pyproject.toml")
        try:
            import tomllib

            data = tomllib.loads(pyproject_text)
            project = data.get("project", {})
            if isinstance(project, dict):
                if repo_name == repo.name and isinstance(project.get("name"), str):
                    repo_name = project["name"]
                if not purpose and isinstance(project.get("description"), str):
                    purpose = project["description"]
                _python_script_entrypoints(project, add_entrypoint)
            tool = data.get("tool", {})
            if isinstance(tool, dict) and "pytest" in tool:
                test_command = test_command or "pytest"
        except (ImportError, ValueError):
            pass
    return repo_name, purpose, test_command


def _python_script_entrypoints(project, add_entrypoint):
    for key in ("scripts", "gui-scripts"):
        scripts = project.get(key)
        if not isinstance(scripts, dict):
            continue
        for value in scripts.values():
            module = value.partition(":")[0] if isinstance(value, str) else ""
            if re.fullmatch(r"\w+(?:\.\w+)*", module):
                module = module.replace(".", "/")
                for prefix in ("", "src/"):
                    add_entrypoint(f"{prefix}{module}.py")
                    add_entrypoint(f"{prefix}{module}/__init__.py")


def _inspect_local_build_tools(repo, test_command, build_command, sources_consulted):
    if not test_command and _source_path(repo, "pytest.ini") is not None:
        test_command = "pytest"
        sources_consulted.append("pytest.ini")

    # Cargo.toml
    if _source_path(repo, "Cargo.toml") is not None:
        sources_consulted.append("Cargo.toml")
        if not test_command:
            test_command = "cargo test"
        if not build_command:
            build_command = "cargo build"

    # Makefile
    makefile = _read_source(repo, "Makefile")
    if makefile is not None:
        sources_consulted.append("Makefile")
        if re.search(r"(?m)^test\s*:", makefile) and not test_command:
            test_command = "make test"
        if re.search(r"(?m)^build\s*:", makefile) and not build_command:
            build_command = "make build"
    return test_command, build_command


def _declared_environment_keys(repo, sources_consulted):
    sensitive_env_keys: list[str] = []
    # .env.example / .env.sample (Extract variable names ONLY)
    for env_sample_name in (".env.example", ".env.sample", ".env.template"):
        content = _read_source(repo, env_sample_name)
        if content is not None:
            sources_consulted.append(env_sample_name)
            for match in re.finditer(
                r"(?m)^\s*(?:export[ \t]+)?([A-Za-z_][A-Za-z0-9_]*)[ \t]*=", content
            ):
                var_name = match[1]
                if var_name not in sensitive_env_keys:
                    sensitive_env_keys.append(var_name)
    return sensitive_env_keys


def _plain_text(value: str) -> str:
    line = " ".join(value.splitlines()).strip()
    return re.sub(r"([\\`*_\[\]~])", r"\\\1", html.escape(line, quote=False))


def _inline_code(value: str) -> str:
    line = " ".join(value.splitlines()).strip()
    width = max((len(match) for match in re.findall(r"`+", line)), default=0) + 1
    fence = "`" * width
    return f"{fence} {line} {fence}" if width > 1 else f"{fence}{line}{fence}"


def _markdown_references(repo: Path, cards: Mapping[str, Any]) -> dict[str, str]:
    files = cards.get("identity", {}).get("markdown_files", [])
    if not isinstance(files, list) or len(files) > 24:
        raise ValueError("Select up to 24 Markdown files.")
    references = {}
    for relative in dict.fromkeys(files):
        path = _source_path(repo, relative)
        if (
            path is None
            or relative != path.relative_to(repo).as_posix()
            or any(part.startswith(".") for part in Path(relative).parts)
            or re.search(r"[\x00-\x1f]", relative)
            or path.suffix.casefold() not in {".md", ".markdown", ".mdx"}
        ):
            raise ValueError(
                "A selected Markdown file is unavailable inside this project."
            )
        state, _ = transaction.snapshot(path)
        if state["sha256"] is None:
            raise ValueError(f"Selected Markdown file disappeared: {relative}")
        references[relative] = state["sha256"]
    return references


def _render_core_memory(
    repo: Path,
    cards: Mapping[str, Any],
    markdown_references: Mapping[str, str],
) -> str:
    """Renders structured Markdown for .agents/memory/core_memory.md."""
    ident = cards.get("identity", {})
    conn = cards.get("connections", {})
    inv = cards.get("invariants", {})

    name = _plain_text(ident.get("name") or repo.name)
    purpose = _plain_text(ident.get("purpose", ""))
    entrypoints = _onboarding_list_items(ident.get("entrypoints", []))

    ext_services = _onboarding_list_items(conn.get("external_services", []))

    databases = _onboarding_list_items(conn.get("databases", []))

    protected_paths = _onboarding_list_items(conn.get("protected_paths", []))

    sensitive_keys = _onboarding_list_items(conn.get("sensitive_env_keys", []))

    test_cmd = inv.get("test_command", "")
    build_cmd = inv.get("build_command", "")
    rules = _onboarding_list_items(inv.get("rules", []))

    sections = [
        f"# R1 — {name} Core Memory",
        "",
        "## Identity",
        "",
        f"- Repository: {_inline_code(repo.name)}.",
        f"- Canonical root: {_inline_code(str(repo))}.",
        f"- Purpose: {purpose}" if purpose else "- No project purpose recorded.",
        "",
        "## Architecture & Entry Points",
        "",
    ]
    _append_onboarding_list(
        sections,
        entrypoints,
        "Entry point",
        _inline_code,
        "No primary entry points recorded.",
    )

    sections.extend(
        [
            "",
            "## Connected Systems & Protected Boundaries",
            "",
        ]
    )
    _append_onboarding_list(
        sections,
        ext_services,
        "External service",
        _plain_text,
        "No external services recorded.",
    )

    _append_onboarding_list(
        sections, databases, "Database/Storage", _plain_text, "No data stores recorded."
    )

    _append_onboarding_list(sections, protected_paths, "Protected path", _inline_code)

    _append_onboarding_list(
        sections, sensitive_keys, "Sensitive environment variable", _inline_code
    )

    sections.extend(
        [
            "",
            "## Invariants & Rules",
            "",
        ]
    )
    _append_onboarding_list(
        sections, rules, "Rule", _plain_text, "No project-specific rules recorded."
    )

    sections.extend(
        [
            "",
            "## Verification & Build",
            "",
            f"- Test command: {_inline_code(test_cmd)}"
            if test_cmd
            else "- No test command recorded.",
        ]
    )
    if build_cmd:
        sections.append(f"- Build command: {_inline_code(build_cmd)}")

    if markdown_references:
        sections.extend(["", "## Project Markdown References", ""])
        for relative, digest in markdown_references.items():
            sections.append(f"- Source: {_inline_code(relative)} (SHA-256 `{digest}`).")

    sections.append("")
    return "\n".join(sections)


def _onboarding_list_items(value):
    return [value] if isinstance(value, str) else value


def _append_onboarding_list(sections, values, label, formatter, empty=None):
    if values:
        sections.extend(f"- {label}: {formatter(value)}" for value in values)
    elif empty is not None:
        sections.append(f"- {empty}")


def _render_project_patterns(repo: Path, cards: Mapping[str, Any]) -> str:
    """Renders structured Markdown for .agents/memory/project_patterns.md."""
    ident = cards.get("identity", {})
    name = _plain_text(ident.get("name") or repo.name)
    inv = cards.get("invariants", {})
    test_cmd = inv.get("test_command", "")

    lines = [
        f"# Project Patterns & Anti-Patterns: {name}",
        "",
        "## Starting practices",
        "",
        "- Run focused unit tests before and after code changes.",
        "- Keep recovery receipts for changes that need to be reversible.",
    ]
    if test_cmd:
        lines.append(f"- Verify all code changes with: {_inline_code(test_cmd)}.")

    lines.extend(
        [
            "",
            "## Anti-Patterns",
            "",
            "- Never bypass permission checks, credentials, or sandbox boundaries.",
            "- Never delete user files, .agents directories, or Git histories without explicit confirmation.",
            "- Avoid unverified global search-and-replace across unfamiliar source files.",
            "",
        ]
    )
    return "\n".join(lines)


def _merge_onboarding_block(current: str, rendered: str) -> str:
    title, _, sections = rendered.partition("\n\n")
    sections = re.sub(r"(?m)^## ", "### ", sections)
    block = f"{_BLOCK_START}\n## Repository setup\n\n{sections}{_BLOCK_END}"
    if _BLOCK_START in current or _BLOCK_END in current:
        marker_pair = re.search(
            rf"(?m)^{re.escape(_BLOCK_START)}\r?$[\s\S]*?^{re.escape(_BLOCK_END)}\r?$",
            current,
        )
        if (
            current.count(_BLOCK_START) != 1
            or current.count(_BLOCK_END) != 1
            or marker_pair is None
        ):
            raise ValueError(
                "Onboarding markers are ambiguous. Review the memory file first."
            )
        before, _, remainder = current.partition(_BLOCK_START)
        _, _, after = remainder.partition(_BLOCK_END)
        return before + block + after
    if not current:
        return f"{title}\n\n{block}\n"
    separator = (
        "" if current.endswith("\n\n") else "\n" if current.endswith("\n") else "\n\n"
    )
    return f"{current}{separator}{block}\n"


def preview_onboarding(
    repo_path: str | Path, cards: Mapping[str, Any]
) -> dict[str, Any]:
    """Build a deterministic preview with the exact existing and proposed file hashes."""
    repo = _validate_repo_path(repo_path)
    if not isinstance(cards, Mapping) or not cards:
        raise ValueError("Cards payload must be a non-empty object.")
    field_types = {
        "identity": {
            "name": str,
            "purpose": str,
            "entrypoints": (str, list),
            "markdown_files": list,
        },
        "connections": dict.fromkeys(
            ("external_services", "databases", "protected_paths", "sensitive_env_keys"),
            (str, list),
        ),
        "invariants": {"test_command": str, "build_command": str, "rules": (str, list)},
    }
    for name, fields in field_types.items():
        card = cards.get(name, {})
        if not isinstance(card, Mapping):
            raise ValueError(f"The {name} card must be an object.")
        for field, value in card.items():
            if field not in fields or not isinstance(value, fields[field]):
                raise ValueError(f"Invalid setup field: {name}.{field}")
            values = value if isinstance(value, list) else [value]
            if any(not isinstance(item, str) for item in values):
                raise ValueError("Setup fields must contain text.")
            if any(_BLOCK_START in item or _BLOCK_END in item for item in values):
                raise ValueError(
                    "Setup notes cannot contain reserved onboarding markers."
                )

    references = _markdown_references(repo, cards)
    rendered_files = (
        _render_core_memory(repo, cards, references),
        _render_project_patterns(repo, cards),
    )
    targets: list[dict[str, Any]] = []
    for relative, rendered in zip(_MEMORY_TARGETS, rendered_files):
        path = repo / relative
        before, current_bytes = transaction.snapshot(path)
        current = current_bytes.decode("utf-8") if current_bytes is not None else ""
        content = _merge_onboarding_block(current, rendered)
        output = content.encode("utf-8")
        if len(output) > transaction.MAX_FILE_BYTES:
            raise ValueError(f"Updated memory exceeds the file size limit: {relative}")
        post_hash = _hash_bytes(output)
        diff = "".join(
            difflib.unified_diff(
                current.splitlines(keepends=True),
                content.splitlines(keepends=True),
                fromfile=f"a/{relative}" if current_bytes is not None else "/dev/null",
                tofile=f"b/{relative}",
            )
        )
        targets.append(
            {
                "path": str(path),
                "relative_path": relative,
                "exists": current_bytes is not None,
                "pre_hash": before["sha256"],
                "pre_mode": before["mode"],
                "post_hash": post_hash,
                "diff": diff,
                "content": content,
                "unchanged": before["sha256"] == post_hash,
            }
        )

    seed = {
        "repo": str(repo),
        "cards": cards,
        "targets": [
            {
                key: target[key]
                for key in ("relative_path", "pre_hash", "pre_mode", "post_hash")
            }
            for target in targets
        ],
    }
    return {
        "success": True,
        "preview_id": f"prev-onb-{_hash_bytes(transaction.encoded(seed))[:16]}",
        "repo_scope": str(repo),
        "cards": cards,
        "markdown_references": references,
        "targets": targets,
        "total_targets": len(targets),
        "status": "ready",
    }


def _check_state(path: Path, expected: dict[str, Any], message: str) -> bytes | None:
    state, content = transaction.snapshot(path)
    if state["sha256"] != expected["sha256"] or (
        "mode" in expected and state["mode"] != expected["mode"]
    ):
        raise ValueError(f"{message}: {path}")
    return content


def apply_onboarding(
    repo_path: str | Path,
    preview: Mapping[str, Any],
    preview_ack: str | None,
) -> dict[str, Any]:
    """Rebuild the approved preview and write only its two repository memory targets."""
    repo = _validate_repo_path(repo_path)
    if not isinstance(preview, Mapping) or not preview.get("preview_id"):
        raise ValueError("Missing preview_id in preview payload.")
    preview_id = preview["preview_id"]
    if preview_ack != preview_id:
        raise ValueError("Explicit confirmation required matching preview_id.")
    if preview.get("repo_scope") != str(repo):
        raise ValueError("Preview belongs to a different project folder.")

    reviewed = preview_onboarding(repo, preview.get("cards"))
    if reviewed["preview_id"] != preview_id:
        raise ValueError("Target drifted or the setup changed. Review a new preview.")
    if preview.get("targets") != reviewed["targets"]:
        raise ValueError("Preview file details changed. Review a new preview.")

    entries = _onboarding_write_entries(reviewed)
    if not entries:
        return {
            "success": True,
            "status": "unchanged",
            "targets_written": [],
            "message": "The reviewed context is already saved.",
        }

    receipt_id = f"onb-{_hash_bytes(os.urandom(16))[:16]}"
    recovery = transaction.safe(
        repo / ".codex" / "recovery" / f"onboarding-{receipt_id}"
    )
    written: list[str] = []
    with transaction.checkpoint_locks(entries):
        if (
            _markdown_references(repo, reviewed["cards"])
            != reviewed["markdown_references"]
        ):
            raise ValueError("A selected Markdown file changed. Review a new preview.")
        receipt_file, receipt = _prepare_onboarding_receipt(
            repo, recovery, receipt_id, preview_id, entries
        )
        _write_reviewed_onboarding(
            repo, reviewed, entries, receipt_file, receipt, receipt_id, written
        )

    return {
        "success": True,
        "receipt_id": receipt_id,
        "status": "applied",
        "targets_written": written,
        "message": f"Saved the reviewed context in {len(written)} memory files.",
    }


def _onboarding_write_entries(reviewed):
    entries = []
    for target in reviewed["targets"]:
        if target["unchanged"]:
            continue
        before = {"sha256": target["pre_hash"], "mode": target["pre_mode"]}
        if before["mode"] is not None and not before["mode"] & 0o222:
            raise ValueError(
                f"Read-only target requires manual review: {target['relative_path']}"
            )
        after = {"sha256": target["post_hash"], "mode": before["mode"] or 0o600}
        entries.append(
            {"path": target["path"], "before": before, "after": after, "target": target}
        )
    return entries


def _prepare_onboarding_receipt(repo, recovery, receipt_id, preview_id, entries):
    saved_preimages = []
    for entry in entries:
        path = Path(entry["path"])
        before, after = entry["before"], entry["after"]
        content = _check_state(path, before, "Target drifted")
        saved_preimages.append(
            {
                "relative_path": entry["target"]["relative_path"],
                "pre_hash": before["sha256"],
                "pre_mode": before["mode"],
                "post_hash": after["sha256"],
                "post_mode": after["mode"],
                "existed_before": content is not None,
                "pre_content": content.decode("utf-8") if content is not None else None,
            }
        )
    receipt_file = recovery / "RECEIPT.json"
    receipt = {
        "schema_version": 2,
        "receipt_id": receipt_id,
        "preview_id": preview_id,
        "applied_at": _utc_now(),
        "status": "pending",
        "repo_scope": str(repo),
        "targets": saved_preimages,
        "receipt_path": str(receipt_file),
    }
    payload = transaction.encoded(receipt)
    if len(payload) + _RECEIPT_OVERHEAD > transaction.MAX_FILE_BYTES:
        raise ValueError(
            "Existing memory is too large for a recoverable setup receipt."
        )
    recovery.mkdir(mode=0o700, parents=True, exist_ok=False)
    transaction.atomic(receipt_file, payload)
    return receipt_file, receipt


def _write_reviewed_onboarding(
    repo, reviewed, entries, receipt_file, receipt, receipt_id, written
):
    try:
        for entry in entries:
            path = Path(entry["path"])
            before, after, target = entry["before"], entry["after"], entry["target"]
            transaction.atomic(
                path,
                target["content"].encode("utf-8"),
                after["mode"],
                pre_replace=lambda path=path, before=before: _check_state(
                    path, before, "Target drifted"
                ),
            )
            _check_state(path, after, "Post-write verification failed")
            written.append(target["relative_path"])
        if (
            _markdown_references(repo, reviewed["cards"])
            != reviewed["markdown_references"]
        ):
            raise ValueError("A selected Markdown file changed during apply.")
        receipt.update(status="applied", written_targets=written)
        transaction.atomic(receipt_file, transaction.encoded(receipt))
    except (ValueError, OSError) as exc:
        receipt.update(
            status="failed", written_targets=written, failure_reason=str(exc)[:2048]
        )
        try:
            transaction.atomic(receipt_file, transaction.encoded(receipt))
        except (ValueError, OSError):
            # The original pending receipt contains every preimage needed for undo.
            pass
        raise ApplyIncompleteError(receipt_id, exc) from exc


def reverse_onboarding(repo_path: str | Path, receipt_id: str) -> dict[str, Any]:
    """Restore exact preimages from a scoped receipt after checking live file hashes."""
    repo = _validate_repo_path(repo_path)
    if not isinstance(receipt_id, str) or not re.fullmatch(
        r"onb-[a-f0-9]{16}", receipt_id
    ):
        raise ValueError("Invalid receipt_id format.")

    receipt_dir = repo / ".codex" / "recovery" / f"onboarding-{receipt_id}"
    receipt_file = receipt_dir / "RECEIPT.json"
    _, receipt_bytes = transaction.snapshot(receipt_file)
    if receipt_bytes is None:
        raise ValueError(f"Recovery receipt not found: {receipt_id}")
    receipt = json.loads(receipt_bytes)
    if (
        not isinstance(receipt, dict)
        or receipt.get("schema_version") not in (1, 2)
        or receipt.get("receipt_id") != receipt_id
        or receipt.get("repo_scope") != str(repo)
    ):
        raise ValueError("Recovery receipt does not match this project.")
    if receipt.get("status") not in {
        "applied",
        "pending",
        "failed",
        "reversing",
        "reverse_failed",
    }:
        raise ValueError(
            f"Cannot reverse receipt with status '{receipt.get('status')}'."
        )

    entries = _onboarding_reversal_entries(repo, receipt)

    with transaction.checkpoint_locks(entries):
        _, current_receipt = transaction.snapshot(receipt_file)
        if current_receipt != receipt_bytes:
            raise ValueError("Recovery receipt changed. Review it again.")
        restore = _plan_onboarding_reversal(entries, receipt["status"])

        # Retain the displaced applied bytes before any restoration begins.
        if restore:
            displaced = transaction.safe(receipt_dir / f"reverse-{os.urandom(8).hex()}")
            displaced.mkdir(mode=0o700)
            for entry, current, _ in restore:
                transaction.atomic(displaced / Path(entry["path"]).name, current)
        receipt["status"] = "reversing"
        transaction.atomic(receipt_file, transaction.encoded(receipt))
        try:
            _restore_onboarding_entries(restore)
            receipt.update(status="reversed", reversed_at=_utc_now())
            transaction.atomic(receipt_file, transaction.encoded(receipt))
        except (ValueError, OSError) as exc:
            receipt.update(status="reverse_failed", failure_reason=str(exc)[:2048])
            transaction.atomic(receipt_file, transaction.encoded(receipt))
            raise

    return {
        "success": True,
        "reversed": True,
        "receipt_id": receipt_id,
        "message": f"Successfully reversed onboarding setup for receipt {receipt_id}.",
    }


def _onboarding_reversal_entries(repo, receipt):
    entries = []
    seen: set[str] = set()
    targets = receipt.get("targets")
    if not isinstance(targets, list) or not targets:
        raise ValueError("Invalid receipt targets.")
    for target in targets:
        relative = target.get("relative_path") if isinstance(target, dict) else None
        if relative not in _MEMORY_TARGETS or relative in seen:
            raise ValueError("Unexpected recovery target.")
        seen.add(relative)
        pre_text = target.get("pre_content")
        if pre_text is not None and not isinstance(pre_text, str):
            raise ValueError("Invalid recovery preimage.")
        pre_content = pre_text.encode("utf-8") if pre_text is not None else None
        if transaction.digest(pre_content) != target.get("pre_hash"):
            raise ValueError("Recovery preimage hash does not match.")
        before = {"sha256": target.get("pre_hash")}
        after = {"sha256": target.get("post_hash")}
        if not isinstance(after["sha256"], str) or not re.fullmatch(
            r"[a-f0-9]{64}", after["sha256"]
        ):
            raise ValueError("Invalid recovery post-hash.")
        _validate_onboarding_reversal_modes(
            receipt["schema_version"], before, after, target
        )
        entries.append(
            {
                "path": str(repo / relative),
                "before": before,
                "after": after,
                "pre_content": pre_content,
            }
        )
    return entries


def _validate_onboarding_reversal_modes(version, before, after, target):
    if version == 2:
        before["mode"], after["mode"] = (
            target.get("pre_mode"),
            target.get("post_mode"),
        )
        for state in (before, after):
            if state["sha256"] is None and state["mode"] is None:
                continue
            if type(state["mode"]) is not int or not 0 <= state["mode"] <= 0o7777:
                raise ValueError("Invalid recovery permissions.")


def _plan_onboarding_reversal(entries, receipt_status):
    restore = []
    for entry in entries:
        path = Path(entry["path"])
        before, after = entry["before"], entry["after"]
        state, current = transaction.snapshot(path)
        if receipt_status != "applied" and all(
            state[key] == value for key, value in before.items()
        ):
            continue
        if any(state[key] != value for key, value in after.items()):
            raise ValueError(f"{path} has drifted since onboarding apply.")
        restore.append((entry, current, state["mode"]))
    return restore


def _restore_onboarding_entries(restore):
    for entry, _, mode in restore:
        path = Path(entry["path"])
        before, after = entry["before"], entry["after"]
        if entry["pre_content"] is None:
            _check_state(path, after, "Target drifted during reversal")
            transaction.safe(path).unlink()
        else:
            transaction.atomic(
                path,
                entry["pre_content"],
                before.get("mode", mode),
                pre_replace=lambda path=path, after=after: _check_state(
                    path, after, "Target drifted during reversal"
                ),
            )
        _check_state(path, before, "Reverse verification failed")
