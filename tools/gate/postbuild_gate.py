"""postbuild_gate.py — 重建之后的一步闸：方向 + 物理静止 + 基准对账，一条命令给结论

    python3 _rigcheck/tools/gate/postbuild_gate.py <x_spring.blend> [--golden fixtures/pose/golden_lian.json] \
        [--only rest,hipflex.L.45] [--json out.json] [--quiet]

做什么：
  1. 调 blender 跑 `pose_canonical.py --spring`（摆姿 → 方向不变量 → 开物理空跑 48 帧 → 分组读数
     → 与 golden 对账）；
  2. 汇总成一行判词：`POSTBUILD PASS  poses=9  skirt=7.7mm  hair=32.9mm  facing=+X`；
  3. 退出码 = 底层退出码（0 通过 / 1 有问题 / 2 输入错），可直接 `&&` 挂在重建命令后面。

为什么是「这一步」而不是「每次人工看一眼」：
  2026-12-11 那一轮 6 个错误结论，全都发生在「重建完到出结论」之间，没有一个是建模/权重本身错。
  把这一步固定在重建之后，错就停在「件刚生成」这一刻，而不是漂到交付件里。

成本：单件 9 姿势约 40–60s（无渲染）；--only 可缩到 3 个姿势 ~20s。
"""
from __future__ import annotations
import os as _boot_os, sys as _boot_sys  # noqa: E402  path bootstrap
_boot_ROOT = _boot_os.path.dirname(_boot_os.path.dirname(_boot_os.path.dirname(_boot_os.path.abspath(__file__))))
if _boot_ROOT not in _boot_sys.path:
    _boot_sys.path.insert(0, _boot_ROOT)
from paths_hash import TOOL_REPO_ROOT  # noqa: E402

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile

HERE = str(TOOL_REPO_ROOT)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from proc_io import write_json, run_capture  # noqa: E402
from rigcheck_util import read_json  # noqa: E402
from infrastructure.registry import blender_path
BLENDER = blender_path.find()
CANON = os.path.join(HERE, "pose", "pose_canonical.py")
DEFAULT_GOLDEN = os.path.join(HERE, "fixtures", "pose", "golden_lian.json")


def _declared_facing(blend, asset_arg=""):
    """件自报的朝向（asset.json 的 facing）。返回 (值, 来源标签)；没有则 ("", "")。"""
    cand = [asset_arg] if asset_arg else []
    cand.append(os.path.join(os.path.dirname(os.path.abspath(blend)), "asset.json"))
    for c in cand:
        if c and os.path.exists(c):
            try:
                d = read_json(c)
            except Exception as e:      # noqa: BLE001  坏读数被静默跳过 = 这颗候选「没意见」，必须出声
                print("[postbuild_gate] 跳过坏读数 %s：%s: %s" % (c, type(e).__name__, e), file=sys.stderr)
                continue
            v = d.get("facing") or (d.get("asset") or {}).get("facing")
            if isinstance(v, dict):
                v = v.get("declared")
            if v:
                return str(v), os.path.basename(c)
    return "", ""


def main(argv):
    ap = argparse.ArgumentParser()
    ap.add_argument("blend")
    ap.add_argument("--golden", default=DEFAULT_GOLDEN if os.path.exists(DEFAULT_GOLDEN) else "")
    ap.add_argument("--only", default="")
    ap.add_argument("--json", default="")
    ap.add_argument("--quiet", action="store_true")
    ap.add_argument("--asset", default="", help="声明文件（默认取 blend 同目录 asset.json）")
    a = ap.parse_args(argv)

    if not os.path.exists(a.blend):
        print("POSTBUILD REFUSED 找不到 %s" % a.blend)
        return 2
    if not os.path.exists(BLENDER):
        print("POSTBUILD REFUSED 找不到 blender（设 BLENDER=）")
        return 2

    out = tempfile.mkdtemp(prefix="postbuild_")
    cmd = blender_path.blender_argv(BLENDER, CANON, "--spring", "--out", out, blend=a.blend, exit_code="1")
    if a.golden:
        cmd += ["--golden", a.golden]
    if a.only:
        cmd += ["--only", a.only]
    r = run_capture(cmd)
    log = r.stdout + r.stderr
    if not a.quiet:
        for line in log.splitlines():
            if line.startswith("POSE_CANONICAL"):
                print(line)

    doc_path = os.path.join(out, "pose_canonical.json")
    doc = read_json(doc_path) if os.path.exists(doc_path) else None
    if doc is None:
        print("POSTBUILD FAIL 没产出读数（rc=%d）\n%s" % (r.returncode, log[-600:]))
        return 1 if r.returncode in (0, 1) else r.returncode

    bad = [p for p in doc["poses"] if not p["ok"]]
    worst = {}
    for p in doc["poses"]:
        for grp, sv in (p.get("sag") or {}).items():
            if isinstance(sv, dict) and "max_mm" in sv:
                worst[grp] = max(worst.get(grp, 0.0), sv["max_mm"])
    if a.json:
        write_json(a.json, doc, indent=1)

    detail = " ".join("%s=%.1fmm" % (g, v) for g, v in sorted(worst.items()))
    if bad:
        why = "; ".join("%s(%s)" % (p["name"], ",".join(
            [c["check"] for c in p["checks"] if not c["ok"]] + (p.get("drift") or []) +
            (["sag"] if (p.get("sag") or {}).get("verdict") == "FAIL" else []))) for p in bad[:4])
        print("POSTBUILD FAIL  poses=%d fail=%d  %s  facing=%s  失败点: %s"
              % (len(doc["poses"]), len(bad), detail, doc["facing"], why))
        return 1
    # 朝向口径（2026-12-11）：仓基准 +Y，本线件 +X。件若已在 asset.json 里显式声明 facing
    # 且与实测一致，就降级为 INFO —— 否则这条 WARN 会永久挂着，久了没人看（噪声化）。
    declared, src = _declared_facing(a.blend, a.asset)
    if doc.get("facing_spec_ok"):
        tail = ""
    elif declared and declared.upper() == str(doc.get("facing", "")).upper():
        tail = "  [INFO 朝向 %s 已在 %s 声明（仓基准 +Y 差 90°，ADR 待定）]" % (doc["facing"], src)
    else:
        tail = "  [WARN 朝向不合仓基准 +Y]"
    print("POSTBUILD PASS  poses=%d  %s  facing=%s%s"
          % (len(doc["poses"]), detail, doc["facing"], tail))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
