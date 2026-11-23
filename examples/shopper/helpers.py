# Helper functions for Shopper. Any .py file in your zip can be imported like this.
import random


def planet_at(state, node):
    for planet in state.planets:
        if planet.node == node:
            return planet
    return None


def next_upgrade(me, plan):
    """The first upgrade in `plan` that I have not bought yet, or None."""
    owned = dict(me.upgrades)                    # levels already bought
    for name in plan:
        if owned[name] > 0:
            owned[name] -= 1                     # this entry is already done
        elif me.prices[name] is not None:        # None means the upgrade is maxed out
            return name
    return None


def distances_from(graph, start, limit):
    """Breadth-first search: {node: edges from `start`}, using edges up to difficulty `limit`."""
    dist = {start: 0}
    queue = [start]
    i = 0
    while i < len(queue):
        node = queue[i]
        i += 1
        for link in graph.adjacent[node]:
            if link.difficulty <= limit and link.to not in dist:
                dist[link.to] = dist[node] + 1
                queue.append(link.to)
    return dist


def step_towards(state, target):
    """Fly along a random edge that gets closer to `target` (any edge if it cannot be reached)."""
    me = state.me
    links = [link for link in state.graph.adjacent[me.node] if link.difficulty <= me.max_difficulty]
    dist = distances_from(state.graph, target, me.max_difficulty)
    if me.node in dist:
        closer = [link for link in links if link.to in dist and dist[link.to] < dist[me.node]]
        links = closer or links
    return move(random.choice(links).edge)
