"""core/region_patch.py — 区域覆盖 JSON 档口的加载与包围盒掩码。"""
from __future__ import annotations

import os as _rjo, sys as _rjs
_rjs.path.insert(0, _rjo.path.dirname(_rjo.path.dirname(_rjo.path.abspath(__file__))))
from proc_io import read_json  # noqa: E402


def load_patch_masks(o, co):
    """读取 o['patch'] 的 JSON 列表，返回 [(patch, 顶点在盒内的 bool 掩码)]。"""
    patches = o.get("patch")
    if not patches:
        return []
    plist = read_json(patches)
    out = []
    for p in plist:
        x0, y0, z0, x1, y1, z1 = p["box"]
        inside = ((co[:, 0] >= x0) & (co[:, 0] <= x1) & (co[:, 1] >= y0) &
                  (co[:, 1] <= y1) & (co[:, 2] >= z0) & (co[:, 2] <= z1))
        out.append((p, inside))
    return out
