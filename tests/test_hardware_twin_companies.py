"""Product attribution never selects a driver or authorizes a physical action."""
from copy import deepcopy
from unittest.mock import patch
import unittest

from gridcore import inventory, selfcheck
from hardware.twin import companies, connectors, examples, model, renderer, service
from hardware.values import digest
from lfe.catalog import encode, sha
from tests import test_energy_api as base
from tests.test_hardware_codecs import vectors
from tests.test_hardware_twin_api import bind

ACTOR = "c"*64
ROOT = service.ROOT
READERS = connectors.directory()["readers"]


def choice(company="tesla", product="powerwall"):
    return dict(revision="mog.product/v1", company=company, product=product)


def mapping(selection, reader=0):
    _, product = companies.resolve(selection, "manufacturer")
    return dict(bind(READERS[reader], selection["company"] == companies.STARK),
                family=product["family"], name=product["name"], listing=selection)


def addition(record, data, mode="new-asset"):
    return dict(record=record, mapping=data, mode=mode, before=record["head"], confirmed=True,
                expected=connectors.bind(data, ACTOR)["receipt"]["sha256"])


class CompanyCatalogue(unittest.TestCase):
    def test_catalogue_has_stable_distinct_keys_and_no_device_claims(self):
        catalogue = connectors.directory()["catalogue"]
        self.assertEqual(catalogue["revision"], "mog.product/v1")
        self.assertFalse(catalogue["verified_integration"] or catalogue["connected"]
                         or catalogue["operational_authority"])
        self.assertEqual([c["name"] for c in catalogue["companies"]],
                         ["Stark Industries", "Tesla", "Boom Supersonic", "GE Vernova", "Siemens Energy",
                          "Schneider Electric", "Vertiv", "Skydio", "DroneDeploy"])
        keys = set()
        for org in catalogue["companies"]:
            self.assertRegex(org["id"], r"^[a-z0-9-]+$")
            for product in org["products"]:
                key = product["id"]
                self.assertNotIn(key, keys)
                self.assertRegex(key, r"^[a-z0-9-]+$")
                keys.add(key)
                self.assertEqual(set(product), {"id", "name", "description", "family"})
                self.assertEqual(companies.resolve(choice(org["id"], key), org["role"])[1], product)
                if org["role"] == "manufacturer":
                    self.assertIn(product["family"], connectors.FAMILIES)
                else:
                    self.assertIsNone(product["family"])
                    self.assertEqual(org["id"], "dronedeploy")
        self.assertEqual(len(keys), 17)
        catalogue["companies"][0]["products"][0]["name"] = "Changed"
        self.assertEqual(companies.directory()["companies"][0]["products"][0]["name"], "Arc Reactor")

    def test_directory_categories_are_discovery_metadata_only(self):
        directory = connectors.directory()["catalogue"]
        members = {}
        for org in directory["companies"]:
            members.setdefault(org["category"], []).append(org["id"])
        self.assertEqual(members, {
            "Energy": ["stark-industries", "tesla", "boom-supersonic"],
            "Grid equipment": ["ge-vernova", "siemens-energy", "schneider-electric"],
            "Facilities": ["vertiv"], "Inspection": ["skydio", "dronedeploy"],
        })
        data = mapping(choice())
        receipt = connectors.bind(data, ACTOR)["receipt"]
        self.assertNotIn("category", receipt["listing"])
        with self.assertRaisesRegex(ValueError, "product-fields"):
            connectors.bind(dict(data, listing=dict(choice(), category="Energy")), ACTOR)
        directory["companies"][0]["category"] = "Changed"
        self.assertEqual(companies.directory()["companies"][0]["category"], "Energy")

    def test_equipment_labels_do_not_change_any_file_decoder(self):
        expected = vectors()
        for company, org in companies.COMPANIES.items():
            if org["role"] != "manufacturer":
                continue
            for product in org["products"]:
                selection = choice(company, product["id"])
                for i, r in enumerate(READERS):
                    with self.subTest(company=company, product=product["id"], reader=r["id"]):
                        request = mapping(selection, i)
                        view = connectors.bind(request, ACTOR)
                        receipt, report = view["receipt"], view["report"]
                        subject, observer = view["record"]["facility"]["site"]["assets"]
                        self.assertEqual(receipt["listing"], selection)
                        self.assertEqual(receipt["reader"], r["id"])
                        self.assertEqual(receipt["file_sha256"], sha(request["file"].encode()))
                        self.assertEqual(receipt["sha256"], digest({k: v for k, v in receipt.items() if k != "sha256"}))
                        for key, value in (("manufacturer", org["name"]), ("product", product["name"])):
                            self.assertEqual(receipt[key], value)
                            self.assertEqual(subject[key], value)
                            self.assertNotIn(key, observer)
                        self.assertEqual(subject["stage"], "unverified")
                        self.assertFalse(subject["commissioned"])
                        self.assertNotIn("ports", subject)
                        self.assertEqual(len(observer["ports"]), 1)
                        self.assertEqual(observer["kind"], "external-monitor")
                        self.assertEqual(report["signals"][0]["latest"]["milli"], expected[r["id"]][3])
                        self.assertFalse(receipt["connected"] or receipt["commands"] or receipt["verified_integration"])
                        self.assertFalse(report["operational_authority"] or report["proposals"])
                        self.assertEqual(receipt["fictional"], company == "stark-industries")

    def test_listing_is_strictly_versioned_and_cannot_invent_a_transport(self):
        request = mapping(choice())
        for bad in (None, [], {}, "tesla", dict(choice(), revision="mog.product/v2"),
                    dict(choice(), endpoint="private"), dict(choice(), verified=True),
                    choice("Site manufacturer"), choice("tesla", "superpower"), choice("dronedeploy", "aerial"),
                    choice(["tesla"]), choice("tesla", 1), choice("stark-industries", "arc-reactor")):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                connectors.bind(dict(request, listing=bad), ACTOR)
        for change in (dict(family="unclassified"), dict(authorized=False), dict(authorized=1),
                       dict(reader="brand/v1"), dict(manufacturer="Tesla"), dict(connected=True)):
            with self.assertRaises(ValueError):
                connectors.bind(dict(request, **change), ACTOR)
        plain = bind(READERS[0])
        self.assertNotIn("listing", connectors.bind(plain, ACTOR)["receipt"])
        arc = bind(READERS[0], True)
        self.assertEqual(connectors.bind(arc, ACTOR)["receipt"]["listing"],
                         choice("stark-industries", "arc-reactor"))
        with self.assertRaisesRegex(ValueError, "product-scope"):
            connectors.bind(dict(arc, listing=choice()), ACTOR)

    def test_site_addition_preserves_identity_across_points_and_replay(self):
        base_case = model.Facility(examples.example())
        initial = base_case.record()
        first = mapping(choice())
        create = addition(initial, first)
        with self.assertRaisesRegex(ValueError, "mapping-changed"):
            connectors.incorporate(create, "b"*64)
        added = connectors.incorporate(create, ACTOR)
        self.assertEqual(added["receipt"]["listing"], choice())
        study = model.restore(added["record"])
        self.assertEqual(study.site.assets["Reader"]["manufacturer"], "Tesla")
        self.assertEqual(study.site.assets["Reader"]["product"], "Powerwall")
        self.assertEqual(study.power, base_case.power)
        new = mapping(choice(), 1)
        extend = addition(study.record(), new, "additional-point")
        more = connectors.incorporate(extend, ACTOR)
        self.assertEqual(more["receipt"]["manufacturer"], "Tesla")
        self.assertEqual(more["report"], model.restore(more["record"]).view()["report"])
        self.assertEqual(base_case.record(), initial)
        for key in ("manufacturer", "product"):
            for replacement in (None, "Other"):
                doc = deepcopy(study.doc)
                subject = next(a for a in doc["site"]["assets"] if a["id"] == "Reader")
                if replacement:
                    subject[key] = replacement
                else:
                    del subject[key]
                other = model.Facility(doc)
                with self.assertRaisesRegex(ValueError, "identity-mismatch"):
                    connectors.incorporate(dict(extend, record=other.record(), before=other.head), ACTOR)

    def test_arc_isolation_in_both_directions_and_after_hardware_only_import(self):
        arc = mapping(choice("stark-industries", "arc-reactor"))
        isolated = connectors.bind(arc, ACTOR)
        doc = isolated["record"]["facility"]
        self.assertEqual(doc["facility"], "Separate inventory")
        for dest in (doc, doc["site"], dict(doc, facility="Fictional profile")):
            incoming = mapping(choice(), 2)
            with self.assertRaisesRegex(ValueError, "separate-inventory-required"):
                connectors.incorporate(addition(model.restore(dest).record(), incoming), ACTOR)
        with self.assertRaisesRegex(ValueError, "separate-inventory-required"):
            connectors.incorporate(addition(model.Facility(examples.example()).record(), arc), ACTOR)
        self.assertEqual(model.restore(isolated["record"]).view()["report"], isolated["report"])


class CompanyAPI(unittest.TestCase):
    setUp = base.Workspace.setUp
    restart = base.Workspace.restart
    hit = base.Workspace.hit
    login = base.Workspace.login
    sql = base.Workspace.sql

    def test_catalogue_graphics_and_modules_are_bounded_release_files(self):
        for kind, mime in (("js", "text/javascript"), ("css", "text/css")):
            path = "twin-catalog." + kind
            self.assertIn("energy/" + path, inventory.FILES)
            _, data, headers = self.hit("/" + path)
            self.assertEqual(headers["Content-Type"].split(";", 1)[0], mime)
            self.assertNotIn(b"https://", data)
        for key, size in (("marks", (1344, 672)), ("features", (1345, 1169))):
            path = "/twin-" + key + ".webp"
            _, data, _ = self.hit(path)
            self.assertEqual(sha(data), renderer.ART[key])
            # VP8L packs dimensions into two 14-bit fields. VP8 stores two 16-bit values.
            if data[12:16] == b"VP8L":
                self.assertEqual(data[20], 0x2f)
                bits = int.from_bytes(data[21:25], "little")
                actual = ((bits & 16383)+1, ((bits >> 14) & 16383)+1)
            else:
                self.assertEqual(data[12:16], b"VP8 ")
                self.assertEqual(data[23:26], bytes.fromhex("9d012a"))
                actual = (int.from_bytes(data[26:28], "little"), int.from_bytes(data[28:30], "little"))
            self.assertEqual(actual, size)
            self.hit(path, {}, 405)
            with patch.object(renderer, "_read", return_value=data[:-1]):
                self.assertEqual(self.hit(path, expected=503)[1], b"")
        for path in ("/twin-wordmarks.webp", "/twin-marks.svg", "/twin-tesla.webp"):
            self.hit(path, expected=404)

    def test_known_art_only_same_origin_and_release_coverage(self):
        self.assertIn("hardware/twin/companies.py", inventory.FILES)
        self.assertTrue(set(renderer.FILES) <= set(inventory.FILES))
        total = 0
        for key in renderer.ART:
            path = "/twin-" + key + ".webp"
            _, data, headers = self.hit(path)
            self.assertEqual(headers["Content-Type"].split(";", 1)[0], "image/webp")
            self.assertEqual(int(headers["Content-Length"]), len(data))
            self.assertIn("default-src 'none'", headers["Content-Security-Policy"])
            self.assertNotIn("https:", headers["Content-Security-Policy"])
            self.assertEqual((data[:4], data[8:12]), (b"RIFF", b"WEBP"))
            self.assertEqual(int.from_bytes(data[4:8], "little")+8, len(data))
            self.assertLessEqual(len(data), 256*1024)
            total += len(data)
            filename = "energy/companies/" + key + ".webp"
            self.assertIn(filename, inventory.FILES)
            self.assertEqual(selfcheck._group(filename), "facilities")
            self.assertEqual(sha(data), renderer.ART[key])
        self.assertLess(total, 1024*1024)
        with patch.object(renderer, "_read", return_value=b"corrupt"):
            self.assertEqual(self.hit("/twin-reactor.webp", expected=503)[1], b"")
        with self.assertRaisesRegex(ValueError, "unknown-illustration"):
            renderer.illustration("/twin-unknown.webp")
        self.hit("/twin-unknown.webp", expected=404)
        self.hit("/twin-stark.webp", {}, 405)
        self.hit("/twin-stark.webp", expected=403, HTTP_HOST="other.invalid")

    def test_direct_analyst_and_receipt_binding_for_named_equipment(self):
        directory = self.hit(ROOT+"directory")[1]["connectors"]["catalogue"]
        self.assertEqual(directory, companies.directory())
        record = self.hit(ROOT+"examples/ridge")[1]["record"]
        request = mapping(choice("boom-supersonic", "superpower"))
        self.hit(ROOT+"mapping", request, 403, HTTP_X_CSRF_TOKEN="")
        self.hit(ROOT+"mapping", dict(request, authorized=False), 422)
        self.hit(ROOT+"mapping", dict(request, listing=choice("boom-supersonic", "unknown")), 422)
        result = self.hit(ROOT+"mapping", request)[1]
        self.assertEqual(result["receipt"]["manufacturer"], "Boom Supersonic")
        body = dict(record=record, before=record["head"], confirmed=True, mode="new-asset", mapping=request,
                    expected=result["receipt"]["sha256"])
        self.hit(ROOT+"incorporate", dict(body, confirmed=False), 422)
        self.hit(ROOT+"incorporate", dict(body, mapping=mapping(choice())), 422)
        added = self.hit(ROOT+"incorporate", body)[1]
        self.assertEqual(added["receipt"]["mapping"], result["receipt"]["sha256"])
        self.assertEqual(added["receipt"]["product"], "Superpower")
        self.assertEqual(added["report"], self.hit(ROOT+"replay", added["record"])[1]["report"])
        events = self.sql("SELECT event FROM audit WHERE event LIKE 'twin-incorporate.%'")
        self.assertEqual(events, [("twin-incorporate."+digest(added),)])
        self.assertNotIn("Superpower", str(self.sql("SELECT * FROM audit")))
        for actor in ("viewer", "advisor"):
            self.login(actor)
            self.hit(ROOT+"mapping", request, 403)
            self.hit(ROOT+"incorporate", body, 403)

    def test_capture_is_review_evidence_never_equipment_identity(self):
        req = mapping(choice())
        req["file"] = encode(dict(READERS[0]["sample"], lane="observed-export")).decode()
        record = self.hit(ROOT+"mapping", req)[1]["record"]
        for product in ("aerial", "ground"):
            selection = choice("dronedeploy", product)
            mark = dict(kind="index-image", asset="Reader", sha256="a"*64, media="image/png", width=250,
                        height=230, bytes=6211, reference="Private", confirmed=True, capture=selection,
                        captured_at=READERS[0]["sample"]["as_of"], uncertainty_ms=0)
            def send(action, status=200):
                return self.hit(ROOT+"actions", dict(record=record, action=action), status, key="Image-"+product,
                                HTTP_X_MOG_HEAD=record["head"])[1]
            for value in (choice(), choice("dronedeploy", "x10"), dict(selection, revision="later"),
                          dict(selection, uri="private"), None):
                send(dict(mark, capture=value), 422)
            held = send(dict(mark, confirmed=False))
            self.assertFalse(held["report"]["inspections"])
            view = send(mark)
            info, = view["report"]["inspections"]
            self.assertEqual(info["provider"], "DroneDeploy")
            self.assertEqual(info["capture"], selection)
            self.assertEqual(info["product"], "DroneDeploy " + product.title())
            self.assertFalse(info["verified_integration"] or info["source_verified"] or info["dispatched"])
            self.assertEqual(view["record"]["facility"]["site"]["assets"][0]["manufacturer"], "Tesla")
            self.assertEqual(view, self.hit(ROOT+"replay", view["record"])[1])
            changed = deepcopy(view["record"])
            changed["steps"][0]["action"]["capture"]["product"] = "ground" if product == "aerial" else "aerial"
            self.hit(ROOT+"replay", changed, 422)
            self.assertNotIn("Private", str(self.sql("SELECT * FROM audit")))
