"""ref_overlay_render.py — 为「设定图 vs 模型正视图」叠加校验渲一张**对齐好的模型轮廓蒙版**

    blender -b --python ref_overlay_render.py -- --model x.obj|x.glb --params p.json --out mask.png

只做几何→像素这一件事，不判对错（判在 ref_overlay.py）。

输入两类（2026-12-02 白模接入）：
  * 交付 GLB（带骨架）：正面轴走 facing.detect_facing（脚趾骨指向，骨架侧）——既有行为不动。
  * 白模 OBJ / 无骨 GLB：正面轴走 obj_facing.facing_from_scene（几何镜像拟合+平侧投票，docs/184）。
    **判不出即 FACING_FAIL 退出**——硬编码回退会让 front/back 整个翻转而读数面浑然不觉
    （AGENTS：朝向别靠眼睛、别硬编码）。params.view = front|back，back = 相机换到背面侧。

为什么这样切：
  比例与锚点必须在**渲染前**定死（否则渲完再猜比例 = 必然错位）。
  编排层（ref_overlay.py）先量出设定图的轮廓 bbox 与像素高度，再把
  「画布尺寸 / 设定图高 px / 底边 px / 水平中心 px」写进 params.json；
  本脚本按它摆正交相机 → 模型在画布上的位置与设定图**像素级同尺度**。

关键点：
  * 正面轴自动判（facing.py：脚趾骨指向 = 面朝方向），不再硬编码 -Y。
    2026-11-29 实锤：Tripo 重绑线 8 件全部面朝 +Y，硬编码 -Y 渲出来是背面。
  * film_transparent + PNG → alpha 即轮廓蒙版（不要 JPEG，会丢 alpha）。
  * Workbench 单色：只要轮廓，不要材质/光照，避免贴图色把判定带偏。
"""
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引

import os
import sys

import bpy
import numpy as np
from mathutils import Vector

from proc_io import read_json  # noqa: E402
from tools.geometry import facing as facing_mod          # noqa: E402
from core.weight import group_name_map  # noqa: E402
from core.eval import eval_mesh_world_array  # noqa: E402
from rigcheck_util import argv_after_ddash  # noqa: E402
from tools.viewer import render_common as RC  # noqa: E402  出图出口（透明背景自动跳过守门，docs/1164 §8）
from core.view_cam import aim_at  # noqa: E402


def main():
    argv = argv_after_ddash()
    ap = {k: v for k, v in zip(argv[0::2], argv[1::2])} if len(argv) >= 2 else {}
    model = ap.get("--model", "") or ap.get("--glb", "")
    params_fp = ap.get("--params", "")
    out = ap.get("--out", "")
    if not (model and params_fp and out):
        print("用法: --model x.obj|x.glb --params p.json --out mask.png")
        return 2
    P = read_json(params_fp)
    view = str(P.get("view", "front")).lower()
    if view not in ("front", "back"):
        print(f"BAD_VIEW {view}（只认 front|back）")
        return 2

    import riglib
    meshes, _arms_all, _others = riglib.import_model(model)
    # 与旧循环同口径：只数有面的 MESH（others 不再进顶点云——旧版本就按 MESH 过滤）
    meshes = [ob for ob in meshes if len(ob.data.polygons)]
    if not meshes:
        print("NO_MESH")
        return 2

    dg = bpy.context.evaluated_depsgraph_get()
    pts = []
    for ob in meshes:
        eo = ob.evaluated_get(dg)
        me = eo.to_mesh()
        pts.append(eval_mesh_world_array(me, ob.matrix_world))
        eo.to_mesh_clear()
    # ≥100 顶点才参与取景（丛雨 GLB 混进一只 42 顶点 Icosphere，会把包围盒撑成 2m 立方）
    big = [w for w in pts if len(w) >= 100] or pts
    V = np.vstack(big)

    # ---- 正面轴（自动判，两条路）----
    # 有骨架 → facing.detect_facing（脚趾骨指向，既有行为逐字不动）；
    # 无骨架 → obj_facing 几何判据（docs/184）。几何路线**判不出/低置信就退出**：
    # 静默回退会让 front/back 整体互换而 IoU 照样出数——正是「骨架能自洽地胡说」的镜像版。
    arms = [ob for ob in bpy.context.scene.objects if ob.type == "ARMATURE"]
    geo_info = None
    manual = str(P.get("facing_front", "") or "")
    if manual:
        from tools.geometry import obj_facing
        # R38-F51：正面轴只认**水平**轴。报错文案一直自称「只认 +X/-X/+Y/-Y」，但原检查用
        # 含 ±Z 的 _AXIS_VEC 收口表放行了 Z——front=±Z 时 right 向量退化成零，u=V@right 全零、
        # model_w=0、相机中心==相机位置 → 静默出废图。补成与文案一致的水平轴白名单。
        if manual not in {"+X", "-X", "+Y", "-Y"}:
            print(f"BAD_FACING {manual}（只认 +X/-X/+Y/-Y，水平轴；±Z 是上下方向不是「面朝哪边」）")
            return 2
        v3 = obj_facing._AXIS_VEC[manual]
        f = np.array([v3[0], v3[1]], float)
        info = {"ok": True, "l_side": "manual"}
        print(f"FACING_MANUAL front={manual}（调用方登记，未经几何/骨架复核）")
    elif arms:
        info = facing_mod.detect_facing(max(arms, key=lambda o: len(o.data.bones)))
        print("FACING " + str(info))
        if not info.get("ok"):
            print("WARN 骨架朝向判不出，沿用旧回退 -Y")
            f = np.array([0.0, -1.0])
        else:
            f = np.array(info["facing_vec"], float)
    else:
        from tools.geometry import obj_facing
        geo_info = obj_facing.facing_from_scene()
        lab = geo_info.get("front")
        conf = geo_info.get("confidence")
        print("FACING_GEO " + str({k: geo_info.get(k) for k in
              ("front", "back", "confidence", "axis_confidence", "sign_confidence", "reason")}))
        if not geo_info.get("ok") or conf == "LOW" or lab not in obj_facing._AXIS_VEC:
            print("FACING_FAIL 几何正面轴判不出/低置信 → 拒出数（宁可报错不产废数；"
                  "复核用 run.py objface 或 obj_facing --render）")
            return 2
        v3 = np.array(obj_facing._AXIS_VEC[lab], float)
        f = np.array([v3[0], v3[1]])   # 世界 up=Z 假定；水平分量即 facing_vec 同义
        info = {"ok": True, "l_side": "geometry-route"}

    fd = f if view == "front" else -f   # 相机所在侧：正面看 front，背面反侧
    # 屏幕右方向必须是**相机的** local X。相机 local Z = fd（朝 -fd 看，
    # local Y ≈ +Z），右手系下 local X = local Y × local Z = up × fd = (-fd1, fd0)。
    # 写反成 (fd1, -fd0) 会让模型在画面里左右镜像：此时 px(u) = W - cx_px + …，
    # 模型中心落到 W-cx_px 而不是 cx_px —— 「越对齐越偏」的根因。
    front = np.array([fd[0], fd[1], 0.0])
    right = np.array([-front[1], front[0], 0.0])  # 屏幕右方向 = up × 相机侧向
    up = np.array([0.0, 0.0, 1.0])

    # ---- 模型在正视平面内的跨度 ----
    u = V @ right                                   # 横向坐标
    z = V[:, 2]                                     # 高度
    u_c, u_min, u_max = float((u.min() + u.max()) / 2), float(u.min()), float(u.max())
    z_min, z_max = float(z.min()), float(z.max())
    model_h = z_max - z_min
    model_w = u_max - u_min
    if model_h <= 1e-6:
        print("NO_HEIGHT")
        return 2

    # ---- 手性读数：.L 侧加权顶点在屏幕上的左右 ----
    # 正面朝向的角色，其**解剖左手**在观众**右手边**（面对你时人的左手在你的右边）。
    # 屏幕右向坐标 u 越大 = 越靠画面右边。若 .L 侧的加权重心 u 明显小于 .R 侧，
    # 说明「左/右」相对标准人物是反的 —— 机器可判的镜像/标签证据，不靠肉眼看图。
    # 注意：这读的是**骨架标签 + 权重**，不是解剖本身；非canonical 骨架（Tripo 线历史件）
    # 会在这里报 L_on_screen=left，那是标签问题，别当镜像结论用。
    # （旧注释写的 `mirrored=True` 是一个已不存在的字段——实际字段是 verdict 字符串，R35-F5 修）
    def _is_side(nm, side):
        if not nm.endswith("." + side):
            return False
        return any(k in nm for k in ("upper_arm", "forearm", "hand", "arm", "shoulder"))

    uL = uR = 0.0
    wL = wR = 0.0
    for ob in meshes:
        if not any(m.type == "ARMATURE" for m in ob.modifiers):
            continue
        bname = group_name_map(ob)
        mw4 = np.array(ob.matrix_world)
        for v in ob.data.vertices:
            if not v.groups:
                continue
            wl = wr = 0.0
            for x in v.groups:
                nm = bname.get(x.group, "")
                if _is_side(nm, "L"):
                    wl += x.weight
                elif _is_side(nm, "R"):
                    wr += x.weight
            if wl <= 0.0 and wr <= 0.0:
                continue
            uu = float((mw4 @ np.append(np.array(v.co), 1.0))[:3] @ right)
            uL += uu * wl; wL += wl
            uR += uu * wr; wR += wr
    chi_txt = ""
    if wL > 0 and wR > 0:
        dl, dr = uL / wL, uR / wR
        left_side = "left" if dl < dr else "right"
        # 判镜像前先问一句：**这个骨架的 .L 标签本身 canonical 吗**？
        # 非canonical 骨架（Tripo 重绑线历史件八件）在这里报「.L 在屏幕左」，
        # 那是**标签问题**，不是「角色被镜像了」——不拦住就会误读。
        # ⚠ 注意当前指针四件 *_sym_animated 里唯小春已修正为 canonical，它报「右」——
        #   所以「非canonical 就报左」只对历史 tripo 件成立（docs/127 §五之三，2026-12-02 补）。
        l_side = str(info.get("l_side", ""))
        canon = l_side.lower().startswith("canonical")
        if canon:
            # 判词口径（R35-F5，2026-12-02）：本判据只判「骨架标签与该件朝向轴是否自洽」，
            # **不与任何外部基准比较**。旧文案写「相对标准人物」——那个基准全文无定义，
            # 读的人会以为判过与标准人物的绝对比对。改成自洽口径，并保留旧词便于对照旧读数。
            verdict = ("未镜像(标签-朝向自洽；旧文案「相对标准人物」无外部基准，见 R35-F5)"
                       if left_side == "right"
                       else "**镜像**(标签-朝向自洽；旧文案「相对标准人物」无外部基准，见 R35-F5)")
        else:
            verdict = f"不可判镜像(骨架标签非canonical: {l_side[:24]})"
        chi_txt = (f"chirality_uL={dl:.4f} uR={dr:.4f} L_on_screen={left_side} "
                   f"rig_canonical={canon} verdict={verdict}")

    # ---- 相机：把模型缩到与设定图同尺度、底边对齐、水平居中 ----
    W, H = int(P["W"]), int(P["H"])
    h_ref = float(P["h_ref_px"])                     # 设定图轮廓高度（px）
    cx_px = float(P["cx_px"])                       # 设定图轮廓水平中心（px, 顶左原点）
    bottom_px = float(P["bottom_px"])               # 设定图轮廓底边（px, 顶左原点）
    s = h_ref / model_h                             # px per world unit
    if s <= 0:
        print("BAD_SCALE")
        return 2
    ortho_scale = max(W, H) / s                     # Blender: 正交框覆盖较长边
    # 目标点：模型底边中心 P；让它落在画布像素 (cx_px, bottom_px)
    P_world = np.array([u_c, 0.0, z_min])
    x_s = cx_px - W / 2.0                           # 屏幕右向偏移（px）
    y_s = H / 2.0 - bottom_px                       # 屏幕上向偏移（px）
    cam_center = P_world - (x_s / s) * right - (y_s / s) * up
    dist = float(np.linalg.norm(V.max(0) - V.min(0))) * 3 + 1.0
    cam_loc = cam_center + front * dist

    cam, cam_data = RC.create_ortho_cam(bpy.context.scene, "ov")
    cam_data.ortho_scale = ortho_scale
    scene = bpy.context.scene
    scene.camera = cam
    cam.location = Vector(cam_loc)
    aim_at(cam, cam_center)

    scene.render.resolution_x = W
    scene.render.resolution_y = H
    scene.render.film_transparent = True
    scene.render.image_settings.file_format = "PNG"
    scene.render.image_settings.color_mode = "RGBA"
    for eng in ("BLENDER_WORKBENCH", "BLENDER_EEVEE_NEXT", "BLENDER_EEVEE"):
        try:
            scene.render.engine = eng
            break
        except TypeError:
            continue
    if scene.render.engine == "BLENDER_WORKBENCH":
        sh = scene.display.shading
        sh.light = "STUDIO"
        # params.tex=1 → 渲带 basecolor 的实色图（做「立绘染色叠模型」目视对位用）；
        # 默认仍出灰轮廓蒙版——蒙版才是判 IoU 的口径，实色图不参与打分。
        sh.color_type = "TEXTURE" if P.get("tex") else "SINGLE"
        sh.single_color = (0.8, 0.8, 0.8)
        sh.show_object_outline = False
        sh.show_cavity = False
        sh.show_shadows = False
    RC.render_to(scene, os.path.abspath(out))   # film_transparent → 守门自动跳过，只统一出口

    # 自检：alpha 覆盖率（非 0 像素占比）
    img = bpy.data.images.load(os.path.abspath(out), check_existing=False)
    buf = np.empty(img.size[0] * img.size[1] * 4, dtype=np.float32)
    img.pixels.foreach_get(buf)
    a = buf.reshape(-1, 4)[:, 3]
    print(f"FRAME {chi_txt} W={W} H={H} px_per_world={s:.5f} model_h_world={model_h:.4f} "
          f"model_w_world={model_w:.4f} aspect={model_w / model_h:.4f} "
          f"coverage={(a > 0.02).mean():.4f} file={out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
