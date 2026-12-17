# The rules

[Back to the README](../README.md)

Every number here is the default. The host can change any of them (`-c upgrade_price.engine=120`),
so read the ones in force from `state.config`, and your own current prices from
`state.me.prices`, rather than hard-coding them. The defaults live in `graphblaster/config.py`.

## The map

* The map is a **planar graph**: nodes joined by edges that never cross. Most nodes are empty
  space (small dots); only a few have planets. Every edge is the same length: long lanes are
  broken up by extra dot nodes.
* Edges have a **difficulty**, shown by colour: easy (green), medium (yellow), hard (orange)
  and very hard (red). You can get anywhere using only easy edges; the harder ones are
  shortcuts, and the bigger the shortcut the harder the edge. A new ship can only fly easy
  edges (`state.me.max_difficulty` is 1). The `engine` upgrade lets it use harder ones.
* Every round of a match is played on a new map.

## Time

* Time is in **ticks**. Each tick every ship chooses one action. All ships act at the same
  moment, using the same snapshot of the world. Moving along an edge takes exactly one tick,
  and ships always sit on a node.
* After everyone has acted, crashes are checked, then bombs whose timer has run out go off. A
  bomb whose `timer` is 1 explodes at the end of this tick, and a ship that ends the tick inside
  the lethal part of the blast is destroyed.
* The game is deterministic apart from the random numbers your own code asks for, and `random`
  is seeded from the game's seed, so the same seed (`-s`) replays the same game.

## Parcels and requests

* **Parcels** sit on planets, each with a colour. The **requests** list says things like
  *"deliver a red parcel to Gaia"*. Drop a matching parcel at that planet and you score. Any
  red parcel will do. Requests expire after 80 ticks.
* Parcels have a **weight**: light (1), medium (2), heavy (3) or huge (4), drawn bigger. A new
  ship can only lift light ones (`state.me.max_weight` is 1); `crane` lifts heavier ones. A
  heavier parcel is worth more: +40 per weight step above light on top of the request's reward.
  Requests only name a colour, so a light parcel always works.
* Your hold carries 1 parcel to start with (`state.me.capacity`); `hold` adds room. **If your
  ship is destroyed, by a bomb or a crash, all of its cargo is destroyed with it.**
* **Dropping.** `drop(parcel)` works anywhere and always frees a place in your hold. At a planet
  that has asked for the parcel's colour it is a delivery. At any other planet the parcel is left
  there, for you or anyone else to pick up again later. In open space, or at a planet already
  holding as many parcels as it can (4), it is thrown away, gone for good (the game will supply
  another if a request needs it). If two ships deliver to the same request on the same tick, the
  game picks one at random to score; the other one's parcel is left on the planet.
* **Nobody asks for what they already have.** A new request is never for a colour that is on
  that planet at the time (waiting there, or in the hold of a ship docked there), and if a
  parcel of that colour later appears at the planet, the request is cancelled. The game always
  makes sure every request can be met from some other planet. The viewer shows what each planet
  wants as an **empty square** of that colour above it, and the parcels waiting there as filled
  squares.

## Crashes

A node in open space (a dot) can hold **one ship**; a **planet can hold any number**, because
ships dock there. A crash destroys every ship involved, in two cases:

* two or more ships end a tick on the same space node, including one that flies in on top of a
  ship that is staying put;
* two ships swap places along an edge. This applies even if one end of the edge is a planet.

Ships at a planet never crash into each other, however many are there, and a ship passing
through a planet node is safe too. Flying onto a node that holds a bomb sets the bomb off at
once, planet or not. A crash costs the same as any other destruction (-50 and your cargo).

## Bombs

* You start with 1 bomb and your bay holds only 1 (`state.me.max_bombs`); `arsenal` makes it
  bigger. One bomb per node.
* A bomb you lay sits on your node and explodes when its fuse runs out. **You choose the
  fuse**: `bomb(fuse)` takes 2 to 8 ticks (`bomb()` uses the standard 5). A bomb with
  fuse F goes off at the end of the F-th tick, so you get F-1 moves to run clear. A short fuse
  gives a victim less time to escape (and you too), a long one makes a lasting obstacle.
* The blast travels **1 edge** (`warhead` adds more) from the bomb in every direction, along
  every path, whatever the edges' difficulty. Any ship on one of those nodes is destroyed,
  **including you**, unless its hull protects it. A blast sets off any other bomb it reaches.
* Some planets are **armouries** (dashed orange ring). One `restock()` there fills your bomb bay
  as far as the armoury's stock allows. Each armoury holds 4 bombs and gains one every 5 ticks,
  so a bigger bay means fewer trips.
* A destroyed ship comes back after 5 ticks at a random safe node, with the starting bombs and
  an empty hold. It **keeps its upgrades**.

## Points

Every ship starts with **400 points**, and your points never drop below 0.

| Event | Points |
|-------|--------|
| Stay alive for a tick | +1 |
| Deliver a requested parcel | +100 (+40 per weight step above light) |
| Your ship is destroyed (bomb, crash, or your own mistake) | -50, but never below 0 |
| Your bombs destroy another ship | +120 per level of `targeting` |
| Buy an upgrade | the price |

## Upgrades

Points are also money. Some planets are **workshops**: they have a glowing blue ring and an
"UPGRADE SHOP" badge. While you are at one, `buy("engine")` (and so on) spends points on a
permanent upgrade. The scoreboard shows current points, so spending is a bet that the upgrade
pays for itself. In the viewer, a banner pops up over the shop whenever someone buys something,
and the scoreboard shows each ship's upgrades as icons with their levels.

Every upgrade is named after a part of the ship and has **3 levels**, and every level of an
upgrade costs the **same price**; the prices differ between upgrades.

| Upgrade | Each level gives | Price per level |
|---------|------------------|-----------------|
| `engine` | fly one difficulty harder: medium, hard, then very hard | 125 |
| `crane` | lift one weight class heavier: medium, heavy, then huge | 200 |
| `hold` | +1 parcel in the hold | 45 |
| `arsenal` | +1 bomb in the bomb bay | 40 |
| `warhead` | +1 to the blast range of your bombs | 50 |
| `hull` | the outermost ring of a blast no longer hurts you | 150 |
| `targeting` | +120 points for every ship your bombs destroy | 110 |

**Hull in detail.** A bomb with blast range R destroys a ship `d` edges away only if
`d <= R - hull` (never less than the bomb's own node, which always does). With a range of 2,
hull 1 makes you safe at distance 2 and hull 2 or more only leaves the bomb's own node deadly.
Against someone's warhead-upgraded bomb, the same hull covers the same number of outer rings.

**Targeting in detail.** Each level of `targeting` pays 120 points for every other ship your
bombs destroy (so level 3 pays 360 a kill). You get nothing if one of your own bombs also
destroys *you* in the same tick, and crashes pay nothing. The bounty is paid for kills only;
the victim still just loses its usual -50. Destroying a teammate pays no bounty, so points
cannot be passed around a team by staging kills.

## The opening phase

Before the round starts, every ship's `setup(state)` is called once. You can see the map and
the shops, but not the other ships or what they buy. Return a list of upgrade names, such as
`["engine", "engine", "hold"]`. They are bought in order, skipping any you cannot afford
(`check` reports it), and everyone sees them once the round starts. It is a real choice: speed
(engine), carrying more (hold, crane) or fighting (hull, warhead, arsenal, targeting). If you
have no `setup` function, you buy nothing. `setup` has the same step and time limits as `turn`.
In `setup`, `state.phase` is `"setup"` (it is `"play"` in `turn`).

## Matches

A match is a series of rounds, each on a new map with everyone's points reset to the start. The
highest score wins a round (a tie is a win for each leader), and that round counts as a win for
the ship's team. The host chooses how it ends: either the first team to win N rounds takes the
match, or exactly N rounds are played and the team with the most round wins (then the most
points) takes it. A ship that is not in a team is a team of one. The scoreboard ranks ships.
Your code is loaded afresh for every round, so its globals start again, but its saved memory
(`state.me.memory`) carries on. See [Writing a ship](writing-a-ship.md).
