# -*- coding: utf-8 -*-
"""clip_part_probe.py — 「动作存在性」按件判：文件里真实 clip 逐帧，量每件动没动、跟上没跟上

    blender -b asset.blend -P papers/clip_part_probe.py -- [--step 4] [--dead 0.20] [--out r.json]

为什么（docs/1067 §六点十五）：现有闸门里**没有一条**判「这件该不该跟着动」：
  - `bind_gate` G3 只问「转这根骨有没有东西动」（每根骨一次，不看件）；
  - G6 只问「边长拉伸比」（相对 A 姿基线），分类错就整套阈值错配（外套叫 hair → 1.00× 假绿）；
  - `anim_limits` 只判关节角合规（反关节/同相/拉长），不看件；
  - `anim_probe` 只给全模型聚合形变。

本探针把判据落到件上：**每件在 clip 里的最大位移 ≥ 它主导骨末端弧长的 dead 比例**，
否则记 `DEAD`（名义上绑在这根骨、实际没参与动作）。反向也能抓：位移 > 2.0× 骨末端弧长
记 `RUNAWAY`（被别的骨拖走/被拉伸）。两档都只看几何位移，与姿态基准（A/T）无关。

输出：逐 clip × 逐件表（只列 DEAD/RUNAWAY 与最坏 10 件）+ JSON。
"""
from __future__ import annotations

import json
import os
import sys

import bpy
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import riglib  # noqa: E402
from rigcheck_util import ensure_utf8_stdio, parse_kv_argv  # noqa: E402

ensure_utf8_stdio()
OPT = parse_kv_argv()
STEP = int(OPT.get("--step", 4))
DEAD_R = float(OPT.get("--dead", 0.20))
WILD_R = float(OPT.get("--wild", 2.0))
OUT = OPT.get("--out")
CLIPS = [c.strip() for c in OPT.get("--clips", "").split(",") if c.strip()]

arm = max([o for o in bpy.data.objects if o.type == "ARMATURE"],
          key=lambda o: len(o.data.bones))
meshes = [o for o in bpy.data.objects if o.type == "MESH"
          and any(m.type == "ARMATURE" for m in o.modifiers)]
acts = [a for a in bpy.data.actions
        if not CLIPS or a.name in CLIPS]
if not acts:
    print("NO_CLIP")
    raise SystemExit(0)


def sample(ob):
    dg = bpy.context.evaluated_depsgraph_get()
    ev = ob.evaluated_get(dg)
    me = ev.to_mesh()
    mw = ev.matrix_world
    pts = np.array([mw @ v.co for v in me.vertices])
    ev.to_mesh_clear()
    return pts


def dom_of(ob):
    tot = {}
    for v in ob.data.vertices:
        for g in v.groups:
            nm = ob.vertex_groups[g.group].name
            tot[nm] = tot.get(nm, 0.0) + g.weight
    return max(tot, key=tot.get) if tot else ""


def bone_tip_travel(name, frames, ag):
    """该骨末端在这些帧里的最大位移（米）；骨不在骨架里返回 None。"""
    pb = ag.pose.bones.get(name)
    if pb is None:
        return None
    pts = []
    for f in frames:
        bpy.context.scene.frame_set(f)
        bpy.context.view_layer.update()
        pts.append((ag.matrix_world @ pb.tail).copy())
    if not pts:
        return None
    first = pts[0]
    return max((p - first).length for p in pts)


rows = {}
for act in acts:
    # slotted action：不绑 slot 会「换了动作、画面没换」（这条是 anim_probe 早就踩过的坑，
    # 本探针第一次跑就整段 0 位移、却又因为骨末端也没动而一条 DEAD 都不报——**静默通过**）
    _ad, slot = riglib.bind_action(arm, act)
    if slot is None and getattr(act, "slots", None):
        print("CLIP %-16s SKIP 没有属于该骨架的 slot" % act.name)
        continue
    f0, f1 = (int(act.frame_range[0]), int(act.frame_range[1]))
    frames = list(range(f0, f1 + 1, max(1, STEP)))
    rest = {o.name: sample(o) for o in meshes}
    tips = {}
    for f in frames:
        bpy.context.scene.frame_set(f)
        bpy.context.view_layer.update()
        for b in arm.pose.bones:
            if b.name not in tips:
                tips[b.name] = []
            tips[b.name].append((arm.matrix_world @ b.tail).copy())
    dead, wild = [], []
    for o in meshes:
        dom = dom_of(o)
        trav = 0.0
        if dom in tips and len(tips[dom]) > 1:
            p0 = tips[dom][0]
            trav = max((p - p0).length for p in tips[dom])
        mx = 0.0
        for f in frames:
            bpy.context.scene.frame_set(f)
            bpy.context.view_layer.update()
            d = np.linalg.norm(sample(o) - rest[o.name], axis=1).max()
            mx = max(mx, float(d))
        row = {"part": o.name, "dom": dom, "move_mm": round(mx * 1000, 1),
               "bone_mm": round(trav * 1000, 1),
               "ratio": round(mx / trav, 2) if trav > 1e-6 else None}
        if trav > 0.02 and mx < DEAD_R * trav:
            row["flag"] = "DEAD"
            dead.append(row)
        elif trav > 1e-6 and mx > WILD_R * trav + 0.02:
            row["flag"] = "RUNAWAY"
            wild.append(row)
    rows[act.name] = {"frames": frames, "dead": dead, "wild": wild,
                      "parts": len(meshes)}
    print("CLIP %-16s frames=%s DEAD=%d RUNAWAY=%d"
          % (act.name, "%d..%d/%d" % (f0, f1, STEP), len(dead), len(wild)))
    for r in (dead + wild)[:8]:
        print("  %-8s %-18s move=%7.1fmm bone=%7.1fmm ratio=%s"
              % (r["flag"], r["part"], r["move_mm"], r["bone_mm"], r["ratio"]))

if OUT:
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(rows, f, ensure_ascii=False, indent=1)
    print("OUT", OUT)
