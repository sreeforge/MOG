"""Synthetic household policies and accounting. No transport or equipment I/O."""

from dataclasses import dataclass

from examples.cells import COST, offers

MODES = ("local", "shared", "offline")
HOMES = ("A", "B", "C")


@dataclass(frozen=True)
class Household:
    mode: str
    disconnect: int = 0

    def __post_init__(self):
        if self.mode not in MODES:
            raise ValueError("unknown household mode")
        if type(self.disconnect) is not int or not 0 <= self.disconnect <= 1000:
            raise ValueError("invalid disconnect tick")

    def state(self, elapsed):
        if self.disconnect and elapsed >= self.disconnect:
            return "offline"
        return self.mode


def edge_counts(ring):
    """Count actual transfers from the same pre-tick snapshot as the scheduler."""
    return [offers(cell, ring[(i + 1) % len(ring)]) for i, cell in enumerate(ring)]


def snapshot(ring, policies, elapsed, sent, used):
    nodes, edges = [], []
    for i, cell in enumerate(ring):
        j = (i + 1) % len(ring)
        nodes.append(dict(home=HOMES[i], mode=policies[i].state(elapsed),
                          completed=used[i] // COST, queued=cell.jobs,
                          remaining_j=cell.joules, reserve_j=cell.reserve,
                          received=sent[i - 1], sent=sent[i]))
        modes = (policies[i].state(elapsed), policies[j].state(elapsed))
        if "offline" in modes:
            state = "offline"
        elif "local" in modes:
            state = "private"
        elif not ring[j].capacity():
            state = "no capacity"
        else:
            state = "eligible"
        edges.append(dict(source=HOMES[i], target=HOMES[j], jobs=sent[i], state=state))
    return dict(simulated=True, nodes=nodes, edges=edges)
