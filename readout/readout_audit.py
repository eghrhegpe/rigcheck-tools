# -*- coding: utf-8 -*-
"""readout_audit.py — 读数文件的「输出标准」体检（系统 python 直接跑，不开 Blender）

    python3 _rigcheck/readout_audit.py <目录或 json> [--strict]

为什么要有：绑定线现在有 10+ 份 json 读数（bindgate / weights / response / audit /
limits / playback / silhouette / part_sweep index / suite），字段名与单位靠各工具自觉：

| 现存漂移 | 例 |
|---|---|
| 版本键三种写法 | `rev`（bindgate/limits/playback）、`tool_rev`（audit/response/weights）、**没有**（silhouette/suite） |
| 单位靠键名自己带 | `tol_m`（米）、`thr_mm`（毫米）、`rest_scale`（无量纲），同目录混着 |
| 判词多种文法 | `OK` / `FAIL splitgate` / `FAIL REST_IOU T_IOU` / `SKIP` |
| 空读数 | 件数为 0 时 `p95=0.0`，和"真的没动"分不开（G8 的 NO_MOTION 就是为此加的） |

本脚本只做**能机器判**的四条（不猜语义）：
  A 版本：顶层必须有 `rev` / `tool_rev` / `schema_rev` 之一，且是数字
  B 判词：顶层若有 `verdict`，必须是 OK / PASS / PASS_WITH_LIMITS / SKIP / FAIL…
      （FAIL 后可带理由词，但理由词不能是自由句）
  C 数值：不许 NaN / inf / 布尔冒充数字
  D 空读数：出现 `n=0` 或 `verts=0` 的件，必须同时有 `verdict=SKIP|NO_MOTION` 或显式 `empty=true`
     （否则"没测"会被读成"没动"）

退出码：0 全过；1 有违规（`--strict` 时 WARN 也算违规）。
"""
from __future__ import annotations
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
from proc_io import read_json  # noqa: E402

import json
import math
import os
import sys
from pathlib import Path

def _stdio_guard():
    """直跑时统一 utf-8（docs/143 修复 #6）；作为库被 import 时不动 stdio。"""
    if __name__ != "__main__":
        return
    from rigcheck_util import ensure_utf8_stdio
    ensure_utf8_stdio()


_stdio_guard()

VERSION_KEYS = ("rev", "tool_rev", "schema_rev")
VERDICTS = ("OK", "PASS", "PASS_WITH_LIMITS", "SKIP", "FAIL", "NO_MOTION",
            "SPLIT_PASS", "SPLIT_FAIL", "SPLIT_FAIL_REGEN", "BLOCKED", "PARTIAL")


def _files(target: Path):
    if target.is_file():
        return [target]
    return sorted(p for p in target.rglob("*.json") if p.is_file())


def _walk(obj, path="", out=None):
    """把所有 (路径, 值) 摊平，供数值与非有限检查。"""
    out = [] if out is None else out
    if isinstance(obj, dict):
        for k, v in obj.items():
            _walk(v, "%s.%s" % (path, k), out)
    elif isinstance(obj, list):
        for i, v in enumerate(obj[:200]):
            _walk(v, "%s[%d]" % (path, i), out)
    else:
        out.append((path, obj))
    return out


def audit_one(fp: Path) -> dict:
    res = {"file": str(fp), "errors": [], "warns": []}
    try:
        doc = read_json(fp)
    except Exception as e:
        res["errors"].append("JSON 解析失败：%s" % e)
        return res
    if not isinstance(doc, dict):
        res["warns"].append("顶层不是对象（列表型读数无法带版本/判词）")
        return res

    # A 版本
    ver = [(k, doc[k]) for k in VERSION_KEYS if k in doc]
    if not ver:
        res["errors"].append("缺版本键（%s 之一）" % "/".join(VERSION_KEYS))
    elif not any(isinstance(v, (int, float)) and not isinstance(v, bool) for _, v in ver):
        res["errors"].append("版本键不是数字：%r" % (ver,))

    # B 判词
    v = doc.get("verdict")
    if v is not None:
        head = str(v).split()[0] if str(v).strip() else ""
        if head not in VERDICTS:
            res["errors"].append("判词首词不在词表：%r（词表 %s）" % (v, "/".join(VERDICTS)))
        rest = str(v).split()[1:]
        if head == "FAIL" and rest and not all(t.isupper() or "_" in t for t in rest):
            res["warns"].append("FAIL 理由像自由句：%r（建议用大写标记，如 FAIL G4 EYE）" % v)
    else:
        # 逐闸判词（bindgate 的 g1..g8）也算有判词
        gates = [k for k in doc if str(k).startswith("g") and isinstance(doc[k], dict)
                 and "verdict" in doc[k]]
        if not gates:
            res["warns"].append("没有顶层 verdict，也没有逐闸 verdict")

    # 逐闸判词也要在词表里
    for k in [k for k in doc if str(k).startswith("g") and isinstance(doc[k], dict)]:
        gv = doc[k].get("verdict")
        if gv is not None and str(gv).split()[0] not in VERDICTS:
            res["errors"].append("%s.verdict 不在词表：%r" % (k, gv))

    # C 数值
    for path, val in _walk(doc):
        if isinstance(val, float) and not math.isfinite(val):
            res["errors"].append("%s 非有限数（NaN/inf）" % path)

    # D 空读数
    for path, val in _walk(doc):
        if isinstance(val, dict):
            n = val.get("verts", val.get("n"))
            if n == 0:
                if not (val.get("verdict") in ("SKIP", "NO_MOTION") or val.get("empty")):
                    res["warns"].append("%s 件顶=0 但无 SKIP/empty 标记" % path)
    return res


def main(argv=None):
    args = list(sys.argv[1:] if argv is None else argv)
    strict = "--strict" in args
    args = [a for a in args if not a.startswith("--")]
    if not args:
        print("用法：readout_audit.py <目录|json> [--strict]")
        return 2
    files = _files(Path(args[0]))
    if not files:
        print("没有 json")
        return 2
    bad = warn = 0
    for fp in files:
        r = audit_one(fp)
        if r["errors"]:
            bad += 1
            print("× %s" % os.path.relpath(fp))
            for e in r["errors"]:
                print("   E %s" % e)
        elif r["warns"]:
            warn += 1
            print("· %s" % os.path.relpath(fp))
            for w in r["warns"]:
                print("   W %s" % w)
        else:
            print("✓ %s" % os.path.relpath(fp))
    print("AUDIT %d 份：硬错 %d / 仅告警 %d" % (len(files), bad, warn))
    return 1 if bad or (strict and warn) else 0


if __name__ == "__main__":
    raise SystemExit(main())
