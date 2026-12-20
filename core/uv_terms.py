# -*- coding: utf-8 -*-
"""uv_terms.py — UV 指标术语单源（规范名 / 单位 / 口径 / 计算位置），附禁用别名表。

为什么存在：`docs/017-GLOSSARY.md` 是叙述版词表，但 UV 链上的数常被「同一个词算两个量」：
  · 「覆盖率」既有解析 UV 面积占比（0.4299），又有格心栅格 `covered_frac`（0.4300），
    还有 PIL 多边形填充口径（0.5073，碎片 chart 多时虚高 18%）；
  · 「膨胀率」在基准脚本里被写成 `actual_charts/charts_in`（chart 数比，不是面积膨胀）；
  · 「密度」同时指 `densities_*`（3D 面积/UV 面积）与 `rho_area_px_per_mm`（纹素/毫米）；
  · 「零缩放」只对**标定后图集**成立，相对原始资产是 k（蛋糕 k=0.90）。
本模块把这些量做成可被测试校验的注册表：名字 → 单位 → 阶段 → 公式 → 代码位置。
注册表数据在 `core/uv_terms_catalog.py`，本模块重导出全部符号并提供查询/校验/渲染。
`tests/test_uv_metric_terms.py` 把各公开函数的真实返回键与注册表对账，漏登记即 FAIL。

用法：
  python _rigcheck/core/uv_terms.py --doc     # 打印 markdown 表（贴进 017 §十二）
  python _rigcheck/core/uv_terms.py --check   # 自检：别名指向、必填字段、键名冲突
"""
from __future__ import annotations

import argparse
import json
import sys

if __package__:
    from core.uv_terms_catalog import (  # noqa: F401
        METRICS, ALIASES, API_KEYS, DIAGNOSTIC_KEYS, STRUCTURAL_KEYS, KEY_PREFIX,
    )
else:  # 直接运行本文件时（python core/uv_terms.py）
    import importlib
    _catalog = importlib.import_module("uv_terms_catalog")
    METRICS, ALIASES, API_KEYS, DIAGNOSTIC_KEYS, STRUCTURAL_KEYS, KEY_PREFIX = (
        _catalog.METRICS, _catalog.ALIASES, _catalog.API_KEYS, _catalog.DIAGNOSTIC_KEYS,
        _catalog.STRUCTURAL_KEYS, _catalog.KEY_PREFIX)


def resolve(key):
    """真实返回键 → 规范名（未登记返回 None）。"""
    if key in METRICS:
        return key
    for pre, target in KEY_PREFIX:
        if key.startswith(pre):
            return target
    return None


def documented(key):
    return resolve(key) is not None or key in STRUCTURAL_KEYS


def check():
    """注册表自检，返回问题列表（空 = 通过）。"""
    bad = []
    for name, spec in METRICS.items():
        for f in ("zh", "unit", "stage", "formula", "source"):
            if not spec.get(f):
                bad.append(f"{name}: 缺字段 {f}")
        if spec.get("stage") not in ("any", "pre_pack", "post_pack", "pack", "repair"):
            bad.append(f"{name}: stage 非法 {spec.get('stage')}")
    for alias, val in ALIASES.items():
        if not isinstance(val, tuple) or len(val) != 2:
            bad.append(f"别名 {alias}: 值须为 (规范名, 说明)")
            continue
        target, why = val
        if target not in METRICS:
            bad.append(f"别名 {alias}: 指向未登记规范名 {target}")
        if not why:
            bad.append(f"别名 {alias}: 缺说明")
        if alias in METRICS and alias != target:
            bad.append(f"别名 {alias}: 与规范名同名但指向 {target}，会造成同名异义")
    for api, keys in API_KEYS.items():
        for k in keys:
            if not documented(k):
                bad.append(f"{api}.{k}: 既未登记指标也未列为结构键")
    for api, keys in DIAGNOSTIC_KEYS.items():
        for k in keys:
            if not documented(k):
                bad.append(f"{api}.{k}: 诊断契约键未登记为指标/结构键")
    return bad


def undocumented(api, keys):
    """给定某 API 的真实返回键，返回既不在 METRICS 也不在 STRUCTURAL_KEYS 的。"""
    return sorted(k for k in keys if not documented(k))


def _cell(x):
    """markdown 表格单元格转义：公式里的 `|area2|` 这种绝对值竖线会把列切断（实测一行 10 个 |）。"""
    return str(x).replace("|", "\\|")


def to_markdown():
    """生成 markdown 表（docs/017-GLOSSARY.md §十二 的生成块 auto:uv-terms 真源）。"""
    lines = ["| 规范名 | 中文 | 单位 | 阶段 | 公式 / 口径 | 代码位置 | 坑 |",
             "|---|---|---|---|---|---|---|"]
    for name, s in METRICS.items():
        lines.append("| `{n}` | {zh} | {u} | {st} | {f} | `{src}` | {note} |".format(
            n=name, zh=_cell(s["zh"]), u=_cell(s["unit"]), st=_cell(s["stage"]),
            f=_cell(s["formula"]), src=_cell(s["source"]), note=_cell(s.get("note", ""))))
    lines.append("")
    lines.append("**禁用/易混别名**")
    lines.append("")
    lines.append("| 别写 | 改写为 | 理由 |")
    lines.append("|---|---|---|")
    for a, (t, why) in ALIASES.items():
        lines.append(f"| 「{_cell(a)}」 | `{t}` | {_cell(why)} |")
    return "\n".join(lines)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--doc", action="store_true", help="打印 markdown 表")
    ap.add_argument("--check", action="store_true", help="注册表自检")
    ap.add_argument("--json", action="store_true", help="打印注册表 JSON")
    a = ap.parse_args(argv)
    if a.doc:
        print(to_markdown())
        return 0
    if a.json:
        print(json.dumps(dict(metrics=METRICS, aliases={k: v[0] for k, v in ALIASES.items()}),
                         ensure_ascii=False, indent=1))
        return 0
    bad = check()
    for b in bad:
        print("ERR", b)
    print("uv_terms: metrics=%d aliases=%d problems=%d" % (len(METRICS), len(ALIASES), len(bad)))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())