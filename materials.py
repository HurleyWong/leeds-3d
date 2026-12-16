"""Hand-coded periodic masonry, mullions, glazing, slate, felt and street finishes."""

from PIL import Image, ImageDraw
import numpy as np
from pathlib import Path
import random

rng = random.Random(782)
noise = np.random.default_rng(813)


def tint(c, k):
    return tuple(max(0, min(255, int(v * k))) for v in c)


def grain(im, scale):
    arr = np.array(im).astype("float32")
    w, h = im.size
    arr += noise.normal(0, scale, (h, w, 1))
    for size, level in [(12, scale * 0.6), (64, scale * 0.5)]:
        cloud = Image.fromarray(
            noise.normal(128, level, (size, size)).clip(0, 255).astype("uint8")
        ).resize((w, h), 3)
        arr += np.asarray(cloud, dtype="float32")[:, :, None] - 128
    return Image.fromarray(arr.clip(0, 255).astype("uint8"))


def masonry(c, stone=False):
    im = Image.new("RGB", (512, 512), tint(c, 1.19))
    d = ImageDraw.Draw(im)
    w, h = (45, 16) if stone else (16, 6)
    for y in range(0, 512, h):
        for x in range(-w + (y // h % 2) * w // 2, 512, w):
            d.rectangle((x, y, x + w - 2, y + h - 2), tint(c, rng.uniform(0.88, 1.09)))
            d.line((x, y + h - 2, x + w - 2, y + h - 2), tint(c, 0.84))
    return im


def facade(style, c):
    stone = style in ("Limestone", "Portland", "Victorian")
    glass = style in ("Curtain", "Steel")
    house = style in ("Terrace", "Row")
    im = masonry(c, stone)
    d = ImageDraw.Draw(im)

    def rect(x, y, w, h, col):
        d.rectangle((x, y, x + w - 1, y + h - 1), col)

    for row in range(4):
        y = 128 * row
        if not glass:
            rect(0, y, 512, 5, tint(c, 0.54))
            rect(0, y + 5, 512, 3, tint(c, 0.72))
            rect(0, y + 122, 512, 6, tint(c, 1.17))
            if stone or style == "Campus":
                rect(0, y + 104, 512, 17, tint(c, 0.92))
                rect(0, y + 105, 512, 2, tint(c, 0.74))
        for col in range(4):
            x = 128 * col
            if glass:
                w = 121
                h = 96
                u = x + 3
                v = y + 5
                rect(x, y, 128, 128, tint(c, 0.6))
                rect(x + 1, y + 107, 126, 16, c)
                rect(x + 1, y + 124, 126, 2, (147, 151, 148))
            else:
                w = {
                    "Victorian": 52,
                    "Campus": 96,
                    "Mill": 78,
                    "Limestone": 58,
                    "Portland": 66,
                }.get(style, 62)
                h = 80 if stone else 73
                u = x + 64 - w // 2
                v = y + 19
                if house and col % 2 == 0 and row % 2:
                    rect(x + 34, y + 17, 60, 111, (202, 187, 161))
                    rect(x + 38, y + 22, 52, 106, (30, 35, 36))
                    rect(x + 41, y + 26, 46, 12, (133, 149, 151))
                    dc = rng.choice([(46, 68, 77), (107, 38, 36), (54, 69, 52)])
                    rect(x + 41, y + 42, 46, 86, dc)
                    for dx in [46, 66]:
                        for dy in [48, 90]:
                            rect(x + dx, y + dy, 15, 30, tint(dc, 0.74))
                            rect(x + dx + 2, y + dy + 2, 12, 28, tint(dc, 1.18))
                    rect(x + 80, y + 79, 4, 4, (222, 174, 97))
                    continue
                trim = tint(c, 1.16) if stone else (191, 171, 144)
                if stone:
                    rect(x, y + 6, 12, 115, tint(c, 0.71))
                    rect(x + 3, y + 6, 9, 115, tint(c, 1.14))
                rect(u - 7, v - 6, w + 14, h + 12, tint(c, 0.65))
                rect(u - 7, v - 8, w + 14, 6, trim)
                rect(u - 7, v + h + 4, w + 15, 6, tint(c, 0.54))
                rect(u - 8, v + h + 1, w + 16, 5, trim)
            rect(u - 2, v - 2, w + 4, h + 4, (32, 36, 37))
            shade = rng.uniform(0.54, 1.18)
            if glass:
                shade = rng.uniform(0.84, 1.18) * (0.98 - row * 0.05)
            for j in range(h):
                r = j / h
                k = shade * (1.13 - 0.62 * r + 0.12 * int(r < 0.45))
                if j < 6:
                    k *= 0.48
                rect(
                    u, v + j, w, 1, tint((91, 126, 149) if glass else (83, 101, 115), k)
                )
            if rng.random() < 0.39:
                for j in range(0, rng.randint(8, 50), 3):
                    rect(u + 2, v + 2 + j, w - 4, 2, (137, 139, 132))
            frame = (156, 157, 144) if house or style == "Victorian" else (43, 50, 52)
            rect(u, v, 3, h, frame)
            rect(u + w - 3, v, 3, h, frame)
            rect(u, v + int(h * 0.39), w, 3, frame)
            if not glass:
                rect(u, v + h - 4, w, 3, frame)
            for frac in [0.33, 0.66] if w > 75 else [0.5]:
                a = u + round(w * frac)
                rect(a, v, 4, h, frame)
                rect(a + 3, v, 1, h, (166, 173, 170))
            if style == "Mill":
                rect(u, v + int(h * 0.7), w, 2, frame)
    return grain(im, 4)


def roof(c, slate):
    im = Image.new("RGB", (512, 512), tint(c, 0.58))
    d = ImageDraw.Draw(im)
    w, h = (14, 10) if slate else (74, 128)
    for y in range(0, 512, h):
        for x in range(-w + (y // h % 2) * w // 2, 512, w):
            d.rectangle([x, y, x + w - 2, y + h - 2], tint(c, rng.uniform(0.86, 1.12)))
            d.line([x, y, x + w - 2, y], tint(c, 1.17))
    if not slate:
        for i in range(5):
            x, y = rng.randrange(446), rng.randrange(456)
            d.rectangle((x + 3, y + 5, x + 53, y + 44), (58, 55, 52))
            d.rectangle((x, y, x + 49, y + 40), (180, 177, 163))
            for j in range(4):
                d.rectangle(
                    (x + 3 + j * 11, y + 3, x + 11 + j * 11, y + 36), (82, 99, 104)
                )
    return grain(im, 8)


def make():
    maps = {}
    for k, c in dict(
        Terrace=(130, 69, 49),
        Row=(108, 61, 46),
        Victorian=(163, 132, 98),
        Mill=(132, 65, 44),
        Campus=(148, 78, 54),
        Portland=(206, 193, 165),
        Limestone=(174, 157, 129),
        Curtain=(66, 85, 100),
        Steel=(137, 141, 140),
    ).items():
        maps[k] = facade(k, c)
    for name, c in dict(
        Slate=(67, 70, 75),
        Clay=(116, 74, 55),
        Zinc=(143, 145, 139),
        Felt=(93, 93, 91),
        AsphaltRoof=(114, 108, 98),
    ).items():
        maps[name] = roof(c, name in ("Slate", "Clay"))
    maps["Ashlar"] = grain(masonry((212, 199, 174), True), 5)
    maps["Stonework"] = grain(masonry((163, 140, 112), True), 6)
    maps["Tarmac"] = grain(Image.new("RGB", (512, 512), (88, 87, 86)), 10)
    im = Image.new("RGB", (512, 512), (95, 92, 89))
    d = ImageDraw.Draw(im)
    for y in range(0, 512, 32):
        for x in range(-64 + (y // 32 % 2) * 32, 512, 64):
            d.rectangle(
                (x, y, x + 62, y + 30), tint((158, 149, 137), rng.uniform(0.9, 1.1))
            )
    maps["Pavers"] = grain(im, 7)
    folder = Path("textures")
    folder.mkdir(exist_ok=True)
    for k, v in maps.items():
        v.save(folder / (k + ".png"))
    return maps
