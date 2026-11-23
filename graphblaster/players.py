"""Connects a ship package to the game: runs its turn() function inside the sandbox."""

import os

from .safelang import Program, SandboxError, describe_error
from .safelang.errors import _Fatal

LIB_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "lib")


def load_libraries():
    """The built-in modules ships may import, e.g. ``import navlib``."""
    libraries = {}
    for name in sorted(os.listdir(LIB_DIR)):
        if name.endswith(".py"):
            with open(os.path.join(LIB_DIR, name), encoding="utf-8") as handle:
                libraries[name[:-3]] = handle.read()
    return libraries


LIBRARIES = load_libraries()


def _parcel_id(parcel):
    return parcel.get("id") if isinstance(parcel, dict) else parcel


def move(edge):
    return {"type": "move", "edge": edge}


def bomb(fuse=None):
    return {"type": "bomb", "fuse": fuse}


def pickup(parcel):
    return {"type": "pickup", "parcel": _parcel_id(parcel)}


def drop(parcel):
    return {"type": "drop", "parcel": _parcel_id(parcel)}


def buy(upgrade):
    return {"type": "buy", "upgrade": upgrade}


def restock():
    return {"type": "restock"}


def light(on=True):
    return {"type": "light", "on": on}


MEMORY_LIMIT = 2 ** 31          # each remembered number must be a whole number in [-MEMORY_LIMIT, MEMORY_LIMIT)


def memory_problem(value, size):
    """Why `value` may not be saved as a ship's memory (a list of `size` bounded ints), or None."""
    if type(value) is not list or len(value) != size:
        return f"state.me.memory must stay a list of exactly {size} numbers"
    for number in value:
        if type(number) is not int or not -MEMORY_LIMIT <= number < MEMORY_LIMIT:
            return f"state.me.memory may only hold whole numbers from {-MEMORY_LIMIT} to {MEMORY_LIMIT - 1}"
    return None


def memory_of(state):
    """The memory list the ship's code left in the state it was given (whatever it now is)."""
    me = state.get("me") if isinstance(state, dict) else None
    return me.get("memory") if isinstance(me, dict) else None


ACTION_BUILTINS = {
    "move": move, "bomb": bomb, "pickup": pickup, "drop": drop,
    "buy": buy, "restock": restock, "light": light,
}


class SandboxController:
    """Runs one team's ship.py. Any failure just makes the ship wait for that turn."""

    def __init__(self, package, cfg, index=0):
        self.name = package.name
        self.team = package.team
        self.appearance = package.appearance
        self.budget = cfg.turn_budget
        self.steps_used = 0
        self.peak_steps = 0
        self.load_error = None
        self.program = None
        self.memory_out = None        # state.me.memory as the code left it after the last completed call
        self.seed = cfg.seed * 1000 + index
        try:
            self.program = Program(package.sources, seed=self.seed,
                                   extra_builtins=ACTION_BUILTINS, libraries=LIBRARIES)
            if not self.program.has_function("turn"):
                raise SandboxError("ship.py must define a function: def turn(state):")
        except SandboxError as exc:
            self.program = None
            self.load_error = str(exc)

    def decide(self, state):
        """Return (action, printed output, error message or None)."""
        self.memory_out = None
        if self.program is None:
            return None, "", self.load_error
        try:
            action, self.steps_used = self.program.call("turn", state, budget=self.budget)
            self.peak_steps = max(self.peak_steps, self.steps_used)
            self.memory_out = memory_of(state)
            return action, self.program.output, None
        except (Exception, _Fatal) as exc:
            return None, self.program.output, describe_error(exc)

    def setup(self, state):
        """The optional pre-round hook. Return (upgrade names to buy, printed output, error or None)."""
        self.memory_out = None
        if self.program is None or not self.program.has_function("setup"):
            return [], "", self.load_error
        try:
            result, _ = self.program.call("setup", state, budget=self.budget)
            self.memory_out = memory_of(state)
            return clean_upgrade_list(result), self.program.output, setup_problem(result)
        except (Exception, _Fatal) as exc:
            return [], self.program.output, describe_error(exc)


def setup_problem(result):
    if result is None or isinstance(result, (list, tuple)):
        return None
    return "setup() must return a list of upgrade names, e.g. ['engine', 'hold']"


def clean_upgrade_list(result):
    """The list of upgrade names setup() returned, or [] if it returned anything else."""
    if isinstance(result, (list, tuple)):
        return [name for name in result[:60] if isinstance(name, str) and len(name) <= 20]
    return []
