"""Make the pictures in the README and docs/ from a real game of the example ships.

    python tools/readme_images.py            # writes docs/images/*.png
    python tools/readme_images.py -s 12      # another game, if one of the moments never happens

Each picture is a moment found by searching the game: a busy stretch (an animated gif), a delivery, a bomb going off
on a ship, a purchase at a shop and a team's two ships together. Only Pillow is needed.
"""

import argparse
import math
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tools"))

from PIL import Image, ImageDraw  # noqa: E402

import render_video as rv  # noqa: E402
from graphblaster.cli import collect_packages, make_controllers  # noqa: E402
from graphblaster.config import Config  # noqa: E402
from graphblaster.engine import Game  # noqa: E402

OUT = os.path.join(ROOT, "docs", "images")
CROP = (760, 480)                       # close-ups, in the renderer's double-resolution pixels


def play(seed, ticks):
    """Play the example fleet; return the game, a snapshot per tick and the public events of each tick."""
    packages, _ = collect_packages([], include_examples=True)
    cfg = Config(seed=seed, max_ticks=ticks, isolate_ships=False)
    game = Game(cfg, make_controllers(packages, cfg))
    history, events = [game.snapshot()], [[]]
    while not game.finished:
        game.step()
        history.append(game.snapshot())
        events.append([e for e in game.history if e["tick"] == game.tick])
    return game, history, events


def face_the_way_they_flew(r, history, index):
    r.angles = {}
    for j in range(1, index + 1):
        before = {s["name"]: s for s in history[j - 1]["ships"]}
        for ship in history[j]["ships"]:
            prev = before[ship["name"]]
            if ship["alive"] and prev["alive"] and ship["node"] != prev["node"]:
                (ax, ay), (bx, by) = r.pt(ship["node"]), r.pt(prev["node"])
                r.angles[ship["name"]] = math.degrees(math.atan2(ay - by, ax - bx)) + 90


def board(r, history, index, t=1.0):
    """The board without the side panel, `t` of the way through tick `index`, at double resolution."""
    face_the_way_they_flew(r, history, index - 1 if t < 1 else index)
    cur = history[index]
    prev = history[index - 1] if t < 1 else cur
    image = Image.alpha_composite(r.static, r._tick_layer(cur))
    if cur["explosions"]:
        image = Image.alpha_composite(image, r._explosions(cur, t))
    r._ships(image, prev, cur, t)
    r._popups(image, index, t)
    return image


def crop(image, cx, cy, size=CROP):
    w, h = size
    left = min(max(0, cx - w / 2), image.width - w)
    top = min(max(0, cy - h / 2), image.height - h)
    return image.crop((int(left), int(top), int(left + w), int(top + h))).convert("RGB")


def label(image, text):
    d = ImageDraw.Draw(image)
    d.text((18, 14), text, font=rv.font(28), fill=(232, 236, 255), stroke_width=4, stroke_fill=rv.BG)
    return image


def save(image, name):
    os.makedirs(OUT, exist_ok=True)
    path = os.path.join(OUT, name)
    image.save(path, optimize=True)
    print(f"wrote {os.path.relpath(path, ROOT)} ({image.width}x{image.height})")


def busiest_stretch(events, ticks, length):
    """First tick of the `length` ticks (after the opening) with the most going on: deliveries,
    pickups, purchases and ships destroyed."""
    weight = {"delivery": 3, "destroyed": 3, "upgrade": 2, "pickup": 1}
    per_tick = [sum(weight.get(e["type"], 0) for e in tick_events) for tick_events in events]
    return max(range(30, ticks - length), key=lambda start: sum(per_tick[start:start + length]))


def save_gif(r, history, start, length, name, fps=10, width=800):
    """An animation of ticks start..start+length, three frames a tick, in one shared palette."""
    face_the_way_they_flew(r, history, start)
    frames = []
    for tick in range(start + 1, start + length + 1):
        prev, cur = history[tick - 1], history[tick]
        panel, layer = r._panel(cur), r._tick_layer(cur)
        for step in (1, 2, 3):
            frame = r._compose(prev, cur, step / 3, panel, layer, tick)
            frames.append(frame.resize((width, round(frame.height * width / frame.width)), Image.LANCZOS))
    palette = frames[len(frames) // 2].quantize(colors=128, method=Image.MEDIANCUT)
    frames = [f.quantize(palette=palette, dither=Image.Dither.NONE) for f in frames]
    os.makedirs(OUT, exist_ok=True)
    path = os.path.join(OUT, name)
    frames[0].save(path, save_all=True, append_images=frames[1:], duration=1000 // fps, loop=0, optimize=True)
    print(f"wrote {os.path.relpath(path, ROOT)} ({len(frames)} frames, {os.path.getsize(path) // 1024} KB)")


def bomb_kill(game, history, events):
    """(tick, bomb node, victims) where a bomb's fuse ran out and destroyed every ship inside its
    blast, preferring one that caught a ship carrying cargo."""
    best = None
    for i, tick_events in enumerate(events):
        if i < 2 or len(history[i]["explosions"]) != 1:
            continue
        boom = history[i]["explosions"][0]
        if not any(b["node"] == boom["node"] and b["timer"] == 1 for b in history[i - 1]["bombs"]):
            continue                                     # set off early: no "one tick to go" frame
        inside = [s for s in history[i - 1]["ships"] if s["alive"] and s["node"] in boom["nodes"]]
        killed = {e["ship"] for e in tick_events if e["type"] == "destroyed" and e["cause"] in ("bomb", "self")}
        if any(s["light"] for s in history[i - 1]["ships"] if s["alive"]):
            continue                                     # a glow would hide the bomb and its timer
        if inside and all(s["name"] in killed for s in inside):        # nobody in the zone got away
            candidate = (any(s["cargo"] for s in inside), -i, boom["node"], ", ".join(s["name"] for s in inside))
            best = max(best, candidate) if best else candidate
    return best and (-best[1], best[2], best[3])


def delivery(game, history, events):
    """(tick, planet node) of the delivery made at the busiest-looking planet."""
    best = None
    for i, tick_events in enumerate(events):
        for event in tick_events:
            if event["type"] != "delivery" or i < 2:
                continue
            snap = history[i - 1]
            planet = next(p for p in snap["planets"] if p["node"] == event["node"])
            busy = len([r for r in snap["requests"] if r["planet"] == planet["name"]]) + len(planet["parcels"])
            if best is None or busy > best[0]:
                best = (busy, i - 1, event["node"])
    return best and best[1:]


def purchase(history):
    """(tick, shop node) of the first upgrade bought at a shop during play."""
    for i, snap in enumerate(history[1:], start=1):
        if snap["purchases"]:
            return i, snap["purchases"][0]["node"]
    return None


def teammates(game, history, names):
    """Tick where the two ships of a team are alive and one to three edges apart."""
    hops = game.map.hops
    for i, snap in enumerate(history[20:], start=20):
        a, b = (next(s for s in snap["ships"] if s["name"] == n) for n in names)
        if a["alive"] and b["alive"] and 1 <= hops[a["node"]][b["node"]] <= 3:
            return i, a["node"], b["node"]
    return None


def main():
    parser = argparse.ArgumentParser(description="Make the README pictures from a real game")
    parser.add_argument("-s", "--seed", type=int, default=7, help="the game to play (default 7)")
    parser.add_argument("-n", "--ticks", type=int, default=300, help="length of the game (default 300)")
    args = parser.parse_args()
    game, history, events = play(args.seed, args.ticks)
    r = rv.Renderer(game, history, {s["name"]: s for s in game.setup_info()["ships"]}, 20, 0.4)
    found = {"bomb": bomb_kill(game, history, events), "delivery": delivery(game, history, events),
             "shop": purchase(history), "team": teammates(game, history, ("Hunter", "Decoy"))}
    missing = [name for name, moment in found.items() if moment is None]
    if missing:
        raise SystemExit(f"seed {args.seed} has no {', '.join(missing)} moment; try another -s")

    save_gif(r, history, busiest_stretch(events, args.ticks, 24), 24, "game.gif")

    i, node = found["delivery"]
    x, y = r.pt(node)
    save(crop(board(r, history, i), x, y - r.u(20)), "delivery.png")

    i, node, victim = found["bomb"]
    print(f"bomb picture: {victim} at tick {i}")
    x, y = r.pt(node)
    half = (CROP[0] * 5 // 6, CROP[1])
    before = label(crop(board(r, history, i - 1), x, y, half), "one tick to go")
    after = label(crop(board(r, history, i, 0.3), x, y, half), "boom")
    pair = Image.new("RGB", (before.width * 2 + 16, before.height), rv.BG)
    pair.paste(before, (0, 0))
    pair.paste(after, (before.width + 16, 0))
    save(pair, "bomb.png")

    i, node = found["shop"]
    x, y = r.pt(node)
    save(crop(board(r, history, i, 0.75), x, y - r.u(40) if y >= r.u(150) else y + r.u(60)), "shop.png")

    i, a, b = found["team"]
    (ax, ay), (bx, by) = r.pt(a), r.pt(b)
    save(crop(board(r, history, i), (ax + bx) / 2, (ay + by) / 2), "team.png")
    print(f"seed {args.seed}")


if __name__ == "__main__":
    main()
