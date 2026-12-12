"""拆法图谱：把现有全部分件手段并排量一遍（§二十.157）。

要回答的问题不是"哪种对"，而是"**每种拆法能分开什么、分不开什么**"，
并且用同一张图看得见 —— 免得下一次又"连通块没问题就忘了 UV"。

现有拆法（全仓，非本轮新增）：
  M1 连通壳   core.topo.components      拓扑边连通。强项：分件、分甲片；弱项：焊死件（袖×躯干）
  M2 UV 岛    core.uv_island            纹理接缝。强项：能分开被焊住的布料；弱项：需 vt，且会碎
  M3 材质槽   polygon.material_index    只有美术分了槽才有用；Tripo 单槽件基本无信息
  M4 距离带   |lat-clat|/H 分箱          不是分件，是"沿臂轴横切"能否切到干净断面的体检
  （M5 骨骼/姿态、M6 锐边/法线不连续 未收编，不在本图）

输出：
  <dump.npz>  每顶点标签 ×4 + ids
  <out.json>  计数、壳×UV 交叉表、焊死判据
用法:
  blender -b --factory-startup -P split_atlas.py -- <in.glb> --dump d.npz --json d.json [--bands 8]
"""
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
from rigcheck_util import write_json
import bpy, sys, os, json
import numpy as np
A = sys.argv[sys.argv.index("--") + 1:]
src = A[0]
dump = A[A.index("--dump") + 1] if "--dump" in A else None
jout = A[A.index("--json") + 1] if "--json" in A else None
NB = int(A[A.index("--bands") + 1]) if "--bands" in A else 8

from core.uv_island import islands as uv_islands  # noqa
from core.topo import components  # noqa

bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.gltf(filepath=src)
_ms = [x for x in bpy.data.objects if x.type == "MESH" and len(x.data.vertices)]
n_obj = len(_ms)
if n_obj > 1:
    # glb 常被拆成多个 mesh node；只取 [0] 会静默丢掉其余，必须合并后再量
    bpy.ops.object.select_all(action="DESELECT")
    for _x in _ms:
        _x.select_set(True)
    bpy.context.view_layer.objects.active = _ms[0]
    bpy.ops.object.join()
o = _ms[0]
me = o.data
print("ATLAS objs=%d  (joined)" % n_obj)
M = o.matrix_world
pts = [M @ v.co for v in me.vertices]
n = len(pts)

# --- M0 焊缝后连通壳（位置重合即同一顶点）
# glTF 在 UV 缝上复制顶点，直接把 me.edges 当连通性会得到 451 个壳，等于 UV 岛，失去信息。
# 先按位置焊接，才还原"物理上连在一起"的壳 —— §二十.154 的 33 块说的就是这个。
_q = np.round(np.array([[p.x, p.y, p.z] for p in pts]) / 1e-5).astype(np.int64)
# 用 np.unique 求"唯一位置 → 代表顶点"，避免 python 字典在大网格上几十秒
_uq, _rep, _inv = np.unique(_q, axis=0, return_index=True, return_inverse=True)
_inv = _inv.reshape(-1)
n_u = int(_inv.max() + 1)          # 焊接后的节点数，不是原始顶点数
weld = _inv
edges = np.array([[weld[e.vertices[0]], weld[e.vertices[1]]] for e in me.edges], dtype=np.int64)
lab_u, sizes_cc = components(n_u, edges)
lab_cc = lab_u[_inv]   # 展开回原始顶点，供着色
ids_cc = ["C%02d" % (i + 1) for i in range(len(sizes_cc))]

# --- M1 glb 原始连通壳（属性已按 UV 缝拆开，信息量≈UV 岛）
edges_raw = np.array([[e.vertices[0], e.vertices[1]] for e in me.edges], dtype=np.int64)
# 原始连通壳也得在原始顶点域上算，这里保持原样（属真实拓扑）
lab_raw, sizes_raw = components(n, edges_raw)
ids_raw = ["R%02d" % (i + 1) for i in range(len(sizes_raw))]

# --- M2 UV 岛
uvl, fr = uv_islands(me, M)
up, lat, dep, H, lo, clat = fr["up"], fr["lat"], fr["dep"], fr["H"], fr["lo"], fr["clat"]
order_uv = [r["id"] for r in uvl]
k_uv = {rid: k for k, rid in enumerate(order_uv)}
lab_uv = np.full(n, -1, dtype=np.int32)
for r in uvl:
    for i in r["verts"]:
        lab_uv[i] = k_uv[r["id"]]

# --- M3 材质槽
lab_mat = np.full(n, -1, dtype=np.int32)
for p in me.polygons:
    mi = p.material_index
    for vi in p.vertices:
        if lab_mat[vi] < 0:
            lab_mat[vi] = mi
ids_mat = [("M%d" % i) for i in range(max(1, len(me.materials)))]

# --- M4 距离带
d = np.array([abs((p[lat] - clat) / H) for p in pts], dtype=np.float64)
lab_band = np.clip((d / (0.42 / NB)).astype(np.int32), 0, NB - 1)
ids_band = ["D%.2f" % (b * 0.42 / NB) for b in range(NB)]

pos = np.array([[p.x, p.y, p.z] for p in pts], dtype="f4")

# --- 计数
_valid = sum(1 for x in sizes_cc if x >= 10)
_maxshare = round(max(sizes_cc) / n_u, 4) if len(sizes_cc) else 0.0
_debris = len(sizes_cc) - _valid
cnt = dict(objs=n_obj, weld_shell=int(len(sizes_cc)), weld_shell_valid=int(_valid), debris=_debris,
           uniq_pos=n_u, max_shell_share=_maxshare, raw_shell=int(len(sizes_raw)), uv=len(order_uv),
           mat=int(len(set(lab_mat.tolist()))), band=int(NB), seam_dup=int(n - len(set(weld.tolist()))))

# --- 壳 × UV 交叉表：哪一层被"焊"了
cross = []
for c in range(len(sizes_cc)):
    m = lab_cc == c
    if m.sum() < 30:
        continue
    uvc = {}
    for k in lab_uv[m]:
        if k >= 0:
            uvc[order_uv[k]] = uvc.get(order_uv[k], 0) + 1
    dd = d[m]
    cross.append(dict(shell=ids_cc[c], n=int(m.sum()),
                      n_uv=len(uvc),
                      uv_top=sorted(uvc.items(), key=lambda kv: -kv[1])[:4],
                      dmin=round(float(dd.min()), 4), dmax=round(float(dd.max()), 4)))
cross.sort(key=lambda r: -r["n"])

welded = [r for r in cross if r["dmax"] > 0.25 and r["dmin"] < 0.05]
print("ATLAS %s" % json.dumps(cnt, ensure_ascii=False))
for r in cross[:8]:
    print("ATLAS shell %-4s n=%-5d uv_islands=%-2d d=[%.3f,%.3f] top=%s" % (
        r["shell"], r["n"], r["n_uv"], r["dmin"], r["dmax"],
        ",".join("%s(%d)" % (k, v) for k, v in r["uv_top"])))
if welded:
    print("ATLAS PROBE ARM_WELDED %s" % ",".join(r["shell"] for r in welded))
else:
    print("ATLAS PROBE NO_WELD")
print("ATLAS mat_slots=%d  band=%d" % (len(me.materials), NB))
if _debris:
    print("ATLAS NOTE 碎屑壳 %d 个（<10 顶点，Tripo 导出残留，刷权重前须清理）" % _debris)

if jout:
    os.makedirs(os.path.dirname(os.path.abspath(jout)), exist_ok=True)
    write_json(jout, dict(source=os.path.basename(src), verts=n, count=cnt, welded=[r['shell'] for r in welded], cross=cross, uv_ids=order_uv, uv_warn=[]), indent=1)
    print("ATLAS json " + jout)

if dump:
    os.makedirs(os.path.dirname(os.path.abspath(dump)), exist_ok=True)
    np.savez_compressed(dump, pos=pos, up=up, lat=lat, dep=dep, lo=lo, H=H,
                        p0_labels=lab_cc, p0_ids=np.array(ids_cc),
                        p1_labels=lab_raw, p1_ids=np.array(ids_raw),
                        p2_labels=lab_uv, p2_ids=np.array(order_uv),
                        p3_labels=lab_mat, p3_ids=np.array(ids_mat),
                        p4_labels=lab_band, p4_ids=np.array(ids_band))
    print("ATLAS dump " + dump)
