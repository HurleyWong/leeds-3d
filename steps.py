"""Westfield Road steps (Ninety-Nine Steps). Distances in metres in local east/north plane."""

import math
from pathlib import Path

import numpy as np
import trimesh as tm
from PIL import Image, ImageDraw, ImageFilter

import materials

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
    normals,
    orms,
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
        TreadEdge="c4bdb0",
        Ledger="8d8172",
        Handrail="333836",
        RailSleeve="a2aaa4",
        LampWhite="fff5cf",
        Board="715640",
        PathLight="2d3235",
    )

    tex_size = 512 if mobile else 1024
    s = tex_size // 512

    # High-resolution weathered Yorkshire concrete with fine aggregate + Normal/ORM.
    tex = rnd.normal(0, 9, (tex_size, tex_size))
    for size, scale in [(16 * s, 5), (64 * s, 6), (170 * s, 8)]:
        tex += np.asarray(
            Image.fromarray(
                rnd.normal(0, scale, (size, size)).astype("float32")
            ).resize((tex_size, tex_size), Image.Resampling.BICUBIC)
        )
    c = np.clip(tex[:, :, None] + [168, 161, 148], 0, 255).astype("uint8")
    maps["Concrete"] = Image.fromarray(c)
    c_hf = np.clip(0.5 + tex / 60.0, 0.0, 1.0).astype("float32")
    normals["Concrete"] = materials.height_to_normal(c_hf, 2.2)
    orms["Concrete"] = materials.pack_orm(
        np.full((tex_size, tex_size), 0.90, dtype="float32"),
        np.clip(0.84 + (c_hf - 0.5) * 0.16, 0.65, 0.96),
        np.full((tex_size, tex_size), 0.02, dtype="float32"),
    )

    # Dressed Yorkshire retaining-wall stone blocks with recessed mortar joints.
    stone = Image.new("RGB", (tex_size, tex_size), "#524a41")
    stone_h = Image.new("L", (tex_size, tex_size), 55)
    dr = ImageDraw.Draw(stone)
    hdr = ImageDraw.Draw(stone_h)
    for j in range(8):
        for i in range(-1, 5):
            xx = (128 * i + 64 * (j % 2)) * s
            yy = j * 64 * s
            col = tuple(
                int(x) for x in np.array([136, 120, 98]) * rnd.uniform(0.76, 1.10)
            )
            dr.rectangle((xx, yy, xx + 123 * s, yy + 59 * s), fill=col)
            dr.line((xx, yy, xx + 123 * s, yy), fill="#b5a58f", width=3 * s)
            hdr.rectangle((xx, yy, xx + 123 * s, yy + 59 * s), fill=int(rnd.uniform(180, 230)))
    maps["BankStone"] = Image.fromarray(
        np.clip(np.array(stone) + tex[:, :, None], 0, 255).astype("uint8")
    )
    bs_hf = np.asarray(stone_h.filter(ImageFilter.GaussianBlur(0.8)), dtype="float32") / 255.0
    normals["BankStone"] = materials.height_to_normal(bs_hf, 3.0)
    orms["BankStone"] = materials.pack_orm(
        np.clip(0.72 + 0.28 * bs_hf, 0.45, 1.0),
        np.full((tex_size, tex_size), 0.85, dtype="float32"),
        np.full((tex_size, tex_size), 0.02, dtype="float32"),
    )

    # Stair riser texture with crisp abraded pale nosing lip and contact shadow line.
    band = 64 * s
    rows = np.arange(tex_size)[:, None, None] % band
    face = (
        tex[:, :, None]
        + [118, 110, 100]
        + rnd.normal(0, 5, (8, 1, 1)).repeat(band, axis=0)
    )
    face += np.where(
        rows < 11 * s,
        54.0,
        np.where(rows < 16 * s, -18.0, -24.0 * (rows / band) ** 4),
    )
    face += np.cos(np.arange(tex_size)[None, :, None] * (0.23 / s)) * 2.0
    maps["StairRiser"] = Image.fromarray(np.clip(face, 0, 255).astype("uint8"))
    sr_hf = np.clip(0.5 + np.where(rows[:, :, 0] < 11 * s, 0.35, -0.1) + tex / 90.0, 0, 1).astype("float32")
    normals["StairRiser"] = materials.height_to_normal(sr_hf, 2.4)
    orms["StairRiser"] = materials.pack_orm(
        np.broadcast_to(np.where(rows[:, :, 0] < 16 * s, 0.92, 0.78), (tex_size, tex_size)).astype("float32"),
        np.full((tex_size, tex_size), 0.84, dtype="float32"),
        np.full((tex_size, tex_size), 0.02, dtype="float32"),
    )

    for key in ("Concrete", "BankStone", "StairRiser"):
        maps[key].save(Path("textures") / f"{key}.png")
        normals[key].save(Path("textures") / f"{key}_normal.png")
        orms[key].save(Path("textures") / f"{key}_orm.png")

    # Smoother organic foliage lobes for HD close-up staircase walk
    shape = tm.creation.icosphere(subdivisions=0 if mobile else 1)
    n_v = len(shape.vertices)
    route = {}

    def tube(a, b, r, material, n=10):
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
        # Identical triangle interpolation to each LOD's terrain.
        g = elevation[::4, ::3] if mobile else elevation
        col = np.clip((X + xy[0]) * (g.shape[1] - 1) / (2 * X), 0, g.shape[1] - 1.0001)
        row = np.clip((Y - xy[1]) * (g.shape[0] - 1) / (2 * Y), 0, g.shape[0] - 1.0001)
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

        def xy(s_pos, d=0):
            return start + u * s_pos + side * d

        def pt(s_pos, d, z):
            return np.r_[xy(s_pos, d), z]

        def grade(s_pos):
            return (
                max(
                    float(ground(*xy(s_pos))),
                    max(terrain(xy(s_pos, d)) for d in [-half, 0, half]),
                )
                + 0.22
            )

        # Build a monotonically rising smooth envelope over the LiDAR terrain
        # so every step clears the high-detail 1m DTM without ever failing rise bounds.
        flight_ends = []
        cur_s = lo
        for fl_idx, n in enumerate(flights):
            end_s = cur_s + n * depth
            flight_ends.append((cur_s, end_s, n))
            cur_s = end_s + (landing if fl_idx < len(flights) - 1 else 0.0)

        # Sample smooth monotonic grades at flight knots directly from LiDAR terrain
        knots_z = [grade(lo)]
        for fl_idx, (cs, es, n) in enumerate(flight_ends):
            target_s = min(hi, es + (landing if fl_idx < len(flights) - 1 else 0.0))
            raw_z = grade(target_s)
            if not major:
                raw_z = knots_z[-1] + 0.40 if fl_idx == 0 else max(grade(hi), knots_z[-1] + 0.40)
            z0 = knots_z[-1]
            # Check mid-to-end steps gently (avoid magnifying step-0 noise by 19x)
            req_z1 = raw_z
            for j in range(max(2, n // 4), n):
                s_mid = cs + (j + 0.5) * depth
                t_max = max(terrain(xy(s_mid, d)) for d in [-half, 0, half]) + 0.08
                frac = (j + 1) / n
                if z0 + frac * (req_z1 - z0) < t_max:
                    req_z1 = max(req_z1, z0 + (t_max - z0) / frac)
            min_z1 = z0 + n * 0.055
            max_z1 = z0 + n * 0.20
            z1 = float(np.clip(req_z1, min_z1, max_z1))
            knots_z.append(z1)

        def flat(a, b, z0, z1, w):
            q = np.array([pt(a, -w, z0), pt(b, -w, z1), pt(b, w, z1), pt(a, w, z0)])
            quads("Concrete", q, q[:, :2] / 2.4)

        cursor = lo
        profile = []
        risers = []
        count = 0
        prev = knots_z[0]
        lower = lo - 0.44 if major else 5.18
        upper = hi + 0.37 if major else length - 2.99
        flat(lower, lo, min(prev, grade(lower) + 0.09), prev, half)
        for flight, n in enumerate(flights):
            end = cursor + n * depth
            z0 = prev
            z1 = knots_z[flight + 1]
            rise = (z1 - z0) / n
            assert 0.045 < rise < 0.23, (flight, n, rise)
            profile.append([cursor, z0, count])
            for j in range(n):
                a, b = cursor + j * depth, cursor + (j + 1) * depth
                z = z0 + (j + 1) * rise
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
                        pt(a, d, z - 0.95),
                        pt(b, d, z - 0.95),
                        pt(b, d, z),
                        pt(a, d, z),
                    ]
                    quads("Ledger", q if sign == -1 else q[::-1])
                count += 1
                risers.append([a, z])
            profile.append([end, z1, count])
            cursor = end
            if flight < len(flights) - 1:
                cursor += landing
                znext = z1 if major else max(z1, knots_z[flight + 2] - 0.42)
                flat(end, cursor, z1, znext, half)
                z1 = znext
            prev = z1
        assert count == total and abs(cursor - hi) < 1e-6
        flat(hi, upper, prev, max(prev, grade(upper) + 0.06), half)
        ds, zs, _ = np.array(profile).T

        def height_at(a):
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
                for d in [0, -half - 0.06]:
                    tube(pt(sa, d, za + 0.93), pt(sb, d, zb + 0.93), 0.048, "Handrail")
                    for t_pos in np.linspace(
                        sa, sb, max(2, math.ceil((sb - sa) / 1.65) + 1)
                    )[:-1]:
                        z = height_at(t_pos)
                        tube(pt(t_pos, d, z - 0.06), pt(t_pos, d, z + 0.93), 0.038, "Handrail")
                        tube(
                            pt(t_pos, d, z + 0.10), pt(t_pos, d, z + 0.17), 0.065, "RailSleeve"
                        )
        if major:
            for a in [lo, hi]:
                for d in [0, -half - 0.06]:
                    tube(
                        pt(a, d, height_at(a) - 0.04),
                        pt(a, d, height_at(a) + 0.93),
                        0.045,
                        "Handrail",
                    )
            for t_pos in [lo + 3.4, lo + 22.3, hi - 4.1]:
                z = height_at(t_pos)
                tube(
                    pt(t_pos, half + 0.53, z - 0.92),
                    pt(t_pos, half + 0.53, z + 4.35),
                    0.065,
                    "PathLight",
                )
                tube(
                    pt(t_pos, half + 0.53, z + 4.35),
                    pt(t_pos, half - 0.14, z + 4.35),
                    0.046,
                    "PathLight",
                )
                block(
                    *xy(t_pos, half - 0.29),
                    0.36,
                    0.77,
                    z + 4.31,
                    z + 4.43,
                    "Handrail",
                    angle,
                )
                block(
                    *xy(t_pos, half - 0.29),
                    0.31,
                    0.62,
                    z + 4.28,
                    z + 4.31,
                    "LampWhite",
                    angle,
                )
            for sign in [1, -1]:
                for t_pos in np.arange(lo + 0.55, hi - 0.6, 0.44 if mobile else 0.34):
                    if sign == 1 and 20 < t_pos < 23:
                        continue
                    d = sign * (half + 0.83 + rnd.uniform(0, 0.55))
                    h = rnd.uniform(0.64, 1.12) + 0.27 * math.sin(t_pos * 0.81)
                    hue = rnd.choice(
                        [
                            [46, 82, 42],
                            [78, 102, 48],
                            [58, 92, 50],
                            [54, 74, 34],
                            [74, 86, 44],
                        ]
                    )
                    points = shape.vertices * rnd.uniform(0.84, 1.22, (n_v, 1))
                    pts = points * [0.68, 0.63, h] + pt(
                        t_pos, d, height_at(t_pos) + h * 0.26 - 0.08
                    )
                    colors = np.clip(
                        (1.06 + points[:, 2:] * 0.52) * hue, 0, 255
                    ).astype("uint8")
                    leafcolors.append(colors)
                    add(
                        "Foliage",
                        pts,
                        shape.faces,
                        np.c_[pts[:, :2] @ u, pts[:, 2]] / 1.35,
                    )
                    for _ in range(2 if mobile else 3):
                        heading = u * rnd.uniform(-0.64, 0.64) - sign * side
                        direction = np.r_[heading, rnd.uniform(0.1, 1.9)]
                        pos = (
                            pts[np.argmax(points @ direction)] * 0.93
                            + pts.mean(axis=0) * 0.07
                        )
                        v = shape.vertices * rnd.uniform(0.74, 1.28, (n_v, 1))
                        small = pos + v * rnd.uniform(0.16, 0.33)
                        c = np.clip(
                            (1.18 + v[:, 2:] * 0.45) * hue * rnd.uniform(0.86, 1.32),
                            0,
                            255,
                        )
                        leafcolors.append(c.astype("uint8"))
                        add(
                            "Foliage",
                            small,
                            shape.faces,
                            np.c_[small[:, :2] @ u, small[:, 2]] / 1.15,
                        )
            for t_pos in np.arange(lo + 1, hi - 2, 2):
                z = height_at(t_pos)
                block(*xy(t_pos, 2.85), 0.105, 0.105, z - 1, z + 1.05, "Board", angle)
                for h in (0.36, 0.82):
                    tube(
                        pt(t_pos, 2.85, z + h),
                        pt(t_pos + 2, 2.85, height_at(t_pos + 2) + h),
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
