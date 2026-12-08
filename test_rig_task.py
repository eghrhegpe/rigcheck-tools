# -*- coding: utf-8 -*-
"""test_rig_task.py — 任务卡与 U3 准入证据的「同件比对」

为什么要有（docs/1109 §二）：T1 把 `checks.bindgate.motion_smoke.ran` 当 U3 准入，
但旧证据只证明「某个时刻跑过烟测」，不证明「跑的就是现在这份 blend」。
重刷权重后 `ran=true` 仍在，U3 照过——本文件把「同一份 blend 指纹」钉成判据。

判据只有一个：`motion_smoke_ok(checks, root)`。这里从资产目录端到端走一遍
`rig_task.card()`，不只测纯函数——否则函数改了、调用点没传根，仍会放行。
"""
import hashlib
import json
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import rig_task as rt  # noqa: E402
import rigcheck_util as u  # noqa: E402

OK, BAD = 0, []


def check(name, cond, detail=""):
    global OK
    if cond:
        OK += 1
    else:
        BAD.append((name, detail))


def _sha12(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()[:12]


def make_asset(tmp, evidence_sha="current", rel="资产A/rig.blend", write_sha=True):
    """造一件「已绑骨、没动作、烟测已登记」的最小资产，返回 (资产目录, 报告目录)。"""
    asset = tmp / "资产A"
    asset.mkdir(parents=True, exist_ok=True)
    blend = asset / "rig.blend"
    blend.write_bytes(b"blend-v1\n")           # 假的绑定文件，只要字节稳定
    sha = _sha12(blend) if evidence_sha == "current" else evidence_sha
    doc = {
        "files": {"blend": "资产A/rig.blend"},
        "rig": {"joints": 73},
        "checks": {"bindgate": {
            "rev": 4, "verdict": "OK",
            "motion_smoke": {"ran": True, "g6": "OK", "g8": "SKIP", "clip": 1, "cells": 3},
            "blend": rel,
        }},
    }
    if write_sha:
        doc["checks"]["bindgate"]["blend_sha"] = sha
    (asset / "asset.json").write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    return asset, tmp / "reports"


tmp_root = Path(tempfile.mkdtemp(prefix="rigtask_"))
try:
    # 1) 指纹一致 → 放行进 U3（现状就该如此）
    asset, reports = make_asset(tmp_root / "ok")
    c = rt.card(asset, reports, root=tmp_root / "ok")
    check("同指纹 → U3/U4 动作", c["stage"].startswith("U3"), c["stage"])
    check("同指纹不拦", not any("指纹" in b for b in c["blockers"]), str(c["blockers"]))

    # 2) 重刷权重（同路径、字节变了）→ 旧证据必须失效
    asset, reports = make_asset(tmp_root / "stale")
    (asset / "rig.blend").write_bytes(b"blend-v2-after-rebake\n")
    c = rt.card(asset, reports, root=tmp_root / "stale")
    check("重刷权重后旧 ran 不得放行", c["stage"].startswith("U2"), c["stage"])
    check("拦住时说明是指纹陈旧",
          any("指纹" in b and "不一致" in b for b in c["blockers"]), str(c["blockers"]))
    check("拦住时给出重跑命令",
          any("bindgate" in t and "--register" in t for t in c["todo"]), str(c["todo"]))

    # 3) 旧登记没写指纹 → 无法证明对应当前件，按陈旧处理（fail closed）
    asset, reports = make_asset(tmp_root / "nosha", write_sha=False)
    c = rt.card(asset, reports, root=tmp_root / "nosha")
    check("缺 blend_sha 的旧证据不放行", c["stage"].startswith("U2"), c["stage"])

    # 4) 证据指向的 blend 不在了 → 不放行
    asset, reports = make_asset(tmp_root / "gone")
    (asset / "rig.blend").unlink()
    c = rt.card(asset, reports, root=tmp_root / "gone")
    check("证据件丢失不放行", c["stage"].startswith("U2"), c["stage"])

    # 5) 相对路径按资产根解析（生产里 register 写的是仓内相对路径）
    asset, reports = make_asset(tmp_root / "rel")
    c = rt.card(asset, reports, root=tmp_root / "rel")
    check("相对路径能解析到当前件", c["stage"].startswith("U3"), c["stage"])

    # 6) 纯函数：ran=false / G6 FAIL 的老判据不被指纹逻辑覆盖
    ok, why = u.motion_smoke_ok({"bindgate": {"motion_smoke": {"ran": False}}})
    check("未跑仍先报未跑", ok is False and "未跑" in why, why)
    ok, why = u.motion_smoke_ok({"bindgate": {"motion_smoke": {"ran": True, "g6": "FAIL", "g8": "OK"},
                                              "blend": "x", "blend_sha": "0" * 12}})
    check("G6 FAIL 优先于指纹判词", ok is False and "FAIL" in why, why)
finally:
    import shutil
    shutil.rmtree(tmp_root, ignore_errors=True)

if BAD:
    print("FAIL %d 项：" % len(BAD))
    for n, d in BAD:
        print("  -", n, d)
    sys.exit(1)
print("OK %d 项（任务卡 U3 准入的 blend 指纹比对）" % OK)
