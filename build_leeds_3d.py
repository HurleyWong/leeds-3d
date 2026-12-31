"""Leeds Ultra-HD Realistic 3D builder.

Combines:
  - UK Environment Agency 1m National LiDAR DTM & First-Return DSM (real measured terrain & building heights)
  - Esri World Imagery z18 (~0.35 m/px) true aerial orthophoto for crisp ground & realistic roof projection
  - OpenStreetMap 2D footprints, landmarks, railways, waterways, and surveyed Ninety-Nine Steps
  - 2K/1K PBR material maps (Albedo + Tangent-Space Normal + glTF ORM Metallic/Roughness/AO)
  - Sculpted Leeds iconic landmarks (Parkinson, Town Hall, Civic Hall, Corn Exchange, Trinity, Station, Arena, Broadcasting Tower, Bridgewater Place)

Run:
  python build_leeds_3d.py [--hd | --mobile | --refresh]
"""

import csv
import gzip
import importlib.util
import json
import math
import os
import random
import re
import subprocess
import sys
import time
from collections import Counter, defaultdict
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

import geopandas as gp
import numpy as np
import requests
import shapely as s
import trimesh as tm
from PIL import Image, ImageDraw, ImageEnhance, ImageFilter
from scipy.ndimage import gaussian_filter, map_coordinates, maximum_filter
from shapely.affinity import affine_transform, rotate, translate
from shapely.geometry import LineString, Point, Polygon, box
from shapely.ops import polygonize, split, unary_union

import lidar
import materials
import steps
from tiles import X, Y, bottom, dem, left, satellite, satellite_native, surroundings, sx, sy

rand = random.Random(815)
rng = np.random.default_rng(815)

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
                    headers={"User-Agent": "Mozilla/5.0 Leeds3D-Builder"},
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
            "No valid OSM snapshot. Restore leeds.osm.json.gz or connect to Overpass."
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


# Load 1m UK Environment Agency LiDAR (DTM + First-Return DSM) if available
ld = lidar.load(left, bottom, sx, sy, X, Y)
has_lidar = ld is not None
lidar_height_cache_path = Path("cache/lidar_heights.json")
lidar_height_cache = {}
if not has_lidar and lidar_height_cache_path.exists():
    try:
        lidar_height_cache = json.loads(lidar_height_cache_path.read_text(encoding="utf8"))
    except Exception:
        lidar_height_cache = {}


def height(t, g, oid=None):
    """Determine accurate building height: combines 1m UK EA LiDAR DSM with OSM metadata."""
    osm_h = number(t.get("height") or t.get("building:height"))
    osm_lv = number(t.get("building:levels"))
    lv_h = osm_lv * 3.5 if 0 < osm_lv < 80 else 0.0

    # Sample real 1m LiDAR nDSM when available
    st = ld.building_stats(g) if has_lidar else None
    if st is None and oid and oid in lidar_height_cache:
        st = lidar_height_cache[oid]

    if st is not None:
        # Use explicit OSM surveyed height if building is a newer high-rise taller than 2022 LiDAR
        if 0 < osm_h < 300 and osm_h > st["peak_h"] + 5.0:
            return osm_h, "height", st
        # Prefer LiDAR median/75th for body eave height + peak for pitched roofs
        body_h = round(max(3.2, st["p75"] if st["roof_rise"] < 1.35 else st["eave_h"] + st["roof_rise"]), 1)
        # Keep explicit OSM height when close to LiDAR peak (e.g. exact surveyed towers)
        if 0 < osm_h < 300 and abs(osm_h - st["peak_h"]) < 14.0:
            return osm_h, "height", st
        return body_h, "lidar", st

    if 0 < osm_h < 300:
        return osm_h, "height", None
    if lv_h > 0:
        return lv_h, "levels", None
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
    return (
        min(35, max(8, round(base + 4 * math.log10(max(10, g.area) / 160), 1))),
        "estimated",
        None,
    )


# High-resolution 1m LiDAR DTM terrain grid (north-up)
elevation = dem(extent=1, ny=521, nx=441)
NY_E, NX_E = elevation.shape


def ground(x, y):
    x, y = np.broadcast_arrays(x, y)
    return map_coordinates(
        elevation,
        [
            (Y - y.ravel()) * (NY_E - 1) / (2 * Y),
            (X + x.ravel()) * (NX_E - 1) / (2 * X),
        ],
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
station_parts = [g for k, t, oid, g in features if k in ("station_roof", "platform")]
railbed = s.union_all(
    [g.buffer(2.2, quad_segs=2) for g in railways] + [g.buffer(1.8) for g in station_parts],
    grid_size=0.05,
)
obstacles = [
    railbed.buffer(2.5),
    building.buffer(1.4),
    street.buffer(0.95),
    paths.buffer(0.25),
    water.buffer(0.6),
]
for a in obstacles:
    s.prepare(a)

# Tree detection: combine 1m UK LiDAR canopy (nDSM outside buildings/roads) with CHM & OSM
candidates = []
if has_lidar:
    ndsm_grid = ld.canopy_grid(ny=1392, nx=1186)  # ~2m spacing for crisp peak extraction
    smooth_c = gaussian_filter(ndsm_grid, 1.1)
    peak = (maximum_filter(smooth_c, 7) == smooth_c) & (smooth_c > 3.2) & (smooth_c < 26.0)
    py, px = np.where(peak)
    for i, j in zip(py, px):
        candidates.append(
            (
                float(ndsm_grid[i, j]),
                (j + 0.5) * 2 * X / ndsm_grid.shape[1] - X,
                Y - (i + 0.5) * 2 * Y / ndsm_grid.shape[0],
            )
        )
else:
    can = Path("cache/canopy.png")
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
        candidates.append((rand.uniform(5.5, 11.5), p.x, p.y))
for p in polygons(grass):
    l, b, r, t = p.bounds
    for _ in range(min(1800, int((r - l) * (t - b) / 420))):
        x, y = rand.uniform(l, r), rand.uniform(b, t)
        if p.contains(Point(x, y)):
            candidates.append((rand.uniform(4.5, 12.0), x, y))

grid = defaultdict(list)
for h, x, y in candidates:
    if (
        h < 2.5
        or abs(x) > X - 2
        or abs(y) > Y - 2
        or any(s.contains_xy(a, x, y) for a in obstacles)
    ):
        continue
    cell = (int(x // 10), int(y // 10))
    rad = min(6.2, h * 0.34) * rand.uniform(0.82, 1.18)
    if any(
        (x - u) ** 2 + (y - v) ** 2 < (0.76 * (rad + r2)) ** 2
        for i in range(-1, 2)
        for j in range(-1, 2)
        for u, v, r2 in grid[(cell[0] + i, cell[1] + j)]
    ):
        continue
    grid[cell].append((x, y, rad))
    trees.append((x, y, h, rad))
print(len(trees), "trees")

# Generate crisp PBR texture sets (1024x1024 HD / 512x512 mobile)
tex_res = 512 if mobile else 1024
maps, normals, orms = materials.make(size=tex_res)

# Load true ultra-HD Esri World Imagery z18 aerial orthophoto
sat_native, credit = satellite_native()
hi_res_sat = credit.startswith(("Esri", "Custom"))
# Prepare crisp aerial roof & ground orthophoto
W, H = sat_native.size


def pix(x, y, w=W, h=H):
    return ((x + X) * w / (2 * X), (Y - y) * h / (2 * Y))


def paint(im, g, value, inside=0):
    w, h = im.size
    d = ImageDraw.Draw(im)
    for p in polygons(g):
        d.polygon([pix(x, y, w, h) for x, y in p.exterior.coords], fill=value)
        for ring in p.interiors:
            d.polygon([pix(x, y, w, h) for x, y in ring.coords], fill=inside)


def make_aerial_textures():
    """Preserve genuine sharp z18 aerial orthophoto for BOTH Ground (Earth) and Roofs (AerialRoof).

    Unlike the previous flat OSM paint-over, this keeps Park Square, Millennium Square,
    lane markings, crosswalks, courtyards, and real Leeds rooftops crisp and faithful to real maps.
    """
    ground_res = 3072 if mobile else 6144
    roof_res = 2048 if mobile else 4096

    # Crisp lightly sharpened true aerial photo (clean natural daylight balance)
    sharp = sat_native.filter(ImageFilter.UnsharpMask(radius=1.15, percent=118, threshold=3))
    sharp = ImageEnhance.Contrast(sharp).enhance(1.06)
    sharp = ImageEnhance.Color(sharp).enhance(1.05)

    # Pure true-color AerialRoof texture (for projecting real Leeds roofs onto 3D building tops)
    aerial_roof = sharp.resize((roof_res, roof_res), Image.Resampling.LANCZOS)
    aerial_roof.format = "JPEG"

    # Ground texture: preserve real sharp aerial photography with ONLY subtle contact AO
    g_im = sharp.resize((ground_res, ground_res), Image.Resampling.LANCZOS)
    base = np.asarray(g_im, dtype="float32")

    if not hi_res_sat:
        base = base * 0.62 + [48, 46, 44]

        def overlay(g_geom, col, opacity):
            mask = Image.new("L", g_im.size)
            paint(mask, g_geom, round(255 * opacity))
            v = np.array(mask, dtype="float32")[:, :, None] / 255.0
            base[:] = base * (1.0 - v) + v * np.array(col, dtype="float32")

        overlay(grass, (96, 124, 62), 0.65)
        overlay(water, (36, 74, 86), 0.90)
        overlay(street, (76, 78, 80), 0.92)
        overlay(paths, (152, 145, 132), 0.80)
        overlay(railbed, (82, 74, 68), 0.90)
    else:
        # Subtle water tint under the 3D reflective Canal mesh so shoreline edges blend cleanly
        wmask = Image.new("L", g_im.size)
        paint(wmask, water, 175)
        wv = np.array(wmask, dtype="float32")[:, :, None] / 255.0
        base[:] = base * (1.0 - wv) + wv * np.array([34, 66, 76], dtype="float32")

    # Ambient occlusion contact darkening around building bases & tree canopies
    shadow = Image.new("L", g_im.size)
    paint(shadow, building, 185)
    d = ImageDraw.Draw(shadow)
    gw, gh = g_im.size
    for x, y, h, r in trees:
        d.ellipse([pix(x - r, y + r, gw, gh), pix(x + r, y - r, gw, gh)], fill=120)
    for scale, strength in [(3, 0.34), (12, 0.22)]:
        base[:] *= (
            1.0
            - np.array(shadow.filter(ImageFilter.GaussianBlur(scale)), dtype="float32")[:, :, None]
            * (strength / 255.0)
        )

    earth = Image.fromarray(base.clip(0, 255).astype("uint8"))
    earth.format = "JPEG"
    # Save high-res aerial ground & roof for Blender direct loading
    Path("cache/aerial").mkdir(parents=True, exist_ok=True)
    if not mobile:
        earth.save("cache/aerial/earth_hd_ao.jpg", quality=94)
        sharp.save("cache/aerial/aerial_roof_full.jpg", quality=95)
    return earth, aerial_roof


maps["Earth"], maps["AerialRoof"] = make_aerial_textures()

# High-precision terrain mesh from 1m UK LiDAR DTM
terrain = elevation[::4, ::3] if mobile else elevation
ny, nx = terrain.shape
xx, yy = np.meshgrid(np.linspace(-X, X, nx), np.linspace(Y, -Y, ny))
pts = np.c_[xx.ravel(), yy.ravel()]
idx = np.arange(xx.size).reshape(xx.shape)[:-1, :-1].ravel()
f = (np.array([[0, nx, nx + 1], [0, nx + 1, 1]]) + idx[:, None, None]).reshape(-1, 3)
add("Earth", np.c_[pts, terrain.ravel()], f, texcoords(pts))

# Reflective 3D water surface for River Aire & Leeds-Liverpool Canal (preserves aerial roads/plazas!)
water_geom = water.simplify(0.45) if mobile else water
pts_w, f_w = surface(s.segmentize(water_geom, 14 if mobile else 6))
if len(f_w):
    vw = np.c_[pts_w, ground(*pts_w.T) + 0.14]
    add("Canal", vw, f_w)
    if not mobile:
        edges = np.stack([f_w, np.roll(f_w, -1, axis=1)], axis=2).reshape(-1, 2)
        _, first, count = np.unique(
            np.sort(edges, axis=1), axis=0, return_index=True, return_counts=True
        )
        i_e, j_e = edges[first[count == 1]].T
        quads(
            "Kerb",
            np.stack([vw[i_e] - [0, 0, 1.4], vw[j_e] - [0, 0, 1.4], vw[j_e], vw[i_e]], axis=1),
        )

# Detail palette for solid PBR materials
palette = {
    "Canal": "2d535c",
    "Paint": "dbd5bc",
    "Kerb": "92897a",
    "Bark": "4e3d30",
    "Ridge": "4a4642",
    "Flashing": "a7a091",
    "Charcoal": "323538",
    "Metal": "9aa09e",
    "Cooling": "6c6c66",
    "Patina": "4d8274",
    "Clock": "222425",
    "Dial": "eee6ce",
    "Gold": "cca04a",
    "Van": "dadad3",
    "Blue": "2c4764",
    "Red": "923f34",
    "Green": "4d6862",
    "Silver": "949a9c",
    "Sky": "496882",
    "Light": "f5dfa8",
    "Tile": "8a5646",
    "Bus": "1f786f",
    "Cream": "ede8dc",
    "GlassBand": "243946",
    "TrackSteel": "b6b2b0",
    "Platform": "b7b0a3",
    "CanopyEdge": "9eadb3",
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


def roundpart(x, y, z, r1, r2, h, name, n=20):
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
    uv = None
    if name in ("Ashlar", "Stonework"):
        # Cylindrical wrap UV in metres / 14 matching block() ashlar scale
        circum = max(1.0, 2.0 * math.pi * max(r1, r2))
        u_ring = (a / (2.0 * math.pi)) * (circum / 14.0)
        uv = np.vstack(
            [np.c_[u_ring, np.zeros(n)], np.c_[u_ring, np.full(n, h / 14.0)], [[0.5, h / 14.0]]]
        )
    add(name, v, f, uv)


def oval_dome(x, y, z, rx, ry, h, angle, mat_shell, mat_rib, segs=32, rings=10):
    """Sculpted ellipsoidal Victorian dome with radial ribs (e.g. Leeds Corn Exchange)."""
    rot = axis(angle)
    phis = np.linspace(0, math.pi / 2 * 0.94, rings)
    thetas = np.linspace(0, 2 * math.pi, segs, endpoint=False)
    verts = []
    for phi in phis:
        cp, sp = math.cos(phi), math.sin(phi)
        ring_xy = np.c_[rx * cp * np.cos(thetas), ry * cp * np.sin(thetas)] @ rot + [x, y]
        ring_z = np.full(segs, z + h * sp)
        verts.append(np.c_[ring_xy, ring_z])
    verts.append(np.array([[x, y, z + h]]))
    v = np.vstack(verts)
    faces = []
    for r in range(rings - 1):
        for s_i in range(segs):
            s_j = (s_i + 1) % segs
            a0 = r * segs + s_i
            a1 = r * segs + s_j
            b0 = (r + 1) * segs + s_i
            b1 = (r + 1) * segs + s_j
            faces.append([a0, a1, b1])
            faces.append([a0, b1, b0])
    apex = rings * segs
    base_top = (rings - 1) * segs
    for s_i in range(segs):
        s_j = (s_i + 1) % segs
        faces.append([base_top + s_i, base_top + s_j, apex])
    add(mat_shell, v, np.array(faces, dtype=int))
    # Central glazed lantern oculus at top
    roundpart(x, y, z + h - 0.8, min(rx, ry) * 0.24, min(rx, ry) * 0.20, 1.5, "Sky", 24)
    roundpart(x, y, z + h + 0.7, min(rx, ry) * 0.21, 0.3, 0.8, mat_rib, 24)


# Street lighting columns on major arterial roads (HD)
for line, w, h, t in [] if mobile else roads:
    if (
        h not in ("primary", "secondary", "tertiary", "trunk", "unclassified")
        or line.length < 18
    ):
        continue
    for j, dist in enumerate(np.arange(10, line.length - 4, 34)):
        p = line.interpolate(dist)
        n_pt = line.interpolate(dist + 1)
        tangent = math.atan2(n_pt.y - p.y, n_pt.x - p.x)
        direction = 1 if j % 2 else -1
        ax = axis(tangent)
        inside = -ax[1] * direction
        x, y = np.array([p.x, p.y]) - inside * (w * 0.5 + 0.85)
        if abs(x) > X or abs(y) > Y or s.contains_xy(obstacles[1], x, y):
            continue
        z = float(ground(x, y))
        H0 = 8.2
        roundpart(x, y, z - 0.2, 0.13, 0.08, H0, "Charcoal", 6)
        u, v_p = np.array([x, y]) + inside * 0.72
        block(u, v_p, 0.12, 1.56, z + H0 - 0.24, z + H0 - 0.12, "Charcoal", tangent)
        u, v_p = np.array([x, y]) + inside * 1.48
        block(u, v_p, 0.44, 0.86, z + H0 - 0.29, z + H0 - 0.09, "Silver", tangent)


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

# Tree crowns: smoother organic multi-lobed canopies (HD uses subdivisions=1 on key/tall trees)
ico_lo = tm.creation.icosphere(subdivisions=0)
ico_hi = tm.creation.icosphere(subdivisions=1)
leafcolors = []
trees_export = []
for idx_t, (x, y, h, r) in enumerate(trees):
    z = float(ground(x, y))
    species = idx_t % 4
    trees_export.append([round(x, 2), round(y, 2), round(z, 2), round(h, 2), round(r, 2), species])
    close_up = (x + 789) ** 2 + (y - 121) ** 2 < 65**2
    low_tree = mobile and not close_up
    if not low_tree:
        roundpart(
            x,
            y,
            z - 0.42,
            0.14 + h * 0.011,
            0.09,
            h * 0.72,
            "Bark",
            6 if close_up else 5,
        )
    hue = rand.choice(
        [
            [56, 86, 38],
            [74, 96, 42],
            [42, 72, 38],
            [52, 82, 36],
            [86, 106, 48],
            [66, 88, 44],
            [48, 74, 42],
        ]
    )
    use_hi = (not mobile) and (close_up or h > 7.5)
    ico = ico_hi if use_hi else ico_lo
    nv = len(ico.vertices)
    n_lobes = 5 if close_up else (1 if mobile else (3 if h > 8 else 2))
    for j in range(n_lobes):
        a = j * 2.094 + x
        scale = 1.0 if not j else 0.68
        ofs = 0.0 if not j else r * 0.56
        v = ico.vertices * rng.uniform(0.86, 1.16, (nv, 1))
        p = v * [
            r * scale,
            r * scale,
            h * (0.55 if low_tree else (0.31 if close_up else (0.35 if not j else 0.25))),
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
                    0.74 + 0.08 * math.cos(j * 1.4)
                    if close_up
                    else (0.64 if not j else rand.uniform(0.48, 0.73))
                )
            ),
        ]
        light = (0.94 + v[:, 2] * 0.44 + rng.uniform(-0.10, 0.12, nv))[:, None]
        leafcolors.append(np.clip(light * hue * 1.20, 0, 255).astype("uint8"))
        tuv = (p[:, :2] + p[:, 2:] * [0.57, -0.83]) / 5.5
        if close_up:
            tuv = np.c_[p[:, 0] * 0.55 - p[:, 1] * 0.84, p[:, 2]] / 1.8
        add("Foliage", p, ico.faces, tuv)

if not mobile:
    Path("cache/trees.json").write_text(json.dumps(trees_export), encoding="utf8")


def oriented(p):
    c = np.array(p.minimum_rotated_rectangle.exterior.coords)
    sides = np.diff(c, axis=0)
    u = sides[np.argmax(np.linalg.norm(sides, axis=1))]
    return math.atan2(u[1], u[0])


def structure(
    p,
    style,
    z,
    h,
    roof,
    pitched=False,
    detail=True,
    min_h=0.0,
    roof_h=0.0,
    use_aerial_roof=False,
):
    """Extrude building footprint with pitched/flat roof, parapets, and optional true aerial roof UV."""
    p = s.orient_polygons(p)
    a = oriented(p)
    rot = axis(a)
    centre = np.array(p.centroid.coords[0])
    ext = np.array(p.exterior.coords)
    uv = (ext - centre) @ rot.T
    mid = (uv[:, 1].min() + uv[:, 1].max()) / 2
    radius = np.ptp(uv[:, 1]) / 2
    eff_h = max(1.5, h - min_h)
    rise = (
        min(roof_h if roof_h > 0.3 else eff_h * 0.28, 4.6, radius * 0.68)
        if pitched
        else 0.0
    )
    top = z + h

    def lid(xy):
        return top - rise * np.minimum(
            1, abs(((xy - centre) @ rot.T)[:, 1] - mid) / max(0.1, radius)
        )

    parts = [p]
    if rise:
        span = np.array([[-400, mid], [400, mid]]) @ rot + centre
        parts = list(polygons(split(p, LineString(span))))
    for section in parts:
        xy, f = surface(section)
        if len(f):
            if use_aerial_roof and hi_res_sat:
                add("AerialRoof", np.c_[xy, lid(xy)], f, texcoords(xy))
            else:
                coords_r = (xy - centre) @ rot.T
                add(roof, np.c_[xy, lid(xy)], f, coords_r / (10 if pitched else 21))

    xy, f = surface(p)
    if not len(f):
        return
    plinth = (
        (z + min_h)
        if min_h > 0.2
        else min(float(ground(*ext.T).min()) - 0.55, z - 0.45)
    )
    if not mobile:
        add("Ridge", np.c_[xy, np.full(len(xy), plinth)], f[:, ::-1])

    floors = max(1, round((eff_h - rise) / 3.45))
    if style in ("Terrace", "Row"):
        floors = max(2, 2 * round((eff_h - rise) / 6.8))

    for ring in [p.exterior, *p.interiors]:
        coords_r = np.array(ring.coords)
        if rise:
            d = ((coords_r - centre) @ rot.T)[:, 1] - mid
            cut = d[1:] * d[:-1] < 0
            section = []
            for j, pt_v in enumerate(coords_r[:-1]):
                section.append(pt_v)
                if cut[j]:
                    section.append(
                        pt_v + (coords_r[j + 1] - pt_v) * d[j] / (d[j] - d[j + 1])
                    )
            coords_r = np.vstack([section, coords_r[0]])
        start, end = coords_r[:-1], coords_r[1:]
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
            lip = np.c_[outward * 0.14, np.zeros(len(length))]
            a1, b1 = edge0 + lip, edge1 + lip
            quads(
                "Ridge", np.stack([a1 - [0, 0, 0.32], b1 - [0, 0, 0.32], b1, a1], axis=1)
            )
            quads("Flashing", np.stack([a1, b1, edge1, edge0], axis=1))
            if not rise:
                inner = np.c_[outward * 0.34, np.zeros(len(length))]
                quads(
                    "Flashing",
                    np.stack(
                        [
                            edge0,
                            edge1,
                            edge1 - inner + [0, 0, 0.24],
                            edge0 - inner + [0, 0, 0.24],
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
            block(v.x, v.y, section.length, 0.28, top - 0.06, top + 0.16, "Ridge", a)
            if section.length > 4:
                point = section.interpolate(min(section.length * 0.25, 1.5))
                block(point.x, point.y, 0.85, 0.69, top - 0.55, top + 1.15, "Tile", a)
                block(
                    point.x, point.y, 0.97, 0.78, top + 1.15, top + 1.32, "Flashing", a
                )
        return
    if p.area < 160 or use_aerial_roof:
        return
    # Mechanical rooftop equipment on tall flat commercial/glass towers
    safe = p.buffer(-2.8)
    if safe.is_empty:
        return
    l, b, r, t = safe.bounds
    for _ in range(min(6, 1 + int(p.area / 450))):
        x, y = rand.uniform(l, r), rand.uniform(b, t)
        if not safe.contains(Point(x, y)):
            continue
        size = rand.uniform(1.8, 4.2)
        block(x, y, size, 1.9, top, top + 1.1, "Cooling", a)
        block(x, y, size + 0.18, 2.08, top + 1.1, top + 1.26, "Metal", a)
        roundpart(x, y, top + 1.26, 0.66, 0.66, 0.14, "Charcoal", 10)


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


def landmark(title, x, y, z, h, g=None):
    if title == "Parkinson Building":
        x += 5
        y += 1
        # Stepped Art Deco Portland stone clock tower (57m)
        for w, lo, hi, m in [
            (19.2, h, 25.5, "Ashlar"),
            (13.2, 25.5, 43.2, "Ashlar"),
            (14.2, 43.2, 44.2, "Flashing"),
            (12.0, 44.2, 52.2, "Ashlar"),
            (13.0, 52.2, 53.2, "Flashing"),
            (10.0, 53.2, 56.2, "Ashlar"),
            (11.0, 56.2, 57.3, "Flashing"),
            (7.2, 57.3, 58.6, "Ashlar"),
        ]:
            if hi > lo:
                block(x, y, w, w, z + lo, z + hi, m)
        # Corner Art Deco fluted pilasters
        for sign in [-1, 1]:
            for dx in [-5.7, 5.7]:
                block(x + dx, y + sign * 6.62, 0.78, 0.34, z + 25.5, z + 43.2, "Ashlar")
                block(x + sign * 6.62, y + dx, 0.34, 0.78, z + 25.5, z + 43.2, "Ashlar")
        # Moulded cornice ledges
        for level, width in [
            (24.8, 19.9),
            (26.2, 13.9),
            (42.5, 13.9),
            (51.6, 12.8),
            (55.9, 10.9),
        ]:
            block(x, y, width, width, z + level, z + level + 0.34, "Ashlar")
        # Tall vertical Art Deco slit windows
        for sign in [-1, 1]:
            for v in [-4, -2, 0, 2, 4]:
                block(x + v, y + 6.60 * sign, 0.62, 0.16, z + 28.5, z + 41.2, "Sky")
                block(x + 6.60 * sign, y + v, 0.16, 0.62, z + 28.5, z + 41.2, "Sky")
        clock(x, y, z + 48.2, 2.55, 6.08)
        # Grand Ionic colonnade portico & steps facing Woodhouse Lane
        block(x + 11.1, y, 4.9, 22.0, z - 0.4, z + 13.6, "Ashlar")
        block(x + 13.4, y, 0.24, 18.0, z + 0.4, z + 11.4, "Sky")
        block(x + 13.9, y, 2.2, 22.8, z + 12.1, z + 13.9, "Ashlar")
        for dy in np.linspace(-9.6, 9.6, 8):
            roundpart(x + 14.0, y + dy, z + 0.6, 0.56, 0.48, 11.6, "Flashing", 14)
            block(x + 14.0, y + dy, 1.32, 1.32, z, z + 0.65, "Ashlar")
        for i in range(11):
            block(
                x + 14.7 + i * 0.42,
                y,
                0.46,
                22.2,
                z - 1.3,
                z + 1.45 - i * 0.15,
                "Flashing",
            )

    elif title == "Leeds Town Hall":
        for k, t, oid, q in features:
            if k != "part" or not (
                104 < q.centroid.x < 135 and -396 < q.centroid.y - north_shift < -321
            ):
                continue
            tx, ty = q.centroid.coords[0]
            h1 = number(t.get("height"))
            if h1 > 42:
                for w, lo, hi, m in [
                    (13.2, 20, 38, "Stonework"),
                    (14.4, 38, 39.2, "Flashing"),
                    (12.2, 39.2, 50.2, "Stonework"),
                    (13.4, 50.2, 51.4, "Flashing"),
                ]:
                    block(tx, ty, w, w, z + lo, z + hi, m)
                # Colonnaded belfry drum columns around clock tower
                for ang in np.linspace(0, 2 * math.pi, 12, endpoint=False):
                    roundpart(
                        tx + 5.8 * math.cos(ang),
                        ty + 5.8 * math.sin(ang),
                        z + 51.4,
                        0.42,
                        0.38,
                        6.8,
                        "Flashing",
                        10,
                    )
                clock(tx, ty, z + 44.6, 3.4, 6.18)
                for lo, r1, r2, hi in [
                    (51.4, 9.0, 6.6, 55.2),
                    (55.2, 6.6, 5.9, 59.0),
                    (59.0, 5.9, 7.1, 61.2),
                    (61.2, 7.1, 4.2, 63.6),
                    (63.6, 4.2, 1.8, 66.2),
                    (66.2, 1.8, 0.18, 69.2),
                ]:
                    roundpart(tx, ty, z + lo, r1, r2, hi - lo, "Patina", 24)
                roundpart(tx, ty, z + 69.2, 0.35, 0.12, 1.8, "Gold", 12)
            elif h1 > 20:
                rad = min(10.0, math.sqrt(q.area) / 2)
                roundpart(tx, ty, z + 19.5, rad, rad * 0.88, h1 - 19.5, "Patina", 20)
        # Grand Corinthian South Portico facing The Headrow
        for dx in np.linspace(-25, 25, 11):
            roundpart(x + dx, -398 + north_shift, z, 0.82, 0.72, 16.5, "Flashing", 14)
        block(x, -398 + north_shift, 53.0, 3.2, z + 16.5, z + 18.8, "Stonework")

    elif title == "Leeds Civic Hall":
        # Central portico columns facing Millennium Square
        for dx in np.linspace(-10, 10, 6):
            roundpart(x - 6 + dx, y - 34, z, 0.65, 0.56, 15.5, "Ashlar", 12)
        for dx in [-17, 17]:
            u, v = x - 6 + dx, y - 28 - 0.15 * dx
            block(u, v, 8.2, 8.2, z + h, z + 32.5, "Ashlar", -0.14)
            block(u, v, 9.4, 9.4, z + 32.5, z + 33.8, "Flashing", -0.14)
            # Belfry drum
            roundpart(u, v, z + 33.8, 3.8, 3.5, 4.2, "Ashlar", 16)
            roundpart(u, v, z + 38.0, 4.2, 0.45, 11.5, "Patina", 8)
            roundpart(u, v, z + 49.5, 0.48, 0.20, 2.4, "Gold", 10)

    elif title == "Brotherton Library":
        roundpart(-125, 489 + north_shift, z + h, 14.2, 12.8, 2.4, "Ashlar", 40)
        roundpart(-125, 489 + north_shift, z + h + 2.4, 12.8, 9.5, 3.2, "Patina", 40)
        roundpart(-125, 489 + north_shift, z + h + 5.6, 9.5, 4.2, 2.2, "Patina", 40)
        roundpart(-125, 489 + north_shift, z + h + 7.8, 4.2, 3.6, 1.8, "Sky", 32)
        roundpart(-125, 489 + north_shift, z + h + 9.6, 3.8, 0.4, 1.1, "Patina", 32)

    elif title == "Edward Boyle Library":
        for level in np.arange(3, h, 3.5):
            block(x + 19.3, y, 1.55, 62, z + level, z + level + 0.74, "Flashing")
            block(x - 19.3, y, 1.55, 62, z + level, z + level + 0.74, "Flashing")

    elif title == "Corn Exchange" and g is not None:
        # Iconic Grade I Victorian oval domed roof
        ang = oriented(g)
        minr = g.minimum_rotated_rectangle
        mc = np.array(minr.exterior.coords)
        l0 = float(np.linalg.norm(mc[1] - mc[0]))
        l1 = float(np.linalg.norm(mc[2] - mc[1]))
        rx, ry = max(l0, l1) * 0.47, min(l0, l1) * 0.47
        oval_dome(x, y, z + max(13.5, h - 8.5), rx, ry, 9.5, ang, "Patina", "Metal", segs=36, rings=10)

    elif title == "Trinity Leeds" and g is not None and g.area > 1800:
        # Sweeping glazed gridshell dome over Trinity Leeds
        ang = oriented(g)
        oval_dome(x, y, z + h, 22.0, 15.0, 7.5, ang, "Sky", "Metal", segs=28, rings=8)

    elif title in ("Bridgewater Place", "Altus House", "Sky Plaza"):
        # Crisp rooftop parapet crown & architectural spire/beacon
        block(x, y, 14.0, 14.0, z + h, z + h + 2.4, "Metal")
        block(x, y, 8.0, 8.0, z + h + 2.4, z + h + 4.2, "Charcoal")


def select(t, h, x, y, size):
    b = t["building"]
    title = t.get("name", "")
    if title in [
        "Parkinson Building",
        "Leeds Civic Hall",
        "Brotherton Library",
        "The Queens Hotel",
    ]:
        return "Portland"
    if title in ["Leeds Town Hall", "Corn Exchange", "Leeds Cathedral", "Holy Trinity Church"]:
        return "Limestone"
    if title == "Broadcasting Tower":
        return "Corten"
    if title == "First Direct Bank Arena":
        return "Arena"
    if title in ("Bridgewater Place", "Altus House", "Sky Plaza", "1 City Square", "City Square House"):
        return "Curtain"
    if title == "Candle House":
        return "Mill"
    if title == "Edward Boyle Library":
        return "Campus"
    if t.get("building:material") == "glass" or h >= 37:
        return rand.choice(["Curtain", "Steel", "Curtain"])
    if (
        b in ["house", "terrace", "detached", "semidetached_house"]
        or (b == "residential" and size < 230)
    ):
        return rand.choice(["Terrace", "Row"])
    if b in ("university", "school", "hospital", "dormitory") or (
        -520 < x < -60 and 110 < y - north_shift < 600
    ):
        return rand.choice(["Mill", "Campus", "Campus", "Portland", "Limestone"])
    if b in ("commercial", "office", "retail", "hotel") and size > 600:
        return rand.choice(["Curtain", "Steel", "Victorian", "Limestone", "Campus"])
    if b in ("church", "civic", "public", "cathedral"):
        return "Limestone"
    return rand.choice(
        ["Mill", "Mill", "Victorian", "Limestone", "Campus", "Victorian", "Portland"]
    )


catalog = []
counts = Counter()
labels = {}

# Railway geometry & vaulted Leeds Railway Station train shed
station_level = float(ground(220, -732)) + 5.1
ballast = Image.new("RGB", (512, 512), (76, 70, 65))
brush = ImageDraw.Draw(ballast)
for tick in range(0, 512, 32):
    brush.rectangle((36, tick, 476, tick + 12), fill=(44, 40, 38))
for rail in (128, 384):
    brush.rectangle((rail - 6, 0, rail + 6, 511), fill=(192, 192, 186))
maps["Track"] = materials.grain(ballast, 10)
maps["Track"].save("textures/Track.png")
tr_hf = np.asarray(maps["Track"].convert("L"), dtype="float32") / 255.0
normals["Track"] = materials.height_to_normal(tr_hf, 2.8)
orms["Track"] = materials.pack_orm(
    np.full((512, 512), 0.85, dtype="float32"),
    np.full((512, 512), 0.78, dtype="float32"),
    np.full((512, 512), 0.12, dtype="float32"),
)


def tracks_z(q):
    x, y = q.T
    t = np.clip((740 - np.hypot(x - 215, y + 726)) / 440, 0, 1)
    return (1 - t) * (ground(x, y) + 0.42) + t * station_level


for g in railways:
    for line in lines(g):
        a = np.array(s.segmentize(line.simplify(0.29), 16).coords)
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

# Crisp 512x512 vaulted station glass/steel canopy texture + Normal/ORM
im = Image.new("RGB", (512, 512), (170, 182, 188))
d = ImageDraw.Draw(im)
ts_h = Image.new("L", (512, 512), 180)
hd = ImageDraw.Draw(ts_h)
for j in range(0, 512, 64):
    d.rectangle((0, j + 8, 511, j + 44), fill=(72, 108, 134))
    hd.rectangle((0, j + 8, 511, j + 44), fill=110)
    for v_pos in range(0, 512, 16):
        d.line((v_pos, j + 8, v_pos, j + 44), fill=(194, 208, 214), width=2)
        hd.line((v_pos, j + 8, v_pos, j + 44), fill=215, width=2)
    d.line((0, j, 511, j), fill=(52, 60, 64), width=4)
    hd.line((0, j, 511, j), fill=250, width=4)
    d.line((0, j + 48, 511, j + 48), fill=(232, 228, 214), width=3)
maps["TrainShed"] = im
im.save("textures/TrainShed.png")
ts_hf = np.asarray(ts_h, dtype="float32") / 255.0
normals["TrainShed"] = materials.height_to_normal(ts_hf, 2.6)
orms["TrainShed"] = materials.pack_orm(
    np.full((512, 512), 0.92, dtype="float32"),
    np.where(ts_hf < 0.5, 0.14, 0.42).astype("float32"),
    np.where(ts_hf < 0.5, 0.25, 0.65).astype("float32"),
)


def shed(g):
    for p in polygons(g):
        z_base = station_level + 10.6
        ang = oriented(p)
        rot = axis(ang)
        centre = np.array(p.centroid.coords[0])
        xy, f = surface(s.segmentize(p, 8))
        # Subtle multi-bay barrel-vault undulation across the real Leeds Station roof!
        loc = (xy - centre) @ rot.T
        vault = 1.65 * np.abs(np.sin(loc[:, 1] * math.pi / 22.0))
        add("TrainShed", np.c_[xy, z_base + vault], f, (xy @ axis(0.3).T) / 42)
        for r in [s.orient_polygons(p).exterior]:
            q = np.array(r.coords)
            loc_q = (q - centre) @ rot.T
            zq = z_base + 1.65 * np.abs(np.sin(loc_q[:, 1] * math.pi / 22.0))
            a = np.c_[q[:-1], zq[:-1]]
            b = np.c_[q[1:], zq[1:]]
            quads(
                "CanopyEdge",
                np.stack([a - [0, 0, 1.35], b - [0, 0, 1.35], b, a], axis=1),
            )
            for dist in np.arange(0, r.length, 13):
                pos = r.interpolate(dist)
                block(pos.x, pos.y, 0.72, 0.72, station_level - 0.5, z_base + 0.4, "Metal")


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
    normals,
    orms,
    palette,
    leafcolors,
)

part_items = [(a, q, q.centroid) for l, a, i, q in features if l == "part" and not q.is_empty]
rand.seed(579)
before_buildings = totals.copy()
saved_lidar_heights = {}

SCULPTED_ROOF_LANDMARKS = {
    "Parkinson Building",
    "Leeds Civic Hall",
    "Leeds Town Hall",
    "Brotherton Library",
    "Corn Exchange",
    "Leeds Railway Station",
    "Bridgewater Place",
    "Altus House",
    "Sky Plaza",
    "Candle House",
    "Broadcasting Tower",
    "1 City Square",
    "First Direct Bank Arena",
}

for k, t, oid, g in features:
    if k != "building" or g.area < 2:
        continue
    x, y = g.centroid.coords[0]
    title = t.get("name", "")
    z = float(ground(x, y))
    h, src, st = height(t, g, oid=oid)
    if st is not None and not mobile:
        saved_lidar_heights[oid] = {
            k_s: st[k_s]
            for k_s in ("eave_h", "peak_h", "roof_rise", "p25", "p50", "p75", "p90", "p95", "samples", "stepped")
        }

    if src == "estimated":
        h = {
            "Parkinson Building": 20,
            "Edward Boyle Library": 24.5,
            "Brotherton Library": 17,
            "First Direct Bank Arena": 34,
        }.get(title, h)
    # Parkinson Building main wing sits at ~20m while the sculpted tower rises to 57m
    if title == "Parkinson Building":
        h = 20.0
    elif title == "Leeds Town Hall":
        h = 19.5
    elif title == "Leeds Civic Hall":
        h = 19.0
    elif title == "Brotherton Library":
        h = 16.0
    elif title == "Corn Exchange":
        h = 15.0

    rand.seed(oid)
    mat = select(t, h, x, y, g.area)
    if title == "The Triangle":
        mat = "Mill"
    if title == "Leeds Railway Station":
        mat = "Steel"
        z = station_level + 2.6
        h = min(h, 14.0)

    rshape = t.get("roof:shape", "")
    rmat = t.get("roof:material", "")
    roof_h = number(t.get("roof:height"))
    if roof_h <= 0 and st is not None and st.get("roof_rise", 0) > 1.35:
        roof_h = st["roof_rise"]

    pitched = (
        mat in ["Terrace", "Row"]
        or rshape in ("gabled", "hipped", "half-hipped", "pyramidal", "mansard")
        or (
            rshape != "flat"
            and st is not None
            and st.get("roof_rise", 0) > 1.6
            and h < 26
            and g.area < 550
        )
        or (
            rshape != "flat"
            and mat in ("Mill", "Victorian")
            and g.area < 350
            and rand.random() < 0.55
        )
    ) and h > 5 and title not in SCULPTED_ROOF_LANDMARKS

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

    # Use genuine z18 aerial roof orthophoto on buildings <= 30m (minimizes oblique tower parallax!)
    use_aerial_roof = (
        hi_res_sat
        and h <= 30.0
        and title not in SCULPTED_ROOF_LANDMARKS
    )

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
        # Check whether ground-level subparts actually cover the base building footprint.
        # E.g. Leeds Town Hall only has OSM building:parts for its upper tower/domes (min_height>=20m),
        # so we MUST extrude the parent base building first to avoid a floating upper tower!
        ground_part_area = sum(
            foot.area
            for tags, foot in subparts
            if (number(tags.get("min_height")) or number(tags.get("building:min_level")) * 3.5) < 1.5
        )
        if ground_part_area < g.area * 0.65:
            for poly in polygons(g):
                if mobile and title not in ("Leeds Town Hall", "Bridgewater Place"):
                    poly = poly.simplify(0.55)
                structure(
                    poly,
                    mat,
                    z,
                    h,
                    roof,
                    pitched,
                    not mobile or title == "Leeds Town Hall",
                    0.0,
                    roof_h,
                    use_aerial_roof=use_aerial_roof,
                )
        for tags, foot in subparts:
            ph, psrc, pst = height(tags, foot)
            if psrc == "estimated":
                ph = h
            # Leeds Town Hall's 68.6m Victoria Clock Tower is sculpted in detail by landmark();
            # skip raw rectangular OSM tower extrusion so it doesn't overlap the clock & dome.
            if title == "Leeds Town Hall" and ph > 42:
                continue
            pmin = number(tags.get("min_height")) or number(tags.get("building:min_level")) * 3.5
            if pmin >= ph - 1.5:
                pmin = 0.0
            ptags = {
                **t,
                **tags,
                "building": tags.get("building")
                or tags.get("building:part")
                or t.get("building", "yes"),
            }
            pmat = (
                "Curtain"
                if title == "Bridgewater Place"
                else select(ptags, ph, x, y, foot.area)
            )
            prshape = tags.get("roof:shape", "")
            ppitched = (
                prshape in ("gabled", "hipped", "half-hipped", "pyramidal")
                and (ph - pmin) > 4
            )
            proof_h = number(tags.get("roof:height"))
            proof = (
                "Zinc"
                if title == "Bridgewater Place"
                else ("Slate" if ppitched else roof)
            )
            part_aerial = hi_res_sat and ph <= 30.0 and title not in SCULPTED_ROOF_LANDMARKS
            for poly in polygons(foot):
                if mobile and title != "Bridgewater Place":
                    poly = poly.simplify(0.45)
                structure(
                    poly,
                    pmat,
                    z,
                    ph,
                    proof,
                    ppitched,
                    not mobile,
                    pmin,
                    proof_h,
                    use_aerial_roof=part_aerial,
                )
    else:
        if title == "Leeds Railway Station":
            for k2, t2, i2, g2 in features:
                if k2 == "station_roof":
                    shed(g2)
        major = title in (
            "The Triangle",
            "Parkinson Building",
            "Leeds Town Hall",
            "Leeds Civic Hall",
            "Leeds Railway Station",
            "Edward Boyle Library",
            "Trinity Leeds",
            "Corn Exchange",
            "First Direct Bank Arena",
            "Broadcasting Tower",
            "Bridgewater Place",
            "Altus House",
            "The Queens Hotel",
        )
        # Extract real 1m LiDAR stepped upper tiers/penthouses on large buildings!
        tiers = []
        if (
            has_lidar
            and not mobile
            and st is not None
            and st.get("stepped")
            and title not in ("Parkinson Building", "Leeds Town Hall", "Leeds Civic Hall", "Corn Exchange", "Brotherton Library", "Leeds Railway Station")
        ):
            tiers = ld.upper_tiers(g, st)

        base_body_h = tiers[0][1] if tiers else h
        for poly in polygons(g):
            if mobile and not major:
                poly = poly.simplify(0.64)
            structure(
                poly,
                mat,
                z,
                base_body_h,
                roof,
                pitched and not tiers,
                not mobile or major,
                0.0,
                roof_h,
                use_aerial_roof=use_aerial_roof,
            )
        for tier_poly, t_base, t_top in tiers:
            for tp in polygons(tier_poly):
                structure(
                    tp,
                    mat,
                    z,
                    t_top,
                    roof,
                    False,
                    True,
                    max(0.0, t_base - 0.6),
                    0.0,
                    use_aerial_roof=hi_res_sat and t_top <= 30.0 and title not in SCULPTED_ROOF_LANDMARKS,
                )

    landmark(title, x, y, z, h, g=g)
    if title:
        labels[title] = [round(x, 2), round(z + h, 2), round(-y, 2)]
    for name in totals:
        if totals[name] > snapshot[name]:
            if not links[name] and before_buildings[name]:
                links[name].append([before_buildings[name], -1])
            links[name].append([totals[name], len(catalog)])
    catalog.append(
        [oid, title, t["building"], round(x, 2), round(y, 2), round(h, 1), src, mat, round(z, 2)]
    )
    counts[src] += 1

if saved_lidar_heights and not mobile:
    lidar_height_cache_path.write_text(
        json.dumps(saved_lidar_heights, separators=(",", ":")), encoding="utf8"
    )
print("Buildings", counts, "faces", sum(totals.values()))

# Assemble glTF 2.0 Scene with full PBR (Albedo + Normal + MetallicRoughness/ORM)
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
    normal_map = None if mobile else normals.get(name)
    orm_map = None if mobile else orms.get(name)

    if mobile and albedo_map and name not in ("Earth", "AerialRoof"):
        albedo_map = albedo_map.resize((256, 256), Image.Resampling.LANCZOS)
        albedo_map.format = "JPEG"
    elif not mobile and albedo_map and name not in ("Earth", "AerialRoof"):
        albedo_map = albedo_map.copy()
        albedo_map.format = "JPEG"
    if normal_map is not None:
        normal_map = normal_map.resize((512, 512), Image.Resampling.LANCZOS)
        normal_map.format = "PNG"
    if orm_map is not None:
        orm_map = orm_map.resize((512, 512), Image.Resampling.LANCZOS)
        orm_map.format = "JPEG"

    base = list(bytes.fromhex(palette.get(name, "ffffff")))
    shiny = name in ("Curtain", "Steel", "Sky", "Canal", "Metal", "Patina", "Arena", "TrainShed")
    pbr_kwargs = dict(
        name=name,
        baseColorTexture=albedo_map,
        baseColorFactor=[round(255 * (v / 255) ** 2.2) for v in base] + [255],
        roughnessFactor=1.0 if orm_map is not None else (0.18 if name == "Canal" else (0.28 if shiny else 0.84)),
        metallicFactor=1.0 if orm_map is not None else (0.05 if name == "Canal" else (0.32 if shiny else 0.02)),
    )
    if normal_map is not None and uvs:
        pbr_kwargs["normalTexture"] = normal_map
    if orm_map is not None and uvs:
        pbr_kwargs["metallicRoughnessTexture"] = orm_map
        pbr_kwargs["occlusionTexture"] = orm_map

    pbr = tm.visual.material.PBRMaterial(**pbr_kwargs)
    mesh.visual = tm.visual.TextureVisuals(
        material=pbr, uv=np.vstack(uvs) if uvs else None
    )
    if name == "Foliage":
        rgb = (255 * (np.vstack(leafcolors) / 255.0) ** 2.2).round().astype("uint8")
        mesh.visual.vertex_attributes["color"] = np.c_[
            rgb, np.full(len(rgb), 255, dtype="uint8")
        ]
    if name in ("Foliage", "Earth", "Patina", "Sky", "TrainShed", "AerialRoof"):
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
    elevation="UK Environment Agency 1m LiDAR DTM/DSM (OGL v3.0)" if has_lidar else "Mapzen Terrain Tiles / AWS",
    canopy="UK EA 1m LiDAR nDSM & Meta/WRI CHM",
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
                doc["bufferViews"][doc["accessors"][acc]["bufferView"]]["target"] = 34962
            doc["bufferViews"][doc["accessors"][part["indices"]]["bufferView"]]["target"] = 34963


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
    "Altus House",
    "Broadcasting Tower",
    "Parkinson Building",
    "Edward Boyle Library",
    "Leeds Civic Hall",
    "Leeds Town Hall",
    "Leeds University Union",
    "Trinity Leeds",
    "Corn Exchange",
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
            coords_l = list(simp.coords)
            if len(coords_l) < 2:
                continue
            flat = [round(v, 1) for x, y in coords_l for v in (x, -y)]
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
            coords_l = list(simp.coords)
            if len(coords_l) < 2:
                continue
            flat = [round(v, 1) for x, y in coords_l for v in (x, -y)]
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
    dem=np.round(elevation[::8, ::8], 2).tolist(),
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
