"""Ships run in their own processes with a CPU-time allowance; these tests use real processes."""

import os
import sys
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from graphblaster.cli import EXAMPLES, make_controllers  # noqa: E402
from graphblaster.config import Config  # noqa: E402
from graphblaster.engine import Game  # noqa: E402
from graphblaster.package import ShipPackage, load_directory  # noqa: E402
from graphblaster.worker import IsolatedController  # noqa: E402

LOOK = {"colour": "#ffffff", "accent": "#000000", "shape": "dart", "image": None, "design": None, "auto": []}
HOG = "def turn(state):\n    while True:\n        pass\n"
COUNTER = """
n = 0

def turn(state):
    global n
    n += 1
    if state['hog']:
        while True:
            pass
    return move(n)
"""


def package(source, name="Test"):
    return ShipPackage(name, {"ship": source}, dict(LOOK), name)


def config(**overrides):
    base = dict(turn_budget=10 ** 9, turn_time_ms=100, turn_wall_ms=5000, max_ticks=8)
    base.update(overrides)
    return Config(**base)


class IsolatedControllerTests(unittest.TestCase):
    def controller(self, source, **overrides):
        ctl = IsolatedController(package(source), config(**overrides))
        self.addCleanup(ctl.close)
        return ctl

    def test_ship_runs_in_a_separate_process_and_returns_an_action(self):
        ctl = self.controller("def turn(state):\n    print('hi')\n    return move(7)\n")
        action, output, error = ctl.decide({"tick": 1})
        self.assertEqual((action, output, error), ({"type": "move", "edge": 7}, "hi\n", None))
        self.assertNotEqual(ctl.pid, os.getpid())

    def test_load_errors_are_reported_without_a_process_crash(self):
        ctl = self.controller("import os\ndef turn(state):\n    return None\n")
        self.assertIn("no module named 'os'", ctl.load_error)
        self.assertEqual(ctl.decide({"tick": 1})[0], None)
        ctl = self.controller("x = 1\n")
        self.assertIn("must define", ctl.load_error)

    def test_a_ship_that_runs_out_of_cpu_time_does_nothing_and_keeps_its_memory(self):
        ctl = self.controller(COUNTER)
        pid = ctl.decide({"hog": False}) and ctl.pid
        started = time.monotonic()
        action, _, error = ctl.decide({"hog": True})
        elapsed = time.monotonic() - started
        self.assertIsNone(action)
        self.assertIn("CPU time", error)
        self.assertLess(elapsed, 2.0)
        self.assertEqual(ctl.decide({"hog": False})[0], {"type": "move", "edge": 3})   # memory persisted
        self.assertEqual((ctl.pid, ctl.timeouts), (pid, 0))                            # same process

    def test_a_ship_that_does_not_answer_in_time_is_killed_and_restarted(self):
        ctl = self.controller(COUNTER, turn_time_ms=60_000, turn_wall_ms=300)
        self.assertEqual(ctl.decide({"hog": False})[0], {"type": "move", "edge": 1})
        first_pid = ctl.pid
        started = time.monotonic()
        action, _, error = ctl.decide({"hog": True})
        self.assertLess(time.monotonic() - started, 2.0)
        self.assertIsNone(action)
        self.assertIn("no answer within 300 ms", error)
        self.assertEqual(ctl.timeouts, 1)
        self.assertEqual(ctl.decide({"hog": False})[0], {"type": "move", "edge": 1})   # fresh memory
        self.assertNotEqual(ctl.pid, first_pid)

    def test_a_ship_that_keeps_timing_out_is_shut_down(self):
        ctl = self.controller(COUNTER, turn_time_ms=60_000, turn_wall_ms=200, max_timeouts=2)
        ctl.decide({"hog": True})
        action, _, error = ctl.decide({"hog": True})
        self.assertIsNone(action)
        self.assertIn("shut down", error)
        self.assertEqual(ctl.decide({"hog": False})[0], None)
        self.assertIn("shut down", ctl.load_error)

    def test_a_good_turn_resets_the_missed_turn_count(self):
        ctl = self.controller(COUNTER, turn_time_ms=60_000, turn_wall_ms=200, max_timeouts=2)
        ctl.decide({"hog": True})
        ctl.decide({"hog": False})
        ctl.decide({"hog": True})
        self.assertIsNone(ctl.disabled)

    def test_setup_runs_in_the_worker_under_the_same_time_limit(self):
        ctl = self.controller("def setup(state):\n    return ['hold', 'engine']\ndef turn(state):\n    return None\n")
        ctl.submit_setup({"tick": 0})
        self.assertEqual(ctl.collect_setup(), (["hold", "engine"], "", None))
        ctl = self.controller("def setup(state):\n    while True:\n        pass\ndef turn(state):\n    return None\n")
        ctl.submit_setup({"tick": 0})
        upgrades, _, error = ctl.collect_setup()
        self.assertEqual(upgrades, [])
        self.assertIn("CPU time", error)
        ctl = self.controller("def turn(state):\n    return None\n")                # no setup(): buys nothing
        ctl.submit_setup({"tick": 0})
        self.assertEqual(ctl.collect_setup(), ([], "", None))
        ctl = self.controller("def setup(state):\n    return 7\ndef turn(state):\n    return None\n")
        ctl.submit_setup({"tick": 0})
        self.assertIn("must return a list", ctl.collect_setup()[2])

    def test_only_plain_action_fields_come_back(self):
        ctl = self.controller("def turn(state):\n    return {'type': 'move', 'edge': 1, 'junk': [1, 2], 'f': move}\n")
        self.assertEqual(ctl.decide({})[0], {"type": "move", "edge": 1})
        ctl = self.controller("def turn(state):\n    return [1, 2, 3]\n")
        self.assertEqual(ctl.decide({})[0], {"type": "invalid"})
        ctl = self.controller("def turn(state):\n    return light(True)\n")
        self.assertEqual(ctl.decide({})[0], {"type": "light", "on": True})


class GameWithIsolatedShipsTests(unittest.TestCase):
    @staticmethod
    def examples(*names):
        packages, _ = load_directory(EXAMPLES)
        return [p for p in packages if p.name in names]

    def test_a_cpu_hog_cannot_slow_the_other_ships_down(self):
        cfg = config(turn_time_ms=150, turn_wall_ms=3000, max_ticks=6, seed=3)
        packages = self.examples("Drifter", "Shopper") + [package(HOG, "Hog")]
        game = Game(cfg, make_controllers(packages, cfg))
        self.addCleanup(game.close)
        game.step()                                   # the first tick includes starting the workers
        tick_times, errors = [], {s.name: [] for s in game.ships}
        for _ in range(5):
            started = time.monotonic()
            game.step()
            tick_times.append(time.monotonic() - started)
            for ship in game.ships:
                errors[ship.name].append(ship.error)
        self.assertLess(max(tick_times), 1.0)         # 150 ms of CPU, not seconds
        self.assertTrue(all(e is None for e in errors["Drifter"]))
        self.assertTrue(all(e is None for e in errors["Shopper"]))
        self.assertTrue(all("CPU time" in e for e in errors["Hog"]))
        hog = next(s for s in game.ships if s.name == "Hog")
        self.assertEqual(hog.last_action, "wait")     # it stood still

    def test_memory_comes_back_from_the_worker_and_survives_a_restart_and_bad_memory_is_refused(self):
        cfg = config(max_ticks=6, seed=3, memory_size=16)
        count = "def turn(state):\n    state.me.memory[0] += 1\n    return None\n"
        big = "def turn(state):\n    state.me.memory = [0] * 90000\n    return None\n"
        junk = "def turn(state):\n    state.me.memory = [[1, 2]] * 16\n    return None\n"
        packages = [package(count, "Count"), package(big, "Big"), package(junk, "Junk")]
        game = Game(cfg, make_controllers(packages, cfg))
        self.addCleanup(game.close)
        game.step()
        game.step()
        counter = game.ships[0].controller
        counter._kill()                               # the worker dies: its globals go, the saved memory stays
        counter._start()
        game.step()
        game.step()
        ships = {s.name: s for s in game.ships}
        self.assertEqual(ships["Count"].memory[0], 4)
        self.assertIsNone(ships["Count"].error)
        self.assertEqual(ships["Big"].memory, [0] * 16)
        self.assertIn("exactly 16", ships["Big"].error)
        self.assertEqual(ships["Junk"].memory, [0] * 16)
        self.assertIn("whole numbers", ships["Junk"].error)

    def test_isolated_games_play_exactly_like_in_process_games(self):
        results = []
        for isolate in (False, True):
            cfg = Config(isolate_ships=isolate, max_ticks=40, seed=2)
            game = Game(cfg, make_controllers(self.examples("Grudge", "Postie", "Boomer", "Gambler"), cfg))
            while not game.finished:
                game.step()
            game.close()
            results.append([(s.name, s.score, s.node, s.deaths, s.deliveries) for s in game.ships])
        self.assertEqual(results[0], results[1])


if __name__ == "__main__":
    unittest.main()
