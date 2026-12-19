# AI生成
"""hair_seam.py — 邻壳张缝：bind 时贴在一起的两张发卡，开弹簧后张开了多少

口径（2026-12-11）：8974 组「bind 间距 ≤2.5mm 且属于不同连通壳」的顶点对，量开弹簧后的间距增量。
  交付件（0/1 硬权重）：p99 30.0mm、>3mm 16.3% —— 就是「接物理就很大缝」。
  连续权重场：p99 0.05mm、>3mm 0%。阈值建议 p99 ≤3mm 且 >5mm ≤1%。
"""
import os as _rc_os, sys as _rc_sys  # noqa: E402  run_capture 引导：确保 _rigcheck 在 sys.path
_rc_sys.path.insert(0, _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__))))  # noqa: E402
from proc_io import run_capture  # noqa: E402

import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import argparse, json, os, sys
HERE = os.path.dirname(os.path.abspath(__file__))
# Blender 可执行文件走唯一实现（blender_path，R9-F4）：硬编码安装位换机器就崩，
# 而这里是"外层普通 python 编排、内层 blender -P 本文件"的双模脚本，路径错了只在真跑时炸。
sys.path.insert(0, HERE)   # Blender 的 -P 不会把脚本目录加进 sys.path，import 兄弟模块前必须显式加
from infrastructure.registry.blender_path import require as _require, blender_argv  # noqa: E402


def _blender():
    return _require(2)   # 唯一实现：blender_path.require（2 = 拒判/缺前置）


def run_inside(a):
    import addon_utils, bpy
    from mathutils import kdtree
    addon_utils.enable("bl_ext.user_default.vrm", default_set=True, persistent=True)
    bpy.ops.wm.open_mainfile(filepath=a.blend)
    arm = [o for o in bpy.context.scene.objects if o.type == "ARMATURE"][0]
    sb = arm.data.vrm_addon_extension.spring_bone1
    hair = max((o for o in bpy.context.scene.objects if o.type == "MESH"
                and any(g.name.upper().startswith("HAIR") for g in o.vertex_groups)),
               key=lambda o: len(o.data.vertices))
    me = hair.data
    par = list(range(len(me.vertices)))
    def find(x):
        while par[x] != x:
            par[x] = par[par[x]]; x = par[x]
        return x
    for e in me.edges:
        p, q = find(e.vertices[0]), find(e.vertices[1])
        if p != q:
            par[p] = q
    sh = [find(i) for i in range(len(me.vertices))]
    def ev():
        dg = bpy.context.evaluated_depsgraph_get(); ob = hair.evaluated_get(dg); m = ob.to_mesh()
        out = [ob.matrix_world @ v.co for v in m.vertices]; ob.to_mesh_clear(); return out
    sc = bpy.context.scene
    sb.enable_animation = False; sc.frame_set(1); raw = ev()
    sb.enable_animation = True
    for f in range(2, 2 + max(2, a.settle)): sc.frame_set(f)
    st = ev()
    kd = kdtree.KDTree(len(raw))
    for i, p in enumerate(raw): kd.insert(p, i)
    kd.balance()
    pairs = {}
    for i, p in enumerate(raw):
        for (q, j, d) in kd.find_range(p, a.near):
            if i != j and sh[j] != sh[i] and d <= a.near:
                pairs[(min(i, j), max(i, j))] = d
    grow = sorted((st[i] - st[j]).length - d0 for (i, j), d0 in pairs.items())
    n = max(1, len(grow))
    g = [x * 1000 for x in grow]
    print(json.dumps({"pairs": n, "p50": round(g[n // 2], 2), "p90": round(g[int(n * .9)], 2),
                      "p99": round(g[int(n * .99)], 2), "max": round(g[-1], 2),
                      "gt3": round(100 * sum(1 for x in g if x > 3) / n, 1),
                      "gt5": round(100 * sum(1 for x in g if x > 5) / n, 1)}, ensure_ascii=False))
    return 0


def main(argv):
    if "--" in sys.argv:
        argv = sys.argv[sys.argv.index("--") + 1:]
    inside = "--inside" in argv
    argv = [x for x in argv if x != "--inside"]
    ap = argparse.ArgumentParser()
    ap.add_argument("blend")
    ap.add_argument("--near", type=float, default=0.0025)
    ap.add_argument("--settle", type=int, default=60)
    a = ap.parse_args(argv)
    if inside:
        return run_inside(a)
    r = run_capture(blender_argv(_blender(), os.path.abspath(__file__),
                                  a.blend, "--inside", "--near", str(a.near), "--settle", str(a.settle),
                                  factory_startup=True, exit_code="1"))
    for ln in (r.stdout or "").splitlines():
        if ln.startswith("{"):
            print(ln)
    return r.returncode


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
