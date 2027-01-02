"""Discrete, non-navigational rehearsals. No routes, command encodings or transport."""
from lfe.catalog import require
from ..fleet import asset_gates
from ..values import choice, code, digest, fields, flag, instant, integer, items, label
from . import imagery, inspection

DRONE = "drone"
AMR, AGV = "autonomous-mobile-robot", "automated-guided-vehicle"
TRUCK, UGV = "robotic-service-truck", "uncrewed-ground-vehicle"
AIRCRAFT = ("helicopter", "fixed-wing-aircraft")
VEHICLES = {
    "inspect": (DRONE, "quadruped", UGV, "ground-robot"),
    "maintain": (TRUCK, UGV),
    "deliver": (AMR, AGV),
    "flight": AIRCRAFT,
}
BASES = {DRONE: ("drone-pad",), "helicopter": ("heliport",), "fixed-wing-aircraft": ("runway",),
         TRUCK: ("service-bay",), UGV: ("dock", "service-bay"), AMR: ("automated-storage",),
         AGV: ("automated-storage",)}
PAYLOADS = {"inspect": ("thermal-camera",), "maintain": ("service-manipulator",),
            "deliver": ("gripper",)}
TARGETS = {"inspect": ("transformer", "distribution-transformer"),
           "maintain": ("air-filter",), "deliver": ("loading-bay", "service-bay"),
           "flight": ("heliport", "runway")}
COMMON = ("operator", "release", "communications", "separation", "emergency_ready")
AIR = ("pilot", "airspace", "weather", "preflight", "aircraft_records", "landing_clear",
       "right_of_way")
UAS = ("visual_contact", "identification", "people_and_vehicles", "lighting", "camera")
FAULTS = ("none", "link-loss", "obstruction", "unknown-outcome")


def checks(task, kind):
    result = list(COMMON)
    if kind == DRONE or kind in AIRCRAFT:
        result.extend(AIR)
        if kind == DRONE:
            result.extend(UAS)
    else:
        result.extend(["private_access", "path_clear"])
        if task == "inspect":
            result.append("camera")
        elif task == "maintain":
            result.extend(["vehicle_release", "isolated_bench", "tools_reviewed"])
        else:
            result.extend(["load_secured", "aisle_reserved"])
            if kind == AGV:
                result.append("guide_path")
    return result


def _asset(site, key, kinds):
    require(code(key) in site.assets and site.assets[key]["kind"] in kinds, "mission-asset")
    return site.assets[key]


def _profile(site, plan):
    task = choice(plan.get("task") if type(plan) is dict else None, VEHICLES, "mission-task")
    specific = {"inspect": "point scene", "maintain": "point spare", "deliver": "part", "flight": ""}
    vehicle = "endurance_s reserve_s" if task == "flight" else "charge cost_milli reserve_milli payload"
    fields(plan, "id task vehicle base target duration_s " + vehicle + " " + specific[task],
           "mission-profile")
    code(plan["id"])
    kind = _asset(site, plan["vehicle"], VEHICLES[task])["kind"]
    _asset(site, plan["base"], BASES.get(kind, ("dock",)))
    _asset(site, plan["target"], TARGETS[task])
    require(plan["target"] != plan["base"], "mission-endpoints")
    integer(plan["duration_s"], 1, 3600, "mission-duration")
    if task == "flight":
        _asset(site, plan["target"], BASES[kind])
        integer(plan["endurance_s"], 1, 86_400, "flight-endurance")
        integer(plan["reserve_s"], 1, 86_400, "flight-reserve")
    else:
        part = _asset(site, plan["payload"], PAYLOADS[task])
        require(part["parent"] == plan["vehicle"], "payload-binding")
        meter = site.points.get(code(plan["charge"]))
        require(meter and meter["unit"] == "%" and meter["asset"] == plan["vehicle"]
                and meter["codec"] in ("robot-battery/v1", "agv/v1", "flight-pack/v1"), "charge-point")
        integer(plan["cost_milli"], 1, 100000, "mission-energy")
        integer(plan["reserve_milli"], 1, 100000, "mission-reserve")
    if task in ("inspect", "maintain"):
        p = site.points.get(code(plan["point"]))
        require(p and p["unit"] == "C" and "alarm" in p, "inspection-point")
        if task == "inspect":
            require(p["asset"] == plan["target"], "inspection-subject")
            choice(plan["scene"], ("chipped-insulator", "reference-transformer"), "image-scene")
        else:
            parent = site.assets[plan["target"]]["parent"]
            _asset(site, parent, ("cooling-loop", "chiller", "fan"))
            require((parent, p["asset"], "cools") in site.edges, "unrelated-service")
            _asset(site, plan["spare"], ("spare-part",))
    if task == "deliver":
        _asset(site, plan["part"], ("spare-part",))
    return checks(task, kind)


def validate(site, policy):
    fields(policy, "reference jurisdiction checked_at ttl_ms conditions profiles", "operations")
    label(policy["reference"], 120)
    label(policy["jurisdiction"], 80)
    instant(policy["checked_at"])
    integer(policy["ttl_ms"], 1, 3_600_000, "operations-expiry")
    names, required, gauges = set(), set(), {}
    for p in items(policy["profiles"], 16, "profile-count", 1):
        required.update(_profile(site, p))
        require(p["id"] not in names, "duplicate-profile")
        names.add(p["id"])
        gauge = (p.get("charge"), p.get("endurance_s"))
        require(gauges.setdefault(p["vehicle"], gauge) == gauge, "inconsistent-gauge")
    fields(policy["conditions"], " ".join(required), "mission-conditions")
    for value in policy["conditions"].values():
        flag(value)


def _steps(task, kind):
    if task == "flight":
        return ["pilot-release", "takeoff", "transit", "landing", "review-required"]
    if task == "maintain":
        return ["load-spare", "travel-to-work-site", "verify-bench-isolation",
                "replace-isolated-filter", "return-to-base", "review-required"]
    if task == "deliver":
        return ["retrieve-part", "follow-guide-path" if kind == AGV else "aisle-transit",
                "handoff", "return-to-base", "review-required"]
    return ["automatic-takeoff" if kind == DRONE else "ground-departure", "inspect-site",
            "photograph", "return-and-land" if kind == DRONE else "return-to-base", "review-required"]


def options(task):
    return list(FAULTS) + (["camera-loss"] if task == "inspect" else
                           ["tool-loss"] if task == "maintain" else
                           ["landing-uncertain"] if task == "flight" else ["handoff-uncertain"])


class Operations:
    def __init__(self, trial, policy, power, host, host_loads):
        self.interrupted = set(power["first_interruption"]) if power else set()
        self.horizon_s = power["minutes"]*60 if power else None
        self.host, self.host_loads = host, host_loads
        self.trial, self.site, self.policy = trial, trial.site, policy
        self.profiles = {p["id"]: p for p in policy["profiles"]} if policy else {}
        self.spent, self.jobs, self.work = {}, {}, {}
        self.held, self.consumed = set(), set()
        self.elapsed_s = 0

    def _resources(self, plan):
        keys = {plan[k] for k in ("vehicle", "base", "target", "payload", "part", "spare") if k in plan}
        if self.host:
            keys.add(self.host)
        for k in ("point", "charge"):
            if k in plan:
                point = self.site.points[plan[k]]
                keys.update((point["asset"], point["via"]))
        return sorted({asset for k in keys for asset in self.site.prerequisites(k)})

    def _gates(self, plan, resources, finish, conditions):
        site = self.site
        if site.lane != "simulated":
            yield "read-only-lane"
        start = self.policy["checked_at"]
        if start > site.now or finish >= start + self.policy["ttl_ms"]:
            yield "expired-conditions"
        for k in conditions:
            if not self.policy["conditions"][k]:
                yield "condition-" + k.replace("_", "-")
        if finish > 4_102_444_799_999:
            yield "clock-range"
        if self.horizon_s is not None and finish > site.now + self.horizon_s * 1000:
            yield "power-window"
        if self.host and not self.host_loads:
            yield "platform-supply-unknown"
        if self.host in self.interrupted:
            yield "platform-interrupted"
        if self.interrupted.intersection(resources):
            yield "supply-interrupted"
        if self.held.intersection(resources):
            yield "unresolved-mission"
        if self.consumed.intersection(resources):
            yield "resource-consumed"
        for k in resources:
            a = site.assets[k]
            yield from asset_gates(site, self.trial.assets, k, self.trial.changed)
            if "assurance" in a:
                proof = a["assurance"]
                if (finish >= proof["review_due"] or finish >= a.get("support_end", 0)
                        or finish >= (proof["credential_until"] or finish+1)):
                    yield "review-window"
        for item in ("point", "charge"):
            if item not in plan:
                continue
            k = plan[item]
            reading = self.trial.signals[k]
            if not reading["usable"]:
                yield item + "-" + reading["state"]
            elif finish + site.bindings[k].get("uncertainty_ms", 0) >= (
                    reading["latest"]["at"] + site.points[k]["ttl_ms"]):
                yield item + "-expires"
            if item == "point" and reading["alarm_seq"] is None:
                yield "no-active-alarm"

    def proposal(self, plan, head):
        task, key = plan["task"], plan["vehicle"]
        kind = self.site.assets[key]["kind"]
        checks_needed = checks(task, kind)
        finish = self.site.now + (self.elapsed_s + plan["duration_s"])*1000
        resources = self._resources(plan)
        holds = set(self._gates(plan, resources, finish, checks_needed))
        work_id = None
        if task == "maintain":
            work_id = next((k for k, v in self.work.items() if v["point"] == plan["point"]
                            and v["state"] == "referred"), None)
            if not work_id:
                holds.add("reviewed-finding-required")
            if any(p.get("part") == plan["spare"] for p in self.profiles.values()):
                if not any(j.get("part") == plan["spare"] and j["state"] == "reviewed"
                           and j["target"] == plan["base"] for j in self.jobs.values()):
                    holds.add("reviewed-handoff-required")
        if task == "inspect":
            if any(j.get("point") == plan["point"] for j in self.jobs.values()):
                holds.add("finding-already-open")
            if sum(j["task"] == "inspect" for j in self.jobs.values()) >= 4:
                holds.add("image-budget")
        if task == "deliver" and any(j.get("part") == plan["part"] for j in self.jobs.values()):
            holds.add("part-already-allocated")
        if task == "flight" and key in self.spent:
            holds.add("aircraft-at-destination")
        if task == "flight":
            units, value, cost, reserve = "s", plan["endurance_s"], plan["duration_s"], plan["reserve_s"]
        else:
            charge = self.trial.signals[plan["charge"]]
            value = charge["latest"]["milli"] if charge["usable"] else None
            units, cost, reserve = "milli-percent", plan["cost_milli"], plan["reserve_milli"]
        before = value - self.spent.get(key, 0) if value is not None else None
        after = before - cost if before is not None else None
        if after is None or after < reserve:
            holds.add("reserve")
        proposal = dict(profile=plan["id"], basis=head, task=task, vehicle=key, target=plan["target"],
                        base=plan["base"], payload=plan.get("payload"), point=plan.get("point"),
                        spare=plan.get("spare"), part=plan.get("part"),
                        checks=checks_needed, resources=resources, work=work_id, faults=options(task),
                        steps=_steps(task, kind), finish=finish, unit=units, cost=cost, reserve=reserve,
                        before=before, after=after, holds=sorted(holds), authorization_required=True)
        return dict(proposal, sha256=digest(proposal))

    def attempt(self, action, key, head):
        plan = self.profiles.get(action["profile"])
        if not plan:
            return "unknown-profile"
        proposal = self.proposal(plan, head)
        fault, task = action["fault"], plan["task"]
        if proposal["sha256"] != action["proposal"]:
            return "stale-proposal"
        if fault not in proposal["faults"]:
            return "inapplicable-fault"
        if proposal["holds"]:
            return proposal["holds"][0]
        vehicle = plan["vehicle"]
        self.spent[vehicle] = self.spent.get(vehicle, 0) + proposal["cost"]
        self.elapsed_s += plan["duration_s"]
        steps = proposal["steps"]
        photo = None
        if fault != "none":
            stop = {"link-loss": 1, "obstruction": 1, "camera-loss": 2, "tool-loss": 3,
                    "landing-uncertain": 3, "handoff-uncertain": 2, "unknown-outcome": len(steps)-2}
            steps = steps[:stop[fault]] + [fault, "hold-for-operator"]
            self.held.update(proposal["resources"])
        if "photograph" in steps:
            sample = self.trial.signals[plan["point"]]["latest"]
            # Timestamp within the exercise, distinct from the source sensor sample.
            when = proposal["finish"] - plan["duration_s"]*1000//3
            photo = imagery.capture(self.site, plan, sample, key, when)
        if task == "maintain":
            order = self.work[proposal["work"]]
            order.update(service=key, component=plan["target"],
                         state="held" if fault != "none" else "verification-required")
            self.consumed.add(plan["spare"])
        result = dict(id=key, profile=plan["id"], vehicle=vehicle, target=plan["target"], task=task,
                      base=plan["base"], payload=plan.get("payload"), spare=plan.get("spare"),
                      point=plan.get("point"), part=plan.get("part"), steps=steps,
                      after=proposal["after"], unit=proposal["unit"], fault=fault,
                      work=proposal["work"], photo=photo, attempts=1, finish=proposal["finish"],
                      proposal=proposal["sha256"], simulated=True, physical_change=False)
        if fault != "none":
            result["held_resources"] = proposal["resources"]
        self.jobs[key] = dict(result, state="review" if fault == "none" else "held",
                              evidence=digest(result))
        return "recorded" if fault == "none" else "held"

    def handover(self, action, actor):
        """Bind a local review reference. This cannot free a resource or cause another attempt."""
        job = self.jobs.get(action["job"])
        if not job or job["state"] != "held":
            return "held-job-required"
        if job["evidence"] != action["evidence"]:
            return "evidence-mismatch"
        if "handover" in job:
            return "already-referred"
        job["handover"] = dict(reference=action["reference"], actor=actor, evidence=job["evidence"],
                               dispatched=False, released=False)
        return "recorded"

    def review(self, action, actor):
        job = self.jobs.get(action["job"])
        if not job or job["state"] != "review":
            return "not-reviewable"
        if job["evidence"] != action["evidence"]:
            return "evidence-mismatch"
        if "marker" in action and (not job["photo"] or
                not inspection.compatible(action["marker"], job["photo"], synthetic=True)):
            return "marker-frame-mismatch"
        choice_made = action["decision"]
        if job["task"] == "inspect":
            if choice_made not in ("refer", "inconclusive"):
                return "review-decision"
            # Referral links human-reviewed evidence to one asset. It cannot clear an alarm.
            self.work[job["id"]] = dict(id=job["id"], asset=job["target"], point=job["point"],
                photo=job["photo"]["sha256"], reviewer=actor, evidence=job["evidence"],
                state="referred" if choice_made == "refer" else "inconclusive", physical_change=False)
            if "marker" in action:
                self.work[job["id"]]["marker"] = action["marker"]
        elif choice_made != "acknowledge":
            return "review-decision"
        if job["task"] == "maintain":
            self.work[job["work"]].update(state="independent-check-required", service_reviewer=actor)
        job.update(state="reviewed", reviewer=actor, decision=choice_made)
        return "recorded"
