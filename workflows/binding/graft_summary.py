# AI生成
"""把 ARP 实验的三个版本按同一口径汇总成一张表。

只读 reports/ 下的 *_glb.json，不改任何资产。
"""
import json
import os
import struct
import sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from proc_io import read_json, write_json  # noqa: E402
from core import glbchunk  # noqa: E402  （容器解析唯一实现，R9-F5）
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))   # -I 会把脚本目录一并摘掉
from paths_hash import TOOL_REPO_ROOT  # noqa: E402
from rigcheck_util import ensure_utf8_stdio as _u8, get_roots; _u8()   # 编码兜底放 import 期（main 前统一 stdout 编码）；docs/143 修复 #6

REP = get_roots(tool_root=TOOL_REPO_ROOT).reports_root
# ARP/graft 试验大件（419MB 二进制）已从 reports/ 迁到 legacy/lian_graft/，不进库
GRAFT = REP.parent / "legacy" / "lian_graft"

# 现交付件是 Rigify DEF 命名（`lian_tri_animated.glb`，73 根 skin joint），旧线 own24 是 mixamo 命名的 24 骨。
# 对照口径仍是「16 语义关节 × ±45°」（docs/100 §六 结论 3），所以从全量 438 姿态探针里切等价 16 骨：
# **不含 `.001` 拉伸链**——含进去等于换实验，读数和这四行不可比。
CURRENT_BONES = [f"DEF-{n}.{s}" for n in
                 ("shoulder", "upper_arm", "forearm", "hand", "thigh", "shin", "foot", "toe")
                 for s in ("L", "R")]

CASES = [
    ("own24", "自建 24 骨（骨热权重，交付版）", "autorig_lian_own24_glb.json",
     REP / "../../永不枯萎的世界与终焉之花-莲/生成基础建模/莲-50k-最终绑定.glb"),
    ("rigify", "Rigify 31 DEF", "autorig_lian_rigify_glb_joints16.json", None),
    ("arp", "ARP 67 DEF（原样导出）", "autorig_lian_arp_glb.json", GRAFT / "_arp_lian.glb"),
    ("graft", "ARP 权重 → 自建 24 骨（接回）", "autorig_lian_graft_glb.json", GRAFT / "_graft_lian.glb"),
    # 第 5 行：2026-12-02 拍板「改指现交付件」。基件（莲-50k-最终绑定.glb）已不在盘，
    # 但 own24 行保留为历史对照；现况另起一行，数据取自交付时固化的全量探针（同 ±45° 协议）。
    ("current", "现交付件（DEF·16 骨切片）",
     "ch_lian_deform.json", None, CURRENT_BONES),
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


def main():
    rows = []
    for key, label, rep, glb, *rest in CASES:
        p = REP / rep
        if not p.exists():
            continue
        d = read_json(p)
        bone_set = set(rest[0]) if rest else None
        all_p = d["all_poses"]
        poses = [x for x in all_p if x["bone"] in bone_set] if bone_set else all_p
        if not poses:
            print(f"!! {key} 切片后 0 条姿态，跳过（检查骨名）")
            continue
        # joint 数认探针当轮自记的 bones_deform；GLB 在盘时只做交叉核对。
        # 旧实现从 419MB 二进制现读 skin joints——基件一丢整列变 null，而这个数报告里本来就有。
        gj = d.get("bones_deform")
        glb_j = glb_skin(glb)[0] if glb else None
        if glb_j is not None and glb_j != gj:
            print(f"!! {key}: 报告 bones_deform={gj} 与 GLB skin joints={glb_j} 不一致，取报告值")
        rows.append({
            "key": key,
            "label": label,
            "joints": gj,
            "joints_glb": glb_j,
            # 切片行的对照骨数 = 实际切进去的 16 根，不是报告 bones_filter 的全量（现交付件是 73 根 DEF）
            "bones": (len(bone_set) if bone_set else len(d.get("bones_filter") or [])) or None,
            "poses": len(poses),
            "poses_total": d["poses_run"],
            "subset_bones": sorted(bone_set) if bone_set else None,
            # failed_poses 的语义是「超线的姿态数」（AGENTS 台账条），不是跑失败：四行历史报告实测等值，
            # 故切片行与本列一律从姿态记录现算，别拿全量报告的汇总数冒充子集。
            "fail": sum(1 for x in poses if x["gt_edge"] > 0),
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
    write_json(out, rows, indent=1)

    hdr = f"{'版本':34s}{'joint':>7s}{'姿态':>7s}{'失败':>7s}{'最坏mm':>9s}{'超线边':>9s}{'>2×线':>8s}{'p99mm':>8s}  最坏姿态"
    print(hdr)
    for r in rows:
        print(f"{r['label']:34s}{str(r['joints'] or '-'):>7s}{r['poses']:>7d}{r['fail']:>7d}"
              f"{r['worst_mm']:>9.2f}{r['gt_edge']:>9d}{r['gt_2x']:>8d}{r['p99_max']:>8.2f}  {r['worst_pose']}")
    print(f"\n→ {out}")


if __name__ == "__main__":
    main()
