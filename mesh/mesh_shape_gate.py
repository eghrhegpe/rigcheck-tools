"""形状保真门：补上"数字绿、图不绿"的两类漏检。

用法：blender -b --factory-startup -P mesh/mesh_shape_gate.py -- <w.blend> [--json out.json]

A 覆盖率：几何定义的臂包络（肩点外侧 + 肩带高度）里，位移 < 1mm 的顶点按 part 计数。
           抓到"该动的没动"（实测莲：披在袖上的头发 part_0 2597 顶点 0 位移）。
B 刚体残差：臂区各件相对"绕自己主骨 head 整体旋转"的偏差 p95/max（mm）。
           抓到"动了但被剪坏"（实测莲中袖 p95 17.9 / max 33.6；DQ 无改善 18.5）。
"""
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
from core.cli import payload as _argv  # noqa: E402
from rigcheck_util import write_json  # noqa: E402

import riglib
import bpy, sys, os, json, math
import numpy as np
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from core.eval import rest_world_array, vert_array  # noqa: E402  （唯一实现：core/eval.py）
from mathutils import Matrix, Quaternion

argv = _argv()
src = argv[0]
out_json = None
if "--json" in argv:
    out_json = argv[argv.index("--json") + 1]

bpy.ops.wm.open_mainfile(filepath=src)
rig = [o for o in bpy.data.objects if o.type == "ARMATURE"][0]
mesh = riglib.pick_biggest_mesh([o for o in bpy.data.objects if o.type == "MESH"])
me = mesh.data
Mw = mesh.matrix_world
P0 = rest_world_array(mesh)
span = P0.max(0) - P0.min(0)
up = int(np.argmax(span))
rest = [i for i in range(3) if i != up]
lat = rest[int(np.argmax([span[i] for i in rest]))]
dep = [i for i in range(3) if i not in (up, lat)][0]
H = float(span[up])

pid = np.zeros(len(P0), dtype=np.int64)
if me.attributes.get("part"):
    me.attributes["part"].data.foreach_get("value", pid)

piv = {}
for sfx in (".L", ".R"):
    b = rig.data.bones.get("DEF-upper_arm" + sfx)
    if b:
        piv[sfx] = np.array(rig.matrix_world @ b.head_local)


def clear():
    riglib.clear_rotation(rig)


def swing(deg):
    riglib.swing_upper_arms(rig, deg, dep)


def verts():
    return vert_array(mesh, world=True)           # core.eval.vert_array：唯一实现


def arm_side():
    side = np.zeros(len(P0), dtype=np.int8)
    for sfx, code in ((".L", 1), (".R", -1)):
        if sfx in piv:
            d = (P0[:, lat] - piv[sfx][lat]) * code
            ok = (d > 0.02) & (P0[:, up] > piv[sfx][up] - 0.10) & (P0[:, up] < piv[sfx][up] + 0.12)
            side[ok & (side == 0)] = code
    return side


side = arm_side()
report = {"src": os.path.basename(src), "H": round(H, 4), "poses": {}}
for tag, deg in (("fk_up60", 60), ("fk_down60", -60)):
    clear()
    swing(deg)
    cur = verts()
    disp = np.linalg.norm(cur - P0, axis=1) * H * 1000.0
    frozen = side != 0
    entry = {
        "envelope_n": int(frozen.sum()),
        "frozen_lt1mm_n": int(((disp < 1.0) & frozen).sum()),
        "frozen_parts": {},
        "rigid_residual": {},
    }
    if frozen.sum():
        for p in np.unique(pid[frozen]):
            s = frozen & (pid == p)
            n = int(s.sum())
            nf = int((disp[s] < 1.0).sum())
            if nf >= 10:
                entry["frozen_parts"][str(int(p))] = {"n": n, "frozen": nf,
                                                     "pct": round(100.0 * nf / n, 1)}
        for sfx, code in ((".L", 1), (".R", -1)):
            if sfx not in piv:
                continue
            sel = (side == code) & (disp > 1.0)
            for p in np.unique(pid[sel]):
                s = sel & (pid == p)
                if s.sum() < 30:
                    continue
                Rm = np.array(Matrix.Rotation(math.radians(deg * code), 3, "XYZ"[dep]))
                pred = (P0[s] - piv[sfx]) @ Rm.T + piv[sfx]
                r = np.linalg.norm(cur[s] - pred, axis=1) * H * 1000.0
                key = "%d%s" % (int(p), sfx)
                entry["rigid_residual"][key] = {
                    "n": int(s.sum()),
                    "p50": round(float(np.percentile(r, 50)), 2),
                    "p95": round(float(np.percentile(r, 95)), 2),
                    "max": round(float(r.max()), 2),
                }
    report["poses"][tag] = entry
    print("GATE %s env=%d frozen=%d parts=%s" % (tag, entry["envelope_n"],
          entry["frozen_lt1mm_n"], json.dumps(entry["frozen_parts"])))
    for k, v in entry["rigid_residual"].items():
        print("GATE_RES %s %s p95=%.2f p50=%.2f n=%d" % (tag, k, v["p95"], v["p50"], v["n"]))
clear()

worst = 0.0
for tag, e in report["poses"].items():
    for k, v in e["rigid_residual"].items():
        worst = max(worst, v["p95"])
report["worst_residual_p95_mm"] = round(worst, 2)
report["verdict"] = "SHAPE_SUSPECT" if worst > 10.0 else "SHAPE_OK"
print("GATE_VERDICT", report["verdict"], "worst_p95", report["worst_residual_p95_mm"])
if out_json:
    write_json(out_json, report, indent=1)
