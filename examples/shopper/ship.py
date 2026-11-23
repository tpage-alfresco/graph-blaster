# Shopper: tours the upgrade shops, buying what it can afford. On the way it delivers and
# collects parcels at whatever planet it happens to pass through, but never goes looking for them.
# It shows setup(), buy(), state.me.memory (cleared in setup) and a second file, helpers.py.
import helpers as h

# Buy these in order, as soon as it can afford the next one.
PLAN = ["hold", "arsenal", "engine", "warhead", "hull"]

TOUR = 0                                         # the slot of state.me.memory holding its place in the tour


def setup(state):
    for slot in range(len(state.me.memory)):
        state.me.memory[slot] = 0                # every round has a new map, so start the tour afresh
    return PLAN[:2]                              # before the round starts, buy the first two


def turn(state):
    me = state.me
    here = h.planet_at(state, me.node)

    if here:
        # Deliver a parcel if this planet has a request for it.
        for parcel in me.cargo:
            for request in state.requests:
                if request.planet == here.name and request.colour == parcel.colour:
                    return drop(parcel)

        # Buy the next upgrade in the plan if this is a workshop and I can pay.
        name = h.next_upgrade(me, PLAN)
        if here.workshop and name is not None and me.score >= me.prices[name]:
            return buy(name)

        # Take a parcel somebody has asked for, if there is room and I can lift it.
        if len(me.cargo) < me.capacity:
            for parcel in here.parcels:
                wanted = any([request.colour == parcel.colour for request in state.requests])
                if wanted and parcel.weight <= me.max_weight:
                    return pickup(parcel)

    # Tour the workshops in order: when I reach the one I was aiming for, aim for the next.
    shops = [planet.node for planet in state.planets if planet.workshop]
    if me.node == shops[me.memory[TOUR] % len(shops)]:
        me.memory[TOUR] += 1                     # changes to me.memory are saved when the turn ends
    return h.step_towards(state, shops[me.memory[TOUR] % len(shops)])
