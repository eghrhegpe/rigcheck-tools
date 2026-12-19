# -*- coding: utf-8 -*-
"""mesh_quad_paint.py — 按面顶点数逐面上色（四边/三角/多边形各一色）

    blender -b --factory-startup -P mesh/mesh_quad_paint.py -- \
        --src <v4.obj> --outdir DIR --tag v4 [--res 1500] [--views front,q34,back] [--front +X]

为什么另开一件（2026-12-15）：`topo_flow` 只用数字回答「quad 79.0% 还是 72.6%」，说不清
三角落在哪、为什么落那；`preview_parts --faceset` 是**按对象/面集**涂、且走顶点色
（实测：按 len(faces)==3 造面集，顶点被三角面牵连，整件渲成一片红，跨面渗色）。
本件用 `polygon.material_index` 逐面上色，天然不渗色，Workbench MATERIAL 直出。

口径：面型 = `len(polygon.vertices)`，与 `topo_flow` 在 OBJ 侧同一判据、同一批件可对拍
（v1–v4 实测 29,324/29,399/28,831/29,270 面，三角 7,421/8,042/6,062/6,241 逐位一致）。
stdout 一行 `QP`，带三色计数与四边占比；预算折算仍是 `quads*2+tris`（`BUDGET_TIERS` 口径，不在本件）。
"""
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

try:                              # 纯 Python 下 import 即失败：空参调用要能干净退出
    import bpy                    # noqa: E402
    from mathutils import Vector  # noqa: E402
except ModuleNotFoundError:       # pragma: no cover
    bpy = None
    Vector = None

from tools.viewer import render_common            # noqa: E402
import riglib                   # noqa: E402
from core.view_cam import aim_at  # noqa: E402
from rigcheck_util import parse_kv_argv as opts, ensure_utf8_stdio  # noqa: E402

# 四边绿 / 三角红 / 其他蓝——与 `三色` 只在图注里解释，不写进比例计算
COLORS = {4: (0.13, 0.62, 0.30, 1.0), 3: (0.86, 0.20, 0.18, 1.0), 0: (0.20, 0.35, 0.90, 1.0)}


def paint(objs):
    """逐面按顶点数挂材质 → (tri, quad, ngon)。"""
    n = {3: 0, 4: 0, 0: 0}
    for ob in objs:
        me = ob.data
        me.materials.clear()
        slot = {}
        for k in (4, 3, 0):
            m = bpy.data.materials.get("qp_%d" % k) or bpy.data.materials.new("qp_%d" % k)
            m.diffuse_color = COLORS[k]
            me.materials.append(m)
            slot[k] = len(me.materials) - 1
        for p in me.polygons:
            k = len(p.vertices)
            k = k if k in (3, 4) else 0
            p.material_index = slot[k]
            n[k] += 1
        me.polygons.foreach_set("use_smooth", [True] * len(me.polygons))
        me.update()
    return n[3], n[4], n[0]


def main():
    ensure_utf8_stdio()
    if bpy is None:
        print("QP SKIP 需在 blender 下运行（本机无 bpy）")
        return 0
    o = opts()
    src = o.get("src")
    if not src:
        print("QP ERR 缺 --src")
        return 2
    outdir = os.path.abspath(o.get("outdir", "."))
    tag = o.get("tag", os.path.splitext(os.path.basename(src))[0])
    res = int(o.get("res", 1500))
    views = [v.strip() for v in o.get("views", "front,q34,back").split(",") if v.strip()]
    os.makedirs(outdir, exist_ok=True)

    meshes, _, _ = riglib.import_model(src)
    if not meshes:
        print("QP SKIP 无网格")
        return 0
    for ob in bpy.data.objects:
        ob.hide_render = ob.type != "MESH"
    tri, quad, ngon = paint(meshes)
    total = tri + quad + ngon
    print("QP %s V=%s quad=%d tri=%d ngon=%d total=%d quad_pct=%.2f tri_eq=%d" %
          (tag, sum(len(o_.data.vertices) for o_ in meshes), quad, tri, ngon, total,
           100.0 * quad / max(1, total), quad * 2 + tri))

    scene = bpy.context.scene
    W = np.vstack([np.array([v.co[:] for v in ob.data.vertices]) @ np.array(ob.matrix_world)[:3, :3].T
                   + np.array(ob.matrix_world)[:3, 3]
                   for ob in meshes if len(ob.data.vertices)])

    # 朝向轴：给了 --front 就用，否则取跨距最小的水平轴（T-Pose 人形 = 深度轴）
    lo, hi = W.min(0), W.max(0)
    spans = hi - lo
    ax = {"+X": 0, "-X": 0, "+Y": 1, "-Y": 1}
    forced = o.get("front")
    aidx = ax[forced] if forced in ax else int(np.argmin(spans))
    sgn = -1.0 if (forced or "").startswith("-") else 1.0
    c = Vector(tuple((lo + hi) / 2))
    scale = float(spans.max()) * 1.08

    cam = riglib.setup_ortho_camera(scene, c, scale, res)
    dirs = {"front": np.array([sgn, 0, 0]), "back": np.array([-sgn, 0, 0]),
            "right": np.array([0, 1, 0]), "left": np.array([0, -1, 0]),
            "q34": np.array([sgn, -0.85, 0.22])}
    dirs["front"][aidx] = sgn
    dirs["back"][aidx] = -sgn
    out = []
    for v in views:
        if v not in dirs:
            print("QP SKIP 不认的视角 %s" % v)
            continue
        d = dirs[v] / np.linalg.norm(dirs[v])
        cam.location = c + Vector(tuple(d)) * float(spans.max()) * 2.5
        aim_at(cam, c)
        out.append(riglib.render_still(outdir, tag + "_quadpaint", v))
    print("QP DONE %d 张（绿=四边 红=三角 蓝=n-gon）" % len(out))
    return 0


if __name__ == "__main__":
    sys.exit(main())