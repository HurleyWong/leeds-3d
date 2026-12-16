"""Optional acquisition of local CHM subset from a strip-organized BigTIFF."""

import tempfile, time
from pathlib import Path
import requests
from PIL import Image


def download():
    import tifffile, rasterio

    url = "https://dataforgood-fb-data.s3.amazonaws.com/forests/v1/alsgedi_global_v6_float/chm/031311301.tif"

    def part(start, end):
        for i in range(4):
            try:
                r = requests.get(
                    url, headers={"Range": f"bytes={start}-{end - 1}"}, timeout=(10, 60)
                )
                r.raise_for_status()
                if r.status_code == 206 and len(r.content) == end - start:
                    return r.content
            except requests.RequestException:
                time.sleep(1 + i)
        raise IOError("Canopy map range failed")

    with tempfile.TemporaryDirectory() as tmp:
        f = Path(tmp) / "canopy.tif"
        f.write_bytes(part(0, 1060000))
        with tifffile.TiffFile(f) as tf:
            offsets = tf.pages[0].dataoffsets
        lo, hi = offsets[55300], offsets[59300]
        print("CHM byte range", lo, hi, flush=True)
        with open(f, "r+b") as fp:
            fp.seek(lo)
            for i in range(lo, hi, 1500000):
                fp.write(part(i, min(hi, i + 1500000)))
        with rasterio.open(f) as src:
            from rasterio.warp import transform_bounds

            w = src.window(
                *transform_bounds(
                    "EPSG:4326", src.crs, -1.5695, 53.7885, -1.5335, 53.8135
                )
            )
            a = src.read(1, window=w, out_shape=(3946, 3355))
            print("CHM", a.min(), a.max(), a.mean())
            Image.fromarray(a.clip(0, 60).astype("uint8")).save("cache/canopy.png")


if __name__ == "__main__":
    download()
