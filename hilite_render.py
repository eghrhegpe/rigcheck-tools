"""hilite_render.py — 不能用 GUI 时：把可疑顶点涂色，用正交相机渲染前/后/侧三张

    blender -b asset.blend -P hilite_render.py -- --outdir _rigcheck/reports --tag hilite [--front-axis +Y]

红 = 主导骨 hand.* 且离骨轴 >80mm；蓝 = 主导骨 thigh.* 且离骨轴 >80mm。
Workbench 引擎 + MATERIAL 颜色（取材质 viewport 色），不需要灯光，几秒出图。
正面轴按骨架自动判（facing.py，docs/125），--front-axis 可强制，判不出回退 -Y。
"""
import sys

import bpy
import numpy as np
from mathutils import Vector


import os as _rcu_os, sys as _rcu_sys
_rcu_sys.path.insert(0, _rcu_os.path.dirname(_rcu_os.path.abspath(__file__)))
from rigcheck_util import parse_kv_argv as opts  # noqa: E402  （R9-F2：CLI 解析唯一实现）


from riglib import mesh_children, pick_armature, depsgraph_bbox, setup_ortho_camera  # noqa: E402  （R9-F3/R14-F5）
import facing as facing_mod  # noqa: E402  （正面轴判据：docs/125「别硬编码朝向」）


def main():
    o = opts()
    outdir = o.get("outdir", ".")
    tag = o.get("tag", "hilite")
    tol = float(o.get("tol", 0.08))
    front_axis = o.get("front-axis")   # 可选强制（+X/-X/+Y/-Y）；不给则按骨架自动判

    arm = pick_armature()
    segs = {b.name: (np.array(b.head_local), np.array(b.tail_local)) for b in arm.data.bones}

    red_names = {"hand.L", "hand.R"}
    blue_names = {"thigh.L", "thigh.R"}

    for ob in mesh_children(arm):
        me = ob.data
        n = len(me.vertices)
        co = np.empty(n * 3)
        me.vertices.foreach_get("co", co)
        co = co.reshape(-1, 3)

        names = [g.name for g in ob.vertex_groups]
        dom = np.full(n, -1, dtype=np.int32)
        for v in me.vertices:
            best, bw = -1, 0.0
            for g in v.groups:
                if g.weight > bw:
                    best, bw = g.group, g.weight
            dom[v.index] = best
        dist = np.full(n, np.inf)
        for gi, name in enumerate(names):
            idx = np.nonzero(dom == gi)[0]
            if len(idx) == 0 or name not in segs:
                continue
            h, t = segs[name]
            d = t - h
            L2 = float(d @ d) or 1e-9
            p = co[idx] - h
            u = np.clip((p @ d) / L2, 0.0, 1.0)
            dist[idx] = np.linalg.norm(p - u[:, None] * d, axis=1)
        far = dist > tol
        red = far & np.isin(dom, [names.index(x) for x in red_names if x in names])
        blue = far & np.isin(dom, [names.index(x) for x in blue_names if x in names])
        print(f"  {ob.name}: red={int(red.sum())} blue={int(blue.sum())}")

        def mk(name, rgb):
            m = bpy.data.materials.get(name) or bpy.data.materials.new(name)
            m.diffuse_color = (*rgb, 1.0)
            return m

        me.materials.append(mk("HILITE_RED", (1.0, 0.02, 0.02)))
        me.materials.append(mk("HILITE_BLUE", (0.05, 0.3, 1.0)))
        ir, ib = len(me.materials) - 2, len(me.materials) - 1
        np_p = len(me.polygons)
        starts = np.empty(np_p, dtype=np.int32)
        totals = np.empty(np_p, dtype=np.int32)
        me.polygons.foreach_get("loop_start", starts)
        me.polygons.foreach_get("loop_total", totals)
        lv = np.empty(len(me.loops), dtype=np.int32)
        me.loops.foreach_get("vertex_index", lv)
        red_c = np.add.reduceat(red[lv].astype(np.float32), starts)
        blue_c = np.add.reduceat(blue[lv].astype(np.float32), starts)
        mi = np.zeros(np_p, dtype=np.int32)
        tr = red_c * 2 >= totals
        tb = (blue_c * 2 >= totals) & ~tr
        mi[tr], mi[tb] = ir, ib
        me.polygons.foreach_set("material_index", mi)
        me.update()

    lo_all, hi_all = depsgraph_bbox(mesh_children(arm), bpy.context.evaluated_depsgraph_get())
    center = (lo_all + hi_all) / 2
    height = float(hi_all[2] - lo_all[2])
    width = float(max(hi_all[0] - lo_all[0], hi_all[1] - lo_all[1]))
    scale = max(height, width) * 1.08
    print(f"  bbox center={center} height={height:.3f} scale={scale:.3f}")

    cam = setup_ortho_camera(bpy.context.scene, center, scale)

    # 正面轴：--front-axis 强制 > 骨架自动判 > 回退 -Y（docs/125：硬编码曾让三视图全线渲反）
    front_dir, side_dir, fsrc = (0.0, -1.0, 0.0), (1.0, 0.0, 0.0), "default(-Y)"
    if front_axis:
        m = {"+X": (1, 0), "-X": (-1, 0), "+Y": (0, 1), "-Y": (0, -1)}
        if front_axis not in m:
            print(f"BAD_FRONT_AXIS {front_axis}（认 +X/-X/+Y/-Y）")
            return 2
        fx, fy = m[front_axis]
        front_dir, side_dir, fsrc = (fx, fy, 0.0), (-fy, fx, 0.0), f"forced({front_axis})"
    else:
        try:
            info = facing_mod.detect_facing(arm)
        except Exception as e:
            info = {"ok": False, "reason": f"判据异常: {e}"}
        if info.get("ok"):
            f = info["facing_vec"]
            front_dir = (float(f[0]), float(f[1]), 0.0)
            side_dir = (-front_dir[1], front_dir[0], 0.0)
            fsrc = f"rig({info['facing']} via {info['toe_bone']})"
        else:
            print("FACING 自动判失败，回退 -Y:", info.get("reason"))
    print(f"FRONT_DIR {front_dir} side={side_dir} source={fsrc}")

    dist = max(height, width) * 3 + 1.0
    for vname, d in (("front", front_dir), ("back", tuple(-x for x in front_dir)),
                     ("right", side_dir)):
        cam.location = Vector((center[0], center[1], center[2])) + Vector(d) * dist
        cam.rotation_euler = (Vector((center[0], center[1], center[2])) - cam.location).to_track_quat("-Z", "Y").to_euler()
        bpy.context.scene.render.filepath = f"{outdir}/{tag}_{vname}.png"
        bpy.ops.render.render(write_still=True)
        print(f"RENDER {bpy.context.scene.render.filepath}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
