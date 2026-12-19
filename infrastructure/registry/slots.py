"""slots.py — 槽位名单一事实源（2026-12-03，纯 stdlib、零依赖）。

**为什么要这个文件**：`绑定成品` 这一层目录名此前在 5 个模块里各写一遍字面量
（`docs_lint.py` / `new_asset.py` / `rigcheck_util.py` / `run.py` / `infrastructure/registry/status_scan.py`），
`参考图` 的槽位名单又是另一份（`rigcheck_util` 的四元组）。改一个漏四个，实测已经漂过一次：
`run.py` 的 `LAYOUT_DELIVERY_DIRS` 与 `status_scan` 的 `_ASSET_MARKERS` 各判各的。
这里只放**目录名/前缀**这一层常量与两个纯函数，判据（判定次序、退出码）仍留在各模块。

**分层背景**：资产拆成两根之后（不变量仓 `rigcheck-assets` + 本地绑定区），交付目录会先出现别名
`绑定工作区`（按生成源线分：`绑定工作区（tripo-p2.0）`），老目录 `绑定成品` 不改名。
别名表因此必须只有一份，否则「扫描认、交付不认」这种半兼容最难查。

用法：
    from infrastructure.registry import slots
    if slots.is_deliver(name): ...
    if slots.is_deliver_ptr(raw): ...      # 指针是否指向交付件（任一段命中）
"""
from __future__ import annotations

from pathlib import Path

# ── 目录名 ────────────────────────────────────────────────────────────────
DELIVER = ("绑定成品", "绑定工作区")   # 交付件目录：规范名在前，别名在后
DELIVER_CANON = DELIVER[0]             # 新建时写这个（别名只用于识别，不用于生成）
GEN_SRC = "生成源"                      # `生成源（tripo3d-p2）` 的前缀，v3 命名
REF = "参考图"                          # 参考图槽位（原始立绘/手办图/views 在它下面）
ARTBOOK = "设定集"                      # 资产级设定资料页（官方设定集扫描，跨服装、非生成输入）
POOL = "选稿池"                          # 资产级候选立绘池（选服装阶段）
REF_MARKERS = (REF, "原始立绘", "手办图", "views",       # 旧名，保留识别
               "权威源立绘", "三视图输入源", "整件三视图",   # 新分区（2026-12-03）
               "分件图", "补充参考", POOL,                  # 分区名，不可当服装名/资产名用
               ARTBOOK)                                     # 资产级参考区（不进服装层）
WORKDIR = ".work"                       # 本地工作区（不同步、不入库）


def is_deliver(name: str) -> bool:
    """目录名是否交付件槽位（含别名，**精确**匹配）。"""
    return name in DELIVER


def is_deliver_dir(name: str) -> bool:
    """目录名是否交付类目录（含**线名后缀**）：`绑定工作区（tripo-p2.0）` 也算。

    为什么单开一个：`is_deliver` 管「能不能当规范名去新建」，必须精确；
    扫描侧要看的是「这个名字是不是那类目录」，得按前缀。实测混用会漏——
    `deliver_subdirs` 曾只认精确名，按线分包后的件在版本链里直接消失（丛雨 3→0）。
    """
    for d in DELIVER:
        if name == d:
            return True
        if name.startswith(d + "（") and name.endswith("）"):   # 线名必须整段括号，别把「绑定成品说明」当交付目录
            return True
    return False


def is_deliver_ptr(raw: str) -> bool:
    """指针是否指向交付目录：**任一段**命中即算，不看扩展名。

    实测四种写法并存，只看首段会漏三种：
      `绑定成品/x.blend`（资产相对）｜`千恋万花-丛雨/绑定成品/x.blend`（树根相对，主仓实际写法）
      `./绑定成品/x.blend`｜`D:/GameDev/assets-3d-model/丛雨/绑定成品/x.blend`（绝对）
    """
    segs = [x for x in str(raw or "").replace("\\", "/").split("/")
            if x not in ("", ".", "..")]
    # 段名按「前缀」认，不按「完全相等」：`绑定工作区（tripo-p2.0）` 是带线名的同一槽位
    return any(x == d or x.startswith(d) for x in segs for d in DELIVER)


def deliver_line(name: str) -> str:
    """从 `绑定工作区（tripo-p2.0）` 取线名 `tripo-p2.0`；无括号返回 ""。

    绑定件按生成源分线（同一套服装 tripo 与混元拓扑不同、绑定参数不可复用），
    线名是**目录名括号里的那一段**，不从 asset.json 猜。
    """
    s = str(name or "")
    if "（" in s and s.endswith("）"):
        return s[s.index("（") + 1:-1]
    return ""


def is_gen_src(name: str) -> bool:
    """是否生成源目录（`生成源` 或 `生成源（…）`，也容忍 `生成源-xxx`）。"""
    return name == GEN_SRC or name.startswith(GEN_SRC)


def deliver_subdirs(parent):
    """父目录下**实际存在**的交付件目录，[(名字, Path)]，按 DELIVER 顺序（规范名在前）。

    别名并存期用这个，别写 `parent / "绑定成品"`——那样 `绑定工作区（tripo-p2.0）` 会被漏掉。
    """
    out = []
    for d in Path(parent).iterdir() if Path(parent).is_dir() else []:
        if d.is_dir() and is_deliver_dir(d.name):
            out.append((d.name, d))
    order = {n: i for i, n in enumerate(DELIVER)}
    # 规范名在前，其余（带线名后缀）按名字排，别依赖 iterdir 的偶然顺序
    out.sort(key=lambda x: (order.get(x[0], len(DELIVER)), x[0]))
    return out
