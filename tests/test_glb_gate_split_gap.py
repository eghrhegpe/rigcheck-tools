# -*- coding: utf-8 -*-
"""test_glb_gate_split_gap.py — 拆件闸门接进交付口（docs/818 落差 2/3）

背景：`deliver` 链只有 gate→deform→anim，**不含 split**；所以「拆件 FAIL 也照交、账本写 PASS」。
adopt A：把 split 结果接进 `glb_gate.gate()`——交付件旁边若有 `reports/split/<资产>.json`
且判 SPLIT_FAIL，出库闸门直接 FAIL（code=SPLIT_NOT_ACCEPTED），不再放过。
素材件（无 skin）单独标记 `skinned=False`，不混进「已交付未测形变」。

钉四条：
  1) split=SPLIT_FAIL → gate FAIL，带 SPLIT_NOT_ACCEPTED。
  2) split=SPLIT_PASS → 不出现 SPLIT_NOT_ACCEPTED。
  3) 没有 split 报告 → 不判（未知不拦，避免假红）。
  4) 无 skin 的件 → rec["skinned"] 为 False 且 INFO 指明素材件。

跑法：`python3 _rigcheck/tests/test_glb_gate_split_gap.py`
"""
from __future__ import annotations

import json
import os
import struct
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
from tools.glb import glb_gate    # noqa: E402

FAIL, N = [], [0]


def eq(name, a, b):
    N[0] += 1
    if a != b:
        FAIL.append(f"{name}: {a!r} != {b!r}")


def ok(name, cond, detail=""):
    N[0] += 1
    if not cond:
        FAIL.append(f"{name}: {detail}" if detail else name)


def write_glb(path: Path, gltf: dict):
    js = json.dumps(gltf).encode()
    js += b" " * (-len(js) % 4)
    body = struct.pack("<II", len(js), 0x4E4F534A) + js
    hdr = struct.pack("<III", 0x46546C67, 2, 12 + len(body))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(hdr + body)


_ACC = {"count": 8, "min": [0, 0, 0], "max": [1, 1, 1]}
SKINNED = {"skins": [{"joints": [0, 1, 2]}],
           "nodes": [{"name": "root"}, {"name": "a"}, {"name": "b"}, {"name": "c"}],
           "meshes": [{"primitives": [{"attributes": {"POSITION": 0}}]}],
           "accessors": [dict(_ACC)],
           "bufferViews": [{"buffer": 0, "byteLength": 96}]}
STATIC = {"meshes": [{"primitives": [{"attributes": {"POSITION": 0}}]}],
          "accessors": [dict(_ACC)],
          "bufferViews": [{"buffer": 0, "byteLength": 96}]}


def run_case(split_verdict):
    with tempfile.TemporaryDirectory() as td:
        tdp = Path(td)
        glb = tdp / "rigcheck-dist" / "测试资产" / "常服" / "x.glb"
        write_glb(glb, SKINNED)
        rep = tdp / "reports" / "split" / "测试资产.json"
        if split_verdict is not None:
            rep.parent.mkdir(parents=True, exist_ok=True)
            rep.write_text(json.dumps({"verdict": split_verdict}), encoding="utf-8")
        return glb_gate.gate(str(glb), reports_dir=str(tdp / "reports"))


# 1) SPLIT_FAIL 必须拦
r = run_case("SPLIT_FAIL")
eq("SPLIT_FAIL → verdict", r["verdict"], "FAIL")
ok("SPLIT_FAIL 带 SPLIT_NOT_ACCEPTED",
   any(f["code"] == "SPLIT_NOT_ACCEPTED" for f in r["findings"]),
   str([f.get("code") for f in r["findings"]]))

# 2) SPLIT_PASS 不拦
r = run_case("SPLIT_PASS")
ok("SPLIT_PASS 不出现 SPLIT_NOT_ACCEPTED",
   not any(f["code"] == "SPLIT_NOT_ACCEPTED" for f in r["findings"]))

# 3) 无报告不判（未知不红）
r = run_case(None)
ok("无 split 报告不产生 SPLIT_NOT_ACCEPTED",
   not any(f["code"] == "SPLIT_NOT_ACCEPTED" for f in r["findings"]))
eq("无报告 verdict", r["verdict"], "PASS")

# 4) 素材件标记
with tempfile.TemporaryDirectory() as td:
    tdp = Path(td)
    glb = tdp / "rigcheck-dist" / "素材件" / "x.glb"
    write_glb(glb, STATIC)
    r = glb_gate.gate(str(glb), reports_dir=str(tdp / "reports"))
eq("无 skin → skinned False", r.get("skinned"), False)
ok("素材件带 ASSET_NOT_DELIVERED 提示",
   any(f["code"] == "ASSET_NOT_DELIVERED" for f in r["findings"]),
   str([f.get("code") for f in r["findings"]]))

# 5) 同一资产多版本：split 结论是资产级，历史版本只报 INFO 不重复 FAIL
with tempfile.TemporaryDirectory() as td:
    tdp = Path(td)
    d = tdp / "rigcheck-dist" / "测试资产" / "常服"
    old = d / "莲-常服-绑定基线v22.glb"      # 真实命名：中文直接跟 vN，无连字符
    new = d / "莲-常服-绑定基线v24.glb"
    write_glb(old, SKINNED)
    write_glb(new, SKINNED)
    rep = tdp / "reports" / "split" / "测试资产.json"
    rep.parent.mkdir(parents=True, exist_ok=True)
    rep.write_text(json.dumps({"verdict": "SPLIT_FAIL"}), encoding="utf-8")
    r_old = glb_gate.gate(str(old), reports_dir=str(tdp / "reports"))
    r_new = glb_gate.gate(str(new), reports_dir=str(tdp / "reports"))
ok("历史版本不重复 FAIL", r_old["verdict"] != "FAIL")
ok("历史版本标 SPLIT_HISTORICAL",
   any(f["code"] == "SPLIT_HISTORICAL" for f in r_old["findings"]),
   str([f.get("code") for f in r_old["findings"]]))
eq("最新版本仍 FAIL", r_new["verdict"], "FAIL")

# 6) 坏报告 / 未知判词不拦（只认明确 FAIL 口径）
with tempfile.TemporaryDirectory() as td:
    tdp = Path(td)
    glb = tdp / "rigcheck-dist" / "坏报告资产" / "常服" / "x.glb"
    write_glb(glb, SKINNED)
    rep = tdp / "reports" / "split" / "坏报告资产.json"
    rep.parent.mkdir(parents=True, exist_ok=True)
    rep.write_text("{not json", encoding="utf-8")
    r = glb_gate.gate(str(glb), reports_dir=str(tdp / "reports"))
ok("坏 json 不拦交付", r["verdict"] == "PASS",
   str([f.get("code") for f in r["findings"]]))

with tempfile.TemporaryDirectory() as td:
    tdp = Path(td)
    glb = tdp / "rigcheck-dist" / "半过资产" / "常服" / "x.glb"
    write_glb(glb, SKINNED)
    rep = tdp / "reports" / "split" / "半过资产.json"
    rep.parent.mkdir(parents=True, exist_ok=True)
    rep.write_text(json.dumps({"verdict": "SPLIT_PARTIAL"}), encoding="utf-8")
    r = glb_gate.gate(str(glb), reports_dir=str(tdp / "reports"))
ok("SPLIT_PARTIAL 不拦（未列入 FAIL 口径）",
   not any(f["code"] == "SPLIT_NOT_ACCEPTED" for f in r["findings"]),
   str([f.get("code") for f in r["findings"]]))

if FAIL:
    print(f"FAIL {len(FAIL)}")
    for f in FAIL:
        print("  -", f)
    sys.exit(1)
print(f"PASS {N[0]} 项检查（split FAIL 拦交付、PASS/未知不拦、素材件可辨）")
