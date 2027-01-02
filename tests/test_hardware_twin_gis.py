"""Check geographic transforms, tile matrix conventions and finite scene contents."""
from io import BytesIO
import math
import struct
import unittest
from zipfile import ZipFile, ZIP_STORED

from hardware.twin import examples, model, spatial, tiles
from lfe.catalog import decode, encode, sha


def location(v):
    e, n, u = v
    return [e/1000, u/1000, -n/1000]


class Geography(unittest.TestCase):
    def test_independent_topocentric_vector(self):
        # PROJ topocentric conversion, cartesian pipeline example (displayed precision).
        # Far outside the export envelope. Only evaluate the frame math here.
        origin = [5, 55, 200]
        remote = [2.12955, 53.80939444, 73]
        matrix = spatial.frame(origin)
        ecef = spatial.frame(remote)[12:15]
        delta = [x - y for x, y in zip(ecef, matrix[12:15])]
        enu = [sum(a*b for a,b in zip(delta, matrix[i:i+3])) for i in (0, 4, 8)]
        self.assertEqual([round(a, 3) for a in enu], [-189013.869, -128642.040, -4220.171])
        with self.assertRaisesRegex(ValueError, "local-range"):
            spatial.local(origin, remote)

    def test_world_frame_and_extent(self):
        for origin in ([0, 0, 0], [133.11, -25.47, 378], [-76.52, 36.842, -100], [12.5, 81, 11]):
            a = spatial.frame(origin)
            self.assertEqual([a[k] for k in (3, 7, 11, 15)], [0, 0, 0, 1])
            for i in range(3):
                c = a[i*4:i*4+3]
                self.assertAlmostEqual(math.hypot(*c), 1)
                for j in range(i):
                    self.assertAlmostEqual(sum(x*y for x,y in zip(c,a[j*4:j*4+3])), 0)
            for mm in ([-1999001, 1999999, -299011], [189003, 255567, 98706], [0,0,0]):
                xyz = spatial.geographic(origin, mm)
                self.assertEqual(spatial.local(origin, xyz), mm)
                x,y,z = location(mm)
                world = [sum(a[i+4*k]*v for k,v in enumerate([x,-z,y,1])) for i in range(3)]
                for m,n in zip(world, spatial.frame(xyz)[12:15]):
                    self.assertAlmostEqual(m,n,delta=.0001)

    def inspect(self, f):
        archive = tiles.package(f)
        self.assertLessEqual(len(archive), tiles.LIMIT)
        self.assertEqual(archive, tiles.package(model.restore(decode(encode(f.record())))))
        with ZipFile(BytesIO(archive)) as z:
            self.assertIsNone(z.testzip())
            self.assertEqual(z.namelist(), ["tileset.json","site.glb","site.geojson","receipt.json"])
            for member in z.infolist():
                self.assertEqual(member.compress_type, ZIP_STORED)
                self.assertEqual(member.external_attr >> 16, 0o100600)
            receipt = decode(z.read("receipt.json"))
            self.assertFalse(receipt["navigation"] or receipt["clearance"] or receipt["operational_authority"])
            self.assertEqual(receipt["basis"], f.head)
            self.assertEqual(receipt["files"], {k:sha(z.read(k)) for k in z.namelist()[:-1]})
            self.assertEqual(receipt["unplaced"], f.view()["report"]["spatial"]["unplaced"])
            geo = decode(z.read("site.geojson"))
            self.assertEqual(f.reframe(geo).head, f.head)
            tileset = decode(z.read("tileset.json"))
            self.assertEqual(tileset["asset"], {"version":"1.1"})
            root = tileset["root"]
            self.assertEqual(root["content"], {"uri":"site.glb"})
            self.assertEqual(root["geometricError"], 0)
            self.assertEqual(root["transform"], spatial.frame(f.doc["survey"]["origin"]))
            box = root["boundingVolume"]["box"]
            self.assertEqual(len(box), 12)
            self.assertTrue(all(box[i]>0 for i in (3,7,11)))
            data = z.read(root["content"]["uri"])
        magic, version, length, size, name = struct.unpack_from("<4sIII4s", data)
        self.assertEqual((magic,version,length,name,size%4), (b"glTF",2,len(data),b"JSON",0))
        scene = decode(data[20:20+size])
        n,label = struct.unpack_from("<I4s", data, 20+size)
        binary = data[28+size:]
        self.assertEqual((n,label,n%4), (len(binary),b"BIN\0",0))
        self.assertEqual(scene["buffers"], [{"byteLength":n}])
        self.assertNotIn("images",scene)
        self.assertEqual(scene["scenes"][0]["nodes"], list(range(len(scene["nodes"]))))
        for item in scene["accessors"]:
            view = scene["bufferViews"][item["bufferView"]]
            self.assertEqual((item["componentType"],item["type"],item["count"]*12),
                             (5126,"VEC3",view["byteLength"]))
            self.assertEqual(view["byteOffset"]%4,0)
            values=struct.unpack_from("<"+"f"*(item["count"]*3), binary, view["byteOffset"])
            for k in (0,1,2):
                self.assertEqual((min(values[k::3]),max(values[k::3])),(item["min"][k],item["max"][k]))
        marks, lines = {}, 0
        for node in scene["nodes"]:
            mesh = scene["meshes"][node["mesh"]]
            primitive, = mesh["primitives"]
            points = scene["accessors"][primitive["attributes"]["POSITION"]]
            if node["extras"].get("logical"):
                self.assertEqual(primitive["mode"],1)
                lines += points["count"]//2
                continue
            self.assertEqual((primitive["mode"],points["count"]),(4,24))
            self.assertTrue(node["extras"]["symbolic"])
            marks[node["extras"]["asset"]] = node["translation"]
            x,y,z = node["translation"]
            for i,v in enumerate([x,-z,y]):
                self.assertLessEqual(abs(v-box[i])+.5,box[3+i*4])
        self.assertEqual(marks,{k:location(v) for k,v in f.doc["survey"]["positions"].items()})
        self.assertEqual(lines,receipt["logical_links"])
        self.assertEqual(lines,sum(t["geometry"]["type"]=="LineString" for t in geo["features"]))

    def test_archive_per_facility_and_a_single_point(self):
        for key in examples.SITES:
            doc=examples.example(key)
            doc["survey"]["origin"] = [145.214, -37.111, 25.0]
            self.inspect(model.Facility(doc))
        doc["survey"]["positions"] = {"TX-01":[-1300, 2000, 3052]}
        self.inspect(model.Facility(doc))

    def test_export_never_guesses_an_origin(self):
        with self.assertRaisesRegex(ValueError, "origin-required"):
            tiles.package(model.Facility(examples.example()))
        doc=examples.example()
        doc["survey"].update(origin=[0,0,0], positions={})
        with self.assertRaisesRegex(ValueError, "no-positions"):
            tiles.package(model.Facility(doc))
