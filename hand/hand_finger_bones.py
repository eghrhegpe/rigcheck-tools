# -*- coding: utf-8 -*-
"""hand_finger_bones.py — 从测地中轴自动放指骨（3 节/指），并自验位置与权重

    blender -b asset.blend -P _rigcheck/hand_finger_bones.py -- \
        --side R [--merge 0.010] [--save out.blend] [--json o.json]

为什么这么做（ADR 十九补十一）：手摆骨位最容易错在「凭眼估」。这里骨位全部从几何算：
  每个指尖跑一次手内 Dijkstra → 每 10% 距离取环带质心 → 得到一条从基座到指尖的中轴折线
  → 沿折线切三段（远端 0–0.4、中 0.4–0.7、近端 0.7–1.0）→ 骨 head/tail 落在折线上。
权重按同一套测地比例分带，DEF-hand 只在基座 90% 以外留残余。

自验两项（脚本自己打印，不靠看图）：
  POS   每根骨中点离「本管顶点」的最近距离（≤ 管半径即视为在管内）
  POSE  摆远端骨 40°，本管最大位移 vs **管外最大位移**（管外应≈0，证明零串扰）

边界：这套只解决「位置」；「哪几根算指」仍是解剖判定——资产若有多余短突，
  脚本会照着结构给每根建骨（koharu 实测 7 个指尖 → 7 条链），需先用
  finger_count 的候选/去重口径收掉多余短突，或补命名规则后按基座排序定 index/pinky。
"""
import json
import os
import sys

import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import numpy as np

try:
    import bpy
except ModuleNotFoundError:                     # 单测环境没有 bpy
    bpy = None

SEGS = (("01", 1.00, 0.70), ("02", 0.70, 0.40), ("03", 0.40, 0.00))


def path_point(path, f):
    """沿折线取参数点（纯函数，单测用）。path 是 N 点，f∈[0,1]，0=指尖。"""
    n = len(path) - 1
    idx = min(max(float(f), 0.0) * n, float(n))
    i0 = int(np.floor(idx))
    i1 = min(i0 + 1, n)
    t = idx - i0
    return (1 - t) * path[i0] + t * path[i1]


def _opt(k, d=None):
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    for i, a in enumerate(argv):
        if a == "--" + k and i + 1 < len(argv):
            return argv[i + 1]
        if a.startswith("--" + k + "="):
            return a.split("=", 1)[1]
    return d


HERE = os.path.dirname(os.path.abspath(__file__))


def main(argv=None):
    from mathutils import Vector

    import hand_views as hv
    import finger_count as fc
    from pose import pose_sweep as ps

    SIDE = str(_opt("side", "R")).upper()[:1]
    BONE = "DEF-hand." + SIDE
    PN = fc.pick_part(BONE, "arm_" + SIDE)
    M = bpy.data.objects[PN]
    ARM = next(o for o in bpy.data.objects if o.type == "ARMATURE" and BONE in o.data.bones)

    V = ps._co(M).astype(float)
    E = np.array([[e.vertices[0], e.vertices[1]] for e in M.data.edges])
    HAND = hv._hand_verts(M, BONE)
    r = fc.count_side(SIDE, PN, BONE, float(_opt("merge", 0.010)))
    tips = [int(np.argmin(np.linalg.norm(V - np.array(p), axis=1))) for _d, p in r["points"]]
    own, D = hv.geodesic_partition(V, E, HAND, tips)
    print("TIPSN %d" % len(tips))

    tubes = []
    for k in range(len(tips)):
        S = np.array([i for i in HAND if own[i] == k and D[k][i] < 1e8])
        if len(S) < 20:
            continue
        L = float(D[k][S].max())
        path = []
        for f in np.arange(0.0, 1.01, 0.1):
            lo, hi = max(0.0, f * L - 0.004), f * L + 0.004
            sel = S[(D[k][S] >= lo) & (D[k][S] <= hi)]
            if len(sel) == 0:
                sel = S[np.argsort(np.abs(D[k][S] - f * L))[:6]]
            path.append(V[sel].mean(0))
        tubes.append({"k": k, "S": S, "L": L, "path": np.array(path), "tip": V[tips[k]]})
        print("TUBE %d verts %d L %.1fmm base->tip %.1fmm" % (k, len(S), 1000 * L,
                                                              1000 * np.linalg.norm(path[-1] - path[0])))

    # 骨段：沿 path 三段（远端 0-0.4、中 0.4-0.7、近端 0.7-1.0）
    def pt(p, f):
        return path_point(p, f)

    # 按「基座位置沿掌宽方向排序」决定 index/middle/ring/pinky；最短且方向偏的是 thumb
    arm_dir = np.array((ARM.matrix_world.to_3x3() @ (ARM.data.bones[BONE].tail_local
                                                     - ARM.data.bones[BONE].head_local)), float)
    arm_dir /= np.linalg.norm(arm_dir)
    c, n = hv.part_matrix(V[list(HAND)])
    width = np.cross(n, arm_dir)
    width /= (np.linalg.norm(width) + 1e-12)
    base = np.array([path_point(t["path"], 1.0) for t in tubes])
    proj = base @ width
    order = np.argsort(proj)
    Lmax = max(t["L"] for t in tubes)
    names = []
    for rank, idx in enumerate(order):
        t = tubes[idx]
        short = t["L"] < 0.55 * Lmax
        names.append("DEF-thumb" if short else "DEF-f%d" % (rank + 1))
        print("NAME tube %d -> %s (L %.1fmm, base_proj %.0fmm)" % (t["k"], names[-1],
                                                                   1000 * t["L"], 1000 * proj[idx]))

    import re as _re
    # 按侧判：R 侧已建过不该拦住 L 侧的建骨（两侧分两趟跑是常态）
    if any(_re.match(r"^DEF-(f\d+|thumb)\.", b.name) and b.name.endswith("." + SIDE)
           for b in ARM.data.bones):
        print("SKIP 该侧已有指骨，不重复建（side=%s）" % SIDE)
        sys.exit(0)
    bpy.context.view_layer.objects.active = ARM
    ARM.select_set(True)
    bpy.ops.object.mode_set(mode="EDIT")
    eb = ARM.data.edit_bones
    created = []
    for nm, t in zip(names, tubes):
        pth = t["path"]
        segs = [("01", 1.00, 0.70), ("02", 0.70, 0.40), ("03", 0.40, 0.00)]
        prev = None
        for suf, f0, f1 in segs:
            name = "%s.%s.%s" % (nm, suf, SIDE)
            b = eb.new(name)
            b.head = Vector(pt(pth, f0))
            b.tail = Vector(pt(pth, f1))
            b.use_deform = True
            b.parent = prev if prev else eb[BONE]
            b.use_connect = bool(prev)
            prev = b
            created.append(name)
    bpy.ops.object.mode_set(mode="OBJECT")
    print("BONES %d 新建" % len(created))

    # 权重：按测地比例分带，DEF-hand 只留残余
    for nm, t in zip(names, tubes):
        S, L, Dk = t["S"], t["L"], D
        k = t["k"]
        f = Dk[k][S] / L
        def grp(name):
            return M.vertex_groups.get(name) or M.vertex_groups.new(name=name)
        g1, g2, g3 = grp("%s.01.%s" % (nm, SIDE)), grp("%s.02.%s" % (nm, SIDE)), grp("%s.03.%s" % (nm, SIDE))
        gh = M.vertex_groups.get(BONE)
        for i, fi in zip(S, f):
            if fi < 0.40:
                g3.add([int(i)], 1.0, "REPLACE"); g2.add([int(i)], 0.0, "REPLACE"); g1.add([int(i)], 0.0, "REPLACE")
            elif fi < 0.70:
                w = (0.70 - fi) / 0.30
                g3.add([int(i)], 1.0 - w, "REPLACE"); g2.add([int(i)], w, "REPLACE"); g1.add([int(i)], 0.0, "REPLACE")
            elif fi < 0.95:
                w = (0.95 - fi) / 0.25
                g2.add([int(i)], 1.0 - w, "REPLACE"); g1.add([int(i)], w, "REPLACE"); g3.add([int(i)], 0.0, "REPLACE")
            else:
                w = (1.0 - fi) / 0.05 * 0.5
                g1.add([int(i)], w, "REPLACE"); g3.add([int(i)], 0.0, "REPLACE"); g2.add([int(i)], 0.0, "REPLACE")
            if gh is not None:
                gh.add([int(i)], max(0.0, 0.5 * (fi - 0.9) / 0.1) if fi > 0.9 else 0.0, "REPLACE")
    print("WEIGHTS done")

    # 验证 1：骨轴线到手的距离（骨必须落在管内）
    dg = bpy.context.evaluated_depsgraph_get()
    for nm, t in zip(names, tubes):
        for suf in ("01", "02", "03"):
            b = ARM.data.bones["%s.%s.%s" % (nm, suf, SIDE)]
            mid = 0.5 * (np.array(b.head_local) + np.array(b.tail_local))
            d = float(np.min(np.linalg.norm(V[t["S"]] - mid, axis=1)))
            print("POS %s mid 离本管最近顶点 %.1fmm | 段长 %.1fmm"
                  % (b.name, 1000 * d, 1000 * np.linalg.norm(np.array(b.tail_local) - np.array(b.head_local))))

    # 验证 2：摆远端骨 40°，位移是否只落在本管
    for nm, t in zip(names, tubes):
        bn = "%s.03.%s" % (nm, SIDE)
        pb = ARM.pose.bones[bn]
        pb.rotation_mode = "XYZ"
        P0 = ps._co(M).astype(float)
        pb.rotation_euler = (np.deg2rad(40), 0, 0)
        bpy.context.view_layer.update()
        P1 = ps._co(M).astype(float)
        d = np.linalg.norm(P1 - P0, axis=1)
        inside = float(d[t["S"]].max()) if len(t["S"]) else 0.0
        outside = np.delete(d, t["S"])
        print("POSE %s 本管最大位移 %.1fmm | 管外最大 %.1fmm | 管外>1mm 顶点 %d"
              % (bn, 1000 * inside, 1000 * float(outside.max()),
                 int((outside > 0.001).sum())))
        pb.rotation_euler = (0, 0, 0)
        bpy.context.view_layer.update()

    sp = _opt("save")
    if sp:
        bpy.ops.wm.save_as_mainfile(filepath=sp)
        print("SAVED " + sp)
    jp = _opt("json")
    if jp:
        with open(jp, "w", encoding="utf-8") as f:
            json.dump({"side": SIDE, "bones": created, "tubes": [{"k": int(t["k"]), "verts": int(len(t["S"]))}
                                                                for t in tubes]}, f, ensure_ascii=False, indent=1)
        print("JSON " + jp)



if __name__ == "__main__":
    sys.exit(main() or 0)
