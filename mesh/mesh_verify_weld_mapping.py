"""mesh_verify_weld_mapping.py — 离线校验器：未焊 obj（152868 顶点）→ 41 骨 FBX（26344 焊接顶点）的顶点对应是否可建立。
只出一致性报告，不产权重、不进 CI。对应判据用「面边长三元组」（姿态无关，T/A-pose 都能对上）。

用法: blender -b -P mesh/mesh_verify_weld_mapping.py -- <obj> <fbx>
"""
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))
from core.cli import payload as _argv  # noqa: E402
import bpy, sys, collections, math

A = _argv()
OBJ, FK = A[0], A[1]


def sig(me, poly):
    vs = [me.vertices[i].co for i in poly.vertices]
    e = sorted(round((vs[a] - vs[b]).length, 4) for a, b in ((0, 1), (1, 2), (2, 0)))
    return (e[0], e[1], e[2])


bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.wm.obj_import(filepath=OBJ)
om = [x for x in bpy.data.objects if x.type == "MESH"][0].data
S1 = collections.Counter(sig(om, p) for p in om.polygons)
N1, V1, P1 = len(om.polygons), len(om.vertices), len(S1)
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.fbx(filepath=FK)
fm = [x for x in bpy.data.objects if x.type == "MESH"][0].data
S2 = collections.Counter(sig(fm, p) for p in fm.polygons)
N2, V2, P2 = len(fm.polygons), len(fm.vertices), len(S2)

matched = sum(min(c, S2[k]) for k, c in S1.items())
uniq1 = sum(1 for k, c in S1.items() if c == 1)
uniq2 = sum(1 for k, c in S2.items() if c == 1)
print("WM obj 面=%d 顶点=%d 唯一签名=%d" % (N1, V1, uniq1))
print("WM fk  面=%d 顶点=%d 唯一签名=%d" % (N2, V2, uniq2))
print("WM 签名可配对的面=%d / %d = %.3f" % (matched, N1, matched / max(1, N1)))
amb = sum(c for k, c in S1.items() if c > 1)
print("WM 退化签名（同签名多面，会影响 1:1 对应）：obj=%d fk=%d" % (amb, sum(c for k, c in S2.items() if c > 1)))
print("WM 结论 %s" % ("可建立 1:1 顶点对应（唯一签名覆盖 ≥95%）" if uniq1 / max(1, N1) >= 0.95 and matched / max(1, N1) >= 0.95 else "不可直接 1:1，需按 UV seam 分组后再对齐"))
