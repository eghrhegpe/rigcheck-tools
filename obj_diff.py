"""obj_diff.py — 两个生成件版本的体检数对比（纯 Python，复用 obj_peek）

    python _rigcheck\\run.py objdiff a.obj b.obj

为什么存在：生成端出一版就要回答「这版到底改了什么」。跑两遍 obj_peek 再人工对数
容易看漏（v1–v4 九个指标 × 正负向）；焊没焊、碎块多没多、UV 出现没出现、
轴向有没有变（201 的教训：照抄模板前必须量轴向，轴向变了骨就摆进空气），
一张 Δ 表读完。只对比，不判好坏——判定回 rigfit。
"""
import os

# (peek 键, 显示名, 格式)；direction: +1 = 变大算改善, -1 = 变大算恶化, 0 = 中性
_METRICS = [
    ("verts",                "顶点",      ",d", 0),
    ("faces",                "面数",      ",d", 0),
    ("tri_equiv",            "三角≈",     ",d", -1),
    ("components",           "连通块",    ",d", -1),
    ("weld_components",      "焊后块数",  ",d", -1),
    ("dup_verts",            "重合顶点",  ",d", -1),
    ("boundary_edges",       "边界边",    ",d", -1),
    ("weld_boundary_edges",  "焊后边界边", ",d", -1),
    ("nonmanifold_edges",    "非流形边",  ",d", -1),
    ("flip_edges",           "绕向冲突边", ",d", -1),
    ("sheet_comps",          "薄片块",    "d",  -1),
    ("uv",                   "vt 条数",   ",d",  1),
]


def _pad(s: str, width: int) -> str:
    w = sum(2 if ord(c) > 127 else 1 for c in s)
    return s + " " * max(0, width - w)


def diff(a_path: str, b_path: str) -> str:
    from obj_peek import peek
    A, B = peek(a_path), peek(b_path)
    lines = [f"== objdiff {os.path.basename(a_path)} → {os.path.basename(b_path)} =="]

    for key, label, fmt, direction in _METRICS:
        a, b = A[key], B[key]
        d = b - a
        flag = ""
        if d and direction:
            worse = (d > 0 and direction < 0) or (d < 0 and direction > 0)
            flag = "↑恶化" if worse else "↓改善"
        lines.append(f" {_pad(label, 12)}{_pad(f'{a:{fmt}}', 12)}→{_pad(f'{b:{fmt}}', 12)}"
                     f"Δ{_pad(f'{d:+{fmt}}', 10)}{flag}")

    # 尺寸/轴向：span 三轴对调 = 网格被旋转过（201：照抄模板前先量轴向）
    sa, sb = A["size_m"], B["size_m"]
    lines.append(f" {_pad('尺寸 span', 12)}{_pad(f'{tuple(sa)}', 24)}→ {tuple(sb)}")
    axes_a = sorted(range(3), key=lambda i: -sa[i])
    axes_b = sorted(range(3), key=lambda i: -sb[i])
    if axes_a != axes_b:
        lines.append("          -> 注意： 主轴次序变了——网格被旋转/轴向对调过，抄 rig 模板前先量轴向（201）")
    if A["mb"] != B["mb"]:
        lines.append(f" {_pad('文件 MB', 12)}{A['mb']} → {B['mb']}")
    if bool(A["mtllib"]) != bool(B["mtllib"]):
        lines.append(f" {_pad('mtllib', 12)}{A['mtllib'] or '无'} → {B['mtllib'] or '无'}")
    same_topology = (A["verts"] == B["verts"] and A["faces"] == B["faces"])
    lines.append(f"拓扑{'未变' if same_topology else '变了'}"
                 + ("（纯权重/UV 级改动）" if same_topology else "（顶点/面数不同，权重不可直接平移）"))
    return "\n".join(lines)
