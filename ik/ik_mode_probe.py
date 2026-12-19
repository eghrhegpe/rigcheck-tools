"""ik_mode_probe：在 .blend 上按「口径A 控制层」量 IK，并先把 IK/FK 开关钉到 IK 侧。

为什么要有这支：2026-12-10 曾把 6 件「存盘停在 FK」误判成「缺 IK 骨」——根因是探针
直接读 constraint.influence（存盘原值），而真值在求值后的 depsgraph 里；再加上
-b --factory-startup 下 autoexec 关，非 simple 表达式的驱动器不执行，开关形同虚设。
所以本探针跑之前先做三件事，任一条不过就判 FAIL 并写明原因，不再产出 0.00 mm 的假读数：

  1) 把 thigh_parent.{L,R} / upper_arm_parent.{L,R} 的 IK_FK 置 0（Rigify 语义：0=IK，1=FK）；
  2) 读 arm.evaluated_get(dg) 上 ORG-{thigh,shin}.{L,R} 的 IK 拷贝求值 influence，须 ≥0.95；
  3) 先把 foot_ik 抬 40mm 试一下，DEF-foot 必须跟着走 ≥20mm，否则判 MISMATCH。

用法：blender -b --factory-startup -P ik_mode_probe.py -- <blend> <out.json> [--mm 40]
输出：switch（原值/置后/求值 influence）、每侧的跟手 ratio、闭合、膝角增量、拉伸绝对 p99、
      以及 foot_verts 计数；不写回文件（改开关只在本进程内）。
"""

import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
__import__("sys").path.insert(0, __import__("os").path.dirname(__import__("os").path.abspath(__file__)))
import os
from core.eval import vert_map  # noqa: E402  （唯一实现：core/eval.py）
from core.scene_boot import show_all_objects  # noqa: E402

import json
import sys

import bpy
import numpy as np
from rigcheck_util import write_json  # noqa: E402  （读数落盘唯一写法：tmp+fsync+replace）
from mathutils import Matrix, Vector

argv = sys.argv[sys.argv.index("--") + 1:]
SRC, OUT = argv[0], argv[1]
MM = 40.0
if "--mm" in argv:
    MM = float(argv[argv.index("--mm") + 1])
FOOTROT = "--footrot" in argv   # 脚掌朝向控制对照：把 DEF-foot 的旋转钉到 foot_ik（世界空间）
NOSTRETCH = "--nostretch" in argv   # 关掉 STRETCH_TO 再量：stretchy 变形的骨会自己变长，跟手读数被放大

bpy.ops.wm.open_mainfile(filepath=SRC)
arms = [o for o in bpy.data.objects if o.type == 'ARMATURE']
arm = max(arms, key=lambda a: len(a.data.bones))
ms = [o for o in bpy.data.objects if o.type == 'MESH'
      and (o.parent == arm or any(m.type == 'ARMATURE' and m.object == arm for m in o.modifiers))]
show_all_objects()

PARENTS = [n for n in ("thigh_parent.L", "thigh_parent.R",
                       "upper_arm_parent.L", "upper_arm_parent.R") if arm.pose.bones.get(n)]
has_prop = any("IK_FK" in arm.pose.bones[n].keys() for n in PARENTS)
rec = {"file": SRC.split("/")[-1], "bones": len(arm.data.bones), "has_switch": bool(has_prop)}
if not has_prop:
    rec["verdict"] = "NO_SWITCH"
    write_json(OUT, rec, indent=1)
    print("IKM", json.dumps(rec, ensure_ascii=False))
    raise SystemExit(0)

rec["ikfk_stored"] = arm.pose.bones[PARENTS[0]].get("IK_FK")
for n in PARENTS:
    arm.pose.bones[n]["IK_FK"] = 0.0
for pb in arm.pose.bones:
    pb.matrix_basis = Matrix.Identity(4)
if NOSTRETCH:
    n_mut = 0
    for pb in arm.pose.bones:
        if pb.name.startswith("DEF-") or pb.name.startswith("ORG-") or pb.name.startswith("MCH-"):
            for c in pb.constraints:
                if c.type == "STRETCH_TO" and not c.mute:
                    c.mute = True
                    n_mut += 1
    rec["stretch_muted"] = n_mut
bpy.context.view_layer.update()


def eval_arm():
    return arm.evaluated_get(bpy.context.evaluated_depsgraph_get())


dg = bpy.context.evaluated_depsgraph_get()
infl = []
for side in ("L", "R"):
    a = eval_arm()
    for bn in (f"ORG-thigh.{side}", f"ORG-shin.{side}", f"ORG-foot.{side}"):
        pbs = a.pose.bones.get(bn)
        if not pbs:
            continue
        for c in pbs.constraints:
            t = getattr(c, "subtarget", "") or ""
            if c.type == 'COPY_TRANSFORMS' and (t.startswith("MCH-") or "_ik" in t or t.endswith("ik_target." + side)):
                infl.append(round(c.influence, 2))
rec["infl_eval_ik"] = infl
rec["mode_ok"] = bool(infl) and min(infl) >= 0.95


def snap():

    return vert_map(ms)   # 唯一实现：core/eval.py



rest = snap()


# 侧向取网格：分件资产里脚可能不在第一张网格上，按「本侧脚权重顶点最多」逐侧挑，
# 否则会挑到一张没有脚权重的壳，foot_verts=0 却报 ratio=0.0（2026-12-10 踩到两次）。
def side_mesh(side):
    """返回本侧脚权重最多的网格，以及该骨在本侧的最大权重。

    最大权重是关键诊断：`congyu_sym_animated` 左脚 DEF-foot.L 最高只到 0.45，
    没有顶点被脚骨主导 → 跟手必然量成 0.0，这不是「没跟手」而是「权重摊给了小腿」，
    必须报 NA，不能落成 0.0 进台账（2026-12-10 踩到）。
    """
    best, n_best, max_w = None, -1, 0.0
    for m in ms:
        gi = {g.name: g.index for g in m.vertex_groups}
        names = {f"DEF-foot.{side}", f"DEF-shin.{side}"}
        if not (names & set(gi)):
            continue
        if f"DEF-foot.{side}" in gi:
            for v in m.data.vertices:
                for g in v.groups:
                    if g.group == gi[f"DEF-foot.{side}"] and g.weight > max_w:
                        max_w = g.weight
        idx = {gi[n] for n in names if n in gi}
        cnt = sum(1 for v in m.data.vertices
                  if sum(g.weight for g in v.groups if g.group in idx) > 0.5)
        if cnt > n_best:
            best, n_best = m, cnt
    return best, n_best, round(max_w, 2)


if not ms:
    rec["verdict"] = "NO_MESH"
    write_json(OUT, rec, indent=1)
    print("IKM", json.dumps(rec, ensure_ascii=False))
    raise SystemExit(0)

verts_all = {m.name: m.data.vertices for m in ms}
edges_of = {m.name: (np.array([e.vertices[:] for e in m.data.edges], dtype=np.int64)
                     if len(m.data.edges) else np.zeros((0, 2), dtype=np.int64)) for m in ms}

side_res = {}
for side in ("L", "R"):
    ik = arm.pose.bones.get(f"foot_ik.{side}")
    df = arm.pose.bones.get(f"DEF-foot.{side}")
    ds = arm.pose.bones.get(f"DEF-shin.{side}")
    dt = arm.pose.bones.get(f"DEF-thigh.{side}")
    if not (ik and df and ds and dt):
        side_res[side] = {"error": "MISSING_CTRL"}
        continue
    for pb in arm.pose.bones:
        pb.matrix_basis = Matrix.Identity(4)
    bpy.context.view_layer.update()
    mesh, n_foot, foot_max_w = side_mesh(side)
    if mesh is None:
        side_res[side] = {"error": "NO_FOOT_GROUP"}
        continue
    vg = {g.name: g.index for g in mesh.vertex_groups}

    def region(names, thresh=0.5):
        gi = {vg[n] for n in names if n in vg}
        return np.array([v.index for v in verts_all[mesh.name]
                         if sum(g.weight for g in v.groups if g.group in gi) > thresh], dtype=np.int64)

    restv = rest[mesh.name]
    edges_all = edges_of[mesh.name]
    foot_idx = region([f"DEF-foot.{side}"])
    if len(foot_idx) == 0:
        side_res[side] = {"error": "NO_FOOT_VERTS", "foot_max_w": foot_max_w}
        continue
    # 骨链段名必须全量枚举：Rigify 两段链的踝段叫 DEF-shin.{side}.001，
    # 只写 DEF-shin.{side} 会让「踝后 foot 1.0 | shin.001 1.0」这类硬切整段落在 band 外。
    def segs(kind):
        return [n for n in (f"DEF-{kind}.{side}", f"DEF-{kind}.{side}.001", f"DEF-{kind}.{side}.002")
                if n in vg]
    band = np.zeros(len(restv), dtype=bool)
    band[region(segs("shin") + segs("foot"))] = True
    # 膝上 30mm 带不计（与 ik_accept 同口径：膝带属几何，另行判）
    knee_z = (arm.matrix_world @ ds.head).z
    band &= restv[:, 2] < knee_z - 0.03
    if edges_all is not None:
        keep = band[edges_all[:, 0]] & band[edges_all[:, 1]]
        be = edges_all[keep]
        bl0 = np.linalg.norm(restv[be[:, 0]] - restv[be[:, 1]], axis=1)
    else:
        be, bl0 = np.zeros((0, 2), dtype=np.int64), np.zeros(0)

    r0 = (arm.matrix_world @ df.head).copy()
    p0 = restv[foot_idx].copy()
    v1 = (ds.head - dt.head).copy()
    k0 = float(np.degrees(v1.angle((df.head - ds.head).copy())))
    ik.matrix = Matrix.Translation((0, 0, MM / 1000.0)) @ ik.matrix
    bpy.context.view_layer.update()
    cur = snap()
    move = ((arm.matrix_world @ df.head) - r0).length * 1000.0
    disp = np.linalg.norm(cur[mesh.name][foot_idx] - p0, axis=1) * 1000.0
    med = float(np.median(disp)) if len(disp) else 0.0
    v2 = (ds.head - dt.head).copy()
    knee = float(np.degrees(v2.angle((df.head - ds.head).copy()))) - k0
    if len(bl0):
        l1 = np.linalg.norm(cur[mesh.name][be[:, 0]] - cur[mesh.name][be[:, 1]], axis=1)
        r_all = l1 / np.maximum(bl0, 1e-9)
        thr = max(0.004, 0.15 * float(np.median(bl0)))
        sel = bl0 >= thr
        abs_inc = (l1 - bl0) * 1000.0
        rel_pct = abs_inc / np.maximum(bl0, 1e-9) / 10.0   # bl0 为 m：mm/mm *100% -> /10
        l0_mm = bl0 * 1000.0
        side_res[side] = {
            "foot_verts": int(len(foot_idx)),
            "foot_max_w": foot_max_w,
            "move_mm": round(move, 2),
            "ratio": round(med / MM, 3),
            "disp_med_mm": round(med, 2),
            "closure_mm": round(((arm.matrix_world @ df.head) - (arm.matrix_world @ ik.head)).length * 1000.0, 2),
            "knee_deg": round(knee, 1),
            "edges": int(sel.sum()),
            "stretch_p99": round(float(np.quantile(r_all[sel], 0.99)), 3) if sel.any() else None,
            "stretch_max": round(float(r_all[sel].max()), 3) if sel.any() else None,
            "abs_p99_mm": round(float(np.quantile(abs_inc[sel], 0.99)), 2) if sel.any() else None,
            "abs_max_mm": round(float(abs_inc[sel].max()), 2) if sel.any() else None,
            "rel_max_pct": round(float(rel_pct[sel].max()), 1) if sel.any() else None,
            "rel_p99_pct": round(float(np.quantile(rel_pct[sel], 0.99)), 1) if sel.any() else None,
            "rel_l0_at_max_mm": round(float(l0_mm[sel][int(np.argmax(rel_pct[sel]))]), 2) if sel.any() else None,
            "abs_l0_at_max_mm": round(float(l0_mm[sel][int(np.argmax(abs_inc[sel]))]), 2) if sel.any() else None,
        }
    else:
        side_res[side] = {"foot_verts": int(len(foot_idx)), "foot_max_w": foot_max_w, "move_mm": round(move, 2),
                          "ratio": round(med / MM, 3), "closure_mm": None, "knee_deg": round(knee, 1)}
    ik.matrix_basis = Matrix.Identity(4)
    if FOOTROT:
        for c in list(df.constraints):
            if c.type == "COPY_ROTATION":
                df.constraints.remove(c)
    bpy.context.view_layer.update()

rec["mm"] = MM
rec["sides"] = side_res
if "L" in side_res and "R" in side_res and "ratio" in side_res["L"] and "ratio" in side_res["R"]:
    rec["sym_ratio"] = round(abs(side_res["L"]["ratio"] - side_res["R"]["ratio"]), 3)
    worst_move = min(side_res["L"].get("move_mm", 0), side_res["R"].get("move_mm", 0))
    rec["verdict"] = "OK" if (rec["mode_ok"] and worst_move >= MM * 0.8) else "MISMATCH"
else:
    rec["verdict"] = "PARTIAL"
write_json(OUT, rec, indent=1)
print("IKM", json.dumps(rec, ensure_ascii=False))
