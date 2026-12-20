# -*- coding: utf-8 -*-
"""架构治理：参考图叠加与 CDP 会话共享底座下沉 core，旧路径兼容转发。"""
import unittest


class CoreSharedWebTest(unittest.TestCase):
    def test_imports_and_old_forwarding(self):
        from core import ref_overlay, cdp_harness
        from ref import ref_overlay as R
        from tools.viewer import cdp_harness as C
        self.assertIs(R.ref_mask, ref_overlay.ref_mask)
        self.assertIs(R._tool_version, ref_overlay._tool_version)
        self.assertIs(C.cdp_session, cdp_harness.cdp_session)
        self.assertEqual(C.HERE, cdp_harness.HERE)
        self.assertTrue(C.HERE)
        self.assertTrue(ref_overlay._tool_version())


if __name__ == "__main__":
    unittest.main()
