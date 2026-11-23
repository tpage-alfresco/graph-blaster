import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from graphblaster.config import Config, UPGRADES  # noqa: E402
from graphblaster.icons import ICONS, TITLES  # noqa: E402
from graphblaster.engine import Game  # noqa: E402


def points(shape):
    kind, *a = shape
    if kind == "rect":
        return [(a[0], a[1]), (a[0] + a[2], a[1] + a[3])]
    if kind == "poly":
        return [tuple(p) for p in a[0]]
    return [(a[0] - a[2], a[1] - a[2]), (a[0] + a[2], a[1] + a[2])]


class IconTests(unittest.TestCase):
    def test_every_upgrade_has_a_title_and_an_icon_that_fits_the_grid(self):
        self.assertEqual(set(ICONS), set(UPGRADES))
        self.assertEqual(set(TITLES), set(UPGRADES))
        for name, shapes in ICONS.items():
            self.assertTrue(shapes, name)
            for shape in shapes:
                self.assertIn(shape[0], ("rect", "poly", "circle", "ring"), name)
                for x, y in points(shape):
                    self.assertTrue(0 <= x <= 16 and 0 <= y <= 16, f"{name} {shape}")

    def test_icons_and_titles_are_sent_to_the_viewer(self):
        game = Game(Config(), [])
        setup = game.setup_info()
        self.assertEqual(set(setup["icons"]), set(UPGRADES))
        self.assertEqual(setup["upgrade_titles"]["engine"], "ENGINE")


if __name__ == "__main__":
    unittest.main()
