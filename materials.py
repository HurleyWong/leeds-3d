"""High-resolution 2K PBR architectural material synthesis (Albedo + Normal + ORM).

Generates crisp periodic Leeds architectural facades, roofs, stonework, tarmac,
Yorkstone paving, railway tracks, train shed glazing, and botanical foliage.
Each material produces:
  - Albedo RGB (textures/<Name>.png)
  - Tangent-space OpenGL Normal Map (textures/<Name>_normal.png)
  - glTF 2.0 ORM Map: R=AO, G=Roughness, B=Metallic (textures/<Name>_orm.png)
"""

from __future__ import annotations

import random
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

rng = random.Random(782)
noise = np.random.default_rng(813)


def tint(c, k):
    return tuple(max(0, min(255, int(v * k))) for v in c)


def grain(im, scale, seed=None):
    local_rng = np.random.default_rng(seed) if seed is not None else noise
    arr = np.array(im, dtype="float32")
    w, h = im.size
    arr += local_rng.normal(0, scale, (h, w, 1))
    for size, level in [(16, scale * 0.55), (64, scale * 0.45), (192, scale * 0.35)]:
        cloud = Image.fromarray(
            local_rng.normal(128, level, (size, size)).clip(0, 255).astype("uint8")
        ).resize((w, h), Image.Resampling.BICUBIC)
        arr += np.asarray(cloud, dtype="float32")[:, :, None] - 128.0
    return Image.fromarray(arr.clip(0, 255).astype("uint8"))


def height_to_normal(height_f: np.ndarray, strength: float = 2.6) -> Image.Image:
    """Convert periodic float height field [0..1] to tangent-space OpenGL normal map."""
    h = height_f.astype("float32")
    # Periodic central differences so tiling seams stay smooth
    dx = (np.roll(h, -1, axis=1) - np.roll(h, 1, axis=1)) * 0.5 * strength
    dy = (np.roll(h, -1, axis=0) - np.roll(h, 1, axis=0)) * 0.5 * strength
    nx = -dx
    ny = dy  # OpenGL +Y up
    nz = np.ones_like(h)
    inv_len = 1.0 / np.sqrt(nx * nx + ny * ny + nz * nz)
    rgb = np.stack(
        [(nx * inv_len * 0.5 + 0.5), (ny * inv_len * 0.5 + 0.5), (nz * inv_len * 0.5 + 0.5)],
        axis=-1,
    )
    return Image.fromarray((rgb * 255.0).clip(0, 255).astype("uint8"))


def pack_orm(ao: np.ndarray, rough: np.ndarray, metal: np.ndarray) -> Image.Image:
    """Pack R=AO, G=Roughness, B=Metallic (glTF 2.0 + Blender compatible)."""
    a, r, m = np.broadcast_arrays(
        np.asarray(ao, dtype="float32"),
        np.asarray(rough, dtype="float32"),
        np.asarray(metal, dtype="float32"),
    )
    rgb = np.stack([a, r, m], axis=-1)
    return Image.fromarray((rgb * 255.0).clip(0, 255).astype("uint8"))


def _brick_or_stone(size: int, c, stone: bool = False, mortar_tone: float = 1.16):
    """Build crisp brick or dressed ashlar stone albedo + height + roughness arrays."""
    im = Image.new("RGB", (size, size), tint(c, mortar_tone))
    h_im = Image.new("L", (size, size), 55)  # Recessed mortar
    d = ImageDraw.Draw(im)
    hd = ImageDraw.Draw(h_im)

    scale = size // 512
    w, h = (48 * scale, 18 * scale) if stone else (18 * scale, 7 * scale)
    gap = max(2, 2 * scale if stone else scale)

    for row_idx, y in enumerate(range(0, size, h)):
        shift = (row_idx % 2) * (w // 2)
        for x in range(-w + shift, size, w):
            k = rng.uniform(0.90, 1.08) if stone else rng.uniform(0.84, 1.12)
            col = tint(c, k)
            d.rectangle((x, y, x + w - gap, y + h - gap), fill=col)
            # Subtle top highlight and bottom shadow on each ashlar/brick course
            d.line((x, y, x + w - gap, y), fill=tint(col, 1.08), width=max(1, scale // 2))
            d.line(
                (x, y + h - gap, x + w - gap, y + h - gap),
                fill=tint(col, 0.84),
                width=max(1, scale // 2),
            )
            bh = int(rng.uniform(190, 225))
            hd.rectangle((x, y, x + w - gap, y + h - gap), fill=bh)

    return im, np.asarray(h_im, dtype="float32") / 255.0


def _facade_pbr(style: str, c, size: int = 1024):
    """Synthesize realistic multi-bay architectural facade with matched Albedo/Normal/ORM."""
    s = size // 512  # 2 for 1024, 4 for 2048
    stone = style in ("Limestone", "Portland", "Victorian")
    glass = style in ("Curtain", "Steel")
    corten = style == "Corten"
    arena = style == "Arena"
    house = style in ("Terrace", "Row")

    if arena:
        # First Direct Bank Arena: iconic dark green-charcoal diamond faceted cladding
        im = Image.new("RGB", (size, size), (34, 44, 42))
        h_im = Image.new("L", (size, size), 120)
        d = ImageDraw.Draw(im)
        hd = ImageDraw.Draw(h_im)
        step = 64 * s
        for y in range(-step, size + step, step):
            for x in range(-step, size + step, step):
                pts = [
                    (x + step // 2, y),
                    (x + step, y + step // 2),
                    (x + step // 2, y + step),
                    (x, y + step // 2),
                ]
                k = rng.uniform(0.75, 1.35)
                col = tint((44, 62, 56), k)
                d.polygon(pts, fill=col, outline=(22, 28, 28))
                # Faceted inner highlight triangle
                top_tri = [pts[0], pts[1], (x + step // 2, y + step // 2)]
                d.polygon(top_tri, fill=tint(col, 1.18))
                hd.polygon(pts, fill=int(rng.uniform(150, 230)), outline=40)
        im = grain(im, 4)
        hf = np.asarray(h_im, dtype="float32") / 255.0
        rough = np.full((size, size), 0.36, dtype="float32")
        metal = np.full((size, size), 0.58, dtype="float32")
        ao = np.clip(0.68 + 0.32 * hf, 0.4, 1.0)
        return im, height_to_normal(hf, 3.4), pack_orm(ao, rough, metal)

    if corten:
        # Broadcasting Tower: weathered rusted Corten steel panels + deep dark bronze windows
        im = Image.new("RGB", (size, size), (146, 56, 30))
        h_im = Image.new("L", (size, size), 185)
        d = ImageDraw.Draw(im)
        hd = ImageDraw.Draw(h_im)
        # Vertical weathered steel panels
        pw = 32 * s
        ph = 128 * s
        for r in range(4):
            y0 = r * ph
            for x0 in range(0, size, pw):
                col = tint((164, 64, 34), rng.uniform(0.82, 1.16))
                d.rectangle((x0 + s, y0 + s, x0 + pw - s, y0 + ph - s), fill=col)
                d.line((x0, y0, x0, y0 + ph), fill=(82, 32, 18), width=s)
                hd.rectangle((x0 + s, y0 + s, x0 + pw - s, y0 + ph - s), fill=200)
                hd.line((x0, y0, x0, y0 + ph), fill=60, width=s)
        rough = np.full((size, size), 0.72, dtype="float32")
        metal = np.full((size, size), 0.42, dtype="float32")
        ao = np.full((size, size), 0.94, dtype="float32")
    elif glass:
        im = Image.new("RGB", (size, size), tint(c, 0.55))
        h_im = Image.new("L", (size, size), 210)
        rough = np.full((size, size), 0.34, dtype="float32")
        metal = np.full((size, size), 0.55, dtype="float32")
        ao = np.full((size, size), 0.95, dtype="float32")
    else:
        im, hf_base = _brick_or_stone(size, c, stone=stone, mortar_tone=1.16 if not stone else 0.88)
        h_im = Image.fromarray((hf_base * 255).astype("uint8"))
        rough = np.full((size, size), 0.86 if not stone else 0.80, dtype="float32")
        metal = np.full((size, size), 0.02, dtype="float32")
        ao = np.clip(0.75 + 0.25 * hf_base, 0.5, 1.0)

    d = ImageDraw.Draw(im)
    hd = ImageDraw.Draw(h_im)

    def rect(x, y, w, h, col):
        d.rectangle((x, y, x + w - 1, y + h - 1), fill=col)

    def hrect(x, y, w, h, val):
        hd.rectangle((x, y, x + w - 1, y + h - 1), fill=val)

    cell = 128 * s
    for row in range(4):
        y = cell * row
        # Floor stringcourses / cornices / spandrel ledges
        if not glass and not corten:
            rect(0, y, size, 5 * s, tint(c, 0.58))
            rect(0, y + 5 * s, size, 3 * s, tint(c, 0.74))
            rect(0, y + 121 * s, size, 7 * s, tint(c, 1.15))
            hrect(0, y + 121 * s, size, 7 * s, 245)
            hrect(0, y, size, 4 * s, 90)
            if stone or style == "Campus":
                rect(0, y + 104 * s, size, 17 * s, tint(c, 0.94))
                rect(0, y + 105 * s, size, 2 * s, tint(c, 0.72))
                hrect(0, y + 104 * s, size, 17 * s, 225)
        elif corten:
            rect(0, y + 116 * s, size, 12 * s, (98, 42, 24))
            hrect(0, y + 116 * s, size, 12 * s, 230)

        for col_idx in range(4):
            x = cell * col_idx
            if glass:
                w = 118 * s
                h = 94 * s
                u = x + 5 * s
                v = y + 6 * s
                # Dark anodized aluminum frame + structural spandrel band
                rect(x, y, cell, cell, tint(c, 0.42))
                rect(x + 2 * s, y + 104 * s, cell - 4 * s, 21 * s, tint(c, 0.88))
                rect(x + 2 * s, y + 103 * s, cell - 4 * s, 2 * s, (160, 168, 172))
                hrect(x, y, cell, cell, 235)
                hrect(x + 2 * s, y + 104 * s, cell - 4 * s, 21 * s, 200)
                rough[y + 104 * s : y + 125 * s, x + 2 * s : x + cell - 2 * s] = 0.28
                metal[y + 104 * s : y + 125 * s, x + 2 * s : x + cell - 2 * s] = 0.62
            elif corten:
                # Asymmetric modern deep windows in Corten facade
                w = 56 * s if (row + col_idx) % 2 == 0 else 78 * s
                h = 78 * s
                u = x + 64 * s - w // 2
                v = y + 18 * s
                rect(u - 4 * s, v - 4 * s, w + 8 * s, h + 8 * s, (42, 26, 22))
                hrect(u - 4 * s, v - 4 * s, w + 8 * s, h + 8 * s, 110)
            else:
                w = {
                    "Victorian": 54 * s,
                    "Campus": 98 * s,
                    "Mill": 78 * s,
                    "Limestone": 58 * s,
                    "Portland": 64 * s,
                }.get(style, 60 * s)
                h = (80 if stone else 74) * s
                u = x + 64 * s - w // 2
                v = y + 19 * s

                # Terraced house ground/alternating door bay
                if house and col_idx % 2 == 0 and row == 3:
                    rect(x + 34 * s, y + 16 * s, 60 * s, 112 * s, (206, 192, 168))
                    hrect(x + 34 * s, y + 16 * s, 60 * s, 112 * s, 240)
                    rect(x + 39 * s, y + 22 * s, 50 * s, 106 * s, (26, 30, 32))
                    hrect(x + 39 * s, y + 22 * s, 50 * s, 106 * s, 90)
                    # Fanlight glass
                    rect(x + 42 * s, y + 25 * s, 44 * s, 13 * s, (130, 148, 158))
                    rough[y + 25 * s : y + 38 * s, x + 42 * s : x + 86 * s] = 0.12
                    dc = rng.choice([(36, 58, 72), (104, 34, 34), (42, 66, 48), (38, 42, 46)])
                    rect(x + 42 * s, y + 42 * s, 44 * s, 86 * s, dc)
                    hrect(x + 42 * s, y + 42 * s, 44 * s, 86 * s, 125)
                    for dx in (47 * s, 66 * s):
                        for dy in (48 * s, 90 * s):
                            rect(x + dx, y + dy, 14 * s, 28 * s, tint(dc, 0.72))
                            rect(x + dx + 2 * s, y + dy + 2 * s, 11 * s, 25 * s, tint(dc, 1.15))
                            hrect(x + dx, y + dy, 14 * s, 28 * s, 108)
                    rect(x + 79 * s, y + 79 * s, 4 * s, 4 * s, (226, 184, 96))
                    continue

                trim = tint(c, 1.15) if stone else (196, 179, 152)
                if stone:
                    # Carved pilaster column between windows
                    rect(x, y + 6 * s, 13 * s, 115 * s, tint(c, 0.76))
                    rect(x + 3 * s, y + 6 * s, 9 * s, 115 * s, tint(c, 1.12))
                    hrect(x + 1 * s, y + 6 * s, 11 * s, 115 * s, 238)
                # Recessed reveal + projecting stone lintel & sill
                rect(u - 7 * s, v - 6 * s, w + 14 * s, h + 12 * s, tint(c, 0.62))
                hrect(u - 7 * s, v - 6 * s, w + 14 * s, h + 12 * s, 115)
                rect(u - 8 * s, v - 9 * s, w + 16 * s, 7 * s, trim)
                hrect(u - 8 * s, v - 9 * s, w + 16 * s, 7 * s, 250)
                # Subtle rainwater weathering shadow beneath sill
                rect(u - 7 * s, v + h + 5 * s, w + 14 * s, 7 * s, tint(c, 0.56))
                rect(u - 9 * s, v + h + 1 * s, w + 18 * s, 6 * s, trim)
                hrect(u - 9 * s, v + h + 1 * s, w + 18 * s, 6 * s, 252)

            # Deep dark window shadow perimeter + glass pane
            rect(u - 2 * s, v - 2 * s, w + 4 * s, h + 4 * s, (24, 28, 30))
            hrect(u, v, w, h, 42)  # Deeply recessed glass!
            ao[v : v + h, u : u + w] = 0.72
            rough[v : v + h, u : u + w] = 0.08 if glass else 0.12
            metal[v : v + h, u : u + w] = 0.32 if glass else 0.18

            # Realistic architectural window interior + sky reflection gradient
            lit_room = rng.random() < (0.28 if glass else 0.16)
            shade = rng.uniform(0.68, 1.15)
            if glass:
                shade = rng.uniform(0.84, 1.18) * (0.99 - row * 0.04)
            base_glass = (
                (148, 134, 108)
                if lit_room
                else ((84, 120, 148) if glass else (66, 86, 104))
            )
            # Vectorized smooth gradient + subtle horizontal interior ceiling/desk band
            jj = np.linspace(0.0, 1.0, h, dtype="float32")[:, None]
            grad = shade * (1.22 - 0.58 * jj + 0.14 * (jj < 0.42))
            grad[: max(3, 6 * s), :] *= 0.48  # Top reveal cast shadow
            pane = np.clip(grad[:, :, None] * np.array(base_glass, dtype="float32"), 0, 255).astype("uint8")
            pane = np.repeat(pane, w, axis=1)
            # Subtle interior Venetian blinds on some upper panes
            if not lit_room and rng.random() < 0.36:
                blind_h = rng.randint(10 * s, int(h * 0.55))
                pane[2 * s : blind_h : 3 * s, 2 * s : w - 2 * s] = (146, 149, 144)
            # Subtle diagonal sky specular reflection streak on glass
            if glass:
                yy_p, xx_p = np.mgrid[0:h, 0:w]
                streak = np.exp(-(((xx_p / max(1, w) - 0.55) + 0.65 * (yy_p / max(1, h) - 0.35)) ** 2) * 18.0)
                pane = np.clip(pane.astype("float32") + streak[:, :, None] * 26.0, 0, 255).astype("uint8")
            im.paste(Image.fromarray(pane), (u, v))

            # Crisp window frames, mullions, transoms (raised slightly over glass)
            frame = (212, 210, 198) if (house or style in ("Victorian", "Portland")) else (38, 44, 48)
            fw = max(2, 2 * s)
            rect(u, v, fw, h, frame)
            rect(u + w - fw, v, fw, h, frame)
            rect(u, v, w, fw, frame)
            rect(u, v + int(h * 0.40), w, max(2, 3 * s), frame)
            hrect(u, v + int(h * 0.40), w, max(2, 3 * s), 135)
            if not glass:
                rect(u, v + h - fw - s, w, fw + s, frame)
            for frac in ([0.33, 0.66] if w > 72 * s else [0.5]):
                a = u + round(w * frac)
                rect(a, v, max(2, 3 * s), h, frame)
                hrect(a, v, max(2, 3 * s), h, 145)
                if glass:
                    rect(a + 2 * s, v, s, h, (162, 172, 176))
                    metal[v : v + h, a : a + 3 * s] = 0.72
                    rough[v : v + h, a : a + 3 * s] = 0.25
            if style == "Mill":
                rect(u, v + int(h * 0.70), w, max(2, 2 * s), frame)
                hrect(u, v + int(h * 0.70), w, max(2, 2 * s), 130)

    im = grain(im, 3.2 if glass else 4.2)
    hf = np.asarray(h_im.filter(ImageFilter.GaussianBlur(0.55)), dtype="float32") / 255.0
    nrm = height_to_normal(hf, strength=2.8 if not glass else 2.0)
    orm = pack_orm(ao, rough, metal)
    return im, nrm, orm


def _roof_pbr(c, slate: bool, size: int = 1024):
    s = size // 512
    im = Image.new("RGB", (size, size), tint(c, 0.56))
    h_im = Image.new("L", (size, size), 70)
    d = ImageDraw.Draw(im)
    hd = ImageDraw.Draw(h_im)

    w, h = (16 * s, 12 * s) if slate else (64 * s, 128 * s)
    for row_idx, y in enumerate(range(0, size, h)):
        shift = (row_idx % 2) * (w // 2)
        for x in range(-w + shift, size, w):
            col = tint(c, rng.uniform(0.84, 1.14))
            d.rectangle((x, y, x + w - s, y + h - s), fill=col)
            d.line((x, y, x + w - s, y), fill=tint(col, 1.16), width=max(1, s))
            hd.rectangle((x, y, x + w - s, y + h - s), fill=int(rng.uniform(165, 220)))
            hd.line((x, y + h - s, x + w - s, y + h - s), fill=40, width=max(1, s))

    if not slate:
        # Standing seams & occasional realistic skylight frames on flat/zinc roofs
        for x in range(0, size, 32 * s):
            d.line((x, 0, x, size), fill=tint(c, 0.78), width=s)
            hd.line((x, 0, x, size), fill=235, width=s)
        for _ in range(4):
            x, y = rng.randrange(size - 60 * s), rng.randrange(size - 52 * s)
            d.rectangle((x + 3 * s, y + 4 * s, x + 52 * s, y + 44 * s), (48, 46, 44))
            d.rectangle((x, y, x + 48 * s, y + 40 * s), (176, 174, 166))
            hd.rectangle((x, y, x + 48 * s, y + 40 * s), fill=245)
            for j in range(4):
                d.rectangle(
                    (x + (3 + j * 11) * s, y + 3 * s, x + (11 + j * 11) * s, y + 36 * s),
                    (74, 96, 110),
                )

    im = grain(im, 6.5)
    hf = np.asarray(h_im.filter(ImageFilter.GaussianBlur(0.5)), dtype="float32") / 255.0
    rough = np.full((size, size), 0.62 if slate else 0.76, dtype="float32")
    metal = np.full((size, size), 0.08 if slate else 0.18, dtype="float32")
    ao = np.clip(0.72 + 0.28 * hf, 0.5, 1.0)
    return im, height_to_normal(hf, 3.0), pack_orm(ao, rough, metal)


def _foliage_pbr(size: int = 1024):
    """Crisp multi-leaf botanical foliage texture (high-contrast leaf clusters)."""
    local_rng = np.random.default_rng(915)
    im = Image.new("RGB", (size, size), (140, 152, 134))
    h_im = Image.new("L", (size, size), 85)
    d = ImageDraw.Draw(im)
    hd = ImageDraw.Draw(h_im)

    # Layer 4,500 tiny overlapping leaves for genuine organic leaf texture (no blurry noise!)
    for _ in range(4500):
        cx = int(local_rng.integers(0, size))
        cy = int(local_rng.integers(0, size))
        rx = int(local_rng.integers(6, 18)) * (size // 512)
        ry = int(local_rng.integers(3, 10)) * (size // 512)
        shade = int(local_rng.integers(145, 250))
        # Subtle warm/cool leaf variation (multiplied by vertex color per tree)
        r_c = max(0, min(255, shade + int(local_rng.integers(-14, 14))))
        g_c = max(0, min(255, shade + int(local_rng.integers(-6, 16))))
        b_c = max(0, min(255, shade + int(local_rng.integers(-18, 6))))
        h_v = int(local_rng.integers(135, 250))
        for ox in (-size, 0, size):
            for oy in (-size, 0, size):
                x0, y0 = cx + ox, cy + oy
                if -rx <= x0 <= size + rx and -ry <= y0 <= size + ry:
                    d.ellipse((x0 - rx, y0 - ry, x0 + rx, y0 + ry), fill=(r_c, g_c, b_c))
                    hd.ellipse((x0 - rx, y0 - ry, x0 + rx, y0 + ry), fill=h_v)

    hf = np.asarray(h_im.filter(ImageFilter.GaussianBlur(0.8)), dtype="float32") / 255.0
    rough = np.full((size, size), 0.68, dtype="float32")
    metal = np.zeros((size, size), dtype="float32")
    ao = np.clip(0.55 + 0.45 * hf, 0.45, 1.0)
    return im, height_to_normal(hf, 3.2), pack_orm(ao, rough, metal)


def make(size: int = 1024, save_dir: str | Path = "textures"):
    """Build all PBR texture sets. Returns (albedo_maps, normal_maps, orm_maps)."""
    maps: dict[str, Image.Image] = {}
    normals: dict[str, Image.Image] = {}
    orms: dict[str, Image.Image] = {}

    for k, c in dict(
        Terrace=(136, 70, 48),
        Row=(112, 62, 46),
        Victorian=(164, 128, 92),
        Mill=(130, 64, 44),
        Campus=(148, 78, 54),
        Portland=(214, 202, 176),
        Limestone=(178, 158, 126),
        Curtain=(62, 84, 102),
        Steel=(132, 138, 142),
        Corten=(162, 58, 28),
        Arena=(40, 56, 52),
    ).items():
        maps[k], normals[k], orms[k] = _facade_pbr(k, c, size=size)

    for name, c in dict(
        Slate=(66, 70, 78),
        Clay=(124, 76, 54),
        Zinc=(142, 146, 142),
        Felt=(92, 92, 90),
        AsphaltRoof=(112, 106, 98),
    ).items():
        maps[name], normals[name], orms[name] = _roof_pbr(c, name in ("Slate", "Clay"), size=size)

    # Dressed stone / Ashlar / Stonework
    for key, col in (("Ashlar", (218, 206, 182)), ("Stonework", (166, 142, 114))):
        im, hf = _brick_or_stone(size, col, stone=True, mortar_tone=0.86)
        maps[key] = grain(im, 4.5)
        normals[key] = height_to_normal(hf, 2.4)
        orms[key] = pack_orm(
            np.clip(0.78 + 0.22 * hf, 0.5, 1.0),
            np.full((size, size), 0.78, dtype="float32"),
            np.full((size, size), 0.02, dtype="float32"),
        )

    # Fine tarmac asphalt aggregate
    tarmac = grain(Image.new("RGB", (size, size), (76, 77, 79)), 9.0)
    t_hf = np.asarray(tarmac.convert("L"), dtype="float32") / 255.0
    maps["Tarmac"] = tarmac
    normals["Tarmac"] = height_to_normal(t_hf, 2.2)
    orms["Tarmac"] = pack_orm(
        np.full((size, size), 0.92, dtype="float32"),
        np.clip(0.76 + (t_hf - 0.5) * 0.25, 0.55, 0.95),
        np.full((size, size), 0.02, dtype="float32"),
    )

    # Yorkstone pavers
    s = size // 512
    im = Image.new("RGB", (size, size), (94, 90, 84))
    h_im = Image.new("L", (size, size), 50)
    d = ImageDraw.Draw(im)
    hd = ImageDraw.Draw(h_im)
    for row_idx, y in enumerate(range(0, size, 32 * s)):
        for x in range(-64 * s + (row_idx % 2) * 32 * s, size, 64 * s):
            d.rectangle(
                (x, y, x + 62 * s, y + 30 * s),
                fill=tint((164, 154, 140), rng.uniform(0.90, 1.10)),
            )
            hd.rectangle((x, y, x + 62 * s, y + 30 * s), fill=int(rng.uniform(195, 225)))
    maps["Pavers"] = grain(im, 6.0)
    p_hf = np.asarray(h_im.filter(ImageFilter.GaussianBlur(0.5)), dtype="float32") / 255.0
    normals["Pavers"] = height_to_normal(p_hf, 2.2)
    orms["Pavers"] = pack_orm(
        np.clip(0.78 + 0.22 * p_hf, 0.55, 1.0),
        np.full((size, size), 0.80, dtype="float32"),
        np.full((size, size), 0.02, dtype="float32"),
    )

    # Botanical Foliage
    maps["Foliage"], normals["Foliage"], orms["Foliage"] = _foliage_pbr(size=size)

    folder = Path(save_dir)
    folder.mkdir(exist_ok=True, parents=True)
    for k, v in maps.items():
        v.save(folder / f"{k}.png")
        if k in normals:
            normals[k].save(folder / f"{k}_normal.png")
        if k in orms:
            orms[k].save(folder / f"{k}_orm.png")
    return maps, normals, orms
