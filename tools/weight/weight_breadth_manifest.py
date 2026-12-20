"""件级宽窄清单的读取与匹配（`breadth_manifest/1`，ADR §十八.5）。

清单是**覆盖层**，不是替代层：匹配到就用声明的档位，匹配不到 / pending /
suspect_rigid 一律回退角色表窄基底，判定权仍在闸门。
"""
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
from proc_io import read_json  # noqa: E402
import json
import sys
from pathlib import Path

SIZE_TOL = 0.05      # 每轴 5% 或 1mm（取大）
SIZE_ABS = 1.0       # mm
VERTS_TOL = 0.10


def load(paths) -> list:
    rows = []
    for p in paths:
        p = Path(p)
        if p.is_dir():
            files = sorted(p.glob("breadth_*.json"))
        else:
            files = [p]
        for f in files:
            try:
                d = read_json(f)
            except (OSError, ValueError) as e:
                print(f"跳过不可读 {f.name}: {e}", file=sys.stderr)
                continue
            for r in d.get("rows", []):
                r["_src"] = f.name
                rows.append(r)
    return rows


def fingerprint(features: dict, verts: int) -> dict:
    # part_features.bbox = [xmin, xmax, ymin, ymax, zmin, zmax]（成对），不是 min3+max3
    bb = features.get("bbox") or [0.0] * 6
    size = [round((bb[1] - bb[0]) * 1000.0, 1),
            round((bb[3] - bb[2]) * 1000.0, 1),
            round((bb[5] - bb[4]) * 1000.0, 1)]
    return {"size_mm": size, "verts": int(verts)}


def _size_ok(a, b) -> bool:
    if not a or not b or len(a) != len(b):
        return False
    for x, y in zip(a, b):
        tol = max(SIZE_TOL * max(abs(x), abs(y)), SIZE_ABS)
        if abs(x - y) > tol:
            return False
    return True


def match(rows, part: str, fp: dict):
    """件名 + 指纹容差匹配；返回第一条命中的行（无 fingerprint 的旧行按件名同资产匹配）。"""
    for r in rows:
        if r.get("part") != part:
            continue
        rf = r.get("fingerprint")
        if not rf:
            continue
        if _size_ok(rf.get("size_mm"), fp.get("size_mm")) and \
                abs(rf.get("verts", 0) - fp.get("verts", 0)) <= VERTS_TOL * max(1, fp.get("verts", 1)):
            return r
    for r in rows:                       # 旧行：无指纹，只按件名（资产内使用）
        if r.get("part") == part and not r.get("fingerprint"):
            return r
    return None


def decide(row) -> str:
    """返回 narrow/broad/legacy/pending；pending 与未知一律走窄基底。"""
    if not row:
        return "pending"
    if row.get("suspect_rigid"):
        return "pending"
    b = row.get("breadth") or "pending"
    return b if b in ("narrow", "broad", "legacy") else "pending"
