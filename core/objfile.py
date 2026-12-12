"""OBJ 文本解析单一实现（顶点 / 纹理坐标 / 面）。

只做 `v` / `vt` / `f` 三种行；`f` 的索引按 OBJ 惯例 1-based 转 0-based，
不带 `vt` 的面在 VT 侧留 -1，交给调用方决定是否报错。
"""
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
