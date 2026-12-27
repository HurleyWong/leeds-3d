"""XYZ tiles and north-up raster cache. Custom imagery must permit offline use."""

import math, os, io, time, hashlib
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
import requests
from PIL import Image
import numpy as np
from scipy.ndimage import gaussian_filter, map_coordinates
from pyproj import Transformer

UA = {"User-Agent": "Mozilla/5.0 (compatible; Google-Agent; +https://developers.google.com/crawling/docs/crawlers-fetchers/google-agent)"}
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


def mosaic(url, z, extent=1):
    n = 2**z

    def pixel(x, y):
        return ((x / 40075016.68557849 + 0.5) * n, (0.5 - y / 40075016.68557849) * n)

    dx = (right - left) * (extent - 1) * 0.5
    dy = (top - bottom) * (extent - 1) * 0.5
    a, b = pixel(left - dx, top + dy)
    c, d = pixel(right + dx, bottom - dy)
    i, j = int(a), int(b)
    keys = [(x, y) for y in range(j, int(d) + 1) for x in range(i, int(c) + 1)]
    if len(keys) > 600:
        raise ValueError("Use zoom <=18")
    folder = cache / hashlib.sha256(url.encode()).hexdigest()[:10]
    folder.mkdir(exist_ok=True)

    def tile(k):
        x, y = k
        path = folder / f"{z}_{x}_{y}.tile"
        for attempt in range(4):
            try:
                if path.exists():
                    buf = path.read_bytes()
                else:
                    r = requests.get(url.format(z=z, x=x, y=y), headers=UA, timeout=(6, 18))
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
                time.sleep(2**attempt)

    tile(keys[0])
    out = Image.new("RGB", ((int(c) - i + 1) * 256, (int(d) - j + 1) * 256))
    with ThreadPoolExecutor(max_workers=4) as pool:
        for (x, y), im in zip(keys, pool.map(tile, keys)):
            out.paste(im, ((x - i) * 256, (y - j) * 256))
    return out, tuple(v * 256 for v in (a - i, b - j, c - i, d - j))


def satellite():
    for url, z, label in [
        (
            os.getenv("LEEDS_XYZ"),
            int(os.getenv("LEEDS_Z", "18")),
            os.getenv("LEEDS_CREDIT", "Custom XYZ"),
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
            print("Imagery", label, im.size)
            return im.resize((3376, 4096), Image.Resampling.BICUBIC, box=rect), label
        except Exception as e:
            print("Imagery unavailable:", type(e).__name__)
    print("WARNING: falling back to vector terrain")
    return Image.new("RGB", (3376, 4096), (118, 115, 109)), "OSM · 无卫星影像"


def dem(extent=1):
    try:
        im, (a, b, c, d) = mosaic(
            "https://s3.amazonaws.com/elevation-tiles-prod/terrarium/{z}/{x}/{y}.png",
            14,
            extent,
        )
        v = np.array(im, dtype=float) @ [256, 1, 1 / 256] - 32768
        field = map_coordinates(
            gaussian_filter(v, 4.8),
            np.mgrid[b - 0.5 : d - 0.5 : 401j, a - 0.5 : c - 0.5 : 331j],
            order=1,
            mode="nearest",
        )
        print("Elevation", field.min(), field.max())
        return field - field[200, 165]
    except Exception as e:
        print("Flat terrain fallback:", e)
        return np.zeros((401, 331))


if __name__ == "__main__":
    satellite()
    dem()


def surroundings(label):
    if not label.startswith(("EOx", "Esri")):
        return None
    import base64

    try:
        if label.startswith("Esri"):
            url = "https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}"
        else:
            year = label[-4:]
            url = (
                "https://tiles.maps.eox.at/wmts/1.0.0/s2cloudless-"
                + year
                + "_3857/default/g/{z}/{y}/{x}.jpg"
            )
        im, rect = mosaic(url, 13, 5)
        rgb = np.array(im.resize((1024, 1024), 3, box=rect), dtype=float)
        image = Image.fromarray((rgb * 0.73 + 37).astype("uint8"))
        out = io.BytesIO()
        image.save(out, format="JPEG", quality=92)
        terrain = dem(5)
        return dict(
            jpg=base64.b64encode(out.getvalue()).decode(),
            field=terrain[::2, ::2].round(1).tolist(),
        )
    except Exception as e:
        print("Outside preview unavailable:", e)
        return None
