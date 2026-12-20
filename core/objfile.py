"""OBJ 文本解析单一实现（顶点 / 纹理坐标 / 面）。

只做 `v` / `vt` / `f` 三种行；`f` 的索引按 OBJ 惯例 1-based 转 0-based，
不带 `vt` 的面在 VT 侧留 -1，交给调用方决定是否报错。
"""
from collections import defaultdict

import numpy as np


def parse_obj(path):
    """→ (V (Nv,3) float64, VT (Nt,2) float64, F [(vidx[], vtidx[]), …])。"""
    V, VT, F = [], [], []
    with open(path) as fh:
        for ln in fh:
            if ln.startswith("v "):
                V.append([float(x) for x in ln.split()[1:4]])
            elif ln.startswith("vt "):
                VT.append([float(x) for x in ln.split()[1:3]])
            elif ln.startswith("f "):
                e = [s.split("/") for s in ln.split()[1:]]
                # 裸索引 `f a b c` 没有 vt 段；`f a//c` 的中段为空。两种都留 -1（见模块 docstring）
                F.append(([int(x[0]) - 1 for x in e],
                          [(int(x[1]) - 1) if len(x) > 1 and x[1] else -1 for x in e]))
    return np.array(V), np.array(VT), F

def tri_only(path):
    """只要「三角面等效」计数时的快速路径（R15，docgen `_source_tri` 专用）。

    tri_equiv 只依赖 face 行的顶点度分布：这里对 f 行做与 load_obj_faces **同一 tokenize**
    （`line.split()[1:]` 的逐行长度 → arity），折算公式逐字照抄 peek 的那行。
    跳过 v 坐标解析、焊接映射、连通块/UV/边界/焊接模拟——实测 4MB 件 peek 1.1s → 0.2s。
    口径不变的前提是「不重算」而是「少算」：arity 与 face 行一一对应，与 peek 全量结果位级一致。
    2026-12-20 从 diagnostics.probes.obj_peek 下沉 core（基础设施 docgen 只允许依赖 core）。
    """
    arity = defaultdict(int)
    with open(path, "r", encoding="utf-8", errors="ignore") as fh:
        for line in fh:
            if line.startswith("f "):
                arity[len(line.split()) - 1] += 1
    return arity.get(3, 0) + 2 * arity.get(4, 0) + sum((k - 2) * n for k, n in arity.items() if k > 4)
