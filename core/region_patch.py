"""core/region_patch.py — 区域覆盖 JSON 档口的加载与包围盒掩码。"""
from __future__ import annotations
import json


def load_patch_masks(o, co):
    """读取 o['patch'] 的 JSON 列表，返回 [(patch, 顶点在盒内的 bool 掩码)]。"""
    patches = o.get("patch")
    if not patches:
        return []
    with open(patches, encoding="utf-8") as fh:
        plist = json.load(fh)
    out = []
    for p in plist:
        x0, y0, z0, x1, y1, z1 = p["box"]
        inside = ((co[:, 0] >= x0) & (co[:, 0] <= x1) & (co[:, 1] >= y0) &
                  (co[:, 1] <= y1) & (co[:, 2] >= z0) & (co[:, 2] <= z1))
        out.append((p, inside))
    return out
