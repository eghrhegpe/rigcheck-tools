# -*- coding: utf-8 -*-
"""足部接触约束纯逻辑（Experiment A）：目标地面修正、根节点可达性偏移、周期曲线平滑。

不依赖 bpy；骨骼姿态与蒙皮由调用方执行。保持骨长不变：这里只产生平移量
（脚踝目标 z 修正 / 根节点 z 偏移），不缩放骨长，也不引入腿部伸缩。
"""
from __future__ import annotations

import math


def _clamp(x, lo, hi):
    return max(float(lo), min(float(hi), float(x)))


def target_ground_correction(target, sole_z, ground=0.0, max_correction=None):
    """按当前脚底实测高度修正脚踝目标 z，使脚底落在 ground 平面。

    返回 (修正后 target tuple, 施加的 dz)。刚体平移假设下脚底随脚踝同量移动。
    """
    dz = float(ground) - float(sole_z)
    if max_correction is not None:
        dz = _clamp(dz, -abs(float(max_correction)), abs(float(max_correction)))
    return (float(target[0]), float(target[1]), float(target[2]) + dz), dz


def solve_root_offset(hip_z, contacts, max_offset=0.02, reach_ratio=0.999):
    """根据接触目标与骨长求根节点 z 偏移，使所有接触点可达。

    contacts: iterable of dict(side, target=(x,y,z), hip_xy=(x,y), leg_length=float)
    返回 {"delta_z", "required_hip_z", "unreachable"}；骨长不参与缩放，原样保留。
    根节点高度取所有接触约束允许的最高髋高（min_s [target_z + sqrt(reach² - h²)]），
    再与当前 hip_z 求差并夹到 ±max_offset。
    """
    allowed = []
    unreachable = []
    for c in contacts or ():
        side = c.get("side", "?")
        tx, ty, tz = (float(v) for v in c["target"])
        hx, hy = (float(v) for v in c.get("hip_xy", (0.0, 0.0)))
        length = float(c["leg_length"])
        horiz = math.hypot(tx - hx, ty - hy)
        reach = max(0.0, float(reach_ratio) * length)
        if horiz > reach:
            unreachable.append(str(side))
            # 水平距离已超出腿长：根节点垂直方向无法补救，保留最低允许高度
            allowed.append(tz)
            continue
        allowed.append(tz + math.sqrt(max(reach * reach - horiz * horiz, 0.0)))
    if not allowed:
        return {"delta_z": 0.0, "required_hip_z": float(hip_z), "unreachable": []}
    required_hip_z = min(allowed)
    # 只有当前髋高超过可达上界才下移根节点；髋本来就低时让膝继续弯曲，不做无意义抬升。
    need = min(0.0, required_hip_z - float(hip_z))
    delta = _clamp(need, -abs(float(max_offset)), abs(float(max_offset)))
    return {"delta_z": delta, "required_hip_z": required_hip_z, "unreachable": sorted(unreachable)}


def solve_contact_plan(hip_z, contacts, max_offset=0.02, reach_ratio=0.999, ground=0.0):
    """单帧接触计划：先做脚底→脚踝目标修正，再按修正目标求根节点可达性偏移。

    contacts 可含 sole_z（当前脚底实测高度）；不含则视为无脚底误差。
    返回 {"targets": {side: (x,y,z)}, "contact_corrections": {side: dz},
          "root_delta_z": float, "required_hip_z": float, "unreachable": [...]}。
    """
    adjusted = []
    targets = {}
    corrections = {}
    for c in contacts or ():
        side = str(c.get("side", "?"))
        tgt = tuple(float(v) for v in c["target"])
        dz = 0.0
        if c.get("sole_z") is not None:
            tgt, dz = target_ground_correction(tgt, c["sole_z"], ground=ground,
                                               max_correction=c.get("max_correction"))
        targets[side] = tgt
        corrections[side] = dz
        row = dict(c)
        row["target"] = tgt
        adjusted.append(row)
    root = solve_root_offset(hip_z, adjusted, max_offset=max_offset, reach_ratio=reach_ratio)
    return {"targets": targets, "contact_corrections": corrections,
            "root_delta_z": root["delta_z"], "required_hip_z": root["required_hip_z"],
            "unreachable": root["unreachable"]}


def smooth_offsets(offsets, passes=2, max_step=None, periodic=True):
    """对根节点偏移曲线做保守平滑（3 点二项滤波），再限制相邻变化量。

    periodic=True 时用于循环步态（首尾相邻）；False 时端点为边界。
    """
    vals = [float(v) for v in (offsets or ())]
    n = len(vals)
    if n <= 1:
        return vals
    for _ in range(max(0, int(passes))):
        nxt = list(vals)
        for i in range(n):
            if periodic:
                a, b = vals[(i - 1) % n], vals[(i + 1) % n]
            else:
                a = vals[max(i - 1, 0)]
                b = vals[min(i + 1, n - 1)]
            nxt[i] = 0.25 * a + 0.5 * vals[i] + 0.25 * b
        vals = nxt
    if max_step is not None:
        step = abs(float(max_step))
        # 双向限幅，端点/周期均保证相邻差不超过 step
        for i in range(1, n):
            vals[i] = min(max(vals[i], vals[i - 1] - step), vals[i - 1] + step)
        if periodic and n > 1:
            for i in range(n - 2, -1, -1):
                vals[i] = min(max(vals[i], vals[i + 1] - step), vals[i + 1] + step)
            # 收敛首尾（可能因双向修整仍略超，再做一轮）
            for i in range(n):
                j = (i + 1) % n
                d = vals[j] - vals[i]
                if abs(d) > step:
                    fix = (abs(d) - step) * (1.0 if d > 0 else -1.0) * 0.5
                    vals[i] += fix
                    vals[j] -= fix
    return vals
