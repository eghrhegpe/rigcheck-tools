# AI生成
"""test_part_classify.py — 语义候选层（G2）的判据契约

这一层的错法全是「把猜测写成结论」，所以每条检查都是为了拦住一种越权：

1. **方向性语义不许几何出**：front_panel / back_panel / sleeve / hem 属于 visual_required，
   出现即 FAIL（OBJ 没有观察方向，几何无从判定前后左右）。
2. **置信度有上限**：几何层 ≤0.55，越界即 FAIL。
3. **没证据的候选等同猜**：evidence 空即 FAIL。
4. **词典外语义**一律 FAIL（防止随手起名扩散成第二套本体）。
5. **候选必须落在 manifest 的组件表里**，且不能一条壳标两次。
6. **候选 + 未决 = 全部壳**（不许悄悄漏壳），且绑定的 sha 必须与 manifest 一致（STALE 拦截）。
7. **manifest 不改**：分类只产出 candidates.json，manifest 的 unknown 初始态继续可通过 G1。
"""
from __future__ import annotations

import copy
import json
import math
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
sys.path.insert(0, str(Path(__file__).parent.parent / "tools" / "part"))
import part_classify as C  # noqa: E402
import part_manifest as PM  # noqa: E402
__import__("sys").path.insert(0, __import__("os").path.dirname(__import__("os").path.dirname(__import__("os").path.abspath(__file__))))
from core.verdict import emit_rc  # noqa: E402


def _ring(path, y0, y1, r, n=24, flip=False, off=(0, 0)):
    """绕 Y 轴的管状环：上下两圈 + 内外两壁，闭合。"""
    vs, fs = [], []
    for y in (y0, y1):
        for k in range(n):
            a = 2 * math.pi * k / n
            vs.append((off[0] + r * math.sin(a), y, off[1] + r * math.cos(a)))
    for k in range(n):
        a, b = k, (k + 1) % n
        fs += [(a + 1, b + 1, b + 1 + n, a + 1 + n)]
    if flip:
        fs = [tuple(reversed(f)) for f in fs]
    lines = [f"v {x} {y} {z}" for x, y, z in vs] + ["f " + " ".join(map(str, f)) for f in fs]
    return lines


def _strip(path_h, x, z, y0, y1, hw=0.01):
    """竖直窄条（飘带候选）：两列顶点排成带子。"""
    vs, fs = [], []
    rows = 5
    for i in range(rows):
        y = y0 + (y1 - y0) * i / (rows - 1)
        vs += [(x - hw, y, z), (x + hw, y, z)]
    for i in range(rows - 1):
        a = 2 * i + 1
        fs.append((a, a + 1, a + 3, a + 2))
    return [f"v {x} {y} {z}" for x, y, z in vs] + ["f " + " ".join(map(str, f)) for f in fs]


def _panel(y0, y1, w=0.16, h=0.0, n=10):
    """平铺面板（不是环）：n×n 网格，法线朝 +z 的一面墙。"""
    vs, fs = [], []
    for j in range(n + 1):
        y = y0 + (y1 - y0) * j / n
        for i in range(n + 1):
            vs.append((w * i / n, y, h))
    for j in range(n):
        for i in range(n):
            a = j * (n + 1) + i + 1
            fs.append((a, a + 1, a + n + 2, a + n + 1))
    return [f"v {x} {y} {z}" for x, y, z in vs] + ["f " + " ".join(map(str, f)) for f in fs]


def _compose(parts):
    lines, nv = [], 0
    for p in parts:
        shifted = []
        for l in p:
            if l.startswith("f "):
                shifted.append("f " + " ".join(str(int(i) + nv) for i in l.split()[1:]))
            else:
                shifted.append(l)
        lines += shifted
        nv += sum(1 for l in p if l.startswith("v "))
    return lines


def main() -> int:
    bad = []

    def check(cond: bool, msg: str) -> None:
        print(("  ✓ " if cond else "  ✗ ") + msg)
        if not cond:
            bad.append(msg)

    tmp = Path(tempfile.mkdtemp(prefix="partclass_"))

    # 合成一件「裙子」：顶部薄环（腰头）+ 竖直窄条（飘带）+ 大片板面（主体兜底）
    obj = tmp / "dress.obj"
    body = ["v 0 0 0", "v 1 0 0", "v 1 1 0", "v 0 1 0", "f 1 2 3 4"]
    lines = _compose([_ring(obj, 0.86, 0.89, 0.12, n=64), _strip(obj, 0, 0.0, 0.1, 0.7), _panel(0.0, 0.7, h=0.3)])
    obj.write_text("\n".join(lines) + "\n", encoding="utf-8")

    man = PM.build_manifest(obj)
    check(not PM.check_manifest(man, obj), "合成裙子：manifest G1 PASS")
    c = C.classify(man, str(obj), manifest_path="tmp/manifest.json")
    sem = {x["semantic"] for x in c["candidates"]}
    check("waist_band" in sem, "顶部薄环 → waist_band 候选（环状+贴顶+薄）")
    check("ribbon" not in sem, "竖直窄条碎片不冒充飘带（ribbon 规则已删，留 unknown）")
    check(any(x["semantic"] in ("torso", "body_ring") for x in c["candidates"]), "大片板面 → torso/body_ring 兜底候选")
    check(all(x["confidence"] <= 0.55 for x in c["candidates"]), "所有候选置信度 ≤0.55")
    check(all(x["evidence"] for x in c["candidates"]), "所有候选都带证据读数")
    check(not ({"front_panel", "back_panel", "left_panel", "right_panel", "hem", "lace"} & sem),
          "方向性/需视觉语义一个都没出现")
    check(not C.check_candidates(c, man), "G2：合成裙子 PASS")
    check(not PM.check_manifest(man, obj), "分类后 manifest 仍是 unknown 初始态（G1 继续 PASS）")

    # 反例：逐条越权都必须被拦
    def mut(fn):
        m = copy.deepcopy(c)
        fn(m)
        return C.check_candidates(m, man)

    def _front(m):
        m["candidates"][0]["semantic"] = "front_panel"

    def _conf(m):
        m["candidates"][0]["confidence"] = 0.9

    def _noev(m):
        m["candidates"][0]["evidence"] = []

    def _notonto(m):
        m["candidates"][0]["semantic"] = "skirt_panel_hero"

    def _ghost(m):
        m["candidates"][0]["component_id"] = "shell_9999"

    def _double(m):
        m["candidates"].append(copy.deepcopy(m["candidates"][0]))

    def _stale(m):
        m["based_on"]["source_sha256"] = "0" * 64

    def _short(m):
        m["unresolved"] = m["unresolved"][1:]

    check(any(x[0] == "VISUAL_REQUIRED" for x in mut(_front)), "写 front_panel → VISUAL_REQUIRED 拦截")
    check(any(x[0] == "CONFIDENCE" for x in mut(_conf)), "置信度 0.9 → CONFIDENCE 拦截")
    check(any(x[0] == "NO_EVIDENCE" for x in mut(_noev)), "空证据 → NO_EVIDENCE 拦截")
    check(any(x[0] == "NOT_IN_ONTOLOGY" for x in mut(_notonto)), "词典外语义 → NOT_IN_ONTOLOGY 拦截")
    check(any(x[0] == "UNKNOWN_COMPONENT" for x in mut(_ghost)), "不存在的壳 → UNKNOWN_COMPONENT 拦截")
    check(any(x[0] == "DOUBLE_LABEL" for x in mut(_double)), "一条壳标两次 → DOUBLE_LABEL 拦截")
    check(any(x[0] == "STALE" for x in mut(_stale)), "sha 不符 → STALE 拦截")
    check(any(x[0] == "COMPLETENESS" for x in mut(_short)), "漏壳 → COMPLETENESS 拦截")

    # 确定性：同输入同输出
    t1 = json.dumps(C.classify(man, str(obj)), ensure_ascii=False, sort_keys=True)
    t2 = json.dumps(C.classify(man, str(obj)), ensure_ascii=False, sort_keys=True)
    check(t1 == t2, "同输入同输出（确定性）")

    print(("\nPART CLASSIFY：全部通过" if not bad else f"\nPART CLASSIFY：{len(bad)} 项失败"))
    return 0 if not bad else 1


if __name__ == "__main__":
    raise SystemExit(emit_rc(main()))
