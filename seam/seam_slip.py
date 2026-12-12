# AI生成
"""seam_slip.py — 第五项检测：接缝错位（边长增量看不见的那种坏）

    blender -b x.blend -P seam_slip.py -- --out r.json [--deg 45] [--tol 0.006] [--bones a,b]
    blender -b --factory-startup -P seam_slip.py -- --glb x.glb --out r.json

为什么需要它（2026-11-27 DeepSeek 娘实测）：
  那份资产是「硬分段 + 分离壳」——头发 4,799 点绑 Head、2,580 点绑 Spine2，两半之间没有共享边。
  头骨转 45°，一半跟着走 91 mm、一半原地不动，整片错开，但**每条边的长度分毫未变**：
  边长增量只有 0.01–0.09 mm，是"完美通过"。丛雨的糖纸反而被边长判据抓住了。
  所以边长增量是「连续面被拆给两根骨」的尺子，不是「两块各自为政」的尺子。

本脚本量的东西：
  在静息姿态下，把所有网格和在一起建一棵 KD 树，取「欧氏距离 ≤ tol 但主导骨不同」的点对，
  这些点对就是视觉上的接缝（同一张面上的分界，或两块壳之间的缝）。
  摆一根骨之后，量每对点的**位移向量之差** |Δi − Δj|：
    - 连续面被拆给两根骨 → Δ 差 ≈ 撕裂量，和边长增量同量级（互补，不是重复）；
    - 两块独立壳 → 边长不变但 Δ 差 = 缝隙张开量，只有这里能量到。
  p95 比峰值稳（撕裂由最坏那条边决定，但单点离群会把均值带跑）。

输出：每根骨 × 每轴 × 每符号一行，给 max / p95 / 超线对数，以及最坏那一对的所属物体。
"""
import json
import math
import os
import sys
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
from datetime import datetime

import bpy
import numpy as np
from mathutils import Euler, Matrix
from mathutils.kdtree import KDTree

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import os as _os, sys as _sys
from riglib import pick_armature, mesh_children, clear_pose, neutralize_double_deform, sample_world  # noqa: E402
from rigcheck_util import gate_mm, repo_rel  # noqa: E402  （R9-F6：闸门口径唯一实现；路径唯一归口）

MAX_PAIRS = 300_000


import os as _rcu_os, sys as _rcu_sys
from rigcheck_util import parse_kv_argv as opts  # noqa: E402  （R9-F2：CLI 解析唯一实现）
from weight.weight_util import dominant_names  # noqa: E402  （主导骨唯一实现）


def world_verts(meshes, dg):
    """seam_slip 的全局索引口径：riglib 的世界坐标快照 + 各件起点。

    返回 ({name: (co_world N×3, off, n)}, 总顶点数)，按 meshes 顺序编号。
    """
    snap = sample_world(meshes, dg, want_edges=False)
    out, off = {}, 0
    for ob in meshes:
        co = snap[ob.name]
        out[ob.name] = (co, off, len(co))
        off += len(co)
    return out, off


def dominant_bone(ob):
    """每顶点主导骨名（权重最大那根，空则空串）；唯一实现在 weight_util.dominant_names。"""
    return dominant_names([g.name for g in ob.vertex_groups], ob.data.vertices)

def dup_groups(meshes, parts, tol=0.003):
    """找出「同一张皮的副本」（顶点数相同、包围盒几乎重合）。

    MMD 风格资产常带一个偏移 1 mm 的描边副本（本例 `Body` 与 `Body MMD outline`）。
    两个副本坐标几乎重合、主导骨却可能不同，不排除就会报出根本不存在的“接缝”。
    返回每个网格的组号：同组视为同一张表面。
    """
    counts = {ob.name: len(ob.data.vertices) for ob in meshes}
    boxes = {n: (v[0].min(0), v[0].max(0)) for n, v in parts.items()}
    grp, groups = {}, []
    for ob in meshes:
        n = ob.name
        if n in grp:
            continue
        gid = len(groups)
        grp[n] = gid
        for m in meshes:
            if m.name in grp or m.name == n:
                continue
            if counts[m.name] != counts[n]:
                continue
            lo1, hi1 = boxes[n]
            lo2, hi2 = boxes[m.name]
            if np.abs(lo1 - lo2).max() < tol and np.abs(hi1 - hi2).max() < tol:
                grp[m.name] = gid
        groups.append(gid)
    return grp


def build_pairs(meshes, parts, tol, log, dominant=None):
    """静息下取「距离 ≤ tol 且主导骨不同」的点对。

    dominant：调用方已经算过 `dominant_bone` 时按 meshes 同序拼好传进来，
    免得这里对同一批网格再全量扫一遍权重（defect_export 本来就要这份数）。
    """
    if dominant is not None:
        dom_all, off = dominant, len(dominant)
    else:
        dom_all, off = [], 0
        for ob in meshes:
            d = dominant_bone(ob)
            dom_all.append(d)
            off += len(d)
        dom_all = np.concatenate(dom_all)

    grp = dup_groups(meshes, parts)
    grp_all = np.zeros(off, dtype=np.int32)
    ob_all = np.zeros(off, dtype=np.int32)
    for k, ob in enumerate(meshes):
        o = parts[ob.name][1]
        n = parts[ob.name][2]
        grp_all[o:o + n] = grp[ob.name]
        ob_all[o:o + n] = k
    ndup = len({g for g in grp.values()})
    if ndup < len(meshes):
        log(f"DUP_SHELLS {len(meshes) - ndup} 个副本已合并（同一张皮的描边壳不参与配对）")

    xyz = np.zeros((off, 3))
    for name, (co, o, n) in parts.items():
        xyz[o:o + n] = co
    kd = KDTree(off)
    for i in range(off):
        kd.insert(xyz[i], i)
    kd.balance()
    log(f"KD built n={off}")

    pi, pj = [], []
    step = max(1, off // 60000)          # 大网格抽样，够定位问题即可
    for i in range(0, off, step):
        for _, j, dist in kd.find_range(xyz[i], tol):
            if j <= i or dom_all[i] == dom_all[j]:
                continue
            # 同一张皮的副本之间（描边壳 vs 本体）不配对；单个网格时上面恒等，不触发
            if ob_all[i] != ob_all[j] and grp_all[i] == grp_all[j]:
                continue
            pi.append(i)
            pj.append(j)
    pi = np.array(pi, dtype=np.int32)
    pj = np.array(pj, dtype=np.int32)
    if len(pi) > MAX_PAIRS:
        keep = np.linspace(0, len(pi) - 1, MAX_PAIRS).astype(np.int64)
        pi, pj = pi[keep], pj[keep]
    log(f"PAIRS {len(pi)}（抽样 1/{step}，主导骨不同，距离≤{tol*1000:.1f}mm）")
    return pi, pj, dom_all


def main():
    o = opts()
    out = o.get("out")
    if not out:
        print("need --out")
        return 2

    def log(msg):
        print(f"  {msg}")

    if o.get("glb"):
        bpy.ops.import_scene.gltf(filepath=os.path.abspath(o["glb"]))
        arm = pick_armature()
    else:
        arm = pick_armature()
    if arm is None:
        print("NO_ARMATURE_WITH_MESH")
        return 2
    meshes = mesh_children(arm)
    deg = float(o.get("deg", 45))

    clear_pose(arm)
    arm.data.pose_position = "POSE"
    # 与交付仪表同口径：先中和 parent_type='ARMATURE' 造成的双重形变，否则 .blend 会偏高约 1.85×
    fixed = neutralize_double_deform(meshes)
    if fixed:
        log(f"DOUBLE_DEFORM 已中和: {fixed}")
    bpy.context.view_layer.update()
    dg = bpy.context.evaluated_depsgraph_get()
    rest, nall = world_verts(meshes, dg)
    z = np.concatenate([v[0][:, 2] for v in rest.values()])
    height = float(z.max() - z.min())
    gate = float(o.get("gate", gate_mm(height)))
    tol = float(o.get("tol", 0.006))
    log(f"ASSET {arm.name} height={height:.3f}m gate={gate:.2f}mm meshes={len(meshes)}")

    pi, pj, dom_all = build_pairs(meshes, rest, tol, log)
    if len(pi) == 0:
        print("NO_SEAM_PAIRS（没有主骨不同的近邻对，等于没有接缝，或 tol 太小）")
        return 0

    owner = np.zeros(nall, dtype=np.int32)
    names = []
    for k, (name, (co, off, n)) in enumerate(rest.items()):
        owner[off:off + n] = k
        names.append(name)

    bones = [b for b in arm.data.bones if b.use_deform]
    if o.get("bones"):
        want = {s.strip() for s in o["bones"].split(",")}
        bones = [b for b in bones if b.name in want]

    rows = []
    for b in bones:
        for axis, aname in ((0, "X"), (1, "Y"), (2, "Z")):
            for sign in (1, -1):
                clear_pose(arm)
                pb = arm.pose.bones.get(b.name)
                if pb is None:
                    continue
                e = [0.0, 0.0, 0.0]
                e[axis] = math.radians(deg * sign)
                pb.rotation_euler = Euler(e, "XYZ")
                bpy.context.view_layer.update()
                cur, _ = world_verts(meshes, bpy.context.evaluated_depsgraph_get())
                delta = np.zeros((nall, 3))
                for name, (co, off, n) in cur.items():
                    delta[off:off + n] = co - rest[name][0]
                slip = np.linalg.norm(delta[pi] - delta[pj], axis=1)
                worst = int(np.argmax(slip))
                same = owner[pi] == owner[pj]
                s_in, s_cross = slip[same], slip[~same]
                rows.append({
                    "bone": b.name, "axis": aname, "deg": deg * sign,
                    "max_mm": round(float(slip.max()) * 1000, 2),
                    "p95_mm": round(float(np.percentile(slip, 95)) * 1000, 2),
                    "over": int((slip * 1000 > gate).sum()),
                    # 同一网格内＝连续面被分给两根骨，必是可见裂口；
                    # 跨物体＝分件（头/身/衣）之间的缝，可能被穿插盖住，要看图。
                    "in_mm": round(float(s_in.max()) * 1000, 2) if len(s_in) else 0.0,
                    "cross_mm": round(float(s_cross.max()) * 1000, 2) if len(s_cross) else 0.0,
                    "in_over": int((s_in * 1000 > gate).sum()),
                    "cross_over": int((s_cross * 1000 > gate).sum()),
                    "same_mesh": bool(same[worst]),
                    "pair": [names[owner[pi[worst]]], names[owner[pj[worst]]]],
                })

    rows.sort(key=lambda r: -r["max_mm"])
    over_gate = [r for r in rows if r["max_mm"] > gate]
    print(f"SLIP_POSES over_gate {len(over_gate)} / {len(rows)}")
    for r in rows[:10]:
        tag = "同壳" if r["same_mesh"] else "跨件"
        print(f"    {r['bone']:24s} {r['axis']}{r['deg']:+.0f}  "
              f"max={r['max_mm']:8.2f}mm p95={r['p95_mm']:6.2f} over={r['over']:5d}  "
              f"[{tag} {r['pair'][0]} ↔ {r['pair'][1]}]  "
              f"同壳 {r['in_mm']:.1f}/跨件 {r['cross_mm']:.1f}")

    rep = {
        "generated": datetime.now().astimezone().isoformat(timespec="seconds"),
        "source": repo_rel(o["glb"] if o.get("glb") else bpy.data.filepath),
        "armature": arm.name, "meshes": len(meshes),
        "height_m": round(height, 4), "gate_mm": round(gate, 2),
        "tol_mm": round(tol * 1000, 2), "pairs": int(len(pi)),
        "deg": deg, "poses": len(rows), "over_gate": len(over_gate),
        "worst": rows[:20],
    }
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    with open(out, "w", encoding="utf-8") as f:
        json.dump(rep, f, ensure_ascii=False, indent=1)
    print(f"report → {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
