# -*- coding: utf-8 -*-
"""pose_probe.py — 实战探针：按槽位名转一根骨，看模型是否真的动

回答"名字映射对了，但动作实战能不能驱动"：不是看名字覆盖，而是看
转 upperLeg 之后 knee/foot 是否跟着走、转 hips 之后是否整身平移、
骨有没有权重（顶点组空则"名字对、动不了"）。

    blender -b -P _rigcheck/pose_probe.py -- --glb x.glb --slots leftUpperLeg,hips \
        --angle 60 [--render outdir] [--json out.json]

判定（每槽）：
  NOT_FOUND   槽位在骨名里找不到
  NO_WEIGHT   找到骨、转过之后 mesh 顶点几乎不动（无权重/权重空）
  NO_FOLLOW   找到骨、自身动了，但下游子骨没跟（骨链断/父关系错）
  PASS        骨自身动 + 下游跟动
"""
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import sys, os, json, math, argparse
import bpy
from rigcheck_util import write_json  # noqa: E402  （读数落盘唯一写法：tmp+fsync+replace）
from mathutils import Vector, Matrix
from tools.rig.rig_name_map import SLOTS, REQUIRED, map_names

# 每槽的"下游探针骨"：转这根之后应该跟着走的子骨槽位
FOLLOW = {"leftUpperLeg": ["leftLowerLeg", "leftFoot"],
          "leftLowerArm": ["leftHand"],
          "leftUpperArm": ["leftLowerArm", "leftHand"],
          "hips": ["spine", "head", "leftUpperLeg", "leftFoot"],
          "spine": ["head", "leftUpperArm", "leftHand", "leftUpperLeg", "leftFoot"],
          "head": []}
SIDE = {"leftUpperLeg": "leftFoot", "leftArm": "leftHand"}


def init_scene(argv=None):
    """解析参数并导入 GLB、初始化 arm/meshes/names/m；供 CLI 与外部显式调用。"""
    global a, ANG, arm, meshes, names, m
    if argv is None:
        argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    argv = list(argv)
    ap = argparse.ArgumentParser()
    ap.add_argument("--glb", required=True)
    ap.add_argument("--slots", default="leftUpperLeg,leftUpperArm,hips,spine,head")
    ap.add_argument("--angle", type=float, default=60.0)
    ap.add_argument("--axis", default="x")
    ap.add_argument("--render", default="")
    ap.add_argument("--views", default="front,side")
    ap.add_argument("--json", default="")
    a = ap.parse_args(argv)
    ANG = math.radians(a.angle)
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=a.glb)
    arm = next((o for o in bpy.data.objects if o.type == "ARMATURE"), None)
    meshes = [o for o in bpy.data.objects if o.type == "MESH"]
    assert arm, "no armature"
    names = [b.name for b in arm.data.bones]
    m = map_names(names)
    if arm.animation_data:
        arm.animation_data_clear()


# 权重顶点数（该骨顶点组有多少顶点带非零权重）
def vg_count(bn):
    n = 0
    for o in meshes:
        g = o.vertex_groups.get(bn)
        if not g:
            continue
        for v in o.data.vertices:
            for ge in v.groups:
                if ge.group == g.index and ge.weight > 1e-4:
                    n += 1; break
    return n

def wpos(bn, tail=True):
    pb = arm.pose.bones.get(bn)
    if not pb:
        return None
    return arm.matrix_world @ (pb.tail if tail else pb.head)

def sample_pts(step=37, cap=900):
    """评估后顶点采样（同索引前后可比）——证明皮动不动，比 bbox 稳。"""
    dg = bpy.context.evaluated_depsgraph_get()
    dg.update()
    pts = []
    for o in meshes:
        ev = o.evaluated_get(dg)
        me = ev.to_mesh()
        vs = me.vertices
        for i in range(0, len(vs), step):
            pts.append(ev.matrix_world @ vs[i].co)
            if len(pts) >= cap:
                break
        ev.to_mesh_clear()
        if len(pts) >= cap:
            break
    return pts


def setup_render(outdir, tag):
    sc = bpy.context.scene
    sc.render.engine = "BLENDER_WORKBENCH"
    sc.render.resolution_x, sc.render.resolution_y = 900, 1120
    sc.display.shading.light = "STUDIO"
    sc.display.shading.color_type = "MATERIAL"
    sc.display.shading.show_shadows = True
    _m = bpy.data.materials.new("CLAY")
    _m.use_nodes = True
    b = _m.node_tree.nodes.get("Principled BSDF")
    if b:
        b.inputs["Base Color"].default_value = (0.55, 0.55, 0.56, 1)
        b.inputs["Roughness"].default_value = 0.62
    for o in meshes:
        o.data.materials.clear(); o.data.materials.append(_m)
    pts = sample_pts(step=11, cap=4000)
    lo = [min(p[i] for p in pts) for i in range(3)]
    hi = [max(p[i] for p in pts) for i in range(3)]
    ctr = Vector([(lo[i] + hi[i]) * 0.5 for i in range(3)])
    r = max((Vector(hi) - Vector(lo)).length * 0.5, 0.3)
    co = sc.camera
    if not co:
        cdata = bpy.data.cameras.new("PoseCam"); co = bpy.data.objects.new("PoseCamObj", cdata)
        sc.collection.objects.link(co); sc.camera = co
    cam = co
    cam.data.lens = 50
    d = r / math.tan(math.atan(18 / 50)) * 1.2
    shots = []
    for vtag in [v.strip() for v in a.views.split(",") if v.strip()]:
        azi = {"front": 0.0, "side": 90.0, "q34": 45.0}.get(vtag, 90.0)
        aa = math.radians(azi)
        dv = Vector((math.sin(aa), -math.cos(aa), 0.12)).normalized()
        cam.location = ctr + dv * d
        cam.rotation_euler = (ctr - cam.location).to_track_quat("-Z", "Y").to_euler()
        sc.render.filepath = os.path.join(outdir, "%s_%s.png" % (tag, vtag))
        bpy.ops.render.render(write_still=True)
        shots.append(sc.render.filepath)
    return shots



def main(argv=None):
    init_scene(argv)

    out = {"glb": a.glb, "armature": arm.name, "bones": len(names),
           "covered": {k: m.get(k) for k in REQUIRED + list(SLOTS.keys()) if m.get(k)},
           "missing_required": [k for k in REQUIRED if k not in m],
           "slots": []}

    for slot in [s.strip() for s in a.slots.split(",") if s.strip()]:
        bn = m.get(slot)
        rec = {"slot": slot, "bone": bn}
        if not bn:
            rec["verdict"] = "NOT_FOUND"; out["slots"].append(rec)
            print("POSE NOT_FOUND %s" % slot, file=sys.stderr); continue
        rec["weight_verts"] = vg_count(bn)
        for pb in arm.pose.bones:
            pb.rotation_mode = "XYZ"
            pb.matrix_basis = Matrix()          # 硬复位：位置/旋转/缩放全清
        bpy.context.view_layer.update()
        probes = [slot] + FOLLOW.get(slot, [])
        rest = {}
        for p in probes:
            b = m.get(p)
            pv = wpos(b) if b else None
            rest[p] = [round(x * 1000, 2) for x in pv] if pv else None
        p0 = sample_pts()
        if a.render:
            os.makedirs(a.render, exist_ok=True)
            rest_shots = setup_render(a.render, "%s_%s_rest" % (os.path.basename(a.glb)[:10], slot))
        # 只转这一根；rotation_mode 与轴向对齐 Blender 惯例
        pb = arm.pose.bones[bn]
        setattr(pb.rotation_euler, a.axis, ANG)
        bpy.context.view_layer.update()
        after = {}
        for p in probes:
            b = m.get(p)
            pv = wpos(b) if b else None
            after[p] = [round(x * 1000, 2) for x in pv] if pv else None
        dlt = {}
        for p in probes:
            if rest[p] and after[p]:
                dlt[p] = round(math.dist(rest[p], after[p]), 2)
        p1 = sample_pts()
        dvs = [math.dist(p0[i], p1[i]) * 1000 for i in range(min(len(p0), len(p1)))]
        rec["delta_mm"] = dlt
        rec["skin_avg_mm"] = round(sum(dvs) / len(dvs), 2) if dvs else None
        rec["skin_max_mm"] = round(max(dvs), 2) if dvs else None
        rec["skin_moved_pct"] = round(100.0 * sum(1 for d in dvs if d > 2.0) / len(dvs), 1) if dvs else None
        rec["self_delta"] = dlt.get(slot)
        rec["mesh_bb_move_mm"] = None
        fol = [p for p in FOLLOW.get(slot, []) if p in dlt]
        moved = [p for p in probes if dlt.get(p, 0) > 5.0]
        if slot == "hips" and "leftFoot" in dlt and dlt["leftFoot"] < 5.0:
            rec["verdict"] = "ROOT_NO_LEG"      # 骨层级扁平：根/脊柱不带动腿
        elif (rec.get("skin_avg_mm") or 0) < 2.0:
            rec["verdict"] = "NO_WEIGHT"
        elif (rec["self_delta"] or 0) > 5 and fol and not any(dlt.get(p, 0) > 5 for p in fol):
            rec["verdict"] = "NO_FOLLOW"
        elif (rec["self_delta"] or 0) > 5:
            rec["verdict"] = "PASS"
        else:
            rec["verdict"] = "NO_MOVE"
        rec["moved_probes"] = moved
        if a.render:
            rec["shots_rest"] = rest_shots
            rec["shots"] = setup_render(a.render, "%s_%s_pose" % (os.path.basename(a.glb)[:10], slot))
        out["slots"].append(rec)
        print("POSE %s %s bone=%s self=%.1fmm follow=%s skin_avg=%.1f max=%.1f moved=%.1f%% verts=%d"
              % (rec["verdict"], slot, bn, rec["self_delta"] or -1, dlt,
                 rec.get("skin_avg_mm") or -1, rec.get("skin_max_mm") or -1,
                 rec.get("skin_moved_pct") or -1, rec["weight_verts"]), file=sys.stderr)

    if a.json:
        write_json(a.json, out, indent=1)


if __name__ == "__main__":
    main()

