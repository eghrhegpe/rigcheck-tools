# -*- coding: utf-8 -*-
"""core/arm/sweep_rules.py — 手臂参数扫掠的输出解析纯函数（纯 stdlib）。

从 `pose/pose_arm_sweep.py` 拆出：`--extra` 键值解析、rig_parts2 stdout 的
DISP/STRETCH/THICK/SEAM 读数抽取、基线拉伸扫描的行匹配。进程调用与拼图留在脚本。
"""
from __future__ import annotations

import re

NUM = r"([-\d.]+)"


def parse_extra(text):
    """`--extra "A=1,B=2"` → {"A": "1", "B": "2"}；只按第一个 = 切，空段忽略。"""
    extra = {}
    for kv in (x.strip() for x in text.split(",")):
        if not kv:
            continue
        k, v = kv.split("=", 1)
        extra[k.strip()] = v.strip()
    return extra


def parse_run_output(txt):
    """单档 rig_parts2 输出 → {ok, raw, stretch_global?, stretch_arm?, verts}。"""
    rec = {"ok": "LEAK_TOTAL 0" in txt, "raw": {}}
    for line in txt.splitlines():
        if line.startswith(("DISP ", "STRETCH ", "THICK ", "SEAM ")):
            rec["raw"][line.split()[0] + "_" + line.split()[1]] = line
    m = re.search(r"STRETCH\s+\S+\s+max=" + NUM, txt)
    if m:
        rec["stretch_global"] = float(m.group(1))
    m = re.search(r"arm n=\d+ max=" + NUM, txt)
    if m:
        rec["stretch_arm"] = float(m.group(1))
    m = re.search(r"PREP\s+arm\s+verts=(\d+)", txt)
    rec["verts"] = int(m.group(1)) if m else None
    return rec


def parse_baseline_stretch(txt, pose):
    """基线扫描输出 → (arm_max, gmax)；只读 STRETCH 行且 tag 以 pose 开头。"""
    arm_max = gmax = None
    for ln in txt.splitlines():
        if not ln.startswith("STRETCH "):
            continue
        parts = ln.split()
        tag = parts[1]
        if not tag.startswith(pose):
            continue
        mg = re.search(r"max=" + NUM, ln)
        ma = re.search(r"arm n=\d+ max=" + NUM, ln)
        gmax = float(mg.group(1)) if mg else gmax
        arm_max = float(ma.group(1)) if ma else arm_max
    return arm_max, gmax