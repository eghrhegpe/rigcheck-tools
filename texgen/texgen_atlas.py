# -*- coding: utf-8 -*-
"""texgen_atlas.py — Atlas Group 规划与等纹素预算模拟器（P1）。

把「整模单图集」改为「部件/材质级独立纹理生产单元」：
  · simulate_budget: 固定总纹素预算下，模拟多分辨率图集的纹素/显存（RGBA8 基础 + mipmap）
  · plan_atlas_groups: 在固定纹素预算内，按 3D 面积 × 优先级 分配每组分辨率（精确 DP，分辨率 2 的幂）
  · infer_kind: 从材质名粗判 face/hair/clothes/body/face_features/accessories（供 PMX/多材质参考用）

用法:
    python3 texgen/texgen_atlas.py --simulate 2048:3,1024:4
    python3 texgen/texgen_atlas.py --parts-json parts.json --budget-res 4096
"""
from __future__ import annotations
import argparse
import json
import math
import os as _os
import sys as _sys

_R = _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))
_sys.path.insert(0, _R)
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
from proc_io import write_json  # noqa: E402

REV = "texgen_atlas=1"
DEFAULT_ALLOWED_RES = (512, 1024, 2048, 4096)
DEFAULT_BUDGET_RES = 4096
KIND_PRIORITY = {
    "face": 1.6, "face_features": 1.4, "hair": 1.3, "body": 1.1,
    "clothes": 1.0, "accessories": 0.7, "other": 0.8,
}
_KIND_WORDS = [
    ("accessories", ("饰", "神之眼", "飘带", "花", "丝", "accessory", "acc", "ornament")),
    ("face_features", ("眼", "瞳", "eye", "眉", "睫", "lash", "brow", "口", "牙", "舌", "tooth", "tongue", "mouth", "脸红", "blush", "表情", "expression")),
    ("face", ("脸", "面", "head", "face")),
    ("hair", ("发", "hair", "brow_hair")),
    ("clothes", ("衣", "服", "裙", "袖", "领", "裤", "鞋", "袜", "帽", "包", "cloth", "dress", "skirt", "shoe", "sock", "sleeve", "coat", "top", "bot", "bra", "sailor", "cardigan", "stocking")),
    ("body", ("肌", "体", "皮肤", "body", "skin")),
]


def infer_kind(name):
    """按材质名关键词粗判语义部件；无法判断归 other。"""
    s = str(name or "").lower()
    for kind, words in _KIND_WORDS:
        if any(w.lower() in s for w in words):
            return kind
    return "other"


def _norm_res_counts(res_counts):
    if isinstance(res_counts, dict):
        items = [(int(k), int(v)) for k, v in res_counts.items()]
    else:
        items = [(int(r), 1) for r in res_counts]
    out = {}
    for r, n in items:
        if r <= 0 or n < 0:
            raise ValueError("invalid resolution/count: %r:%r" % (r, n))
        if n:
            out[r] = out.get(r, 0) + n
    return out


def simulate_budget(res_counts, *, channels=4, bytes_per_channel=1, mipmaps=True):
    """模拟给定分辨率/数量图集的纹素与显存；RGBA8 默认 4 通道 ×1 字节。"""
    counts = _norm_res_counts(res_counts)
    total_texels = sum(r * r * n for r, n in counts.items())
    bytes_per_texel = int(channels) * int(bytes_per_channel)
    base_bytes = total_texels * bytes_per_texel
    mip_factor = 4.0 / 3.0 if mipmaps else 1.0
    base_4k = 4096 * 4096
    return dict(
        res_counts={str(r): counts[r] for r in sorted(counts, reverse=True)},
        texture_count=int(sum(counts.values())),
        channels=int(channels), bytes_per_channel=int(bytes_per_channel),
        total_texels=int(total_texels),
        relative_to_4k=round(total_texels / float(base_4k), 6),
        base_mib=round(base_bytes / (1024.0 * 1024.0), 4),
        mipmap_mib=round(base_bytes * mip_factor / (1024.0 * 1024.0), 4),
        mipmaps=bool(mipmaps),
    )


def _part_weight(p, default_priority, priority_by_kind):
    kind = p.get("kind") or infer_kind(p.get("name"))
    pr = p.get("priority")
    if pr is None:
        pr = priority_by_kind.get(kind, default_priority)
    area3 = p.get("area3")
    if area3 is None:
        area3 = p.get("area3_cm2", p.get("weight", 1.0))
    try:
        area3 = float(area3)
    except (TypeError, ValueError):
        area3 = 1.0
    return kind, float(pr), max(area3, 1e-9)


def plan_atlas_groups(parts, *, budget_res=DEFAULT_BUDGET_RES, budget_texels=None,
                      allowed_res=DEFAULT_ALLOWED_RES, min_res=512, max_groups=None,
                      default_priority=1.0, priority_by_kind=None,
                      quality_weights=None, min_res_by_name=None,
                      importance=None, visibility=None):
    """固定总纹素预算内为每组分配分辨率（精确 DP，最大化 Σ weight·log2(res/min_res)）。

    parts: [{name, kind?, area3?, priority?, quality_weight?, min_res?, importance?, visibility?}, ...]
    quality_weights / importance / visibility: 可选的质量/语义/相机权重（默认 1.0）。
    min_res_by_name: 可选的分辨率硬下限。
      · weight = priority × area3 × quality_weight × importance × visibility
      · min_res_by_name / part.min_res 是该组的硬约束（必须属于 allowed_res 且 >= min_res）
    返回 plan dict；不可行预算/非法约束直接抛 ValueError，不静默超预算。
    """
    parts = list(parts or [])
    if not parts:
        raise ValueError("parts 不能为空")
    allowed = sorted({int(r) for r in allowed_res})
    if min_res not in allowed:
        raise ValueError("min_res 必须在 allowed_res 中")
    if any(r <= 0 or (r & (r - 1)) != 0 for r in allowed):
        raise ValueError("allowed_res 必须是 2 的幂")
    if max_groups is not None and len(parts) > int(max_groups):
        raise ValueError("part 数 %d 超过 max_groups=%d" % (len(parts), int(max_groups)))
    budget = int(budget_texels) if budget_texels is not None else int(budget_res) ** 2
    unit = int(min_res) ** 2
    if budget % unit != 0:
        raise ValueError("budget_texels 必须是 min_res^2 的整数倍")
    budget_units = budget // unit
    levels = [r for r in allowed if r >= min_res]
    costs = [(r // min_res) ** 2 for r in levels]
    if len(parts) > budget_units:
        raise ValueError("预算只够 %d 张 %d 贴图，少于 part 数 %d" % (budget_units, min_res, len(parts)))
    pby = dict(KIND_PRIORITY); pby.update(priority_by_kind or {})
    qw_map = {str(k): float(v) for k, v in (quality_weights or {}).items()}
    imp_map = {str(k): float(v) for k, v in (importance or {}).items()}
    vis_map = {str(k): float(v) for k, v in (visibility or {}).items()}
    min_map = {str(k): int(v) for k, v in (min_res_by_name or {}).items()}
    names = [str(p.get("name") or ("part_%d" % i)) for i, p in enumerate(parts)]
    unknown = (set(qw_map) | set(min_map) | set(imp_map) | set(vis_map)) - set(names)
    if unknown:
        raise ValueError("quality_weights/min_res_by_name/importance/visibility 含未知部件: %s" % sorted(unknown))
    info = []
    for i, p in enumerate(parts):
        name = names[i]
        kind, pr, area3 = _part_weight(p, default_priority, pby)
        def _pos_weight(kind, mapping):
            raw = mapping[name] if name in mapping else p.get(kind, 1.0)
            val = float(raw)
            if not math.isfinite(val) or val <= 0.0:
                raise ValueError("%s 必须是有限正数: %s=%r" % (kind, name, raw))
            return val
        qw = _pos_weight("quality_weight", qw_map)
        imp = _pos_weight("importance", imp_map)
        vis = _pos_weight("visibility", vis_map)
        if name in min_map:
            part_min = min_map[name]
        elif p.get("min_res") is not None:
            part_min = int(p.get("min_res"))
        else:
            part_min = int(min_res)
        if part_min not in levels or part_min < int(min_res):
            raise ValueError("min_res %d 必须在 allowed_res 中且 >= %d: %s" % (part_min, min_res, name))
        info.append(dict(name=name, kind=kind, priority=pr, area3=area3,
                         quality_weight=qw, importance=imp, visibility=vis,
                         min_res=part_min,
                         weight=pr * area3 * qw * imp * vis, source=p))
    n = len(info); B = budget_units
    NEG = -1e300
    dp = [NEG] * (B + 1); dp[0] = 0.0
    # choice[i][b] = level index chosen for part i to reach budget b
    choice = [[None] * (B + 1) for _ in range(n)]
    for i, it in enumerate(info):
        ndp = [NEG] * (B + 1)
        w = float(it["weight"])
        start_li = levels.index(it["min_res"])
        for b0 in range(B + 1):
            if dp[b0] <= NEG / 2:
                continue
            for li in range(start_li, len(costs)):
                c = costs[li]
                b = b0 + c
                if b > B:
                    continue
                val = dp[b0] + w * float(li)
                if val > ndp[b] + 1e-12:
                    ndp[b] = val; choice[i][b] = li
        dp = ndp
    best_b = max(range(B + 1), key=lambda b: dp[b])
    if dp[best_b] <= NEG / 2:
        raise ValueError("预算内无可行分配")
    # 回溯
    picks = [0] * n; b = best_b
    for i in range(n - 1, -1, -1):
        li = choice[i][b]
        picks[i] = li
        b -= costs[li]
    groups = []
    used_texels = 0
    for it, li in zip(info, picks):
        r = levels[li]
        tex = r * r
        used_texels += tex
        groups.append(dict(
            name=it["name"], kind=it["kind"], priority=round(it["priority"], 4),
            area3=round(it["area3"], 4), quality_weight=round(it["quality_weight"], 6),
            importance=round(it["importance"], 6), visibility=round(it["visibility"], 6),
            min_res=int(it["min_res"]), res=int(r), texels=int(tex),
            share_of_budget=round(tex / float(budget), 6),
            texel_density_scale=round(r / float(min_res), 3),
        ))
    budget_sim = simulate_budget({g["res"]: 1 for g in groups})
    baseline = simulate_budget({DEFAULT_BUDGET_RES: 1})
    return dict(
        schema="texgen_atlas_plan/1", rev=REV,
        budget_res=None if budget_texels is not None else int(budget_res),
        budget_texels=int(budget), budget_relative_to_4k=round(budget / float(4096 * 4096), 6),
        min_res=int(min_res), allowed_res=[int(r) for r in allowed],
        quality_weighted=any(abs(it["quality_weight"] - 1.0) > 1e-12 for it in info),
        importance_weighted=any(abs(it["importance"] - 1.0) > 1e-12 or abs(it["visibility"] - 1.0) > 1e-12 for it in info),
        quality_weights={it["name"]: round(it["quality_weight"], 6) for it in info},
        importance_by_name={it["name"]: round(it["importance"], 6) for it in info},
        visibility_by_name={it["name"]: round(it["visibility"], 6) for it in info},
        min_res_by_name={it["name"]: int(it["min_res"]) for it in info},
        objective="sum(priority*area3*quality_weight*importance*visibility*log2(res/min_res))",
        groups=groups, texture_count=len(groups), material_slots=len(groups),
        used_texels=int(used_texels), budget_used_frac=round(used_texels / float(budget), 6),
        leftover_texels=int(budget - used_texels),
        budget=budget_sim, baseline_4k=baseline,
        baseline_4k_single_slot=dict(res=4096, texture_count=1, material_slots=1),
        note="固定总纹素预算下的部件级多图集规划；显存为 RGBA8 未压缩估算（含 mipmap≈4/3）。",
    )


def _parse_sim(s):
    out = {}
    for tok in str(s).split(","):
        tok = tok.strip()
        if not tok:
            continue
        if ":" in tok:
            r, n = tok.split(":", 1)
            out[int(r)] = out.get(int(r), 0) + int(n)
        else:
            r = int(tok); out[r] = out.get(r, 0) + 1
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description="Atlas Group 规划 / 等纹素预算模拟器")
    ap.add_argument("--simulate", default="", help="分辨率:张数，逗号分隔，如 2048:3,1024:4")
    ap.add_argument("--parts-json", default="", help="parts JSON 文件（list 或 {parts:[...]}）")
    ap.add_argument("--budget-res", type=int, default=DEFAULT_BUDGET_RES)
    ap.add_argument("--min-res", type=int, default=512)
    ap.add_argument("--json", default="")
    a = ap.parse_args(argv)
    if a.simulate:
        out = simulate_budget(_parse_sim(a.simulate))
        if a.json:
            write_json(a.json, out)
        print("BUDGET textures=%d texels=%d rel4k=%.4f base=%.1f MiB mip=%.1f MiB" % (
            out["texture_count"], out["total_texels"], out["relative_to_4k"],
            out["base_mib"], out["mipmap_mib"]))
        return 0
    if a.parts_json:
        with open(a.parts_json, encoding="utf-8") as fh:
            data = json.load(fh)
        parts = data.get("parts", []) if isinstance(data, dict) else data
        out = plan_atlas_groups(parts, budget_res=a.budget_res, min_res=a.min_res)
        if a.json:
            write_json(a.json, out)
        print("ATLAS groups=%d used=%.3f budget=%d texels=%d mip=%.1f MiB" % (
            out["texture_count"], out["budget_used_frac"], out["used_texels"],
            out["budget"]["total_texels"], out["budget"]["mipmap_mib"]))
        for g in out["groups"]:
            print("  %-16s kind=%-12s res=%4d area3=%.2f pr=%.2f" % (
                g["name"][:16], g["kind"], g["res"], g["area3"], g["priority"]))
        return 0
    ap.print_help()
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
