# Boomer: lays a bomb when another ship is within its blast range, runs clear, and restocks.
import random


def turn(state):
    me = state.me
    graph = state.graph
    reach = me.blast_range
    limit = me.max_difficulty

    # 1. Run away from any bomb whose blast could reach me.
    danger = set()
    for laid in state.bombs:                    # not "bomb": that name is the bomb() action
        danger = danger | within(graph, laid.node, laid.range)
    if me.node in danger:
        safe = set([node.id for node in graph.nodes if node.id not in danger])
        edge = first_step(graph, me.node, safe, limit)
        if edge is not None:
            return move(edge)

    # 2. Lay a bomb if another ship is close enough to be caught in it.
    bomb_here = any([laid.node == me.node for laid in state.bombs])
    if me.bombs > 0 and not bomb_here:
        zone = within(graph, me.node, reach)
        for ship in state.ships:
            if ship.name != me.name and ship.node in zone:
                return bomb()

    # 3. Out of bombs? Go and buy some.
    armouries = set()
    for planet in state.planets:
        if planet.armoury and planet.stock > 0:
            armouries.add(planet.node)
    if me.bombs < me.max_bombs and me.node in armouries:
        return restock()
    if me.bombs == 0:
        edge = first_step(graph, me.node, armouries, limit)
        if edge is not None:
            return move(edge)

    # 4. Otherwise wander, avoiding nodes that are about to explode.
    links = [link for link in graph.adjacent[me.node] if link.difficulty <= limit]
    calm = [link for link in links if link.to not in danger]
    return move(random.choice(calm or links).edge)


def within(graph, start, reach):
    """All nodes at most `reach` edges away from start."""
    found = {start}
    frontier = [start]
    for _ in range(reach):
        next_frontier = []
        for node in frontier:
            for link in graph.adjacent[node]:
                if link.to not in found:
                    found.add(link.to)
                    next_frontier.append(link.to)
        frontier = next_frontier
    return found


def first_step(graph, start, goals, limit):
    """Breadth-first search. Returns the edge to take first to reach the nearest goal."""
    seen = {start}
    queue = [(start, None)]
    i = 0
    while i < len(queue):
        node, first = queue[i]
        i += 1
        if node in goals and first is not None:
            return first
        for link in graph.adjacent[node]:
            if link.to not in seen and link.difficulty <= limit:
                seen.add(link.to)
                queue.append((link.to, first if first is not None else link.edge))
    return None
