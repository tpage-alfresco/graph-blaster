import math
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from graphblaster.config import Config  # noqa: E402
from graphblaster.engine import Game  # noqa: E402
from graphblaster.mapgen import bfs  # noqa: E402
from graphblaster import players  # noqa: E402


class Scripted:
    """A controller that returns whatever ``self.action`` is set to."""

    def __init__(self, name):
        self.name = name
        self.appearance = {}
        self.action = None

    def decide(self, state):
        self.last_state = state
        return self.action, "", None


def make_game(names=("A", "B"), **overrides):
    overrides.setdefault("survival_points", 0)        # tests that count points exactly leave this off
    cfg = Config().override(**overrides)
    controllers = [Scripted(n) for n in names]
    return Game(cfg, controllers), controllers


def bomb(bomb_id, node, timer, owner, reach=2):
    return {"id": bomb_id, "node": node, "timer": timer, "fuse": timer, "owner": owner, "range": reach}


def parcel(parcel_id, colour="red", weight=1):
    return {"id": parcel_id, "colour": colour, "weight": weight}


def far_node(game, origin, at_least):
    return next(n for n in game.map.adjacent if game.map.hops[origin][n] >= at_least)


class MapTests(unittest.TestCase):
    def test_graph_is_connected_planar_grid_with_sparse_planets(self):
        for seed in range(1, 6):
            game, _ = make_game(seed=seed)
            m = game.map
            self.assertEqual(len(m.hops[0]), len(m.positions))
            self.assertEqual(len(m.planets), 12)
            self.assertLess(len(m.planets), len(m.positions) / 3)
            self.assertEqual(sum(1 for p in m.planets if p["armoury"]), 3)
            self.assertTrue(all(len(adj) >= 2 for adj in m.adjacent.values()))
            self.assertTrue(_no_crossings(m))

    def test_long_edges_are_split_so_every_edge_is_one_step(self):
        game, _ = make_game()
        m = game.map
        grid_nodes = 10 * 7
        self.assertGreater(len(m.positions), grid_nodes)       # stepping-stone nodes were added
        planet_nodes = {p["node"] for p in m.planets}
        self.assertTrue(any(n >= grid_nodes and n not in planet_nodes for n in m.adjacent))
        longest = max(math.hypot(m.positions[a][0] - m.positions[b][0],
                                 m.positions[a][1] - m.positions[b][1]) for a, b in m.edges)
        self.assertLess(longest, 1.3)
        self.assertNotIn("cost", m.static_view()["edges"][0])

    def test_blast_reaches_n_edges_in_all_directions(self):
        game, _ = make_game()
        m = game.map
        origin = next(n for n in m.adjacent if len(m.adjacent[n]) >= 3)
        nodes, edges = m.blast(origin, 2)
        self.assertEqual(nodes, {n for n, d in m.hops[origin].items() if d <= 2})
        for e in edges:
            a, b = m.edges[e]
            self.assertLess(min(m.hops[origin][a], m.hops[origin][b]), 2)
        self.assertEqual(m.blast(origin, 0)[0], {origin})


def _no_crossings(m):
    def ccw(a, b, c):
        return (c[1] - a[1]) * (b[0] - a[0]) > (b[1] - a[1]) * (c[0] - a[0])

    def cross(e1, e2):
        if set(e1) & set(e2):
            return False
        a, b, c, d = (m.positions[i] for i in (e1[0], e1[1], e2[0], e2[1]))
        return ccw(a, c, d) != ccw(b, c, d) and ccw(a, b, c) != ccw(a, b, d)

    return not any(cross(m.edges[i], m.edges[j])
                   for i in range(len(m.edges)) for j in range(i + 1, len(m.edges)))


class ActionTests(unittest.TestCase):
    def test_move_goes_to_the_next_node_in_one_tick(self):
        game, (a, _) = make_game()
        ship = game.ships[0]
        edge, to = game.map.adjacent[ship.node][0]
        a.action = players.move(edge)
        game.step()
        self.assertEqual(ship.node, to)

    def test_no_action_waits_without_error(self):
        game, (a, _) = make_game()
        ship = game.ships[0]
        start = ship.node
        game.step()
        self.assertEqual(ship.node, start)
        self.assertIsNone(ship.error)

    def test_move_along_foreign_edge_is_rejected(self):
        game, (a, _) = make_game()
        ship = game.ships[0]
        start = ship.node
        foreign = next(i for i, (x, y) in enumerate(game.map.edges) if start not in (x, y))
        a.action = players.move(foreign)
        game.step()
        self.assertIn("does not touch", ship.error)
        self.assertEqual(ship.node, start)

    def test_garbage_actions_do_not_crash(self):
        game, (a, _) = make_game()
        for garbage in (5, "move", {"type": "brake"}, {"type": "fly"}, {"type": "move"}, {"type": "move", "edge": "1"}, []):
            a.action = garbage
            game.step()
            self.assertTrue(game.ships[0].error)

    def test_pickup_and_capacity_and_delivery(self):
        game, (a, _) = make_game()
        ship = game.ships[0]
        planet = game.map.planets[0]
        ship.node = planet["node"]
        ship.upgrades["hold"] = 1
        game.parcels[planet["name"]] = [parcel(901, "red"), parcel(902, "blue"), parcel(903, "green")]
        for pid in (901, 902, 903):
            a.action = players.pickup(pid)
            game.step()
        self.assertEqual([p["id"] for p in ship.cargo], [901, 902])
        self.assertIn("full", ship.error)
        target = game.map.planets[1]
        game.requests = [{"id": 777, "colour": "red", "planet": target["name"], "reward": 100, "expires": 999}]
        ship.node = target["node"]
        before = ship.score
        a.action = players.drop(parcel(901))
        game.step()
        self.assertEqual(ship.score, before + 100)
        self.assertEqual(ship.deliveries, 1)
        self.assertNotIn(901, [p["id"] for p in ship.cargo])

    def test_dropping_the_wrong_colour_at_a_planet_leaves_it_there_without_scoring(self):
        game, (a, _) = make_game()
        ship = game.ships[0]
        planet = game.map.planets[0]
        ship.node, ship.cargo = planet["node"], [parcel(5, "blue")]
        game.parcels[planet["name"]] = []
        game.requests = [{"id": 1, "colour": "red", "planet": planet["name"], "reward": 100, "expires": 999}]
        a.action = players.drop(5)
        game.step()
        self.assertEqual((ship.score, ship.cargo, ship.deliveries, ship.error), (game.cfg.start_points, [], 0, None))
        self.assertIn(5, [p["id"] for p in game.parcels[planet["name"]]])
        dropped = [e for e in game.history if e["type"] == "drop"]
        self.assertEqual((dropped[0]["planet"], dropped[0]["colour"]), (planet["name"], "blue"))
        a.action = players.pickup(5)                             # and it can be picked up again
        game.step()
        self.assertEqual([p["id"] for p in ship.cargo], [5])

    def test_a_planet_with_no_room_destroys_a_dropped_parcel_instead_of_refusing_it(self):
        game, (a, _) = make_game()
        ship = game.ships[0]
        planet = game.map.planets[0]
        ship.node, ship.cargo = planet["node"], [parcel(5, "blue")]
        game.parcels[planet["name"]] = [parcel(100 + i, "green") for i in range(game.cfg.max_parcels_per_planet)]
        game.requests = []
        a.action = players.drop(5)
        game.step()
        self.assertEqual((ship.cargo, ship.error), ([], None))
        self.assertNotIn(5, [p["id"] for p in game.parcels[planet["name"]]])
        self.assertIsNone([e for e in game.history if e["type"] == "drop"][0]["planet"])

    def test_the_ship_that_loses_a_race_to_a_request_leaves_its_parcel_on_the_planet(self):
        game, (a, b) = make_game()
        planet = game.map.planets[0]
        game.parcels[planet["name"]] = []
        for ship, pid in zip(game.ships, (11, 12)):
            ship.node, ship.cargo = planet["node"], [parcel(pid, "red")]
        game.requests = [{"id": 1, "colour": "red", "planet": planet["name"], "reward": 100, "expires": 999}]
        a.action, b.action = players.drop(11), players.drop(12)
        game.step()
        winners = [s for s in game.ships if s.deliveries == 1]
        self.assertEqual(len(winners), 1)
        loser = next(s for s in game.ships if s.deliveries == 0)
        self.assertEqual((loser.cargo, loser.score), ([], game.cfg.start_points))
        self.assertEqual(len(game.parcels[planet["name"]]), 1)

    def test_restock_only_at_armoury_with_stock(self):
        game, (a, _) = make_game()
        ship = game.ships[0]
        armoury = next(p for p in game.map.planets if p["armoury"])
        plain = next(p for p in game.map.planets if not p["armoury"])
        ship.node = plain["node"]
        a.action = players.restock()
        game.step()
        self.assertIn("armoury", ship.error)
        ship.node, ship.bombs = armoury["node"], 0
        game.step()
        self.assertEqual(ship.bombs, 1)
        self.assertEqual(game.stock[armoury["name"]], game.cfg.armoury_stock - 1)


class BombTests(unittest.TestCase):
    def test_bomb_countdown_and_self_destruction(self):
        game, (a, _) = make_game()
        ship = game.ships[0]
        a.action = players.bomb()
        game.step()
        a.action = None
        self.assertEqual(game.bombs[0]["timer"], game.cfg.bomb_timer - 1)
        for _ in range(game.cfg.bomb_timer - 1):
            self.assertTrue(ship.alive)
            game.step()
        self.assertFalse(ship.alive)
        self.assertEqual(ship.score, game.cfg.start_points - game.cfg.death_penalty)
        self.assertEqual(game.bombs, [])

    def test_blast_kills_within_range_only_and_destroys_cargo(self):
        game, _ = make_game(names=("A", "B", "C"))
        origin = game.ships[0].node
        near = next(n for n in game.map.adjacent if game.map.hops[origin][n] == game.cfg.blast_range)
        far = far_node(game, origin, game.cfg.blast_range + 1)
        game.ships[1].node, game.ships[1].cargo = near, [parcel(1), parcel(2, "blue", 2)]
        game.ships[2].node = far
        game.bombs = [bomb(500, origin, 1, "A")]
        game.step()
        self.assertFalse(game.ships[0].alive)
        self.assertFalse(game.ships[1].alive)
        self.assertEqual(game.ships[1].cargo, [])
        self.assertTrue(game.ships[2].alive)
        self.assertEqual(game.ships[1].score, game.cfg.start_points - game.cfg.death_penalty)

    def test_chain_reaction(self):
        game, _ = make_game(names=("A",))
        origin = game.ships[0].node
        second = next(n for n in game.map.adjacent if game.map.hops[origin][n] == 1)
        game.bombs = [bomb(1, origin, 1, "A"), bomb(2, second, 4, "A")]
        game.step()
        self.assertEqual(game.bombs, [])
        self.assertEqual(len(game.explosions), 2)

    def test_respawn_after_delay(self):
        game, _ = make_game(names=("A",))
        game.bombs = [bomb(1, game.ships[0].node, 1, "A")]
        game.step()
        self.assertFalse(game.ships[0].alive)
        for _ in range(game.cfg.respawn_delay):
            game.step()
        self.assertTrue(game.ships[0].alive)
        self.assertEqual(game.ships[0].bombs, game.cfg.start_bombs)

    def test_only_one_bomb_per_node_and_inventory(self):
        game, (a, _) = make_game()
        ship = game.ships[0]
        ship.bombs = 2
        a.action = players.bomb()
        game.step()
        game.step()
        self.assertIn("already a bomb", ship.error)
        self.assertEqual(ship.bombs, 1)


def plain_edge(game):
    """(edge id, u, v) for an edge whose ends are both empty space."""
    return next((i, a, b) for i, (a, b) in enumerate(game.map.edges)
                if a not in game.planet_at and b not in game.planet_at)


class DropTests(unittest.TestCase):
    def test_dropping_in_open_space_throws_a_parcel_away(self):
        game, (a, _) = make_game()
        ship = game.ships[0]
        ship.node = plain_edge(game)[1]
        ship.cargo = [parcel(71), parcel(72, "blue")]
        a.action = players.drop(parcel(71))
        game.step()
        self.assertEqual([p["id"] for p in ship.cargo], [72])
        self.assertIsNone(ship.error)
        self.assertFalse(any(p["id"] == 71 for ps in game.parcels.values() for p in ps))
        dropped = [e for e in game.history if e["type"] == "drop"]
        self.assertEqual((dropped[0]["planet"], dropped[0]["node"]), (None, ship.node))

    def test_cannot_drop_what_you_do_not_carry(self):
        game, (a, _) = make_game()
        a.action = players.drop(999)
        game.step()
        self.assertIn("not carrying", game.ships[0].error)

    def test_the_old_jettison_and_drop_bomb_names_are_gone(self):
        self.assertNotIn("jettison", players.ACTION_BUILTINS)
        self.assertNotIn("drop_bomb", players.ACTION_BUILTINS)
        self.assertEqual(players.bomb(3), {"type": "bomb", "fuse": 3})


class LightTests(unittest.TestCase):
    @staticmethod
    def lights_seen_by(controller):
        return {s["name"]: s["light"] for s in controller.last_state["ships"]}

    def test_the_light_starts_off_and_everyone_sees_it_the_tick_after_it_changes(self):
        game, (a, b) = make_game()
        game.step()
        self.assertEqual(self.lights_seen_by(b), {"A": False, "B": False})
        a.action = players.light(True)
        game.step()
        self.assertEqual(self.lights_seen_by(b)["A"], False)           # everyone acted on the same snapshot
        a.action = None
        game.step()
        self.assertEqual(self.lights_seen_by(b)["A"], True)
        self.assertTrue(b.last_state["ships"][0]["light"])
        a.action = players.light(False)
        game.step()
        a.action = None
        game.step()
        self.assertEqual(self.lights_seen_by(b)["A"], False)

    def test_light_defaults_to_on_and_uses_up_the_turn(self):
        game, (a, _) = make_game()
        node = game.ships[0].node
        a.action = players.light()
        game.step()
        self.assertTrue(game.ships[0].light)
        self.assertEqual((game.ships[0].node, game.ships[0].last_action, game.ships[0].error), (node, "light", None))

    def test_the_light_must_be_true_or_false(self):
        game, (a, _) = make_game()
        a.action = {"type": "light", "on": "yes"}
        game.step()
        self.assertIn("True or False", game.ships[0].error)
        self.assertFalse(game.ships[0].light)

    def test_a_destroyed_ship_loses_its_light(self):
        game, _ = make_game()
        ship = game.ships[0]
        ship.light = True
        game._wreck(ship)
        self.assertFalse(ship.light)


class MemoryTests(unittest.TestCase):
    ZEROS = [0] * 256

    def test_every_ship_gets_its_own_zeroed_memory_and_nobody_else_sees_it(self):
        game, (a, b) = make_game()
        game.step()
        self.assertEqual(a.last_state["me"]["memory"], self.ZEROS)
        theirs = next(s for s in a.last_state["ships"] if s["name"] == "B")
        self.assertNotIn("memory", theirs)
        self.assertNotIn("memory", game._base_state()["ships"][0])

    def test_what_the_code_leaves_in_memory_is_kept_for_the_next_turn(self):
        game, (a, b) = make_game()
        a.memory_out = [7] + [0] * 254 + [-9]
        game.step()
        a.memory_out = None
        game.step()
        self.assertEqual(a.last_state["me"]["memory"][0], 7)
        self.assertEqual(a.last_state["me"]["memory"][255], -9)
        self.assertEqual(b.last_state["me"]["memory"], self.ZEROS)
        self.assertIsNone(game.ships[0].error)

    def test_memory_that_is_not_256_small_numbers_is_refused_and_the_old_memory_kept(self):
        bad = {
            "too short": [0] * 255,
            "too long": [0] * 257,
            "a huge list": [0] * 100_000,
            "not a list": "hello",
            "a tuple": tuple(self.ZEROS),
            "a float": [1.5] + [0] * 255,
            "a boolean": [True] + [0] * 255,
            "a string inside": ["1"] + [0] * 255,
            "a list inside": [[1]] + [0] * 255,
            "too big": [2 ** 31] + [0] * 255,
            "too small": [-2 ** 31 - 1] + [0] * 255,
        }
        for label, value in bad.items():
            with self.subTest(label):
                game, (a, _) = make_game()
                a.memory_out = [5] + [0] * 255
                game.step()
                a.memory_out = value
                game.step()
                self.assertIn("state.me.memory", game.ships[0].error)
                self.assertIn("not saved", game.ships[0].error)
                self.assertEqual(game.ships[0].memory[0], 5)
        game, (a, _) = make_game()
        a.memory_out = [2 ** 31 - 1, -2 ** 31] + [0] * 254                  # the extremes are fine
        game.step()
        self.assertEqual((game.ships[0].error, game.ships[0].memory[:2]), (None, [2 ** 31 - 1, -2 ** 31]))

    def test_memory_survives_into_a_later_game_that_shares_the_store(self):
        store = {}
        cfg = Config().override(survival_points=0)
        first = Game(cfg, [Scripted("A")], memories=store)
        first.ships[0].controller.memory_out = [3] + [0] * 255
        first.step()
        second = Game(cfg, [Scripted("A"), Scripted("B")], memories=store)
        second.step()
        self.assertEqual(second.ships[0].controller.last_state["me"]["memory"][0], 3)
        self.assertEqual(second.ships[1].controller.last_state["me"]["memory"], self.ZEROS)

    def test_memory_size_can_be_changed_and_a_store_of_the_wrong_size_is_ignored(self):
        cfg = Config().override(survival_points=0, memory_size=8)
        game = Game(cfg, [Scripted("A")], memories={"A": [4] * 256})
        game.step()
        self.assertEqual(game.ships[0].controller.last_state["me"]["memory"], [0] * 8)
        self.assertEqual(game.cfg.public()["memory_size"], 8)

    def test_a_real_ship_can_read_and_write_its_memory_in_place_and_in_setup(self):
        from graphblaster.package import ShipPackage
        from graphblaster.players import SandboxController
        look = {"colour": "#ffffff", "accent": "#000000", "shape": "dart", "image": None, "design": None, "auto": []}
        source = ("def setup(state):\n    state.me.memory[1] = 40\n    return []\n"
                  "def turn(state):\n    state.me.memory[0] += 1\n    return None\n")
        cfg = Config(isolate_ships=False, survival_points=0)
        game = Game(cfg, [SandboxController(ShipPackage("S", {"ship": source}, look, "S"), cfg)])
        self.assertEqual(game.ships[0].memory[1], 40)
        for _ in range(3):
            game.step()
        self.assertEqual(game.ships[0].memory[:2], [3, 40])
        replace = ("def turn(state):\n    state.me.memory = [9] * 256\n    return None\n")
        game = Game(cfg, [SandboxController(ShipPackage("R", {"ship": replace}, look, "R"), cfg)])
        game.step()
        self.assertEqual(game.ships[0].memory, [9] * 256)
        grow = "def turn(state):\n    state.me.memory.append(1)\n    return None\n"
        game = Game(cfg, [SandboxController(ShipPackage("G", {"ship": grow}, look, "G"), cfg)])
        game.step()
        self.assertIn("exactly 256", game.ships[0].error)
        self.assertEqual(game.ships[0].memory, self.ZEROS)

    def test_a_turn_that_crashes_saves_nothing(self):
        from graphblaster.package import ShipPackage
        from graphblaster.players import SandboxController
        look = {"colour": "#ffffff", "accent": "#000000", "shape": "dart", "image": None, "design": None, "auto": []}
        source = "def turn(state):\n    state.me.memory[0] = 5\n    return 1 / 0\n"
        cfg = Config(isolate_ships=False, survival_points=0)
        game = Game(cfg, [SandboxController(ShipPackage("C", {"ship": source}, look, "C"), cfg)])
        game.step()
        self.assertEqual(game.ships[0].memory[0], 0)


class CollisionTests(unittest.TestCase):
    def setup_pair(self, **overrides):
        game, controllers = make_game(**overrides)
        edge, u, v = plain_edge(game)
        game.ships[0].node, game.ships[1].node = u, v
        game.bombs = []
        return game, controllers, edge, u, v

    def test_moving_onto_another_ship_destroys_both(self):
        game, (a, b), edge, u, v = self.setup_pair()
        game.ships[0].cargo = [parcel(1)]
        a.action = players.move(edge)
        game.step()
        for ship in game.ships:
            self.assertFalse(ship.alive)
            self.assertEqual(ship.score, game.cfg.start_points - game.cfg.death_penalty)
        self.assertEqual(game.ships[0].cargo, [])
        self.assertTrue(any("crashed" in e["text"] for e in game.events))
        self.assertTrue(any(x["node"] == v for x in game.explosions))

    def test_ships_swapping_along_an_edge_crash(self):
        game, (a, b), edge, u, v = self.setup_pair()
        a.action = b.action = players.move(edge)
        game.step()
        self.assertFalse(game.ships[0].alive)
        self.assertFalse(game.ships[1].alive)

    def test_ships_can_share_a_planet(self):
        game, (a, b) = make_game()
        planet = game.map.planets[0]
        _, u = next((e, to) for e, to in game.map.adjacent[planet["node"]])
        edge = next(e for e, to in game.map.adjacent[u] if to == planet["node"])
        game.ships[0].node, game.ships[1].node = u, planet["node"]
        a.action = players.move(edge)
        game.step()
        self.assertTrue(game.ships[0].alive and game.ships[1].alive)
        self.assertEqual(game.ships[0].node, planet["node"])

    def test_flying_into_a_bomb_sets_it_off(self):
        game, (a, b), edge, u, v = self.setup_pair()
        game.ships[1].node = far_node(game, v, game.cfg.blast_range + 2)
        game.bombs = [bomb(900, v, 4, "B")]
        a.action = players.move(edge)
        game.step()
        self.assertFalse(game.ships[0].alive)
        self.assertTrue(game.ships[1].alive)
        self.assertEqual(game.bombs, [])
        self.assertTrue(any("flew into" in e["text"] for e in game.events))

    def test_collisions_can_be_switched_off(self):
        game, (a, b), edge, u, v = self.setup_pair(collisions=False)
        a.action = players.move(edge)
        game.step()
        self.assertTrue(game.ships[0].alive and game.ships[1].alive)

    def test_respawn_avoids_occupied_nodes(self):
        game, _ = make_game(names=("A", "B"))
        game.ships[0].alive, game.ships[0].node = False, None
        occupied = game.ships[1].node
        for _ in range(30):
            self.assertNotEqual(game._safe_node(), occupied)


class DifficultyTests(unittest.TestCase):
    def test_easy_edges_connect_everything_and_all_four_levels_exist(self):
        for seed in range(1, 6):
            game, _ = make_game(seed=seed)
            m = game.map
            self.assertEqual(set(m.difficulty), {1, 2, 3, 4})
            easy = {n: [] for n in m.adjacent}
            for i, (a, b) in enumerate(m.edges):
                if m.difficulty[i] == 1:
                    easy[a].append(b)
                    easy[b].append(a)
            self.assertEqual(len(bfs(easy, 0)), len(m.positions))

    def test_harder_edges_are_shortcuts_through_the_easy_network(self):
        game, _ = make_game()
        m = game.map
        easy = {n: [] for n in m.adjacent}
        for i, (a, b) in enumerate(m.edges):
            if m.difficulty[i] == 1:
                easy[a].append(b)
                easy[b].append(a)
        for i, (a, b) in enumerate(m.edges):
            if m.difficulty[i] > 1:
                self.assertGreater(bfs(easy, a)[b], 1)

    def test_ships_start_limited_to_easy_edges_and_speed_unlocks_harder_ones(self):
        game, (a, _) = make_game()
        ship = game.ships[0]
        hard = next((i, u, v) for i, (u, v) in enumerate(game.map.edges) if game.map.difficulty[i] == 4)
        ship.node = hard[1]
        a.action = players.move(hard[0])
        game.step()
        self.assertIn("difficulty", ship.error)
        self.assertEqual(ship.node, hard[1])
        ship.upgrades["engine"] = 3
        game.step()
        self.assertEqual(ship.node, hard[2])

    def test_view_exposes_difficulty_to_ship_code(self):
        game, _ = make_game()
        view = game.map.static_view()
        self.assertTrue(all("difficulty" in e for e in view["edges"]))
        self.assertTrue(all("difficulty" in link for links in view["adjacent"].values() for link in links))


class WeightTests(unittest.TestCase):
    def test_light_only_until_strength_is_bought(self):
        game, (a, _) = make_game()
        ship = game.ships[0]
        planet = game.map.planets[0]
        ship.node = planet["node"]
        game.parcels[planet["name"]] = [parcel(1, "red", 2)]
        a.action = players.pickup(1)
        game.step()
        self.assertIn("lift", ship.error)
        ship.upgrades["crane"] = 1
        game.step()
        self.assertEqual([p["id"] for p in ship.cargo], [1])

    def test_heavier_parcels_pay_a_bonus(self):
        game, (a, _) = make_game()
        ship = game.ships[0]
        planet = game.map.planets[0]
        ship.node, ship.cargo = planet["node"], [parcel(1, "red", 3)]
        game.requests = [{"id": 9, "colour": "red", "planet": planet["name"], "reward": 100, "expires": 999}]
        a.action = players.drop(1)
        game.step()
        self.assertEqual(ship.score, game.cfg.start_points + 100 + 2 * game.cfg.weight_bonus)


class UpgradeTests(unittest.TestCase):
    def at_workshop(self, **overrides):
        game, controllers = make_game(**overrides)
        shop = next(p for p in game.map.planets if p["workshop"])
        game.ships[0].node = shop["node"]
        return game, controllers, shop

    def test_buying_spends_points_and_levels_up(self):
        game, (a, _), shop = self.at_workshop()
        ship = game.ships[0]
        price = game.cfg.upgrade_price["engine"]
        ship.score = 500
        a.action = players.buy("engine")
        game.step()
        self.assertEqual(ship.upgrades["engine"], 1)
        self.assertEqual(ship.score, 500 - price)
        self.assertEqual(ship.spent, price)

    def test_cannot_overspend_or_buy_away_from_a_workshop_or_beyond_max(self):
        game, (a, _), shop = self.at_workshop()
        ship = game.ships[0]
        ship.score = game.cfg.upgrade_price["warhead"] - 1
        a.action = players.buy("warhead")
        game.step()
        self.assertIn("costs", ship.error)
        self.assertEqual(ship.score, game.cfg.upgrade_price["warhead"] - 1)
        a.action = players.buy("teleport")
        game.step()
        self.assertIn("unknown upgrade", ship.error)
        ship.upgrades["hold"] = game.cfg.upgrade_levels
        ship.score = 10_000
        a.action = players.buy("hold")
        game.step()
        self.assertIn("maximum", ship.error)
        ship.node = next(p["node"] for p in game.map.planets if not p["workshop"])
        a.action = players.buy("engine")
        game.step()
        self.assertIn("workshop", ship.error)

    def test_storage_raises_capacity(self):
        game, (a, _) = make_game()
        ship = game.ships[0]
        planet = game.map.planets[0]
        ship.node = planet["node"]
        ship.upgrades["hold"] = 1
        game.parcels[planet["name"]] = [parcel(i) for i in (1, 2, 3)]
        for i in (1, 2, 3):
            a.action = players.pickup(i)
            game.step()
        self.assertEqual(len(ship.cargo), game.cfg.cargo_capacity + 1)

    def test_radius_makes_bigger_bombs(self):
        game, (a, _) = make_game()
        ship = game.ships[0]
        ship.upgrades["warhead"] = 2
        a.action = players.bomb()
        game.step()
        self.assertEqual(game.bombs[0]["range"], game.cfg.blast_range + 2)

    def test_armour_makes_the_outer_rings_of_a_blast_harmless(self):
        game, _ = make_game(names=("A", "B", "C"))
        origin = game.ships[0].node
        reach = game.cfg.blast_range
        def ring(d, skip=0):
            return [n for n in game.map.adjacent if game.map.hops[origin][n] == d][skip]

        game.ships[0].node = far_node(game, origin, reach + 2)
        game.ships[1].node, game.ships[2].node = ring(reach), ring(reach, 1)
        game.ships[1].upgrades["hull"] = 1
        game.bombs = [bomb(1, origin, 1, "A", reach)]
        game.step()
        self.assertTrue(game.ships[1].alive)          # armoured: outer ring no longer hurts
        self.assertFalse(game.ships[2].alive)         # unarmoured: same spot is deadly
        game.ships[1].node = ring(reach - 1)
        game.bombs = [bomb(2, origin, 1, "A", reach)]
        game.step()
        self.assertFalse(game.ships[1].alive)         # hull 1 does not cover the next ring in

    def test_upgrades_survive_destruction(self):
        game, _ = make_game(names=("A",))
        game.ships[0].upgrades["engine"] = 2
        game.bombs = [bomb(1, game.ships[0].node, 1, "A")]
        game.step()
        self.assertFalse(game.ships[0].alive)
        self.assertEqual(game.ships[0].upgrades["engine"], 2)


class UpgradeRulesTests(unittest.TestCase):
    SOLD = ("warhead", "hull", "hold", "arsenal", "crane", "engine", "targeting")

    def test_every_upgrade_has_the_same_levels_and_a_constant_price_per_level(self):
        game, (a, _) = make_game()
        ship = game.ships[0]
        shop = next(p for p in game.map.planets if p["workshop"])
        ship.node = shop["node"]
        self.assertEqual(game.cfg.upgrade_levels, 3)
        for name in self.SOLD:
            price = game.cfg.upgrade_price[name]
            ship.score, ship.spent = 10 * price, 0
            a.action = players.buy(name)
            for level in range(1, game.cfg.upgrade_levels + 1):
                before = ship.score
                game.step()
                self.assertEqual(ship.upgrades[name], level, name)
                self.assertEqual(before - ship.score, price, name)
            game.step()
            self.assertIn("maximum", ship.error, name)
            self.assertIsNone(game._prices(ship)[name], name)

    def test_fully_upgraded_ship_reaches_the_top_of_every_scale(self):
        game, _ = make_game()
        ship = game.ships[0]
        for name in self.SOLD:
            ship.upgrades[name] = game.cfg.upgrade_levels
        view = game._ship_view(ship)
        self.assertEqual((view["capacity"], view["max_bombs"], view["blast_range"]), (4, 4, 4))
        self.assertEqual((view["max_weight"], view["max_difficulty"]), (4, 4))
        self.assertEqual(view["bounty"], 3 * game.cfg.bounty_bonus)
        self.assertEqual(len(game.cfg.public()["weights"]), 4)
        self.assertEqual(len(game.cfg.public()["difficulties"]), 4)

    def test_every_upgrade_has_a_visible_price(self):
        game, _ = make_game()
        prices = game._ship_view(game.ships[0])["prices"]
        self.assertEqual(prices, {k: game.cfg.upgrade_price[k] for k in self.SOLD})

    def test_the_heaviest_parcels_need_the_top_strength_level(self):
        game, (a, _) = make_game()
        ship = game.ships[0]
        planet = game.map.planets[0]
        ship.node = planet["node"]
        game.parcels[planet["name"]] = [parcel(1, "red", 4)]
        a.action = players.pickup(1)
        ship.upgrades["crane"] = 2
        game.step()
        self.assertIn("lift", ship.error)
        ship.upgrades["crane"] = 3
        game.step()
        self.assertEqual([p["id"] for p in ship.cargo], [1])


class Shopper(Scripted):
    """A controller whose setup() buys a fixed list, and which records the state it was shown."""

    def __init__(self, name, buys=()):
        super().__init__(name)
        self.buys = list(buys)
        self.seen = None

    def setup(self, state):
        self.seen = state
        return self.buys, "", None


class OpeningTests(unittest.TestCase):
    def game(self, shoppers, **overrides):
        cfg = Config().override(survival_points=0, **overrides)
        return Game(cfg, shoppers), shoppers

    def test_ships_spend_their_starting_points_before_tick_one(self):
        a, b = Shopper("A", ["hold", "engine", "engine"]), Shopper("B")
        game, _ = self.game([a, b])
        prices = game.cfg.upgrade_price
        self.assertEqual(game.tick, 0)
        self.assertEqual(game.ships[0].upgrades["hold"], 1)
        self.assertEqual(game.ships[0].upgrades["engine"], 2)
        self.assertEqual(game.ships[0].score, game.cfg.start_points - prices["hold"] - 2 * prices["engine"])
        self.assertEqual(game.ships[1].score, game.cfg.start_points)             # B bought nothing
        self.assertEqual([x["upgrade"] for x in game.opening_buys], ["hold", "engine", "engine"])
        self.assertTrue(any("before the start" in e["text"] for e in game.log))

    def test_setup_sees_the_map_but_not_the_other_ships_or_what_they_bought(self):
        a, b = Shopper("A", ["hull"]), Shopper("B", ["hold"])
        game, _ = self.game([a, b])
        state = b.seen
        self.assertEqual(state["phase"], "setup")
        self.assertEqual([s["name"] for s in state["ships"]], ["B"])
        self.assertEqual(state["scoreboard"], [])
        self.assertTrue(state["graph"]["edges"] and state["planets"])
        self.assertTrue(all(p["parcels"] == [] for p in state["planets"]))
        self.assertEqual((state["requests"], state["bombs"]), ([], []))
        self.assertEqual(state["me"]["upgrades"]["hull"], 0)                    # A's hull is invisible
        self.assertIsNotNone(state["me"]["node"])                               # but you know where you start

    def test_turn_states_say_they_are_for_play(self):
        seen = {}

        class Spy(Shopper):
            def decide(self, state):
                seen.update(state)
                return None, "", None

        game, _ = self.game([Spy("Spy")])
        game.step()
        self.assertEqual((seen["phase"], seen["tick"]), ("play", 1))

    def test_unaffordable_unknown_and_maxed_requests_are_skipped_with_an_error(self):
        broke = Shopper("A", ["crane", "teleport", "hold", "hold", "hold", "hold", "hold"])
        game, _ = self.game([broke], start_points=100)
        ship = game.ships[0]
        self.assertEqual(ship.upgrades["crane"], 0)                              # costs more than 100
        self.assertEqual(ship.upgrades["hold"], 2)                               # 45 + 45, then too poor
        self.assertIn("setup:", ship.error)
        self.assertGreaterEqual(ship.score, 0)

    def test_the_opening_can_be_switched_off(self):
        game, (a,) = self.game([Shopper("A", ["hold"])], opening=False)
        self.assertEqual(game.ships[0].upgrades["hold"], 0)
        self.assertIsNone(a.seen)

    def test_a_sandboxed_ship_chooses_its_opening_with_setup(self):
        from graphblaster.package import ShipPackage
        from graphblaster.players import SandboxController
        look = {"colour": "#fff", "accent": "#000", "shape": "dart", "image": None, "design": None, "auto": []}
        source = ("import navlib as nav\ndef setup(state):\n    return nav.opening(state, ['hold', 'engine', 'crane', 'hold'])\n"
                  "def turn(state):\n    return None\n")
        cfg = Config(isolate_ships=False, survival_points=0, start_points=300)
        game = Game(cfg, [SandboxController(ShipPackage("S", {"ship": source}, look, "S"), cfg)])
        ship = game.ships[0]
        self.assertEqual((ship.upgrades["hold"], ship.upgrades["engine"], ship.upgrades["crane"]), (2, 1, 0))
        wrong = SandboxController(ShipPackage("W", {"ship": "def setup(state):\n    return 5\ndef turn(state):\n    return None\n"},
                                              look, "W"), cfg)
        self.assertIn("must return a list", Game(cfg, [wrong]).ships[0].error)
        none = SandboxController(ShipPackage("N", {"ship": "def turn(state):\n    return None\n"}, look, "N"), cfg)
        game = Game(cfg, [none])
        self.assertEqual((game.ships[0].score, game.ships[0].error), (300, None))


class HistoryTests(unittest.TestCase):
    def events(self, game, kind):
        return [e for e in game.history if e["type"] == kind]

    def test_pickups_deliveries_drops_and_upgrades_are_recorded_with_their_location(self):
        game, (a, _) = make_game()
        ship = game.ships[0]
        shop = next(p for p in game.map.planets if p["workshop"])
        other = next(p for p in game.map.planets if p is not shop)
        game.parcels[shop["name"]] = [parcel(901, "blue", 2)]
        game.requests = [{"id": 5, "colour": "blue", "planet": other["name"], "reward": 100, "expires": 999}]
        ship.node = shop["node"]
        ship.upgrades["crane"] = 1
        a.action = players.pickup(901)
        game.step()
        a.action = players.buy("hold")
        game.step()
        ship.node = other["node"]
        a.action = players.drop(901)
        game.step()
        self.assertEqual(self.events(game, "pickup"), [{"tick": 1, "type": "pickup", "ship": "A", "planet": shop["name"],
                                                         "node": shop["node"], "colour": "blue", "weight": 2}])
        upgrade = self.events(game, "upgrade")[-1]
        self.assertEqual((upgrade["ship"], upgrade["upgrade"], upgrade["level"], upgrade["planet"], upgrade["node"]),
                         ("A", "hold", 1, shop["name"], shop["node"]))
        delivery = self.events(game, "delivery")[0]
        self.assertEqual((delivery["tick"], delivery["planet"], delivery["node"], delivery["colour"]),
                         (3, other["name"], other["node"], "blue"))
        self.assertEqual(delivery["reward"], 100 + game.cfg.weight_bonus)
        self.assertEqual((ship.pickups, ship.deliveries), (1, 1))

    def test_bomb_drops_are_recorded_with_where_how_long_and_how_far(self):
        game, (a, _) = make_game()
        a.action = players.bomb(4)
        game.step()
        self.assertEqual(self.events(game, "bomb"), [{"tick": 1, "type": "bomb", "ship": "A", "node": game.ships[0].node,
                                                       "fuse": 4, "range": game.cfg.blast_range}])

    def test_bomb_kills_are_counted_per_victim_and_recorded_with_the_bounty(self):
        game, _ = make_game(names=("A", "B"))
        game.ships[0].upgrades["targeting"] = 1
        target = game.ships[1].node
        game.ships[0].node = far_node(game, target, game.cfg.blast_range + 2)
        for _ in range(2):
            game.bombs = [bomb(1, game.ships[1].node, 1, "A")]
            game.step()
            game._spawn(game.ships[1], target)
        self.assertEqual(game.ships[0].victims, {"B": 2})
        killed = self.events(game, "destroyed")[0]
        self.assertEqual((killed["ship"], killed["cause"], killed["by"], killed["bounty"]),
                         ("B", "bomb", ["A"], game.cfg.bounty_bonus))
        view = game._ship_view(game.ships[0])
        self.assertEqual((view["kills"], view["victims"]), (2, {"B": 2}))

    def test_self_kills_and_crashes_are_recorded_without_a_victim_count(self):
        game, _ = make_game(names=("A", "B", "C"))
        game.bombs = [bomb(1, game.ships[0].node, 1, "A")]
        game.step()
        self.assertEqual(game.ships[0].victims, {})
        self.assertEqual(self.events(game, "destroyed")[0]["cause"], "self")
        space = next(n for n in game.map.adjacent if n not in game.planet_at and len(game.map.adjacent[n]) >= 2)
        near = [to for _, to in game.map.adjacent[space]][:2]
        b, c = game.ships[1], game.ships[2]
        b.node = c.node = space
        game._collide({"B": near[0], "C": near[1]})
        crash = [e for e in self.events(game, "destroyed") if e["cause"] == "crash"]
        self.assertEqual([(e["ship"], e["by"], e["node"]) for e in crash], [("B", ["C"], space), ("C", ["B"], space)])
        self.assertEqual((b.crashes, c.crashes, b.kills), (1, 1, 0))

    def test_respawns_restocks_and_request_changes_are_recorded(self):
        game, (a, _) = make_game()
        armoury = next(p for p in game.map.planets if p["armoury"])
        ship = game.ships[0]
        ship.node, ship.bombs = armoury["node"], 0
        a.action = players.restock()
        game.step()
        self.assertEqual(self.events(game, "restock")[0]["planet"], armoury["name"])
        game.requests = [{"id": 5, "colour": "red", "planet": armoury["name"], "reward": 100, "expires": 2}]
        game.step()
        self.assertEqual(self.events(game, "request_expired")[0]["colour"], "red")
        game.requests = [{"id": 6, "colour": "green", "planet": armoury["name"], "reward": 100, "expires": 999}]
        for name in game.parcels:                      # leave room for the new parcel at the armoury only
            game.parcels[name] = [] if name == armoury["name"] else [parcel(i) for i in range(4)]
        game._spawn_parcel("green", None, 1)
        self.assertIn("request_cancelled", [e["type"] for e in game.history])
        ship.alive, ship.respawn_in = False, 1
        game.step()
        respawn = self.events(game, "respawn")[0]
        self.assertEqual((respawn["ship"], respawn["node"]), ("A", ship.node))

    def test_ship_code_gets_the_history_and_where_each_ship_just_came_from(self):
        seen = {}

        class Spy(Scripted):
            def decide(self, state):
                seen.update(state)
                return self.action, "", None

        cfg = Config().override(survival_points=0)
        spy = Spy("Spy")
        game = Game(cfg, [spy, Scripted("B")])
        start = game.ships[0].node
        easy = next(edge for edge, _ in game.map.adjacent[start] if game.map.difficulty[edge] == 1)
        spy.action = players.move(easy)
        game.step()
        spy.action = None
        game.step()
        self.assertIsInstance(seen["history"], list)
        self.assertEqual(seen["me"]["previous_node"], start)
        self.assertIsNone(seen["ships"][1]["previous_node"])

    def test_only_the_most_recent_events_are_kept(self):
        game, (a, _) = make_game(history_limit=3)
        for _ in range(6):
            game.step()
            game.history.append({"tick": game.tick, "type": "bomb"})
        self.assertEqual([e["tick"] for e in game.history], [4, 5, 6])


class DebugLogTests(unittest.TestCase):
    LOOK = {"colour": "#fff", "accent": "#000", "shape": "dart", "image": None, "design": None, "auto": []}
    SOURCE = ("def setup(state):\n    print('opening', state.phase)\n    return []\n"
              "def turn(state):\n    print('tick', state.tick)\n    return None\n")

    def play(self, directory, ticks, **overrides):
        from graphblaster.package import ShipPackage
        from graphblaster.players import SandboxController
        cfg = Config(isolate_ships=False, survival_points=0, max_ticks=ticks, log_dir=directory, **overrides)
        package = ShipPackage("Log Me", {"ship": self.SOURCE}, self.LOOK, "Log Me")
        game = Game(cfg, [SandboxController(package, cfg)])
        while not game.finished:
            game.step()
        return os.path.join(directory, "Log_Me.log")

    def test_everything_a_ship_prints_goes_to_its_log_file_in_debug_mode(self):
        import tempfile
        with tempfile.TemporaryDirectory() as directory:
            with open(self.play(directory, 3)) as handle:
                lines = handle.read().splitlines()
        self.assertEqual(lines[3:], ["[round 1 setup] opening setup", "[round 1 tick 1] tick 1",
                                     "[round 1 tick 2] tick 2", "[round 1 tick 3] tick 3"])

    def test_every_log_starts_with_the_seed_and_the_rules_of_the_game(self):
        import json
        import tempfile
        with tempfile.TemporaryDirectory() as directory:
            with open(self.play(directory, 2, seed=1234)) as handle:
                lines = handle.read().splitlines()
        self.assertTrue(all(line.startswith("[round 1 start] ") for line in lines[:3]))
        self.assertIn("game seed 1234", lines[0])
        self.assertIn("a single game", lines[0])
        self.assertIn("you are ship 1 of 1", lines[1])
        self.assertIn(f"seed {1234 * 1000}", lines[1])
        rules = json.loads(lines[2].split("rules: ", 1)[1])
        self.assertEqual((rules["seed"], rules["max_ticks"], rules["blast_range"]), (1234, 2, 1))
        self.assertNotIn("log_dir", rules)

    def test_ships_are_not_told_the_seed_of_the_earlier_rounds(self):
        game, _ = make_game()
        game.match_info["history"] = [{"round": 1, "seed": 99, "winners": ["A"], "scores": {}, "stats": {}}]
        seen = game._base_state()["match"]["history"][0]
        self.assertEqual(seen["winners"], ["A"])
        self.assertNotIn("seed", seen)
        self.assertEqual(game.match_info["history"][0]["seed"], 99)          # the viewer still gets it

    def test_nothing_is_written_without_debug_mode(self):
        import tempfile
        with tempfile.TemporaryDirectory() as directory:
            self.play("", 2)
            self.assertEqual(os.listdir(directory), [])

    def test_a_single_game_is_a_match_to_one_win(self):
        game, _ = make_game()
        self.assertEqual(game.match_info["first_to"], 1)
        self.assertEqual(game._base_state()["match"]["wins"], {"A": 0, "B": 0})


class DemandAndSurvivalTests(unittest.TestCase):
    def test_parcels_carry_no_origin(self):
        game, (a, _) = make_game()
        ship, planet = game.ships[0], game.map.planets[0]
        ship.node = planet["node"]
        game.parcels[planet["name"]] = [parcel(1, "blue")]
        a.action = players.pickup(1)
        game.step()
        self.assertEqual(ship.cargo, [parcel(1, "blue")])

    def test_new_requests_never_ask_for_a_colour_that_is_already_at_the_planet(self):
        game, _ = make_game()
        first, second = game.map.planets[0], game.map.planets[1]
        game.parcels = {name: [] for name in game.planets}
        game.parcels[first["name"]] = [parcel(1, "red"), parcel(2, "blue")]
        game.ships[0].node, game.ships[0].cargo = second["node"], [parcel(3, "green")]
        for _ in range(300):
            colour, planet = game._new_demand()
            self.assertFalse(planet == first["name"] and colour in ("red", "blue"), (colour, planet))
            self.assertFalse(planet == second["name"] and colour == "green", (colour, planet))

    def test_a_parcel_that_appears_cancels_the_matching_request_there(self):
        game, _ = make_game()
        target = game.map.planets[0]
        for name in game.parcels:
            game.parcels[name] = [] if name == target["name"] else [parcel(i) for i in range(4)]
        game.requests = [{"id": 5, "colour": "green", "planet": target["name"], "reward": 100, "expires": 999},
                         {"id": 6, "colour": "red", "planet": target["name"], "reward": 100, "expires": 999}]
        game._spawn_parcel("green", None, 1)
        self.assertEqual([r["id"] for r in game.requests], [6])
        self.assertEqual([p["colour"] for p in game.parcels[target["name"]]], ["green"])

    def test_a_parcel_waiting_at_its_own_destination_does_not_count_as_supply(self):
        game, _ = make_game()
        target = game.map.planets[0]
        game.parcels = {name: [] for name in game.planets}
        game.parcels[target["name"]] = [parcel(1, "green")]
        game.requests = [{"id": 5, "colour": "green", "planet": target["name"], "reward": 100, "expires": 999}]
        game._ensure_supply()
        elsewhere = [p for name, ps in game.parcels.items() if name != target["name"] for p in ps]
        self.assertEqual([p["colour"] for p in elsewhere], ["green"])

    def test_no_open_request_is_ever_for_a_colour_waiting_at_its_own_planet(self):
        game, _ = make_game()
        for _ in range(150):
            game.step()
            for request in game.requests:
                nearby = [p for p in game.parcels[request["planet"]] if p["colour"] == request["colour"]]
                self.assertEqual(nearby, [])

    def test_survival_points_are_paid_every_tick_to_ships_that_are_alive(self):
        game, _ = make_game(names=("A", "B"), survival_points=1)
        game.bombs = [bomb(1, game.ships[1].node, 1, "B")]
        game.step()                                   # B blows itself up this tick
        self.assertEqual(game.ships[0].score, game.cfg.start_points + game.cfg.survival_points)
        self.assertEqual(game.ships[1].score, game.cfg.start_points - game.cfg.death_penalty)
        for _ in range(3):
            game.step()
        self.assertEqual(game.ships[0].survival, 4 * game.cfg.survival_points)
        self.assertEqual(game.ships[1].survival, 0)


class StartingStatsTests(unittest.TestCase):
    def test_new_ships_are_as_weak_as_possible(self):
        game, _ = make_game()
        view = game._ship_view(game.ships[0])
        self.assertEqual((view["capacity"], view["max_weight"], view["max_difficulty"]), (1, 1, 1))
        self.assertEqual((view["bombs"], view["max_bombs"], view["blast_range"]), (1, 1, 1))
        self.assertEqual(view["bounty"], 0)
        self.assertTrue(all(level == 0 for level in view["upgrades"].values()))

    def test_arsenal_raises_the_bomb_limit_for_restocking(self):
        game, (a, _) = make_game()
        ship = game.ships[0]
        armoury = next(p for p in game.map.planets if p["armoury"])
        ship.node = armoury["node"]
        a.action = players.restock()
        game.step()
        self.assertIn("full", ship.error)
        ship.upgrades["arsenal"] = 2
        game.step()
        self.assertEqual(ship.bombs, 3)                 # one visit fills the whole bay
        self.assertEqual(game.stock[armoury["name"]], game.cfg.armoury_stock - 2)
        game.step()
        self.assertIn("full", ship.error)

    def test_restock_is_limited_by_what_the_armoury_has_left(self):
        game, (a, _) = make_game()
        ship = game.ships[0]
        armoury = next(p for p in game.map.planets if p["armoury"])
        ship.node, ship.bombs = armoury["node"], 0
        ship.upgrades["arsenal"] = 3
        game.stock[armoury["name"]] = 2
        a.action = players.restock()
        game.step()
        self.assertEqual((ship.bombs, game.stock[armoury["name"]]), (2, 0))
        game.step()
        self.assertIn("no bombs in stock", ship.error)


class BountyTests(unittest.TestCase):
    def blast(self, owner_bounty=1, victims=("B",), owner_in_blast=False):
        game, _ = make_game(names=("A", "B", "C"))
        origin = game.ships[0].node
        near = [n for n in game.map.adjacent if game.map.hops[origin][n] == 1]
        game.ships[0].node = origin if owner_in_blast else far_node(game, origin, game.cfg.blast_range + 2)
        game.ships[1].node, game.ships[2].node = near[0], near[1]
        game.ships[0].upgrades["targeting"] = owner_bounty
        game.bombs = [bomb(1, origin, 1, "A", game.cfg.blast_range)]
        game.step()
        return game

    def test_bounty_is_paid_per_kill_and_scales_with_level(self):
        for level in (1, 2, 3):
            game = self.blast(owner_bounty=level)
            self.assertFalse(game.ships[1].alive)
            self.assertFalse(game.ships[2].alive)
            self.assertEqual(game.ships[0].score, game.cfg.start_points + 2 * game.cfg.bounty_bonus * level)
            self.assertEqual(game.ships[0].kills, 2)

    def test_no_bounty_without_the_upgrade(self):
        game = self.blast(owner_bounty=0)
        self.assertEqual(game.ships[0].score, game.cfg.start_points)

    def test_no_bounty_if_the_same_bomb_also_kills_its_owner(self):
        game = self.blast(owner_bounty=3, owner_in_blast=True)
        self.assertFalse(game.ships[0].alive)
        self.assertFalse(game.ships[1].alive)
        self.assertEqual(game.ships[0].score, game.cfg.start_points - game.cfg.death_penalty)
        self.assertEqual(game.ships[0].self_kills, 1)

    def test_no_bounty_for_destroying_a_teammate(self):
        game, _ = make_game(names=("A", "B", "C"))
        origin = game.ships[0].node
        near = [n for n in game.map.adjacent if game.map.hops[origin][n] == 1]
        game.ships[0].node = far_node(game, origin, game.cfg.blast_range + 2)
        game.ships[1].node, game.ships[2].node = near[0], near[1]
        game.ships[1].team = game.ships[0].team
        game.ships[0].upgrades["targeting"] = 1
        game.bombs = [bomb(1, origin, 1, "A", game.cfg.blast_range)]
        game.step()
        self.assertFalse(game.ships[1].alive)
        self.assertEqual(game.ships[0].score, game.cfg.start_points + game.cfg.bounty_bonus)

    def test_crashes_pay_no_bounty(self):
        game, (a, b) = make_game()
        edge, u, v = plain_edge(game)
        game.ships[0].node, game.ships[1].node = u, v
        game.ships[0].upgrades["targeting"] = 3
        a.action = players.move(edge)
        game.step()
        self.assertEqual(game.ships[0].score, game.cfg.start_points - game.cfg.death_penalty)

    def test_bounty_is_bought_in_levels_and_visible_to_other_ships(self):
        game, (a, _) = make_game()
        shop = next(p for p in game.map.planets if p["workshop"])
        ship = game.ships[0]
        ship.node, ship.score = shop["node"], 1000
        a.action = players.buy("targeting")
        for _ in range(3):
            game.step()
        self.assertEqual(ship.upgrades["targeting"], 3)
        self.assertEqual(ship.score, 1000 - 3 * game.cfg.upgrade_price["targeting"])
        game.step()
        self.assertIn("maximum", ship.error)
        view = game._ship_view(ship)
        self.assertEqual((view["bounty"], view["prices"]["targeting"]), (3 * game.cfg.bounty_bonus, None))
        self.assertEqual(len(game.purchases), 0)           # nothing bought on that last tick

    def test_purchases_are_recorded_for_the_viewer(self):
        game, (a, _) = make_game()
        shop = next(p for p in game.map.planets if p["workshop"])
        game.ships[0].node = shop["node"]
        a.action = players.buy("hold")
        game.step()
        self.assertEqual(game.snapshot()["purchases"],
                         [{"ship": "A", "upgrade": "hold", "level": 1, "planet": shop["name"],
                           "node": shop["node"], "price": game.cfg.upgrade_price["hold"]}])


class PointsTests(unittest.TestCase):
    def test_everyone_starts_on_the_same_points_and_points_never_go_negative(self):
        game, _ = make_game(names=("A",))
        ship = game.ships[0]
        self.assertEqual(ship.score, game.cfg.start_points)
        ship.score = 20
        game.bombs = [bomb(1, ship.node, 1, "A")]
        game.step()
        self.assertEqual(ship.score, 0)
        self.assertTrue(any("(-20)" in e["text"] for e in game.events))
        ship.alive, ship.node = True, 0
        game.bombs = [bomb(2, 0, 1, "A")]
        game.step()
        self.assertEqual(ship.score, 0)

    def test_bomb_hit_destroys_all_cargo(self):
        game, _ = make_game(names=("A",))
        ship = game.ships[0]
        ship.cargo = [parcel(901), parcel(902, "blue", 2)]
        game.bombs = [bomb(1, ship.node, 1, "A")]
        game.step()
        self.assertEqual(ship.cargo, [])
        self.assertFalse(any(p["id"] in (901, 902) for ps in game.parcels.values() for p in ps))


class VisibilityTests(unittest.TestCase):
    def test_ship_code_sees_other_ships_stats_and_the_scoreboard(self):
        seen = {}

        class Spy(Scripted):
            def decide(self, state):
                seen.update(state)
                return None, "", None

        cfg = Config()
        game = Game(cfg, [Spy("Spy"), Scripted("Rival")])
        game.ships[1].upgrades["engine"] = 2
        game.ships[1].score = 400
        game.step()
        rival = next(s for s in seen["ships"] if s["name"] == "Rival")
        self.assertEqual(rival["upgrades"]["engine"], 2)
        for key in ("score", "earned", "spent", "deliveries", "deaths", "cargo", "capacity", "node"):
            self.assertIn(key, rival)
        self.assertEqual([r["name"] for r in seen["scoreboard"]], ["Rival", "Spy"])
        self.assertEqual(seen["scoreboard"][0]["rank"], 1)
        self.assertIn("prices", seen["me"])


class FuseTests(unittest.TestCase):
    def drop(self, mode, fuse=None, setup=None):
        game, (a, _) = make_game(fuse_mode=mode)
        if setup:
            setup(game.ships[0])
        a.action = players.bomb(fuse)
        game.step()
        return game, game.ships[0]

    def test_fixed_mode_has_one_fuse_and_rejects_others(self):
        game, ship = self.drop("fixed")
        self.assertEqual(game.bombs[0]["fuse"], game.cfg.bomb_timer)
        self.assertEqual(game.bombs[0]["timer"], game.cfg.bomb_timer - 1)       # already one tick down
        game, ship = self.drop("fixed", 3)
        self.assertIn("fixed", ship.error)
        self.assertEqual(game.bombs, [])

    def test_free_mode_lets_any_ship_choose_within_limits(self):
        for fuse in (2, 5, 8):
            game, ship = self.drop("free", fuse)
            self.assertIsNone(ship.error)
            self.assertEqual(game.bombs[0]["fuse"], fuse)
        for fuse in (1, 9, "3", 2.5):
            game, ship = self.drop("free", fuse)
            self.assertIn("from 2 to 8", ship.error)
        game, ship = self.drop("free")
        self.assertEqual(game.bombs[0]["fuse"], game.cfg.bomb_timer)          # omitted: the standard fuse

    def test_there_is_no_fuse_upgrade(self):
        game, (a, _) = make_game()
        shop = next(p for p in game.map.planets if p["workshop"])
        game.ships[0].node = shop["node"]
        a.action = players.buy("fuse")
        game.step()
        self.assertIn("unknown upgrade", game.ships[0].error)
        self.assertNotIn("fuse", game._ship_view(game.ships[0])["upgrades"])

    def test_linked_mode_ties_the_fuse_to_bomb_size(self):
        game, ship = self.drop("linked")
        self.assertEqual(game.bombs[0]["fuse"], game.cfg.blast_range + game.cfg.fuse_link)
        game, ship = self.drop("linked", setup=lambda s: s.upgrades.update(warhead=2))
        self.assertEqual(game.bombs[0]["fuse"], game.cfg.blast_range + 2 + game.cfg.fuse_link)
        game, ship = self.drop("linked", 3)
        self.assertIn("fixed", ship.error)

    def test_sized_mode_gives_bigger_bombs_a_longer_minimum_fuse(self):
        game, (a, _) = make_game(fuse_mode="sized")
        ship = game.ships[0]
        self.assertEqual(game._fuse_range(ship)[:2], (game.cfg.blast_range + 1, game.cfg.fuse_max))
        ship.upgrades["warhead"] = 3
        self.assertEqual(game._fuse_range(ship)[:2], (game.cfg.blast_range + 4, game.cfg.fuse_max))
        a.action = players.bomb(game.cfg.blast_range + 3)
        game.step()
        self.assertIn("from", ship.error)

    def test_ship_code_can_see_its_fuse_limits(self):
        game, _ = make_game(fuse_mode="free")
        view = game._ship_view(game.ships[0])
        self.assertEqual((view["fuse_min"], view["fuse_max"], view["fuse_default"]), (2, 8, 5))

    def test_shorter_fuse_explodes_sooner_and_bomb_stats_are_recorded(self):
        game, (a, b) = make_game(fuse_mode="free")
        a.action = players.bomb(2)
        game.step()
        a.action = None
        self.assertTrue(game.ships[0].alive)
        game.step()
        self.assertFalse(game.ships[0].alive)
        self.assertEqual((game.ships[0].bombs_dropped, game.ships[0].self_kills, game.ships[0].fuses), (1, 1, [2]))


class UpkeepTests(unittest.TestCase):
    def test_every_request_can_be_satisfied(self):
        game, _ = make_game(names=("A", "B", "C"))
        for _ in range(120):
            game.step()
            for r in game.requests:
                available = sum(1 for ps in game.parcels.values() for p in ps if p["colour"] == r["colour"])
                available += sum(1 for s in game.ships for p in s.cargo if p["colour"] == r["colour"])
                wanted = sum(1 for q in game.requests if q["colour"] == r["colour"])
                self.assertGreaterEqual(available, wanted)

    def test_game_ends_and_is_deterministic(self):
        results = []
        for _ in range(2):
            game, _ = make_game(max_ticks=50)
            while not game.finished:
                game.step()
            results.append((game.tick, game.snapshot()["requests"]))
        self.assertEqual(results[0][0], 50)
        self.assertEqual(results[0], results[1])


if __name__ == "__main__":
    unittest.main()
