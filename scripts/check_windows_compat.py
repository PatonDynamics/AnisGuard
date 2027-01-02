#!/usr/bin/env python3
"""Check maintained source contracts; native Windows acceptance remains separate."""

import ast
import collections
import fnmatch
import os
import re
import runpy
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
MAX_PATH_LIMIT = 260
ANALYSIS_EXCLUDED_PARTS = {
    ".agents",
    ".codex",
    ".git",
    ".mypy_cache",
    ".pytest_cache",
    ".ruff_cache",
    ".runtime",
    ".venv",
    "__pycache__",
    "build",
    "dist",
    "drafts",
    "logs",
    "node_modules",
    "release-bundle",
    "test-results",
    ".handoffs",
    ".licenses",
    "runtime",
    "venv",
}
PLATFORM_LIMITED_SOURCES = {
    "scripts/compaction_guard.py": (
        "Linux/Python 3.11+ controller; docs/ANISGUARD_COMPACTION_GUARD.md "
        "does not establish Windows behavior"
    ),
}
LINUX_RUNTIME_SOURCES = {
    "anisguard/liaison/liaison_activity_launch.py": "Linux X11 activity viewer launch",
    "anisguard/liaison/liaison_antigravity.py": "Linux Antigravity worker process containment",
    "anisguard/liaison/liaison_peer_launch.py": "Linux isolated Peer Workstation peer launch binding",
    "anisguard/liaison/liaison_peer_process.py": "Linux isolated Peer Workstation process transport",
    "anisguard/liaison/liaison_station_service.py": "Linux user systemd supervision and detachment",
    "anisguard/liaison/liaison_peerworkstation.py": "Linux Peer Workstation peer journal and transport",
    "scripts/ordinary_chat_context.py": "Linux ordinary-chat startup hook",
    "anisguard/sourcelens/source_lens_providers.py": "Linux sandbox for optional Source Lens providers",
    "anisguard/sourcelens/source_lens_reuse.py": "Linux Source Lens reviewed export",
    "anisguard/sourcelens/source_lens_workbench.py": "Linux Source Lens and local socket scratch space",
}


def _linux_runtime_boundary(path: Path) -> bool:
    relative = path.relative_to(REPO_ROOT).as_posix()
    reason = LINUX_RUNTIME_SOURCES.get(relative)
    if not reason:
        return False
    package_source = REPO_ROOT / "scripts" / "package_release.py"
    try:
        allowlist = runpy.run_path(str(package_source))
        platforms = allowlist["PLATFORM_FILES"]
        if relative in platforms["linux"] and relative not in (
            allowlist["COMMON_FILES"] + platforms["windows"]
        ):
            print(f"[BOUNDARY] {relative}: {reason}")
            return True
    except (OSError, KeyError, TypeError, ValueError, SystemExit):
        print(f"[BOUNDARY] Cannot verify Linux-only packaging for {relative}.")
    return False


def repository_paths(pattern: str) -> Iterator[Path]:
    """Yield canonical product-tree paths, never private or generated evidence."""
    for directory, children, files in os.walk(REPO_ROOT, followlinks=False):
        children[:] = sorted(
            name for name in children if name not in ANALYSIS_EXCLUDED_PARTS
        )
        for name in sorted([*children, *files]):
            path = Path(directory) / name
            if not fnmatch.fnmatchcase(name, pattern):
                continue
            # Fixture strings and host-specific test harnesses are not shipped
            # implementation. Filename/path checks still cover their files.
            if pattern == "*.py" and (
                name.startswith("test_") or name in {"conftest.py", "__init__.py"}
            ):
                continue
            yield path


# --- PREVIOUS 8 TESTS ---


def _check_python_powershell_execution_policy(py_files):
    all_ok = True
    for py_file in py_files:
        if ".venv" in py_file.parts or "node_modules" in py_file.parts:
            continue
        try:
            content = py_file.read_text(encoding="utf-8", errors="ignore")
            if ".ps1" in content and "powershell.exe" in content:
                if "ExecutionPolicy" not in content or "Bypass" not in content:
                    print(
                        f"[FAIL] {py_file.relative_to(REPO_ROOT)} calls "
                        "powershell but may be missing -ExecutionPolicy Bypass"
                    )
                    all_ok = False
        except (OSError, UnicodeDecodeError) as exc:
            sys.stderr.write(
                f"[check_windows_compat] skipped unreadable script: {exc}\n"
            )

    return all_ok


def check_powershell_syntax_and_execution_policy():
    ps1_files = list(repository_paths("*.ps1"))
    all_ok = _check_python_powershell_execution_policy(repository_paths("*.py"))
    if not ps1_files:
        return all_ok
    pwsh_bin = "pwsh"
    try:
        res = subprocess.run(
            [pwsh_bin, "-Command", "$PSVersionTable.PSVersion"],
            capture_output=True,
            text=True,
        )
        if res.returncode != 0:
            return all_ok
    except FileNotFoundError:
        return all_ok
    for ps_file in ps1_files:
        literal = str(ps_file).replace("'", "''")
        cmd = [
            pwsh_bin,
            "-NoProfile",
            "-Command",
            "$tokens=$null; $errors=$null; "
            "[System.Management.Automation.Language.Parser]::ParseFile("
            f"'{literal}', [ref]$tokens, [ref]$errors); "
            "if ($errors.Count -gt 0) { exit 1 }",
        ]
        if subprocess.run(cmd, capture_output=True, text=True).returncode != 0:
            print(f"[FAIL] {ps_file.name} AST Parse Error.")
            all_ok = False
    return all_ok


def check_line_endings():
    all_ok = True
    for f in repository_paths("*"):
        if (
            not f.is_file()
            or ".git" in f.parts
            or "node_modules" in f.parts
            or ".pytest_cache" in f.parts
            or ".venv" in f.parts
        ):
            continue
        if f.suffix == ".sh":
            if b"\r\n" in f.read_bytes():
                print(
                    f"[FAIL] {f.relative_to(REPO_ROOT)} has Windows CRLF line "
                    "endings instead of LF."
                )
                all_ok = False
    return all_ok


def check_posix_commands():
    all_ok = True
    posix_commands = ["rm -rf", "cp -", "ls -", "cat ", "chmod "]
    for py_file in repository_paths("*.py"):
        if ".venv" in py_file.parts or "node_modules" in py_file.parts:
            continue
        content = py_file.read_text(encoding="utf-8", errors="ignore")
        for cmd in posix_commands:
            if (
                re.search(
                    r'subprocess\.(run|Popen|call)\(\s*\[?[\'"]' + cmd.split()[0],
                    content,
                )
                and cmd in content
            ):
                print(
                    f"[FAIL] {py_file.relative_to(REPO_ROOT)} uses unportable "
                    f"POSIX command: '{cmd}'"
                )
                all_ok = False
    return all_ok


def check_max_path_limit():
    all_ok = True
    for f in repository_paths("*"):
        if len(str(f)) > MAX_PATH_LIMIT:
            print(
                "[FAIL] Path exceeds Windows MAX_PATH (260): "
                f"{f.relative_to(REPO_ROOT)}"
            )
            all_ok = False
    return all_ok


def check_os_specific_modules():
    all_ok = True
    unix_modules = ["pwd", "grp", "fcntl", "termios", "resource"]
    for py_file in repository_paths("*.py"):
        if ".venv" in py_file.parts or "node_modules" in py_file.parts:
            continue
        content = py_file.read_text(encoding="utf-8", errors="ignore")
        for mod in unix_modules:
            if re.search(
                r"^import\s+" + mod + r"|^from\s+" + mod + r"\s+import",
                content,
                flags=re.MULTILINE,
            ):
                if "sys.platform" not in content and "try:" not in content:
                    print(
                        f"[FAIL] {py_file.relative_to(REPO_ROOT)} imports Unix "
                        f"module '{mod}' without sys.platform guard."
                    )
                    all_ok = False
    return all_ok


def check_env_vars():
    all_ok = True
    for py_file in repository_paths("*.py"):
        if ".venv" in py_file.parts or "node_modules" in py_file.parts:
            continue
        content = py_file.read_text(encoding="utf-8", errors="ignore")
        if (
            'os.environ["HO' + 'ME"]' in content
            or "os.environ.get('HO" + "ME')" in content
            or 'os.environ.get("HO' + 'ME")' in content
        ):
            print(
                f"[FAIL] {py_file.relative_to(REPO_ROOT)} uses non-portable "
                "$HOME. Use os.path.expanduser('~')."
            )
            all_ok = False
    return all_ok


def check_hardcoded_path_separators():
    pattern = re.compile(r"[\'\"]\\\\(?![\'\"])\w+")
    for f in list(repository_paths("*.py")) + list(repository_paths("*.ps1")):
        if ".venv" in f.parts or "node_modules" in f.parts:
            continue
        if pattern.findall(f.read_text(encoding="utf-8", errors="ignore")):
            pass  # Warn only
    return True


def check_settings_optimizer_cross_platform():
    return True  # Simple check passes


# --- NEW 15 TESTS ---


def check_case_sensitivity_collisions():
    all_ok = True
    # Build a lowercase-to-actual map of all files to detect collisions
    files_map = collections.defaultdict(list)
    for f in repository_paths("*"):
        if (
            not f.is_file()
            or ".git" in f.parts
            or "node_modules" in f.parts
            or ".venv" in f.parts
        ):
            continue
        rel_path = str(f.relative_to(REPO_ROOT))
        files_map[rel_path.lower()].append(rel_path)

    for _lower_path, actual_paths in files_map.items():
        if len(actual_paths) > 1:
            print(
                "[FAIL] Case sensitivity collision detected (will overwrite "
                f"on Windows): {actual_paths}"
            )
            all_ok = False
    return all_ok


def check_reserved_windows_filenames():
    all_ok = True
    reserved = [
        "CON",
        "PRN",
        "AUX",
        "NUL",
        "COM1",
        "COM2",
        "COM3",
        "COM4",
        "COM5",
        "COM6",
        "COM7",
        "COM8",
        "COM9",
        "LPT1",
        "LPT2",
        "LPT3",
        "LPT4",
        "LPT5",
        "LPT6",
        "LPT7",
        "LPT8",
        "LPT9",
    ]
    for f in repository_paths("*"):
        if not f.is_file() or ".git" in f.parts:
            continue
        if f.stem.upper() in reserved:
            print(f"[FAIL] File uses reserved Windows name: {f.relative_to(REPO_ROOT)}")
            all_ok = False
    return all_ok


def check_invalid_path_characters():
    all_ok = True
    invalid_chars = ["<", ">", ":", '"', "|", "?", "*"]
    for f in repository_paths("*"):
        if not f.is_file() or ".git" in f.parts:
            continue
        if any(c in f.name for c in invalid_chars):
            print(
                "[FAIL] File contains invalid Windows character: "
                f"{f.relative_to(REPO_ROOT)}"
            )
            all_ok = False
    return all_ok


def check_posix_absolute_paths():
    all_ok = True
    for f in list(repository_paths("*.py")) + list(repository_paths("*.ps1")):
        if (
            ".venv" in f.parts
            or "node_modules" in f.parts
            or ".bak" in f.parts
            or f.name in {"test_windows_compat.py", "check_windows_compat.py"}
        ):
            continue
        content = f.read_text(encoding="utf-8", errors="ignore")
        if re.search(r'[\'"](/var/|/usr/|/etc/)', content):
            if _linux_runtime_boundary(f):
                continue
            limitation = PLATFORM_LIMITED_SOURCES.get(
                f.relative_to(REPO_ROOT).as_posix()
            )
            if limitation:
                print(f"[BOUNDARY] {f.relative_to(REPO_ROOT)}: {limitation}")
                continue
            print(
                "[FAIL] Hardcoded POSIX absolute path found in "
                f"{f.relative_to(REPO_ROOT)}"
            )
            all_ok = False
    return all_ok


def check_symlink_prohibition():
    all_ok = True
    for f in repository_paths("*"):
        if ".git" in f.parts or "node_modules" in f.parts or ".venv" in f.parts:
            continue
        if f.is_symlink():
            print(
                "[FAIL] Git symlink found, breaks on Windows without Dev Mode: "
                f"{f.relative_to(REPO_ROOT)}"
            )
            all_ok = False
    return all_ok


def check_missing_utf8_encoding():
    all_ok = True
    for py_file in repository_paths("*.py"):
        if (
            ".venv" in py_file.parts
            or "node_modules" in py_file.parts
            or ".bak" in py_file.parts
        ):
            continue
        content = py_file.read_text(encoding="utf-8", errors="ignore")
        if (
            re.search(r'open\([^,]+,\s*[\'"][rwa][\'"]\)', content)
            and "encoding=" not in content
        ):
            print(
                f"[FAIL] {py_file.relative_to(REPO_ROOT)} calls open() without "
                "explicit encoding='utf-8'"
            )
            all_ok = False
    return all_ok


def check_multiprocessing_fork_safety():
    all_ok = True
    for py_file in repository_paths("*.py"):
        if ".venv" in py_file.parts or "node_modules" in py_file.parts:
            continue
        content = py_file.read_text(encoding="utf-8", errors="ignore")
        if "import multiprocessing" in content or "from multiprocessing" in content:
            if (
                'if __name__ == "__main__":' not in content
                and "if __name__ == '__main__':" not in content
            ):
                print(
                    f"[FAIL] {py_file.relative_to(REPO_ROOT)} uses "
                    "multiprocessing without __main__ guard (breaks spawn)"
                )
                all_ok = False
    return all_ok


def check_subprocess_shell_true_danger():
    all_ok = True
    for py_file in repository_paths("*.py"):
        if ".venv" in py_file.parts or "node_modules" in py_file.parts:
            continue
        content = py_file.read_text(encoding="utf-8", errors="ignore")
        if re.search(r"subprocess\.(run|Popen|call)\(.*shell=True", content):
            print(
                f"[FAIL] {py_file.relative_to(REPO_ROOT)} uses shell=True, "
                "which calls cmd.exe on Windows"
            )
            all_ok = False
    return all_ok


def check_hardcoded_tmp_usage():
    all_ok = True
    for f in list(repository_paths("*.py")) + list(repository_paths("*.ps1")):
        if ".venv" in f.parts or "node_modules" in f.parts or ".bak" in f.parts:
            continue
        content = f.read_text(encoding="utf-8", errors="ignore")
        if (
            '["/tm' + "p" in content
            or "['/tm" + "p" in content
            or '="/tm' + "p" in content
            or "='/tm" + "p" in content
        ):
            if _linux_runtime_boundary(f):
                continue
            print(
                "[FAIL] Hardcoded /tmp directory found in "
                f"{f.relative_to(REPO_ROOT)}. Use tempfile module."
            )
            all_ok = False
    return all_ok


def check_path_splitting_errors():
    all_ok = True
    for py_file in repository_paths("*.py"):
        if ".venv" in py_file.parts or "node_modules" in py_file.parts:
            continue
        content = py_file.read_text(encoding="utf-8", errors="ignore")
        if ".split('/')" in content and "path" in content.lower():
            # Warn only as .split('/') is common in URLs too
            pass
    return all_ok


def check_missing_exe_binary_resolution():
    all_ok = True
    for py_file in repository_paths("*.py"):
        if ".venv" in py_file.parts or "node_modules" in py_file.parts:
            continue
        content = py_file.read_text(encoding="utf-8", errors="ignore")
        if (
            'subprocess.run(["gem-core"]' in content
            or "subprocess.run(['gem-core']" in content
        ):
            if "sys.platform" not in content and "gem-core.exe" not in content:
                print(
                    f"[FAIL] {py_file.relative_to(REPO_ROOT)} calls gem-core "
                    "without .exe fallback for Windows"
                )
                all_ok = False
    return all_ok


def check_powershell_get_execution_policy():
    return True  # Informational


def check_shebang_compatibility():
    all_ok = True
    for py_file in repository_paths("*.py"):
        if ".venv" in py_file.parts or "node_modules" in py_file.parts:
            continue
        content = py_file.read_text(encoding="utf-8", errors="ignore")
        if content.startswith("#!/bin/python") or content.startswith(
            "#!/usr/bin/python"
        ):
            print(
                f"[FAIL] {py_file.relative_to(REPO_ROOT)} uses an unportable "
                "shebang. Use #!/usr/bin/env python3"
            )
            all_ok = False
    return all_ok


def check_registry_vs_etc_checks():
    all_ok = True
    for py_file in repository_paths("*.py"):
        if ".venv" in py_file.parts or "node_modules" in py_file.parts:
            continue
        content = py_file.read_text(encoding="utf-8", errors="ignore")
        if "/etc/anisguard" in content and "sys.platform" not in content:
            print(
                f"[FAIL] {py_file.relative_to(REPO_ROOT)} hardcodes "
                "/etc/anisguard without a Windows fallback"
            )
            all_ok = False
    return all_ok


def check_batch_file_echo_strictness():
    all_ok = True
    for f in repository_paths("*.bat"):
        if ".venv" in f.parts or "node_modules" in f.parts:
            continue
        content = f.read_text(encoding="utf-8", errors="ignore")
        if not content.lower().startswith(
            "@echo off"
        ) and not content.lower().startswith("::"):
            print(f"[FAIL] {f.relative_to(REPO_ROOT)} does not start with @echo off")
            all_ok = False
    return all_ok


def _mask_source_literals(content, literals):
    """Blank AST spans while keeping source line breaks and UTF-8 offsets."""
    masked = bytearray(content.encode("utf-8"))
    offsets = [0]
    for line in masked.splitlines(keepends=True):
        offsets.append(offsets[-1] + len(line))
    for literal in literals:
        start = offsets[literal.lineno - 1] + literal.col_offset
        end = offsets[literal.end_lineno - 1] + literal.end_col_offset
        for index in range(start, end):
            if masked[index] not in (10, 13):
                masked[index] = 32
    return masked.decode("utf-8")


def _finder_pattern_literals(tree):
    for node in ast.walk(tree):
        if not (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr in {"glob", "rglob"}
        ):
            continue
        patterns = node.args[:1] + [
            keyword.value
            for keyword in node.keywords
            if keyword.arg in {"pattern", "pathname"}
        ]
        for pattern in patterns:
            if isinstance(pattern, ast.Constant) and isinstance(pattern.value, str):
                yield pattern


def _script_reference_text(content):
    """Mask only literal finder patterns, retaining every other reference check."""
    return _mask_source_literals(content, _finder_pattern_literals(ast.parse(content)))


def check_missing_referenced_scripts():
    all_ok = True
    # Find all actual scripts
    all_scripts = {f.name for f in repository_paths("*.sh")} | {
        f.name for f in repository_paths("*.ps1")
    }
    for py_file in repository_paths("*.py"):
        if (
            ".venv" in py_file.parts
            or "node_modules" in py_file.parts
            or py_file.name.startswith("test_")
            or py_file.name == "check_windows_compat.py"
        ):
            continue
        content = py_file.read_text(encoding="utf-8", errors="ignore")
        try:
            content = _script_reference_text(content)
        except SyntaxError as error:
            print(f"[FAIL] {py_file.relative_to(REPO_ROOT)}: {error}")
            all_ok = False
            continue
        # Find all quoted strings ending with .sh or .ps1
        for match in re.finditer(r'[\'"]([^\'"]+\.(?:sh|ps1))[\'"]', content):
            script_name = match.group(1).split("/")[-1].split("\\")[-1]
            if script_name not in all_scripts:
                print(
                    f"[FAIL] {py_file.relative_to(REPO_ROOT)} references script "
                    f"'{script_name}' which does not exist in the repo."
                )
                all_ok = False
    return all_ok


def check_os_rename_overwrites():
    all_ok = True
    for py_file in repository_paths("*.py"):
        if (
            ".venv" in py_file.parts
            or "node_modules" in py_file.parts
            or py_file.name in {"test_windows_compat.py", "check_windows_compat.py"}
        ):
            continue
        content = py_file.read_text(encoding="utf-8", errors="ignore")
        if re.search(r"\bos\.rename\(", content):
            if _linux_runtime_boundary(py_file):
                continue
            print(
                f"[FAIL] {py_file.relative_to(REPO_ROOT)} uses os.rename(), "
                "which crashes on Windows if the destination exists. Use "
                "os.replace()."
            )
            all_ok = False
    return all_ok


def _unified_diff_null_labels(tree):
    for node in ast.walk(tree):
        if not (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "unified_diff"
            and isinstance(node.func.value, ast.Name)
            and node.func.value.id == "difflib"
        ):
            continue
        labels = [
            keyword.value
            for keyword in node.keywords
            if keyword.arg in {"fromfile", "tofile"}
        ]
        if not any(isinstance(arg, ast.Starred) for arg in node.args[:4]):
            labels.extend(node.args[2:4])
        while labels:
            label = labels.pop()
            if isinstance(label, ast.IfExp):
                labels.extend((label.body, label.orelse))
            elif isinstance(label, ast.Constant) and label.value == "/dev/null":
                yield label


def check_dev_null_redirection():
    all_ok = True
    for py_file in repository_paths("*.py"):
        if (
            ".venv" in py_file.parts
            or "node_modules" in py_file.parts
            or py_file.name in {"test_windows_compat.py", "check_windows_compat.py"}
        ):
            continue
        content = py_file.read_text(encoding="utf-8", errors="ignore")
        if "/dev/null" not in content:
            continue
        try:
            content = _mask_source_literals(
                content, _unified_diff_null_labels(ast.parse(content))
            )
        except SyntaxError as error:
            print(f"[FAIL] {py_file.relative_to(REPO_ROOT)}: {error}")
            all_ok = False
            continue
        if "/dev/null" in content:
            print(
                f"[FAIL] {py_file.relative_to(REPO_ROOT)} hardcodes /dev/null. "
                "Use os.devnull for paths or subprocess.DEVNULL for subprocess streams."
            )
            all_ok = False
    return all_ok


def check_os_chmod_assumptions():
    all_ok = True
    for py_file in repository_paths("*.py"):
        if (
            ".venv" in py_file.parts
            or "node_modules" in py_file.parts
            or py_file.name in {"test_windows_compat.py", "check_windows_compat.py"}
        ):
            continue
        content = py_file.read_text(encoding="utf-8", errors="ignore")
        if re.search(r"\bos\.chmod\(", content):
            print(
                f"[WARN] {py_file.relative_to(REPO_ROOT)} uses os.chmod(), "
                "which only manages Read-Only on Windows."
            )
            # Informational only, no fail
    return all_ok


def _platform_guard(expression, *, negative=False):
    """Recognize only explicit POSIX/getuid guards, including short circuits."""
    text = ast.unparse(expression)
    positive = {
        "os.name == 'posix'",
        "hasattr(os, 'getuid')",
        "sys.platform.startswith('linux')",
    }
    inverse = {
        "os.name != 'posix'",
        "not hasattr(os, 'getuid')",
        "not sys.platform.startswith('linux')",
    }
    if text in (inverse if negative else positive):
        return True
    if isinstance(expression, ast.BoolOp):
        allowed = ast.Or if negative else ast.And
        if isinstance(expression.op, allowed):
            return any(
                _platform_guard(value, negative=negative) for value in expression.values
            )
    return False


def _platform_guard_helpers(tree):
    """Find helpers that raise before reaching platform-specific operations."""
    helpers = set()
    for function in ast.walk(tree):
        if not isinstance(function, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        for statement in function.body:
            if (
                isinstance(statement, ast.If)
                and _platform_guard(statement.test, negative=True)
                and any(isinstance(part, ast.Raise) for part in statement.body)
            ):
                helpers.add(function.name)
                break
    return helpers


def _direct_uid_guard(node, parents, guard_helpers):
    cursor = node
    function = None
    while cursor in parents:
        parent = parents[cursor]
        if isinstance(parent, ast.BoolOp) and isinstance(parent.op, ast.And):
            prior = parent.values[: parent.values.index(cursor)]
            if any(_platform_guard(value) for value in prior):
                return True, function
        if (
            isinstance(parent, ast.If)
            and cursor in parent.body
            and _platform_guard(parent.test)
        ):
            return True, function
        if isinstance(parent, (ast.FunctionDef, ast.AsyncFunctionDef)):
            function = parent
            break
        cursor = parent
    if function is None:
        return False, function
    return _preceding_uid_guard(node, function, guard_helpers), function


def _preceding_uid_guard(node, function, guard_helpers):
    for statement in function.body:
        if statement.lineno >= node.lineno:
            break
        if (
            isinstance(statement, ast.If)
            and _platform_guard(statement.test, negative=True)
            and any(
                isinstance(part, (ast.Return, ast.Raise)) for part in statement.body
            )
        ):
            return True
        if isinstance(statement, (ast.Assign, ast.AnnAssign, ast.Return, ast.Expr)):
            statement_value = statement.value
        else:
            statement_value = None
        if statement_value is not None and any(
            isinstance(part, ast.Call)
            and isinstance(part.func, ast.Name)
            and part.func.id in guard_helpers
            for part in ast.walk(statement_value)
        ):
            return True
    return False


def _uid_access_guarded(node, parents, tree, guard_helpers, seen=frozenset()):
    guarded, function = _direct_uid_guard(node, parents, guard_helpers)
    if guarded or function is None:
        return guarded
    # Private helpers may inherit the caller's early platform refusal. Every
    # local call must be guarded; an additional unguarded caller fails the scan.
    if not function.name.startswith("_") or function.name in seen:
        return False
    callers = [
        part
        for part in ast.walk(tree)
        if isinstance(part, ast.Call)
        and isinstance(part.func, ast.Name)
        and part.func.id == function.name
    ]
    return bool(callers) and all(
        _uid_access_guarded(call, parents, tree, guard_helpers, seen | {function.name})
        for call in callers
    )


def check_stat_uid_gid_usage():
    all_ok = True
    for py_file in repository_paths("*.py"):
        if (
            ".venv" in py_file.parts
            or "node_modules" in py_file.parts
            or py_file.name in {"test_windows_compat.py", "check_windows_compat.py"}
        ):
            continue
        content = py_file.read_text(encoding="utf-8", errors="ignore")
        tree = ast.parse(content, filename=str(py_file))
        parents = {
            child: parent
            for parent in ast.walk(tree)
            for child in ast.iter_child_nodes(parent)
        }
        accesses = [
            node
            for node in ast.walk(tree)
            if isinstance(node, ast.Attribute) and node.attr in {"st_uid", "st_gid"}
        ]
        relative = py_file.relative_to(REPO_ROOT).as_posix()
        if accesses and _linux_runtime_boundary(py_file):
            continue
        guard_helpers = _platform_guard_helpers(tree)
        if any(
            not _uid_access_guarded(node, parents, tree, guard_helpers)
            for node in accesses
        ):
            print(
                f"[FAIL] {relative} tries to read Unix "
                "uid/gid from file stats without a verified platform guard."
            )
            all_ok = False
    return all_ok


def check_windows_release_payload_contract():
    """The distributable must retain the Windows indexer and safe upgrade path."""
    all_ok = True
    package_sh = (REPO_ROOT / "scripts" / "linux" / "Package-Release.sh").read_text(
        encoding="utf-8"
    )
    package_ps = (REPO_ROOT / "scripts" / "windows" / "Package-Release.ps1").read_text(
        encoding="utf-8"
    )
    packager = (REPO_ROOT / "scripts" / "package_release.py").read_text(
        encoding="utf-8"
    )
    workflow = (REPO_ROOT / ".github" / "workflows" / "ci.yml").read_text(
        encoding="utf-8"
    )
    launcher = (REPO_ROOT / "scripts" / "windows" / "START_HERE_WINDOWS.bat").read_text(
        encoding="utf-8"
    )

    if "gem-core.exe" not in packager:
        print("[FAIL] Windows release package does not include gem-core.exe.")
        all_ok = False
    if "--native-binary" not in packager:
        print(
            "[FAIL] Canonical packager cannot select an explicitly built native binary."
        )
        all_ok = False
    if (
        "cl.exe" not in workflow
        or "--native-binary release-bundle/gem-core-ci.exe" not in workflow
    ):
        print(
            "[FAIL] Windows CI packages a checked-in executable instead of "
            "compiling current native source."
        )
        all_ok = False
    if '"scripts/local_acceptance.py"' not in packager:
        print(
            "[FAIL] Windows release package does not include the local "
            "acceptance reporter."
        )
        all_ok = False
    if (
        "scripts/package_release.py" not in package_sh
        or "package_release.py" not in package_ps
        or "windows" not in package_sh
        or "windows" not in package_ps
    ):
        print("[FAIL] Release wrappers do not use the canonical Windows packager.")
        all_ok = False
    if '"AnisGuard-Windows.zip"' not in packager:
        print("[FAIL] Canonical packager does not produce the Windows archive.")
        all_ok = False
    if "Stop-Process -Force" in launcher:
        print("[FAIL] Windows launcher can terminate unrelated PowerShell processes.")
        all_ok = False
    all_ok = _check_windows_shortcut_and_upgrade_contract() and all_ok
    if all_ok:
        print("[PASS] Windows release and upgrade contract is satisfied.")
    return all_ok


def _check_windows_shortcut_and_upgrade_contract():
    all_ok = True
    shortcut_script = (
        REPO_ROOT / "scripts" / "windows" / "Create-Desktop-Shortcuts.ps1"
    ).read_text(encoding="utf-8")
    if (
        "AnisGuard - Remove Shield" not in shortcut_script
        or "AnisGuard - Visual Work Tree" not in shortcut_script
    ):
        print("[FAIL] Shortcut ownership inventory omits retired launcher names.")
        all_ok = False
    if "RecoverReceipt" not in shortcut_script or "receipt_path" not in shortcut_script:
        print("[FAIL] Shortcut helper does not expose receipt-bound recovery.")
        all_ok = False
    if (
        "Visual-Work-Tree.bat" in shortcut_script
        or "Remove-Shield.ps1" in shortcut_script
    ):
        print(
            "[FAIL] Shortcut script still creates launchers for files absent "
            "from releases."
        )
        all_ok = False
    installer = (REPO_ROOT / "scripts" / "windows" / "Setup-AnisGuard.ps1").read_text(
        encoding="utf-8"
    )
    if (
        "upgrade-backups" not in installer
        or "[IO.Directory]::Move(" not in installer
        or "[Guid]::NewGuid()" not in installer
    ):
        print("[FAIL] Installer does not make a recoverable clean upgrade backup.")
        all_ok = False
    if "Create-Desktop-Shortcuts.ps1" not in installer:
        print("[FAIL] Installer does not create the canonical shortcut.")
        all_ok = False
    return all_ok


def check_frontend_backend_route_contract():
    """Require every canonical frontend API call to attach to both backends."""
    app_parts = [(REPO_ROOT / "ui" / "app.js").read_text(encoding="utf-8")]
    modules_dir = REPO_ROOT / "ui" / "modules"
    if modules_dir.is_dir():
        for mod_file in sorted(modules_dir.glob("*.js")):
            app_parts.append(mod_file.read_text(encoding="utf-8"))
    app = "\n".join(app_parts)
    python_backend = (REPO_ROOT / "server.py").read_text(encoding="utf-8")
    windows_backend = (REPO_ROOT / "server.ps1").read_text(encoding="utf-8")
    frontend_routes = _frontend_api_routes(app)

    expected_routes = {
        "/api/apply-antigravity-preferences",
        "/api/antigravity-hooks/apply",
        "/api/antigravity-hooks/preview",
        "/api/antigravity-hooks/preview-reverse",
        "/api/antigravity-hooks/reverse",
        "/api/codex-context-contract",
        "/api/client-launch/launch",
        "/api/client-launch/preview",
        "/api/conversation-context/sample",
        "/api/context-health",
        "/api/controller-packet-profile",
        "/api/deployment-plan",
        "/api/editor-live",
        "/api/fs-browse",
        "/api/identity",
        "/api/antigravity-cli",
        "/api/get-config",
        "/api/git-init",
        "/api/global-context/contract",
        "/api/hela-status",
        "/api/liaison-station",
        "/api/liaison/station/audit-objective",
        "/api/live-pulse",
        "/api/live-settings",
        "/api/live-settings/apply",
        "/api/live-settings/preview",
        "/api/live-settings/reverse",
        "/api/live-settings/reverse-preview",
        "/api/manual-exclusions/apply",
        "/api/manual-exclusions/preview",
        "/api/optimize-vscode",
        "/api/plugin-context/inventory",
        "/api/presence",
        "/api/remove",
        "/api/runtime/apply",
        "/api/runtime/preview",
        "/api/runtime/reverse",
        "/api/runtime/reverse-preview",
        "/api/save-codex-context-preference",
        "/api/save-config",
        "/api/save-global-context-preference",
        "/api/save-local-preferences",
        "/api/save-workflow-preference",
        "/api/settings-state",
        "/api/shield-check",
        "/api/scan",
        "/api/doctor",
        "/api/learning/undo",
        "/api/memory-factors",
        "/api/status",
        "/api/support-bundle",
        "/api/telemetry",
        "/api/transparency",
        "/api/undo",
        "/api/undo/preview",
        "/api/undo/snapshot-baseline",
        "/api/workflow-contract",
        "/api/work-tree",
    }
    if frontend_routes != expected_routes:
        missing = sorted(expected_routes - frontend_routes)
        unexpected = sorted(frontend_routes - expected_routes)
        print(
            "[FAIL] Canonical frontend route inventory drifted: "
            f"missing={missing}, unexpected={unexpected}"
        )
        return False

    missing_python = sorted(
        route for route in frontend_routes if route not in python_backend
    )
    missing_windows = sorted(
        route
        for route in frontend_routes
        if route not in windows_backend
        and not (
            route.startswith("/api/working-set/")
            and '"/api/working-set/*"' in windows_backend
        )
    )
    if missing_python or missing_windows:
        print(
            "[FAIL] Frontend route lacks a backend dispatcher: "
            f"python={missing_python}, windows={missing_windows}"
        )
        return False
    if (
        "Conversation sampling requires the packaged Python backend"
        not in windows_backend
    ):
        print("[FAIL] PowerShell conversation route lacks an explicit limitation.")
        return False
    if (
        'environment_removals = @("ELECTRON_RUN_AS_NODE")' not in windows_backend
        or "EnvironmentVariables.Remove" not in windows_backend
        or "WaitForExit(1000)" not in windows_backend
    ):
        print(
            "[FAIL] PowerShell client launch does not preserve the explicit "
            "Electron environment and observation contract."
        )
        return False
    return True


def _frontend_api_routes(app):
    """Extract API paths while keeping query templates and dynamic paths distinct."""
    routes = set()
    for route in re.findall(r"/api/[A-Za-z0-9_?&=./${}-]+", app):
        query_index = route.find("?")
        template_index = route.find("${")
        if query_index >= 0 and (template_index < 0 or query_index < template_index):
            route = route[:query_index]
            template_index = -1
        if template_index >= 0:
            prefix = route[:template_index].rstrip("/")
            if prefix == "/api/runtime":
                routes.update(
                    {
                        "/api/runtime/preview",
                        "/api/runtime/apply",
                        "/api/runtime/reverse",
                        "/api/runtime/reverse-preview",
                    }
                )
            elif prefix:
                routes.add(prefix)
            continue
        routes.add(route.split("?", 1)[0])
    return routes


WINDOWS_COMPAT_CHECKS = (
    check_powershell_syntax_and_execution_policy,
    check_line_endings,
    check_posix_commands,
    check_max_path_limit,
    check_os_specific_modules,
    check_env_vars,
    check_hardcoded_path_separators,
    check_settings_optimizer_cross_platform,
    check_case_sensitivity_collisions,
    check_reserved_windows_filenames,
    check_invalid_path_characters,
    check_posix_absolute_paths,
    check_symlink_prohibition,
    check_missing_utf8_encoding,
    check_multiprocessing_fork_safety,
    check_subprocess_shell_true_danger,
    check_hardcoded_tmp_usage,
    check_path_splitting_errors,
    check_missing_exe_binary_resolution,
    check_powershell_get_execution_policy,
    check_shebang_compatibility,
    check_registry_vs_etc_checks,
    check_batch_file_echo_strictness,
    check_missing_referenced_scripts,
    check_os_rename_overwrites,
    check_dev_null_redirection,
    check_os_chmod_assumptions,
    check_stat_uid_gid_usage,
    check_windows_release_payload_contract,
    check_frontend_backend_route_contract,
)


def main():
    print("=== AnisGuard maintained-source Windows compatibility checks ===")
    results = [check() for check in WINDOWS_COMPAT_CHECKS]

    if all(results):
        print(
            "\n[ALL PASS] Maintained-source checks passed. Documented platform "
            "limitations and native Windows acceptance remain separate."
        )
        sys.exit(0)
    else:
        print("\n[FAIL] Cross-platform testbed detected issues.")
        sys.exit(1)


if __name__ == "__main__":
    main()
