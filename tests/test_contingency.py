"""Independent checks on invented cases. Interpolated fixtures are not execution evidence."""
from copy import deepcopy
from math import sqrt
import unittest
from unittest.mock import patch

from contingency import journal, model, native, study
from electrical import radial


def phase_solution(grid):
    """Iterate the two nodal equations per phase, including the finite source."""
    base = 10000 / sqrt(3)
    lines = grid["data"]["line"]
    load = grid["data"]["sym_load"][0]
    demand = complex(load["p_specified"], load["q_specified"]) / 3
    admittance = {str(x["id"]): 1 / complex(x["r1"], x["x1"]) for x in lines}
    source = 1 / (0.12 + 0.16j)
    parallel = sum(admittance.values())
    voltage = base
    for _ in range(24):
        current = (demand / voltage).conjugate()
        sending = (base * source - current) / source
        voltage = (sending * parallel - current) / parallel
    supply = 3 * sending * ((base - sending) * source).conjugate()
    values = {"11": dict(u=abs(sending) * sqrt(3), u_pu=abs(sending) / base),
              "12": dict(u=abs(voltage) * sqrt(3), u_pu=abs(voltage) / base),
              "21": dict(p=supply.real, q=supply.imag),
              "41": dict(p=demand.real * 3, q=demand.imag * 3)}
    for line in lines:
        key = str(line["id"])
        branch = (sending - voltage) * admittance[key]
        start = 3 * sending * branch.conjugate()
        end = -3 * voltage * branch.conjugate()
        values[key] = dict(i_from=abs(branch), i_to=abs(branch), loading=abs(branch) / line["i_n"],
                           p_from=start.real, p_to=end.real, q_from=start.imag, q_to=end.imag)
    return values


def specimen(grid):
    projection = phase_solution(grid)
    rows = {kind: [dict(id=x["id"], energized=1, **projection[str(x["id"])])
                   for x in reversed(group)] for kind, group in grid["data"].items()}
    return dict(grid, type="sym_output", data=rows)


def complete(request):
    job = journal.Journal(request)
    list(job.execute())
    return job.result


class Outages(unittest.TestCase):
    def test_model_is_versioned_bounded_and_rebuilt(self):
        base = model.parameters()
        plan = model.snapshot(base)
        self.assertEqual(plan["provenance"]["radial_loaded_sha256"],
                         model.digest(radial.pgm_input("loaded")))
        self.assertFalse(plan["operational_authority"])
        self.assertEqual(plan["site"]["dependencies"]["41"], ["compute", "cooling", "auxiliary"])
        held = model.digest(plan)
        base["compute_kw"] = 900
        self.assertEqual(held, model.digest(plan))
        self.assertNotEqual(held, model.digest(model.snapshot(base)))
        for override in (dict(compute_kw=True), dict(compute_kw=1000.0), dict(compute_kw=8200),
                         dict(compute_kw=799), dict(compute_kw=1234), dict(spread_kw=False),
                         dict(spread_kw=50.0), dict(spread_kw=-50), dict(method="auto"),
                         dict(method=["pgm"]), dict(temperature=9), dict(outage=41)):
            with self.subTest(override=override), self.assertRaises(ValueError):
                model.snapshot(dict(base, **override))

    def test_catalog_exhaustive_transport_and_dependencies(self):
        # Every user-selectable numerical pair, including the end points.
        for kw in range(800, 1601, 20):
            for spread in (25, 50, 100):
                plan = model.snapshot(model.parameters(kw, spread))
                cases = list(model.cases(plan))
                self.assertEqual(len(cases), 36)
                self.assertEqual(len({model.digest(c) for c in cases}), 36)
                for c in cases:
                    compute = kw * {"central": 5, "lower": 4, "higher": 6}[c["profile"]] // 5
                    demand = compute * 5 // 4 + 300 + c["offset_kw"]
                    self.assertEqual(c["demand_kw"], demand)
                    data = c["grid"]["data"]
                    self.assertEqual(data["sym_load"][0]["p_specified"], 1000 * demand)
                    self.assertEqual(data["sym_load"][0]["q_specified"], 650000)
                    ids = {r["id"] for group in data.values() for r in group}
                    self.assertEqual(ids, {11, 12, 21, 31, 32, 41} - {c["omitted"]})
                    answer = study.screen(c)
                    cap = {None: 4000, 31: 1900, 32: 2500, 21: 0}[c["omitted"]]
                    self.assertEqual(answer["gap_kw"], max(0, demand - cap))
                    self.assertEqual(sum(x["capacity_kw"] for x in answer["minimum_cut"]),
                                     min(demand, cap))

    def test_default_critical_comparison_and_boundary(self):
        result = complete(model.parameters())
        cases = {(r["profile"], r["omitted"], r["offset_kw"]): r for r in result["rows"]}
        self.assertEqual(len(cases), 36)
        self.assertEqual(len(result["comparisons"]), 12)
        self.assertEqual(sum(g["flags_change"] for g in result["comparisons"]), 1)
        row = cases["central", 31, 0]
        self.assertEqual([row[k] for k in ("compute_kw", "cooling_kw", "auxiliary_kw")],
                         [1200, 300, 300])
        self.assertEqual(row["screen"]["gap_kw"], 0)
        self.assertEqual(row["flags"], ["over-current-32"])
        self.assertEqual(row["ac"]["lines"][0]["current_ma"], 112430)
        self.assertEqual(row["ac"]["lines"][0]["margin_ma"], -2430)
        self.assertEqual(cases["central", 31, -50]["flags"], [])
        self.assertEqual(cases["central", 31, 50]["flags"], row["flags"])
        self.assertFalse(row["ac"]["numerical_match"])
        other = cases["higher", 31, 0]
        self.assertEqual(other["screen"]["gap_kw"], 200)
        self.assertEqual(other["flags"], ["screen-gap", "over-current-32"])
        self.assertEqual(other["ac"]["lines"][0]["current_ma"], 129443)
        normal = cases["central", None, 0]["ac"]
        group = result["comparisons"][5]
        self.assertEqual(group["peak_change_ppm"], row["ac"]["peak_ppm"] - normal["peak_ppm"])
        self.assertEqual(result["comparisons"][9]["gap_vs_central_kw"], 200)

    def test_no_fictitious_island_results_and_no_skipped_ac(self):
        with patch.object(study, "reference", wraps=study.reference) as solve:
            result = complete(model.parameters(1600, 100))
        self.assertEqual(solve.call_count, 27)
        for row in result["rows"]:
            if row["omitted"] == 21:
                self.assertIsNone(row["ac"])
                self.assertEqual(row["screen"]["gap_kw"], row["demand_kw"])
                self.assertEqual(row["flags"], ["screen-gap", "no-source"])
            else:
                self.assertIsNotNone(row["ac"])

    def test_recovery_of_original_fixture(self):
        cases = model.cases(model.snapshot(model.parameters()))
        case = next(c for c in cases if c["profile"] == "central"
                    and not c["offset_kw"] and c["omitted"] == 32)
        self.assertEqual(model.digest(case["grid"]), model.digest(radial.pgm_input("loaded")))
        self.assertAlmostEqual(study.reference(case["grid"])["31"]["i_from"],
                               radial.reference("loaded")["current_a"])

    def test_independent_iteration_and_nonproportional_impedances(self):
        for kw in (800, 1200, 1600):
            for case in model.cases(model.snapshot(model.parameters(kw, 100))):
                if not case["grid"]["data"]["source"]:
                    continue
                for alternate in (False, True):
                    grid = deepcopy(case["grid"])
                    if alternate:
                        grid["data"]["line"][0]["x1"] *= 1.3
                    expected = phase_solution(grid)
                    actual = study.reference(grid)
                    self.assertEqual(expected.keys(), actual.keys())
                    for key, row in expected.items():
                        self.assertEqual(row.keys(), actual[key].keys())
                        for field, value in row.items():
                            tol = radial.ABS_TOL[native.UNITS[field]]
                            self.assertAlmostEqual(value, actual[key][field], delta=tol / 100)

    def test_unsupported_grid_does_not_reuse_the_reduction(self):
        for edit in (
            lambda v: v["line"][0].update(c1=1e-6),
            lambda v: v["line"][0].update(from_status=0),
            lambda v: v["line"][0].update(to_node=99),
            lambda v: v["line"][0].update(i_n=0),
            lambda v: v["node"][1].update(u_rated=11000),
            lambda v: v["sym_load"][0].update(type=1),
            lambda v: v["source"].clear(),
            lambda v: v["line"].append(v["line"][0]),
            lambda v: v.update(shunt=[]),
        ):
            grid = radial.pgm_input("loaded")
            edit(grid["data"])
            with self.assertRaises(ValueError):
                study.reference(grid)

    def test_nonphysical_reference_failure_withholds(self):
        grid = radial.pgm_input("loaded")
        grid["data"]["sym_load"][0]["p_specified"] = 1e10
        with self.assertRaisesRegex(radial.Withheld, "no-high-voltage"):
            study.reference(grid)


class NumericalBoundary(unittest.TestCase):
    def setUp(self):
        self.plan = model.snapshot(model.parameters(method="pgm"))
        self.case = next(model.cases(self.plan))
        self.grid = self.case["grid"]
        self.output = specimen(self.grid)
        self.projected = native._index(self.grid, self.output, "sym_output")
        self.reference = study.reference(self.grid)

    def test_index_by_id_and_check_every_field(self):
        native.compare(self.reference, self.projected, radial.ABS_TOL)
        for key, fields in self.projected.items():
            for field in fields:
                for bad in (True, float("inf"), float("nan"), "1", fields[field] + 0.1):
                    measured = deepcopy(self.projected)
                    measured[key][field] = bad
                    with self.assertRaises(ValueError):
                        native.compare(self.reference, measured, radial.ABS_TOL)

    def test_topology_schema_and_status(self):
        for change in (
            lambda d: d["line"].pop(),
            lambda d: d["line"][0].update(id=31),
            lambda d: d["node"][0].update(energized=True),
            lambda d: d["source"][0].update(energized=0),
            lambda d: d["line"][0].update(id=32.0),
            lambda d: d.update(extra=[]),
        ):
            value = deepcopy(self.output)
            change(value["data"])
            with self.assertRaises(ValueError):
                native._index(self.grid, value, "sym_output")
        for bad in (False, 1):
            value = deepcopy(self.grid)
            value["data"]["line"][0]["c1"] = bad
            with self.assertRaises(ValueError):
                native._index(self.grid, value, "input")

    def test_loss_and_sign_guards(self):
        # Opposite errors cancel in total loss. Both ends must still agree.
        for a, b in ((500, -500), (0.015, 0.015)):
            row = deepcopy(self.reference)
            row["31"]["p_from"] += a
            row["31"]["p_to"] += b
            with self.assertRaises(ValueError):
                native.compare(self.reference, row, radial.ABS_TOL)

    def test_even_a_small_disagreement_on_a_limit_is_held(self):
        self.plan["limits"]["minimum_receiving_pu"] = self.reference["12"]["u_pu"]
        changed = deepcopy(self.reference)
        changed["12"]["u_pu"] -= radial.ABS_TOL["pu"] / 2
        with self.assertRaisesRegex(ValueError, "limit-disagreement"):
            study.evaluate(self.plan, self.case, study.screen(self.case), changed)
