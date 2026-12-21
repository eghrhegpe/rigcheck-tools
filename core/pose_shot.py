# -*- coding: utf-8 -*-
"""pose_shot.py — 任意骨姿态 → 正交多视图 → 一张拼图（"数字看不出好不好看"的出口）

    blender -b asset.blend -P pose_shot.py -- --outdir /abs/dir --tag hair \
        --poses "head:y:30;DEF-hair_long_L_01_02:x:25+DEF-hair_long_R_01_02:x:25" \
        [--views side,front] [--close hair_long,head] [--res 560x820] \
        [--heat --heat-thresh 5 [--heat-max 120]] \
        [--color "hair_long:0.95,0.45,0.15[;件:r,g,b…]"]

为什么有（2026-12-06 丛雨长发挂链时缺）：
  `pose_render` 只渲「某个 action 的某一帧」，而链骨自摆、单骨极值这些**没有 action**；
  `mesh_render` 只渲静息；`limbprobe` 只框单肢。要看「链骨自摆 25° 头发飘成什么样」当时
  只能写一次性脚本——本工具把它固定下来：第一列恒为 `rest`，其余每个 `--poses` 项一个状态。

口径（与 render_common / riglib 一套）：
  - Workbench + OBJECT 颜色（按件名前缀上色，头发/头壳/身体分得清）。
    这一点是硬的：单图集交付只有 1 个材质，靠材质根本分不出「哪块是头发」。
  - 正交相机，**所有状态共用同一取景**（rest 时算一次），否则位移会被缩放骗。
  - 单状态文件 `{outdir}/{tag}_{state}_{view}.png`；拼图 `{outdir}/{tag}_sheet.png`
    （**行=视角，列=状态**，第一列 rest）。
  - 只读：不改权重、不存 blend、不动 action。
  - `--poses` 用 `;` 分状态、`+` 拼多骨、`骨:轴:度`（轴只认 x/y/z）。
"""
import os
import sys

import os as _os, sys as _sys   # noqa: E402  仓库根引导（core 上一级）
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
import bpy
import numpy as np

from core import render_common as RC  # noqa: E402  出图/相机唯一实现（T2b）
from core import shotlib as SL                  # noqa: E402  出图清单（blend/机位/姿势）
import riglib  # noqa: E402
from core import rig_profile as rp
from core import palette_util as pu  # noqa: E402
from proc_io import write_json  # noqa: E402
from core import pose_util  # noqa: E402
from core import pose_state  # noqa: E402  姿态/场景状态事务保护  （摆骨前静音约束：rigify 的 COPY_TRANSFORMS 会盖掉直接摆骨）
from rigcheck_util import ensure_utf8_stdio, parse_kv_argv  # noqa: E402

AXIS = {"x": 0, "y": 1, "z": 2}
VIEWS = {
    # 名: (相机所在轴, 符号)；本线资产正面是 +Y（facing.py 判，别硬编码在别处）
    "front": ("y", 1),
    "back": ("y", -1),
    "side": ("x", 1),
    "left": ("x", -1),
}
DEF_COLORS = {"hair_long": (0.95, 0.45, 0.15, 1.0), "head": (0.25, 0.55, 0.95, 1.0)}

# 位移热力的色带（0→1）：深蓝 · 青 · 黄 · 红。低于阈值的一律压成灰，让「哪块超线」一眼可见。
_HEAT_STOPS = [(0.00, (0.10, 0.16, 0.35)), (0.33, (0.10, 0.60, 0.75)),
               (0.66, (0.95, 0.80, 0.20)), (1.00, (0.85, 0.12, 0.08))]
_GRAY = (0.45, 0.45, 0.48)


def _heat_rgb(t):
    t = float(np.clip(t, 0.0, 1.0))
    for (a, ca), (b, cb) in zip(_HEAT_STOPS, _HEAT_STOPS[1:]):
        if t <= b:
            k = 0.0 if b == a else (t - a) / (b - a)
            return tuple(ca[i] + (cb[i] - ca[i]) * k for i in range(3))
    return _HEAT_STOPS[-1][1]


def _rgb(s):
    v = [float(x) for x in s.split(",")]
    return (v[0], v[1], v[2], 1.0)


def _state_name(expr: str, i: int) -> str:
    parts = expr.split("+")
    if len(parts) == 1:
        bone, axis, deg = parts[0].strip().split(":")
        return f"{bone.split('-')[-1]}_{axis.strip()}{deg.strip()}".replace(".", "_")
    return f"multi{i}"



def _eval_coords(objs):
    """评估后网格的世界坐标（应用了 armature 形变），逐件存成 (name, (nv,3) float32)。"""
    dg = bpy.context.evaluated_depsgraph_get()
    out = []
    for ob in objs:
        ev = ob.evaluated_get(dg)
        me = ev.to_mesh()
        n = len(me.vertices)
        co = np.empty(n * 3, dtype=np.float32)
        me.vertices.foreach_get("co", co)
        co = co.reshape(n, 3)
        mw = np.array(ev.matrix_world, dtype=np.float32)
        co = co @ mw[:3, :3].T + mw[:3, 3]
        ev.to_mesh_clear()
        out.append((ob.name, co))
    return out


def _paint_heat(objs, rest, thresh=None, fixed_max=None):
    """逐顶点位移 → 顶点色。返回每件 max/p95（mm），用于终端读数与 json。"""
    cur = _eval_coords(objs)
    per = {}
    for (name, co), ob in zip(cur, objs):
        base = rest.get(name)
        if base is None or base.shape != co.shape:
            continue
        d = np.linalg.norm(co - base, axis=1) * 1000.0
        per[ob.name] = d
    allmax = max((float(v.max()) for v in per.values()), default=0.0)
    span = fixed_max or allmax or (thresh or 1e-6)
    for ob in objs:
        d = per.get(ob.name)
        if d is None:
            continue
        col = np.empty((len(d), 4), dtype=np.float32)
        if thresh:
            col[:, :3] = _GRAY
            hot = np.nonzero(d >= thresh)[0]
            if len(hot):
                t = np.clip((d[hot] - thresh) / max(1e-6, span - thresh), 0.0, 1.0)
                for i, tv in zip(hot, t):
                    col[i, :3] = _heat_rgb(0.30 + 0.70 * tv)
        else:
            t = np.clip(d / span, 0.0, 1.0)
            for i, tv in enumerate(t):
                col[i, :3] = _heat_rgb(tv)
        col[:, 3] = 1.0
        me = ob.data
        attr = me.color_attributes.get("heat")
        if attr is None:
            attr = me.color_attributes.new(name="heat", type="FLOAT_COLOR", domain="POINT")
        attr.data.foreach_set("color", col.ravel())
        me.color_attributes.active_color = attr
    stats = {k: {"max": round(float(v.max()), 2),
                 "p95": round(float(np.percentile(v, 95)), 2),
                 "n_gt": None} for k, v in per.items()}
    if thresh:
        for k, v in per.items():
            stats[k]["n_gt"] = int((v >= thresh).sum())
    return stats, allmax


def _dump_heat(outdir, tag, heat_json) -> None:
    jp = os.path.join(outdir, f"{tag}_heat.json")
    write_json(jp, heat_json, indent=1)
    print(f"JSON {jp}")


def _drop_heat(meshes) -> None:
    """把临时顶点色摘掉：本工具只读，不给人留一个「另存就带上热力色」的坑。"""
    for ob in meshes:
        attr = ob.data.color_attributes.get("heat")
        if attr is not None:
            ob.data.color_attributes.remove(attr)


def _text(cam, body, size, x, y, mat, align="LEFT"):
    """相机子物体贴字（默认字体只吃 ASCII，所以标签用英文/数字）。"""
    cu = bpy.data.curves.new(type="FONT", name="LBL")
    cu.body = body
    cu.size = size
    cu.align_x = align
    cu.materials.append(mat)
    ob = bpy.data.objects.new("LBL", cu)
    bpy.context.scene.collection.objects.link(ob)
    ob.parent = cam
    ob.location = (x, y, -2.0)
    return ob


def _render_legend(sc, cam, cam_data, meshes, colors, outdir, tag, rw, rh):
    """分件图例：`{tag}_legend.png`（色块 + 件名），只读，渲完原样还原。"""
    names = sorted(n for n in colors if n in {m.name for m in meshes})
    if not names:
        return None
    cols, rows, cells = pu.legend_layout(len(names))
    lw, lh = rw * 2, max(rh, rows * 34)
    old_scale, old_res = cam_data.ortho_scale, (sc.render.resolution_x, sc.render.resolution_y)
    old_ct = sc.display.shading.color_type
    hidden = [(m, m.hide_render) for m in meshes]
    for m in meshes:
        m.hide_render = True
    cam_data.ortho_scale = 1.0
    sc.render.resolution_x, sc.render.resolution_y = lw, lh
    sc.display.shading.color_type = "MATERIAL"
    half_w, half_h = 0.5 * (lw / lh), 0.5
    cell_w, cell_h = 2 * half_w / cols, 2 * half_h / rows
    longest = max(len(n) for n in names)
    size = min(0.42 * cell_h, 0.80 * cell_w / max(1, longest) * 1.5)
    made = []
    white = _flat_mat((0.98, 0.98, 0.98))
    for nm, (cx, cy) in zip(names, cells):
        x = -half_w + (cx + 0.08) * cell_w
        y = half_h - (cy + 0.70) * cell_h
        mat = _flat_mat(colors[nm][:3])
        bpy.ops.mesh.primitive_plane_add(size=1.0)
        sw = bpy.context.active_object
        sw.name = "LEGEND_SW"
        sw.data.materials.append(mat)
        sw.parent = cam
        sw.location = (x + size * 0.35, y + size * 0.35, -2.0)
        sw.scale = (size * 0.6, size * 0.6, 1.0)
        made.append(sw)
        made.append(_text(cam, nm, size, x + size * 1.05, y, white))
    out = os.path.join(outdir, f"{tag}_legend.png")
    RC.render_to(sc, out, guard=False)
    try:
        SL.stamp(outdir, [out], "pose_shot", 2, blend=bpy.data.filepath, cam=cam,
                 view="legend", pose="legend", res=(lw, lh), extra={"legend": True})
    except Exception as e:
        print("STAMP_ERROR %s" % e)
    for ob in made:
        cu = ob.data if ob.type == "FONT" else None
        bpy.data.objects.remove(ob, do_unlink=True)
        if cu is not None:
            bpy.data.curves.remove(cu)
    for m, h in hidden:
        m.hide_render = h
    cam_data.ortho_scale = old_scale
    sc.render.resolution_x, sc.render.resolution_y = old_res
    sc.display.shading.color_type = old_ct
    print(f"LEGEND {out}（{len(names)} 件，{cols}×{rows}）")
    return out


def _flat_mat(rgb):
    m = bpy.data.materials.new("LBLMAT")
    m.diffuse_color = (*rgb, 1.0)
    m.use_nodes = False
    return m


def _warn(msg, exc):
    sys.stderr.write("WARN pose_shot %s: %s\n" % (msg, exc))


def _snapshot_data_blocks():
    """记录当前 bpy.data 各类数据块名字，退出时据此清理本次新建的临时对象/数据。"""
    out = {}
    for attr in ("objects", "cameras", "curves", "meshes", "materials", "images"):
        coll = getattr(bpy.data, attr, None)
        if coll is not None:
            try:
                out[attr] = set(coll.keys())
            except Exception:  # noqa: BLE001
                out[attr] = {d.name for d in coll}
    return out


def _cleanup_new_data_blocks(before):
    """移除本次调用新建的临时对象/数据块（输出 PNG/JSON 文件不在此列）。"""
    keep = (before or {}).get("objects", set())
    for ob in list(bpy.data.objects):
        if ob.name not in keep:
            try:
                bpy.data.objects.remove(ob, do_unlink=True)
            except Exception as e:  # noqa: BLE001
                _warn("remove temp object %s failed" % ob.name, e)
    for attr in ("cameras", "curves", "meshes", "materials", "images"):
        coll = getattr(bpy.data, attr, None)
        if coll is None:
            continue
        keep_n = (before or {}).get(attr, set())
        for name in list(coll.keys()):
            if name not in keep_n:
                try:
                    coll.remove(coll[name])
                except Exception as e:  # noqa: BLE001
                    _warn("remove temp %s %s failed" % (attr, name), e)


def _capture_heat_attrs(meshes):
    """备份现有 heat 顶点色属性（存在则存数据，不存在则记 had=False 供退出删除）。"""
    out = {}
    for ob in meshes:
        me = ob.data
        ca = me.color_attributes
        active = getattr(ca, "active_color", None)
        active_name = getattr(active, "name", None)
        attr = ca.get("heat")
        if attr is None:
            out[ob.name] = {"had": False, "active_name": active_name}
        else:
            buf = np.empty(len(attr.data) * 4, dtype=np.float32)
            attr.data.foreach_get("color", buf)
            out[ob.name] = {"had": True, "data": buf.copy(), "type": attr.data_type,
                            "domain": attr.domain, "active_name": active_name}
    return out


def _restore_heat_attrs(meshes, backup):
    """恢复原有 heat 顶点色（没有则删除），并还原 active_color。"""
    for ob in meshes:
        st = (backup or {}).get(ob.name)
        if not st:
            continue
        ca = ob.data.color_attributes
        attr = ca.get("heat")
        if not st.get("had"):
            if attr is not None:
                ca.remove(attr)
        else:
            if attr is None:
                attr = ca.new(name="heat", type=st.get("type", "FLOAT_COLOR"),
                              domain=st.get("domain", "POINT"))
            attr.data.foreach_set("color", st["data"])
            try:
                ca.active_color = attr
            except Exception as e:  # noqa: BLE001
                _warn("restore heat active_color failed", e)
        if st.get("active_name"):
            cur = ca.get(st["active_name"])
            if cur is not None:
                try:
                    ca.active_color = cur
                except Exception as e:  # noqa: BLE001
                    _warn("restore previous active_color failed", e)


def main(argv=None) -> int:
    o = parse_kv_argv(argv) if argv is not None else parse_kv_argv()
    outdir = o.get("outdir")
    if not outdir:
        print("用法：-- --outdir /abs/dir --tag t [--poses \"骨:轴:度;...\"]", file=sys.stderr)
        return 2
    os.makedirs(outdir, exist_ok=True)
    tag = o.get("tag", "pose")
    rw, rh = (int(x) for x in o.get("res", rp.SHOT_RES).lower().split("x"))
    views = [v.strip() for v in o.get("views", "side,front").split(",") if v.strip()]
    views = [v for v in views if v in VIEWS] or ["side"]

    colors = dict(DEF_COLORS)
    auto = str(o.get("color", "")).strip().lower() == "auto"
    if auto:
        # 分件图：**每件一个可区分色**（纯算术在 palette_util，单测钉住 50 件互异）。
        # 默认那两个色（发橙/头蓝）只够「头发 vs 头壳」，到 50 件就是一片橙。
        # 按**顶点数**排色：占屏最大的件先拿色，颜色之间才差得开。
        _ms = riglib.mesh_children(riglib.pick_armature())
        colors = pu.auto_palette([m.name for m in _ms],
                                 weights={m.name: len(m.data.vertices) for m in _ms})
    for item in [x for x in (o.get("color") or "").split(";") if x.strip() and not auto]:
        k, v = item.split(":")
        colors[k.strip()] = _rgb(v)

    heat = bool(o.get("heat"))
    thresh = float(o["heat_thresh"]) if o.get("heat_thresh") else None
    fixed_max = float(o["heat_max"]) if o.get("heat_max") else None

    arm = riglib.pick_armature()
    meshes = riglib.mesh_children(arm) if arm else []
    if arm is None or not meshes:
        print("NO_ARMATURE_WITH_MESH")
        return 2
    sc = bpy.context.scene
    before_blocks = _snapshot_data_blocks()
    heat_meshes = list(meshes)
    heat_backup = _capture_heat_attrs(heat_meshes)

    def flush(n=2):
        for _ in range(n):
            bpy.context.view_layer.update()
            bpy.context.evaluated_depsgraph_get().update()

    scene_snap = pose_state.capture_scene_state(
        sc, arm=arm, objects=list(bpy.data.objects))
    try:
        sc = bpy.context.scene
        for ob in meshes:
            key = next((k for k in colors if ob.name.startswith(k)), None)
            ob.color = colors[key] if key else (0.82, 0.82, 0.85, 1.0)
        sc.render.engine = "BLENDER_WORKBENCH"
        sc.display.shading.light = "STUDIO"
        sc.display.shading.color_type = "VERTEX" if heat else "OBJECT"
        sc.display.shading.show_cavity = True
        sc.display.shading.background_type = "VIEWPORT"
        sc.display.shading.background_color = (1.0, 1.0, 1.0)
        sc.render.image_settings.file_format = "PNG"
        sc.render.resolution_x, sc.render.resolution_y = rw, rh
        sc.render.resolution_percentage = 100   # 明确按 --res 出图，不受资产 50%/77% 缩放影响
        sc.render.film_transparent = False

        cam, cam_data = RC.create_ortho_cam(sc, "POSESHOT")

        def clear():
            pose_util.unmute_all()
            for pb in arm.pose.bones:
                pb.matrix_basis.identity()
            flush()

        _exprs_raw = [e.strip() for e in (o.get("poses") or "").split(";") if e.strip()]
        # 摆 `*_fk.*` 控件前必须切 FK，否则 DEF 由 IK 链驱动、摆 FK 一点形变都没有（实测 0.0 mm）
        if any("_fk" in e for e in _exprs_raw) or o.get("fk"):
            try:
                riglib.fk_mode(arm)
                flush()
                print("FK 模式已切（IK_FK 全 0）")
            except Exception as e:
                print(f"WARN fk_mode 跳过：{e}", file=sys.stderr)

        iso = o.get("isolate")
        if iso:
            prefs = tuple(p.strip() for p in iso.split(",") if p.strip())
            keep = [m for m in meshes if m.name.startswith(prefs)]
            if keep:
                for m in meshes:
                    m.hide_render = m not in keep
                meshes = keep
                print(f"ISOLATE {len(keep)} 件：" + ", ".join(m.name for m in keep[:6]))

        close = o.get("close")
        frame_objs = meshes
        if close:
            prefs = tuple(p.strip() for p in close.split(",") if p.strip())
            frame_objs = [m for m in meshes if m.name.startswith(prefs)] or meshes
        clear()
        rest = dict(_eval_coords(meshes)) if heat else {}
        lo, hi = riglib.depsgraph_bbox(frame_objs, bpy.context.evaluated_depsgraph_get())
        center = (lo + hi) / 2.0
        cam_data.ortho_scale = (max(hi[0] - lo[0], hi[1] - lo[1], hi[2] - lo[2])
                                * rp.SHOT_ORTHO_MARGIN)

        axis_frame = (o.get("axis-frame") or "local").strip().lower()
        if axis_frame not in ("local", "world"):
            print(f"WARN --axis-frame 只认 local/world，收到 {axis_frame!r}，按 local 跑", file=sys.stderr)
            axis_frame = "local"

        def apply_pose(expr):
            for part in expr.split("+"):
                bone, axis, deg = part.strip().split(":")
                pb = arm.pose.bones.get(bone)
                if pb is None:
                    print(f"WARN 找不到骨 {bone}，跳过", file=sys.stderr)
                    continue
                pose_util.mute(pb)
                if axis_frame == "world":
                    # 世界轴：与 pose_proof 同语义（`upper_arm.L:y:-90` = 真侧举）。
                    # 前提是父骨在 rest；多骨同一链时按顺序摆，读数会偏，只适合单骨探针。
                    pose_util.set_world(pb, axis, deg)
                    continue
                pb.rotation_mode = "XYZ"
                e = list(pb.rotation_euler)
                e[AXIS[axis.strip().lower()]] += float(deg) * 3.141592653589793 / 180.0
                pb.rotation_euler = e

        def aim(view):
            ax, sign = VIEWS[view]
            d = 3.0 * sign
            if ax == "y":
                cam.location = (center[0], center[1] + d, center[2])
                cam.rotation_euler = (1.5707963, 0.0, 3.1415927 if sign > 0 else 0.0)
            else:
                cam.location = (center[0] + d, center[1], center[2])
                cam.rotation_euler = (1.5707963, 0.0, 1.5707963 if sign > 0 else -1.5707963)

        exprs = [e.strip() for e in (o.get("poses") or "").split(";") if e.strip()]

        states = [("rest", None)] + [(_state_name(e, i + 1), e) for i, e in enumerate(exprs)]
        files = {}
        heat_json = {}
        _lv = str(o.get("label", "")).lower()
        label = heat if not _lv else _lv not in ("0", "false", "off", "no")
        lbl_mat = _flat_mat((0.06, 0.06, 0.08))
        for name, expr in states:
            clear()
            if expr:
                apply_pose(expr)
                flush()
            labels = []
            if heat:
                st, amax = _paint_heat(meshes, rest, thresh, fixed_max)
                line = " · ".join(f"{k}:{v['max']:.1f}/{v['p95']:.1f}"
                                  for k, v in sorted(st.items(), key=lambda t: -t[1]["max"])[:3])
                n_gt = sum(v["n_gt"] or 0 for v in st.values())
                print(f"HEAT {name} max={amax:.1f}mm"
                      + (f" ≥{thresh:g}mm 顶点 {n_gt}" if thresh else "") + f" | {line}")
                heat_json[name] = {"max_mm": round(amax, 2), "thresh_mm": thresh, "parts": st}
                if label:
                    S = cam_data.ortho_scale
                    n_gt = sum(v["n_gt"] or 0 for v in st.values())
                    top = next(iter(sorted(st.items(), key=lambda t: -t[1]["max"])), ("-", {}))
                    lines = [name if name != "rest" else "rest",
                             f"max {amax:.1f}mm  " + (f">={thresh:g}mm: {n_gt}v" if thresh else ""),
                             f"worst {top[0]} {top[1].get('max', 0):.1f}"]
                    half_w = 0.5 * S * (rw / rh if rw < rh else 1.0)
                    half_h = 0.5 * S * (rh / rw if rh < rw else 1.0)
                    for i, ln in enumerate(lines):
                        labels.append(_text(cam, ln, 0.026 * S, -0.94 * half_w,
                                            0.92 * half_h - i * 0.045 * S, lbl_mat))
            for view in views:
                aim(view)
                path = os.path.join(outdir, f"{tag}_{name}_{view}.png")
                RC.render_to(sc, path, guard=False)
                try:
                    SL.stamp(outdir, [path], "pose_shot", 2, blend=bpy.data.filepath, cam=cam,
                             view=view, pose=name, res=(rw, rh),
                             extra={"tag": tag, "close": close})
                except Exception as e:
                    print("STAMP_ERROR %s（清单缺失，shot_audit 会判来历不明）" % e)
                files[(name, view)] = path
            for ob in labels:
                cu = ob.data
                bpy.data.objects.remove(ob, do_unlink=True)
                bpy.data.curves.remove(cu)
            print(f"SHOT {name}（{len(views)} 视图）")

        if auto:
            jp = os.path.join(outdir, f"{tag}_colors.json")
            _vc = {m.name: len(m.data.vertices) for m in meshes}
            write_json(jp, {k: {"rgb": [round(c, 4) for c in v[:3]], "verts": _vc.get(k, 0)}
                            for k, v in sorted(colors.items())}, indent=1)
            print(f"JSON {jp}（{len(colors)} 件颜色）")
            # 图例工具 `legend_render.py` 已于 2026-12-08 退役（零调用方）；本工具的 bpy 文字版照旧可用
            if str(o.get("legend", "0")).strip().lower() not in ("0", "off", "false", "no"):
                _render_legend(sc, cam, cam_data, meshes, colors, outdir, tag, rw, rh)

        if len(states) * len(views) <= 1:
            if heat and heat_json:
                _dump_heat(outdir, tag, heat_json)
                _drop_heat(meshes)
            return 0
        W, H = rw * len(states), rh * len(views)          # Blender 图原点在左下 → 行序倒着拼
        sheet = bpy.data.images.new(f"{tag}_sheet", W, H, alpha=False)
        buf = np.zeros((H, W, 4), dtype=np.float32)
        for ci, (name, _) in enumerate(states):
            for ri, view in enumerate(views):
                img = bpy.data.images.load(files[(name, view)])
                px = np.empty(rw * rh * 4, dtype=np.float32)
                img.pixels.foreach_get(px)
                bpy.data.images.remove(img)
                row = len(views) - 1 - ri
                buf[row * rh:(row + 1) * rh, ci * rw:(ci + 1) * rw] = px.reshape(rh, rw, 4)
        sheet.pixels.foreach_set(buf.ravel())
        out = os.path.join(outdir, f"{tag}_sheet.png")
        sheet.filepath_raw = out
        sheet.file_format = "PNG"
        sheet.save()
        try:
            SL.stamp(outdir, [out], "pose_shot", 2, blend=bpy.data.filepath, cam=None, view="sheet",
                     pose=",".join(n for n, _ in states), res=None,
                     extra={"grid": True, "derived_from": list(files.values())})
        except Exception as e:
            print("STAMP_ERROR %s" % e)
        print(f"SHEET {out}（{len(states)} 状态 × {len(views)} 视角，行=视角 列=状态）")
        if heat and heat_json:
            _dump_heat(outdir, tag, heat_json)
        if heat:
            _drop_heat(meshes)
            sc.display.shading.color_type = "OBJECT"   # 工具只读：别让下一个人接着用到热力着色
        return 0

    finally:
        try:
            pose_state.restore_scene_state(sc, scene_snap, flush=flush)
        finally:
            try:
                _restore_heat_attrs(heat_meshes, heat_backup)
            finally:
                _cleanup_new_data_blocks(before_blocks)

if __name__ == "__main__":
    ensure_utf8_stdio()
    sys.exit(main())
