# -*- coding: utf-8 -*-
"""bone_trim.py — 收长骨：只改 shoulder/breast/pelvis 的骨长，方向与头部不动

    blender -b -P _rigcheck/bone_trim.py -- --glb x.glb [--out y.glb] [--apply]

为什么安全：这三组在 Tripo 骨架里是**无父无子**的独立 DEF 骨（只出变换、不挂层级），
骨长不进入骨骼矩阵（matrix_local 只含 head 与朝向），所以缩放尾端不改蒙皮、不动子骨。
目标长度按同部位宽度取一半：肩=0.5×双上臂头距，胸=0.5×双胸骨根距，盆=0.5×双大腿头距。

2026-12-19 安全契约（审查 P0：旧版只在 print 里打印 child/parent，没有强制）——`--apply` 必须全部满足：
  1. 目标骨存在、是 DEF-*、**无父无子**（不满足 ⇒ 整批拒绝，退出码 2（refused/未执行），不修改任何骨）；
  2. 只允许**变短**（tgt < 旧长）；变长的项跳过、不入计划；
  3. `--out` 不得与输入 GLB 同路径（解析真实路径后比较，相同 ⇒ 拒绝，退出码 2）；
  4. 修改后逐项验证：非目标骨 matrix_local 不变、目标骨 head 与朝向不变、目标骨长 = tgt、
     全部蒙皮网格的求值顶点形变不变。任一不过 ⇒ 不导出，退出码 1（asset_fail）；
  5. 导出时 `export_animations=True`（旧代码显式 False 会把已有动画丢掉）。
不带 `--apply` 只打印计划，不改任何东西。
"""
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import bpy, os, sys
from mathutils import Vector
from bone_geom import pick_armature  # noqa: E402  （第六轮：族内唯一选骨架口径）


def build_targets(B):
    """按同部位宽度一半算目标长度（只依赖 rest 头位置）。"""
    def head(n):
        return B[n].head_local if n in B else None

    def span(a, b):
        ha, hb = head(a), head(b)
        return (ha - hb).length if (ha and hb) else 0.0

    w_arm = 0.5 * span("DEF-upper_arm.L", "DEF-upper_arm.R")
    w_breast = 0.5 * span("DEF-breast.L", "DEF-breast.R")
    w_leg = 0.5 * span("DEF-thigh.L", "DEF-thigh.R")
    return {
        "DEF-shoulder.L": w_arm, "DEF-shoulder.R": w_arm,
        "DEF-breast.L": w_breast, "DEF-breast.R": w_breast,
        "DEF-pelvis.L": w_leg, "DEF-pelvis.R": w_leg,
    }


def plan_trim(B):
    """返回 (plan, skipped, violations)。plan={骨名: 新长度}；violations 非空 ⇒ 整批拒绝。"""
    targets = build_targets(B)
    plan, skipped, violations = {}, [], []
    for n, tgt in targets.items():
        b = B.get(n)
        if b is None:
            continue
        if not n.startswith("DEF-"):
            violations.append("%s 非 DEF 骨" % n)
            continue
        if b.parent is not None or len(b.children) > 0:
            violations.append("%s 有父/子（parent=%s child=%d）——无父无子是本工具的安全前提" % (
                n, b.parent.name if b.parent else "None", len(b.children)))
            continue
        if tgt <= 1e-4:
            continue
        old = (b.tail_local - b.head_local).length
        if tgt >= old - 1e-6:
            skipped.append((n, old, tgt))       # 只许收短，不许加长
            continue
        plan[n] = tgt
    return plan, skipped, violations


def _eval_snapshot(arm):
    """全部绑定网格的求值顶点（局部坐标）快照：用于验证改骨长没有改变形变。"""
    from riglib import mesh_children
    dg = bpy.context.evaluated_depsgraph_get()
    snap = {}
    for ob in mesh_children(arm):
        ev = ob.evaluated_get(dg)
        me = ev.to_mesh()
        try:
            co = [tuple(v.co) for v in me.vertices]
        finally:
            ev.to_mesh_clear()
        snap[ob.name] = co
    return snap


def _same_path(a, b):
    try:
        if os.path.exists(a) and os.path.exists(b):
            return os.path.samefile(a, b)
    except OSError:
        pass
    return os.path.realpath(os.path.abspath(a)) == os.path.realpath(os.path.abspath(b))


def _argv():
    """声明式取参（第六轮）：旧手写 kv 在 `--glb` 落单时会 argv[i+1] IndexError。"""
    from core.cli import spec
    o = spec(defaults={"glb": "", "out": "", "apply": False},
             options={"glb": "glb", "out": "out"}, flags={"apply": ("apply", True)})
    return o["glb"], o["out"], bool(o["apply"])


def main():
    glb, out, apply = _argv()
    if not glb:
        print("NEED_GLB", file=sys.stderr)
        return 2
    if apply and out and _same_path(glb, out):
        print("TRIM_REFUSED --out 与输入 GLB 同路径（不允许覆盖原资产）", file=sys.stderr)
        return 2          # refused/未执行（第三轮对齐 gate_rc：2=usage_error，不再用 4）

    if not os.path.exists(glb):
        print("TRIM_REFUSED 输入 GLB 不存在: %s" % glb, file=sys.stderr)
        return 2
    bpy.ops.wm.read_factory_settings(use_empty=True)
    try:
        bpy.ops.import_scene.gltf(filepath=glb)
    except Exception as e:
        print("TRIM_REFUSED 导入 GLB 失败: %s" % e, file=sys.stderr)
        return 2
    arm = pick_armature(default=None)   # 第六轮：不再 next() 取场景第一个骨架（空场景 StopIteration）
    if arm is None:
        print("NO_ARMATURE", file=sys.stderr)
        return 2
    B = arm.data.bones

    plan, skipped, violations = plan_trim(B)
    for n, tgt in plan.items():
        b = B[n]
        old = (b.tail_local - b.head_local).length
        print("TRIM %-16s %6.1f -> %6.1f mm  (child=%d parent=%s)"
              % (n, old * 1000, tgt * 1000, len(b.children), b.parent.name if b.parent else "None"))
    for n, old, tgt in skipped:
        print("TRIM_SKIP %-16s %6.1f -> %6.1f mm（目标不短于旧长，不收）"
              % (n, old * 1000, tgt * 1000))
    if violations:
        for v in violations:
            print("TRIM_REFUSED " + v, file=sys.stderr)
        print("TRIM_REFUSED 前置条件不满足，未修改任何骨", file=sys.stderr)
        return 2          # refused/未执行（第三轮对齐 gate_rc：2=usage_error，不再用 4）
    changed = 0
    if apply and plan:
        # 修改前快照
        pre = {b.name: (b.matrix_local.copy(), b.head_local.copy(), b.tail_local.copy())
               for b in B}
        snap_before = _eval_snapshot(arm)

        bpy.context.view_layer.objects.active = arm
        arm.select_set(True)
        bpy.ops.object.mode_set(mode="EDIT")
        for n, tgt in plan.items():
            eb = arm.data.edit_bones.get(n)
            if eb:
                eb.tail = eb.head + (eb.tail - eb.head).normalized() * tgt
                changed += 1
        bpy.ops.object.mode_set(mode="OBJECT")
        bpy.context.view_layer.update()
        B2 = arm.data.bones

        # 修改后验证（任一不过就不导出）
        bad = []
        if changed != len(plan):
            bad.append("changed=%d != plan=%d" % (changed, len(plan)))
        for b in B2:
            m0, h0, _t0 = pre[b.name]
            if b.name in plan:
                if (b.head_local - h0).length > 1e-6:
                    bad.append("%s head 被移动" % b.name)
                d0 = (pre[b.name][2] - h0).normalized()
                d1 = (b.tail_local - b.head_local).normalized()
                if d0.dot(d1) < 1.0 - 1e-6:
                    bad.append("%s 朝向变了 (dot=%.6f)" % (b.name, d0.dot(d1)))
                if abs((b.tail_local - b.head_local).length - plan[b.name]) > 1e-5:
                    bad.append("%s 骨长未达到目标" % b.name)
            else:
                # 非目标骨：matrix_local 必须逐元素不变
                for r in range(4):
                    for c in range(4):
                        if abs(b.matrix_local[r][c] - m0[r][c]) > 1e-6:
                            bad.append("%s matrix_local[%d][%d] 变了" % (b.name, r, c))
                            break
        snap_after = _eval_snapshot(arm)
        if set(snap_before) != set(snap_after):
            bad.append("绑定网格集合变了")
        for k in snap_before:
            a, b2 = snap_before[k], snap_after.get(k, [])
            if len(a) != len(b2):
                bad.append("%s 顶点数变了" % k)
                continue
            mx = 0.0
            for p, q in zip(a, b2):
                mx = max(mx, max(abs(p[i] - q[i]) for i in range(3)))
            if mx > 1e-6:
                bad.append("%s 蒙皮形变变了 max=%.3g" % (k, mx))
        if bad:
            for x in bad[:12]:
                print("TRIM_VERIFY_FAIL " + x, file=sys.stderr)
            print("TRIM_VERIFY_FAIL %d 项，放弃导出" % len(bad), file=sys.stderr)
            return 1          # 产物校验失败 = asset_fail（第三轮对齐 core.verdict.RC，不再用 3）
        print("TRIMMED_OK %d" % changed)
        if out:
            bpy.ops.export_scene.gltf(filepath=out, export_format="GLB", use_selection=False,
                                      export_apply=False, export_animations=True)
            print("EXPORT %s" % out)
    return 0


if __name__ == "__main__":
    from core.verdict import emit_rc  # noqa: E402  （判决出口：core/verdict.py）
    raise SystemExit(emit_rc(main()))
