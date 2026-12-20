# -*- coding: utf-8 -*-
"""sleeve_seam_probe.py — 切袖缝前的**只读**候选测量（不动几何、不写 blend）

    blender -b <blend> -P papers/sleeve_seam_probe.py -- \
        --part coat_01 [--r-mm 50] [--out seam.json] [--top 8]

为什么先测再切：芦花那件 `coat_01` 是**袖子与前襟同一块壳**（G6 cloth 2.96×、silhouette 0.70）。
切开它是唯一能同时修这两处的动作，但"沿哪儿切"有四种口径，切错把前襟拉成披风的概率很高。
本探针对每个口径只报三件读数：

  1. 会落到「袖」的有多少顶点/面（share%）；
  2. 跨界边（一条边两端分属袖/身）有多少、缝长多少 mm —— 这是**切口长度**；
  3. 该件自己的 UV 岛数（UV 口径能不能当缝用）。

口径（三条几何 + 一条拓扑）：
  A 距离带：顶点到臂链（upper_arm/forearm/hand，含 shoulder）最近距离 < r（默认 50mm）
  B 肩平面：|x| > |shoulder.x| + 0 —— 手臂外展区（对 T 姿源有效，A 姿会切到前襟）
  C 肘轴切面：沿 forearm 骨轴做半空间（肘外为袖）
  D UV 岛：只报岛数，不上几何（UV 不连通的件才可考虑靠材质/UV 分开）

读数怎么用（与 docs/1067 §六点十九 的方案表对应）：
  - `share_sleeve` 25–45% 才像"袖"；<10% 说明这条口径几乎没切到东西；
  - `seam_mm` 越短越好（切口短＝少露缝）；`cross_edges=0` 则该口径无有效边界；
  - `uv_islands ≥2` 才能用 D；否则切完 UV 仍是同一片，换皮/贴图会错位。
"""
from __future__ import annotations
import tempfile

import os as _rjo, sys as _rjs
_rjs.path.insert(0, _rjo.path.dirname(_rjo.path.dirname(_rjo.path.abspath(__file__))))
from proc_io import read_json  # noqa: E402

import json
import os
import sys

import bpy
import numpy as np
from mathutils import Vector

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from rigcheck_util import ensure_utf8_stdio, parse_kv_argv  # noqa: E402
from seam import seam_core as SC    # noqa: E402  （口径唯一实现）
from core import shotlib as S  # noqa: E402

ensure_utf8_stdio()
OPT = parse_kv_argv()
ALL = OPT.get("all", "0") != "0"
MINV = int(OPT.get("min-verts", 100))
PARTS = [x.strip() for x in OPT.get("parts", OPT.get("part", "coat_01")).split(",") if x.strip()]
R_MM = float(OPT.get("r-mm", 50))
POSE = OPT.get("pose", "rest").lower()      # rest|tpose：A 姿件在 rest 上算 C 口径会切到裙摆
OUT = OPT.get("out", os.path.join(tempfile.gettempdir(), "sleeve_seam.json"))
TOP = int(OPT.get("top", 8))

ARM_CHAIN = ("shoulder", "upper_arm", "forearm", "hand")


def arm_bones(arm):
    out = {}
    for b in arm.data.bones:
        nm = b.name
        if not nm.startswith("DEF-"):
            continue
        tail = nm[4:]
        if tail.split(".")[0] in ARM_CHAIN:
            out[nm] = (arm.matrix_world @ b.head_local, arm.matrix_world @ b.tail_local)
    return out


def uv_islands(ob):
    """UV 连通块数（按 UV 坐标近似焊：同坐标视为同点）。"""
    me = ob.data
    if not me.uv_layers:
        return 0
    uv = np.empty(len(me.loops) * 2, dtype=np.float64)
    me.uv_layers[0].data.foreach_get("uv", uv)
    uv = uv.reshape(-1, 2)
    # 顶点级 UV（取每顶点首个 loop 的 UV）→ 并查集按面连通
    vuv = np.zeros((len(me.vertices), 2), dtype=np.float64)
    for li, l in enumerate(me.loops):
        vuv[l.vertex_index] = uv[li]
    key = {}
    idx = np.zeros(len(me.vertices), dtype=np.int64)
    for i, p in enumerate(vuv):
        k = (round(float(p[0]), 5), round(float(p[1]), 5))
        idx[i] = key.setdefault(k, len(key))
    parent = list(range(len(key)))

    def find(a):
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    for poly in me.polygons:
        vs = [idx[v] for v in poly.vertices]
        r0 = find(vs[0])
        for v in vs[1:]:
            r = find(v)
            if r != r0:
                parent[r] = r0
    return len({find(i) for i in range(len(key))})


def tpose(arm):
    """把臂链摆成 T（只为分类取坐标）；返回前先 clear basis。"""
    S.clear_basis(arm)
    S.mute_all(arm)
    for side, sgn in (("L", 1.0), ("R", -1.0)):
        for b in ("upper_arm.%s", "forearm.%s", "hand.%s"):
            S.aim_world(arm, "DEF-" + b % side, Vector((sgn, 0.0, 0.0)))
    bpy.context.view_layer.update()


def measure(ob, arm, bones, R_MM):
    me = ob.data
    n = len(me.vertices)
    if POSE == "tpose":
        W = S.points_each([ob], None)[0]      # 求值后（含权重形变）的世界坐标
    else:
        co = np.empty(n * 3, dtype=np.float64)
        me.vertices.foreach_get("co", co)
        co = co.reshape(n, 3)
        mw = np.array(ob.matrix_world, dtype=np.float64)
        W = co @ mw[:3, :3].T + mw[:3, 3]

    cA = SC.mask_dist(W, bones, R_MM)
    cB = SC.mask_shoulder(W, bones)
    cC = SC.mask_elbow(W, bones)

    edges = np.empty(len(me.edges) * 2, dtype=np.int64)
    me.edges.foreach_get("vertices", edges)
    edges = edges.reshape(-1, 2)

    out = {"tool_rev": 1, "part": ob.name, "verts": n, "uv_islands": uv_islands(ob),
           "r_mm": R_MM, "pose": POSE, "arm_bones": len(bones), "criteria": {}, "verdict": "OK"}
    for tag, mask in (("A_dist_band", cA), ("B_shoulder_plane", cB), ("C_elbow_axis", cC)):
        ne, mm = SC.seam_stats(mask, edges, W)
        out["criteria"][tag] = {"share_sleeve": round(float(mask.mean()) * 100.0, 1),
                                "verts_sleeve": int(mask.sum()),
                                "cross_edges": ne, "seam_mm": round(mm, 1)}
    return out


def main(argv=None) -> int:
    arm = S.pick_arm()
    if arm is None:
        print("NO_ARMATURE")
        return 2
    bones = arm_bones(arm)
    if POSE == "tpose":
        tpose(arm)
    if ALL:                              # 全件扫：只取有绑定、够大的件，报告里按占比排序
        PARTS[:] = [o.name for o in S.skinned(arm, MINV)]
    base, ext = os.path.splitext(OUT)
    if not ext:
        base, ext = OUT, ".json"
    ok = 0
    for part in PARTS:
        ob = bpy.data.objects.get(part)
        if ob is None or ob.type != "MESH":
            print("NO_PART %s" % part)
            continue
        doc = measure(ob, arm, bones, R_MM)
        # 单件时沿用 --out；多件时 <out>/<part>.json
        fp = OUT if len(PARTS) == 1 else "%s/%s%s" % (base, part, ext)
        os.makedirs(os.path.dirname(os.path.abspath(fp)), exist_ok=True)
        with open(fp, "w", encoding="utf-8") as f:
            json.dump(doc, f, ensure_ascii=False, indent=1)
        print("SEAM %-18s n=%d uv_islands=%d" % (part, doc["verts"], doc["uv_islands"]))
        for k, v in doc["criteria"].items():
            print("  %-18s sleeve=%-5.1f%% cross=%-5d seam=%7.1fmm"
                  % (k, v["share_sleeve"], v["cross_edges"], v["seam_mm"]))
        print("OUT %s" % fp)
        ok += 1
    if len(PARTS) > 1:                   # 表：按 C 口径袖占比排序，给筛件用
        rows = []
        for part in PARTS:
            fp = "%s/%s%s" % (base, part, ext)
            if not os.path.exists(fp):
                continue
            d = read_json(fp)
            c = d["criteria"]["C_elbow_axis"]
            rows.append((c["share_sleeve"], part, d["verts"], d["uv_islands"],
                         c["cross_edges"], c["seam_mm"]))
        rows.sort(key=lambda r: -r[0])
        cells = ["%5.1f%% %-18s n=%-5d uv=%-2d seam=%7.1fmm" % (r[0], r[1], r[2], r[3], r[5])
                 for r in rows]
        print("CANDIDATES (C 口径袖占比 25–55% 且 uv=1)：")
        for c in cells:
            print("  " + c)
        cand = [r[1] for r in rows if 25.0 <= r[0] <= 55.0 and r[3] == 1]
        print("HIT %d / %d：%s" % (len(cand), len(rows), ", ".join(cand) or "-"))
    return 0 if ok else 2


if __name__ == "__main__":
    raise SystemExit(main())
