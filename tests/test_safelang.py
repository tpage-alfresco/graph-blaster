import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from graphblaster.safelang import BudgetExceeded, Program, SandboxError, Violation  # noqa: E402


def run(source, *args, files=None, budget=100_000):
    all_files = {"ship": source}
    all_files.update(files or {})
    program = Program(all_files)
    return program.call("f", *args, budget=budget)[0]


class LanguageTests(unittest.TestCase):
    def test_basics(self):
        src = """
def f(n):
    total = 0
    for i in range(n):
        if i % 2 == 0:
            continue
        total += i
    return total
"""
        self.assertEqual(run(src, 10), 25)

    def test_comprehensions_and_slices(self):
        src = """
def f(xs):
    squares = [x * x for x in xs if x > 1]
    d = {x: x + 1 for x in xs}
    s = {x % 2 for x in xs}
    return squares, d[3], sorted(s), xs[::-1], xs[1:]
"""
        self.assertEqual(run(src, [1, 2, 3]), ([4, 9], 4, [0, 1], [3, 2, 1], [2, 3]))

    def test_closures_lambda_defaults_kwargs(self):
        src = """
def make(k):
    return lambda x: x + k

def g(a, b=2, *rest, c=5, **kw):
    return a + b + c + len(rest) + len(kw)

def f():
    add3 = make(3)
    return add3(4), g(1), g(1, 1, 9, 9, c=0, z=1), sorted([3, 1, 2], key=lambda v: -v)
"""
        self.assertEqual(run(src), (7, 8, 5, [3, 2, 1]))

    def test_globals_persist_between_calls(self):
        program = Program({"ship": "n = 0\ndef f():\n    global n\n    n += 1\n    return n\n"})
        self.assertEqual(program.call("f")[0], 1)
        self.assertEqual(program.call("f")[0], 2)

    def test_dict_dot_access(self):
        src = "def f(s):\n    s.me.x = 5\n    return s.me.x + s.me['y'] + len(s.items())\n"
        self.assertEqual(run(src, {"me": {"x": 1, "y": 2}}), 8)

    def test_try_except(self):
        src = """
def f():
    out = []
    try:
        {}['a']
    except KeyError:
        out.append('k')
    try:
        1 / 0
    except Exception as e:
        out.append('z')
    finally:
        out.append('done')
    return out
"""
        self.assertEqual(run(src), ["k", "z", "done"])

    def test_fstrings_unpacking(self):
        src = "def f():\n    a, *b = [1, 2, 3]\n    (c, d) = (4, 5)\n    return f'{a}-{b}-{c + d:03d}'\n"
        self.assertEqual(run(src), "1-[2, 3]-009")

    def test_modules(self):
        src = "import math\nfrom helpers import twice\nimport random\ndef f():\n    return twice(math.floor(2.5)), random.randint(1, 1)\n"
        self.assertEqual(run(src, files={"helpers": "def twice(x):\n    return 2 * x\n"}), (4, 1))

    def test_deterministic_random(self):
        src = "import random\ndef f():\n    return random.randint(0, 10**6)\n"
        a = Program({"ship": src}, seed=3).call("f")[0]
        b = Program({"ship": src}, seed=3).call("f")[0]
        self.assertEqual(a, b)


class StandardLibraryTests(unittest.TestCase):
    def test_math(self):
        src = """
import math
def f():
    return (math.sqrt(16), math.floor(2.7), math.hypot(3, 4), math.log2(8), math.factorial(5),
            math.comb(5, 2), round(math.degrees(math.pi)), math.gcd(12, 18), math.isclose(0.1 + 0.2, 0.3),
            math.inf > 10 ** 6, math.trunc(-2.5), math.dist([0, 0], [3, 4]))
"""
        self.assertEqual(run(src), (4.0, 2, 5.0, 3.0, 120, 10, 180, 6, True, True, -2, 5.0))

    def test_random_is_seeded_and_capped(self):
        src = "import random\ndef f():\n    return [random.randint(1, 100), random.choices('abc', k=3), random.gauss(0, 1)]\n"
        first = Program({"ship": src}, seed=9).call("f")[0]
        self.assertEqual(first, Program({"ship": src}, seed=9).call("f")[0])
        self.assertEqual(len(first[1]), 3)
        with self.assertRaises(BudgetExceeded):
            run("import random\ndef f():\n    return random.choices([1], k=10**9)\n")

    def test_random_seed_takes_a_whole_number_and_never_the_machine_entropy(self):
        src = """
import random
def refused(*args):
    try:
        random.seed(*args)
    except Exception:
        return True
    return False

def f():
    random.seed(5)
    first = random.random()
    random.seed(5)
    return [first == random.random(), refused(), refused(None), refused("x"), refused(1.5),
            refused(True), refused(2 ** 70), refused(-2 ** 70), refused(7)]
"""
        self.assertEqual(run(src), [True, True, True, True, True, True, True, True, False])

    def test_itertools_functools_statistics_bisect_operator_string_collections(self):
        src = """
import itertools, functools, statistics, bisect, operator, string, collections, heapq
def f():
    h = [5, 1, 3]
    heapq.heapify(h)
    return (
        list(itertools.combinations(range(4), 2))[:2], len(itertools.permutations(range(4))),
        len(itertools.product('ab', repeat=3)), itertools.chain([1], [2, 3]),
        itertools.accumulate([1, 2, 3]), itertools.islice(range(10), 2, 5),
        functools.reduce(lambda a, b: a * b, [1, 2, 3, 4]), statistics.mean([1, 2, 3, 4]),
        statistics.median([5, 1, 3]), bisect.bisect_left([1, 3, 5], 4), operator.itemgetter(1)([7, 8]),
        operator.add(2, 3), string.ascii_lowercase[:3], collections.Counter('aab').most_common(1), h[0])
"""
        result = run(src)
        self.assertEqual(result[0], [(0, 1), (0, 2)])
        self.assertEqual(result[1:6], (24, 8, [1, 2, 3], [1, 3, 6], [2, 3, 4]))
        self.assertEqual(result[6:], (24, 2.5, 3, 2, 8, 5, "abc", [("a", 2)], 1))

    def test_dangerous_members_are_not_available(self):
        for source in (
            "import itertools\ndef f():\n    return itertools.count()\n",
            "import itertools\ndef f():\n    return itertools.cycle([1])\n",
            "import operator\ndef f():\n    return operator.attrgetter('x')\n",
            "import operator\ndef f():\n    return operator.mod('%999d', 1)\n",
            "import functools\ndef f():\n    return functools.partial\n",
            "import math\ndef f():\n    return math.prod\n",
        ):
            with self.subTest(source=source):
                with self.assertRaises(AttributeError):
                    run(source)

    def test_blow_ups_through_the_libraries_are_capped(self):
        for body in (
            "len(itertools.permutations(range(12)))",
            "len(itertools.product(range(100), repeat=4))",
            "itertools.repeat(0, 10**9)",
            "math.factorial(10**6)",
            "operator.mul('a' * 5000, 10**6)",
            "operator.add('a' * 15000, 'b' * 15000)",
        ):
            with self.subTest(body=body):
                with self.assertRaises(BudgetExceeded):
                    run(f"import itertools, math, operator\ndef f():\n    return {body}\n")

    def test_unknown_modules_are_still_refused_with_a_helpful_list(self):
        for name in ("os", "sys", "re", "time", "json", "subprocess", "socket", "pickle"):
            with self.subTest(name=name):
                with self.assertRaises(SandboxError) as caught:
                    Program({"ship": f"import {name}\ndef f():\n    return 1\n"})
                self.assertIn("itertools", str(caught.exception))


class RejectedSourceTests(unittest.TestCase):
    def assertRejected(self, source):
        with self.assertRaises(SandboxError):
            Program({"ship": source})

    def test_forbidden_syntax(self):
        for source in (
            "import os\n",
            "from os import path\n",
            "import math.foo\n",
            "class A:\n    pass\n",
            "with open('x') as f:\n    pass\n",
            "def f():\n    yield 1\n",
            "x = open('a')\n",
            "eval('1')\n",
            "x = __import__('os')\n",
            "x = (1).__class__\n",
            "x = [].__class__.__mro__\n",
            "@dec\ndef f():\n    pass\n",
            "x = b'abc'\n",
            "async def f():\n    pass\n",
            "def f(:\n",
            "from math import *\n",
            "x = getattr(1, 'real')\n",
            "try:\n    pass\nexcept BaseException:\n    pass\n",
        ):
            with self.subTest(source=source):
                self.assertRejected(source)

    def test_missing_entry_function(self):
        program = Program({"ship": "x = 1\n"})
        with self.assertRaises(SandboxError):
            program.call("turn", {})


class RuntimeLimitTests(unittest.TestCase):
    def assertFatal(self, source, exc=(BudgetExceeded, Violation), **kwargs):
        with self.assertRaises(exc):
            run(source, **kwargs)

    def test_infinite_loop(self):
        self.assertFatal("def f():\n    while True:\n        pass\n")

    def test_infinite_loop_cannot_be_caught(self):
        self.assertFatal(
            "def f():\n    try:\n        while True:\n            pass\n"
            "    except Exception:\n        return 1\n")

    def test_runaway_recursion(self):
        self.assertFatal("def g():\n    return g()\ndef f():\n    return g()\n")

    def test_memory_bombs(self):
        for body in (
            "'a' * 10**9",
            "[0] * 10**9",
            "10 ** 10 ** 10",
            "2 ** 100000",
            "1 << 10**9",
            "list(range(10**9))",
            "'%999999999d' % 1",
            "f'{1:99999999}'",
            "''.join([('a' * 10000)] * 100000)",
        ):
            with self.subTest(body=body):
                self.assertFatal(f"def f():\n    return {body}\n")

    def test_doubling_loops(self):
        self.assertFatal("def f():\n    s = 'ab'\n    while True:\n        s = s + s\n")
        self.assertFatal("def f():\n    l = [1]\n    while True:\n        l.extend(l)\n")
        self.assertFatal("def f():\n    x = 3\n    while True:\n        x = x * x\n")


class EscapeTests(unittest.TestCase):
    def test_runtime_underscore_attributes(self):
        # Reachable only if static validation were bypassed; both layers must hold.
        from graphblaster.safelang.runtime import get_attr
        for obj in (1, "s", [], {}, (), len):
            with self.assertRaises(Violation):
                get_attr(obj, "__class__")

    def test_unlisted_methods_are_unavailable(self):
        for expr in ("'x'.format(1)", "'x'.encode()", "[].__len__", "(1).real", "{}.fromkeys"):
            with self.subTest(expr=expr):
                with self.assertRaises((SandboxError, AttributeError, Violation)):
                    run(f"def f():\n    return {expr}\n")

    def test_no_dangerous_builtins_at_runtime(self):
        for name in ("open", "eval", "exec", "type", "getattr", "globals", "__import__"):
            with self.subTest(name=name):
                with self.assertRaises((SandboxError, NameError)):
                    run(f"def f():\n    return {name}\n")

    def test_cannot_reach_attributes_via_state_or_functions(self):
        src = "def g():\n    pass\ndef f():\n    return g.__globals__\n"
        with self.assertRaises(SandboxError):
            run(src)
        with self.assertRaises(AttributeError):
            run("def g():\n    pass\ndef f():\n    return g.func\n")

    def test_set_attr_only_on_dicts(self):
        with self.assertRaises(Violation):
            run("def f():\n    x = [1]\n    x.foo = 2\n")


if __name__ == "__main__":
    unittest.main()
