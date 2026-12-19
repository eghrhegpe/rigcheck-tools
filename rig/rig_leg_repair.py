"""已分区的直立 STUB 人形腿链修复。由 rig_stub --repair-legs 显式调用。"""
import math
from pathlib import Path

from joint.joint_prior import BROKEN, KNEE_FRAC, frac


def eligible(lengths):
    """仅处理双侧大腿过短，缺段、单侧异常和正常骨架均不改。"""
    return len(lengths) == 2 and all(
        all(math.isfinite(x) and x > 0 for x in pair)
        and frac(*pair) < KNEE_FRAC - BROKEN for pair in lengths
    )


def _smooth(lo, hi, x):
    u = min(1., max(0., (x - lo) / (hi - lo)))
    return u * u * (3 - 2 * u)


def lower_weights(x, y, z, side, limb, original):
    """坐标按全高归一化，x 为到中线的距离，+y 朝后。裙与腿共享髋部过渡。"""
    follow = 1 - _smooth(.32, .48, z)
    follow *= 1 - _smooth(.25, .47, z) * (1 - _smooth(0, .15, x))
    if limb:
        foot = 1 - _smooth(.030, .081, z)
        thigh = _smooth(.197, .303, z)
    else:
        # 后摆和外侧少跟腿，不让膝踝直接拖动裙摆。
        follow *= (1 - _smooth(.039, .158, y)) * (1 - .45 * _smooth(.085, .162, x))
        foot, thigh = 0., 1.
    # STUB 的 hips 与 spine 共轴。沿高度分配剩余躯干权重，避免腰线突变。
    spine = .5 * _smooth(.255, .405, z) * (1 - follow)
    weights = {"DEF-hips": 1 - follow - spine,
               "DEF-spine": spine,
               "DEF-thigh." + side: follow * thigh,
               "DEF-shin." + side: follow * (1 - thigh) * (1 - foot),
               "DEF-foot." + side: follow * (1 - thigh) * foot}
    blend = 0 if limb else _smooth(.478, .5, z)
    for k in weights:
        weights[k] *= 1 - blend
    for k, value in original.items():
        weights[k] = weights.get(k, 0.) + blend * value
    keep = sorted(((k, w) for k, w in weights.items() if w > 1e-6),
                  key=lambda item: (-item[1], item[0]))[:4]
    total = sum(w for _, w in keep)
    if not total:
        raise ValueError("腰部过渡带缺少原权重")
    return {k: w / total for k, w in keep}


def _zone(name):
    for prefix in ("leg_L", "leg_R", "body_lo", "cloth_skirt"):
        if name == prefix or name.startswith(prefix + "_"):
            return prefix
    return None


def repair(src, out):
    """只生成新文件。拒绝不适用的工程，避免碰到已验收的 rig。"""
    import bpy
    from mathutils import Vector

    source, dest = Path(src).resolve(), Path(out).resolve()
    if source.suffix != ".blend" or dest.suffix != ".blend" or dest.exists():
        raise ValueError("需要 .blend 输入和不存在的 .blend 输出路径")
    bpy.ops.wm.open_mainfile(filepath=str(source), use_scripts=False)
    arms = [o for o in bpy.context.scene.objects if o.type == 'ARMATURE']
    if len(arms) != 1:
        raise ValueError("需要单骨架")
    arm = arms[0]
    bones = arm.data.bones
    keys = ["DEF-" + part + "." + s for s in "LR" for part in ("thigh", "shin", "foot")]
    if (len(bones) != 19 or arm.data.users != 1 or
            any(n not in bones for n in keys + ["DEF-hips", "DEF-spine"])):
        raise ValueError("只支持 19 骨 STUB 人形")
    for side in "LR":
        thigh, shin, foot = [bones["DEF-" + name + "." + side] for name in ("thigh", "shin", "foot")]
        if thigh.parent != bones["DEF-hips"] or shin.parent != thigh or foot.parent != shin:
            raise ValueError("腿链父级不符合 STUB")
    lengths = [(bones["DEF-thigh." + s].length, bones["DEF-shin." + s].length) for s in "LR"]
    if not eligible(lengths):
        raise ValueError("未命中双侧大腿严重偏短条件")
    if arm.animation_data or any(p.constraints or not p.matrix_basis.is_identity for p in arm.pose.bones):
        raise ValueError("需要无动画、无约束的静止骨架")
    meshes = [o for o in bpy.context.scene.objects if o.type == 'MESH' and o.find_armature() == arm]
    if not {"leg_L", "leg_R", "body_lo"} <= {_zone(o.name) for o in meshes}:
        raise ValueError("需要左右腿和下身分区")
    inv = arm.matrix_world.inverted()
    local = {o: inv @ o.matrix_world for o in meshes}
    heights = [(local[o] @ v.co).z for o in meshes for v in o.data.vertices]
    floor = min(heights)
    height = max(heights) - floor
    ankles = [bones["DEF-foot." + s].head_local.copy() for s in "LR"]
    mid = (ankles[0] + ankles[1]) / 2
    lateral = ankles[0] - ankles[1]
    lateral.z = 0
    if not (.04 * height < lateral.length < .22 * height and
            all(.02 * height < p.z - floor < .11 * height for p in ankles)):
        raise ValueError("踝位或朝向异常")
    lateral.normalize()
    back = Vector((0, 0, 1)).cross(lateral)
    if any((bones["DEF-foot." + s].tail_local - bones["DEF-foot." + s].head_local).dot(back) >= 0 for s in "LR"):
        raise ValueError("足尖与左右轴不匹配")
    # 先完成分区检查和权重规划，再进入编辑模式。坐标均在骨架空间。
    plan = []
    for obj in meshes:
        zone = _zone(obj.name)
        if not zone:
            continue
        if obj.data.users != 1 or any(g.lock_weight for g in obj.vertex_groups if g.name in bones):
            raise ValueError("不修改共享网格或锁定的骨权重")
        limb = zone.startswith("leg")
        for vertex in obj.data.vertices:
            point = local[obj] @ vertex.co
            z = (point.z - floor) / height
            x = (point - mid).dot(lateral) / height
            y = (point - mid).dot(back) / height + .012
            side = zone[-1] if limb else ("L" if x > 0 else "R")
            if limb and (z >= .5 or (x if side == "L" else -x) < -.01):
                raise ValueError("腿部跨侧或分区过高")
            if z >= .5:
                continue
            old = {obj.vertex_groups[g.group].name: g.weight for g in vertex.groups
                   if obj.vertex_groups[g.group].name in bones}
            plan.append((obj, vertex.index, old, lower_weights(abs(x), y, z, side, limb, old)))

    bpy.ops.object.select_all(action="DESELECT")
    bpy.context.view_layer.objects.active = arm
    arm.hide_set(False)
    arm.select_set(True)
    bpy.ops.object.mode_set(mode='EDIT')
    try:
        for side, sign in [('L', 1), ('R', -1)]:
            thigh, shin, foot = [arm.data.edit_bones['DEF-' + k + '.' + side]
                                 for k in ('thigh', 'shin', 'foot')]
            thigh.use_connect = False
            hip = mid + height * (.050 * sign * lateral - .002 * back)
            hip.z = floor + .456 * height
            knee = mid + height * (.049 * sign * lateral - .004 * back)
            knee.z = hip.z + KNEE_FRAC * (foot.head.z - hip.z)
            thigh.head, thigh.tail = hip, knee
            shin.head, shin.tail = knee, foot.head.copy()
    finally:
        bpy.ops.object.mode_set(mode='OBJECT')
    for obj, idx, old, new in plan:
        for name in old.keys() - new.keys():
            obj.vertex_groups[name].remove([idx])
        for name, weight in new.items():
            group = obj.vertex_groups.get(name) or obj.vertex_groups.new(name=name)
            group.add([idx], weight, 'REPLACE')
    if dest.exists() or "FINISHED" not in bpy.ops.wm.save_as_mainfile(filepath=str(dest), copy=True):
        raise ValueError("没有写出新工程")
    print(f"LEG_REPAIR vertices={len(plan)} out={dest}")
