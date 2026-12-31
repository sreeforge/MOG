"""Prove that planning and comparison use the actual study wiring and platform identity."""
from copy import deepcopy
import io
from itertools import combinations
from pathlib import Path
import tempfile
import unittest

from lfe import bases, catalog, compatibility, evidence, inventory, kubernetes, picker, release, study, worker
from lfe.__main__ import arguments, run
from lfe.catalog import decode, encode, identity, sha
from tests.lfe_fixtures import fixed, observations


def other_platform(rows, doc=None):
    return [worker.receipt(identity(row["project"], "amd64"), row["result"],
                           study.task(doc, row["project"]) if doc else None) for row in rows]


class CompatibilityTests(unittest.TestCase):
    def test_planned_and_replayed_links_match_for_every_preset(self):
        for selection in picker.PRESETS.values():
            doc = study.template(selection, alternate=True)
            plan = compatibility.connections(doc)
            self.assertFalse(plan["executed"])
            self.assertFalse(plan["operational_authority"])
            self.assertEqual(plan["steps"].keys(), set(doc["projects"]))
            report = evidence.compose(doc["projects"], observations(doc), study=doc)
            for key in ("comparisons", "routes", "study_sha256"):
                self.assertEqual(plan[key], report[key])
            for consumer, links in plan["routes"].items():
                for signal, source in links.items():
                    self.assertLess(plan["order"].index(source), plan["order"].index(consumer))
                    self.assertIn(signal, plan["steps"][source]["produces"])
                    self.assertIn(signal, plan["steps"][consumer]["consumes"])

    def test_all_direct_substitutions_and_independent_pairs(self):
        # Count a handoff only if it can happen with exactly this pair selected.
        feeder = "arras power-grid-model powsybl opengridfm"
        total = "cds-power-systems-data sef cupid sogno " + feeder
        voltage = "dynawo p-swamp " + feeder
        fields = {
            "readings_kwh": [("cds-customer-data", "rtdip opensynth smart-hems-benchmark"),
                             ("rtdip", "opensynth smart-hems-benchmark")],
            "energy_kwh": [("cds-customer-data rtdip", total),
                           ("cds-power-systems-data", "sef cupid sogno " + feeder),
                           ("cupid", "sogno " + feeder), ("sogno", feeder)],
            "forecast_wh": [("openstef", "smart-hems-benchmark")],
            "meter_w": [("geisa", "everest citrineos"), ("everest", "citrineos")],
            "power_kw": [("flexmeasures rtc-tools", "citylearn")],
            "nominal_kv": [("compas", "sogno " + voltage), ("sogno", voltage)],
            "reactive_kvar": [("cupid", "sogno " + feeder), ("sogno", feeder)],
            "line_milliohm": [("sogno", feeder + " energnn")],
            "reactance_milliohm": [("sogno", feeder)],
        }
        expected = {}
        for field, options in fields.items():
            for sources, consumers in options:
                for source in sources.split():
                    for receiver in consumers.split():
                        pair = tuple(sorted([source, receiver]))
                        expected.setdefault(pair, {}).setdefault(receiver, {})[field] = source
        checked = set()
        for pair in combinations(catalog.select(["all"]), 2):
            doc = study.template(pair, alternate=True)
            plan = compatibility.connections(doc)
            self.assertEqual(plan["routes"], expected.get(pair, {}), pair)
            if pair in expected:
                actual = evidence.compose(pair, reversed(observations(doc)), study=doc)
                self.assertEqual(actual["routes"], expected[pair], pair)
                self.assertEqual(actual["comparisons"], plan["comparisons"], pair)
                checked.add(pair)
        self.assertEqual(checked, set(expected))

    def test_parity_requires_both_and_never_infers_same_architecture(self):
        names = ["flexmeasures", "rtc-tools", "citylearn"]
        for doc in (None, study.template(names)):
            arm = observations(doc) if doc else fixed(names)
            amd = other_platform(arm, doc)
            report = compatibility.parity(names, dict(arm64=arm, amd64=amd[::-1]), doc=doc)
            self.assertEqual(report["projects"], sorted(names))
            self.assertNotEqual(*report["comparisons"].values())
            self.assertFalse(report["authenticated"])
            self.assertFalse(report["operational_authority"])
            self.assertEqual(report["results_sha256"], sha(encode({r["project"]: r["result"] for r in arm})))
            forged = deepcopy(amd)
            forged[0] = dict(forged[0], recipe_sha256=arm[0]["recipe_sha256"])
            forged[0].pop("record_sha256")
            forged[0]["record_sha256"] = sha(encode(forged[0]))
            for bad in (dict(arm64=arm), dict(arm64=arm, amd64=arm), dict(amd64=amd, arm64=arm[:-1]),
                        dict(arm64=arm, amd64=forged), dict(arm64=arm, amd64=amd, other=amd)):
                with self.assertRaises(ValueError):
                    compatibility.parity(names, bad, doc=doc)

    def test_platform_cli_and_reordered_files(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            doc = study.template(["cds-customer-data", "rtdip"], alternate=True)
            src = root / "input.json"
            src.write_bytes(encode(doc))
            arm = observations(doc)
            amd = other_platform(arm, doc)
            args = ["parity", "--study", str(src)]
            for arch, rows in [("arm64", arm), ("amd64", amd[::-1])]:
                path = root / arch
                path.write_bytes(b"".join(encode(r) + b"\n" for r in rows))
                args += ["--" + arch, str(path)]
            output = run(arguments().parse_args(args), io.BytesIO())
            self.assertEqual(output, compatibility.parity(doc["projects"], dict(amd64=amd, arm64=arm), doc=doc))
            planning = run(arguments().parse_args(["connections", "--study", str(src)]), io.BytesIO())
            self.assertEqual(planning, compatibility.connections(doc))

    def test_complete_platform_pins_and_upstream_substitution(self):
        names = sorted(catalog.catalog(labs=True))
        folder = catalog.platform_files("amd64")
        alternate = decode((folder / "inputs.json").read_bytes())
        used = set()
        images = {}
        for arch in catalog.PYTHON:
            records = decode((catalog.platform_files(arch) / "images.json").read_bytes())
            self.assertEqual(set(records), set(names))
            images[arch] = {k: release.release(k, arch)["manifest"] for k in names}
            self.assertEqual(len(set(images[arch].values())), len(names))
            self.assertEqual(bases.definitions(arch)["python"]["manifest"], catalog.PYTHON[arch])
            self.assertEqual(bases.definitions(arch)["postgres"]["manifest"], catalog.DATABASE[arch])
        self.assertFalse(set(images["arm64"].values()) & set(images["amd64"].values()))
        for name in names:
            row, original = catalog.recipe(name, "arm64")
            other, replaced = catalog.recipe(name, "amd64")
            self.assertEqual(row, other)
            self.assertEqual(len(original["inputs"]), len(replaced["inputs"]))
            self.assertEqual(original.get("include"), replaced.get("include"))
            for key, info in original["inputs"].items():
                if info["sha256"] in alternate:
                    record = alternate[info["sha256"]]
                    used.add(info["sha256"])
                    self.assertEqual(replaced["inputs"][record["key"]], record["item"])
                    self.assertNotEqual(record["item"]["sha256"], info["sha256"])
                else:
                    self.assertEqual(replaced["inputs"][key], info)
        self.assertEqual(used, set(alternate))
        for arch in ("aarch64", "ARM64", "x86_64", ".", "", None, ["arm64"]):
            with self.assertRaises(ValueError):
                catalog.recipe(names[0], arch)

    def test_amd64_inventory_and_jobs_use_only_requested_projects_and_platform(self):
        registry = "registry.invalid/mog"
        names = ["flexmeasures", "powsybl", "everest"]
        doc = study.template(names)
        args = arguments().parse_args(["kubernetes", *names, "--arch", "amd64", "--registry", registry])
        self.assertEqual(run(args, io.BytesIO()), kubernetes.render(names, registry, arch="amd64"))
        index = inventory.inventory(names, "amd64")
        metadata = {item["bom-ref"]: item for item in index["components"]}
        plan = kubernetes.render(names, registry, arch="amd64", study=doc)
        jobs = [item for item in plan["items"] if item["kind"] == "Job"]
        self.assertEqual(len(jobs), len(names))
        for job in jobs:
            spec = job["spec"]["template"]["spec"]
            self.assertEqual(spec["nodeSelector"]["kubernetes.io/arch"], "amd64")
            container, = spec["containers"]
            key = container["name"]
            digest = release.release(key, "amd64")["manifest"]
            self.assertEqual(container["image"], f"{registry}/{key}@{digest}")
            self.assertEqual(metadata["worker:" + key]["hashes"][0]["content"], digest[7:])
            self.assertIn(key, names)
        self.assertNotEqual(plan["items"][0], kubernetes.render(names, registry, study=doc)["items"][0])


if __name__ == "__main__":
    unittest.main()
