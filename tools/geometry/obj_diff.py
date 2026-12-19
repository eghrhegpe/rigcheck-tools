"""obj_diff.py — 两个生成件版本的体检数对比（纯 Python，复用 obj_peek）

    python _rigcheck\\run.py objdiff a.obj b.obj

为什么存在：生成端出一版就要回答「这版到底改了什么」。跑两遍 obj_peek 再人工对数
容易看漏（v1–v4 九个指标 × 正负向）；焊没焊、碎块多没多、UV 出现没出现、
轴向有没有变（201 的教训：照抄模板前必须量轴向，轴向变了骨就摆进空气），
一张 Δ 表读完。只对比，不判好坏——判定回 rigfit。
"""
import os
import re
import sys as _sys

_sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from rigcheck_util import pad as _pad, sha256_of   # noqa: E402  （显示宽度补空格/读数指纹唯一实现）

# 读数指纹（2026-12-02 普查 top3①）：Δ 读数 167 份全缺指纹 → mtime 门控下「判据升级前
# 落盘的旧 Δ 永不重算」。双源 sha（short=16，与 part_peek/uv_peek 同口径）+ 判据版本；
# 消费端按「缺字段=unpinned」判新鲜（docs/720 五态）。
DIFF_TOOL_REV = 2   # 2：Δ 里带 metric_rev，消费端据此跳过换过口径的键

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


def diff(a_path: str, b_path: str) -> str:
    from diagnostics.probes.obj_peek import peek
    A, B = peek(a_path), peek(b_path)
    lines = [f"== objdiff {os.path.basename(a_path)} → {os.path.basename(b_path)} =="]

    for key, label, fmt, direction in _METRICS:
        a, b = A[key], B[key]
        d = b - a
        # 只显示增减方向，不判好坏：真实资产之间的差异不带方向（docs/1047），
        # 方向只在受控扰动标定台（criterion_probe）里才成立。
        flag = "↑" if d > 0 else ("↓" if d < 0 else "")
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


def diff_json(a_path: str, b_path: str, mode: str = "rev", judge_direction: bool = False) -> dict:
    """142/E1d：Δ 表机读版（viewer F2 变体页读这个，不解析纯文本）。

    指标真源=_METRICS（与 diff() 同一份键/label/direction，改判据只改一处）；
    verdict 行（拓扑/轴向/MB/mtllib）同样结构化。

    方向口径（docs/1047）：默认 **不判好坏**——真实资产 A/B 差异不带方向，`worse` 恒 None，
    只输出 `dir`（↑/↓/空）与 `delta`。只有受控扰动标定台（criterion_probe）传
    `judge_direction=True` 才用 direction 常量算出布尔 `worse`。
    """
    from diagnostics.probes.obj_peek import peek
    A, B = peek(a_path), peek(b_path)
    metrics = []
    for key, label, fmt, direction in _METRICS:
        a, b = A[key], B[key]
        d = b - a
        # 变差只在「受控扰动 + 方向已知」时成立；variant 跨变体对照本就不算退化（docs/1048）。
        worse = (bool(d) and bool(direction) and ((d > 0) != (direction > 0))
                 if (judge_direction and mode == "rev") else None)
        metrics.append({"key": key, "label": label, "a": a, "b": b, "delta": d,
                        "dir": "↑" if d > 0 else ("↓" if d < 0 else ""),
                        "direction": direction, "worse": worse})
    sa, sb = A["size_m"], B["size_m"]
    axes_a = sorted(range(3), key=lambda i: -sa[i])
    axes_b = sorted(range(3), key=lambda i: -sb[i])
    return {
        "a": os.path.basename(a_path), "b": os.path.basename(b_path),
        # 读数指纹（DIFF_TOOL_REV）：源件变过 / 判据升级 → 消费端重算（mtime 门控之外的硬依据）
        "src_sha_a": sha256_of(a_path, short=16), "src_sha_b": sha256_of(b_path, short=16),
        "tool_rev": DIFF_TOOL_REV,
        "metric_rev": METRIC_REV,
        "mode": mode,
        "metrics": metrics,
        "size_m_a": sa, "size_m_b": sb,
        "axes_swapped": axes_a != axes_b,   # 201：主轴次序变=被旋转过，抄 rig 模板前先量轴向
        "mb_a": A["mb"], "mb_b": B["mb"],
        "mtllib_a": bool(A["mtllib"]), "mtllib_b": bool(B["mtllib"]),
        "same_topology": A["verts"] == B["verts"] and A["faces"] == B["faces"],
    }


_VREV = re.compile(r"[-_]v\d+$")


def pair_mode(ra: str, rb: str) -> str:
    """两个件之间是哪种对照：同一母版重出（只差 -vN/_vN 尾缀）= rev，其余 = variant。

    rev 才允许算「恶化」；variant 只列差异（docs/1066/1093）。
    """
    stem = lambda x: os.path.splitext(os.path.basename(x))[0]
    sa, sb = stem(ra), stem(rb)
    return "rev" if sa != sb and _VREV.sub("", sa) == _VREV.sub("", sb) else "variant"


# ── 口径版本：指标的「含义」变了就不能跨版本比（2026-12-06）──────────────────
# sheet_comps 在 rev1 是「对原点的体积≈0」，rev2 是「最小主轴厚度<0.1mm」（docs/1058）。
# 存量 Δ 文件据此标 stale_keys，消费端跳过这些键，而不是拿两种含义的数字排大小。
METRIC_REV = 2
CHANGED_KEYS = {"sheet_comps": 2}


def mark_stale(dd: dict) -> dict:
    """给一份 Δ（可能是旧版落盘的）标上不可比键；原地改并返回，便于链式调用。"""
    rev = dd.get("metric_rev") or 0
    stale = [k for k, at in CHANGED_KEYS.items() if rev < at]
    dd["metric_rev"] = rev
    dd["stale_keys"] = stale
    return dd


def usable_worse(dd: dict) -> list:
    """可用的 worse 行：旧口径的键（stale_keys）一律不算，避免假恶化。"""
    stale = set(mark_stale(dd).get("stale_keys") or [])
    return [m for m in (dd.get("metrics") or []) if m.get("worse") and m.get("key") not in stale]
