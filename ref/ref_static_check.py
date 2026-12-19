"""参照快照静态区自检：先验"该姿态下不该动的部位没动"，再谈逐顶点偏离（2026-12-10 四十一轮）

用法: python _rigcheck/ref_static_check.py <rest.npy> <pose.npy> [--z-max 0.21] [--z-min 0.0]
                                    [--tol 10] [--json out.json]

为什么要：换姿态对比时，参照快照本身可能动了。凌波肩抬 25°（`DEF-shoulder.L` 绕 Z）本该
鞋袜纹丝不动，实测 `Metal` 419 + `袜子` 48 顶点偏离 >10mm，一度被当成我们的权重缺陷；
回头量参照快照的脚部（rest 里 z<0.22）最近邻位移：**p50 7.0mm / p95 36.4mm / >10mm 260 点**，
是原件评估时 `足先EX`/`足首D` 一类约束解算出来的。三十五轮 "Metal 45mm / 袜子 11mm" 是同一类错的第一次。

口径：不硬编码零件的 z 阈值（换资产、换鞋跟高度就失效），由调用方给静态区（默认 z∈[0,0.21]）。
位移用 KD 最近邻（rest 点 -> pose 点云），因为 PMX 导入的 eval 顶点数会随形态键/morph 变化
（90,886 vs 90,894），按下标比会整体错位、把所有顶点都判成 2m 偏离。

退出码：0 = 静态区位移在 tol 内（参照可信）；1 = 参照被污染，先修参照再归因。
"""
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import json
import sys

import numpy as np
from rigcheck_util import write_json  # noqa: E402  （读数落盘唯一写法：tmp+fsync+replace）
from core.geom import build_kdtree  # noqa: E402


def main(argv):
    if len(argv) < 2:
        print(__doc__)
        return 2
    rest_p, pose_p = argv[0], argv[1]
    o = {"z_max": 0.21, "z_min": 0.0, "tol": 10.0, "json": ""}
    i = 2
    while i < len(argv):
        k = argv[i]
        if k in ("--z-max", "--z-min", "--tol"):
            o[k[2:].replace('-', '_')] = float(argv[i + 1])
            i += 2
            continue
        if k == "--json":
            o["json"] = argv[i + 1]
            i += 2
            continue
        i += 1
    R = np.load(rest_p)
    P = np.load(pose_p)
    zone = R[(R[:, 2] >= o["z_min"]) & (R[:, 2] <= o["z_max"])]
    if not len(zone):
        print("REFSTATIC EMPTY-ZONE z=[%.2f,%.2f]" % (o["z_min"], o["z_max"]))
        return 1
    try:
        from scipy.spatial import cKDTree
        d, _ = cKDTree(P).query(zone)
    except Exception:
        from mathutils import kdtree, Vector
        kd = build_kdtree(Vector(tuple(q)) for q in P)
        d = np.array([kd.find(Vector(tuple(q)))[2] for q in zone])
    d = d * 1000.0
    res = {"zone": [o["z_min"], o["z_max"]], "n": int(len(d)),
           "p50": float(np.percentile(d, 50)), "p95": float(np.percentile(d, 95)),
           "mx": float(d.max()), "over_tol": int((d > o["tol"]).sum()), "tol": o["tol"]}
    res["verdict"] = "OK" if res["over_tol"] == 0 else "POLLUTED"
    print("REFSTATIC %s zone z=[%.2f,%.2f] n=%d p50=%.1f p95=%.1f max=%.1f >%.0fmm=%d" % (
        res["verdict"], o["z_min"], o["z_max"], res["n"], res["p50"], res["p95"], res["mx"],
        o["tol"], res["over_tol"]))
    if o["json"]:
        write_json(o['json'], res, indent=1)
    return 0 if res["verdict"] == "OK" else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
