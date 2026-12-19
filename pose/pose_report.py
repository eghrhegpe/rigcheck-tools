"""姿态截图复核 + 总览拼图（§二十.164 第二段）。

为什么单独一段：截图"看起来对"经常是错觉（拍错轴、全灰、主体只占 3%）。
这里对每张 PNG 做三项硬检查，并拼一张对照组图：
  1. 非空白：前景像素占比 1%–60%
  2. 非全灰：前景灰度标准差 > 0.02（说明有立体明暗，不是一块色板）
  3. 与 rest 有差异：front > 1.0% / side > 0.15%（侧视绕深度轴转，投影变化天生小）

用法: python3 pose_report.py <posesdir>
"""
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import sys, os, json
from proc_io import read_jsonl  # noqa: E402
import numpy as np
from rigcheck_util import write_json  # noqa: E402  （读数落盘唯一写法：tmp+fsync+replace）
from PIL import Image


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv:
        print("USAGE: pose_report.py <posesdir>")
        return 2
    d = argv[0]
    rows = read_jsonl(os.path.join(d, "poses.jsonl"))

    def load(p):
        im = Image.open(os.path.join(d, p)).convert("L")
        return np.asarray(im, dtype=np.float32) / 255.0

    rest = None
    checks = []
    for r in rows:
        imgs = r.get("imgs") or []
        for p in imgs:
            a = load(p)
            bg = np.median(a[:8, :8])
            fg = np.abs(a - bg) > 0.06
            frac = float(fg.mean())
            std = float(a[fg].std()) if fg.any() else 0.0
            ok_blank = 1.0 <= frac * 100 <= 60
            ok_solid = std > 0.02
            diff = None
            if r["pose"] == "rest":
                rest = a
            elif rest is not None and a.shape == rest.shape:
                diff = float((np.abs(a - rest) > 0.06).mean() * 100)
            checks.append(dict(pose=r["pose"], img=p, fg_pct=round(frac * 100, 1),
                               std=round(std, 3), diff_pct=None if diff is None else round(diff, 2),
                               ok=ok_blank and ok_solid and
                               (diff is None or diff > (0.15 if "_side" in p else 1.0))))

    bad = [c for c in checks if not c["ok"]]
    print("REPORT images=%d ok=%d bad=%d" % (len(checks), len(checks) - len(bad), len(bad)))
    for c in checks:
        print("REPORT %-22s fg=%5.1f%% std=%.3f diff=%s %s" % (
            os.path.basename(c["img"]), c["fg_pct"], c["std"],
            "-" if c["diff_pct"] is None else "%.2f%%" % c["diff_pct"],
            "OK" if c["ok"] else "FAIL"))
    for c in bad:
        print("REPORT BAD %s" % c)

    # 总览：front 视图一列，side 视图一列
    poses = [r["pose"] for r in rows]
    fig_w, fig_h = 300, 220
    sheet = Image.new("RGB", (fig_w * len(poses), fig_h * 2), "white")
    for j, r in enumerate(rows):
        for k, key in enumerate(("front", "side")):
            p = os.path.join(d, "pose_%s_%s.png" % (r["pose"], key))
            if os.path.exists(p):
                im = Image.open(p).convert("RGB").resize((fig_w, fig_h))
                sheet.paste(im, (j * fig_w, k * fig_h))
    out = os.path.join(d, "pose_sheet.png")
    sheet.save(out)
    print("REPORT sheet " + out)
    write_json(os.path.join(d, 'pose_checks.json'), checks, indent=1)


if __name__ == "__main__":
    raise SystemExit(main())

