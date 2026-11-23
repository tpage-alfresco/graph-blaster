"""Runtime support for the sandbox: size limits, attribute policy, builtins, stdlib."""

import bisect
import collections
import functools
import heapq
import itertools
import math
import operator
import random as _random
import statistics
import string

from .errors import BudgetExceeded, Violation

MAX_SEQ = 100_000     # elements in a list / tuple / set / dict / deque
MAX_STR = 20_000      # characters in a string
MAX_BITS = 20_000     # bits in an integer
MAX_RANGE = 100_000   # items in a range()
MAX_OUTPUT = 4_000    # characters of print() output kept per turn


class Module:
    __slots__ = ("name", "members")

    def __init__(self, name, members):
        self.name = name
        self.members = members


def check_size(value):
    """Reject values that have grown past the sandbox limits; return them otherwise."""
    kind = type(value)
    if kind is int:
        if value.bit_length() > MAX_BITS:
            raise BudgetExceeded("integer too large")
    elif kind is str:
        if len(value) > MAX_STR:
            raise BudgetExceeded("string too long")
    elif kind in GROWABLE or kind is tuple:
        if len(value) > MAX_SEQ:
            raise BudgetExceeded("collection too large")
    return value


GROWABLE = (list, set, dict, collections.deque, collections.defaultdict, collections.Counter)


def check_receiver(obj):
    if type(obj) in GROWABLE and len(obj) > MAX_SEQ:
        raise BudgetExceeded("collection too large")


def safe_range(*args):
    r = range(*args)
    if len(r) > MAX_RANGE:
        raise BudgetExceeded(f"range() longer than {MAX_RANGE}")
    return r


def safe_join(sep, iterable):
    items = list(iterable)
    total = len(sep) * len(items) + sum(len(x) for x in items if isinstance(x, str))
    if total > MAX_STR:
        raise BudgetExceeded("string too long")
    return sep.join(items)


def safe_pow(base, exp, mod=None):
    if mod is None:
        check_pow(base, exp)
        return pow(base, exp)
    return pow(base, exp, mod)


def check_pow(base, exp):
    if type(exp) is int and type(base) is int:
        if exp > 0 and abs(base) > 1 and base.bit_length() * exp > MAX_BITS:
            raise BudgetExceeded("integer too large")


_STR_METHODS = {
    "join", "split", "rsplit", "strip", "lstrip", "rstrip", "lower", "upper", "title",
    "capitalize", "startswith", "endswith", "find", "rfind", "index", "count",
    "isdigit", "isalpha", "isalnum", "isspace", "islower", "isupper", "splitlines",
}
_LIST_METHODS = {
    "append", "extend", "insert", "pop", "remove", "index", "count", "sort", "reverse",
    "copy", "clear",
}
DICT_METHODS = {"get", "keys", "values", "items", "pop", "popitem", "setdefault", "update", "copy", "clear"}
_SET_METHODS = {
    "add", "remove", "discard", "pop", "clear", "copy", "update", "union", "intersection",
    "difference", "symmetric_difference", "issubset", "issuperset", "isdisjoint",
}
_DEQUE_METHODS = {
    "append", "appendleft", "pop", "popleft", "extend", "extendleft", "clear", "count",
    "index", "remove", "reverse", "rotate", "copy",
}

METHODS = {
    str: _STR_METHODS,
    list: _LIST_METHODS,
    tuple: {"index", "count"},
    set: _SET_METHODS,
    frozenset: set(),
    int: {"bit_length"},
    float: {"is_integer"},
    bool: set(),
    collections.deque: _DEQUE_METHODS,
    collections.defaultdict: DICT_METHODS,
    collections.Counter: DICT_METHODS | {"most_common"},
}


def get_attr(obj, name):
    if name.startswith("_"):
        raise Violation(f"attribute '{name}' is not allowed")
    kind = type(obj)
    if kind is dict:
        if name in DICT_METHODS:
            return getattr(obj, name)
        try:
            return obj[name]
        except KeyError:
            raise AttributeError(f"dict has no key or method '{name}'") from None
    if kind is Module:
        try:
            return obj.members[name]
        except KeyError:
            raise AttributeError(f"module '{obj.name}' has no '{name}'") from None
    allowed = METHODS.get(kind)
    if allowed is not None and name in allowed:
        if kind is str and name == "join":
            return functools.partial(safe_join, obj)
        return getattr(obj, name)
    raise AttributeError(f"'{kind.__name__}' object has no attribute '{name}'")


def set_attr(obj, name, value):
    if name.startswith("_") or type(obj) is not dict:
        raise Violation(f"cannot set attribute '{name}'")
    obj[name] = value


EXCEPTIONS = {
    "Exception": Exception, "ValueError": ValueError, "KeyError": KeyError,
    "IndexError": IndexError, "TypeError": TypeError,
    "ZeroDivisionError": ZeroDivisionError, "ArithmeticError": ArithmeticError,
    "LookupError": LookupError, "AttributeError": AttributeError,
}


def make_builtins(machine):
    def sandbox_print(*args, sep=" ", end="\n"):
        text = sep.join(str(a) for a in args) + end
        room = MAX_OUTPUT - machine.output_len
        if room > 0:
            machine.output.append(text[:room])
            machine.output_len += min(len(text), room)

    table = dict(
        abs=abs, all=all, any=any, bool=bool, chr=chr, dict=dict, divmod=divmod,
        enumerate=enumerate, filter=filter, float=float, int=int, isinstance=isinstance,
        len=len, list=list, map=map, max=max, min=min, ord=ord, reversed=reversed,
        round=round, set=set, sorted=sorted, str=str, sum=sum, tuple=tuple, zip=zip,
    )
    table["range"] = safe_range
    table["pow"] = safe_pow
    table["print"] = sandbox_print
    table.update(EXCEPTIONS)
    return table


def _take(iterator):
    """Collect an iterator into a list, refusing results that would be too big."""
    out = list(itertools.islice(iterator, MAX_SEQ + 1))
    if len(out) > MAX_SEQ:
        raise BudgetExceeded("result too large")
    return out


def _as_list(function):
    return lambda *args, **kwargs: _take(function(*args, **kwargs))


def _bounded(function, limit):
    def wrapper(*args):
        if any(isinstance(a, int) and a > limit for a in args):
            raise BudgetExceeded("argument too large")
        return check_size(function(*args))
    return wrapper


def _repeat(obj, times):
    if times > MAX_SEQ:
        raise BudgetExceeded("result too large")
    return [obj] * times


def _operator_members():
    from . import interp
    return {
        "itemgetter": operator.itemgetter, "add": interp._add, "mul": interp._mul,
        "sub": operator.sub, "truediv": operator.truediv, "floordiv": operator.floordiv,
        "neg": operator.neg, "lt": operator.lt, "le": operator.le, "gt": operator.gt,
        "ge": operator.ge, "eq": operator.eq, "ne": operator.ne,
    }


def _random_members(rng):
    def choices(population, weights=None, k=1):
        if k > MAX_SEQ:
            raise BudgetExceeded("result too large")
        return rng.choices(population, weights=weights, k=k)

    def getrandbits(k):
        if k > 1024:
            raise BudgetExceeded("too many bits")
        return rng.getrandbits(k)

    def seed(value):
        """Restart this ship's own random numbers from a whole number. Seeding from nothing would
        use the machine's entropy, and the same seed must always replay the same game."""
        if type(value) is not int:
            raise TypeError("random.seed needs a whole number")
        if abs(value) >= 2 ** 64:
            raise ValueError("random.seed: the number is too large")
        rng.seed(value)

    members = {k: getattr(rng, k) for k in (
        "random", "randint", "randrange", "choice", "shuffle", "sample", "uniform", "gauss")}
    members.update(choices=choices, getrandbits=getrandbits, seed=seed)
    return members


def make_std_module(name, rng):
    """The modules a ship may import. Anything that could run away or reach outside is left out."""
    if name == "math":
        members = {k: getattr(math, k) for k in (
            "sqrt", "floor", "ceil", "trunc", "fabs", "hypot", "dist", "atan2", "atan", "asin", "acos",
            "sin", "cos", "tan", "sinh", "cosh", "tanh", "log", "log2", "log10", "exp", "pow", "degrees",
            "radians", "copysign", "isclose", "fsum", "isqrt", "gcd", "lcm", "pi", "e", "tau", "inf", "nan")}
        members.update(factorial=_bounded(math.factorial, 1000), comb=_bounded(math.comb, 1000),
                       perm=_bounded(math.perm, 1000))
    elif name == "random":
        members = _random_members(rng)
    elif name == "heapq":
        members = {k: getattr(heapq, k) for k in (
            "heappush", "heappop", "heapify", "heappushpop", "nsmallest", "nlargest")}
    elif name == "collections":
        members = {"deque": collections.deque, "defaultdict": collections.defaultdict,
                   "Counter": collections.Counter}
    elif name == "itertools":
        members = {k: _as_list(getattr(itertools, k)) for k in (
            "chain", "accumulate", "combinations", "combinations_with_replacement", "permutations",
            "product", "islice", "zip_longest")}
        members["repeat"] = _repeat
    elif name == "functools":
        members = {"reduce": functools.reduce}
    elif name == "statistics":
        members = {k: getattr(statistics, k) for k in (
            "mean", "fmean", "median", "median_low", "median_high", "mode", "pstdev", "pvariance",
            "stdev", "variance")}
    elif name == "bisect":
        members = {k: getattr(bisect, k) for k in (
            "bisect", "bisect_left", "bisect_right", "insort", "insort_left", "insort_right")}
    elif name == "operator":
        members = _operator_members()
    elif name == "string":
        members = {k: getattr(string, k) for k in (
            "ascii_lowercase", "ascii_uppercase", "ascii_letters", "digits", "hexdigits", "punctuation")}
    else:
        return None
    return Module(name, members)


def new_rng(seed):
    return _random.Random(seed)
