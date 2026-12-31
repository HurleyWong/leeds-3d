"""UK Environment Agency 1m LiDAR (DTM & First-Return DSM) integration for Leeds.

Data source: Environment Agency National LIDAR Programme 1m Composite (OGL v3.0),
streamed as Cloud Optimized GeoTIFFs via Source Cooperative (Rebalance Earth).
"""

from __future__ import annotations

import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
from pyproj import Transformer
from scipy.ndimage import gaussian_filter, map_coordinates
from shapely.geometry import Polygon, MultiPolygon

LIDAR_DIR = Path("cache/lidar")
DTM_PATH = LIDAR_DIR / "leeds_dtm_1m.tif"
DSM_PATH = LIDAR_DIR / "leeds_dsm_1m.tif"
DTM_CACHE_NPZ = Path("cache/dtm_1m_local.npz")

_BASE_COG = "https://data.source.coop/rebalance-earth/ea-dem/"
_TILES = ("SE23se", "SE23ne", "SE33sw", "SE33nw")
# Generous EPSG:27700 bounds covering W=-1.5695..E=-1.5335, S=53.7885..N=53.8135
_BNG_BOUNDS = (428350, 432450, 430950, 435450)

_to_bng = Transformer.from_crs(3857, 27700, always_xy=True)


def ensure_geotiffs() -> bool:
    """Download 1m DTM and DSM GeoTIFFs for Leeds if absent and rasterio is installed."""
    if DTM_PATH.exists() and DSM_PATH.exists():
        return True
    try:
        import rasterio
        from rasterio.transform import from_origin
        from rasterio.windows import Window, from_bounds
    except ImportError:
        return False

    LIDAR_DIR.mkdir(parents=True, exist_ok=True)
    if Path("/etc/ssl/cert.pem").exists():
        os.environ.setdefault("CURL_CA_BUNDLE", "/etc/ssl/cert.pem")
    os.environ.setdefault("GDAL_HTTP_MULTIRANGE", "YES")
    os.environ.setdefault("GDAL_HTTP_MERGE_CONSECUTIVE_RANGES", "YES")
    os.environ.setdefault("GDAL_DISABLE_READDIR_ON_OPEN", "EMPTY_DIR")
    os.environ.setdefault("CPL_VSIL_CURL_CHUNK_SIZE", "1048576")
    os.environ.setdefault("VSI_CACHE", "TRUE")

    emin, nmin, emax, nmax = _BNG_BOUNDS
    w_out, h_out = emax - emin, nmax - nmin

    for subpath, suffix, out_path in (
        ("DTM/DEFLATE", "DTM", DTM_PATH),
        ("FZ_DSM/DEFLATE", "FZ_DSM", DSM_PATH),
    ):
        if out_path.exists():
            continue
        out = np.full((h_out, w_out), np.nan, dtype="float32")
        crs = None

        def _read(tname: str):
            url = f"/vsicurl/{_BASE_COG}{subpath}/{tname}_{suffix}_1m.tif"
            with rasterio.open(url) as ds:
                b = ds.bounds
                ix0 = max(emin, int(round(b.left)))
                iy0 = max(nmin, int(round(b.bottom)))
                ix1 = min(emax, int(round(b.right)))
                iy1 = min(nmax, int(round(b.top)))
                if ix1 <= ix0 or iy1 <= iy0:
                    return None
                win = from_bounds(ix0, iy0, ix1, iy1, ds.transform)
                r0, c0 = int(round(win.row_off)), int(round(win.col_off))
                data = ds.read(1, window=Window(c0, r0, ix1 - ix0, iy1 - iy0))
                return ix0, iy0, ix1, iy1, data, ds.nodata, ds.crs

        try:
            with ThreadPoolExecutor(max_workers=4) as pool:
                for res in pool.map(_read, _TILES):
                    if res is None:
                        continue
                    ix0, iy0, ix1, iy1, data, nodata, tcrs = res
                    crs = tcrs
                    valid = np.isfinite(data) & (data > -100) & (data < 1000)
                    if nodata is not None:
                        valid &= data != nodata
                    sub = out[nmax - iy1 : nmax - iy0, ix0 - emin : ix1 - emin]
                    sub[valid] = data[valid]
            valid_all = np.isfinite(out)
            if valid_all.mean() < 0.9:
                return False
            transform = from_origin(emin, nmax, 1.0, 1.0)
            with rasterio.open(
                out_path,
                "w",
                driver="GTiff",
                height=h_out,
                width=w_out,
                count=1,
                dtype="float32",
                crs=crs,
                transform=transform,
                nodata=-9999.0,
                compress="deflate",
            ) as dst:
                dst.write(np.where(valid_all, out, -9999.0).astype("float32"), 1)
        except Exception as exc:
            print("EA LiDAR fetch skipped:", exc)
            return False
    return DTM_PATH.exists() and DSM_PATH.exists()


class LeedsLiDAR:
    """Fast 1m DTM / DSM / nDSM sampler aligned to leeds-3d local metric coordinates."""

    def __init__(self, left: float, bottom: float, sx: float, sy: float, X: float, Y: float):
        import rasterio

        self.left = left
        self.bottom = bottom
        self.sx = sx
        self.sy = sy
        self.X = X
        self.Y = Y

        with rasterio.open(DTM_PATH) as ds:
            self.dtm = ds.read(1).astype("float32")
            self.transform = ds.transform
            self.nodata_dtm = ds.nodata
        with rasterio.open(DSM_PATH) as ds:
            self.dsm = ds.read(1).astype("float32")
            self.nodata_dsm = ds.nodata

        # Fill any rare nodata pixels cleanly
        for arr, nd in ((self.dtm, self.nodata_dtm), (self.dsm, self.nodata_dsm)):
            bad = ~np.isfinite(arr) | (arr < -50) | (arr > 500)
            if nd is not None:
                bad |= arr == nd
            if bad.any():
                med = float(np.median(arr[~bad]))
                arr[bad] = med

        self.ndsm = np.maximum(0.0, self.dsm - self.dtm)
        self.e0 = self.transform.c
        self.n0 = self.transform.f
        self.de = self.transform.a  # +1.0 m
        self.dn = self.transform.e  # -1.0 m
        self.H, self.W = self.dtm.shape

        # Compute scene-centre DTM elevation to match existing relative Z convention
        self.origin_dtm = float(self.sample_dtm(np.array([0.0]), np.array([0.0]))[0])

    def local_to_bng(self, x: np.ndarray, y: np.ndarray):
        a = (np.asarray(x, dtype="float64") + self.X) / self.sx + self.left
        b = (np.asarray(y, dtype="float64") + self.Y) / self.sy + self.bottom
        return _to_bng.transform(a, b)

    def _bng_to_rc(self, e: np.ndarray, n: np.ndarray):
        col = (e - self.e0) / self.de - 0.5
        row = (n - self.n0) / self.dn - 0.5
        return row, col

    def sample_dtm(self, x: np.ndarray, y: np.ndarray, relative: bool = False) -> np.ndarray:
        x_arr, y_arr = np.broadcast_arrays(np.asarray(x, dtype="float64"), np.asarray(y, dtype="float64"))
        e, n = self.local_to_bng(x_arr.ravel(), y_arr.ravel())
        row, col = self._bng_to_rc(e, n)
        vals = map_coordinates(self.dtm, [row, col], order=1, mode="nearest").reshape(x_arr.shape)
        return vals - self.origin_dtm if relative else vals

    def sample_ndsm(self, x: np.ndarray, y: np.ndarray) -> np.ndarray:
        x_arr, y_arr = np.broadcast_arrays(np.asarray(x, dtype="float64"), np.asarray(y, dtype="float64"))
        e, n = self.local_to_bng(x_arr.ravel(), y_arr.ravel())
        row, col = self._bng_to_rc(e, n)
        return map_coordinates(self.ndsm, [row, col], order=1, mode="nearest").reshape(x_arr.shape)

    def elevation_grid(self, ny: int = 561, nx: int = 471, smooth_sigma: float = 0.7) -> np.ndarray:
        """Sample a sharp, north-up local DTM elevation grid relative to scene centre."""
        xs = np.linspace(-self.X, self.X, nx)
        ys = np.linspace(self.Y, -self.Y, ny)
        xx, yy = np.meshgrid(xs, ys)
        grid = self.sample_dtm(xx, yy, relative=False)
        if smooth_sigma > 0:
            grid = gaussian_filter(grid, smooth_sigma)
        return (grid - grid[ny // 2, nx // 2]).astype("float32")

    def canopy_grid(self, ny: int = 2784, nx: int = 2372) -> np.ndarray:
        """1m local nDSM raster aligned north-up to local (-X..X, Y..-Y)."""
        xs = np.linspace(-self.X, self.X, nx)
        ys = np.linspace(self.Y, -self.Y, ny)
        xx, yy = np.meshgrid(xs, ys)
        return self.sample_ndsm(xx, yy).astype("float32")

    def building_stats(self, geom) -> dict | None:
        """Measure real LiDAR height, eave height, roof rise, and roof pitch inside a footprint."""
        if geom is None or geom.is_empty:
            return None
        # Shrink slightly to avoid adjacent walls, overhanging trees, or edge drop-offs
        inner = geom.buffer(-0.9)
        if inner.is_empty or inner.area < 4.0:
            inner = geom.buffer(-0.35)
        if inner.is_empty or inner.area < 1.5:
            inner = geom

        minx, miny, maxx, maxy = inner.bounds
        step = 1.0 if inner.area < 2500 else 1.5
        xs = np.arange(minx + 0.5 * step, maxx, step)
        ys = np.arange(miny + 0.5 * step, maxy, step)
        if len(xs) == 0:
            xs = np.array([(minx + maxx) * 0.5])
        if len(ys) == 0:
            ys = np.array([(miny + maxy) * 0.5])
        xx, yy = np.meshgrid(xs, ys)
        px = xx.ravel()
        py = yy.ravel()

        import shapely as s

        mask = s.contains_xy(inner, px, py)
        if mask.sum() < 2:
            c = geom.representative_point()
            px = np.array([c.x])
            py = np.array([c.y])
        else:
            px = px[mask]
            py = py[mask]

        h_vals = self.sample_ndsm(px, py)
        valid_h = np.isfinite(h_vals) & (h_vals > 1.8)
        px = px[valid_h]
        py = py[valid_h]
        h_vals = h_vals[valid_h]
        if len(h_vals) == 0:
            return None

        p25, p50, p75, p90, p95 = np.percentile(h_vals, [25, 50, 75, 90, 95])
        # Roof pitch indicator: sloped roofs have steady rise between median and 95th percentile
        spread = float(p95 - p50)
        eave_h = float(np.clip(p50, 2.5, 160.0))
        peak_h = float(np.clip(p95, eave_h, 160.0))
        roof_rise = float(np.clip(spread, 0.0, 5.5)) if spread > 1.35 else 0.0
        # Detect large multi-tier roof structures (penthouse / stepped wing)
        stepped = bool(geom.area > 350 and (p95 - p25) > 5.0 and len(h_vals) >= 40)

        return {
            "eave_h": round(eave_h, 2),
            "peak_h": round(peak_h, 2),
            "roof_rise": round(roof_rise, 2),
            "p25": round(float(p25), 2),
            "p50": round(float(p50), 2),
            "p75": round(float(p75), 2),
            "p90": round(float(p90), 2),
            "p95": round(float(p95), 2),
            "samples": int(len(h_vals)),
            "stepped": stepped,
            "px": px if stepped else None,
            "py": py if stepped else None,
            "h_vals": h_vals if stepped else None,
        }

    def upper_tiers(self, geom, stats: dict) -> list[tuple[Polygon, float, float]]:
        """Extract clean architecturally-aligned upper roof tiers/penthouses from 1m DSM."""
        if not stats or not stats.get("stepped") or stats.get("px") is None:
            return []
        import math
        import shapely as s
        from shapely.affinity import rotate
        from shapely.ops import unary_union

        px, py, hv = stats["px"], stats["py"], stats["h_vals"]
        base_h = float(np.percentile(hv, 38))
        thresh = base_h + 3.4
        high = hv >= thresh
        if high.sum() < 16 or high.mean() > 0.70:
            return []

        # Align rasterization grid to the building's own principal axis to eliminate diagonal sawtooth!
        mrr = geom.minimum_rotated_rectangle
        mc = np.array(mrr.exterior.coords)
        sides = np.diff(mc, axis=0)
        u_vec = sides[np.argmax(np.linalg.norm(sides, axis=1))]
        ang_deg = math.degrees(math.atan2(u_vec[1], u_vec[0]))
        cx, cy = geom.centroid.x, geom.centroid.y

        # Rotate sample points into building-aligned frame
        rad = math.radians(-ang_deg)
        cs, sn = math.cos(rad), math.sin(rad)
        dx, dy = px[high] - cx, py[high] - cy
        rx = dx * cs - dy * sn
        ry = dx * sn + dy * cs

        step = 1.6 if geom.area < 2500 else 2.2
        gx = np.round(rx / step) * step
        gy = np.round(ry / step) * step
        uniq = np.unique(np.c_[gx, gy], axis=0)
        cells = [s.box(x - 0.52 * step, y - 0.52 * step, x + 0.52 * step, y + 0.52 * step) for x, y in uniq]
        merged_local = unary_union(cells).buffer(-0.35).buffer(0.35).simplify(1.2, preserve_topology=True)
        if merged_local.is_empty:
            return []

        merged = rotate(merged_local, ang_deg, origin=(0, 0))
        from shapely.affinity import translate
        merged = translate(merged, xoff=cx, yoff=cy).intersection(geom.buffer(-0.25))
        if merged.is_empty:
            return []

        polys = [merged] if isinstance(merged, Polygon) else list(merged.geoms) if isinstance(merged, MultiPolygon) else []
        out = []
        for p in polys:
            if p.area < 36.0:
                continue
            # Regularize tiny edge jags while keeping crisp architectural right angles
            p_clean = p.simplify(1.0, preserve_topology=True)
            if p_clean.is_empty or p_clean.area < 30.0:
                continue
            in_p = s.contains_xy(p_clean, px, py)
            if in_p.sum() < 8:
                continue
            tier_h = float(np.percentile(hv[in_p], 88))
            if tier_h - base_h >= 3.2:
                out.append((p_clean, round(base_h, 2), round(tier_h, 2)))
        return out


_INSTANCE: LeedsLiDAR | None = None


def load(left: float, bottom: float, sx: float, sy: float, X: float, Y: float) -> LeedsLiDAR | None:
    global _INSTANCE
    if _INSTANCE is not None:
        return _INSTANCE
    if not ensure_geotiffs():
        return None
    try:
        _INSTANCE = LeedsLiDAR(left, bottom, sx, sy, X, Y)
        print(
            f"Loaded UK EA 1m LiDAR: DTM { _INSTANCE.dtm.shape } "
            f"[{_INSTANCE.dtm.min():.1f}..{_INSTANCE.dtm.max():.1f}m], "
            f"DSM [{_INSTANCE.dsm.min():.1f}..{_INSTANCE.dsm.max():.1f}m]"
        )
        return _INSTANCE
    except Exception as exc:
        print("EA LiDAR load failed:", exc)
        return None
