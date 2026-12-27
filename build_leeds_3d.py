"""Leeds realistic 3D. Run python build_leeds_3d.py, optionally --refresh."""

import sys, subprocess, importlib.util, os
from pathlib import Path

os.chdir(Path(__file__).resolve().parent)
if any(
    importlib.util.find_spec(p) is None
    for p in (
        "PIL",
        "geopandas",
        "shapely",
        "trimesh",
        "pyproj",
        "numpy",
        "requests",
        "scipy",
    )
):
    subprocess.check_call(
        [sys.executable, "-m", "pip", "install", "-r", "requirements.txt"]
    )
import json, gzip, time, re, math, random, csv
from collections import defaultdict, Counter
from PIL import Image, ImageDraw, ImageFilter
from scipy.ndimage import maximum_filter, gaussian_filter, map_coordinates
from tiles import surroundings, X, Y, sx, sy, left, bottom, dem, satellite
import materials
import steps

rand = random.Random(815)
import requests, numpy as np, geopandas as gp, shapely as s, trimesh as tm

rng = np.random.default_rng(815)
from shapely.ops import polygonize, unary_union
from shapely.affinity import rotate, translate
from shapely.geometry import Point, Polygon, LineString, box

os.chdir(Path(__file__).resolve().parent)
mobile = "--mobile" in sys.argv
north_shift = 278.054
cache = Path("leeds.osm.json.gz")
query = '[out:json][timeout:120][bbox:53.7883,-1.5697,53.8137,-1.5333];(way[building];rel[building];way["building:part"];way[highway];way[landuse];rel[landuse];way[leisure];rel[leisure];way[natural];rel[natural];way[waterway];way[railway=rail];way[railway=platform];);out geom;'


def fetch():
    snapshot = None
    if cache.exists():
        try:
            snapshot = json.loads(gzip.decompress(cache.read_bytes()))
            if len(snapshot["elements"]) < 8500 or "osm3s" not in snapshot:
                snapshot = None
        except (OSError, ValueError, KeyError, EOFError):
            snapshot = None
    if "--refresh" in sys.argv or not snapshot:
        for i, host in enumerate(
            [
                "overpass-api.de",
                "maps.mail.ru/osm/tools/overpass",
                "overpass.private.coffee",
            ]
            * 2
        ):
            try:
                r = requests.get(
                    "https://" + host + "/api/interpreter",
                    params={"data": query},
                    headers={"User-Agent": "Mozilla/5.0 (compatible; Google-Agent; +https://developers.google.com/crawling/docs/crawlers-fetchers/google-agent)"},
                    timeout=(15, 180),
                )
                r.raise_for_status()
                data = r.json()
                if data.get("remark") or len(data["elements"]) < 8500:
                    raise ValueError("Incomplete OSM")
                ids = {
                    "w" + str(el["id"])
                    for el in data["elements"]
                    if el["type"] == "way"
                    and el.get("tags", {}).get("step_count", "").isdigit()
                }
                if not {steps.MAIN, steps.LOWER}.issubset(ids):
                    raise ValueError("Missing stair survey. Keeping local snapshot.")
                tmp = cache.with_suffix(".tmp")
                tmp.write_bytes(gzip.compress(r.content))
                tmp.replace(cache)
                return data
            except (requests.RequestException, KeyError, ValueError) as e:
                print(e)
                time.sleep(2**i)
        print("Refresh failed, using cached extract")
    if not snapshot:
        raise RuntimeError(
            "No valid OSM snapshot. Restore leeds.osm.json.gz from the project ZIP or connect to Overpass."
        )
    return snapshot


data = fetch()


def coords(e):
    return [(p["lon"], p["lat"]) for p in e.get("geometry", []) if p]


def relation(e):
    def rings(role):
        lines = [
            coords(m) for m in e["members"] if m["role"] == role and m["type"] == "way"
        ]
        return unary_union(list(polygonize([l for l in lines if len(l) > 1])))

    return rings("outer").difference(rings("inner"))


def kind(t):
    if t.get("building", "no") not in ["no", "construction", "roof", "ruins"]:
        return "building"
    if "building:part" in t:
        return "part"
    if t.get("natural") == "water" or t.get("waterway") == "riverbank":
        return "water"
    if (
        t.get("landuse")
        in [
            "grass",
            "meadow",
            "forest",
            "recreation_ground",
            "village_green",
            "cemetery",
            "allotments",
            "flowerbed",
        ]
        or t.get("natural") in ["wood", "grassland", "scrub"]
        or t.get("leisure") in ["garden", "park", "common", "pitch"]
    ):
        return "green"
    if t.get("natural") == "tree_row":
        return "trees"
    if "highway" in t and t.get("tunnel", "no") == "no" and t.get("indoor") != "yes":
        return "road"


rows = []
seen = set()
for e in sorted(data["elements"], key=lambda x: x["type"]):
    t = e.get("tags", {})
    k = kind(t)
    if e["id"] == 27478966 and t.get("building") == "roof":
        k = "station_roof"
    elif t.get("railway") == "rail" and t.get("tunnel", "no") == "no":
        k = "rail"
    elif t.get("railway") == "platform":
        k = "platform"
    if t.get("addr:housename") == "The Triangle":
        t.update(name="The Triangle", building="dormitory")
    if not k or (e["id"], k) in seen:
        continue
    if e["type"] == "relation":
        if t.get("type") != "multipolygon":
            continue
        g = relation(e)
        if not g.is_empty:
            seen.update((m["ref"], k) for m in e["members"] if m["role"] == "outer")
    else:
        c = coords(e)
        if len(c) < 2:
            continue
        if k in ("road", "trees", "rail") and t.get("area") != "yes":
            g = LineString(c)
        elif len(c) >= 4 and c[0] == c[-1]:
            g = Polygon(c)
        else:
            continue
    if not g.is_empty:
        rows.append((k, t, e["type"][0] + str(e["id"]), g))
frame = box(-X, -Y, X, Y)
features = []
for (k, t, oid, _), g in zip(
    rows, gp.GeoSeries([r[-1] for r in rows], crs=4326).to_crs(3857)
):
    from shapely.affinity import affine_transform

    g = affine_transform(g, [sx, 0, 0, sy, -left * sx - X, -bottom * sy - Y])
    g = s.make_valid(g).intersection(frame)
    if not g.is_empty:
        features.append((k, t, oid, g))
print(Counter(r[0] for r in features))


def polygons(g):
    if g.geom_type == "Polygon":
        if g.area > 0.02:
            yield g
    elif hasattr(g, "geoms"):
        for p in g.geoms:
            yield from polygons(p)


def number(value):
    m = re.match(r"\s*(\d+(?:\.\d+)?)", str(value).replace(",", "."))
    if not m:
        return 0
    x = float(m[1])
    return x * 0.3048 if re.search("ft|feet|'", str(value)) else x


def height(t, g):
    h = number(t.get("height") or t.get("building:height"))
    if 0 < h < 300:
        return h, "height"
    n = number(t.get("building:levels"))
    if 0 < n < 80:
        return n * 3.5, "levels"
    b = t.get("building")
    base = {
        "university": 15,
        "commercial": 17,
        "office": 19,
        "apartments": 17,
        "house": 8,
        "terrace": 9,
        "retail": 11,
        "hotel": 21,
        "garage": 8,
        "industrial": 9,
    }.get(b, 10)
    return min(
        35, max(8, round(base + 4 * math.log10(max(10, g.area) / 160), 1))
    ), "estimated"


# A mesh per PBR material. Z up internally. UV V runs south to north.
elevation = dem()


def ground(x, y):
    x, y = np.broadcast_arrays(x, y)
    return map_coordinates(
        elevation,
        [(Y - y.ravel()) * 200 / Y, (X + x.ravel()) * 165 / X],
        order=1,
        mode="nearest",
    ).reshape(x.shape)


def texcoords(xy):
    return xy / [2 * X, 2 * Y] + 0.5


batches = defaultdict(list)
totals = Counter()
links = defaultdict(list)


def add(name, v, f, uv=None):
    if len(f):
        batches[name].append((v, f, uv))
        totals[name] += len(f)


quad = np.array([[0, 1, 2], [0, 2, 3]])


def quads(name, xyz, uv=None):
    v = np.asarray(xyz).reshape(-1, 3)
    add(name, v, (quad + np.arange(0, len(v), 4)[:, None, None]).reshape(-1, 3), uv)


def surface(g):
    pieces = list(polygons(s.set_precision(g, 0.01)))
    if not pieces:
        return np.empty((0, 2)), np.empty((0, 3), int)
    tri = s.get_parts(s.constrained_delaunay_triangles(pieces))
    xy = s.get_coordinates(tri).reshape(-1, 4, 2)[:, :3]
    a, b = (xy[:, i] - xy[:, 0] for i in (1, 2))
    flip = a[:, 0] * b[:, 1] < a[:, 1] * b[:, 0]
    xy[flip] = xy[flip, ::-1]
    pts, idx = np.unique(xy.reshape(-1, 2), axis=0, return_inverse=True)
    return pts, idx.reshape(-1, 3)


def lines(g):
    if g.geom_type == "LineString":
        yield g
    elif hasattr(g, "geoms"):
        for q in g.geoms:
            yield from lines(q)


widths = {
    "motorway": 10,
    "trunk": 9.5,
    "primary": 9,
    "secondary": 8,
    "tertiary": 6.5,
    "residential": 5.5,
    "service": 3.8,
    "unclassified": 5,
    "living_street": 5,
    "pedestrian": 4,
    "footway": 2.1,
    "path": 1.8,
    "cycleway": 2.5,
    "steps": 2,
    "track": 3,
    "busway": 5,
}
layers = defaultdict(list)
roads = []
walkways_raw = []
markers = []
trees = []
for k, t, oid, g in features:
    if k == "road":
        if oid in (steps.MAIN, steps.LOWER):
            continue
        h = t["highway"].split("_link")[0]
        if h not in widths or t.get("covered") == "yes":
            continue
        w = number(t.get("width"))
        if not 1 < w < 26:
            w = widths[h]
            if t.get("oneway") == "yes" and w > 5:
                w *= 0.77
            if 1 <= number(t.get("lanes")) <= 6:
                w = number(t["lanes"]) * 3.1 + 0.55
        path = h in ["footway", "pedestrian", "path", "steps", "cycleway", "track"]
        for line in lines(g):
            if not path:
                roads.append((line, w, h, t))
            elif h != "steps":
                walkways_raw.append((line, w, h))
        if "Line" in g.geom_type:
            g = g.buffer(w / 2, quad_segs=3)
        layers["Pavers" if path else "Tarmac"].append(g)
    elif k in ("green", "water", "building"):
        layers[k].append(g)
    elif k == "trees":
        markers.extend(lines(g))
street = (
    s.union_all(layers["Tarmac"], grid_size=0.02).intersection(frame).simplify(0.12)
)
paths = (
    s.union_all(layers["Pavers"], grid_size=0.02)
    .intersection(frame)
    .difference(street)
    .simplify(0.09)
)
water = s.union_all(layers["water"], grid_size=0.02)
grass = s.union_all(layers["green"], grid_size=0.02)
building = s.union_all(layers["building"], grid_size=0.02)
railways = [g for k, t, oid, g in features if k == "rail"]
railbed = s.union_all([g.buffer(1.76, quad_segs=2) for g in railways], grid_size=0.05)
obstacles = [
    railbed.buffer(1),
    building.buffer(1.2),
    street.buffer(0.8),
    paths.buffer(0.15),
    water,
]
for a in obstacles:
    s.prepare(a)
# Candidate trees from local CHM maxima, OSM tree rows and green spaces.
candidates = []
can = Path("cache/canopy.png")
if not can.exists():
    try:
        import canopy

        canopy.download()
    except Exception as exc:
        print("CHM unavailable, using OSM", exc)
if can.exists():
    ch = np.array(Image.open(can), dtype="float32")
    smooth = gaussian_filter(ch, 1.4)
    peak = (maximum_filter(smooth, 9) == smooth) & (smooth > 3.2)
    py, px = np.where(peak)
    for i, j in zip(py, px):
        candidates.append(
            (
                float(ch[i, j]),
                (j + 0.5) * 2 * X / ch.shape[1] - X,
                Y - (i + 0.5) * 2 * Y / ch.shape[0],
            )
        )
candidates.sort(reverse=True)
for line in markers:
    for u in np.arange(2, line.length, 7):
        p = line.interpolate(u)
        candidates.append((rand.uniform(5, 10), p.x, p.y))
for p in polygons(grass):
    l, b, r, t = p.bounds
    for _ in range(min(2000, int((r - l) * (t - b) / 390))):
        x, y = rand.uniform(l, r), rand.uniform(b, t)
        if p.contains(Point(x, y)):
            candidates.append((rand.uniform(4, 11), x, y))
for line, w, h, t in roads:
    if h not in ("residential", "secondary", "primary", "tertiary", "unclassified"):
        continue
    for sign in [-1, 1]:
        side = line.offset_curve(sign * (w / 2 + 2.4))
        for dist in np.arange(9, side.length, rand.uniform(19, 37)):
            if rand.random() < 0.38:
                p = side.interpolate(dist)
                candidates.append((rand.uniform(4, 9), p.x, p.y))
grid = defaultdict(list)
for h, x, y in candidates:
    if (
        h < 2
        or abs(x) > X - 2
        or abs(y) > Y - 2
        or any(s.contains_xy(a, x, y) for a in obstacles)
    ):
        continue
    cell = (int(x // 10), int(y // 10))
    r = min(6, h * 0.34) * rand.uniform(0.8, 1.2)
    if any(
        (x - u) ** 2 + (y - v) ** 2 < (0.74 * (r + rad)) ** 2
        for i in range(-1, 2)
        for j in range(-1, 2)
        for u, v, rad in grid[(cell[0] + i, cell[1] + j)]
    ):
        continue
    grid[cell].append((x, y, r))
    trees.append((x, y, h, r))
print(len(trees), "trees")
maps = materials.make()
sat, credit = satellite()
W, H = sat.size


def pix(x, y):
    return ((x + X) * W / (2 * X), (Y - y) * H / (2 * Y))


def paint(im, g, value, inside=0):
    d = ImageDraw.Draw(im)
    for p in polygons(g):
        d.polygon([pix(x, y) for x, y in p.exterior.coords], fill=value)
        for ring in p.interiors:
            d.polygon([pix(x, y) for x, y in ring.coords], fill=inside)


# Bake local contrast, paving, kerbs, parks, and contact shadows into albedo.
def albedo():
    hi_res_sat = credit.startswith("Esri")
    sat_sharp = (
        sat.filter(ImageFilter.UnsharpMask(radius=1.3, percent=130, threshold=3))
        if hi_res_sat
        else sat
    )
    base = np.asarray(sat_sharp, dtype="float32")
    if credit.startswith(("EOx", "OSM")):
        base = base * 0.59 + [53, 51, 48]

    def overlay(g, c, opacity):
        mask = Image.new("L", sat.size)
        paint(mask, g, round(255 * opacity))
        v = np.array(mask, dtype="float32")[:, :, None] / 255
        base[:] *= 1 - v
        base[:] += v * np.array(c, dtype="float32")

    overlay(grass, (102, 126, 64), 0.46 if hi_res_sat else 0.68)
    overlay(water, (38, 76, 84), 0.86 if hi_res_sat else 0.92)
    overlay(street.buffer(1.9, quad_segs=2), (148, 143, 133), 0.64 if hi_res_sat else 0.72)
    overlay(street.buffer(0.35, quad_segs=2), (196, 188, 166), 0.86 if hi_res_sat else 0.9)
    overlay(street, (78, 80, 81), 0.88 if hi_res_sat else 1)
    overlay(paths, (152, 145, 132), 0.76 if hi_res_sat else 0.84)
    overlay(railbed, (82, 74, 68), 0.86 if hi_res_sat else 0.94)
    if mobile:
        # Pre-baked directional shadows avoid a second render pass on mobile GPUs.
        shade = Image.new("L", sat.size)
        for k, t, oid, g in features:
            if k != "building" or g.area < 3:
                continue
            h = height(t, g)[0]
            shifted = translate(g, xoff=0.6 * h, yoff=0.35 * h)
            paint(shade, shifted, 87)
        d = ImageDraw.Draw(shade)
        for x, y, h, r in trees:
            d.ellipse(
                [
                    pix(x + 0.42 * h - r, y + 0.22 * h + r),
                    pix(x + 0.42 * h + r, y + 0.22 * h - r),
                ],
                fill=76,
            )
        base[:] *= (
            1
            - np.asarray(shade.filter(ImageFilter.GaussianBlur(1.4)), dtype="float32")[
                :, :, None
            ]
            / 255
        )
    shadow = Image.new("L", sat.size)
    paint(shadow, building, 208)
    d = ImageDraw.Draw(shadow)
    for x, y, h, r in trees:
        d.ellipse([pix(x - r, y + r), pix(x + r, y - r)], fill=155)
    for scale, strength in [(4, 0.46), (17, 0.3)]:
        base[:] *= 1 - np.array(
            shadow.filter(ImageFilter.GaussianBlur(scale)), dtype="float32"
        )[:, :, None] * (strength / 255)
    img = materials.grain(
        Image.fromarray(base.clip(0, 255).astype("uint8")),
        3 if hi_res_sat else 9,
    )
    img = img.resize((3072, 3072) if mobile else (4096, 4096), 3)
    img.format = "JPEG"
    return img


maps["Earth"] = albedo()
# 5 metre terrain matching the DEM interpolator.
terrain = elevation[::4, ::3] if mobile else elevation
ny, nx = terrain.shape
xx, yy = np.meshgrid(np.linspace(-X, X, nx), np.linspace(Y, -Y, ny))
pts = np.c_[xx.ravel(), yy.ravel()]
idx = np.arange(xx.size).reshape(xx.shape)[:-1, :-1].ravel()
f = (np.array([[0, nx, nx + 1], [0, nx + 1, 1]]) + idx[:, None, None]).reshape(-1, 3)
add("Earth", np.c_[pts, terrain.ravel()], f, texcoords(pts))
# Drape strips over relief. Densify edges before triangulation so seams stay close to grade.
for name, geom, z in [
    ("Tarmac", street, 0.15),
    ("Pavers", paths, 0.115),
    ("Canal", water, 0.08),
]:
    if mobile and name == "Pavers":
        continue
    if mobile:
        geom = geom.simplify(0.47)
        z = 0.24
    pts, f = surface(s.segmentize(geom, 16 if mobile else 7))
    if len(f) == 0:
        continue
    v = np.c_[pts, ground(*pts.T) + z]
    add(name, v, f, pts / 7 if name != "Canal" else None)
    if mobile:
        continue
    edges = np.stack([f, np.roll(f, -1, axis=1)], axis=2).reshape(-1, 2)
    _, first, count = np.unique(
        np.sort(edges, axis=1), axis=0, return_index=True, return_counts=True
    )
    i, j = edges[first[count == 1]].T
    quads(
        "Kerb", np.stack([v[i] - [0, 0, 0.32], v[j] - [0, 0, 0.32], v[j], v[i]], axis=1)
    )
# Lane lines, zebra markings and small kerbside vehicles.
cars = []
for line, w, h, t in roads:
    if line.length < 7 or w < 5:
        continue
    if w >= 6 and h not in ("residential", "service", "living_street"):
        dist = np.arange(2, line.length - 2, 9 if mobile else 6)
        ab = np.array(
            [
                s.get_coordinates(s.line_interpolate_point(line, dist + offset))
                for offset in (0, 2.35)
            ]
        )
        a, b = ab
        delta = b - a
        ortho = (
            delta[:, ::-1]
            * [-1, 1]
            / np.maximum(0.1, np.linalg.norm(delta, axis=1)[:, None])
        )
        side = ortho * 0.089
        xy = np.stack((a - side, b - side, b + side, a + side), axis=1).reshape(-1, 2)
        quads("Paint", np.c_[xy, ground(*xy.T) + (0.335 if mobile else 0.215)])
    if mobile or h in ("motorway", "trunk") or w < 5.4:
        continue
    for u in np.arange(rand.uniform(4, 22), line.length - 4, rand.uniform(10, 24)):
        if rand.random() < 0.62:
            p = line.interpolate(u)
            n = line.interpolate(u + 1)
            ang = math.atan2(n.y - p.y, n.x - p.x)
            d = (w * 0.5 - 1.25) * rand.choice([-1, 1])
            x = p.x - math.sin(ang) * d
            y = p.y + math.cos(ang) * d
            if (
                abs(x) < X - 2
                and abs(y) < Y - 2
                and not s.contains_xy(obstacles[1], x, y)
            ):
                cars.append((x, y, ang))

# Detail geometry. Mesh templates keep small repetitive elements inexpensive.
palette = {
    "Canal": "445e60",
    "Paint": "d7d1b4",
    "Kerb": "92897a",
    "Bark": "534134",
    "Ridge": "504b46",
    "Flashing": "a7a091",
    "Charcoal": "36383a",
    "Metal": "969993",
    "Cooling": "6c6c64",
    "Patina": "4c766a",
    "Clock": "252727",
    "Dial": "e4dcc4",
    "Gold": "c49950",
    "Van": "dadad3",
    "Blue": "314964",
    "Red": "904236",
    "Green": "506865",
    "Silver": "8e9393",
    "Sky": "465766",
    "Light": "ebd4ac",
    "Tile": "835548",
}


def axis(angle):
    c, sn = math.cos(angle), math.sin(angle)
    return np.array([[c, sn], [-sn, c]])


CUBE = tm.creation.box()


def block(x, y, w, d, z0, z1, name, angle=0):
    v = CUBE.vertices * [w, d, z1 - z0]
    if angle:
        v[:, :2] = v[:, :2] @ axis(angle)
    v += [x, y, (z1 + z0) / 2]
    if name in ("Ashlar", "Stonework"):
        sides = np.asarray(CUBE.faces).reshape(-1)
        triangles = v[sides]
        norm = np.abs(CUBE.face_normals).repeat(3, axis=0)
        u = triangles[:, 1] * norm[:, 0] + triangles[:, 0] * (1 - norm[:, 0])
        vv = triangles[:, 1] * norm[:, 2] + triangles[:, 2] * (1 - norm[:, 2])
        add(name, triangles, np.arange(len(sides)).reshape(-1, 3), np.c_[u, vv] / 14)
    else:
        add(name, v, CUBE.faces)


for x, y, ang in cars:
    if any(
        (x - u) ** 2 + (y - v) ** 2 < 65
        for u, v in [
            (-37.5, 468 + north_shift),
            (134, -436.5 + north_shift),
            (281, -435.3 + north_shift),
        ]
    ):
        continue
    z = float(ground(x, y)) + 0.32
    body = rand.choice(
        [
            "Van",
            "Charcoal",
            "Red",
            "Silver",
            "Silver",
            "Van",
            "Green",
            "Blue",
            "Charcoal",
        ]
    )
    block(x, y, 4.13, 1.79, z, z + 0.75, body, ang)
    block(x, y, 2.57, 1.65, z + 0.75, z + 1.29, "Sky", ang)
    block(x, y, 2.28, 1.66, z + 1.29, z + 1.36, body, ang)
    for side in [-1, 1]:
        u, v = np.array([x, y]) + [0, 0.888 * side] @ axis(ang)
        block(u, v, 0.14, 0.08, z + 0.72, z + 1.3, body, ang)
        for dx in [-1.24, 1.24]:
            u, v = np.array([x, y]) + [dx, 0.795 * side] @ axis(ang)
            block(u, v, 0.64, 0.26, z - 0.17, z + 0.4, "Clock", ang)
        u, v = np.array([x, y]) + [2.07, 0.58 * side] @ axis(ang)
        block(u, v, 0.07, 0.44, z + 0.37, z + 0.59, "Light", ang)


def roundpart(x, y, z, r1, r2, h, name, n=16):
    a = np.arange(n) * 2 * math.pi / n
    xy = np.c_[np.cos(a), np.sin(a)]
    i = np.arange(n)
    j = (i + 1) % n
    v = np.vstack(
        [np.c_[xy * r1, np.zeros(n)], np.c_[xy * r2, np.full(n, h)], [[0, 0, h]]]
    ) + [x, y, z]
    f = np.vstack(
        [np.c_[i, j, j + n], np.c_[i, j + n, i + n], np.c_[i + n, j + n, i * 0 + 2 * n]]
    )
    add(name, v, f)


# Lighting columns, curb paint and intermittent lane crossings.
for line, w, h, t in [] if mobile else roads:
    if (
        h
        not in (
            "primary",
            "secondary",
            "tertiary",
            "trunk",
            "unclassified",
            "residential",
        )
        or line.length < 12
    ):
        continue
    for j, dist in enumerate(np.arange(8, line.length - 3, 29)):
        p = line.interpolate(dist)
        n = line.interpolate(dist + 1)
        tangent = math.atan2(n.y - p.y, n.x - p.x)
        direction = 1 if j % 2 else -1
        ax = axis(tangent)
        inside = -ax[1] * direction
        x, y = np.array([p.x, p.y]) - inside * (w * 0.5 + 0.83)
        if abs(x) > X or abs(y) > Y or s.contains_xy(obstacles[1], x, y):
            continue
        z = float(ground(x, y))
        H0 = 6.1 if h == "residential" else 8.3
        if not mobile:
            roundpart(x, y, z - 0.2, 0.14, 0.08, H0, "Charcoal", 6)
        u, v = np.array([x, y]) + inside * 0.72
        block(u, v, 0.12, 1.62, z + H0 - 0.24, z + H0 - 0.12, "Charcoal", tangent)
        u, v = np.array([x, y]) + inside * 1.5
        block(u, v, 0.44, 0.89, z + H0 - 0.29, z + H0 - 0.09, "Silver", tangent)
    if (
        t.get("name")
        in (
            "Woodhouse Lane",
            "The Headrow",
            "Albion Street",
            "Cookridge Street",
            "Calverley Street",
        )
        and line.length > 38
    ):
        for sign in [-1, 1]:
            strip = line.offset_curve(sign * (w * 0.5 - 0.3))
            for curve in lines(s.segmentize(strip, 3)):
                xy = np.array(curve.coords)
                dxy = np.diff(xy, axis=0)
                perp = (
                    dxy[:, ::-1]
                    * [-1, 1]
                    * 0.057
                    / np.maximum(0.01, np.linalg.norm(dxy, axis=1)[:, None])
                )
                px = np.stack(
                    [xy[:-1] - perp, xy[1:] - perp, xy[1:] + perp, xy[:-1] + perp],
                    axis=1,
                ).reshape(-1, 2)
                quads("Gold", np.c_[px, ground(*px.T) + 0.214])
        p = line.interpolate(6)
        n = line.interpolate(7)
        ax = axis(math.atan2(n.y - p.y, n.x - p.x))
        for off in np.arange(-w * 0.5 + 0.9, w * 0.5 - 0.5, 0.96):
            xy = (
                np.array([p.x, p.y])
                + (
                    np.array(
                        [[-1.45, -0.22], [1.45, -0.22], [1.45, 0.22], [-1.45, 0.22]]
                    )
                    + [0, off]
                )
                @ ax
            )
            quads("Paint", np.c_[xy, ground(*xy.T) + 0.225])
# Static street props, positioned along mapped road tangents.
palette.update(Bus="237970", Cream="ece8dc", GlassBand="263842")


def bus(x, y, ang):
    z = float(ground(x, y)) + 0.19
    ax = axis(ang)

    def localbox(dx, dy, w, d, a, b, key):
        u, v = np.array([x, y]) + [dx, dy] @ ax
        block(u, v, w, d, z + a, z + b, key, ang)

    localbox(0, 0, 10.82, 2.46, 0.23, 4.11, "Bus")
    localbox(0, 0, 10.7, 2.5, 2.12, 2.56, "Cream")
    localbox(0, 0, 10.79, 2.43, 4.11, 4.24, "Cream")
    for dx in (-3.32, 3.51):
        for sign in (-1, 1):
            for radius, off, color in [(0.52, 1.2, "Clock"), (0.28, 1.29, "Metal")]:
                u, v = np.array([x, y]) + [dx, sign * off] @ ax
                tire = tm.creation.cylinder(radius, 0.18, sections=12)
                tire.apply_transform(
                    tm.transformations.rotation_matrix(math.pi / 2, [*ax[0], 0])
                )
                add(color, tire.vertices + [u, v, z + 0.52], tire.faces)
    for h0 in (1.07, 2.77):
        for dx in (-5.42, 5.42):
            localbox(dx, 0, 0.06, 2.3, h0 - 0.13, h0 + 1.17, "GlassBand")
        for side in (-1, 1):
            for j in range(8):
                localbox(
                    1.32 * j - 4.62, 1.24 * side, 1.23, 0.06, h0, h0 + 1.13, "GlassBand"
                )
    for side in (-1, 1):
        localbox(5.43, 0.9 * side, 0.08, 0.34, 0.46, 0.7, "Light")
    localbox(5.43, 0, 0.1, 1.69, 2.19, 2.57, "Clock")
    localbox(5.5, 0, 0.06, 1.12, 2.34, 2.42, "Gold")
    for dx in (-2.8, 1.2):
        localbox(dx, 0, 2.25, 1.38, 4.23, 4.39, "Metal")


bus(-37.5, 468 + north_shift, 1.81)
bus(134, -436.5 + north_shift, 3.13)
bus(281, -435.3 + north_shift, -0.025)
# Tree crowns from noisy overlapping ellipsoids with baked vertex colour.
ico = tm.creation.icosphere(subdivisions=0)
leafcolors = []
field = np.zeros((512, 512))
for sz, amp in [(20, 16), (50, 22), (120, 28), (240, 24)]:
    field += np.asarray(
        Image.fromarray(rng.normal(0, amp, (sz, sz)).astype("float32")).resize(
            (512, 512), 3
        )
    )
maps["Foliage"] = Image.fromarray((field + 193).clip(70, 255).astype("uint8")).convert(
    "RGB"
)
maps["Foliage"].save("textures/Foliage.png")
for x, y, h, r in trees:
    z = float(ground(x, y))
    close_up = (x + 789) ** 2 + (y - 121) ** 2 < 52**2
    low_tree = mobile and not close_up
    if not low_tree:
        roundpart(
            x,
            y,
            z - 0.42,
            0.13 + h * 0.011,
            0.11,
            h * 0.74,
            "Bark",
            6 if close_up else 5,
        )
    hue = rand.choice(
        [
            [64, 94, 43],
            [86, 104, 46],
            [45, 77, 43],
            [57, 87, 38],
            [97, 117, 57],
            [77, 97, 50],
            [55, 78, 48],
        ]
    )
    for j in range(6 if close_up else (1 if mobile else (4 if h > 8 else 2))):
        a = j * 2.094 + x
        scale = 1 if not j else 0.66
        ofs = 0 if not j else r * 0.62
        v = ico.vertices * rng.uniform(0.84, 1.19, (12, 1))
        p = v * [
            r * scale,
            r * scale,
            h
            * (0.55 if low_tree else (0.32 if close_up else (0.37 if not j else 0.26))),
        ]
        p += [
            x + ofs * math.cos(a),
            y + ofs * math.sin(a),
            z
            + h
            * (
                0.45
                if low_tree
                else (
                    0.74 + 0.09 * math.cos(j * 1.4)
                    if close_up
                    else (0.64 if not j else rand.uniform(0.46, 0.73))
                )
            ),
        ]
        light = (0.98 + v[:, 2] * 0.48 + rng.uniform(-0.12, 0.14, 12))[:, None]
        leafcolors.append(np.clip(light * hue * 1.24, 0, 255).astype("uint8"))
        tuv = (p[:, :2] + p[:, 2:] * [0.57, -0.83]) / 8
        if close_up:
            tuv = np.c_[p[:, 0] * 0.55 - p[:, 1] * 0.84, p[:, 2]] / 2
        add("Foliage", p, ico.faces, tuv)


def oriented(p):
    c = np.array(p.minimum_rotated_rectangle.exterior.coords)
    sides = np.diff(c, axis=0)
    u = sides[np.argmax(np.linalg.norm(sides, axis=1))]
    return math.atan2(u[1], u[0])


def structure(p, style, z, h, roof, pitched=False, detail=True, min_h=0.0, roof_h=0.0):
    # Split the roof along its principal ridge, including wall end triangles.
    p = s.orient_polygons(p)
    a = oriented(p)
    rot = axis(a)
    centre = np.array(p.centroid.coords[0])
    ext = np.array(p.exterior.coords)
    uv = (ext - centre) @ rot.T
    mid = (uv[:, 1].min() + uv[:, 1].max()) / 2
    radius = np.ptp(uv[:, 1]) / 2
    eff_h = max(1.5, h - min_h)
    rise = min(roof_h if roof_h > 0.3 else eff_h * 0.32, 4.5, radius * 0.72) if pitched else 0
    top = z + h

    def lid(xy):
        return top - rise * np.minimum(
            1, abs(((xy - centre) @ rot.T)[:, 1] - mid) / max(0.1, radius)
        )

    parts = [p]
    if rise:
        from shapely.ops import split

        span = np.array([[-400, mid], [400, mid]]) @ rot + centre
        parts = list(polygons(split(p, LineString(span))))
    for section in parts:
        xy, f = surface(section)
        if len(f):
            coords = (xy - centre) @ rot.T
            add(roof, np.c_[xy, lid(xy)], f, coords / (10 if pitched else 21))
    xy, f = surface(p)
    if not len(f):
        return
    plinth = (z + min_h) if min_h > 0.2 else min(float(ground(*ext.T).min()) - 0.36, z - 0.35)
    if not mobile:
        add("Ridge", np.c_[xy, np.full(len(xy), plinth)], f[:, ::-1])
    floors = max(1, round((eff_h - rise) / 3.45))
    if style in ("Terrace", "Row"):
        floors = max(2, 2 * round((eff_h - rise) / 6.8))
    for ring in [p.exterior, *p.interiors]:
        coords = np.array(ring.coords)
        if rise:
            d = ((coords - centre) @ rot.T)[:, 1] - mid
            cut = d[1:] * d[:-1] < 0
            section = []
            for j, pt in enumerate(coords[:-1]):
                section.append(pt)
                if cut[j]:
                    section.append(pt + (coords[j + 1] - pt) * d[j] / (d[j] - d[j + 1]))
            coords = np.vstack([section, coords[0]])
        start, end = coords[:-1], coords[1:]
        length = np.linalg.norm(end - start, axis=1)
        base = np.full(len(length), plinth)
        low = np.c_[start, base]
        high = np.c_[end, base]
        edge0 = np.c_[start, lid(start)]
        edge1 = np.c_[end, lid(end)]
        walls = np.stack([low, high, edge1, edge0], axis=1)
        bay = 2.7 if style in ("Terrace", "Row") else 3.18
        bays = np.where(
            length < 1.75, length / bay, np.maximum(1, np.round(length / bay))
        )
        u = np.c_[length * 0, bays, bays, length * 0] / 4 + rand.randrange(4) * 0.25
        v = (walls[:, :, 2] - (z + min_h)) * (floors / max(0.1, eff_h - rise) / 4)
        if rise:
            v[:, 2:] = floors / 4
        quads(style, walls, np.stack([u, v], axis=2).reshape(-1, 2))
        if detail:
            outward = (
                (end - start)[:, ::-1] * [1, -1] / np.maximum(length[:, None], 0.001)
            )
            lip = np.c_[outward * 0.13, np.zeros(len(length))]
            a1, b1 = edge0 + lip, edge1 + lip
            quads(
                "Ridge", np.stack([a1 - [0, 0, 0.3], b1 - [0, 0, 0.3], b1, a1], axis=1)
            )
            quads("Flashing", np.stack([a1, b1, edge1, edge0], axis=1))
            if not rise:
                inner = np.c_[outward * 0.32, np.zeros(len(length))]
                quads(
                    "Flashing",
                    np.stack(
                        [
                            edge0,
                            edge1,
                            edge1 - inner + [0, 0, 0.16],
                            edge0 - inner + [0, 0, 0.16],
                        ],
                        axis=1,
                    ),
                )
    if not detail:
        return
    if rise:
        for section in lines(p.intersection(LineString(span))):
            if section.length < 1:
                continue
            v = section.centroid
            block(v.x, v.y, section.length, 0.26, top - 0.06, top + 0.14, "Ridge", a)
            if section.length > 4:
                point = section.interpolate(min(section.length * 0.25, 1.5))
                block(point.x, point.y, 0.85, 0.69, top - 0.55, top + 1.15, "Tile", a)
                block(
                    point.x, point.y, 0.97, 0.78, top + 1.15, top + 1.3, "Flashing", a
                )
        return
    if p.area < 130:
        return
    # Long flat roofs: oriented skylight strips, panel banks and screening.
    safe = p.buffer(-2.8)
    if safe.is_empty:
        return
    if p.area > 720:
        rp = safe.representative_point()
        centre = np.array([rp.x, rp.y])
        oriented_room = rotate(
            box(rp.x - 7, rp.y - 3.5, rp.x + 7, rp.y + 3.5), a, use_radians=True
        )
        if p.contains(oriented_room):
            if style in ("Curtain", "Steel", "Campus", "Mill"):
                block(*centre, 13.5, 6.8, top, top + 0.39, "Charcoal", a)
                for u in (-5.5, -3.3, -1.1, 1.1, 3.3, 5.5):
                    for v in (-2.18, 0, 2.18):
                        pt = centre + [u, v] @ rot
                        block(*pt, 2.12, 2.04, top + 0.4, top + 0.57, "Blue", a)
            else:
                block(*centre, 13.8, 5, top, top + 1.4, "Flashing", a)
                block(*centre, 14, 5.2, top + 1.4, top + 1.63, "Charcoal", a)
                for u in range(-6, 7, 2):
                    pt = centre + [u, 0] @ rot
                    block(*pt, 1.88, 4.7, top + 1.63, top + 1.74, "Sky", a)
    l, b, r, t = safe.bounds
    for _ in range(min(8, 1 + int(p.area / 400))):
        x, y = rand.uniform(l, r), rand.uniform(b, t)
        if not safe.contains(Point(x, y)):
            continue
        size = rand.uniform(1.7, 4.2)
        block(x, y, size, 1.84, top, top + 1, "Cooling", a)
        block(x, y, size + 0.18, 2, top + 1, top + 1.15, "Metal", a)
        roundpart(x, y, top + 1.15, 0.66, 0.66, 0.12, "Charcoal", 10)
        roundpart(x, y, top + 1.27, 0.18, 0.18, 0.08, "Silver", 8)


def clock(x, y, z, r, offset):
    for j in range(4):
        a = j * math.pi / 2
        cs, sn = math.cos(a), math.sin(a)
        for radius, d, m in [(r, offset, "Clock"), (0.89 * r, offset + 0.11, "Dial")]:
            mesh = tm.creation.cylinder(radius, 0.13, sections=48)
            mesh.apply_transform(
                tm.transformations.rotation_matrix(math.pi / 2, [-sn, cs, 0])
            )
            add(m, mesh.vertices + [x + cs * d, y + sn * d, z], mesh.faces)
        for i in range(12):
            theta = math.pi * i / 6
            d = offset + 0.19
            side = 0.744 * r * math.sin(theta)
            block(
                x + cs * d - sn * side,
                y + sn * d + cs * side,
                0.09,
                0.12,
                z + 0.744 * r * math.cos(theta) - 0.09,
                z + 0.744 * r * math.cos(theta) + 0.09,
                "Clock",
                a,
            )
        d = offset + 0.22
        block(x + cs * d, y + sn * d, 0.12, 0.15, z - 0.12, z + 0.65 * r, "Clock", a)
        block(
            x + cs * d - sn * 0.245 * r,
            y + sn * d + cs * 0.245 * r,
            0.12,
            r * 0.53,
            z - 0.09,
            z + 0.09,
            "Clock",
            a,
        )


def landmark(title, x, y, z, h):
    if title == "Parkinson Building":
        x += 5
        y += 1
        for w, lo, hi, m in [
            (19, h, 25, "Dial"),
            (13, 25, 43, "Dial"),
            (14, 43, 44, "Flashing"),
            (12, 44, 52, "Dial"),
            (13, 52, 53, "Flashing"),
            (10, 53, 56, "Dial"),
            (11, 56, 57, "Flashing"),
        ]:
            if hi > lo:
                block(x, y, w, w, z + lo, z + hi, "Ashlar" if m == "Dial" else m)
        for sign in [-1, 1]:
            for dx in [-5.6, 5.6]:
                block(x + dx, y + sign * 6.54, 0.72, 0.29, z + 25, z + 43, "Ashlar")
                block(x + sign * 6.54, y + dx, 0.29, 0.72, z + 25, z + 43, "Ashlar")
        for level, width in [
            (24.4, 19.6),
            (26, 13.6),
            (42.3, 13.6),
            (51.5, 12.6),
            (55.8, 10.7),
        ]:
            block(x, y, width, width, z + level, z + level + 0.27, "Ashlar")
        for sign in [-1, 1]:
            for v in [-4, -2, 0, 2, 4]:
                block(x + v, y + 6.52 * sign, 0.59, 0.14, z + 29, z + 41, "Sky")
                block(x + 6.52 * sign, y + v, 0.14, 0.59, z + 29, z + 41, "Sky")
        clock(x, y, z + 48, 2.53, 6.05)
        # Portico, vertical fins and steps face Woodhouse Lane.
        block(x + 11.1, y, 4.7, 21, z - 0.4, z + 13, "Ashlar")
        block(x + 13.5, y, 0.22, 17, z + 0.4, z + 11, "Sky")
        for dy in range(-9, 10, 3):
            block(x + 13.9, y + dy, 0.92, 0.92, z, z + 12, "Ashlar")
        for i in range(9):
            block(
                x + 14.5 + i * 0.45,
                y,
                0.49,
                21,
                z - 1.3,
                z + 1.35 - i * 0.16,
                "Flashing",
            )
    if title == "Leeds Town Hall":
        for k, t, oid, q in features:
            if k != "part" or not (
                104 < q.centroid.x < 135 and -396 < q.centroid.y - north_shift < -321
            ):
                continue
            tx, ty = q.centroid.coords[0]
            h1 = number(t.get("height"))
            if h1 > 42:
                for w, lo, hi, m in [
                    (13, 20, 38, "Flashing"),
                    (14, 38, 39, "Metal"),
                    (12, 39, 50, "Flashing"),
                    (13, 50, 51, "Metal"),
                ]:
                    block(
                        tx,
                        ty,
                        w,
                        w,
                        z + lo,
                        z + hi,
                        "Stonework" if m == "Flashing" else m,
                    )
                clock(tx, ty, z + 44.5, 3.4, 6.08)
                for lo, r1, r2, hi in [
                    (51, 9, 6.5, 55),
                    (55, 6.5, 5.9, 59),
                    (59, 5.9, 7, 61),
                    (61, 7, 4, 63),
                    (63, 4, 2, 65),
                    (65, 2, 0.14, 68.6),
                ]:
                    roundpart(tx, ty, z + lo, r1, r2, hi - lo, "Patina", 12)
            elif h1 > 20:
                roundpart(
                    tx,
                    ty,
                    z + 20,
                    min(10, math.sqrt(q.area) / 2),
                    min(10, math.sqrt(q.area) / 2),
                    h1 - 20,
                    "Patina",
                )
        for dx in np.linspace(-25, 25, 13):
            roundpart(x + dx, -398 + north_shift, z, 1, 1, 16, "Flashing")
    if title == "Leeds Civic Hall":
        for dx in [-17, 17]:
            u, v = x - 6 + dx, y - 28 - 0.15 * dx
            block(u, v, 8, 8, z + h, z + 32, "Ashlar", -0.14)
            block(u, v, 9, 9, z + 32, z + 33, "Flashing", -0.14)
            roundpart(u, v, z + 33, 5.3, 0.48, 11, "Patina", 4)
            roundpart(u, v, z + 44, 0.45, 0.24, 2, "Gold", 6)
    if title == "Brotherton Library":
        roundpart(-125, 489 + north_shift, z + h, 13, 11, 2, "Patina", 40)
        roundpart(-125, 489 + north_shift, z + h + 2, 11, 8, 1.4, "Sky", 40)
    if title == "Edward Boyle Library":
        for level in np.arange(3, h, 3.5):
            block(x + 19.3, y, 1.55, 62, z + level, z + level + 0.74, "Flashing")
            block(x - 19.3, y, 1.55, 62, z + level, z + level + 0.74, "Flashing")


def select(t, h, x, y, size):
    b = t["building"]
    title = t.get("name", "")
    if title in ["Parkinson Building", "Leeds Civic Hall", "Brotherton Library"]:
        return "Portland"
    if title == "Leeds Town Hall":
        return "Limestone"
    if title == "Edward Boyle Library":
        return "Campus"
    if t.get("building:material") == "glass" or h >= 37:
        return rand.choice(["Curtain", "Steel", "Curtain"])
    if (
        b in ["house", "terrace", "detached", "semidetached_house"]
        or b == "residential"
        and size < 230
    ):
        return rand.choice(["Terrace", "Row"])
    if b in ("university", "school", "hospital", "dormitory") or (
        -520 < x < -60 and 110 < y - north_shift < 600
    ):
        return rand.choice(["Mill", "Campus", "Campus", "Portland", "Limestone"])
    if b in ("commercial", "office", "retail", "hotel") and size > 600:
        return rand.choice(["Curtain", "Steel", "Victorian", "Limestone", "Campus"])
    if b in ("church", "civic", "public"):
        return "Limestone"
    return rand.choice(
        ["Mill", "Mill", "Victorian", "Limestone", "Campus", "Victorian", "Portland"]
    )


catalog = []
counts = Counter()
labels = {}
# Railway geometry follows OSM centre lines and the station canopy footprint.
palette.update(
    Track="4e4948", TrackSteel="b2aead", Platform="b5aea1", CanopyEdge="9fadb1"
)
station_level = float(ground(220, -732)) + 5.1
# Texture the narrow strips with cross ties and continuous steel rails, also on mobile.
ballast = Image.new("RGB", (256, 256), (83, 76, 71))
brush = ImageDraw.Draw(ballast)
for tick in range(0, 256, 32):
    brush.rectangle((19, tick, 236, tick + 10), fill=(46, 42, 40))
for rail in (64, 192):
    brush.rectangle((rail - 4, 0, rail + 4, 255), fill=(184, 183, 175))
maps["Track"] = materials.grain(ballast, 11)
maps["Track"].save("textures/Track.png")
palette.pop("Track")


def tracks_z(q):
    x, y = q.T
    t = np.clip((740 - np.hypot(x - 215, y + 726)) / 440, 0, 1)
    return (1 - t) * (ground(x, y) + 0.4) + t * station_level


for g in railways:
    for line in lines(g):
        a = np.array(s.segmentize(line.simplify(0.29), 18).coords)
        if len(a) < 2:
            continue
        v = np.gradient(a, axis=0)
        perp = (
            v[:, ::-1] * [-1, 1] / np.maximum(0.01, np.linalg.norm(v, axis=1)[:, None])
        )
        for d, r, dz, key in [
            (0, 1.45, 0, "Track"),
            (-0.72, 0.094, 0.1, "TrackSteel"),
            (0.72, 0.094, 0.1, "TrackSteel"),
        ]:
            if mobile and d != 0:
                continue
            leftedge = a + (d + r) * perp
            rightedge = a + (d - r) * perp
            xy = np.stack(
                [rightedge[:-1], rightedge[1:], leftedge[1:], leftedge[:-1]], axis=1
            ).reshape(-1, 2)
            uv = None
            if key == "Track":
                dist = (
                    np.r_[0, np.cumsum(np.linalg.norm(np.diff(a, axis=0), axis=1))]
                    / 5.4
                )
                uv = np.c_[
                    np.tile([0, 0, 1, 1], len(a) - 1),
                    np.c_[dist[:-1], dist[1:], dist[1:], dist[:-1]].ravel(),
                ]
            quads(key, np.c_[xy, tracks_z(xy) + dz], uv)
for k, t, oid, g in features:
    if k != "platform":
        continue
    xy, f = surface(g)
    if len(f):
        add("Platform", np.c_[xy, tracks_z(xy) + 0.72], f)
        for poly in polygons(g):
            ring = np.array(s.orient_polygons(poly).exterior.coords)
            a = np.c_[ring[:-1], tracks_z(ring[:-1]) + 0.72]
            b = np.c_[ring[1:], tracks_z(ring[1:]) + 0.72]
            quads(
                "Cooling", np.stack((a - [0, 0, 1.24], b - [0, 0, 1.24], b, a), axis=1)
            )
im = Image.new("RGB", (256, 256), (166, 177, 180))
d = ImageDraw.Draw(im)
for j in range(0, 256, 64):
    d.rectangle((0, j + 8, 255, j + 34), fill=(82, 112, 131))
    for v in range(0, 256, 16):
        d.line((v, j + 8, v, j + 34), fill=(186, 201, 203), width=2)
    d.line((0, j, 255, j), fill=(63, 71, 73), width=3)
    d.line((0, j + 38, 255, j + 38), fill=(237, 232, 211), width=3)
maps["TrainShed"] = im
im.save("textures/TrainShed.png")


def shed(g):
    for p in polygons(g):
        z = station_level + 10.6
        xy, f = surface(p)
        add("TrainShed", np.c_[xy, np.full(len(xy), z)], f, (xy @ axis(0.3).T) / 47)
        for r in [s.orient_polygons(p).exterior]:
            q = np.array(r.coords)
            a = np.c_[q[:-1], np.full(len(q) - 1, z)]
            b = np.c_[q[1:], np.full(len(q) - 1, z)]
            quads(
                "CanopyEdge",
                np.stack([a - [0, 0, 1.32], b - [0, 0, 1.32], b, a], axis=1),
            )
            for dist in np.arange(0, r.length, 13):
                pos = r.interpolate(dist)
                block(pos.x, pos.y, 0.72, 0.72, station_level - 0.5, z, "Metal")


staircases = steps.build(
    features,
    ground,
    elevation,
    X,
    Y,
    mobile,
    add,
    block,
    quads,
    maps,
    palette,
    leafcolors,
)
part_items = [(a, q, q.centroid) for l, a, i, q in features if l == "part" and not q.is_empty]
rand.seed(579)
before_buildings = totals.copy()
for k, t, oid, g in features:
    if k != "building" or g.area < 2:
        continue
    x, y = g.centroid.coords[0]
    title = t.get("name", "")
    z = float(ground(x, y))
    h, src = height(t, g)
    if src == "estimated":
        h = {
            "Parkinson Building": 20,
            "Edward Boyle Library": 24.5,
            "Brotherton Library": 17,
            "First Direct Bank Arena": 29,
        }.get(title, h)
    rand.seed(oid)
    mat = select(t, h, x, y, g.area)
    if title == "The Triangle":
        if src == "estimated":
            h = 21
        mat = "Mill"
    if title == "Leeds Railway Station":
        mat = "Steel"
        z = station_level + 2.6
    rshape = t.get("roof:shape", "")  
    rmat = t.get("roof:material", "")
    roof_h = number(t.get("roof:height"))
    pitched = (
        mat in ["Terrace", "Row"]
       or rshape in ("gabled", "hipped", "half-hipped", "pyramidal", "mansard")
        or (rshape != "flat" and mat in ("Mill", "Victorian") and g.area < 350 and rand.random() < 0.6)
    ) and h > 5
    if rmat in ("slate",):
        roof = "Slate"
    elif rmat in ("tile", "clay", "roof_tiles"):    
        roof = "Clay"
    elif rmat in ("metal", "zinc", "copper"):    
        roof = "Zinc"
    else:    
        roof = rand.choice(
            ["Slate", "Slate", "Slate", "Clay"]
            if pitched
            else ["Zinc", "AsphaltRoof", "Felt", "Felt"]
        )
    if title in ("Parkinson Building", "Leeds Civic Hall", "Leeds Town Hall"):
        roof = "Zinc"
    snapshot = totals.copy()
    if title != "Leeds Railway Station":
        bx0, by0, bx1, by1 = g.bounds
        subparts = [
            (a, q)
            for a, q, c in part_items
            if bx0 <= c.x <= bx1 and by0 <= c.y <= by1 and g.contains(c)
        ]
        if len(subparts) < 2 and title != "Bridgewater Place":
            subparts = []
    else:
        subparts = []
    if subparts:
        for tags, foot in subparts:
            ph, psrc = height(tags, foot)
            if psrc == "estimated":
                ph = h
            pmin = number(tags.get("min_height")) or number(tags.get("building:min_level")) * 3.5    
            if pmin >= ph - 1.5:
                pmin = 0.0
            ptags = {**t, **tags, "building": tags.get("building") or tags.get("building:part") or t.get("building", "yes")}    
            pmat = "Curtain" if title == "Bridgewater Place" else select(ptags, ph, x, y, foot.area)
            prshape = tags.get("roof:shape", "")
            ppitched = prshape in ("gabled", "hipped", "half-hipped", "pyramidal") and (ph - pmin) > 4
            proof_h = number(tags.get("roof:height"))
            proof = "Zinc" if title == "Bridgewater Place" else ("Slate" if ppitched else roof)
            for poly in polygons(foot):
                if mobile and title != "Bridgewater Place":
                    poly = poly.simplify(0.45)
                structure(
                    poly, pmat, z, ph, proof, ppitched, not mobile, pmin, proof_h
                )
    else:
        if title == "Leeds Railway Station":
            for k2, t2, i2, g2 in features:
                if k2 == "station_roof":
                    shed(g2)
        major = title in [
            "The Triangle",
            "Parkinson Building",
            "Leeds Town Hall",
            "Leeds Civic Hall",
            "Leeds Railway Station",
            "Edward Boyle Library",
            "Trinity Leeds",
        ]
        for poly in polygons(g):
            if mobile and not major:
                poly = poly.simplify(0.64)
            structure(poly, mat, z, h, roof, pitched, not mobile or major, 0.0, roof_h)
    landmark(title, x, y, z, h)
    if title:
        labels[title] = [round(x, 2), round(z + h, 2), round(-y, 2)]
    for name in totals:
        if totals[name] > snapshot[name]:
            if not links[name] and before_buildings[name]:
                links[name].append([before_buildings[name], -1])
            links[name].append([totals[name], len(catalog)])
    catalog.append(
        [oid, title, t["building"], round(x, 2), round(y, 2), h, src, mat, round(z, 2)]
    )
    counts[src] += 1
print("Buildings", counts, "cars", len(cars), "faces", sum(totals.values()))

scene = tm.Scene()
for name, items in batches.items():
    off = 0
    vs = []
    fs = []
    uvs = []
    for v, f, uv in items:
        vs.append(v)
        fs.append(f + off)
        off += len(v)
        if uv is not None:
            uvs.append(uv)
    vertices = np.vstack(vs)[:, [0, 2, 1]] * [1, 1, -1]
    mesh = tm.Trimesh(vertices.astype("float32"), np.vstack(fs), process=False)
    albedo_map = maps.get(name)
    if mobile and albedo_map and name != "Earth":
        albedo_map = albedo_map.resize((256, 256), 3)
        albedo_map.format = "JPEG"
    base = list(bytes.fromhex(palette.get(name, "ffffff")))
    shiny = name in ("Curtain", "Steel", "Sky", "Canal", "Metal", "Patina")
    pbr = tm.visual.material.PBRMaterial(
        name=name,
        baseColorTexture=albedo_map,
        baseColorFactor=[round(255 * (v / 255) ** 2.2) for v in base] + [255],
        roughnessFactor=0.29 if shiny else 0.84,
        metallicFactor=0.22 if shiny else 0.015,
    )
    mesh.visual = tm.visual.TextureVisuals(
        material=pbr, uv=np.vstack(uvs) if uvs else None
    )
    if name == "Foliage":
        rgb = (255 * (np.vstack(leafcolors) / 255.0) ** 2.2).round().astype("uint8")
        mesh.visual.vertex_attributes["color"] = np.c_[
            rgb, np.full(len(rgb), 255, dtype="uint8")
        ]
    if name in ("Foliage", "Earth"):
        _ = mesh.vertex_normals
    assert (albedo_map is None) == (not uvs), name
    if uvs:
        assert len(mesh.visual.uv) == len(vertices)
    if not (mesh.area_faces > 1e-9).all():
        keep = mesh.area_faces > 1e-9
        print("Removing degenerate triangles", name, (~keep).sum())
        for row in links[name]:
            row[0] = int(keep[: row[0]].sum())
        mesh.update_faces(keep)
    scene.add_geometry(mesh, geom_name=name, node_name=name)
source = credit
if credit.startswith("EOx"):
    source = (
        "EOxCloudless https://cloudless.eox.at by EOX IT Services GmbH (Contains modified Copernicus Sentinel data "
        + credit[-4:]
        + ") CC BY-NC-SA 4.0"
    )
scene.metadata.update(
    credit=source,
    osm="© OpenStreetMap contributors, ODbL 1.0 https://www.openstreetmap.org/copyright",
    elevation="Mapzen Terrain Tiles / AWS",
    canopy="Meta and World Resources Institute (WRI) 2024 CHM, CC BY 4.0. Source imagery for CHM © 2016 Maxar.",
    origin_lon_lat=[-1.5515, 53.8010],
    timestamp=data["osm3s"]["timestamp_osm_base"],
)


def gltf_attributes(doc):
    doc["asset"]["copyright"] = " | ".join(
        scene.metadata[k] for k in ("credit", "osm", "canopy", "elevation")
    )
    for m in doc["meshes"]:
        for part in m["primitives"]:
            for acc in part["attributes"].values():
                doc["bufferViews"][doc["accessors"][acc]["bufferView"]]["target"] = (
                    34962
                )
            doc["bufferViews"][doc["accessors"][part["indices"]]["bufferView"]][
                "target"
            ] = 34963


out = Path("leeds_mobile.glb" if mobile else "leeds_realistic_3d.glb")
out.write_bytes(tm.exchange.gltf.export_glb(scene, tree_postprocessor=gltf_attributes))
loaded = tm.load_scene(out, process=False)
for name, obj in loaded.geometry.items():
    assert np.isfinite(obj.vertices).all() and np.all(obj.area_faces > 0), name
    if name in maps:
        assert (
            obj.visual.material.baseColorTexture is not None
            and np.isfinite(obj.visual.uv).all()
        ), name
print("GLB", out.stat().st_size, loaded.bounds, len(loaded.geometry), len(maps))
with open(
    "cache/mobile.csv" if mobile else "buildings.csv",
    "w",
    encoding="utf-8-sig",
    newline="",
) as fp:
    writer = csv.writer(fp)
    writer.writerow(
        [
            "OSM",
            "name",
            "building",
            "east_m",
            "north_m",
            "body_height_m",
            "source",
            "material",
            "terrain_relative_m",
        ]
    )
    writer.writerows(catalog)
pins = [
    "Leeds Railway Station",
    "The Triangle",
    "Bridgewater Place",
    "Parkinson Building",
    "Edward Boyle Library",
    "Leeds Civic Hall",
    "Leeds Town Hall",
    "Leeds University Union",
    "Trinity Leeds",
    "First Direct Bank Arena",
    "1 City Square",
    "Brotherton Library",
    "Leeds General Infirmary",
]
def _export_routes():
    inner = frame.buffer(-14)
    speed_map = {
        "trunk": 11.5,
        "primary": 10.5,
        "secondary": 9.2,
        "tertiary": 8.0,
        "busway": 8.5,
        "unclassified": 6.5,
        "residential": 5.8,
        "living_street": 4.2,
    }
    prio_map = {
        "trunk": 6,
        "primary": 5,
        "secondary": 4,
        "tertiary": 3,
        "busway": 3,
        "unclassified": 2,
        "residential": 1,
        "living_street": 1,
    }
    car_cand = []
    for line, w, h, t in roads:
        if h not in speed_map or t.get("access") in ("private", "no"):
            continue
        clipped = line.intersection(inner)
        for seg in lines(clipped):
            if seg.length < 48:
                continue
            simp = seg.simplify(1.8)
            coords = list(simp.coords)
            if len(coords) < 2:
                continue
            flat = [round(v, 1) for x, y in coords for v in (x, -y)]
            oneway = 1 if t.get("oneway") == "yes" else 0
            lane = 0.0 if oneway else round(min(2.2, max(1.15, w * 0.24)), 2)
            car_cand.append(
                (
                    prio_map[h] * 1000 + seg.length,
                    [flat, speed_map[h], lane, oneway],
                )
            )
    car_cand.sort(key=lambda item: item[0], reverse=True)
    traffic = [item[1] for item in car_cand[:145]]

    ped_cand = []
    for line, w, h in walkways_raw:
        clipped = line.intersection(inner)
        for seg in lines(clipped):
            if seg.length < 24:
                continue
            simp = seg.simplify(1.5)
            coords = list(simp.coords)
            if len(coords) < 2:
                continue
            flat = [round(v, 1) for x, y in coords for v in (x, -y)]
            bonus = 220 if h in ("pedestrian", "footway") else 0
            ped_cand.append((bonus + seg.length, flat))
    ped_cand.sort(key=lambda item: item[0], reverse=True)
    walkways = [item[1] for item in ped_cand[:180]]
    return traffic, walkways


traffic_routes, walkway_routes = _export_routes()
meta = dict(
    steps=staircases,
    beyond=surroundings(credit),
    mobile=mobile,
    catalog=catalog,
    links=links,
    labels={n: labels[n] for n in pins if n in labels},
    credit=source,
    trees=len(trees),
    source=credit,
    dem=np.round(elevation[::8, ::10], 2).tolist(),
    size=[X, Y],
    traffic=traffic_routes,
    walkways=walkway_routes,
)
if mobile and meta["beyond"]:
    meta["beyond"]["field"] = [row[::3] for row in meta["beyond"]["field"][::4]]
Path("cache/mobile.json" if mobile else "cache/map.json").write_text(
    json.dumps(meta, ensure_ascii=False, separators=(",", ":")), encoding="utf8"
)
if Path("viewer.template.html").exists():
    import pack

    pack.viewer(mobile)
if not mobile and "--hd" not in sys.argv:
    subprocess.check_call([sys.executable, __file__, "--mobile"])
