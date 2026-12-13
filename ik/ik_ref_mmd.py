"""ik_ref_mmd：给「人工作者」参照件（MMD/PMX，mmd_tools 导入）量同一组 IK 读数。

为什么单独一支：MMD 的腿是 ひざ(chain 2 IK→足ＩＫ) + 足首(DAMPED_TRACK→ひざ) + 足首(chain 1 IK→つま先ＩＫ)，
没有 Rigify 的 IK_FK 开关，也没有 ORG/MCH 中间层。硬塞进 ik_mode_probe 的 Rigify 路径只会报 NO_SWITCH。

用途只有一个：当对照线。体检脚本在 Tripo 件上量出 0.0 / NA / 大拉伸时，先在这件上重跑一次——
参照件也出同样毛病，问题在脚本；参照件干净，问题才归到资产。

用法：blender -b --factory-startup -P ik_ref_mmd.py -- <blend> <out.json> [--mm 40]
口径与 ik_mode_probe 逐条对齐：跟手 = 足部顶点位移中位数/位移量；闭合 = 末端骨 head 到 IK 目标的距离；
拉伸 = 小腿+足区（排除膝上 30mm 带与短边）的边长比与绝对毫米。
"""

import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
__import__("sys").path.insert(0, __import__("os").path.dirname(__import__("os").path.abspath(__file__)))
import os
from core.eval import vert_map  # noqa: E402  （唯一实现：core/eval.py）

import json
import sys

import bpy
import numpy as np
from rigcheck_util import write_json  # noqa: E402  （读数落盘唯一写法：tmp+fsync+replace）
from mathutils import Matrix

argv = sys.argv[sys.argv.index("--") + 1:]
SRC, OUT = argv[0], argv[1]
MM = 40.0
if "--mm" in argv:
    MM = float(argv[argv.index("--mm") + 1])

bpy.ops.wm.open_mainfile(filepath=SRC)
arm = max([o for o in bpy.data.objects if o.type == 'ARMATURE'], key=lambda a: len(a.data.bones))
ms = [o for o in bpy.data.objects if o.type == 'MESH'
      and any(m.type == 'ARMATURE' and m.object == arm for m in o.modifiers)]
for o in bpy.data.objects:
    o.hide_set(False)
    o.hide_viewport = False

rec = {"file": SRC.split("/")[-1], "bones": len(arm.data.bones), "mm": MM, "kind": "mmd_ref"}
if not arm.pose.bones.get("足ＩＫ.L"):
    rec["verdict"] = "NOT_MMD"
    write_json(OUT, rec, indent=1)
    print("REF", json.dumps(rec, ensure_ascii=False))
    raise SystemExit(0)


def snap():

    return vert_map(ms)   # 唯一实现：core/eval.py



def side_mesh(side):
    best, n_best, max_w = None, -1, 0.0
    for m in ms:
        gi = {g.name: g.index for g in m.vertex_groups}
        names = {f"足首.{side}", f"つま先.{side}"}
        if not (names & set(gi)):
            continue
        if f"足首.{side}" in gi:
            for v in m.data.vertices:
                for g in v.groups:
                    if g.group == gi[f"足首.{side}"] and g.weight > max_w:
                        max_w = g.weight
        idx = {gi[n] for n in names if n in gi}
        cnt = sum(1 for v in m.data.vertices
                  if sum(g.weight for g in v.groups if g.group in idx) > 0.5)
        if cnt > n_best:
            best, n_best = m, cnt
    return best, n_best, round(max_w, 2)


for pb in arm.pose.bones:
    pb.matrix_basis = Matrix.Identity(4)
bpy.context.view_layer.update()
rest = snap()

side_res = {}
for side in ("L", "R"):
    ik = arm.pose.bones.get(f"足ＩＫ.{side}")
    ankle = arm.pose.bones.get(f"足首.{side}")
    knee = arm.pose.bones.get(f"ひざ.{side}")
    thigh = arm.pose.bones.get(f"足.{side}")
    if not (ik and ankle and knee and thigh):
        side_res[side] = {"error": "MISSING_MMD_BONE"}
        continue
    mesh, n_foot, foot_max_w = side_mesh(side)
    if mesh is None:
        side_res[side] = {"error": "NO_FOOT_GROUP"}
        continue
    vg = {g.name: g.index for g in mesh.vertex_groups}
    restv = rest[mesh.name]
    verts = mesh.data.vertices
    foot_idx = np.array([v.index for v in verts
                         if sum(g.weight for g in v.groups
                                if g.group in {vg[n] for n in (f"足首.{side}", f"つま先.{side}") if n in vg}) > 0.5],
                        dtype=np.int64)
    if len(foot_idx) == 0:
        side_res[side] = {"error": "NO_FOOT_VERTS", "foot_max_w": foot_max_w}
        continue
    band = np.zeros(len(restv), dtype=bool)
    band[foot_idx] = True
    knee_z = (arm.matrix_world @ knee.head).z
    band &= restv[:, 2] < knee_z - 0.03
    edges = np.array([e.vertices[:] for e in mesh.data.edges], dtype=np.int64)
    keep = band[edges[:, 0]] & band[edges[:, 1]]
    be = edges[keep]
    bl0 = np.linalg.norm(restv[be[:, 0]] - restv[be[:, 1]], axis=1)

    r0 = (arm.matrix_world @ ankle.head).copy()
    p0 = restv[foot_idx].copy()
    k0 = float(np.degrees((knee.head - thigh.head).angle((ankle.head - knee.head))))
    ik.matrix = Matrix.Translation((0, 0, MM / 1000.0)) @ ik.matrix
    bpy.context.view_layer.update()
    cur = snap()
    move = ((arm.matrix_world @ ankle.head) - r0).length * 1000.0
    disp = np.linalg.norm(cur[mesh.name][foot_idx] - p0, axis=1) * 1000.0
    med = float(np.median(disp))
    knee_deg = float(np.degrees((knee.head - thigh.head).angle((ankle.head - knee.head))) - k0)
    l1 = np.linalg.norm(cur[mesh.name][be[:, 0]] - cur[mesh.name][be[:, 1]], axis=1)
    r_all = l1 / np.maximum(bl0, 1e-9)
    thr = max(0.004, 0.15 * float(np.median(bl0)))
    sel = bl0 >= thr
    abs_inc = (l1 - bl0) * 1000.0
    side_res[side] = {
        "foot_verts": int(len(foot_idx)), "foot_max_w": foot_max_w,
        "move_mm": round(move, 2), "ratio": round(med / MM, 3),
        "disp_med_mm": round(med, 2),
        "closure_mm": round(((arm.matrix_world @ ankle.head) - (arm.matrix_world @ ik.head)).length * 1000.0, 2),
        "knee_deg": round(knee_deg, 1),
        "edges": int(sel.sum()),
        "stretch_p99": round(float(np.quantile(r_all[sel], 0.99)), 3) if sel.any() else None,
        "stretch_max": round(float(r_all[sel].max()), 3) if sel.any() else None,
        "abs_p99_mm": round(float(np.quantile(abs_inc[sel], 0.99)), 2) if sel.any() else None,
        "abs_max_mm": round(float(abs_inc[sel].max()), 2) if sel.any() else None,
    }
    ik.matrix_basis = Matrix.Identity(4)
    for pb in arm.pose.bones:
        pb.matrix_basis = Matrix.Identity(4)
    bpy.context.view_layer.update()

rec["sides"] = side_res
if all("ratio" in v for v in side_res.values()):
    rec["sym_ratio"] = round(abs(side_res["L"]["ratio"] - side_res["R"]["ratio"]), 3)
    rec["verdict"] = "OK"
else:
    rec["verdict"] = "PARTIAL"
write_json(OUT, rec, indent=1)
print("REF", json.dumps(rec, ensure_ascii=False))
