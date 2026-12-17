"""A match is a series of rounds on fresh maps, played either until one team has won N of them
(`first_to`) or for exactly N rounds (`rounds`). A team wins a round when one of its ships has the
top score. The champion is the team with the most round wins, then the most points."""

import copy

from .engine import Game


class Match:
    def __init__(self, cfg, packages, make_controllers, first_to=1, rounds=None):
        self.base = cfg
        self.packages = packages
        self.make_controllers = make_controllers
        self.rounds = rounds if rounds and rounds > 1 else None      # a fixed number of rounds to play
        self.first_to = None if self.rounds else max(1, first_to)
        self.round = 0
        self.wins = {p.name: 0 for p in packages}
        self.points = {p.name: 0 for p in packages}      # points scored over all finished rounds
        self.team_of = {p.name: p.team or p.name for p in packages}      # a lone ship is a team of one
        self.team_wins = {team: 0 for team in self.team_of.values()}     # rounds won by a ship of the team
        self.team_points = dict(self.team_wins)
        self.history = []                                # one entry per finished round
        self.champion = None
        self.over = not packages                         # nothing to play for without ships
        self.memories = {}                               # each ship's saved memory, kept for the whole match
        self.game = None
        self.start_round()

    @property
    def series(self):
        """Whether this is more than a single game."""
        return bool(self.rounds) or self.first_to > 1

    @property
    def goal(self):
        """The length of the match in words."""
        return f"{self.rounds} rounds" if self.rounds else f"first to {self.first_to} round wins"

    def start_round(self):
        """Begin the next round: a new map (seed + round - 1) and freshly loaded ship code."""
        self.round += 1
        cfg = copy.deepcopy(self.base)
        cfg.seed = self.base.seed + self.round - 1
        self.game = Game(cfg, self.make_controllers(self.packages, cfg), match_info=self.info(),
                         memories=self.memories)

    def info(self):
        return {"round": self.round, "first_to": self.first_to, "rounds": self.rounds, "wins": dict(self.wins),
                "points": dict(self.points), "team_wins": dict(self.team_wins),
                "team_points": dict(self.team_points), "champion": self.champion, "over": self.over,
                "history": copy.deepcopy(self.history)}

    def finish_round(self):
        """Record the finished round. Returns True when the match is decided."""
        scores = {ship.name: ship.score for ship in self.game.ships}
        best = max(scores.values(), default=0)
        winners = sorted(name for name, score in scores.items() if score == best) if scores else []
        for name in winners:
            self.wins[name] += 1
        for team in {self.team_of[name] for name in winners}:
            self.team_wins[team] += 1
        for name, score in scores.items():
            self.points[name] += score
            self.team_points[self.team_of[name]] += score
        stats = {s.name: {"deliveries": s.deliveries, "pickups": s.pickups, "deaths": s.deaths, "kills": s.kills,
                          "victims": dict(s.victims), "self_kills": s.self_kills, "crashes": s.crashes,
                          "bombs_dropped": s.bombs_dropped, "earned": s.earned, "spent": s.spent,
                          "upgrades": dict(s.upgrades)} for s in self.game.ships}
        self.history.append({"round": self.round, "seed": self.game.cfg.seed,
                             "winners": winners, "scores": scores, "stats": stats})
        if self.rounds:
            leaders = list(self.team_wins) if self.round >= self.rounds else []
        else:
            leaders = [team for team, won in self.team_wins.items() if won >= self.first_to]
        if leaders or not scores:
            # If several teams reach the target together, most wins then most points decides.
            self.champion = max(leaders, key=lambda t: (self.team_wins[t], self.team_points[t], t)) if leaders else None
            self.over = True
        self.game.match_info = self.info()
        self.game.close()                                # the round is over: free the ship workers
        return self.over

    def close(self):
        self.game.close()
