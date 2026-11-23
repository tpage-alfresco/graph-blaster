"""Debug mode: everything a ship prints, and every error it causes, goes to a log file of its own."""

import os
import re


class ShipLogs:
    def __init__(self, directory, names, fresh):
        """One file per ship in `directory`. `fresh` starts the files empty, otherwise lines are added."""
        os.makedirs(directory, exist_ok=True)
        self.paths = {name: os.path.join(directory, re.sub(r"[^A-Za-z0-9_-]", "_", name) + ".log")
                      for name in names}
        if fresh:
            for path in self.paths.values():
                open(path, "w").close()

    def write(self, name, when, output, error):
        lines = [f"[{when}] {line}" for line in (output or "").rstrip().splitlines()]
        if error:
            lines.append(f"[{when}] ERROR {error}")
        if lines:
            with open(self.paths[name], "a", encoding="utf-8") as handle:
                handle.write("\n".join(lines) + "\n")
