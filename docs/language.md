# The language

[Back to the README](../README.md)

Ship code looks and behaves like Python, but it is a safe subset run by the game's own
interpreter, so there is no file, network, operating-system or `eval` access.

**Supported:** numbers, strings, lists, tuples, dicts, sets; `if`/`elif`/`else`, `for`, `while`,
`break`, `continue`; `def`, `lambda`, default and `*args`/`**kwargs` parameters, closures;
list/dict/set comprehensions and generator expressions (these produce lists); slicing;
f-strings; `try`/`except`/`finally`, `raise`, `assert`; `global`; tuple unpacking.

**Builtins:** `abs all any bool chr dict divmod enumerate filter float int isinstance len list map
max min ord pow print range reversed round set sorted str sum tuple zip`, and the exceptions
`Exception ValueError KeyError IndexError TypeError ZeroDivisionError ArithmeticError LookupError
AttributeError`.

**Modules:** `math` (`sqrt floor ceil hypot atan2 sin cos log exp pi inf ...`), `random`
(`random randint choice shuffle sample ...`), `heapq`, `collections` (`deque`, `defaultdict`,
`Counter`), `itertools`, `functools`, `statistics`, `bisect`, `operator`, `string`, the built-in
`navlib`, and your own `.py` files from the zip. Each is a cut-down version: anything that could
build an enormous list or reach outside the sandbox is left out, and what is there obeys the
same size and step limits as your own code. Your ship's random numbers are seeded by the game, so
a replay is identical; `random.seed(n)` restarts them from a whole number `n` and nothing else
(not `None`, and not nothing).

**Not available:** `class`, `with`, `yield`/generators, `async`, decorators, `nonlocal`, `del`,
`%` string formatting, `str.format`, any other `import`, and any name or attribute starting with
an underscore.

## Limits

**Steps.** Each turn gets a fixed budget of interpreter steps (150,000 by default, plenty for a
breadth-first search over the map). Running out ends your turn with no action. Lists and
strings are capped in size, and `range()` is capped at 100,000. `check` prints the most steps
your busiest turn used.

**Time.** Every ship runs in a process of its own, so nobody can slow anybody else down. A turn
gets **200 ms of CPU time** (`state.config.turn_time_ms`); that is CPU time, so a busy computer
does not count against you. If you use it all, or do not answer within 2 seconds of real time,
your ship **does nothing that turn**. A ship that goes quiet for 2 seconds is restarted (its
globals are reset; `state.me.memory` is kept), and one that misses 3 turns in a row is shut down
for the round. A typical search over the map uses a few milliseconds, so keep an eye on
`check`'s report if you do something clever.

`setup` has the same limits as `turn`.
