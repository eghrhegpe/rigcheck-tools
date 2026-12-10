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
