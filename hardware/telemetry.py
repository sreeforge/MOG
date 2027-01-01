"""Bounded event replay in arrival order, with an independent source sequence per point."""
from lfe.catalog import require
from .readings import result
from .site import CODECS
from .values import QUALITIES, choice, code, digest, fields, instant, integer, interchange


def _event(event, site):
    fields(event, "point seq at received op", "sample-fields", "quality raw")
    key = code(event["point"])
    require(key in site.points, "unmapped-point")
    p = site.points[key]
    integer(event["seq"], 1, 2**31 - 1, "source-sequence")
    instant(event["at"])
    require(instant(event["received"]) <= site.now, "evaluation-before-receipt")
    if event["op"] in ("down", "up"):
        require("quality" not in event and "raw" not in event, "link-data")
        return None
    require(event["op"] == "sample" and "quality" in event and "raw" in event, "sample-shape")
    quality = choice(event["quality"], QUALITIES, "sample-quality")
    value = CODECS[p["codec"]].read(p["map"], p["unit"], event["raw"], event["at"])
    return result(value, p["unit"], quality)


def _freshness(p, binding, at, now):
    if binding["clock"] in ("unknown", "unsynced") or "uncertainty_ms" not in binding:
        return "clock-unverified"
    if at > now:
        return "clock-ahead"
    if now - at + binding.get("uncertainty_ms", 0) >= p["ttl_ms"]:
        return "stale"
    return "fresh"


class Signal:
    def __init__(self, declaration, binding):
        self.p, self.binding = declaration, binding
        self.seen = {}
        self.sequence = self.last_at = 0
        self.status = "missing"
        self.current = None
        self.online = True
        self.hold = None
        self.alarm = None
        self.transitions = []
        self.history = []

    def change(self, at, seq, value, state):
        self.transitions.append(dict(at=at, seq=seq, milli=value, state=state))
        self.alarm = seq if state == "raised" else None

    def accept(self, event, value):
        seq, at = event["seq"], event["at"]
        signature = digest({k: v for k, v in event.items() if k != "received"})
        if self.hold:
            return "quarantined"
        if self.seen.get(seq) == signature:
            return "duplicate"
        conflict = seq in self.seen
        if not conflict:
            self.seen[seq] = signature
        if conflict or seq <= self.sequence or at < self.last_at:
            self.hold = "conflict" if conflict else "out-of-order"
        elif self.sequence and seq > self.sequence + 1:
            self.hold = "sequence-gap"
        elif at > event["received"]:
            self.hold = "clock-ahead"
        if self.hold:
            # Never clear contradictory history using a new packet or a link-up notification.
            return self.hold
        self.sequence, self.last_at = seq, at
        op = event["op"]
        if op in ("down", "up"):
            self.online = op == "up"
            self.status = "awaiting-sample" if self.online else "disconnected"
            return self.status
        if not self.online:
            return "offline-sample"
        self.current = dict(seq=seq, at=at, received=event["received"], milli=value.milli,
                            quality=value.quality, detail=value.detail, sample_sha256=signature)
        self.history.append(self.current)
        self.status = (value.quality if value.quality != "good" else
                       _freshness(self.p, self.binding, at, event["received"]))
        if self.status == "fresh" and "alarm" in self.p:
            cfg = self.p["alarm"]
            if self.alarm is None and value.milli >= cfg["high_milli"]:
                self.change(at, seq, value.milli, "raised")
            elif self.alarm is not None and value.milli <= cfg["reset_milli"]:
                self.change(at, seq, value.milli, "cleared")
        return self.status

    def view(self, now):
        state = self.hold or self.status
        if state == "fresh":
            state = _freshness(self.p, self.binding, self.current["at"], now)
        return dict(id=self.p["id"], state=state, usable=state == "fresh", online=self.online,
                    latest=self.current, history=self.history, alarm_seq=self.alarm,
                    transitions=self.transitions, last_seq=self.sequence)


def _change(signal, when, transition=None):
    """Point state immediately after an arrival or a clock expiry, without later values."""
    view = signal.view(when)
    reading = view["latest"] if view["usable"] else None
    return dict(point=view["id"], alarm_seq=signal.alarm, transition=transition, state=view["state"],
                milli=reading["milli"] if reading else None,
                source_at=reading["at"] if reading else None)


def replay(site, *, timeline=None):
    signals = {k: Signal(p, site.bindings[k]) for k, p in site.points.items()}
    due = {}

    def expire(when):
        if timeline is not None:
            # Receipt-order replay. At an exact TTL boundary, expire before accepting a new value.
            for limit, key in sorted((limit, key) for key, limit in due.items() if limit <= when):
                if not timeline or timeline[-1]["when"] != limit or timeline[-1]["kind"] != "expiry":
                    timeline.append(dict(when=limit, kind="expiry", status="stale", index=None, changes=[]))
                timeline[-1]["changes"].append(_change(signals[key], limit))
                del due[key]

    arrival = 0
    journal = []
    chain = site.hash
    for i, event in enumerate(site.samples):
        reading = _event(event, site)
        # Only normalize after strict type validation against the original JSON.
        event = interchange(event)
        require(event["received"] >= arrival, "arrival-order")
        arrival = event["received"]
        expire(arrival)
        key = event["point"]
        signal = signals[key]
        count = len(signal.transitions)
        status = signal.accept(event, reading)
        if timeline is not None:
            change = signal.transitions[-1]["state"] if len(signal.transitions) > count else None
            row = _change(signal, arrival, change)
            timeline.append(dict(when=arrival, kind=event["op"], status=status, index=i, changes=[row]))
            if row["state"] == "fresh":
                due[key] = (row["source_at"] + signal.p["ttl_ms"]
                            - signal.binding.get("uncertainty_ms", 0))
            else:
                due.pop(key, None)
        chain = digest([chain, event, status])
        journal.append(dict(index=i, point=event["point"], seq=event["seq"], status=status,
                            sample_sha256=digest(event), head=chain))
    expire(site.now)
    return ({key: signal.view(site.now) for key, signal in signals.items()}, journal, chain)
