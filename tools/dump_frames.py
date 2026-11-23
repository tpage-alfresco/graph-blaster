"""Save a few frames of a game or match as PNG files, for checking the renderer by eye."""

import argparse
import itertools
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from PIL import Image  # noqa: E402

import render_video as rv  # noqa: E402
from graphblaster.config import Config  # noqa: E402


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("-s", "--seed", type=int, default=1)
    parser.add_argument("-n", "--ticks", type=int, default=60)
    parser.add_argument("-w", "--wins", type=int, default=1)
    parser.add_argument("-d", "--dir", action="append", default=[])
    parser.add_argument("-f", "--frame", type=int, action="append", required=True)
    parser.add_argument("-o", "--outdir", default="demo/frames")
    args = parser.parse_args()
    sys.setrecursionlimit(5000)
    match, rounds = rv.play_match(Config(seed=args.seed, max_ticks=args.ticks, isolate_ships=False), args.dir, True, args.wins)
    os.makedirs(args.outdir, exist_ok=True)
    wanted = set(args.frame)
    for index, frame in enumerate(itertools.islice(rv.all_frames(match, rounds, 20, 0.4), max(wanted) + 1)):
        if index in wanted:
            Image.fromarray(frame).save(f"{args.outdir}/frame{index:04d}.png")


if __name__ == "__main__":
    main()
