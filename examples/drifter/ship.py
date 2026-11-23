# Drifter: the simplest possible ship. It picks a random edge every turn.
import random


def turn(state):
    me = state.me
    links = state.graph.adjacent[me.node]            # every edge leaving my node
    usable = [link for link in links if link.difficulty <= me.max_difficulty]
    link = random.choice(usable)
    return move(link.edge)
