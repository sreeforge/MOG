"""Small-area 3D GIS for site plans. No tiles, network, routing or flight coordinates.

The immutable input is a local east/north/up survey in integer millimetres. With an
explicit origin, rotate through WGS 84 geocentric space to exchange 3D GeoJSON.
A display transform cannot grant a capability or change a simulation distance.
"""
from math import atan2, cos, degrees, hypot, radians, sin, sqrt

from lfe.catalog import require
from ..values import code, digest, fields, integer, interchange, items, label

A = 6_378_137.0
F = 1 / 298.257223563
E2 = F * (2 - F)
LIMITS = (2_000_000, 2_000_000, 300_000)
REVISION = "mog.site-map/v1"


def _fix(xyz):
    items(xyz, 3, "local-position", 3)
    for n, limit in zip(xyz, LIMITS):
        integer(n, -limit, limit, "local-range")


def _geo(xyz):
    items(xyz, 3, "geographic-position", 3)
    for n, lo, hi in zip(xyz, (-180, -85, -1000), (180, 85, 12000)):
        require(type(n) in (int, float) and lo <= n <= hi, "geographic-range")
    return xyz


def _basis(xyz):
    lon, lat, h = _geo(xyz)
    l, p = radians(lon), radians(lat)
    east = (-sin(l), cos(l), 0)
    north = (-sin(p) * cos(l), -sin(p) * sin(l), cos(p))
    up = (cos(p) * cos(l), cos(p) * sin(l), sin(p))
    r = A / sqrt(1 - E2 * sin(p) ** 2)
    ecef = ((r+h) * up[0], (r+h) * up[1], (r*(1-E2)+h) * up[2])
    return ecef, (east, north, up)


def local(origin, xyz):
    """Round survey imports once to integer mm. Resolution is not accuracy."""
    offset, axes = _basis(origin)
    point, _ = _basis(xyz)
    require(abs(origin[0] - xyz[0]) < 180, "antimeridian")
    delta = [p - q for p, q in zip(point, offset)]
    mm = [round(1000 * sum(a*b for a, b in zip(delta, axis))) for axis in axes]
    _fix(mm)
    return mm


def geographic(origin, mm):
    _fix(mm)
    offset, axes = _basis(origin)
    x, y, z = [b + sum(mm[i] * axes[i][j] for i in range(3)) / 1000
               for j, b in enumerate(offset)]
    lon = degrees(atan2(y, x))
    require(abs(origin[0] - lon) < 180, "antimeridian")
    horizontal = hypot(x, y)
    lat = atan2(z, horizontal * (1 - E2))
    for _ in range(6):
        radius = A / sqrt(1 - E2 * sin(lat) ** 2)
        lat = atan2(z + radius * E2 * sin(lat), horizontal)
    height = horizontal / cos(lat) - A / sqrt(1 - E2 * sin(lat) ** 2)
    return _geo([round(lon, 10), round(degrees(lat), 10), round(height, 4)])


def validate(site, survey):
    fields(survey, "reference origin uncertainty_mm positions", "survey-fields")
    label(survey["reference"], 120)
    integer(survey["uncertainty_mm"], 0, 10_000_000, "survey-uncertainty")
    origin = survey["origin"]
    if origin is not None:
        _geo(origin)
    locations = survey["positions"]
    require(type(locations) is dict and locations.keys() <= site.assets.keys(), "unmapped-asset")
    for pos in locations.values():
        _fix(pos)
        if origin is not None:
            geographic(origin, pos)


def _feature(key, kind, xyz, props):
    return dict(type="Feature", id=key, properties=props,
                geometry=dict(type=kind, coordinates=xyz))


def features(site, survey, *, links=True):
    """Explicit positions only. Straight edges describe logical links, never cable routes."""
    validate(site, survey)
    origin = survey["origin"]
    if origin is None:
        return None
    require(survey["positions"], "no-positions")
    points = {k: geographic(origin, v) for k, v in sorted(survey["positions"].items())}
    result = [_feature(k, "Point", pos, dict(kind=site.assets[k]["kind"], lane=site.lane))
              for k, pos in points.items()]
    if links:
        for start, end, relation in sorted(site.edges):
            if start in points and end in points and points[start] != points[end]:
                props = {"from": start, "to": end, "relation": relation, "logical": True}
                result.append(_feature(":".join([start, relation, end]), "LineString",
                                       [points[start], points[end]], props))
    return dict(type="FeatureCollection", revision=REVISION, site_sha256=site.hash,
                reference=survey["reference"], origin=origin, uncertainty_mm=survey["uncertainty_mm"],
                features=result)


def import_map(site, data):
    """Join an explicit point subset. If present, all derived links must reproduce exactly."""
    fields(data, "type revision site_sha256 reference origin uncertainty_mm features", "map-fields")
    require(data["type"] == "FeatureCollection" and data["revision"] == REVISION, "map-type")
    require(data["site_sha256"] == site.hash, "map-scope")
    origin = _geo(data["origin"])
    positions, edges = {}, []
    for f in items(data["features"], 340, "feature-count", 1):
        fields(f, "type id geometry properties", "feature-fields")
        require(f["type"] == "Feature", "feature-type")
        geo = fields(f["geometry"], "type coordinates", "geometry-fields")
        if geo["type"] == "LineString":
            edges.append(f)
            continue
        key = code(f["id"])
        require(geo["type"] == "Point" and key in site.assets and key not in positions, "map-point")
        require(f["properties"] == dict(kind=site.assets[key]["kind"], lane=site.lane), "map-binding")
        positions[key] = local(origin, geo["coordinates"])
    require(positions, "no-positions")
    survey = dict(positions=positions, origin=origin, reference=data["reference"],
                  uncertainty_mm=data["uncertainty_mm"])
    validate(site, survey)
    if edges:
        expected = features(site, survey)["features"][len(positions):]
        require(edges == expected, "derived-links")
    return survey


def describe(site, survey):
    validate(site, survey)
    positions = survey["positions"]
    return dict(axes=["east", "north", "up"], unit="mm", georeferenced=survey["origin"] is not None,
                placed=len(positions), unplaced=sorted(site.assets.keys() - positions.keys()),
                logical_links=sum(a in positions and b in positions for a, b, _ in site.edges),
                survey_sha256=digest(interchange(survey)), navigation=False)

def measure(site, survey, start, end):
    """Straight-line ENU point separation, not an electrical length, route or clearance."""
    validate(site, survey)
    positions = survey["positions"]
    require(code(start) in positions and code(end) in positions and start != end, "unplaced-pair")
    delta = [b-a for a, b in zip(positions[start], positions[end])]
    return dict(revision="mog.site-distance/v1", site_sha256=site.hash, survey_sha256=digest(interchange(survey)),
                start=start, end=end, delta_mm=delta, horizontal_mm=round(hypot(*delta[:2])),
                straight_mm=round(hypot(*delta)), stated_point_uncertainty_mm=survey["uncertainty_mm"],
                reference=survey["reference"], navigation=False, clearance=False)


def frame(origin):
    """Column-major ENU to WGS 84 Earth-centered Cartesian metres for 3D Tiles."""
    offset, axes = _basis(origin)
    matrix = [v for column in axes for v in (*column, 0)]
    return [*(round(v, 15) for v in matrix), *(round(v, 6) for v in offset), 1]
