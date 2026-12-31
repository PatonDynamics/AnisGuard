"""Read-only native artifact analysis through the pinned local REA/Ghidra runtime."""

from __future__ import annotations

import ast
import hashlib
import hmac
import json
import operator
import os
import re
import selectors
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import time
import uuid
from collections import OrderedDict
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from threading import Event, Lock, RLock, Thread
from typing import Any

from anisguard.sourcelens import source_lens_elf as selected_elf
from anisguard.sourcelens import source_lens_preflight as protection
from anisguard.sourcelens import source_lens_providers as providers

REA_VERSION = "7.1.0"
GHIDRA_VERSION = "12.2"
MAX_INPUT_BYTES = 128 * 1024 * 1024
MAX_WIRE_BYTES = 10 * 1024 * 1024
MAX_RESPONSE_BYTES = 1024 * 1024
ENGINE_START_TIMEOUT = 45
IMPORT_TIMEOUT = 180
# Allow REA to report its own failure before the outer wire deadline cancels it.
PROVIDER_STARTUP_TIMEOUT = IMPORT_TIMEOUT - 10
QUERY_TIMEOUT = 30
IDLE_TIMEOUT = 15 * 60
ACTIVE = {
    "queued",
    "validating",
    "opening",
    "analyzing",
    "ready",
    "cancelling",
    "closing",
    "cleanup_pending",
}
FORMATS = {"elf": ".elf", "pe": ".exe", "mach-o": ".macho"}
ADDRESS = re.compile(
    r"(?:(?:[A-Za-z0-9._~-]|%[0-9a-fA-F]{2}){1,96}:)?0[xX][0-9a-fA-F]{1,17}\Z"
)
SHA256 = re.compile(r"[a-f0-9]{64}\Z")
SESSION_ID = re.compile(r"[a-f0-9]{32}\Z")
SELECTION_LIMIT = 250
FACET_LIMIT = 512
TEXT_LIMIT = 32768
FUNCTION_CACHE_ENTRIES = 8
EVIDENCE_ID = re.compile(r"ev_[a-f0-9]{64}\Z")

_C_NON_CODE = re.compile(
    r"""(?P<comment>//[^\r\n]*|/\*(?:[^*]|\*(?!/))*(?:\*/|\Z))|"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'""",
    re.DOTALL,
)
_GHIDRA_FLOW_WARNING = re.compile(
    r"\bWARNING:\s*(?:Could not recover jump\s*table|Treating indirect jump as call|"
    r"Bad instruction\s*-\s*Truncating control flow)",
    re.I,
)
_PSEUDOCODE_CUES = (
    (
        "halt_baddata",
        re.compile(r"\bhalt_baddata\s*\("),
        "Pseudocode contains a Ghidra-style bad-instruction stop marker.",
    ),
    (
        "unresolved_indirect_jump",
        re.compile(r"\bgoto\s+(?:\*|\(\s*\*)"),
        "An indirect jump destination remains unresolved.",
    ),
    (
        "unresolved_register",
        re.compile(r"\bunaff_[A-Za-z0-9_]+\b"),
        "Pseudocode contains a Ghidra-style unresolved register name.",
    ),
)
_EMPTY_BODY = re.compile(r"\)\s*\{\s*(?:return\s*;\s*)?\}\s*\Z")
_FLOW_CUES = {"halt_baddata", "unresolved_indirect_jump", "decompiler_flow_warning"}

_VERIFY_BYTES = 16384
_VERIFY_TOKENS = 1024
_VERIFY_ARGUMENTS = 6
_VERIFY_FUNCTIONS = 12
_VERIFY_FIELDS = 16
_C_TOKEN = re.compile(
    r"""(?P<skip>[ \t\r\n]+|//[^\r\n]*|/\*[^*]*(?:\*(?!/)[^*]*)*\*/)|"""
    r"""(?P<char>'[ -&(-~]')|"[ -!#-~]*"|[A-Za-z_][A-Za-z_0-9]*|0[xX][0-9a-fA-F]+|(?:0|[1-9][0-9]*)|"""
    r"""\+\+|--|->|==|!=|<=|>=|&&|\|\||[(){}\[\];,.!+*<>=-]"""
)
_C_IDENTIFIER = re.compile(r"[A-Za-z_][A-Za-z_0-9]*\Z")
_C_COMPILER_RESERVED = re.compile(r"^(?:__|_[A-Z])")
_C_COMPILER_EXTENSIONS = {"asm", "typeof", "typeof_unqual"}
_VERIFY_BINARY = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul}
_VERIFY_UNARY = {ast.UAdd: operator.pos, ast.USub: operator.neg}
_VERIFY_COMPARE = {
    ast.Lt: operator.lt,
    ast.LtE: operator.le,
    ast.Eq: operator.eq,
    ast.NotEq: operator.ne,
    ast.Gt: operator.gt,
    ast.GtE: operator.ge,
}
_VERIFY_EXPRESSIONS = {
    ast.Constant,
    ast.Name,
    ast.Load,
    ast.BinOp,
    ast.UnaryOp,
    ast.Compare,
    ast.Subscript,
    ast.Slice,
    ast.Attribute,
    ast.Call,
    ast.BoolOp,
    ast.And,
    ast.Or,
    ast.Not,
    *_VERIFY_BINARY,
    *_VERIFY_UNARY,
    *_VERIFY_COMPARE,
}
_VERIFY_BUILTINS = {"len": (len, (str, list, dict)), "ord": (ord, (str,))}
_VERIFY_COMPILER = Lock()
_NO_RETURN = object()


class _VerificationUnsupported(ValueError):
    """An operation could not be modeled in the bounded verifier."""


@dataclass
class _VerificationFunction:
    name: str
    arguments: list
    body: list
    record_fields: dict = field(default_factory=dict)

    def logical_arguments(self, *, c_integer):
        """A C integer buffer and its adjacent length share one review input."""
        if not c_integer:
            return self.arguments
        result, index = [], 0
        while index < len(self.arguments):
            argument = self.arguments[index]
            result.append(argument)
            index += 1
            if argument[1] != "list":
                continue
            if index >= len(self.arguments) or self.arguments[index][1] != "int":
                raise _VerificationUnsupported(
                    "A C int pointer requires an adjacent int length."
                )
            index += 1
        return result

    def sample_arguments(self, inputs, *, c_integer):
        if not c_integer:
            return inputs
        values = []
        for (_, kind), value in zip(self.logical_arguments(c_integer=True), inputs):
            values.append(value)
            if kind == "list":
                values.append(len(value))
        return values


def _verification_int(value):
    if type(value) is not int or not -(1 << 31) <= value < (1 << 31):
        raise _VerificationUnsupported(
            "A value is outside the signed 32-bit integer domain."
        )
    return value


def _c_verification_tokens(text):
    if any(marker in text for marker in ("\\", "??", "/*/")):
        raise _VerificationUnsupported(
            "C line splices and trigraphs are outside the verification subset."
        )
    tokens, offset = [], 0
    for match in _C_TOKEN.finditer(text):
        if match.start() != offset or len(tokens) >= _VERIFY_TOKENS:
            raise _VerificationUnsupported(
                "The C source uses unsupported tokens or exceeds the syntax limit."
            )
        offset = match.end()
        if not match.group("skip"):
            if match[0] in ("++", "--"):
                raise _VerificationUnsupported(
                    "C update operators are outside the verification subset."
                )
            token = match[0]
            # Compiler directives and extension identifiers are invalid even in
            # functions outside the selected helper closure.
            if _C_COMPILER_RESERVED.match(token) or token in _C_COMPILER_EXTENSIONS:
                raise _VerificationUnsupported(
                    "Compiler-reserved identifiers are outside the C verification subset."
                )
            tokens.append(token)
    if offset != len(text):
        raise _VerificationUnsupported("The C source uses unsupported tokens.")
    return tokens


class _CVerificationFunction:
    """Parse bounded C as inert expressions shared by the Python evaluator."""

    def __init__(self, tokens):
        self.tokens = tokens
        self.offset = 0
        self.names = set()
        self.structs = {}
        self.buffers = set()

    def peek(self):
        return self.tokens[self.offset] if self.offset < len(self.tokens) else None

    def take(self, expected=None):
        token = self.peek()
        if token is None or (expected is not None and token != expected):
            raise _VerificationUnsupported(
                f"Expected {expected or 'more supported C syntax'}."
            )
        self.offset += 1
        return token

    def accept(self, token):
        if self.peek() != token:
            return False
        self.take()
        return True

    def name(self):
        name = self.take()
        if not _C_IDENTIFIER.fullmatch(name):
            raise _VerificationUnsupported("Expected a C identifier.")
        return name

    def declare(self):
        name = self.name()
        if name in self.names:
            raise _VerificationUnsupported(
                "Repeated C identifiers are outside the verification subset."
            )
        self.names.add(name)
        return name

    def definition(self):
        self.take("struct")
        name = self.name()
        self.take("{")
        fields = []
        while self.peek() != "}":
            self.take("int")
            fields.append(self.name())
            self.take(";")
        self.take("}")
        self.take(";")
        if (
            not fields
            or len(fields) > _VERIFY_FIELDS
            or len(fields) != len(set(fields))
        ):
            raise _VerificationUnsupported(
                "C structs require up to 16 distinct int fields."
            )
        self.structs[name] = fields

    def argument(self):
        self.accept("const")
        scalar = self.take()
        if scalar == "struct":
            struct = self.name()
            self.accept("*")
            return "dict", self.structs.get(struct, ())
        if scalar == "int":
            return ("list" if self.accept("*") else "int"), ()
        if scalar == "char":
            self.take("*")
            return "str", ()
        raise _VerificationUnsupported("Unsupported C argument type.")

    def function(self):
        self.accept("static") or self.accept("extern")
        self.take("int")
        name = self.name()
        self.names = set()
        self.take("(")
        args, fields = [], {}
        if not self.accept("void") and self.peek() != ")":
            while True:
                kind, keys = self.argument()
                if self.peek() in {",", ")"}:
                    argument_name = f"argument_{len(args)}"
                else:
                    argument_name = self.declare()
                args.append((argument_name, kind))
                if kind == "dict":
                    fields[argument_name] = keys
                if not self.accept(","):
                    break
        self.take(")")
        if self.accept(";"):
            return _VerificationFunction(name, args, [], fields)
        self.names = {argument for argument, kind in args if kind == "int"}
        self.buffers = {argument for argument, kind in args if kind in {"str", "list"}}
        return _VerificationFunction(name, args, self.block(), fields)

    def parse(self):
        functions, declarations = {}, set()
        while self.peek() is not None:
            if self.peek() == "struct":
                self.definition()
                continue
            function = self.function()
            if function.body:
                if function.name in functions:
                    raise _VerificationUnsupported("The C file redefines a function.")
                functions[function.name] = function
            else:
                declarations.add(function.name)
        return functions, declarations

    def block(self, depth=0):
        if depth > 8:
            raise _VerificationUnsupported(
                "Branch nesting exceeds the verification limit."
            )
        if depth and self.peek() != "{":
            return [self.statement(depth)]
        statements = []
        self.take("{")
        while self.peek() != "}":
            statement = self.statement(depth)
            if statement is not None:
                statements.append(statement)
        self.take("}")
        return statements

    def statement(self, depth):
        if self.accept("return"):
            return ast.Return(value=self.expression(";"))
        if self.accept("if"):
            self.take("(")
            test = self.expression(")")
            body = self.block(depth + 1)
            alternative = self.block(depth + 1) if self.accept("else") else []
            return ast.If(test=test, body=body, orelse=alternative)
        if depth == 0 and self.accept("int"):
            name = self.declare()
            if self.accept(";"):
                return None
        else:
            name = self.name()
            if name not in self.names:
                raise _VerificationUnsupported(
                    "C assignment requires a declared local int."
                )
        self.take("=")
        return ast.Assign(targets=[ast.Name(id=name)], value=self.expression(";"))

    def expression(self, end):
        start, depth = self.offset, 0
        while self.peek() != end or depth:
            token = self.take()
            depth += int(token in {"(", "["}) - int(token in {")", "]"})
            if depth < 0 or token in {"{", "}", ";", "="}:
                raise _VerificationUnsupported("Unsupported C expression.")
        tokens = self.tokens[start : self.offset]
        self.take(end)
        if "!" in tokens:
            raise _VerificationUnsupported("Use explicit comparisons in C conditions.")
        translations = {"->": ".", "&&": "and", "||": "or"}
        unary_positions = {
            "",
            "(",
            "[",
            ",",
            "<",
            ">",
            "<=",
            ">=",
            "==",
            "!=",
            "+",
            "-",
            "&&",
            "||",
        }
        expression, index = [], 0
        while index < len(tokens):
            token = tokens[index]
            previous = tokens[index - 1] if index else ""
            if (
                token == "*"
                and previous in unary_positions
                and index + 1 < len(tokens)
                and tokens[index + 1] in self.buffers
            ):
                expression.append(tokens[index + 1] + "[0]")
                index += 2
                continue
            expression.append(
                str(ord(token[1]))
                if token.startswith("'")
                else translations.get(token, token)
            )
            index += 1
        return ast.parse(" ".join(expression), mode="eval").body


def _verification_annotation(node):
    if node is None:
        return "int"
    if isinstance(node, ast.Name) and node.id in {"int", "str", "list", "dict"}:
        return node.id
    if isinstance(node, ast.Subscript) and isinstance(node.value, ast.Name):
        if (
            node.value.id == "list"
            and isinstance(node.slice, ast.Name)
            and node.slice.id == "int"
        ):
            return "list"
        if node.value.id == "dict" and isinstance(node.slice, ast.Tuple):
            if [getattr(value, "id", None) for value in node.slice.elts] == [
                "str",
                "int",
            ]:
                return "dict"
    raise _VerificationUnsupported(
        "Use int, str, list[int] or dict[str, int] annotations."
    )


def _verification_python(data):
    filename = "<reviewed-component>"
    tree = compile(data, filename, "exec", ast.PyCF_ONLY_AST, dont_inherit=True)
    compile(data, filename, "exec", dont_inherit=True)
    functions, imports = {}, {}
    for node in tree.body:
        if isinstance(node, ast.Import):
            imports.update(
                (alias.asname or alias.name.split(".")[0], "module")
                for alias in node.names
            )
        elif isinstance(node, ast.ImportFrom) and all(
            alias.name != "*" for alias in node.names
        ):
            imports.update(
                (alias.asname or alias.name, "symbol") for alias in node.names
            )
        elif isinstance(node, ast.FunctionDef) and node.name not in functions:
            functions[node.name] = node
        elif not (
            isinstance(node, ast.Expr)
            and isinstance(node.value, ast.Constant)
            and isinstance(node.value.value, str)
        ):
            raise _VerificationUnsupported(
                "Select Python functions without executable module setup."
            )
    if functions.keys() & imports.keys():
        raise _VerificationUnsupported(
            "Imported names cannot shadow compared functions or helpers."
        )
    return functions, imports


def _python_verification_function(node):
    args = node.args
    if any(
        (
            node.decorator_list,
            args.posonlyargs,
            args.kwonlyargs,
            args.vararg,
            args.kwarg,
            args.defaults,
            getattr(node, "type_params", ()),
        )
    ):
        raise _VerificationUnsupported(
            "Use plain functions with fixed positional arguments."
        )
    if _verification_annotation(node.returns) != "int":
        raise _VerificationUnsupported("Both functions must return a signed integer.")
    body = node.body
    if (
        isinstance(body[0], ast.Expr)
        and isinstance(body[0].value, ast.Constant)
        and isinstance(body[0].value.value, str)
    ):
        body = body[1:]
    return _VerificationFunction(
        node.name,
        [
            (argument.arg, _verification_annotation(argument.annotation))
            for argument in args.args
        ],
        body,
    )


def _verification_shape(statements, expressions, depth=0):
    if depth > 8:
        raise _VerificationUnsupported("Branch nesting exceeds the verification limit.")
    shape = []
    for statement in statements:
        if isinstance(statement, ast.If):
            expressions.append(statement.test)
            shape.append(
                {
                    "if": [
                        _verification_shape(statement.body, expressions, depth + 1),
                        _verification_shape(statement.orelse, expressions, depth + 1),
                    ]
                }
            )
        elif isinstance(statement, ast.Return):
            expressions.append(statement.value)
            shape.append("return")
        elif (
            isinstance(statement, ast.Assign)
            and len(statement.targets) == 1
            and isinstance(statement.targets[0], ast.Name)
        ):
            expressions.append(statement.value)
            shape.append("assign")
        else:
            raise _VerificationUnsupported(
                "Only local assignments, branches and returns are supported."
            )
    return shape


def _verification_nodes(expressions):
    for expression in expressions:
        if expression is None:
            raise _VerificationUnsupported("The function must return an integer value.")
        for node in ast.walk(expression):
            if type(node) not in _VERIFY_EXPRESSIONS:
                raise _VerificationUnsupported(
                    "An expression falls outside the bounded verification subset."
                )
            if isinstance(node, ast.Constant):
                if type(node.value) is int:
                    _verification_int(node.value)
                elif type(node.value) is not str or len(node.value) > 64:
                    raise _VerificationUnsupported(
                        "Use signed integers and short string literals."
                    )
            if isinstance(node, ast.Compare) and len(node.ops) != 1:
                raise _VerificationUnsupported(
                    "Use explicit branches instead of chained comparisons."
                )
            yield node


class _VerificationProgram:
    def __init__(self, functions, externals, target, *, c_integer, recovered):
        self.functions = functions
        self.externals = externals
        self.c_integer = c_integer
        self.recovered = recovered
        self.closure = {}
        self.stubs = {}
        self.record_keys = set()
        self.nodes = 0
        self.compiler_source = None
        self.shape = self.include(target)

    def include(self, symbol, stack=()):
        if symbol in stack or len(stack) >= 8 or len(self.closure) >= _VERIFY_FUNCTIONS:
            raise _VerificationUnsupported(
                "The helper closure exceeds the non-recursive verification bound."
            )
        function = self.functions[symbol]
        if not self.c_integer:
            function = _python_verification_function(function)
        if len(function.arguments) > _VERIFY_ARGUMENTS:
            raise _VerificationUnsupported(
                "Verification supports up to six declared arguments per function."
            )
        expressions = []
        shape = _verification_shape(function.body, expressions)
        self.closure[symbol] = function
        for node in _verification_nodes(expressions):
            self.nodes += 1
            if self.nodes > _VERIFY_TOKENS:
                raise _VerificationUnsupported(
                    "The function and helper closure exceed the syntax limit."
                )
            if isinstance(node, ast.Call):
                self.include_call(node, (*stack, symbol))
            self.collect_record_keys(node)
        return shape

    def external_attribute(self, callee):
        if (
            not self.c_integer
            and isinstance(callee, ast.Attribute)
            and isinstance(callee.value, ast.Name)
        ):
            if self.externals.get(callee.value.id) == "module":
                return f"{callee.value.id}.{callee.attr}"
        return None

    def include_call(self, node, stack):
        callee = node.func
        dotted = self.external_attribute(callee)
        if dotted:
            self.add_stub(dotted)
            return
        if (
            isinstance(callee, ast.Attribute)
            and not self.c_integer
            and callee.attr in {"get", "startswith", "endswith"}
        ):
            return
        if not isinstance(callee, ast.Name):
            raise _VerificationUnsupported(
                "Use direct calls, imported symbols or supported data lookups."
            )
        symbol = callee.id
        if symbol in stack:
            raise _VerificationUnsupported(
                "Recursive helpers are outside the verification subset."
            )
        if symbol in self.functions:
            if symbol not in self.closure:
                self.include(symbol, stack)
        else:
            self.include_external_call(symbol)

    def include_external_call(self, symbol):
        if self.c_integer:
            if not self.recovered and symbol not in self.externals:
                raise _VerificationUnsupported(
                    f"Declare external C call {symbol} before comparison."
                )
            self.add_stub(symbol)
        elif self.externals.get(symbol) == "symbol":
            self.add_stub(symbol)
        elif symbol in self.externals or symbol not in _VERIFY_BUILTINS:
            raise _VerificationUnsupported(
                f"Import external Python call {symbol} before comparison."
            )

    def add_stub(self, symbol):
        if len(symbol) > 96 or any(
            not _C_IDENTIFIER.fullmatch(part) for part in symbol.split(".")
        ):
            raise _VerificationUnsupported(
                "The external symbol is outside the verification subset."
            )
        self.stubs.setdefault(
            symbol, {"symbol": symbol, "return_value": 0, "sampled_calls": 0}
        )

    def collect_record_keys(self, node):
        if isinstance(node, ast.Subscript):
            key = node.slice
        elif (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "get"
            and node.args
        ):
            key = node.args[0]
        else:
            return
        if isinstance(key, ast.Constant) and type(key.value) is str:
            self.record_keys.add(key.value)
            if len(self.record_keys) > _VERIFY_FIELDS:
                raise _VerificationUnsupported(
                    "A dict uses more than 16 distinct sampled keys."
                )

    def call(self, symbol, args, budget):
        budget[0] -= 1
        if budget[0] < 0:
            raise _VerificationUnsupported(
                "The sampled helper calls exceed the work limit."
            )
        if symbol in self.stubs:
            stub = self.stubs[symbol]
            stub["sampled_calls"] += 1
            return stub["return_value"]
        function = self.closure.get(symbol)
        if function is None:
            builtin, input_types = _VERIFY_BUILTINS[symbol]
            if len(args) != 1 or type(args[0]) not in input_types:
                raise _VerificationUnsupported(
                    "A pure builtin received an unsupported argument."
                )
            return builtin(args[0])
        types = {"int": int, "str": str, "list": list, "dict": dict}
        if len(function.arguments) != len(args) or any(
            type(value) is not types[kind]
            for (_, kind), value in zip(function.arguments, args)
        ):
            raise _VerificationUnsupported(
                "A helper received arguments outside its declared domain."
            )
        values = dict(zip((name for name, _ in function.arguments), args))
        return _verification_int(self.execute(function.body, values, budget))

    def execute(self, statements, values, budget):
        for statement in statements:
            if isinstance(statement, ast.Return):
                return self.expression(statement.value, values, budget)
            if isinstance(statement, ast.If):
                condition = self.expression(statement.test, values, budget)
                if self.c_integer:
                    _verification_int(condition)
                branch = statement.body if condition else statement.orelse
                result = self.execute(branch, values, budget)
                if result is not _NO_RETURN:
                    return result
            else:
                value = self.expression(statement.value, values, budget)
                values[statement.targets[0].id] = (
                    _verification_int(value) if self.c_integer else value
                )
        return _NO_RETURN

    def expression(self, node, values, budget):
        def evaluate(child):
            return self.expression(child, values, budget)

        if isinstance(node, ast.Constant):
            return node.value
        if isinstance(node, ast.Name):
            return values[node.id]
        if isinstance(node, (ast.BinOp, ast.UnaryOp, ast.Compare)):
            return self.scalar_operation(node, evaluate)
        if isinstance(node, ast.BoolOp):
            for child in node.values:
                value = evaluate(child)
                if self.c_integer:
                    value = int(bool(_verification_int(value)))
                if bool(value) != isinstance(node.op, ast.And):
                    return value
            return value
        if isinstance(node, ast.Call):
            return self.call_expression(node, evaluate, values, budget)
        return self.aggregate_expression(node, evaluate)

    def scalar_operation(self, node, evaluate):
        if isinstance(node, ast.BinOp):
            operation = _VERIFY_BINARY[type(node.op)]
            left = _verification_int(evaluate(node.left))
            right = _verification_int(evaluate(node.right))
            return _verification_int(operation(left, right))
        if isinstance(node, ast.UnaryOp):
            value = evaluate(node.operand)
            if isinstance(node.op, ast.Not):
                return not value
            return _verification_int(
                _VERIFY_UNARY[type(node.op)](_verification_int(value))
            )
        left, right = evaluate(node.left), evaluate(node.comparators[0])
        if self.c_integer:
            _verification_int(left)
            _verification_int(right)
        result = _VERIFY_COMPARE[type(node.ops[0])](left, right)
        return int(result) if self.c_integer else result

    def aggregate_expression(self, node, evaluate):
        if isinstance(node, ast.Slice):
            bounds = (node.lower, node.upper, node.step)
            return slice(
                *(evaluate(bound) if bound is not None else None for bound in bounds)
            )
        if isinstance(node, ast.Subscript):
            return self.subscript(evaluate(node.value), evaluate(node.slice))
        if isinstance(node, ast.Attribute) and self.c_integer:
            record = evaluate(node.value)
            if type(record) is dict:
                return record[node.attr]
        raise _VerificationUnsupported(
            "An expression could not be evaluated in the safe subset."
        )

    def call_expression(self, node, evaluate, values, budget):
        callee = node.func
        args = [evaluate(arg) for arg in node.args]
        if isinstance(callee, ast.Name):
            if callee.id in values:
                raise _VerificationUnsupported(
                    "A local variable shadows the called symbol."
                )
            return self.call(callee.id, args, budget)
        dotted = self.external_attribute(callee)
        if dotted:
            if callee.value.id in values:
                raise _VerificationUnsupported(
                    "A local variable shadows the imported module."
                )
            return self.call(dotted, args, budget)
        return self.lookup(evaluate(callee.value), callee.attr, args)

    @staticmethod
    def lookup(receiver, method, args):
        if method == "get" and type(receiver) is dict and len(args) in {1, 2}:
            return receiver.get(*args)
        if (
            method in {"startswith", "endswith"}
            and type(receiver) is str
            and len(args) == 1
        ):
            return getattr(str, method)(receiver, args[0])
        raise _VerificationUnsupported(
            "An expression could not be evaluated in the safe subset."
        )

    def subscript(self, collection, index):
        if not self.c_integer:
            return collection[index]
        index = _verification_int(index)
        if index < 0:
            raise _VerificationUnsupported(
                "A C index falls outside the sampled buffer."
            )
        if type(collection) is str:
            return 0 if index == len(collection) else ord(collection[index])
        if type(collection) is list:
            return collection[index]
        raise _VerificationUnsupported("Use C indexing only on a sampled buffer.")


def _compile_verification_c(tokens, declarations):
    compiler = shutil.which("cc", path=os.defpath)
    if compiler is None:
        return "compiler_unavailable"
    if not _VERIFY_COMPILER.acquire(blocking=False):
        return "compiler_busy"
    try:
        with tempfile.TemporaryDirectory(prefix="anisguard-source-check-") as directory:
            path = Path(directory) / "component.c"
            path.write_text(
                declarations + "\n" + " ".join(tokens) + "\n", encoding="ascii"
            )
            result = subprocess.run(
                [
                    compiler,
                    "-std=c11",
                    "-pedantic-errors",
                    "-fno-builtin",
                    "-c",
                    "component.c",
                    "-o",
                    "component.o",
                ],
                cwd=directory,
                env={"PATH": os.defpath, "LANG": "C", "TMPDIR": directory},
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                # Normally about 0.05 s, but a busy or slow machine can need seconds.
                timeout=10.0,
                check=False,
            )
            return "compiled" if result.returncode == 0 else "compile_failed"
    except (OSError, subprocess.TimeoutExpired):
        return "compile_unavailable"
    finally:
        _VERIFY_COMPILER.release()


def _verification_model(path, data, *, target=None, recovered=False):
    if len(data) > _VERIFY_BYTES:
        raise _VerificationUnsupported(
            "A source file exceeds the 16 KiB verification limit."
        )
    c_integer = not path.endswith(".py")
    if c_integer:
        tokens = _c_verification_tokens(data.decode("utf-8"))
        functions, externals = _CVerificationFunction(tokens).parse()
        # cc receives the complete normalized unit, so validate every body.
        # Only the selected function and its helpers enter the interpreter.
        for function in functions.values():
            expressions = []
            _verification_shape(function.body, expressions)
            for node in _verification_nodes(expressions):
                if isinstance(node, ast.Call) and not isinstance(node.func, ast.Name):
                    raise _VerificationUnsupported(
                        "C verification allows only direct calls."
                    )
    else:
        functions, externals = _verification_python(data)
    if target not in functions:
        if len(functions) != 1:
            raise _VerificationUnsupported(
                "The reviewed file has no unique comparison function."
            )
        target = next(iter(functions))
    program = _VerificationProgram(
        functions, externals, target, c_integer=c_integer, recovered=recovered
    )
    function = program.closure[target]
    logical = function.logical_arguments(c_integer=c_integer)
    if c_integer:
        # Syntax-check the reviewed declarations and approved grammar. Recover
        # missing declarations for the compiler only; no mock is linked or run.
        declarations = " ".join(
            f"extern int {symbol}();"
            for symbol in sorted(program.stubs.keys() - set(externals))
        )
        program.compiler_source = (tokens, declarations)
    return (
        {
            "path": path,
            "language": "c" if c_integer else "python",
            "signature": {
                "symbol": target,
                "arguments": [name for name, _ in function.arguments],
                "argument_types": [kind for _, kind in function.arguments],
                "logical_argument_types": [kind for _, kind in logical],
                "verification_domain": (
                    "signed_32_bit_integers"
                    if all(kind == "int" for _, kind in logical)
                    else "bounded_strings_integer_buffers_and_records"
                ),
            },
            "control_flow_blocks": program.shape,
            "included_helpers": sorted(program.closure.keys() - {target}),
            "compiler": "not_checked" if c_integer else "compiled",
            "compiler_input": "normalized_c_tokens"
            if c_integer
            else "exact_python_bytes",
        },
        program,
        function,
    )


def _verification_samples(kind, fields):
    if kind == "int":
        return [0, 1, -1, 2, -2, 7, -7, 13, -13]
    if kind == "str":
        return ["", "A", "a", "AB", "az", "0", "hello", "world", " long text "]
    if kind == "list":
        return [
            [],
            [0],
            [1],
            [-1],
            [2, -3],
            [-2, 3],
            [0, 7, -1],
            [13, -13],
            [2, -2, 2, 0],
        ]
    return [
        {field: value for field in fields} for value in (0, 1, -1, 2, -2, 7, -7)
    ] + [
        {field: index + 1 for index, field in enumerate(fields)},
        {field: -index - 1 for index, field in enumerate(fields)},
    ]


def _verification_vectors(domain, reference, candidate):
    if not domain:
        return [()]
    keys = reference[1].record_keys | candidate[1].record_keys
    record_fields = [set(keys) for _ in domain]
    for _, program, function in (reference, candidate):
        for index, (name, kind) in enumerate(
            function.logical_arguments(c_integer=program.c_integer)
        ):
            if kind == "dict":
                record_fields[index].update(function.record_fields.get(name, ()))
    if any(len(fields) > _VERIFY_FIELDS for fields in record_fields):
        raise _VerificationUnsupported(
            "A comparison record exceeds the 16-field limit."
        )
    choices = [
        _verification_samples(kind, sorted(fields))
        for kind, fields in zip(domain, record_fields)
    ]
    samples = list(zip(*[values[:7] for values in choices]))
    baseline = samples[0]
    for index, values in enumerate(choices):
        for value in values[-2:]:
            samples.append(baseline[:index] + (value,) + baseline[index + 1 :])
    return samples


def _sample_verification_model(model, inputs):
    _, program, function = model
    args = function.sample_arguments(inputs, c_integer=program.c_integer)
    return program.call(function.name, args, [128])


def _compare_verification_models(reference, candidate, report):
    left, left_program, _ = reference
    right, right_program, _ = candidate
    # Both exact models are validated before any native compiler invocation.
    for metadata, program in ((left, left_program), (right, right_program)):
        if program.compiler_source is not None:
            metadata["compiler"] = _compile_verification_c(*program.compiler_source)
    report.update(reference=left, component=right)
    left_signature, right_signature = (item["signature"] for item in (left, right))
    left_types = left_signature["logical_argument_types"]
    right_types = right_signature["logical_argument_types"]
    report["signature_match"] = (
        left_types == right_types
        and left_signature["symbol"] == right_signature["symbol"]
    )
    report["control_flow_match"] = (
        left["control_flow_blocks"] == right["control_flow_blocks"]
    )
    stubs = {
        side: [program.stubs[symbol] for symbol in sorted(program.stubs)]
        for side, program in (("reference", left_program), ("component", right_program))
    }
    report["stubs"] = stubs
    if any(item["compiler"] != "compiled" for item in (left, right)):
        return {
            **report,
            "status": "unavailable",
            "reason": "Compilation could not be confirmed for both reviewed functions.",
        }
    if left_types != right_types:
        return {
            **report,
            "status": "differences",
            "reason": "The functions have different sampled input types or argument counts.",
        }
    report["verification_mode"] = (
        "with_deterministic_stubs" if any(stubs.values()) else "direct"
    )
    for inputs in _verification_vectors(left_types, reference, candidate):
        expected = _sample_verification_model(reference, inputs)
        actual = _sample_verification_model(candidate, inputs)
        report["vectors"].append(
            {
                "inputs": list(inputs),
                "reference": expected,
                "component": actual,
                "match": expected == actual,
            }
        )
    matches = (
        report["signature_match"]
        and report["control_flow_match"]
        and all(row["match"] for row in report["vectors"])
    )
    if matches and report["verification_mode"] == "with_deterministic_stubs":
        reason = "Signature, control-flow blocks and sampled outputs agree under the listed mock returns."
    elif matches:
        reason = "Signature, control-flow blocks and sampled outputs agree."
    else:
        reason = "Review the structural or sampled output differences."
    return {
        **report,
        "status": "matched_sampled_behavior" if matches else "differences",
        "reason": reason,
    }


def _verification_archive(repo, reuse, preview, contents, workspace, bundle_sha256):
    if not isinstance(bundle_sha256, str) or not SHA256.fullmatch(bundle_sha256):
        raise ValueError("Choose the exact SHA-256 returned by this component export.")
    name = f"component-{preview['preview_id']}.zip"
    expected = reuse._archive(preview, contents)
    with reuse._workspace_directory(repo) as root:
        if reuse._workspace_identity(repo, root) != workspace:
            raise ValueError("The workspace changed during verification. Review again.")
        try:
            with reuse._folder(root, reuse.RECOVERY) as directory:
                info = os.fstat(directory)
                if info.st_uid != os.geteuid() or stat.S_IMODE(info.st_mode) & 0o077:
                    raise ValueError(
                        "The export directory must be private and user-owned."
                    )
                actual, mode = reuse._read_regular(
                    directory, name, len(expected), selected=True
                )
        except OSError:
            raise ValueError("The reviewed private export is unavailable.") from None
    if (
        mode != 0o600
        or actual != expected
        or hashlib.sha256(actual).hexdigest() != bundle_sha256
    ):
        raise ValueError(
            "The saved ZIP differs from the reviewed export. Review its provenance again."
        )
    return "/".join((*reuse.RECOVERY, name))


def verify_export(repo, review, preview_id, *, recovered=None, bundle_sha256=None):
    """Compare one exact reviewed component to its scoped recovered function."""
    from anisguard.sourcelens import source_lens_reuse as reuse

    if not isinstance(preview_id, str) or not SHA256.fullmatch(preview_id):
        raise ValueError("Choose an exact reuse preview before verification.")
    preview, contents, workspace = reuse._preview(repo, review, recovered)
    if not hmac.compare_digest(preview["preview_id"], preview_id):
        raise ValueError(
            "The review or selected files changed. Create a fresh preview."
        )
    if not preview["export_allowed"]:
        raise ValueError(preview["reason"])
    verification = {
        "schema_version": 1,
        "preview_id": preview_id,
        "evidence": "reviewed_files",
        "native_runner_executed": False,
        "vectors": [],
        "verification_mode": None,
        "stubs": {"reference": [], "component": []},
        "limitation": (
            "This check compares bounded sampled inputs and integer returns by interpreting supported code. "
            "It cannot establish equivalence for untested inputs, native behavior, or the real behavior of mocked calls."
        ),
    }
    if bundle_sha256 is not None:
        bundle = _verification_archive(
            repo, reuse, preview, contents, workspace, bundle_sha256
        )
        verification.update(
            evidence="verified_private_zip", bundle=bundle, bundle_sha256=bundle_sha256
        )
    return _verify_reviewed_component(preview, contents, verification)


def _verify_reviewed_component(preview, contents, report):
    from anisguard.sourcelens import source_lens_reuse as reuse

    analysis = preview.get("analysis")
    if analysis is None:
        return {
            **report,
            "status": "unsupported",
            "reason": "Select a recovered function to provide the comparison reference.",
        }
    report["artifact_sha256"] = analysis["artifact"]["sha256"]
    report["evidence_id"] = analysis["evidence_id"]
    try:
        reference = _verification_model(
            reuse.RECOVERED_MEMBER,
            contents["decompiled", reuse.RECOVERED_MEMBER],
            recovered=True,
        )
        report["reference"] = reference[0]
        selected = [
            path
            for role, path in contents
            if role == "source" and Path(path).suffix in {".c", ".py"}
        ]
        if len(selected) != 1:
            raise _VerificationUnsupported(
                "Review exactly one C or Python source file alongside the recovered function for comparison."
            )
        candidate = _verification_model(
            selected[0],
            contents["source", selected[0]],
            target=reference[0]["signature"]["symbol"],
        )
        return _compare_verification_models(reference, candidate, report)
    except _VerificationUnsupported as error:
        return {**report, "status": "unsupported", "reason": str(error)}
    except (
        SyntaxError,
        UnicodeError,
        RecursionError,
        KeyError,
        IndexError,
        TypeError,
        ValueError,
    ):
        return {
            **report,
            "status": "unsupported",
            "reason": "A function used unsupported syntax, an unavailable value or an out-of-bounds access.",
        }


class WorkbenchError(ValueError):
    def __init__(self, code: str, message: str, status: int = 400):
        super().__init__(message)
        self.code = code
        self.status = status


class _Cancelled(Exception):
    pass


def _protocol_error() -> WorkbenchError:
    return WorkbenchError(
        "engine_protocol", "REA returned an unexpected response.", 502
    )


def _engine_lost() -> WorkbenchError:
    return WorkbenchError(
        "engine_disconnected",
        "REA disconnected. Reopen the artifact to start a new analysis.",
        502,
    )


def _object(value: Any) -> dict:
    if not isinstance(value, dict):
        raise _protocol_error()
    return value


def _rows(value: Any) -> list:
    if not isinstance(value, list):
        raise _protocol_error()
    return value


def _stamp(info: os.stat_result) -> tuple:
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


def _target_format(fd: int, size: int) -> str:
    header = os.pread(fd, 64, 0)
    if len(header) >= 52 and header[:4] == b"\x7fELF" and header[4] in (1, 2):
        if (
            header[5] in (1, 2)
            and header[6] == 1
            and (header[4] == 1 or len(header) >= 64)
        ):
            byte_order = "little" if header[5] == 1 else "big"
            if int.from_bytes(header[16:18], byte_order) in (1, 2, 3):
                return "elf"
    if _native_pe_header(fd, size, header):
        return "pe"
    # Fat Mach-O, archives and headerless inputs need a separate workflow.
    if len(header) >= 28 and header[:4] in {
        b"\xfe\xed\xfa\xce",
        b"\xce\xfa\xed\xfe",
        b"\xfe\xed\xfa\xcf",
        b"\xcf\xfa\xed\xfe",
    }:
        order = "little" if header[0] in (0xCE, 0xCF) else "big"
        if int.from_bytes(header[12:16], order) in (1, 2, 6, 8):
            return "mach-o"
    raise WorkbenchError(
        "unsupported_format", "Select a native ELF, PE or thin Mach-O binary.", 415
    )


def _native_pe_header(fd, size, header):
    if len(header) == 64 and header[:2] == b"MZ":
        offset = int.from_bytes(header[60:64], "little")
        if 64 <= offset <= size - 26:
            pe = os.pread(fd, 264, offset)
            optional_size = int.from_bytes(pe[20:22], "little")
            magic = pe[24:26]
            if pe[:4] == b"PE\0\0" and magic in (b"\x0b\x01", b"\x0b\x02"):
                data_directory = 96 if magic == b"\x0b\x01" else 112
                cli = 24 + data_directory + 14 * 8
                if (
                    offset + 24 + optional_size <= size
                    and optional_size >= data_directory
                ):
                    directory_count = int.from_bytes(
                        pe[20 + data_directory : 24 + data_directory], "little"
                    )
                    if (
                        directory_count > 14
                        and len(pe) >= cli + 8
                        and any(pe[cli : cli + 8])
                    ):
                        raise WorkbenchError(
                            "unsupported_format",
                            "Managed .NET binaries require a separate analysis engine.",
                            415,
                        )
                    return True
    return False


class _ReaWire:
    """One bounded JSON-lines MCP connection to a fixed child process."""

    def __init__(self, launcher: Path, scratch: Path, env: dict[str, str]):
        self.process = subprocess.Popen(
            [str(launcher), "rea", "--mcp"],
            cwd=scratch,
            env=env,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        self.scratch = scratch
        self.buffer = bytearray()
        self.next_id = 0
        self.retired: set[int] = set()
        self.usable = True
        self.request_fd = self.process.stdin.fileno()
        self.response_fd = self.process.stdout.fileno()
        os.set_blocking(self.request_fd, False)
        os.set_blocking(self.response_fd, False)

    def _write(self, message: dict) -> None:
        try:
            data = (
                json.dumps(
                    {"jsonrpc": "2.0", **message}, separators=(",", ":")
                ).encode()
                + b"\n"
            )
            if len(data) > 4096 or os.write(self.request_fd, data) != len(data):
                raise _protocol_error()
        except OSError as exc:
            self.usable = False
            raise _engine_lost() from exc

    def _cancel(self, request_id: int) -> None:
        self.retired.add(request_id)
        self._write(
            {"method": "notifications/cancelled", "params": {"requestId": request_id}}
        )

    def _line(
        self,
        reader: selectors.BaseSelector,
        deadline: float,
        cancel: Event,
        budget: int,
    ) -> bytes | None:
        scan_from = 0
        while not cancel.is_set() and time.monotonic() < deadline:
            end = self.buffer.find(b"\n", scan_from)
            if 0 <= end < budget:
                line = bytes(self.buffer[:end])
                del self.buffer[: end + 1]
                return line
            if len(self.buffer) >= budget:
                self.usable = False
                raise WorkbenchError(
                    "response_limit", "REA exceeded the workbench response limit.", 502
                )
            scan_from = len(self.buffer)
            if reader.select(min(0.2, max(0, deadline - time.monotonic()))):
                try:
                    chunk = os.read(self.response_fd, min(65536, budget - scan_from))
                except BlockingIOError:
                    continue
                except OSError as exc:
                    self.usable = False
                    raise _engine_lost() from exc
                if not chunk:
                    self.usable = False
                    raise _engine_lost()
                self.buffer.extend(chunk)
        return None

    def request(
        self, method: str, params: dict, timeout: float, cancel: Event, progress=None
    ) -> dict:
        if cancel.is_set():
            raise _Cancelled()
        self.next_id += 1
        request_id = self.next_id
        if progress is not None:
            params = {**params, "_meta": {"progressToken": request_id}}
        self._write({"id": request_id, "method": method, "params": params})
        deadline = time.monotonic() + timeout
        budget = MAX_WIRE_BYTES
        with selectors.DefaultSelector() as reader:
            reader.register(self.response_fd, selectors.EVENT_READ)
            for _ in range(256):
                line = self._line(reader, deadline, cancel, budget)
                if line is None:
                    self._response_timeout(request_id, cancel)
                budget -= len(line) + 1
                try:
                    message = _object(json.loads(line))
                except (ValueError, UnicodeError, RecursionError) as exc:
                    self.usable = False
                    raise _protocol_error() from exc
                if message.get("jsonrpc") != "2.0":
                    break
                reply_id = message.get("id")
                if type(reply_id) is int and reply_id == request_id:
                    if "error" in message:
                        raise _protocol_error()
                    return _object(message.get("result"))
                if not self._consume_auxiliary_response(
                    message, reply_id, request_id, progress
                ):
                    break
        self.usable = False
        raise _protocol_error()

    def _response_timeout(self, request_id, cancel):
        self._cancel(request_id)
        if cancel.is_set():
            raise _Cancelled()
        raise WorkbenchError(
            "engine_timeout",
            "REA/Ghidra exceeded the analysis time limit.",
            504,
        )

    def _consume_auxiliary_response(self, message, reply_id, request_id, progress):
        if type(reply_id) is int and reply_id in self.retired:
            self.retired.discard(reply_id)
            return True
        if "id" not in message and isinstance(message.get("method"), str):
            if progress is not None and message["method"] == "notifications/progress":
                note = _object(message.get("params"))
                if note.get("progressToken") == request_id:
                    progress(note.get("message"))
            return True
        return False

    def initialize(self, cancel: Event) -> None:
        result = self.request(
            "initialize",
            {
                "protocolVersion": "2024-11-05",
                "capabilities": {},
                "clientInfo": {"name": "anisguard-source-lens", "version": "1"},
            },
            ENGINE_START_TIMEOUT,
            cancel,
        )
        if result.get("protocolVersion") != "2024-11-05" or result.get(
            "serverInfo"
        ) != {
            "name": "rea",
            "version": REA_VERSION,
        }:
            raise WorkbenchError(
                "engine_version", f"The workbench requires REA {REA_VERSION}.", 503
            )
        self._write({"method": "notifications/initialized"})

    def call(
        self, operation: str, args: dict, timeout: float, cancel: Event, progress=None
    ) -> dict:
        reply = self.request(
            "tools/call",
            {"name": operation, "arguments": args},
            timeout,
            cancel,
            progress,
        )
        if reply.get("isError") is True:
            try:
                error = json.loads(reply["content"][0]["text"])["error"]
                code = error.get("code")
            except (
                IndexError,
                KeyError,
                TypeError,
                AttributeError,
                ValueError,
                RecursionError,
            ):
                raise _protocol_error() from None
            if code in {"resource_constraint", "analysis_resource_constraint"}:
                raise WorkbenchError(
                    "response_limit",
                    "REA reported that this analysis exceeds its resource limits.",
                    502,
                )
            if code == "provider_timeout":
                raise WorkbenchError(
                    "engine_timeout",
                    "REA/Ghidra exceeded the analysis time limit.",
                    504,
                )
            raise WorkbenchError(
                "engine_analysis",
                f"REA/Ghidra could not complete {operation.replace('_', ' ')}.",
                422,
            )
        return _object(reply.get("structuredContent"))

    def stop(self) -> bool:
        if self.usable and self.process.poll() is None:
            try:
                reply = self.call("close_binary", {}, 12, Event())
                if "result" not in reply or reply["result"] is not None:
                    raise _protocol_error()
            except (WorkbenchError, OSError):
                pass
        # Retry may run after the OS has reassigned these descriptor numbers.
        self.usable = False
        self.process.stdin.close()
        try:
            self.process.wait(timeout=2)
        except subprocess.TimeoutExpired:
            self._stop_group()
        finally:
            self.process.stdout.close()
        return self._stop_detached_provider()

    def _stop_group(self) -> None:
        # REA is a direct, unreaped child and the leader of its own process group.
        for sig in (signal.SIGTERM, signal.SIGKILL):
            try:
                os.killpg(self.process.pid, sig)
            except ProcessLookupError:
                pass
            try:
                self.process.wait(timeout=2)
                return
            except subprocess.TimeoutExpired:
                continue

    def _stop_detached_provider(self) -> bool:
        # Ghidra starts a distinct process group. Match the unguessable private
        # runtime directory through pidfds before signalling a detached process.
        return _stop_private_processes(self.scratch) and self.process.poll() is not None


def _stop_private_processes(scratch: Path, *, selected: bool = False) -> bool:
    marker = os.fsencode(scratch) + b"/"
    confirmed = True
    with os.scandir("/proc") as entries:
        for entry in entries:
            if not entry.name.isdecimal():
                continue
            try:
                fd = os.pidfd_open(int(entry.name))
            except (ProcessLookupError, PermissionError):
                continue
            matched = False
            try:
                matched = _owns_provider(Path(entry.path), marker, selected)
                if matched:
                    signal.pidfd_send_signal(fd, signal.SIGKILL)
                    with selectors.DefaultSelector() as reader:
                        reader.register(fd, selectors.EVENT_READ)
                        if not reader.select(2):
                            confirmed = False
            except (FileNotFoundError, ProcessLookupError):
                continue
            except PermissionError:
                if matched:
                    confirmed = False
            finally:
                os.close(fd)
    return confirmed


def _owns_provider(process: Path, marker: bytes, selected: bool = False) -> bool:
    with (process / "environ").open("rb") as stream:
        environment = stream.read(65536).split(b"\0")
    if selected:
        return b"HOME=" + marker + b"home" in environment and (
            b"TMPDIR=" + marker + b"tmp" in environment
        )
    for item in environment:
        if item.startswith(b"HOME=" + marker + b"rea-ghidra-") and item.endswith(
            b"/home"
        ):
            runtime = item[5:-5]
            return b"TMPDIR=" + runtime + b"/tmp" in environment
    return False


@dataclass
class _Session:
    id: str
    generation: int
    path: str
    expected_sha: str | None
    symbol: str | None = None
    started: float = field(default_factory=time.monotonic)
    settled: float | None = None
    status: str = "queued"
    phase: str = "queued"
    message: str = "Waiting to validate the artifact."
    error: dict | None = None
    artifact: dict | None = None
    preflight: dict | None = None
    engine: dict | None = None
    source_stamp: tuple | None = None
    scratch: Path | None = None
    scratch_identity: tuple | None = None
    wire: _ReaWire | None = None
    cancel: Event = field(default_factory=Event)
    finished: Event = field(default_factory=Event)
    access: Event = field(default_factory=Event)
    operation: Lock = field(default_factory=Lock)
    inventory: dict = field(default_factory=dict)
    selected_result: dict | None = None
    function_evidence: OrderedDict[str, str] = field(default_factory=OrderedDict)


class SourceLensWorkbench:
    def __init__(self, repo_root: str | Path):
        self.repo = Path(repo_root).resolve(strict=True)
        root = self.repo.stat()
        self.root_identity = (root.st_dev, root.st_ino)
        from anisguard.paths import REPO_ROOT

        self.runtime = REPO_ROOT / "tools/source-lens/engines/rea"
        self.launcher = REPO_ROOT / "scripts/source-lens.sh"
        self.ghidra = self.runtime / f".runtime/ghidra_{GHIDRA_VERSION}_PUBLIC"
        self.java = self.runtime / ".runtime/jdk-25"
        self.selected_script = self.runtime.parents[1] / "scripts" / selected_elf.SCRIPT
        self.provider_runtime = self.launcher.parents[1] / providers.RUNTIME_DIRECTORY
        self.lock = RLock()
        self.sessions: dict[str, _Session] = {}
        self.generation = 0

    def availability(self) -> dict:
        native = (
            sys.platform == "linux"
            and hasattr(os, "pidfd_open")
            and hasattr(signal, "pidfd_send_signal")
            and os.access(self.ghidra / "support/analyzeHeadless", os.X_OK)
            and os.access(self.java / "bin/javac", os.X_OK)
        )
        available = (
            native
            and shutil.which("node", path=os.defpath) is not None
            and (self.runtime / "node_modules/rea-agents/scripts/rea.mjs").is_file()
            and os.access(self.launcher, os.X_OK)
        )
        return {
            "available": available,
            "status": "configured" if available else "unavailable",
            "message": "The local pinned runtime is present."
            if available
            else "The workbench requires Linux and the local "
            f"REA {REA_VERSION}, Ghidra {GHIDRA_VERSION} and JDK 25 runtime.",
            "engine": {"rea": REA_VERSION, "ghidra": GHIDRA_VERSION},
            "formats": list(FORMATS),
            "max_input_bytes": MAX_INPUT_BYTES,
            "preflight": {
                "available": sys.platform == "linux",
                "max_sample_bytes": protection.SAMPLE_LIMIT,
            },
            "optional_providers": providers.catalogue(self.provider_runtime),
            "selected_function": {
                "available": native and self.selected_script.is_file(),
                "max_symbol_bytes": selected_elf.SYMBOL_LIMIT,
                "max_extent_bytes": selected_elf.EXTENT_LIMIT,
            },
        }

    def has_active_sessions(self) -> bool:
        with self.lock:
            return any(s.status in ACTIVE for s in self.sessions.values())

    def scope_current(self) -> bool:
        try:
            root = self.repo.lstat()
            return (root.st_dev, root.st_ino) == self.root_identity
        except OSError:
            return False

    def active_session(self) -> dict | None:
        with self.lock:
            for session in self.sessions.values():
                if session.status in ACTIVE:
                    return self.status(session.id, session.generation)
            return None

    def open(
        self, path: str, expected_sha256: str | None = None, symbol: str | None = None
    ) -> dict:
        path = self._relative(path)
        if expected_sha256 is not None and (
            not isinstance(expected_sha256, str)
            or not SHA256.fullmatch(expected_sha256)
        ):
            raise WorkbenchError(
                "invalid_sha256", "Provide a lowercase SHA-256 digest."
            )
        if symbol is not None and (
            not isinstance(symbol, str)
            or not 1 <= len(symbol) <= selected_elf.SYMBOL_LIMIT
            or not symbol.isascii()
            or not symbol.isprintable()
        ):
            raise WorkbenchError(
                "invalid_symbol",
                "Provide an exact ELF symbol of 1 to 512 printable ASCII characters.",
            )
        availability = self.availability()
        if symbol is not None:
            if not availability.get("selected_function", {}).get("available"):
                raise WorkbenchError(
                    "engine_unavailable",
                    "Selected functions require local Ghidra and JDK on Linux.",
                    503,
                )
        elif not availability["available"]:
            raise WorkbenchError("engine_unavailable", availability["message"], 503)
        with self.lock:
            if self.has_active_sessions():
                raise WorkbenchError(
                    "session_active",
                    "Close the current Source Lens artifact before opening another.",
                    409,
                )
            while len(self.sessions) >= 8:
                del self.sessions[next(iter(self.sessions))]
            self.generation += 1
            session = _Session(
                uuid.uuid4().hex, self.generation, path, expected_sha256, symbol
            )
            self.sessions[session.id] = session
            Thread(
                target=self._import,
                args=(session,),
                daemon=True,
                name="source-lens-import",
            ).start()
            return self._snapshot(session)

    def status(self, session_id: str, generation: int) -> dict:
        session = self._get(session_id, generation)
        with self.lock:
            if session.status == "ready":
                try:
                    self._assert_original(session)
                    if (
                        session.wire is not None
                        and session.wire.process.poll() is not None
                    ):
                        raise _engine_lost()
                except WorkbenchError as error:
                    self._start_close(session, error)
            return self._snapshot(session)

    def close(self, session_id: str, generation: int) -> dict:
        session = self._get(session_id, generation)
        with self.lock:
            if session.status in {"ready", "cleanup_pending"}:
                self._start_close(session)
            elif session.status in {"queued", "validating", "opening", "analyzing"}:
                self._set(
                    session,
                    "cancelling",
                    "Stopping analysis and removing private scratch files.",
                )
                session.cancel.set()
            return self._snapshot(session)

    def shutdown(self) -> None:
        with self.lock:
            sessions = [
                session
                for session in self.sessions.values()
                if session.status in ACTIVE
            ]
        for session in sessions:
            self.close(session.id, session.generation)
        for session in sessions:
            if session.finished.wait(20) and session.status == "cleanup_pending":
                self.close(session.id, session.generation)
                session.finished.wait(20)

    def _get(self, session_id: str, generation: int) -> _Session:
        if (
            not isinstance(session_id, str)
            or not SESSION_ID.fullmatch(session_id)
            or type(generation) is not int
        ):
            raise WorkbenchError(
                "invalid_session", "Provide the Source Lens session ID and generation."
            )
        with self.lock:
            session = self.sessions.get(session_id)
            if session is None or session.generation != generation:
                raise WorkbenchError(
                    "stale_session",
                    "That Source Lens session has expired. Reopen the artifact.",
                    404,
                )
            return session

    def _snapshot(self, session: _Session) -> dict:
        return {
            **self._identity(session),
            "status": session.status,
            "phase": session.phase,
            "message": session.message,
            "preflight": session.preflight,
            "error": dict(session.error) if session.error else None,
            "elapsed_ms": int(
                ((session.settled or time.monotonic()) - session.started) * 1000
            ),
        }

    def _identity(self, session: _Session) -> dict:
        identity = {
            "session_id": session.id,
            "generation": session.generation,
            "artifact": dict(session.artifact)
            if session.artifact is not None
            else None,
            "engine": dict(session.engine) if session.engine is not None else None,
        }
        if session.symbol is not None:
            identity.update(analysis_scope="selected_function", symbol=session.symbol)
        return identity

    def _set(
        self,
        session: _Session,
        status: str,
        message: str,
        error: WorkbenchError | None = None,
    ) -> None:
        with self.lock:
            session.status = session.phase = status
            session.message = message
            session.error = (
                {"code": error.code, "message": str(error)} if error else None
            )
            session.settled = (
                time.monotonic() if status == "ready" or status not in ACTIVE else None
            )

    def _advance(self, session: _Session, status: str, message: str) -> None:
        with self.lock:
            if session.cancel.is_set():
                raise _Cancelled()
            self._set(session, status, message)

    def _relative(self, path: str) -> str:
        if (
            not isinstance(path, str)
            or not path
            or len(path.encode("utf-8", errors="replace")) > 4096
        ):
            raise WorkbenchError(
                "invalid_path", "Provide a file path in the current repository."
            )
        if any(
            ord(char) < 32 or char == "\\" or 0xD800 <= ord(char) <= 0xDFFF
            for char in path
        ):
            raise WorkbenchError(
                "invalid_path", "The artifact path contains unsupported characters."
            )
        parts = path.split("/")
        if path.startswith("/"):
            prefix = self.repo.parts[1:]
            if tuple(parts[1 : 1 + len(prefix)]) != prefix:
                raise WorkbenchError(
                    "outside_scope",
                    "The artifact must be inside the current repository.",
                    403,
                )
            parts = parts[1 + len(prefix) :]
        if not parts or any(part in {"", ".", "..", ".git"} for part in parts):
            raise WorkbenchError(
                "invalid_path", "Use an exact file path within the current repository."
            )
        return "/".join(parts)

    def _open_source(self, path: str) -> tuple[int, os.stat_result]:
        directory_flags = os.O_PATH | os.O_DIRECTORY | os.O_NOFOLLOW
        fd = entry = -1
        try:
            fd = os.open(self.repo, directory_flags)
            root = os.fstat(fd)
            if (root.st_dev, root.st_ino) != self.root_identity:
                raise WorkbenchError(
                    "scope_changed",
                    "The repository root changed. Restart the workbench.",
                    409,
                )
            *dirs, name = PurePosixPath(path).parts
            for component in dirs:
                nested = os.open(component, directory_flags, dir_fd=fd)
                os.close(fd)
                fd = nested
            entry = os.open(name, os.O_PATH | os.O_NOFOLLOW, dir_fd=fd)
            info = os.fstat(entry)
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                raise WorkbenchError(
                    "invalid_target",
                    "Select a regular artifact file with no symbolic or hard links.",
                    422,
                )
            return os.open(f"/proc/self/fd/{entry}", os.O_RDONLY), info
        except OSError as exc:
            raise WorkbenchError(
                "invalid_target",
                "The artifact could not be opened in this repository "
                "without following links.",
                422,
            ) from exc
        finally:
            if fd >= 0:
                os.close(fd)
            if entry >= 0:
                os.close(entry)

    def _assert_original(self, session: _Session) -> None:
        try:
            fd, info = self._open_source(session.path)
        except WorkbenchError as exc:
            raise WorkbenchError(
                "artifact_changed",
                "The original artifact moved or changed. Reopen it to continue.",
                409,
            ) from exc
        os.close(fd)
        if _stamp(info) != session.source_stamp:
            raise WorkbenchError(
                "artifact_changed",
                "The original artifact moved or changed. Reopen it to continue.",
                409,
            )

    def _inspection_format(self, fd: int, size: int, path: str) -> str:
        try:
            return _target_format(fd, size)
        except WorkbenchError:
            fmt = protection.extra_format(fd, size, path)
            if fmt is None:
                raise
            return fmt

    def preflight(self, path: str) -> dict:
        if sys.platform != "linux":
            raise WorkbenchError(
                "engine_unavailable", "Static checks require the Linux backend.", 503
            )
        path = self._relative(path)
        fd, info = self._open_source(path)
        with os.fdopen(fd, "rb"):
            fmt = self._inspection_format(fd, info.st_size, path)
            result = protection.scan(fd, info.st_size, fmt)
            snapshot = _Session("", 0, path, None, source_stamp=_stamp(info))
            if _stamp(os.fstat(fd)) != snapshot.source_stamp:
                raise WorkbenchError(
                    "artifact_changed", "The artifact changed during the scan.", 409
                )
            self._assert_original(snapshot)
        return {
            "artifact": {"path": path, "bytes": info.st_size, "format": fmt},
            **result,
        }

    def run_provider(
        self,
        path: str,
        provider: str,
        selector: str | None = None,
        expected_sha256: str | None = None,
    ) -> dict:
        if expected_sha256 is not None and (
            not isinstance(expected_sha256, str)
            or not SHA256.fullmatch(expected_sha256)
        ):
            raise WorkbenchError(
                "invalid_sha256", "Provide a lowercase SHA-256 digest."
            )
        try:
            contract = providers.choose(provider, selector)
            with providers.reserve(self.provider_runtime, contract) as runtime:
                with tempfile.TemporaryDirectory(
                    dir="/tmp", prefix="ag-sl-provider-"
                ) as scratch:
                    session = _Session(
                        "",
                        0,
                        self._relative(path),
                        expected_sha256,
                        scratch=Path(scratch),
                    )
                    private = self._copy(session, contract)
                    result = providers.invoke(
                        contract, runtime, private, session.artifact, selector
                    )
                    self._assert_original(session)
                    return {**result, "preflight": session.preflight}
        except providers.ProviderError as error:
            raise WorkbenchError(error.code, str(error), error.status) from error

    def _copy(
        self, session: _Session, contract: providers.Provider | None = None
    ) -> Path:
        source_fd, info = self._open_source(session.path)
        with os.fdopen(source_fd, "rb") as source:
            max_bytes = contract.max_input_bytes if contract else MAX_INPUT_BYTES
            if info.st_size > max_bytes:
                raise WorkbenchError(
                    "input_limit",
                    f"The artifact exceeds the {max_bytes:,}-byte analysis limit.",
                    413,
                )
            if contract is None:
                fmt = _target_format(source_fd, info.st_size)
                suffix = FORMATS[fmt]
                scan_format = fmt
            else:
                scan_format = self._inspection_format(
                    source_fd, info.st_size, session.path
                )
                fmt, suffix = providers.validate_input(
                    contract,
                    scan_format,
                    source_fd,
                    info.st_size,
                    session.path,
                )
            preflight = protection.scan(source_fd, info.st_size, scan_format)
            private = session.scratch / ("input" + suffix)
            digest = hashlib.sha256()
            size = 0
            with private.open("xb") as output:
                os.fchmod(output.fileno(), 0o400)
                while chunk := source.read(1024 * 1024):
                    if session.cancel.is_set():
                        raise _Cancelled()
                    size += len(chunk)
                    if size > info.st_size:
                        raise WorkbenchError(
                            "artifact_changed",
                            "The artifact changed during its private copy.",
                            409,
                        )
                    digest.update(chunk)
                    output.write(chunk)
            session.source_stamp = _stamp(info)
            if (
                size != info.st_size
                or _stamp(os.fstat(source_fd)) != session.source_stamp
            ):
                raise WorkbenchError(
                    "artifact_changed",
                    "The artifact changed during its private copy.",
                    409,
                )
            self._assert_original(session)
        sha = digest.hexdigest()
        if session.expected_sha is not None and sha != session.expected_sha:
            raise WorkbenchError(
                "artifact_changed",
                "The artifact SHA-256 differs from the expected digest.",
                409,
            )
        with self.lock:
            session.artifact = {
                "path": session.path,
                "sha256": sha,
                "bytes": size,
                "format": fmt,
                "architecture": None,
            }
            session.preflight = preflight
        return private

    def _wire(self, scratch: Path) -> _ReaWire:
        env = {
            "PATH": os.defpath,
            "HOME": str(scratch),
            "LANG": "C.UTF-8",
            "SOURCE_LENS_REA_TMPDIR": str(scratch),
            "GHIDRA_INSTALL_DIR": str(self.ghidra),
            "JAVA_HOME": str(self.java),
            "REA_GHIDRA_STARTUP_TIMEOUT_MS": str(PROVIDER_STARTUP_TIMEOUT * 1000),
        }
        return _ReaWire(self.launcher, scratch, env)

    def _progress(self, session: _Session, message: Any) -> None:
        if isinstance(message, str) and message.startswith("ghidra_startup: "):
            with self.lock:
                if session.status == "analyzing":
                    session.phase = "ghidra_startup"
                    session.message = (
                        "Ghidra is importing and analyzing the artifact. "
                        "A percentage is unavailable."
                    )

    def _import(self, session: _Session) -> None:
        error = None
        try:
            self._advance(
                session,
                "validating",
                "Validating the artifact and creating a private, read-only copy.",
            )
            session.scratch = Path(tempfile.mkdtemp(dir="/tmp", prefix="ag-sl-"))
            scratch = session.scratch.lstat()
            session.scratch_identity = (scratch.st_dev, scratch.st_ino)
            private = self._copy(session)
            if session.symbol is None:
                self._import_full(session, private)
                engine = {"rea": REA_VERSION, "ghidra": GHIDRA_VERSION}
                message = "Ghidra completed analysis. Select a function to inspect it."
            else:
                self._import_selected(session, private)
                engine = {"ghidra": GHIDRA_VERSION}
                message = "Ghidra analyzed the selected function. Open it to inspect."
            self._assert_original(session)
            with self.lock:
                if session.cancel.is_set():
                    raise _Cancelled()
                session.engine = engine
                self._set(session, "ready", message)
            Thread(
                target=self._expire,
                args=(session,),
                daemon=True,
                name="source-lens-idle",
            ).start()
            return
        except _Cancelled:
            pass
        except selected_elf.SelectedElfError as exc:
            if exc.code != "cancelled":
                error = WorkbenchError(exc.code, str(exc), exc.status)
        except WorkbenchError as exc:
            error = exc
        except OSError:
            error = WorkbenchError(
                "local_io",
                "The local runtime or private scratch could not be accessed.",
                503,
            )
        except Exception:
            error = WorkbenchError(
                "analysis_failed", "The local analysis failed unexpectedly.", 502
            )
        self._finish(session, "cancelled" if error is None else "failed", error)

    def _import_full(self, session: _Session, private: Path) -> None:
        self._advance(
            session,
            "opening",
            "Starting the local REA engine.",
        )
        session.wire = self._wire(session.scratch)
        try:
            session.wire.initialize(session.cancel)
        except WorkbenchError as exc:
            if exc.code == "engine_timeout":
                raise WorkbenchError(
                    "engine_start_timeout",
                    "The local REA engine did not finish starting in time.",
                    504,
                ) from exc
            raise
        self._advance(session, "opening", "Opening the private artifact copy.")
        result = _object(
            session.wire.call(
                "open_binary",
                {"path": str(private), "provider_id": "ghidra"},
                15,
                session.cancel,
            ).get("result")
        )
        if (
            result.get("path") != str(private)
            or result.get("sha256") != session.artifact["sha256"]
        ):
            raise WorkbenchError(
                "engine_binding", "REA reported a different artifact identity.", 502
            )
        if result.get("format") != session.artifact["format"]:
            raise WorkbenchError(
                "unsupported_format",
                "REA did not confirm the expected native binary format.",
                415,
            )
        with self.lock:
            session.artifact["architecture"] = (
                _text(result.get("architecture"), 80) or None
            )
        self._advance(
            session,
            "analyzing",
            "Waiting for Ghidra to import and analyze the artifact.",
        )
        evidence = self._evidence(
            session,
            "list_procedures",
            {"detail": "complete"},
            IMPORT_TIMEOUT,
            lambda msg: self._progress(session, msg),
        )
        session.inventory["procedures"] = [
            _procedure(row) for row in _rows(evidence.get("normalized_result"))
        ]

    def _import_selected(self, session: _Session, private: Path) -> None:
        if session.artifact["format"] != "elf":
            raise WorkbenchError(
                "selected_format", "Selected functions require an x86-64 ELF.", 415
            )
        self._advance(
            session,
            "analyzing",
            "Resolving the exact ELF symbol and analyzing its bounded code in Ghidra.",
        )
        result = selected_elf.run_selected(
            private,
            session.symbol,
            session.artifact["sha256"],
            self.ghidra,
            self.java,
            self.selected_script,
            session.cancel,
        )
        if not _stop_private_processes(session.scratch, selected=True):
            raise OSError("selected Ghidra cleanup unconfirmed")
        procedure, dossier = _selected_dossier(result, session)
        session.inventory["procedures"] = [procedure]
        session.selected_result = dossier
        with self.lock:
            session.artifact["architecture"] = "x86-64"

    def _evidence(
        self,
        session: _Session,
        operation: str,
        arguments: dict,
        timeout: float = QUERY_TIMEOUT,
        progress=None,
    ) -> dict:
        evidence = session.wire.call(
            operation, arguments, timeout, session.cancel, progress
        )
        provider = _object(evidence.get("provider"))
        subject = _object(evidence.get("subject"))
        digest = _object(
            subject.get("identity")
            if isinstance(subject.get("identity"), dict)
            else subject.get("digest")
        )
        evidence_id = evidence.get("evidence_id")
        if not isinstance(evidence_id, str) or not EVIDENCE_ID.fullmatch(evidence_id):
            raise _protocol_error()
        if (
            provider.get("id") != "ghidra"
            or provider.get("version") != GHIDRA_VERSION
            or evidence.get("operation") != operation
            or digest.get("sha256") != session.artifact["sha256"]
        ):
            raise WorkbenchError(
                "engine_binding",
                "The analysis result differs from the artifact or pinned provider.",
                502,
            )
        return evidence

    def _expire(self, session: _Session) -> None:
        while session.access.wait(IDLE_TIMEOUT):
            session.access.clear()
            if session.cancel.is_set():
                return
        with self.lock:
            if session.status == "ready":
                self._start_close(session)

    def _start_close(
        self, session: _Session, error: WorkbenchError | None = None
    ) -> None:
        session.finished.clear()
        self._set(
            session,
            "closing",
            "Closing the analysis and removing private scratch files.",
        )
        session.cancel.set()
        session.access.set()
        Thread(
            target=self._finish,
            args=(session, "failed" if error else "closed", error),
            daemon=True,
            name="source-lens-close",
        ).start()

    def _finish(
        self, session: _Session, terminal: str, error: WorkbenchError | None
    ) -> None:
        try:
            with session.operation:
                if session.wire is not None and not session.wire.stop():
                    raise OSError("provider cleanup unconfirmed")
                if session.scratch is not None:
                    try:
                        scratch = session.scratch.lstat()
                    except FileNotFoundError:
                        pass
                    else:
                        if (scratch.st_dev, scratch.st_ino) != session.scratch_identity:
                            raise OSError("private scratch ownership changed")
                        if session.symbol is not None and not _stop_private_processes(
                            session.scratch, selected=True
                        ):
                            raise OSError("selected Ghidra cleanup unconfirmed")
                        shutil.rmtree(session.scratch)
                session.inventory.clear()
                session.selected_result = None
                session.function_evidence.clear()
        except OSError:
            terminal = "cleanup_pending"
            error = WorkbenchError(
                "cleanup_unconfirmed",
                "Could not confirm cleanup of the private runtime. Use Close to retry.",
                502,
            )
        with self.lock:
            if session.status == "cancelling" and error is None:
                terminal = "cancelled"
            message = (
                str(error)
                if error
                else {
                    "closed": "Artifact session closed.",
                    "cancelled": "Artifact analysis cancelled.",
                }.get(terminal, "Artifact analysis failed.")
            )
            self._set(session, terminal, message, error)
            session.finished.set()

    def _read(self, session_id: str, generation: int, callback) -> dict:
        session = self._get(session_id, generation)
        if not session.operation.acquire(timeout=4):
            raise WorkbenchError(
                "engine_busy",
                "Ghidra is finishing another analysis request. Retry shortly.",
                409,
            )
        try:
            with self.lock:
                if session.status != "ready":
                    raise WorkbenchError(
                        "session_not_ready",
                        "The artifact session is unavailable. Check its status.",
                        409,
                    )
                session.access.set()
            self._assert_original(session)
            if session.wire is not None and session.wire.process.poll() is not None:
                raise _engine_lost()
            result = callback(session)
            if session.cancel.is_set():
                raise _Cancelled()
            self._assert_original(session)
            response = {**self._identity(session), **result}
            if len(json.dumps(response)) > MAX_RESPONSE_BYTES:
                raise WorkbenchError(
                    "response_limit",
                    "The result exceeds 1 MiB. For a list, request a smaller page.",
                    413,
                )
            return response
        except WorkbenchError as exc:
            if exc.code in {
                "artifact_changed",
                "engine_timeout",
                "engine_disconnected",
                "engine_binding",
                "engine_protocol",
            } or (session.wire is not None and not session.wire.usable):
                with self.lock:
                    if session.status == "ready":
                        self._start_close(session, exc)
            raise
        except _Cancelled:
            raise WorkbenchError(
                "session_closing", "The artifact session is closing.", 409
            ) from None
        finally:
            session.operation.release()

    def procedures(
        self, session_id: str, generation: int, offset=0, limit=100, query=""
    ) -> dict:
        return self._page(session_id, generation, "procedures", offset, limit, query)

    def strings(
        self, session_id: str, generation: int, offset=0, limit=100, query=""
    ) -> dict:
        return self._page(session_id, generation, "strings", offset, limit, query)

    def segments(
        self, session_id: str, generation: int, offset=0, limit=100, query=""
    ) -> dict:
        return self._page(session_id, generation, "segments", offset, limit, query)

    def _page(self, session_id, generation, kind, offset, limit, query) -> dict:
        if (
            type(offset) is not int
            or offset < 0
            or type(limit) is not int
            or not 1 <= limit <= SELECTION_LIMIT
        ):
            raise WorkbenchError(
                "invalid_page",
                f"Use a nonnegative offset and a limit from 1 to {SELECTION_LIMIT}.",
            )
        if not isinstance(query, str) or len(query) > 120:
            raise WorkbenchError(
                "invalid_query", "Use a search term of at most 120 characters."
            )

        def page(session):
            if session.symbol is not None and kind != "procedures":
                return {
                    kind: [],
                    "total": 0,
                    "offset": offset,
                    "next_offset": None,
                    "coverage": _selected_unavailable(),
                }
            if kind not in session.inventory:
                args = {"detail": "complete"} if kind == "strings" else {}
                evidence = self._evidence(session, "list_" + kind, args)
                project = _segment if kind == "segments" else _string
                session.inventory[kind] = [
                    project(row) for row in _rows(evidence.get("normalized_result"))
                ]
            folded = query.casefold()
            rows = session.inventory[kind]
            if folded:
                rows = [
                    row
                    for row in rows
                    if any(
                        folded in value.casefold()
                        for value in row.values()
                        if isinstance(value, str)
                    )
                ]
            result = {
                kind: rows[offset : offset + limit],
                "total": len(rows),
                "offset": offset,
                "next_offset": offset + limit if offset + limit < len(rows) else None,
            }
            if session.symbol is not None:
                result["coverage"] = {"available": True, "scope": "selected_function"}
            return result

        return self._read(session_id, generation, page)

    def function(self, session_id: str, generation: int, address: str) -> dict:
        address = _address(address)

        def fetch(session):
            if session.symbol is not None:
                if address != session.selected_result["address"]:
                    raise WorkbenchError(
                        "function_unavailable",
                        "Only the selected ELF function is available in this session.",
                        404,
                    )
                return session.selected_result
            # Keep the exact reviewed observation for reuse within this generation.
            # A new REA observation can have a different evidence ID.
            cache = session.function_evidence
            if address in cache:
                cache.move_to_end(address)
                return json.loads(cache[address])
            evidence = self._evidence(
                session,
                "analyze_function",
                {"procedure": address, "detail": "complete"},
            )
            dossier = _object(evidence.get("normalized_result"))
            procedure = _procedure(dossier.get("procedure"))
            if procedure["address"] != address:
                raise WorkbenchError(
                    "engine_binding",
                    "Ghidra resolved a different procedure address.",
                    502,
                )
            result = _function_dossier(
                procedure, _dossier(dossier, evidence), session.preflight
            )
            encoded = json.dumps(result)
            if len(encoded) <= MAX_RESPONSE_BYTES:
                cache[address] = encoded
                if len(cache) > FUNCTION_CACHE_ENTRIES:
                    cache.popitem(last=False)
            return result

        return self._read(session_id, generation, fetch)

    def xrefs(self, session_id: str, generation: int, address: str) -> dict:
        address = _address(address)

        def fetch(session):
            if session.symbol is not None:
                return {
                    "address": address,
                    "references": [],
                    "total": 0,
                    "truncated": False,
                    "coverage": _selected_unavailable(),
                    "limitations": [_selected_unavailable()["reason"]],
                }
            evidence = self._evidence(
                session, "xrefs", {"address": address, "detail": "complete"}
            )
            rows = _rows(evidence.get("normalized_result"))
            return {
                "address": address,
                "references": [
                    {"address": _provider_address(item)} for item in rows[:FACET_LIMIT]
                ],
                "limitations": _limits(evidence),
                "evidence_id": _text(evidence.get("evidence_id"), 96),
                "total": len(rows),
                "truncated": len(rows) > FACET_LIMIT,
            }

        return self._read(session_id, generation, fetch)


def _pseudocode_cues(code: str, *, thunk: bool) -> list[dict]:
    warnings = []

    def mask(match):
        if match["comment"] and not warnings:
            flow = _GHIDRA_FLOW_WARNING.search(match[0])
            if flow:
                warnings.append(
                    {
                        "id": "decompiler_flow_warning",
                        "line": code.count("\n", 0, match.start() + flow.start()) + 1,
                        "message": "Pseudocode contains a Ghidra-style warning about incomplete control flow.",
                    }
                )
        return re.sub(r"[^\r\n]", " ", match[0])

    executable = _C_NON_CODE.sub(mask, code)
    for name, pattern, message in _PSEUDOCODE_CUES:
        match = pattern.search(executable)
        if match:
            warnings.append(
                {
                    "id": name,
                    "line": code.count("\n", 0, match.start()) + 1,
                    "message": message,
                }
            )
    body = _EMPTY_BODY.search(executable)
    if body and not thunk:
        warnings.append(
            {
                "id": "stub_like_body",
                "line": code.count("\n", 0, body.start()) + 1,
                "message": "The visible body is empty or returns without work. Confirm it against assembly.",
            }
        )
    return warnings


def _artifact_packer_cue(preflight: dict | None) -> list[dict]:
    facts = preflight or {}
    marker = next(
        (row for row in facts.get("warnings", []) if row.get("id") == "packer_marker"),
        None,
    )
    if marker is None:
        return []
    offset = marker["offset"]
    for sample in facts.get("samples", []):
        if sample["offset"] <= offset < sample["offset"] + sample["bytes"]:
            return [
                {
                    "id": "artifact_packer_marker",
                    "byte_offset": offset,
                    "sample_sha256": sample["sha256"],
                    "message": "Sampled artifact bytes contain a packer-associated marker. Static coverage may be incomplete.",
                }
            ]
    return []


def _pseudocode_quality(dossier: dict, preflight: dict | None) -> dict:
    coverage = dossier["coverage"]["pseudocode"]
    code = dossier["pseudocode"]
    warnings = _pseudocode_cues(code, thunk=dossier["is_thunk"]) if code else []
    limited = coverage["truncated"]
    if limited:
        warnings.append(
            {
                "id": "pseudocode_truncated",
                "message": "Only a bounded excerpt of the recovered pseudocode is shown.",
            }
        )
    assembly = dossier["coverage"]["assembly"]
    if assembly.get("decoded_bytes", 0) < assembly.get("extent_bytes", 0):
        limited = True
        warnings.append(
            {
                "id": "incomplete_symbol_decode",
                "message": "The selected-function analysis did not decode every byte in the symbol.",
            }
        )
    warnings.extend(_artifact_packer_cue(preflight))
    if not code:
        status = "unavailable"
    elif limited or any(cue["id"] in _FLOW_CUES for cue in warnings):
        status = "incomplete"
    elif warnings:
        status = "limited"
    else:
        status = "no_known_markers"
    try:
        digest = hashlib.sha256(code.encode("utf-8")).hexdigest() if code else None
    except UnicodeEncodeError as exc:
        raise _protocol_error() from exc
    return {
        "method": "static_pseudocode_markers_v1",
        "status": status,
        "pseudocode_sha256": digest,
        "warnings": warnings,
        "limitation": "These static checks cover known artifacts. Compare with assembly and validate behavior before reuse.",
    }


def _function_dossier(procedure: dict, dossier: dict, preflight: dict | None) -> dict:
    result = {**procedure, **dossier}
    result["pseudocode_quality"] = _pseudocode_quality(result, preflight)
    return result


def _selected_unavailable() -> dict:
    return {
        "available": False,
        "reason": "This view requires whole-artifact analysis.",
    }


def _selected_dossier(result: dict, session: _Session) -> tuple[dict, dict]:
    if (
        result.get("symbol") != session.symbol
        or result.get("ghidra") != GHIDRA_VERSION
        or result.get("sha256") != session.artifact["sha256"]
        or result.get("error") == "engine_binding"
    ):
        raise WorkbenchError(
            "engine_binding",
            "Ghidra did not confirm the artifact, symbol, or pinned runtime identity.",
            502,
        )
    if result.get("error") == "symbol_unmapped":
        raise WorkbenchError(
            "symbol_unmapped",
            "Ghidra could not match the exact symbol to a single imported function.",
            422,
        )
    if result.get("error") == "disassembly_failed":
        raise WorkbenchError(
            "disassembly_failed",
            "Ghidra could not decode the selected function within its ELF bounds.",
            422,
        )

    assembly = _rows(result.get("assembly"))
    extent = result.get("extent")
    decoded = result.get("decoded_bytes")
    count = result.get("assembly_total")
    clipped = result.get("assembly_truncated")
    code = result.get("pseudocode")
    if (
        "error" in result
        or type(extent) is not int
        or type(decoded) is not int
        or type(count) is not int
        or not 0 < count <= decoded <= extent <= selected_elf.EXTENT_LIMIT
        or len(assembly) != min(FACET_LIMIT, count)
        or any(
            not isinstance(line, str) or not 0 < len(line) <= 512 for line in assembly
        )
        or type(clipped) is not bool
        or (count > FACET_LIMIT and not clipped)
        or type(result.get("is_thunk")) is not bool
        or (
            code is not None
            and (
                not isinstance(code, str)
                or not 0 < len(code) <= TEXT_LIMIT
                or type(result.get("pseudocode_truncated")) is not bool
            )
        )
    ):
        raise _protocol_error()

    procedure = {
        "address": _provider_address(result.get("address")),
        "name": session.symbol,
        "is_thunk": result["is_thunk"],
        "is_external": False,
    }
    evidence = hashlib.sha256(
        json.dumps(result, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    dossier = _dossier(
        {
            "assembly": assembly,
            "pseudocode": code,
            "facet_availability": {
                key: _selected_unavailable()
                for key in (
                    "callers",
                    "callees",
                    "references",
                    "strings_names",
                    "cfg",
                )
            },
        },
        {
            "evidence_id": "ev_" + evidence,
            "limitations": [
                "Ghidra analyzed one ELF symbol. Whole-artifact analysis was skipped.",
                f"Ghidra decoded {decoded} of {extent} bytes within the symbol extent.",
                "Pseudocode may omit data types and context from other functions.",
            ],
        },
    )
    dossier["coverage"]["assembly"].update(
        total=count,
        truncated=clipped,
        decoded_bytes=decoded,
        extent_bytes=extent,
        scope="selected_function",
    )
    dossier["coverage"]["pseudocode"].update(
        scope="selected_function",
        truncated=result.get("pseudocode_truncated", False),
    )
    if code is None:
        dossier["coverage"]["pseudocode"]["reason"] = (
            "Ghidra did not return pseudocode for the selected function."
        )
    return procedure, _function_dossier(procedure, dossier, session.preflight)


def _text(value: Any, maximum: int = 512) -> str:
    return value[:maximum] if isinstance(value, str) else ""


def _address(address: str, *, exclusive: bool = False) -> str:
    if isinstance(address, str) and ADDRESS.fullmatch(address):
        space, sep, offset = address.rpartition(":")
        value = int(offset[2:], 16)
        if value < 1 << 64 or (exclusive and value == 1 << 64):
            space = re.sub(r"%[0-9a-fA-F]{2}", lambda match: match[0].upper(), space)
            return space + sep + hex(value)
    raise WorkbenchError(
        "invalid_address", "Use a Ghidra address returned by this session."
    )


def _provider_address(value: Any, *, exclusive: bool = False) -> str:
    try:
        return _address(value, exclusive=exclusive)
    except WorkbenchError as exc:
        raise _protocol_error() from exc


def _procedure(value: Any) -> dict:
    row = _object(value)
    meta = _object(row.get("classification") or row.get("procedure") or {})
    return {
        "address": _provider_address(row.get("address")),
        "name": _text(row.get("name") or row.get("value"), 320),
        "is_thunk": meta.get("thunk"),
        "is_external": meta.get("external"),
    }


def _string(value: Any) -> dict:
    row = _object(value)
    original = row.get("value", row.get("text", row.get("name")))
    text = _text(original, 768)
    return {
        "address": _provider_address(row.get("address")),
        "value": text,
        "truncated": isinstance(original, str) and len(original) > len(text),
    }


def _segment(value: Any) -> dict:
    row = _object(value)
    access = ("readable", "writable", "executable")
    flags = "".join(char if row.get(key) else "-" for char, key in zip("rwx", access))
    available = all(type(row.get(key)) is bool for key in access)
    return {
        "name": _text(row.get("name"), 160),
        "address_space": _text(row.get("address_space"), 160),
        "start": _provider_address(row.get("start")),
        "end": _provider_address(row.get("end"), exclusive=True),
        "permissions": flags if available else None,
        "initialized": row.get("initialized"),
        "overlay": row.get("overlay"),
    }


def _reference(value: Any) -> dict:
    row = _object(value)
    kind = _object(row.get("kind") or {})
    return {
        "source_address": _provider_address(row.get("source_address")),
        "target_address": _provider_address(row.get("target_address")),
        "source_procedure": _procedure(row["source_procedure"])
        if row.get("source_procedure")
        else None,
        "target_procedure": _procedure(row["target_procedure"])
        if row.get("target_procedure")
        else None,
        "kind": {
            "available": kind.get("available"),
            "type": _text(kind.get("type"), 96),
            "provenance": _text(kind.get("provenance"), 96),
            "call": kind.get("call"),
            "data": kind.get("data"),
            "flow": kind.get("flow"),
        },
    }


def _block(value: Any) -> dict:
    row = _object(value)
    successors = _rows(row.get("successors"))
    return {
        "start": _provider_address(row.get("start")),
        "end": _provider_address(row.get("end"), exclusive=True),
        "successors": [_provider_address(item) for item in successors[:64]],
        "successors_truncated": len(successors) > 64,
    }


def _limits(evidence: dict) -> list:
    return [_text(item, 512) for item in _rows(evidence.get("limitations", []))[:16]]


def _dossier(dossier: dict, evidence: dict) -> dict:
    coverage = {}
    out = {}
    availability = _object(dossier.get("facet_availability") or {})
    for key, project in (
        ("assembly", lambda line: _text(line, 512)),
        ("callers", _procedure),
        ("callees", _procedure),
        ("incoming_references", _reference),
        ("outgoing_references", _reference),
        ("referenced_strings", _string),
        ("referenced_names", _string),
        ("basic_blocks", _block),
    ):
        rows = dossier.get(key)
        provider_key = {
            "incoming_references": "references",
            "outgoing_references": "references",
            "referenced_strings": "strings_names",
            "referenced_names": "strings_names",
            "basic_blocks": "cfg",
        }.get(key, key)
        facet = _object(availability.get(provider_key, {}))
        if rows is None or facet.get("available") is False:
            out[key] = None
            coverage[key] = {"available": False}
            if facet.get("reason"):
                coverage[key]["reason"] = _text(facet["reason"])
            continue
        rows = _rows(rows)
        limit = FACET_LIMIT if key == "assembly" else 128
        page = rows[:limit]
        if key == "assembly" and any(not isinstance(line, str) for line in page):
            raise _protocol_error()
        out[key] = [project(item) for item in page]
        clipped = key == "assembly" and any(len(line) > 512 for line in page)
        coverage[key] = {
            "available": True,
            "total": len(rows),
            "truncated": len(rows) > limit or clipped,
        }
    code = dossier.get("pseudocode")
    pseudo = _object(availability.get("pseudocode", {}))
    available = (
        isinstance(code, str)
        and bool(code.strip())
        and pseudo.get("available") is not False
    )
    out["pseudocode"] = _text(code, TEXT_LIMIT) if available else None
    coverage["pseudocode"] = {
        "available": available,
        "truncated": available and len(code) > TEXT_LIMIT,
    }
    if pseudo.get("reason"):
        coverage["pseudocode"]["reason"] = _text(pseudo["reason"])
    out["limitations"] = list(dict.fromkeys(_limits(dossier) + _limits(evidence)))
    out["evidence_id"] = _text(evidence.get("evidence_id"), 96)
    out["coverage"] = coverage
    return out
