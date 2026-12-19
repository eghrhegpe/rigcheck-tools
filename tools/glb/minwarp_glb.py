"""minwarp_glb.py — obj → glb，四边面用 MIN_WARP 三角化而不是交给导出器。

为什么需要：四边面在第一跳 glb 导出时就被拆了（bpy.ops.export_scene.gltf 用
calc_loop_triangles），之后 weld / bind / 再导出，下游再也见不到四边面。
导出器在这批资产生上一个近半的四边面选了更差的对角线。

实现：用 bmesh.ops.connect_verts 在原来的 quad 上连出选定对角线，**不重建网格**，
顶点数、UV、材质、平滑标记全部原位保留。重建 from_pydata 会让法线重算路径变化，
实测顶点会多 2%（朝武芳乃 35,945→36,792）。

跑法：
  blender -b --python _rigcheck/minwarp_glb.py -- <in.obj> <out.glb> [--threshold 90]

安全边界（不满足就拒绝，不猜）：
  - 输入带 UV 层 → 拒绝（换对角线会改 UV 插值）
  - 多于 1 个真实材质 → 拒绝（面号会变，材质归属会漂）
"""
import sys, os

A = _argv()
SRC, DST = os.path.abspath(A[0]), os.path.abspath(A[1])
THR = 90.0
if "--threshold" in A:
    THR = float(A[A.index("--threshold") + 1])

import bpy, bmesh, numpy as np
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from core.cli import payload as _argv  # noqa: E402
from core.triangulate import min_warp_triangulate


def log(m):
    print("[MWG] " + m, flush=True)


def bail(msg, code=2):
    """退出码 2 起：run.py 只拦 rc>=2，SystemExit(字符串) 是 1，会被当成软失败漏掉。"""
    log(msg)
    raise SystemExit(code)


def tri_area(V, t):
    return 0.5 * float(np.linalg.norm(np.cross(V[t[1]] - V[t[0]], V[t[2]] - V[t[0]])))


bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.wm.obj_import(filepath=SRC)
objs = [o for o in bpy.context.scene.objects if o.type == "MESH"]
if not objs:
    bail("NO_MESH")
for o in objs:
    o.select_set(True)
bpy.context.view_layer.objects.active = objs[0]
if len(objs) > 1:
    bpy.ops.object.join()
o = bpy.context.object
me = o.data

if me.uv_layers:
    bail("REFUSED|HAS_UV")
nmat = len([m for m in me.materials if m])
if nmat > 1:
    bail("REFUSED|MULTI_MATERIAL")

V = np.empty(len(me.vertices) * 3)
me.vertices.foreach_get("co", V)
V = V.reshape(-1, 3)
F = [tuple(p.vertices) for p in me.polygons]
# 三角化必然改变顶点法线（quad 法线换成两片三角形法线参与平均）。拆完写回原法线，
# 让本次改动只动几何、不动着色；实测可把法线差从 1.1° 中位压到 0.0007°。
N0 = np.empty(len(me.vertices) * 3)
me.vertices.foreach_get("normal", N0)
N0 = N0.reshape(-1, 3)

area_before = sum(tri_area(V, f) for f in F if len(f) == 3)
for f in F:
    if len(f) == 4:
        area_before += tri_area(V, (f[0], f[1], f[2])) + tri_area(V, (f[0], f[2], f[3]))

tris, rep = min_warp_triangulate(V, F, threshold_deg=THR)
log("report " + str({k: rep[k] for k in ("resolved", "unresolved_warp", "degenerate",
                                         "illegal_fallback", "passthrough",
                                         "n_warp_gt_threshold_before",
                                         "n_warp_gt_threshold_after")}))

bm = bmesh.new()
bm.from_mesh(me)
bm.verts.ensure_lookup_table()
bm.faces.ensure_lookup_table()
snap = list(bm.faces)          # connect_verts 会让索引表失效，先存元素引用

# 按面顺序取回每个 quad 选定的对角线
k = 0
pairs, skipped = [], 0
for i, f in enumerate(F):
    if len(f) == 4:
        t1, t2 = set(tris[k]), set(tris[k + 1])
        shared = t1 & t2
        if len(shared) == 2:
            pairs.append((i, tuple(shared)))
        else:
            skipped += 1
        k += 2
    else:
        k += 1

done = 0
for fi, (x, y) in pairs:
    if fi >= len(snap):
        continue
    fc = snap[fi]
    if len(fc.verts) != 4:
        continue
    va, vb = bm.verts[x], bm.verts[y]
    try:
        bmesh.ops.connect_verts(bm, verts=[va, vb])
        done += 1
    except Exception as e:
        skipped += 1

bm.normal_update()
bm.to_mesh(me)
bm.free()
me.update()
try:
    me.normals_split_custom_set_from_vertices([tuple(x) for x in N0])
except Exception as e:
    log("WARN 自定义法线写回失败（着色可能变）: %s" % e)
me.update()

log("拆边 成功 %d / %d 跳过 %d" % (done, len(pairs), skipped))
log("拓扑 面 %d→%d  顶点 %d→%d" % (len(F), len(me.polygons), len(V), len(me.vertices)))

area_after = sum(tri_area(V, tuple(t.vertices)) for t in me.polygons if len(t.vertices) == 3)
log("面积 %.8f→%.8f (相对差 %.2e)" % (area_before, area_after,
                                     abs(area_after - area_before) / max(area_before, 1e-30)))

bpy.ops.object.select_all(action="DESELECT")
o.select_set(True)
bpy.context.view_layer.objects.active = o
bpy.ops.export_scene.gltf(filepath=DST, export_format="GLB", use_selection=True,
                          export_apply=False, export_yup=True)
log("out " + DST + " (%.2f MB)" % (os.path.getsize(DST) / 1e6))
