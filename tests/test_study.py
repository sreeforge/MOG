import unittest

from examples.study import CASES, collect, simulate, trial, verify


class ReceiptTests(unittest.TestCase):
    def test_recovery(self):
        result = simulate()
        self.assertEqual(result["unique"], 1000)
        self.assertEqual(result["recovered"], 586)
        self.assertEqual(result["duplicates"], 1)

    def test_loss_timing(self):
        self.assertEqual(simulate(0)["sha256"], simulate(CASES)["sha256"])

    def test_conflict(self):
        with self.assertRaisesRegex(ValueError, "conflicting"):
            collect([(8, 10), (8, 11)])

    def test_invalid(self):
        for case in [-1, CASES, True, "3"]:
            with self.subTest(case=case), self.assertRaises(ValueError):
                collect([(case, 1)])

    def test_incomplete(self):
        with self.assertRaises(ValueError):
            verify({})

    def test_wrong_result(self):
        results = {i: trial(i) for i in range(CASES)}
        results[99] += 1
        with self.assertRaises(ValueError):
            verify(results)

    def test_reordered(self):
        results, _ = collect((i, trial(i)) for i in reversed(range(CASES)))
        self.assertEqual(verify(results), simulate()["sha256"])
