"""Local still-image index. Cues for human review, independent of simulated inspections.

The service only sees typed metadata and operator assertions. It cannot verify
what a file depicts, device provenance, locations, clocks or operator identity
in a portable record. No image decoder, path, URL or equipment transport.
"""
from lfe.catalog import require
from . import companies
from ..values import code, digest, fields, hash_value, instant, integer, choice

REVISION = "mog.inspection-note/v1"
MAX_NOTES = 8
MAX_IMAGE_BYTES = 6 * 1024 * 1024
MAX_PIXELS = 12_000_000
MEDIA = ("image/png", "image/jpeg")
INDEX = "asset sha256 media bytes width height captured_at uncertainty_ms reference confirmed"
ASSESS = "job evidence sha256 decision confirmed"


PREVIEW = 968
CUES = ("possible-damage", "intensity-change", "obscured-area")


def validate_marker(marker):
    fields(marker, "cue width height x y frame_sha256", "marker-fields")
    choice(marker["cue"], CUES, "marker-cue")
    hash_value(marker["frame_sha256"])
    for key, coordinate in (("width", "x"), ("height", "y")):
        n = integer(marker[key], 1, PREVIEW, "marker-frame")
        integer(marker[coordinate], 0, n - 1, "marker-pixel")


def compatible(marker, source, *, synthetic=False):
    """Coordinates count displayed pixels from top left, never latitude or physical distance."""
    size = marker["width"], marker["height"]
    width, height = source["width"], source["height"]
    if synthetic:
        return size == (width, height) and marker["frame_sha256"] == source["pixels_sha256"]
    # Browser decoders may apply an orientation transform. The display frame
    # fingerprint is a client claim, checked locally before redisplaying a cue.
    limit = max(width, height, PREVIEW)
    dims = tuple(max(1, (d*PREVIEW+limit//2)//limit) for d in (width, height))
    return size in (dims, dims[::-1])


def validate(action):
    hash_value(action["sha256"])
    if action["kind"] == "index-image":
        choice(action["media"], MEDIA, "image-type")
        integer(action["bytes"], 1, MAX_IMAGE_BYTES, "image-length")
        w = integer(action["width"], 1, 8192, "image-width")
        h = integer(action["height"], 1, 8192, "image-height")
        require(w*h <= MAX_PIXELS, "image-pixels")
        instant(action["captured_at"])
        integer(action["uncertainty_ms"], 0, 86_400_000, "clock-uncertainty")
        code(action["reference"], "evidence-reference")
        if "capture" in action:
            companies.resolve(action["capture"], "provider")
    else:
        choice(action["decision"], ("refer", "inconclusive"), "image-decision")


def update(site, notes, key, action, actor):
    if site.lane != "observed-export":
        return "observed-export-required"
    if action["kind"] == "index-image":
        asset = site.assets.get(action["asset"])
        if not asset or asset["kind"] == "nuclear-grid-boundary":
            return "ineligible-asset"
        if action["captured_at"] + action["uncertainty_ms"] > site.now:
            return "capture-after-reference"
        if any(v["sha256"] == action["sha256"] for v in notes.values()):
            return "already-indexed"
        if len(notes) >= MAX_NOTES:
            return "image-index-full"
        claim = {k: v for k, v in action.items() if k not in ("kind", "confirmed")}
        entry = dict(claim, revision=REVISION, site_sha256=site.hash, id=key, submitted_by=actor,
                     source_verified=False, content_verified_by_server=False, operational_authority=False,
                     dispatched=False, physical_change=False)
        if "capture" in action:
            provider, product = companies.resolve(action["capture"], "provider")
            entry.update(provider=provider["name"], product=product["name"], verified_integration=False)
        notes[key] = dict(entry, evidence=digest(entry), state="review-required")
    else:
        entry = notes.get(action["job"])
        if not entry or entry["state"] != "review-required":
            return "not-reviewable"
        if action["sha256"] != entry["sha256"] or action["evidence"] != entry["evidence"]:
            return "evidence-mismatch"
        if "marker" in action:
            if not compatible(action["marker"], entry):
                return "marker-frame-mismatch"
            entry["marker"] = action["marker"]
        state = "assessment-requested" if action["decision"] == "refer" else "inconclusive"
        entry.update(state=state, reviewer=actor, assessment=key)
        entry["assessment_sha256"] = digest(entry)
    return "recorded"
