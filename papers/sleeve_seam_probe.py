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

import json
import os
import sys

import bpy
import numpy as np
from mathutils import Vector

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from rigcheck_util import ensure_utf8_stdio, parse_kv_argv, seg_dist  # noqa: E402
import shotlib as S  # noqa: E402

ensure_utf8_stdio()
OPT = parse_kv_argv()
PARTS = [x.strip() for x in OPT.get("parts", OPT.get("part", "coat_01")).split(",") if x.strip()]
R_MM = float(OPT.get("r-mm", 50))
OUT = OPT.get("out", "/tmp/sleeve_seam.json")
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


def measure(ob, arm, bones, R_MM):
    me = ob.data
    n = len(me.vertices)
    co = np.empty(n * 3, dtype=np.float64)
    me.vertices.foreach_get("co", co)
    co = co.reshape(n, 3)
    mw = np.array(ob.matrix_world, dtype=np.float64)
    W = co @ mw[:3, :3].T + mw[:3, 3]

    dmin = np.full(n, np.inf)
    for _, (h, t) in bones.items():
        dmin = np.minimum(dmin, seg_dist(W, np.array(h), np.array(t)))
    cA = dmin < (R_MM / 1000.0)

    sh = [v for k, v in bones.items() if k.startswith("DEF-shoulder")]
    if sh:
        xs = np.array([0.5 * (np.array(h)[0] + np.array(t)[0]) for h, t in sh])
        x0 = float(np.mean(np.abs(xs))) * 0.6
    else:
        x0 = 0.0
    cB = np.abs(W[:, 0]) > abs(x0)

    fa = [v for k, v in bones.items() if k.startswith("DEF-forearm.L")]
    if fa:
        h, t = fa[0]
        ax = (np.array(t) - np.array(h))
        ax = ax / max(1e-9, np.linalg.norm(ax))
        axR = ax * np.array([-1.0, 1.0, 1.0])
        proj = np.maximum((W - np.array(h)) @ ax, (W - np.array(h)) @ axR)
        cC = proj > 0.0
    else:
        cC = np.zeros(n, dtype=bool)

    edges = np.empty(len(me.edges) * 2, dtype=np.int64)
    me.edges.foreach_get("vertices", edges)
    edges = edges.reshape(-1, 2)

    def seam(mask):
        cross = mask[edges[:, 0]] != mask[edges[:, 1]]
        if not cross.any():
            return 0, 0.0
        e = edges[cross]
        L = np.linalg.norm(W[e[:, 0]] - W[e[:, 1]], axis=1) * 1000.0
        return int(cross.sum()), float(L.sum())

    out = {"tool_rev": 1, "part": ob.name, "verts": n, "uv_islands": uv_islands(ob),
           "r_mm": R_MM, "arm_bones": len(bones), "criteria": {}, "verdict": "OK"}
    for tag, mask in (("A_dist_band", cA), ("B_shoulder_plane", cB), ("C_elbow_axis", cC)):
        ne, mm = seam(mask)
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
    return 0 if ok else 2


if __name__ == "__main__":
    raise SystemExit(main())
