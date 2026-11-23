#!/usr/bin/env python3
"""Render a headless game to an MP4 (no browser needed).

Plays a real game with the ships found in the given directories, then draws every
tick with Pillow in the same style as the web viewer and encodes it with the ffmpeg
that ships inside the ``imageio-ffmpeg`` package.

    pip install -r tools/requirements-video.txt
    python tools/render_video.py -d examples -n 200 -o demo/graph-blaster-demo.mp4
"""

import argparse
import base64
import colorsys
import io
import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import numpy as np  # noqa: E402
from PIL import Image, ImageDraw, ImageFont  # noqa: E402

from graphblaster.cli import collect_packages, make_controllers  # noqa: E402
from graphblaster.config import Config  # noqa: E402
from graphblaster.icons import ICONS, TITLES  # noqa: E402
from graphblaster.match import Match  # noqa: E402

W, H = 1280, 720
SS = 2                                   # supersampling for the board
BOARD = (20, 70, 900, 705)               # x0, y0, x1, y1
PANEL_X = 920
BG = (8, 11, 23)
MUTED = (141, 151, 196)
TEAL = (94, 234, 212)
DIFFICULTY_NAMES = ("easy", "medium", "hard", "very hard")
DIFFICULTY_COLOURS = [(74, 222, 128), (250, 204, 21), (251, 146, 60), (244, 63, 94)]
PARCEL_SIZE = (0, 13, 17, 21, 25)           # by weight: light, medium, heavy, huge
UPGRADE_NAMES = TITLES
GOLD = (250, 204, 21)


def draw_icon(d, name, x, y, size):
    """Draw an upgrade's icon from the shared 16x16 shape lists, top-left at (x, y)."""
    k = size / 16
    for kind, *a in ICONS[name]:
        if kind == "rect":
            d.rectangle([x + a[0] * k, y + a[1] * k, x + (a[0] + a[2]) * k, y + (a[1] + a[3]) * k], fill=a[4])
        elif kind == "poly":
            d.polygon([(x + px * k, y + py * k) for px, py in a[0]], fill=a[1])
        elif kind == "circle":
            d.ellipse([x + (a[0] - a[2]) * k, y + (a[1] - a[2]) * k, x + (a[0] + a[2]) * k, y + (a[1] + a[2]) * k],
                      fill=a[3])
        else:
            d.ellipse([x + (a[0] - a[2]) * k, y + (a[1] - a[2]) * k, x + (a[0] + a[2]) * k, y + (a[1] + a[2]) * k],
                      outline=a[4], width=max(1, round(a[3] * k)))

_fonts = {}


def font(size):
    size = max(6, int(size))
    if size not in _fonts:
        _fonts[size] = ImageFont.load_default(size=size)
    return _fonts[size]


def rgb(hex_colour, alpha=255):
    h = hex_colour.lstrip("#")
    return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16), alpha)


def planet_colour(name):
    h = 0
    for c in name:
        h = (h * 31 + ord(c)) % 360
    r, g, b = colorsys.hls_to_rgb(h / 360, 0.6, 0.6)
    return (int(r * 255), int(g * 255), int(b * 255), 255)


def ease(t):
    return t * t * (3 - 2 * t)


SHAPES = {
    "dart": [([(0, -20), (13, 15), (0, 8), (-13, 15)], "body")],
    "wing": [([(0, -16), (20, 14), (0, 6), (-20, 14)], "body")],
    "rocket": [([(-8, 6), (-17, 18), (-8, 14)], "accent"), ([(8, 6), (17, 18), (8, 14)], "accent"),
               ([(0, -22), (9, -6), (9, 14), (-9, 14), (-9, -6)], "body")],
}


class Renderer:
    def __init__(self, game, history, ship_styles, fps, tick_secs):
        self.game, self.history, self.styles = game, history, ship_styles
        self.fps, self.frames_per_tick, self.tick_secs = fps, max(1, round(fps * tick_secs)), tick_secs
        self.setup = game.setup_info()
        self.colours = self.setup["colours"]
        positions = game.map.positions
        xs, ys = [p[0] for p in positions], [p[1] for p in positions]
        bw, bh = BOARD[2] - BOARD[0], BOARD[3] - BOARD[1]
        pad_x, pad_top, pad_bottom = 0.6, 1.25, 1.2        # demand squares above, labels and shop badges below
        span_y = max(ys) - min(ys) + pad_top + pad_bottom
        self.scale = min(bw / (max(xs) - min(xs) + 2 * pad_x), bh / span_y)
        self.ox = (bw - (max(xs) - min(xs)) * self.scale) / 2 - min(xs) * self.scale
        self.oy = (bh - span_y * self.scale) / 2 + (pad_top - min(ys)) * self.scale
        self.k = self.scale / 100
        self.size = (bw * SS, bh * SS)
        self.angles = {}
        self._pictures = {}
        self.static = self._static_board()

    # ------------------------------------------------------------- geometry
    def pt(self, node):
        x, y = self.game.map.positions[node]
        return ((self.ox + x * self.scale) * SS, (self.oy + y * self.scale) * SS)

    def u(self, n):
        return n * self.k * SS

    # ---------------------------------------------------------------- board
    def _static_board(self):
        img = Image.new("RGBA", self.size, BG + (255,))
        d = ImageDraw.Draw(img)
        for i, (a, b) in enumerate(self.game.map.edges):
            level = self.game.map.difficulty[i]
            d.line([self.pt(a), self.pt(b)], fill=DIFFICULTY_COLOURS[level - 1] + (180 if level == 1 else 240,),
                   width=int(self.u(4)))
        planet_nodes = {p["node"] for p in self.game.map.planets}
        for n in self.game.map.adjacent:
            if n not in planet_nodes:
                x, y = self.pt(n)
                r = self.u(7)
                d.ellipse([x - r, y - r, x + r, y + r], fill=(52, 65, 122, 255))
        for p in self.game.map.planets:
            x, y = self.pt(p["node"])
            colour = planet_colour(p["name"])
            if p["armoury"]:
                r = self.u(37)
                for i in range(0, 360, 20):
                    d.arc([x - r, y - r, x + r, y + r], i, i + 10, fill=(251, 146, 60, 255), width=int(self.u(3)))
            if p["workshop"]:
                r = self.u(40)
                glow = Image.new("RGBA", img.size, (0, 0, 0, 0))
                ImageDraw.Draw(glow).ellipse([x - r, y - r, x + r, y + r], fill=(56, 189, 248, 45),
                                             outline=(56, 189, 248, 90), width=int(self.u(14)))
                img.alpha_composite(glow)
                d.ellipse([x - r, y - r, x + r, y + r], outline=(56, 189, 248, 255), width=int(self.u(6)))
                bx, by, bw, bh = x, y + self.u(76), self.u(56), self.u(12)
                d.rounded_rectangle([bx - bw, by - bh, bx + bw, by + bh], radius=bh, fill=(12, 74, 110, 255),
                                    outline=(56, 189, 248, 255), width=int(self.u(2)))
                d.text((bx, by), "UPGRADE SHOP", font=font(self.u(13)), fill=(224, 242, 254, 255), anchor="mm")
            r = self.u(27)
            d.ellipse([x - r, y - r, x + r, y + r], fill=(16, 22, 46, 255), outline=colour, width=int(self.u(3)))
            r = self.u(13)
            d.ellipse([x - r, y - r, x + r, y + r], fill=colour[:3] + (90,))
            d.text((x, y + self.u(52)), p["name"], font=font(self.u(17)), fill=(232, 236, 255, 255),
                   anchor="mm", stroke_width=int(self.u(4)), stroke_fill=BG + (255,))
        return img

    def _tick_layer(self, snap):
        """Danger zones, bombs, parcels and armoury stock for one tick."""
        layer = Image.new("RGBA", self.size, (0, 0, 0, 0))
        d = ImageDraw.Draw(layer)
        timer = self.game.cfg.bomb_timer
        for bomb in snap["bombs"]:
            nodes, edges = self.game.map.blast(bomb["node"], bomb["range"])
            alpha = int(255 * min(0.5, 0.12 + 0.38 * (timer - bomb["timer"]) / timer))
            for e in edges:
                a, b = self.game.map.edges[e]
                d.line([self.pt(a), self.pt(b)], fill=(255, 59, 48, alpha), width=int(self.u(12)))
            for n in nodes:
                x, y = self.pt(n)
                r = self.u(14)
                d.ellipse([x - r, y - r, x + r, y + r], fill=(255, 59, 48, alpha))
        for planet in snap["planets"]:
            x, y = self.pt(planet["node"])
            wanted = [r for r in snap["requests"] if r["planet"] == planet["name"]]
            left = x - self.u(len(wanted) * 20 / 2) + self.u(3)
            for request in wanted:                       # demand: an empty square in the wanted colour
                d.rounded_rectangle([left, y - self.u(96), left + self.u(14), y - self.u(82)], radius=self.u(3),
                                    outline=rgb(self.colours[request["colour"]]), width=int(self.u(3)))
                left += self.u(20)
            left = x - self.u(sum(PARCEL_SIZE[p["weight"]] + 3 for p in planet["parcels"]) / 2)
            for parcel in planet["parcels"]:
                size = PARCEL_SIZE[parcel["weight"]]
                top = y - self.u(44 + size)
                d.rounded_rectangle([left, top, left + self.u(size), top + self.u(size)], radius=self.u(3),
                                    fill=rgb(self.colours[parcel["colour"]]), outline=(255, 255, 255, 200),
                                    width=int(self.u(parcel["weight"])))
                left += self.u(size + 3)
            if planet["armoury"]:
                label = f"ARMOURY · {planet['stock']} bomb{'s' if planet['stock'] != 1 else ''}"
                d.text((x, y + self.u(68)), label, font=font(self.u(13)), fill=(251, 146, 60, 255), anchor="mm",
                       stroke_width=int(self.u(3)), stroke_fill=BG + (255,))
        for bomb in snap["bombs"]:
            x, y = self.pt(bomb["node"])
            r = self.u(15)
            d.ellipse([x - r, y - r, x + r, y + r], fill=(27, 27, 34, 255), outline=(255, 90, 77, 255),
                      width=int(self.u(3)))
            d.text((x, y), str(bomb["timer"]), font=font(self.u(17)), fill=(255, 255, 255, 255), anchor="mm")
        return layer

    def _explosions(self, snap, t):
        layer = Image.new("RGBA", self.size, (0, 0, 0, 0))
        if not snap["explosions"]:
            return layer
        d = ImageDraw.Draw(layer)
        alpha = int(240 * (1 - t))
        for boom in snap["explosions"]:
            for e in boom["edges"]:
                a, b = self.game.map.edges[e]
                d.line([self.pt(a), self.pt(b)], fill=(255, 183, 3, alpha), width=int(self.u(16)))
            for n in boom["nodes"]:
                x, y = self.pt(n)
                r = self.u(18)
                d.ellipse([x - r, y - r, x + r, y + r], fill=(255, 183, 3, alpha))
            x, y = self.pt(boom["node"])
            r = self.u(30 * (0.4 + 2.2 * t))
            d.ellipse([x - r, y - r, x + r, y + r], fill=(255, 243, 176, int(255 * (1 - t))))
        return layer

    # ---------------------------------------------------------------- ships
    def _draw_ship(self, d, name, x, y, angle):
        style = self.styles[name]
        s = self.u(0.9)
        body, accent = rgb(style["colour"]), rgb(style["accent"])
        c, sn = math.cos(math.radians(angle)), math.sin(math.radians(angle))

        def tr(points):
            return [(x + (px * c - py * sn) * s, y + (px * sn + py * c) * s) for px, py in points]

        if style.get("design"):
            for part in style["design"]:
                fill = rgb(part["fill"])
                outline = rgb(part["stroke"]) if part["stroke"] else None
                if part["shape"] == "polygon":
                    points = [tuple(pt) for pt in part["points"]]
                elif part["shape"] == "rect":
                    hw, hh = part["w"] / 2, part["h"] / 2
                    points = [(part["x"] - hw, part["y"] - hh), (part["x"] + hw, part["y"] - hh),
                              (part["x"] + hw, part["y"] + hh), (part["x"] - hw, part["y"] + hh)]
                elif part["shape"] == "triangle":
                    hw, hh = part["w"] / 2, part["h"] / 2
                    points = [(part["x"], part["y"] - hh), (part["x"] + hw, part["y"] + hh),
                              (part["x"] - hw, part["y"] + hh)]
                else:
                    points = [(part["x"] + part["w"] / 2 * math.cos(a * math.pi / 12),
                               part["y"] + part["h"] / 2 * math.sin(a * math.pi / 12)) for a in range(24)]
                d.polygon(tr(points), fill=fill, outline=outline)
        elif style["shape"] == "saucer":
            d.ellipse([x - 20 * s, y - 5 * s, x + 20 * s, y + 11 * s], fill=body, outline=accent, width=int(s * 2))
            d.pieslice([x - 9 * s, y - 10 * s, x + 9 * s, y + 8 * s], 180, 360, fill=accent)
        elif style["shape"] == "rocket":
            for pts, which in SHAPES["rocket"]:
                d.polygon(tr(pts), fill=accent if which == "accent" else body,
                          outline=accent if which == "body" else None)
            cx, cy = tr([(0, -4)])[0]
            d.ellipse([cx - 3.5 * s, cy - 3.5 * s, cx + 3.5 * s, cy + 3.5 * s], fill=accent)
        else:
            pts = SHAPES[style["shape"]][0][0]
            d.polygon(tr(pts), fill=body, outline=accent)
            d.line(tr(pts) + [tr(pts)[0]], fill=accent, width=int(s * 2))

    def _picture(self, name, angle):
        """A ship's own SVG picture turned to face `angle`, or None if it has none (or resvg-py is missing)."""
        if name not in self._pictures:
            self._pictures[name] = None
            uri = self.styles[name].get("image")
            if uri:
                try:
                    import resvg_py
                    svg = base64.b64decode(uri.split(",", 1)[1]).decode("utf-8")
                    png = resvg_py.svg_to_bytes(svg_string=svg, width=int(self.u(44)), height=int(self.u(44)))
                    self._pictures[name] = Image.open(io.BytesIO(bytes(png))).convert("RGBA")
                except ImportError:
                    print(f"{name} has an SVG picture; pip install resvg-py to draw it", file=sys.stderr)
        picture = self._pictures[name]
        return picture and picture.rotate(-angle, resample=Image.BICUBIC, expand=True)

    def _glow(self, radius):
        """A soft disc of warm light, brightest in the middle and fading to nothing at the edge."""
        size = int(radius) * 2 + 1
        coords = np.arange(size) - size // 2
        dist = np.hypot(coords[None, :], coords[:, None]) / radius
        alpha = np.clip(1 - dist, 0, 1) ** 1.6 * 0.9
        sprite = np.zeros((size, size, 4), dtype=np.uint8)
        sprite[..., :3] = (255, 243, 160)
        sprite[..., 3] = (alpha * 255).astype(np.uint8)
        return Image.fromarray(sprite, "RGBA")

    def _lights(self, board, prev, cur, t):
        """The glow of every ship whose light is on, spreading out from it under the ships."""
        prev_by = {s["name"]: s for s in prev["ships"]}
        for index, ship in enumerate(cur["ships"]):
            if ship["alive"] and ship.get("light"):
                x, y = self._place(index, ship, prev_by[ship["name"]], t)[:2]
                pulse = 0.95 + 0.1 * math.sin((cur["tick"] + t) * 2.2)
                sprite = self._glow(self.u(80) * pulse)
                board.alpha_composite(sprite, (int(x) - sprite.width // 2, int(y) - sprite.height // 2))

    def _place(self, index, ship, before, t):
        """Where a ship is drawn, partway along its move: x, y, then the node it reached and left."""
        a = self.pt(ship["node"])
        b = self.pt(before["node"]) if before["alive"] and before["node"] is not None else a
        f = ease(t)
        off = 12 * self.u(1)
        return (b[0] + (a[0] - b[0]) * f + math.cos(index * 2.4) * off,
                b[1] + (a[1] - b[1]) * f + math.sin(index * 2.4) * off, a, b)

    def _ships(self, board, prev, cur, t):
        self._lights(board, prev, cur, t)
        d = ImageDraw.Draw(board)
        prev_by = {s["name"]: s for s in prev["ships"]}
        for index, ship in enumerate(cur["ships"]):
            if not ship["alive"]:
                continue
            name = ship["name"]
            x, y, a, b = self._place(index, ship, prev_by[name], t)
            if math.hypot(a[0] - b[0], a[1] - b[1]) > self.u(6):
                self.angles[name] = math.degrees(math.atan2(a[1] - b[1], a[0] - b[0])) + 90
            if self.styles[name].get("team_colour"):            # the viewer's ring round every team ship
                r = self.u(25)
                d.ellipse([x - r, y - r, x + r, y + r], outline=rgb(self.styles[name]["team_colour"]),
                          width=int(self.u(3)))
            sprite = self._picture(name, self.angles.get(name, 0))
            if sprite is not None:
                board.alpha_composite(sprite, (int(x) - sprite.width // 2, int(y) - sprite.height // 2))
            else:
                self._draw_ship(d, name, x, y, self.angles.get(name, 0))
            d.text((x, y - self.u(30)), name, font=font(self.u(17)), fill=(255, 255, 255, 255), anchor="mm",
                   stroke_width=int(self.u(4)), stroke_fill=BG + (255,))
            left = x - self.u(sum(PARCEL_SIZE[p["weight"]] * 0.8 + 2 for p in ship["cargo"]) / 2)
            for parcel in ship["cargo"]:
                size = PARCEL_SIZE[parcel["weight"]] * 0.8
                d.rounded_rectangle([left, y + self.u(26), left + self.u(size), y + self.u(26 + size)],
                                    radius=self.u(2), fill=rgb(self.colours[parcel["colour"]]),
                                    outline=(255, 255, 255, 255), width=int(self.u(1.5)))
                left += self.u(size + 2)

    # ---------------------------------------------------------------- panel
    def _panel(self, snap):
        img = Image.new("RGB", (W, H), BG)
        d = ImageDraw.Draw(img)
        d.text((20, 14), "GRAPH ", font=font(34), fill=(232, 236, 255))
        d.text((20 + font(34).getlength("GRAPH "), 14), "BLASTER", font=font(34), fill=TEAL)
        d.text((W - 20, 34), f"Tick {snap['tick']} / {snap['max_ticks']}", font=font(24), fill=MUTED, anchor="rm")
        match = snap["match"]
        series = bool(match.get("rounds")) or match["first_to"] > 1
        if series:
            goal = f"OF {match['rounds']}" if match.get("rounds") else f"· FIRST TO {match['first_to']} WINS"
            d.text((770, 36), f"ROUND {match['round']} {goal}", font=font(16), fill=TEAL, anchor="lm")
        x = 340
        d.text((x, 36), "EDGES", font=font(12), fill=MUTED, anchor="lm")
        x += 52
        for name, colour in zip(DIFFICULTY_NAMES, DIFFICULTY_COLOURS):
            d.line([(x, 36), (x + 22, 36)], fill=colour, width=4)
            d.text((x + 28, 36), name, font=font(14), fill=(200, 206, 235), anchor="lm")
            x += 28 + font(14).getlength(name) + 18
        d.rectangle([PANEL_X - 12, 60, W, H], fill=(17, 23, 49))
        y = 74
        d.text((PANEL_X, y), "SCOREBOARD", font=font(13), fill=MUTED)
        y += 24
        for ship in sorted(snap["ships"], key=lambda s: (-s["score"], s["name"])):
            dim = 1.0 if ship["alive"] else 0.45
            style = self.styles[ship["name"]]
            col = tuple(int(c * dim) for c in rgb(style["colour"])[:3])
            d.rounded_rectangle([PANEL_X, y + 5, PANEL_X + 14, y + 19], radius=3, fill=col)
            txt = tuple(int(c * dim) for c in (232, 236, 255))
            d.text((PANEL_X + 24, y), ship["name"], font=font(19), fill=txt)
            won = match["wins"].get(ship["name"], 0) if series else 0
            if won:
                d.text((PANEL_X + 32 + font(19).getlength(ship["name"]), y + 4),
                       f"{won} WIN{'S' if won != 1 else ''}", font=font(12), fill=GOLD)
            sub =(f"{ship['deliveries']} delivered · {ship['deaths']} lost" if ship["alive"]
                   else f"destroyed - back in {ship['respawn_in']}")
            d.text((PANEL_X + 24, y + 22), sub, font=font(12), fill=MUTED)
            owned = [(k, v) for k, v in ship["upgrades"].items() if v]
            if not owned:
                d.text((PANEL_X + 24, y + 36), "no upgrades", font=font(12), fill=MUTED)
            cursor = PANEL_X + 24
            for name, level in owned:
                draw_icon(d, name, cursor, y + 35, 15)
                d.text((cursor + 17, y + 36), str(level), font=font(12), fill=(232, 236, 255))
                cursor += 32
            d.text((PANEL_X + 232, y), str(ship["score"]), font=font(22), fill=txt, anchor="ra")
            d.text((PANEL_X + 246, y + 4), f"bombs {ship['bombs']}", font=font(12), fill=MUTED)
            for i in range(ship["capacity"]):
                box = [PANEL_X + 246 + i * 15, y + 24, PANEL_X + 257 + i * 15, y + 35]
                if i < len(ship["cargo"]):
                    d.rounded_rectangle(box, radius=2, fill=rgb(self.colours[ship["cargo"][i]["colour"]])[:3],
                                        outline=(255, 255, 255))
                else:
                    d.rounded_rectangle(box, radius=2, outline=(90, 100, 150))
            y += 54
        y += 4
        d.text((PANEL_X, y), "SHIPMENT REQUESTS", font=font(13), fill=MUTED)
        y += 22
        for r in sorted(snap["requests"], key=lambda r: r["expires_in"]):
            d.rounded_rectangle([PANEL_X - 4, y, W - 14, y + 25], radius=6, fill=(26, 33, 66))
            colour = rgb(self.colours[r["colour"]])[:3]
            d.rounded_rectangle([PANEL_X + 4, y + 4, PANEL_X + 21, y + 21], radius=4, fill=colour, outline=(255, 255, 255))
            x = PANEL_X + 30
            for text, fill in (("Deliver ", (232, 236, 255)), (r["colour"].upper(), colour),
                               (" parcel to ", (232, 236, 255)), (r["planet"], (232, 236, 255))):
                d.text((x, y + 5), text, font=font(14), fill=fill)
                x += font(14).getlength(text + "|") - font(14).getlength("|")
            urgent = r["expires_in"] <= 15
            d.text((W - 62, y + 5), f"+{r['reward']}", font=font(14), fill=TEAL, anchor="ra")
            d.text((W - 22, y + 7), f"{r['expires_in']}t", font=font(12), fill=(252, 165, 165) if urgent else MUTED,
                   anchor="ra")
            y += 29
        y += 6
        d.text((PANEL_X, y), "EVENTS", font=font(13), fill=MUTED)
        y += 20
        for entry in list(reversed(snap["log"]))[: max(1, (H - y - 8) // 16)]:
            fill = {"deliver": (134, 239, 172), "death": (252, 165, 165),
                    "buy": (125, 211, 252)}.get(entry["kind"], MUTED)
            text = f"{entry['tick']:>3}  {entry['text']}"
            while font(12).getlength(text) > W - PANEL_X - 12 and len(text) > 10:
                text = text[:-2]
            d.text((PANEL_X, y), text, font=font(12), fill=fill)
            y += 16
        return img

    # ---------------------------------------------------------------- cards
    def _card(self, frame, lines, fade=1.0):
        veil = Image.new("RGBA", (W, H), (8, 11, 23, int(215 * fade)))
        out = Image.alpha_composite(frame.convert("RGBA"), veil)
        d = ImageDraw.Draw(out)
        y = H // 2 - 40 * len(lines) // 2 - 30
        for text, size, fill in lines:
            d.text((W // 2, y), text, font=font(size), fill=fill + (int(255 * fade),), anchor="mm")
            y += size + 18
        return out.convert("RGB")

    # --------------------------------------------------------------- frames
    def still(self, index):
        """One frame of the board as it stood after tick ``index`` (negative counts from the end)."""
        index %= len(self.history)
        snap = self.history[index]
        return self._compose(snap, snap, 1.0, self._panel(snap), self._tick_layer(snap), index)

    def play_frames(self):
        for tick in range(1, len(self.history)):
            prev, cur = self.history[tick - 1], self.history[tick]
            panel, layer = self._panel(cur), self._tick_layer(cur)
            for f in range(self.frames_per_tick):
                t = (f + 1) / self.frames_per_tick
                yield self._compose(prev, cur, t, panel, layer, tick)

    def card_frames(self, base, lines, seconds, fade_out=False):
        total = round(self.fps * seconds)
        for i in range(total):
            fade = min(1.0, i / (self.fps * 0.4))
            if fade_out:
                fade = min(fade, (total - i) / (self.fps * 0.4))
            yield self._card(base, lines, max(0.0, fade))

    def opening_frames(self, seconds):
        """A card listing what every ship bought in secret before the round, as icons and levels."""
        snap = self.history[0]
        base = self.still(0).convert("RGBA")
        total = round(self.fps * seconds)
        for i in range(total):
            fade = max(0.0, min(1.0, i / (self.fps * 0.4), (total - i) / (self.fps * 0.4)))
            out = Image.alpha_composite(base, Image.new("RGBA", (W, H), (8, 11, 23, int(235 * fade))))
            d = ImageDraw.Draw(out)
            a = int(255 * fade)
            d.text((W // 2, 70), "OPENING PURCHASES", font=font(54), fill=WHITE + (a,), anchor="mm")
            d.text((W // 2, 118), "chosen in secret before the start", font=font(22), fill=TEAL + (a,), anchor="mm")
            y = 165
            for ship in snap["ships"]:
                look = self.styles[ship["name"]]
                d.rounded_rectangle([300, y + 8, 322, y + 30], radius=5, fill=rgb(look["colour"])[:3] + (a,))
                d.text((338, y + 19), ship["name"], font=font(26), fill=WHITE + (a,), anchor="lm")
                x = 560
                owned = [(k, v) for k, v in ship["upgrades"].items() if v]
                if not owned:
                    d.text((x, y + 19), "nothing", font=font(20), fill=MUTED + (a,), anchor="lm")
                for name, level in owned:
                    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
                    draw_icon(ImageDraw.Draw(layer), name, x, y + 3, 32)
                    layer.putalpha(layer.getchannel("A").point(lambda v: v * fade))
                    out.alpha_composite(layer)
                    d.text((x + 36, y + 19), str(level), font=font(22), fill=WHITE + (a,), anchor="lm")
                    x += 78
                d.text((1000, y + 19), f"{ship['score']} pts left", font=font(20), fill=MUTED + (a,), anchor="rm")
                y += 50
            yield out.convert("RGB")

    def _popups(self, board, index, t):
        """Purchase banners above the shop: who bought what, fading as they rise."""
        life = max(3, round(2.4 / self.tick_secs))
        layer, d = None, None
        for j in range(max(1, index - life + 1), index + 1):
            for buy in self.history[j]["purchases"]:
                age = (index - j) + t
                frac = age / life
                if layer is None:
                    layer = Image.new("RGBA", self.size, (0, 0, 0, 0))
                    d = ImageDraw.Draw(layer)
                alpha = int(255 * min(1.0, age / 0.4, (1 - frac) / 0.3))
                x, y = self.pt(buy["node"])
                if age < 2:
                    r = self.u(40 + 45 * age / 2)
                    d.ellipse([x - r, y - r, x + r, y + r], outline=(56, 189, 248, int(alpha * (1 - age / 2))),
                              width=int(self.u(6)))
                text = f"{buy['ship']} bought {UPGRADE_NAMES.get(buy['upgrade'], buy['upgrade'])} {buy['level']}"
                f = font(self.u(17))
                half = f.getlength(text) / 2 + self.u(14)
                if y < self.u(150):                          # no room above a planet on the top row
                    cy = y + self.u(112 + 30 * frac)
                else:
                    cy = y - self.u(84 + 30 * frac)
                colour = rgb(self.styles[buy["ship"]]["colour"])[:3]
                d.rounded_rectangle([x - half, cy - self.u(17), x + half, cy + self.u(17)], radius=self.u(17),
                                    fill=colour + (alpha,), outline=(255, 255, 255, alpha), width=int(self.u(3)))
                d.text((x, cy), text, font=f, fill=(255, 255, 255, alpha), anchor="mm",
                       stroke_width=int(self.u(3)), stroke_fill=BG + (alpha,))
        if layer is not None:
            board.alpha_composite(layer)

    def _compose(self, prev, cur, t, panel, layer, index):
        board = Image.alpha_composite(self.static, layer)
        if cur["explosions"]:
            board = Image.alpha_composite(board, self._explosions(cur, t))
        self._ships(board, prev, cur, t)
        self._popups(board, index, t)
        small = board.resize((BOARD[2] - BOARD[0], BOARD[3] - BOARD[1]), Image.LANCZOS).convert("RGB")
        frame = panel.copy()
        frame.paste(small, (BOARD[0], BOARD[1]))
        return frame


def play(cfg, dirs, include_examples):
    """Play one game and return (game, per-tick snapshots, ship looks)."""
    match, rounds = play_match(cfg, dirs, include_examples, 1)
    first = rounds[0]
    return first["game"], first["history"], first["styles"]


def play_match(cfg, dirs, include_examples, wins, only=None, rounds=None):
    """Play a whole match (first to ``wins``, or exactly ``rounds`` rounds), keeping every round's snapshots."""
    packages, problems = collect_packages(dirs, include_examples=include_examples)
    for problem in problems:
        print("PROBLEM:", problem, file=sys.stderr)
    if only:
        packages = [p for p in packages if p.name in only]
    match = Match(cfg, packages, make_controllers, wins, rounds)
    played = []
    while True:
        game = match.game
        history = [game.snapshot()]
        while not game.finished:
            game.step()
            history.append(game.snapshot())
        over = match.finish_round()
        played.append({"game": game, "history": history, "after": match.info(),
                       "styles": {s["name"]: s for s in game.setup_info()["ships"]}})
        print(f"round {match.round}: {', '.join(match.history[-1]['winners'])} won", file=sys.stderr, flush=True)
        if over:
            return match, played
        match.start_round()


WHITE = (232, 236, 255)


def standings_lines(info):
    order = sorted(info["wins"], key=lambda n: (-info["wins"][n], -info["points"][n]))
    return [(f"{i + 1}.  {n}   {info['wins'][n]} win{'s' if info['wins'][n] != 1 else ''}   "
             f"({info['points'][n]} pts)", 24, WHITE) for i, n in enumerate(order)]


def all_frames(match, rounds, fps, tick_secs):
    """Intro, every round with its title and result cards, and the closing card."""
    series = match.series
    names = [s["name"] for s in rounds[0]["history"][0]["ships"]]
    for n, rnd in enumerate(rounds):
        renderer = Renderer(rnd["game"], rnd["history"], rnd["styles"], fps, tick_secs)
        if n == 0:
            intro = [("GRAPH BLASTER", 72, WHITE), ("Deliver parcels. Buy upgrades. Dodge bombs.", 28, TEAL),
                     ("  ·  ".join(names), 26, MUTED)]
            if series:
                rule = "the most round wins takes the match" if match.rounds else "takes the match"
                intro.append((f"{match.goal.capitalize()} {'then ' if match.rounds else ''}{rule}", 26, GOLD))
            yield from map(np.asarray, renderer.card_frames(renderer.still(0), intro, 3, fade_out=True))
        elif series:
            lines = [(f"ROUND {n + 1}", 72, WHITE), (match.goal.capitalize(), 28, TEAL)]
            lines += standings_lines(rounds[n - 1]["after"])
            yield from map(np.asarray, renderer.card_frames(renderer.still(0), lines, 3, fade_out=True))
        if rnd["history"][0]["opening"] or any(s["upgrades"] and any(s["upgrades"].values())
                                               for s in rnd["history"][0]["ships"]):
            yield from map(np.asarray, renderer.opening_frames(4))
        yield from map(np.asarray, renderer.play_frames())

        after, last = rnd["after"], rnd["history"][-1]
        if rnd is rounds[-1] and series:
            lines = [("MATCH OVER", 72, WHITE), (f"{after['champion']} wins the match", 34, TEAL)]
            lines += standings_lines(after)
            seconds = 7
        elif rnd is rounds[-1]:
            ranked = sorted(last["ships"], key=lambda s: -s["score"])
            lines = [("GAME OVER", 72, WHITE), (f"{ranked[0]['name']} wins with {ranked[0]['score']} points", 34, TEAL)]
            lines += [(f"{i + 1}.  {s['name']}   {s['score']}", 26, WHITE) for i, s in enumerate(ranked)]
            seconds = 5
        else:
            winners = after["history"][-1]["winners"]
            verb = "wins" if len(winners) == 1 else "win"
            lines = [(f"ROUND {n + 1} COMPLETE", 64, WHITE), (f"{' & '.join(winners)} {verb} the round", 32, TEAL)]
            lines += standings_lines(after)
            seconds = 4
        yield from map(np.asarray, renderer.card_frames(renderer.still(-1), lines, seconds))


def main():
    parser = argparse.ArgumentParser(description="Render a Graph Blaster game to an MP4 video")
    parser.add_argument("-d", "--dir", action="append", default=[], help="directory of ships (repeatable)")
    parser.add_argument("-e", "--examples", action="store_true", help="include the example ships")
    parser.add_argument("-s", "--seed", type=int, default=1)
    parser.add_argument("-n", "--ticks", type=int, default=200)
    parser.add_argument("-w", "--wins", type=int, default=1, help="rounds a ship must win to take the match")
    parser.add_argument("-r", "--rounds", type=int, help="play exactly this many rounds instead")
    parser.add_argument("-k", "--only", help="comma-separated ship names to include (default: all found)")
    parser.add_argument("-f", "--fps", type=int, default=20)
    parser.add_argument("-t", "--tick-secs", type=float, default=0.4, help="seconds of video per game tick")
    parser.add_argument("-o", "--output", default="demo/graph-blaster-demo.mp4")
    args = parser.parse_args()
    import imageio                       # only needed to encode, so stills work without it

    sys.setrecursionlimit(5000)
    cfg = Config(seed=args.seed, max_ticks=args.ticks, isolate_ships=False)
    only = set(args.only.split(",")) if args.only else None
    match, rounds = play_match(cfg, args.dir, args.examples or not args.dir, args.wins, only, args.rounds)
    os.makedirs(os.path.dirname(os.path.abspath(args.output)), exist_ok=True)
    count = 0
    with imageio.get_writer(args.output, fps=args.fps, codec="libx264", quality=8,
                            macro_block_size=16, ffmpeg_params=["-pix_fmt", "yuv420p"]) as writer:
        for frame in all_frames(match, rounds, args.fps, args.tick_secs):
            writer.append_data(frame)
            count += 1
            if count % 100 == 0:
                print(f"{count} frames", flush=True)
    print(f"wrote {args.output}: {count} frames, {count / args.fps:.0f}s")


if __name__ == "__main__":
    main()
