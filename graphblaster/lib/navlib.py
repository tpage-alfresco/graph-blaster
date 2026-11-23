# navlib: helpers for writing ships. It is built in, so any ship can just `import navlib`.
# (Your own navlib.py in the zip would take its place.)


# ------------------------------------------------------------------ the map
def planet_at(state, node):
    for planet in state.planets:
        if planet.node == node:
            return planet
    return None


def planet_named(state, name):
    for planet in state.planets:
        if planet.name == name:
            return planet
    return None


def reach_map(graph, start, limit, avoid):
    """Breadth-first search over edges up to difficulty `limit`, never entering `avoid`.
    Returns {node: (steps, first_edge_to_take)} for every node it can reach."""
    found = {start: (0, None)}
    queue = [start]
    i = 0
    while i < len(queue):
        node = queue[i]
        i += 1
        steps, first = found[node]
        for link in graph.adjacent[node]:
            if link.difficulty <= limit and link.to not in found and link.to not in avoid:
                found[link.to] = (steps + 1, link.edge if first is None else first)
                queue.append(link.to)
    return found


def nearest(reach, goals):
    """The goal that takes the fewest steps to reach, or None."""
    best = None
    for node in goals:
        if node in reach and (best is None or reach[node][0] < reach[best][0]):
            best = node
    return best


def within(graph, start, distance):
    """Every node at most `distance` edges from start. Blasts ignore edge difficulty."""
    found = {start}
    frontier = [start]
    for _ in range(distance):
        step = []
        for node in frontier:
            for link in graph.adjacent[node]:
                if link.to not in found:
                    found.add(link.to)
                    step.append(link.to)
        frontier = step
    return found


def distance(graph, start, target, limit):
    """Edges between two nodes (any difficulty), or None if further than `limit`."""
    if start == target:
        return 0
    seen = {start}
    frontier = [start]
    for steps in range(1, limit + 1):
        step = []
        for node in frontier:
            for link in graph.adjacent[node]:
                if link.to == target:
                    return steps
                if link.to not in seen:
                    seen.add(link.to)
                    step.append(link.to)
        frontier = step
    return None


# ------------------------------------------------------------------- safety
def danger_zone(state):
    """Nodes where a bomb now on the board would destroy me, hull included."""
    zone = set()
    for bomb in state.bombs:
        zone = zone | within(state.graph, bomb.node, max(0, bomb.range - state.me.upgrades.hull))
    return zone


def blocked_nodes(state):
    """Nodes I must not fly onto: bombs (they go off) and ships away from planets (a crash)."""
    blocked = set([bomb.node for bomb in state.bombs])
    for ship in state.ships:
        if ship.name != state.me.name and ship.alive and planet_at(state, ship.node) is None:
            blocked.add(ship.node)
    return blocked


def flee(state):
    """If I am inside a blast zone, a move towards the nearest safe node; otherwise None."""
    me = state.me
    danger = danger_zone(state)
    if me.node not in danger:
        return None
    reach = reach_map(state.graph, me.node, me.max_difficulty, blocked_nodes(state))
    safe = nearest(reach, [n for n in reach if n not in danger])
    if safe is None:
        return None
    return move(reach[safe][1])


def go_towards(state, goals):
    """Move towards the nearest goal node without entering danger or another ship."""
    me = state.me
    avoid = blocked_nodes(state) | danger_zone(state)
    reach = reach_map(state.graph, me.node, me.max_difficulty, avoid)
    goal = nearest(reach, [g for g in goals if g != me.node])
    if goal is None:
        return None
    return move(reach[goal][1])


# ------------------------------------------------------------------- bombing
def escape_moves(state):
    """Fewest moves I need to get clear of a blast centred where I stand (None if trapped)."""
    me = state.me
    deadly = within(state.graph, me.node, max(0, me.blast_range - me.upgrades.hull))
    reach = reach_map(state.graph, me.node, me.max_difficulty, blocked_nodes(state))
    best = None
    for node in reach:
        if node not in deadly and (best is None or reach[node][0] < best):
            best = reach[node][0]
    return best


def attack_fuse(state, smart):
    """The fuse to light if a bomb here would catch someone and I can get clear in time.
    A fuse of F gives me F - 1 moves. A smart attacker only bombs ships that cannot run clear
    before the fuse ends; otherwise it bombs anyone inside the blast."""
    me = state.me
    if me.bombs < 1 or any([bomb.node == me.node for bomb in state.bombs]):
        return None
    moves = escape_moves(state)
    if moves is None:
        return None
    fuse = max(me.fuse_min, moves + 1)
    if fuse > me.fuse_max:
        return None
    for ship in state.ships:
        if ship.name == me.name or not ship.alive:
            continue
        lethal = max(0, me.blast_range - ship.upgrades.hull)
        dist = distance(state.graph, me.node, ship.node, lethal)
        if dist is not None and (not smart or lethal + 1 - dist >= fuse):
            return fuse
    return None


def restock_action(state):
    me = state.me
    here = planet_at(state, me.node)
    if here and here.armoury and here.stock > 0 and me.bombs < me.max_bombs:
        return restock()
    return None


def armoury_nodes(state):
    return [planet.node for planet in state.planets if planet.armoury and planet.stock > 0]


# ------------------------------------------------------------------ upgrades
def next_upgrade(me, plan):
    """The first upgrade in `plan` I have not bought yet (and can still buy)."""
    owned = dict(me.upgrades)
    for name in plan:
        if owned[name] > 0:
            owned[name] -= 1
        elif me.prices[name] is not None:
            return name
    return None


def opening(state, plan):
    """For setup(): the upgrades of `plan`, in order, that the starting points can pay for."""
    me = state.me
    funds = me.score
    levels = dict(me.upgrades)
    bought = []
    for name in plan:
        price = me.prices[name]
        if price is not None and levels[name] < state.config.upgrade_levels and price <= funds:
            funds -= price
            levels[name] += 1
            bought.append(name)
    return bought


def wants_to_buy(state, plan):
    """The next upgrade of `plan` if I can pay for it and there is still time to profit, else None."""
    me = state.me
    name = next_upgrade(me, plan)
    if name is None or me.score < me.prices[name] or state.tick > state.max_ticks - 60:
        return None
    return name


def buy_action(state, plan):
    here = planet_at(state, state.me.node)
    name = wants_to_buy(state, plan)
    if here and here.workshop and name is not None:
        return buy(name)
    return None


def shop_nodes(state, plan):
    """Where to go to buy the next upgrade of `plan` (empty when I cannot afford it yet)."""
    if wants_to_buy(state, plan) is None:
        return []
    return [planet.node for planet in state.planets if planet.workshop]


# ------------------------------------------------------------------- parcels
def meets(parcel, request):
    """A parcel can fill a request if the colours match."""
    return parcel.colour == request.colour


def requests_needed(state):
    """The open requests that none of my cargo is already earmarked for."""
    need = list(state.requests)
    for parcel in state.me.cargo:
        for request in need:
            if meets(parcel, request):
                need.remove(request)
                break
    return need


def best_parcel(planet, need, me):
    """The heaviest parcel on this planet that fills one of the `need` requests and that I can lift."""
    best = None
    for parcel in planet.parcels:
        if parcel.weight <= me.max_weight and any([parcel.colour == r.colour and planet.name != r.planet for r in need]):
            if best is None or parcel.weight > best.weight:
                best = parcel
    return best


def deliver_action(state):
    """Drop a parcel here if this planet has a request it can fill."""
    here = planet_at(state, state.me.node)
    if here:
        for parcel in state.me.cargo:
            for request in state.requests:
                if request.planet == here.name and meets(parcel, request):
                    return drop(parcel)
    return None


def junk_action(state):
    """Let go of a parcel nobody wants any more."""
    for parcel in state.me.cargo:
        if not any([meets(parcel, request) for request in state.requests]):
            return drop(parcel)
    return None


def pickup_action(state):
    me = state.me
    here = planet_at(state, me.node)
    if here and len(me.cargo) < me.capacity:
        parcel = best_parcel(here, requests_needed(state), me)
        if parcel is not None:
            return pickup(parcel)
    return None


def delivery_nodes(state):
    """Planets where something I carry is wanted."""
    goals = []
    for request in state.requests:
        if any([meets(parcel, request) for parcel in state.me.cargo]):
            goals.append(planet_named(state, request.planet).node)
    return goals


def pickup_nodes(state):
    """Planets holding a wanted parcel I could lift (empty if my hold is full)."""
    me = state.me
    if len(me.cargo) >= me.capacity:
        return []
    need = requests_needed(state)
    return [planet.node for planet in state.planets if best_parcel(planet, need, me) is not None]


def economy(state, plan):
    """Deliver, buy from `plan`, tidy up and collect. Returns (action to take here or None,
    nodes worth travelling to)."""
    action = deliver_action(state) or buy_action(state, plan) or junk_action(state) or pickup_action(state)
    return action, delivery_nodes(state) + pickup_nodes(state) + shop_nodes(state, plan)
