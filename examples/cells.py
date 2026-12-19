"""MOG ring automaton. Each tick is one simulated second. No network or I/O."""

from dataclasses import dataclass, replace

LIMIT = 65535
COST = 10  # synthetic joules per unit of work


@dataclass(frozen=True)
class Cell:
    jobs: int
    watts: int
    joules: int
    reserve: int = 0
    sharing: bool = True

    def __post_init__(self):
        for n in (self.jobs, self.watts, self.joules, self.reserve):
            if type(n) is not int or not 0 <= n <= LIMIT:
                raise ValueError("state outside finite range")
        if type(self.sharing) is not bool:
            raise ValueError("sharing must be boolean")

    def capacity(self):
        return min(self.watts, max(0, self.joules - self.reserve)) // COST

    def remaining(self):
        return max(0, self.jobs - self.capacity())


def offers(a, b):
    if not (a.sharing and b.sharing and b.capacity()):
        return 0
    return min(3, max(0, a.remaining() - b.remaining()) // 2)


def transition(left, here, right):
    """One uniform rule applied to the previous neighborhood snapshot."""
    done = min(here.jobs, here.capacity())
    return replace(here, jobs=here.jobs - done + offers(left, here) - offers(here, right),
                   joules=here.joules - done * COST)


def tick(ring):
    return tuple(transition(ring[i-1], cell, ring[(i+1) % len(ring)])
                 for i, cell in enumerate(ring))


def run(sharing=True):
    ring = tuple(Cell(n, 10, 200, 50, sharing) for n in (12, 0, 0))
    for second in range(1, 31):
        ring = tick(ring)
        if not any(c.jobs for c in ring):
            return second, tuple((200-c.joules)//COST for c in ring)
    raise RuntimeError("study exceeded time budget")


if __name__ == "__main__":
    for shared in (False, True):
        seconds, work = run(shared)
        print(f"sharing={shared}  ticks={seconds}  completed={work}  "
              f"modeled energy={sum(work)*COST} J")
