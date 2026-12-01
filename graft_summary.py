# AI生成
"""把 ARP 实验的三个版本按同一口径汇总成一张表。

只读 reports/ 下的 *_glb.json，不改任何资产。
"""
import json
import os
import struct
import sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import glbchunk  # noqa: E402  （容器解析唯一实现，R9-F5）
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))   # -I 会把脚本目录一并摘掉
from rigcheck_util import ensure_utf8_stdio as _u8; _u8()   # 本文件无 __main__ 入口（模块级直跑），编码兜底放这里；docs/143 修复 #6

REP = Path(__file__).resolve().parent / "reports"
# ARP/graft 试验大件（419MB 二进制）已从 reports/ 迁到 legacy/lian_graft/，不进库
GRAFT = REP.parent / "legacy" / "lian_graft"

CASES = [
    ("own24", "自建 24 骨（骨热权重，交付版）", "autorig_lian_own24_glb.json",
     REP / "../../永不枯萎的世界与终焉之花-莲/生成基础建模/莲-50k-最终绑定.glb"),
    ("rigify", "Rigify 31 DEF", "autorig_lian_rigify_glb_joints16.json", None),
    ("arp", "ARP 67 DEF（原样导出）", "autorig_lian_arp_glb.json", GRAFT / "_arp_lian.glb"),
    ("graft", "ARP 权重 → 自建 24 骨（接回）", "autorig_lian_graft_glb.json", GRAFT / "_graft_lian.glb"),
]


def glb_skin(path):
    """从 GLB 的 JSON chunk 里读 skin joint 数，不依赖 Blender。容器解析走 glbchunk。"""
    if not path or not path.exists():
        return None, None
    try:
        doc, _ = glbchunk.load(path)
    except (OSError, ValueError):
        return None, None
    skins = doc.get("skins", [])
    return (len(skins[0].get("joints", [])) if skins else 0), len(doc.get("meshes", []))


rows = []
for key, label, rep, glb in CASES:
    p = REP / rep
    if not p.exists():
        continue
    d = json.loads(p.read_text(encoding="utf-8"))
    poses = d["all_poses"]
    rows.append({
        "key": key,
        "label": label,
        "joints": glb_skin(glb)[0] if glb else None,
        "bones": len(d.get("bones_filter") or []) or None,
        "poses": d["poses_run"],
        "fail": d["failed_poses"],
        "worst_mm": round(max(x["max_mm"] for x in poses), 2),
        "gt_edge": max(x["gt_edge"] for x in poses),
        "gt_edge_sum": sum(x["gt_edge"] for x in poses),
        "gt_2x": max(x["gt_2x"] for x in poses),
        "p99_max": round(max(x["p99_mm"] for x in poses), 2),
        "worst_pose": f'{max(poses, key=lambda x: x["max_mm"])["bone"]} '
                      f'{max(poses, key=lambda x: x["max_mm"])["axis"]}'
                      f'{max(poses, key=lambda x: x["max_mm"])["deg"]:+.0f}°',
    })

out = REP / "autorig_graft_summary.json"
out.write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")

hdr = f"{'版本':34s}{'joint':>7s}{'姿态':>7s}{'失败':>7s}{'最坏mm':>9s}{'超线边':>9s}{'>2×线':>8s}{'p99mm':>8s}  最坏姿态"
print(hdr)
for r in rows:
    print(f"{r['label']:34s}{str(r['joints'] or '-'):>7s}{r['poses']:>7d}{r['fail']:>7d}"
          f"{r['worst_mm']:>9.2f}{r['gt_edge']:>9d}{r['gt_2x']:>8d}{r['p99_max']:>8.2f}  {r['worst_pose']}")
print(f"\n→ {out}")
