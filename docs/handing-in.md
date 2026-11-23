# Testing and handing in

[Back to the README](../README.md)

## Testing your ship

```bash
python blaster.py check my_ship        # validate it and play a test game against the examples
python blaster.py check my_ship -l     # the same, printing what your ship print()s as it happens
python blaster.py check my_ship -g     # debug mode: write everything to logs/<ship name>.log
python blaster.py serve -e -d .        # the viewer at http://localhost:8000
python blaster.py run -e -d . -w 3     # a whole match without the viewer, printing the results
```

`check` tells you about mistakes with line numbers, reports every turn where your ship crashed
or returned something invalid, and says how many steps your busiest turn used. Add `-a` to play
your ship on its own, without the examples.

**Debug mode.** With `-g` on `check`, `run` or `serve`, everything each ship prints is written to
a file of its own, `logs/<ship name>.log` (`-g some/dir` picks another directory). Each line says
when it was printed, for example `[round 1 tick 17] heading for Gaia`; errors your ship causes
(an impossible move, a crash in your code) are added as `ERROR` lines, and what `setup()` prints
is marked `setup`. The files start empty at the first round of a match and grow through the
later rounds. Each round opens with a header: the game's seed (give it to `-s` to replay that
map), how long the match is, which ship you are, the seed of your own random numbers, and every
rule in force, so you can see exactly what the game was.

**The viewer.** `serve -e -d .` loads the example ships (`-e`) plus any ship folder or `.zip` in
the current directory (`-d .`). It waits on a "Ready" screen until you press **Start** in a
browser on the same machine (add `-a` to start at once); **Pause** and **Resume** work during
the game, and **New game** reloads the ships. Press Ctrl-C to stop the server. Useful options:

| Option | Effect |
|--------|--------|
| `-t 200` | a faster game: milliseconds per tick (the default is 600) |
| `-s 7` | play a particular map; every game uses a random one unless you give a seed, and prints the seed it used so you can repeat it |
| `-w 3` | play a match: rounds on new maps until one ship has won 3 |
| `-n 200` | the game's length in ticks |

## What you hand in

A zip file containing, at the top level:

| File | Required | Purpose |
|------|----------|---------|
| `ship.py` | yes | your code; must define `turn(state)` |
| `ship.json` | yes | your ship's name and appearance |
| other `.py` files | no | helper modules, loaded with `import helpers` |
| an `.svg` file | no | a custom picture for your ship |

`python blaster.py pack my_ship` checks the folder and builds the zip for you.

## `ship.json`

```json
{
  "name": "Space Cadets",
  "colour": "#ff8800",
  "accent": "#ffffff",
  "shape": "rocket"
}
```

* `name` (required): up to 24 characters, shown above your ship. Must be unique.
* `colour`, `accent` (optional): hex colours for the default ship.
* `shape` (optional): `dart`, `saucer`, `rocket` or `wing`.
* `design` (optional): build your own ship from a few coloured shapes, see below.
* `svg` (optional): a picture that replaces the ship. Draw it in a 100x100 box with the nose
  pointing **up**. Only simple shapes are allowed (`path`, `circle`, `ellipse`, `rect`,
  `polygon`, `polyline`, `line`, `g`, gradients): no text, images, scripts or styles. `check`
  and `pack` tell you if something is rejected. `examples/gambler` has its own picture.

If you give several, `svg` wins over `design`, which wins over `shape`.

## Designing your ship

`"design"` is a list of up to 8 shapes, drawn in order (later ones on top). Picture a 40 x 40 box
with the middle at `x = 0, y = 0`, the nose pointing **up** (towards negative `y`) and `y`
growing downwards. Every shape must fit inside the box, the same size limit as the built-in
ships, and the whole thing turns to face the way you fly.

| `shape` | You give | Notes |
|---------|----------|-------|
| `circle` | `x`, `y`, `w` | `w` is the diameter |
| `ellipse` | `x`, `y`, `w`, `h` | |
| `rect` | `x`, `y`, `w`, `h` | |
| `triangle` | `x`, `y`, `w`, `h` | the point is at the top |
| `polygon` | `points`: 3-8 `[x, y]` pairs | |

`x` and `y` are the centre of the shape (default 0). Each shape also takes `fill` (a hex colour,
default white) and an optional `stroke` outline colour. For example:

```json
"design": [
  {"shape": "triangle", "x": -10, "y": 8, "w": 10, "h": 16, "fill": "#7b2cbf"},
  {"shape": "triangle", "x": 10, "y": 8, "w": 10, "h": 16, "fill": "#7b2cbf"},
  {"shape": "rect", "x": 0, "y": 2, "w": 14, "h": 26, "fill": "#9d4edd", "stroke": "#ffd166"},
  {"shape": "triangle", "x": 0, "y": -12, "w": 14, "h": 14, "fill": "#ffd166"},
  {"shape": "circle", "x": 0, "y": 0, "w": 7, "fill": "#ffffff"}
]
```

`examples/shopper` has a design of its own. If a shape sticks out of the box, `check` names it.

## Teams

A team may hand in more than one ship. Put the ships (each a zip, or a folder) together in a
folder named after your team:

```
Red Rockets/
    team.json          optional: {"colour": "#ff0000"}
    scout.zip
    blocker/           a ship folder works too
        ship.py
        ship.json
```

<img src="images/team.png" width="560" alt="The two ships of the example team Duo, Hunter and Decoy, both orange and each ringed in orange">

*`examples/Duo`'s two ships, Hunter and Decoy, share the team's orange and its ring.*

* **Colour.** Every ship in a team shares the team's primary colour. Set it with `colour` in
  `team.json`, or leave it out and the host picks one. It replaces the `colour` in each
  `ship.json`, so a default-shape ship is painted in it. A ship drawn with `design` or `svg`
  keeps its own picture, but the viewer rings every team ship in the team colour.
* **Names.** Each ship still needs its own unique `name`; the team's name is the folder's.
* **Winning.** The scoreboard ranks ships, not teams: the winning team is the one with the
  winning ship. Another ship of yours may spend the whole game getting in a rival's way.
* **Testing.** `python blaster.py check "Red Rockets"` loads every ship in the folder and plays
  them together against the examples. `serve -d "Red Rockets"` does the same in the viewer.
* **In the game.** Every ship has a `team`, so you can tell teammates from rivals. The game
  gives teammates no protection: their bombs and crashes hurt you, and a bounty is paid for
  destroying a teammate, so look before you bomb.

A ship that is not in a team folder is a team of one, named after the ship.
