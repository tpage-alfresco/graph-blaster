# Gambler: tries every kind of action the game has, picked at random.
# Each turn it lists what it could legally do right now, grouped by kind, picks a kind at
# random and then one of the options of that kind: a tour of every action, and of the parts of
# `state` you need to know before using each one.
import random

UPGRADES = ["engine", "crane", "hold", "arsenal", "warhead", "hull", "targeting"]


def setup(state):
    # Before the round: return upgrades to buy, in order. Gambler buys three random ones.
    return random.sample(UPGRADES, 3)


def turn(state):
    me = state.me
    here = planet_at(state, me.node)
    kinds = []

    # move(edge): fly along an edge that touches my node and is not too hard for me. Each edge
    # is a kind of its own, so Gambler flies more often than it does anything else.
    for link in state.graph.adjacent[me.node]:
        if link.difficulty <= me.max_difficulty:
            kinds.append([move(link.edge)])

    # bomb(fuse): needs a bomb in the bay and no bomb already on this node. Fuse is 2-8.
    bomb_here = any([laid.node == me.node for laid in state.bombs])
    if me.bombs > 0 and not bomb_here:
        kinds.append([bomb(random.randint(me.fuse_min, me.fuse_max))])

    # drop(parcel): anywhere. A delivery if this planet asked for its colour, otherwise it is left there.
    kinds.append([drop(parcel) for parcel in me.cargo])

    if here:
        # pickup(parcel): take a parcel from this planet if there is room and I can lift it.
        if len(me.cargo) < me.capacity:
            kinds.append([pickup(parcel) for parcel in here.parcels
                          if parcel.weight <= me.max_weight])

        # restock(): at an armoury, refill the bomb bay.
        if here.armoury and here.stock > 0 and me.bombs < me.max_bombs:
            kinds.append([restock()])

        # buy(upgrade): at a workshop, buy the next level of an upgrade I can afford.
        if here.workshop:
            kinds.append([buy(name) for name in UPGRADES
                          if me.prices[name] is not None and me.prices[name] <= me.score])

    # light(on): switch the ship's light on or off, anywhere.
    kinds.append([light(True), light(False)])

    kinds = [options for options in kinds if options]
    kinds.append([None])                                 # None means "stay where I am"
    return random.choice(random.choice(kinds))


def planet_at(state, node):
    for planet in state.planets:
        if planet.node == node:
            return planet
    return None
