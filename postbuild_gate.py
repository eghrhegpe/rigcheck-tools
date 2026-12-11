"""postbuild_gate.py — 重建之后的一步闸：方向 + 物理静止 + 基准对账，一条命令给结论

    python3 _rigcheck/postbuild_gate.py <x_spring.blend> [--golden fixtures/pose/golden_lian.json] \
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

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
BLENDER = os.environ.get("BLENDER") or "/home/user/dev/_tools/blender-5.2.5-linux-x64/blender"
CANON = os.path.join(HERE, "pose_canonical.py")
DEFAULT_GOLDEN = os.path.join(HERE, "fixtures", "pose", "golden_lian.json")


def main(argv):
    ap = argparse.ArgumentParser()
    ap.add_argument("blend")
    ap.add_argument("--golden", default=DEFAULT_GOLDEN if os.path.exists(DEFAULT_GOLDEN) else "")
    ap.add_argument("--only", default="")
    ap.add_argument("--json", default="")
    ap.add_argument("--quiet", action="store_true")
    a = ap.parse_args(argv)

    if not os.path.exists(a.blend):
        print("POSTBUILD REFUSED 找不到 %s" % a.blend)
        return 2
    if not os.path.exists(BLENDER):
        print("POSTBUILD REFUSED 找不到 blender（设 BLENDER=）")
        return 2

    out = tempfile.mkdtemp(prefix="postbuild_")
    cmd = [BLENDER, "-b", a.blend, "-P", CANON, "--", "--spring", "--out", out]
    if a.golden:
        cmd += ["--golden", a.golden]
    if a.only:
        cmd += ["--only", a.only]
    r = subprocess.run(cmd, capture_output=True, text=True)
    log = r.stdout + r.stderr
    if not a.quiet:
        for line in log.splitlines():
            if line.startswith("POSE_CANONICAL"):
                print(line)

    doc_path = os.path.join(out, "pose_canonical.json")
    doc = json.load(open(doc_path, encoding="utf-8")) if os.path.exists(doc_path) else None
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
        with open(a.json, "w", encoding="utf-8") as f:
            json.dump(doc, f, ensure_ascii=False, indent=1)

    detail = " ".join("%s=%.1fmm" % (g, v) for g, v in sorted(worst.items()))
    if bad:
        why = "; ".join("%s(%s)" % (p["name"], ",".join(
            [c["check"] for c in p["checks"] if not c["ok"]] + (p.get("drift") or []) +
            (["sag"] if (p.get("sag") or {}).get("verdict") == "FAIL" else []))) for p in bad[:4])
        print("POSTBUILD FAIL  poses=%d fail=%d  %s  facing=%s  失败点: %s"
              % (len(doc["poses"]), len(bad), detail, doc["facing"], why))
        return 1
    print("POSTBUILD PASS  poses=%d  %s  facing=%s%s"
          % (len(doc["poses"]), detail, doc["facing"],
             "" if doc.get("facing_spec_ok") else "  [WARN 朝向不合仓基准 +Y]"))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
