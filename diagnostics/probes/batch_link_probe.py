# -*- coding: utf-8 -*-
"""batch_link_probe.py — 15 件批量：补 10 条父子边 → 导出 → 前后对比三项读数

    blender -b -P _rigcheck/batch_link_probe.py -- --outdir /tmp/linked --json /tmp/blp.json
"""
import tempfile
import sys, os, json, math, argparse
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from core.cli import payload as _argv  # noqa: E402
import bpy
from rigcheck_util import VOLUME_DIST, write_json  # noqa: E402  （读数落盘唯一写法：tmp+fsync+replace）
from mathutils import Matrix, Vector
from tools.rig.rig_name_map import map_names

argv = _argv()
ap = argparse.ArgumentParser()
ap.add_argument("--outdir", default=os.path.join(tempfile.gettempdir(), "linked"))
ap.add_argument("--json", default="")
ap.add_argument("--root", default=VOLUME_DIST)
a = ap.parse_args(argv)
ANG = math.radians(60.0)

LINK = [("DEF-thigh.L", "DEF-spine"), ("DEF-thigh.R", "DEF-spine"),
        ("DEF-pelvis.L", "DEF-spine"), ("DEF-pelvis.R", "DEF-spine"),
        ("DEF-breast.L", "DEF-spine.004"), ("DEF-breast.R", "DEF-spine.004"),
        ("DEF-shoulder.L", "DEF-spine.005"), ("DEF-upper_arm.L", "DEF-shoulder.L"),
        ("DEF-shoulder.R", "DEF-spine.005"), ("DEF-upper_arm.R", "DEF-shoulder.R")]


def load(p):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=p)
    return next(o for o in bpy.data.objects if o.type == "ARMATURE")


def tail(arm, bn):
    pb = arm.pose.bones.get(bn)
    return arm.matrix_world @ pb.tail if pb else None


def probe(p):
    """不打补丁，量三项：转根脚位移 / 转腿脚位移 / 转脊柱手位移"""
    arm = load(p)
    m = map_names([b.name for b in arm.data.bones])
    out = {"armature": arm.name, "bones": len(arm.data.bones),
           "roots": len([b for b in arm.data.bones if b.parent is None])}
    res = {}
    for slot, tgt in (("hips", "leftFoot"), ("leftUpperLeg", "leftFoot"), ("spine", "leftHand")):
        bn = m.get(slot)
        if not bn:
            res[slot] = None; continue
        for pb in arm.pose.bones:
            pb.rotation_mode = "XYZ"; pb.matrix_basis = Matrix()
        bpy.context.view_layer.update()
        p0 = tail(arm, m.get(tgt))
        arm.pose.bones[bn].rotation_euler.x = ANG
        bpy.context.view_layer.update()
        p1 = tail(arm, m.get(tgt))
        res[slot] = round((p1 - p0).length * 1000, 1) if (p0 and p1) else None
    out["mm"] = res
    return out


def link_export(src, dst):
    arm = load(src)
    before = {b.name: b.matrix_local.copy() for b in arm.data.bones}
    bpy.context.view_layer.objects.active = arm
    bpy.ops.object.mode_set(mode="EDIT")
    eb = arm.data.edit_bones
    done = []
    for c, p in LINK:
        if c in eb and p in eb and eb[c].parent is None:
            mw = eb[c].matrix.copy()
            eb[c].parent = eb[p]; eb[c].use_connect = False; eb[c].matrix = mw
            done.append((c, p))
    bpy.ops.object.mode_set(mode="OBJECT")
    worst = 0.0
    for b in arm.data.bones:
        if b.name in before:
            v = before[b.name]
            for r1, r2 in zip(v, b.matrix_local):
                worst = max(worst, max(abs(x - y) for x, y in zip(r1, r2)))
    bpy.ops.export_scene.gltf(filepath=dst, export_format="GLB", use_selection=False)
    return done, worst


rows = []
os.makedirs(a.outdir, exist_ok=True)
files = []
for d in sorted(os.listdir(a.root)):
    sub = os.path.join(a.root, d)
    if not os.path.isdir(sub):
        continue
    for d2 in sorted(os.listdir(sub)):
        sub2 = os.path.join(sub, d2)
        if not os.path.isdir(sub2):
            continue
        for d3 in os.listdir(sub2):
            sub3 = os.path.join(sub2, d3)
            if os.path.isdir(sub3):
                for f in os.listdir(sub3):
                    if f.endswith(".glb"):
                        files.append(os.path.join(sub3, f))

for f in files:
    name = os.path.basename(f)[:-4]
    try:
        before = probe(f)
        dst = os.path.join(a.outdir, name + "__linked.glb")
        done, worst = link_export(f, dst)
        after = probe(dst)
        row = {"asset": name, "file": f, "out": dst, "edges": done, "matrix_diff": worst,
               "before": before, "after": after}
        rows.append(row)
        print("BLP %-34s hips_foot %s->%s  leg_foot %s->%s  spine_hand %s->%s"
              % (name, before["mm"]["hips"], after["mm"]["hips"],
                 before["mm"]["leftUpperLeg"], after["mm"]["leftUpperLeg"],
                 before["mm"]["spine"], after["mm"]["spine"]), file=sys.stderr)
    except Exception as e:
        print("BLP FAIL %-34s %s" % (name, e), file=sys.stderr)

if a.json:
    write_json(a.json, rows, indent=1)
print("BLP DONE %d/%d" % (len(rows), len(files)), file=sys.stderr)
