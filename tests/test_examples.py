import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from graphblaster.cli import EXAMPLES, make_controllers  # noqa: E402
from graphblaster.config import Config  # noqa: E402
from graphblaster.engine import Game  # noqa: E402
from graphblaster.package import load_directory  # noqa: E402
from graphblaster.players import LIBRARIES  # noqa: E402
from graphblaster.safelang import Program  # noqa: E402

# Races between ships for the same parcel or bomb square are normal; programming errors are not.
BENIGN = ("no parcel", "already a bomb", "bomb bay is full", "has no bombs in stock")
EXAMPLE_NAMES = {"Drifter", "Postie", "Boomer", "Shopper", "Grudge", "Gambler", "Hunter", "Decoy"}


class ExampleShipTests(unittest.TestCase):
    def play(self, names, ticks=120, seed=1):
        packages, problems = load_directory(EXAMPLES)
        self.assertEqual(problems, [])
        cfg = Config(isolate_ships=False, max_ticks=ticks, seed=seed)
        game = Game(cfg, make_controllers([p for p in packages if p.name in names], cfg))
        problems = {}
        self.actions = {}
        while not game.finished:
            game.step()
            for ship in game.ships:
                self.actions.setdefault(ship.name, set()).add(ship.last_action)
                if ship.error and not any(b in ship.error for b in BENIGN):
                    problems.setdefault(ship.name, ship.error)
        return game, problems

    def test_the_whole_fleet_runs_without_errors(self):
        for seed in (1, 2, 3):
            with self.subTest(seed=seed):
                game, problems = self.play(set(EXAMPLE_NAMES), ticks=250, seed=seed)
                self.assertEqual(problems, {})
                self.assertEqual(len(game.ships), len(EXAMPLE_NAMES))

    def test_postie_delivers_alone(self):
        game, problems = self.play({"Postie"}, ticks=150)
        self.assertEqual(problems, {})
        self.assertGreaterEqual(game.ships[0].deliveries, 2)

    def test_shopper_tours_the_shops_and_earns_a_little_on_the_way(self):
        for seed in (1, 2, 3):
            with self.subTest(seed=seed):
                game, problems = self.play({"Shopper"}, ticks=400, seed=seed)
                self.assertEqual(problems, {})
                shopper = game.ships[0]
                self.assertGreaterEqual(shopper.deliveries, 1)
                self.assertGreater(shopper.upgrades["hold"] + shopper.upgrades["arsenal"], 0)
                self.assertGreater(shopper.pickups, 0)
                self.assertGreater(shopper.memory[0], 0)             # it toured, and saved its place

    def test_only_shopper_spends_its_opening_money(self):
        game, _ = self.play({"Shopper", "Postie", "Boomer", "Grudge"}, ticks=5)
        spent = {s.name: s.spent for s in game.ships}
        self.assertGreater(spent["Shopper"], 0)
        for name in ("Postie", "Boomer", "Grudge"):
            self.assertEqual(spent[name], 0, name)

    def test_boomer_and_grudge_lay_bombs(self):
        game, problems = self.play({"Boomer", "Grudge", "Postie", "Drifter"}, ticks=300)
        self.assertEqual(problems, {})
        for name in ("Boomer", "Grudge"):
            self.assertGreater(next(s for s in game.ships if s.name == name).bombs_dropped, 0, name)

    def test_duo_is_a_team_and_hunter_never_bombs_its_teammate(self):
        for seed in (1, 2, 3):
            with self.subTest(seed=seed):
                game, problems = self.play({"Hunter", "Decoy", "Postie", "Drifter"}, ticks=300, seed=seed)
                self.assertEqual(problems, {})
                teams = {s.name: s.team for s in game.ships}
                self.assertEqual((teams["Hunter"], teams["Decoy"]), ("Duo", "Duo"))
                self.assertEqual((teams["Postie"], teams["Drifter"]), ("Postie", "Drifter"))
                hunter = next(s for s in game.ships if s.name == "Hunter")
                self.assertGreater(hunter.bombs_dropped, 0)
                self.assertEqual(hunter.victims.get("Decoy", 0), 0)

    def test_shopper_clears_its_saved_memory_in_setup(self):
        packages, _ = load_directory(EXAMPLES)
        cfg = Config(isolate_ships=False, max_ticks=5, seed=1)
        shopper = [p for p in packages if p.name == "Shopper"]
        game = Game(cfg, make_controllers(shopper, cfg), memories={"Shopper": [5] * 256})
        self.assertEqual(game.ships[0].memory, [0] * 256)

    def test_grudge_saves_who_bombed_it_and_keeps_that_in_the_next_round(self):
        learned = 0
        for seed in (1, 2, 3):
            game, problems = self.play({"Grudge", "Boomer", "Hunter", "Drifter"}, ticks=300, seed=seed)
            self.assertEqual(problems, {})
            grudge = next(s for s in game.ships if s.name == "Grudge")
            bombed = sum(s.victims.get("Grudge", 0) for s in game.ships)
            if bombed:
                learned += 1
                killer = game.ships[grudge.memory[0] - 1].name
                self.assertNotEqual(killer, "Grudge")
                self.assertGreater(game.ships[grudge.memory[0] - 1].victims.get("Grudge", 0), 0)
        self.assertGreater(learned, 0)

    def test_gambler_tries_every_kind_of_action(self):
        seen = set()
        for seed in range(1, 6):
            game, problems = self.play({"Gambler", "Postie"}, ticks=400, seed=seed)
            self.assertEqual(problems, {})
            seen |= self.actions["Gambler"]
        for kind in ("move", "wait", "pickup", "drop", "bomb", "restock", "buy", "light"):
            self.assertIn(kind, seen)

    def test_the_built_in_library_is_available_to_ships_and_can_be_shadowed(self):
        self.assertIn("navlib", LIBRARIES)
        own = Program({"ship": "import navlib\ndef turn(state):\n    return navlib.VALUE\n",
                       "navlib": "VALUE = 5\n"}, libraries=LIBRARIES)
        self.assertEqual(own.call("turn", {})[0], 5)                       # the zip's own file wins
        lib = Program({"ship": "import navlib\ndef turn(state):\n    return navlib.within({'adjacent': {1: []}}, 1, 2)\n"},
                      libraries=LIBRARIES)
        self.assertEqual(lib.call("turn", {})[0], {1})


if __name__ == "__main__":
    unittest.main()
