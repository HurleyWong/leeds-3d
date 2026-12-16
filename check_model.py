"""Offline checks using the Python standard library, without Three.js."""

import gzip, base64, json, struct, hashlib
from pathlib import Path
from collections import Counter

root = Path(__file__).resolve().parent
for glb, viewer in [
    ("leeds_mobile.glb", "viewer.html"),
    ("leeds_realistic_3d.glb", "viewer_hd.html"),
]:
    print(glb)
    raw = (root / glb).read_bytes()
    magic, version, total, n, kind = struct.unpack_from("<4sIII4s", raw)
    assert magic == b"glTF" and version == 2 and total == len(raw) and kind == b"JSON"
    doc = json.loads(raw[20 : 20 + n])
    length, chunk = struct.unpack_from("<I4s", raw, 20 + n)
    assert chunk == b"BIN\0" and 28 + n + length == total
    assert all("uri" not in b for b in doc["buffers"])
    formats = Counter()
    for img in doc["images"]:
        view = doc["bufferViews"][img["bufferView"]]
        start = 28 + n + view.get("byteOffset", 0)
        mime = img["mimeType"]
        assert (
            raw[start : start + 2]
            == {"image/jpeg": b"\xff\xd8", "image/png": b"\x89P"}[mime]
        )
        formats[mime] += 1
    triangles = 0
    for mesh in doc["meshes"]:
        for p in mesh["primitives"]:
            triangles += doc["accessors"][p["indices"]]["count"] // 3
            surface = doc["materials"][p["material"]]["pbrMetallicRoughness"]
            if "baseColorTexture" in surface:
                uv = doc["accessors"][p["attributes"]["TEXCOORD_0"]]
                pos = doc["accessors"][p["attributes"]["POSITION"]]
                assert uv["count"] == pos["count"] and uv["type"] == "VEC2"
    encoded = (
        (root / viewer)
        .read_bytes()
        .split(b'<script id="binary" type="application/octet-stream">', 1)[1]
        .split(b"</script>", 1)[0]
    )
    assert gzip.decompress(base64.b64decode(encoded, validate=True)) == raw
    print(
        "glTF",
        version,
        "triangles",
        triangles,
        "materials",
        len(doc["materials"]),
        dict(formats),
    )
    print("Viewer identical. SHA-256", hashlib.sha256(raw).hexdigest())

    info = json.loads(
        (root / "cache" / ("mobile.json" if "mobile" in glb else "map.json")).read_text(
            encoding="utf8"
        )
    )
    survey = {
        el["id"]: int(el["tags"]["step_count"])
        for el in json.loads(
            gzip.decompress((root / "leeds.osm.json.gz").read_bytes())
        )["elements"]
        if el["type"] == "way" and el["id"] in (444572649, 444572650)
    }
    assert len(survey) == 2
    for oid, count in survey.items():
        route = info["steps"]["w" + str(oid)]
        assert len(route["risers"]) == route["count"] == count
        assert all(
            b[0] > a[0] and b[1] > a[1]
            for a, b in zip(route["risers"], route["risers"][1:])
        )
        assert route["profile"][-1][2] == count
    nfaces = sum(
        doc["accessors"][part["indices"]]["count"] // 3
        for m in doc["meshes"]
        for part in m["primitives"]
        if doc["materials"][part["material"]]["name"] == "StairRiser"
    )
    assert nfaces == 2 * sum(survey.values())
    print("OSM step counts and GLB riser faces", survey, nfaces)
