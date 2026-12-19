"""test_g1gate_structure.py — 结构层（L1）三行与严格模式的负控（纯 stdlib，不开 Blender）。

钉四件事（2026-12-15，用户点名「手指数没进验收清单」后的落地）：
1. 默认：三行 STRUCT_* 必须出现，且 exec 是 SKIPPED/UNVERIFIED，level 是 PASS_WITH_LIMITS——
   **不改存量判定**（一个白模不会因为加了这一层突然变 BLOCKED）。
2. 严格：`--require-structure` 必须把没证据的三行升成 BLOCKED，退出码从 0 变 1。
   ——这是本层的负控：如果这条不红，「未验证 ≠ 已通过」就只是句口号。
3. 签收：`--accept-struct` 逐条放行后退出码回到基线，且签收条写进 JSON（有痕）。
4. 不认的代码要提示且不生效（防止拼错代码悄悄放行）。
"""
from __future__ import annotations

import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import rigcheck_util  # noqa: E402
rigcheck_util.ensure_utf8_stdio()
from tools.gate import g1gate  # noqa: E402

CUBE = [(-0.05, -0.05, 0.0), (0.05, -0.05, 0.0), (0.05, 0.05, 0.0), (-0.05, 0.05, 0.0),
        (-0.05, -0.05, 1.0), (0.05, -0.05, 1.0), (0.05, 0.05, 1.0), (-0.05, 0.05, 1.0)]
FACES = [(1, 2, 3, 4), (5, 8, 7, 6), (1, 5, 6, 2), (2, 6, 7, 3), (3, 7, 8, 4), (4, 8, 5, 1)]


def _write_cube(path):
    lines = [f"v {x} {y} {z}" for (x, y, z) in CUBE]
    lines += ["f " + " ".join(str(i) for i in f) for f in FACES]
    Path(path).write_text("\n".join(lines) + "\n", encoding="utf-8")


def _run(argv):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = g1gate.main(argv)
    return rc, buf.getvalue()


class StructureLayer(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="s3struct_")
        self.obj = str(Path(self.tmp) / "cube.obj")
        _write_cube(self.obj)

    def test_rows_present_and_default_not_blocking(self):
        r = g1gate.gate(self.obj)
        rows = {c["code"]: c for c in r["checks"] if c["code"] in g1gate.STRUCT_CODES}
        self.assertEqual(set(rows), set(g1gate.STRUCT_CODES), "结构层三行缺行")
        for code, c in rows.items():
            self.assertIn(c["exec"], ("SKIPPED", "UNVERIFIED"), f"{code} 不该自称已验过")
            self.assertEqual(c["level"], "PASS_WITH_LIMITS", f"{code} 默认不该阻断存量件")
        self.assertNotEqual(r["verdict"], "BLOCKED")
        self.assertEqual(r["rc"], 0)
        # UNVERIFIED / SKIPPED 要被下游一眼看见，不能只藏在 level 里
        self.assertIn("STRUCT_HAND_SPLIT", r["unverified"])
        self.assertIn("STRUCT_HAND_COUNT", r["skipped"])

    def test_require_structure_blocks_unverified(self):
        base_rc, _ = _run([self.obj, "--quick"])
        self.assertEqual(base_rc, 0, "基线不该已经红")
        strict_rc, out = _run([self.obj, "--quick", "--require-structure"])
        self.assertEqual(strict_rc, 1, "严格模式没有把未验证项当未通过——负控失效")
        self.assertIn("BLOCKED", out)

    def test_accept_struct_restores_baseline(self):
        base_rc, _ = _run([self.obj, "--quick"])
        out_json = str(Path(self.tmp) / "r.json")
        rc, _ = _run([self.obj, "--quick", "--require-structure", "--json", out_json,
                      "--accept-struct", ",".join(g1gate.STRUCT_CODES)])
        self.assertEqual(rc, base_rc)
        r = json.loads(Path(out_json).read_text(encoding="utf-8"))
        self.assertTrue(r.get("structure_required"))
        self.assertEqual(set(r.get("struct_accepted") or []), set(g1gate.STRUCT_CODES))
        self.assertNotEqual(r["verdict"], "BLOCKED")

    def test_unknown_accept_code_does_not_pass(self):
        rc, out = _run([self.obj, "--quick", "--require-structure",
                        "--accept-struct", "STRUCT_HAND"])       # 拼错的代码
        self.assertEqual(rc, 1, "拼错代码不该被当成签收")
        self.assertIn("忽略不认的代码", out)


if __name__ == "__main__":
    unittest.main()