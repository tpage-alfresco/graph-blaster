# Writing a ship

[Back to the README](../README.md)

Your `ship.py` must define `turn(state)`, called once a tick. It may also define `setup(state)`,
called once before each round for your opening purchases (see [the rules](rules.md#the-opening-phase)).

## Actions

`turn` must return exactly one of these:

| Return | Effect |
|--------|--------|
| `move(edge_id)` | fly along that edge (it must touch your node and not be too difficult for you); you arrive this tick |
| `bomb()` or `bomb(fuse)` | lay a bomb on your node (one bomb per node); `fuse` is 2-8 ticks, default 5 |
| `pickup(parcel)` | take a parcel from the planet you are at; `parcel` is one of `planet.parcels` (or its `id`) |
| `drop(parcel)` | let go of one of your parcels, anywhere: a delivery if the planet you are at asked for its colour, otherwise it is left on the planet, or thrown away in open space |
| `restock()` | at an armoury planet, fill your bomb bay from its stock |
| `buy(upgrade)` | at a workshop planet, buy the next level of `"engine"`, `"crane"`, `"hold"`, `"arsenal"`, `"warhead"`, `"hull"` or `"targeting"` |
| `light(on)` | switch your ship's light on or off: `light(True)`, `light(False)`, or `light()` for on |

To stay where you are, return nothing (`return None`, or just fall off the end of the
function). If your code crashes, returns something else, or does something impossible, your
ship also just waits for that tick. Nothing else is affected.

The actions are ordinary names, so a variable with the same name hides one: after
`for bomb in state.bombs:`, `bomb()` in the same function calls that bomb's data and fails.
Pick another name, such as `for laid in state.bombs:`.

## What `state` contains

Everything is plain data: dicts and lists. For dicts you can write `state.me.node` instead of
`state["me"]["node"]`. (Avoid reading a key that is also a dict method name, such as `items`;
none of the keys below are.)

```
state.tick, state.max_ticks
state.phase                 # "setup" inside setup(), "play" inside turn()

state.me                    # your own ship, same fields as an entry of state.ships
state.ships[]               # every ship, including you - all of this is public
    .name  .team  .alive  .score  .bombs  .respawn_in
    .node                   # node id, or None while destroyed
    .cargo[]                # {id, colour, weight}
    .capacity               # parcels the hold can take
    .max_weight             # heaviest parcel it can lift (1-4)
    .max_difficulty         # hardest edge it can fly (1-4)
    .max_bombs              # bomb bay size
    .blast_range            # how far its bombs reach
    .bounty                 # points it earns per ship its bombs destroy
    .fuse_min  .fuse_max  .fuse_default   # fuse lengths it may choose (2, 8 and 5 by default)
    .upgrades               # {engine, crane, hold, arsenal, warhead, hull, targeting} levels bought
    .prices                 # next price of each upgrade, or None when maxed out
    .deliveries             # parcels delivered
    .deaths                 # times destroyed
    .earned                 # points from deliveries and bounties so far
    .survival               # points from staying alive so far (not counted in .earned)
    .spent                  # points spent on upgrades
    .pickups                # parcels collected
    .bombs_dropped
    .kills                  # ships its bombs have destroyed
    .victims                # {ship name: times its bombs destroyed that ship}
    .self_kills             # times its own bombs destroyed it
    .crashes                # times it crashed into another ship
    .previous_node          # the node it left when it last moved (None after a respawn)
    .light                  # True while its light is on
state.me.memory[]           # only on state.me: 256 whole numbers you may change and keep
state.scoreboard[]          # {rank, name, team, score}, best first
state.history[]             # the most recent public events, oldest first

state.planets[]
    .name  .node
    .armoury  .stock        # sells bombs; stock = bombs available
    .workshop               # sells upgrades
    .parcels[]              # {id, colour, weight} waiting here

state.requests[]            # {id, colour, planet, reward, expires_in}
state.bombs[]               # {id, node, timer, fuse, range, owner}
                            # timer = ticks until it explodes, fuse = the length it started with

state.graph.nodes[]         # {id, x, y}
state.graph.edges[]         # {id, a, b, difficulty}   difficulty 1 easy .. 4 very hard
state.graph.adjacent[node]  # list of {edge, to, difficulty} leaving that node

state.match                 # {round, first_to, rounds, wins: {name: rounds won}, points, history}
                            # a single game is a match with first_to 1 and round 1; in a match of
                            # a fixed number of rounds, rounds is that number and first_to is None
                            # history has one entry per finished round: {round, seed, winners, scores,
                            #   stats: {ship name: {deliveries, pickups, deaths, kills, victims,
                            #   self_kills, crashes, bombs_dropped, earned, spent, upgrades}}}

state.config                # the rules in force: bomb_timer, blast_range, upgrade_price, ...
```

## Seeing the competition

Every ship can see every other ship's score, upgrades, bombs, cargo and record. Is the leader
rich from deliveries, or armoured with a thick hull and dangerous? `kills` and `victims` say
whose bombs have destroyed whom, and `self_kills` and `crashes` how often a ship has destroyed
itself. Is someone hunting you, or is everyone just hitting the leader? `team` tells teammates
from rivals; a ship that is not in a team is a team of one, named after itself.

**`state.history`** lists the last 100 public events (`history_limit`), oldest first. Every
event has a `tick` and a `type`; the rest depends on the type:

| `type` | Other fields | When |
|--------|--------------|------|
| `pickup` | `ship`, `planet`, `node`, `colour`, `weight` | a ship collects a parcel |
| `delivery` | `ship`, `planet`, `node`, `colour`, `weight`, `reward` | a delivery scores |
| `drop` | `ship`, `planet`, `node`, `colour`, `weight` | a ship lets go of a parcel without delivering it. `planet` is where it was left, or `None` if it was thrown away (open space, or a planet with no room) |
| `upgrade` | `ship`, `upgrade`, `level`, `price`, `planet`, `node` | an upgrade is bought; the opening purchases have `tick` 0 and `planet` and `node` of `None` |
| `bomb` | `ship`, `node`, `fuse`, `range` | a bomb is laid |
| `restock` | `ship`, `planet`, `node`, `bombs` | a ship fills its bomb bay |
| `destroyed` | `ship`, `node`, `cause`, `by`, `bounty` | a ship is destroyed. `by` is a list of ship names, and `cause` says who they are: `"bomb"` (the bomb's owner), `"self"` (the ship itself) or `"crash"` (the ships it hit); `bounty` is what the bomber was paid |
| `respawn` | `ship`, `node` | a destroyed ship comes back |
| `request_expired`, `request_cancelled` | `planet`, `colour` | a request ran out of time, or was cancelled because a parcel of that colour appeared at its planet |

`node` is where it happened, so you can see where rivals collect, where they bomb and where
they die. The list is a window: a busy game produces roughly 250 events with 3 ships, 550 with
6 and 1,100 with 11, so 100 events cover about 160, 70 or 37 ticks. To look further back, keep
your own record in globals as you read it (events with a `tick` you have not seen yet are the
new ones). The totals on each ship are never cut off.

**Who is about to win the match?** `state.match.wins` says how many rounds each ship has won
and `state.match.first_to` how many it takes, so a ship with `first_to - 1` wins is one round
from the title and everyone else might decide to gang up on it. The wins show the rounds
already finished. `state.match.round` is the current round, and `state.match.history` has the earlier rounds in full, so a ship can learn from
them. In a single game `first_to` is 1 and `wins` is all zeros. A match can instead be a fixed
number of rounds: then `state.match.rounds` is that number and `first_to` is `None`, so check it
before doing sums with it. `state.match.rounds` is `None` in a first-to-N match.

## The light

Every ship has a light, off at the start and again after it is destroyed. Switching it with
`light(on)` uses your turn, and everyone sees the change in `state.ships[i].light` from the next
tick (the viewer draws a glow round the ship). It does nothing else. Ships have no other way to
pass messages: each runs on its own, with nothing in common but the public `state`, so the light
is the one channel between teammates. Your rivals can see it too.

## Memory

**Globals.** Top-level variables keep their values between turns, so keep plans in a global
(use `global name` inside a function to reassign it). Globals start afresh in every round, and
again if your ship is restarted for missing its deadline.

**Saved memory.** `state.me.memory` is a list of 256 whole numbers (`state.config.memory_size`),
all 0 at the start of a match. Change it in place (`state.me.memory[3] += 1`) or give it a whole
new list, in `turn` or in `setup`, and what you leave there when the function returns is saved.
It is private to your ship, and it lasts for the whole match: through every round and any
restart. It is lost when a new match starts or the server stops. Each number must be a whole
number from -2147483648 to 2147483647 and the list must stay exactly 256 long; anything else is
not saved, and `check` reports it. A turn that crashes or runs out of time saves nothing.
Numbers are all it holds, so a name needs a code of your own.

It is yours to keep or to wipe. To start every round clean, zero it in `setup()`, which runs
before each round:

```python
def setup(state):
    for i in range(len(state.me.memory)):
        state.me.memory[i] = 0
    return []
```

`examples/shopper` does this, because every round has a new map. To carry something over, leave
it alone: `examples/grudge` remembers who bombed it. Node ids and planets change between rounds,
so remember things that stay the same, such as another ship's place in `state.ships`.

## `navlib`: built-in helpers

`import navlib` gives you tested building blocks (`examples/grudge` and `examples/Duo` use
them): `reach_map` (breadth-first search honouring edge difficulty), `flee` and `danger_zone`
(blast and crash avoidance), `go_towards`, `attack_fuse` (the shortest fuse you can outrun),
`opening` (the `setup` helper: buys a shopping list as far as you can afford it), `meets` and
`best_parcel` (parcels that suit a request), and `economy` (deliver, buy from a shopping list,
tidy up and collect). Read `graphblaster/lib/navlib.py` for the full list. Build on it, copy
from it, or ignore it and write your own; a `navlib.py` in your zip replaces it.
