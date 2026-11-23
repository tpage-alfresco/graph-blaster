# Graph Blaster

Write the brain of a spaceship. It flies a map of space lanes, delivers coloured parcels to
planets, lays Bomberman-style bombs and tries not to get blown up. The highest score when the
clock runs out wins.

![A game in progress: ships fly a map of coloured space lanes, deliver parcels and dodge bombs, with the scoreboard and the list of shipment requests on the right](docs/images/game.gif)

Your ship is a short Python-like program with a function `turn(state)`. Every tick the game
calls it with the whole world, and it returns one action. Every ship starts weak; the points
you earn buy upgrades. A competition is a **match**: rounds on fresh maps until one ship has
won N of them.

## Quick start

You need Python 3.9 or newer. Nothing to install.

```bash
cp -r examples/postie my_ship          # start from an example
python blaster.py check my_ship        # find mistakes and play a quick test game
python blaster.py serve -e -d .        # watch it at http://localhost:8000 and press Start
python blaster.py pack my_ship         # make my_ship.zip to hand in
```

`check` reports mistakes with line numbers and every turn that went wrong. Testing, debugging
and how to hand in are in [Testing and handing in](docs/handing-in.md).

## How the game works

* **The map** is a graph of nodes joined by edges that never cross. Most nodes are empty
  space; a few are planets. Moving along an edge takes one tick. An edge's colour is its
  difficulty, from green (easy) to red (very hard). A new ship can only fly green edges, but
  green edges reach everywhere; the others are shortcuts.
* **Everyone moves at once.** Each tick every ship returns one action, all decided from the
  same snapshot of the world.
* **Parcels and requests.** Parcels wait on planets, drawn as filled squares. A request, an
  empty square above a planet and a line in the list beside the map, asks for a colour at
  that planet. Pick up any parcel of that colour, fly it there and drop it to score.

<img src="docs/images/delivery.png" width="560" alt="Postie docked at the planet Jovian with a yellow parcel in its hold; two empty squares above Jovian, yellow and blue, show its requests">

*Postie is docked at Jovian carrying a yellow parcel (the small square under the planet). The
empty squares above Jovian are what it wants, yellow and blue, so dropping the parcel scores.*

* **Bombs.** `bomb(fuse)` leaves a bomb on your node that goes off 2 to 8 ticks later.
  Its blast runs 1 edge in every direction (more with upgrades) and destroys every ship it
  reaches, you included. The viewer shades the danger zone red. A blast sets off other bombs,
  and flying onto a bomb sets it off at once.

<img src="docs/images/bomb.png" width="720" alt="Two frames: a bomb on the planet Jovian showing 1 tick left, its red danger zone reaching Gambler; then the explosion, with Gambler gone">

*One tick to go: the bomb at Jovian shows 1 and its danger zone is shaded red. Gambler is inside
it. Then the bomb goes off and Gambler is destroyed.*

* **Crashes.** A node in open space holds one ship. Two ships that end a tick on the same one,
  or swap places along an edge, are all destroyed. A planet holds any number.
* **Being destroyed** costs 50 points and your cargo. You come back a few ticks later at a
  safe spot, keeping your upgrades.

### Points and upgrades

Every ship starts with 400 points, gets 1 for every tick it stays alive, 100 for a delivery
(plus 40 for each parcel weight class above light) and loses 50 when it is destroyed, never going
below 0. Points are also money: at a **workshop** (a planet with a blue ring and an "UPGRADE
SHOP" badge), `buy(name)` buys the next level of an upgrade. Each has 3 levels.

| Upgrade | Each level | Price |
|---------|------------|------:|
| `engine` | fly the next harder kind of edge | 125 |
| `crane` | lift the next heavier kind of parcel | 200 |
| `hold` | carry one more parcel | 45 |
| `arsenal` | carry one more bomb | 40 |
| `warhead` | your blasts reach one edge further | 50 |
| `hull` | the outermost ring of a blast no longer hurts you | 150 |
| `targeting` | 120 points for each ship your bombs destroy | 110 |

<img src="docs/images/shop.png" width="560" alt="A banner reading 'Shopper bought ENGINE 1' above the workshop planet Pulsar">

*Every purchase is announced over the shop, so everyone knows what everyone else has.*

Before each round, `setup(state)` lets you spend your starting points without seeing what the
others buy. Bombs are restocked at **armouries** (a dashed orange ring). The details,
including exactly how hull and targeting work, are in [the rules](docs/rules.md).

## Your first ship

```python
def turn(state):
    link = state.graph.adjacent[state.me.node][0]   # the first edge leaving my node
    return move(link.edge)
```

`turn` returns one action, or nothing to stay put:

| Action | Does |
|--------|------|
| `move(edge)` | fly along an edge that touches your node |
| `pickup(parcel)` | take a parcel from the planet you are at |
| `drop(parcel)` | let go of a parcel: a delivery if the planet you are at asked for its colour, otherwise it stays on the planet, or is thrown away in open space |
| `bomb(fuse)` | lay a bomb here, going off in 2-8 ticks (5 if you leave the fuse out) |
| `restock()` | refill your bombs at an armoury |
| `buy(upgrade)` | buy an upgrade at a workshop |
| `light(on)` | switch your ship's light on or off, the one way ships can signal to each other |

`state` holds everything, and almost all of it is public: `state.me` is your ship, and
`state.ships` has every ship's position, cargo, score, upgrades, team and record so far, along
with `state.planets`, `state.requests`, `state.bombs`, the map in `state.graph`, recent events
in `state.history` and the round wins in `state.match`. `state.me.memory` is 256 numbers of
your own that last the whole match. "[Writing a ship](docs/writing-a-ship.md)" describes this in more detail, and
`import navlib` gives you ready-made path-finding and bomb-dodging helpers.

The language is Python without classes, files, the network or most imports. Each turn gets
150,000 steps and 200 ms of CPU, plenty for a search across the map. The details are in
[the language](docs/language.md).

A team may hand in several ships, which share a colour; see [teams](docs/handing-in.md#teams).

## Examples

Each one is a starting point. Between them they use every action.

| Folder | What it shows |
|--------|---------------|
| `examples/drifter` | the simplest ship: a random edge every turn |
| `examples/postie` | finding, collecting and delivering parcels |
| `examples/boomer` | laying a bomb when another ship is within its blast range, then running clear, and restocking |
| `examples/shopper` | `setup` and `buy`; saved memory, cleared at the start of each round; a ship in two files; a ship drawn with `design` |
| `examples/grudge` | reading the history and match standings to pick a rival, remembering it across rounds, `navlib` |
| `examples/Duo` | a team of two: a hunter that never bombs its teammate, and a decoy |
| `examples/gambler` | every action, chosen at random; a ship with its own SVG picture |

## Further reading

| Page | For |
|------|-----|
| [The rules](docs/rules.md) | every rule and number in detail |
| [Writing a ship](docs/writing-a-ship.md) | everything in `state`, the event history, the light, saved memory and `navlib` |
| [The language](docs/language.md) | what the Python-like language allows, and its limits |
| [Testing and handing in](docs/handing-in.md) | `check`, debug logs, the zip, `ship.json`, designing your ship, teams |
