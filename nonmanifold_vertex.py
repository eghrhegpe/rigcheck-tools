# -*- coding: utf-8 -*-
"""nonmanifold_vertex.py — 非流形顶点（真 bowtie vertex）检测：L0-06（只读，纯 Python）

## 为什么单独一件

`s3gate` 的 `MANIFOLD` 行数的是**非流形边**（被 ≥3 个面共用）。顶点级的坏法不在这条线上：
两个面扇可以只在**一个顶点**处相接，所有边都只有 1 或 2 个面——边检查全绿，顶点却是断的。
网格修复文献把这种顶点叫 bowtie vertex；它与「四边形面自交」（我们旧称的「蝶形」）**不是一件事**，
后者是几何畸变，见 `core.quadq.warped_quad_mask`。

判据在 `core.topo.vertex_link_stats`（唯一实现）：把过 v 的面摊成 link 图，要求
**连通 + 每个邻居 degree ≤ 2**（闭合环 = 内部点，开放链 = 边界点）。

## 四类结果，别混成一锅

| 分类 | 判据 | 责任 |
|---|---|---|
| `DISCONNECTED_FAN` | link 连通块 ≥ 2 | 真 bowtie vertex：两个面扇只共顶点（必断） |
| `BRANCHING_LINK` | link 某节点 degree ≥ 3 | 书脊式共边/共点多扇，翻面与权重都会炸 |
| `ISOLATED_VERTEX` | 没有任何面引用 | 干净但浪费，`obj_peek` 的 L0-04 已覆盖 |
| `ON_NONMANIFOLD_EDGE` | 该顶点在一条 ≥3 面共用的边上 | **单独统计、不并入上面两类**，避免与 L0-05 重复计数 |

`verdict` 只对前两类生效；后两类是「旁证/去重」用的记账字段。

## 输出契约（measurement / validity / verdict / evidence 四分）

    {"detector_id": "L0-06_NONMANIFOLD_VERTEX", "revision": "nmv_v1",
     "file": ..., "src_sha16": ...,
     "status": "ok" | "EMPTY_MESH" | "NO_FACES",
     "measurements": {...计数与分布...},
     "verdict": "PASS" | "FAIL",
     "evidence": {"worst": [{vertex_id, reason, link_components, link_max_degree, xyz}, ...]}}

`status != "ok"` 时 `verdict` 一律 `UNVERIFIED`——没测成不等于通过（矩阵四态）。

## 用法

    python _rigcheck/nonmanifold_vertex.py <x.obj|y.glb> [...] [--json out.json] [--top 20]

退出码：0 跑通（不代表 pass）；2 参数错/文件不存在。
"""
from __future__ import annotations

import json
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
for _p in (_HERE, os.path.join(_HERE, "part"), os.path.join(_HERE, "core")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

DETECTOR_ID = "L0-06_NONMANIFOLD_VERTEX"
REVISION = "nmv_v1"
TOP_N = 20


def _load_mesh(path):
    """→ (nv, coords, faces)。**返回的 faces 是 0-based**。

    `part_peek.load_obj` 按 OBJ 惯例给 1-based（面里能出现 nv 本身），`load_glb_mesh` 虽是
    0-based 但为了两个入口同一契约，这里统一减 1——检测器内部一律 0-based，越界会直接炸，
    比静默错一位安全。
    """
    from part import part_peek

    if path.lower().endswith(".glb"):
        nv, (xs, ys, zs), faces = part_peek.load_glb_mesh(path)
        coords = list(zip(xs, ys, zs))
    else:
        nv, coords, faces = part_peek.load_obj(path)
        if isinstance(coords, tuple) and len(coords) == 3:       # (xs, ys, zs) 形态
            coords = list(zip(*coords))
        else:
            coords = [tuple(c) for c in coords]
        faces = [[int(i) - 1 for i in f] for f in faces]
    return nv, coords, faces


def _np_bool(n, idx):
    import numpy as _np
    m = _np.zeros(int(n), dtype=bool)
    for i in idx:
        if 0 <= int(i) < int(n):
            m[int(i)] = True
    return m


def analyze_mesh(nv, faces, coords=None, top_n=TOP_N):
    """核心入口（测试可直接喂数组，不落盘、不读文件）。"""
    from core import topo

    st = topo.vertex_link_stats(faces, nv)
    comp = st["link_components"]
    deg = st["link_max_degree"]
    fan = st["fan_faces"]

    isolated = fan == 0
    disconnected = (comp >= 2) & ~isolated
    branching = (comp == 1) & (deg > 2) & ~isolated

    E, C = topo.face_edge_counts(faces)
    nm_edge_verts = set()
    for a, b in E[C >= 3].tolist():
        nm_edge_verts.add(int(a))
        nm_edge_verts.add(int(b))
    on_nm_edge = [v for v in sorted(nm_edge_verts) if not isolated[v]]
    on_edge_arr = _np_bool(nv, nm_edge_verts)

    # 分叉与「≥3 面共边」是同一事实的两面：v 处 link 某邻居 degree≥3 ⟺ 存在一条过 v 的边被
    # ≥3 个面共用。四版实测 288/279/339/282 个分叉点 100% 落在非流形边上，与 L0-05 的
    # MANIFOLD 行重复——默认不重复计缺陷；真出现「所有边都 1–2 面却分叉」才单列并置
    # status=INVARIANT_BROKEN（那说明判据或输入有问题，得人看）。
    branch_on_edge = branching & on_edge_arr
    branch_off_edge = branching & ~on_edge_arr

    defects = []
    for v in range(int(nv)):
        if isolated[v]:
            continue
        if disconnected[v]:
            defects.append((int(v), "DISCONNECTED_FAN", int(comp[v]), int(deg[v])))
        elif branch_off_edge[v]:
            defects.append((int(v), "BRANCHING_LINK", int(comp[v]), int(deg[v])))

    worst = []
    for v, reason, c, d in defects[:max(0, int(top_n))]:
        rec = {"vertex_id": v, "reason": reason, "link_components": c, "link_max_degree": d}
        if coords is not None and 0 <= v < len(coords):
            rec["xyz"] = [round(float(x), 2) for x in coords[v][:3]]
        worst.append(rec)

    measurements = {
        "vertices": int(nv),
        "faces": len(faces),
        "nonmanifold_vertices": len(defects),
        "disconnected_fan": int(disconnected.sum()),
        "branching_link": int(branching.sum()),
        "branching_on_nonmanifold_edge": int(branch_on_edge.sum()),
        "branching_off_edge": int(branch_off_edge.sum()),
        "isolated_vertices": int(isolated.sum()),
        "vertices_on_nonmanifold_edge": len(on_nm_edge),
        "vertices_on_nm_edge_not_in_defect": len([v for v in on_nm_edge
                                                  if not (disconnected[v] or branching[v])]),
        "dup_face_at_vertex": st["dup_face_at_vertex"],
        "link_max_degree_p99": (int(__import__("numpy").percentile(deg[~isolated], 99))
                                if (~isolated).any() else None),
    }
    status = "ok" if (int(nv) > 0 and len(faces) > 0) else ("EMPTY_MESH" if int(nv) == 0 else "NO_FACES")
    if branch_off_edge.any():
        status = "INVARIANT_BROKEN"      # 没被 nm 边解释的分叉：判据漏了或输入坏了
    verdict = "UNVERIFIED" if status != "ok" else ("FAIL" if defects else "PASS")

    return {"detector_id": DETECTOR_ID, "revision": REVISION, "status": status,
            "measurements": measurements, "verdict": verdict,
            "evidence": {"worst": worst,
                         "criterion": "link 连通 且 邻居 degree<=2（core.topo.vertex_link_stats）"}}


def analyze_file(path, top_n=TOP_N):
    from rigcheck_util import sha256_of

    nv, coords, faces = _load_mesh(path)
    out = analyze_mesh(nv, faces, coords, top_n=top_n)
    out["file"] = os.path.abspath(path)
    out["src_sha16"] = sha256_of(path, short=16)
    return out


def parse_argv(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    pos, kv = [], {}
    i = 0
    while i < len(argv):
        a = argv[i]
        if a.startswith("--"):
            k = a[2:]
            if "=" in k:
                k, v = k.split("=", 1)
            elif i + 1 < len(argv) and not argv[i + 1].startswith("--"):
                v = argv[i + 1]
                i += 1
            else:
                v = "1"
            kv[k.replace("-", "_")] = v
        else:
            pos.append(a)
        i += 1
    return pos, kv


def main(argv=None):
    from rigcheck_util import ensure_utf8_stdio

    ensure_utf8_stdio()
    pos, kv = parse_argv(argv)
    if not pos:
        print(__doc__.strip().splitlines()[0])
        print("用法：python _rigcheck/nonmanifold_vertex.py <x.obj|y.glb> [...] [--json out.json] [--top 20]")
        return 2
    miss = [p for p in pos if not os.path.exists(p)]
    if miss:
        print("nonmanifold_vertex: 找不到 %s" % "、".join(miss))
        return 2

    top_n = int(kv.get("top", TOP_N))
    results = []
    for p in pos:
        r = analyze_file(p, top_n=top_n)
        results.append(r)
        m = r["measurements"]
        print("NMV %-28s %s | 非流形顶点 %d（断扇 %d / 分叉 %d）| 边侧旁证 %d | 孤立 %d"
              % (os.path.basename(p), r["verdict"], m["nonmanifold_vertices"],
                 m["disconnected_fan"], m["branching_link"],
                 m["vertices_on_nonmanifold_edge"], m["isolated_vertices"]))
        for e in r["evidence"]["worst"][:5]:
            print("    v%-7d %-16s comp=%d deg=%d %s"
                  % (e["vertex_id"], e["reason"], e["link_components"],
                     e["link_max_degree"], e.get("xyz", "")))

    if kv.get("json"):
        out = os.path.abspath(kv["json"])
        os.makedirs(os.path.dirname(out) or ".", exist_ok=True)
        payload = results[0] if len(results) == 1 else {"detector_id": DETECTOR_ID,
                                                        "revision": REVISION, "results": results}
        with open(out, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, indent=1)
        print("    → %s" % out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())