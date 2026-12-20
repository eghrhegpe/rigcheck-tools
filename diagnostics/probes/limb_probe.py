"""diagnostics/probes/limb_probe.py — 单个肢体件特写探针：只动这根骨、只框这条腿、出「静息 | 摆后 | 差异」三联图

    blender -b asset.blend -P diagnostics/probes/limb_probe.py -- --bone foot.L [--deg 35] [--axis X]
        [--pair 0] [--outdir _rigcheck/reports] [--tag footL] [--res 1024] [--pad 1.35]

为什么要有它（2026-12-05）：仓里所有渲图工具（pose_render / hilite_render / view_compare /
run.py shots）都按**全模型包围盒**取景，于是「正在绑脚」时看到的是全身缩略图，脚占 30 像素；
hilite_render 的高亮骨还写死成 hand./thigh.。用户原话：「明明在绑定脚，他连发全身，模型自己
都不知道腿的情况」「出图也没有高亮差异的双腿」。

一条命令回答四件事：
  1) 只动一根：清姿态后仅在该骨写欧拉角；
  2) 空转检测：控制骨转不动（Rigify IK 时 FK 空转、DEF 被 COPY_TRANSFORMS 覆盖）自动判定，
     改到形变骨上直摆（临时静音该骨约束）——避免「转了 35° 其实 0.05mm」的假通过；
  3) 只框这块：按目标骨的段（foot/toe、shin、thigh）取该段顶点包围盒，默认左右腿同框同标尺；
  4) 差异高亮：顶点位移按三角重心采样涂色，叠在静息剪影上，一眼看出哪一段真被带动。

只渲不判（docs/110）：不进闸门、不写 asset.json。输出 `<tag>_{rest,pose,diff,panel}_<view>.png`
与 `<tag>.json`。
"""
from __future__ import annotations
# path bootstrap: repo root + script dir (moved into diagnostics/probes)
import os as _rc_os, sys as _rc_sys  # noqa: E402
_rc_ROOT = _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__))))
for _rc_p in (_rc_ROOT, _rc_os.path.dirname(_rc_os.path.abspath(__file__))):
    if _rc_p not in _rc_sys.path:
        _rc_sys.path.insert(0, _rc_p)

import json
import math
import os
import sys

import bpy
import numpy as np
from mathutils import Vector

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from proc_io import write_json  # noqa: E402
from paths_hash import reports_root  # noqa: E402  报告根唯一事实源
from core.weight import group_name_map  # noqa: E402
from core.view_cam import aim_at  # noqa: E402
from rigcheck_util import parse_kv_argv as opts  # noqa: E402
from riglib import (  # noqa: E402
    clear_pose, fk_mode, mesh_children, pick_armature, sample_world, setup_ortho_camera,
)
from tools.geometry import facing as facing_mod  # noqa: E402
from tools.geometry.limb_geom import (  # noqa: E402  纯函数唯一实现（可裸 python 单测）
    LIMB_STEMS, FOCUS, side_of, bare, split_bone, heat, project, bary_grid, frame_scale,
)

AXIS = {"X": 0, "Y": 1, "Z": 2}








def limb_bones(arm, side):
    out = set()
    for b in arm.data.bones:
        if side is None or side_of(b.name) == side:
            if any(bare(b.name).startswith(st) for st in LIMB_STEMS):
                out.add(b.name)
    return out


def resolve_bone(arm, name):
    """名字 → 可摆的骨。Rigify 里同名骨常不存在，DEF-* 又被约束覆盖，先给候选。"""
    stem, side = split_bone(name)
    stem = bare(stem)
    cands = [name, f"DEF-{name}", f"ORG-{name}"]
    if side:
        cands += [f"{stem}_fk.{side}", f"{stem}.fk.{side}", f"{stem}_ik.{side}"]
    hit = [c for c in cands if c in arm.pose.bones]
    if not hit:
        return None, cands
    for c in hit:
        if not arm.pose.bones[c].constraints and not c.startswith(("DEF-", "ORG-", "MCH-")):
            return c, hit
    return hit[0], hit


def def_of(arm, name):
    """控制骨 → 形变骨（foot_fk.L → DEF-foot.L）"""
    stem, side = split_bone(name)
    stem = bare(stem)
    cands = [f"DEF-{stem}.{side}", f"DEF-{stem}"] if side else [f"DEF-{stem}"]
    for c in cands:
        if c in arm.pose.bones:
            return c
    return None


def enable_fk(arm, side):
    """Rigify IK 模式下 FK 控制骨空转（IK_FK=0），先切 FK。

    实现收敛到 `riglib.fk_mode`：旧版本只设中第一根骨就 return，而且不补第二次求值，
    侧别一多（L/R 同开）或骨序变化就会只切一半，量出来的位移随场景而变。
    """
    n = fk_mode(arm, side)
    if n:
        print(f"IK_FK 切 FK：{n} 根（side={side or '全部'}）")
    return n > 0


def raw_pose(arm, name, axis, deg):
    """绕开约束直接在形变骨上摆：临时静音该骨全部约束 = 纯 LBS 权重响应"""
    pb = arm.pose.bones.get(name)
    if pb is None:
        return None
    muted = []
    for c in pb.constraints:
        if not c.mute:
            c.mute = True
            muted.append(c.name)
    pb.rotation_mode = "XYZ"
    pb.rotation_euler[axis] = math.radians(deg)
    bpy.context.view_layer.update()
    return muted


def bone_matrices(arm):
    return {pb.name: pb.matrix.copy() for pb in arm.pose.bones}


def moved_bones(m0, arm, tol_mm=0.5):
    out = {}
    for name, m in m0.items():
        pb = arm.pose.bones.get(name)
        if pb is None:
            continue
        d = (pb.matrix.translation - m.translation).length * 1000.0
        if d > tol_mm:
            out[name] = round(float(d), 3)
    return out


REGION_W = 0.25     # 「在这段上」的最低权重：只看主导骨会漏掉多段骨的最后一段


def region_mask(arm, meshes, frame_bones, stats=None):
    """每网格「顶点是否属于本段」。

    R45-F1（2026-12-06，丛雨件实测）：原来只认**主导骨**。Rigify 的多段 DEF 链里，
    脚踝/鞋面的主导骨常是 `DEF-shin.L.001`（0.53），`DEF-foot.L` 只有 0.39——
    于是整块脚被排除在「foot 段」之外：选区只剩趾尖 391 点，转 30° 量到 3.41mm，
    还判 LIMB_OK（假通过）。现在取并集：主导骨在本段 **或** 本段任一骨权 ≥ REGION_W。
    """
    explicit = {b.name for b in arm.data.bones if b.use_deform}
    want = frame_bones & explicit
    out = {}
    for ob in meshes:
        gi = group_name_map(ob)
        mask = np.zeros(len(ob.data.vertices), dtype=bool)
        dom_only = 0
        for v in ob.data.vertices:
            best, bw = None, -1.0
            hit = False
            for g in v.groups:
                nm = gi.get(g.group)
                if g.weight > bw:
                    bw, best = g.weight, nm
                if nm in want and g.weight >= REGION_W:
                    hit = True
            if best in want:
                dom_only += 1
                hit = True
            if hit:
                mask[v.index] = True
        if stats is not None:
            stats[ob.name] = dom_only
        out[ob.name] = mask
    return out






def splat(img, x, y, col, radius=1):
    h, w = img.shape[:2]
    xi = np.clip(np.round(x).astype(np.int64), 0, w - 1)
    yi = np.clip(np.round(y).astype(np.int64), 0, h - 1)
    for dx in range(-radius, radius + 1):
        for dy in range(-radius, radius + 1):
            img[np.clip(yi + dy, 0, h - 1), np.clip(xi + dx, 0, w - 1), :3] = col[:, :3]


def load_png(path, res):
    img = bpy.data.images.load(path, check_existing=False)
    a = np.empty(res * res * 4, dtype=np.float32)
    img.pixels.foreach_get(a)
    bpy.data.images.remove(img)
    return a.reshape(res, res, 4)[::-1]


def save_png(arr, path):
    h, w = arr.shape[:2]
    nm = os.path.basename(path)
    if nm in bpy.data.images:
        bpy.data.images.remove(bpy.data.images[nm])
    img = bpy.data.images.new(nm, width=w, height=h, alpha=False)
    img.pixels.foreach_set(np.ascontiguousarray(arr[::-1], dtype=np.float32).ravel())
    img.filepath_raw = path
    img.file_format = "PNG"
    img.save()
    bpy.data.images.remove(img)
    print(f"SAVE {path}")


def triangles_world(ob, coords):
    me = ob.data
    me.calc_loop_triangles()
    t = np.empty(len(me.loop_triangles) * 3, dtype=np.int64)
    me.loop_triangles.foreach_get("vertices", t)
    idx = t.reshape(-1, 3)
    return coords[idx], idx



def write_vertex_heat(meshes, disp, sel, maxd):
    """把位移写成网格上的顶点色（拓扑级，不投影）：Workbench VERTEX 模式直接渲出来。

    为什么换掉投影法：投影是「在照片上撒色点」，边缘要补洞、要抗锯齿，观感抽象；
    顶点色是**颜色长在网格上**，随形变、随遮挡、随轮廓，跟模型本身一致。
    """
    ok = False
    tmax = max(maxd, 1e-9)
    for ob in meshes:
        me = ob.data
        if "limbheat" in me.color_attributes:
            me.color_attributes.remove(me.color_attributes["limbheat"])
        n = len(me.vertices)
        d = disp.get(ob.name, np.zeros(n))
        cols = heat(np.clip(d / tmax, 0.0, 1.0))
        m = sel.get(ob.name, np.zeros(n, dtype=bool))
        cols[~m] = [0.22, 0.22, 0.24]        # 段外压低成灰，不抢重点
        cols[d < 0.0005] = [0.30, 0.30, 0.32]  # 没动过的也灰掉：蓝色只留给「动得少」而不是「没动」
        rgba = np.concatenate([cols, np.ones((n, 1))], axis=1).astype(np.float32)
        ca = me.color_attributes.new(name="limbheat", type="FLOAT_COLOR", domain="POINT")
        ca.data.foreach_set("color", rgba.ravel())
        me.color_attributes.active_color = ca
        me.color_attributes.render_color_index = 0
        ok = True
    return ok


def main():
    o = opts()
    bone_in = o.get("bone")
    if not bone_in:
        print("USAGE --bone foot.L [--deg 35] [--axis X]")
        return 2
    deg = float(o.get("deg", 35))
    axis = AXIS.get(str(o.get("axis", "X")).upper(), 0)
    res = int(o.get("res", 1024))  # 12-07 统一长边 1024
    pad = float(o.get("pad", 1.35))
    outdir = o.get("outdir", str(reports_root()))
    tag = o.get("tag", bone_in.replace(".", ""))
    os.makedirs(outdir, exist_ok=True)

    arm = pick_armature()
    if arm is None:
        print("NO_ARMATURE_WITH_MESH")
        return 2
    meshes = mesh_children(arm)
    bone, cands = resolve_bone(arm, bone_in)
    if bone is None:
        print(f"NO_BONE {bone_in} 候选={cands}")
        return 2
    if bone != bone_in:
        print(f"RESOLVE {bone_in} -> {bone}")

    side = side_of(bone)
    # 手臂类默认不并左右：T-pose 下两手指尖隔 1.4m，同框就只能全身缩略图
    arm_like = bare(split_bone(bone)[0]) in ("hand", "forearm", "upper_arm", "shoulder")
    pair = o.get("pair", "0" if arm_like else "1") not in ("0", "", "false", "no")
    sides = [side] if side else []
    if pair and side and limb_bones(arm, "R" if side == "L" else "L"):
        sides.append("R" if side == "L" else "L")

    stem0 = bare(split_bone(bone)[0])
    focus = FOCUS.get(stem0)
    frame_bones = set()
    for sd in sides:
        lb = limb_bones(arm, sd)
        frame_bones |= {b for b in lb if any(bare(b).startswith(f) for f in focus)} if focus else lb
    print(f"BONE {bone} sides={sides} focus={focus or '整条腿'} 段骨={len(frame_bones)}")

    clear_pose(arm, keep_mode=True)
    bpy.context.view_layer.update()
    p0 = sample_world(meshes, bpy.context.evaluated_depsgraph_get(), want_edges=False)
    m0 = bone_matrices(arm)
    dom_stats = {}
    sel = region_mask(arm, meshes, frame_bones, stats=dom_stats)
    n_sel = int(sum(int(m.sum()) for m in sel.values()))
    n_dom = sum(dom_stats.values())
    if n_sel > n_dom * 1.05:            # 权重并集比主导骨多出一截：多段骨的典型症状，说清楚
        print(f"REGION 主导骨 {n_dom} → 加权并集 {n_sel} 点"
              f"（本段骨权重≥{REGION_W} 也算，多段 DEF 链的常见情况）")
    if n_sel == 0:
        print("NO_REGION_VERTEX 这段没有主导顶点：先跑 bone_extent 看领地")
        return 2

    def pose(name):
        if "fk" in name.lower():
            enable_fk(arm, side)
        pb = arm.pose.bones[name]
        pb.rotation_mode = "XYZ"
        pb.rotation_euler[axis] = math.radians(deg)
        bpy.context.view_layer.update()
        bpy.context.view_layer.update()  # IK_FK 驱动要再求值一次
        return sample_world(meshes, bpy.context.evaluated_depsgraph_get(), want_edges=False)

    # ---- 摆：控制骨优先，空转就退到形变骨 ----
    p1 = pose(bone)
    trial = max(float(np.linalg.norm(p1[n] - p0[n], axis=1).max()) for n in p0)
    mode = f"ctrl({bone})"
    if trial < 0.001:
        raw = def_of(arm, bone) or bone
        clear_pose(arm, keep_mode=True)
        bpy.context.view_layer.update()
        muted = raw_pose(arm, raw, axis, deg)
        print(f"RAW {bone} 空转({trial * 1000:.2f}mm) → 改在 {raw} 上直摆，静音约束 {muted}")
        bone, mode = raw, f"raw({raw})"
        p1 = sample_world(meshes, bpy.context.evaluated_depsgraph_get(), want_edges=False)
    print(f"MODE {mode}")

    disp = {n: np.linalg.norm(p1[n] - p0[n], axis=1) for n in p0}
    all_d = np.concatenate([disp[n][sel[n]] for n in disp if sel[n].any()])
    maxd = float(all_d.max()) if all_d.size else 0.0
    mean_d = float(all_d.mean()) if all_d.size else 0.0
    moved_verts = int((all_d > 0.0005).sum())

    side_ok = set([bone] + [c.name for c in arm.pose.bones[bone].children_recursive])
    for sd in sides:
        side_ok |= limb_bones(arm, sd)
    moved = moved_bones(m0, arm)
    contam = dict(sorted({k: v for k, v in moved.items() if k not in side_ok}.items(),
                         key=lambda kv: -kv[1])[:8])

    ref_b = arm.data.bones.get(def_of(arm, bone) or bone) or arm.data.bones.get(bone)
    blen_mm = float((ref_b.tail_local - ref_b.head_local).length * 1000.0) if ref_b else 0.0
    ratio = (maxd * 1000.0 / blen_mm) if blen_mm else 1.0
    print(f"DISP max={maxd * 1000:.2f}mm mean={mean_d * 1000:.2f}mm 动过的顶点={moved_verts}/{n_sel}"
          f"（占骨长 {maxd * 1000.0 / blen_mm * 100 if blen_mm else 0:.0f}%）")
    if contam:
        print("CONTAM 本腿之外的骨被带动: " + ", ".join(f"{k}+{v:.1f}mm" for k, v in contam.items()))
    if maxd < 0.001:
        print("NO_EFFECT 控制骨与形变骨都空转：先查 bone_extent 领地")
        return 3
    # 假通过闸：骨长 76mm 的脚转 30°，趾尖理论位移 ≈ 0.5L ≈ 38mm。
    # 旧版只查「>1mm 就认」，3.41mm 也能判 OK——这正是「模型自己不知道腿的情况」。
    static = maxd * 1000.0 < max(3.0, 0.10 * blen_mm)
    verdict = "LIMB_STATIC" if static else ("LIMB_CONTAM" if contam else "LIMB_OK")
    if static:
        print(f"STATIC 位移只有 {maxd * 1000:.2f}mm / 骨长 {blen_mm:.1f}mm = {ratio * 100:.0f}%，"
              f"转 {deg:g}° 应 ≳{min(90.0, deg) / 90 * 100:.0f}%——这段几乎没被带动（或控权重不足）")

    # ---- 视角 ----
    front = np.array([0.0, -1.0, 0.0])
    try:
        info = facing_mod.detect_facing(arm)
        if info.get("ok"):
            f = info["facing_vec"]
            front = np.array([float(f[0]), float(f[1]), 0.0])
            front /= np.linalg.norm(front)
    except Exception as e:
        print("FACING 自动判失败:", e)
    right = np.array([-front[1], front[0], 0.0])
    views = {"front": front, "side": right}

    pts = np.concatenate([np.concatenate([p0[n][sel[n]], p1[n][sel[n]]]) for n in p0 if sel[n].any()])
    center = (pts.min(0) + pts.max(0)) / 2
    ext_u = float((pts @ right).max() - (pts @ right).min())
    ext_v = float(pts[:, 2].max() - pts[:, 2].min())
    scale = max(ext_u, ext_v, 1e-3) * pad
    scene = bpy.context.scene
    cam = setup_ortho_camera(scene, center, scale, res=res)

    def place(d):
        cam.location = Vector(center) + Vector(d) * (scale * 4.0)
        aim_at(cam, center)
        bpy.context.view_layer.update()

    def shoot(path):
        scene.render.filepath = path
        bpy.ops.render.render(write_still=True)

    clear_pose(arm, keep_mode=True)
    bpy.context.view_layer.update()
    for v, d in views.items():
        place(d)
        shoot(os.path.join(outdir, f"{tag}_rest_{v}.png"))
    pose(bone)
    for v, d in views.items():
        place(d)
        shoot(os.path.join(outdir, f"{tag}_pose_{v}.png"))

    # ---- 原生热力图：颜色写在拓扑上，Workbench VERTEX 直接渲 ----
    heat_paths = {}
    if write_vertex_heat(meshes, disp, sel, maxd):
        scene.display.shading.color_type = "VERTEX"
        for v, d in views.items():
            place(d)
            heat_paths[v] = os.path.join(outdir, f"{tag}_heat_{v}.png")
            shoot(heat_paths[v])
        scene.display.shading.color_type = "MATERIAL"
        print(f"HEAT 顶点色写入 {len(meshes)} 个网格，{len(heat_paths)} 个视角")

    # ---- 差异图：三角重心采样填充，蓝→红 ----
    # 超采样光栅化：三角按 1/6 重心网格采样，画在 2× 画布上再降采样——
    # 只撒顶点会成筛子（密网格上像铅笔稿），半径放大又会糊出边。
    BARY = bary_grid(12)   # 91 点/三角：只撒顶点会成筛子
    SS = 1
    tmax = max(maxd, 1e-9)
    diffs = {}
    for v, d in views.items():
        up = np.array([0.0, 0.0, 1.0])
        horiz = np.array([-d[1], d[0], 0.0])
        if np.linalg.norm(horiz) < 1e-6:
            horiz = right
        base = load_png(os.path.join(outdir, f"{tag}_rest_{v}.png"), res)
        lum = base[..., :3].mean(axis=2)

        R = res * SS
        cnt = np.zeros((R, R), dtype=np.float32)
        acc = np.zeros((R, R, 3), dtype=np.float32)
        for ob in meshes:
            m = sel[ob.name]
            if not m.any():
                continue
            T, tidx = triangles_world(ob, p0[ob.name])
            dv = disp[ob.name]
            keep = m[tidx].all(axis=1)
            if not keep.any():
                continue
            Tk, ik = T[keep], tidx[keep]
            cols = heat(dv[ik].mean(axis=1) / tmax)
            for b in BARY:
                pts_b = Tk[:, 0] * b[0] + Tk[:, 1] * b[1] + Tk[:, 2] * b[2]
                x, y, ok = project(pts_b, center, horiz, up, scale, R)
                xi = np.clip(np.round(x[ok]).astype(np.int64), 0, R - 1)
                yi = np.clip(np.round(y[ok]).astype(np.int64), 0, R - 1)
                np.add.at(cnt, (yi, xi), 1.0)
                np.add.at(acc, (yi, xi), cols[ok])
        cntd = cnt.reshape(res, SS, res, SS).sum(axis=(1, 3))
        accd = acc.reshape(res, SS, res, SS, 3).sum(axis=(1, 3))
        # 补洞：采样点落在像素中心之间会留下胡椒点，邻域有 ≥3 个已覆盖的点就填上均值
        for _ in range(2):
            holes = cntd == 0
            if not holes.any():
                break
            nb = np.zeros_like(cntd)
            nbacc = np.zeros_like(accd)
            for dy, dx in ((1, 0), (-1, 0), (0, 1), (0, -1), (1, 1), (-1, -1), (1, -1), (-1, 1)):
                nb += np.roll(np.roll(cntd, dy, 0), dx, 1)
                nbacc += np.roll(np.roll(accd, dy, 0), dx, 1)
            fill = holes & (nb >= 3)
            if not fill.any():
                break
            cntd[fill] = nb[fill]
            accd[fill] = nbacc[fill]

        out = np.dstack([lum * 0.45] * 3).astype(np.float32)
        mask = cntd > 0
        if mask.any():
            avg = accd[mask] / cntd[mask][:, None]
            out[mask] = avg * 0.90 + 0.035  # 热色主导，少量底噪保留体积
        canvas = np.dstack([out, np.ones((res, res), np.float32)])
        print(f"DIFF {v} 热区={int(mask.sum())}px")
        save_png(canvas, os.path.join(outdir, f"{tag}_diff_{v}.png"))
        diffs[v] = canvas

    for v in views:
        a = load_png(os.path.join(outdir, f"{tag}_rest_{v}.png"), res)
        b = load_png(os.path.join(outdir, f"{tag}_pose_{v}.png"), res)
        # 首选顶点色原图（颜色在拓扑上），退回投影热区
        third = load_png(heat_paths[v], res) if v in heat_paths else diffs[v]
        # 12-07 三联面板与 shots 拼图同宽：不插 gap，改成在 1024 边界上压 2px 暗线
        panel = np.concatenate([a, b, third], axis=1)
        for k in (1, 2):
            panel[:, k * res - 1:k * res + 1, :3] = 0.08
        save_png(panel, os.path.join(outdir, f"{tag}_panel_{v}.png"))

    out = {
        "bone": bone, "mode": mode, "sides": sides, "axis": "XYZ"[axis], "deg": deg,
        "region_verts": n_sel, "max_disp_mm": round(maxd * 1000, 2),
        "mean_disp_mm": round(mean_d * 1000, 2), "moved_verts": moved_verts,
        "contaminated_bones": contam,
        "panel": [os.path.join(outdir, f"{tag}_panel_{v}.png") for v in views],
        "heat_mode": "vertex_color" if heat_paths else "projection",
        "bone_len_mm": round(blen_mm, 1), "disp_ratio": round(ratio, 3), "defect": verdict,
    }
    jp = os.path.join(outdir, f"{tag}.json")
    write_json(jp, out, indent=1)
    print(f"JSON {jp}")
    print("判词:", verdict)
    return 4 if static else (1 if contam else 0)


if __name__ == "__main__":
    sys.exit(main())
