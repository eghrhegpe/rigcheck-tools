"""skirt_zero_cross.py — 裙几何质量门入口（局部反目 / 面积塌缩 / 持续性）。

    blender -b <blend> --factory-startup -P skirt/skirt_zero_cross.py -- <tag> \
        [--objs auto|<逗号名单>] [--step 0.5] [--status shadow|gate] \
        [--out r.json] [--md r.md] [--expect fixture.json]

入口只负责「取帧 + 装订」；拓扑、度量、判档、报告各在独立模块里，换求解器版本
（v1.1 / v1.2c / 以后）不需要动检查逻辑。

判据（三个独立指标，缺一不能硬失败）：
  1. 面积比  r_A = A(t)/A(rest)                  —— 是否被压
  2. 邻面反目 C_min（共边 1 环，且 rest 时本来对齐）—— 是否绕向反了
  3. 持续性  连续坏采样数 >= persist_samples        —— 排除单帧数值噪声

不把「有符号面积沿 rest 法线换号」当证据：那个量是 |2A|·cos θ，整片一起刚性转 120°
也会换号而面积一点没塌（426 就是反例）。

默认 `--status shadow`：写报告、打判词，但退出码恒 0、不阻断求解。接门禁时改 `--status gate`。

gate 退出码：0 通过 / 1 FAILED / 2 --expect 不符 / 3 UNDERSAMPLED / 4 NO_MEASURE。
NO_MEASURE 指 `--objs` 里一个对象都没找到（全 SKIP）——此时没有几何可判，不能算通过。
"""
from __future__ import annotations

import os as _rjo, sys as _rjs
_rjs.path.insert(0, _rjo.path.dirname(_rjo.path.dirname(_rjo.path.abspath(__file__))))
from proc_io import read_json  # noqa: E402

import os
import sys

import bpy
import numpy as np

_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

import skirt_thresholds as TH            # noqa: E402
import skirt_topology as topology   # noqa: E402  （与根 tools/geometry/topology.py 的壳口径不是一回事）
import skirt_geometry_metrics as GM      # noqa: E402
import skirt_temporal_analysis as TA     # noqa: E402
import skirt_report as RP                # noqa: E402

argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
TAG = argv[0] if argv else "untitled"
OPTS = {
    "--objs": "auto",      # auto = 按 SKIRT-* 顶点组自动选；也可逗号列对象名
    "--step": "0.5",
    "--status": "shadow",
    "--out": None,
    "--md": None,
    "--expect": None,
}

# 用法（注意 --python-exit-code 必须排在 -P 之前，写在后面会被 Blender 忽略）：
#   blender -b <blend> --factory-startup --python-exit-code 2 -P skirt/skirt_zero_cross.py -- <tag> ...
# 作用域默认 auto：只选带 SKIRT-* 顶点组的网格；一个都不命中 → 打印 NO_MEASURE 并 exit 4，
# 不发任何 ZERO| 行（空集合不能被下游当成「跑过了」）。
i = 1
while i < len(argv):
    if argv[i] in OPTS and i + 1 < len(argv):
        OPTS[argv[i]] = argv[i + 1]
        i += 2
    else:
        i += 1

THR = TH.DEFAULT
STEP = float(OPTS["--step"])
STATUS = OPTS["--status"]
sc = bpy.context.scene
F0, F1 = float(sc.frame_start), float(sc.frame_end)


def snap(ob, f):
    sc.frame_set(int(f), subframe=f - int(f))
    dg = bpy.context.evaluated_depsgraph_get()
    ev = ob.evaluated_get(dg)
    me = ev.to_mesh()
    mw = ev.matrix_world
    n = len(me.vertices)
    co = np.empty(n * 3)
    me.vertices.foreach_get("co", co)
    co = co.reshape(-1, 3) @ np.array(mw.to_3x3()).T + np.array(mw.translation)
    me.calc_loop_triangles()
    tri = np.empty(len(me.loop_triangles) * 3, dtype=np.int64)
    me.loop_triangles.foreach_get("vertices", tri)
    tri = tri.reshape(-1, 3)
    ev.to_mesh_clear()
    return co, tri


frames = np.arange(F0, F1 + 1e-9, STEP)

# ── 作用域：裙门只管被 SKIRT-* 骨骼驱动的网格 ────────────────────────────────
# 全扫实测：身体皮肤（part_1/2/8）在同一个姿态里也翻——part_2 有 40 个区间 / 32 个区域。
# 那不是裙解算的问题（是大腿扭转骨的权重），混进裙门会让它永远红。所以默认按绑骨选件，
# 职责边界钉死在这一条规则上：顶点组名以 SKIRT- 开头。
SCOPE_RULE = "vertex_group startswith SKIRT-"
if OPTS["--objs"] == "auto":
    names = sorted(o.name for o in bpy.data.objects
                   if o.type == "MESH"
                   and any(g.name.startswith("SKIRT-") for g in o.vertex_groups))
    scope_mode = "auto"
else:
    names = [x for x in OPTS["--objs"].split(",") if x]
    scope_mode = "explicit"

if not names:
    # 空集守卫：像 lian_walkik 那种一个 SKIRT-* 都不命中的资产，必须当场拦下。
    # 不能输出任何 ZERO| 行（那会被下游当成「跑过了」），也不能落 PASSED。
    print("NO_MEASURE|%s|scope=%s|tested=0|hit=0|%s|空集合不是通过" % (TAG, scope_mode, SCOPE_RULE))
    raise SystemExit(4)

print("ZERO|%s|SCOPE|%s|n=%d|%s" % (TAG, scope_mode, len(names), ",".join(names)))
rep = RP.build(TAG, bpy.data.filepath, F0, F1, STEP, THR, {}, STATUS)
rep["scope"] = {"mode": scope_mode, "rule": SCOPE_RULE if scope_mode == "auto" else "explicit list",
                "objects": names}
overall = "PASSED"
tested = 0  # 真正进入几何判定的对象数；全 SKIP 必须转 NO_MEASURE，不能留 PASSED

for name in names:
    ob = bpy.data.objects.get(name)
    if ob is None:
        print("ZERO|%s|SKIP|no such object: %s" % (TAG, name))
        continue
    tested += 1
    co, tri = snap(ob, F0)
    rest_area, rest_n, _ = GM.face_geometry(co, tri)
    topo = topology.build(tri, rest_area * 1e6, THR.rest_area_min_mm2)
    rest_edge_cos = GM.edge_cos(rest_n, topo["pairs"])

    n_faces = len(tri)
    codes = np.zeros((len(frames), n_faces), dtype=np.int8)
    ratios = np.zeros((len(frames), n_faces))
    cos_self_series = np.full((len(frames), n_faces), np.nan)
    dc_series = np.full((len(frames), n_faces), np.nan)
    motion = np.zeros(len(frames))
    co_prev = None

    for fi, f in enumerate(frames):
        co_f, tri_now = snap(ob, f)
        if len(tri_now) != n_faces:
            print("ZERO|%s|%s|FAIL|TOPO_CHANGED@f%g" % (TAG, name, f))
            break
        area, nu, _ = GM.face_geometry(co_f, tri_now)
        ratios[fi] = area / (rest_area + 1e-18)
        cos_self_series[fi] = (nu * rest_n).sum(1)          # 相对自己 rest 朝向
        dc_series[fi] = GM.face_min_dc(GM.edge_cos(nu, topo["pairs"]), rest_edge_cos,
                                       topo["pairs"], n_faces)
        if fi:
            motion[fi] = float(np.abs(co_f - co_prev).max()) * 1e3   # 本对象当帧最大顶点位移 mm（co 是米）
        co_prev = co_f

    face_min_ratio = ratios.min(0)
    for fi in range(len(frames)):
        flip = (cos_self_series[fi] < THR.cos_suspect) & np.isfinite(cos_self_series[fi])
        frac = GM.neighbor_flag_frac(flip, topo["pairs"], n_faces)
        codes[fi] = TA.classify(ratios[fi], cos_self_series[fi], frac, face_min_ratio,
                                dc_series[fi], unreliable_face=topo["rest_degenerate"], thr=THR)

    epi = TA.episodes(codes, ratios, cos_self_series, frames, THR, motion)
    verd, hard, warn, collapse = TA.verdict(epi, THR)
    if verd == "FAILED":
        overall = "FAILED"
    elif verd == "WARNING" and overall == "PASSED":
        overall = "WARNING"

    seed = np.zeros(n_faces, dtype=bool)
    for e in epi:
        seed[e["face"]] = True
    comps = topology.components(seed, topo["pairs"], n_faces)
    clus = []
    for cid, faces in comps:
        rr = min(e["min_ratio"] for e in epi if e["face"] in faces)
        worst = max((e for e in epi if e["face"] in faces),
                    key=lambda e: (e["label"] == TH.SEVERE, -e["min_ratio"]))
        clus.append({"id": cid, "n_faces": len(faces), "faces": faces,
                     "worst_face": worst["face"], "min_ratio": round(float(rr), 4)})

    counts = {lb: int((codes == code).sum()) for lb, code in TA.CODE.items()}
    worst_face = min(epi, key=lambda e: e["min_ratio"]) if epi else None
    RP.add_object(rep, name, topo, epi, clus, verd, counts, worst_face)

    print("ZERO|%s|%s|GATE|tris=%d|verdict=%s|episodes=%d|clusters=%d|boundary=%d|nonmanifold=%d" % (
        TAG, name, n_faces, verd, len(epi), len(clus),
        topo["boundary_edges"], topo["nonmanifold_edges"]))
    for e in sorted(epi, key=lambda x: x["min_ratio"]):
        print("ZERO|%s|%s|face=%d|%s|f%.2f-f%.2f|n=%d|ratio=%.4f|cos=%s" % (
            TAG, name, e["face"], e["label"], e["start_frame"], e["end_frame"],
            e["n_samples"], e["min_ratio"],
            "—" if e["min_cos"] is None else "%.3f" % e["min_cos"]))
    for c in clus:
        print("ZERO|%s|%s|cluster=%d|faces=%s|worst=%d|ratio=%.4f" % (
            TAG, name, c["id"], ",".join(str(x) for x in c["faces"][:8]) +
            ("…" if c["n_faces"] > 8 else ""), c["worst_face"], c["min_ratio"]))
    del codes, ratios, cos_self_series, dc_series

if tested == 0:
    # 显式名单全部对不上：同样是未判，不能落 PASSED，也不发 ZERO|RESULT 假灯
    print("NO_MEASURE|%s|scope=%s|tested=0|hit=0|%s|名单里的对象都不存在" % (TAG, scope_mode, OPTS["--objs"]))
    raise SystemExit(4)
print("ZERO|%s|RESULT|%s|tested=%d|status=%s" % (TAG, overall, tested, STATUS))

# 采样护栏：425 的翻转只持续 f26–28.5。step=1.0 时它只剩 3 采样（降到 SUSPECT）、
# step=2.0 时只剩 1 采样且面级谷底从 3.1% 变成 21.4%，part_7 整体判 PASSED。
# gate 模式下不允许用粗步长下结论；shadow 只打一行警告。
UNDERSAMPLED = float(OPTS["--step"]) > THR.recommended_step + 1e-9
if UNDERSAMPLED:
    print("ZERO|%s|UNDERSAMPLED|step=%g>%g|翻转可能被跳过" % (
        TAG, float(OPTS["--step"]), THR.recommended_step))

if OPTS["--out"]:
    RP.dump(rep, OPTS["--out"])
    print("ZERO|%s|WROTE|%s" % (TAG, OPTS["--out"]))
if OPTS["--md"]:
    with open(OPTS["--md"], "w", encoding="utf-8") as _wf_out:
        _wf_out.write(RP.markdown(rep))
    print("ZERO|%s|WROTE|%s" % (TAG, OPTS["--md"]))

rc = 0
if OPTS["--expect"]:
    expected = read_json(OPTS["--expect"])
    diffs = RP.compare(rep, expected)
    for obj, face, want, got in diffs:
        print("EXPECT|%s|%s|face=%s|want=%s|got=%s|DIFF" % (TAG, obj, face, want, got))
    print("EXPECT|%s|%d diffs" % (TAG, len(diffs)))
    if diffs:
        rc = 2
if STATUS == "gate" and UNDERSAMPLED:
    rc = rc or 3
if STATUS == "gate" and overall == "FAILED":
    rc = rc or 1
if overall == "NO_MEASURE":
    rc = rc or 4  # 一个对象都没量到 = 未判，不能当通过
raise SystemExit(rc)
