# -*- coding: utf-8 -*-
"""test_diff_mode.py — 对照口径：同源重出算 rev，不同变体算 variant（docs/1093）

`variant_scan` 原来给所有两两对照写 `mode="variant"`（差异一律不算恶化）。可同一母版
的重出（`X.obj` 与 `X-v1.obj`）本来就是「改前改后」，把它们也降级成"只列差异"会丢掉
真正该看的信号。这里钉住判据：只有去掉 `-vN`/`_vN` 尾缀后同名的才算 rev。
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from tools.geometry import obj_diff  # noqa: E402
from variant import variant_scan as vs  # noqa: E402

FAIL, N = [], [0]


def eq(name, a, b):
    N[0] += 1
    if a != b:
        FAIL.append(f"{name}: {a!r} != {b!r}")


cases = [
    ("丛雨-和服3.obj", "丛雨-和服3-v1.obj", "rev", "同母版重出"),
    ("丛雨-校服-v1.obj", "丛雨-校服-v3.obj", "rev", "同母版两次迭代"),
    ("丛雨-服_v2.obj", "丛雨-服_v4.obj", "rev", "下划线尾缀"),
    ("丛雨-和服1.obj", "丛雨-和服2.obj", "variant", "不同变体"),
    ("马庭芦花-私服.obj", "马庭芦花-居家服.obj", "variant", "跨服装"),
    ("丛雨-和服3-v1.obj", "丛雨-和服3-v2.obj", "rev", "连续两次重出"),
    ("a.obj", "b.glb", "variant", "不同格式不同名"),
]
for a, b, want, why in cases:
    eq(f"{a} ↔ {b}（{why}）", vs.diff_mode(a, b), want)
    eq(f"{a} ↔ {b} 唯一实现", obj_diff.pair_mode(a, b), want)

# 端到端：合成一棵树，跑真扫描，看落盘的 mode（口径写在写盘那一行，容易接错）
import json
import tempfile

OBJ = "v 0 0 0\nv 1 0 0\nv 0 1 0\nv 0 0 1\nf 1 2 3\nf 1 2 4\nf 1 3 4\nf 2 3 4\n"
with tempfile.TemporaryDirectory() as td:
    td = Path(td)
    root, a = td / "root", td / "root" / "测试资产"
    src = a / "生成源（t）" / "智能网格"
    src.mkdir(parents=True)
    for n in ("x.obj", "x-v1.obj", "y.obj"):
        (src / n).write_text(OBJ, encoding="utf-8")
    (a / "asset.json").write_text(json.dumps({"asset": "t", "files": {}}), encoding="utf-8")
    rec = vs.scan_tree(root)["assets"][0]
    vs.scan_asset(root, rec, True, False, tool_root=td)
    modes = {p.name: json.loads(p.read_text(encoding="utf-8")).get("mode")
             for p in (td / "_rigcheck" / "reports" / "part" / "测试资产").glob("_diff_*.json")}
    eq("落盘 x-v1↔x 是 rev", modes.get("_diff_x-v1__x.json"), "rev")
    eq("落盘 x↔y 是 variant", modes.get("_diff_x__y.json"), "variant")

ok = N[0]
if FAIL:
    print(f"FAIL {len(FAIL)}/{ok}")
    for x in FAIL:
        print("  ×", x)
    sys.exit(1)
print(f"PASS {ok} 项")
