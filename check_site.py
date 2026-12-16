"""Compare the deployed pages and all their model chunks to the build."""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import requests
from urllib.parse import urljoin
import sys, time


def verify(site, root):
    files = [
        root / "index.html",
        root / "hd.html",
        *sorted((root / "assets").glob("*.bin")),
    ]
    if len(files) < 4:
        raise ValueError("Run python build_site.py first")

    def check(f):
        path = {"index.html": "", "hd.html": "hd"}.get(
            f.name, f.relative_to(root).as_posix()
        )
        for retry in range(3):
            try:
                with requests.get(
                    urljoin(site.rstrip("/") + "/", path), timeout=45
                ) as res:
                    res.raise_for_status()
                    data = res.content
                if data != f.read_bytes():
                    raise ValueError("Published content differs for " + str(f))
                return len(data)
            except (OSError, ValueError):
                if retry == 2:
                    raise
                time.sleep(retry + 1)

    with ThreadPoolExecutor(4) as pool:
        print(
            "Verified", sum(pool.map(check, files)), "bytes across", len(files), "files"
        )


if __name__ == "__main__":
    verify(
        sys.argv[1],
        Path(sys.argv[2])
        if len(sys.argv) > 2
        else Path(__file__).resolve().parent / "dist",
    )
