"""limb_probe.py — 单个肢体件特写探针：只动这根骨、只框这条腿、出「静息 | 摆后 | 差异」三联图

    blender -b asset.blend -P limb_probe.py -- --bone foot.L [--deg 35] [--axis X]
        [--pair 0] [--outdir _rigcheck/reports] [--tag footL] [--res 700] [--pad 1.35]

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
FOCUS = {
    "foot": ("foot", "toe", "ankle", "heel"),
    "toe": ("toe", "foot"),
    "ankle": ("ankle", "foot", "toe"),
    "shin": ("shin", "calf", "foot", "toe"),
    "calf": ("shin", "calf", "foot", "toe"),
}


def side_of(name):
    """DEF-shin.L.001 也算 L：先看 .L./.R. 中段，再看结尾"""
    for s in (".L.", ".R.", "_L.", "_R."):
        if s in name:
            return "L" if s.startswith((".L", "_L")) else "R"
    for s in (".L", ".R", "_L", "_R"):
        if name.endswith(s):
            return s[-1].upper()
    return None


def bare(name):
    """去掉 DEF-/ORG-/MCH- 前缀与 _fk/_ik/.L 尾巴，只留词干"""
    n = name.lower()
    for pre in ("def-", "org-", "mch-", "vis_"):
        if n.startswith(pre):
            n = n[len(pre):]
    for suf in ("_fk", "_ik", "_def", "_tweak", "_parent"):
        if n.endswith(suf):
            n = n[: -len(suf)]
    return n.split(".")[0]


def split_bone(name):
    for sep in (".", "_"):
        if sep in name:
            head, tail = name.rsplit(sep, 1)
            if tail in ("L", "R", "l", "r"):
                return head, tail
    return name, None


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
    """Rigify IK 模式下 FK 控制骨空转（IK_FK=0），先切 FK"""
    for pb in arm.pose.bones:
        if "IK_FK" in pb.keys() and (side is None or side_of(pb.name) == side):
            if float(pb["IK_FK"]) < 1.0:
                pb["IK_FK"] = 1.0
                print(f"IK_FK {pb.name} 0->1")
            return True
    return False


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


def region_mask(arm, meshes, frame_bones):
    """每网格「顶点是否属于本段」（按主导权重骨判）"""
    explicit = {b.name for b in arm.data.bones if b.use_deform}
    want = frame_bones & explicit
    out = {}
    for ob in meshes:
        gi = {g.index: g.name for g in ob.vertex_groups}
        mask = np.zeros(len(ob.data.vertices), dtype=bool)
        for v in ob.data.vertices:
            best, bw = None, -1.0
            for g in v.groups:
                if g.weight > bw:
                    bw, best = g.weight, gi.get(g.group)
            if best in want:
                mask[v.index] = True
        out[ob.name] = mask
    return out


def heat(t):
    stops = np.array([[0.15, 0.35, 0.95], [0.10, 0.80, 0.85], [0.98, 0.85, 0.10], [0.95, 0.15, 0.10]])
    idx = np.clip(t, 0, 1) * (len(stops) - 1)
    i0 = np.clip(np.floor(idx).astype(int), 0, len(stops) - 2)
    f = (idx - i0)[:, None]
    return stops[i0] * (1 - f) + stops[i0 + 1] * f


def project(pts, center, horiz, up, scale, res):
    d = pts - np.asarray(center)
    u = d @ np.asarray(horiz) / scale + 0.5
    v = d @ np.asarray(up) / scale + 0.5
    ok = (u >= 0) & (u <= 1) & (v >= 0) & (v <= 1)
    return u * (res - 1), v * (res - 1), ok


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


def main():
    o = opts()
    bone_in = o.get("bone")
    if not bone_in:
        print("USAGE --bone foot.L [--deg 35] [--axis X]")
        return 2
    deg = float(o.get("deg", 35))
    axis = AXIS.get(str(o.get("axis", "X")).upper(), 0)
    res = int(o.get("res", 700))
    pad = float(o.get("pad", 1.35))
    outdir = o.get("outdir", "_rigcheck/reports")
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
    pair = o.get("pair", "1") not in ("0", "", "false", "no")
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
    sel = region_mask(arm, meshes, frame_bones)
    n_sel = int(sum(int(m.sum()) for m in sel.values()))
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

    print(f"DISP max={maxd * 1000:.2f}mm mean={mean_d * 1000:.2f}mm 动过的顶点={moved_verts}/{n_sel}")
    if contam:
        print("CONTAM 本腿之外的骨被带动: " + ", ".join(f"{k}+{v:.1f}mm" for k, v in contam.items()))
    if maxd < 0.001:
        print("NO_EFFECT 控制骨与形变骨都空转：先查 bone_extent 领地")
        return 3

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
        cam.rotation_euler = (Vector(center) - cam.location).to_track_quat("-Z", "Y").to_euler()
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

    # ---- 差异图：三角重心采样填充，蓝→红 ----
    BARY = np.array([(i / 4.0, j / 4.0, (4 - i - j) / 4.0)
                     for i in range(5) for j in range(5 - i)])
    tmax = max(maxd, 1e-9)
    diffs = {}
    for v, d in views.items():
        up = np.array([0.0, 0.0, 1.0])
        horiz = np.array([-d[1], d[0], 0.0])
        if np.linalg.norm(horiz) < 1e-6:
            horiz = right
        # 底图直接用静息渲染：剪影是真阴影，不再靠重心采样点描（密网格上会成铅笔稿）
        base = load_png(os.path.join(outdir, f"{tag}_rest_{v}.png"), res)
        lum = base[..., :3].mean(axis=2)
        canvas = np.zeros((res, res, 4), dtype=np.float32)
        canvas[..., :3] = np.dstack([lum * 0.45] * 3)   # 压暗的静息形体
        canvas[..., 3] = 1.0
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
            dk = dv[ik].mean(axis=1)
            hot = dk > 0.0005
            if not hot.any():
                continue
            cols = heat(dk[hot] / tmax)
            for b in BARY:
                pts_b = Tk[hot, 0] * b[0] + Tk[hot, 1] * b[1] + Tk[hot, 2] * b[2]
                x, y, ok = project(pts_b, center, horiz, up, scale, res)
                # 热色与底图亮度混一点，保留体积感（纯平涂会像贴纸）
                lum_here = np.interp(y[ok], np.arange(res), np.arange(res) * 0)  # 占位，下面用采样亮度
                splat(canvas, x[ok], y[ok], cols[ok] * 0.88 + 0.12 * 0.30, radius=3)
        lit = int((canvas[..., :3].max(axis=2) > 0.55).sum())
        print(f"DIFF {v} 热区={lit}px")
        save_png(canvas, os.path.join(outdir, f"{tag}_diff_{v}.png"))
        diffs[v] = canvas

    for v in views:
        a = load_png(os.path.join(outdir, f"{tag}_rest_{v}.png"), res)
        b = load_png(os.path.join(outdir, f"{tag}_pose_{v}.png"), res)
        gap = np.ones((res, 6, 4), np.float32)
        save_png(np.concatenate([a, gap, b, gap, diffs[v]], axis=1),
                 os.path.join(outdir, f"{tag}_panel_{v}.png"))

    out = {
        "bone": bone, "mode": mode, "sides": sides, "axis": "XYZ"[axis], "deg": deg,
        "region_verts": n_sel, "max_disp_mm": round(maxd * 1000, 2),
        "mean_disp_mm": round(mean_d * 1000, 2), "moved_verts": moved_verts,
        "contaminated_bones": contam,
        "panel": [os.path.join(outdir, f"{tag}_panel_{v}.png") for v in views],
    }
    jp = os.path.join(outdir, f"{tag}.json")
    with open(jp, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
    print(f"JSON {jp}")
    print("判词:", "LIMB_CONTAM" if contam else "LIMB_OK")
    return 1 if contam else 0


if __name__ == "__main__":
    sys.exit(main())
