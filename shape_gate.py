"""形状保真门：补上"数字绿、图不绿"的两类漏检。

用法：blender -b --factory-startup -P shape_gate.py -- <w.blend> [--json out.json]

A 覆盖率：几何定义的臂包络（肩点外侧 + 肩带高度）里，位移 < 1mm 的顶点按 part 计数。
           抓到"该动的没动"（实测莲：披在袖上的头发 part_0 2597 顶点 0 位移）。
B 刚体残差：臂区各件相对"绕自己主骨 head 整体旋转"的偏差 p95/max（mm）。
           抓到"动了但被剪坏"（实测莲中袖 p95 17.9 / max 33.6；DQ 无改善 18.5）。
"""
import bpy, sys, os, json, math
import numpy as np
from mathutils import Matrix, Quaternion

argv = sys.argv[sys.argv.index("--") + 1:]
src = argv[0]
out_json = None
if "--json" in argv:
    out_json = argv[argv.index("--json") + 1]

bpy.ops.wm.open_mainfile(filepath=src)
rig = [o for o in bpy.data.objects if o.type == "ARMATURE"][0]
mesh = max([o for o in bpy.data.objects if o.type == "MESH"], key=lambda o: len(o.data.vertices))
me = mesh.data
Mw = mesh.matrix_world
P0 = np.array([[*(Mw @ v.co)][:3] for v in me.vertices], dtype=np.float64)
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
    for pb in rig.pose.bones:
        pb.rotation_mode = "QUATERNION"
        pb.rotation_quaternion = Quaternion((1, 0, 0, 0))
    bpy.context.view_layer.update()


def swing(deg):
    for sfx, sgn in ((".L", 1), (".R", -1)):
        pb = rig.pose.bones.get("DEF-upper_arm" + sfx)
        if not pb:
            continue
        R = Matrix.Rotation(math.radians(deg * sgn), 4, "XYZ"[dep])
        Mr = pb.bone.matrix_local.to_3x3()
        pb.rotation_mode = "QUATERNION"
        pb.rotation_quaternion = (Mr.inverted() @ R.to_3x3() @ Mr).to_quaternion()
    bpy.context.view_layer.update()


def verts():
    ev = mesh.evaluated_get(bpy.context.evaluated_depsgraph_get())
    t = ev.to_mesh()
    a = np.array([[*(Mw @ v.co)][:3] for v in t.vertices], dtype=np.float64)
    ev.to_mesh_clear()
    return a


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
    json.dump(report, open(out_json, "w"), indent=1)
