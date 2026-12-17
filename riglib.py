"""riglib.py — 几个 Blender 探针共用的小工具

    import sys, os; sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from riglib import mesh_children, xform, rest_arrays, clear_pose, bind_action

只放「各脚本都要写一遍」的东西，不放判据。判据留在各自脚本里，一处定义一处可查。
"""
from __future__ import annotations

import os

import numpy as np
from limb_geom import side_of
from proc_io import git_out  # legacy import path


def mesh_children(arm):
    """所有通过 Armature 修改器绑到该骨架的网格（顺序稳定）"""
    import bpy

    out = []
    for ob in bpy.data.objects:
        if ob.type != "MESH":
            continue
        for m in ob.modifiers:
            if m.type == "ARMATURE" and getattr(m, "object", None) == arm:
                out.append(ob)
                break
    return out


def pick_armature():
    """形变骨最多的那个骨架（有网格绑定才算）"""
    import bpy

    arms = [a for a in bpy.data.objects if a.type == "ARMATURE" and mesh_children(a)]
    if not arms:
        return None
    arms.sort(key=lambda a: len([b for b in a.data.bones if b.use_deform]), reverse=True)
    return arms[0]


def xform(mw, co):
    m = np.array(mw)
    return co @ m[:3, :3].T + m[:3, 3]


def rest_coords(ob):
    """rest 空间顶点坐标（本地，不碰矩阵）；8 个脚本各抄过一遍的 5 行。"""
    me = ob.data
    co = np.empty(len(me.vertices) * 3)
    me.vertices.foreach_get("co", co)
    return co.reshape(-1, 3)


def world_co(ob, dg):
    """求值后网格的世界坐标顶点（Nx3，float64）。

    4 个脚本各抄过一遍（frame_worst / worst_edges / anim_playback /
    deform_controls_sweep）：`evaluated_get → to_mesh → foreach_get("co") →
    to_mesh_clear → 乘 matrix_world`。漏掉 to_mesh_clear 会一直挂着求值网格。
    """
    eo = ob.evaluated_get(dg)
    me = eo.to_mesh()
    co = np.empty(len(me.vertices) * 3, dtype=np.float64)
    me.vertices.foreach_get("co", co)
    eo.to_mesh_clear()
    return xform(ob.matrix_world, co.reshape(-1, 3))


def rest_arrays(ob):
    """rest 空间的顶点坐标与边索引（numpy）"""
    me = ob.data
    ed = np.empty(len(me.edges) * 2, dtype=np.int32)
    me.edges.foreach_get("vertices", ed)
    return rest_coords(ob), ed.reshape(-1, 2)


def sample_world(objs, dg, want_edges=True):
    """depsgraph 求值后的**世界坐标**快照（探针侧唯一实现）。

    `want_edges=True` → `{name: (co Nx3 float64, edges Mx2 int64)}`；
    `want_edges=False` → `{name: co Nx3}`（只要 bbox / 位移的量不必再读一遍边表）。

    2026-12-01：此前 `evaluated_get→to_mesh→foreach_get("co")→matrix_world→to_mesh_clear`
    这段循环在 probe_deform、seam_slip.world_verts、本文件 depsgraph_bbox 三处各写一遍
    （probe_deform 那份还带一个没人用的 mesh 死载荷——to_mesh_clear 之后它就是空壳）。
    """
    out = {}
    for ob in objs:
        oe = ob.evaluated_get(dg)
        me = oe.to_mesh()
        co = np.empty(len(me.vertices) * 3, dtype=np.float64)
        me.vertices.foreach_get("co", co)
        co = xform(ob.matrix_world, co.reshape(-1, 3))
        if want_edges:
            e = len(me.edges)
            ev = np.empty(e * 2, dtype=np.int64)
            me.edges.foreach_get("vertices", ev)
            out[ob.name] = (co, ev.reshape(e, 2))
        else:
            out[ob.name] = co
        oe.to_mesh_clear()
    return out


def pose_snapshot(arm):
    """当前 pose 下每根骨的 4x4 世界矩阵快照（name -> Matrix）。

    此前 bind_contract._mats / bind_audit._pose / probe 类脚本各写一份；
    判据类工具需要「同一时刻的整骨架快照」来算受影响骨链。
    """
    return {b.name: b.matrix.copy() for b in arm.pose.bones}


def mat_diff(a, b):
    """两个 4x4 的最大绝对元素差。矩阵''变了没有''的统一口径。"""
    return max(abs(a[i][j] - b[i][j]) for i in range(4) for j in range(4))


def clear_pose(arm, keep_mode=False, flush=None):
    """清姿态回 rest：逐骨 `matrix_basis` 归位，再刷一次依赖图。

    keep_mode=True 时不改 rotation_mode。默认把模式强设 XYZ 是给「手写 rotation_euler」的
    合成姿态探针用的（probe_deform / defect_export / seam_slip / worst_edges 走这条；
    probe_deform 曾自带一份同语义实现，2026-12-01 收敛到这里）。
    **凡要把结果存回 .blend 的脚本一律传 keep_mode=True**：四元数骨被改成欧拉后，
    照 `rotation_quaternion` 打的键当场全死（案发与两道安全网见 `fix_anim_modes.py`）。
    播放四元数动画（anim_probe）时同样必须 keep_mode=True：把 QUATERNION 改成 XYZ
    会让 rotation_quaternion 通道的 fcurve 当场失效，逐帧读数全 0（2026-11-28 小春 idle/walk 实测）。

    flush：归位后用来刷依赖图的回调；传 None 时做一次 `view_layer.update()`。
    调用方需要更强刷新时自传（head_follow 传 `riglib.flush_view`）。
    pose_sweep 那种「先 unmute_all 再清」的顺序约束留在调用方，不进这里。

    **2026-12-11 修**：本模块此前有**两个**同名定义——120 行这份带 keep_mode，854 行还有一份
    `clear_pose(arm, flush=None)`。Python 不报错，静默留后者 → 25 个文件 46 处
    `clear_pose(arm, keep_mode=True)` 全部 TypeError；而 Blender 侧当年缺 `--python-exit-code`，
    异常退出码是 0，于是整片「绿」都是假的（见 D-15）。合成一份，参数取并集。
    """
    for pb in arm.pose.bones:
        pb.matrix_basis.identity()
        if not keep_mode:
            pb.rotation_mode = "XYZ"
    if flush is not None:
        flush()
    else:
        import bpy
        bpy.context.view_layer.update()


def fk_mode(arm, side=None):
    """把 Rigify 的 IK_FK 全切到 FK 并让驱动器求值稳定，返回改了几根。

    收敛口径：Rigify 的 IK_FK 是**性质驱动**，一次 `view_layer.update()` 之后仍是旧 IK 姿态，
    第二遍才生效（小春 `foot_fk.L` 首求值 0.05mm、再求值 53.91mm）。
    早先 `limb_probe.enable_fk` 只设中了第一根就 return，且不补第二次求值；
    `weight_probe` 则是设完不更新——两处都改成调这里。
    """
    import bpy

    n = 0
    for pb in arm.pose.bones:
        if "IK_FK" in pb.keys() and (side is None or side_of(pb.name) == side):
            if float(pb["IK_FK"]) < 1.0:
                pb["IK_FK"] = 1.0
                n += 1
    bpy.context.view_layer.update()
    bpy.context.view_layer.update()
    return n


def settle(sample, tries=4, eps_mm=0.01):
    """反复求值直到 `sample()` 的结果稳定，返回最后一份。

    `sample` 返回世界坐标数组（单位米）。驱动器/约束的延迟求值不会给出信号，
    只能比对坐标：旧版 weight_probe 在 IK→FK 切换后直接取 base，抓到的还是 IK 姿态，
    随后转一根手骨整条腿翻 220mm，全被记成「手带动的」。
    """
    import bpy

    cur = sample()
    for _ in range(tries):
        bpy.context.view_layer.update()
        nxt = sample()
        if np.abs(nxt - cur).max() < eps_mm / 1000.0:
            return nxt
        cur = nxt
    return cur


def neutralize_double_deform(meshes):
    """关掉 Blender 的「双重形变」，返回被改的网格名。

    `parent_type == 'ARMATURE'` 是 Blender 早期的人形父级变形，它和 Armature 修改器
    会**叠加**：同一根骨转 45°，顶点被搬两次。glTF / Unity / three.js 只有一份。
    丛雨实测：同一姿势胸前顶点位移 .blend 530 mm / GLB 287 mm（1.85 倍），
    把 parent_type 改成 OBJECT 后 .blend 立刻回落到 249.4 mm，与 GLB 一致。

    改之前先存世界矩阵，改完写回去，保证 rest 几何不动。
    """
    fixed = []
    for ob in meshes:
        if ob.parent_type != "ARMATURE":
            continue
        if not any(m.type == "ARMATURE" for m in ob.modifiers):
            continue
        mw = ob.matrix_world.copy()
        ob.parent_type = "OBJECT"
        ob.matrix_world = mw
        fixed.append(ob.name)
    return fixed


def edge_lengths(verts, edges):
    """边长（唯一实现：core.metrics.edge_lengths，不改变输入精度）。

    收口史：2026-12-01 把 5 处内联 np.linalg.norm 收到这里；2026-12-11（批21）
    再往下一层，收到 core.metrics —— 那里同时是 p99.9/尖刺/EL S 的实现，
    边长的口径不该和"怎么算一条有效边"分居两处。
    """
    from core.metrics import edge_lengths as _el
    return _el(verts, edges)


def fetch_tris(meshes, dg):
    """每网格的三角索引（evaluated，全局序）。无三角（纯线框件）返回空。

    defect_export 与 anim_defect_export 此前逐字各一份，收敛到这里。
    """
    import bpy  # noqa: F401  签名语境：dg 来自 bpy.context

    out = {}
    for ob in meshes:
        eo = ob.evaluated_get(dg)
        me = eo.to_mesh()
        me.calc_loop_triangles()
        n = len(me.loop_triangles)
        if n:
            t = np.empty(n * 3, dtype=np.int64)
            me.loop_triangles.foreach_get("vertices", t)
            out[ob.name] = t.reshape(-1, 3)
        eo.to_mesh_clear()
    return out


def bind_action(arm, act):
    """把 act 挂到骨架上，并挑「确实属于这个骨架」的 slot。

    Blender 4.4+ 的动作是分 slot 的，只设 animation_data.action 而不管 slot，
    会出现「换了动作、画面没换」。但反过来乱挑 slot 也错：一个 blend 里可能同时存着
    相机动作（slot 形如 OBCam_Showcase），把它绑到骨架上等于让骨架去播相机曲线。
    所以按「OB + 骨架名」精确匹配，匹配不到就返回 None，让调用方如实记为「跳过」。
    """
    ad = arm.animation_data or arm.animation_data_create()
    ad.action = act
    slots = list(getattr(act, "slots", []) or [])
    if not slots:
        return ad, None
    want = f"OB{arm.name}"
    target = next((s for s in slots if getattr(s, "identifier", "") == want), None)
    if target is None and len(slots) == 1:
        # 只有一个 slot 时允许兜底，但它若已绑到别的对象（例如相机）就不许抢
        tid = getattr(slots[0], "target_id", None)
        if tid is None or tid == arm:
            target = slots[0]
    ad.action_slot = target
    return ad, target


def iter_fcurves(act):
    """动作的全部 fcurve（4.x 挂 `act.fcurves`；5.x 走 layers→strips→channelbags）。

    Blender 5.2 实测：`act.fcurves` **属性已不存在**（不是返回空），直接遍历会
    `AttributeError: 'Action' object has no attribute 'fcurves'`——2026-12-04 用合成件
    跑 `frame_worst` 时当场炸在打印通道那一步（读数本身没错，但脚本崩了等于没读数）。
    同族实现原先散在 `fbx_rig_dump._iter_fcurves`、`fix_anim_modes.all_fcurves`、
    `action_probe` 内联三处；这里收一个公共口，新脚本别再自己判版本。
    """
    legacy = getattr(act, "fcurves", None)
    if legacy is not None:
        yield from legacy
        return
    for layer in getattr(act, "layers", []) or []:
        for strip in getattr(layer, "strips", []) or []:
            for bag in getattr(strip, "channelbags", []) or []:
                yield from bag.fcurves


def nla_action_map(arm):
    """action 名 → NLA track 名映射（147 B2：三探针逐字复写收敛）。

    存 track **名字**而不是对象：bpy 集合每次遍历都新建 wrapper，`t is ref` 恒 False，
    按身份比较会把所有 track 都静音 → 动作全不驱动、整表读 0.00mm（2026-11-28 小春实测）。
    """
    nla_map = {}
    for t in getattr(arm.animation_data, "nla_tracks", []) or []:
        for st in t.strips:
            if st.action is not None:
                nla_map[st.action.name] = t.name
    return nla_map


def solo_action(arm, act, nla_map):
    """挂单动作 + NLA 静音编排（anim_probe 规范的公共实现）。

    NLA 动作：清 current action（避免双绑定互相不驱动）、只留所在 track 有效。
    非 NLA 动作：静音全部 track（否则交付动作持续驱动污染读数——2026-11-29 芦花
    afraid_retarget 被 walk 顶成 337.70mm 假数，docs/115），再 bind_action 挂架。
    返回 (in_nla, slot)；slot 为 None 且 act.slots 多于一个 = 没有属于该骨架的 slot，
    调用方应如实记「跳过」。
    """
    if act.name in nla_map:
        arm.animation_data.action = None
        for t in arm.animation_data.nla_tracks:
            t.mute = (t.name != nla_map[act.name])
        return True, None
    for t in arm.animation_data.nla_tracks:
        t.mute = True
    _, slot = bind_action(arm, act)
    return False, slot


def export_glb(out_path, *, animation_mode=None, def_bones=True, part_attr=True):
    """交付 GLB 导出（deform-only 骨、≤4 影响、Y-up、不应用修改器）。

    收敛 Tripo 线 5 处逐字重复的导出参数（tripo_anim_apply / tripo_finale /
    tripo_move_to_sym / animlib_export / redo_idlewalk）。参数含义：
    export_def_bones 只出形变骨；export_influence_nb=4 与打键侧
    vertex_group_limit_total(4) 配套；export_apply=False 修改器栈不烘（引擎不导出，
    AGENTS「.blend 视口 ≠ GLB」）；animation_mode="ACTIONS" 仅 tripo_finale
    （多动作分轨导出）需要，单 NLA 轨交付传默认。`def_bones=False` 保留全骨不剪树
    ——deform-only 会把经 MCH/ORG 过桥的 DEF 骨变成新根（Koharu 11 根、芭芭拉多根），
    `vrm_inject` 要单根，故 VRM 线必须走这条（五十轮）。

    2026-12-17：交付件随 GLB 带 `_PART`（源 mesh 的 `part` POINT 整型分区 → 自定义
    属性 `_PART`，glTF 导出器只认 `_` 前缀）。它让"不拆件也要按部件选顶点"在交付件
    上可用：莲 v24 实测 78,549 点 / 103 值，POSITION 等共有属性字节全同，glb_gate /
    s3gate / glb_probe deform 读数零变化，体积 +3.1%（314 KB）。临时 `_PART` 导出后
    移除，不污染 blend；`export_attributes=True` 对无 `_PART` 的件逐字节无影响（同件
    重导 sha 不变）。`part_attr=False` 可关掉拷贝（排障/旧口径用）。
    """
    import bpy

    temp_parts = []
    if part_attr:
        for ob in list(bpy.context.selected_objects or []):
            me = getattr(ob, "data", None)
            if getattr(ob, "type", "") != "MESH" or me is None:
                continue
            attrs = getattr(me, "attributes", None)
            if attrs is None:
                continue
            src = attrs.get("part")
            if src is None or src.domain != "POINT" or attrs.get("_PART") is not None:
                continue
            vals = [0] * len(src.data)
            src.data.foreach_get("value", vals)
            dst = attrs.new("_PART", "INT", "POINT")
            dst.data.foreach_set("value", vals)
            temp_parts.append((attrs, dst))

    kw = dict(filepath=out_path, export_format="GLB", use_selection=True,
              export_def_bones=bool(def_bones), export_apply=False,
              export_animations=True, export_skins=True, export_yup=True,
              export_attributes=True)
    if animation_mode is not None:
        kw["export_animation_mode"] = animation_mode
    try:
        bpy.ops.export_scene.gltf(**kw)
    finally:
        for attrs, dst in temp_parts:
            attrs.remove(dst)


def pick_biggest_mesh(meshes):
    """按顶点数挑主网格（不按名字，118 坑：finale 曾删错网格只留 3.9k 碎块）。

    此前 6 处各写一遍 max(..., key=len(o.data.vertices))。
    """
    return max(meshes, key=lambda o: len(o.data.vertices))


def static_bbox(objs):
    """rest 静态包围盒（世界坐标，`ob.bound_box`，不求值）→ (lo, hi) 两个 Vector。

    与 `depsgraph_bbox` 不是一个口径：那个是**求值后**的变形网格，贵但准；
    这个是「文件里躺着的形状」，用于导入后立刻取景。3 个脚本各抄过一遍。
    """
    from mathutils import Vector

    lo = Vector((1e9, 1e9, 1e9))
    hi = Vector((-1e9, -1e9, -1e9))
    for ob in objs:
        for c in ob.bound_box:
            w = ob.matrix_world @ Vector(c)
            for i in range(3):
                lo[i] = min(lo[i], w[i])
                hi[i] = max(hi[i], w[i])
    return lo, hi


def render_still(outdir, tag, vname, scene=None):
    """写 `{outdir}/{tag}_{vname}.png` 并渲染，打印/返回绝对落点。

    3 个涂色脚本（hilite_render / paint_by_bone / show_island）各抄过一遍
    「设 filepath → render(write_still) → 打印」；文件名口径也在这里定死。
    """
    import bpy

    scene = scene or bpy.context.scene
    path = os.path.join(outdir, f"{tag}_{vname}.png")
    scene.render.filepath = path
    bpy.ops.render.render(write_still=True)
    print(f"RENDER {path}")
    return path


def depsgraph_bbox(meshes, dg):
    """变形后联合包围盒（世界坐标，numpy）→ (lo, hi)。

    depsgraph 先求值再读 evaluated mesh；此前 pose_render / hilite_render /
    shot_turnaround / ref_overlay_render 四处各写一遍同款循环。
    """
    lo = np.full(3, np.inf)
    hi = np.full(3, -np.inf)
    for co in sample_world(meshes, dg, want_edges=False).values():
        lo = np.minimum(lo, co.min(0))
        hi = np.maximum(hi, co.max(0))
    return lo, hi


def setup_ortho_camera(scene, center, scale, res=900):
    """建正交相机 + 材质 Workbench 渲染设置（渲图脚本样板，R14-F5）。

    返回相机对象；位置/朝向由调用方逐视角设（正面轴判据在各脚本，不放这里）。
    2026-12-09：口径改走 `render_common`（ADR §二十.41）——这 12 行曾是它之前的一版
    「小单源」，与主单源重复；相机/引擎/底色现在只有一处可改。
    """
    import render_common as rc

    cam, cd = rc.create_ortho_cam(scene, "ORTHO", reuse=True)
    cd.type = "ORTHO"
    cd.ortho_scale = scale
    rc.setup_mat_workbench(scene, res, res)
    return cam


def retarget_frame_loop(pairs, f0, f1):
    """逐帧重定向核心循环（Tripo 线规范实现）。

    d = L(f)·R⁻¹ 的本地增量转移纯旋转：先挂 action 再 keyframe（117 坑 1）。
    此前 rtt_tripo / tripo_finale 两处逐字复制该循环（animlib_apply 的 d 预计算
    自 clip JSON，不走 pose bone 源侧，不适用）。
    pairs = [(源 pose bone, 目标 pose bone)]；调用方负责挂 action 与 frame_set。
    """
    import bpy
    import mathutils

    for f in range(f0, f1 + 1):
        bpy.context.scene.frame_set(f)
        bpy.context.view_layer.update()
        for spb, tpb in pairs:
            rs = spb.bone.matrix_local.to_3x3().to_quaternion()
            ls = mathutils.Matrix.LocRotScale(
                spb.location, spb.rotation_quaternion, spb.scale).to_3x3().to_quaternion()
            d = ls @ rs.inverted()
            rt = tpb.bone.matrix_local.to_3x3().to_quaternion()
            tpb.rotation_quaternion = d @ rt
            tpb.keyframe_insert("rotation_quaternion", frame=f)


def idlewalk_keys(arm, mode=None):
    """Tripo 线 idle/walk 合成动作打键（docs/102 铁律的打键侧唯一实现）。

    idle = 120 帧呼吸循环（step 4，五骨），walk_cycle = 60 帧步态（七骨）。
    返回 (act_i, act_w)，两 action 均已 use_fake_user；打完键后 arm 仍挂着 walk。
    调用方负责：打键前 IK_FK=1.0（否则 FK 键被 Rigify IK 吞成假动画）、
    POSE 模式、NLA 叠放与导出。此前 tripo_anim_apply 与 redo_idlewalk
    两处逐字各一份（曲线数学含 1.6*sin(t)+0.4 等全同），R16-F5 收敛。
    """
    import bpy
    import math
    from mathutils import Euler

    if mode is None:
        mode = arm.pose.bones["thigh_fk.L"].rotation_mode

    def key(pb_name, frame, rot_euler):
        pb = arm.pose.bones[pb_name]
        if mode.startswith("QUATERNION"):
            pb.rotation_quaternion = Euler([math.radians(a) for a in rot_euler], "XYZ").to_quaternion()
            pb.keyframe_insert("rotation_quaternion", frame=frame)
        else:
            pb.rotation_euler = [math.radians(a) for a in rot_euler]
            pb.keyframe_insert("rotation_euler", frame=frame)

    def reset_keys():
        for pb in arm.pose.bones:
            if mode.startswith("QUATERNION"):
                pb.rotation_quaternion = (1, 0, 0, 0)
            else:
                pb.rotation_euler = (0, 0, 0)

    # ---- idle: 120 帧呼吸循环 ----
    cyc_i = 120
    act_i = bpy.data.actions.new("idle")
    act_i.use_fake_user = True
    arm.animation_data_create()
    arm.animation_data.action = act_i
    reset_keys()
    for f in range(0, cyc_i + 1, 4):
        t = 2 * math.pi * f / cyc_i
        key("chest", f, (1.6 * math.sin(t) + 0.4, 0, 0))
        key("hips", f, (0.8 * math.sin(t), 0, 0))
        key("head", f, (1.2 * math.sin(t + 1.0), 0.8 * math.sin(t * 0.5), 0))
        key("upper_arm_fk.L", f, (0, 0, 1.5 * math.sin(t) + 2.0))
        key("upper_arm_fk.R", f, (0, 0, -1.5 * math.sin(t) - 2.0))

    # ---- walk: 60 帧步态周期 ----
    cyc_w = 60
    reset_keys()
    act_w = bpy.data.actions.new("walk_cycle")
    act_w.use_fake_user = True
    arm.animation_data.action = act_w
    for i in range(cyc_w + 1):
        t = 2 * math.pi * i / cyc_w
        lt, rt = 30 * math.sin(t), 30 * math.sin(t + math.pi)
        lk = max(0.0, 50 * math.sin(t + math.pi * 0.5) * 0.5) if math.sin(t + math.pi * 0.5) > 0 else 0.0
        rk = max(0.0, 50 * math.sin(t + math.pi * 1.5) * 0.5) if math.sin(t + math.pi * 1.5) > 0 else 0.0
        la, ra = -20 * math.sin(t), 20 * math.sin(t)
        key("thigh_fk.L", i, (-lt, 0, 0))
        key("thigh_fk.R", i, (-rt, 0, 0))
        key("shin_fk.L", i, (lk, 0, 0))
        key("shin_fk.R", i, (rk, 0, 0))
        key("upper_arm_fk.L", i, (la, 0, 0))
        key("upper_arm_fk.R", i, (ra, 0, 0))
        key("torso", i, (3 * math.sin(2 * t), 5, 0))
    return act_i, act_w


def nla_add(arm, act):
    """把 action 挂一条新 NLA 轨（track 名 = act 名，strip 范围 = act.frame_range）。

    tripo_move_to_sym 与 redo_idlewalk 的 retarget 动作挂轨循环逐字一致，收敛到这里。
    调用方负责 animation_data_create 与 track.mute 状态。
    """
    track = arm.animation_data.nla_tracks.new()
    track.name = act.name
    fr = act.frame_range
    strip = track.strips.new(name=act.name, start=int(fr[0]), action=act)
    strip.action_frame_start = fr[0]
    strip.action_frame_end = fr[1]
    return track, strip


def retarget_fbx_onto(src, tgt, mapping, before_acts=None, name_limit=24):
    """FBX 导入源骨架 → 目标骨架的多 action 重定向编排（Tripo 线唯一实现，R14-F4）。

    前置：源 FBX 已 import、src/tgt 已定位。做四件事：
    ① 目标骨 rotation_mode �一 QUATERNION；② 按 mapping 配对（缺对打 MISS）；
    ③ 逐条新 action（use_fake_user，先挂架再插键——117 坑 1/2）；④ 返回 action 名清单。
    before_acts = import 前的 bpy.data.actions 快照（过滤源侧既有动作）；None = 全部。
    调用方负责 NLA mute 状态与存盘（两件的清场语义不同，不放这里）。
    """
    import bpy

    for pb in tgt.pose.bones:
        pb.rotation_mode = "QUATERNION"
    pairs = []
    for sn, tn in mapping.items():
        spb, tpb = src.pose.bones.get(sn), tgt.pose.bones.get(tn)
        if spb and tpb:
            pairs.append((spb, tpb))
        else:
            print("MISS", sn, "->", tn)
    if not pairs:
        raise RuntimeError("重定向映射零命中，检查 map 与骨架骨名")

    ad = src.animation_data
    acts_before = set(before_acts) if before_acts is not None else set(bpy.data.actions)
    act_names = []
    for src_act in [a for a in bpy.data.actions if a not in acts_before]:
        ad.action = src_act  # 源骨架逐帧驱动靠它, 多动作要逐条重挂
        f0, f1 = (int(round(x)) for x in src_act.frame_range)
        act_name = (src_act.name[:name_limit].replace(' ', '_') or "act") + "_retarget"
        new_act = bpy.data.actions.new(act_name)
        new_act.use_fake_user = True
        tgt.animation_data_create()
        tgt.animation_data.action = new_act  # 先挂架再插键
        print("SRC", src.name, len(src.data.bones), "bones  ACT", src_act.name, (f0, f1))
        retarget_frame_loop(pairs, f0, f1)
        tgt.animation_data.action = None
        act_names.append(act_name)
        print("RTT", act_name, "pairs", len(pairs))
    return act_names


def import_model(path):
    """按扩展名导入模型并返回分类对象 (meshes, armatures, others)。

    为什么存在：23 个探针/导出脚本各自 `read_factory_settings(use_empty=True)` +
    `import_scene.gltf/obj_import` 两行逐字重复（2026-12-02 盘点）；漏掉工厂重置 = 场景
    残留出假读数。收口后工厂重置、按扩展名分发、对象分类只有这一份。

    口径：
    - **必先 read_factory_settings(use_empty=True)**——与 6 个既有探针语义一致，无场景残留；
    - .glb/.gltf → `import_scene.gltf`；.obj → `wm.obj_import`（Blender 5.2 官方操作符）；
      .fbx → `import_scene.fbx`（仅 fbx_to_obj 桥接用，工具链正门不收 FBX，docs/714）；
    - filepath 一律转绝对路径（defect_export 曾以相对路径导入在 cwd 变化时静默丢件）；
    - 返回的三类按 `o.type` 分：MESH / ARMATURE / 其他；调用方再按自己的口径过滤
      （如 mesh_children(o) 要求「挂了网格的骨架」），本函数不做业务过滤。
    """
    import bpy
    import os as _os

    bpy.ops.wm.read_factory_settings(use_empty=True)
    path = _os.path.abspath(path)
    ext = _os.path.splitext(path)[1].lower()
    if ext == ".blend":
        # 人工作者/上游参照件多为 .blend（mmd_tools 导入），open_mainfile 自带清场景
        bpy.ops.wm.open_mainfile(filepath=path)
    elif ext in (".glb", ".gltf"):
        bpy.ops.import_scene.gltf(filepath=path)
    elif ext == ".obj":
        bpy.ops.wm.obj_import(filepath=path)
    elif ext == ".fbx":
        bpy.ops.import_scene.fbx(filepath=path)
    else:
        raise SystemExit(f"import_model: 不支持的格式 {ext} ({path})")
    meshes, armatures, others = [], [], []
    for o in bpy.context.scene.objects:
        if o.type == "MESH":
            meshes.append(o)
        elif o.type == "ARMATURE":
            armatures.append(o)
        else:
            others.append(o)
    return meshes, armatures, others


def is_hidden(ob):
    """对象是否被任何一层可见性开关挡住：视口/渲染/集合/层集。"""
    import bpy  # noqa: F401

    if getattr(ob, "hide_viewport", False) or getattr(ob, "hide_render", False):
        return True
    try:
        if ob.hide_get():
            return True
    except Exception as e:
        # 不许静默（R43-F5 / 规则 24）：问不到隐藏状态时按「可见」继续，读数会偏乐观，
        # 那就得让人看见这句话——bone_cover 的「缺件」结论全靠这个判断
        print(f"WARN is_hidden: hide_get 不可用（{e}）——按可见处理，读数可能偏乐观")
    try:
        return not ob.visible_get()
    except Exception:
        return False


def visible_meshes(arm):
    """绑到该骨架、且当前真的可见的网格。隐藏的不许进任何统计。

    docs/788：此前 mesh_children 只看 Armature 修改器，隐藏件照样被算进去——
    于是「检查左小腿」时裙子/发丝/对侧腿全在圈里，读数与「腿到底缺不缺」无关。
    """
    return [m for m in mesh_children(arm) if not is_hidden(m)]


def lateral_axis(co) -> str:
    """水平面里哪条轴是「左右」：取包围盒更宽的那条（x 或 y）。

    为什么要这个：Tripo 出的 glb 朝向不定，有的件手臂沿 +y（y 比 x 宽 3 倍以上）。
    拆件/放关节全按 x 当左右，朝向错了会把两只袖子当成「前襟」并进躯干。
    """
    ex = float(np.ptp(np.asarray(co)[:, 0]))
    ey = float(np.ptp(np.asarray(co)[:, 1]))
    return "x" if ex >= ey else "y"


def to_canonical(ob, *, quiet=True):
    """把「手臂沿 y」的网格绕 z 转 90° 到「手臂沿 x」，返回转的角度（已对则 0）。

    只转**未绑**件：已绑网格转对象会连骨架一起错位，那是 `bindgate` 该拦的事。
    """
    import bpy
    from mathutils import Matrix

    co = xform(ob.matrix_world, rest_coords(ob))
    if lateral_axis(co) == "x":
        return 0.0
    rot = Matrix.Rotation(1.5707963267948966, 4, "Z")
    ob.matrix_world = rot @ ob.matrix_world
    bpy.context.view_layer.objects.active = ob
    for o in bpy.context.selected_objects:
        o.select_set(False)
    ob.select_set(True)
    bpy.ops.object.transform_apply(location=False, rotation=True, scale=True)
    if not quiet:
        print(f"CANON {ob.name} y→x（绕 z +90°）")
    return 90.0


def pose_by_world(arm, bone, rot):
    """把骨头摆成世界系旋转 rot（3x3），其余骨归零。

    原先 5 个脚本各有一份逐字相同的实现（long_edge_cut / procedural_weight_probe /
    weight_bind_probe / weight_fix_probe / glb_ruler）。`ps._clear` 与 `pose_util.mute`
    是运行环境准备（清 pose、静音 Rigify 的 COPY_TRANSFORMS），不是判据，故随函数一起收。
    依赖延迟导入（原语在 pose_prims，2026-12-12 下沉）。
    """
    from pose import pose_prims as ps
    from pose import pose_util

    pb = arm.pose.bones.get(bone)
    if pb is None:
        return False
    ps._clear(arm)
    pose_util.mute(pb)
    m = (arm.matrix_world @ pb.bone.matrix_local).to_3x3()
    pb.rotation_mode = "QUATERNION"
    pb.rotation_quaternion = (m.inverted() @ rot @ m).to_quaternion()
    ps._flush()
    return True


def measure_current(meshes, rest, edges, base, min_edge):
    """当前姿态相对 rest 的边长应变统计（measure_poses 与 spine_split_probe 共用）。"""
    import measure_metrics as mm
    from pose import pose_prims as ps
    cur = {m.name: ps._co(m) for m in meshes}
    l0s, l1s, disp = [], [], 0.0
    for n, e in edges.items():
        if not len(e):
            continue
        k = base[n] >= min_edge
        if not k.any():
            continue
        l0s.append(base[n][k])
        l1s.append(edge_lengths(cur[n], e[k]))
        disp = max(disp, float(np.linalg.norm(cur[n] - rest[n], axis=1).max()))
    l0 = np.concatenate(l0s)
    l1 = np.concatenate(l1s)
    r = mm.report(l0, l1, min_edge=min_edge)
    return {"p999": round(float(r["p999"]), 3), "els": round(float(r["els"]), 4),
            "abs_p999_mm": round(float(r["abs_p999_mm"]), 1),
            "abs_max_mm": round(float(r["abs_max_mm"]), 1),
            "max_disp_mm": round(float(disp * 1000, 1)), "n": int(r["n"])}


def measure_poses(arm, meshes, poses):
    """逐个摆骨并返回每档边长形变读数（p999 / ELS / 绝对毫米 / 最大位移）。

    原先 long_edge_cut / procedural_weight_probe / weight_fix_probe 各有一份逐字相同的
    实现（约 30 行）。判据全部来自 measure_metrics（MIN_EDGE、report），本函数只做编排，
    不定义任何阈值——所以放 riglib 不违反「不放判据」的约束。

    poses: [(骨名, 角度)] 或 [(骨名, mathutils.Matrix)]；Matrix 走世界旋转复现（glb 侧）。
    返回 [{bone, deg, p999, els, abs_p999_mm, abs_max_mm, max_disp_mm, n}]，
    骨不存在或摆不动时给 {"missing": True}。
    """
    import measure_metrics as mm
    from pose import pose_prims as ps
    from mathutils import Matrix

    rest = {m.name: ps._co(m) for m in meshes}
    edges = ps._edges(meshes)
    base = {n: edge_lengths(rest[n], e) for n, e in edges.items()}
    rows = []
    for bone, deg in poses:
        if isinstance(deg, Matrix):
            ok = pose_by_world(arm, bone, deg)
            shown = 0.0
        else:
            ok = ps._pose2(arm, bone, deg, 0.0)
            shown = deg
        if not ok:
            rows.append({"bone": bone, "deg": deg, "missing": True})
            continue
        stats = measure_current(meshes, rest, edges, base, mm.MIN_EDGE)
        rows.append({"bone": bone, "deg": shown, **stats})
        ps._clear(arm)
    return rows


def pick_arm_by_meshes():
    """选子网格最多的骨架（按 parent 计数）。

    原先 6 个脚本各一份逐字相同实现：chain_gate / long_edge_cut / long_edge_probe /
    procedural_weight_probe / spine_split_probe / weight_fix_apply。

    注意与 `pick_armature()` **判据不同**：那个按 use_deform 骨数排序并要求有绑网格，
    这个按 `m.parent == a` 的网格数排序。两者在茉子/丛雨/小春三件上选出同一骨架，
    但语义不同，故保留为独立函数、不做合并——换判据会改变部分资产的读数。
    """
    import bpy

    arms = [x for x in bpy.data.objects if x.type == "ARMATURE"]
    return max(arms, key=lambda a: sum(1 for m in bpy.data.objects
                                       if m.type == "MESH" and m.parent == a)) if arms else None


def poses_of(spec):
    """把 "骨名:角度[,角度][;骨名:角度...]" 解析成 [(骨名, 角度)]。

    原先 glb_ruler / long_edge_cut / procedural_weight_probe / weight_bind_probe /
    weight_fix_probe 各一份逐字相同实现。缺冒号的 chunk 跳过，角度为 float。
    """
    out = []
    for chunk in spec.split(";"):
        if ":" not in chunk:
            continue
        bone, degs = chunk.split(":", 1)
        for d in [x for x in degs.split(",") if x.strip()]:
            out.append((bone.strip(), float(d)))
    return out


def argv_after_dashdash():
    """`--` 之后的参数列表；没有 `--` 就返回空列表。

    fbx_rig_dump / joints_from_skeleton / pack_textures 各有一份 `_argv`。
    """
    import sys

    a = sys.argv
    return a[a.index("--") + 1:] if "--" in a else []


def in_blender():
    """当前解释器能否 import bpy。facing / joint_loops / obj_facing 各有一份 `_in_blender`。"""
    try:
        import bpy  # noqa: F401
        return True
    except ImportError:
        return False


def weight_vec(m, vi):
    """单顶点的 {骨名: 权重}，只留 > 1e-4 的。

    mesh_stats / mesh_sweep / tear_pred 各有一份 `wvec`。
    """
    names = [g.name for g in m.vertex_groups]
    return {names[g.group]: g.weight for g in m.data.vertices[vi].groups if g.weight > 1e-4}


def write_weights_full(m, w):
    """全清重建权重：清空所有顶点组后按 w [{骨名: 权重}] 逐顶点写回（"REPLACE"）。

    必须用 vertex_groups.add(..., "REPLACE")，不能写 v.groups[i].weight = x
    ——后者在 Blender 5.2 不生效且不报错（§65 病根①）。
    """
    for vg in m.vertex_groups:
        vg.remove(list(range(len(m.data.vertices))))
    idx = {g.name: i for i, g in enumerate(m.vertex_groups)}
    for vi, d in enumerate(w):
        for bone, wt in d.items():
            if wt <= 1e-5 or bone not in idx:
                continue
            m.vertex_groups[idx[bone]].add([vi], float(wt), "REPLACE")


def git_run(repo, *args, timeout=30):
    """git 的 `(rc, stdout, stderr)` 三元组；起不来给 `(127, "", 原因)`。

    与 `git_out` 的区别是**保留退出码**：`check-ignore` 的 rc=1 是"没被忽略"这个
    正常分支，rc=0 才是"被忽略"，两者不能压成同一个空串。
    """
    import subprocess as _sp
    try:
        cp = _sp.run(["git", "-c", "core.quotepath=false", "-C", str(repo), *args],
                     capture_output=True, text=True, encoding="utf-8",
                     errors="replace", timeout=timeout)
        return cp.returncode, (cp.stdout or "").strip(), (cp.stderr or "").strip()
    except (OSError, _sp.SubprocessError) as exc:
        return 127, "", str(exc)


def read_json_or(p, default=None):
    """宽容读 JSON：读不了 / 解析失败一律给 default，不抛。"""
    import json as _json
    from pathlib import Path as _P
    try:
        return _json.loads(_P(p).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def sha256_file(path, n=None):
    """文件 SHA-256（1MB 分块，大文件不吃内存）；n 给前 n 位。"""
    import hashlib as _h
    h = _h.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    d = h.hexdigest()
    return d[:n] if n else d


def mesh_to_y_up(ob):
    """网格绕 X 转 -90°：Blender +Z（高度）→ 导出 OBJ 的 +Y，保持仓库 Y-up 约定。"""
    import math as _m
    import bmesh as _bm
    import mathutils as _mu
    bm = _bm.new()
    bm.from_mesh(ob.data)
    _bm.ops.rotate(bm, verts=bm.verts, cent=(0, 0, 0),
                   matrix=_mu.Matrix.Rotation(_m.radians(-90), 4, "X"))
    bm.to_mesh(ob.data)
    bm.free()


def swing_upper_arms(rig, deg, dep=1):
    """绕世界 lat 轴（"XYZ"[dep]）左右反号转 DEF-upper_arm.L/.R，写入局部四元数。

    缺骨跳过而不是 KeyError：不同资产的 DEF 名不一定齐全（shape_gate 的口径）。
    """
    import math as _m
    from mathutils import Matrix as _M
    for sfx, sgn in ((".L", 1), (".R", -1)):
        pb = rig.pose.bones.get("DEF-upper_arm" + sfx)
        if not pb:
            continue
        R = _M.Rotation(_m.radians(deg * sgn), 4, "XYZ"[dep])
        Mr = pb.bone.matrix_local.to_3x3()
        pb.rotation_mode = "QUATERNION"
        pb.rotation_quaternion = (Mr.inverted() @ R.to_3x3() @ Mr).to_quaternion()
    import bpy as _b
    _b.context.view_layer.update()


def normalize_weights(w):
    """逐顶点权重归一化；总和≈0 的顶点给空字典（不是均分——没有权重就是没有）。"""
    out = []
    for d in w:
        tot = sum(d.values())
        out.append({k: v / tot for k, v in d.items()} if tot > 1e-9 else {})
    return out


def sample_bone_points(head, tail, ts):
    """骨段上的等参采样点：head + (tail-head)*u，u 取自 ts。"""
    import numpy as _np
    h = _np.asarray(head, dtype=float)
    t = _np.asarray(tail, dtype=float)
    return _np.array([h + (t - h) * u for u in ts])


def uv_area(me):
    """当前 UV 层三角形面积和（0–1 图集口径；重叠按重复计）。"""
    uv = me.uv_layers.active.data
    total = 0.0
    for poly in me.polygons:
        idx = list(poly.loop_indices)
        if len(idx) < 3:
            continue
        p0 = uv[idx[0]].uv
        for j in range(1, len(idx) - 1):
            p1 = uv[idx[j]].uv
            p2 = uv[idx[j + 1]].uv
            total += abs((p1.x - p0.x) * (p2.y - p0.y)
                         - (p2.x - p0.x) * (p1.y - p0.y)) / 2.0
    return total


def mesh_stats(path):
    """OBJ 导入后的网格读数：壳数 / 总面积 / 顶点 / 面。需要 bpy + bmesh。"""
    import bpy as _b
    import bmesh as _bm
    _b.ops.wm.read_factory_settings(use_empty=True)
    _b.ops.wm.obj_import(filepath=path)
    o = [x for x in _b.context.scene.objects if x.type == "MESH"][0]
    _b.context.view_layer.objects.active = o
    for x in _b.context.scene.objects:
        x.select_set(False)
    o.select_set(True)
    _b.ops.object.transform_apply(location=True, rotation=True, scale=True)
    bm = _bm.new()
    bm.from_mesh(o.data)
    bm.faces.ensure_lookup_table()
    seen, comps, area = set(), 0, 0.0
    for f in bm.faces:
        if f.index in seen:
            continue
        comps += 1
        stack, seen = [f], seen | {f.index}
        while stack:
            cur = stack.pop()
            area += cur.calc_area()
            for e in cur.edges:
                for nf in e.link_faces:
                    if nf.index not in seen:
                        seen.add(nf.index)
                        stack.append(nf)
    bm.free()
    return {"shells": comps, "area": round(area, 6),
            "verts": len(o.data.vertices), "faces": len(o.data.polygons)}




def reset_anim_channels(ao):
    """把全部骨重置成静止：四元数单位、位移 0、缩放 1，再刷一次视图。"""
    import bpy as _b
    for pb in ao.pose.bones:
        pb.rotation_mode = "QUATERNION"
        pb.rotation_quaternion = (1, 0, 0, 0)
        pb.location = (0, 0, 0)
        pb.scale = (1, 1, 1)
    _b.context.view_layer.update()


def reset_ik_fk_scalar(arm, bones=("thigh_parent.L", "thigh_parent.R"), prop="IK_FK"):
    """清姿势并把这些骨的 IK/FK 自定义属性归 0（缺骨跳过）。"""
    import bpy as _b
    from mathutils import Matrix as _M
    for pb in arm.pose.bones:
        pb.matrix_basis = _M.Identity(4)
    for n in bones:
        if arm.pose.bones.get(n):
            arm.pose.bones[n][prop] = 0.0
    _b.context.view_layer.update()


def topn_weight(w, vi):
    """单顶点权重里最大的那一项（空给 "-", 0.0）。"""
    if not w:
        return "-", 0.0
    k = max(w, key=w.get)
    return k, w[k]


def load_glb_or_exit(path):
    """容器解析走 glbchunk；不是 GLB 就打一行并 SystemExit(2)（CLI 探针的统一失败语义）。"""
    import sys as _s
    import glbchunk
    try:
        return glbchunk.load(path)
    except (OSError, ValueError) as e:
        print(f"不是 GLB: {path}（{e}）", file=_s.stderr)
        raise SystemExit(2)


def apply_chain(arm, bones, deg_each):
    """绕世界 X 轴给链上每一节各加 deg_each：R=Mpose·Mrest⁻¹，再以 M⁻¹RM 落到 basis。

    与 `pose2` 不同：不 mute 单根，整链每节都自己动，链末累积 = N×deg。
    """
    import math as _m
    from mathutils import Matrix as _M
    R = _M.Rotation(_m.radians(deg_each), 3, "X")
    for b in bones:
        pb = arm.pose.bones.get(b)
        if pb is None:
            continue
        m = (arm.matrix_world @ pb.bone.matrix_local).to_3x3()
        pb.rotation_mode = "QUATERNION"
        pb.rotation_quaternion = (m.inverted() @ R @ m).to_quaternion()
    flush_view(1)


def main_arm():
    """按「挂了多少 mesh」选主骨架（与 pick_arm / pick_armature 判据不同，不合并）。"""
    import bpy as _b
    arms = [o for o in _b.data.objects if o.type == "ARMATURE"]
    if not arms:
        return None
    return max(arms, key=lambda a: sum(1 for m in _b.data.objects
                                       if m.type == "MESH" and m.parent == a))


def blender_bin():
    """Blender 可执行文件路径（唯一来源 blender_path.find，不在 PATH 里）。"""
    import blender_path
    return blender_path.find()


def clear_rotation(rig):
    """只把旋转归零（四元数单位），**不动** location / scale。

    与 `reset_anim_channels` 区别于后者连位移缩放一起清：这两类脚本要靠残留位移
    保留摆位，清多了读数会变。
    """
    import bpy as _b
    for pb in rig.pose.bones:
        pb.rotation_mode = "QUATERNION"
        pb.rotation_quaternion = (1, 0, 0, 0)
    _b.context.view_layer.update()


def render_and_save(scene, path):
    """刷一次视图 → 设 filepath → 渲染并落盘 → 打一行 `→ path`。

    **2026-12-11 改名**：本模块原有两份 `render_still`（`(outdir, tag, vname)` 与 `(scene, path)`），
    后者静默覆盖前者 → 3 个涂色脚本（hilite_render / paint_by_bone / show_island）调用即 TypeError。
    规范名留给文档与 test_regression 认定的 `render_still(outdir, tag, vname)`，
    这条「场景 + 绝对路径」的窄接口改叫 render_and_save。
    """
    import bpy as _b
    _b.context.view_layer.update()
    scene.render.filepath = path
    _b.ops.render.render(write_still=True)
    print("→", path)


def flush_view(n=3):
    """刷 n 次依赖图（实现下沉 pose_prims，此处保留名字给老调用方）。"""
    from pose.pose_prims import flush_view as _fv
    return _fv(n)
