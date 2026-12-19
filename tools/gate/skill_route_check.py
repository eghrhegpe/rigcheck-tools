#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""skill_route_check：检查阶段卡的入口路由是否完整、链接是否失效、硬闸是否齐全、
以及关键话术边界是否还在（重写 SKILL.md 后防止漏条）。

用法：python _rigcheck/tools/gate/skill_route_check.py .agents/skills/3d-asset-pipeline
"""
from __future__ import annotations
# path bootstrap: repo root + script dir (moved into tools/gate)
import os as _rc_os, sys as _rc_sys  # noqa: E402
_rc_ROOT = _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__))))
for _rc_p in (_rc_ROOT, _rc_os.path.dirname(_rc_os.path.abspath(__file__))):
    if _rc_p not in _rc_sys.path:
        _rc_sys.path.insert(0, _rc_p)
import os
import re
import sys

REQUIRED_GATES = 9
REQUIRED_PHASES = ["S0", "S1", "S2", "S3a", "S3b", "S3c", "S3d", "G2 网页 UV", "G2 拆分→补全", "G2 网页贴图", "G2 本地修补", "S6"]
REQUIRED_VOICE = ["sampled_hidden", "水密", "强外露", "13 mm", "口径后缀"]


def check(skill_dir):
    skill_dir = os.path.abspath(skill_dir)
    skill_md = os.path.join(skill_dir, "SKILL.md")
    issues, warnings = [], []
    if not os.path.exists(skill_md):
        return dict(ok=False, issues=["缺少 SKILL.md"], warnings=[])
    with open(skill_md, encoding="utf-8") as f:
        text = f.read()
    linked = set()
    for m in re.finditer(r"\[[^\]]*\]\(([^)]+)\)", text):
        tgt = m.group(1).split("#")[0].strip()
        if not tgt or tgt.startswith(("http://", "https://", "mailto:")):
            continue
        p = os.path.normpath(os.path.join(skill_dir, tgt))
        if not os.path.exists(p):
            issues.append("SKILL.md 死链：%s" % tgt)
        if tgt.startswith("references/"):
            linked.add(os.path.basename(tgt))
    sec = re.search(r"## 全阶段共用的九条硬闸.*?(?=\n## |\Z)", text, re.S)
    if not sec:
        issues.append("找不到「全阶段共用的九条硬闸」小节")
    else:
        nums = re.findall(r"^(\d+)\. ", sec.group(0), re.M)
        if nums != [str(i) for i in range(1, REQUIRED_GATES + 1)]:
            issues.append("硬闸编号不完整：%s" % nums)
    for ph in REQUIRED_PHASES:
        if ph not in text:
            issues.append("SKILL.md 缺少阶段 %s" % ph)
    if "voice.md" not in text:
        issues.append("SKILL.md 没有指向 voice.md")
    refdir = os.path.join(skill_dir, "references")
    if os.path.isdir(refdir):
        files = {f for f in os.listdir(refdir) if f.endswith(".md")}
        # 允许经由 doc-map 二次转达
        dm = os.path.join(refdir, "doc-map.md")
        if os.path.exists(dm):
            with open(dm, encoding="utf-8") as f:
                dm_text = f.read()
            for m in re.finditer(r"references/([A-Za-z0-9_\-]+\.md)|\b([a-z0-9_\-]+)\.md\b", dm_text):
                linked.add(m.group(1) or m.group(2))
        for f in sorted(files - linked):
            warnings.append("references/%s 未被 SKILL.md 或 doc-map 直接链接" % f)
    voice = os.path.join(refdir, "voice.md")
    if os.path.exists(voice):
        with open(voice, encoding="utf-8") as f:
            vt = f.read()
        for kw in REQUIRED_VOICE:
            if kw not in vt:
                issues.append("voice.md 缺少话术边界关键词：%s" % kw)
    else:
        issues.append("缺少 references/voice.md")
    return dict(ok=not issues, issues=issues, warnings=warnings)


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if not argv:
        print("用法：python _rigcheck/tools/gate/skill_route_check.py <skill目录>")
        return 2
    r = check(argv[0])
    print("skill_route_check: %s（问题 %d / 提醒 %d）" % ("OK" if r["ok"] else "FAIL", len(r["issues"]), len(r["warnings"])))
    for x in r["issues"]:
        print("  · " + x)
    for x in r["warnings"]:
        print("  ~ " + x)
    return 0 if r["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
