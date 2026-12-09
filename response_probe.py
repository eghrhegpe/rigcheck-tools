# -*- coding: utf-8 -*-
"""response_probe.py — 绑定前的「件 × 骨」体检：这件挂在谁身上、那个谁动不动得动它

    blender -b asset.blend -P response_probe.py -- [--out r.json] [--top 12]
        [--near-k 1.35] [--rmin 0.50] [--deg 90] [--quiet]

为什么要有（12-07）：现有三条探针都是**精确率**视角，漏掉了召回——
  - `misbind_audit` 只看顶点到主导骨的绝对距离，外套离头骨 571mm 会报，袖子和上臂差 5cm 不报；
  - `run.py weights` 的 purity 只算「动了的顶点里有多少是该链的」，芦花 arm 链 95.5% CLEAN，
    因为**没动的顶点根本不进分母**；
  - `bind_views` 的图靠骨局部轴摆骨，正面正交相机看不出「外套挂着不动」。
结果：外套整体挂 `DEF-spine.006`、抬臂 0 位移，三条探针全放行。

本工具不信任件名（芦花 `hair_long_R_01` 其实是连体外套），只看几何：

  1. `ANCHOR`：每件按「顶点到骨线段的**均值**距离」排最近的骨（`--near-k` 倍内都算候选）。
     壳类件离体内骨本来就远（芦花外套到上臂 135mm、裙摆到小腿 108mm），用绝对半径会全漏。
  2. `OWNER_OFF`：该件的**主导骨**不在它自己的最近骨里 → 挂到了几何上够不着的骨
     （外套挂头骨就是这条：主导 spine.006，最近却是 upper_arm/shoulder）。
  3. `RIGID`：把主导骨转 `--deg`，该件 p95 位移 / 骨末端弧长 < `--rmin` → 名义上挂在这根骨，
     实际几乎不动（"挂了个寂寞"）。注意跨关节的件（肩帽）本身读数就低，这一条要看绝对值。
  4. `CLASS_HINT`：最近骨是手臂链、件名却不含 arm/hand → 多半是袖子/外套，白名单里必须有手臂骨。

出口：文本表 + `--out` JSON。只读：不写 blend、不改权重。
"""
import json
import os as _os
import sys as _sys

_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))

import bpy  # noqa: E402
import numpy as np  # noqa: E402
from mathutils import Matrix, Vector  # noqa: E402

import pose_util  # noqa: E402
import response_core as rc  # noqa: E402

TOOL_REV = "response_probe/2"


def opt(name, default, cast=str):
    argv = _sys.argv[_sys.argv.index("--") + 1:] if "--" in _sys.argv else []
    if name in argv:
        i = argv.index(name)
        if i + 1 < len(argv):
            return cast(argv[i + 1])
    return default


OUT = opt("--out", None)
TOP = opt("--top", 12, int)
TOP_ANCHOR = opt("--anchor-top", 2, int)
NEAR_K = opt("--near-k", 1.10, float)
RMIN = opt("--rmin", 0.50, float)
DEG = opt("--deg", 90.0, float)
QUIET = "--quiet" in _sys.argv

# ── 纯判据全部在 `response_core`（无 bpy，单测钉住），这里只留取数与摆姿 ──
seg_dist = rc.seg_dist
anchors_by_vote = rc.anchors_by_vote
region_of = rc.region_of
owner_off = rc.owner_off
rigid = rc.rigid
arc_mm = rc.arc_mm
ARM_LIKE = rc.ARM_LIKE
# ── bpy 侧 ─────────────────────────────────────────────────────────────────
def _bound(ob, rig):
    return any(m.type == "ARMATURE" and m.object is rig for m in ob.modifiers)


ARM = max([o for o in bpy.data.objects if o.type == "ARMATURE"],
          key=lambda x: sum(len(m.data.vertices) for m in bpy.data.objects
                            if m.type == "MESH" and _bound(m, x)))
MESHES = [o for o in bpy.data.objects if o.type == "MESH" and _bound(o, ARM)
          and not o.name.startswith("WGT-")]

BONES = {}
for pb in ARM.pose.bones:
    if not pb.name.startswith("DEF-") or not pb.bone.use_deform:
        continue
    h = ARM.matrix_world @ pb.head
    t = ARM.matrix_world @ pb.tail
    if (t - h).length < 1e-5:
        continue
    BONES[pb.name] = (np.array(h), np.array(t), float((t - h).length))


def sample(ob, step=40):
    dg = bpy.context.evaluated_depsgraph_get()
    ev = ob.evaluated_get(dg)
    mw = ev.matrix_world
    n = len(ev.data.vertices)
    return np.array([[*(mw @ ev.data.vertices[i].co)] for i in range(0, n, max(1, n // step))])


def clear():
    for pb in ARM.pose.bones:
        pb.rotation_mode = "XYZ"
        pb.rotation_euler = (0.0, 0.0, 0.0)
        pb.location = (0.0, 0.0, 0.0)
    pose_util.unmute_all()


def rotate_world(pb, deg):
    """绕「垂直于骨、且在骨与 Y 张成平面内」的世界轴转 deg。"""
    d = pb.tail - pb.head
    if d.length < 1e-6:
        return False
    d = d.copy()
    d.normalize()
    ax = d.cross(Vector((0.0, 1.0, 0.0)))
    if ax.length < 1e-4:
        ax = d.cross(Vector((1.0, 0.0, 0.0)))
    ax.normalize()
    R = Matrix.Rotation(np.radians(deg), 3, ax)
    M = pb.bone.matrix_local.to_3x3()
    pb.rotation_mode = "XYZ"
    pb.rotation_euler = (M.inverted() @ R @ M).to_euler("XYZ")
    return True


rest = {o.name: sample(o) for o in MESHES}
means = {}
vote = {}
for o in MESHES:
    pts = rest[o.name]
    d = {bn: np.array([seg_dist(p, a, b) for p in pts]) for bn, (a, b, _L) in BONES.items()}
    means[o.name] = {bn: float(v.mean()) for bn, v in d.items()}
    votes = {}
    for bi in np.argmin(np.stack([d[bn] for bn in BONES], axis=1), axis=1):
        votes[list(BONES)[bi]] = votes.get(list(BONES)[bi], 0) + 1
    vote[o.name] = votes

rows = []
for o in MESHES:
    gn = [vg.name for vg in o.vertex_groups]
    dom = {}
    for v in o.data.vertices:
        if not v.groups:
            continue
        g = max(v.groups, key=lambda g: g.weight)
        nm = gn[g.group]
        dom[nm] = dom.get(nm, 0) + 1
    if not dom:
        continue
    top, nv = max(dom.items(), key=lambda kv: kv[1])
    anc = anchors_by_vote(vote[o.name], TOP_ANCHOR)
    rows.append({"part": o.name, "n": len(o.data.vertices), "dominant": top,
                 "dominant_share": round(nv / max(1, len(o.data.vertices)), 3),
                 "anchor": anc[:3],
                 "anchor_mm": [round(float(means[o.name][b] * 1000), 1) for b in anc[:3]],
                 "owner_off": bool(owner_off(top, anc, means[o.name])),
                 "owner_mm": round(float(means[o.name].get(top, 0)) * 1000, 1)})

clear()
by_bone = {}
for r in rows:
    by_bone.setdefault(r["dominant"], []).append(r)

for bn in sorted(by_bone):
    pb = ARM.pose.bones.get(bn)
    if pb is None or bn not in BONES:
        continue
    clear()
    pose_util.unmute_all()
    for p in ARM.pose.bones:
        pose_util.mute(p)
    if not rotate_world(pb, DEG):
        continue
    bpy.context.view_layer.update()
    for r in by_bone[bn]:
        now = sample(bpy.data.objects[r["part"]])
        d = np.linalg.norm(now - rest[r["part"]], axis=1) * 1000.0
        p95 = float(np.percentile(d, 95))
        arc = arc_mm(BONES[bn][2], DEG)
        r["p95_mm"] = round(p95, 1)
        r["arc_mm"] = round(arc, 1)
        r["r"] = round(p95 / arc, 3) if arc > 0 else 0.0
        r["rigid"] = rigid(r["r"], RMIN)
clear()

hints = []
for r in rows:
    if not r["anchor"]:
        continue
    a0 = r["anchor"][0].lower()
    if any(k in a0 for k in ARM_LIKE) and not any(k in r["part"].lower() for k in ARM_LIKE):
        hints.append({"part": r["part"], "anchor": r["anchor"][0]})

print("RESPONSE rev=%s parts=%d bones=%d near_k=%.2f rmin=%.2f deg=%g"
      % (TOOL_REV.split("/")[-1], len(rows), len(BONES), NEAR_K, RMIN, DEG))
if not QUIET:
    for r in rows:
        flag = []
        if r.get("owner_off"):
            flag.append("OWNER_OFF")
        if r.get("rigid"):
            flag.append("RIGID")
        mark = ",".join(flag) or "-"
        print("  %-20s %-16s R=%5.2f p95=%6.1fmm 角色=%-18s 最近=%s(%smm)"
              % (r["part"], mark, r.get("r", 0), r.get("p95_mm", 0),
                 "%s %d%%" % (r["dominant"].split("DEF-")[-1], r["dominant_share"] * 100),
                 r["anchor"][0].split("DEF-")[-1] if r["anchor"] else "-",
                 r["anchor_mm"][0] if r["anchor_mm"] else "-"))
cnt_off = sum(1 for r in rows if r.get("owner_off"))
cnt_rig = sum(1 for r in rows if r.get("rigid"))
print("RESPONSE SUMMARY owner_off=%d rigid=%d class_hint=%d parts=%d"
      % (cnt_off, cnt_rig, len(hints), len(rows)))
for h in hints[:TOP]:
    print("  CLASS_HINT %-20s 最近骨=%s（件名不含 arm/hand → 可能是袖子/外套）"
          % (h["part"], h["anchor"].split("DEF-")[-1]))

if OUT:
    with open(OUT, "w", encoding="utf-8") as fh:
        json.dump({"tool_rev": TOOL_REV, "near_k": NEAR_K, "rmin": RMIN, "deg": DEG,
                   "parts": rows, "class_hint": hints,
                   "summary": {"owner_off": cnt_off, "rigid": cnt_rig,
                               "class_hint": len(hints), "parts": len(rows)}},
                  fh, ensure_ascii=False, indent=1, default=str)
    print("RESPONSE_JSON", OUT)
clear()
