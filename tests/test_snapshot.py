"""现状快照回归：抽离前后行为必须逐位一致（§二十.129.2 单一事实源的验证手段）。

用法: blender -b --factory-startup -P tests/test_snapshot.py
断言：快照文件的场统计、MASK-v1 的 n 与 sha、core.geom.seg_dist 与参考实现逐点一致。
"""
import sys, os, json, random
import bpy

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
from core.geom import seg_dist
from hand import hand_region as HR
from paths_hash import dist_path

SNAP = os.environ.get("RIGCHECK_SNAPSHOT_JSON") or os.path.join(
    HERE, "reports", "hand_snapshot_baseline_2026-12-10.json")
BLEND = os.environ.get("RIGCHECK_SNAPSHOT_BLEND") or str(
    dist_path("千恋万花-丛雨/私服/绑定工作区（tripo-p2.0）/congyu_sym_animated.blend"))

fails, skipped = [], []

if os.path.isfile(SNAP):
    with open(SNAP, encoding="utf-8") as f:
        snap = json.load(f)
    body = snap["meshes"]["Body"]
    if body["verts"] != 25901: fails.append("Body 顶点数漂移 %s" % body["verts"])
    if body["groups"] != 73: fails.append("Body 组数漂移 %s" % body["groups"])
    if body["sum_gt1"] != 0: fails.append("sum>1 顶点 %s" % body["sum_gt1"])
    if body["unweighted"] != 0: fails.append("未加权顶点 %s" % body["unweighted"])
    if len(snap["armatures"]) != 2: fails.append("骨架数漂移 %s" % snap["armatures"])
else:
    skipped.append("snapshot")
    print("跳过（不算通过）：快照文件不存在：%s" % SNAP)

# seg_dist 与参考实现比对

from core.geom import seg_dist as ref  # noqa: E402


random.seed(7)
from mathutils import Vector
bad = 0
for _ in range(400):
    p, a, b = (Vector((random.uniform(-1, 1), random.uniform(-1, 1), random.uniform(-1, 1))) for _ in range(3))
    if abs(seg_dist(p, a, b) - ref(p, a, b)) > 1e-9:
        bad += 1
if bad: fails.append("seg_dist 与参考实现不一致 %d/400" % bad)

# MASK-v1 读数绑定（快照口径）
got = {}
if os.path.isfile(BLEND):
    bpy.ops.wm.open_mainfile(filepath=BLEND)
    rig = bpy.data.objects["Congyu_Rig"]; o = bpy.data.objects["Body"]
    co = [o.matrix_world @ v.co for v in o.data.vertices]
    for side in "LR":
        b = rig.data.bones["DEF-hand." + side]
        fr = HR.palm_frame(co, rig.matrix_world @ b.head_local, rig.matrix_world @ b.tail_local)
        idx = HR.mask_indices(co, fr)
        got[side] = (len(idx), HR.digest(idx))
    want = {"L": (1743, "c7387ff0f183be15"), "R": (2523, "ce89b05aae535c4c")}
    for side, (n, dg) in got.items():
        if (n, dg) != want[side]:
            fails.append("MASK-v1 %s 漂移 n=%d sha=%s（应 %s）" % (side, n, dg, want[side]))
else:
    skipped.append("blend")
    print("跳过（不算通过）：参照 blend 不存在：%s" % BLEND)

print("TEST snapshot MASK", got)
if fails:
    print("TEST snapshot FAIL")
elif skipped:
    print("TEST snapshot SKIP（缺：%s，不计通过）" % ",".join(skipped))
else:
    print("TEST snapshot PASS")
for f in fails:
    print("  !!", f)
sys.exit(1 if fails else 0)
