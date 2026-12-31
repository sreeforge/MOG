"""Independent economic and balance checks on the six-hour storage reference."""
import itertools
import unittest

from lfe.study import storage


class DispatchTests(unittest.TestCase):
    def test_every_price_order_has_no_profitable_feasible_exchange(self):
        # The reference uses dynamic programming. Test its result by looking for
        # a cheaper feasible trade between every pair of delivery hours.
        for reserve in (4, 5, 6):
            for prices in itertools.permutations((1, 2, 117, 181, 499, 500)):
                result = storage(prices, reserve)
                levels = result["energy_kwh"]
                power = result["power_kw"]
                self.assertEqual((levels[0], levels[-1], len(power)), (6000, 6000, 6))
                self.assertEqual([b - a for a, b in itertools.pairwise(levels)], power)
                self.assertTrue(all(1000 * reserve <= v <= 16000 for v in levels))
                self.assertTrue(all(v % 1000 == 0 and abs(v) <= 8000 for v in power))
                self.assertEqual(result["net_cost_eur"] * 1000, sum(p * v for p, v in zip(power, prices)))
                for buy, sell in itertools.permutations(range(6), 2):
                    if prices[buy] > prices[sell] or power[buy] == 8000 or power[sell] == -8000:
                        continue
                    # A trade can be blocked by a full battery when buying first,
                    # or a binding reserve when selling before the cheaper hour.
                    if buy < sell:
                        self.assertIn(16000, levels[buy + 1:sell + 1], (prices, reserve, power))
                    else:
                        self.assertIn(1000 * reserve, levels[sell + 1:buy + 1], (prices, reserve, power))

    def test_price_translation_preserves_a_closed_schedule(self):
        for reserve in (4, 5, 6):
            for prices in ((1, 2, 3, 4, 5, 6), (180, 10, 150, 25, 80, 5), (7, 6, 5, 4, 3, 2)):
                self.assertEqual(storage(prices, reserve), storage([v + 200 for v in prices], reserve))


if __name__ == "__main__":
    unittest.main()
