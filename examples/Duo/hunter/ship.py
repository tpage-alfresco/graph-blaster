# Hunter: chases the nearest ship that is NOT on its team and bombs it, but holds its bomb
# while a teammate is inside the blast. Every ship has a `team` (state.me.team is yours); a ship
# that is not in a team folder is a team of one, named after itself.
import navlib as nav


def turn(state):
    me = state.me

    run = nav.flee(state)
    if run is not None:
        return run

    restocking = nav.restock_action(state)
    if restocking is not None:
        return restocking
    if me.bombs == 0:
        return nav.go_towards(state, nav.armoury_nodes(state))

    enemies = [ship for ship in state.ships if ship.alive and ship.team != me.team]
    if not enemies:
        return None

    blast = nav.within(state.graph, me.node, me.blast_range)
    teammate_in_blast = any([ship.alive and ship.team == me.team and ship.name != me.name
                             and ship.node in blast for ship in state.ships])
    enemy_in_blast = any([ship.node in blast for ship in enemies])
    if enemy_in_blast and not teammate_in_blast:
        steps = nav.escape_moves(state)
        bomb_here = any([laid.node == me.node for laid in state.bombs])
        if steps is not None and not bomb_here and steps + 1 <= me.fuse_max:
            return bomb(max(me.fuse_min, steps + 1))
        return None

    # Head for the nearest node from which a bomb would reach some enemy.
    goals = set()
    for ship in enemies:
        goals = goals | nav.within(state.graph, ship.node, me.blast_range)
    return nav.go_towards(state, goals)
