"""Static check: only a whitelisted subset of Python syntax is accepted."""

import ast

from .errors import SandboxError

MAX_SOURCE_BYTES = 100_000

STD_MODULES = ("math", "random", "heapq", "collections", "itertools", "functools", "statistics",
               "bisect", "operator", "string")

EXCEPTION_NAMES = (
    "Exception", "ValueError", "KeyError", "IndexError", "TypeError",
    "ZeroDivisionError", "ArithmeticError", "LookupError", "AttributeError",
)

ALLOWED_NODES = {
    ast.Module, ast.FunctionDef, ast.Return, ast.Assign, ast.AugAssign,
    ast.AnnAssign, ast.For, ast.While, ast.If, ast.Expr, ast.Pass, ast.Break,
    ast.Continue, ast.Global, ast.Assert, ast.Raise, ast.Try, ast.ExceptHandler,
    ast.Import, ast.ImportFrom, ast.alias,
    ast.BoolOp, ast.BinOp, ast.UnaryOp, ast.Lambda, ast.IfExp, ast.Dict, ast.Set,
    ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp, ast.comprehension,
    ast.Compare, ast.Call, ast.keyword, ast.FormattedValue, ast.JoinedStr,
    ast.Constant, ast.Attribute, ast.Subscript, ast.Starred, ast.Name, ast.List,
    ast.Tuple, ast.Slice, ast.arguments, ast.arg,
    ast.Load, ast.Store, ast.And, ast.Or, ast.Not, ast.USub, ast.UAdd, ast.Invert,
    ast.Add, ast.Sub, ast.Mult, ast.Div, ast.FloorDiv, ast.Mod, ast.Pow,
    ast.LShift, ast.RShift, ast.BitOr, ast.BitAnd, ast.BitXor,
    ast.Eq, ast.NotEq, ast.Lt, ast.LtE, ast.Gt, ast.GtE, ast.Is, ast.IsNot,
    ast.In, ast.NotIn,
}

HINTS = {
    ast.ClassDef: "classes are not supported - use dicts and functions",
    ast.With: "'with' is not supported (there is no file or network access)",
    ast.AsyncFunctionDef: "async code is not supported",
    ast.Await: "async code is not supported",
    ast.Yield: "generators are not supported - build and return a list",
    ast.YieldFrom: "generators are not supported - build and return a list",
    ast.Nonlocal: "'nonlocal' is not supported - use 'global' or a dict",
    ast.Delete: "'del' is not supported - use list.pop() or dict.pop()",
    ast.NamedExpr: "the ':=' operator is not supported",
    ast.MatMult: "the '@' operator is not supported",
}

FORBIDDEN_NAMES = {
    "open", "eval", "exec", "compile", "input", "getattr", "setattr", "delattr",
    "globals", "locals", "vars", "dir", "type", "object", "exit", "quit",
    "breakpoint", "memoryview", "bytes", "bytearray", "super", "property",
}


def _fail(node, message, filename):
    raise SandboxError(message, getattr(node, "lineno", None), filename)


def parse_checked(source, filename="ship.py"):
    """Parse ``source`` and reject anything outside the allowed subset."""
    if len(source.encode("utf-8", "replace")) > MAX_SOURCE_BYTES:
        raise SandboxError(f"file is larger than {MAX_SOURCE_BYTES} bytes", None, filename)
    try:
        tree = ast.parse(source, filename)
    except SyntaxError as exc:
        raise SandboxError(f"syntax error: {exc.msg}", exc.lineno, filename) from None
    except (RecursionError, MemoryError, ValueError):
        raise SandboxError("source is too deeply nested or invalid", None, filename) from None
    for node in ast.walk(tree):
        _check_node(node, filename)
    return tree


def _check_node(node, filename):
    kind = type(node)
    if kind not in ALLOWED_NODES:
        _fail(node, HINTS.get(kind, f"'{kind.__name__}' is not supported"), filename)
    if kind is ast.Name:
        if node.id.startswith("_") and node.id != "_":
            _fail(node, f"names starting with '_' are not allowed ({node.id})", filename)
        if node.id in FORBIDDEN_NAMES:
            _fail(node, f"'{node.id}' is not available in the sandbox", filename)
    elif kind is ast.Attribute:
        if node.attr.startswith("_"):
            _fail(node, f"attributes starting with '_' are not allowed ({node.attr})", filename)
    elif kind is ast.Constant:
        if not isinstance(node.value, (int, float, str, bool, type(None))):
            _fail(node, "only numbers, strings, booleans and None are allowed as literals", filename)
    elif kind is ast.FunctionDef:
        if node.decorator_list:
            _fail(node, "decorators are not supported", filename)
        if node.name.startswith("_"):
            _fail(node, "function names starting with '_' are not allowed", filename)
        a = node.args
        if a.posonlyargs:
            _fail(node, "positional-only parameters are not supported", filename)
    elif kind is ast.arg:
        if node.arg.startswith("_") and node.arg != "_":
            _fail(node, "parameter names starting with '_' are not allowed", filename)
    elif kind is ast.Import:
        for alias in node.names:
            _check_module_name(node, alias.name, filename)
    elif kind is ast.ImportFrom:
        if node.level:
            _fail(node, "relative imports are not supported", filename)
        _check_module_name(node, node.module or "", filename)
        if any(a.name == "*" for a in node.names):
            _fail(node, "'from ... import *' is not supported", filename)
        if any(a.name.startswith("_") for a in node.names):
            _fail(node, "cannot import names starting with '_'", filename)
    elif kind is ast.ExceptHandler:
        for n in _handler_names(node):
            if n not in EXCEPTION_NAMES:
                _fail(node, f"cannot catch '{n}' (allowed: {', '.join(EXCEPTION_NAMES)})", filename)
    elif kind is ast.Call and isinstance(node.func, ast.Name) and node.func.id in FORBIDDEN_NAMES:
        _fail(node, f"'{node.func.id}' is not available in the sandbox", filename)


def _check_module_name(node, name, filename):
    if "." in name or name.startswith("_") or not name:
        _fail(node, f"cannot import '{name}'", filename)


def _handler_names(handler):
    t = handler.type
    if t is None:
        return []
    if isinstance(t, ast.Name):
        return [t.id]
    if isinstance(t, ast.Tuple) and all(isinstance(e, ast.Name) for e in t.elts):
        return [e.id for e in t.elts]
    raise SandboxError("unsupported 'except' clause", handler.lineno)
