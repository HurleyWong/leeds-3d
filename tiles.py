"""XYZ tiles, 1m UK LiDAR terrain, and ultra-HD aerial orthophoto cache."""

import hashlib
import io
import math
import os
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
import requests
from PIL import Image
from pyproj import Transformer
from scipy.ndimage import gaussian_filter, map_coordinates

UA = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    )
}
W, S, E, N = -1.5695, 53.7885, -1.5335, 53.8135
project = Transformer.from_crs(4326, 3857, always_xy=True)
left, bottom = project.transform(W, S)
right, top = project.transform(E, N)
# Local WGS84 metric scale in each Web Mercator axis at scene centre.
lat = math.radians((S + N) / 2)
ecc = 0.00669437999
q = 1 - ecc * math.sin(lat) ** 2
sx = math.cos(lat) / math.sqrt(q)
sy = sx * (1 - ecc) / q
X, Y = (right - left) * sx / 2, (top - bottom) * sy / 2


def local(lon, lat):
    a, b = project.transform(lon, lat)
    return (a - left) * sx - X, (b - bottom) * sy - Y


cache = Path("cache")
cache.mkdir(exist_ok=True)
AERIAL_Z18_CACHE = cache / "aerial" / "leeds_esri_z18.jpg"


def mosaic(url, z, extent=1):
    n = 2**z

    def pixel(x, y):
        return (
            (x / 40075016.68557849 + 0.5) * n,
            (0.5 - y / 40075016.68557849) * n,
        )

    dx = (right - left) * (extent - 1) * 0.5
    dy = (top - bottom) * (extent - 1) * 0.5
    a, b = pixel(left - dx, top + dy)
    c, d = pixel(right + dx, bottom - dy)
    i, j = int(a), int(b)
    keys = [(x, y) for y in range(j, int(d) + 1) for x in range(i, int(c) + 1)]
    if len(keys) > 2500:
        raise ValueError("Use zoom <=18")
    folder = cache / hashlib.sha256(url.encode()).hexdigest()[:10]
    folder.mkdir(exist_ok=True)
    sess = requests.Session()
    sess.headers.update(UA)

    def tile(k):
        x, y = k
        path = folder / f"{z}_{x}_{y}.tile"
        for attempt in range(4):
            try:
                if path.exists():
                    buf = path.read_bytes()
                else:
                    r = sess.get(url.format(z=z, x=x, y=y), timeout=(8, 20))
                    r.raise_for_status()
                    buf = r.content
                im = Image.open(io.BytesIO(buf)).convert("RGB")
                if im.size != (256, 256):
                    raise ValueError("Expected 256px RGB")
                if not path.exists():
                    path.write_bytes(buf)
                return im
            except (ValueError, requests.RequestException, OSError):
                path.unlink(missing_ok=True)
                if attempt >= 3:
                    raise
                time.sleep(1.5**attempt)

    tile(keys[0])
    out = Image.new("RGB", ((int(c) - i + 1) * 256, (int(d) - j + 1) * 256))
    with ThreadPoolExecutor(max_workers=12) as pool:
        for (x, y), im in zip(keys, pool.map(tile, keys)):
            out.paste(im, ((x - i) * 256, (y - j) * 256))
    return out, tuple(v * 256 for v in (a - i, b - j, c - i, d - j))


def satellite_native():
    """Return full-resolution cropped aerial orthophoto (6711x7891 at Esri z18)."""
    if not os.getenv("LEEDS_XYZ") and AERIAL_Z18_CACHE.exists():
        im = Image.open(AERIAL_Z18_CACHE).convert("RGB")
        print("Imagery cached Esri World Imagery z18", im.size)
        return im, "Esri World Imagery z18"

    for url, z, label in [
        (
            os.getenv("LEEDS_XYZ"),
            int(os.getenv("LEEDS_Z", "18")),
            os.getenv("LEEDS_CREDIT", "Custom XYZ"),
        ),
        (
            "https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}",
            18,
            "Esri World Imagery z18",
        ),
        (
            "https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}",
            17,
            "Esri World Imagery z17",
        ),
        (
            "https://tiles.maps.eox.at/wmts/1.0.0/s2cloudless-2025_3857/default/g/{z}/{y}/{x}.jpg",
            14,
            "EOxCloudless 2025",
        ),
        (
            "https://tiles.maps.eox.at/wmts/1.0.0/s2cloudless-2024_3857/default/g/{z}/{y}/{x}.jpg",
            14,
            "EOxCloudless 2024",
        ),
    ]:
        if not url:
            continue
        try:
            im, rect = mosaic(url, z)
            if np.std(np.asarray(im)) < 5:
                raise ValueError("empty tiles")
            cropped = im.crop(rect)
            print("Imagery", label, cropped.size)
            if label == "Esri World Imagery z18":
                AERIAL_Z18_CACHE.parent.mkdir(parents=True, exist_ok=True)
                cropped.save(AERIAL_Z18_CACHE, quality=94)
            return cropped, label
        except Exception as e:
            print("Imagery unavailable:", label, type(e).__name__, e)
    print("WARNING: falling back to vector terrain")
    return Image.new("RGB", (4096, 4816), (118, 115, 109)), "OSM · 无卫星影像"


def satellite(target_size=(6144, 7224)):
    """Return high-resolution north-up satellite orthophoto resized cleanly to target_size."""
    im, label = satellite_native()
    if target_size and im.size != target_size:
        im = im.resize(target_size, Image.Resampling.LANCZOS)
    return im, label


def dem(extent=1, ny=521, nx=441):
    """Return relative elevation grid. Uses UK EA 1m LiDAR DTM for extent==1 when available."""
    if extent == 1:
        try:
            import lidar

            ld = lidar.load(left, bottom, sx, sy, X, Y)
            if ld is not None:
                field = ld.elevation_grid(ny=ny, nx=nx, smooth_sigma=0.7)
                print(
                    f"Elevation (UK EA 1m LiDAR DTM {ny}x{nx}): "
                    f"{field.min():.2f}m .. {field.max():.2f}m"
                )
                return field
        except Exception as exc:
            print("LiDAR DTM fallback to Mapzen:", exc)

    try:
        im, (a, b, c, d) = mosaic(
            "https://s3.amazonaws.com/elevation-tiles-prod/terrarium/{z}/{x}/{y}.png",
            14,
            extent,
        )
        v = np.array(im, dtype=float) @ [256, 1, 1 / 256] - 32768
        field = map_coordinates(
            gaussian_filter(v, 3.6 if extent == 1 else 4.8),
            np.mgrid[b - 0.5 : d - 0.5 : complex(ny), a - 0.5 : c - 0.5 : complex(nx)],
            order=1,
            mode="nearest",
        )
        print("Elevation (Mapzen Terrarium)", field.min(), field.max())
        return field - field[ny // 2, nx // 2]
    except Exception as e:
        print("Flat terrain fallback:", e)
        return np.zeros((ny, nx), dtype="float32")


def surroundings(label):
    if not label.startswith(("EOx", "Esri")):
        return None
    import base64

    try:
        if label.startswith("Esri"):
            url = "https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}"
            z = 14
        else:
            year = label[-4:]
            url = (
                "https://tiles.maps.eox.at/wmts/1.0.0/s2cloudless-"
                + year
                + "_3857/default/g/{z}/{y}/{x}.jpg"
            )
            z = 13
        im, rect = mosaic(url, z, 5)
        rgb = np.array(im.resize((2048, 2048), Image.Resampling.LANCZOS, box=rect), dtype=float)
        image = Image.fromarray(np.clip(rgb * 0.94 + 8, 0, 255).astype("uint8"))
        out = io.BytesIO()
        image.save(out, format="JPEG", quality=90)
        terrain = dem(5, ny=201, nx=165)
        return dict(
            jpg=base64.b64encode(out.getvalue()).decode(),
            field=terrain[::2, ::2].round(1).tolist(),
        )
    except Exception as e:
        print("Outside preview unavailable:", e)
        return None


if __name__ == "__main__":
    satellite()
    dem()
