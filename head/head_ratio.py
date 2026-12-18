#!/usr/bin/env python3
"""从 body_meter 的逐带剖面里读「头」——头顶段宽度剖面、最大头宽、能判时的头身比。

为什么单独一件：`body_meter` 只到「逐带宽度」这一层，回答"头顶段比上游宽 1.98 倍"够，
回答"几个人头身 / 头本身大不大"不够。本件不重新读网格，只吃 `body_meter --norm --json`
的产物，保证同一份读数不二次解释。

**头身比是条件判据，不是硬算**。颈点只能用剪影的宽度极小值找，而三类剪影会把它骗走：
手臂在 0.80H 以上展开（tripo/混元/独角兽/百可花）、发量把颈段撑得比头还宽、
发顶收口比颈还窄。所以本件：
1. 无条件报「头顶段宽度剖面」——它只需要头顶，不需要颈点，横向比最稳；
2. 头身比只在**颈缩有唯一解**时给出（最宽点 ≥0.85H，且颈缩点相对上下两侧都瘦 ≥10%），
   否则明确写 `—`，不许拿不可判件凑数；
3. 分件件（`parts` 里有 head）另给「分件口径头高」——它含颈圈重叠，头身比偏小，单列不混。

口径（写死在这里，别在别处另立一套）：
- 宽度平滑：±2 带中位数（某条带漏采顶点会把颈点拽走）。
- 头身比 = 1 / (1 − 颈点 z)，身高归一后比值与身高无关。
- 最大头宽：z ≥ 0.85 的宽度极大（0.85 以下去掉手臂展开段）。
"""
import argparse
import json
import sys

import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import numpy as np
from rigcheck_util import write_json, read_json  # noqa: E402

NECK_LO = 0.70
SMOOTH = 2
PROM = 1.10          # 颈缩两侧都要比颈点宽 10%
NECK_MAX = 0.80      # 颈宽还得 ≤ 0.80×头最宽：颈只比头窄一点点的"缩"是发梢，不是颈
RATIO_OK = (4.0, 8.0)  # 头身比落不进这个区间就是判据失效，不是发现
WMAX_MIN_Z = 0.85    # 头最宽点不得低于 0.85H（否则是手臂/裙摆不是头）
PROBE_Z = (0.86, 0.90, 0.94, 0.96, 0.98)


def _smooth(w, smooth=SMOOTH):
    ws = np.empty_like(w)
    for i in range(len(w)):
        lo, hi = max(0, i - smooth), min(len(w), i + smooth + 1)
        ws[i] = np.median(w[lo:hi])
    return ws


def head_metrics(profile, h=None, neck_lo=NECK_LO, smooth=SMOOTH):
    """profile: body_meter 的 [{z0,z1,w,d,n}]；h 给米制总高（未归一时）。返回头相关读数。"""
    if not profile:
        return {}
    z = np.array([0.5 * (b["z0"] + b["z1"]) for b in profile], dtype=float)
    w = np.array([b["w"] for b in profile], dtype=float)
    d = np.array([b["d"] for b in profile], dtype=float)
    if h:                                  # 未归一：先换到「身高=1」
        z, w, d = z / h, w / h, d / h
    ws = _smooth(w, smooth)

    top = (z >= WMAX_MIN_Z) & (z <= 1.0)
    if not top.any():
        return {}
    j = np.where(top)[0][np.argmax(w[top])]
    w_max, z_wmax = float(w[j]), float(z[j])

    out = {
        "w_max": round(w_max, 4),
        "z_wmax": round(z_wmax, 4),
        "probe": {f"{q:.2f}": round(float(w[np.argmin(np.abs(z - q))]), 4) for q in PROBE_Z},
        "d_probe": {f"{q:.2f}": round(float(d[np.argmin(np.abs(z - q))]), 4) for q in PROBE_Z},
        "neck_z": None, "head_h": None, "head_ratio": None, "neck_verdict": "—",
    }
    # 颈缩：只认「最宽点以下、两侧都更宽」的极小值
    band = (z >= max(neck_lo, z_wmax - 0.25)) & (z < z_wmax)
    if band.any():
        k = np.where(band)[0][np.argmin(ws[band])]
        below = ws[(z < z[k]) & (z >= z[k] - 0.12)]
        above = ws[(z > z[k]) & (z <= z[k] + 0.12)]
        pr_b = float(below.max()) / ws[k] if below.size else 0.0
        pr_a = float(above.max()) / ws[k] if above.size else 0.0
        narrow = float(ws[k]) / w_max if w_max > 0 else 1.0
        ratio = 1.0 / (1.0 - float(z[k]))
        if pr_b >= PROM and pr_a >= PROM and narrow <= NECK_MAX and \
                RATIO_OK[0] <= ratio <= RATIO_OK[1]:
            out.update(neck_z=round(float(z[k]), 4),
                       head_h=round(1.0 - float(z[k]), 4),
                       head_ratio=round(1.0 / (1.0 - float(z[k])), 2),
                       neck_verdict="ok")
        else:
            out["neck_verdict"] = "否(突出%.2f/%.2f 颈/头宽%.2f 比值%.1f)" % (
                pr_b, pr_a, narrow, ratio)
    return out


def parts_head(parts, h_mm):
    """分件口径：head 对象自身的 bbox 高（含颈圈重叠，比分头身比偏小）。"""
    if not parts or not h_mm:
        return {}
    for p in parts:
        if p.get("name") != "head":
            continue
        b = p["bbox"]
        hh = (b["z"][1] - b["z"][0]) / (h_mm / 1000.0)
        return {"part_head_h": round(hh, 4), "part_head_ratio": round(1.0 / hh, 2),
                "part_head_w": round(b["w"] / (h_mm / 1000.0), 4)}
    return {}


def load(paths):
    sets = {}
    for p in paths:
        d = read_json(p)
        for tag, s in (d.get("sets") or {}).items():
            if not s.get("profile"):
                continue
            sets[tag] = {"profile": s["profile"], "h_mm": s.get("h_mm"),
                         "norm": s.get("norm"), "parts": s.get("parts"), "src": p}
    return sets


def table(sets):
    rows = []
    for tag, s in sets.items():
        norm = s["norm"]
        by_h = bool(norm.get("by_height")) if isinstance(norm, dict) else bool(norm)
        h = None if by_h else (s["h_mm"] / 1000.0 if s["h_mm"] else None)
        m = head_metrics(s["profile"], h)
        if not m:
            continue
        m.update(parts_head(s["parts"], s["h_mm"]))
        rows.append((tag, m))
    return rows


def fmt(rows):
    head = ("tag", "0.86H", "0.90H", "0.94H", "0.96H", "0.98H", "最大宽", "@z",
            "头身比", "颈点判", "分件头身")
    out = ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    for tag, m in rows:
        out.append("| %s | %s | %.0f | %.3f | %s | %s | %s |" % (
            tag,
            " | ".join("%.0f" % (m["probe"][f"{q:.2f}"] * 1000) for q in PROBE_Z),
            m["w_max"] * 1000, m["z_wmax"],
            m["head_ratio"] if m["head_ratio"] else "—",
            "ok" if m["neck_verdict"] == "ok" else "—",
            m.get("part_head_ratio", "—")))
    return "\n".join(out) + "\n\n（宽度单位 ‰H：身高=1000 时的当量毫米）"


def plot(sets, pick, path):
    """0.70–1.00H 的宽度折线：看「峰值多宽」和「峰值多高」两件事。"""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig, ax = plt.subplots(figsize=(7.2, 4.6), dpi=140)
    for tag in pick:
        s = sets.get(tag)
        if not s or not s["profile"]:
            continue
        norm = s["norm"]
        by_h = bool(norm.get("by_height")) if isinstance(norm, dict) else bool(norm)
        h = None if by_h else (s["h_mm"] / 1000.0 if s["h_mm"] else None)
        P = s["profile"]
        z = np.array([0.5 * (b["z0"] + b["z1"]) for b in P], float)
        w = np.array([b["w"] for b in P], float)
        if h:
            z, w = z / h, w / h
        m = (z >= 0.70) & (z <= 1.0)
        lw = 2.4 if tag in ("deli", "v2") else 1.2
        ax.plot(z[m] * 1000, w[m] * 1000, label=tag, lw=lw,
                alpha=1.0 if tag in ("deli", "v2") else 0.75)
    ax.set_xlabel("z  (per 1000 of body height)")
    ax.set_ylabel("silhouette width  (per 1000 of height)")
    ax.set_xlim(780, 1000)
    ax.set_ylim(0, 450)
    ax.axhline(0.15 * 1000, color="k", lw=0.6, ls=":", alpha=0.5)
    ax.set_title("head-region width profile, same ruler (0.78-1.00H)")
    ax.grid(alpha=0.3, lw=0.5)
    ax.legend(fontsize=7, ncol=2, loc="lower left")
    fig.tight_layout()
    fig.savefig(path)
    plt.close(fig)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("json", nargs="+", help="body_meter --json 产物（可多个，合并 sets）")
    ap.add_argument("--neck-lo", type=float, default=NECK_LO)
    ap.add_argument("--json", dest="out", default=None)
    ap.add_argument("--md", default=None)
    ap.add_argument("--png", default=None, help="叠图：各件 0.70–1.00H 宽度折线")
    ap.add_argument("--pick", default=None, help="只画这些 tag（逗号分隔），缺省全画")
    a = ap.parse_args()
    rows = table(load(a.json))
    if not rows:
        print("HEAD 无可读剖面")
        return 1
    md = fmt(rows)
    print("HEAD " + md.replace("\n", "\nHEAD "))
    if a.out:
        write_json(a.out, {t: m for t, m in rows}, indent=1)
        print("HEAD JSON", a.out)
    if a.png:
        sets = load(a.json)
        pick = [t.strip() for t in a.pick.split(",")] if a.pick else list(sets)
        plot(sets, pick, a.png)
        print("HEAD PNG", a.png)
    if a.md:
        with open(a.md, "w", encoding="utf-8") as _wf_out:
            _wf_out.write("## 头部同尺子对照（body_meter 逐带剖面）\n\n" + md + "\n")
        print("HEAD MD", a.md)
    return 0


if __name__ == "__main__":
    from rigcheck_util import exit_cli
    sys.exit(exit_cli(main))
