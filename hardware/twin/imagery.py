"""Original indexed illustrations for a training exercise, never radiometric imagery."""
from base64 import b64encode
from functools import lru_cache
from math import isqrt

from lfe.catalog import sha
from ..values import digest

W, H = 256, 154
STOPS = ((4, 6, 42), (29, 10, 128), (99, 9, 170), (190, 24, 132),
         (246, 60, 65), (255, 142, 18), (255, 219, 37), (255, 255, 194))


@lru_cache(maxsize=2)
def _scene(defect):
    # Deterministic integer raster. Different parts have different relative intensities.
    pixels = bytearray(W * H)

    def dot(x, y, base):
        if 0 <= x < W and 0 <= y < H:
            noise = (x*13 + y*31 + x*y*19) % 5 - 2
            pixels[y*W+x] = max(0, min(255, base + noise))

    def block(x, y, width, depth, value, slope=0):
        for i in range(width):
            for j in range(depth):
                dot(x+i, y+j+slope*i//5, value - 9*j//depth + 10*(i == 0 or j == 0))

    def ellipse(x, y, w, h, value):
        for dy in range(-h, h+1):
            span = isqrt(max(0, w*w*(h*h-dy*dy))) // h
            for dx in range(-span, span+1):
                dot(x+dx, y+dy, value - dy*13//h)

    for y in range(H):
        for x in range(W):
            dot(x, y, 9 + y//5 + (10 if y > 124 and (x+y*2)%18 == 0 else 0))
    for x in range(-20, W, 48):
        block(x, 0, 3, 120, 53)
        block(x+28, 20, 2, 100, 49)
        block(x, 30, 47, 2, 71, -1)
    for y in range(4, 61, 16):
        block(0, y, 118, 2, 60, 1)
    # Plinth, tank, pipe and cooling fins, viewed obliquely.
    block(31, 116, 65, 13, 69, 2)
    block(96, 141, 137, 12, 69, -1)
    block(206, 43, 6, 76, 78)
    block(142, 32, 73, 21, 85, 1)
    ellipse(216, 56, 12, 14, 91)
    block(32, 53, 60, 65, 108, 2)
    for x in range(32, 92, 6):
        block(x, 58+(x-32)*2//5, 4, 55, 68+(x-32), 2)
    block(92, 77, 108, 59, 147, -1)
    for x in range(97, 199, 5):
        block(x, 81-(x-92)//5, 3, 53, 182-(x-97)//2, -1)
    for x in range(108):
        block(32+x, 53-x//5, 60, 2, 145+x//3, 2)
    for i in range(3):
        x, y = 83+i*34, 59-i*6
        ellipse(x, y, 15, 6, 200)
        block(x-5, y-39, 11, 38, 133)
        for ring in range(8):
            ellipse(x, y-7-ring*4, 10, 2, 181-9*ring)
        block(x-3, y-46, 7, 9, 101)
    if defect:
        # A synthetic area of relative contrast with a chipped silhouette.
        for y in range(5, 114):
            for x in range(57, 175):
                d2 = (x-116)**2 + (y-53)**2
                i = y*W+x
                dot(x, y, pixels[i] + 122*330//(330+d2))
        for t in range(13):
            block(122 - t//3 + (t//4)%2*3, 27+t, 3, 1, 65)
    return bytes(pixels)


def capture(site, plan, sample, job, when):
    defect = plan["scene"] == "chipped-insulator"
    raw = _scene(defect)
    frame = dict(revision="mog.training-image/v1", synthetic=True, camera=plan["payload"],
                 vehicle=plan["vehicle"], target=plan["target"], point=plan["point"],
                 at=when, site_sha256=site.hash, sample_sha256=sample["sample_sha256"],
                 job=job, encoding="gray8", width=W, height=H, unit="relative-intensity",
                 example="chipped-insulator" if defect else "reference-transformer",
                 pixels_sha256=sha(raw))
    return dict(frame, sha256=digest(frame))


def attachment(frame):
    raw = _scene(frame["example"] == "chipped-insulator")
    return dict(frame, pixels=b64encode(raw).decode("ascii"), palette=STOPS)
