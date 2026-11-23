"""A small tree-walking interpreter (AST compiled to closures) for a Python subset.

Ship code never touches the host interpreter's namespaces: names resolve only in
sandbox scopes or the whitelisted builtins, attribute access goes through
``runtime.get_attr`` and every statement, loop iteration and call spends from a
step budget.
"""

import ast
import copy
import operator
import re

from .errors import BudgetExceeded, SandboxError, Violation, _Fatal
from .runtime import (
    EXCEPTIONS, MAX_BITS, MAX_SEQ, MAX_STR, Module, check_pow, check_receiver,
    check_size, get_attr, make_builtins, make_std_module, new_rng, set_attr,
)
from .validate import STD_MODULES, parse_checked

_BRK = object()
_CNT = object()
_RET = object()
_MISSING = object()
MAX_DEPTH = 60
_BIG_NUMBER = re.compile(r"\d{4,}")


class Scope:
    __slots__ = ("vars", "parent", "ret")

    def __init__(self, variables, parent=None):
        self.vars = variables
        self.parent = parent
        self.ret = None


class Machine:
    """Per-ship interpreter state: budget, output, module cache, random generator."""

    def __init__(self, files, seed=0, extra_builtins=None, libraries=None):
        self.files = files
        self.libraries = libraries or {}        # built-in modules, used when the ship has no file of that name
        self.steps = 0
        self.depth = 0
        self.output = []
        self.output_len = 0
        self.exc_stack = []
        self.rng = new_rng(seed)
        self.builtins = make_builtins(self)
        self.builtins.update(extra_builtins or {})
        self.modules = {}
        self.loading = set()

    def reset_turn(self, budget):
        self.steps = budget
        self.depth = 0
        self.output = []
        self.output_len = 0
        self.exc_stack = []

    def exhausted(self, line=None, filename=None):
        exc = BudgetExceeded("ran out of steps (infinite loop or too much work?)")
        exc.gb_line = line
        exc.gb_file = filename
        return exc

    def run_module(self, name, source):
        tree = parse_checked(source, name + ".py")
        namespace = {}
        body = Compiler(self, namespace, name + ".py").block(tree.body)
        body(Scope(namespace, None))
        return namespace

    def import_module(self, name):
        if name in self.modules:
            return self.modules[name]
        if name in self.loading:
            raise ImportError(f"circular import of '{name}'")
        module = make_std_module(name, self.rng)
        if module is None:
            source = self.files.get(name, self.libraries.get(name))
            if source is None:
                raise ImportError(f"no module named '{name}' (allowed: {', '.join(STD_MODULES)}, "
                                  f"navlib and the other .py files in your zip)")
            self.loading.add(name)
            try:
                module = Module(name, self.run_module(name, source))
            finally:
                self.loading.discard(name)
        self.modules[name] = module
        return module


class UserFunction:
    """A function defined by ship code."""

    def __init__(self, machine, name, spec, closure):
        self.m = machine
        self.name = name
        (self.params, self.defaults, self.kwonly, self.kwdefaults,
         self.vararg, self.kwarg, self.body, self.is_lambda) = spec
        self.closure = closure

    def __call__(self, *args, **kwargs):
        m = self.m
        m.steps -= 1
        if m.steps < 0:
            raise m.exhausted()
        if m.depth >= MAX_DEPTH:
            raise BudgetExceeded("recursion too deep")
        scope = Scope(self._bind(args, kwargs), self.closure)
        m.depth += 1
        try:
            if self.is_lambda:
                return self.body(scope)
            return scope.ret if self.body(scope) is _RET else None
        finally:
            m.depth -= 1

    def _bind(self, args, kwargs):
        params = self.params
        count = len(params)
        local = {}
        if len(args) > count and self.vararg is None:
            raise TypeError(f"{self.name}() takes {count} positional arguments but {len(args)} were given")
        for name, value in zip(params, args):
            local[name] = value
        if self.vararg is not None:
            local[self.vararg] = tuple(args[count:])
        extra = {}
        for key, value in kwargs.items():
            if key in local:
                raise TypeError(f"{self.name}() got multiple values for argument '{key}'")
            if key in params or key in self.kwonly:
                local[key] = value
            elif self.kwarg is not None:
                extra[key] = value
            else:
                raise TypeError(f"{self.name}() got an unexpected keyword argument '{key}'")
        first_default = count - len(self.defaults)
        for index, name in enumerate(params):
            if name not in local:
                if index < first_default:
                    raise TypeError(f"{self.name}() missing argument '{name}'")
                local[name] = self.defaults[index - first_default]
        for name, default in zip(self.kwonly, self.kwdefaults):
            if name not in local:
                if default is _MISSING:
                    raise TypeError(f"{self.name}() missing keyword argument '{name}'")
                local[name] = default
        if self.kwarg is not None:
            local[self.kwarg] = extra
        return local


def _mul(a, b):
    ta, tb = type(a), type(b)
    if tb is int and ta in (str, list, tuple):
        if len(a) * b > MAX_SEQ:
            raise BudgetExceeded("collection too large")
    elif ta is int and tb in (str, list, tuple):
        if len(b) * a > MAX_SEQ:
            raise BudgetExceeded("collection too large")
    return check_size(a * b)


def _add(a, b):
    return check_size(a + b)


def _pow(a, b):
    check_pow(a, b)
    return check_size(a ** b)


def _lshift(a, b):
    if type(b) is int and b > MAX_BITS:
        raise BudgetExceeded("integer too large")
    return check_size(a << b)


def _mod(a, b):
    if type(a) is str:
        raise Violation("'%' string formatting is not available - use f-strings")
    return a % b


BINOPS = {
    ast.Add: _add, ast.Sub: operator.sub, ast.Mult: _mul, ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv, ast.Mod: _mod, ast.Pow: _pow, ast.LShift: _lshift,
    ast.RShift: operator.rshift, ast.BitOr: operator.or_, ast.BitAnd: operator.and_,
    ast.BitXor: operator.xor,
}
CMPOPS = {
    ast.Eq: operator.eq, ast.NotEq: operator.ne, ast.Lt: operator.lt, ast.LtE: operator.le,
    ast.Gt: operator.gt, ast.GtE: operator.ge, ast.Is: operator.is_, ast.IsNot: operator.is_not,
    ast.In: lambda a, b: a in b, ast.NotIn: lambda a, b: a not in b,
}
UNARYOPS = {
    ast.Not: operator.not_, ast.USub: operator.neg, ast.UAdd: operator.pos,
    ast.Invert: operator.invert,
}


class Compiler:
    def __init__(self, machine, namespace, filename):
        self.m = machine
        self.g = namespace
        self.filename = filename
        self.global_names = set()

    # ------------------------------------------------------------ statements
    def block(self, stmts):
        m = self.m
        filename = self.filename
        compiled = [(self.stmt(s), s.lineno) for s in stmts]

        def run(scope):
            for fn, line in compiled:
                m.steps -= 1
                if m.steps < 0:
                    raise m.exhausted(line, filename)
                try:
                    sig = fn(scope)
                except (Exception, _Fatal) as exc:
                    if getattr(exc, "gb_line", None) is None:
                        exc.gb_line = line
                        exc.gb_file = filename
                    raise
                if sig is not None:
                    return sig
            return None
        return run

    def stmt(self, node):
        return getattr(self, "s_" + type(node).__name__)(node)

    def s_Expr(self, node):
        value = self.expr(node.value)

        def run(scope):
            value(scope)
        return run

    def s_Pass(self, node):
        return lambda scope: None

    def s_Break(self, node):
        return lambda scope: _BRK

    def s_Continue(self, node):
        return lambda scope: _CNT

    def s_Global(self, node):
        self.global_names.update(node.names)
        return lambda scope: None

    def s_Assign(self, node):
        value = self.expr(node.value)
        targets = [self.target(t) for t in node.targets]

        def run(scope):
            v = value(scope)
            for target in targets:
                target(scope, v)
        return run

    def s_AnnAssign(self, node):
        if node.value is None:
            return lambda scope: None
        value = self.expr(node.value)
        target = self.target(node.target)
        return lambda scope: target(scope, value(scope))

    def s_AugAssign(self, node):
        load = copy.deepcopy(node.target)
        for sub in ast.walk(load):
            if hasattr(sub, "ctx"):
                sub.ctx = ast.Load()
        combined = ast.copy_location(ast.BinOp(left=load, op=node.op, right=node.value), node)
        value = self.expr(combined)
        target = self.target(node.target)
        return lambda scope: target(scope, value(scope))

    def s_Return(self, node):
        value = self.expr(node.value) if node.value is not None else None

        def run(scope):
            scope.ret = value(scope) if value is not None else None
            return _RET
        return run

    def s_If(self, node):
        test, body, orelse = self.expr(node.test), self.block(node.body), self.block(node.orelse)

        def run(scope):
            if test(scope):
                return body(scope)
            return orelse(scope)
        return run

    def s_While(self, node):
        m, line, filename = self.m, node.lineno, self.filename
        test, body, orelse = self.expr(node.test), self.block(node.body), self.block(node.orelse)

        def run(scope):
            while test(scope):
                m.steps -= 1
                if m.steps < 0:
                    raise m.exhausted(line, filename)
                sig = body(scope)
                if sig is not None:
                    if sig is _BRK:
                        break
                    if sig is _CNT:
                        continue
                    return sig
            else:
                return orelse(scope)
            return None
        return run

    def s_For(self, node):
        m, line, filename = self.m, node.lineno, self.filename
        target, iterable = self.target(node.target), self.expr(node.iter)
        body, orelse = self.block(node.body), self.block(node.orelse)

        def run(scope):
            for item in iterable(scope):
                m.steps -= 1
                if m.steps < 0:
                    raise m.exhausted(line, filename)
                target(scope, item)
                sig = body(scope)
                if sig is not None:
                    if sig is _BRK:
                        break
                    if sig is _CNT:
                        continue
                    return sig
            else:
                return orelse(scope)
            return None
        return run

    def s_Assert(self, node):
        test = self.expr(node.test)
        message = self.expr(node.msg) if node.msg is not None else None

        def run(scope):
            if not test(scope):
                raise AssertionError(message(scope) if message else "assertion failed")
        return run

    def s_Raise(self, node):
        m = self.m
        exc = self.expr(node.exc) if node.exc is not None else None

        def run(scope):
            if exc is None:
                if not m.exc_stack:
                    raise RuntimeError("no active exception to re-raise")
                raise m.exc_stack[-1]
            value = exc(scope)
            if isinstance(value, type) and issubclass(value, Exception):
                value = value()
            if not isinstance(value, Exception):
                raise TypeError("exceptions must derive from Exception")
            raise value
        return run

    def s_Try(self, node):
        m = self.m
        body, orelse, final = self.block(node.body), self.block(node.orelse), self.block(node.finalbody)
        handlers = []
        for h in node.handlers:
            if h.type is None:
                classes = Exception
            elif isinstance(h.type, ast.Name):
                classes = EXCEPTIONS[h.type.id]
            else:
                classes = tuple(EXCEPTIONS[e.id] for e in h.type.elts)
            handlers.append((classes, h.name, self.block(h.body)))

        def run(scope):
            try:
                try:
                    sig = body(scope)
                except Exception as exc:
                    for classes, name, handler in handlers:
                        if isinstance(exc, classes):
                            if name:
                                scope.vars[name] = exc
                            m.exc_stack.append(exc)
                            try:
                                return handler(scope)
                            finally:
                                m.exc_stack.pop()
                    raise
                if sig is not None:
                    return sig
                return orelse(scope)
            finally:
                final(scope)
        return run

    def s_Import(self, node):
        m = self.m
        items = [(a.name, self.target(ast.Name(id=a.asname or a.name, ctx=ast.Store())))
                 for a in node.names]

        def run(scope):
            for name, store in items:
                store(scope, m.import_module(name))
        return run

    def s_ImportFrom(self, node):
        m = self.m
        items = [(a.name, self.target(ast.Name(id=a.asname or a.name, ctx=ast.Store())))
                 for a in node.names]
        module_name = node.module

        def run(scope):
            module = m.import_module(module_name)
            for name, store in items:
                if name not in module.members:
                    raise ImportError(f"cannot import '{name}' from '{module_name}'")
                store(scope, module.members[name])
        return run

    def s_FunctionDef(self, node):
        return self._function(node.name, node.args, node.body, False,
                              self.target(ast.Name(id=node.name, ctx=ast.Store())))

    def _function(self, name, args, body, is_lambda, store):
        m = self.m
        defaults = [self.expr(d) for d in args.defaults]
        kwonly = [a.arg for a in args.kwonlyargs]
        kwdefaults = [self.expr(d) if d is not None else None for d in args.kw_defaults]
        saved = self.global_names
        self.global_names = set()
        try:
            body_fn = self.expr(body) if is_lambda else self.block(body)
        finally:
            self.global_names = saved
        params = [a.arg for a in args.args]
        vararg = args.vararg.arg if args.vararg else None
        kwarg = args.kwarg.arg if args.kwarg else None

        def run(scope):
            spec = (
                params, [d(scope) for d in defaults], kwonly,
                [d(scope) if d is not None else _MISSING for d in kwdefaults],
                vararg, kwarg, body_fn, is_lambda,
            )
            func = UserFunction(m, name, spec, scope)
            if store is None:
                return func
            store(scope, func)
            return None
        return run

    # --------------------------------------------------------------- targets
    def _store_name(self, name, local=False):
        namespace = self.g
        if not local and name in self.global_names:
            def store_global(scope, value):
                namespace[name] = value
            return store_global

        def store_local(scope, value):
            scope.vars[name] = value
        return store_local

    def target(self, node, local=False):
        kind = type(node)
        if kind is ast.Name:
            return self._store_name(node.id, local)
        if kind is ast.Attribute:
            obj, attr = self.expr(node.value), node.attr
            return lambda scope, value: set_attr(obj(scope), attr, value)
        if kind is ast.Subscript:
            obj, index = self.expr(node.value), self.expr(node.slice)

            def store_item(scope, value):
                container = obj(scope)
                container[index(scope)] = value
                check_receiver(container)
            return store_item
        if kind in (ast.Tuple, ast.List):
            return self._unpack(node, local)
        raise SandboxError("cannot assign to this expression", node.lineno, self.filename)

    def _unpack(self, node, local):
        stars = [i for i, e in enumerate(node.elts) if isinstance(e, ast.Starred)]
        if len(stars) > 1:
            raise SandboxError("only one starred target allowed", node.lineno, self.filename)
        star = stars[0] if stars else None
        targets = [self.target(e.value if isinstance(e, ast.Starred) else e, local)
                   for e in node.elts]

        def run(scope, value):
            values = list(value)
            if star is None:
                if len(values) != len(targets):
                    raise ValueError(f"cannot unpack {len(values)} values into {len(targets)} names")
                for target, item in zip(targets, values):
                    target(scope, item)
                return
            after = len(targets) - star - 1
            if len(values) < star + after:
                raise ValueError("not enough values to unpack")
            for target, item in zip(targets[:star], values[:star]):
                target(scope, item)
            targets[star](scope, values[star:len(values) - after])
            for target, item in zip(targets[star + 1:], values[len(values) - after:]):
                target(scope, item)
        return run

    # ----------------------------------------------------------- expressions
    def expr(self, node):
        return getattr(self, "e_" + type(node).__name__)(node)

    def e_Constant(self, node):
        value = node.value
        return lambda scope: value

    def e_Name(self, node):
        name, namespace, builtins = node.id, self.g, self.m.builtins

        def load(scope):
            s = scope
            while s is not None:
                variables = s.vars
                if name in variables:
                    return variables[name]
                s = s.parent
            if name in namespace:
                return namespace[name]
            if name in builtins:
                return builtins[name]
            raise NameError(f"name '{name}' is not defined")
        return load

    def e_BoolOp(self, node):
        values = [self.expr(v) for v in node.values]
        if isinstance(node.op, ast.And):
            def run_and(scope):
                result = True
                for v in values:
                    result = v(scope)
                    if not result:
                        return result
                return result
            return run_and

        def run_or(scope):
            result = False
            for v in values:
                result = v(scope)
                if result:
                    return result
            return result
        return run_or

    def e_BinOp(self, node):
        op = BINOPS.get(type(node.op))
        if op is None:
            raise SandboxError("unsupported operator", node.lineno, self.filename)
        left, right = self.expr(node.left), self.expr(node.right)
        return lambda scope: op(left(scope), right(scope))

    def e_UnaryOp(self, node):
        op, operand = UNARYOPS[type(node.op)], self.expr(node.operand)
        return lambda scope: op(operand(scope))

    def e_Compare(self, node):
        left = self.expr(node.left)
        pairs = [(CMPOPS[type(o)], self.expr(c)) for o, c in zip(node.ops, node.comparators)]
        if len(pairs) == 1:
            op, right = pairs[0]
            return lambda scope: op(left(scope), right(scope))

        def run(scope):
            lhs = left(scope)
            for op, right in pairs:
                rhs = right(scope)
                if not op(lhs, rhs):
                    return False
                lhs = rhs
            return True
        return run

    def e_IfExp(self, node):
        test, body, orelse = self.expr(node.test), self.expr(node.body), self.expr(node.orelse)
        return lambda scope: body(scope) if test(scope) else orelse(scope)

    def e_Lambda(self, node):
        return self._function("<lambda>", node.args, node.body, True, None)

    def _items(self, elts):
        parts = [(isinstance(e, ast.Starred), self.expr(e.value if isinstance(e, ast.Starred) else e))
                 for e in elts]
        if not any(star for star, _ in parts):
            fns = [f for _, f in parts]
            return lambda scope: [f(scope) for f in fns]

        def run(scope):
            out = []
            for star, f in parts:
                if star:
                    out.extend(f(scope))
                else:
                    out.append(f(scope))
            return out
        return run

    def e_List(self, node):
        items = self._items(node.elts)
        return lambda scope: check_size(items(scope))

    def e_Tuple(self, node):
        items = self._items(node.elts)
        return lambda scope: tuple(items(scope))

    def e_Set(self, node):
        items = self._items(node.elts)
        return lambda scope: set(items(scope))

    def e_Dict(self, node):
        pairs = [(self.expr(k) if k is not None else None, self.expr(v))
                 for k, v in zip(node.keys, node.values)]

        def run(scope):
            out = {}
            for key, value in pairs:
                if key is None:
                    out.update(value(scope))
                else:
                    out[key(scope)] = value(scope)
            return out
        return run

    def e_Attribute(self, node):
        obj, attr = self.expr(node.value), node.attr
        return lambda scope: get_attr(obj(scope), attr)

    def e_Slice(self, node):
        parts = [self.expr(p) if p is not None else (lambda scope: None)
                 for p in (node.lower, node.upper, node.step)]
        return lambda scope: slice(parts[0](scope), parts[1](scope), parts[2](scope))

    def e_Subscript(self, node):
        obj, index = self.expr(node.value), self.expr(node.slice)
        return lambda scope: obj(scope)[index(scope)]

    def e_Starred(self, node):
        raise SandboxError("'*' is only allowed in calls and collection literals",
                           node.lineno, self.filename)

    def e_JoinedStr(self, node):
        parts = []
        for v in node.values:
            if isinstance(v, ast.Constant):
                parts.append(v.value)
            else:
                spec = self.expr(v.format_spec) if v.format_spec is not None else None
                parts.append((self.expr(v.value), v.conversion, spec))

        def run(scope):
            out = []
            for part in parts:
                if isinstance(part, str):
                    out.append(part)
                    continue
                value, conversion, spec = part
                value = value(scope)
                if conversion == 115:
                    value = str(value)
                elif conversion == 114:
                    value = repr(value)
                elif conversion == 97:
                    value = ascii(value)
                fmt = spec(scope) if spec is not None else ""
                if fmt and _BIG_NUMBER.search(fmt):
                    raise Violation("format width is too large")
                out.append(format(value, fmt))
            result = "".join(out)
            if len(result) > MAX_STR:
                raise BudgetExceeded("string too long")
            return result
        return run

    def e_Call(self, node):
        m = self.m
        filename = self.filename
        pos = [(isinstance(a, ast.Starred), self.expr(a.value if isinstance(a, ast.Starred) else a))
               for a in node.args]
        kws = [(k.arg, self.expr(k.value)) for k in node.keywords]
        method = node.func.attr if isinstance(node.func, ast.Attribute) else None
        receiver = self.expr(node.func.value) if method is not None else None
        func = self.expr(node.func) if method is None else None
        plain = not any(star for star, _ in pos) and not kws
        arg_fns = [f for _, f in pos]

        def run(scope):
            if method is not None:
                recv = receiver(scope)
                f = get_attr(recv, method)
            else:
                recv = None
                f = func(scope)
            if plain:
                args, kwargs = [a(scope) for a in arg_fns], {}
            else:
                args, kwargs = [], {}
                for star, fn in pos:
                    if star:
                        args.extend(fn(scope))
                    else:
                        args.append(fn(scope))
                for key, fn in kws:
                    if key is None:
                        kwargs.update(fn(scope))
                    else:
                        kwargs[key] = fn(scope)
            m.steps -= 1
            if m.steps < 0:
                raise m.exhausted(node.lineno, filename)
            result = f(*args, **kwargs)
            if recv is not None:
                check_receiver(recv)
            return check_size(result)
        return run

    def _comprehension(self, node, kind):
        m = self.m
        gens = [(self.target(g.target, True), self.expr(g.iter), [self.expr(i) for i in g.ifs])
                for g in node.generators]
        if kind == "dict":
            key, value = self.expr(node.key), self.expr(node.value)
        else:
            elt = self.expr(node.elt)
        last = len(gens) - 1

        def run(scope):
            inner = Scope({}, scope)
            out = {} if kind == "dict" else []

            def emit():
                if kind == "dict":
                    out[key(inner)] = value(inner)
                else:
                    out.append(elt(inner))

            def walk(level):
                target, iterable, conditions = gens[level]
                for item in iterable(inner):
                    m.steps -= 1
                    if m.steps < 0:
                        raise m.exhausted(node.lineno, self.filename)
                    target(inner, item)
                    for condition in conditions:
                        if not condition(inner):
                            break
                    else:
                        if level == last:
                            emit()
                        else:
                            walk(level + 1)
            walk(0)
            return set(out) if kind == "set" else out
        return run

    def e_ListComp(self, node):
        return self._comprehension(node, "list")

    def e_GeneratorExp(self, node):
        return self._comprehension(node, "list")

    def e_SetComp(self, node):
        return self._comprehension(node, "set")

    def e_DictComp(self, node):
        return self._comprehension(node, "dict")
