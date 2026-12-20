# -*- coding: utf-8 -*-
"""core 共享规则/守卫/配色原语回归：下沉后唯一实现与旧入口转发一致。"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core import assetrules, finger_weight_rules, mesh_guard, palette_util
from mesh import mesh_guard as mg_compat
from tools.part import palette_util as pu_compat
from tools.rig import assetrules as ar_compat
from tools.weight import weight_cross as wc_compat


def main():
    # 1) 旧路径只是转发，函数对象一致
    assert mg_compat.ratio_stats is mesh_guard.ratio_stats
    assert mg_compat.verdict is mesh_guard.verdict
    assert pu_compat.auto_palette is palette_util.auto_palette
    assert pu_compat._vdc is palette_util._vdc
    assert ar_compat.load is assetrules.load
    assert wc_compat.is_finger is finger_weight_rules.is_finger
    assert wc_compat.classify is finger_weight_rules.classify
    assert wc_compat.verdict is finger_weight_rules.verdict
    assert callable(wc_compat.main), "weight_cross 仍保留 bpy 工具入口"

    # 2) 指骨纯判据
    fw = finger_weight_rules
    assert fw.is_finger("DEF-f3.02.R", "R") and not fw.is_finger("DEF-forearm.R", "R")
    assert fw.is_finger("DEF-thumb.01.L", "L") and not fw.is_finger("DEF-thumb.01.R", "L")
    assert fw.same_chain("DEF-f3.02.R", "DEF-f3.03.R")
    assert fw.classify("DEF-f3.02.R", "DEF-f4.02.R", 0.01, 0.005) == "cross"
    assert fw.classify("DEF-f3.02.R", "DEF-f4.02.R", 0.01, 0.009) == "ok"
    assert fw.judgeable("DEF-f3.02.R") and not fw.judgeable("DEF-f3.01.R")
    assert fw.verdict(0) == "PASS" and fw.verdict(1) == "FAIL"
    d = fw.geo_dijkstra(3, [(0, 1), (1, 2)], [0], __import__("numpy").array([[0, 0, 0], [1, 0, 0], [3, 0, 0]], float))
    assert abs(d[2] - 3.0) < 1e-9

    # 3) 几何卫生守卫
    import numpy as np
    P0 = np.array([[0, 0, 0], [1, 0, 0], [2, 0, 0]], float)
    P1 = P0.copy(); P1[0, 0] = 0.01
    E = np.array([[0, 1], [1, 2]])
    mv = mesh_guard.moved_indices(P0, P1)
    assert mv == [0]
    st = mesh_guard.ratio_stats(P0, P1, E, mv)
    assert st["edges"] == 1 and st["p95"] < 1.1
    assert mesh_guard.near_nonadjacent(P1, E, mv, tol=0.002) == 0
    assert mesh_guard.verdict(st, 0)["verdict"] == "PASS"
    assert mesh_guard.verdict({"edges": 0}, 1)["verdict"] == "PASS"

    # 4) 调色板
    names = ["a", "b", "c", "d"]
    pal = palette_util.auto_palette(names)
    assert len(pal) == 4 and len({tuple(int(round(c * 255)) for c in pal[n][:3]) for n in names}) == 4
    cols, rows, cells = palette_util.legend_layout(5)
    assert cols * rows >= 5 and cells[0] == (0, 0)

    # 5) 规则表
    assert assetrules.KNOWN >= {"asset", "chains", "allow_bones", "semantic", "regions", "thresholds"}
    assert assetrules.DEFAULT_PATH.endswith("rules/unicorn.json")
    assert assetrules.validate({"chains": ["missing"]}, ["Head"]) == ["chains: 骨不存在 'missing'"]
    assert assetrules.load(str(ROOT / "__missing_rules__.json")) is None
    print("core shared rules OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())