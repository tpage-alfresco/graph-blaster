"""Game rules and the tick loop. Pure Python, no I/O."""

import copy
import dataclasses
import json
import random
from collections import deque

from .config import DIFFICULTY_NAMES, PARCEL_COLOURS, UPGRADES, WEIGHT_NAMES
from .icons import ICONS, TITLES
from .mapgen import generate_map
from .players import memory_problem
from .shiplog import ShipLogs

ACTION_TYPES = ("move", "bomb", "pickup", "drop", "buy", "restock", "light")
MAX_SHOWN_ERROR = 300       # characters of a ship's error message sent to the viewers


def first_round(names):
    """The match information for a game that is not part of a longer match: first to 1 win."""
    return {"round": 1, "first_to": 1, "rounds": None, "wins": dict.fromkeys(names, 0),
            "points": dict.fromkeys(names, 0), "champion": None, "over": False, "history": []}


class Ship:
    def __init__(self, controller, index, graph, points):
        self.controller = controller
        self.name = controller.name
        self.team = getattr(controller, "team", "") or controller.name     # a lone ship is a team of one
        self.index = index
        self.graph = graph            # private copy of the static graph given to this ship's code
        self.node = None
        self.alive = False
        self.respawn_in = 0
        self.score = points
        self.bombs = 0
        self.cargo = []               # parcels: {"id", "colour", "weight"}
        self.upgrades = dict.fromkeys(UPGRADES, 0)
        self.earned = 0
        self.spent = 0
        self.deliveries = 0
        self.deaths = 0
        self.kills = 0                # other ships destroyed by my bombs
        self.victims = {}             # name of a ship my bombs destroyed -> how many times
        self.self_kills = 0           # times my own bomb destroyed me
        self.crashes = 0              # times I crashed into another ship
        self.pickups = 0
        self.previous_node = None     # where I was at the start of my latest move
        self.light = False            # the ship's light, switched by the light() action
        self.memory = []              # private numbers kept between turns and rounds: see Game._save_memory
        self.bombs_dropped = 0
        self.bounty_earned = 0
        self.survival = 0             # points scored just for being alive at the end of ticks
        self.fuses = []               # the fuse length of each bomb I dropped
        self.last_action = "-"
        self.error = None
        self.log = ""


class Game:
    def __init__(self, cfg, controllers, match_info=None, memories=None):
        self.cfg = cfg
        self.rng = random.Random(cfg.seed)
        self.map = generate_map(cfg, self.rng)
        graph = self.map.static_view()
        self.ships = [Ship(c, i, copy.deepcopy(graph), cfg.start_points) for i, c in enumerate(controllers)]
        self.memories = {} if memories is None else memories     # ship name -> its memory; a match shares one
        for ship in self.ships:
            saved = self.memories.get(ship.name)
            ship.memory = list(saved) if memory_problem(saved, cfg.memory_size) is None else [0] * cfg.memory_size
            self.memories[ship.name] = ship.memory
        self.planets = {p["name"]: p for p in self.map.planets}
        self.planet_at = {p["node"]: p for p in self.map.planets}
        self.parcels = {name: [] for name in self.planets}
        self.stock = {p["name"]: cfg.armoury_stock for p in self.map.planets if p["armoury"]}
        self.requests = []
        self.bombs = []
        self.tick = 0
        self.finished = False
        self.events = []
        self.explosions = []
        self.purchases = []           # upgrades bought this tick, for the viewer
        self.match_info = match_info or first_round([s.name for s in self.ships])
        self.opening_buys = []        # upgrades bought before the start, in order
        self.history = deque(maxlen=cfg.history_limit)    # public events, oldest first: see _record
        self.log = deque(maxlen=80)
        self.log_seq = 0
        self._ids = 0
        self.ship_logs = None
        if cfg.log_dir:
            self.ship_logs = ShipLogs(cfg.log_dir, [s.name for s in self.ships], self.match_info["round"] == 1)
            self._log_header()
        self._place_ships()
        self._upkeep(initial=True)
        self._opening()

    # ------------------------------------------------------------------ setup
    def _new_id(self):
        self._ids += 1
        return self._ids

    def _place_ships(self):
        spots = []
        free = [n for n in self.map.adjacent if n not in self.planet_at]
        for ship in self.ships:
            if not spots:
                node = self.rng.choice(free)
            else:
                node = max(free, key=lambda n: (min(self.map.hops[n][s] for s in spots), self.rng.random()))
            spots.append(node)
            self._spawn(ship, node)

    def _spawn(self, ship, node):
        ship.node, ship.alive, ship.previous_node = node, True, None
        ship.bombs, ship.cargo, ship.respawn_in = self.cfg.start_bombs, [], 0

    def _safe_node(self):
        danger = set()
        for bomb in self.bombs:
            danger |= self.map.blast(bomb["node"], bomb["range"])[0]
        occupied = {s.node for s in self.ships if s.alive}
        options = ([n for n in self.map.adjacent if n not in danger and n not in occupied]
                   or [n for n in self.map.adjacent if n not in occupied]
                   or list(self.map.adjacent))
        return self.rng.choice(options)

    # --------------------------------------------------- what upgrades give a ship
    def _capacity(self, ship):
        return self.cfg.cargo_capacity + ship.upgrades["hold"]

    def _max_weight(self, ship):
        return 1 + ship.upgrades["crane"]

    def _max_difficulty(self, ship):
        return 1 + ship.upgrades["engine"]

    def _blast_range(self, ship):
        return self.cfg.blast_range + ship.upgrades["warhead"]

    def _max_bombs(self, ship):
        return self.cfg.max_bombs + ship.upgrades["arsenal"]

    def _bounty(self, ship):
        """Points this ship earns for each ship its bombs destroy."""
        return self.cfg.kill_bonus + self.cfg.bounty_bonus * ship.upgrades["targeting"]

    def _prices(self, ship):
        """Price of the next level of each upgrade (constant per upgrade), None if maxed."""
        cfg = self.cfg
        return {u: cfg.upgrade_price[u] if ship.upgrades[u] < cfg.upgrade_levels else None for u in UPGRADES}

    def _fuse_range(self, ship):
        """(shortest, longest) fuse this ship may choose for a bomb, and the default."""
        cfg = self.cfg
        mode, base = cfg.fuse_mode, cfg.bomb_timer
        size = self._blast_range(ship)
        if mode == "free":
            lo, hi = cfg.fuse_min, cfg.fuse_max
        elif mode == "linked":
            lo = hi = min(cfg.fuse_max, size + cfg.fuse_link)
        elif mode == "sized":
            lo, hi = min(size + 1, cfg.fuse_max), cfg.fuse_max
        else:
            lo = hi = base
        return lo, hi, min(max(base, lo), hi)

    # ------------------------------------------------------------------ views
    def _ship_view(self, ship):
        fuse_min, fuse_max, fuse_default = self._fuse_range(ship)
        return {
            "fuse_min": fuse_min, "fuse_max": fuse_max, "fuse_default": fuse_default,
            "name": ship.name, "team": ship.team, "alive": ship.alive, "node": ship.node,
            "score": ship.score, "bombs": ship.bombs, "cargo": [dict(p) for p in ship.cargo],
            "capacity": self._capacity(ship), "max_weight": self._max_weight(ship),
            "max_difficulty": self._max_difficulty(ship), "blast_range": self._blast_range(ship),
            "max_bombs": self._max_bombs(ship), "bounty": self._bounty(ship),
            "upgrades": dict(ship.upgrades), "prices": self._prices(ship),
            "deliveries": ship.deliveries, "deaths": ship.deaths, "earned": ship.earned,
            "spent": ship.spent, "survival": ship.survival, "respawn_in": ship.respawn_in,
            "kills": ship.kills, "victims": dict(ship.victims), "self_kills": ship.self_kills,
            "crashes": ship.crashes, "pickups": ship.pickups, "bombs_dropped": ship.bombs_dropped,
            "previous_node": ship.previous_node, "light": ship.light,
        }

    def _planet_views(self):
        return [{"name": p["name"], "node": p["node"], "armoury": p["armoury"], "workshop": p["workshop"],
                 "stock": self.stock.get(p["name"], 0),
                 "parcels": [dict(x) for x in self.parcels[p["name"]]]}
                for p in self.map.planets]

    def _request_views(self):
        return [{"id": r["id"], "colour": r["colour"], "planet": r["planet"],
                 "reward": r["reward"], "expires_in": r["expires"] - self.tick}
                for r in self.requests]

    def _bomb_views(self):
        return [{"id": b["id"], "node": b["node"], "timer": b["timer"], "fuse": b["fuse"],
                 "range": b["range"], "owner": b["owner"]} for b in self.bombs]

    def _state_for(self, ship, base):
        state = copy.deepcopy(base)
        state["me"] = next(s for s in state["ships"] if s["name"] == ship.name)
        state["me"]["memory"] = list(ship.memory)        # private: only this ship's own copy has it
        state["graph"] = ship.graph
        return state

    def _save_memory(self, ship):
        """Keep the memory the ship's code left behind, if it is still a list of `memory_size` small ints."""
        controller = ship.controller
        remembered = getattr(controller, "memory_out", None)
        problem = getattr(controller, "memory_error", None)
        if remembered is not None:
            problem = memory_problem(remembered, self.cfg.memory_size)
        if problem:
            ship.error = ship.error or f"{problem}; this change was not saved"
        elif remembered is not None:
            ship.memory = list(remembered)
            self.memories[ship.name] = ship.memory

    def _base_state(self):
        ranked = self.scoreboard()
        return {
            "tick": self.tick, "phase": "play", "max_ticks": self.cfg.max_ticks,
            "ships": [self._ship_view(s) for s in self.ships],
            "scoreboard": [{"rank": i + 1, "name": s.name, "team": s.team, "score": s.score}
                           for i, s in enumerate(ranked)],
            "planets": self._planet_views(), "requests": self._request_views(),
            "bombs": self._bomb_views(), "config": self.cfg.public(),
            "history": list(self.history), "match": self._match_for_ships(),
        }

    def setup_info(self):
        return {
            "nodes": [{"id": n, "x": x, "y": y} for n, (x, y) in enumerate(self.map.positions)],
            "edges": [{"id": i, "a": a, "b": b, "difficulty": self.map.difficulty[i]}
                      for i, (a, b) in enumerate(self.map.edges)],
            "planets": self.map.planets,
            "colours": {c: PARCEL_COLOURS.get(c, "#888888") for c in self.cfg.colours},
            "icons": ICONS, "upgrade_titles": TITLES,
            "difficulties": list(DIFFICULTY_NAMES),
            "weights": list(WEIGHT_NAMES),
            "ships": [{"name": s.name, "team": s.team, **s.controller.appearance} for s in self.ships],
            "config": self.cfg.public(),
        }

    def snapshot(self):
        ships = []
        for s in self.ships:
            ships.append({
                "name": s.name, "alive": s.alive, "node": s.node, "light": s.light,
                "score": s.score, "bombs": s.bombs, "cargo": [dict(p) for p in s.cargo],
                "capacity": self._capacity(s), "upgrades": dict(s.upgrades),
                "earned": s.earned, "spent": s.spent,
                "deliveries": s.deliveries, "deaths": s.deaths, "kills": s.kills,
                "last_action": s.last_action, "respawn_in": s.respawn_in,
                "error": s.error[:MAX_SHOWN_ERROR] if s.error else None,
            })
        return {
            "tick": self.tick, "max_ticks": self.cfg.max_ticks, "finished": self.finished,
            "ships": ships, "planets": self._planet_views(), "bombs": self._bomb_views(),
            "requests": self._request_views(), "explosions": self.explosions,
            "purchases": self.purchases, "opening": self.opening_buys, "match": self.match_info,
            "log": list(self.log)[-14:],
        }

    def scoreboard(self):
        return sorted(self.ships, key=lambda s: (-s.score, s.name))

    def close(self):
        """Shut down any ship worker processes."""
        for ship in self.ships:
            if hasattr(ship.controller, "close"):
                ship.controller.close()

    # ------------------------------------------------------------------ events
    def _record(self, kind, **fields):
        """Add a public event to the history every ship can read (see state.history in docs/writing-a-ship.md)."""
        self.history.append({"tick": self.tick, "type": kind, **fields})

    def _say(self, kind, text):
        self.log_seq += 1
        entry = {"seq": self.log_seq, "tick": self.tick, "kind": kind, "text": text}
        self.events.append(entry)
        self.log.append(entry)

    # ------------------------------------------------------------------- tick
    def step(self):
        if self.finished:
            return
        self.tick += 1
        self.events, self.explosions, self.purchases = [], [], []
        for ship in self.ships:
            if not ship.alive:
                ship.respawn_in -= 1
                if ship.respawn_in <= 0:
                    self._spawn(ship, self._safe_node())
                    self._record("respawn", ship=ship.name, node=ship.node)
                    self._say("info", f"{ship.name} has respawned")

        base = self._base_state()
        decisions, waiting = [], []
        for ship in self.ships:
            ship.error = None
            ship.log = ""
            if not ship.alive:
                ship.last_action = "destroyed"
            elif hasattr(ship.controller, "submit"):
                ship.controller.submit(self._state_for(ship, base))     # all ships think at once
                waiting.append(ship)
            else:
                action, ship.log, ship.error = ship.controller.decide(self._state_for(ship, base))
                self._save_memory(ship)
                decisions.append((ship, action))
        for ship in waiting:
            action, ship.log, ship.error = ship.controller.collect()
            self._save_memory(ship)
            decisions.append((ship, action))

        before = {s.name: s.node for s in self.ships if s.alive}
        self.rng.shuffle(decisions)
        for ship, action in decisions:
            self._apply(ship, action)
        for ship in self.ships:
            if ship.alive and ship.node != before[ship.name]:
                ship.previous_node = before[ship.name]
        self._write_logs(f"tick {self.tick}")

        if self.cfg.collisions:
            self._collide(before)
        self._detonate()
        for ship in self.ships:
            if ship.alive:
                ship.score += self.cfg.survival_points
                ship.survival += self.cfg.survival_points
        self._upkeep()
        if self.tick >= self.cfg.max_ticks:
            self.finished = True
            self._say("info", "Game over")

    # ---------------------------------------------------------------- actions
    def _apply(self, ship, action):
        if action is None:
            ship.last_action = "wait"
            return
        kind = action.get("type") if isinstance(action, dict) else None
        if kind not in ACTION_TYPES:
            ship.error = ship.error or "turn() must return an action such as move(edge), or nothing to wait"
            ship.last_action = "invalid"
            return
        problem = getattr(self, "_do_" + kind)(ship, action)
        ship.last_action = kind
        if problem:
            ship.error = f"{kind}: {problem}"
            ship.last_action = f"{kind} failed"

    def _do_move(self, ship, action):
        edge = action.get("edge")
        if type(edge) is not int:
            return "edge must be an integer edge id"
        for edge_id, to in self.map.adjacent[ship.node]:
            if edge_id == edge:
                need, have = self.map.difficulty[edge_id], self._max_difficulty(ship)
                if need > have:
                    return (f"edge {edge} is {DIFFICULTY_NAMES[need - 1]} (difficulty {need}) "
                            f"but your ship can only fly difficulty {have}")
                ship.node = to
                return None
        return f"edge {edge} does not touch node {ship.node}"

    def _do_light(self, ship, action):
        on = action.get("on", True)
        if type(on) is not bool:
            return "light(on) needs True or False"
        ship.light = on
        return None

    def _do_bomb(self, ship, action):
        if ship.bombs <= 0:
            return "no bombs left"
        if any(b["node"] == ship.node for b in self.bombs):
            return "there is already a bomb here"
        lo, hi, fuse = self._fuse_range(ship)
        if action.get("fuse") is not None:
            fuse = action["fuse"]
            if type(fuse) is not int or not lo <= fuse <= hi:
                return (f"fuse must be a whole number from {lo} to {hi}" if lo != hi
                        else f"the fuse of your bombs is fixed at {lo}")
        ship.bombs -= 1
        ship.bombs_dropped += 1
        ship.fuses.append(fuse)
        self.bombs.append({"id": self._new_id(), "node": ship.node, "timer": fuse, "fuse": fuse,
                           "range": self._blast_range(ship), "owner": ship.name})
        self._record("bomb", ship=ship.name, node=ship.node, fuse=fuse, range=self._blast_range(ship))
        return None

    def _do_pickup(self, ship, action):
        planet = self.planet_at.get(ship.node)
        if planet is None:
            return "not at a planet"
        if len(ship.cargo) >= self._capacity(ship):
            return "cargo hold is full"
        parcel_id = action.get("parcel")
        for parcel in self.parcels[planet["name"]]:
            if parcel["id"] == parcel_id:
                if parcel["weight"] > self._max_weight(ship):
                    return (f"parcel {parcel_id} is {WEIGHT_NAMES[parcel['weight'] - 1]} "
                            f"(weight {parcel['weight']}) but you can only lift weight {self._max_weight(ship)}")
                self.parcels[planet["name"]].remove(parcel)
                ship.cargo.append(parcel)
                ship.pickups += 1
                self._record("pickup", ship=ship.name, planet=planet["name"], node=planet["node"],
                             colour=parcel["colour"], weight=parcel["weight"])
                return None
        return f"no parcel {parcel_id} on {planet['name']}"

    def _do_drop(self, ship, action):
        """Deliver a parcel if the planet here has asked for its colour. Otherwise leave it on the
        planet for anyone to pick up, or throw it away if there is no planet or no room."""
        parcel_id = action.get("parcel")
        parcel = next((p for p in ship.cargo if p["id"] == parcel_id), None)
        if parcel is None:
            return f"you are not carrying parcel {parcel_id}"
        ship.cargo.remove(parcel)
        planet = self.planet_at.get(ship.node)
        request = None
        if planet is not None:
            request = next((r for r in self.requests
                            if r["planet"] == planet["name"] and r["colour"] == parcel["colour"]), None)
        if request is None:
            left = planet is not None and len(self.parcels[planet["name"]]) < self.cfg.max_parcels_per_planet
            if left:
                self.parcels[planet["name"]].append(parcel)
            else:
                self._say("info", f"{ship.name} threw away a {parcel['colour']} parcel")
            self._record("drop", ship=ship.name, planet=planet["name"] if left else None, node=ship.node,
                         colour=parcel["colour"], weight=parcel["weight"])
            return None
        reward = request["reward"] + self.cfg.weight_bonus * (parcel["weight"] - 1)
        self.requests.remove(request)
        ship.score += reward
        ship.earned += reward
        ship.deliveries += 1
        self._record("delivery", ship=ship.name, planet=planet["name"], node=planet["node"],
                     colour=parcel["colour"], weight=parcel["weight"], reward=reward)
        self._say("deliver", f"{ship.name} delivered a {WEIGHT_NAMES[parcel['weight'] - 1]} "
                             f"{parcel['colour']} parcel to {planet['name']} (+{reward})")
        return None

    def _do_buy(self, ship, action):
        planet = self.planet_at.get(ship.node)
        if planet is None or not planet["workshop"]:
            return "not at a workshop planet"
        name = action.get("upgrade")
        problem = self._purchase(ship, name)
        if problem:
            return problem
        self._say("buy", f"{ship.name} bought {name} level {ship.upgrades[name]} at {planet['name']} "
                         f"(-{self.cfg.upgrade_price[name]})")
        self.purchases.append({"ship": ship.name, "upgrade": name, "level": ship.upgrades[name],
                               "planet": planet["name"], "node": planet["node"],
                               "price": self.cfg.upgrade_price[name]})
        self._record("upgrade", ship=ship.name, upgrade=name, level=ship.upgrades[name],
                     price=self.cfg.upgrade_price[name], planet=planet["name"], node=planet["node"])
        return None

    def _purchase(self, ship, name):
        """Spend points on the next level of an upgrade. Returns a problem description, or None."""
        if not isinstance(name, str) or name not in UPGRADES:
            return f"unknown upgrade {name!r} (choose from {', '.join(UPGRADES)})"
        price = self._prices(ship)[name]
        if price is None:
            return f"{name} is already at its maximum level"
        if ship.score < price:
            return f"{name} costs {price} points but you only have {ship.score}"
        ship.score -= price
        ship.spent += price
        ship.upgrades[name] += 1
        return None

    def _opening(self):
        """Before tick 1 every ship may spend its starting points, seeing the map but no other ship."""
        self.opening_buys = []
        if not self.cfg.opening:
            return
        planets = [{"name": p["name"], "node": p["node"], "armoury": p["armoury"], "workshop": p["workshop"],
                    "stock": 0, "parcels": []} for p in self.map.planets]
        waiting = []
        for ship in self.ships:
            view = self._ship_view(ship)
            state = copy.deepcopy({
                "tick": 0, "phase": "setup", "max_ticks": self.cfg.max_ticks, "me": view, "ships": [view],
                "scoreboard": [], "planets": planets, "requests": [], "bombs": [], "history": [],
                "config": self.cfg.public(), "match": self._match_for_ships(), "graph": ship.graph,
            })
            state["me"]["memory"] = list(ship.memory)
            controller = ship.controller
            if hasattr(controller, "submit_setup"):
                controller.submit_setup(state)
                waiting.append(ship)
            elif hasattr(controller, "setup"):
                self._buy_opening(ship, *controller.setup(state))
                self._save_memory(ship)
        for ship in waiting:
            self._buy_opening(ship, *ship.controller.collect_setup())
            self._save_memory(ship)
        self._write_logs("setup")

    def _log_header(self):
        """Start each round of every ship's log with what is needed to understand or repeat the game."""
        info, seed = self.match_info, self.cfg.seed
        rules = {k: v for k, v in dataclasses.asdict(self.cfg).items() if k != "log_dir"}
        length = (f"{info['rounds']} rounds" if info.get("rounds") else
                  f"first to {info['first_to']} round wins" if info["first_to"] > 1 else "a single game")
        names = ", ".join(s.name for s in self.ships)
        for number, ship in enumerate(self.ships, start=1):
            self.ship_logs.write(ship.name, f"round {info['round']} start", "\n".join([
                f"game seed {seed} (the match began at seed {seed - info['round'] + 1}); match: {length}",
                f"you are ship {number} of {len(self.ships)} ({names}), team {ship.team}; "
                f"your random numbers start from seed {getattr(ship.controller, 'seed', None)}",
                "rules: " + json.dumps(rules, sort_keys=True)]), None)

    def _match_for_ships(self):
        """The match standings as ships see them: the seeds of earlier rounds are not shown."""
        info = copy.deepcopy(self.match_info)
        for entry in info["history"]:
            entry.pop("seed", None)
        return info

    def _write_logs(self, when):
        if self.ship_logs is not None:
            for ship in self.ships:
                self.ship_logs.write(ship.name, f"round {self.match_info['round']} {when}", ship.log, ship.error)

    def _buy_opening(self, ship, names, output, error):
        ship.log, ship.error = output, error
        for name in names:
            problem = self._purchase(ship, name)
            if problem:
                ship.error = ship.error or f"setup: {problem}"
                continue
            price = self.cfg.upgrade_price[name]
            self.opening_buys.append({"ship": ship.name, "upgrade": name, "level": ship.upgrades[name],
                                      "price": price})
            self._record("upgrade", ship=ship.name, upgrade=name, level=ship.upgrades[name], price=price,
                         planet=None, node=None)
            self._say("buy", f"{ship.name} bought {name} level {ship.upgrades[name]} before the start (-{price})")

    def _do_restock(self, ship, action):
        planet = self.planet_at.get(ship.node)
        if planet is None or not planet["armoury"]:
            return "not at an armoury planet"
        if ship.bombs >= self._max_bombs(ship):
            return "bomb bay is full"
        if self.stock[planet["name"]] <= 0:
            return f"{planet['name']} has no bombs in stock"
        taken = min(self.stock[planet["name"]], self._max_bombs(ship) - ship.bombs)
        self.stock[planet["name"]] -= taken
        ship.bombs += taken
        self._record("restock", ship=ship.name, planet=planet["name"], node=planet["node"], bombs=taken)
        return None

    # ------------------------------------------------------------- explosions
    def _detonate(self):
        for bomb in self.bombs:
            bomb["timer"] -= 1
        queue = [b for b in self.bombs if b["timer"] <= 0]
        queued = {b["id"] for b in queue}
        victims = {}
        while queue:
            bomb = queue.pop()
            nodes, edges = self.map.blast(bomb["node"], bomb["range"])
            self.explosions.append({"node": bomb["node"], "nodes": sorted(nodes), "edges": sorted(edges)})
            for other in self.bombs:
                if other["id"] not in queued and other["node"] in nodes:
                    queued.add(other["id"])
                    queue.append(other)
            for ship in self.ships:
                if not ship.alive or ship.name in victims or ship.node not in nodes:
                    continue
                lethal = max(0, bomb["range"] - ship.upgrades["hull"])
                if self.map.hops[bomb["node"]][ship.node] <= lethal:
                    victims[ship.name] = bomb["owner"]
        self.bombs = [b for b in self.bombs if b["id"] not in queued]
        suicides = {name for name, owner in victims.items() if name == owner}
        for ship in self.ships:
            if ship.name in victims:
                owner = victims[ship.name]
                self._kill(ship, owner, bounty=owner not in suicides)

    def _collide(self, before):
        """Ships crash into each other (never at a planet, where they dock) and into bombs."""
        alive = [s for s in self.ships if s.alive]
        crashed = {}                                  # ship name -> names of what it hit
        by_node = {}
        for ship in alive:
            by_node.setdefault(ship.node, []).append(ship)
        for node, group in by_node.items():
            if len(group) > 1 and node not in self.planet_at:
                for ship in group:
                    crashed[ship.name] = [o.name for o in group if o is not ship]
        for i, a in enumerate(alive):                 # two ships passing along the same edge
            for b in alive[i + 1:]:
                if a.node != before[a.name] and a.node == before[b.name] and b.node == before[a.name]:
                    crashed.setdefault(a.name, []).append(b.name)
                    crashed.setdefault(b.name, []).append(a.name)
        for ship in alive:                            # flying into a bomb sets it off
            if ship.node == before[ship.name]:
                continue
            for bomb in self.bombs:
                if bomb["node"] == ship.node:
                    bomb["timer"] = 0
                    self._say("death", f"{ship.name} flew into {bomb['owner']}'s bomb!")
        for ship in alive:
            if ship.name in crashed:
                others = ", ".join(sorted(set(crashed[ship.name])))
                self.explosions.append({"node": ship.node, "nodes": [ship.node], "edges": []})
                ship.crashes += 1
                self._record("destroyed", ship=ship.name, node=ship.node, cause="crash",
                             by=sorted(set(crashed[ship.name])), bounty=0)
                fine, lost = self._wreck(ship)
                self._say("death", f"{ship.name} crashed into {others} (-{fine}){lost}")

    def _wreck(self, ship):
        """Destroy a ship: lose points (never below 0), all cargo, and wait to respawn.

        Returns (points lost, text about lost parcels). Upgrades are kept.
        """
        lost = len(ship.cargo)
        fine = min(ship.score, self.cfg.death_penalty)
        ship.score -= fine
        ship.alive, ship.node, ship.cargo, ship.light = False, None, [], False
        ship.bombs, ship.respawn_in = 0, self.cfg.respawn_delay
        ship.deaths += 1
        return fine, (f", losing {lost} parcel{'s' if lost != 1 else ''}" if lost else "")

    def _kill(self, ship, owner, bounty=True):
        """Destroyed by `owner`'s bomb. The owner is paid a bounty unless its own bomb got it too."""
        node = ship.node
        fine, extra = self._wreck(ship)
        if owner == ship.name:
            ship.self_kills += 1
            self._record("destroyed", ship=ship.name, node=node, cause="self", by=[owner], bounty=0)
            self._say("death", f"{ship.name} blew themselves up (-{fine}){extra}")
            return
        self._say("death", f"{ship.name} was blown up by {owner}'s bomb (-{fine}){extra}")
        killer = next((s for s in self.ships if s.name == owner), None)
        reward = 0
        if killer:
            killer.kills += 1
            killer.victims[ship.name] = killer.victims.get(ship.name, 0) + 1
            reward = self._bounty(killer) if bounty and killer.team != ship.team else 0
            if reward:
                killer.score += reward
                killer.earned += reward
                killer.bounty_earned += reward
                self._say("deliver", f"{owner} collects a bounty of +{reward} for destroying {ship.name}")
        self._record("destroyed", ship=ship.name, node=node, cause="bomb", by=[owner], bounty=reward)

    # ----------------------------------------------------------------- upkeep
    def _upkeep(self, initial=False):
        cfg = self.cfg
        if not initial and cfg.armoury_regen_ticks and self.tick % cfg.armoury_regen_ticks == 0:
            for name in self.stock:
                self.stock[name] = min(cfg.armoury_stock, self.stock[name] + 1)

        for request in [r for r in self.requests if r["expires"] <= self.tick and not initial]:
            self.requests.remove(request)
            self._record("request_expired", planet=request["planet"], colour=request["colour"])
            self._say("info", f"Request expired: {request['colour']} parcel to {request['planet']}")

        names = list(self.planets)
        spare_due = initial or (cfg.parcel_spawn_ticks and self.tick % cfg.parcel_spawn_ticks == 0)
        if spare_due and sum(len(v) for v in self.parcels.values()) < len(names) * 1.5:
            for _ in range(len(names) // 2 if initial else 1):
                weight = self.rng.choices((1, 2, 3, 4), cfg.weight_odds)[0]
                self._spawn_parcel(self.rng.choice(cfg.colours), None, weight)

        while len(self.requests) < max(cfg.min_open_requests, len(self.ships) + 2):
            demand = self._new_demand()
            if demand is None:
                break
            colour, planet = demand
            self.requests.append({"id": self._new_id(), "colour": colour, "planet": planet,
                                  "reward": cfg.delivery_reward, "expires": self.tick + cfg.request_lifetime})
        self._ensure_supply()

    def _new_demand(self):
        """A (colour, planet) for a new request: that planet has no such parcel, on the ground or docked."""
        present = {name: {p["colour"] for p in ps} for name, ps in self.parcels.items()}
        for ship in self.ships:
            planet = self.planet_at.get(ship.node) if ship.alive else None
            if planet is not None:
                present[planet["name"]] |= {p["colour"] for p in ship.cargo}
        options = [(colour, name) for name in self.planets for colour in self.cfg.colours
                   if colour not in present[name]]
        return self.rng.choice(options) if options else None

    def _ensure_supply(self):
        """Every open request can always be met by a light parcel from some other planet."""
        available = [(p["colour"], name) for name, ps in self.parcels.items() for p in ps]
        available += [(p["colour"], None) for s in self.ships for p in s.cargo]
        for request in list(self.requests):
            if request not in self.requests:                 # cancelled by a parcel spawned for another
                continue
            for i, (colour, planet) in enumerate(available):
                if colour == request["colour"] and planet != request["planet"]:
                    del available[i]
                    break
            else:
                self._spawn_parcel(request["colour"], request["planet"], 1)

    def _spawn_parcel(self, colour, avoid_planet, weight):
        """Put a new parcel on a planet. A request for that colour there is no longer needed."""
        options = [n for n, ps in self.parcels.items()
                   if n != avoid_planet and len(ps) < self.cfg.max_parcels_per_planet]
        if options:
            planet = self.rng.choice(options)
            self.parcels[planet].append({"id": self._new_id(), "colour": colour, "weight": weight})
            for request in [r for r in self.requests if r["planet"] == planet and r["colour"] == colour]:
                self.requests.remove(request)
                self._record("request_cancelled", planet=planet, colour=colour)
                self._say("info", f"Request cancelled: a {colour} parcel appeared at {planet}")
