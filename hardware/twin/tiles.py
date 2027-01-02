"""Single-tile GIS handoff. Fixed member names, uncompressed ZIP, no remote resources.

Markers are diagram symbols in a WGS 84 local tangent frame. A glTF consumer
applies its y-up to z-up transform before 3D Tiles rotates ENU into ECEF.
"""
from base64 import b64encode
from io import BytesIO
from struct import pack, unpack
from zipfile import ZipFile, ZipInfo

from lfe.catalog import encode, require, sha
from ..catalog import FAMILIES
from ..values import digest, interchange
from . import spatial

REVISION = "mog.facility-tile/v1"
LIMIT = 512 * 1024
PALETTE = {"supply": [1, .63, .13], "network": [.02, .87, .86], "facility": [.41, .55, 1],
           "robotics": [.91, .31, .93], "edge": [.38, .91, .33]}


def _marker():
    rim = ((.5, 0, 0), (0, 0, -.5), (-.5, 0, 0), (0, 0, .5))
    for i, a in enumerate(rim):
        b = rim[(i+1) % 4]
        yield from ((0, .5, 0), a, b, (0, -.5, 0), b, a)


def _glb(site, points, lines):
    binary = bytearray()
    nodes, views, accessors, materials, meshes = [], [], [], [], []

    def positions(vertices):
        values = [axis for point in vertices for axis in point]
        block = pack("<"+"f"*len(values), *values)
        floats = unpack("<"+"f"*len(values), block)
        bounds = [floats[i::3] for i in range(3)]
        views.append(dict(buffer=0, byteOffset=len(binary), byteLength=len(block), target=34962))
        binary.extend(block)
        accessors.append(dict(bufferView=len(views)-1, count=len(values)//3, type="VEC3",
                              componentType=5126, min=list(map(min, bounds)), max=list(map(max, bounds))))
        return len(accessors)-1

    def mesh(label, color, index, mode):
        surface = dict(baseColorFactor=[*color, 1], metallicFactor=0, roughnessFactor=1)
        materials.append(dict(pbrMetallicRoughness=surface, emissiveFactor=[c*.4 for c in color],
                              doubleSided=True))
        prim = dict(attributes=dict(POSITION=index), mode=mode, material=len(materials)-1)
        meshes.append(dict(name=label, primitives=[prim]))
        return len(meshes)-1

    glyph, domains = positions(_marker()), {}
    for key, xyz in points.items():
        kind = site.assets[key]["kind"]
        domain = FAMILIES[kind]["domain"]
        if domain not in domains:
            domains[domain] = mesh(domain, PALETTE.get(domain, [.72, .78, .87]), glyph, 4)
        nodes.append(dict(name=key, translation=xyz, mesh=domains[domain],
                          extras=dict(asset=key, kind=kind, symbolic=True)))
    if lines:
        index = positions(points[key] for a, b, _ in lines for key in (a, b))
        nodes.append(dict(name="Logical links", mesh=mesh("links", [.4, .65, .8], index, 1),
                          extras=dict(logical=True)))
    model = dict(asset=dict(version="2.0", generator="MOG"), scene=0,
                 scenes=[dict(nodes=list(range(len(nodes))))], nodes=nodes, meshes=meshes,
                 buffers=[dict(byteLength=len(binary))], bufferViews=views,
                 accessors=accessors, materials=materials)
    data = encode(interchange(model))
    data += b" " * (-len(data) % 4)
    header = pack("<4sII", b"glTF", 2, 28 + len(data) + len(binary))
    return header + pack("<I4s", len(data), b"JSON") + data + pack("<I4s", len(binary), b"BIN\0") + binary


def package(f):
    site, survey = f.site, f.doc["survey"]
    geo = spatial.features(site, survey)
    require(geo is not None, "origin-required")
    points = {}
    for key, (east, north, up) in sorted(survey["positions"].items()):
        points[key] = [east/1000, up/1000, -north/1000]
    lines = sorted((a, b, k) for a, b, k in site.edges if a in points and b in points and points[a] != points[b])
    transform = spatial.frame(survey["origin"])
    # True ENU bounds, expanded by the half-metre glyph plus a floating-point margin.
    axes = list(zip(*survey["positions"].values()))
    center = [(min(a)+max(a))/2000 for a in axes]
    x, y, z = [(max(a)-min(a))/2000 + .51 for a in axes]
    box = [*center, x,0,0, 0,y,0, 0,0,z]
    root = dict(boundingVolume=dict(box=box), geometricError=0, refine="REPLACE",
                transform=transform, content=dict(uri="site.glb"))
    tiles = dict(asset=dict(version="1.1"), geometricError=0, root=root)
    files = {"tileset.json": encode(interchange(tiles)), "site.glb": _glb(site, points, lines),
             "site.geojson": encode(interchange(geo))}
    receipt = dict(revision=REVISION, basis=f.head, site_sha256=site.hash, survey_sha256=digest(interchange(survey)),
                   lane=site.lane, placed=len(points), logical_links=len(lines),
                   unplaced=sorted(site.assets.keys()-points.keys()), symbolic=True, operational_authority=False,
                   navigation=False, clearance=False, files={k:sha(v) for k,v in files.items()})
    files["receipt.json"] = encode(receipt)
    out = BytesIO()
    with ZipFile(out, "w", allowZip64=False) as archive:
        for name, data in files.items():
            member = ZipInfo(name)
            member.create_system = 3
            member.external_attr = 0o100600 << 16
            archive.writestr(member, data)
    result = out.getvalue()
    require(len(result) <= LIMIT, "tile-size")
    return result


def envelope(f):
    content = package(f)
    return dict(revision=REVISION, basis=f.head, operational_authority=False, sha256=sha(content),
                archive=b64encode(content).decode("ascii"))
