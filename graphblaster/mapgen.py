"""Planar map generation: a jittered grid with a few edges removed and diagonals added.

A grid with at most one diagonal per cell and straight edges is planar by
construction, so the viewer never has to draw crossing edges.

Lanes (the original grid edges) that are longer than one step are split into
several one-tick edges by stepping-stone nodes. Every lane has a difficulty from
1 (easy) to 4 (very hard). The easy lanes always connect the whole map; harder
lanes are shortcuts, and the bigger the shortcut the harder the lane.
"""

import math
from collections import deque

from .config import PLANET_NAMES

LANE_STEP = 1.3        # a lane is split so each piece is at most this long (in grid units)


class GameMap:
    def __init__(self, positions, edges, planets, difficulty):
        self.positions = positions            # node id -> (x, y)
        self.edges = edges                    # edge id -> (a, b)
        self.difficulty = difficulty          # edge id -> 1..4
        self.planets = planets                # list of dicts: name, node, armoury, workshop
        self.adjacent = {n: [] for n in range(len(positions))}   # node -> [(edge, to)]
        for edge_id, (a, b) in enumerate(edges):
            self.adjacent[a].append((edge_id, b))
            self.adjacent[b].append((edge_id, a))
        self.hops = {n: bfs({k: [t for _, t in v] for k, v in self.adjacent.items()}, n)
                     for n in self.adjacent}

    def static_view(self):
        """Plain-data description of the graph that is given to ship code."""
        return {
            "nodes": [{"id": n, "x": x, "y": y} for n, (x, y) in enumerate(self.positions)],
            "edges": [{"id": i, "a": a, "b": b, "difficulty": self.difficulty[i]}
                      for i, (a, b) in enumerate(self.edges)],
            "adjacent": {n: [{"edge": e, "to": t, "difficulty": self.difficulty[e]} for e, t in adj]
                         for n, adj in self.adjacent.items()},
        }

    def blast(self, origin, reach):
        """Nodes and edges hit by a blast that travels ``reach`` edges from ``origin``."""
        dist = {origin: 0}
        queue = deque([origin])
        while queue:
            node = queue.popleft()
            if dist[node] == reach:
                continue
            for _, to in self.adjacent[node]:
                if to not in dist:
                    dist[to] = dist[node] + 1
                    queue.append(to)
        edges = {e for e, (a, b) in enumerate(self.edges)
                 if min(dist.get(a, reach + 1), dist.get(b, reach + 1)) < reach}
        return set(dist), edges


def bfs(neighbours, source):
    dist = {source: 0}
    queue = deque([source])
    while queue:
        node = queue.popleft()
        for to in neighbours[node]:
            if to not in dist:
                dist[to] = dist[node] + 1
                queue.append(to)
    return dist


def _connected(neighbours):
    start = next(iter(neighbours))
    seen = {start}
    stack = [start]
    while stack:
        node = stack.pop()
        for to in neighbours[node]:
            if to not in seen:
                seen.add(to)
                stack.append(to)
    return len(seen) == len(neighbours)


def generate_map(cfg, rng):
    cols, rows = cfg.cols, cfg.rows
    positions = [(round(c + rng.uniform(-0.2, 0.2), 3), round(r + rng.uniform(-0.2, 0.2), 3))
                 for r in range(rows) for c in range(cols)]

    def nid(c, r):
        return r * cols + c

    candidates = set()
    for r in range(rows):
        for c in range(cols):
            if c + 1 < cols:
                candidates.add((nid(c, r), nid(c + 1, r)))
            if r + 1 < rows:
                candidates.add((nid(c, r), nid(c, r + 1)))
            if c + 1 < cols and r + 1 < rows and rng.random() < cfg.diagonal_chance:
                if rng.random() < 0.5:
                    candidates.add((nid(c, r), nid(c + 1, r + 1)))
                else:
                    candidates.add((nid(c + 1, r), nid(c, r + 1)))

    neighbours = {n: set() for n in range(len(positions))}
    for a, b in candidates:
        neighbours[a].add(b)
        neighbours[b].add(a)

    order = sorted(candidates)
    rng.shuffle(order)
    removals = int(len(order) * cfg.edge_drop)
    removed = set()
    for a, b in order:
        if len(removed) >= removals:
            break
        if len(neighbours[a]) > 2 and len(neighbours[b]) > 2:
            neighbours[a].discard(b)
            neighbours[b].discard(a)
            if _connected(neighbours):
                removed.add((a, b))
            else:
                neighbours[a].add(b)
                neighbours[b].add(a)

    lanes = sorted(candidates - removed)
    pieces = {}
    for a, b in lanes:
        (ax, ay), (bx, by) = positions[a], positions[b]
        pieces[(a, b)] = max(1, math.ceil(math.hypot(ax - bx, ay - by) / LANE_STEP))
    easy = _easy_lanes(lanes, pieces, len(positions), cfg, rng)

    edges, lane_edges = [], {}
    for a, b in lanes:
        (ax, ay), (bx, by) = positions[a], positions[b]
        chain = [a]
        for i in range(1, pieces[(a, b)]):          # long lanes get stepping-stone nodes
            chain.append(len(positions))
            positions.append((round(ax + (bx - ax) * i / pieces[(a, b)], 3),
                              round(ay + (by - ay) * i / pieces[(a, b)], 3)))
        chain.append(b)
        lane_edges[(a, b)] = list(range(len(edges), len(edges) + len(chain) - 1))
        edges.extend(zip(chain, chain[1:]))

    difficulty = _grade_lanes(lanes, easy, edges, lane_edges, len(positions), rng)
    skeleton = GameMap(positions, edges, [], difficulty)
    skeleton.planets = _place_planets(skeleton, cfg, rng)
    return skeleton


def _easy_lanes(lanes, pieces, node_count, cfg, rng):
    """Lanes every ship can use: long lanes, a spanning tree, and a few extras."""
    parent = list(range(node_count))

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    easy = set()
    for lane in lanes:
        if pieces[lane] > 1:      # stepping-stone nodes must stay reachable on easy lanes
            easy.add(lane)
            parent[find(lane[0])] = find(lane[1])
    rest = [lane for lane in lanes if lane not in easy]
    rng.shuffle(rest)
    leftovers = []
    for lane in rest:
        ra, rb = find(lane[0]), find(lane[1])
        if ra != rb:
            parent[ra] = rb
            easy.add(lane)
        else:
            leftovers.append(lane)
    easy.update(lane for lane in leftovers if rng.random() < cfg.easy_extra)
    return easy


def _grade_lanes(lanes, easy, edges, lane_edges, node_count, rng):
    """Difficulty per edge: easy lanes are 1; the others 2-4 by how much they shortcut the easy network."""
    difficulty = [1] * len(edges)
    easy_neighbours = {n: [] for n in range(node_count)}
    for lane in easy:
        for e in lane_edges[lane]:
            a, b = edges[e]
            easy_neighbours[a].append(b)
            easy_neighbours[b].append(a)
    gains = {}
    for lane in lanes:
        if lane not in easy:
            around = bfs(easy_neighbours, lane[0])
            gains[lane] = around[lane[1]] - len(lane_edges[lane])
    shortcuts = list(gains)
    rng.shuffle(shortcuts)
    shortcuts.sort(key=lambda lane: gains[lane])
    for rank, lane in enumerate(shortcuts):
        level = 2 + min(2, rank * 3 // len(shortcuts))
        for e in lane_edges[lane]:
            difficulty[e] = level
    return difficulty


def _spread(game_map, pool, count, already):
    """Pick ``count`` nodes from ``pool`` that are as far as possible from each other and ``already``."""
    chosen = list(already)
    picked = []
    while len(picked) < count and len(picked) < len(pool):
        options = [n for n in pool if n not in chosen]
        if not chosen:
            node = options[0]
        else:
            node = max(options, key=lambda n: min(game_map.hops[n][c] for c in chosen))
        chosen.append(node)
        picked.append(node)
    return picked


def _place_planets(game_map, cfg, rng):
    nodes = list(game_map.adjacent)
    rng.shuffle(nodes)
    chosen = []
    spacing = 3
    while len(chosen) < cfg.planets and spacing >= 0:
        for node in nodes:
            if node not in chosen and all(game_map.hops[node][p] >= spacing for p in chosen):
                chosen.append(node)
                if len(chosen) == cfg.planets:
                    break
        spacing -= 1

    armouries = _spread(game_map, chosen, min(cfg.armouries, len(chosen)), [])
    rest = [n for n in chosen if n not in armouries]
    workshops = _spread(game_map, rest, min(cfg.workshops, len(rest)), armouries)

    names = rng.sample(PLANET_NAMES, len(chosen))
    return [{"name": names[i], "node": node, "armoury": node in armouries, "workshop": node in workshops}
            for i, node in enumerate(chosen)]
