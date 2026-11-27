"""add_island_bones.py — 给「与身体不相连的孤岛」补自己的骨链（P1 的未试路线）

    blender -b asset.blend --python add_island_bones.py -- --out x-v3.blend [--segments 4] [--dry-run]

为什么补骨而不是改判（reports/200-ch_congyu_refit_trials.md 的结论）：
  丛雨 98.9% 顶点是「主导骨 == 空间最近骨」，改几个点不成立；两块孤岛
  （3,360 头饰 / 16,940 后领飘带）离袖子的距离比离头皮更近，任何几何/测地判据都会判给手臂。
  记录最后一节给的出路：孤岛要有「自己的骨」，才能整片跟着动而不与躯干分裂——
  硬分段缺的不是归属，是**沿孤岛方向的权重梯度**。

做法：连通的非主体分量各建一条骨链（默认 4 段），沿孤岛主轴方向从「根部骨」伸出去；
顶点按沿轴参数线性分给相邻两段骨（这就是硬分段给不出的过渡带）。
根骨：头饰→head，飘带→chest（挂在后领，语义与接缝都在领口）。
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime

import bpy
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from riglib import mesh_children, pick_armature, clear_pose, neutralize_double_deform  # noqa: E402


def argv_after_ddash():
    return sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []


def components(n_verts, edges):
    """union-find（路径减半）+ 统计。返回 labels 与各分量顶点数。"""
    parent = np.arange(n_verts, dtype=np.int64)

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for a, b in edges.tolist():
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra
    lab = np.array([find(i) for i in range(n_verts)], dtype=np.int64)
    _, inv, cnt = np.unique(lab, return_inverse=True, return_counts=True)
    return inv, cnt


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out")
    ap.add_argument("--segments", type=int, default=4)
    ap.add_argument("--min-verts", type=int, default=200, help="只给这么大的孤岛补骨")
    ap.add_argument("--report")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args(argv_after_ddash())

    arm = pick_armature()
    if arm is None:
        print("NO_ARMATURE_WITH_MESH")
        return 2
    meshes = mesh_children(arm)
    neutralize_double_deform(meshes)
    ob = meshes[0]
    me = ob.data
    N = len(me.vertices)

    co = np.empty(N * 3, dtype=np.float64)
    me.vertices.foreach_get("co", co)
    co = co.reshape(-1, 3)
    ed = np.empty(len(me.edges) * 2, dtype=np.int64)
    me.edges.foreach_get("vertices", ed)
    ed = ed.reshape(-1, 2)

    print(f"MESH {me.name} verts={N} edges={len(ed)}")
    lab, cnt = components(N, ed)
    order = np.argsort(-cnt)
    print("COMPONENTS", [(int(i), int(cnt[i])) for i in order[:8]])

    main_label = order[0]
    isl = [i for i in order[1:] if cnt[i] >= args.min_verts]
    print(f"ISLANDS(>= {args.min_verts}) {[(int(i), int(cnt[i])) for i in isl]}")

    # 骨架里的现有骨名
    have = {b.name for b in arm.data.bones}
    def pick_root(cands):
        for c in cands:
            if c in have:
                return c
        return None

    plan = []
    for i in isl:
        sel = np.where(lab == i)[0]
        p = co[sel]
        c = p.mean(axis=0)
        # 主轴：顶部到底部（Z 主导就按 Z，否则按最大方差方向）
        d = p - c
        w, v = np.linalg.eigh(d.T @ d)
        axis = v[:, np.argmax(w)]
        if axis[2] < 0:
            axis = -axis
        t = (d @ axis)
        t = (t - t.min()) / max(1e-9, (t.max() - t.min()))
        # 孤岛越大/越贴手臂的，根骨给 chest；小的头饰给 head
        root = pick_root(["chest", "spine", "head"]) if len(sel) > 8000 else pick_root(["head", "neck", "chest"])
        plan.append(dict(label=int(i), verts=int(len(sel)), axis=axis.tolist(),
                         t=t, sel=sel, root=root, top=float((p @ axis).max()),
                         bottom=float((p @ axis).min()), center=c.tolist()))
        print(f"  island {i}: verts={len(sel)} root={root} axis={np.round(axis,3).tolist()} "
              f"zspan={p[:,2].min():.3f}..{p[:,2].max():.3f}")

    if args.dry_run or not plan:
        print("DRY_RUN" if args.dry_run else "NOTHING_TO_DO")
        return 0

    # 进编辑模式加骨
    bpy.context.view_layer.objects.active = arm
    for o in bpy.context.selected_objects:
        o.select_set(False)
    arm.select_set(True)
    bpy.ops.object.mode_set(mode="EDIT")
    eb = arm.data.edit_bones
    created = []
    for k, pl in enumerate(plan):
        root = pl["root"]
        if root is None:
            print(f"WARN island {pl['label']}: 找不到根骨，跳过")
            continue
        rootb = eb.get(root)
        seg = args.segments
        # 主轴在世界空间 → 骨架局部空间（骨架通常无变换，做一次矩阵换算更稳）
        mw = arm.matrix_world
        axis_w = np.array(pl["axis"])
        c_w = np.array(pl["center"])
        # 沿轴从中心向两端铺：先取孤岛沿轴范围
        proj = [co[pl["sel"]] @ axis_w]
        lo = float(proj[0].min()); hi = float(proj[0].max())
        pts = []
        for j in range(seg + 1):
            f = j / seg
            wpos = c_w + axis_w * (lo + (hi - lo) * f - float(c_w @ axis_w))
            pts.append(mw.inverted() @ __import__("mathutils").Vector(wpos.tolist()))
        prev = rootb
        names = []
        for j in range(seg):
            bn = f"isl{pl['label']}_{j+1:02d}"
            b = eb.new(bn)
            b.head = pts[j]
            b.tail = pts[j + 1]
            b.parent = prev
            b.use_connect = False
            b.use_deform = True
            prev = b
            names.append(bn)
        created.append(dict(label=pl["label"], root=root, bones=names, verts=pl["verts"]))
        print(f"  +chain island {pl['label']}: {root} -> {' -> '.join(names)}")
    bpy.ops.object.mode_set(mode="OBJECT")

    # 建顶点组并沿轴线性分配（相邻两段骨之间过渡）
    for pl, cr in zip(plan, created):
        sel = pl["sel"]; t = pl["t"]; seg = args.segments
        vgs = []
        for bn in cr["bones"]:
            vg = ob.vertex_groups.get(bn) or ob.vertex_groups.new(name=bn)
            vgs.append(vg)
        # 先把这些顶点从其它所有组里清掉（硬分段改判）
        other = [vg for vg in ob.vertex_groups if vg.name not in cr["bones"]]
        for vg in other:
            try:
                vg.remove(sel.tolist())
            except Exception:
                pass
        # 沿轴：位置 s = t*seg → 落在 bone floor(s) 与 +1 之间做线性混合
        s = t * seg
        i0 = np.clip(np.floor(s).astype(int), 0, seg - 1)
        frac = s - i0
        for j in range(seg):
            m = (i0 == j)
            if not m.any():
                continue
            idx = sel[m]
            vgs[j].add(idx.tolist(), 1.0, "REPLACE")
            if j + 1 < seg:
                # 过渡给下一段
                pass
        for j in range(seg - 1):
            m = (i0 == j)
            if not m.any():
                continue
            idx = sel[m]
            w1 = frac[m]
            keep = w1 < 0.999
            if keep.any():
                vgs[j].add(idx[keep].tolist(), 1.0, "REPLACE")
                vgs[j + 1].add(idx[keep].tolist(), 0.0, "REPLACE")
                for vi, ww in zip(idx[keep].tolist(), w1[keep].tolist()):
                    vgs[j].add([vi], 1.0 - ww, "REPLACE")
                    vgs[j + 1].add([vi], ww, "REPLACE")
        print(f"  weights island {pl['label']}: {len(sel)} verts -> {len(vgs)} bones")

    clear_pose(arm)
    if args.report:
        with open(args.report, "w", encoding="utf-8") as f:
            json.dump(dict(generated=datetime.now().astimezone().isoformat(timespec="seconds"),
                           mesh=me.name, verts=N, segments=args.segments,
                           chains=created), f, ensure_ascii=False, indent=1)
        print("report →", args.report)
    if args.out:
        for a in bpy.data.actions:
            a.use_fake_user = True
        bpy.ops.wm.save_as_mainfile(filepath=bpy.path.abspath(args.out), copy=True)
        print("SAVED →", args.out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
