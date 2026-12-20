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

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))

from tools.rig import rig_task as rt    # noqa: E402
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


def _sha16(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()[:16]


def make_asset(tmp, evidence_sha="current", rel="资产A/rig.blend", write_sha=True,
               primary="资产A/rig.blend", joints=73):
    """造一件「已绑骨、没动作、烟测已登记」的最小资产，返回 (资产目录, 报告目录)。"""
    asset = tmp / "资产A"
    asset.mkdir(parents=True, exist_ok=True)
    blend = asset / "rig.blend"
    blend.write_bytes(b"blend-v1\n")           # 假的绑定文件，只要字节稳定
    sha = _sha12(blend) if evidence_sha == "current" else evidence_sha
    doc = {
        "files": {"blend": primary},
        "rig": {"joints": joints} if joints else {},
        "checks": {"bindgate": {
            "rev": u.rule_rev("bind_gate"), "verdict": "OK",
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

    # 5b) 已有动作 + 重刷权重：旧 ran 不能再把人抬到 S6（公共位置核烟测 + 降级短路）
    asset, reports = make_asset(tmp_root / "anim_stale")
    doc = json.loads((asset / "asset.json").read_text(encoding="utf-8"))
    doc["rig"]["animations"] = ["idle", "walk"]
    (asset / "asset.json").write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    (asset / "rig.blend").write_bytes(b"blend-v2-after-rebake\n")
    c = rt.card(asset, reports, root=tmp_root / "anim_stale")
    check("有动作 + 重刷权重 → 仍降 U2", c["stage"].startswith("U2"), c["stage"])
    check("降级后不叠「glb 缺失」混合态",
          not any("glb" in b for b in c["blockers"]), str(c["blockers"]))

    # 5c) 记录绝对写法 / 账主件相对写法 —— 归一化后同一份，不许误判陈旧
    asset, reports = make_asset(tmp_root / "abssame")
    doc = json.loads((asset / "asset.json").read_text(encoding="utf-8"))
    doc["checks"]["bindgate"]["blend"] = str((asset / "rig.blend").resolve())
    (asset / "asset.json").write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    c = rt.card(asset, reports, root=tmp_root / "abssame")
    check("绝对 vs 相对同一份 → 不降级", c["stage"].startswith("U3"), str(c["blockers"]))

    # 5d) 记录的是副件、账主件另指一份 → 陈旧（sha 相等也拦）
    asset, reports = make_asset(tmp_root / "other", primary="资产A/rig_alt.blend")
    c = rt.card(asset, reports, root=tmp_root / "other")
    check("记录路径 ≠ 账主件 → 降 U2", c["stage"].startswith("U2"), c["stage"])
    check("判词点明不是同一份", any("不是同一份" in b for b in c["blockers"]), str(c["blockers"]))

    # 5e) files.blend 按 rigcheck-dist 写、记录按仓根写 → 归一化后同一份（生产真实写法）
    dist = tmp_root / "dist"
    asset = dist / "rigcheck-dist" / "资产C"
    asset.mkdir(parents=True)
    blend = asset / "rig.blend"
    blend.write_bytes(b"blend-v1\n")
    doc = {
        "files": {"blend": "资产C/rig.blend"},
        "rig": {"joints": 73},
        "checks": {"bindgate": {
            "rev": u.rule_rev("bind_gate"), "verdict": "OK",
            "motion_smoke": {"ran": True, "g6": "OK", "g8": "SKIP"},
            "blend": "rigcheck-dist/资产C/rig.blend", "blend_sha": _sha12(blend),
        }},
    }
    (asset / "asset.json").write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    c = rt.card(asset, dist / "reports", root=dist)
    check("rigcheck-dist 相对 → 仓根相对 归一化相等",
          c["stage"].startswith("U3"), str(c["blockers"]))

    # 5f) 整闸 FAIL（非动作项）→ 就算烟测两项全绿也不许进 U3（芳乃账上的真实形态）
    asset, reports = make_asset(tmp_root / "verdict_fail")
    doc = json.loads((asset / "asset.json").read_text(encoding="utf-8"))
    doc["checks"]["bindgate"]["verdict"] = "FAIL"
    (asset / "asset.json").write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    c = rt.card(asset, reports, root=tmp_root / "verdict_fail")
    check("整闸 FAIL + 烟测全绿 → 降 U2", c["stage"].startswith("U2"), c["stage"])
    check("判词点明是绑权门禁",
          any("绑权门禁" in b for b in c["blockers"]), str(c["blockers"]))

    # 5g) 判据升版：旧 GATE_REV 的 PASS 不得过新闸
    asset, reports = make_asset(tmp_root / "old_rev")
    doc = json.loads((asset / "asset.json").read_text(encoding="utf-8"))
    doc["checks"]["bindgate"]["rev"] = u.rule_rev("bind_gate") - 1
    (asset / "asset.json").write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    c = rt.card(asset, reports, root=tmp_root / "old_rev")
    check("旧 GATE_REV → 降 U2", c["stage"].startswith("U2"), c["stage"])
    check("判词点明版本旧", any("GATE_REV" in b for b in c["blockers"]), str(c["blockers"]))

    # 5h) 老账没记 rev → 证不出哪版判据，fail closed
    asset, reports = make_asset(tmp_root / "no_rev")
    doc = json.loads((asset / "asset.json").read_text(encoding="utf-8"))
    doc["checks"]["bindgate"].pop("rev", None)
    (asset / "asset.json").write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    c = rt.card(asset, reports, root=tmp_root / "no_rev")
    check("缺 GATE_REV 的旧证据不放行", c["stage"].startswith("U2"), c["stage"])

    # 5i) 拆件读数只按资产名索引：旧 rev 的整模读数不许冒充当前件的门禁判词
    def write_split(reps, name, **kw):
        p = Path(reps) / "split" / f"{name}.json"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(kw, ensure_ascii=False), encoding="utf-8")

    split_cur = u.rule_rev("split_gate")
    asset, reports = make_asset(tmp_root / "split_old", joints=None)
    write_split(reports, "资产A", verdict="SPLIT_FAIL", gate_rev=split_cur - 1,
                codes=[{"msg": "件数 1"}])
    c = rt.card(asset, reports, root=tmp_root / "split_old")
    check("旧 rev 拆件读数标「不作数」", any("不作数" in b for b in c["blockers"]), str(c["blockers"]))
    check("旧 rev 读数不冒充「拆件门禁 FAIL」",
          not any(b.startswith("拆件门禁") for b in c["blockers"]), str(c["blockers"]))

    # 5j) 同 rev + src_sha 对得上 → 照常当门禁
    asset, reports = make_asset(tmp_root / "split_match", joints=None)
    write_split(reports, "资产A", verdict="SPLIT_FAIL", gate_rev=split_cur,
                src_sha=_sha16(asset / "rig.blend"), codes=[{"msg": "件数 1"}])
    c = rt.card(asset, reports, root=tmp_root / "split_match")
    check("可归属拆件读数照常报门禁", any(b.startswith("拆件门禁") for b in c["blockers"]),
          str(c["blockers"]))

    # 5k) 同 rev 但测的是另一版主件 → 不作数
    asset, reports = make_asset(tmp_root / "split_other", joints=None)
    write_split(reports, "资产A", verdict="SPLIT_FAIL", gate_rev=split_cur,
                src_sha="0" * 16, codes=[{"msg": "件数 1"}])
    c = rt.card(asset, reports, root=tmp_root / "split_other")
    check("读数测的是另一版 → 不作数", any("不作数" in b for b in c["blockers"]), str(c["blockers"]))

    # 5l) 读数连被测件都没记 → 无法归属，fail closed
    asset, reports = make_asset(tmp_root / "split_nofile", joints=None)
    write_split(reports, "资产A", verdict="SPLIT_FAIL", gate_rev=split_cur, codes=[])
    c = rt.card(asset, reports, root=tmp_root / "split_nofile")
    check("无 file/src_sha 的读数不可归属", any("无法归属" in b for b in c["blockers"]), str(c["blockers"]))

    # 5m) 已绑件（U2 已过）不再被拆件读数钉在 U1：只记追溯
    asset, reports = make_asset(tmp_root / "split_bound")
    write_split(reports, "资产A", verdict="SPLIT_FAIL", gate_rev=split_cur,
                src_sha=_sha16(asset / "rig.blend"), codes=[{"msg": "件数 1"}])
    c = rt.card(asset, reports, root=tmp_root / "split_bound")
    check("已绑件不被拆件读数钉回 U1", not c["stage"].startswith("U1"), c["stage"])
    check("已绑件的拆件读数转「注意：仅追溯」",
          any("仅追溯" in n for n in c.get("notes") or []), str(c.get("notes")))

    # 5n) 单骨姿态老读数只有数字、没有被测件 → 不作 U2 门槛，降为「注意」
    asset, reports = make_asset(tmp_root / "dp_old")
    doc = json.loads((asset / "asset.json").read_text(encoding="utf-8"))
    doc["checks"]["deform_probe"] = {"failed_poses": 100, "poses_run": 400}
    (asset / "asset.json").write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    c = rt.card(asset, reports, root=tmp_root / "dp_old")
    check("无归属的坏姿态数不拦 U2",
          not any("单骨姿态判坏" in b for b in c["blockers"]), str(c["blockers"]))
    check("转「注意：不可归属」", any("不可归属" in n for n in c.get("notes") or []),
          str(c.get("notes")))

    # 5o) 归属对得上 → 仍按 U2 绑权拦
    asset, reports = make_asset(tmp_root / "dp_match")
    doc = json.loads((asset / "asset.json").read_text(encoding="utf-8"))
    doc["checks"]["deform_probe"] = {"failed_poses": 100, "poses_run": 400,
                                     "src_sha": _sha16(asset / "rig.blend")}
    (asset / "asset.json").write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    c = rt.card(asset, reports, root=tmp_root / "dp_match")
    check("可归属的坏姿态仍拦 U2",
          any("单骨姿态判坏" in b for b in c["blockers"]), str(c["blockers"]))

    # 5p) 探针读数只记 `blend`（老字段名、无 src_sha）也能归属 → 照旧拦 U2
    asset, reports = make_asset(tmp_root / "dp_blendkey")
    doc = json.loads((asset / "asset.json").read_text(encoding="utf-8"))
    doc["checks"]["deform_probe"] = {"failed_poses": 100, "poses_run": 400,
                                     "blend": "资产A/rig.blend"}
    (asset / "asset.json").write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    c = rt.card(asset, reports, root=tmp_root / "dp_blendkey")
    check("只记 blend 的探针读数可归属并拦 U2",
          any("单骨姿态判坏" in b for b in c["blockers"]), str(c["blockers"]))

    # 5q) 有 glb 但 GLB 闸 FAIL：交付态也要亮红
    asset, reports = make_asset(tmp_root / "glb_fail")
    (asset / "rig.glb").write_bytes(b"glb\n")
    doc = json.loads((asset / "asset.json").read_text(encoding="utf-8"))
    doc["rig"]["animations"] = ["idle"]
    doc["checks"]["glb_gate"] = {"verdict": "FAIL"}
    (asset / "asset.json").write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    c = rt.card(asset, reports, root=tmp_root / "glb_fail")
    check("glb 存在但 GLB 闸 FAIL → 交付态亮红",
          any("glb 门禁" in b for b in c["blockers"]), str(c["blockers"]))

    # 6) 纯函数：ran=false / G6 FAIL 的老判据不被指纹逻辑覆盖
    ok, why = u.motion_smoke_ok({"bindgate": {"motion_smoke": {"ran": False}}})
    check("未跑仍先报未跑", ok is False and "未跑" in why, why)
    ok, why = u.motion_smoke_ok({"bindgate": {"motion_smoke": {"ran": True, "g6": "FAIL", "g8": "OK"},
                                              "blend": "x", "blend_sha": "0" * 12}})
    check("G6 FAIL 优先于指纹判词", ok is False and "FAIL" in why, why)
    ok, why = u.motion_smoke_ok({"bindgate": {
        "rev": u.rule_rev("bind_gate"), "verdict": "FAIL", "failed": ["G1", "G7"],
        "motion_smoke": {"ran": True, "g6": "OK", "g8": "OK"},
        "blend": "x.blend", "blend_sha": "0" * 12}})
    check("整闸 FAIL 判词带未过项", ok is False and "G1/G7" in why, why)
    ok, why = u.motion_smoke_ok({"bindgate": {
        "rev": u.rule_rev("bind_gate"), "verdict": "FAIL",
        "motion_smoke": {"ran": True, "g6": "OK", "g8": "OK"},
        "blend": "x.blend", "blend_sha": "0" * 12}})
    check("旧账无 failed → 判词不带空括号",
          ok is False and "未过项" not in why and "（）" not in why, why)
    ok, why = u.motion_smoke_ok({"bindgate": {
        "rev": u.rule_rev("bind_gate"), "verdict": "FAIL", "failed": "G6",
        "motion_smoke": {"ran": True, "g6": "OK", "g8": "OK"},
        "blend": "x.blend", "blend_sha": "0" * 12}})
    check("failed 写成字符串也不按字符拆", "G6" in why and "G/6" not in why, why)
finally:
    import shutil
    shutil.rmtree(tmp_root, ignore_errors=True)

if BAD:
    print("FAIL %d 项：" % len(BAD))
    for n, d in BAD:
        print("  -", n, d)
    sys.exit(1)
print("OK %d 项（任务卡 U3 准入的 blend 指纹比对）" % OK)
