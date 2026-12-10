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
from mathutils import Vector

TOL_T = 15.0
TOL_A = 60.0
XAXIS = Vector((1.0, 0.0, 0.0))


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


def pose_hinge(arm, name, deg, axis):
    """绕骨头自身 head、绕世界轴 `axis` 转 `deg` 度（世界系铰链，保持 head 不动）。"""
    import bpy
    from mathutils import Matrix
    pb = arm.pose.bones.get(name)
    if not pb:
        return
    mw = arm.matrix_world @ pb.matrix
    hw = mw.to_translation()
    rot = Matrix.Rotation(math.radians(deg), 4, Vector(tuple(axis)))
    pb.matrix = arm.matrix_world.inverted() @ (Matrix.Translation(hw) @ rot @ Matrix.Translation(-hw) @ mw)
    bpy.context.view_layer.update()
