# Decoy: wanders at random, but gets out of blast zones and never steps onto a node where a
# teammate is standing, so it cannot crash into its own team. It shows how to find your
# teammates in state.ships (every ship has a `team`).
import random
import navlib as nav


def turn(state):
    me = state.me

    run = nav.flee(state)
    if run is not None:
        return run

    teammates = set([ship.node for ship in state.ships
                     if ship.alive and ship.team == me.team and ship.name != me.name])
    avoid = teammates | nav.danger_zone(state) | nav.blocked_nodes(state)
    links = [link for link in state.graph.adjacent[me.node]
             if link.difficulty <= me.max_difficulty and link.to not in avoid]
    if links:
        return move(random.choice(links).edge)
