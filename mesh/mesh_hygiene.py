# AI生成
"""mesh_hygiene.py — 网格法线卫生：量「朝向混乱」并修掉

为什么存在（2026-12-11）：
  交付件头发在 STUDIO 光照下有整片方块状暗斑，看着像「头顶裂了」。三种解释逐一排除：
  权重撕裂（半链壳边长最大变 1.6mm，不够）、z-fighting（层间距中位 2.8mm，不是共面）、
  曾经判成**面法线朝向混乱**：6782 个面里 34% 朝内，背面朝光就压暗。**这个判断已被实测否掉**
  （2026-12-11，cavity×法线 4 组同机位：暗像素 6.61/6.15/6.59/6.18%），真因是发卡层之间的
  缝+内侧无光。本工具保留为「量+可选修」，不要默认接进构建：整片翻面在引擎里可能更糟。
  FLAT 单色干净、开 backface culling 干净 —— 两条都指向法线。修一次就干净，几何/权重/骨零改动。

口径（不靠「朝内/朝外」这种含糊说法，分两个独立可测的量）：
  · mixed ：同一连通壳内法线互相打架（面积加权主方向一致性 < COH_MIN）—— 渲染就是一块块暗斑；
  · flipped：壳内一致，但整片朝里（主方向 · (壳质心 - 参考点) < 0）—— 整张卡翻面。
  两者都按**面积**统计，不按面数：大卡翻一张就够显眼，小碎卡翻十张也看不见。
参考点默认取 Head 骨 head_local（头发绕颅骨生长，朝外 = 远离头心）；非发件用自身包围盒中心。

用法：
  python3 _rigcheck/mesh_hygiene.py <blend> [--fix] [--inplace|--save PATH] [--json] [--strict]
退出码：0 干净/已修；3 有脏（--strict 且未 --fix）；2 输入错。
"""
from __future__ import annotations
import os as _rc_os, sys as _rc_sys  # noqa: E402  run_capture 引导：确保 _rigcheck 在 sys.path
_rc_sys.path.insert(0, _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__))))  # noqa: E402
from proc_io import run_capture  # noqa: E402


import argparse
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
# Blender 可执行文件走唯一实现（blender_path，R9-F4）：硬编码安装位换机器就崩，
# 而这里是"外层普通 python 编排、内层 blender -P 本文件"的双模脚本，路径错了只在真跑时炸。
sys.path.insert(0, HERE)   # Blender 的 -P 不会把脚本目录加进 sys.path，import 兄弟模块前必须显式加
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
from infrastructure.registry.blender_path import require as _require, blender_argv  # noqa: E402


def _blender():
    return _require(2)   # 唯一实现：blender_path.require（2 = 拒判/缺前置）
COH_MIN = 0.85
INWARD_MAX = 0.02        # 判据：朝内面积占比 ≤ 2%


def _shells(me):
    """每顶点所属壳编号——2026-12-14 改走 core.topo.components（唯一实现）。

    只作分组键（`sh[顶点]` 当 dict key / set 成员），**不解读编号含义**：
    旧实现用顶点下标当代表元，新实现是体积降序标签，两者互不可比。
    """
    from core.topo import components
    labels, _ = components(len(me.vertices),
                           [(e.vertices[0], e.vertices[1]) for e in me.edges])
    return labels.tolist()


def measure(ob, ref=None):
    """返回 {mixed, flipped, inward, coherent, n_shells, ref}，全部是面积占比。"""
    from mathutils import Vector

    me = ob.data
    me.calc_loop_triangles()
    mw = ob.matrix_world
    n3 = mw.to_3x3()
    if ref is None:
        c = Vector((0, 0, 0))
        for v in me.vertices:
            c += v.co
        ref = mw @ (c / max(1, len(me.vertices)))
    sh = _shells(me)
    acc = {}     # shell -> [area, vec sum, centroid*area]
    total = 0.0
    for p in me.polygons:
        s = sh[p.vertices[0]]
        a = p.area
        total += a
        n = (n3 @ p.normal)
        if n.length < 1e-12:
            continue
        n = n.normalized()
        e = acc.setdefault(s, [0.0, Vector((0, 0, 0)), Vector((0, 0, 0))])
        e[0] += a
        e[1] += n * a
        e[2] += (mw @ p.center) * a
    mixed = flipped = 0.0
    for s, (a, vs, cs) in acc.items():
        if a <= 0:
            continue
        coh = vs.length / a          # 0=方向互相抵消 1=完全一致
        if coh < COH_MIN:
            mixed += a
            continue
        cen = cs / a
        if vs.normalized().dot(cen - ref) < 0:
            flipped += a
    return {"n_shells": len(acc), "total_area": total,
            "mixed": mixed / total if total else 0.0,
            "flipped": flipped / total if total else 0.0,
            "inward": (mixed + flipped) / total if total else 0.0,
            "ref": [round(x, 4) for x in ref]}


def repair(ob, ref=None):
    """两步：整体 recalc outside（消壳内打架）→ 逐壳按参考点纠正整片翻面。"""
    import bmesh
    import bpy
    from mathutils import Vector

    bpy.context.view_layer.objects.active = ob
    for o in bpy.context.selected_objects:
        o.select_set(False)
    ob.select_set(True)
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.select_all(action="SELECT")
    bpy.ops.mesh.normals_make_consistent(inside=False)
    bpy.ops.object.mode_set(mode="OBJECT")

    m = measure(ob, ref)
    if m["flipped"] <= 0.001:
        return m
    me = ob.data
    mw = ob.matrix_world
    sh = _shells(me)
    bm = bmesh.new()
    bm.from_mesh(me)
    bm.faces.ensure_lookup_table()
    # 逐壳：主方向 vs 参考点，整壳翻
    per = {}
    for f in bm.faces:
        s = sh[f.verts[0].index]
        e = per.setdefault(s, [Vector((0, 0, 0)), Vector((0, 0, 0)), 0.0])
        n = (f.normal).normalized() if f.normal.length else Vector((0, 0, 0))
        e[0] += n * f.calc_area()
        e[1] += (mw @ f.calc_center_median()) * f.calc_area()
        e[2] += f.calc_area()
    bad = set()
    for s, (vs, cs, a) in per.items():
        if a <= 0 or vs.length < 1e-9:
            continue
        if vs.normalized().dot(cs / a - Vector(ref or (0, 0, 0))) < 0:
            bad.add(s)
    for f in bm.faces:
        if sh[f.verts[0].index] in bad:
            f.normal_flip()
    bm.to_mesh(me)
    bm.free()
    return measure(ob, ref)


def _ref_for(ob, arm):
    from mathutils import Vector
    if arm is not None and any(g.name.upper().startswith("HAIR") for g in ob.vertex_groups):
        b = arm.data.bones.get("Head")
        if b is not None:
            return arm.matrix_world @ b.head_local
    return None


def run_inside(a):
    import addon_utils
    import bpy

    addon_utils.enable("bl_ext.user_default.vrm", default_set=True, persistent=True)
    bpy.ops.wm.open_mainfile(filepath=a.blend)
    arms = [o for o in bpy.context.scene.objects if o.type == "ARMATURE"]
    arm = max(arms, key=lambda o: len(o.data.bones)) if arms else None
    ref = None
    targets = [o for o in bpy.context.scene.objects
               if o.type == "MESH" and len(o.data.vertices) > 200
               and not any(c.name == "glTF_not_exported" for c in o.users_collection)]
    hair = [o for o in targets if any(g.name.upper().startswith("HAIR") for g in o.vertex_groups)]
    if not a.all:
        # 默认只修发件：非发件的参考点只能取包围盒中心，凹壳（裙内衬、荷叶边）会被误判成「翻面」
        targets = hair[:1] or targets[:1]
    out = {}
    for ob in targets:
        r = _ref_for(ob, arm)
        m0 = measure(ob, r)
        if a.fix:
            m1 = repair(ob, r)
            out[ob.name] = {"before": m0, "after": m1}
        else:
            out[ob.name] = {"before": m0}
    print("HYGIENE " + json.dumps(out, ensure_ascii=False, default=str))
    if a.fix and (a.inplace or a.save):
        dst = a.blend if a.inplace else a.save
        if a.inplace:
            tmp = dst + ".hyg"
            bpy.ops.wm.save_as_mainfile(filepath=tmp)
            os.replace(tmp, dst)
        else:
            bpy.ops.wm.save_as_mainfile(filepath=dst)
    return 0


def main(argv):
    if "--" in sys.argv:
        argv = sys.argv[sys.argv.index("--") + 1:]
    inside = "--inside" in argv
    argv = [x for x in argv if x != "--inside"]
    ap = argparse.ArgumentParser()
    ap.add_argument("blend")
    ap.add_argument("--fix", action="store_true")
    ap.add_argument("--inplace", action="store_true")
    ap.add_argument("--save", default=None)
    ap.add_argument("--strict", action="store_true")
    ap.add_argument("--all", action="store_true", help="连非发件一起量/修（凹壳会被误判，慎用）")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    if inside:
        return run_inside(a)
    if not os.path.exists(a.blend):
        print("HYGIENE 输入错：%s 不存在" % a.blend)
        return 2
    args = [a.blend, "--inside"]
    if a.fix:
        args.append("--fix")
    if a.inplace:
        args.append("--inplace")
    if a.all:
        args.append("--all")
    if a.save:
        args += ["--save", a.save]
    r = run_capture(blender_argv(_blender(), os.path.abspath(__file__), *args,
                                 factory_startup=True, exit_code="1"))
    line = ""
    for ln in (r.stdout or "").splitlines():
        if ln.startswith("HYGIENE "):
            line = ln
    if not line:
        print("HYGIENE REFUSED " + (r.stdout + r.stderr)[-400:])
        return 2
    data = json.loads(line[len("HYGIENE "):])
    if a.json:
        print(json.dumps(data, ensure_ascii=False))
    worst = 0.0
    for name, v in data.items():
        m = (v.get("after") or v["before"])
        worst = max(worst, m["inward"])
        print("%-18s 混乱 %.1f%%  整片翻面 %.1f%%  → 朝内合计 %.1f%%  (壳 %d)%s"
              % (name, m["mixed"] * 100, m["flipped"] * 100, m["inward"] * 100, m["n_shells"],
                 "  已修: %.1f%% → %.1f%%" % (v["before"]["inward"] * 100, m["inward"] * 100)
                 if "after" in v else ""))
    if a.strict and worst > INWARD_MAX:
        print("HYGIENE FAIL 朝内 %.1f%% > %.0f%%" % (worst * 100, INWARD_MAX * 100))
        return 3
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
