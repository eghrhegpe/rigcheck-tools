"""mesh_preview.py — 无 Blender/Pillow 的低成本 OBJ/GLB 速写预览（复用统一网格读取 + 正交点云/抽样边 PNG）。"""
from __future__ import annotations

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


def _sample_faces(faces, max_faces: int = _MAX_FACES):
    rng = random.Random(1)
    sample = []
    for seen, face in enumerate(faces, 1):
        if len(sample) < max_faces:
            sample.append(face)
            continue
        slot = rng.randrange(seen)
        if slot < max_faces:
            sample[slot] = face
    return sample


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


def render_preview(path: str, width: int = _W, height: int = _H) -> bytes:
    from core.part_peek import load_mesh
    _nv, (xs, ys, zs), faces = load_mesh(path)
    nv = len(xs)
    if nv <= 0:
        raise ValueError("网格没有可用的顶点")
    lo = [min(xs), min(ys), min(zs)]
    hi = [max(xs), max(ys), max(zs)]
    ex, ey, ez = (hi[i] - lo[i] for i in range(3))
    maxe = max(ex, ey, ez) or 1.0
    up = 1 if ey >= 0.6 * maxe else (2 if ez >= 0.6 * maxe else max(range(3), key=lambda a: (ex, ey, ez)[a]))
    rest = [a for a in range(3) if a != up]
    horiz = max(rest, key=lambda a: (ex, ey, ez)[a])
    depth = next(a for a in rest if a != horiz)
    cx = (lo[horiz] + hi[horiz]) / 2.0
    cy = (lo[up] + hi[up]) / 2.0
    cz = (lo[depth] + hi[depth]) / 2.0
    scale = min(width - 28, height - 28) / max((ex, ey, ez)[horiz], (ex, ey, ez)[up], 1e-9)

    axes = (xs, ys, zs)
    hx, uy, dz = axes[horiz], axes[up], axes[depth]

    def proj(i):
        x = hx[i] - cx
        y = uy[i] - cy
        z = dz[i] - cz
        return (int(width / 2 + x * scale), int(height / 2 - y * scale), z)

    rgb = bytearray(bytes((11, 16, 24)) * (width * height))
    edge_col = (34, 58, 78)
    for face in _sample_faces(faces):
        ids = [v - 1 for v in face if 1 <= v <= nv]
        if len(ids) < 2:
            continue
        pts = [proj(i) for i in ids]
        for k, p in enumerate(pts):
            q = pts[(k + 1) % len(pts)]
            _line(rgb, width, height, p[0], p[1], q[0], q[1], edge_col)
    step = max(1, nv // 30000)
    zmax = max((ex, ey, ez)[depth], 1e-9)
    pts = []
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
