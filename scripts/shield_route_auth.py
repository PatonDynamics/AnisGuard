#!/usr/bin/env python3
"""Static loopback and request-token checks for the known HTTP dispatch forms."""

from __future__ import annotations

import ast
import json
import re
import time
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
SERVER_PY = REPO_ROOT / "server.py"
SERVER_PS1 = REPO_ROOT / "server.ps1"

_LOOPBACK = {"127.0.0.1", "localhost"}
_API_PATH = re.compile(r"/api/[a-zA-Z0-9_/-]+")
_MUTATING_METHODS = {"do_POST", "do_PUT", "do_DELETE", "do_PATCH"}
_HTTP_SERVERS = {"HTTPServer", "ThreadingHTTPServer"}
_PY_HEADER = 'token_hdr = self.headers.get("X-AnisGuard-Token")'
_PY_PRESENCE_QUERY = (
    'token_query = query.get("token", [""])[0] if path == "/api/presence" else ""'
)
_PY_TOKEN_TESTS = (
    (
        "token_hdr != API_TOKEN and token_query != API_TOKEN",
        (_PY_HEADER, _PY_PRESENCE_QUERY),
    ),
    ("token_hdr != API_TOKEN", (_PY_HEADER,)),
    ('self.headers.get("X-AnisGuard-Token") != API_TOKEN', ()),
)
_PY_VALID_TOKEN_TESTS = (
    (
        "not self._valid_api_token(token_hdr) and not self._valid_api_token(token_query)",
        (_PY_HEADER, _PY_PRESENCE_QUERY),
    ),
    ("not self._valid_api_token(token_hdr)", (_PY_HEADER,)),
    ('not self._valid_api_token(self.headers.get("X-AnisGuard-Token"))', ()),
)
_PS_LITERAL = r"""['"](/api/[a-zA-Z0-9_/-]+\*?)['"]"""
_PS_TRIVIA = re.compile(
    r"""(?P<here>@["']\r?\n.*?^["']@[^\r\n]*)|(?P<ignore><\#.*?\#>|\#[^\r\n]*)|(?P<string>"(?:`.|[^"`])*"|'(?:''|[^'])*')""",
    re.MULTILINE | re.DOTALL,
)
_PS_IF = re.compile(r"(?mi)^[ \t]*(?:}[ \t]*)?(?:if|elseif)\s*\(([^{}]*?)\)\s*\{")
_PS_EQ = re.compile(r"\$path\s+-(eq|ieq|ceq|like|ilike|clike)\s+" + _PS_LITERAL, re.I)
_PS_IN = re.compile(r"\$path\s+-(in|iin|cin)\s+@\(([^()]*)\)", re.I)
_PS_PREFIX = re.compile(r"\$path\.StartsWith\(\s*" + _PS_LITERAL + r"([^()]*)\)", re.I)
_PS_STRING_EQUALS = re.compile(
    r"\[string\]::Equals\(\s*\$path\s*,\s*"
    + _PS_LITERAL
    + r"\s*,\s*\[StringComparison\]::(OrdinalIgnoreCase|Ordinal)\s*\)",
    re.I,
)
_PS_POST_ONLY = re.compile(
    r"""\$request\.HttpMethod\s+-cne\s+['"](?-i:POST)['"]""", re.I
)
_PS_GET_ONLY = re.compile(r"""\$request\.HttpMethod\s+-cne\s+['"](?-i:GET)['"]""", re.I)
_PS_POST = re.compile(
    r"""\$request\.HttpMethod\s+-ceq\s+['"](?-i:POST)['"](?:\s+-or\s+\$path\s+-cin\s+@\([^()]+\))?""",
    re.I,
)
_PS_TOKEN_TEST = re.compile(
    r"""-not\s+\[string\]::Equals\(\s*\$request\.Headers\[\s*['"]X-AnisGuard-Token['"]\s*\]\s*,\s*\$apiToken\s*,\s*\[StringComparison\]::Ordinal\s*\)""",
    re.I,
)
_PS_CONST_TOKEN_TEST = re.compile(
    r"""-not\s+\(\s*Test-AnisGuardTokenConstantTime\s+\$request\.Headers\[\s*['"]X-AnisGuard-Token['"]\s*\]\s+\$apiToken\s*\)""",
    re.I,
)
_PS_LOCAL_REQUEST = re.compile(
    r"""\$null\s+-eq\s+\$request\.RemoteEndPoint\s+-or\s+
         -not\s+\[Net\.IPAddress\]::IsLoopback\(\$request\.RemoteEndPoint\.Address\)\s+-or\s+
         \$request\.Headers\[['"]Host['"]\]\s+-notin\s+@\("127\.0\.0\.1:\$port",\s*"localhost:\$port"\)""",
    re.I | re.X,
)
_PS_MUTATOR_METHOD = re.compile(
    r"""\$isPostMutator\s+-and\s+\$request\.HttpMethod\s+-cne\s+['"](?-i:POST)['"]""",
    re.I,
)
_PS_GET_POST_ONLY = re.compile(
    r"""\$request\.HttpMethod\s+-cnotin\s+@\(['"](?-i:GET)['"],\s*['"](?-i:POST)['"]\)""",
    re.I,
)
_PS_PATH_GET_ONLY = re.compile(
    _PS_EQ.pattern + r"\s+-and\s+" + _PS_GET_ONLY.pattern, re.I
)
_PS_ROUTE_METHOD = re.compile(
    r"""(?mi)^[ \t]*\$method\s*=\s*if\s*\(\s*"""
    + _PS_EQ.pattern
    + r"""\s*\)\s*\{\s*['"]GET['"]\s*\}\s*else\s*\{\s*['"]POST['"]\s*\}\s*$"""
)
_PS_CHECK_ROUTE_METHOD = re.compile(r"\$request\.HttpMethod\s+-cne\s+\$method", re.I)


def _source(content: str | None, repo_scope: Path | str, name: str) -> str:
    if content is not None:
        return content
    try:
        return (Path(repo_scope) / name).read_text(encoding="utf-8-sig")
    except (FileNotFoundError, UnicodeError):
        return ""


def _name(node: ast.AST) -> str:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return node.attr
    return ""


def _literal_paths(node: ast.AST) -> set[str]:
    return {
        part.value
        for part in ast.walk(node)
        if isinstance(part, ast.Constant)
        and isinstance(part.value, str)
        and _API_PATH.fullmatch(part.value)
    }


def _python_binding(tree: ast.Module) -> bool | None:
    constructors = _HTTP_SERVERS | {
        cls.name
        for cls in tree.body
        if isinstance(cls, ast.ClassDef)
        and any(_name(base) in _HTTP_SERVERS for base in cls.bases)
    }
    hosts = []
    for candidate in ast.walk(tree):
        if (
            not isinstance(candidate, ast.Call)
            or _name(candidate.func) not in constructors
        ):
            continue
        address = next(
            (kw.value for kw in candidate.keywords if kw.arg == "server_address"),
            candidate.args[0] if candidate.args else None,
        )
        host = (
            address.elts[0]
            if isinstance(address, (ast.Tuple, ast.List)) and address.elts
            else None
        )
        hosts.append(
            host.value
            if isinstance(host, ast.Constant) and isinstance(host.value, str)
            else None
        )
    return _loopback_result(hosts)


def _loopback_result(hosts: list[str | None]) -> bool | None:
    if any(host is not None and host.casefold() not in _LOOPBACK for host in hosts):
        return False
    return True if hosts and None not in hosts else None


def _python_function_paths(
    function: ast.FunctionDef | ast.AsyncFunctionDef,
) -> set[str]:
    paths = set()
    for node in ast.walk(function):
        if isinstance(node, ast.Dict):
            for key in node.keys:
                if (
                    isinstance(key, ast.Constant)
                    and isinstance(key.value, str)
                    and _API_PATH.fullmatch(key.value)
                ):
                    paths.add(key.value)
        elif isinstance(node, ast.Compare):
            paths.update(_literal_paths(node))
    return paths


def _same_ast(left: ast.AST, right: ast.AST) -> bool:
    return ast.dump(left) == ast.dump(right)


def _python_denies(stmt: ast.If) -> bool:
    if len(stmt.body) < 2:
        return False
    response, finish = stmt.body[-2:]
    return (
        isinstance(finish, ast.Return)
        and finish.value is None
        and isinstance(response, ast.Expr)
        and isinstance(response.value, ast.Call)
        and _python_denial_response(response.value)
    )


def _python_denial_response(call: ast.Call) -> bool:
    callee = call.func
    if not isinstance(callee, ast.Attribute) or _name(callee.value) != "self":
        return False
    positions = {"send_json": 1, "send_error": 0, "send_response": 0}
    position = positions.get(callee.attr)
    if position is None or len(call.args) <= position:
        return False
    status = call.args[position]
    return isinstance(status, ast.Constant) and status.value in (401, 403)


def _python_guard(
    stmt: ast.stmt,
    earlier: list[ast.stmt],
    helper_verified: bool,
    valid_token_verified: bool = False,
) -> bool:
    if not isinstance(stmt, ast.If) or not _python_denies(stmt):
        return False
    if helper_verified and _same_ast(
        stmt.test, ast.parse("not self._require_origin_and_token()", mode="eval").body
    ):
        return True
    tests = _PY_TOKEN_TESTS + (_PY_VALID_TOKEN_TESTS if valid_token_verified else ())
    for test, setup in tests:
        if _same_ast(
            stmt.test, ast.parse(test, mode="eval").body
        ) and _python_token_setup(earlier, setup):
            return True
    return False


def _python_token_setup(earlier: list[ast.stmt], setup: tuple[str, ...]) -> bool:
    for source in setup:
        assignment = ast.parse(source).body[0]
        name = assignment.targets[0].id
        writes = [
            stmt
            for stmt in earlier
            if any(
                isinstance(part, ast.Name)
                and part.id == name
                and isinstance(part.ctx, ast.Store)
                for part in ast.walk(stmt)
            )
        ]
        if len(writes) != 1 or not _same_ast(writes[0], assignment):
            return False
    return True


def _python_helper_verified(helper: ast.FunctionDef | None) -> bool:
    if helper is None:
        return False
    body = helper.body
    if ast.get_docstring(helper):
        body = body[1:]
    check = ast.parse('return self.headers.get("X-AnisGuard-Token") == API_TOKEN').body[
        0
    ]
    return len(body) == 1 and _same_ast(body[0], check)


def _python_valid_token_helper_verified(helper: ast.FunctionDef | None) -> bool:
    if helper is None or len(helper.args.args) != 2:
        return False
    body = helper.body
    if ast.get_docstring(helper):
        body = body[1:]
    param = helper.args.args[1].arg
    check = ast.parse(
        f"return isinstance({param}, str) and hmac.compare_digest({param}, API_TOKEN)"
    ).body[0]
    return len(body) == 1 and _same_ast(body[0], check)


def _python_dispatch_statement(
    stmt: ast.stmt, dispatcher_paths: set[str]
) -> tuple[set[str], bool]:
    called = {
        node.func.attr
        for node in ast.walk(stmt)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and _name(node.func.value) == "self"
    }
    direct = any(name.startswith("handle_api_") for name in called)
    shared = "_dispatch_post" in called
    paths = set(dispatcher_paths) if shared else set()
    if direct:
        for node in ast.walk(stmt):
            if isinstance(node, ast.If):
                paths.update(_literal_paths(node.test))
    return paths, direct or shared


def _python_method_routes(
    function, functions: dict
) -> tuple[dict[str, set[str]], bool]:
    helper = _python_helper_verified(functions.get("_require_origin_and_token"))
    valid_token = _python_valid_token_helper_verified(functions.get("_valid_api_token"))
    dispatcher = functions.get("_dispatch_post")
    dispatched = _python_function_paths(dispatcher) if dispatcher is not None else set()
    guarded = False
    unknown = False
    routes: dict[str, set[str]] = {}
    for index, stmt in enumerate(function.body):
        guard = _python_guard(stmt, function.body[:index], helper, valid_token)
        paths, contains_dispatch = _python_dispatch_statement(stmt, dispatched)
        if not contains_dispatch:
            guarded |= guard
            continue
        if guard or not paths:
            state = "unknown"
            unknown = True
        else:
            state = "verified" if guarded else "missing"
        for path in paths:
            routes.setdefault(path, set()).add(state)
        guarded |= guard
    return routes, bool(routes) and not unknown


def _python_routes(content: str) -> tuple[list[dict[str, Any]], bool | None, bool]:
    try:
        tree = ast.parse(content)
    except (SyntaxError, RecursionError):
        return [], None, False
    host_bound = _python_binding(tree)
    endpoints = _literal_paths(tree)
    method_results: dict[str, set[str]] = {}
    method_coverage = []
    for cls in (node for node in tree.body if isinstance(node, ast.ClassDef)):
        functions = {
            fn.name: fn
            for fn in cls.body
            if isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef))
        }
        for name in _MUTATING_METHODS & functions.keys():
            routes, covered = _python_method_routes(functions[name], functions)
            for path, states in routes.items():
                method_results.setdefault(path, set()).update(states)
            method_coverage.append(covered)
    complete = bool(method_coverage) and all(method_coverage)
    routes = [
        {
            "endpoint": path,
            "is_mutating": path in method_results,
            "host_bound": host_bound,
            "authorization_status": _python_route_auth(
                method_results.get(path, set()), complete
            ),
            "language": "python",
        }
        for path in sorted(endpoints)
    ]
    return routes, host_bound, complete


def _python_route_auth(states: set[str], complete: bool) -> str:
    for state in ("missing", "unknown", "verified"):
        if state in states:
            return state
    return "not_applicable" if complete else "unknown"


def _ps_clean(content: str) -> str:
    def mask(match: re.Match) -> str:
        if match["ignore"] is not None:
            return re.sub(r"[^\r\n]", " ", match[0])
        if match["here"] is not None:
            # Hide embedded syntax while keeping the unmodeled value visible.
            return "?" + re.sub(r"[^\r\n]", " ", match[0][1:])
        return match[0]

    return _PS_TRIVIA.sub(mask, content)


def _ps_layout(content: str) -> dict[int, int]:
    """Map code braces to their closing brace, excluding quoted strings."""
    structure = _PS_TRIVIA.sub(lambda match: " " * len(match[0]), content)
    stack = []
    pairs = {}
    for item in re.finditer(r"[{}]", structure):
        if item[0] == "{":
            stack.append(item.start())
        elif stack:
            pairs[stack.pop()] = item.start()
    return pairs


def _ps_binding(content: str) -> bool | None:
    listeners = set(
        re.findall(
            r"(?mi)^[ \t]*\$(\w+)\s*=\s*(?:\[System\.Net\.HttpListener\]::new\(\)|New-Object\s+System\.Net\.HttpListener\b)",
            content,
        )
    )
    hosts = []
    for name in listeners:
        target = rf"\${re.escape(name)}\s*\.\s*"
        if not re.search(r"(?mi)^[ \t]*" + target + r"Start\s*\(", content):
            continue
        prefixes = re.findall(
            r"(?mi)^[ \t]*" + target + r"Prefixes\s*\.\s*Add\s*\(([^\r\n]*)",
            content,
        )
        hosts.extend(_ps_prefix_host(argument) for argument in prefixes or [""])
    return _loopback_result(hosts)


def _ps_prefix_host(argument: str) -> str | None:
    match = re.match(
        r"""\s*(['"])https?://([^/:$'"]+)(?::(?:\d+|\$\w+|\$\{\w+\}))?/[^'"]*\1\s*\)""",
        argument,
        re.I,
    )
    return match[2] if match else None


def _ps_predicates(test: str) -> list[tuple[str, bool, bool]]:
    """Return literal path, prefix matching, and case-sensitive matching."""
    exact = [
        (
            path.removesuffix("*"),
            op.lower().endswith("like") and path.endswith("*"),
            op.lower().startswith("c"),
        )
        for op, path in _PS_EQ.findall(test)
        if "*" not in path or (op.lower().endswith("like") and path.endswith("*"))
    ]
    lists = [
        (path, False, op.lower() == "cin")
        for op, items in _PS_IN.findall(test)
        for path in re.findall(_PS_LITERAL, items)
        if "*" not in path
    ]
    prefixes = [
        (path, True, "::ordinalignorecase" not in arguments.lower())
        for path, arguments in _PS_PREFIX.findall(test)
        if "*" not in path
    ]
    string_equals = [
        (path, False, op.lower() == "ordinal")
        for path, op in _PS_STRING_EQUALS.findall(test)
    ]
    return [*exact, *lists, *prefixes, *string_equals]


def _ps_covers(
    classifier: tuple[str, bool, bool], route: tuple[str, bool, bool]
) -> bool:
    name, is_prefix, is_sensitive = classifier
    path, route_prefix, route_sensitive = route
    if is_sensitive and not route_sensitive:
        return False
    if not is_sensitive:
        name, path = name.casefold(), path.casefold()
    return path.startswith(name) if is_prefix else not route_prefix and path == name


def _ps_denies(
    body: str, status: str, *, allow: str | None = None, literal_response: bool = False
) -> bool:
    header = r"""\$response\.Headers\[['"]Allow['"]\]\s*=\s*['"]"""
    if allow is None:
        header = rf"""(?:{header}GET['"]\s+)?"""
    else:
        header = rf"""{header}(?-i:{re.escape(allow)})['"]\s+"""
    match = re.fullmatch(
        rf"""\s*{header}
            Send-JsonResponse\s+\$response\s+(?P<payload>@\{{[^{{}}]*\}})\s+(?:{status})
            \s*(?:;\s*|\s+)continue\s*;?\s*""",
        body,
        re.I | re.X,
    )
    return bool(match and (not literal_response or _ps_literal_reply(match["payload"])))


def _ps_literal_reply(payload: str) -> bool:
    # Interpolated values can evaluate other expressions or expose live state.
    if any(
        item["string"] is not None and item[0].startswith('"') and "$" in item[0]
        for item in _PS_TRIVIA.finditer(payload)
    ):
        return False
    content = _PS_TRIVIA.sub("", payload)
    content = re.sub(r"\b\w+\s*=", "", content)
    content = re.sub(r"\$(?:null|false|true)\b", "", content, flags=re.I)
    return re.fullmatch(r"[\s@{};,]+", content) is not None


def _ps_branch_code(
    content: str, *, direct: bool = False
) -> list[tuple[re.Match, str]]:
    closing = _ps_layout(content)
    available = _ps_direct_braces(closing) if direct else closing.keys()
    return [
        (match, content[match.end() : closing[match.end() - 1]])
        for match in _PS_IF.finditer(content)
        if match.end() - 1 in available
    ]


def _ps_direct_braces(closing: dict[int, int]) -> set[int]:
    direct = set()
    end = -1
    for start in sorted(closing):
        if start > end:
            direct.add(start)
            end = closing[start]
    return direct


def _ps_gate(body: str, condition: re.Pattern, status: str = "401|403") -> bool:
    return any(
        condition.fullmatch(match[1].strip()) and _ps_denies(branch, status)
        for match, branch in _ps_branch_code(body, direct=True)
    )


def _ps_classifiers(before: str) -> list[tuple[str, bool, bool]]:
    return [
        route
        for match, body in _ps_branch_code(before, direct=True)
        if re.fullmatch(r"\s*\$isPostMutator\s*=\s*\$true\s*;?\s*", body, re.I)
        for route in _ps_classifier_predicates(match[1])
    ]


def _ps_classifier_predicates(test: str) -> list[tuple[str, bool, bool]]:
    remaining = test
    for pattern in (_PS_EQ, _PS_IN, _PS_PREFIX, _PS_STRING_EQUALS):
        remaining = pattern.sub(" @ ", remaining)
    if not re.fullmatch(r"\s*@\s*(?:-or\s*@\s*)*", remaining, re.I):
        return []
    return _ps_predicates(test)


def _ps_read_only(route: tuple[str, bool, bool], body: str) -> bool:
    if _ps_gate(body, _PS_GET_ONLY, "404|405"):
        return True
    method = _PS_ROUTE_METHOD.search(body)
    return bool(
        method
        and method[1].lower() == "ceq"
        and route == (method[2], False, True)
        and _ps_gate(body[method.end() :], _PS_CHECK_ROUTE_METHOD, "404|405")
    )


def _ps_static_unavailable(body: str) -> bool:
    """Recognize a literal 501 reply, allowing only pure repository path formatting."""
    for match, branch in _ps_branch_code(body, direct=True):
        if body[: match.start()].strip():
            return False
        condition = match[1].strip()
        method_only = _PS_GET_POST_ONLY.fullmatch(
            condition
        ) or _PS_PATH_GET_ONLY.fullmatch(condition)
        if method_only and _ps_denies(branch, "405"):
            body = body[match.end() + len(branch) + 1 :]
        break
    reply = re.fullmatch(
        r"\s*Send-JsonResponse\s+\$response\s+(@\{.*\})\s+501\s*", body, re.I | re.S
    )
    if reply is None:
        return False
    literals = reply[1]
    if _ps_layout(literals).get(1) != len(literals) - 1:
        return False
    if any(
        item["string"] is not None and item[0].startswith('"') and "$(" in item[0]
        for item in _PS_TRIVIA.finditer(literals)
    ):
        return False
    literals = _PS_TRIVIA.sub("", literals)
    literals = re.sub(
        r"\[IO\.Path\]::GetFullPath\(\$PSScriptRoot\)", "", literals, flags=re.I
    )
    literals = re.sub(r"\b\w+\s*=", "", literals)
    literals = re.sub(r"\$(?:null|false|true)\b", "", literals, flags=re.I)
    return re.fullmatch(r"[\s@{}(),;]+", literals) is not None


def _ps_guarded_get_post(body: str) -> bool:
    """Recognize two leading denial gates before the mixed-method handler runs."""
    branches = _ps_branch_code(body, direct=True)
    if len(branches) < 2:
        return False
    (token, token_denial), (method, method_denial) = branches[:2]
    token_end = token.end() + len(token_denial) + 1
    return (
        not body[: token.start()].strip()
        and not body[token_end : method.start()].strip()
        and token[0].lstrip().lower().startswith("if")
        and method[0].lstrip().lower().startswith("if")
        and _PS_TOKEN_TEST.fullmatch(token[1].strip()) is not None
        and _ps_denies(token_denial, "403", literal_response=True)
        and _PS_GET_POST_ONLY.fullmatch(method[1].strip()) is not None
        and _ps_denies(method_denial, "405", allow="GET, POST", literal_response=True)
    )


def _ps_route_auth(route, body, classifiers, guard, local) -> tuple[bool, str]:
    matched = any(_ps_covers(predicate, route) for predicate in classifiers)
    overlap = any(
        _ps_covers((name, prefix, False), route) for name, prefix, _ in classifiers
    )
    if matched:
        return True, "verified" if guard else "missing"
    if overlap:
        return True, "classification_mismatch"
    if _ps_gate(body, _PS_POST_ONLY, "404|405"):
        return True, "verified" if guard else "missing"
    if _ps_guarded_get_post(body):
        return True, "verified" if local else "missing"
    if _ps_read_only(route, body) or _ps_static_unavailable(body):
        return False, "not_applicable"
    return False, "unknown"


def _ps_const_token_helper(code: str) -> bool:
    function = re.search(
        r"(?mi)^function Test-AnisGuardTokenConstantTime\(\[string\]\$Candidate,\s*\[string\]\$Expected\)\s*\{",
        code,
    )
    if function is None:
        return False
    closing = _ps_layout(code).get(function.end() - 1)
    if closing is None:
        return False
    body = code[function.end() : closing]
    return (
        "-bxor" in body
        and "-bor" in body
        and bool(re.search(r"(?mi)^\s*return\s+\(\$diff\s+-eq\s+0\)\s*$", body))
        and "$true" not in body.lower()
    )


def _ps_post_gate(after: str, const_helper: bool = False) -> tuple[bool, int]:
    branches = _ps_branch_code(after, direct=True)
    if not branches:
        return False, 0
    match, body = branches[0]
    if after[: match.start()].strip() or not _PS_POST.fullmatch(match[1].strip()):
        return False, 0
    guard = _ps_branch_code(body, direct=True)
    if len(guard) != 1:
        return False, 0
    token, denial = guard[0]
    end = token.end() + len(denial) + 1
    expr = token[1].strip()
    token_ok = bool(
        _PS_TOKEN_TEST.fullmatch(expr)
        or (const_helper and _PS_CONST_TOKEN_TEST.fullmatch(expr))
    )
    verified = (
        not body[: token.start()].strip()
        and not body[end:].strip()
        and token_ok
        and _ps_denies(denial, "403")
    )
    return bool(verified), match.end() + len(body) + 1


def _ps_local_gate(before: str) -> bool:
    for match, body in _ps_branch_code(before, direct=True):
        if _ps_predicates(match[1]):
            return False
        if (
            match[0].lstrip().lower().startswith("if")
            and _PS_LOCAL_REQUEST.fullmatch(match[1].strip())
            and _ps_denies(body, "403")
        ):
            return True
    return False


def _powershell_routes(content: str) -> tuple[list[dict[str, Any]], bool | None, bool]:
    code = _ps_clean(content)
    host_bound = _ps_binding(code)
    request_start = re.search(r"(?mi)^[ \t]*\$request\s*=\s*\$context\.Request\b", code)
    request_offset = request_start.end() if request_start else 0
    request = code[request_offset:]
    branches = _ps_branch_code(request, direct=True)
    method_gate = next(
        (
            (match, body)
            for match, body in branches
            if _PS_MUTATOR_METHOD.fullmatch(match[1].strip())
        ),
        None,
    )
    if method_gate is None:
        return _ps_inventory(branches, host_bound), host_bound, False
    match, body = method_gate
    after_offset = match.end() + len(body) + 1
    before = request[: match.start()]
    const_helper = _ps_const_token_helper(code)
    token, post_end = _ps_post_gate(request[after_offset:], const_helper)
    after_offset += post_end
    local = _ps_local_gate(before)
    classifiers = _ps_classifiers(before)
    routes = _ps_dispatch_rows(
        before,
        request[after_offset:],
        host_bound,
        classifiers,
        local and token and _ps_denies(body, "405"),
        local,
        before_lines=code.count("\n", 0, request_offset),
        after_lines=code.count("\n", 0, request_offset + after_offset),
    )
    for route in routes:
        if (
            route["endpoint"] == "/api/presence"
            and route["authorization_status"] == "verified"
            and not _ps_presence_helper(code, const_helper)
        ):
            route["authorization_status"] = "unknown"
    return routes, host_bound, bool(request_start and routes and classifiers)


def _ps_inventory(branches, host_bound: bool | None) -> list[dict[str, Any]]:
    return [
        _ps_row(route, match, host_bound, False, "unknown")
        for match, _ in branches
        for route in _ps_predicates(match[1])
    ]


def _ps_row(
    route,
    match: re.Match,
    host_bound: bool | None,
    mutating: bool,
    state: str,
    offset: int = 0,
) -> dict:
    return {
        "endpoint": route[0],
        "line": match.string.count("\n", 0, match.start()) + 1 + offset,
        "is_mutating": mutating,
        "host_bound": host_bound,
        "authorization_status": state,
        "language": "powershell",
    }


def _ps_presence_helper(code: str, const_helper: bool = False) -> bool:
    function = re.search(
        r"(?mi)^function Test-AnisGuardPresenceToken\(\$Request\)\s*\{", code
    )
    if function is None:
        return False
    closing = _ps_layout(code).get(function.end() - 1)
    if closing is None:
        return False
    body = code[function.end() : closing]
    header = re.compile(
        r"""\[string\]::Equals\(\$Request\.Headers\[['"]X-AnisGuard-Token['"]\],\s*\$apiToken,\s*\[StringComparison\]::Ordinal\)""",
        re.I,
    )
    const_header = re.compile(
        r"""Test-AnisGuardTokenConstantTime\s+\$Request\.Headers\[['"]X-AnisGuard-Token['"]\]\s+\$apiToken""",
        re.I,
    )
    returns = re.findall(r"(?mi)^[ \t]*return\s+[^\r\n]+", body)
    header_ok = any(
        (
            header.fullmatch(match[1].strip())
            or (const_helper and const_header.fullmatch(match[1].strip()))
        )
        and re.fullmatch(r"\s*return\s+\$true\s*", branch, re.I)
        for match, branch in _ps_branch_code(body, direct=True)
    )
    query_ok = bool(
        re.search(
            r"(?mi)^\s*return \[string\]::Equals\(\[Net.WebUtility\]::UrlDecode\(\$parts\[1\]\),\s*\$apiToken,\s*\[StringComparison\]::Ordinal\)\s*$",
            body,
        )
        or (
            const_helper
            and re.search(
                r"(?mi)^\s*return \(Test-AnisGuardTokenConstantTime \(\[Net\.WebUtility\]::UrlDecode\(\$parts\[1\]\)\) \$apiToken\)\s*$",
                body,
            )
        )
    )
    return (
        header_ok
        and sum("$true" in line.lower() for line in returns) == 1
        and len(returns) == 3
        and query_ok
    )


def _ps_dispatch_rows(
    before,
    after,
    host_bound,
    classifiers,
    guard,
    local,
    *,
    before_lines,
    after_lines,
) -> list[dict]:
    routes = [
        _ps_row(
            route,
            match,
            host_bound,
            *_ps_route_auth(route, body, classifiers, guard, local),
            offset=after_lines,
        )
        for match, body in _ps_branch_code(after, direct=True)
        for route in _ps_predicates(match[1])
    ]
    for match, body in _ps_branch_code(before, direct=True):
        if re.search(r"\$isPostMutator\s*=", body, re.I):
            continue
        for route in _ps_predicates(match[1]):
            mutating, state = _ps_early_route(route, body)
            if mutating and not local:
                state = "missing"
            routes.append(
                _ps_row(route, match, host_bound, mutating, state, offset=before_lines)
            )
    return routes


def _ps_early_route(route, body: str) -> tuple[bool, str]:
    if route[0] == "/api/presence":
        branch = next(
            (
                code
                for match, code in _ps_branch_code(body, direct=True)
                if _PS_POST.fullmatch(match[1].strip())
            ),
            None,
        )
        if branch is None:
            return True, "unknown"
        token = re.compile(r"-not\s*\(Test-AnisGuardPresenceToken\s+\$request\)", re.I)
        return True, "verified" if _ps_gate(branch, token) else "missing"
    if _ps_gate(body, _PS_GET_ONLY, "404|405"):
        return False, "not_applicable"
    return False, "unknown"


def audit_python_server_routes(
    content: str | None = None, *, repo_scope: Path | str = REPO_ROOT
) -> list[dict[str, Any]]:
    return _python_routes(_source(content, repo_scope, "server.py"))[0]


def audit_powershell_server_routes(
    content: str | None = None, *, repo_scope: Path | str = REPO_ROOT
) -> list[dict[str, Any]]:
    return _powershell_routes(_source(content, repo_scope, "server.ps1"))[0]


def summarize_route_sources(sources: dict[str, str]) -> dict[str, Any]:
    start = time.perf_counter()
    ordered_paths = [
        *(path for path in ("server.py", "server.ps1") if path in sources),
        *(path for path in sorted(sources) if path not in {"server.py", "server.ps1"}),
    ]
    reports = []
    for path in ordered_paths:
        lower = path.lower()
        if lower.endswith((".py", ".pyw")):
            reports.append(_python_routes(sources[path]))
        elif lower.endswith(".ps1"):
            reports.append(_powershell_routes(sources[path]))
    routes = [route for inventory, _, _ in reports for route in inventory]
    bindings = [binding for _, binding, _ in reports]
    complete = bool(reports) and all(recognized for _, _, recognized in reports)
    if False in bindings:
        host_bound = False
    else:
        host_bound = True if bindings and None not in bindings else None
    unprotected = sorted(
        {
            route["endpoint"]
            for route in routes
            if route["authorization_status"] == "missing"
        }
    )
    mismatches = sorted(
        {
            route["endpoint"]
            for route in routes
            if route["authorization_status"] == "classification_mismatch"
        }
    )
    findings = len(unprotected) + len(mismatches) + bindings.count(False)
    complete &= not any(route["authorization_status"] == "unknown" for route in routes)
    established = complete and host_bound is True
    return {
        "shield": "route_middleware_security_shield",
        "valid": False if findings else True if established else None,
        "status": "findings" if findings else "pass" if established else "unknown",
        "latency_ms": round((time.perf_counter() - start) * 1000, 3),
        "total_python_routes": sum(row["language"] == "python" for row in routes),
        "total_powershell_routes": sum(
            row["language"] == "powershell" for row in routes
        ),
        "mutating_python_endpoints": sum(
            row["is_mutating"] and row["language"] == "python" for row in routes
        ),
        "mutating_powershell_endpoints": sum(
            row["is_mutating"] and row["language"] == "powershell" for row in routes
        ),
        "localhost_isolation_enforced": host_bound,
        "unprotected_mutating_routes": unprotected if findings or established else None,
        "classification_mismatches": mismatches,
        "route_inventory_complete": complete,
        "finding_count": findings,
        "limitations": [
            "Only recognized source forms are checked. A route inventory alone does not prove authentication or live listener state.",
        ],
    }


def audit_backend_routes(*, repo_scope: Path | str = REPO_ROOT) -> dict[str, Any]:
    return summarize_route_sources(
        {
            path: content
            for path in ("server.py", "server.ps1")
            if (content := _source(None, repo_scope, path))
        }
    )


def main():
    print(json.dumps(audit_backend_routes(), indent=2))


if __name__ == "__main__":
    main()
