# -*- coding: utf-8 -*-
"""core/section_compare.py — 在一件网格上「横切一刀」，从上往下拍切口（撕裂可视化）。

    blender -b x.blend --python section_compare.py -- \
        --part cloth_top --z 0.78 --bone DEF-spine.004 --deg -30 --out p.png \
        [--collapse] [--scale 0.34] [--show-all] [--hot] [--hot-thr 2.5]

为什么要有（2026-12-09）：闸门只给数字，`4.43× → 1.86×` 看不出「怎么坏的」。
把布料沿水平面切掉上半、把切口封上、从上往下拍，撕裂处会直接飞出一圈尖刺/翻折面片，
不撕的地方就是干净的一圈椭圆。

口径：
- 姿势用 `pose_util.mute/set_world`（rigify 的 COPY_TRANSFORMS 会盖掉直接摆骨）。
- 切开的是**摆完姿势后的求值网格**（不是 rest），看到的就是该姿势下真实撕裂。
- `--collapse` 先把多段 B-Bone 折成单段（== LBS/引擎），用来和作者骨架对照。

对外可复用（bind_gate 判红时直接调）：
- `hottest_z(part, bone, deg)`：热边中点 z 中位数 = 「坏在哪就切哪」的刀面；
- `render_slice(part, z, out, hot=True)`：在当前姿势下切 + 封口 + 渲染；
  `hot=True` 把 ratio>thr 的热边描成红线（单张图也能指出撕裂在哪条边，不必靠对照）。
"""
import sys
from pathlib import Path

try:  # Blender 宿主；纯 Python 单测可按需 stub
    import bmesh  # noqa: F401
except Exception:  # noqa: BLE001
    bmesh = None
try:
    import bpy  # noqa: F401
except Exception:  # noqa: BLE001
    bpy = None

from core import pose_util    # noqa: E402
from core import render_common as rc  # noqa: E402（出图口径单源，ADR §二十.40）
from rigcheck_util import parse_kv_argv  # noqa: E402
from core.eval import rest_world_array, vert_array  # noqa: E402
from core.mesh_scan import mesh_edges  # noqa: E402


def _main_armature():
    """绑网格最多的那根骨架（Rigify 件里 Metarig 常排在前面且不绑网格）。"""
    arms = [o for o in bpy.data.objects if o.type == "ARMATURE"]
    if not arms:
        return None
    return max(arms, key=lambda a: sum(1 for m in bpy.data.objects
                                      if m.type == "MESH" and m.parent == a))


def hottest_z(part_name, bone, deg, thr=2.5):
    """摆好该骨该角度后，找「最热边」所在的高度当刀面。

    不用件 bbox 中点：撕裂只在接缝那一圈（unicorn 在肩带 z≈0.78，件中点却在腰），
    切腰拍不到东西。返回 (z, 热边数)；没有热边时退回顶点 z 中位数。
    """
    import numpy as np
    arm = _main_armature()
    tgt = bpy.data.objects.get(part_name)
    if arm is None or tgt is None:
        return None, 0
    pb = arm.pose.bones.get(bone)
    if pb is None:
        return None, 0
    pose_util.unmute_all()
    pose_util.mute(pb)
    pose_util.set_world(pb, "x", deg)
    bpy.context.view_layer.update()
    dg = bpy.context.evaluated_depsgraph_get()
    rest = rest_world_array(tgt)
    now = vert_array(tgt)
    E = mesh_edges(tgt.data)
    if not len(E):
        return float(np.median(now[:, 2])), 0
    L0 = np.linalg.norm(rest[E[:, 0]] - rest[E[:, 1]], axis=1)
    L1 = np.linalg.norm(now[E[:, 0]] - now[E[:, 1]], axis=1)
    ok = L0 >= 0.002
    r = np.where(ok, L1 / np.maximum(L0, 1e-9), 0.0)
    hot = r > thr
    if not hot.any():
        return float(np.median(now[:, 2])), 0
    zm = (now[E[hot, 0], 2] + now[E[hot, 1], 2]) * 0.5
    return float(np.median(zm)), int(hot.sum())


def hot_edges_now(part_name, thr=2.5):
    """当前姿势下 ratio>thr 的边，返回 [(x1,y1,x2,y2,z), …]（世界系，给切面图描边用）。"""
    import numpy as np
    tgt = bpy.data.objects.get(part_name)
    if tgt is None or not len(tgt.data.edges):
        return []
    dg = bpy.context.evaluated_depsgraph_get()
    rest = rest_world_array(tgt)
    now = vert_array(tgt)
    E = mesh_edges(tgt.data)
    L0 = np.linalg.norm(rest[E[:, 0]] - rest[E[:, 1]], axis=1)
    L1 = np.linalg.norm(now[E[:, 0]] - now[E[:, 1]], axis=1)
    ok = L0 >= 0.002
    r = np.where(ok, L1 / np.maximum(L0, 1e-9), 0.0)
    hot = r > thr
    out = []
    idx = np.where(hot)[0]
    idx = idx[np.argsort(-r[idx])]          # 最热的先画：叠色时红得最实的是最坏那条
    for i in idx:
        a, b = E[i]
        pa, pb = now[a], now[b]
        out.append((float(pa[0]), float(pa[1]), float(pb[0]), float(pb[1]),
                    float((pa[2] + pb[2]) * 0.5), float(r[i])))
    return out


def _add_hot_overlay(segs, zcut, width, top=40):
    """把热边画成贴在切面上的红色细带（俯拍时就是一条红线）。

    只画最热的 top 条：81 条全画会糊成一坨红斑，反而看不出「哪一圈断」。
    """
    verts, faces = [], []
    for x1, y1, x2, y2, _z, _r in segs[:top]:
        dx, dy = x2 - x1, y2 - y1
        n = (dx * dx + dy * dy) ** 0.5 or 1.0
        px, py = -dy / n * width * 0.5, dx / n * width * 0.5
        z = zcut + 0.0008
        i = len(verts)
        verts += [(x1 + px, y1 + py, z), (x1 - px, y1 - py, z),
                  (x2 - px, y2 - py, z), (x2 + px, y2 + py, z)]
        faces.append((i, i + 1, i + 2, i + 3))
    me = bpy.data.meshes.new("SECTION_HOT")
    me.from_pydata(verts, [], faces)
    ob = bpy.data.objects.new("SECTION_HOT", me)
    ob.color = (1.0, 0.10, 0.10, 1.0)
    bpy.context.scene.collection.objects.link(ob)
    return ob


def _add_hot_bars(segs, width=0.0025):
    """把热边画成 3D 细棒（不是贴平面）：换视角也不会退化成一根线。"""
    import mathutils
    verts, faces = [], []
    for seg in segs:
        x1, y1, x2, y2, zc = seg[:5]
        a = mathutils.Vector((x1, y1, zc))
        b = mathutils.Vector((x2, y2, zc))
        d = b - a
        L = d.length or 1e-6
        dn = d / L
        up = mathutils.Vector((0, 0, 1))
        u = dn.cross(up)
        if u.length < 1e-6:
            u = mathutils.Vector((1, 0, 0))
        u.normalize()
        v = dn.cross(u).normalized()
        hw = width * 0.5
        i = len(verts)
        for p in (a - dn * L, a, b, b + dn * L):   # 两端各延伸半段，视觉连续
            for su, sv in ((-1, -1), (1, -1), (1, 1), (-1, 1)):
                verts.append(tuple(p + u * (hw * su) + v * (hw * sv)))
        for k in range(3):
            o = i + k * 4
            faces.append((o, o + 1, o + 5, o + 4))
            faces.append((o + 1, o + 2, o + 6, o + 5))
            faces.append((o + 2, o + 3, o + 7, o + 6))
            faces.append((o + 3, o, o + 4, o + 7))
        o = i + 12
        faces.append((o, o + 1, o + 2, o + 3))
    me = bpy.data.meshes.new("SECTION_HOT_BARS")
    me.from_pydata(verts, [], faces)
    ob = bpy.data.objects.new("SECTION_HOT_BARS", me)
    ob.color = (1.0, 0.08, 0.08, 1.0)
    bpy.context.scene.collection.objects.link(ob)
    return ob


def _cleanup_temp_objects(objs):
    """移除切面/热边临时对象及其独占 mesh 数据块；清不掉就报错但不吞。"""
    for ob in objs:
        if ob is None:
            continue
        me = ob.data if getattr(ob, "type", None) == "MESH" else None
        try:
            bpy.data.objects.remove(ob, do_unlink=True)
        except Exception as e:
            print("section 清理对象失败 %s: %s" % (getattr(ob, "name", "?"), e), file=sys.stderr)
            continue
        if me is not None and me.users == 0:
            try:
                bpy.data.meshes.remove(me)
            except Exception as e:
                print("section 清理 mesh 失败 %s: %s" % (getattr(me, "name", "?"), e), file=sys.stderr)


def _restore_scene_meshes(saved):
    for m, val in saved:
        try:
            m.hide_render = val
        except Exception as e:
            print("section 恢复 hide_render 失败 %s: %s" % (getattr(m, "name", "?"), e), file=sys.stderr)


def _teardown(saved, temp, cam, cam_existed, prev_cam, sc):
    """还原场景：hide_render、临时对象、仅当本次新建时才删 SECTION_CAM 并还原场景相机。"""
    _restore_scene_meshes(saved)
    _cleanup_temp_objects(temp)
    if cam is not None and not cam_existed:
        try:
            cdata = cam.data
            bpy.data.objects.remove(cam, do_unlink=True)
            if cdata.users == 0:
                bpy.data.cameras.remove(cdata)
        except Exception as e:
            print("section 清理 SECTION_CAM 失败: %s" % e, file=sys.stderr)
        sc.camera = prev_cam


def render_view(part_name, out, px=300, hot=False, hot_thr=2.5, hot_top=60, margin=8):
    """不动刀：整件正面 45° 正交拍一张，热边描成红棒（实战视角）。"""
    import mathutils
    tgt = bpy.data.objects.get(part_name)
    if tgt is None or tgt.type != "MESH":
        return ""
    dg = bpy.context.evaluated_depsgraph_get()
    me = bpy.data.meshes.new_from_object(tgt.evaluated_get(dg))
    ob = bpy.data.objects.new("SECTION_VIEW", me)
    bpy.context.scene.collection.objects.link(ob)
    ob.matrix_world = tgt.matrix_world.copy()
    ob.color = (0.78, 0.42, 0.40, 1.0)
    temp = [ob]
    hots = []
    saved = []
    sc = bpy.context.scene
    prev_cam = sc.camera
    cam_existed = bpy.data.objects.get("SECTION_CAM") is not None
    cam = None
    try:
        if hot:
            segs = hot_edges_now(part_name, hot_thr)
            if segs:
                hb = _add_hot_bars(segs[:hot_top])
                hots.append(hb)
                temp.append(hb)
        # 包围盒定相机：正交宽度按最宽方向 + margin
        vs = [ob.matrix_world @ v.co for v in me.vertices]
        if not vs:
            return ""
        lo = mathutils.Vector((min(v.x for v in vs), min(v.y for v in vs), min(v.z for v in vs)))
        hi = mathutils.Vector((max(v.x for v in vs), max(v.y for v in vs), max(v.z for v in vs)))
        ctr = (lo + hi) * 0.5
        span = max((hi - lo).x, (hi - lo).y, (hi - lo).z)
        saved = [(m, m.hide_render) for m in bpy.data.objects
                 if m.type == "MESH" and m not in temp]
        for m in bpy.data.objects:
            if m.type == "MESH":
                m.hide_render = (m is not ob) and (m not in hots)
        cam, cd = rc.create_ortho_cam(sc, "SECTION_CAM", reuse=True)
        cd.type = "ORTHO"
        cd.ortho_scale = span * (1.0 + margin / 100.0) * 1.05
        d = mathutils.Vector((0.55, -1.0, 0.35)).normalized()
        cam.location = ctr + d * (span * 3.0)
        cam.rotation_euler = (-d).to_track_quat("-Z", "Y").to_euler()
        rc.setup_section_workbench(sc, px, px)
        rc.render_to(sc, out, guard=False)
        return out
    finally:
        _teardown(saved, temp, cam, cam_existed, prev_cam, sc)


def render_slice(part_name, zcut, out, px=620, scale=0.34, show_all=False, hot=False, hot_thr=2.5,
                 hot_top=40, fit=False):
    """在**当前姿势**下把件沿 z 平面切开、封口、正交俯拍，返回图片路径。"""
    tgt = bpy.data.objects.get(part_name)
    if tgt is None or tgt.type != "MESH":
        print("section 找不到件 %s" % part_name, file=sys.stderr)
        return ""
    dg = bpy.context.evaluated_depsgraph_get()
    me = bpy.data.meshes.new_from_object(tgt.evaluated_get(dg))
    cut = bpy.data.objects.new("SECTION_CUT", me)
    bpy.context.scene.collection.objects.link(cut)
    cut.matrix_world = tgt.matrix_world.copy()
    temp = [cut]
    hots = []
    saved = []
    sc = bpy.context.scene
    prev_cam = sc.camera
    cam_existed = bpy.data.objects.get("SECTION_CAM") is not None
    cam = None
    try:
        bm = bmesh.new()
        try:
            bm.from_mesh(me)
            res = bmesh.ops.bisect_plane(
                bm, geom=list(bm.verts) + list(bm.edges) + list(bm.faces),
                plane_co=(0.0, 0.0, zcut), plane_no=(0.0, 0.0, 1.0), clear_outer=True)
            cut_edges = [e for e in res["geom_cut"] if isinstance(e, bmesh.types.BMEdge)]
            if cut_edges:
                bmesh.ops.holes_fill(bm, edges=cut_edges, sides=0)
                # 封口面的朝向由 holes_fill 自己定，斜切时常整片反过来；不重算就会透出背景
                # （2026-12-09 矩阵图 +50°/+70° 那几格的正中大洞就是它）
                bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
            bm.to_mesh(me)
        finally:
            bm.free()
        cut.color = (1.0, 0.30, 0.30, 1.0)
        if hot:
            segs = hot_edges_now(part_name, hot_thr)
            if segs:
                hb = _add_hot_overlay(segs, zcut, width=max(0.0012, 0.0016 * scale / 0.34),
                                      top=int(hot_top))
                hots.append(hb)
                temp.append(hb)
        saved = [(m, m.hide_render) for m in bpy.data.objects
                 if m.type == "MESH" and m not in temp]
        for m in bpy.data.objects:
            if m.type == "MESH":
                m.hide_render = (not show_all) and (m is not cut) and (m not in hots)
        cam, cd = rc.create_ortho_cam(sc, "SECTION_CAM", reuse=True)
        cd.type = "ORTHO"
        if fit:
            # 单件自适应：小件（拆件后的 cloth_top/袖片）用固定 0.34 画幅会只剩一角。
            # 按**切开后**的包围盒定画幅与相机中心；clip 也跟着包围盒走，别让件被前后裁掉。
            xs = [v.co.x for v in me.vertices]
            ys = [v.co.y for v in me.vertices]
            if xs:
                cx, cy = (min(xs) + max(xs)) * 0.5, (min(ys) + max(ys)) * 0.5
                span = max(max(xs) - min(xs), max(ys) - min(ys), 1e-4)
                cd.ortho_scale = span * 1.15
                cam.location = (cx, cy, zcut + 1.0)
            else:
                cd.ortho_scale = scale
                cam.location = (0.0, 0.0, zcut + 1.0)
            cd.clip_start = 0.01
            cd.clip_end = 10.0
        else:
            cd.ortho_scale = scale
            cd.clip_start = 0.01
            cd.clip_end = 10.0
            cam.location = (0.0, 0.0, zcut + 1.0)
        cam.rotation_euler = (0.0, 0.0, 0.0)
        # 口径单源：引擎/光照/底色/分辨率走 render_common（原先这里是第四份内联副本）
        rc.setup_section_workbench(sc, px, px)
        rc.render_to(sc, out, guard=False)
        return out
    finally:
        _teardown(saved, temp, cam, cam_existed, prev_cam, sc)


def main():
    o = parse_kv_argv()
    part = str(o.get("part", "cloth_top"))
    zcut = float(o.get("z", 0.78))
    bone = str(o.get("bone", ""))
    deg = float(o.get("deg", 0.0))
    out = str(o.get("out", ""))
    if not out:
        print("section 需要 --out", file=sys.stderr)
        return 2
    arm = _main_armature()
    if arm is None:
        print("section 找不到骨架", file=sys.stderr)
        return 2
    if "collapse" in o:
        n = sum(1 for b in arm.data.bones if b.bbone_segments > 1)
        for b in arm.data.bones:
            if b.bbone_segments > 1:
                b.bbone_segments = 1
        print("SECTION collapse B-Bone %d 根" % n)
    from core import pose_sweep as ps
    from core import pose_state
    with pose_state.preserve_rotation_modes(arm, clear=ps._clear, flush=ps._flush):
        if bone:
            pose_util.unmute_all()
            pb = arm.pose.bones.get(bone)
            if pb is None:
                print("section 找不到骨 %s" % bone, file=sys.stderr)
                return 2
            pose_util.mute(pb)
            pose_util.set_world(pb, "x", deg)
        bpy.context.view_layer.update()
        if not render_slice(part, zcut, out, px=int(o.get("px", 620)),
                            scale=float(o.get("scale", 0.34)), show_all="show-all" in o,
                            hot="hot" in o, hot_thr=float(o.get("hot-thr", 2.5)),
                            hot_top=int(o.get("hot-top", 40))):
            return 2
    print("SECTION %s z=%.3f %s x%+.0f -> %s" % (part, zcut, bone or "-", deg, out))
    return 0
