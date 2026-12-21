"""obj_preview.py — 无 Blender/Pillow 的低成本 OBJ 速写预览（单遍解析 + 正交点云/抽样边 PNG）。"""
from __future__ import annotations

import array
import math
import random
import struct
import zlib

_W = 360
_H = 360
_MAX_FACES = 6000


def _chunk(tag: bytes, data: bytes) -> bytes:
    return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)


def _png(width: int, height: int, rgb: bytearray) -> bytes:
    rows = bytearray()
    stride = width * 3
    for y in range(height):
        rows.append(0)
        rows.extend(rgb[y * stride:(y + 1) * stride])
    return (b"\x89PNG\r\n\x1a\n"
            + _chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
            + _chunk(b"IDAT", zlib.compress(bytes(rows), 6))
            + _chunk(b"IEND", b""))


def _parse_obj(path: str, max_faces: int = _MAX_FACES):
    verts = array.array("f")
    faces = []
    lo = [math.inf, math.inf, math.inf]
    hi = [-math.inf, -math.inf, -math.inf]
    seen = 0
    rng = random.Random(1)
    nv = 0
    with open(path, "r", encoding="utf-8", errors="replace") as fh:
        for line in fh:
            if not line or line[0] not in "vf":
                continue
            if line[0] == "v" and line[1:2] in (" ", "\t"):
                p = line.split()
                if len(p) < 4:
                    continue
                try:
                    x, y, z = float(p[1]), float(p[2]), float(p[3])
                except ValueError:
                    continue
                verts.extend((x, y, z))
                nv += 1
                if x < lo[0]: lo[0] = x
                if y < lo[1]: lo[1] = y
                if z < lo[2]: lo[2] = z
                if x > hi[0]: hi[0] = x
                if y > hi[1]: hi[1] = y
                if z > hi[2]: hi[2] = z
            elif line[0] == "f" and line[1:2] in (" ", "\t"):
                p = line.split()
                if len(p) < 4:
                    continue
                tri = []
                for tok in p[1:4]:
                    try:
                        idx = int(tok.split("/")[0])
                    except ValueError:
                        tri = []
                        break
                    if idx < 0:
                        idx = nv + idx
                    else:
                        idx -= 1
                    tri.append(idx)
                if len(tri) != 3 or any(i < 0 for i in tri):
                    continue
                seen += 1
                if len(faces) < max_faces:
                    faces.append(tri)
                elif rng.randrange(seen) < max_faces:
                    faces[rng.randrange(max_faces)] = tri
    return verts, faces, nv, lo, hi


def _line(buf: bytearray, w: int, h: int, x0: int, y0: int, x1: int, y1: int, col):
    dx, dy = abs(x1 - x0), abs(y1 - y0)
    sx = 1 if x0 < x1 else -1
    sy = 1 if y0 < y1 else -1
    err = dx - dy
    for _ in range(dx + dy + 1):
        if 0 <= x0 < w and 0 <= y0 < h:
            i = (y0 * w + x0) * 3
            buf[i] = col[0]; buf[i + 1] = col[1]; buf[i + 2] = col[2]
        if x0 == x1 and y0 == y1:
            break
        e2 = 2 * err
        if e2 > -dy:
            err -= dy
            x0 += sx
        if e2 < dx:
            err += dx
            y0 += sy


def render_obj_preview(path: str, width: int = _W, height: int = _H) -> bytes:
    verts, faces, nv, lo, hi = _parse_obj(path)
    if nv <= 0:
        raise ValueError("OBJ 没有可用的 v 顶点")
    ex, ey, ez = (hi[i] - lo[i] for i in range(3))
    maxe = max(ex, ey, ez) or 1.0
    up = 1 if ey >= 0.6 * maxe else (2 if ez >= 0.6 * maxe else max(range(3), key=lambda a: (ex, ey, ez)[a]))
    rest = [a for a in range(3) if a != up]
    horiz = max(rest, key=lambda a: (ex, ey, ez)[a])
    depth = next(a for a in rest if a != horiz)
    cx = (lo[horiz] + hi[horiz]) / 2.0
    cy = (lo[up] + hi[up]) / 2.0
    cz = (lo[depth] + hi[depth]) / 2.0
    scale = min(width - 28, height - 28) / (max((ex, ey, ez)[horiz], (ex, ey, ez)[up], 1e-9))
    def proj(i):
        x = verts[i * 3 + horiz] - cx
        y = verts[i * 3 + up] - cy
        z = verts[i * 3 + depth] - cz
        return (int(width / 2 + x * scale), int(height / 2 - y * scale), z)
    rgb = bytearray(bytes((11, 16, 24)) * (width * height))
    # 抽样面边线
    edge_col = (34, 58, 78)
    for a, b, c in faces:
        if max(a, b, c) >= nv:
            continue
        pa, pb, pc = proj(a), proj(b), proj(c)
        for p, q in ((pa, pb), (pb, pc), (pc, pa)):
            _line(rgb, width, height, p[0], p[1], q[0], q[1], edge_col)
    # 采样点云：按深度由远到近叠加，形成轮廓与近亮远暗
    step = max(1, nv // 30000)
    pts = []
    zmax = max(ez, 1e-9)
    for i in range(0, nv, step):
        x, y, z = proj(i)
        if 0 <= x < width and 0 <= y < height:
            pts.append((z, x, y))
    pts.sort()
    for z, x, y in pts:
        t = max(0.0, min(1.0, 0.5 - z / zmax))
        r = int(30 + 73 * t)
        g = int(66 + 134 * t)
        b = int(88 + 132 * t)
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                xx, yy = x + dx, y + dy
                if 0 <= xx < width and 0 <= yy < height:
                    idx = (yy * width + xx) * 3
                    rgb[idx] = r; rgb[idx + 1] = g; rgb[idx + 2] = b
    return _png(width, height, rgb)
