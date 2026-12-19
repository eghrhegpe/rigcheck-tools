# AI生成
"""skirt_panel_bones.py — 给"没进过解算"的裙身层补一套粗扇区骨（每片刚性，片间羽化）

为什么不是借 64 根簇骨：簇骨按帧位移聚类，粒度和褶板不对齐，白裙的褶被分到不同骨就撕成细丝。
这里换个粒度：按方位角把荷叶边的运动聚成 SECTOR 片 × BAND 层的粗骨（每片用 Kabsch 拟合一个刚体），
part_4 的裙段用角度/高度的高斯核羽化权重去接，片内近似刚体、片间平滑过渡。

    blender -b --factory-startup -P skirt_panel_bones.py -- <cluster.blend> <out.blend> sectors=6 bands=2 frames=90
"""
import os
import sys

import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import bpy
import numpy as np
from mathutils import Matrix, Vector

argv = sys.argv[sys.argv.index("--") + 1:]
src, out = argv[0], argv[1]


from core.cli import opt_auto  # noqa: E402  （name=value 解析唯一实现）
def arg(name, default):
    return opt_auto(argv, name, default)   # 唯一实现：core/cli.py（按字面量转 int/float）


SEC, BAND, FRAMES = int(arg("sectors", 6)), int(arg("bands", 2)), int(arg("frames", 90))
SIG, TOPK = float(arg("sigma", 26.0)), int(arg("topk", 4))
MOV = "tripo_part_7"      # 运动来源
TGT = "tripo_part_4"      # 接收方
bpy.ops.wm.open_mainfile(filepath=src)
sc = bpy.context.scene
arm = [o for o in sc.objects if o.type == "ARMATURE"][0]
mov, tgt = bpy.data.objects[MOV], bpy.data.objects[TGT]

me = mov.data
REST = np.array([v.co[:] for v in me.vertices])
POSED = np.zeros((FRAMES + 1, len(REST), 3))
for f in range(1, FRAMES + 1):
    sc.frame_set(f)
    dg = bpy.context.evaluated_depsgraph_get()
    ev = mov.evaluated_get(dg)
    m = ev.to_mesh()
    POSED[f] = np.array([(mov.matrix_world @ v.co)[:] for v in m.vertices])
    ev.to_mesh_clear()
print("运动来源 %s 顶点=%d 帧=%d" % (MOV, len(REST), FRAMES))

th = np.arctan2(REST[:, 1], REST[:, 0])
zc = np.median(REST[:, 2])
band = (REST[:, 2] > zc).astype(int)
sec = ((th + np.pi) / (2 * np.pi) * SEC).astype(int) % SEC
print("扇区=%d 层=%d  中位 z=%.3f" % (SEC, BAND, zc))


def kabsch(p, s, w=None):
    if w is None:
        w = np.ones(len(p))
    w = w / w.sum()
    cp, cs = (p * w[:, None]).sum(0), (s * w[:, None]).sum(0)
    H = ((p - cp) * w[:, None]).T @ (s - cs)
    U, _s, Vt = np.linalg.svd(H)
    dd = np.sign(np.linalg.det(Vt.T @ U.T))
    R = Vt.T @ np.diag([1.0, 1.0, dd]) @ U.T
    return R, cs - R @ cp


cells = [None] * (SEC * BAND)
TR = {}
for s in range(SEC):
    for b in range(BAND):
        idx = np.where((sec == s) & (band == b))[0]
        c = SEC * 0 + s * BAND + b
        if len(idx) < 8:
            print("  空片 s=%d b=%d 点数=%d" % (s, b, len(idx)))
            continue
        cells[c] = (idx, REST[idx].mean(0))
        for f in range(1, FRAMES + 1):
            TR[(c, f)] = kabsch(REST[idx], POSED[f][idx])
print("有效片=%d / %d" % (sum(1 for x in cells if x), SEC * BAND))

for o in bpy.context.view_layer.objects:
    o.select_set(o is arm)
bpy.context.view_layer.objects.active = arm
bpy.ops.object.mode_set(mode="EDIT")
eb = arm.data.edit_bones
root = eb["SKIRT-ROOT"]
names = {}
for c, cell in enumerate(cells):
    if not cell:
        continue
    idx, cen = cell
    nm = "PAN_%d" % c
    names[c] = nm
    b = eb.new(nm)
    b.head = Vector(cen)
    b.tail = Vector(cen + np.array([0, 0, 0.04]))
    b.parent = root
    b.use_connect = False
bpy.ops.object.mode_set(mode="OBJECT")

for c in names:
    arm.pose.bones[names[c]].rotation_mode = "QUATERNION"
for f in range(1, FRAMES + 1):
    sc.frame_set(f)
    for c, nm in names.items():
        R, t = TR[(c, f)]
        M = Matrix(([R[0][0], R[0][1], R[0][2], t[0]], [R[1][0], R[1][1], R[1][2], t[1]],
                    [R[2][0], R[2][1], R[2][2], t[2]], [0, 0, 0, 1]))
        pb = arm.pose.bones[nm]
        pb.matrix = M @ arm.data.bones[nm].matrix_local
        pb.keyframe_insert("location", frame=f)
        pb.keyframe_insert("rotation_quaternion", frame=f)

# ---------- part_4 裙段权重：角度高斯核 + 层线性混合 ----------
srcT = tgt
gname = {g.index: g.name for g in srcT.vertex_groups}
keep = {v.index: [(gname[g.group], g.weight) for g in v.groups if g.weight > 1e-4] for v in srcT.data.vertices}

# --- 单位契约：允许用身高比例给阈值，并在身高跑偏时显式失败（而不是静默算错）---
from tools.gate.units_contract import Landmarks, check_height  # noqa: E402
from core.topo import components_map  # noqa: E402  （并查集唯一实现；必须在 path 补好之后）

_L = Landmarks.from_scene()
_ok, _code, _msg = check_height(_L.height, expect=float(arg("expect", 0.0)) or None)
print("UNIT %s 身高=%.4f 腰口=%.3f(frac %.3f)" % (_code, _L.height, _L.z(0.667), 0.667))
if not _ok:
    print("UNIT_GUARD: " + _msg)
    sys.exit(2)          # 显式 2：run.py 只把 rc≥2 当失败（rc=1 会被判假绿）

zcut = _L.z(float(arg("zcut_frac", 0.0))) if arg("zcut_frac", 0.0) else float(arg("zcut", 0.545))
zlo = _L.z(float(arg("zlo_frac", 0.0))) if arg("zlo_frac", 0.0) else float(arg("zlo", 0.515))
rmin = arg("rmin", 0.075)
if arg("rmin_frac", 0.0):
    rmin = float(arg("rmin_frac", 0.0)) * _L.height
print("阈值 zcut=%.3f zlo=%.3f rmin=%.3f (身高 %.3f)" % (zcut, zlo, rmin, _L.height))
ALPHA = float(arg("alpha", 1.0))
# 只认"大块"连通体（裙壳本体）。part_4 里还混着蝴蝶结、卡片这类小片，
# 一绑上扇区骨就整片飞出去，图上表现为腰侧浮着一块板。
comp = components_map(len(srcT.data.vertices),
                      [(e.vertices[0], e.vertices[1]) for e in srcT.data.edges])   # 唯一实现：core/topo.py（并查集）
sizes = sorted(((len(v), k) for k, v in comp.items()), reverse=True)
shell = set()
print("part_4 连通体 top8:", [(n, round(float(np.median([srcT.data.vertices[i].co.z for i in comp[k]])), 3)) for n, k in sizes[:8]])
print("part_4 连通体总数=%d  >=6 点的=%d" % (len(sizes), sum(1 for n, _k in sizes if n >= 6)))
# 这层其实是"碎条板"拼起来的（最大连通体只有 106 点），所以按整条板配骨才对：
# 同一条板内的顶点强制同一套权重，板与板本来就是分开的，不会互相拉出细丝。
PIECES = [k for n, k in sizes if n >= 6 and (n >= 400 or float(np.median([srcT.data.vertices[i].co.z for i in comp[k]])) < _L.z(0.734))]
BIG = set(k for k in PIECES if len(comp[k]) >= 400)   # 焊过的整张壳：逐点算，别整块一个权重
for k in PIECES:
    shell |= set(comp[k])
tgt_idx = [vi for vi in shell
           if srcT.data.vertices[vi].co.z < zcut and (srcT.data.vertices[vi].co.x ** 2 + srcT.data.vertices[vi].co.y ** 2) ** 0.5 > rmin]

# 裙面掩码：按 5mm 层取半径 p80 当"裙面半径"，超出的当作随身件（腰侧小包、挡片），不绑
RAD = {vi: float((srcT.data.vertices[vi].co.x ** 2 + srcT.data.vertices[vi].co.y ** 2) ** 0.5) for vi in tgt_idx}
bins = {}
for vi in tgt_idx:
    bins.setdefault(round(float(srcT.data.vertices[vi].co.z) / 0.005), []).append(RAD[vi])
CTR = {k: float(np.percentile(v, 80)) for k, v in bins.items()}
MASK = float(arg("mask", 0.0147)) * _L.height
kept, drop = [], []
for vi in tgt_idx:
    lim = CTR[round(float(srcT.data.vertices[vi].co.z) / 0.005)] + MASK
    (kept if RAD[vi] <= lim else drop).append(vi)
print("裙面掩码：保留 %d 点，剔除随身件 %d 点" % (len(kept), len(drop)))
tgt_idx = kept
print("按板配骨：板数=%d 顶点=%d" % (len(PIECES), len(tgt_idx)))
PIECE_OF = {}
for k in PIECES:
    for vi in comp[k]:
        PIECE_OF[vi] = k
for g in list(srcT.vertex_groups):
    srcT.vertex_groups.remove(g)
G = {}


def getg(n):
    if n not in G:
        G[n] = srcT.vertex_groups.new(name=n)
    return G[n]


tset = set(tgt_idx)
_piece_w = {}
for k in PIECES:
    if k in BIG:
        continue
    ids = [vi for vi in comp[k] if vi in tset]
    if not ids:
        continue
    c = np.mean([srcT.data.vertices[vi].co[:] for vi in ids], axis=0)
    thp = np.arctan2(c[1], c[0])
    wts = {}
    for cc, nm in names.items():
        idx, cen = cells[cc]
        dth = abs((thp - np.arctan2(cen[1], cen[0]) + np.pi) % (2 * np.pi) - np.pi)
        kb = np.exp(-0.5 * (np.degrees(dth) / SIG) ** 2)
        kv = float(np.clip(1.0 - abs(c[2] - cen[2]) / (_L.height * 0.0734), 0.0, 1.0))
        w = kb * (0.25 + 0.75 * kv)
        if w > 1e-3:
            wts[nm] = w
    top = sorted(wts.items(), key=lambda x: -x[1])[:TOPK]
    tot = sum(x for _n, x in top) or 1.0
    _piece_w[k] = [(n, float(x / tot)) for n, x in top]

for vi, v in enumerate(srcT.data.vertices):
    if vi not in tset:
        for n, ww in keep[vi]:
            getg(n).add([vi], ww, "ADD")
        continue
    p = np.array(v.co[:])
    top = _piece_w.get(PIECE_OF.get(vi))
    if top is None and PIECE_OF.get(vi) in BIG:      # 大壳逐点核
        thv = np.arctan2(p[1], p[0])
        wts = {}
        for cc, nm in names.items():
            idx2, cen = cells[cc]
            dth = abs((thv - np.arctan2(cen[1], cen[0]) + np.pi) % (2 * np.pi) - np.pi)
            kb = np.exp(-0.5 * (np.degrees(dth) / SIG) ** 2)
            kv = float(np.clip(1.0 - abs(p[2] - cen[2]) / (_L.height * 0.0734), 0.0, 1.0))
            w = kb * (0.25 + 0.75 * kv)
            if w > 1e-3:
                wts[nm] = w
        if wts:
            t2 = sorted(wts.items(), key=lambda x: -x[1])[:TOPK]
            tt = sum(x for _n, x in t2) or 1.0
            top = [(n, float(x / tt)) for n, x in t2]
    if not top:
        for n, ww in keep[vi]:
            getg(n).add([vi], ww, "ADD")
        continue
    # 高度羽化：腰口附近逐渐还给原权重，否则腰圈被拽出折面
    a = ALPHA * float(np.clip((zcut - p[2]) / max(zcut - zlo, 1e-6), 0.0, 1.0))
    for n, x in top:
        getg(n).add([vi], float(a * x), "ADD")
    if a < 1.0:
        for n, ww in keep[vi]:
            getg(n).add([vi], float((1 - a) * ww), "ADD")

os.makedirs(os.path.dirname(out) or ".", exist_ok=True)
bpy.ops.wm.save_as_mainfile(filepath=out)
print("PANEL_DONE", out, "裙段顶点", len(tgt_idx), "扇区骨", len(names))
