"""test_g1gate.py — S3 总判定 + P0/P2 收口的回归网（纯 stdlib，不开 Blender）。

钉两类东西：
1. g1gate 判定语义（2026-12-02 用户拍板「零新判据」后的口径）：
   未焊 = NEEDS_WELD 提醒不是阻断（docs/400 进门先焊）；焊后仍 >100 块 = WELD_STUCK 阻断；
   碎/开壳 suspect = PASS_WITH_LIMITS 处置候选（docs/704 §八），不上闸门；rc 与 verdict 一致。
2. P0 并内核（uf_union/uf_find/weld_key）与收敛前的逐字实现等价——改共享层必须过这里。
"""
from __future__ import annotations

import json
import random
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import rigcheck_util  # noqa: E402
rigcheck_util.ensure_utf8_stdio()   # 注释/print 含 →（GBK 管道防崩，docs/143 #6）
from tools.gate import g1gate  # noqa: E402


def _tetra(ox, oy, oz):
    """一个四面体的 4 个顶点（1-based f 行由 _write_obj 拼）。"""
    return [(ox, oy, oz), (ox + 0.01, oy, oz), (ox, oy + 0.01, oz), (ox + 0.005, oy + 0.005, oz + 0.01)]


def _shift(g, d=0.00004):
    """整壳平移 0.04mm（< 0.1mm 焊接容差；round(.,4) 同键必并，且不跨量化边界）。"""
    return [(x + d, y, z) for (x, y, z) in g]


def _write_obj(path, groups):
    """groups: [[4 个 (x,y,z)], ...] → OBJ 文本，组间索引连续。"""
    lines = []
    n = 0
    for g in groups:
        for (x, y, z) in g:
            lines.append(f"v {x} {y} {z}")
        n += 4
        b = n - 4
        for f in ((1, 2, 3), (1, 2, 4), (2, 3, 4), (1, 3, 4)):
            lines.append(f"f {b + f[0]} {b + f[1]} {b + f[2]}")
    Path(path).write_text("\n".join(lines) + "\n", encoding="utf-8")


class TestUnionKernel(unittest.TestCase):
    """uf_find/uf_union 必须与收敛前的手写实现同结果（路径压缩版）。"""

    def _old(self, edges, n):
        parent = list(range(n))

        def find(a):
            while parent[a] != a:
                parent[a] = parent[parent[a]]
                a = parent[a]
            return a

        def union(a, b):
            ra, rb = find(a), find(b)
            if ra != rb:
                parent[rb] = ra
        for a, b in edges:
            union(a, b)
        return {i: find(i) for i in range(n)}

    def test_random_equivalence(self):
        rnd = random.Random(20261202)
        for trial in range(20):
            n = rnd.randint(10, 300)
            edges = [(rnd.randrange(n), rnd.randrange(n)) for _ in range(rnd.randint(1, 400))]
            parent = list(range(n))
            for a, b in edges:
                rigcheck_util.uf_union(parent, a, b)
            got = {i: rigcheck_util.uf_find(parent, i) for i in range(n)}
            want = self._old(edges, n)
            # 根编号可能不同（并的方向一致时相同），但「同块 ⇔ 同根」必须一致
            pairs_g = {(i, j) for i in range(n) for j in range(i + 1, n) if got[i] == got[j]}
            pairs_w = {(i, j) for i in range(n) for j in range(i + 1, n) if want[i] == want[j]}
            self.assertEqual(pairs_g, pairs_w, f"trial {trial} 分组不一致")

    def test_weld_key_digits(self):
        self.assertEqual(rigcheck_util.weld_key(1.23456, 0.0, 0.0), (round(1.23456, 4), 0.0, 0.0))
        self.assertNotEqual(rigcheck_util.weld_key(0.0, 0, 0), rigcheck_util.weld_key(0.0002, 0, 0))


class TestG1GateVerdicts(unittest.TestCase):
    def _run(self, groups):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "x.obj"
            _write_obj(p, groups)
            r = g1gate.gate(str(p))
        return r

    def test_clean_closed_pass(self):
        # 单个小四面体：焊后 1 件、闭合、面数远低于档 → 不得 BLOCKED
        r = self._run([_tetra(0, 0, 0)])
        self.assertNotEqual(r["verdict"], "BLOCKED", f"checks={r['checks']}")
        self.assertEqual(r["rc"], 0)
        codes = {c["code"] for c in r["checks"]}
        self.assertIn("WELD_OK", codes)

    def test_weld_stuck_is_blocked(self):
        # 120 个分离四面体：焊后仍 120 块 >100 → WELD_STUCK 阻断（docs/400：缝是拓扑不是输出端）
        r = self._run([_tetra(i * 0.1, 0, 0) for i in range(120)])
        codes = {c["code"]: c for c in r["checks"]}
        self.assertIn("WELD_STUCK", codes)
        self.assertEqual(codes["WELD_STUCK"]["level"], "BLOCKED")
        self.assertEqual(r["verdict"], "BLOCKED")
        self.assertEqual(r["rc"], 1)

    def test_weld_effective_is_limits(self):
        # 90 对四面体，每对整体错开 0.04mm：未焊 180 块 >100，0.1mm 焊后两两并成 90 块 ≤100
        # → NEEDS_WELD（处理步骤），不得 BLOCKED（docs/400 进门先焊）。
        gs = []
        for i in range(90):
            t = _tetra(i * 0.1, 0, 0)
            gs += [t, _shift(t)]
        r = self._run(gs)
        codes = {c["code"]: c for c in r["checks"]}
        self.assertIn("NEEDS_WELD", codes, f"checks={list(codes)}")
        self.assertEqual(codes["NEEDS_WELD"]["level"], "PASS_WITH_LIMITS",
                         "未焊是处理步骤不是缺陷（docs/400）——不得 BLOCKED")
        self.assertNotEqual(r["verdict"], "BLOCKED")
        self.assertEqual(r["rc"], 0)

    def test_json_contract_shape(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "y.obj"
            _write_obj(p, [_tetra(0, 0, 0), _tetra(1, 0, 0)])
            jout = Path(tmp) / "o.json"
            rc = g1gate.main([str(p), "--json", str(jout)])
            rep = json.loads(jout.read_text(encoding="utf-8"))
        self.assertEqual(rc, rep["rc"])
        self.assertIn(rep["verdict"], g1gate.RC)
        for k in ("file", "src_sha", "g1gate_rev", "checks", "readouts"):
            self.assertIn(k, rep)
        for c in rep["checks"]:
            self.assertIn(c["level"], g1gate.RC)

    def test_fbx_and_blend_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / "x.fbx"
            f.write_bytes(b"Kaydara FBX Binary  \x00\x1a\x00")
            with self.assertRaises(SystemExit) as ctx:
                g1gate.gate(str(f))
            self.assertIn("tools/part/fbx_to_obj.py", str(ctx.exception))
            b = Path(tmp) / "x.blend"
            b.write_bytes(b"")
            with self.assertRaises(SystemExit):
                g1gate.gate(str(b))


class TestPartPeekRevUnchanged(unittest.TestCase):
    """TOOL_REV 只在判据真改时 +1，并留住原因；随便动 = 存量 parts.json 全被打过期。"""

    def test_tool_rev_stable(self):
        from tools.part import part_peek
        self.assertEqual(part_peek.TOOL_REV, 2)  # 2 = sheet 换厚度口径，docs/1058


if __name__ == "__main__":
    unittest.main(verbosity=2)
