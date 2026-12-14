"""姿态闸门：只放行 T-pose，其余一律拒绝进入骨架/权重管线（§二十.149）。

判据（两条独立，任一可得结论）：
  A. 分件法：存在 `arm_L_01` / `arm_R_01` 命名分件时，用其顶点跨度方向与 ±X 的夹角。
  B. 骨骼法：用 upper_arm.head → hand.head 的方向与 ±X 的夹角。
分级：
  T_POSE      夹角 ≤ TOL_T   （默认 15°）
  A_POSE      TOL_T < 夹角 ≤ 60°
  NONSTANDARD 其余 / 取不到方向
A-pose 的手臂与躯干互相遮挡，顶点归属本身有二义；用它做基准会把歧义固化进基线。
"""
import math

try:                       # mathutils 只在 bpy 里；纯函数（阈值/判据）要在系统 python 下可 import
    from mathutils import Vector
except ModuleNotFoundError:    # pragma: no cover
    Vector = None

TOL_T = 15.0
TOL_A = 60.0
XAXIS = Vector((1.0, 0.0, 0.0)) if Vector is not None else (1.0, 0.0, 0.0)


def _ang(v):
    if v is None or v.length < 1e-9:
        return None
    u = v.normalized()
    c = max(-1.0, min(1.0, abs(u.dot(XAXIS))))
    return math.degrees(math.acos(c))


def _part_axis(obj):
    M = obj.matrix_world
    pts = [M @ v.co for v in obj.data.vertices]
    if len(pts) < 8:
        return None
    c = sum(pts, Vector()) / len(pts)
    # 主轴用极值点差分（横向伸展的手臂，端点差即轴向）
    far = max(pts, key=lambda p: (p - c).length)
    near = min(pts, key=lambda p: (p - c).length)
    return far - near


def classify(rig):
    """返回 dict(pose, angle_L, angle_R, src, note)。"""
    aL = aR = None
    src = None
    for side, key in (("L", "arm_L_01"), ("R", "arm_R_01")):
        import bpy
        o = bpy.data.objects.get(key)
        if o is not None and o.type == "MESH":
            a = _ang(_part_axis(o))
            if side == "L":
                aL = a
            else:
                aR = a
            src = "parts"
    if aL is None and aR is None:
        src = "bones"
        mw = rig.matrix_world
        for side in "LR":
            b = rig.data.bones.get("DEF-upper_arm." + side)
            h = rig.data.bones.get("DEF-hand." + side)
            if b is None or h is None:
                continue
            v = (mw @ h.head_local) - (mw @ b.head_local)
            a = _ang(v)
            if side == "L":
                aL = a
            else:
                aR = a
    vals = [a for a in (aL, aR) if a is not None]
    if not vals:
        return dict(pose="NONSTANDARD", angle_L=aL, angle_R=aR, src=src, note="no_axis")
    m = max(vals)
    pose = "T_POSE" if m <= TOL_T else ("A_POSE" if m <= TOL_A else "NONSTANDARD")
    return dict(pose=pose, angle_L=None if aL is None else round(aL, 1),
                angle_R=None if aR is None else round(aR, 1), src=src,
                note="max=%.1fdeg" % m)


def require_tpose(rig, tag=""):
    """管线入口调用：非 T_POSE 直接返回 False（调用方应 exit 4）。"""
    r = classify(rig)
    r["tag"] = tag
    r["ok"] = r["pose"] == "T_POSE"
    return r


# ---------------------------------------------------------------- 摆姿原语（唯一实现）
# 这些是"探针/QA 摆一个已知角度"的最小动作：曾被 skirt_* 5 份 `setpose` 与 2 份 `hinge` 各写一遍。
# 语义刻意保持"笨"——重置到静息、只动一根骨；不要在这里加自动 IK、不要顺手 mute 别的骨。

def reset_pose(arm):
    """所有 pose bone 回到静息，并静音所有约束（探针要的是纯 FK 输入）。"""
    import bpy
    from mathutils import Matrix
    for pb in arm.pose.bones:
        pb.matrix_basis = Matrix.Identity(4)
        for c in pb.constraints:
            c.mute = True
    bpy.context.view_layer.update()


def set_bone_euler(arm, name, x_deg=0.0, y_deg=0.0, z_deg=0.0):
    """把一根骨设成 XYZ 欧拉（度）并更新视图。骨名不存在时静默跳过（老实现就是这样）。"""
    import bpy
    pb = arm.pose.bones.get(name)
    if not pb:
        return
    pb.rotation_mode = "XYZ"
    pb.rotation_euler = (math.radians(x_deg), math.radians(y_deg), math.radians(z_deg))
    bpy.context.view_layer.update()


def pose_one_bone(arm, name="DEF-thigh.L", deg=0.0):
    """清基础姿态后只摆一根骨（X 轴度数）。5 个 skirt 探针共用的 `setpose` 口径。

    此前 skirt_batch_recheck / skirt_collide_isl / skirt_mode_qa / skirt_ring_bind
    以及 skirt_* 一族各写一遍同名函数，函数体逐字相同。收在这里是为了让
    「先 reset_pose 再 set_bone_euler」这个顺序只有一处定义——顺序反了，
    单骨测试读数会带着上一帧的残留。
    """
    reset_pose(arm)
    set_bone_euler(arm, name, deg)


def is_leg_group(name, leg_bones=()):
    """这个顶点组名是不是「腿」。先认显式腿骨名，再退回历史关键词（大小写不敏感）。

    历史件（tripo_part）：`L_Thigh` / `L_Calf` / `L_Foot` / `L_ToeBase`（首字母 L/R）；
    换名件（miko）：`DEF-thigh.L` / `DEF-shin.L` / `DEF-foot.L` / `DEF-toe.L`（后缀 .L/.R）。
    2026-12-14 从 pose_sweep 提出来：第二探测器原来只认大驼峰，换名件腿顶点集为空 → 量不到。
    """
    if name in set(leg_bones):
        return True
    n = name.lower()
    if not any(k in n for k in ("thigh", "calf", "shin", "foot", "toe")):
        return False
    return name[:1] in "LR" or ".L" in name or ".R" in name


def pose_hinge(arm, name, deg, axis):
    """绕骨头自身 head、绕世界轴 `axis` 转 `deg` 度（世界系铰链，保持 head 不动）。

    `axis` 收 "X" / "Y" / "Z" 字符串或三元组——`skirt_cascade_probe` 的用例表用字符串，
    原来各自抄了一份 `rot_w`；字符串归一在这里做，避免调用方再分叉。
    """
    import bpy
    from mathutils import Matrix
    pb = arm.pose.bones.get(name)
    if not pb:
        return
    if isinstance(axis, str):
        axis = {"X": (1.0, 0.0, 0.0), "Y": (0.0, 1.0, 0.0),
                "Z": (0.0, 0.0, 1.0)}[axis.upper()]
    mw = arm.matrix_world @ pb.matrix
    hw = mw.to_translation()
    rot = Matrix.Rotation(math.radians(deg), 4, Vector(tuple(axis)))
    pb.matrix = arm.matrix_world.inverted() @ (Matrix.Translation(hw) @ rot @ Matrix.Translation(-hw) @ mw)
    bpy.context.view_layer.update()


# ---------------------------------------------------------------- 底姿 + 叠加角（唯一实现）
# 2026-12-11（批22）：`pose_sweep._pose2 / _pose2_xyz / _pose_base_only` + `sweep`/`sweep_union`
# 各有一份"把 BASE 底姿铺到所有骨上、再叠扫描角"的循环，共 6 份；`heat_dump` / `weight_heat` /
# `spike_saliency` 里还各抄了一份不带 mute 的。九处同一语义，只留这里一份。
# 约束静音用注入的 `mute_fn`（`pose_util.mute`），因为 core 不 import 根级模块 —— 层级得单向。

def apply_base(arm, base, mute_fn=None):
    """把底姿 `{骨名: 局部四元数}` 铺到骨上，返回真正铺到的骨数。

    为什么必须铺满整条臂：只摆目标骨的话，另一条臂还交叉在 rest 上，扫出来的边比不可比
    （丛雨的输入资产 rest 就是交叉手，见 `tpose_base` 的注释）。
    `mute_fn` 为 None 时不静音（旧 `sweep` / `_pose_base_only` 的口径）；
    传 `pose_util.mute` 则与旧 `_pose2` 同口径（否则底姿被 COPY_TRANSFORMS 盖回 rest）。
    """
    n = 0
    for name, q in (base or {}).items():
        pb = arm.pose.bones.get(name)
        if pb is None:
            continue
        if mute_fn is not None:
            mute_fn(pb)
        pb.rotation_mode = "QUATERNION"
        pb.rotation_quaternion = q
        n += 1
    return n


def apply_deg(arm, bone, ax_deg=0.0, ay_deg=0.0, az_deg=0.0, base=None, mute_fn=None):
    """先铺底姿，再在目标骨上叠 (ax, ay, az) 度；骨不存在返回 False。

    两条分支严格照旧：
      · 目标骨**不在**底姿里 → `rotation_mode="XYZ"` + 欧拉角（旧 `_pose2` 的 else 分支）
      · 在底姿里 → `quaternion = base · Euler(ax,ay,az)`，即绕**摆开后的骨**转（旧注释的原话）
    `_pose2` 就是 `ay_deg=0` 的特例：`Euler((ax, 0, 0))` 在 XYZ 下与 `Euler((ax,0,az))` 同构，
    但为了逐位相等，这里仍按同一个构造式走。
    """
    if base:
        apply_base(arm, base, mute_fn)
    pb = arm.pose.bones.get(bone)
    if pb is None:
        return False
    if mute_fn is not None:
        mute_fn(pb)
    q_base = (base or {}).get(bone)
    if q_base is None:
        pb.rotation_mode = "XYZ"
        pb.rotation_euler = (math.radians(ax_deg), math.radians(ay_deg), math.radians(az_deg))
    else:
        from mathutils import Euler
        qd = Euler((math.radians(ax_deg), math.radians(ay_deg), math.radians(az_deg)),
                   "XYZ").to_quaternion()
        pb.rotation_mode = "QUATERNION"
        pb.rotation_quaternion = q_base @ qd
    return True
