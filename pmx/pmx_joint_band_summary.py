"""pmx_joint_band_summary — 关节交接带：PMX 带 vs 自家件 同位对照（docs/1085 §九）

读 ours_attr/joint_band/{pmx,ours}_joint_band.json，逐关节输出 handoff_pct / hard_pct /
grad_pct 的 PMX 带分位与自家件值。判读：PMX 往返 GLB 的 LBS 层本就近乎单骨硬挂
（肘/膝/髋交接带≈0，软度在 SDEF/付与/物理层，docs/001），自家件则是 4 骨软摊——
这条通道量的是「两边 LBS 层各把软度放在哪」，不是「谁过渡带更好」。
"""

import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 族目录：上提一层
from proc_io import read_json, write_json  # noqa: E402
from rigcheck_util import pct  # noqa: E402
from paths_hash import reports_root  # noqa: E402  报告根唯一事实源
import json
import statistics
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent   # 族目录：脚本的「仓库根」是 _rigcheck/，不是本文件所在目录
BAND = reports_root() / "pmx_baseline_band" / "ours_attr" / "joint_band"
def load():
    def j(p):
        f = BAND / p
        return read_json(f) if f.exists() else []
    return j("pmx_joint_band.json"), j("ours_joint_band.json")


def agg(rows, col):
    """逐件逐关节侧聚合 col（handoff_pct/hard_pct/grad_pct）→ 带分位。"""
    out = {}
    for jkey in ("elbow", "knee", "hip", "ankle"):
        for side in ("L", "R"):
            vals = [r["joints"][f"{jkey}.{side}"][col]
                    for r in rows if f"{jkey}.{side}" in r.get("joints", {})
                    and r["joints"][f"{jkey}.{side}"][col] is not None]
            if vals:
                out[f"{jkey}.{side}"] = {"n": len(vals), "median": round(statistics.median(vals), 2),
                                          "min": min(vals), "max": max(vals)}
    return out


def main(argv=None):
    argv = sys.argv if argv is None else argv
    pmx, ours = load()
    res = {"pmx_n": len(pmx), "ours_n": len(ours)}
    for col in ("handoff_pct", "hard_pct", "grad_pct"):
        res[col] = {"pmx": agg(pmx, col), "ours": agg(ours, col)}
    print(json.dumps(res, ensure_ascii=False, indent=1))
    if "--write" in argv:
        write_json(BAND / "joint_band_summary.json", res, indent=1)
        print(f"wrote {BAND / 'joint_band_summary.json'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())