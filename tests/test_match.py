import os
import sys
import threading
import time
import unittest
from types import SimpleNamespace

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from graphblaster.cli import EXAMPLES, main, make_controllers  # noqa: E402
from graphblaster.config import Config  # noqa: E402
from graphblaster.match import Match  # noqa: E402
from graphblaster.package import ShipPackage, load_directory  # noqa: E402
from graphblaster.server import GameServer  # noqa: E402

SHIP = "def turn(state):\n    return None\n"


def plain_config(**overrides):
    """Tests run ships in-process: starting a worker process per ship would slow them down."""
    return Config(isolate_ships=False, **overrides)


def packages(*names):
    look = {"colour": "#ffffff", "accent": "#000000", "shape": "dart", "image": None, "design": None, "auto": []}
    return [ShipPackage(n, {"ship": SHIP}, dict(look), n) for n in names]


def finish(match, scores):
    """Pretend the current round ended with these scores."""
    for ship in match.game.ships:
        ship.score = scores[ship.name]
    return match.finish_round()


class MatchTests(unittest.TestCase):
    def test_first_to_n_wins_decides_the_match(self):
        match = Match(plain_config(seed=5), packages("A", "B", "C"), make_controllers, first_to=2)
        self.assertFalse(finish(match, {"A": 300, "B": 100, "C": 50}))
        match.start_round()
        self.assertFalse(finish(match, {"A": 10, "B": 400, "C": 50}))
        match.start_round()
        self.assertEqual(match.round, 3)
        self.assertTrue(finish(match, {"A": 500, "B": 0, "C": 0}))
        self.assertEqual((match.wins, match.champion, match.over), ({"A": 2, "B": 1, "C": 0}, "A", True))
        self.assertEqual([h["winners"] for h in match.history], [["A"], ["B"], ["A"]])
        self.assertEqual(match.points["A"], 810)

    def test_first_to_n_counts_the_round_wins_of_every_ship_in_a_team(self):
        ships = packages("A1", "A2", "B1")
        ships[0].team = ships[1].team = "Red"
        match = Match(plain_config(seed=5), ships, make_controllers, first_to=2)
        self.assertFalse(finish(match, {"A1": 300, "A2": 100, "B1": 50}))
        match.start_round()
        self.assertTrue(finish(match, {"A1": 10, "A2": 400, "B1": 50}))
        self.assertEqual(match.wins, {"A1": 1, "A2": 1, "B1": 0})
        self.assertEqual((match.team_wins, match.champion), ({"Red": 2, "B1": 0}, "Red"))
        self.assertEqual(match.team_points, {"Red": 810, "B1": 100})

    def test_a_match_of_n_rounds_always_plays_them_all_and_the_most_wins_then_points_take_it(self):
        match = Match(plain_config(seed=5), packages("A", "B"), make_controllers, rounds=3)
        self.assertFalse(finish(match, {"A": 300, "B": 100}))
        match.start_round()
        self.assertFalse(finish(match, {"A": 300, "B": 100}))          # A has won twice, but a third round is played
        match.start_round()
        self.assertEqual((match.round, match.first_to, match.rounds, match.series), (3, None, 3, True))
        self.assertTrue(finish(match, {"A": 0, "B": 50}))
        self.assertEqual((match.wins, match.champion, match.over), ({"A": 2, "B": 1}, "A", True))
        self.assertEqual(match.goal, "3 rounds")

    def test_rounds_decide_a_tie_in_wins_by_points(self):
        match = Match(plain_config(), packages("A", "B"), make_controllers, rounds=2)
        finish(match, {"A": 100, "B": 90})
        match.start_round()
        self.assertTrue(finish(match, {"A": 10, "B": 400}))
        self.assertEqual((match.wins, match.champion), ({"A": 1, "B": 1}, "B"))

    def test_a_single_round_is_just_a_game(self):
        match = Match(plain_config(), packages("A", "B"), make_controllers, rounds=1)
        self.assertEqual((match.rounds, match.first_to, match.series), (None, 1, False))

    def test_ships_see_how_many_rounds_there_are(self):
        seen = {}

        class Spy:
            name, appearance = "Spy", {}

            def decide(self, state):
                seen.update(state)
                return None, "", None

        match = Match(plain_config(), packages("Spy"), lambda pk, cfg: [Spy()], rounds=4)
        match.game.step()
        self.assertEqual((seen["match"]["rounds"], seen["match"]["first_to"]), (4, None))

    def test_ship_memory_lasts_the_whole_match_but_not_longer(self):
        look = {"colour": "#ffffff", "accent": "#000000", "shape": "dart", "image": None, "design": None, "auto": []}
        counter = ShipPackage("A", {"ship": "def turn(state):\n    state.me.memory[0] += 1\n"}, dict(look), "A")
        cfg = plain_config(seed=5, max_ticks=3, survival_points=0)
        match = Match(cfg, [counter] + packages("B"), make_controllers, first_to=3)
        for _ in range(3):
            match.game.step()
        self.assertEqual(match.game.ships[0].memory[0], 3)
        finish(match, {"A": 1, "B": 0})
        match.start_round()
        match.game.step()
        self.assertEqual(match.game.ships[0].memory[0], 4)               # round 2 carried on from round 1
        self.assertEqual(match.game.ships[1].memory[0], 0)
        again = Match(cfg, [counter], make_controllers, first_to=3)       # a new match starts from nothing
        again.game.step()
        self.assertEqual(again.game.ships[0].memory[0], 1)

    def test_every_round_uses_a_new_map_and_freshly_loaded_ships(self):
        match = Match(plain_config(seed=5), packages("A", "B"), make_controllers, first_to=3)
        first_game, first_controller = match.game, match.game.ships[0].controller
        finish(match, {"A": 1, "B": 0})
        match.start_round()
        self.assertEqual(match.game.cfg.seed, 6)
        self.assertIsNot(match.game, first_game)
        self.assertIsNot(match.game.ships[0].controller, first_controller)
        self.assertEqual(match.game.ships[0].score, plain_config().start_points)       # points start over
        self.assertNotEqual(first_game.map.positions, match.game.map.positions)

    def test_each_finished_round_keeps_every_ship_s_statistics_for_later_rounds(self):
        match = Match(plain_config(seed=5), packages("A", "B"), make_controllers, first_to=3)
        match.game.ships[0].kills, match.game.ships[0].victims = 2, {"B": 2}
        match.game.ships[1].deaths = 2
        finish(match, {"A": 10, "B": 5})
        match.start_round()
        stats = match.game.match_info["history"][0]["stats"]
        self.assertEqual((stats["A"]["kills"], stats["A"]["victims"], stats["B"]["deaths"]), (2, {"B": 2}, 2))
        self.assertEqual(set(stats["A"]), {"deliveries", "pickups", "deaths", "kills", "victims", "self_kills",
                                           "crashes", "bombs_dropped", "earned", "spent", "upgrades"})

    def test_the_default_seed_is_random_and_an_explicit_seed_is_kept(self):
        from graphblaster.cli import build_parser, make_config
        parser = build_parser()
        seeds = {make_config(parser.parse_args(["run"])).seed for _ in range(5)}
        self.assertGreater(len(seeds), 1)
        self.assertEqual(make_config(parser.parse_args(["run", "-s", "7"])).seed, 7)

    def test_a_tied_round_counts_as_a_win_for_each_leader(self):
        match = Match(plain_config(), packages("A", "B", "C"), make_controllers, first_to=2)
        finish(match, {"A": 200, "B": 200, "C": 0})
        self.assertEqual(match.wins, {"A": 1, "B": 1, "C": 0})

    def test_simultaneous_finishers_are_split_by_wins_then_points(self):
        match = Match(plain_config(), packages("A", "B"), make_controllers, first_to=2)
        finish(match, {"A": 100, "B": 90})
        match.start_round()
        finish(match, {"A": 50, "B": 400})
        match.start_round()
        finish(match, {"A": 300, "B": 10})          # A: 2 wins, B: 1 win - A reaches 2 first
        self.assertEqual(match.champion, "A")

    def test_single_game_is_a_match_of_one_round(self):
        match = Match(plain_config(), packages("A", "B"), make_controllers)
        self.assertTrue(finish(match, {"A": 1, "B": 2}))
        self.assertEqual(match.champion, "B")

    def test_ships_see_the_match_in_their_state(self):
        seen = {}

        class Spy:
            name, appearance = "Spy", {}

            def decide(self, state):
                seen.update(state)
                return None, "", None

        match = Match(plain_config(), packages("Spy"), lambda pk, cfg: [Spy()], first_to=3)
        match.game.step()
        self.assertEqual((seen["match"]["round"], seen["match"]["first_to"]), (1, 3))
        self.assertEqual(seen["match"]["wins"], {"Spy": 0})

    def test_ships_see_who_has_won_rounds_so_far(self):
        seen = {}

        class Spy:
            name, appearance = "A", {}

            def decide(self, state):
                seen.update(state)
                return None, "", None

        make = lambda pk, cfg: [Spy()] if pk[0].name == "A" and len(pk) == 1 else make_controllers(pk, cfg)  # noqa: E731
        match = Match(plain_config(), packages("A"), make, first_to=3)
        finish(match, {"A": 100})
        match.start_round()
        match.game.step()
        self.assertEqual((seen["match"]["round"], seen["match"]["wins"]), (2, {"A": 1}))
        self.assertEqual(seen["match"]["history"][0]["winners"], ["A"])

    def test_cli_runs_a_match_and_names_a_champion(self):
        import contextlib
        import io
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            main(["run", "-d", EXAMPLES, "-n", "30", "-w", "2", "-c", "isolate_ships=false"])
        text = out.getvalue()
        self.assertIn("Round 1", text)
        self.assertIn("wins the match", text)

    def test_cli_plays_exactly_n_rounds_and_refuses_both_modes_at_once(self):
        import contextlib
        import io
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            main(["run", "-d", EXAMPLES, "-n", "20", "-r", "3", "-c", "isolate_ships=false"])
        text = out.getvalue()
        self.assertIn("Round 3", text)
        self.assertNotIn("Round 4", text)
        self.assertIn("Match (3 rounds)", text)
        with self.assertRaises(SystemExit):
            main(["run", "-d", EXAMPLES, "-n", "5", "-r", "3", "-w", "2"])


class ServerMatchTests(unittest.TestCase):
    def test_server_plays_rounds_with_a_break_until_someone_wins_the_match(self):
        args = SimpleNamespace(dir=[EXAMPLES], examples=False, tick_ms=50, autostart=True,
                               wins=2, break_secs=0.2)
        server = GameServer(plain_config(max_ticks=8), args)
        modes, ids = set(), set()
        threading.Thread(target=server.run, daemon=True).start()
        deadline = time.time() + 60
        while server.mode != "finished" and time.time() < deadline:
            modes.add(server.mode)
            ids.add(server.game_id)
            time.sleep(0.02)
        self.assertEqual(server.mode, "finished")
        self.assertIn("intermission", modes)
        self.assertGreaterEqual(len(ids), 2)               # the viewer is told about each new map
        self.assertTrue(server.match.over)
        self.assertGreaterEqual(max(server.match.wins.values()), 2)

    def test_server_plays_exactly_the_number_of_rounds_asked_for(self):
        args = SimpleNamespace(dir=[EXAMPLES], examples=False, tick_ms=50, autostart=True,
                               wins=1, rounds=3, break_secs=0.1)
        server = GameServer(plain_config(max_ticks=6), args)
        threading.Thread(target=server.run, daemon=True).start()
        deadline = time.time() + 60
        while server.mode != "finished" and time.time() < deadline:
            time.sleep(0.02)
        self.assertEqual(server.mode, "finished")
        self.assertEqual((server.match.round, len(server.match.history)), (3, 3))


if __name__ == "__main__":
    unittest.main()
