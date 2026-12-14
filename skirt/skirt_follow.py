"""skirt_follow.py — 确定性裙骨跟随层（bone_follow）

    from skirt_follow import apply, config_id
    apply(arm, params=params)      # 场景里已有大腿姿态，本函数把腿的旋转分发到裙骨链

为什么要有（2026-12-14 裁决 P1）：现行 25 根裙骨挂在 `DEF-pelvis` 下，链上无 constraint、
无 action，腿骨运动不会传到裙骨。实测 88% 裙摆冻结（p95 0.22–0.38mm），89mm 穿透是
「腿穿过一张不动的片子」。本层补的是**基础跟随**：先保证没有物理模拟时裙子也跟腿动。

分发规则（全部确定性，无随机、无时间积分）：

  ① 方向权重  w_side = clamp(col_dir · travel_dir, 0, 1)^2
      col_dir    = 该列的径向（rest，SKIRT-ROOT head → 该列末层 head 的水平投影）
      travel_dir = 该腿末端相对 rest 的位移方向（水平投影）
      → 正对腿摆动方向的那一列全跟随，背向 0，相邻列按 cos² 衰减
      （屈曲时前方列跟随、外展时侧方列跟随，不需要为不同动作换规则）
  ② 层增益    layer_gain = (0.20, 0.35, 0.45)，三层相加 = 1.0
      → 累计到裙摆末端正好等于腿的摆角 × w_side；腰头最硬、下摆最软
  ③ 轴空间    腿的旋转取世界系增量 R = M_pose · M_rest⁻¹，再按每根裙骨自己的
      rest 基变换回骨局部系，因此不依赖骨朝向是否对齐

口径限制：
  - 只跟 `thigh`（可配 shin），不含碰撞、不含惯性/阻尼，所以不会自发摆动；
  - 参数进 `config_id`：两套参数不同的配置即使都叫 bone_follow 也不共享协议身份；
  - 本层只解决「相对运动」，列间缝隙（8 列 × 45°）与动态接触不在此件。
"""
import hashlib
import json
import math

try:                                   # 纯 python 调用方只取 config_id，不装 Blender
    from mathutils import Quaternion, Vector
except ModuleNotFoundError:            # pragma: no cover
    Quaternion = Vector = None

DEFAULT_PARAMS = {
    "mode": "bone_follow",
    "driver": "thigh",
    "include_shin": False,
    "falloff": "cos2",
    "layer_gain": [0.20, 0.35, 0.45],
    "gain_side_min": 0.0,
    "prefix": "SKIRT-",
    "root": "SKIRT-ROOT",
    "revision": "bf-2",
}


def params_of(**over):
    p = dict(DEFAULT_PARAMS)
    p.update({k: v for k, v in over.items() if v is not None})
    return p


def _canon(obj):
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def config_id(params=None):
    """驱动参数指纹（16 位十六进制）。参数不同 → 指纹不同 → 协议身份不同。"""
    p = params or DEFAULT_PARAMS
    return hashlib.sha256(_canon(p).encode("utf-8")).hexdigest()[:16]


def _columns(arm, prefix, root):
    """→ {列号: [(layer 号, bone 名, rest 世界矩阵)]}，按层号升序。"""
    cols = {}
    for b in arm.data.bones:
        if not b.name.startswith(prefix) or b.name == root:
            continue
        parts = b.name[len(prefix):].split("-")
        if len(parts) != 2:
            continue
        i, layer = int(parts[0]), int(parts[1])
        cols.setdefault(i, []).append((layer, b.name, arm.matrix_world @ b.matrix_local))
    for i in cols:
        cols[i].sort(key=lambda x: x[0])
    return cols


def _travel_dir(arm, leg_name):
    """该腿末端相对 rest 的水平位移方向（= 腿往哪边摆）。位移过小返回 None。"""
    pb = arm.pose.bones[leg_name]
    now = (arm.matrix_world @ pb.tail)
    rest = (arm.matrix_world @ arm.data.bones[leg_name].tail_local)
    v = now - rest
    v = Vector((v.x, v.y, 0.0))
    return v.normalized() if v.length > 1e-5 else None


def _world_delta(arm, bone_name):
    """腿骨相对 rest 的世界系旋转增量 → (axis_world, angle_rad)。"""
    pb = arm.pose.bones[bone_name]
    m_pose = arm.matrix_world @ pb.matrix
    m_rest = arm.matrix_world @ arm.data.bones[bone_name].matrix_local
    q = (m_pose.to_quaternion() @ m_rest.to_quaternion().inverted())
    q.normalize()
    ax, ang = q.to_axis_angle()
    return ax, ang


def apply(arm, params=None, legs=("DEF-thigh.L", "DEF-thigh.R"), lat=(1.0, 0.0, 0.0)):
    """把腿的旋转分发到裙骨链。返回每条裙骨的 {col, layer, w, deg}（便于测试与留证）。"""
    if Vector is None:
        raise RuntimeError("apply() 必须在 Blender 里跑（缺 mathutils）")
    p = params or DEFAULT_PARAMS
    lat = Vector(lat).normalized()
    cols = _columns(arm, p["prefix"], p["root"])
    if not cols:
        raise RuntimeError("场景里没有 %s* 裙骨列" % p["prefix"])
    legs = [n for n in legs if n in arm.data.bones]
    deltas = []
    for nm in legs:
        ax, ang = _world_delta(arm, nm)
        sd = _travel_dir(arm, nm)
        if ang > 1e-6 and sd is not None:
            deltas.append((nm, ax, ang, sd))
    gains = list(p["layer_gain"])
    if len(gains) != 3:
        raise ValueError("layer_gain 必须是三层")
    if abs(sum(gains) - 1.0) > 1e-6:
        raise ValueError("layer_gain 必须相加等于 1.0（否则末端到不了腿的摆角）")

    report = []
    root_head = (arm.matrix_world @ arm.data.bones[p["root"]].matrix_local).to_translation()
    for i, chain in cols.items():
        hem = chain[-1][2].to_translation()
        col_dir = Vector((hem.x - root_head.x, hem.y - root_head.y, 0.0))
        if col_dir.length < 1e-6:
            continue
        col_dir.normalize()
        for layer, bname, m_rest in chain:
            ax = Vector((0.0, 0.0, 1.0))
            total = 0.0
            best = None
            for _nm, w_ax, w_ang, sd in deltas:
                w = max(p["gain_side_min"], min(1.0, col_dir.dot(sd)))
                w = w * w if p["falloff"] == "cos2" else w
                if best is None or w > best[0]:
                    best = (w, w_ax, w_ang)
            if best and best[0] > 1e-6:
                w, w_ax, w_ang = best
                total = w * w_ang * gains[layer]
                ax = w_ax
            if total <= 1e-9:
                arm.pose.bones[bname].rotation_quaternion = Quaternion((1.0, 0.0, 0.0, 0.0))
            else:
                basis = (arm.matrix_world @ m_rest).to_3x3()
                ax_local = (basis.inverted() @ ax).normalized()
                arm.pose.bones[bname].rotation_quaternion = Quaternion(ax_local, total)
            report.append({"col": i, "layer": layer, "bone": bname,
                           "w_side": round(best[0], 3) if best else 0.0,
                           "deg": round(math.degrees(total), 3)})
    return report