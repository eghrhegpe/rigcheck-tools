# -*- coding: utf-8 -*-
"""hand_fit.py — 手部「骨位置 vs 顶点群位置」错配（只读）

回答"手为什么绑不上"：骨把手放在体侧，网格把手抱在胸前时，
任何邻近权重算法都在跨这条 gap 做补偿。本件只报错配量与权重覆盖，不改权重。

输出：
  offset_mm   权重顶点质心到 hand 骨 head 的距离
  n_gt        权重 >0.5 / >0.2 的顶点数（覆盖是否成立）

用法：blender -b <blend> -P hand_fit.py
"""
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import bpy
import sys
import os
import json
from mathutils import Vector


def run():
    arm = [o for o in bpy.data.objects if o.type == 'ARMATURE']
    if not arm:
        print("HAND " + json.dumps({"err": "NO_ARMATURE"}))
        return
    arm = arm[0]
    MW = arm.matrix_world
    b = {x.name: x for x in arm.data.bones}
    ms = [o for o in bpy.data.objects if o.type == 'MESH' and any(m.type == 'ARMATURE' for m in o.modifiers)]
    if not ms:
        print("HAND " + json.dumps({"err": "NO_BOUND_MESH"}))
        return
    ob = max(ms, key=lambda o: len(o.data.vertices))
    MWo = ob.matrix_world
    gi = {g.name: g.index for g in ob.vertex_groups}
    out = {}
    for s in ("L", "R"):
        hn = None
        for cand in ("DEF-hand.%s" % s, "hand.%s" % s):
            if cand in b and cand in gi:
                hn = cand
                break
        if not hn:
            out[s] = "no hand group"
            continue
        idx = gi[hn]
        n05 = n02 = 0
        acc = []
        for v in ob.data.vertices:
            w = 0.0
            for g in v.groups:
                if g.group == idx:
                    w = g.weight
                    break
            if w > 0.5:
                n05 += 1
            if w > 0.2:
                n02 += 1
                acc.append(MWo @ v.co)
        hp = MW @ b[hn].head_local
        d = dict(group=hn, n_gt0_5=n05, n_gt0_2=n02)
        if acc:
            c = Vector((0, 0, 0))
            for p in acc:
                c += p
            c /= len(acc)
            d["centroid"] = [round(c.x * 1000), round(c.y * 1000), round(c.z * 1000)]
            d["bone_head"] = [round(hp.x * 1000), round(hp.y * 1000), round(hp.z * 1000)]
            d["offset_mm"] = round((c - hp).length * 1000, 1)
        out[s] = d
    print("HAND " + json.dumps({"mesh": ob.name, "arm": arm.name, "sides": out}, ensure_ascii=False))


if __name__ == "__main__":
    run()
