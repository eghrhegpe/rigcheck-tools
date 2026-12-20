# -*- coding: utf-8 -*-
"""silhouette_regress.py — 绑定件与**生成源 OBJ**的截图回归（rest↔A 源、T↔T 源）

    blender -b rig.blend -P papers/silhouette_regress.py -- \
        --obj-a <A 姿源.obj> --obj-t <T 姿源.obj> --out <dir> [--iou 0.95] [--res 720x900]

为什么（docs/1067 §六点十六）：之前"像不像原版"全靠肉眼，没有回归数字。而且**源有两版**：
  `生成源（tripo3d-p2）/动作生成/*.obj`          —— 垂臂（A 姿），拆件重绑就是从它来的 → 对齐 `rest`
  `生成源（tripo3d-p2）/贴图生成（8Kpbr）/*.obj` —— 手臂外展（T 姿），贴图那一版 → 对齐 `T`

四张白模剪影，同一条钉死的相机，源绕自身包围盒中心试 0/90/180/270 自动挑对齐：
  REST_IOU  A 源 ↔ rest  ≥ --iou   绑定不许改 rest 形状（硬不变量）
  T_IOU     T 源 ↔ T      ≥ --iou   摆到 T 后要与 T 源同形（不是"我看着像"）
  SYM_IOU   T 的左右自镜像，相对 T 源自身镜像度（源本身不对称时不许双重标准）
  SCALE     身高比 ≤1.05

口径（2026-12-07 收口）：
- **取景用 rest ∪ T ∪ 两版源 的并集**（shotlib 坑 3），mode="auto" 按宽高换算（坑 6）；
  每张剪影渲完查 `edge_touch`，触边就打印 `CLIP`——先修机位，再谈 IoU 高低。
- 判据全在 `shotlib.regress_fails`（纯函数，`test_shotlib` 用 12-07 芦花实测快照钉住）。
- **没给源就不判**：只出图、`verdict=SKIP`、退 0；再不拿缺省 0 冒充「低于 0.95」。
- **FAIL 退 1**：`postbind_suite` 直接读 rc，不再刮 `VERDICT FAIL` 字符串。

相机/剪影/IoU/取景全在 `shotlib`（唯一实现）；本文件只留"回归判据的接线"。
"""
from __future__ import annotations
import tempfile

import json
import os
import sys

import bpy
import numpy as np
from mathutils import Matrix, Vector

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from rigcheck_util import ensure_utf8_stdio, parse_kv_argv  # noqa: E402
from core import shotlib as S  # noqa: E402

ensure_utf8_stdio()
OPT = parse_kv_argv()
OBJ_A = OPT.get("obj-a")
OBJ_T = OPT.get("obj-t")
OUT = S.outdir(OPT.get("out", os.path.join(tempfile.gettempdir(), "silh")))
RES = OPT.get("res", "720x900")
rw, rh = (int(x) for x in RES.lower().split("x"))
TH_IOU = float(OPT.get("iou", 0.95))
TH_SCALE = float(OPT.get("scale", 1.05))

scene = S.setup_workbench(bpy.context.scene, res=(rw, rh), single=(1, 1, 1),
                          shadows=False, transparent=True, light="FLAT", cavity=False)

arm = S.pick_arm()
skinned = S.skinned(arm) if arm else []
if not skinned:
    print("NO_SKINNED")
    raise SystemExit(1)


def load(path):
    before = set(bpy.data.objects)
    try:
        bpy.ops.wm.obj_import(filepath=path, forward_axis="NEGATIVE_Z", up_axis="Y")
    except TypeError:
        bpy.ops.import_scene.obj(filepath=path)
    got = [o for o in bpy.data.objects if o not in before and o.type == "MESH"]
    for o in got:
        o.hide_render = True
    print("SRC_IMPORT %-42s %d 件" % (os.path.basename(path), len(got)))
    return got


def pose_t():
    """真 T：全静音后逐根把骨的世界 Y 轴指到 ±X（上臂→前臂→手，每根落地再算下一根）。"""
    if arm is None:
        return
    S.mute_all(arm)
    for side, sg in (("L", 1.0), ("R", -1.0)):
        for n in ("upper_arm.%s", "forearm.%s", "hand.%s"):
            S.aim_world(arm, "DEF-" + n % side, Vector((sg, 0.0, 0.0)))


def to_rest():
    S.clear_basis(arm)
    S.unmute_all(arm)


cam, cam_data, _ = S.ortho(scene, "RCcam")

# 机位：rest ∪ T ∪ 两版源（坑 3）。T 只是临时摆一下量包围盒，随后立刻复位。
p_rest = S.points(skinned)
src_a = load(OBJ_A) if OBJ_A else []
src_t = load(OBJ_T) if OBJ_T else []
pose_t()
bpy.context.view_layer.update()
p_t = S.points(skinned)
to_rest()
clouds = [p for p in [p_rest, p_t] if len(p)]
allp = np.vstack(clouds)
lo = Vector((float(allp[:, 0].min()), 0.0, float(allp[:, 2].min())))
hi = Vector((float(allp[:, 0].max()), 0.0, float(allp[:, 2].max())))
# 源会被转到 0/90/180/270，横宽可能换成纵深：按绕中心 max(dx, dy) 的**旋转安全宽**预留，
# 否则 T 源转 90° 后比初始朝向宽一倍，剪影直接触边（IoU 假低）。
for src in (src_a, src_t):
    if not src:
        continue
    sp = S.points(src)
    cx = float((sp[:, 0].min() + sp[:, 0].max()) / 2.0)
    half = float(max(sp[:, 0].max() - sp[:, 0].min(), sp[:, 1].max() - sp[:, 1].min()) / 2.0)
    lo.x = min(lo.x, cx - half)
    hi.x = max(hi.x, cx + half)
    lo.z = min(lo.z, float(sp[:, 2].min()))
    hi.z = max(hi.z, float(sp[:, 2].max()))
S.fit(cam, cam_data, lo, hi, view="front", mult=1.35, res=(rw, rh), mode="auto")
print("FRAME span=(%.3f, %.3f) 源=%s" % (float(hi.x - lo.x), float(hi.z - lo.z),
                                      "/".join(n for n, s in (("A", src_a), ("T", src_t)) if s) or "无"))


def shot(name, objs):
    m, fp = S.shot_mask(scene, os.path.join(OUT, name + ".png"), keep=objs)
    hit = S.edge_touch(m)
    if hit:
        print("CLIP %-6s %4d px（取景裁了，IoU 会假低——先修机位）" % (name, hit))
    return m, fp


def align(src_objs, ref_mask, tag):
    """绕 Z 四向搜索，取与参考剪影 IoU 最高的一档；返回 (iou, deg, mask, 源身高)。"""
    init = {o.name: o.matrix_world.copy() for o in src_objs}
    # 必须绕**自己的包围盒中心**转：绕世界原点转，模型会跟着公转出画（坑 5）
    hp = S.points(src_objs)
    ctr = Vector(((hp[:, 0].min() + hp[:, 0].max()) / 2.0, 0.0,
                  (hp[:, 2].min() + hp[:, 2].max()) / 2.0))
    best = (-1.0, 0, None)
    for o in src_objs:
        o.hide_render = False
    for deg in (0, 90, 180, 270):
        for o in src_objs:
            o.matrix_world = (Matrix.Translation(ctr)
                              @ Matrix.Rotation(np.radians(deg), 4, "Z")
                              @ Matrix.Translation(-ctr) @ init[o.name])
        bpy.context.view_layer.update()
        m, _ = shot("%s_rot%d" % (tag, deg), src_objs)
        v = S.iou(m, ref_mask)
        print("ALIGN %-2s rot=%3d°  iou=%.4f" % (tag, deg, v))
        # 差不到 0.002 视为打平，取**小角度**：90/270 只差方向、IoU 常年咬在千分位，
        # 谁赢决定镜像度读数（选 270 时 sym_src_t 会好看 0.08），不能让它随机翻。
        if v > best[0] + 0.002:
            best = (v, deg, m)
    for o in src_objs:
        o.matrix_world = (Matrix.Translation(ctr)
                          @ Matrix.Rotation(np.radians(best[1]), 4, "Z")
                          @ Matrix.Translation(-ctr) @ init[o.name])
    bpy.context.view_layer.update()
    h = S.points(src_objs)
    hz = float(h[:, 2].max() - h[:, 2].min()) if len(h) else 0.0
    return best[0], best[1], best[2], hz


to_rest()                                 # rest 前先清 basis，否则看到的是存盘里那套姿势
z0, z1 = float(p_rest[:, 2].min()), float(p_rest[:, 2].max())
mask_rest, f_rest = shot("rest", skinned)

# 毫米/像素：用已知世界身高 / rest 剪影像素高标定（Ortho 下两者线性；裁边已被 edge_touch 拦）
_rb = np.where(mask_rest.any(axis=1))[0]
_hpx = int(_rb.max() - _rb.min() + 1) if len(_rb) else 0
MMPX = (z1 - z0) * 1000.0 / _hpx if _hpx else 0.0          # **毫米/像素**，不是米
print("SCALE %.3f mm/px（身高 %.1fmm / %dpx）" % (MMPX, (z1 - z0) * 1000.0, _hpx))


def geom(ref_mask, cand_mask, tag):
    """几何差落盘：mm²/壳数/位置 + 红蓝叠图；只报数，不判好坏。"""
    g = S.geom_diff(ref_mask, cand_mask, max(MMPX, 1e-9), top_n=3)
    png = os.path.join(OUT, "geom_%s.png" % tag)
    S.save_rgb(S.overlay_diff(ref_mask, cand_mask), png)
    g["overlay"] = png
    top = g["components"][0] if g["components"] else None
    print("GEOM %-4s diff=%.1f mm² ratio=%.3f comps=%d%s" % (
        tag, g["diff_mm2"], g["ratio"], g["components_n"],
        (" top=%.0f×%.0fmm @(%+.0f,%+.0f)mm" % (top["size_mm"][0], top["size_mm"][1],
                                              top["center_mm"][0], top["center_mm"][1])) if top else ""))
    return g

res = {"tool_rev": 3, "files": {"rest": f_rest}, "threshold": TH_IOU}
if src_a:
    v, deg, m, hz = align(src_a, mask_rest, "A")
    res.update({"rest_iou": round(v, 4), "rest_src_rot": deg,
                "rest_scale": round(hz / max(1e-6, z1 - z0), 3),
                "rest_geom": geom(mask_rest, m, "rest"), "mm_per_px": round(MMPX, 3)})
    shot("src_a", src_a)
    res["files"]["geom_rest"] = res["rest_geom"]["overlay"]
    for o in src_a:
        o.hide_render = True

pose_t()                                  # T：全静音 + 逐根把世界朝向指到 ±X
mask_t, f_t = shot("tpose", skinned)
res["files"]["t"] = f_t
res["sym_t"] = round(S.mirror_iou(mask_t), 4)

if src_t:
    v2, deg2, m2, hz2 = align(src_t, mask_t, "T")
    res.update({"t_iou": round(v2, 4), "t_src_rot": deg2,
                "t_scale": round(hz2 / max(1e-6, z1 - z0), 3),
                "sym_src_t": round(S.mirror_iou(m2), 4),
                "t_geom": geom(mask_t, m2, "t")})
    shot("src_t", src_t)
    res["files"]["geom_t"] = res["t_geom"]["overlay"]

fails = S.regress_fails(res, TH_IOU, TH_SCALE) if ("rest_iou" in res or "t_iou" in res) else []
if "rest_iou" not in res and "t_iou" not in res:
    res["verdict"] = "SKIP 无源（只出 rest/T 图，不判）"
else:
    res["verdict"] = "FAIL " + " ".join(fails) if fails else "OK"

print("SILHOUETTE " + "  ".join("%s=%.4f" % (k, res[k]) for k in
                                ("rest_iou", "t_iou", "sym_t", "sym_src_t") if k in res))
print("VERDICT %s" % res["verdict"])
with open(os.path.join(OUT, "silhouette.json"), "w", encoding="utf-8") as f:
    json.dump(res, f, ensure_ascii=False, indent=1)
print("OUT", os.path.join(OUT, "silhouette.json"))
pngs = sorted(f for f in os.listdir(OUT) if f.endswith(".png"))
man = S.stamp(OUT, [os.path.join(OUT, f) for f in pngs], "silhouette_regress", 3,
              blend=bpy.data.filepath, cam=cam, view="front",
              pose="rest+T(逐根对齐)", res=(rw, rh),
              extra={"obj_a": OBJ_A, "obj_t": OBJ_T, "threshold": TH_IOU})
print("MANIFEST %s" % man)
raise SystemExit(1 if fails else 0)
