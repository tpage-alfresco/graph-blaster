# Grudge: picks one rival and hunts it with bombs. It shows how to read what other ships have
# been doing (state.history, the per-ship counters and state.match), how to keep a grudge in
# state.me.memory across rounds, and how to use navlib.
import navlib as nav

GRUDGE = 0              # the slot of state.me.memory holding 1 + the place in state.ships of my last killer


def pick_target(state):
    """The name of the ship to hunt, or None."""
    me = state.me
    match = state.match

    # A rival one round from winning the whole match is the first choice.
    if match.first_to and match.first_to > 1:
        for name in match.wins:
            if name != me.name and match.wins[name] >= match.first_to - 1:
                return name

    # Otherwise whoever blew me up most recently (the newest "destroyed" event about me).
    for event in reversed(state.history):
        if event.type == "destroyed" and event.ship == me.name and event.cause == "bomb":
            killer = event.by[0]                  # `by` is a list of ship names
            for index in range(len(state.ships)):
                if state.ships[index].name == killer:
                    me.memory[GRUDGE] = index + 1          # saved, so later rounds remember it too
            return killer

    # Or whoever I remembered from an earlier round (ships keep their order within a match).
    remembered = me.memory[GRUDGE]
    if 0 < remembered <= len(state.ships) and state.ships[remembered - 1].name != me.name:
        return state.ships[remembered - 1].name

    # Otherwise the ship whose bombs have destroyed the most ships so far.
    best = None
    for ship in state.ships:
        if ship.name != me.name and (best is None or ship.kills > best.kills):
            best = ship
    return best.name if best else None


def turn(state):
    me = state.me

    run = nav.flee(state)                         # never stand in a blast zone
    if run is not None:
        return run

    restocking = nav.restock_action(state)        # refill the bomb bay if standing on an armoury
    if restocking is not None:
        return restocking
    if me.bombs == 0:
        return nav.go_towards(state, nav.armoury_nodes(state))

    name = pick_target(state)
    target = None
    for ship in state.ships:
        if ship.name == name and ship.alive:
            target = ship
    if target is None:
        return None

    # In range? Then bomb it, with the shortest fuse that still lets me get clear.
    if me.node in nav.within(state.graph, target.node, me.blast_range):
        steps = nav.escape_moves(state)
        bomb_here = any([laid.node == me.node for laid in state.bombs])
        if steps is not None and not bomb_here and steps + 1 <= me.fuse_max:
            return bomb(max(me.fuse_min, steps + 1))
        return None

    # Not in range yet: head for the nearest node from which a bomb would reach it.
    return nav.go_towards(state, nav.within(state.graph, target.node, me.blast_range))
