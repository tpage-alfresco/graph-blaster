"""Runs a ship's code in its own process so a slow or greedy ship cannot hold up the others.

Every ship gets a worker process of its own, so the ships of one tick think in parallel on
separate cores, and each has its own CPU-time allowance:

* inside the worker a CPU-time timer stops a turn that has used ``turn_time_ms`` of CPU
  (CPU time, not wall time, so a busy machine does not unfairly penalise anybody);
* the parent gives up on a worker that has not answered within ``turn_wall_ms`` of wall time
  (for example one stuck in a long C-level operation), kills it and starts a fresh one;
* each worker has a memory cap.

Either way the ship does nothing that turn. Answers come back as JSON, never pickles, so a
misbehaving worker cannot make the parent run code by sending crafted data.
"""

import json
import multiprocessing
import signal
import time

from .safelang import Program, SandboxError, describe_error
from .safelang.errors import BudgetExceeded, _Fatal

ACTION_KEYS = ("type", "edge", "parcel", "upgrade", "fuse", "on")
LOAD_TIMEOUT = 30.0


def _clean(action):
    """Reduce whatever turn() returned to the few plain fields an action may have."""
    if action is None:
        return None
    if not isinstance(action, dict):
        return {"type": "invalid"}
    return {k: v for k, v in action.items()
            if k in ACTION_KEYS and (v is None or type(v) in (int, str, bool))}


def _limit_memory(megabytes):
    try:
        import resource
        limit = megabytes * 1024 * 1024
        resource.setrlimit(resource.RLIMIT_AS, (limit, limit))
    except (ImportError, ValueError, OSError):
        pass


def worker_main(conn, sources, seed, turn_budget, time_ms, memory_mb, memory_size):
    """Process entry point: load the ship once, then answer one state per request."""
    from .players import (ACTION_BUILTINS, LIBRARIES, clean_upgrade_list, memory_of, memory_problem,
                          setup_problem)
    _limit_memory(memory_mb)
    load_error = None
    program = None
    try:
        program = Program(sources, seed=seed, extra_builtins=ACTION_BUILTINS, libraries=LIBRARIES)
        if not program.has_function("turn"):
            raise SandboxError("ship.py must define a function: def turn(state):")
    except SandboxError as exc:
        program, load_error = None, str(exc)
    conn.send_bytes(json.dumps({"ready": True, "error": load_error}).encode())

    def on_timer(signum, frame):
        raise BudgetExceeded(f"used up its {time_ms} ms of CPU time for this turn")

    have_timer = hasattr(signal, "setitimer")
    if have_timer:
        signal.signal(signal.SIGVTALRM, on_timer)
    while True:
        try:
            message = conn.recv()
        except EOFError:
            return
        if message is None:
            return
        kind, state = message
        function = "setup" if kind == "setup" else "turn"
        result = {"action": None, "upgrades": [], "output": "", "error": load_error, "steps": 0,
                  "memory": None, "memory_error": None}
        if program is not None and (function == "turn" or program.has_function("setup")):
            try:
                if have_timer:
                    signal.setitimer(signal.ITIMER_VIRTUAL, time_ms / 1000)
                try:
                    value, steps = program.call(function, state, budget=turn_budget)
                    memory = memory_of(state)             # only a valid list of numbers is sent back
                    result["memory_error"] = memory_problem(memory, memory_size)
                    result["memory"] = memory if result["memory_error"] is None else None
                    if function == "turn":
                        result.update(action=_clean(value), steps=steps, error=None)
                    else:
                        result.update(upgrades=clean_upgrade_list(value), steps=steps, error=setup_problem(value))
                except (Exception, _Fatal) as exc:
                    result.update(error=describe_error(exc), memory=None, memory_error=None)
                finally:
                    if have_timer:
                        signal.setitimer(signal.ITIMER_VIRTUAL, 0)
            except _Fatal as exc:                      # the timer fired just as the turn ended
                result.update(action=None, upgrades=[], error=describe_error(exc), memory=None, memory_error=None)
            result["output"] = program.output
        elif program is not None:
            result["error"] = None                     # no setup(): buy nothing, which is fine
        conn.send_bytes(json.dumps(result).encode())


class IsolatedController:
    """Runs one team's ship.py in a worker process. Any failure makes the ship wait that turn."""

    def __init__(self, package, cfg, index=0):
        self.name = package.name
        self.team = package.team
        self.appearance = package.appearance
        self.cfg = cfg
        self.sources = package.sources
        self.seed = cfg.seed * 1000 + index
        self.steps_used = 0
        self.peak_steps = 0
        self.timeouts = 0
        self.consecutive_timeouts = 0
        self.memory_out = None        # state.me.memory as the code left it, once validated by the worker
        self.memory_error = None      # why the worker would not send it back
        self.disabled = None
        self.pid = None
        self._load_error = None
        self._ready = False
        self._pending = False
        self._proc = self._conn = None
        self._sent_at = 0.0
        self._start()

    # ----------------------------------------------------------- process management
    def _start(self):
        context = multiprocessing.get_context("spawn")
        parent, child = context.Pipe()
        self._proc = context.Process(
            target=worker_main, daemon=True,
            args=(child, self.sources, self.seed, self.cfg.turn_budget, self.cfg.turn_time_ms,
                  self.cfg.worker_memory_mb, self.cfg.memory_size))
        self._proc.start()
        child.close()
        self._conn, self._ready, self._pending = parent, False, False
        self.pid = self._proc.pid

    def _kill(self):
        if self._proc is not None and self._proc.is_alive():
            self._proc.kill()
        if self._proc is not None:
            self._proc.join(timeout=2)
        if self._conn is not None:
            self._conn.close()
        self._proc = self._conn = None

    def _wait_ready(self):
        if self._ready or self.disabled:
            return
        try:
            if self._conn.poll(LOAD_TIMEOUT):
                message = json.loads(self._conn.recv_bytes())
                self._ready = True
                self._load_error = message.get("error")
                return
            self._load_error = f"ship did not finish loading within {LOAD_TIMEOUT:.0f} seconds"
        except (EOFError, OSError):
            self._load_error = "ship process died while loading"
        self._ready = True
        self._kill()

    @property
    def load_error(self):
        self._wait_ready()
        return self._load_error or self.disabled

    def close(self):
        if self._conn is not None:
            try:
                self._conn.send(None)
            except (OSError, ValueError):
                pass
        self._kill()

    # ------------------------------------------------------------------- one turn
    def submit(self, state):
        """Send this tick's state to the worker without waiting, so all ships think at once."""
        self._send("turn", state)

    def submit_setup(self, state):
        """Send the pre-round state; the ship's optional setup() answers with upgrades to buy."""
        self._send("setup", state)

    def _send(self, kind, state):
        self._pending = False
        if self.disabled or self.load_error:
            return
        try:
            self._conn.send((kind, state))
        except (OSError, ValueError):
            self._kill()
            self._start()
            return
        self._sent_at = time.monotonic()
        self._pending = True

    def collect(self):
        """Return (action, printed output, error) for the submitted state."""
        result, error = self._receive()
        if result is None:
            return None, "", error
        return result["action"], result["output"], result["error"]

    def collect_setup(self):
        """Return (upgrade names, printed output, error) for the submitted pre-round state."""
        result, error = self._receive()
        if result is None:
            return [], "", error
        return result["upgrades"], result["output"], result["error"]

    def _receive(self):
        """The worker's answer as a dict, or (None, why not) if it did not answer in time."""
        self.memory_out = self.memory_error = None
        if not self._pending:
            return None, self.load_error
        self._pending = False
        wall = self.cfg.turn_wall_ms / 1000
        remaining = max(0.0, wall - (time.monotonic() - self._sent_at))
        try:
            if self._conn.poll(remaining):
                result = json.loads(self._conn.recv_bytes())
                self.consecutive_timeouts = 0
                self.memory_out, self.memory_error = result.get("memory"), result.get("memory_error")
                self.steps_used = result["steps"]
                self.peak_steps = max(self.peak_steps, self.steps_used)
                return result, None
            reason = f"no answer within {self.cfg.turn_wall_ms} ms"
        except (EOFError, OSError):
            reason = "ship process crashed"
        return None, self._timed_out(reason)

    def _timed_out(self, reason):
        self.timeouts += 1
        self.consecutive_timeouts += 1
        self._kill()
        if self.consecutive_timeouts >= self.cfg.max_timeouts:
            self.disabled = f"{reason}; shut down after {self.consecutive_timeouts} missed turns in a row"
            return self.disabled
        self._start()
        return f"{reason} - doing nothing; ship restarted (its global variables were reset, but state.me.memory is kept)"

    def decide(self, state):
        self.submit(state)
        return self.collect()
