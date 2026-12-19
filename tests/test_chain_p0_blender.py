# -*- coding: utf-8 -*-
"""test_chain_p0_blender.py — chain_parent_audit 响应矩阵 / chain_prune 依赖可达性（真 Blender）。

Blender 不在时 SKIP（blender_path.try_find）。
"""
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))

from chain_blender_common import (  # noqa: E402,F401
    ChainBlenderBase, _json_after, _MAKE_PARENT, _RUN_PARENT, _MAKE_PRUNE, _PROBE_BONES,
    _MAKE_GATE, _MAKE_GAP, _MAKE_OTHER, _MAKE_COV, _MAKE_SCAN, _MAKE_BONES, _RUN_BONES)


class ChainP0Blender(ChainBlenderBase):
    def test_parent_audit_response_matrix(self):
        with tempfile.TemporaryDirectory() as tmp:
            mk = self._script(tmp, _MAKE_PARENT, "mk_parent.py")
            for mode in ("fork", "serial"):
                self._run(tmp, mk, args=[Path(tmp) / (mode + ".blend"), mode])
            runner = self._script(tmp, _RUN_PARENT % str(ROOT), "run_parent.py")
            rc, out = self._run(tmp, runner, args=[Path(tmp) / "fork.blend"], expect=0)
            self.assertEqual(rc, 0, out[-1500:])
            self.assertIn("CPAR RESULT OK", out)
            self.assertIn("CPAR RESPMATRIX OK", out)
            self.assertIn("fork=G04_L/G05_L", out)
            # 错误串联：父表与响应矩阵都要抓出来，且 rc=2
            rc, out = self._run(tmp, runner, args=[Path(tmp) / "serial.blend"], expect=2)
            self.assertEqual(rc, 2)
            self.assertIn("PARENT G05_L", out)
            self.assertIn("RESP-EXTRA G04_L->G05_L", out)
            self.assertIn("FORK-SERIAL G04_L->G05_L", out)
            self.assertIn("CPAR RESULT FAIL", out)
            # 缺脉冲骨不再把父表失败掩盖成 rc 0（旧版 return 0）
            rc, out = self._run(tmp, runner,
                                args=[Path(tmp) / "serial.blend", "--impulse-bone", "NO_SUCH_L",
                                      "--fork", "G04_L,G05_L"], expect=2)
            self.assertIn("IMPULSE-MISSING NO_SUCH_L", out)
            self.assertEqual(rc, 2)
            # 正确拓扑但脉冲骨不存在：也是缺证据，不得 rc 0
            rc, out = self._run(tmp, runner,
                                args=[Path(tmp) / "fork.blend", "--impulse-bone", "NO_SUCH_L"], expect=2)
            self.assertIn("IMPULSE-MISSING NO_SUCH_L", out)

    # ---------------- prune ----------------

    def test_prune_reachability_dryrun_and_guard(self):
        with tempfile.TemporaryDirectory() as tmp:
            mk = self._script(tmp, _MAKE_PRUNE, "mk_prune.py")
            inb = Path(tmp) / "in.blend"
            self._run(tmp, mk, args=[inb])
            prune = ROOT / "chain" / "chain_prune.py"
            outb = Path(tmp) / "out.blend"
            # dry-run：不写文件
            _, out = self._run(tmp, prune, blend=inb, args=[outb, "--dry-run"], expect=0)
            self.assertIn("PRUNE dead_list=h02_1,h02_2", out)
            self.assertIn("DRY-RUN", out)
            self.assertFalse(outb.exists())
            # 真实执行：中间零权重祖先 h01_1/h01_2 保活（h01_3 有权重）、约束引用 h03_1 保活、
            # 外部对象约束引用的 h04_1 也保活、h02 链删除
            _, out = self._run(tmp, prune, blend=inb, args=[outb], expect=0)
            self.assertIn("PRUNE dead_list=h02_1,h02_2", out)
            probe = self._script(tmp, _PROBE_BONES, "probe_bones.py")
            _, po = self._run(tmp, probe, blend=outb, expect=0)
            bones = _json_after(po, "BONES")
            for keep in ("DEF-root", "h01_1", "h01_2", "h01_3", "h03_1", "h04_1"):
                self.assertIn(keep, bones)
            for gone in ("h02_1", "h02_2"):
                self.assertNotIn(gone, bones)
            # 拒绝覆盖输入
            rc, out = self._run(tmp, prune, blend=inb, args=[inb], expect=2)
            self.assertIn("PRUNE-OVERWRITE", out)
            # 无输出且非 dry-run → 使用错误
            rc, out = self._run(tmp, prune, blend=inb, args=[], expect=2)
            self.assertIn("PRUNE-USAGE", out)

    # ---------------- gate ----------------

if __name__ == "__main__":
    unittest.main()
