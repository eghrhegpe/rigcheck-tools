# -*- coding: utf-8 -*-
"""clav_yoke.py — 把 `DEF-shoulder` 挪到锁骨位置，并把肩轭（前襟肩部）分一部分权重给它。

    blender -b 02_reheat.blend -P _rigcheck/clav_yoke.py -- \
        --pieces cloth_top_01 --share 0.55 --x 0.10,0.26 --z 0.66,0.74 \
        --out 02_clav.blend [--json r.json]

为什么要有（2026-12-07）：
  抬臂 90° 时前襟整块肩线跟着往上抬。读权重：`cloth_top_01` 在肩区
  （x 0.06–0.24 / z 0.70–0.80，497 顶点）`upper_arm` 均 **0.92**、`shoulder` **0.00**、
  `spine` 0.05——布是手臂在带的，肩线当然跟着手臂走。

  病根在骨架：rigify 出厂的 `DEF-shoulder.L` head 在 `(−0.031, 0.096, 0.958)`，
  **贴着脖子，比肩关节高 22 cm**；heat 按最近骨分配，自然把肩轭判给 `upper_arm`。
  全模型 `shoulder` 权重总量只有 114.6 / 81.9（L/R）。

做法（两步，缺一不可）：
  1. **挪骨**：`DEF-shoulder` head ← `DEF-spine.006` head、tail ← `DEF-upper_arm` head，
     就是一根锁骨。此时它权重≈0，挪动不影响现有着色。
  2. **分权重**：指定件里 `z` 与 `|x|` 双 smoothstep 窗口内的顶点，
     把 `share`（默认 0.55）份额从手臂/躯干平移到本侧 `DEF-shoulder`，再归一化。
     两个方向都必须有过渡带——只在 `z=0.70` 切一刀实测 cloth **24.98×**，
     最坏点就长在那条切线上。

口径边界：
  - 只动权重与骨 rest，不动几何、不重建骨架；跑完必须重跑 `bind_audit` + `pose_sweep`。
  - `share` 太高会把肩轭从手臂上摘干净，抬臂时袖山与自己那片布脱开（目检出坑）；
    0.55 是实测值，上下调要让扫描与看图一起过。
"""
import os
import sys

import numpy as np

try:
    import bpy
except ModuleNotFoundError:          # pragma: no cover
    bpy = None

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

from rigcheck_util import parse_kv_argv, write_json, ensure_utf8_stdio  # noqa: E402

CLAV_REV = 1
CROP_MIN_W = 1e-3   # 处理器口径：归一化后低于这个权重直接裁掉


def smoothstep(a, b, x):
    """0→1 的 smoothstep；a==b 时退化为阶跃（调用方不该传相等值）。"""
    a, b = float(a), float(b)
    t = np.clip((np.asarray(x, dtype=float) - a) / max(b - a, 1e-9), 0.0, 1.0)
    return t * t * (3 - 2 * t)


def yoke_window(P, x0, x1, z0, z1):
    """肩轭窗口：|x| 从 x0→x1 由 1 衰减到 0，z 从 z0→z1 由 0 升到 1，两者相乘。

    返回 0..1 的份额系数；1 = 完全交给 shoulder。**两个方向都要有带宽**，
    否则窗口边界就是新的权重陡坎（实测 24.98× 的反例）。"""
    P = np.asarray(P, dtype=float)
    fx = 1.0 - smoothstep(x0, x1, np.abs(P[:, 0]))
    fz = smoothstep(z0, z1, P[:, 2])
    return fx * fz


def retarget(w, P, share, x0, x1, z0, z1, arm_key="upper_arm", bone_l="DEF-shoulder.L",
             bone_r="DEF-shoulder.R", min_share=0.02):
    """按窗口把 `share` 份额移给本侧 shoulder。返回 (新权重列表, 改动顶点数)。"""
    f = yoke_window(P, x0, x1, z0, z1) * float(share)
    out = []
    n = 0
    for i, wi in enumerate(w):
        s = float(f[i])
        if s < min_share:
            out.append(dict(wi))
            continue
        # 注意：**不能因为「这点本来不跟手臂」就跳过**。跳过会让窗口里那些零手臂权重
        # 的顶点（交领带）留在原地，而邻居拿到 0.55 —— 窗口内部立刻出一条竖坎，
        # 实测 canonical cloth 直接 17.39×。窗口内一律按份额平移，归一化负责收尾。
        bone = bone_l if P[i][0] >= 0 else bone_r
        new = {k: v * (1.0 - s) for k, v in wi.items()}
        new[bone] = new.get(bone, 0.0) + s
        tot = sum(new.values())
        out.append({k: v / tot for k, v in new.items() if v / tot >= CROP_MIN_W})
        n += 1
    return out, n


def move_clavicle(arm, side):
    """把 `DEF-shoulder.<side>` 改成锁骨：head=spine.006 head，tail=upper_arm head。"""
    bpy.context.view_layer.objects.active = arm
    bpy.ops.object.mode_set(mode="EDIT")
    eb = arm.data.edit_bones
    sh = eb["DEF-shoulder.%s" % side]
    sp = eb["DEF-spine.006"]
    ua = eb["DEF-upper_arm.%s" % side]
    sh.head = sp.head.copy()
    sh.tail = ua.head.copy()
    h = tuple(round(x, 3) for x in sh.head)
    t = tuple(round(x, 3) for x in sh.tail)
    bpy.ops.object.mode_set(mode="OBJECT")
    return h, t


def main(argv=None) -> int:
    o = parse_kv_argv(argv) if argv is not None else parse_kv_argv()
    pieces = [x for x in str(o.get("pieces", "")).split(",") if x]
    if not pieces:
        print("× 需要 --pieces", file=sys.stderr)
        return 2
    share = float(o.get("share", 0.55))
    x0, x1 = [float(v) for v in str(o.get("x", "0.10,0.26")).split(",")]
    z0, z1 = [float(v) for v in str(o.get("z", "0.66,0.74")).split(",")]
    arm = [ob for ob in bpy.data.objects if ob.type == "ARMATURE"][0]
    moves = {}
    for side in ("L", "R"):
        moves[side] = move_clavicle(arm, side)
        print("CLAV DEF-shoulder.%s head=%s tail=%s" % (side, moves[side][0], moves[side][1]))
    rows = []
    for p in pieces:
        ob = bpy.data.objects.get(p)
        if ob is None:
            print("× 找不到件 %s" % p, file=sys.stderr)
            return 2
        me = ob.data
        names = {g.name for g in ob.vertex_groups}
        for b in ("DEF-shoulder.L", "DEF-shoulder.R"):
            if b not in names:
                ob.vertex_groups.new(name=b)
        gi = {g.index: g.name for g in ob.vertex_groups}
        P = np.array([v.co[:] for v in me.vertices])
        w = [{gi[g.group]: g.weight for g in v.groups} for v in me.vertices]
        new, n = retarget(w, P, share, x0, x1, z0, z1)
        for i in range(len(me.vertices)):
            for g in list(ob.vertex_groups):
                v = new[i].get(g.name)
                if v:
                    g.add([i], v, "REPLACE")
                else:
                    g.remove([i])
        print("CLAV %-14s %4d 顶点把 %.2f 份额交给 shoulder（|x| %.2f→%.2f，z %.2f→%.2f）"
              % (p, n, share, x0, x1, z0, z1))
        rows.append({"piece": p, "moved": n})
    res = {"tool_rev": CLAV_REV, "share": share, "x": [x0, x1], "z": [z0, z1],
           "bones": {k: {"head": list(v[0]), "tail": list(v[1])} for k, v in moves.items()},
           "pieces": rows}
    if o.get("out"):
        bpy.ops.wm.save_as_mainfile(filepath=os.path.abspath(str(o["out"])))
        print("SAVE %s" % o["out"])
    if o.get("json"):
        print("json → %s" % write_json(str(o["json"]), res, indent=1))
    return 0


if __name__ == "__main__":
    ensure_utf8_stdio()
    sys.exit(main())
