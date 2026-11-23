"""Tunable game rules. Everything the teams are told about lives here."""

from dataclasses import dataclass, field, fields

PARCEL_COLOURS = {
    "red": "#e5484d",
    "blue": "#3b82f6",
    "green": "#30a46c",
    "yellow": "#f5c518",
    "purple": "#a259ff",
}

DIFFICULTY_NAMES = ("easy", "medium", "hard", "very hard")
WEIGHT_NAMES = ("light", "medium", "heavy", "huge")
UPGRADES = ("warhead", "hull", "hold", "arsenal", "crane", "engine", "targeting")
FUSE_MODES = ("fixed", "free", "linked", "sized")

PLANET_NAMES = [
    "Aurora", "Borealis", "Cinder", "Dune", "Ember", "Frost", "Gaia", "Helix", "Ion",
    "Jovian", "Kepler", "Luna", "Mira", "Nova", "Orion", "Pulsar", "Quasar", "Rigel",
    "Sol", "Titan", "Umbra", "Vega", "Wisp", "Zephyr",
]


@dataclass
class Config:
    # map
    cols: int = 10
    rows: int = 7
    edge_drop: float = 0.22          # fraction of grid edges removed
    diagonal_chance: float = 0.3     # chance each grid cell gets one diagonal edge
    easy_extra: float = 0.2          # share of non-tree lanes that are also easy
    planets: int = 12
    armouries: int = 3               # planets that sell bombs
    workshops: int = 3               # planets that sell upgrades
    # match
    seed: int = 1
    max_ticks: int = 400
    turn_budget: int = 150_000       # interpreter steps a ship may use per turn
    start_points: int = 400
    opening: bool = True             # ships may spend their starting points before tick 1
    # bombs
    bomb_timer: int = 5              # the standard fuse: ticks until a dropped bomb explodes
    fuse_mode: str = "free"          # who may choose a bomb's fuse: see FUSE_MODES
    fuse_min: int = 2                # shortest fuse a ship may ever choose
    fuse_max: int = 8                # longest fuse a ship may ever choose
    fuse_link: int = 3               # "linked" mode: fuse = blast range + this
    # A new ship is as weak as it can be: every one of these starts at its minimum and is
    # raised by an upgrade (blast_range by warhead, max_bombs by arsenal, cargo_capacity by hold).
    blast_range: int = 1             # edges the blast travels in every direction
    start_bombs: int = 1             # bombs a ship has after (re)spawning
    max_bombs: int = 1
    armoury_stock: int = 4
    armoury_regen_ticks: int = 5     # one bomb is added to each armoury this often
    # parcels and requests
    cargo_capacity: int = 1
    delivery_reward: int = 100
    weight_bonus: int = 40           # extra points per weight step above light
    weight_odds: list = field(default_factory=lambda: [10, 3, 2, 1])  # light/medium/heavy/huge spare parcels
    survival_points: int = 1         # every ship that is alive at the end of a tick scores this
    death_penalty: int = 50
    kill_bonus: int = 0              # points everyone gets for blowing up another ship
    bounty_bonus: int = 120          # extra points per kill for each level of the targeting upgrade
    respawn_delay: int = 5
    collisions: bool = True          # ships crash into each other (never at a planet) and into bombs
    request_lifetime: int = 80
    min_open_requests: int = 4
    parcel_spawn_ticks: int = 7      # a spare random parcel appears this often
    max_parcels_per_planet: int = 4
    history_limit: int = 100         # how many recent public events (state.history) ships can read
    memory_size: int = 256           # whole numbers each ship may keep between turns and rounds (state.me.memory)
    colours: list = field(default_factory=lambda: list(PARCEL_COLOURS))
    # Upgrades. Every upgrade has the same number of levels and a constant price per level;
    # only the price differs between upgrades.
    upgrade_levels: int = 3
    upgrade_price: dict = field(default_factory=lambda: {
        "engine": 125,       # each level: fly one difficulty harder
        "crane": 200,        # each level: lift one weight class heavier
        "hold": 45,          # each level: +1 parcel in the hold
        "arsenal": 40,       # each level: +1 bomb in the bomb bay
        "warhead": 50,       # each level: +1 blast range
        "hull": 150,         # each level: the outermost ring of a blast no longer hurts
        "targeting": 110,    # each level: +bounty_bonus points per ship your bombs destroy
    })
    # Each ship runs in its own process with this much CPU time per turn (milliseconds). A ship
    # that runs out of time, or does not answer within turn_wall_ms, does nothing that turn.
    isolate_ships: bool = True
    turn_time_ms: int = 200
    turn_wall_ms: int = 2000
    max_timeouts: int = 3            # unanswered turns in a row before a ship is shut down for the round
    worker_memory_mb: int = 1024
    # Debug mode: when set, everything a ship prints (and each error it causes) is written to
    # <log_dir>/<ship name>.log.
    log_dir: str = ""

    def public(self):
        """The subset of rules handed to ship code."""
        keys = ("max_ticks", "start_points", "bomb_timer", "fuse_mode", "fuse_min", "fuse_max",
                "blast_range", "start_bombs",
                "max_bombs", "cargo_capacity", "delivery_reward", "weight_bonus",
                "death_penalty", "survival_points", "kill_bonus", "bounty_bonus", "respawn_delay", "request_lifetime",
                "collisions", "upgrade_levels", "turn_time_ms", "armoury_stock", "armoury_regen_ticks",
                "parcel_spawn_ticks", "max_parcels_per_planet", "history_limit", "memory_size")
        out = {k: getattr(self, k) for k in keys}
        out["colours"] = list(self.colours)
        out["upgrade_price"] = dict(self.upgrade_price)
        out["difficulties"] = list(DIFFICULTY_NAMES)
        out["weights"] = list(WEIGHT_NAMES)
        return out

    def override(self, **values):
        known = {f.name for f in fields(self)}
        for key, value in values.items():
            if key not in known:
                raise KeyError(f"unknown setting '{key}'")
            setattr(self, key, value)
        return self
