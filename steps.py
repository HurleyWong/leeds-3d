"""Westfield Road steps. Distances in metres in the local east/north plane."""

import math
import numpy as np
from PIL import Image, ImageDraw
from pathlib import Path
import trimesh as tm

MAIN = "w444572649"
LOWER = "w444572650"


def build(
    features,
    ground,
    elevation,
    X,
    Y,
    mobile,
    add,
    block,
    quads,
    maps,
    palette,
    leafcolors,
):
    ways = {i: (t, g) for k, t, i, g in features if i in (MAIN, LOWER)}
    if len(ways) != 2:
        raise ValueError(
            "Incomplete Westfield Road steps. Restore the bundled OSM snapshot."
        )
    rnd = np.random.default_rng(4420375267)
    palette.update(
        TreadEdge="bdb6a8",
        Ledger="85796a",
        Handrail="373c39",
        RailSleeve="9da49e",
        LampWhite="fff5cf",
        Board="715640",
        PathLight="303537",
    )
    # Mottled concrete with dark aggregate and a worn band at the leading edge.
    tex = rnd.normal(0, 10, (512, 512))
    for size, scale in [(12, 5), (64, 6), (170, 8)]:
        tex += np.asarray(
            Image.fromarray(
                rnd.normal(0, scale, (size, size)).astype("float32")
            ).resize((512, 512), 3)
        )
    c = np.clip(tex[:, :, None] + [166, 159, 146], 0, 255).astype("uint8")
    maps["Concrete"] = Image.fromarray(c)
    stone = Image.new("RGB", (512, 512), "#554e45")
    dr = ImageDraw.Draw(stone)
    for j in range(8):
        for i in range(-1, 5):
            xx = 128 * i + 64 * (j % 2)
            yy = j * 64
            col = tuple(
                int(x) for x in np.array([132, 116, 94]) * rnd.uniform(0.73, 1.1)
            )
            dr.rectangle((xx, yy, xx + 123, yy + 59), fill=col)
            dr.line((xx, yy, xx + 123, yy), fill="#af9f89", width=3)
    maps["BankStone"] = Image.fromarray(
        np.clip(np.array(stone) + tex[:, :, None], 0, 255).astype("uint8")
    )
    # A separate vertical UV strip puts the pale abraded lip and the dark
    # contact line on the front. They remain readable at a shallow angle.
    rows = np.arange(512)[:, None, None] % 64
    face = (
        tex[:, :, None]
        + [115, 107, 97]
        + rnd.normal(0, 5, (8, 1, 1)).repeat(64, axis=0)
    )
    face += np.where(
        rows < 11, 54.0, np.where(rows < 16, -17.0, -24.0 * (rows / 64) ** 4)
    )
    face += np.cos(np.arange(512)[None, :, None] * 0.23) * 2.0
    maps["StairRiser"] = Image.fromarray(np.clip(face, 0, 255).astype("uint8"))
    for key in ("Concrete", "BankStone", "StairRiser"):
        maps[key].save(Path("textures") / (key + ".png"))
    shape = tm.creation.icosphere(subdivisions=0)
    route = {}

    def tube(a, b, r, material, n=8):
        delta = b - a
        axis = delta / np.linalg.norm(delta)
        ref = [0, 0, 1] if abs(axis[2]) < 0.9 else [1, 0, 0]
        u = np.cross(axis, ref)
        u /= np.linalg.norm(u)
        v = np.cross(axis, u)
        i = np.arange(n)
        j = (i + 1) % n
        w = i[:, None] * 2 * math.pi / n
        radial = r * (u * np.cos(w) + v * np.sin(w))
        add(
            material,
            np.vstack([a + radial, b + radial, a, b]),
            np.vstack(
                [
                    np.c_[i, j, j + n],
                    np.c_[i, j + n, i + n],
                    np.c_[i * 0 + 2 * n, j, i],
                    np.c_[i * 0 + 2 * n + 1, i + n, j + n],
                ]
            ),
        )

    def terrain(xy):
        # Identical triangle interpolation to each LOD's terrain, not a bilinear approximation.
        g = elevation[::4, ::3] if mobile else elevation
        col = (X + xy[0]) * (g.shape[1] - 1) / (2 * X)
        row = (Y - xy[1]) * (g.shape[0] - 1) / (2 * Y)
        i, j = int(col), int(row)
        a, b = col - i, row - j
        if a + b <= 1:
            return g[j, i] * (1 - a - b) + g[j, i + 1] * a + g[j + 1, i] * b
        return (
            g[j + 1, i + 1] * (a + b - 1)
            + g[j + 1, i] * (1 - a)
            + g[j, i + 1] * (1 - b)
        )

    for oid in (MAIN, LOWER):
        tag, g = ways[oid]
        length = g.length
        major = oid == MAIN
        start = np.array(g.coords[0])
        u = (np.array(g.coords[-1]) - start) / length
        side = np.array([-u[1], u[0]])
        angle = math.atan2(u[1], u[0])
        half = 1.56 if major else 1.24
        total = int(tag["step_count"])
        flights = [
            len(group) for group in np.array_split(np.arange(total), 6 if major else 2)
        ]
        lo, hi = (3.22, length - 3.3) if major else (6.3, length - 4.7)
        landing = 1.78 if major else hi - lo - 6 * 0.39
        depth = (hi - lo - (len(flights) - 1) * landing) / total

        def xy(s, d=0):
            return start + u * s + side * d

        def pt(s, d, z):
            return np.r_[xy(s, d), z]

        def grade(s):
            return (
                max(
                    float(ground(*xy(s))),
                    max(terrain(xy(s, d)) for d in [-half, 0, half]),
                )
                + 0.17
            )

        def flat(a, b, z0, z1, w):
            q = np.array([pt(a, -w, z0), pt(b, -w, z1), pt(b, w, z1), pt(a, w, z0)])
            quads("Concrete", q, q[:, :2] / 2.4)

        # The lines extend to the road centrelines. Keep the carriageways clear.
        cursor = lo
        profile = []
        risers = []
        count = 0
        prev = grade(lo)
        lower = lo - 0.44 if major else 5.18
        upper = hi + 0.37 if major else length - 2.99
        flat(lower, lo, grade(lower) + 0.09, prev, half)
        for flight, n in enumerate(flights):
            end = cursor + n * depth
            z0 = prev
            z1 = grade(min(hi, end + landing))
            if not major:
                # Split the lower approach into two short flights and a sloped path.
                z1 = z0 + 0.40 if flight == 0 else grade(hi)
            rise = (z1 - z0) / n
            assert 0.045 < rise < 0.23, (flight, n, rise)
            profile.append([cursor, z0, count])
            for j in range(n):
                a, b = cursor + j * depth, cursor + (j + 1) * depth
                z = z0 + (j + 1) * rise
                # Separate horizontal tread, visible vertical riser, and worn nosing.
                flat(a + 0.034, b, z, z, half)
                quads(
                    "TreadEdge",
                    [
                        pt(a, -half, z),
                        pt(a + 0.034, -half, z),
                        pt(a + 0.034, half, z),
                        pt(a, half, z),
                    ],
                )
                quads(
                    "StairRiser",
                    [
                        pt(a, half, z - rise),
                        pt(a, -half, z - rise),
                        pt(a, -half, z),
                        pt(a, half, z),
                    ],
                    np.array([[0, 0.005], [1, 0.005], [1, 0.121], [0, 0.121]])
                    + [0, (count % 8) / 8],
                )
                for sign in [-1, 1]:
                    d = sign * half
                    q = [
                        pt(a, d, z - 0.85),
                        pt(b, d, z - 0.85),
                        pt(b, d, z),
                        pt(a, d, z),
                    ]
                    quads("Ledger", q if sign == -1 else q[::-1])
                count += 1
                risers.append([a, z])
                for s0 in [a, b - 0.002]:
                    assert (
                        z > max(terrain(xy(s0, d)) for d in [-half, 0, half]) + 0.01
                    ), (s0, z)
            profile.append([end, z1, count])
            cursor = end
            if flight < len(flights) - 1:
                cursor += landing
                znext = z1 if major else grade(hi) - 0.40
                flat(end, cursor, z1, znext, half)
                z1 = znext
            prev = z1
        assert count == total and abs(cursor - hi) < 1e-6
        flat(hi, upper, prev, grade(upper) + 0.06, half)
        ds, zs, _ = np.array(profile).T

        def height(a):
            return np.interp(a, ds, zs)

        for a, b in zip(profile, profile[1:]):
            sa, za, _ = a
            sb, zb, _ = b
            for sign in (-1, 1):
                inner = sign * (half - 0.02)
                outer = sign * (half + 0.30)
                lip = 0.18 if sign < 0 else 0.27
                q = np.array(
                    [
                        pt(sa, inner, za - 0.97),
                        pt(sb, inner, zb - 0.97),
                        pt(sb, inner, zb + lip),
                        pt(sa, inner, za + lip),
                    ]
                )
                if sign < 0:
                    q = q[::-1]
                quads("BankStone", q, np.c_[q[:, :2] @ u, q[:, 2]] / 2.7)
                q = [
                    pt(sa, inner, za + lip),
                    pt(sb, inner, zb + lip),
                    pt(sb, outer, zb + lip),
                    pt(sa, outer, za + lip),
                ]
                quads("Ledger", q if sign > 0 else q[::-1])
                q = np.array(
                    [
                        pt(sa, outer, za - 0.96),
                        pt(sb, outer, zb - 0.96),
                        pt(sb, outer, zb + lip),
                        pt(sa, outer, za + lip),
                    ]
                )
                if sign > 0:
                    q = q[::-1]
                quads("BankStone", q, np.c_[q[:, :2] @ u, q[:, 2]] / 2.7)
            if major:
                # Centre rail with joined slopes and level sections across landings.
                for d in [0, -half - 0.06]:
                    tube(pt(sa, d, za + 0.93), pt(sb, d, zb + 0.93), 0.048, "Handrail")
                    for t in np.linspace(
                        sa, sb, max(2, math.ceil((sb - sa) / 1.65) + 1)
                    )[:-1]:
                        z = height(t)
                        tube(pt(t, d, z - 0.06), pt(t, d, z + 0.93), 0.038, "Handrail")
                        tube(
                            pt(t, d, z + 0.10), pt(t, d, z + 0.17), 0.065, "RailSleeve"
                        )
        if major:
            for a in [lo, hi]:
                for d in [0, -half - 0.06]:
                    tube(
                        pt(a, d, height(a) - 0.04),
                        pt(a, d, height(a) + 0.93),
                        0.045,
                        "Handrail",
                    )
            for t in [lo + 3.4, lo + 22.3, hi - 4.1]:
                z = height(t)
                tube(
                    pt(t, half + 0.53, z - 0.92),
                    pt(t, half + 0.53, z + 4.35),
                    0.065,
                    "PathLight",
                )
                tube(
                    pt(t, half + 0.53, z + 4.35),
                    pt(t, half - 0.14, z + 4.35),
                    0.046,
                    "PathLight",
                )
                block(
                    *xy(t, half - 0.29),
                    0.36,
                    0.77,
                    z + 4.31,
                    z + 4.43,
                    "Handrail",
                    angle,
                )
                block(
                    *xy(t, half - 0.29),
                    0.31,
                    0.62,
                    z + 4.28,
                    z + 4.31,
                    "LampWhite",
                    angle,
                )
            for sign in [1, -1]:
                for t in np.arange(lo + 0.55, hi - 0.6, 0.39 if mobile else 0.25):
                    if sign == 1 and 20 < t < 23:
                        continue
                    d = sign * (half + 0.83 + rnd.uniform(0, 0.55))
                    h = rnd.uniform(0.64, 1.12) + 0.27 * math.sin(t * 0.81)
                    hue = rnd.choice(
                        [
                            [46, 79, 43],
                            [86, 104, 51],
                            [65, 95, 53],
                            [60, 75, 30],
                            [86, 73, 44],
                        ]
                    )
                    points = shape.vertices * rnd.uniform(0.82, 1.24, (12, 1))
                    pts = points * [0.68, 0.63, h] + pt(
                        t, d, height(t) + h * 0.26 - 0.08
                    )
                    colors = np.clip(
                        (1.08 + points[:, 2:] * 0.57) * hue, 0, 255
                    ).astype("uint8")
                    # UVs in the slope plane avoid stretching the texture into
                    # streaks parallel to the eye at ground level.
                    leafcolors.append(colors)
                    add(
                        "Foliage",
                        pts,
                        shape.faces,
                        np.c_[pts[:, :2] @ u, pts[:, 2]] / 1.42,
                    )
                    # Small leafy sprigs break up the silhouette of the hedge.
                    for _ in range(2 if mobile else 4):
                        # Anchor each tuft inside the parent crown.
                        heading = u * rnd.uniform(-0.64, 0.64) - sign * side
                        direction = np.r_[heading, rnd.uniform(0.1, 1.9)]
                        pos = (
                            pts[np.argmax(points @ direction)] * 0.93
                            + pts.mean(axis=0) * 0.07
                        )
                        v = shape.vertices * rnd.uniform(0.7, 1.32, (12, 1))
                        small = pos + v * rnd.uniform(0.15, 0.34)
                        c = np.clip(
                            (1.22 + v[:, 2:] * 0.49) * hue * rnd.uniform(0.85, 1.37),
                            0,
                            255,
                        )
                        leafcolors.append(c.astype("uint8"))
                        add(
                            "Foliage",
                            small,
                            shape.faces,
                            np.c_[small[:, :2] @ u, small[:, 2]] / 1.23,
                        )
            # Visual screen along the garden edge.
            for t in np.arange(lo + 1, hi - 2, 2):
                z = height(t)
                block(*xy(t, 2.85), 0.105, 0.105, z - 1, z + 1.05, "Board", angle)
                for h in (0.36, 0.82):
                    tube(
                        pt(t, 2.85, z + h),
                        pt(t + 2, 2.85, height(t + 2) + h),
                        0.065,
                        "Board",
                        5,
                    )
        route[oid] = dict(
            start=start.tolist(),
            axis=u.tolist(),
            profile=profile,
            risers=risers,
            count=total,
            length=length,
        )
        print(
            "Steps",
            oid,
            count,
            len(flights),
            "flights",
            round(profile[-1][1] - profile[0][1], 2),
            "m rise",
        )
    return route
