"""shot_turnaround.py — 标准验收四视图 + 3/4（正交 front/left/right/back；left/right 成对供 C3）

    blender -b --python shot_turnaround.py -- (--glb x.glb | --obj y.obj | --blend z.blend) --outdir DIR [--size 1024]

为什么存在：观感裁定（贴图 v3 vs v7）、骨架目检、交付验收都需要「每次都一样的输入」。
此前对比图是各资产 .work 临时脚本渲的，口径不一。本脚本统一口径：
EEVEE 带材质（贴图版出 baseColor）、正交相机按联合包围盒取景、白底、Standard 变换（不调色，AI 读色不失真）。
q34 是 front/right 的 45° 平分向，补「正交极端都不成立、转到中间才走形」的盲区
（行业 turnaround 的标准第五视图）。四张正交单图；`run.py shots` 之后生成四视图 contact_sheet.png。缩略图只认 contact/front，
不再生成三视图 _grid.png（2026-12-09 退役）。只渲不判——观感裁定是人/AI 看图的事，这里只保证输入一致。
"""
import argparse
import json
import os
import sys
from pathlib import Path

import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
from proc_io import read_json  # noqa: E402
import bpy
import numpy as np
from mathutils import Vector

from tools.geometry import facing as facing_mod          # noqa: E402  本地模块：正面轴判据
from tools.geometry import obj_facing                     # noqa: E402  无骨架白模的几何朝向判据
from tools.viewer import render_common                  # noqa: E402  渲染口径单源（带材质/相机）
from tools.viewer import shotlib as S                   # noqa: E402  出图清单（manifest：blend/机位/姿势）
from tools.gate import sidecar_contract as SC          # noqa: E402  sidecar 归一化（cams/front）
from rigcheck_util import argv_after_ddash  # noqa: E402
from tools.viewer import framing_rev  # noqa: E402  取景版本单源（clayqa 读数按 rev 冻结）
import shot_framing as SF  # noqa: E402  纯计算取景/方向（不 import bpy，可单测）
import shot_meta as SMETA  # noqa: E402  抬头信息行（资产/判词/关键数/sha/rev/时间）
from proc_io import write_json  # noqa: E402


_AXIS_VEC = {"+X": (1.0, 0.0, 0.0), "-X": (-1.0, 0.0, 0.0),
             "+Y": (0.0, 1.0, 0.0), "-Y": (0.0, -1.0, 0.0)}


def _parse_axis(raw):
    """--front-axis 接受 +X/-X/+Y/-Y（集合 {"+X", "-X", "+Y", "-Y"}）或 JSON 向量 [x,y,z]（只认水平轴）。"""
    s = str(raw or "").strip()
    if s.startswith("["):
        try:
            vals = json.loads(s)
            if len(vals) != 3:
                raise ValueError("向量必须是 3 个数")
            x, y = float(vals[0]), float(vals[1])
            if abs(x) < 1e-6 and abs(y) < 1e-6:
                raise ValueError("向量水平分量为 0")
            if abs(x) >= abs(y):
                return (1.0 if x > 0 else -1.0, 0.0, 0.0)
            return (0.0, 1.0 if y > 0 else -1.0, 0.0)
        except Exception as e:
            raise ValueError(f"无法解析 --front-axis {raw!r}: {e}")
    key = s.upper()
    if key not in _AXIS_VEC:
        raise ValueError("--front-axis 只认 +X/-X/+Y/-Y 或 [x,y,z]")
    return _AXIS_VEC[key]


def _read_manual_override(outdir, stem):
    """读已落盘的 <stem>_facing.json；只有 source=manual_override 才生效。

    这样一个人工纠偏只写一次，后续 shots 不会又被骨骼启发式翻回去。
    """
    p = Path(outdir) / f"{stem}_facing.json"
    if not p.exists():
        return None
    try:
        d = read_json(p)
    except Exception:
        return None
    if d.get("manual_override") is not True and d.get("source") != "manual_override":
        return None
    fd = d.get("front_dir")
    if not isinstance(fd, (list, tuple)) or len(fd) < 2:
        return None
    try:
        x, y = float(fd[0]), float(fd[1])
    except (TypeError, ValueError):
        return None
    if abs(x) < 1e-6 and abs(y) < 1e-6:
        return None
    return (1.0 if x > 0 else -1.0, 0.0, 0.0) if abs(x) >= abs(y) else (0.0, 1.0 if y > 0 else -1.0, 0.0), d.get("reason", "")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--glb", default="")
    ap.add_argument("--obj", default="")
    ap.add_argument("--blend", default="")
    ap.add_argument("--outdir", required=True)
    ap.add_argument("--size", type=int, default=1024)
    ap.add_argument("--fast", action="store_true",
                    help="Workbench 灰模（结构目检用，约 5s；观感/贴图裁定仍用 EEVEE）")
    ap.add_argument("--cel", action="store_true",
                    help="cel 预览（迭代用：四阶硬色阶+rim；不判验收，manifest acceptance=false）")
    ap.add_argument("--cel-hair", action="store_true",
                    help="cel 额外开 hair 三件套（Z 渐变/竖丝/天使环）；默认关（套衣服会串味）")
    ap.add_argument("--front-axis", default="",
                    help="强制正面轴（+X/-X/+Y/-Y；-Y 写作 --front-axis=-Y）。不给则按骨架自动判（facing.py）")
    ap.add_argument("--pose-mode", choices=["as-saved", "rest"], default="as-saved",
                    help="as-saved=保留源文件当前动作/帧；rest=临时切骨架 REST（不改源件）")
    a = ap.parse_args(argv_after_ddash())
    if a.fast and a.cel:
        print("模式冲突：--fast（灰模）与 --cel（cel 预览）二选一")
        return 2
    srcs = [x for x in (a.glb, a.obj, a.blend) if x]
    if len(srcs) != 1:
        print("source 三选一：--glb / --obj / --blend")
        return 2

    if a.blend:
        bpy.ops.wm.open_mainfile(filepath=os.path.abspath(a.blend))
    else:
        bpy.ops.wm.read_factory_settings(use_empty=True)
        if a.glb:
            bpy.ops.import_scene.gltf(filepath=os.path.abspath(a.glb))
        else:
            bpy.ops.wm.obj_import(filepath=os.path.abspath(a.obj))
    active_anim = []
    for ob in bpy.data.objects:
        if ob.type != "ARMATURE" or not ob.animation_data:
            continue
        ad = ob.animation_data
        if ad.action:
            active_anim.append(f"{ob.name}:{ad.action.name}")
        for tr in ad.nla_tracks:
            if tr.mute:
                continue
            for st in tr.strips:
                if st.action:
                    active_anim.append(f"{ob.name}:nla/{tr.name}/{st.action.name}")
    if a.pose_mode == "rest":
        # 只在本渲染进程切 REST；不 save_mainfile，源件零改动。
        # 动画资产的 walk/idle 中间态不应被当成形状基线。
        for ob in bpy.data.objects:
            if ob.type == "ARMATURE":
                if ob.animation_data:
                    ob.animation_data.action = None
                    for tr in ob.animation_data.nla_tracks:
                        tr.mute = True
                ob.data.pose_position = "REST"
        print("POSE_MODE rest（骨架 REST；动作预览请用 as-saved）")
    else:
        print("POSE_MODE as-saved")
        if active_anim:
            print("[WARN] RENDERING_WITH_ACTIVE_ACTION " + ", ".join(active_anim[:3])
                  + "；几何验收 C2/C3/C5 可能被动作中间态干扰，建议 --pose-mode rest")

    meshes = [ob for ob in bpy.data.objects if ob.type == "MESH" and len(ob.data.polygons)]
    if not meshes:
        print("NO_MESH")
        return 2
    for ob in bpy.data.objects:
        ob.hide_render = ob.type != "MESH"

    dg = bpy.context.evaluated_depsgraph_get()
    pts = []
    for i, ob in enumerate(meshes):
        eo = ob.evaluated_get(dg)
        me = eo.to_mesh()
        c = np.empty(len(me.vertices) * 3)
        me.vertices.foreach_get("co", c)
        c = c.reshape(-1, 3)
        mw = np.array(ob.matrix_world)
        w = c @ mw[:3, :3].T + mw[:3, 3]
        print(f"MESH {i} {ob.name!r} verts={len(c)} polys={len(me.polygons)} "
              f"local[{np.round(c.min(0), 3)}..{np.round(c.max(0), 3)}] "
              f"world[{np.round(w.min(0), 3)}..{np.round(w.max(0), 3)}]")
        pts.append(w)
        eo.to_mesh_clear()
    # 取景只统计 ≥100 顶点的网格：流浪助手体/碎屑（丛雨 GLB 实测混进一只 42 顶点 Icosphere，
    # 把包围盒撑成 2m 立方体、中心拽到原点）不参与取景；渲染仍然渲全部。
    big = [w for w in pts if len(w) >= 100] or pts
    P = np.vstack(big)
    lo, hi = P.min(0), P.max(0)
    ctr = (lo + hi) / 2
    spans = hi - lo
    print(f"SUBJECT {len(meshes)} meshes (framing {len(big)}) span={np.round(spans, 3)} ctr={np.round(ctr, 3)}")

    # 灰白世界底兼环境光 + 太阳主光；Standard 变换不调色（口径单源 render_common，与 view_compare 同源）。
    # 两条实测教训：① world strength 0.92×1.0 + sun 3.0 会把材质整体冲淡（白底=光源，过曝）；
    # ② film_transparent + 合成器 AlphaOver 钉底色在 5.2 headless 行为不稳定（同代码忽而透明底）已废弃。
    # 取低 strength 世界底：bg 渲出≈0.80 灰白，环境 0.6 + 太阳 0.6 下白布≈0.96 不削顶。
    scene = bpy.context.scene
    cel_sun = None                 # cel：每向前的主光（下面按机位逐向摆，见渲染循环）
    if a.fast:
        # 结构目检（骨架/姿态/穿模）不需要贴图色：EEVEE 单件 64s，Workbench 约 5s。
        # 观感裁定（贴图是否发灰、UV 是否错位）必须走 EEVEE，别用这份灰模下结论。
        render_common.setup_gray_workbench(scene, a.size, a.size)
        print("FAST workbench 灰模：仅供结构目检，不可用于贴图/观感裁定")
    elif a.cel:
        # cel 预览：迭代看色块/明暗结构，不进验收。引擎仍要 EEVEE（ShaderToRGB 只在 EEVEE 有）。
        # 材质只在本进程里换，不 save_mainfile —— 源件零改动。
        render_common.setup_tex_eevee(scene, a.size, a.size)
        # 白底 0.6 + 太阳 0.6 是给「带贴图 EEVEE」的口径；cel 的输入是 ShaderToRGB 亮度，
        # 环境 0.6 会把整件推到最亮一档（实测渲成一张近白图）。压环境、提主光，拉开四阶。
        for o in scene.objects:
            if o.type == "LIGHT" and o.data.type == "SUN":
                o.data.energy = 5.0
                cel_sun = o
        if scene.world and scene.world.use_nodes:
            bg = scene.world.node_tree.nodes.get("Background")
            if bg:
                bg.inputs[1].default_value = 0.20
        from tools.body import cel_shader
        n_mat = cel_shader.apply(meshes, hair=a.cel_hair)
        print(f"CEL 预览：{n_mat} 份材质，hair={a.cel_hair}；ITER_ONLY（不作验收口径）")
    else:
        render_common.setup_tex_eevee(scene, a.size, a.size)
        render_common.relink_missing_images()   # R45：dist 的 blend 引生成源相对路径，搬仓后必断
    print(f"ENGINE {scene.render.engine} film_transparent={scene.render.film_transparent} "
          f"use_compositing={scene.render.use_compositing} comp_group={getattr(scene, 'compositing_node_group', None) is not None}")

    cam, cam_data = render_common.create_ortho_cam(scene, "shot")

    # 每向单独取景：正交框 = max(右轴投影宽, 上轴投影高) × 1.15（口径在 shot_framing）
    def ortho_for(direction):
        return SF.ortho_frame(direction, spans)

    dist = float(spans.max()) * 3
    stem = os.path.splitext(os.path.basename(srcs[0]))[0]
    os.makedirs(a.outdir, exist_ok=True)
    # ---- 正面轴：默认按骨架自动判，别再硬编码 -Y ----
    # 2026-11-29 实锤：Tripo 重绑件的 DEF-toe 指向 +Y（角色面朝 +Y），
    # 硬编码 front=(0,-1,0) 渲出来是**背面**（芳乃：_front.png 是后脑勺，_back.png 才是正脸）。
    front_dir, side_dir, back_dir = (0, -1, 0), (1, 0, 0), (0, 1, 0)
    fsrc = "default(-Y)"
    manual = _read_manual_override(a.outdir, stem)
    override_raw = (a.front_axis or "").strip()
    if override_raw:
        # R38-F51：正面轴只能取**水平**轴（±X/±Y）。_AXIS_VEC 收口表含 ±Z，但 side/right
        # 向量由 front 的水平分量旋转 90° 得到——front=±Z 时 side_dir/back_dir 全退成
        # (0,0,0)，相机落包围盒中心、视线零向量 → 静默渲废图（不报错）。故此处显式拒 Z。
        try:
            front_dir = _parse_axis(override_raw)
        except ValueError as e:
            print(f"FRONT_AXIS_BAD {e}")
            return 2
        side_dir = (-front_dir[1], front_dir[0], 0)
        back_dir = (-front_dir[0], -front_dir[1], 0)
        fsrc = "manual_override"
        manual = (front_dir, f"cli --front-axis {override_raw}")
    elif manual:
        front_dir, reason = manual
        side_dir = (-front_dir[1], front_dir[0], 0)
        back_dir = (-front_dir[0], -front_dir[1], 0)
        fsrc = "manual_override"
        print(f"FRONT_OVERRIDE {front_dir}（{reason or 'manual_override'}；跳过骨骼启发式）")
    else:
        arms = [ob for ob in bpy.context.scene.objects if ob.type == "ARMATURE"]
        if arms:
            arm = max(arms, key=lambda o: len(o.data.bones))
            try:
                info = facing_mod.detect_facing(arm)
            except Exception as e:
                info = {"ok": False, "reason": f"判据异常: {e}"}
            print("FACING " + str(info))
            if info.get("ok"):
                f = info["facing_vec"]
                front_dir = (float(f[0]), float(f[1]), 0.0)
                side_dir = (-front_dir[1], front_dir[0], 0.0)
                back_dir = (-front_dir[0], -front_dir[1], 0.0)
                fsrc = f"rig({info['facing']} via {info['toe_bone']})"
        else:
            # 无骨架白模：用几何判据定正面轴，别按「Blender 惯例 -Y」硬编码
            # （AGENTS：别在任何渲染/比对脚本里硬编码朝向；Tripo +X / 混元 ±Z）。
            try:
                info = obj_facing.facing_from_scene()
            except Exception as e:
                info = {"ok": False, "reason": f"obj_facing 异常: {e}"}
            print("FACING " + str(info if info.get("ok") else info.get("reason")))
            vec = obj_facing._AXIS_VEC.get(info.get("front")) if info.get("ok") else None
            if vec and info.get("confidence") != "LOW" and info.get("up_world_axis") == "Z":
                front_dir = (float(vec[0]), float(vec[1]), 0.0)
                side_dir = (-front_dir[1], front_dir[0], 0.0)
                back_dir = (-front_dir[0], -front_dir[1], 0.0)
                fsrc = f"obj_facing({info['front']} {info.get('confidence')})"
            else:
                print("FACING 无骨架且朝向判不出/低置信，沿用 -Y 惯例（可能背面）: "
                      + str(info.get("reason", "")))
    print(f"FRONT_DIR {front_dir} side={side_dir} back={back_dir} source={fsrc}")

    # facing sidecar（2026-12-04，UV 热区投影消费）：把本件判出的正面轴落到 outdir/facing.json，
    # 让 viewer_serve._uv_hot_view 读侧能按 facing 选投影平面（docs/754 §二：+X 件补底图会横轴错位）。
    # 纯 stdout 不够——侧读端不拉 blender，只能从盘上的 sidecar 拿。
    left_dir = (-side_dir[0], -side_dir[1], 0)
    facing_side = {"stem": stem, "front_dir": [round(float(v), 4) for v in front_dir],
                   "side_dir": [round(float(v), 4) for v in side_dir],
                   "left_dir": [round(float(v), 4) for v in left_dir],
                   "back_dir": [round(float(v), 4) for v in back_dir],
                   "source": fsrc, "manual_override": fsrc == "manual_override",
                   "reason": manual[1] if manual and fsrc == "manual_override" else "",
                   "blender_axis": f"{front_dir[0]:+.0f}X {front_dir[1]:+.0f}Y".strip()}
    write_json(os.path.join(a.outdir, f"{stem}_facing.json"), facing_side, indent=2)

    tags = []
    cams = {}
    q34 = SF.q34_dir(front_dir, side_dir)
    print("Q34_DIR " + str(np.round(q34, 4)))
    for tag, direction in (("front", front_dir), ("left", left_dir),
                           ("right", side_dir), ("back", back_dir),
                           ("q34", tuple(float(x) for x in q34))):
        loc = Vector(ctr) + Vector(direction) * dist
        cam_data.ortho_scale = ortho_for(direction)
        cam.location = loc
        cam.rotation_euler = (Vector(ctr) - loc).to_track_quat("-Z", "Y").to_euler()
        if a.cel and cel_sun is not None:
            # 主光跟机位走（前向 0.75 + 侧向 0.45 + 上 0.45）：四阶要的是「每向都读得出形体」。
            # 固定太阳会让背向机位整片落进最暗一档；纯 headlight 又会让正面整片同档（实测只剩轮廓）。
            # 侧向偏移才有大块明暗交界，正是 cel 要看的东西。
            d = (Vector(ctr) - loc).normalized()
            side = d.cross(Vector((0.0, 0.0, 1.0)))
            side = side.normalized() if side.length > 1e-6 else Vector((1.0, 0.0, 0.0))
            d = (d * 0.75 + side * 0.45 + Vector((0.0, 0.0, 0.45))).normalized()
            cel_sun.rotation_euler = d.to_track_quat("-Z", "Y").to_euler()
        cams[tag] = [round(float(x), 6) for row in cam.matrix_world for x in row]
        path = os.path.join(a.outdir, f"{stem}_{tag}.png")
        render_common.render_to(scene, path)   # 出图守门：空图/裁边（docs/1164）
        if os.environ.get("RIGCHECK_BG_FILL", "").strip():
            render_common.composite_over(path, float(os.environ["RIGCHECK_BG_FILL"]))
        if tag == "front":  # 自检：渲染当下读回刚写的文件，底色异常时这里直接暴露
            chk = bpy.data.images.load(path, check_existing=False)
            buf0 = np.empty(chk.size[0] * chk.size[1] * 4, dtype=np.float32)
            chk.pixels.foreach_get(buf0)
            print(f"SELFCHECK ft={scene.render.film_transparent} "
                  f"world={scene.world.name if scene.world else None} "
                  f"world_nodes={[n.type for n in scene.world.node_tree.nodes] if scene.world and scene.world.use_nodes else 'raw'} "
                  f"bg_rgba={[round(float(v), 3) for v in buf0[:4]]} "
                  f"cam={scene.camera.name if scene.camera else None} engine={scene.render.engine}")
        tags.append(path)
        print("SHOT " + path)
        try:
            S.stamp(a.outdir, [path], "shot_turnaround", 6,   # rev6：rev5 五视图之上加 sha8/时间抬头（rev5 = 四视图+q34）
                    blend=(a.blend or None), cam=cam, view=tag, pose=a.pose_mode,
                    res=(a.size, a.size), acceptance=(not a.cel),
                    extra={"source": srcs[0], "front_dir": list(front_dir),
                           "framing_rev": framing_rev.FRAMING_REV,
                           "ortho_margin": framing_rev.ORTHO_MARGIN,
                           "mode": "cel" if a.cel else ("fast" if a.fast else "eevee")})
        except Exception as e:
            print("STAMP_ERROR %s（清单缺失，shot_audit 会判来历不明）" % e)

    # 骨骼信息（图外的「另一半」）：网格图看不出骨架规模/绑定覆盖，这里落成读数，
    # 由 contact 信息卡显式列出——不给骨骼截图，也不让骨骼信息缺位。
    rig = {}
    try:
        arms = [ob for ob in bpy.data.objects if ob.type == "ARMATURE"]
        if arms:
            core = max(arms, key=lambda o: len(o.data.bones))
            bones = list(core.data.bones)
            rig = {
                "armatures": len(arms),
                "armature": core.name,
                "bones": len(bones),
                "bones_deform": sum(1 for b in bones if b.use_deform),
                "bones_def_named": sum(1 for b in bones if b.name.startswith("DEF-")),
                "meshes": len(meshes),
                "meshes_weighted": sum(1 for ob in meshes if getattr(ob, "vertex_groups", None) and len(ob.vertex_groups)),
                "meshes_armature_mod": sum(1 for ob in meshes
                                           if any(m.type == "ARMATURE" for m in ob.modifiers)),
                "source": "shot_turnaround",
            }
        else:
            rig = {"armatures": 0, "bones": 0, "bones_deform": 0, "bones_def_named": 0,
                   "meshes": len(meshes), "meshes_weighted": 0, "meshes_armature_mod": 0,
                   "source": "shot_turnaround", "note": "无骨架（静态件）"}
        print("RIG armatures=%s bones=%s deform=%s DEF=%s meshes=%s weighted=%s"
              % (rig["armatures"], rig["bones"], rig["bones_deform"],
                 rig["bones_def_named"], rig["meshes"], rig["meshes_weighted"]))
    except Exception as e:
        rig = {"error": "%s: %s" % (type(e).__name__, e)}
        print("RIG_UNAVAILABLE %s" % e)

    # pose / 相机 sidecar：环境指纹由 run.py 推导，渲染参数与姿势不再靠手传
    try:
        from pose import pose_hash as ph
        pose_info = ph.pose_hash()
    except Exception as e:
        pose_info = {"pose_hash": None, "error": str(e)}
    seed = 0
    try:
        seed = int(getattr(scene, "cycles").seed)
    except Exception as e:          # EEVEE 无 cycles 设置：seed 只是可选读数，不当失败
        seed = 0
        if os.environ.get("RIGCHECK_DEBUG", "").strip():
            print("SEED_UNAVAILABLE %s" % e)
    sidecar = {
        "pose_hash": pose_info.get("pose_hash"),
        "pose_error": pose_info.get("error"),
        # 三种状态必须分开：hashed（有骨架）/ no_armature（本来没骨架，事实性缺省）/
        # unavailable（该有却读不出，属信息缺失，基线仍须拒绝）。混成一个 None 会让
        # 无骨架件在 env 推导处被当成"读数丢失"直接炸掉（2026-12-09 实测）。
        "pose_state": ("hashed" if pose_info.get("pose_hash")
                       else ("no_armature" if "没有 armature" in str(pose_info.get("error") or "")
                             else "unavailable")),
        "blender_version": bpy.app.version_string,
        "engine": scene.render.engine,
        "resolution": [int(scene.render.resolution_x), int(scene.render.resolution_y)],
        "seed": seed,
        "frame": int(scene.frame_current),
        "pose_mode": a.pose_mode,
        "front_dir": [round(float(v), 4) for v in front_dir],
        "front_source": fsrc,
        "front_source_kind": SC.front_source_kind(fsrc),
        "framing_rev": framing_rev.FRAMING_REV,
        "ortho_margin": framing_rev.ORTHO_MARGIN,
        "manual_override": fsrc == "manual_override",
        "film_transparent": bool(scene.render.film_transparent),
        "cams": SC.normalize_cams(cams),
        "source": (a.blend or a.glb or a.obj),
        "source_name": os.path.splitext(os.path.basename(str(srcs[0])))[0],
        "source_sha8": SMETA.sha8(srcs[0]),
        "tool_rev": 6,
        "rendered_at": SMETA.when_string(),
        "rig": rig,
    }
    side_path = os.path.join(a.outdir, "pose_sidecar.json")
    write_json(side_path, sidecar, indent=1)
    print("POSE_SIDECAR " + side_path)
    print(f"SHOTS_DONE {a.outdir}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
