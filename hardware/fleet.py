"""Deterministic inspection exercises only. No coordinates, vehicle commands or RPCs."""
from .catalog import FAMILIES
from .values import digest


def image(site, robot, camera, point, sample, key):
    """Generate a small synthetic relative-intensity frame, never a radiometric measurement."""
    seed = int(digest([site.hash, key, camera, sample["sample_sha256"]])[:8], 16)
    dx, dy = 21 + seed % 4, 7 + (seed // 4) % 6
    pixels = bytearray()
    for y in range(20):
        for x in range(32):
            distance = (x - dx)**2 + 2 * (y - dy)**2
            core = 215 * 38 // (38 + distance)
            band = 38 * 8 // (8 + (y - 13 + x // 5)**2)
            seed = (1664525 * seed + 1013904223) % 2**32
            pixels.append(min(255, core + band + (seed >> 28)))
    frame = dict(revision="mog.synthetic-photo/v1", synthetic=True, camera=camera, robot=robot,
                 point=point, at=site.now, width=32, height=20, unit="relative-intensity",
                 encoding="gray8-hex", data=pixels.hex(), sample_sha256=sample["sample_sha256"])
    return dict(frame, sha256=digest(frame))


def asset_gates(site, assets, key, changed):
    reasons = []
    for name in site.prerequisites(key):
        a = assets[name]
        reasons.extend(site.posture[name]["holds"])
        if a["stage"] != "in-service":
            reasons.append("not-in-service")
        if a["owner"] != site.owner:
            reasons.append("outside-owner")
        if name in changed:
            reasons.append("baseline-changed")
        if a.get("interlock") is not True:
            reasons.append("interlock-unconfirmed")
        if a.get("commissioned") is not True:
            reasons.append("commissioning-unconfirmed")
        if a.get("patch") != "current" or a.get("support_end", 0) <= site.now:
            reasons.append("support-unconfirmed")
        if a["zone"] in ("protected", "unknown") or FAMILIES[a["kind"]]["role"] == "local":
            reasons.append("local-authority")
    return reasons


class Fleet:
    def __init__(self, site, signals, assets, changed):
        self.site, self.signals = site, signals
        self.assets, self.changed = assets, changed
        self.policy = site.doc.get("inspection")
        self.spent, self.holds = {}, set()

    def _options(self, p):
        """Rank absolute reserve margin in percentage points. No estimate of actual endurance."""
        site, policy = self.site, self.policy
        base = []
        if site.lane != "simulated":
            base.append("simulation-only")
        reading = self.signals[p["id"]]
        if not reading["usable"]:
            base.append("signal-" + reading["state"])
        if reading["alarm_seq"] is None:
            base.append("no-active-alarm")
        if p["unit"] != "C":
            base.append("thermal-only")
        if not policy:
            return []
        age = site.now - policy["checked_at"]
        if not 0 <= age < policy["ttl_ms"]:
            base.append("expired-conditions")
        for target in {p["asset"], p["via"]}:
            base.extend(asset_gates(site, self.assets, target, self.changed))
        options = []
        for member in policy["fleet"]:
            robot = member["robot"]
            air = self.assets[robot]["kind"] == "drone"
            reasons = base.copy()
            for k, ok in policy["conditions"].items():
                if not ok and (k != "weather" or air):
                    reasons.append("condition-" + k.replace("_", "-"))
            for key in (robot, member["dock"], member["camera"]):
                reasons.extend(asset_gates(site, self.assets, key, self.changed))
                if key in self.holds:
                    reasons.append("unresolved-mission")
            if self.assets[p["asset"]]["zone"] not in member["zones"]:
                reasons.append("outside-zone")
            battery = self.signals[member["charge"]]
            gauge = site.points[member["charge"]]
            reasons.extend(asset_gates(site, self.assets, gauge["via"], self.changed))
            before = after = margin = None
            if not battery["usable"]:
                reasons.append("battery-" + battery["state"])
            else:
                before = battery["latest"]["milli"] - self.spent.get(robot, 0)
                after = before - member["cost_milli"]
                margin = after - member["reserve_milli"]
                if margin < 0:
                    reasons.append("reserve")
            options.append(dict(member, air=air, before_milli=before, after_milli=after,
                                margin_milli=margin, reasons=sorted(set(reasons))))
        return sorted(options, key=lambda r: (bool(r["reasons"]), -(r["margin_milli"] or 0), r["robot"]))

    def proposal(self, p, head, pending):
        signal = self.signals[p["id"]]
        latest = signal["latest"]
        options = self._options(p)
        selected = next((v["robot"] for v in options if not v["reasons"]), None)
        reason = ("review-open" if pending else "inspection-available" if selected else
                  "conditions-blocked" if options else "no-inspection-profile")
        proposal = dict(point=p["id"], asset=p["asset"], basis=head, alarm_seq=signal["alarm_seq"],
                        active=signal["alarm_seq"] is not None, latest=latest, thresholds=p["alarm"],
                        unit=p["unit"], state=signal["state"], options=options, reason=reason,
                        recommended=None if pending else selected, requires_operator=True)
        return dict(proposal, sha256=digest(proposal))

    def run(self, option, point, key, fault):
        """One reservation and one attempt. Held resources require independent reconciliation."""
        robot, camera, dock = option["robot"], option["camera"], option["dock"]
        steps = ["reserved", "automatic-takeoff" if option["air"] else "walk-out"]
        frame = None
        if fault not in ("link-loss", "sensor-loss", "image-failure"):
            frame = image(self.site, robot, camera, point, self.signals[point]["latest"], key)
            steps.append("photograph")
        # Account for the full modeled cost even if an outcome is uncertain.
        self.spent[robot] = self.spent.get(robot, 0) + option["cost_milli"]
        if fault != "none":
            steps.extend([fault, "hold-for-operator"])
            self.holds.update((robot, dock, camera))
        else:
            steps.extend(["return-to-dock", "review-required"])
        return dict(id=key, point=point, robot=robot, dock=dock, camera=camera, steps=steps,
                    fault=fault, after_milli=option["after_milli"], photo=frame, attempts=1,
                    state="held" if fault != "none" else "review", remediation=None)
