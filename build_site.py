"""Publish just the two pages and cached, content-addressed gzip chunks."""

from pathlib import Path
import base64
import hashlib
import gzip
import json
import sys

ROOT = Path(__file__).resolve().parent
CHUNK = 2 * 1024 * 1024
LOADER = """
 const parts=__PARTS__;
 const dst=new Uint8Array(__SIZE__);
 let next=0,received=0;
 async function transfer(){
  while(next<parts.length){
   const [file,off,len]=parts[next++];
   for(let attempt=0;attempt<3;attempt++){
    const ctrl=new AbortController(),timeout=setTimeout(()=>ctrl.abort(),45000);
    try{
     const r=await fetch('./assets/'+file,{signal:ctrl.signal,cache:attempt?'reload':'default'});
     if(!r.ok)throw Error('HTTP '+r.status);
     const bytes=new Uint8Array(await r.arrayBuffer());
     if(bytes.length!==len)throw Error('Incomplete download');
     dst.set(bytes,off);received+=len;
     $('status').textContent='正在载入地图 · '+Math.floor(received*100/dst.length)+'%';
     break
    }catch(e){
     if(attempt===2)throw e;
     await new Promise(ok=>setTimeout(ok,600*(attempt+1)))
    }finally{clearTimeout(timeout)}
   }
  }
 }
 await Promise.all(Array.from({length:Math.min(parts.length,4)},transfer));
 """


def build(target):
    target = Path(target).resolve()
    if target == ROOT:
        raise ValueError("Use a separate output directory")
    assets = target / "assets"
    assets.mkdir(exist_ok=True, parents=True)
    used = set()
    for page, name, model, other in (
        (
            "viewer.html",
            "index.html",
            "leeds_mobile.glb",
            '<a href="./hd">切换高清版（桌面）</a>',
        ),
        (
            "viewer_hd.html",
            "hd.html",
            "leeds_realistic_3d.glb",
            '<a href="./">切换轻量版（手机）</a>',
        ),
    ):
        source = (ROOT / page).read_text(encoding="utf8")
        a, rest = source.split(
            '<script id="binary" type="application/octet-stream">', 1
        )
        encoded, b = rest.split("</script>", 1)
        payload = base64.b64decode(encoded, validate=True)
        if gzip.decompress(payload) != (ROOT / model).read_bytes():
            raise ValueError("Run python pack.py before publishing")
        parts = []
        for pos in range(0, len(payload), CHUNK):
            chunk = payload[pos : pos + CHUNK]
            f = hashlib.sha256(chunk).hexdigest()[:26] + ".bin"
            parts.append([f, pos, len(chunk)])
            (assets / f).write_bytes(chunk)
            used.add(f)
        before, after = b.split(" let src=$('binary')", 1)
        keep = after[after.index("if(window.DecompressionStream)") :]
        loader = LOADER.replace("__PARTS__", json.dumps(parts)).replace(
            "__SIZE__", str(len(payload))
        )
        web = a + before + loader + keep
        web = web.replace("</summary>", "</summary><p>" + other + "</p>", 1)
        web = web.replace(
            "<title>", '<meta name="robots" content="noindex,nofollow"><title>', 1
        )
        (target / name).write_text(web, encoding="utf8")
        print(name, len(parts), "model chunks", len(payload), "bytes")
    for f in assets.glob("*.bin"):
        if (
            f.name not in used
            and len(f.stem) == 26
            and all(v in "0123456789abcdef" for v in f.stem)
        ):
            f.unlink()
    settings = {
        "framework": None,
        "cleanUrls": True,
        "headers": [
            {
                "source": "/assets/(.*)",
                "headers": [
                    {
                        "key": "Cache-Control",
                        "value": "public, max-age=31536000, immutable",
                    }
                ],
            },
            {
                "source": "/(.*)",
                "headers": [
                    {"key": "X-Robots-Tag", "value": "noindex, nofollow"},
                    {"key": "X-Content-Type-Options", "value": "nosniff"},
                ],
            },
        ],
    }
    (target / "vercel.json").write_text(
        json.dumps(settings, indent=2) + "\n", encoding="utf8"
    )
    (target / ".vercelignore").write_text(
        ".env*\n*.py\n.git\n*.glb\ncache\n",
        encoding="utf8",
    )


if __name__ == "__main__":
    build(sys.argv[1] if len(sys.argv) > 1 else ROOT / "dist")
