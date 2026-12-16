"""One file for each client. Never embed HD assets into the Safari version."""

from pathlib import Path
import gzip, base64


def viewer(mobile=True):
    vendor = ""
    for name in ("LICENSE", "fflate.LICENSE"):
        vendor += "<!-- " + Path("vendor", name).read_text(encoding="utf8") + "-->\n"
    for name in ("three.min.js", "OrbitControls.js", "GLTFLoader.js", "fflate.js"):
        vendor += (
            "<script>" + Path("vendor", name).read_text(encoding="utf8") + "</script>\n"
        )
    html = Path("viewer.template.html").read_text(encoding="utf8")
    binary = Path(
        "leeds_mobile.glb" if mobile else "leeds_realistic_3d.glb"
    ).read_bytes()
    payload = gzip.compress(binary, compresslevel=5, mtime=0)
    info = (
        Path("cache/mobile.json" if mobile else "cache/map.json")
        .read_text(encoding="utf8")
        .replace("<", r"\u003c")
    )
    html = (
        html.replace("__META__", info)
        .replace("__VENDOR__", vendor)
        .replace("__GLB__", base64.b64encode(payload).decode())
    )
    target = Path("viewer.html" if mobile else "viewer_hd.html")
    target.write_text(html, encoding="utf8")
    print(target, len(html))


if __name__ == "__main__":
    viewer()
    if Path("cache/map.json").exists() and Path("leeds_realistic_3d.glb").exists():
        viewer(False)
