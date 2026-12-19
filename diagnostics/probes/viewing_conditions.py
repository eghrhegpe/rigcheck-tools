# AI生成
"""diagnostics/probes/viewing_conditions.py — 观看条件：把"够不够清晰"从感觉变成一条除法

**为什么要有这个文件**：本轮之前四个悬着的决策——8K 能否降 4K、莲 1369px 降 1K 是否无损、
spread 闸画 24 还是 30、texel density 区间——其实都是同一个问题的四个投影：
**在什么观看条件下，多少 px/m 才够**。资产侧的读数（覆盖率、有效边长、密度）一直没有消费者，
因为"消费者"不是某个工具，而是**观看条件**。

推导链（一条除法，没有经验系数）：

    px_per_m = 屏幕高像素 × 角色占屏比例 ÷ 角色实际高度(m)

例：1440p 屏（1440 px），角色满屏 0.9，角色 1.65 m → 1440×0.9÷1.65 = 786 px/m。

**已知局限（必须写明，否则这条除法会被当成定理）**：

1. 这是**正视投影**密度：屏幕上一像素对应表面上一片，但曲面侧向放大、背面自遮挡都不用这么多。
   所以它是**上界**（乐观）：按它算"够"，实际也够；按它算"不够"，实际可能够。方向上安全。
2. 角色高度取 1.65 m 是这批资产的默认；换成 Q 版/巨大体型要改。
3. 屏幕 DPI 不进这条式子——只看像素。手机 1080p 与显示器 1080p 在此等价，
   除非加"观看距离 → 视角"那一步（见 `angular_px_per_deg`，本轮未进判据）。

三个预置（改数字就改判据，改结构就得改测试）：

| 预置 | 屏幕 | 占屏 | 用途 |
|---|---|---|---|
| `hud_1080` | 1920×1080 | 0.85 | 低配/展台/网页内嵌 |
| `full_1440` | 2560×1440 | 0.90 | 默认目标（当前主线看片条件） |
| `close_1440` | 2560×1440 | 1.80（画面高 0.92 m） | 特写/立绘级 |

`char_frac` 与 `frame_height_m` **都登记在参数表里**（后者由前者派生，也显式写出）：
"4 件不足"的清单长度直接依赖它，藏着的假设一旦变，改的不是预置名而是一个没人看见的数。
"""
from __future__ import annotations
# path bootstrap: repo root + script dir (layered migration)
import os as _rc_os, sys as _rc_sys  # noqa: E402
_rc_ROOT = _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__))))
for _rc_p in (_rc_ROOT, _rc_os.path.dirname(_rc_os.path.abspath(__file__))):
    if _rc_p not in _rc_sys.path:
        _rc_sys.path.insert(0, _rc_p)
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
from proc_io import read_json  # noqa: E402
import json
from pathlib import Path

CONFIG = Path(__file__).resolve().parents[2] / "configs" / "viewing_conditions.json"
USAGE_CONFIG = Path(__file__).resolve().parents[2] / "configs" / "asset_usage.json"
USAGES = ("minify_only", "inspectable", "undecided")

DEFAULT_HEIGHT_M = 1.65
DEFAULT_PRESET = "full_1440"


def load(path: Path | str | None = None) -> dict:
    p = Path(path) if path else CONFIG
    return read_json(p)


def load_usage(path: Path | str | None = None) -> dict:
    p = Path(path) if path else USAGE_CONFIG
    return read_json(p)


def usage_for(key: str, cfg: dict | None = None) -> str:
    """按资产目录名/相对路径查使用方式；未登记 → `undecided`（fail-closed）。"""
    c = cfg or load_usage()
    for name, rec in (c.get("assets") or {}).items():
        if name and (name in key):
            u = (rec or {}).get("usage", "undecided")
            return u if u in USAGES else "undecided"
    return (c.get("_default") or {}).get("usage", "undecided")


def can_downgrade(usage: str) -> bool:
    """只有 minify_only 才允许降档：另外两种都可能被 1:1 检视，降了就删信息。"""
    return usage == "minify_only"


def px_per_m(preset: str = DEFAULT_PRESET, height_m: float | None = None,
             cfg: dict | None = None) -> float:
    """该预置要求的贴图密度（px/m，正视投影上界）。"""
    c = cfg or load()
    pr = c["presets"][preset]
    h = height_m if height_m is not None else c["character_height_m"]
    return pr["screen_h"] * pr["char_frac"] / h


def required_texel(preset: str, area_m2: float, coverage: float,
                   height_m: float | None = None) -> int:
    """该预置下，一张覆盖 `coverage` 的方形图集至少要多少边长。

        texel_density = tex × sqrt(coverage / area)  ≥  px_per_m
        ⇒ tex ≥ px_per_m × sqrt(area / coverage)

    这是"够不够清晰"的**唯一**判据来源；coverage 只作为分母出现，不再独立当阈值。
    """
    r = px_per_m(preset, height_m)
    return int(round(r * (area_m2 / max(coverage, 1e-6)) ** 0.5))


def density(tex: int, coverage: float, area_m2: float) -> float:
    """当前贴图实际密度（px/m）。"""
    return tex * (coverage / max(area_m2, 1e-6)) ** 0.5


def _verdict(tex: int, coverage: float, area_m2: float, preset: str,
             starved_frac: float | None) -> str:
    """判词：有体表面积数据就按它（≤5% OK / ≤30% MIX / >30% LOW），否则退回全局密度。"""
    if starved_frac is not None:
        if starved_frac <= 0.05:
            return "OK"
        if starved_frac <= 0.30:
            return "MIX"
        return "LOW"
    return "OK" if density(tex, coverage, area_m2) >= px_per_m(preset) else "LOW"


def plan(tex: int, coverage: float, area_m2: float, preset: str = DEFAULT_PRESET,
         height_m: float | None = None, usage: str = "undecided",
         starved_frac: float | None = None) -> dict:
    """`starved_frac`（体表面积低于该预置要求的比例）一旦给出，判词就按它算，
    不再用全局密度——全局是"平均"，对不均匀的资产会给出完全相反的结论
    （莲全局 1224 ≥ 785 判 OK，实际 84% 的身体不够）。"""
    """拆成两条独立判据：浪费（coverage 决定）与有损（密度决定）。

    - `waste_mtexel`：白扔多少 texel。分母是图集面积，与观看条件无关。
    - `max_tex`：保住该预置密度的最大可降档边长（取 ≤ 现档的 2 的幂）。
      这是"降到哪一档为止"，由观看条件决定，与覆盖率无关。
    """
    need = required_texel(preset, area_m2, coverage, height_m)
    # 达标的最近 2 的幂
    target = 1
    while target < need and target < 8192:
        target *= 2
    if target > tex:            # 现档不够：要升到 target
        can_drop, upgrade = None, target
    else:                       # 现档够：能降到哪一档（仍 ≥ need）
        can_drop, upgrade = tex, None
        while can_drop // 2 >= need and can_drop // 2 >= 1:
            can_drop //= 2
    allowed = can_downgrade(usage)
    if not allowed:
        can_drop, upgrade = None, (target if target > tex else None)
    return {
        "usage": usage,
        "downgrade_allowed": allowed,
        "blocked_by_usage": (not allowed) and target <= tex,
        "target_tex": target,
        "can_drop_to": can_drop,
        "upgrade_to": upgrade,
        "preset": preset,
        "required_px_per_m": round(px_per_m(preset, height_m), 0),
        "texel_density": round(density(tex, coverage, area_m2), 0),
        "required_tex": need,
        "waste_mtexel": round(tex * tex * (1 - coverage) / 1e6, 2),
        "max_tex": can_drop,
        "lossy_if_halved": density(tex // 2, coverage, area_m2) < px_per_m(preset, height_m),
        "verdict": _verdict(tex, coverage, area_m2, preset, starved_frac),
        "verdict_basis": "体表面积" if starved_frac is not None else "全局密度",
    }
