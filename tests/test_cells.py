from dataclasses import replace
from itertools import product
import unittest

from examples.cells import COST, LIMIT, Cell, run, tick


class LocalRules(unittest.TestCase):
    def test_demo(self):
        self.assertEqual(run(False), (12, (12, 0, 0)))
        self.assertEqual(run(True), (6, (6, 4, 2)))

    def test_singleton(self):
        self.assertEqual(tick((Cell(4, 20, 25, 10),)), (Cell(3, 20, 15, 10),))

    def test_withdrawal_blocks_transfers_both_ways(self):
        busy, free = Cell(10, 0, 0), Cell(0, 30, 100)
        for pair in [(replace(busy, sharing=False), free),
                     (busy, replace(free, sharing=False))]:
            self.assertEqual(tick(pair), pair)

    def test_no_power_no_progress(self):
        ring = (Cell(6, 0, 500), Cell(0, 100, 50, 50))
        self.assertEqual(tick(ring), ring)

    def test_exhaustive_small_ring(self):
        states = [Cell(n, w, e, 10) for n, w, e in
                  product((0, 1, 7, LIMIT), (0, 10, 30), (5, 25))]
        for ring in product(states, repeat=3):
            after = tick(ring)
            completed = sum(a.jobs-b.jobs for a, b in zip(ring, after))
            self.assertEqual(completed, sum(min(c.jobs, c.capacity()) for c in ring))
            for a, b in zip(ring, after):
                spent = a.joules-b.joules
                self.assertEqual(spent, COST * min(a.jobs, a.capacity()))
                self.assertLessEqual(spent, a.watts)
                self.assertGreaterEqual(b.joules, min(a.reserve, a.joules))

    def test_invalid_state(self):
        for n in (-1, True, LIMIT + 1, 0.5):
            with self.assertRaises(ValueError):
                Cell(n, 10, 10)
