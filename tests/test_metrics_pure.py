# -*- coding: utf-8 -*-
"""test_metrics_pure.py — metrics 层的两条机械契约

1. **纯读数**：`tools/gate/image_metrics.py` 不许 import bpy、不许有 argparse/main（它是可被 shot_diff /
   view_compare / 引擎复用的最小层；一旦它开始解析命令行，就变成了第二个 gate）。
2. **单一实现**：`view_selfcheck` 暴露的每个 metric 名字必须是 `image_metrics` 里的**同一个对象**
   （`V.deltae2000 is image_metrics.deltae2000`）——防止「拆出来一份、老文件里再留一份」的假拆分。
"""
import ast
import os
import sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)

import numpy as np  # noqa: E402
from tools.gate import image_metrics as M  # noqa: E402
from view import view_selfcheck as V  # noqa: E402

METRIC_NAMES = [
    "load_mask", "view_stats", "row_profile", "pixel_mad", "palette_set",
    "palette_profile", "palette_deltae", "mean_color_deltae", "cast_deltae",
    "rgb_to_lab", "deltae2000", "c6_level", "far_component_signatures",
]


def _imports(path):
    tree = ast.parse(open(path, encoding="utf-8").read())
    out = set()
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            out |= {a.name.split(".")[0] for a in n.names}
        elif isinstance(n, ast.ImportFrom) and n.module:
            out.add(n.module.split(".")[0])
    return out


def test_name_collision_gone():
    """根级不许再出现 `metrics.py`（2026-12-12 改名 image_metrics）。

    此前根 `metrics.py`（图像&调色板）与 `core/metrics.py`（应变内核）同名不同义：
    谁把 `core/` 插进 sys.path 再 `import metrics`，就会静默拿到应变内核，
    报 `module 'metrics' has no attribute 'deltae2000'`——错误信息指向调用点而非根因。
    改名后误用是显式 ModuleNotFoundError。
    """
    assert not os.path.exists(os.path.join(HERE, "metrics.py")), (
        "根级 metrics.py 又出现了：它会和 core/metrics.py 撞名，"
        "请把图像度量写进 tools/gate/image_metrics.py")
    assert os.path.exists(os.path.join(HERE, "tools/gate/image_metrics.py"))


def test_no_bpy_and_no_cli():
    mods = _imports(os.path.join(HERE, "tools/gate/image_metrics.py"))
    assert "bpy" not in mods, "metrics 不许 import bpy：%s" % sorted(mods)
    assert not hasattr(M, "main"), "metrics 不许有 main()：它只量数，不编排判词"
    assert not hasattr(M, "argparse"), "metrics 不许带 CLI"


def test_view_selfcheck_reexports_same_objects():
    for n in METRIC_NAMES:
        assert hasattr(M, n), "metrics 缺 %s" % n
        assert getattr(V, n) is getattr(M, n), (
            "%s 在 view_selfcheck 里是另一份实现（%r vs %r）" % (n, getattr(V, n), getattr(M, n)))


def test_load_mask_roundtrip():
    """灰底 + 白块：掩膜只保留白块，前景占比与 bbox 可复现。"""
    from PIL import Image
    import tempfile
    im = Image.new("RGB", (64, 64), (40, 40, 40))
    for x in range(20, 44):
        for y in range(10, 54):
            im.putpixel((x, y), (230, 230, 230))
    with tempfile.TemporaryDirectory() as td:
        p = os.path.join(td, "t.png")
        im.save(p)
        m = M.load_mask(p)
        st = M.view_stats(m)
    assert 0.2 < st["fg_frac"] < 0.3, st          # 24×44 / 64² = 0.258
    assert st["bbox"][0] == 20 and st["bbox"][2] >= 43, st
    assert st["ncomp"] == 1, st


def test_deltae_zero_for_same_color():
    lab = M.rgb_to_lab(np.array([[200.0, 120.0, 90.0], [10.0, 200.0, 30.0]]))
    assert float(M.deltae2000(lab, lab).max()) < 1e-9
from infrastructure.ci import testkit  # noqa: E402


def main():
    return testkit.sweep_collect(globals(), catch_all="  × {name} → {err}")
if __name__ == "__main__":
    sys.exit(main())
