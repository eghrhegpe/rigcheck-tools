# AI生成
"""anim_freq.py — 动作曲线角度分布：这堆动画里有多大比例的帧会触发某个拐点

为什么存在（2026-12-11）：
  判据表里 C12「90° 抬腿不可用」一直只有拐点（实测 35°），没有**频率**——
  不知道日常工作区的动作有多少帧会越过它，就没法定优先级（C10 是恒定内穿、C12 才是概率事件）。
  本工具把 clip JSON（`_animlib/clips/*.json`，纯局部旋转增量，与骨架无关）读成角度分布。

口径：
  · 角度用四元数幅值 θ = 2·acos|w|，是**该骨相对 rest 的总摆动（含扭转）**，对髋屈是上界；
  · 报告 max / p90 / >阈值 帧占比，阈值默认 35（裙穿拐点）与 60（方向不变量实测上限）；
  · 找不到 clips 目录时退化为 --self-test（合成一条已知角度的 clip），保证脚本本身可验。

用法：
  python3 _rigcheck/anim_freq.py --clips _animlib/clips --bone "thigh|leg" --thr 35,60
  python3 _rigcheck/anim_freq.py --self-test
退出码：0 有数据；2 无输入；4 只有自检（说明 clips 缺失）。
"""
from __future__ import annotations

import argparse
import glob
import json
import math
import os
import sys
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import os as _os, sys as _sys  # noqa: E402
from rigcheck_util import read_json  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)


def angle_of(q):
    w = max(-1.0, min(1.0, abs(q[0])))
    return math.degrees(2.0 * math.acos(w))


def stats(seq, thrs):
    ang = sorted(angle_of(q) for q in seq)
    n = max(1, len(ang))
    out = {"frames": n, "max": round(ang[-1], 1), "p90": round(ang[int(n * 0.9)], 1)}
    for t in thrs:
        out["gt%d" % int(t)] = round(100.0 * sum(1 for a in ang if a > t) / n, 1)
    return out


def self_test():
    """10 帧：5 帧 40°、5 帧 80°，绕 X。期望 >35 100%、>60 50%、max 80。"""
    h = lambda deg: [math.cos(math.radians(deg) / 2), math.sin(math.radians(deg) / 2), 0, 0]
    seq = [h(40)] * 5 + [h(80)] * 5
    s = stats(seq, [35, 60])
    ok = (s["gt35"] == 100.0 and s["gt60"] == 50.0 and abs(s["max"] - 80.0) < 0.01)
    # 前缀必须是 digest 里的词（toollint banner-visible）：裸 "SELFTEST" 读的人认不出是哪个脚本。
    print("ANIMFREQ SELFTEST %s  %s" % ("PASS" if ok else "FAIL", json.dumps(s, ensure_ascii=False)))
    return 0 if ok else 5


def main(argv):
    ap = argparse.ArgumentParser()
    ap.add_argument("--clips", default=os.path.join(ROOT, "_animlib", "clips"))
    ap.add_argument("--bone", default="thigh|hip|leg|calf")
    ap.add_argument("--thr", default="35,60")
    ap.add_argument("--self-test", action="store_true")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    if a.self_test:
        return self_test()
    thrs = [float(x) for x in a.thr.split(",") if x.strip()]
    pats = [p.lower() for p in a.bone.split("|")]
    files = sorted(glob.glob(os.path.join(a.clips, "*.json")))
    if not files:
        print("ANIMFREQ 没有 clip：%s 为空（_animlib/clips 被 .gitignore 的 * 挡掉，二进制只在生成端机器上）" % a.clips)
        self_test()
        return 4
    rows = {}
    total_frames = 0
    for f in files:
        d = read_json(f)
        total_frames += len(next(iter(d["bones"].values())))
        hit = {k: v for k, v in d["bones"].items() if any(p in k.lower() for p in pats)}
        rows[os.path.basename(f)] = {"frames": d.get("frame_end", 0) - d.get("frame_start", 0) + 1,
                                     "bones": {k: stats(v, thrs) for k, v in hit.items()}}
    print("ANIMFREQ %d 个 clip / %d 帧" % (len(files), total_frames))
    for f, r in rows.items():
        print("  %-16s %d 帧" % (f, r["frames"]))
        for b, s in r["bones"].items():
            flags = " ".join(">%d° %4.1f%%" % (t, s["gt%d" % int(t)]) for t in thrs)
            print("    %-14s max %5.1f  p90 %5.1f   %s" % (b, s["max"], s["p90"], flags))
    if a.json:
        print(json.dumps(rows, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
