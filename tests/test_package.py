import io
import json
import os
import sys
import tempfile
import unittest
import zipfile

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from graphblaster.cli import EXAMPLES, collect_packages, main, make_controllers  # noqa: E402
from graphblaster.config import Config  # noqa: E402
from graphblaster.engine import Game  # noqa: E402
from graphblaster.package import PackageError, build_package, load_directory, read_zip, sanitize_svg  # noqa: E402
from graphblaster.players import SandboxController  # noqa: E402

EXAMPLE_NAMES = {"Drifter", "Postie", "Boomer", "Shopper", "Grudge", "Gambler", "Hunter", "Decoy"}
SHIP_PY = b"def turn(state):\n    return None\n"
SHIP_JSON = b'{"name": "Zippy", "colour": "#112233"}'
GOOD_SVG = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100">'
            '<defs><linearGradient id="g"><stop offset="0" stop-color="#fff"/></linearGradient></defs>'
            '<path d="M50 5 L90 95 L50 75 L10 95 Z" fill="url(#g)"/></svg>')


def make_zip(path, files):
    with zipfile.ZipFile(path, "w") as archive:
        for name, data in files.items():
            archive.writestr(name, data)


class PackageTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = self.tmp.name

    def zip(self, name, files):
        path = os.path.join(self.dir, name)
        make_zip(path, files)
        return path

    def test_zip_at_top_level_and_inside_one_folder(self):
        for prefix in ("", "myship/"):
            path = self.zip("a.zip", {prefix + "ship.py": SHIP_PY, prefix + "ship.json": SHIP_JSON})
            package = build_package(read_zip(path), path)
            self.assertEqual(package.name, "Zippy")
            self.assertEqual(package.appearance["colour"], "#112233")
            self.assertIn("ship", package.sources)

    def test_extra_modules_and_junk_files(self):
        path = self.zip("a.zip", {"ship.py": SHIP_PY, "ship.json": SHIP_JSON, "helpers.py": b"X = 1\n",
                                  "notes.txt": b"hi", "__MACOSX/._ship.py": b"junk"})
        package = build_package(read_zip(path), path)
        self.assertEqual(set(package.sources), {"ship", "helpers"})

    def test_rejections(self):
        cases = {
            "no ship.py": {"ship.json": SHIP_JSON},
            "missing ship.json": {"ship.py": SHIP_PY},
            "bad name": {"ship.py": SHIP_PY, "ship.json": b'{"name": "<script>"}'},
            "bad colour": {"ship.py": SHIP_PY, "ship.json": b'{"name": "X", "colour": "red"}'},
            "bad json": {"ship.py": SHIP_PY, "ship.json": b"{nope"},
            "missing svg": {"ship.py": SHIP_PY, "ship.json": b'{"name": "X", "svg": "a.svg"}'},
        }
        for label, files in cases.items():
            with self.subTest(label):
                path = self.zip("c.zip", files)
                with self.assertRaises(PackageError):
                    build_package(read_zip(path), path)

    def test_unsafe_zip_paths_and_sizes(self):
        for name in ("../evil.py", "/abs/ship.py", "a/../../b.py"):
            path = self.zip("u.zip", {name: b"x"})
            with self.assertRaises(PackageError):
                read_zip(path)
        path = self.zip("big.zip", {"ship.py": b"#" * 300_000})
        with self.assertRaises(PackageError):
            read_zip(path)
        bad = os.path.join(self.dir, "notzip.zip")
        with open(bad, "wb") as handle:
            handle.write(b"hello")
        with self.assertRaises(PackageError):
            read_zip(bad)

    def test_svg_sanitiser(self):
        clean = sanitize_svg(GOOD_SVG)
        self.assertIn("path", clean)
        for bad in (
            '<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>',
            '<svg xmlns="http://www.w3.org/2000/svg"><image href="http://x/y.png"/></svg>',
            '<svg xmlns="http://www.w3.org/2000/svg" onload="alert(1)"></svg>',
            '<svg xmlns="http://www.w3.org/2000/svg"><path d="M0 0" fill="url(http://evil)"/></svg>',
            '<svg xmlns="http://www.w3.org/2000/svg"><path style="fill:red" d="M0 0"/></svg>',
            '<!DOCTYPE svg [<!ENTITY a "b">]><svg xmlns="http://www.w3.org/2000/svg"/>',
            '<html/>',
            '<svg xmlns="http://www.w3.org/2000/svg"><foreignObject/></svg>',
        ):
            with self.subTest(bad=bad[:60]):
                with self.assertRaises(ValueError):
                    sanitize_svg(bad)

    def test_custom_svg_becomes_data_uri(self):
        path = self.zip("s.zip", {"ship.py": SHIP_PY, "ship.json": b'{"name": "Art", "svg": "art.svg"}',
                                  "art.svg": GOOD_SVG.encode()})
        package = build_package(read_zip(path), path)
        self.assertTrue(package.appearance["image"].startswith("data:image/svg+xml;base64,"))

    def test_directory_loading_reports_problems_and_duplicate_names(self):
        self.zip("one.zip", {"ship.py": SHIP_PY, "ship.json": SHIP_JSON})
        self.zip("two.zip", {"ship.py": SHIP_PY, "ship.json": SHIP_JSON})
        self.zip("broken.zip", {"ship.py": SHIP_PY})
        packages, problems = collect_packages([self.dir])
        self.assertEqual(len(packages), 1)
        self.assertEqual(len(problems), 2)
        self.assertTrue(any("already taken" in p for p in problems))

    def test_examples_load_and_have_distinct_looks(self):
        packages, problems = load_directory(EXAMPLES)
        self.assertEqual(problems, [])
        self.assertEqual({p.name for p in packages}, EXAMPLE_NAMES)
        for package in packages:
            self.assertIsNone(SandboxController(package, Config()).load_error)

    def test_bad_ship_code_is_reported_not_fatal(self):
        cases = {
            "import os\ndef turn(state):\n    return None\n": "no module named 'os'",
            "def turn(state):\n    return state['nope']\n": "KeyError",
            "def turn(state):\n    while True:\n        pass\n": "steps",
            "def nothing():\n    pass\n": "turn",
            "def turn(state):\n    return 5\n": None,
        }
        for source, expected in cases.items():
            with self.subTest(source=source):
                package = build_package({"ship.py": source.encode(), "ship.json": SHIP_JSON}, "x")
                controller = SandboxController(package, Config(turn_budget=5000))
                action, _, error = controller.decide({"tick": 1}) if not controller.load_error else (None, "", controller.load_error)
                if expected:
                    self.assertIn(expected, error)

    def manifest_with(self, design, **extra):
        manifest = {"name": "Designer", "design": design, **extra}
        return build_package({"ship.py": SHIP_PY, "ship.json": json.dumps(manifest).encode()}, "x")

    def test_design_is_validated_and_normalised(self):
        package = self.manifest_with([
            {"shape": "triangle", "x": 0, "y": -4, "w": 14, "h": 24, "fill": "#ff8800"},
            {"shape": "circle", "y": -6, "w": 6, "fill": "#ffffff", "stroke": "#000000"},
            {"shape": "polygon", "points": [[0, -20], [10, 10], [-10, 10]], "fill": "#00ff00"},
            {"shape": "rect", "x": -9, "y": 10, "w": 6, "h": 10},
        ])
        design = package.appearance["design"]
        self.assertEqual([p["shape"] for p in design], ["triangle", "circle", "polygon", "rect"])
        self.assertEqual((design[1]["w"], design[1]["h"]), (6.0, 6.0))      # a circle needs only w
        self.assertEqual(design[3]["fill"], "#ffffff")                       # fill has a default
        self.assertEqual(package.appearance["colour"], "#ff8800")           # swatch follows the design
        self.assertNotIn("colour", package.appearance["auto"])

    def test_design_must_fit_the_ship_box(self):
        bad = {
            "not a list": "triangle",
            "empty": [],
            "too many parts": [{"shape": "circle", "w": 4}] * 9,
            "unknown shape": [{"shape": "star", "w": 4}],
            "too wide": [{"shape": "rect", "x": 15, "w": 14, "h": 4}],
            "too tall": [{"shape": "rect", "y": -18, "w": 4, "h": 8}],
            "bad colour": [{"shape": "circle", "w": 4, "fill": "red"}],
            "missing size": [{"shape": "rect", "w": 4}],
            "point out of range": [{"shape": "polygon", "points": [[0, 0], [30, 0], [0, 5]]}],
            "too few points": [{"shape": "polygon", "points": [[0, 0], [5, 5]]}],
            "text size": [{"shape": "circle", "w": "big"}],
        }
        for label, design in bad.items():
            with self.subTest(label):
                with self.assertRaises(PackageError):
                    self.manifest_with(design)
        self.manifest_with([{"shape": "rect", "x": 12, "y": -17, "w": 16, "h": 6}])   # exactly touching: fine

    def test_example_fleet_shows_every_kind_of_appearance(self):
        packages, _ = load_directory(EXAMPLES)
        by_name = {p.name: p for p in packages}
        self.assertGreaterEqual(len(by_name["Shopper"].appearance["design"]), 4)
        self.assertTrue(by_name["Gambler"].appearance["image"].startswith("data:image/svg+xml;base64,"))
        self.assertEqual(by_name["Drifter"].appearance["shape"], "saucer")

    def test_cli_pack_roundtrip(self):
        output = os.path.join(self.dir, "boomer.zip")
        self.assertEqual(main(["pack", os.path.join(EXAMPLES, "boomer"), "-o", output]), 0)
        package = build_package(read_zip(output), output)
        self.assertEqual(package.name, "Boomer")


class TeamTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = self.tmp.name

    def write(self, relative, data):
        path = os.path.join(self.dir, relative)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as handle:
            handle.write(data)

    def ship_folder(self, relative, name, **manifest):
        self.write(relative + "/ship.py", SHIP_PY)
        self.write(relative + "/ship.json", json.dumps({"name": name, **manifest}).encode())

    def fleet(self):
        self.ship_folder("Red Rockets/one", "Red One", colour="#00ff00", shape="wing")
        make_zip(os.path.join(self.dir, "Red Rockets", "two.zip"), {"ship.py": SHIP_PY, "ship.json": b'{"name": "Red Two"}'})
        self.write("Red Rockets/team.json", b'{"colour": "#ff0000"}')
        self.ship_folder("Blue/a", "Blue One")
        self.ship_folder("loner", "Loner")
        self.write("notes/readme.txt", b"not a ship")

    def test_a_folder_of_ships_is_a_team_and_a_lone_ship_is_a_team_of_one(self):
        self.fleet()
        packages, problems = collect_packages([self.dir])
        self.assertEqual(problems, [])
        teams = {p.name: p.team for p in packages}
        self.assertEqual(teams, {"Red One": "Red Rockets", "Red Two": "Red Rockets", "Blue One": "Blue", "Loner": "Loner"})

    def test_every_ship_in_a_team_gets_the_team_colour(self):
        self.fleet()
        packages, _ = collect_packages([self.dir])
        by_name = {p.name: p.appearance for p in packages}
        self.assertEqual(by_name["Red One"]["colour"], "#ff0000")       # replaces the colour in its own ship.json
        self.assertEqual(by_name["Red Two"]["colour"], "#ff0000")
        self.assertEqual(by_name["Red One"]["team_colour"], "#ff0000")
        self.assertEqual(by_name["Red One"]["shape"], "wing")
        self.assertTrue(by_name["Blue One"]["team_colour"])             # no team.json: the host picks one
        self.assertNotEqual(by_name["Blue One"]["team_colour"], "#ff0000")
        self.assertNotIn("team_colour", by_name["Loner"])               # no ring for a ship on its own

    def test_a_team_directory_can_be_loaded_directly(self):
        self.fleet()
        packages, problems = collect_packages([os.path.join(self.dir, "Red Rockets")])
        self.assertEqual((sorted(p.name for p in packages), problems), (["Red One", "Red Two"], []))
        packages, problems = collect_packages([], [os.path.join(self.dir, "Red Rockets")])
        self.assertEqual((sorted(p.team for p in packages), problems), (["Red Rockets"] * 2, []))

    def test_bad_teams_are_reported(self):
        self.ship_folder("Blue/a", "Blue One")
        self.ship_folder("lone", "Blue")                                  # a lone ship named like a team
        self.ship_folder("Green/g", "Green One")
        self.write("Green/team.json", b'{"colour": "green"}')
        self.ship_folder("bad_name!?/x", "Odd One")
        packages, problems = collect_packages([self.dir])
        self.assertEqual([p.name for p in packages], ["Blue One"])
        text = "\n".join(problems)
        self.assertIn("already taken by a team", text)
        self.assertIn("Green/team.json", text)
        self.assertIn("a team folder's name", text)

    def test_ships_can_see_their_team_and_who_else_is_on_it(self):
        self.fleet()
        packages, _ = collect_packages([self.dir])
        cfg = Config(isolate_ships=False, max_ticks=2, seed=1)
        game = Game(cfg, make_controllers(packages, cfg))
        teams = {s["name"]: s["team"] for s in game._base_state()["ships"]}
        self.assertEqual(teams["Red One"], teams["Red Two"])
        self.assertNotEqual(teams["Red One"], teams["Blue One"])
        self.assertEqual({s["name"]: s["team"] for s in game.setup_info()["ships"]}, teams)
        self.assertEqual({e["name"]: e["team"] for e in game._base_state()["scoreboard"]}, teams)


if __name__ == "__main__":
    unittest.main()
