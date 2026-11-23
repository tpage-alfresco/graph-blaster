"""Small vector icons for the upgrades, drawn on a 16x16 grid.

One source for both renderers: the web viewer draws them as SVG and the video renderer with Pillow.
A shape is ["rect", x, y, w, h, fill], ["poly", [[x, y], ...], fill], ["circle", cx, cy, r, fill]
or ["ring", cx, cy, r, line_width, stroke].
"""

TITLES = {
    "engine": "ENGINE", "hold": "HOLD", "arsenal": "ARSENAL", "hull": "HULL", "warhead": "WARHEAD",
    "crane": "CRANE", "targeting": "TARGETING",
}

ICONS = {
    "engine": [["rect", 4, 1, 8, 6, "#94a3b8"], ["poly", [[3, 7], [13, 7], [8, 15]], "#fb923c"],
               ["poly", [[6, 7], [10, 7], [8, 12]], "#fde047"]],
    "hold": [["rect", 2, 3, 12, 11, "#b4813e"], ["rect", 2, 7, 12, 2, "#7c5a2a"], ["rect", 7, 3, 2, 11, "#7c5a2a"]],
    "arsenal": [["circle", 7, 10, 5.5, "#475569"], ["circle", 5.5, 8.5, 1.5, "#94a3b8"],
                ["poly", [[8, 4], [9, 1], [12, 0], [11, 2], [10, 4]], "#fbbf24"]],
    "hull": [["poly", [[8, 1], [14, 3], [13, 10], [8, 15], [3, 10], [2, 3]], "#38bdf8"],
             ["poly", [[8, 3], [12, 4], [11, 9], [8, 12], [5, 9], [4, 4]], "#0c4a6e"]],
    "warhead": [["poly", [[8, 0], [10, 5], [15, 3], [12, 8], [15, 13], [10, 11], [8, 16], [6, 11],
                          [1, 13], [4, 8], [1, 3], [6, 5]], "#f43f5e"], ["circle", 8, 8, 3, "#fde047"]],
    "crane": [["rect", 2, 12, 6, 3, "#a3a3a3"], ["rect", 4, 2, 2, 10, "#fbbf24"], ["rect", 4, 2, 10, 2, "#fbbf24"],
              ["rect", 12, 4, 1, 5, "#e5e7eb"], ["poly", [[10, 9], [14, 9], [14, 12], [12, 14], [10, 12]], "#a3a3a3"]],
    "targeting": [["ring", 8, 8, 5.5, 1.6, "#a3e635"], ["rect", 7.2, 1, 1.6, 14, "#a3e635"],
                  ["rect", 1, 7.2, 14, 1.6, "#a3e635"]],
}
