"""ref_overlay_render.py — 为「设定图 vs 模型正视图」叠加校验渲一张**对齐好的模型轮廓蒙版**

    blender -b --python ref_overlay_render.py -- --glb x.glb --params p.json --out mask.png

只做几何→像素这一件事，不判对错（判在 ref_overlay.py）。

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
import json
import os
import sys

import bpy
import numpy as np
from mathutils import Vector

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import facing as facing_mod          # noqa: E402


def argv_after_ddash():
    return sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []


def main():
    argv = argv_after_ddash()
    ap = {k: v for k, v in zip(argv[0::2], argv[1::2])} if len(argv) >= 2 else {}
    glb = ap.get("--glb", "")
    params_fp = ap.get("--params", "")
    out = ap.get("--out", "")
    if not (glb and params_fp and out):
        print("用法: --glb x.glb --params p.json --out mask.png")
        return 2
    with open(params_fp, encoding="utf-8") as f:
        P = json.load(f)

    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=os.path.abspath(glb))

    meshes = [ob for ob in bpy.context.scene.objects
              if ob.type == "MESH" and len(ob.data.polygons)]
    if not meshes:
        print("NO_MESH")
        return 2

    dg = bpy.context.evaluated_depsgraph_get()
    pts = []
    for ob in meshes:
        eo = ob.evaluated_get(dg)
        me = eo.to_mesh()
        c = np.empty(len(me.vertices) * 3)
        me.vertices.foreach_get("co", c)
        c = c.reshape(-1, 3)
        mw = np.array(ob.matrix_world)
        pts.append(c @ mw[:3, :3].T + mw[:3, 3])
        eo.to_mesh_clear()
    # ≥100 顶点才参与取景（丛雨 GLB 混进一只 42 顶点 Icosphere，会把包围盒撑成 2m 立方）
    big = [w for w in pts if len(w) >= 100] or pts
    V = np.vstack(big)

    # ---- 正面轴（自动判）----
    arms = [ob for ob in bpy.context.scene.objects if ob.type == "ARMATURE"]
    if arms:
        info = facing_mod.detect_facing(max(arms, key=lambda o: len(o.data.bones)))
    else:
        info = {"ok": False, "reason": "无骨架"}
    print("FACING " + str(info))
    if info.get("ok"):
        f = np.array(info["facing_vec"], float)
    else:
        f = np.array([0.0, -1.0])
    front = np.array([f[0], f[1], 0.0])
    # 屏幕右方向必须是**相机的** local X。相机 local Z = front（朝 -front 看，
    # local Y ≈ +Z），右手系下 local X = local Y × local Z = up × front = (-f1, f0)。
    # 写反成 (f1, -f0) 会让模型在画面里左右镜像：此时 px(u) = W - cx_px + …，
    # 模型中心落到 W-cx_px 而不是 cx_px —— 「越对齐越偏」的根因。
    right = np.array([-front[1], front[0], 0.0])  # 屏幕右方向 = up × front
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
    # 注意：这读的是**骨架标签 + 权重**，不是解剖本身；非canonical 骨架（Tripo 线）
    # 会在这里报 mirrored=True，那是标签问题，别当镜像结论用。
    def _is_side(nm, side):
        if not nm.endswith("." + side):
            return False
        return any(k in nm for k in ("upper_arm", "forearm", "hand", "arm", "shoulder"))

    uL = uR = 0.0
    wL = wR = 0.0
    for ob in meshes:
        if not any(m.type == "ARMATURE" for m in ob.modifiers):
            continue
        bname = {g.index: g.name for g in ob.vertex_groups}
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
        # 非canonical 骨架（Tripo 重绑线八件）在这里必然报「.L 在屏幕左」，
        # 那是**标签问题**，不是「角色被镜像了」——不拦住就会误读。
        l_side = str(info.get("l_side", ""))
        canon = l_side.lower().startswith("canonical")
        if canon:
            verdict = "未镜像(相对标准人物)" if left_side == "right" else "**镜像**(相对标准人物)"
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

    cam_data = bpy.data.cameras.new("ov")
    cam_data.type = "ORTHO"
    cam_data.ortho_scale = ortho_scale
    cam = bpy.data.objects.new("ov", cam_data)
    bpy.context.scene.collection.objects.link(cam)
    scene = bpy.context.scene
    scene.camera = cam
    cam.location = Vector(cam_loc)
    cam.rotation_euler = (Vector(cam_center) - Vector(cam_loc)).to_track_quat("-Z", "Y").to_euler()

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
        sh.color_type = "SINGLE"
        sh.single_color = (0.8, 0.8, 0.8)
        sh.show_object_outline = False
        sh.show_cavity = False
        sh.show_shadows = False
    scene.render.filepath = os.path.abspath(out)
    bpy.ops.render.render(write_still=True)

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
