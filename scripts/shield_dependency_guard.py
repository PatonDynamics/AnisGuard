#!/usr/bin/env python3
"""Resolve static Python imports against scoped source and dependency declarations."""

from __future__ import annotations

import argparse
import ast
import json
import re
import stat
import sys
import time
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
# The desktop wrapper's distribution and top-level import have different names.
_IMPORT_DISTRIBUTIONS = {"webview": "pywebview"}
_PACKAGE_DECLARATION = re.compile(r"^([a-zA-Z0-9][a-zA-Z0-9._-]*)(?=\s|[\[=<>~!;@]|$)")

# Python 3.10+ standard library top-level modules
PYTHON_STDLIB = {
    "abc",
    "argparse",
    "array",
    "ast",
    "asyncio",
    "atexit",
    "base64",
    "bdb",
    "binascii",
    "bisect",
    "builtins",
    "bz2",
    "calendar",
    "cgi",
    "cgitb",
    "chunk",
    "cmath",
    "cmd",
    "code",
    "codecs",
    "codeop",
    "collections",
    "colorsys",
    "compileall",
    "concurrent",
    "configparser",
    "contextlib",
    "contextvars",
    "copy",
    "copyreg",
    "cProfile",
    "crypt",
    "csv",
    "ctypes",
    "curses",
    "dataclasses",
    "datetime",
    "dbm",
    "decimal",
    "difflib",
    "dis",
    "distutils",
    "doctest",
    "email",
    "encodings",
    "ensurepip",
    "enum",
    "errno",
    "faulthandler",
    "fcntl",
    "filecmp",
    "fileinput",
    "fnmatch",
    "fractions",
    "ftplib",
    "functools",
    "gc",
    "getopt",
    "getpass",
    "gettext",
    "glob",
    "graphlib",
    "gzip",
    "hashlib",
    "heapq",
    "hmac",
    "html",
    "http",
    "idlelib",
    "imaplib",
    "imghdr",
    "imp",
    "importlib",
    "inspect",
    "io",
    "ipaddress",
    "itertools",
    "json",
    "keyword",
    "lib2to3",
    "linecache",
    "locale",
    "logging",
    "lzma",
    "mailbox",
    "mailcap",
    "marshal",
    "math",
    "mimetypes",
    "mmap",
    "modulefinder",
    "msilib",
    "msvcrt",
    "multiprocessing",
    "netrc",
    "nis",
    "nntplib",
    "numbers",
    "operator",
    "optparse",
    "os",
    "ossaudiodev",
    "pathlib",
    "pdb",
    "pickle",
    "pickletools",
    "pipes",
    "pkgutil",
    "platform",
    "plistlib",
    "poplib",
    "posix",
    "posixpath",
    "pprint",
    "profile",
    "pstats",
    "pty",
    "pwd",
    "py_compile",
    "pyclbr",
    "pydoc",
    "queue",
    "quopri",
    "random",
    "re",
    "readline",
    "reprlib",
    "resource",
    "rlcompleter",
    "runpy",
    "sched",
    "secrets",
    "select",
    "selectors",
    "shelve",
    "shlex",
    "shutil",
    "signal",
    "site",
    "smtpd",
    "smtplib",
    "sndhdr",
    "socket",
    "socketserver",
    "spwd",
    "sqlite3",
    "ssl",
    "stat",
    "statistics",
    "string",
    "stringprep",
    "struct",
    "subprocess",
    "sunau",
    "symtable",
    "sys",
    "sysconfig",
    "syslog",
    "tabnanny",
    "tarfile",
    "telnetlib",
    "tempfile",
    "termios",
    "test",
    "textwrap",
    "threading",
    "time",
    "timeit",
    "tkinter",
    "token",
    "tokenize",
    "tomllib",
    "trace",
    "traceback",
    "tracemalloc",
    "tty",
    "turtle",
    "turtledemo",
    "types",
    "typing",
    "unicodedata",
    "unittest",
    "urllib",
    "uu",
    "uuid",
    "venv",
    "warnings",
    "wave",
    "weakref",
    "webbrowser",
    "winreg",
    "winsound",
    "wsgiref",
    "xdrlib",
    "xml",
    "xmlrpc",
    "zipapp",
    "zipfile",
    "zipimport",
    "zlib",
}


def _read_dependency_declaration(repo_root, filename, diagnostics):
    from anisguard.core.managed_change_validation import _read_repo_bytes

    try:
        return _read_repo_bytes(repo_root, filename, maximum_bytes=65536)
    except FileNotFoundError:
        return None
    except (OSError, ValueError, NotImplementedError) as exc:
        diagnostics.append({"path": filename, "reason": type(exc).__name__})
        return None


def _package_name(value: str) -> str | None:
    match = _PACKAGE_DECLARATION.match(value.strip())
    return re.sub(r"[-_.]+", "_", match[1].lower()) if match else None


def _requirements_dependencies(raw: bytes, diagnostics: list) -> set[str]:
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        diagnostics.append({"path": "requirements.txt", "reason": "invalid_utf8"})
        return set()
    return {name for line in text.splitlines() if (name := _package_name(line))}


def _pyproject_dependencies(
    raw: bytes, diagnostics: list
) -> tuple[set[str], dict[str, str]]:
    import tomllib

    try:
        data = tomllib.loads(raw.decode("utf-8"))
        dependencies = data.get("project", {}).get("dependencies", [])
        system = (
            data.get("tool", {})
            .get("anisguard", {})
            .get("dependency-guard", {})
            .get("system-python-imports", {})
        )
        if not isinstance(dependencies, list) or not all(
            isinstance(item, str) for item in dependencies
        ):
            raise ValueError("pyproject dependencies must be a string list")
        if not isinstance(system, dict) or not all(
            key.isidentifier()
            and isinstance(value, str)
            and re.fullmatch(r"[a-z0-9][a-z0-9+.-]*", value)
            for key, value in system.items()
        ):
            raise ValueError("system Python imports must map names to OS package names")
        return {
            name for value in dependencies if (name := _package_name(value))
        }, system
    except (ValueError, TypeError, AttributeError) as exc:
        diagnostics.append({"path": "pyproject.toml", "reason": type(exc).__name__})
        return set(), {}


def _declared_dependencies(repo_root, diagnostics) -> tuple[set[str], dict[str, str]]:
    requirements = _read_dependency_declaration(
        repo_root, "requirements.txt", diagnostics
    )
    pyproject = _read_dependency_declaration(repo_root, "pyproject.toml", diagnostics)
    packages = (
        _requirements_dependencies(requirements, diagnostics) if requirements else set()
    )
    system = {}
    if pyproject:
        other, system = _pyproject_dependencies(pyproject, diagnostics)
        packages.update(other)
    return packages, system


def _workspace_import(repo_root: Path, name: str, diagnostics: list) -> bool:
    """Inspect only the exact import's repository paths, including namespace packages."""
    parts = name.split(".")
    directory = repo_root
    try:
        for part in parts[:-1]:
            directory = directory / part
            if not stat.S_ISDIR(directory.lstat().st_mode):
                diagnostics.append(
                    {"path": str(directory), "reason": "not_a_regular_directory"}
                )
                return False
        for path, check in (
            (directory / f"{parts[-1]}.py", stat.S_ISREG),
            (directory / parts[-1], stat.S_ISDIR),
        ):
            try:
                info = path.lstat()
            except FileNotFoundError:
                continue
            if check(info.st_mode) and (check is stat.S_ISDIR or info.st_nlink == 1):
                return True
            diagnostics.append({"path": str(path), "reason": "not_a_regular_module"})
            return False
    except FileNotFoundError:
        return False
    except OSError as exc:
        diagnostics.append({"path": str(directory), "reason": type(exc).__name__})
    return False


def _syntax_imports(tree: ast.Module) -> tuple[set[str], bool]:
    imports: set[str] = set()
    dynamic_import = False
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imports.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            imports.add(node.module)
        elif (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "import_module"
        ):
            dynamic_import = True

    return imports, dynamic_import


def _resolve_imports(
    imports, root, declared, system, diagnostics
) -> tuple[list[dict], list[dict]]:
    verified = []
    indeterminate = []
    # Keep the top-level import in the report while checking exact local submodules.
    for imp in sorted(imports):
        top = imp.split(".")[0]
        distribution = _IMPORT_DISTRIBUTIONS.get(top, top)
        kind = None
        if top in PYTHON_STDLIB or top in getattr(sys, "stdlib_module_names", ()):
            kind = "stdlib"
        elif _workspace_import(root, imp, diagnostics):
            kind = "local_workspace"
        elif distribution in declared:
            kind = "declared_distribution"
        elif top in system:
            kind = "declared_system_package"
        if kind is None:
            indeterminate.append(
                {
                    "import": top,
                    "reason": f"Import '{imp}' is not resolved by the standard library, workspace files, or dependency manifests.",
                }
            )
            continue
        resolved = {"import": top, "kind": kind}
        if kind == "declared_distribution":
            resolved["package"] = distribution
        elif kind == "declared_system_package":
            resolved["package"] = system[top]
        if resolved not in verified:
            verified.append(resolved)

    return verified, indeterminate


def check_code_dependencies(
    code: str,
    file_path: str = "snippet.py",
    *,
    repo_scope: Path | str = REPO_ROOT,
    candidate_local_modules: list[str] | tuple[str, ...] = (),
) -> dict[str, Any]:
    t0 = time.perf_counter()
    try:
        tree = ast.parse(code, filename=file_path)
    except SyntaxError as exc:
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        return {
            "shield": "slopsquatting_dependency_guard",
            "file": file_path,
            "valid": None,
            "status": "unknown",
            "latency_ms": round(elapsed_ms, 3),
            "total_imports": 0,
            "verified_imports": [],
            "unverified_imports": [],
            "limitations": [
                f"Python parse failed at {exc.lineno}:{exc.offset}; imports were not treated as empty"
            ],
        }
    imports, dynamic_import = _syntax_imports(tree)
    diagnostics: list[dict[str, str]] = []
    declared, system = _declared_dependencies(repo_scope, diagnostics)
    if candidate_local_modules:
        diagnostics.append(
            {
                "path": "candidate_local_modules",
                "reason": "module names lack physical path/hash proof",
            }
        )
    verified, indeterminate = _resolve_imports(
        imports, Path(repo_scope), declared, system, diagnostics
    )
    latency_ms = (time.perf_counter() - t0) * 1000.0

    return {
        "shield": "slopsquatting_dependency_guard",
        "file": file_path,
        "valid": None if indeterminate or dynamic_import or diagnostics else True,
        "status": "unknown"
        if indeterminate or dynamic_import or diagnostics
        else "pass",
        "latency_ms": round(latency_ms, 3),
        "total_imports": len({name.split(".")[0] for name in imports}),
        "verified_imports": verified,
        "unverified_imports": indeterminate,
        "limitations": [
            *(
                ["dynamic import targets are not statically resolved"]
                if dynamic_import
                else []
            ),
            *(
                f"{item['path']} unavailable or untrusted: {item['reason']}"
                for item in diagnostics
            ),
            *(
                ["Dependency declarations do not prove installation or safety."]
                if any(item["kind"].startswith("declared_") for item in verified)
                else []
            ),
        ],
    }


def main():
    parser = argparse.ArgumentParser(
        description="Check Python code for hallucinated dependencies"
    )
    parser.add_argument("file", help="Python file to inspect")
    args = parser.parse_args()

    p = Path(args.file)
    if not p.exists():
        print(f"Error: {p} not found")
        sys.exit(1)

    res = check_code_dependencies(
        p.read_text(encoding="utf-8", errors="ignore"), str(p)
    )
    print(json.dumps(res, indent=2))
    sys.exit(0 if res["valid"] else 1)


if __name__ == "__main__":
    main()
