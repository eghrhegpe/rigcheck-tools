"""obj_three.py — 白模 .obj → three.js 几何 JSON（纯 Python，不开 Blender）

    python _rigcheck\\obj_three.py x.obj [--out reports/part/<资产>/<件名>_three.json]

为什么：缺陷页的 three 渲染器几何全来自 defect JSON 的 positions/triangles/components 数组
（app.js applyData 实锤，零 GLB/OBJLoader 依赖）。白模 variant 页此前只有数字 + 静态平涂 PNG，
缺「能转的 3D」。本脚本复用 part_peek 的焊 0.1mm 并查集（同一口径，不另立一套连通判定），
吐一份与 defect 读数**同 schema** 的 JSON，直接喂现成渲染器 → 连通件分色（tComp）+
可疑件高亮（tSus，把 part_peek 已算的 suspect 布尔上色，非新指标）一眼可见「哪些件该回生成端重造」。

schema 对齐（与 defect_export.py 一致，前端零改动即可渲）：
  positions   nested [[x,y,z],...]（原始 OBJ 顶点序，1-based→这里原样）
  triangles   FLAT   [i0,i1,i2,...]（多边形扇形三角化后，0-based）
  edges       nested [[a,b],...]（真实拓扑线框，去重无向边；四边面不含对角线）
  components  FLAT   int[]（每顶点所属件在 parts 的下标；= part_peek 焊后连通块）
  suspect     FLAT   0/1[]（该顶点所在件 part_peek 是否标 suspect——纯展示，不算新数值）
  flags       FLAT   int[]（该顶点所在件的主判据类别 0健康/1薄壳/2负体积/3碎/4开壳/5非流形；
                            从 part_peek 已判的 suspect 字符串解析，不新算指标）
  bands       FLAT   int[]（该顶点所在件的高度带 0脚/1腿臀/2胸腰/3颈肩/4头顶；
                            从 part_peek 已判的 y_band 映射，绑骨预期用）
  severity    空 []（白模无形变，不铺热力通道）
  n_verts / verts / faces / raw_components / parts / gate_mm:null / poses:[] / uvs:[] / textures:[]

坐标：按 OBJ 原样输出（与 part_peek 的 bbox/y_band 同系，显示自洽即可）。
缓存：--out 已存在且比源 obj 新 → 跳过（同 viewer_serve._want 判据）。
"""
import json
import os
import sys
from collections import defaultdict

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import rigcheck_util  # noqa: E402
from part_peek import analyze  # noqa: E402  （焊 0.1mm 连通块口径唯一实现，别在这儿重写一套）

rigcheck_util.ensure_utf8_stdio()


def load_raw_obj(path):
    """读 OBJ 的 v/f（1-based，保留多边形原样）。与 part_peek.load_obj 同解析，
    但这里要的是「三角化后的 flat 索引 + 无向边集」供 three，part_peek 只回计数。"""
    xs, ys, zs = [], [], []
    polys = []  # 每个面 = 1-based 顶点索引列表
    with open(path, "r", encoding="utf-8", errors="ignore") as f:
        for line in f:
            if line.startswith("v "):
                p = line.split()
                xs.append(float(p[1])); ys.append(float(p[2])); zs.append(float(p[3]))
            elif line.startswith("f "):
                polys.append([int(t.split("/")[0]) for t in line.split()[1:]])
    return (xs, ys, zs), polys


def build(path):
    """源 .obj → three 几何 dict（schema 见模块头）。part_peek 的 suspect/parts 作权威口径。"""
    (xs, ys, zs), polys = load_raw_obj(path)
    nv = len(xs)
    r = analyze(path, vertex_maps=True)
    if "error" in r:
        return r
    vertex_comp = r["vertex_comp"]  # 原始 1-based 顶点（列表 0-based）→ 件下标

    tris = []       # flat 0-based
    edges = []      # nested [a,b] 0-based，无向去重
    seen_edge = set()
    for poly in polys:
        idx = [v - 1 for v in poly]           # 1-based → 0-based
        for k in range(1, len(idx) - 1):      # 扇形三角化
            tris.extend([idx[0], idx[k], idx[k + 1]])
        for k in range(len(idx)):             # 真实拓扑边
            a, b = idx[k], idx[(k + 1) % len(idx)]
            ek = (a, b) if a < b else (b, a)
            if ek not in seen_edge:
                seen_edge.add(ek)
                edges.append([ek[0], ek[1]])

    # suspect 逐顶点：查该顶点所在件（component 下标）→ part_peek 是否标 suspect
    part_sus = [1 if p.get("suspect") else 0 for p in r["parts"]]
    suspect = [part_sus[ci] if 0 <= ci < len(part_sus) else 0 for ci in vertex_comp]

    # 161/162：判据类别 + 高度带逐顶点。全部从 part_peek 已判字段解析映射，零新增指标。
    # 主判据取 suspect 字符串第一个 flag（薄壳/负体积/碎/开壳/非流形）——与逐件表文案同口径。
    _FLAG_CODE = {"薄壳": 1, "负体积": 2, "碎": 3, "开壳": 4, "非流形": 5}
    part_flags = []
    part_bands = []
    for p in r["parts"]:
        first = (p.get("suspect") or "").split()[0] if p.get("suspect") else ""
        code = next((v for k, v in _FLAG_CODE.items() if first.startswith(k)), 0)
        part_flags.append(code)
        yb = p.get("y_band") or 0
        part_bands.append(0 if yb < .20 else 1 if yb < .45 else 2 if yb < .70
                          else 3 if yb < .85 else 4)
    flags = [part_flags[ci] if 0 <= ci < len(part_flags) else 0 for ci in vertex_comp]
    bands = [part_bands[ci] if 0 <= ci < len(part_bands) else 0 for ci in vertex_comp]

    positions = [[round(xs[i], 4), round(ys[i], 4), round(zs[i], 4)] for i in range(nv)]
    return {
        "generated_kind": "obj_three",   # 前端据此知道白模读数（无 poses/severity）
        "source": os.path.abspath(path),
        "file": os.path.abspath(path),
        "space": "obj_native",           # 坐标按 OBJ 原样，非 gltf_yup_world，别当身高
        "gate_mm": None,
        "n_verts": nv, "n_edges": len(edges), "n_tris": len(tris),
        "verts": r["verts"], "faces": r["faces"], "mb": r.get("mb"),
        "raw_components": r["raw_components"],
        "component_count": len(r["parts"]),
        "positions": positions,
        "triangles": tris,
        "edges": edges,
        "components": vertex_comp,
        "suspect": suspect,
        "flags": flags,
        "bands": bands,
        "severity": [],                  # 白模无形变 → 不铺热力通道
        "seam_pairs_total": 0,          # renderStats 对 null 直接 .toLocaleString() 炸（实测）→ 补 0 兜底
        "poses": [], "uvs": [], "textures": [],
        "parts": r["parts"],
    }


def out_default(path):
    """默认落盘路径：reports/part/<资产>/<件名>_three.json（沿用 E2 契约目录）。
    资产名从 obj 路径里找仓内一级目录；找不到退回件名同级。"""
    here = os.path.dirname(os.path.abspath(__file__))
    root = os.path.dirname(here)
    ap = os.path.abspath(path)
    rel = os.path.relpath(ap, root).replace("\\", "/")
    adir = rel.split("/")[0] if not rel.startswith("..") else ""
    stem = os.path.splitext(os.path.basename(path))[0]
    d = os.path.join(here, "reports", "part", adir) if adir else os.path.dirname(ap)
    return os.path.join(d, stem + "_three.json")


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__); return 0
    path = argv[0]
    out = None
    if "--out" in argv:
        out = argv[argv.index("--out") + 1]
    if not out:
        out = out_default(path)
    if os.path.isfile(out) and os.path.getmtime(out) >= os.path.getmtime(path):
        print(f"cache hit → {out}（源未变，跳过）")
        return 0
    r = build(path)
    if "error" in r:
        print(f"{os.path.basename(path)}: {r['error']}"); return 1
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    with open(out, "w", encoding="utf-8") as f:
        json.dump(r, f, ensure_ascii=False, separators=(",", ":"))
    cov = sum(1 for c in r["components"] if c >= 0)
    n_sus = sum(1 for p in r["parts"] if p.get("suspect"))
    print(f"obj_three verts={r['n_verts']:,} tris={r['n_tris']:,} edges={r['n_edges']:,} "
          f"件={r['component_count']}（可疑 {n_sus}） comp覆盖={cov}/{r['n_verts']} → {out}")
    if cov != r["n_verts"]:
        print("⚠ 有顶点未落到件（vertex_comp=-1）——并查集与原始顶点映射漏，别用这版")
    return 0


if __name__ == "__main__":
    sys.exit(main())
