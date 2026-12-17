"""Command line interface: check, run, pack and serve."""

import argparse
import os
import random
import sys
import zipfile

from .config import Config
from .engine import Game
from .match import Match
from .package import (DEFAULT_COLOURS, SHAPES, PackageError, build_package, load_directory,
                      load_team, read_directory, read_zip)
from .players import SandboxController
from .worker import IsolatedController

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EXAMPLES = os.path.join(ROOT, "examples")


def make_config(args):
    seed = args.seed if args.seed is not None else random.SystemRandom().randrange(1, 1_000_000)
    cfg = Config(seed=seed)
    if getattr(args, "ticks", None):
        cfg.max_ticks = args.ticks
    cfg.log_dir = getattr(args, "debug", None) or ""
    for item in getattr(args, "set", None) or []:
        key, _, value = item.partition("=")
        table, _, entry = key.partition(".")
        if entry:                                    # e.g. upgrade_price.engine=120
            current = getattr(cfg, table, None)
            if not isinstance(current, dict) or entry not in current:
                raise SystemExit(f"unknown setting: {key}")
            current[entry] = type(current[entry])(value)
            continue
        current = getattr(cfg, key, None)
        if current is None or isinstance(current, (list, dict)):
            raise SystemExit(f"unknown or unsupported setting: {key}")
        if isinstance(current, bool):
            parsed = value.lower() in ("1", "true", "yes", "on")
        else:
            parsed = type(current)(value)
        cfg.override(**{key: parsed})
    return cfg


def load_one(path, index=0):
    if os.path.isdir(path):
        return build_package(read_directory(path), path, index)
    return build_package(read_zip(path), path, index)


def collect_packages(dirs, paths=(), include_examples=False):
    packages, problems = [], []
    for path in paths:
        if os.path.isdir(path) and not os.path.isfile(os.path.join(path, "ship.py")):
            found, bad = load_team(path)                 # a team folder: all its ships
            packages.extend(found)
            problems.extend(bad)
            if found or bad:
                continue
        try:
            packages.append(load_one(path, len(packages)))
        except (PackageError, OSError) as exc:
            problems.append(f"{path}: {exc}")
    for directory in list(dirs) + ([EXAMPLES] if include_examples else []):
        found, bad = load_directory(directory)
        problems.extend(bad)
        packages.extend(found)
    unique, names = [], set()
    team_names = {p.team.lower() for p in packages if p.team}
    for package in packages:
        if package.name.lower() in names:
            problems.append(f"{package.origin}: ship name '{package.name}' is already taken")
            continue
        if not package.team and package.name.lower() in team_names:
            problems.append(f"{package.origin}: ship name '{package.name}' is already taken by a team")
            continue
        names.add(package.name.lower())
        unique.append(package)
    team_colours = {}
    for index, package in enumerate(unique):     # distinct default colour/shape across directories
        if package.team:                         # every ship in a team shares the team's colour
            key = package.team.lower()
            team_colours.setdefault(key, package.team_colour or DEFAULT_COLOURS[index % len(DEFAULT_COLOURS)])
            package.appearance["colour"] = package.appearance["team_colour"] = team_colours[key]
            package.appearance["auto"] = [k for k in package.appearance["auto"] if k != "colour"]
        elif "colour" in package.appearance["auto"]:
            package.appearance["colour"] = DEFAULT_COLOURS[index % len(DEFAULT_COLOURS)]
        if "shape" in package.appearance["auto"]:
            package.appearance["shape"] = SHAPES[index % len(SHAPES)]
    for package in unique:
        package.team = package.team or package.name          # a ship on its own is a team of one
        package.appearance["team"] = package.team
    return unique, problems


def make_controllers(packages, cfg):
    """One controller per ship: a separate worker process each (the default) or in-process."""
    kind = IsolatedController if cfg.isolate_ships else SandboxController
    return [kind(p, cfg, i) for i, p in enumerate(packages)]


def close_all(controllers):
    for controller in controllers:
        if hasattr(controller, "close"):
            controller.close()


def print_scoreboard(game, title=None):
    print(f"\n{title or 'Final scores'} (seed {game.cfg.seed}) after {game.tick} ticks")
    width = max([len(s.name) for s in game.ships] + [4])
    teams = any(s.team != s.name for s in game.ships)
    print(f"  {'Ship':<{width}}  Score  Deliveries  Deaths" + ("  Team" if teams else ""))
    for ship in game.scoreboard():
        print(f"  {ship.name:<{width}}  {ship.score:>5}  {ship.deliveries:>10}  {ship.deaths:>6}"
              + (f"  {ship.team}" if teams else ""))


def play(game, verbose=False, show_logs=False):
    errors = {s.name: [0, None] for s in game.ships}
    while not game.finished:
        game.step()
        for event in game.events:
            if verbose:
                print(f"[{event['tick']:>4}] {event['text']}")
        for ship in game.ships:
            if ship.error:
                errors[ship.name][0] += 1
                errors[ship.name][1] = errors[ship.name][1] or (game.tick, ship.error)
            if show_logs and ship.log:
                print(f"[{game.tick:>4}] {ship.name} says: {ship.log.rstrip()}")
    return errors


def new_match(cfg, packages, args):
    """A match of `-r` rounds, or one that ends when a ship has won `-w` of them."""
    rounds, wins = getattr(args, "rounds", None), getattr(args, "wins", 1)
    if rounds and wins > 1:
        raise SystemExit("use either -w (first to N round wins) or -r (play N rounds), not both")
    return Match(cfg, packages, make_controllers, first_to=wins, rounds=rounds)


def cmd_run(args):
    cfg = make_config(args)
    packages, problems = collect_packages(args.dir, include_examples=args.examples)
    for problem in problems:
        print("PROBLEM:", problem)
    if not packages:
        raise SystemExit("no ships found")
    match = new_match(cfg, packages, args)
    while True:
        errors = play(match.game, args.verbose, args.logs)
        title = f"Round {match.round}" if match.series else None
        print_scoreboard(match.game, title)
        for name, (count, first) in errors.items():
            if count:
                print(f"  {name}: {count} turns with errors; first at tick {first[0]}: {first[1]}")
        if match.finish_round():
            break
        match.start_round()
    if match.series:
        print(f"\nMatch ({match.goal}): {match.champion} wins the match after {match.round} rounds")
        width = max(len(n) for n in match.team_wins)
        print(f"  {'Team':<{width}}  Wins  Total points")
        for name in sorted(match.team_wins, key=lambda n: (-match.team_wins[n], -match.team_points[n])):
            print(f"  {name:<{width}}  {match.team_wins[name]:>4}  {match.team_points[name]:>12}")
    if cfg.log_dir:
        print(f"\nShip logs are in {cfg.log_dir}/")


def cmd_check(args):
    cfg = make_config(args)
    mine, problems = collect_packages([], args.ships)
    for problem in problems:
        print("FAIL:", problem)
    failed = bool(problems)
    packages = list(mine)
    rivals, _ = collect_packages([], include_examples=not args.alone, paths=())
    packages += [p for p in rivals if p.name.lower() not in {m.name.lower() for m in mine}]
    controllers = make_controllers(packages, cfg)       # loaded in their own processes, under the limits
    for package, controller in zip(mine, controllers):
        for warning in package.warnings:
            print(f"note: {package.name}: {warning}")
        if controller.load_error:
            print(f"FAIL: {package.name}: {controller.load_error}")
            failed = True
        else:
            print(f"ok:   {package.name}: ship.py loads, turn() found")
    if failed:
        close_all(controllers)
        return 1
    game = Game(cfg, controllers)
    errors = play(game, args.verbose, args.logs)
    game.close()
    print_scoreboard(game)
    status = 0
    for package, controller in zip(mine, controllers):
        count, first = errors[package.name]
        print(f"\n{package.name}: busiest turn used {controller.peak_steps} of the {cfg.turn_budget} steps "
              f"allowed (and {cfg.turn_time_ms} ms of CPU time per turn)")
        if count:
            status = 1
            print(f"  {count} turns went wrong (the ship did nothing instead). First, at tick {first[0]}:")
            print(f"  {first[1]}")
        else:
            print("  no errors in", game.tick, "ticks")
    if cfg.log_dir:
        print(f"\nShip logs are in {cfg.log_dir}/")
    return status


def cmd_pack(args):
    package = load_one(args.directory)
    controllers = make_controllers([package], Config())
    load_error = controllers[0].load_error
    close_all(controllers)
    if load_error:
        raise SystemExit(f"FAIL: {load_error}")
    files = read_directory(args.directory)
    keep = {n for n in files if n.endswith(".py") or n == "ship.json"}
    keep |= {n for n in files if n.lower().endswith(".svg")}
    output = args.output or os.path.basename(os.path.abspath(args.directory)) + ".zip"
    with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as archive:
        for name in sorted(keep):
            archive.writestr(name, files[name])
    print(f"wrote {output} ({len(keep)} files) for ship '{package.name}'")


def cmd_serve(args):
    from .server import serve
    cfg = make_config(args)
    serve(cfg, args)


def build_parser():
    parser = argparse.ArgumentParser(prog="blaster.py", description="Graph Blaster")
    sub = parser.add_subparsers(dest="command", required=True)

    def common(p, ships_dir=True):
        p.add_argument("-s", "--seed", type=int, default=None,
                       help="map and game seed (default: a random one, which is printed so you can repeat it)")
        p.add_argument("-n", "--ticks", type=int, help="game length in ticks")
        p.add_argument("-c", "--set", action="append", metavar="NAME=VALUE",
                       help="override a rule from graphblaster/config.py, e.g. -c blast_range=3")
        p.add_argument("-v", "--verbose", action="store_true", help="print events as they happen")
        p.add_argument("-l", "--logs", action="store_true", help="show print() output from ships")
        p.add_argument("-g", "--debug", nargs="?", const="logs", metavar="DIR",
                       help="debug mode: write everything each ship prints, and its errors, to DIR/<ship>.log "
                            "(default DIR: logs)")
        if ships_dir:
            p.add_argument("-d", "--dir", action="append", default=None,
                           help="directory of ship zips/folders (repeatable, default: ships)")
            p.add_argument("-e", "--examples", action="store_true", help="also load the example ships")
            p.add_argument("-w", "--wins", type=int, default=1, metavar="N",
                           help="play rounds until one ship has won N of them (default 1: a single game)")
            p.add_argument("-r", "--rounds", type=int, default=None, metavar="N",
                           help="play exactly N rounds, then the most wins (and then points) takes the match")

    check = sub.add_parser("check", help="validate your ship and play a test game against the examples")
    check.add_argument("ships", nargs="+", help="your ship: a .zip file or a folder")
    check.add_argument("-a", "--alone", action="store_true", help="do not add the example ships")
    common(check, ships_dir=False)
    check.set_defaults(func=cmd_check)

    run = sub.add_parser("run", help="play a game without the viewer and print the scores")
    common(run)
    run.set_defaults(func=cmd_run)

    pack = sub.add_parser("pack", help="check a ship folder and zip it for submission")
    pack.add_argument("directory")
    pack.add_argument("-o", "--output", help="zip file to write (default: <folder>.zip)")
    pack.set_defaults(func=cmd_pack)

    serve = sub.add_parser("serve", help="start the web viewer and the game server")
    common(serve)
    serve.add_argument("-p", "--port", type=int, default=8000)
    serve.add_argument("-H", "--host", default="127.0.0.1",
                       help="address to listen on (use 0.0.0.0 to let a projector/other PCs connect)")
    serve.add_argument("-t", "--tick-ms", type=int, default=600, metavar="MS",
                       help="playback speed: milliseconds per game tick, from 50 to 5000 (default 600; "
                            "the Speed menu in the viewer changes it)")
    serve.add_argument("-a", "--autostart", action="store_true", help="start playing immediately")
    serve.add_argument("-b", "--break-secs", type=float, default=8,
                       help="pause between rounds of a match, in seconds (default 8)")
    serve.set_defaults(func=cmd_serve)
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    if hasattr(args, "dir") and args.dir is None:
        args.dir = [os.path.join(os.getcwd(), "ships")]
    sys.setrecursionlimit(5000)
    return args.func(args) or 0
