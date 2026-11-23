# Running the event

1. Collect each team's ships into a folder of their own inside `ships/`, named after the team
   (`ships/Red Rockets/scout.zip`, `ships/Red Rockets/blocker.zip`, ...). A ship zip or folder
   directly in `ships/` is a team of one. A `team.json` in the team folder can set the team's
   `colour`, which every ship in it shares (otherwise one is picked); see
   [Teams](docs/handing-in.md#teams). Ship names must be unique across all teams.
2. Start the server on the machine driving the projector:

   ```bash
   python blaster.py serve -d ships -e -H 0.0.0.0 -p 8000
   ```

   Drop `-e` to leave out the example ships. Other useful options:
   `-s SEED` (map; random unless you give one, and the server prints it), `-n TICKS` (game length), `-t MS` (the starting playback speed, in
   milliseconds per tick: 150 is very fast, 600 is the default, 1000 is slow; the
   Speed menu in the viewer changes it during the game),
   `-c blast_range=3` (change any rule in `graphblaster/config.py`), `-a` (start
   immediately).
3. Open `http://localhost:8000/` in a browser on that machine. The **Start /
   Pause / New game / Speed** buttons only appear for a browser on the server
   machine itself; everyone else watching (`http://<server-ip>:8000/`) sees a
   read-only view.
4. **New game** reloads everything in `ships/` (so late zips can be added) and
   builds a new map (seed + 1).

Zips or folders that fail to load, or that have a duplicate ship name, are
listed on the "Ready to launch" screen and in the server console; the other
ships still play.

## Matches: first to N wins, or N rounds

A match is a series of rounds. After each round the server pauses for `-b` seconds
(default 8) and starts the next on a new map, with every ship freshly loaded and
everyone's points reset. The highest-scoring ship wins a round (a tie is a win for each
leader). The scoreboard shows wins as stars and a banner announces each round winner.
There are two ways to decide how long it lasts:

* `-w N`, **first to N wins**: the first ship to N round wins is champion. If several
  reach N together, most wins and then most total points decides. You do not know in
  advance how many rounds it takes.
* `-r N`, **play N rounds**: exactly N rounds are played, so a demo lasts a known time
  (N times the game length, plus the pauses). The champion has the most round wins, then
  the most total points. Ships see `state.match.rounds` (and `first_to` is `None`).

Use one or the other. For example:

```bash
python blaster.py serve -d ships -e -w 3 -H 0.0.0.0
python blaster.py serve -d ships -e -r 5 -H 0.0.0.0       # exactly five rounds
python blaster.py run -d ships -e -r 5        # the same match, no viewer
```

## Rules you can change

Every rule in `graphblaster/config.py` can be overridden with `-c name=value`. One is
worth explaining: `fuse_mode` decides who gets to pick a bomb's fuse.

| `fuse_mode` | Meaning |
|---|---|
| `free` (default) | every ship may choose 2-8 ticks for each bomb |
| `fixed` | everyone's fuse is `bomb_timer` (5) |
| `linked` | no choice: fuse = blast range + 3, so bigger bombs burn longer |
| `sized` | choice, but a bigger bomb has a longer minimum fuse (range + 1) |

## Opening purchases

Every round begins with an opening phase: each ship's `setup(state)` runs once, sees the
map but not the other ships, and returns the upgrades it wants to buy with its starting
points (`start_points`, 400). Turn it off with `-c opening=false`. The viewer and the
videos show everyone's purchases once the round starts.

Ships also score `survival_points` (1) for every tick they are alive. New requests never
ask for a colour already at their planet, and a parcel that appears at a planet cancels a
matching request there.

Teams debug with `-g` (see [Testing and handing in](docs/handing-in.md)): `python blaster.py serve -g` writes what every ship
prints, and the errors it causes, to `logs/<ship>.log`. Use it on the server when a team asks
why its ship stood still.

## How many ships

Aim for **6-12 ships**; **up to about 24** (for example 8 teams of up to 3) still works on the
default map. Measured on a 16-core laptop, with isolated workers and the example ships:

| Ships | Time per tick | Times each ship is destroyed per 120 ticks |
|------:|--------------:|-------------------------------------------:|
| 6 | 2 ms | 6 |
| 12 | 5 ms | 8 |
| 20 | 8 ms | 11 |
| 30 | 13 ms | 13 |
| 60 | 33 ms | 16 |

* **The engine is not the limit.** It costs well under a millisecond per ship per tick, and each
  ship's process takes about 22 MB. The cost that matters is the teams' own code: a tick
  waits for the slowest ship, and every ship may use `turn_time_ms` (200 ms) of CPU. The
  worst case is about ships x 200 ms / cores per tick, so 30 ships that all burn their whole
  limit on an 8-core machine take about 0.75 s a tick. Typical ships use a few milliseconds.
* **Space gets crowded.** The default map has 79 nodes, and a node in open space holds one
  ship, so 20 ships fill a quarter of it and crashes and bombs claim more of each ship's life.
  Delivery-only ships still manage about the same number of deliveries each at 40 ships as at
  10 (the number of open requests grows with the field), but they spend more time dead. A bigger
  map brings 30 ships back to the crowding of about 12:
  `-c cols=14 -c rows=10 -c planets=18 -c armouries=5 -c workshops=5` (173 nodes).
* **The scoreboard has to fit.** Each ship takes about 70 px in the viewer's side panel, so a
  1080p projector shows roughly 10 ships before the panel scrolls (an estimate; try it on the
  projector). Past that, the request list below the scoreboard is out of sight.
* If teams may submit many ships, cap it (3 each is plenty) and run a trial game with
  everything loaded before the event.

## Fair play: CPU time

Each ship runs in a worker process of its own (`isolate_ships`, on by default), and every
tick the ships think in parallel, so a greedy ship cannot slow the others down:

| Setting | Default | Meaning |
|---|---|---|
| `turn_time_ms` | 200 | CPU time a ship may use per turn; measured inside its process, so a busy machine is not held against anyone |
| `turn_wall_ms` | 2000 | real time after which the server gives up on a ship (stuck in a long operation), kills it and starts a fresh process, resetting its memory |
| `max_timeouts` | 3 | missed turns in a row before a ship is shut down for the round |
| `worker_memory_mb` | 1024 | memory cap per ship process |
| `turn_budget` | 150000 | interpreter steps per turn, the deterministic limit that applies in every mode |
| `memory_size` | 256 | whole numbers a ship may save between turns and rounds (`state.me.memory`); see below |

A ship's saved memory lives only in the server's RAM, a few kilobytes per ship, and never touches
the disk. The server owns it: the ship gets a copy each turn, and what comes back is saved only if
it is still a list of exactly `memory_size` ints in the 32-bit range (the worker checks it before
sending it, and the server checks it again). Anything else is dropped and shown as an error on the
ship. It lasts for a match, and a new match, or **New game**, starts it from zeros. `-c memory_size=0` turns it off.

A ship that misses its deadline does nothing that turn. Workers start when a round starts, so
a 10-ship round starts 10 processes; the machine needs a few cores for the best effect. Use
`-c isolate_ships=false` to run everything in one process when debugging a ship (the step
budget still applies; the CPU timer does not). Answers come back from workers as JSON, not
pickles.

## Safety

Ship code never runs as real Python. It is parsed, checked against an allow-list
of syntax, and executed by a small interpreter (`graphblaster/safelang/`) that
has no access to imports, files, sockets or the host's objects, and enforces a
step budget, recursion limit and size limits. Zips are size-limited and
path-checked; custom SVGs are re-serialised through an allow-list and shown as
inert images. Still, for a belt-and-braces setup run the server in a container
or as an unprivileged user.

## Making a video of a game

`tools/render_video.py` replays a game headlessly and encodes it to MP4 (Pillow plus
the ffmpeg bundled in `imageio-ffmpeg`; no browser or screen capture needed). It draws
the same board, scoreboard, requests and event log as the viewer:

```bash
pip install -r tools/requirements-video.txt
python tools/render_video.py -d ships -e -s 1 -n 250 -o demo/graph-blaster-demo.mp4
python tools/render_video.py -d ships -e -s 1 -n 200 -w 2 -t 0.3 -o demo/graph-blaster-match.mp4
python tools/render_video.py -d examples -k Postie,Boomer,Grudge -n 200 -o demo/some-ships.mp4   # -k picks which ships take part
```

The second renders a first-to-2 match, with a title card and result card for each round.
Purchases show as banners over the shop where they happen.

The pictures in the README and `docs/` come from a real game of the example ships, drawn the
same way: `python tools/readme_images.py` rewrites `docs/images/` and needs Pillow, plus
`resvg-py` to draw ships that have their own SVG picture.

## Tests

```bash
python -m unittest discover -s tests
```
