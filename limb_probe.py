"""limb_probe.py — 单个肢体件特写探针：只动这根骨、只框这条腿、出「静→动→差异」三联图

    blender -b asset.blend -P limb_probe.py -- --bone foot.L [--deg 35] [--axis X]
        [--pair] [--outdir _rigcheck/reports] [--tag footL] [--res 700] [--pad 1.25]

为什么要有它（2026-12-05）：项目里所有渲图工具（pose_render / hilite_render / view_compare /
run.py shots）都按**全模型包围盒**取景，加一张动作帧。于是「正在绑脚」时看到的是全身缩略图，
脚占 30 像素；hilite_render 的高亮骨还写死成 hand./thigh. 两种。用户原话：
「明明在绑定脚，他连发全身，模型自己都不知道腿的情况」「出图也没有高亮差异的双腿」。

这个脚本一次回答四件事，全部落在同一条命令里：
  1) **只动一根骨**：clear_pose 后仅在目标骨上设 rotation_euler，不做任何别的摆姿；
  2) **非目标骨有没有被带偏**：逐骨比 matrix，列出 chain 之外仍在动的骨（Rigify 的
     COPY_TRANSFORMS / IK 会把 DEF 骨覆盖，导致「动了等于没动」）——这是「最后才知道没禁用
     对非腿的绑定」的机器版；目标骨被覆盖到几乎不动则直接 NO_EFFECT 退 3；
  3) **取景只框这块**：相机中心 = 该侧腿骨主导顶点的包围盒中心，ortho 尺度按这块内容，
     `--pair` 时把左右腿放进同一张（同标尺、可横比）；
  4) **差异高亮**：位移量按点涂色叠在静息剪影上（蓝→红），一眼看出哪一段真被带动。

输出（outdir）：`<tag>_rest_<view>.png`、`<tag>_pose_<view>.png`、`<tag>_panel_<view>.png`
（三联：静息 | 摆后 | 差异），`<tag>.json` 读数。只渲不判，阈值不进闸门（同 docs/110）。
"""
from __future__ import annotations

import json
import math
import os
import sys

import bpy
import numpy as np
from mathutils import Vector

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from rigcheck_util import parse_kv_argv as opts  # noqa: E402
from riglib import (  # noqa: E402
    clear_pose, mesh_children, pick_armature, sample_world, setup_ortho_camera,
)
import facing as facing_mod  # noqa: E402

LIMB_STEMS = ("thigh", "shin", "calf", "foot", "toe", "leg", "ankle", "heel")
AXIS = {"X": 0, "Y": 1, "Z": 2}


def side_of(name):
    for s in (".L", ".R", "_L", "_R", ".l", ".r"):
        if name.endswith(s):
            return s[-1].upper()
    return None


def limb_bones(arm, side):
    """该侧的腿骨名集合（按词干匹配，不硬编码骨架命名体系）"""
    out = set()
    for b in arm.data.bones:
        nm = b.name.lower()
        for pre in ("def-", "org-", "mch-", "vis_"):
            if nm.startswith(pre):
                nm = nm[len(pre):]
        if any(nm.startswith(st) for st in LIMB_STEMS) and (side is None or side_of(b.name) == side):
            out.add(b.name)
    return out


def dominant_map(arm, meshes, chain, sides):
    """每网格「顶点 → 主导骨名」以及属于本次取景的顶点索引"""
    region = {}
    want = set(chain)
    for s in sides:
        want |= limb_bones(arm, s)
    for ob in meshes:
        gi = {g.index: g.name for g in ob.vertex_groups}
        dom = []
        mine = []
        for v in ob.data.vertices:
            best, bw = None, -1.0
            for g in v.groups:
                if g.weight > bw:
                    bw, best = g.weight, gi.get(g.group)
            dom.append(best)
            mine.append(best in want)
        region[ob.name] = (np.array([d or "" for d in dom], dtype=object), np.array(mine, dtype=bool))
    return region



def split_bone(name):
    for sep in (".", "_"):
        if sep in name:
            head, tail = name.rsplit(sep, 1)
            if tail in ("L", "R", "l", "r"):
                return head, tail
    return name, None


FK = ("FK", "fk")


def resolve_bone(arm, name):
    """用户说「脚」给的名字未必是能转动的骨：Rigify 里 DEF-* 被 COPY_TRANSFORMS 覆盖，
    直接转会 NO_EFFECT。这里按 名字 → DEF- → ORG- → <stem>_fk 顺序找，并优先选无约束的控制骨。"""
    stem, side = split_bone(name)
    cands = [name, f"DEF-{name}", f"ORG-{name}", f"MCH-{name}"]
    if side:
        cands += [f"{stem}_fk.{side}", f"{stem}.fk.{side}", f"{stem}_ik.{side}", f"{stem}_def.{side}"]
    hit = [c for c in cands if c in arm.pose.bones]
    if not hit:
        return None, None
    for c in hit:
        if not arm.pose.bones[c].constraints and not c.startswith(("DEF-", "ORG-", "MCH-")):
            return c, hit
    return hit[0], hit



def raw_pose(arm, name, axis, deg):
    """绕开控制骨/约束，直接在形变骨上摆：临时静音该骨全部约束，再写欧拉角。

    为什么要这条：本仓小春绑定件里 ORG-* 同时挂着 FK 与 IK 两条 COPY_TRANSFORMS
    （influence 都是 1.0，没有 IK_FK 切换驱动），控制骨转了 ORG 被最后一条约束覆盖，
    实测「转 foot_fk 35° → 顶点最大位移 0.05mm」，工具报绿、图上什么都没发生。
    要看见皮肤到底怎么跟，只能量 LBS 本身：静音约束 = 纯权重响应。"""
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


def def_of(arm, name):
    """控制骨名 → 对应形变骨名（thigh_fk.L → DEF-thigh.L）"""
    stem, side = split_bone(name)
    for suf in ("_fk", "_ik", "_def", "_tweak"):
        if stem.endswith(suf):
            stem = stem[: -len(suf)]
    for pre in ("DEF-",):
        if side:
            for c in (f"{pre}{stem}.{side}", f"{pre}{stem}.001.{side}"):
                if c in arm.pose.bones:
                    return c
    return None

def enable_fk(arm, side):
    """Rigify IK 模式下转 FK 控制骨 = 空转（IK_FK=0）。摆之前先切 FK，否则读数全 0。"""
    for pb in arm.pose.bones:
        if "IK_FK" in pb.keys() and (side is None or side_of(pb.name) == side):
            if float(pb["IK_FK"]) < 1.0:
                pb["IK_FK"] = 1.0
                print(f"IK_FK {pb.name} 0->1（FK 模式，否则控制骨空转）")
            return True
    return False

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


def to_pixels(pts, center, right, up, scale, res):
    """世界点 → 画布像素（正交）。返回 (px, py, inside)"""
    d = pts - np.asarray(center, dtype=np.float64)
    u = d @ np.asarray(right) / scale + 0.5
    v = d @ np.asarray(up) / scale + 0.5
    return (u * (res - 1)), (v * (res - 1)), ((u >= 0) & (u <= 1) & (v >= 0) & (v <= 1))


def splat(img, x, y, val, radius=1):
    """把一组点涂进 float 图（val: N×3 颜色, N 权重）"""
    h, w = img.shape[:2]
    xi = np.clip(np.round(x).astype(np.int64), 0, w - 1)
    yi = np.clip(np.round(y).astype(np.int64), 0, h - 1)
    for dx in range(-radius, radius + 1):
        for dy in range(-radius, radius + 1):
            xx = np.clip(xi + dx, 0, w - 1)
            yy = np.clip(yi + dy, 0, h - 1)
            img[yy, xx, :3] = val[:, :3]
            img[yy, xx, 3] = 1.0


def heat(t, lo=0.25, hi=1.0):
    """t∈[0,1] → 蓝-青-黄-红"""
    t = np.clip((t - lo) / (hi - lo), 0.0, 1.0) if hi > lo else t
    stops = np.array([[0.15, 0.35, 0.95], [0.1, 0.8, 0.85], [0.98, 0.85, 0.1], [0.95, 0.15, 0.1]])
    idx = t * (len(stops) - 1)
    i0 = np.clip(np.floor(idx).astype(int), 0, len(stops) - 2)
    f = (idx - i0)[:, None]
    return stops[i0] * (1 - f) + stops[i0 + 1] * f


def load_png(path, res):
    img = bpy.data.images.load(path, check_existing=False)
    a = np.empty(res * res * 4, dtype=np.float32)
    img.pixels.foreach_get(a)
    bpy.data.images.remove(img)
    return a.reshape(res, res, 4)[::-1]  # bpy 行序自下而上


def save_png(arr, path):
    h, w = arr.shape[:2]
    name = os.path.basename(path)
    if name in bpy.data.images:
        bpy.data.images.remove(bpy.data.images[name])
    img = bpy.data.images.new(name, width=w, height=h, alpha=False)
    img.pixels.foreach_set(np.ascontiguousarray(arr[::-1], dtype=np.float32).ravel())
    img.filepath_raw = path
    img.file_format = "PNG"
    img.save()
    bpy.data.images.remove(img)
    print(f"SAVE {path}")


def main():
    o = opts()
    bone = o.get("bone") or o.get("bone.L")
    if not bone:
        print("USAGE --bone foot.L [--deg 35] [--axis X] [--pair]")
        return 2
    deg = float(o.get("deg", 35))
    axis = AXIS.get(str(o.get("axis", "X")).upper(), 0)
    res = int(o.get("res", 700))
    pad = float(o.get("pad", 1.25))
    outdir = o.get("outdir", "_rigcheck/reports")
    tag = o.get("tag", bone.replace(".", ""))
    os.makedirs(outdir, exist_ok=True)

    arm = pick_armature()
    if arm is None:
        print("NO_ARMATURE_WITH_MESH")
        return 2
    meshes = mesh_children(arm)
    picked, cands = resolve_bone(arm, bone)
    if picked is None:
        print(f"NO_BONE {bone}（试过 {cands if cands else '无同名/DEF-/ORG-/_fk 候选'}）")
        return 2
    if picked != bone:
        print(f"RESOLVE {bone} -> {picked}（同名骨不存在或被约束覆盖，改在控制骨上摆）")
    bone = picked
    pb = arm.pose.bones[bone]

    chain = [bone] + [c.name for c in pb.children_recursive]
    side = side_of(bone)
    pair = o.get("pair", "1") not in ("0", "", "false", "no")
    sides = [side] if side else []
    if pair and side:
        other = "R" if side == "L" else "L"
        if limb_bones(arm, other):
            sides.append(other)
    print(f"BONE {bone} chain={len(chain)} sides={sides} axis={'XYZ'[axis]} deg={deg}")

    # ---- 静息 ----
    clear_pose(arm, keep_mode=True)
    bpy.context.view_layer.update()
    dg = bpy.context.evaluated_depsgraph_get()
    p0 = sample_world(meshes, dg, want_edges=False)
    m0 = bone_matrices(arm)
    region = dominant_map(arm, meshes, chain, sides)

    sel = {n: region[n][1] for n in region}
    n_sel = int(sum(s.sum() for s in sel.values()))
    if n_sel == 0:
        print("NO_REGION_VERTEX 该侧腿骨没有任何主导顶点：先跑 bone_extent 看领地")
        return 2

    pts0 = np.concatenate([p0[n][sel[n]] for n in p0 if sel[n].any()], axis=0)
    lo, hi = pts0.min(0), pts0.max(0)
    center = (lo + hi) / 2

    # ---- 摆：只动这一根（控制骨优先；空转就退到形变骨直摆，见 raw_pose）----
    def do_pose(name):
        if "fk" in name.lower():
            enable_fk(arm, side)
        p = arm.pose.bones[name]
        p.rotation_mode = "XYZ"
        p.rotation_euler[axis] = math.radians(deg)
        bpy.context.view_layer.update()
        bpy.context.view_layer.update()  # IK_FK 切换后 driver 要再求值一次，否则空转
        return sample_world(meshes, bpy.context.evaluated_depsgraph_get(), want_edges=False)

    trial = do_pose(bone)
    trial_d = max(float(np.linalg.norm(trial[n] - p0[n], axis=1).max()) for n in p0)
    mode = f"ctrl({bone})"
    if trial_d < 1.0:
        raw = def_of(arm, bone) or bone
        clear_pose(arm, keep_mode=True)
        bpy.context.view_layer.update()
        muted = raw_pose(arm, raw, axis, deg)
        print(f"RAW {bone} 空转({trial_d:.2f}mm) → 改在 {raw} 上直接摆，静音约束 {muted}")
        bone, mode = raw, f"raw({raw})"
        chain = [raw] + [c.name for c in arm.pose.bones[raw].children_recursive]
        trial = sample_world(meshes, bpy.context.evaluated_depsgraph_get(), want_edges=False)
    print(f"MODE {mode}")
    p1 = trial

    # 领地：这批骨算「本腿」，动了不算污染
    side_ok = set(chain)
    for sd in sides:
        side_ok |= limb_bones(arm, sd)
    moved = moved_bones(m0, arm)
    contam = {k: v for k, v in moved.items() if k not in side_ok}
    contam = dict(sorted(contam.items(), key=lambda kv: -kv[1])[:8])

    disp = {n: np.linalg.norm(p1[n] - p0[n], axis=1) for n in p0}
    all_d = np.concatenate([disp[n][sel[n]] for n in disp if sel[n].any()])
    maxd = float(all_d.max()) if all_d.size else 0.0
    mean_d = float(all_d.mean()) if all_d.size else 0.0
    moved_verts = int((all_d > 0.0005).sum())  # >0.5mm（单位=米）
    print(f"DISP max={maxd * 1000:.2f}mm mean={mean_d * 1000:.2f}mm verts>0.5mm={moved_verts}/{n_sel}")
    if contam:
        print("CONTAM %d 根本腿之外的骨被带动: " % len(contam) +
              ", ".join(f"{k}+{v:.1f}mm" for k, v in contam.items()))
    if maxd < 0.001:
        print("NO_EFFECT 目标骨旋转不带动任何顶点（控制骨与形变骨都空转）：先查 bone_extent 领地")
        return 3

    # ---- 视角与相机 ----
    front = np.array([0.0, -1.0, 0.0])
    try:
        info = facing_mod.detect_facing(arm)
        if info.get("ok"):
            f = info["facing_vec"]
            front = np.array([float(f[0]), float(f[1]), 0.0])
    except Exception as e:  # 判不出就用 -Y 并如实记下来源
        print("FACING 自动判失败:", e)
    front /= np.linalg.norm(front)
    right = np.array([-front[1], front[0], 0.0])

    scene = bpy.context.scene
    bpy.context.view_layer.update()
    dg = bpy.context.evaluated_depsgraph_get()
    tt0 = sample_world(meshes, dg, want_edges=False)  # 摆好后的点，用于取景（不裁掉摆出去的那截）
    pts1 = np.concatenate([tt0[n][sel[n]] for n in tt0 if sel[n].any()], axis=0)
    allp = np.concatenate([pts0, pts1], axis=0)
    center = (allp.min(0) + allp.max(0)) / 2
    ext_u = float((allp @ right).max() - (allp @ right).min())
    ext_v = float(allp[:, 2].max() - allp[:, 2].min())
    scale = max(ext_u, ext_v, 1e-3) * pad
    cam = setup_ortho_camera(scene, center, scale, res=res)

    views = {"front": front, "side": right}
    panels = {}
    stats = {}

    # 先渲静息两视角
    clear_pose(arm, keep_mode=True)
    bpy.context.view_layer.update()
    for vname, d in views.items():
        cam.location = Vector(center) + Vector(d) * (scale * 4.0)
        cam.rotation_euler = (Vector(center) - cam.location).to_track_quat("-Z", "Y").to_euler()
        bpy.context.view_layer.update()
        scene.render.filepath = os.path.join(outdir, f"{tag}_rest_{vname}.png")
        bpy.ops.render.render(write_still=True)
    # 再摆一次，渲摆后两视角
    pbp = arm.pose.bones[bone]
    pbp.rotation_mode = "XYZ"
    pbp.rotation_euler[axis] = math.radians(deg)
    bpy.context.view_layer.update()
    for vname, d in views.items():
        cam.location = Vector(center) + Vector(d) * (scale * 4.0)
        cam.rotation_euler = (Vector(center) - cam.location).to_track_quat("-Z", "Y").to_euler()
        bpy.context.view_layer.update()
        scene.render.filepath = os.path.join(outdir, f"{tag}_pose_{vname}.png")
        bpy.ops.render.render(write_still=True)

    for vname, d in views.items():
        up = np.array([0.0, 0.0, 1.0])
        horiz = np.array([-d[1], d[0], 0.0])  # 视图内的水平轴（与相机一致）
        if np.linalg.norm(horiz) < 1e-6:
            horiz = right

        # 差异图：位移热力叠在静息剪影上
        canvas = np.zeros((res, res, 4), dtype=np.float32)
        canvas[..., :3] = 0.12
        canvas[..., 3] = 1.0
        # 静息剪影（灰）
        for n in p0:
            m = sel[n]
            if not m.any():
                continue
            x, y, ok = to_pixels(p0[n][m], center, horiz, up, scale, res)
            splat(canvas, x[ok], y[ok], np.tile([0.28, 0.28, 0.30], (int(ok.sum()), 1)), radius=1)
        # 位移热力（只涂真动过的）
        tmax = max(maxd, 1e-6)
        for n in p0:
            m = sel[n]
            if not m.any():
                continue
            dd = disp[n][m]
            keep = dd > 0.5
            if not keep.any():
                continue
            x, y, ok = to_pixels(p0[n][m][keep], center, horiz, up, scale, res)
            k = keep[ok] if ok.shape == keep.shape else keep
            cols = heat(dd[keep][ok] / tmax)
            splat(canvas, x[ok], y[ok], cols, radius=2)
        # 目标骨轴线
        hb0 = m0[bone].translation
        hb1 = arm.pose.bones[bone].matrix.translation
        bx, by, bok = to_pixels(np.array([hb0, hb1]), center, horiz, up, scale, res)
        if bok.any():
            for i in range(len(bx) - 1):
                steps = 40
                xs = np.linspace(bx[i], bx[i + 1], steps)
                ys = np.linspace(by[i], by[i + 1], steps)
                splat(canvas, xs, ys, np.tile([0.1, 1.0, 0.2], (steps, 1)), radius=1)
        save_png(canvas, os.path.join(outdir, f"{tag}_diff_{vname}.png"))
        panels[vname] = canvas

        stats[vname] = {"scale": round(scale, 4), "ext_u": round(ext_u, 4), "ext_v": round(ext_v, 4)}

    # 三联图：rest | pose | diff
    for vname in views:
        a = load_png(os.path.join(outdir, f"{tag}_rest_{vname}.png"), res)
        b = load_png(os.path.join(outdir, f"{tag}_pose_{vname}.png"), res)
        c = panels[vname]
        strip = np.concatenate([a, np.ones((res, 4, 4), np.float32), b,
                                np.ones((res, 4, 4), np.float32), c], axis=1)
        save_png(strip, os.path.join(outdir, f"{tag}_panel_{vname}.png"))

    out = {
        "bone": bone, "chain": chain, "sides": sides, "axis": "XYZ"[axis], "deg": deg,
        "region_verts": n_sel, "max_disp_mm": round(maxd, 3), "mean_disp_mm": round(mean_d, 3),
        "moved_verts_gt_0p5mm": moved_verts,
        "contaminated_bones": contam,
        "views": stats,
        "panel": [os.path.join(outdir, f"{tag}_panel_{v}.png") for v in views],
    }
    jp = os.path.join(outdir, f"{tag}.json")
    with open(jp, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
    print(f"JSON {jp}")
    verdict = "LIMB_CONTAM" if contam else "LIMB_OK"
    print(f"判词: {verdict}")
    return 1 if contam else 0


if __name__ == "__main__":
    sys.exit(main())
