# Postie: collects parcels that somebody has asked for and delivers them.


def turn(state):
    me = state.me
    here = planet_at(state, me.node)
    requests = state.requests

    for parcel in me.cargo:
        if not wanted(parcel, requests):
            return drop(parcel)              # nobody wants this any more: let go of it

    if here:
        # Deliver: hand over a parcel if this planet has a request for it.
        for parcel in me.cargo:
            for request in requests:
                if request.planet == here.name and request.colour == parcel.colour:
                    return drop(parcel)
        # Collect: take a parcel somebody wants if there is room and I can lift it.
        if len(me.cargo) < me.capacity:
            for parcel in here.parcels:
                if wanted(parcel, requests) and parcel.weight <= me.max_weight:
                    return pickup(parcel)

    # Work out where to go next: where my cargo is wanted, or where wanted parcels wait.
    goals = set()
    for request in requests:
        if any([p.colour == request.colour for p in me.cargo]):
            goals.add(planet_named(state, request.planet).node)
    if len(me.cargo) < me.capacity:
        for planet in state.planets:
            for parcel in planet.parcels:
                if wanted(parcel, requests) and parcel.weight <= me.max_weight:
                    goals.add(planet.node)

    edge = first_step(state.graph, me.node, goals, me.max_difficulty)
    if edge is not None:
        return move(edge)


def wanted(parcel, requests):
    """Does some request ask for this parcel's colour?"""
    return any([r.colour == parcel.colour for r in requests])


def planet_at(state, node):
    for planet in state.planets:
        if planet.node == node:
            return planet
    return None


def planet_named(state, name):
    for planet in state.planets:
        if planet.name == name:
            return planet


def first_step(graph, start, goals, limit):
    """Breadth-first search using only edges up to difficulty `limit`.
    Returns the edge to take first to reach the nearest goal."""
    seen = {start}
    queue = [(start, None)]                  # (node, first edge taken to get there)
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
