"""Synthetic nodal iteration for independent tests. No native installation required."""
from copy import deepcopy
import math
import unittest

from contingency import continuity as loop
from lfe.catalog import encode


def nodes(grid, plan):
    data = grid["data"]
    v = {a["id"]: 10000.0 for a in data["node"]}
    graph = {k: [] for k in v}
    graph[11].append((0, 1 / (0.12 + 0.16j)))
    v[0] = 10000.0
    for x in data["line"]:
        u, w = x["from_node"], x["to_node"]
        y = 1 / complex(x["r1"], x["x1"])
        graph[u].append((w, y))
        graph[w].append((u, y))
    loads = {x["node"]: complex(x["p_specified"], x["q_specified"]) for x in data["sym_load"]}
    for _ in range(220):
        for k, adjacent in graph.items():
            current = (loads.get(k, 0) / v[k]).conjugate()
            v[k] = (sum(v[w] * y for w, y in adjacent) - current) / sum(y for _, y in adjacent)
    s = v[11] * ((v[0] - v[11]) / (0.12 + 0.16j)).conjugate()
    out = {"21": dict(p=s.real, q=s.imag)}
    for k in graph:
        out[str(k)] = dict(u=abs(v[k]), u_pu=abs(v[k]) / 10000)
    for x in data["sym_load"]:
        s = loads[x["node"]]
        out[str(x["id"])] = dict(p=s.real, q=s.imag)
    for x in data["line"]:
        a, b = v[x["from_node"]], v[x["to_node"]]
        current = (a - b) / complex(x["r1"], x["x1"])
        amps = abs(current) / math.sqrt(3)
        left, right = a * current.conjugate(), -b * current.conjugate()
        out[str(x["id"])] = dict(i_from=amps, i_to=amps, loading=amps / x["i_n"],
                                 p_from=left.real, q_from=left.imag,
                                 p_to=right.real, q_to=right.imag)
    return out


class Continuity(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.result = loop.run("pgm", solver=nodes)

    def test_connectivity_is_not_ac(self):
        screen = loop.run(solver=lambda *_: self.fail())
        self.assertEqual(len(screen["cases"]), 18)
        self.assertFalse(screen["scenario"]["operational_authority"])
        self.assertEqual(encode(screen), encode(loop.replay(screen, loop.digest(screen))))
        for row in screen["cases"]:
            self.assertIsNone(row["ac"])
            self.assertIsNone(row["checks"])
            self.assertEqual(set(row["bus_v"].values()), {None})
            expected = {34: 240000, 21: (row["active_kw"] + 590) * 1000}
            self.assertEqual(row["disconnected_w"], expected.get(row["omitted"], 0))
            self.assertEqual(row["connected"] + row["disconnected"], [11, 12, 13, 14])

    def test_losses_reverse_flow_and_load_continuity(self):
        report = loop.replay(self.result, loop.digest(self.result))
        middle = {r["omitted"]: r for r in report["cases"] if r["active_kw"] == 1800}
        self.assertEqual(middle[31]["checks"]["above_rating"], [32, 33])
        self.assertAlmostEqual(middle[31]["ac"]["33"]["p_from"], -1800000, places=2)
        self.assertAlmostEqual(middle[32]["ac"]["33"]["p_from"] / 1000, 591.268, places=3)
        self.assertIsNone(middle[34]["bus_v"]["14"])
        self.assertNotIn("43", middle[34]["ac"])
        self.assertEqual(middle[34]["disconnected_load_ids"], [43])
        self.assertEqual(middle[34]["checks"]["above_rating"], [])
        self.assertEqual(middle[21]["stage"], "no-supply")
        for row in report["cases"]:
            if row["connected"]:
                self.assertGreater(row["checks"]["loss_w"], 0)
                self.assertTrue(row["checks"]["residuals_within_tolerance"])

    def test_every_reported_quantity_is_checked(self):
        case = self.result["cases"][0]
        _, grid = loop.component(self.result["scenario"], 1450, None)
        for key, row in case["ac"].items():
            for field in row:
                with self.subTest(key=key, field=field):
                    changed = deepcopy(case["ac"])
                    changed[key][field] += 1.0
                    with self.assertRaises(ValueError):
                        loop.residuals(grid, changed, 0.95)

    def test_replay_checks_more_than_a_digest(self):
        with self.assertRaises(ValueError):
            loop.replay(self.result, "f" * 64)
        for key, value in (("connected", []), ("active_kw", True), ("ac", None),
                           ("disconnected_w", False), ("grid_sha256", "x")):
            report = deepcopy(self.result)
            report["cases"][0][key] = value
            with self.assertRaises(ValueError):
                loop.replay(report, loop.digest(report))
        for value in (None, False, 0, 1e8):
            report = deepcopy(self.result)
            report["cases"][0]["ac"]["31"]["q_to"] = value
            with self.assertRaises(ValueError):
                loop.replay(report, loop.digest(report))

    def test_missing_solver_or_mutation_withholds(self):
        def changed(grid, plan):
            grid["data"]["node"].clear()
            return {}
        for solver in (None, changed, lambda *_: {}):
            with self.assertRaises(ValueError):
                loop.run("pgm", solver=solver)
        with self.assertRaises(ValueError):
            loop.run("external")
