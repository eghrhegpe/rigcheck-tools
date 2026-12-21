# -*- coding: utf-8 -*-
"""bind_views.py — 一条命令出「一堆图 + 一张带标题的对照表」（视觉联审用）

    blender -b asset.blend -P bind_views.py -- --outdir shots/ [--preset arms|probe|parts|tpose]
        [--bones DEF-upper_arm.R,DEF-forearm.R] [--views front,right,back,q34] [--isolate 件名前缀] [--isolate-bone 骨名,骨名] [--margin 1.6] [--res 420x600] [--heat] [--heat-thresh 5]
        [--states "rest;DEF-upper_arm.L:x:90;..."] [--no-sheet] [--cols 4]

为什么要有（2026-12-07）：当天四次「数字说没事、其实是死的」，全靠人肉一张张渲才看出来。
数字只回答被问到的那一格；**没被问到的格，全靠眼睛**。所以把
「姿态矩阵 × 视角 × 上色模式」一次渲完，并拼成一张每格带标题的对照表：

  --preset arms   左/右臂 × x(−90,0,90) × z(−90,0,90) 里挑 9 格 + 双臂同抬（默认）
  --preset probe  闸门 G3 的探针骨各转 45°（9 根），用来一眼看「哪根骨是死的」
  --preset parts  rest 一件一色（图例工具 legend_render 已于 2026-12-08 退役）
  --preset tpose  真 T 姿两视（清 basis+全静音+臂链世界对齐；原 papers/tpose_shot.py，12-07 并入）

上色两种：
  默认 OBJECT 色 = 一件一色（`palette_util.auto_palette`，按顶点数排色）
  `--heat` = 顶点色 = 相对 rest 的**位移（mm）**热力（这才是「哪块被拽走了」）

摆骨前一律 `pose_util.mute`（rigify 的 COPY_TRANSFORMS 会盖掉直接摆骨，实测位移读 0）。

产物：
  `{outdir}/tiles/{tag}_{state}_{view}.png`   单格
  `{outdir}/{tag}_sheet.png`                  对照表（调 `tools/viewer/sheet.py --mode index`，PIL 加标题）
  `{outdir}/{tag}_index.json`                 每格的状态/骨/角度/读数，可追溯
"""
import json
import math
import os
import sys
from dataclasses import dataclass

try:
    import bpy
    import bmesh
except ModuleNotFoundError:      # pragma: no cover
    bpy = None
    bmesh = None
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
from proc_io import run_capture, py_argv  # noqa: E402
import numpy as np

from core import palette_util as pu  # noqa: E402
from bind import bind_scope as bs  # noqa: E402  骨架/网格/辅助件作用域唯一实现
from core import heat_palette  # noqa: E402  热力色标唯一实现（图例脚本共用同一份）
from core import pose_util    # noqa: E402
from core import render_common  # noqa: E402  出图守门单源（docs/1164）
from core import shotlib as S  # noqa: E402  （相机/采样唯一实现）
from core import shot_meta as SMETA    # noqa: E402  抬头信息行（资产/关键数/sha/rev/时间）

BV_REV = "3"   # 卡面口径：rev3 起带信息卡抬头（上一轮 rev2 = heat 量程改版）
from core import view_contract as VC  # noqa: E402  视图命名唯一契约
from paths_hash import TOOL_REPO_ROOT  # noqa: E402  工具仓根唯一来源
from rigcheck_util import ensure_utf8_stdio, parse_kv_argv, SUSPECT_BONE_SHARE  # noqa: E402

VIEWS_REV = 2  # 12-07: 基线改为文件保存姿态（原为清 basis，Tripo 件会拧碎）
HERE = os.path.dirname(os.path.abspath(__file__))
PROBE_BONES = ("DEF-upper_arm.L", "DEF-upper_arm.R", "DEF-forearm.L", "DEF-forearm.R",
               "DEF-thigh.L", "DEF-thigh.R", "DEF-shin.L", "DEF-shin.R", "DEF-spine.006")
ARM_STATES = [("L_up90", "DEF-upper_arm.L", 90, 0), ("L_dn90", "DEF-upper_arm.L", -90, 0),
              ("L_back60", "DEF-upper_arm.L", 0, 60), ("L_front60", "DEF-upper_arm.L", 0, -60),
              ("R_up90", "DEF-upper_arm.R", 90, 0), ("R_dn90", "DEF-upper_arm.R", -90, 0),
              ("LR_up90", "DEF-upper_arm.L+DEF-upper_arm.R", 90, 0)]
VIEW_ANGLES = {"front": (0, 0), "back": (180, 0), "left": (90, 0),
               "right": (-90, 0), "q34": (35, 8)}   # 偏航°, 俯仰°（0,0 = 从 +Y 看正面）
# 老 side 只在输入边界经 view_contract.normalize_view() 归一为 right，内部表不再保留。


import os as _os
import sys as _sys

_sd = _os.path.dirname(_os.path.abspath(__file__))
if _sd not in _sys.path:
    _sys.path.insert(0, _sd)
from core.hair_cross import penetration as _penetration  # noqa: E402
from proc_io import write_json  # noqa: E402


def preset_states(preset):
    """纯函数：预设 → [(state, bones, ax_deg, az_deg)]（单测钉住）。"""
    if preset == "probe":
        return [(b.replace("DEF-", "").replace("_", "").replace(".", ""), b, 45, 0)
                for b in PROBE_BONES]
    if preset == "parts":
        return [("rest", None, 0, 0)]
    return [("rest", None, 0, 0)] + [(s, b, x, z) for s, b, x, z in ARM_STATES]


def view_angle(view):
    """视角 → (yaw_deg, pitch_deg)，绕 Z 转，0°=从 +Y 看（正面）。纯函数。"""
    return VIEW_ANGLES.get(view, (0, 0))


def view_framing_span(points, views, rw, rh, margin=1.18):
    """返回保证所有视角都不裁边的正交竖向跨度（配合 sensor_fit='VERTICAL'）。

    旧实现直接拿世界包围盒最大边乘 margin 当 ortho_scale：竖幅里横向可见宽度
    = 跨度×aspect，宽件会被裁掉两成；偏航/俯仰视角的投影还会再放大。
    这里把点投到每个视角的像平面，按竖向跨度=max(高, 宽/aspect) 取并集。
    """
    P = np.asarray(points, dtype=np.float64)
    if P.ndim != 2 or P.shape[0] == 0 or len(views) == 0:
        return 0.05
    center = (P.min(axis=0) + P.max(axis=0)) / 2.0
    Q = P - center
    aspect = float(rw) / max(1.0, float(rh))
    need = 0.0
    for view in views:
        yaw, pitch = np.radians(view_angle(view))
        off = np.array([np.sin(yaw) * np.cos(pitch),
                        np.cos(yaw) * np.cos(pitch),
                        np.sin(pitch)], dtype=np.float64)
        up_hint = np.array([0.0, 0.0, 1.0], dtype=np.float64)
        if abs(float(np.dot(off, up_hint))) > 0.99:
            up_hint = np.array([0.0, 1.0, 0.0], dtype=np.float64)
        right = np.cross(off, up_hint)
        right /= max(1e-9, float(np.linalg.norm(right)))
        up = np.cross(right, off)
        up /= max(1e-9, float(np.linalg.norm(up)))
        u = Q @ right
        v = Q @ up
        need = max(need, float(v.max() - v.min()), float(u.max() - u.min()) / aspect)
    return max(float(margin) * need, 0.05)


def _pts(objs, dg=None):
    """按件全量世界坐标（唯一实现在 shotlib.points_each；`dg` 保留只为旧签名）。"""
    return S.points_each(objs, None)


def _paint_heat(objs, posed, rest, vmax_mm):
    """位移热力：0mm 蓝 → 中段黄 → vmax 红（顶点色，Workbench 直接看）。

    坑：必须用**求值后**的点（`posed`）减 rest。早先拿 `o.data.vertices`（静息坐标）去减，
    两边永远是同一套坐标 → 全图一片蓝 0mm，而标题上写着 114mm（读数与着色打架）。
    """
    for o, p1, p0 in zip(objs, posed, rest):
        me = o.data
        attr = me.color_attributes.get("heat")
        if attr is None:
            attr = me.color_attributes.new(name="heat", type="FLOAT_COLOR", domain="POINT")
        d = np.linalg.norm(np.asarray(p1) - np.asarray(p0), axis=1) * 1000.0
        t = np.clip(d / max(1e-6, vmax_mm), 0, 1)
        # 色标唯一实现在 core/heat_palette.py（图例脚本要 import 同一份，否则图与图例不同源）
        col = heat_palette.heat_color_rgba(t).astype(np.float32)
        attr.data.foreach_set("color", col.ravel())
        me.color_attributes.active_color = attr


# ── 权重归属染色（--weight-bones）────────────────────────────────────────────
# 理由：热力图只会告诉你"哪里被拉长"，回答不了"这块头发到底跟哪根骨"。
# 旧脚本（hair_follow_sweep）是直接把主导骨打成类别的，这里补上同一种取证：
# 一顶点一色，灰色=不在给定骨集里（=仍归 Head 之外的原骨），颜色种类=骨序。
_WCOL = [(0.72, 0.72, 0.74),   # 1 Head / 兜底（浅灰）
         (0.10, 0.72, 0.78),   # 2 青
         (0.86, 0.15, 0.58),   # 3 品红
         (0.95, 0.72, 0.10),   # 4 橙
         (0.35, 0.55, 0.95),   # 5 蓝
         (0.45, 0.80, 0.25),   # 6 绿
         (0.55, 0.30, 0.85),   # 7 紫
         (0.90, 0.45, 0.15)]   # 8 砖红


def _paint_weights(objs, names, eps=1e-4):
    """按「给定骨集内的主导骨」上离散色；不在骨集里的顶点涂灰。返回每色顶点数。"""
    import numpy as np
    colors = {}
    for i, o in enumerate(objs):
        me = o.data
        g2name = {vg.index: vg.name for vg in o.vertex_groups}
        idx = {n: i for i, n in enumerate(names)}
        col = np.zeros((len(me.vertices), 4), dtype=np.float32)
        col[:, 0:3] = _WCOL[0]
        col[:, 3] = 1.0
        for v in me.vertices:
            best, bw = None, eps
            for g in v.groups:
                nm = g2name.get(g.group)
                if nm in idx and g.weight > bw:
                    best, bw = nm, g.weight
            k = idx[best] if best else 0
            col[v.index, 0:3] = _WCOL[min(k, len(_WCOL) - 1)]
            colors[names[k] if best else "(其他骨)"] = colors.get(names[k] if best else "(其他骨)", 0) + 1
        attr = me.color_attributes.get("heat")
        if attr is None:
            attr = me.color_attributes.new(name="heat", type="FLOAT_COLOR", domain="POINT")
        attr.data.foreach_set("color", col.ravel())
        me.color_attributes.active_color = attr
    print("VIEWS  WCOL %s" % "  ".join("%s=%d" % kv for kv in sorted(colors.items(), key=lambda kv: -kv[1])))
    return colors


_CROSS_A = (0.10, 0.72, 0.78)   # 青：跨束测量的 A 侧（被查的那束）
_CROSS_B = (0.72, 0.72, 0.74)   # 浅灰：B 侧
_CROSS_HIT = (0.95, 0.12, 0.12)  # 红：B 的顶点真的落在 A 体内


def _paint_cross(objs, spec):
    """穿插取证染色（--cross-mask "hairB,hairF"）：青=A 侧、灰=B 侧、红=B 真穿透 A 的顶点。

    只看热力图看不出"两束在静止态就已经互穿"，这一层把穿进去的顶点直接标红。
    """
    import numpy as np
    a_pre, b_pre = [x.strip() for x in str(spec).split(",")][:2]
    n_hit, n_a, n_b = 0, 0, 0
    for o in objs:
        r = _penetration(o, a_pre, b_pre)
        if r is None:
            continue
        me = o.data
        col = np.zeros((len(me.vertices), 4), dtype=np.float32)
        col[:, 0:3] = _CROSS_B
        col[:, 3] = 1.0
        for i in r["a"]:
            col[i, 0:3] = _CROSS_A
        for i in r["inside"]:
            col[i, 0:3] = _CROSS_HIT
        n_hit += len(r["inside"])
        n_a += len(r["a"])
        n_b += len(r["b"])
        attr = me.color_attributes.get("heat")
        if attr is None:
            attr = me.color_attributes.new(name="heat", type="FLOAT_COLOR", domain="POINT")
        attr.data.foreach_set("color", col.ravel())
        me.color_attributes.active_color = attr
    print("VIEWS  CROSS %s(%dv) 落在 %s 体内: %d v" % (a_pre, n_a, b_pre, n_hit))
    return n_hit


def _paint_vals(objs, vals, vmax_mm):
    """按「每顶点标量 → 色阶」上色。`vals` 与 `objs` 等长，None 跳过。"""
    import numpy as np
    for o, v in zip(objs, vals):
        me = o.data
        if v is None or len(v) != len(me.vertices):
            continue
        attr = me.color_attributes.get("heat")
        if attr is None:
            attr = me.color_attributes.new(name="heat", type="FLOAT_COLOR", domain="POINT")
        t = np.clip(np.asarray(v) / max(1e-6, vmax_mm), 0, 1)
        col = np.zeros((len(t), 4), dtype=np.float32)
        col[:, 3] = 1.0
        col[:, 0] = np.clip(t * 2, 0, 1)
        col[:, 1] = np.clip(1 - np.abs(t - 0.45) * 2.2, 0, 1)
        col[:, 2] = np.clip(1 - t * 2, 0, 1)
        attr.data.foreach_set("color", col.ravel())
        me.color_attributes.active_color = attr



from core.deform_stretch import edge_topo as _edge_topo, stretch as _stretch  # noqa: E402  （共用度量单源）


def _blend_passes(body_png, bone_png, out_png, bg=(0.96, 0.96, 0.97)):
    """两遍合成的唯一理由：Workbench 的 show_xray/xray_alpha 是**全局**的，
    一开连骨架都变 25% 透明，叠在 25% 的皮上就是「什么都看不见」。
    所以人体一遍（半透、透明底）+ 骨架一遍（不透明、透明底），再按 alpha 合成。
    """
    import numpy as np
    a = bpy.data.images.load(body_png)
    b = bpy.data.images.load(bone_png)
    w, h = a.size
    pa = np.array(a.pixels[:], dtype=np.float32).reshape(h, w, 4)
    pb = np.array(b.pixels[:], dtype=np.float32).reshape(h, w, 4)
    ab = pb[..., 3:4]
    rgb = pb[..., :3] * ab + pa[..., :3] * (1.0 - ab)
    alpha = ab[..., 0] + pa[..., 3] * (1.0 - ab[..., 0])
    bgv = np.array(bg, dtype=np.float32).reshape(1, 1, 3)
    rgb = rgb + bgv * (1.0 - alpha[..., None])
    img = bpy.data.images.new("COMPOSITE", w, h, alpha=False)
    img.pixels = np.concatenate([np.clip(rgb, 0, 1), np.ones((h, w, 1), np.float32)],
                                axis=2).ravel()
    img.filepath_raw = out_png
    img.file_format = "PNG"
    img.save()
    bpy.data.images.remove(a)
    bpy.data.images.remove(b)
    bpy.data.images.remove(img)


def _render_xray_pair(sc, meshes, overlay, body_png, bone_png, out_png,
                      render=None, blend=None):
    """xray 两遍合成渲染：无论渲染/拼图是否抛错，场景可见性、透明底与 xray 开关都要还原。

    旧实现把状态恢复写在顺序代码里：渲染一旦抛错，film_transparent=True / 网格隐藏 /
    show_xray 切换会泄漏到后续格甚至同一进程后续阶段（flow 里 views 与其它工具同进程）。
    """
    render = render or (lambda **kw: bpy.ops.render.render(**kw))
    blend = blend or _blend_passes
    film0 = sc.render.film_transparent
    xray0 = sc.display.shading.show_xray
    ovs = [ob for _, ob in list(overlay[0]) + list(overlay[1])]
    mesh_hide = [(m, m.hide_render) for m in meshes]
    ov_hide = [(ob, ob.hide_render) for ob in ovs]
    try:
        sc.render.film_transparent = True
        for m in meshes:
            m.hide_render = False
        for ob in ovs:
            ob.hide_render = True
        sc.display.shading.show_xray = True
        sc.render.filepath = body_png
        render(write_still=True)
        for m in meshes:
            m.hide_render = True
        for ob in ovs:
            ob.hide_render = False
        sc.display.shading.show_xray = False   # 骨架必须不透明，否则等于没画
        sc.render.filepath = bone_png
        render(write_still=True)
        blend(body_png, bone_png, out_png)
    finally:
        sc.render.film_transparent = film0
        sc.display.shading.show_xray = xray0
        for m, v in mesh_hide:
            m.hide_render = v
        for ob, v in ov_hide:
            ob.hide_render = v


def _bone_overlay(arm, names, radius_mm=None, joint_mm=None):
    """把指定骨画成「棍 + 关节球」，作为渲染里的骨架参照。

    为什么要有（2026-12-06）：只按权重切出局部皮，判断就脱离了骨架——看不到这块皮
    是否裹着骨轴、肩点对不对。Workbench 不渲染 armature，只能程序化造假几何。
    正交相机的关键技巧：**沿视线把骨往前推 50mm**，屏幕位置一字不差（正交无视景深），
    但骨架会画在皮肤前面，等于 x-ray 叠图。
    """
    # 尺寸按身高定：1m 高的件用 6mm 棍、13mm 球；写死 3.5mm 在 1m 模型上等于一根头发。
    h = max((arm.dimensions.z, 1e-3))
    radius_mm = radius_mm if radius_mm is not None else max(6.0, h * 8.0)
    joint_mm = joint_mm if joint_mm is not None else radius_mm * 2.2
    rgb = (0.05, 0.95, 0.85)   # 青绿：和热力的 蓝→黄→红 拉开，不抢读数
    sticks, joints = [], []
    # 这份 rig 有一批「跨半身」的废骨（实测 6 件全中：shoulder 0.74~0.78H、
    # breast 0.69~0.73H、pelvis 0.54~0.58H），照画就是一团交叉线，把真骨架糊掉。
    # 它们也带权重（G4 里 breast.R 占 7.2%），所以只跳过显示、不删骨。
    suspect = []
    for name in list(names):
        b = arm.data.bones.get(name)
        if b is None:
            continue
        if h > 0 and b.length / h > SUSPECT_BONE_SHARE:
            suspect.append((name, b.length / h))
            names = [x for x in names if x != name]
        elif b.length < 0.005:
            names = [x for x in names if x != name]
    for name, ratio in suspect:
        print("VIEWS  BONE_SUSPECT %-22s %.2fH（跨半身，不画）" % (name, ratio))
    mat = bpy.data.materials.new("BONE_OVERLAY")
    mat.diffuse_color = rgb + (1.0,)
    for i, name in enumerate(names):
        pb = arm.pose.bones.get(name)
        if pb is None:
            continue
        for kind in ("stick", "joint", "joint"):
            if kind == "stick":
                bpy.ops.mesh.primitive_cylinder_add(vertices=8, radius=radius_mm / 1000.0,
                                                    depth=1.0, location=(0, 0, 0))
            else:
                bpy.ops.mesh.primitive_ico_sphere_add(subdivisions=1, radius=joint_mm / 1000.0,
                                                      location=(0, 0, 0))
            ob = bpy.context.active_object
            ob.name = "BONE_%s_%s_%d" % (kind, name, len(joints) if kind == "joint" else 0)
            ob.data.materials.append(mat)
            ob.color = rgb + (1.0,)
            ca = ob.data.color_attributes.new("heat", "BYTE_COLOR", "CORNER")
            for d in ca.data:
                d.color = rgb + (1.0,)
            (sticks if kind == "stick" else joints).append((name, ob))
    return sticks, joints


def _place_overlay(sticks, joints, arm, push_dir, push=0.05):
    """按当前 pose 摆棍与球；push_dir 为视线方向单位向量（正交下只改遮挡不改位置）。"""
    from mathutils import Matrix, Vector
    for name, ob in sticks:
        pb = arm.pose.bones.get(name)
        if pb is None:
            continue
        h = arm.matrix_world @ pb.head
        t = arm.matrix_world @ pb.tail
        d = t - h
        L = d.length
        if L < 1e-6:
            ob.hide_render = True
            continue
        ob.hide_render = False
        rot = d.to_track_quat("Z", "Y").to_matrix().to_4x4()
        ob.matrix_world = (Matrix.Translation(h + push_dir * push) @ rot
                           @ Matrix.Diagonal((1.0, 1.0, L, 1.0)))
    for i, (name, ob) in enumerate(joints):
        pb = arm.pose.bones.get(name)
        if pb is None:
            continue
        ob.hide_render = False
        p = pb.head if i % 2 == 0 else pb.tail
        ob.matrix_world = Matrix.Translation(arm.matrix_world @ p + push_dir * push)


def _crop_by_bones(meshes, targets, min_w=0.2):
    """按骨权重把单件切出一块「局部网」：目标骨权重≥min_w 的顶点 + 一圈邻接，其余面删掉。

    为什么需要（2026-12-06）：交付件是 1 个 mesh，`--isolate` 按件名隔离无从隔起，
    全身热力图里一条手臂只占画面 1/20。按**权重**切才能在单件资产上做到「只渲这块皮」。
    留一圈邻接是防接缝：只留严格权重顶点会在肩/肘处切出一道硬边，看着像撕裂。
    """
    keep_objs = []
    for m in meshes:
        gidx = {g.name: g.index for g in m.vertex_groups}
        idxs = [gidx[t] for t in targets if t in gidx]
        if not idxs:
            continue
        keep = set()
        for v in m.data.vertices:
            for g in v.groups:
                if g.group in idxs and g.weight >= min_w:
                    keep.add(v.index)
                    break
        if not keep:
            continue
        ring = set(keep)
        for e in m.data.edges:
            a, b = e.vertices
            if a in keep:
                ring.add(b)
            if b in keep:
                ring.add(a)
        keep = ring
        dup = m.copy()
        dup.data = m.data.copy()
        dup.name = m.name + "_ISO"
        bpy.context.scene.collection.objects.link(dup)
        bm = bmesh.new()
        bm.from_mesh(dup.data)
        bm.verts.ensure_lookup_table()
        bad = [f for f in bm.faces if any(v.index not in keep for v in f.verts)]
        if bad:
            bmesh.ops.delete(bm, geom=bad, context="FACES")
        bm.to_mesh(dup.data)
        bm.free()
        dup.data.update()
        m.hide_render = True
        keep_objs.append(dup)
        print("ISO-BONE %s → %d/%d 顶点" % (m.name, len(dup.data.vertices), len(m.data.vertices)))
    return keep_objs


def _isolate(meshes, o):
    """--isolate 件名前缀 / --isolate-bone 骨名（逗号分隔）。两者都留一份原件的 hide_render。"""
    iso = o.get("isolate")
    iso_bones = o.get("isolate-bone")
    if iso:
        prefs = tuple(p.strip() for p in str(iso).split(",") if p.strip())
        keep = [m for m in meshes if m.name.startswith(prefs)]
        if keep:
            for m in meshes:
                m.hide_render = m not in keep
            print("VIEWS  ISOLATE %d/%d 件：%s" % (len(keep), len(meshes),
                                          ", ".join(m.name for m in keep[:6])))
            return keep
        print("WARN --isolate %s 没匹配到件" % iso, file=sys.stderr)
    if iso_bones:
        targets = [b.strip() for b in str(iso_bones).split(",") if b.strip()]
        keep = _crop_by_bones(meshes, targets)
        if keep:
            return keep
        print("WARN --isolate-bone %s 没匹配到权重" % iso_bones, file=sys.stderr)
    return meshes


def _tpose(o, outdir, arm, meshes, rw, rh):
    """真 T 姿出图（原 papers/tpose_shot.py 的唯一实现）：清 basis→全静音→臂链逐根世界对齐→
    Workbench 单色灰→front/side 两视。输出名保持 tpose_<view>.png，像素与原脚本一致。"""
    from mathutils import Vector
    views, bad_views = VC.parse_views(o.get("views", "front,right"), default=("front", "right"))
    if bad_views:
        print("VIEWS 未知视角：%s（支持：%s）" % (", ".join(bad_views), ", ".join(VC.CANONICAL)),
              file=sys.stderr)
        return 2
    S.clear_basis(arm)
    if o.get("nomute", "0") != "1":
        S.mute_all(arm)
    if o.get("noaim", "0") != "1":
        for side, sgn in (("L", 1.0), ("R", -1.0)):
            for b in ("upper_arm.%s" % side, "forearm.%s" % side, "hand.%s" % side):
                S.aim_world(arm, "DEF-" + b, Vector((sgn, 0.0, 0.0)))
    scene = S.setup_workbench(bpy.context.scene, res=(rw, rh), single=(0.62, 0.62, 0.62),
                              shadows=False)
    lo, hi = S.bbox(meshes, per_obj=400)
    cam, cam_data, _ = S.ortho(scene, "Tcam")
    files = []
    for v in views:
        S.fit(cam, cam_data, lo, hi, view=v, mult=1.30, res=(rw, rh), mode="z")
        fp = os.path.join(outdir, "tpose_%s.png" % v)
        S.render(scene, fp)
        print("SHOT", fp)
        files.append(fp)
    man = S.stamp(outdir, files, "bind_views(tpose)", 4, blend=bpy.data.filepath, cam=cam,
                  view=",".join(views), pose="T(清basis+全静音+臂链对齐+CX)", res=(rw, rh),
                  extra={"preset": "tpose", "mute": o.get("nomute", "0") != "1"})
    print("VIEWS  MANIFEST %s" % man)
    return 0


def _sheet_python() -> str:
    """挑一个能 `import PIL` 的解释器来拼表。

    Blender 自带的解释器缺 PIL，直调 `python3` 又可能落到它的 PATH 上——
    12-07 实测拼表 rc=1 且被 runner 的 keep 过滤吞掉，目录里只剩单格没有 sheet。
    """
    import shutil
    cands = [os.environ.get("RIGCHECK_PY")]
    if "python" in os.path.basename(sys.executable):
        cands.append(sys.executable)
    cands += [shutil.which("python3.12"), shutil.which("python3")]
    for c in cands:
        if c and run_capture(py_argv("-c", "import PIL", exe=c)).returncode == 0:
            return c
    return "python3"


def _run_sheet(index, out, tile_w, root, sheet_py):
    """拼联系表：当前解释器有 PIL 时进程内直接调 tools/viewer/sheet.py，避免每次起子进程。

    2026-12 旧注释按当时 Blender 没 PIL 写了「只能系统 python 子进程」；本机 Blender
    5.2.5 自带 Python 3.13 + PIL 13 已实测可用，子进程每次 ~1.5s（含解释器探测
    0.14s + 启动/PIL import）。保留子进程作为无 PIL 环境的兜底，CLI 参数与用量台账
    （sheet.main 内 _record_use）完全不变。
    """
    argv = ["--index", index, "--out", out, "--tile-w", str(tile_w),
            "--caller", "bind_views", "--info-w", "400"]
    try:
        if root not in sys.path:
            sys.path.insert(0, root)
        from core import sheet as _sheet
    except Exception as e:               # 无 PIL / 导入失败 → 老路径子进程
        print("VIEWS  SHEET inproc unavailable（%s: %s），改走子进程"
              % (type(e).__name__, e), file=sys.stderr)
    else:
        try:
            return int(_sheet.main(argv) or 0)
        except SystemExit as e:
            code = e.code
            return int(code) if isinstance(code, int) else (0 if code is None else 1)
        except Exception as e:           # 进程内异常：回退子进程再试，别丢交付表
            print("VIEWS  SHEET inproc failed（%s: %s），回退子进程"
                  % (type(e).__name__, e), file=sys.stderr)
    return run_capture(py_argv(sheet_py, *argv, exe=_sheet_python()), inherit=True).returncode


@dataclass
class ViewOptions:
    outdir: str
    tag: str
    preset: str
    states: list
    views: list
    rw: int
    rh: int
    heat: bool
    thresh: float
    vmax: float
    quiet: bool


@dataclass
class ViewRenderContext:
    """一次出图会话显式上下文：渲染行与收口交付共用，不再从 main locals 猜值。"""
    sc: object
    arm: object
    meshes: list
    outdir: str
    tag: str
    views: list
    o: dict
    heat: bool
    hmode: str
    gate_mm: float
    vmax: float
    topo: object
    rest: list
    wnames: list
    dist: float
    cam: object
    overlay: tuple
    bones_opt: object
    base: dict
    cam_center: object
    cam_data: object


def parse_custom_states(txt):
    """`骨名[=标签]:ax:az,...` 或单轴 `骨名:45Y` → [(state,bone,ax,ay,az)]。"""
    rows = []
    for tok in str(txt).split(","):
        tok = tok.strip()
        if not tok:
            continue
        q = tok.split(":")
        lab = None
        if "=" in q[0]:
            lab, q[0] = q[0].split("=", 1)
        bn = q[0].strip()
        ax = ay = az = 0.0
        if len(q) == 2 and q[1] and q[1][-1] in "XYZxyz":
            v = float(q[1][:-1])
            ax, ay, az = (v, 0.0, 0.0) if q[1][-1] in "Xx" else (
                (0.0, v, 0.0) if q[1][-1] in "Yy" else (0.0, 0.0, v))
        else:
            ax = float(q[1]) if len(q) > 1 and q[1] else 0.0
            az = float(q[2]) if len(q) > 2 and q[2] else 0.0
        rows.append((lab or bn, bn, ax, ay, az))
    return rows


def parse_view_options(o):
    """解析并校验 bind_views 参数；失败打印原提示并返回 (None, 2)。"""
    outdir = o.get("outdir")
    if not outdir:
        print("用法：-- --outdir <目录> [--preset arms|probe|parts] [--views front,side,back]",
              file=sys.stderr)
        return None, 2
    tag = o.get("tag", "views")
    preset = str(o.get("preset", "arms"))
    states = parse_custom_states(o["states"]) if o.get("states") else [
        (a, b, x, 0.0, z) for a, b, x, z in preset_states(preset)]
    if o.get("states"):
        print("VIEWS  STATES 自定义 %d 条" % len(states))
    views, bad_views = VC.parse_views(o.get("views", "front,right,back"),
                                      default=("front", "right", "back"))
    if bad_views:
        print("VIEWS 未知视角：%s（支持：%s）" % (", ".join(bad_views), ", ".join(VC.CANONICAL)),
              file=sys.stderr)
        return None, 2
    default_res = "720x900" if preset == "tpose" else "420x600"
    rw, rh = (int(x) for x in str(o.get("res", default_res)).lower().split("x"))
    return ViewOptions(outdir=outdir, tag=tag, preset=preset, states=states, views=views,
                       rw=rw, rh=rh, heat=bool(o.get("heat")),
                       thresh=float(o.get("heat-thresh", 5)),
                       vmax=float(o.get("heat-max", 0)), quiet="quiet" in o), 0


def prepare_view_targets():
    """选主骨架/绑定网格并归一渲染可见性；失败返回 (None, [], 2)。"""
    objs = list(bpy.data.objects)
    arms = [x for x in objs if x.type == "ARMATURE"]
    if not arms:
        print("NO_ARMATURE")
        return None, [], 2
    arm, meshes = bs.pick_targets(objs)
    if arm is None or not meshes:
        print("NO_MESH_UNDER_ARMATURE")
        return None, [], 2
    unhidden = [m.name for m in meshes if m.hide_render]
    for m in meshes:
        m.hide_render = False
    extra_hidden = []
    bound = set(m.name for m in meshes)
    for ob in bpy.data.objects:
        if ob.type == "MESH" and ob.name not in bound and not ob.hide_render:
            ob.hide_render = True
            extra_hidden.append(ob.name)
    if unhidden or extra_hidden:
        print("VIEWS 可见性修正：唤醒绑定件 %d，隐藏非绑定网格 %d（%s）"
              % (len(unhidden), len(extra_hidden), ", ".join(extra_hidden[:4])))
    return arm, meshes, 0


def configure_view_scene(o, sc, meshes, rw, rh, heat, wnames, cross):
    """配置 Workbench 引擎/背景/胶片色/热力或 xray 显示与对象调色板。"""
    sc.render.engine = "BLENDER_WORKBENCH"
    sc.display.shading.light = "STUDIO"
    sc.display.shading.show_cavity = True
    sc.display.shading.background_type = "VIEWPORT"
    sc.display.shading.background_color = (0.96, 0.96, 0.97)
    sc.render.image_settings.file_format = "PNG"
    sc.render.resolution_x, sc.render.resolution_y = rw, rh
    sc.display.shading.color_type = "VERTEX" if (heat or wnames or cross) else "OBJECT"
    if o.get("xray"):
        sc.display.shading.show_xray = True
        sc.display.shading.xray_alpha = float(o.get("xray-alpha", 0.25))
    if not heat:
        pal = pu.auto_palette([m.name for m in meshes],
                              weights={m.name: len(m.data.vertices) for m in meshes})
        for m in meshes:
            m.color = pal.get(m.name, pu.DEFAULT_RGB)


def aim_view(view, cam, center, cam_data, dist):
    """把正交相机放到 view 对应 yaw/pitch（0°=+Y 正面）。"""
    yaw, pitch = view_angle(view)
    S.place_yaw_pitch(cam, center, cam_data.ortho_scale, yaw, pitch, dist=dist)


def apply_pose_state(arm, base, bones, ax, az, ay=0.0):
    """恢复文件保存姿态，再在目标骨叠增量；返回 (depsgraph, 真正摆到的骨名)。"""
    from mathutils import Matrix
    pose_util.unmute_all()
    for pb in arm.pose.bones:
        pb.matrix_basis = base.get(pb.name, pb.matrix_basis).copy()
    applied = []
    if bones:
        for bn in [b for b in str(bones).split("+") if b]:
            pb = arm.pose.bones.get(bn)
            if pb is None:
                print("WARN 找不到骨 %s" % bn, file=sys.stderr)
                continue
            pose_util.mute(pb)
            m = base.get(bn)
            m = m.copy() if m is not None else pb.matrix_basis.copy()
            m = m @ Matrix.Rotation(math.radians(ax), 4, "X") \
                  @ Matrix.Rotation(math.radians(ay), 4, "Y") \
                  @ Matrix.Rotation(math.radians(az), 4, "Z")
            pb.matrix_basis = m
            applied.append(bn)
    bpy.context.view_layer.update()
    return bpy.context.evaluated_depsgraph_get(), applied


def auto_heat_vmax(states, meshes, arm, base, rest, topo, hmode, gate_mm):
    """--heat-max 0 时先扫全状态峰值并向上取整到量程粒度，返回 (vmax, peak, step)。"""
    peaks = []
    for state, bones, ax, ay, az in states:
        if not bones:
            continue
        dg2, ap2 = apply_pose_state(arm, base, bones, ax, az, ay)
        if not ap2:
            continue
        now2 = _pts(meshes, dg2)
        if hmode == "stretch":
            _, pk, _ = _stretch(topo, now2, gate_mm)
            peaks.append(pk)
        else:
            peaks.append(max(float(np.linalg.norm(a - b, axis=1).max() * 1000.0)
                             for a, b in zip(rest, now2)))
    peak = max(peaks) if peaks else 0.0
    step = 5.0 if hmode == "stretch" else 25.0
    floor = 10.0 if hmode == "stretch" else 25.0
    vmax = max(floor, math.ceil(peak / step) * step)
    print("VIEWS  HEAT_MAX auto %.0fmm（跨状态峰值 %.1f，口径 %s）" % (vmax, peak, hmode))
    return vmax


def render_view_rows(ctx, states):
    """逐状态摆姿/测拉伸/出图；返回 doc rows（打印 TILE 原样）。"""
    sc, arm, meshes, o = ctx.sc, ctx.arm, ctx.meshes, ctx.o
    heat, hmode, vmax, topo = ctx.heat, ctx.hmode, ctx.vmax, ctx.topo
    rest, wnames = ctx.rest, ctx.wnames
    rows = []
    for state, bones, ax, ay, az in states:
        moved = 0
        unmatched = False
        missing_bones = []
        if bones:
            requested = [b for b in str(bones).split("+") if b]
            dg, applied = apply_pose_state(arm, ctx.base, bones, ax, az, ay)
            unmatched = not applied
            missing_bones = [b for b in requested if b not in applied]
            now = _pts(meshes, dg)
            if hmode == "stretch":
                pv, maxmm, over = _stretch(topo, now, ctx.gate_mm)
                moved = over
                if heat and not wnames:
                    _paint_vals(meshes, pv, vmax)
            else:
                dm = [float(np.linalg.norm(a - b, axis=1).max() * 1000.0) for a, b in zip(rest, now)]
                moved = int(sum((np.linalg.norm(a - b, axis=1) * 1000.0 >= 2.0).sum()
                                for a, b in zip(rest, now)))
                maxmm = max(dm) if dm else 0.0
                if heat and not wnames:
                    _paint_heat(meshes, now, rest, vmax)
        else:
            maxmm = 0.0
            if heat:
                if hmode == "stretch":
                    _paint_vals(meshes, [np.zeros(len(m.data.vertices), dtype=np.float32)
                                         for m in meshes], vmax)
                else:
                    _paint_heat(meshes, rest, rest, vmax)
        if unmatched:
            maxmm = None
            read = "骨名不匹配（该 preset 对本骨架不适用）"
        else:
            read = None if not bones else (
                "+%.1f mm · %s 边超线" % (maxmm, format(moved, ",")) if hmode == "stretch"
                else "max %.1f mm · %s v" % (maxmm, format(moved, ",")))
        tiles = {}
        for v in ctx.views:
            aim_view(v, ctx.cam, ctx.cam_center, ctx.cam_data, ctx.dist)
            if ctx.bones_opt:
                from mathutils import Vector
                pd = (Vector((0, 0, 0)) - ctx.cam.location)
                pd = pd.normalized() if pd.length > 1e-9 else Vector((0, 0, 1))
                _place_overlay(ctx.overlay[0], ctx.overlay[1], arm, pd, push=ctx.dist * 0.02)
            path = os.path.join(ctx.outdir, "tiles", "%s_%s_%s.png" % (ctx.tag, state, v))
            if o.get("xray") and ctx.bones_opt:
                body_p = path.replace(".png", "_body.png")
                bone_p = path.replace(".png", "_bone.png")
                _render_xray_pair(sc, meshes, ctx.overlay, body_p, bone_p, path)
            else:
                render_common.render_to(sc, path)
            tiles[v] = path
        rows.append({"state": state, "bone": bones, "deg": ax if bones else None,
                     "az": az if bones else None, "read": read,
                     "unmatched": unmatched, "missing_bones": missing_bones,
                     "max_mm": (None if maxmm is None else round(float(maxmm), 1)),
                     "tiles": tiles})
        print("TILE %-10s %s" % (state, read or "rest"))
    return rows


def finish_view_delivery(doc, ctx, rw, rh, preset, quiet, total):
    """恢复姿态、写抬头信息/索引/汇总表/manifest 并返回最终 rc。"""
    sc, arm, meshes, o = ctx.sc, ctx.arm, ctx.meshes, ctx.o
    base, heat, hmode, vmax, gate_mm = ctx.base, ctx.heat, ctx.hmode, ctx.vmax, ctx.gate_mm
    pose_util.unmute_all()
    for pb in arm.pose.bones:
        pb.matrix_basis = base.get(pb.name, pb.matrix_basis).copy()
    if heat:
        for m in meshes:
            a = m.data.color_attributes.get("heat")
            if a is not None:
                m.data.color_attributes.remove(a)
        sc.display.shading.color_type = "OBJECT"

    n_bone = sum(1 for r in doc["rows"] if r.get("bone"))
    n_unm = sum(1 for r in doc["rows"] if r.get("unmatched"))
    misall = bool(n_bone) and n_unm == n_bone
    if misall:
        print("PRESET_MISMATCH 全部 %d 个姿态一根骨都没匹配上——这张图不能当「全零=绑得好」读，"
              "改用 --states \"骨名:45X\"" % n_bone, file=sys.stderr)
    elif any(r.get("missing_bones") for r in doc["rows"]):
        print("PRESET_PARTIAL 部分状态有骨名缺失（见 index.json 的 missing_bones）：%s"
              % ", ".join(sorted({b for r in doc["rows"] for b in (r.get("missing_bones") or [])})),
              file=sys.stderr)
    rows_mm = [(r.get("max_mm") or 0.0, r.get("state")) for r in doc["rows"] if r.get("bone")]
    worst_mm, worst_state = max(rows_mm) if rows_mm else (0.0, "")
    unit = "伸长" if hmode == "stretch" else "位移"
    try:
        bones_all = list(arm.data.bones)
        rig = {"armatures": 1, "bones": len(bones_all),
               "bones_deform": sum(1 for b in bones_all if b.use_deform),
               "bones_def_named": sum(1 for b in bones_all if b.name.startswith("DEF-")),
               "meshes": len(meshes),
               "meshes_weighted": sum(1 for m in meshes
                                      if getattr(m, "vertex_groups", None) and len(m.vertex_groups)),
               "meshes_armature_mod": sum(1 for m in meshes
                                          if any(md.type == "ARMATURE" for md in m.modifiers))}
    except Exception as e:
        rig = {"error": "%s: %s" % (type(e).__name__, e)}
        print("VIEWS  RIG_UNAVAILABLE %s" % e, file=sys.stderr)
    doc["info"] = {
        "subtitle": doc.get("subtitle") or "%d 状态 × %d 视角 · %d 件" % (
            len(doc["rows"]), len(ctx.views), len(meshes)),
        "meta": SMETA.meta_line(
            asset=os.path.basename(bpy.data.filepath or "blend"),
            key=(("worst %s %.1fmm @ %s" % (unit, worst_mm, worst_state))
                 + (("  gate %.1fmm" % gate_mm) if hmode == "stretch" else ""))
                if worst_state else "",
            sha=SMETA.sha8(bpy.data.filepath) if bpy.data.filepath else "",
            tool="bind_views", rev=BV_REV),
        "rig": rig,
        "extra": "heat 量程 %s mm · 口径 %s" % ((("%.0f" % vmax) if heat else "关"),
                                              hmode if heat else "-"),
    }
    if misall:
        print("VIEWS  META PRESET_MISMATCH（骨名全不匹配，读数无效）bones=%s"
              % rig.get("bones", "-"))
    else:
        print("VIEWS  META worst%s=%.1fmm@%s gate=%.1fmm bones=%s"
              % (unit, worst_mm, worst_state or "-", gate_mm, rig.get("bones", "-")))

    idx = os.path.join(ctx.outdir, "%s_index.json" % ctx.tag)
    write_json(idx, doc, indent=1)
    print("INDEX %s（%d 状态 × %d 视角）" % (idx, len(doc["rows"]), len(ctx.views)))
    sheet_fail = False
    if "no-sheet" not in o:
        sheet = os.path.join(ctx.outdir, "%s_sheet.png" % ctx.tag)
        root = str(TOOL_REPO_ROOT)
        sheet_py = os.path.join(root, "tools/viewer/sheet.py")
        if not os.path.exists(sheet_py):
            sheet_py = os.path.join(HERE, "tools/viewer/sheet.py")
        rc = _run_sheet(idx, sheet, rw, root, sheet_py)
        have = os.path.exists(sheet)
        if not have:
            import glob as _glob
            pages = sorted(_glob.glob(os.path.join(ctx.outdir, "%s_sheet_p*.png" % ctx.tag)))
        else:
            pages = [sheet]
        if rc != 0 or not pages:
            print("WARN tools/viewer/sheet.py index 失败 rc=%d，且无表产物（单格图仍在 %s）" % (rc, ctx.outdir),
                  file=sys.stderr)
            sheet_fail = True
        else:
            print("VIEWS  SHEET %d 页：%s" % (len(pages), ", ".join(os.path.basename(x) for x in pages)))
    files = [s["tiles"][v] for s in doc["rows"] for v in doc["columns"]] if not quiet else []
    man = S.stamp(ctx.outdir, files, "bind_views", 3, blend=bpy.data.filepath, cam=ctx.cam,
                  view=",".join(doc["columns"]), pose="preset:%s" % preset,
                  res=(rw, rh), extra={"heat": heat, "verts": total, "parts": len(meshes)})
    print("VIEWS  MANIFEST %s" % man)
    print("VIEWS %s" % ctx.outdir)
    if misall:
        return 3
    if sheet_fail:
        return 4
    return 0


def main(argv=None) -> int:
    o = parse_kv_argv(argv) if argv is not None else parse_kv_argv()
    opts, rc = parse_view_options(o)
    if rc != 0:
        return rc
    outdir, tag, preset = opts.outdir, opts.tag, opts.preset
    arm, meshes, trc = prepare_view_targets()
    if trc != 0:
        return trc
    if preset == "tpose":
        return _tpose(o, outdir, arm, meshes, opts.rw, opts.rh)
    meshes = _isolate(meshes, o)
    bpy.context.view_layer.update()
    wnames = [n.strip() for n in str(o.get("weight-bones", "")).split(",") if n.strip()]
    cross = str(o.get("cross-mask", "")).strip()
    if cross:
        _paint_cross(meshes, cross)
    elif wnames:
        _paint_weights(meshes, wnames)
    os.makedirs(os.path.join(outdir, "tiles"), exist_ok=True)

    sc = bpy.context.scene
    configure_view_scene(o, sc, meshes, opts.rw, opts.rh, opts.heat, wnames, cross)
    cam, cam_data, _ = S.ortho(sc, "BINDVIEWS")
    cam_data.sensor_fit = "VERTICAL"
    dg = bpy.context.evaluated_depsgraph_get()
    rest = _pts(meshes, dg)
    base = {pb.name: pb.matrix_basis.copy() for pb in arm.pose.bones}
    P = np.vstack(rest)
    lo, hi = P.min(0), P.max(0)
    center = (lo + hi) / 2.0
    margin = float(o.get("margin", 1.18))
    cam_data.ortho_scale = view_framing_span(P, opts.views, opts.rw, opts.rh, margin)
    dist = max(float(max(hi - lo)) * 3.0, float(cam_data.ortho_scale) * 3.0)
    hmode = str(o.get("heat-mode", "stretch") or "stretch")
    H_m = float(hi[2] - lo[2])
    gate_mm = float(o.get("gate-mm", 0) or 0) or 9.0 * max(1e-6, H_m)
    topo = _edge_topo(meshes, rest) if hmode == "stretch" else None
    print("VIEWS  METRIC %s gate=%.2fmm H=%.3fm" % (hmode, gate_mm, H_m))

    bones_opt = o.get("bones")
    overlay = ([], [])
    if bones_opt:
        if str(bones_opt).strip() == "all":
            names = [b.name for b in arm.data.bones if b.name.startswith("DEF-")]
        else:
            names = [b.strip() for b in str(bones_opt).split(",") if b.strip()]
        overlay = _bone_overlay(arm, names)
        print("VIEWS  BONES overlay %d 根" % (len(overlay[0])))

    total = sum(len(m.data.vertices) for m in meshes)
    doc = {"title": "%s · %s" % (os.path.basename(bpy.data.filepath or "blend"), preset),
           "columns": opts.views, "rows": [], "heat": opts.heat, "res": [opts.rw, opts.rh],
           "verts": total, "parts": len(meshes)}
    vmax = opts.vmax
    if opts.heat and vmax <= 0:
        vmax = auto_heat_vmax(opts.states, meshes, arm, base, rest, topo, hmode, gate_mm)
    apply_pose_state(arm, base, None, 0, 0)
    if opts.heat:
        doc["subtitle"] = ("伸长 0–%.0f mm · 蓝→红（超量程截顶，gate %.1fmm）" % (vmax, gate_mm)
                           if hmode == "stretch" else
                           "位移 0–%.0f mm · 蓝→红（杠杆臂，非缺陷读数）" % vmax)

    ctx = ViewRenderContext(sc=sc, arm=arm, meshes=meshes, outdir=outdir, tag=tag,
                            views=opts.views, o=o, heat=opts.heat, hmode=hmode,
                            gate_mm=gate_mm, vmax=vmax, topo=topo, rest=rest, wnames=wnames,
                            dist=dist, cam=cam, overlay=overlay, bones_opt=bones_opt, base=base,
                            cam_center=center, cam_data=cam_data)
    doc["rows"] = render_view_rows(ctx, opts.states)
    return finish_view_delivery(doc, ctx, opts.rw, opts.rh, preset, opts.quiet, total)


if __name__ == "__main__":
    ensure_utf8_stdio()
    sys.exit(main())
