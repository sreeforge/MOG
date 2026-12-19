"""Public CLI scenarios, including a home that loses contact."""

from contextlib import redirect_stdout
from io import StringIO
from itertools import product
import json
import unittest
from unittest.mock import patch

from examples.community import MODES
from mog import main


def scenario(*args):
    output = StringIO()
    with redirect_stdout(output):
        code = main(["--json", *args])
    report = json.loads(output.getvalue())
    return code, report["schedules"][1]


class HouseholdTests(unittest.TestCase):
    def test_documented_disconnect(self):
        code, result = scenario("--disconnect", "0", "1", "0", "--trace")
        self.assertEqual(code, 0)
        self.assertEqual(result["seconds"], 9)
        self.assertEqual(result["completed"], [9, 3, 0])
        self.assertEqual(result["modeled_joules"], 120)
        for tick, queues in [(0, [12, 0, 0]), (1, [8, 3, 0]), (2, [7, 2, 0]),
                             (4, [5, 0, 0]), (9, [0, 0, 0])]:
            self.assertEqual(result["queue_history"][tick], queues)
        home = result["community"]["nodes"][1]
        self.assertEqual((home["mode"], home["received"], home["sent"]), ("offline", 3, 0))

    def test_accounting_and_opt_out(self):
        energy = [180, 90, 210]
        for modes in product(MODES, repeat=3):
            for cutoffs in [("0", "0", "0"), ("1", "2", "3")]:
                with self.subTest(modes=modes, cutoffs=cutoffs):
                    code, run = scenario("--modes", *modes, "--disconnect", *cutoffs,
                                         "--jobs", "29", "--energy", *map(str, energy))
                    self.assertEqual(code, 2)  # The local baseline has insufficient energy.
                    nodes = run["community"]["nodes"]
                    for i, node in enumerate(nodes):
                        initial = 29 if i == 0 else 0
                        self.assertEqual(initial + node["received"],
                                         node["sent"] + node["completed"] + node["queued"])
                        self.assertGreaterEqual(node["remaining_j"], node["reserve_j"])
                        self.assertEqual(node["remaining_j"] + 10 * node["completed"], energy[i])
                        self.assertEqual(node["received"], nodes[i-1]["sent"])
                        if modes[i] != "shared":
                            self.assertEqual((node["received"], node["sent"]), (0, 0))

    def test_no_socket_required(self):
        with patch("socket.socket", side_effect=AssertionError("unexpected socket")):
            code, run = scenario("--modes", "offline", "offline", "offline")
            self.assertEqual((code, run["seconds"], run["completed"]), (0, 12, [12, 0, 0]))
