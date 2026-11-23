"""Safe Python-subset sandbox used to run ship code.

Usage::

    program = Program({"ship": source_text, "helpers": other_source}, seed=1)
    result = program.call("turn", state, budget=200_000)
"""

from .errors import BudgetExceeded, SandboxError, Violation, _Fatal
from .interp import Machine, UserFunction
from .validate import parse_checked

DEFAULT_LOAD_BUDGET = 500_000
DEFAULT_TURN_BUDGET = 150_000

__all__ = ["Program", "SandboxError", "BudgetExceeded", "Violation", "describe_error"]


def describe_error(exc):
    """One-line, human-readable description of a failure inside ship code."""
    line = getattr(exc, "gb_line", None)
    filename = getattr(exc, "gb_file", None) or "ship.py"
    where = f" ({filename} line {line})" if line else ""
    if isinstance(exc, SandboxError):
        return str(exc)
    if isinstance(exc, _Fatal):
        return f"{exc}{where}"
    return f"{type(exc).__name__}: {exc}{where}"


class Program:
    def __init__(self, files, entry="ship", seed=0, extra_builtins=None,
                 load_budget=DEFAULT_LOAD_BUDGET, libraries=None):
        """``files`` maps module name (file stem) to source text; ``libraries`` holds built-in
        modules a ship may import when it has no file of that name."""
        if entry not in files:
            raise SandboxError(f"missing {entry}.py")
        for name, source in files.items():
            parse_checked(source, name + ".py")
        self.machine = Machine(files, seed, extra_builtins, libraries)
        self.machine.reset_turn(load_budget)
        try:
            self.namespace = self.machine.run_module(entry, files[entry])
        except SandboxError:
            raise
        except (Exception, _Fatal) as exc:
            raise SandboxError(f"error while loading: {describe_error(exc)}") from None

    @property
    def output(self):
        return "".join(self.machine.output)

    def has_function(self, name):
        return isinstance(self.namespace.get(name), UserFunction)

    def call(self, name, *args, budget=DEFAULT_TURN_BUDGET):
        """Call a top-level function; returns (result, steps_used)."""
        func = self.namespace.get(name)
        if not isinstance(func, UserFunction):
            raise SandboxError(f"ship.py must define a function called {name}()")
        self.machine.reset_turn(budget)
        result = func(*args)
        return result, budget - self.machine.steps
