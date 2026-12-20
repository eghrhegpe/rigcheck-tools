# -*- coding: utf-8 -*-
"""架构治理：UV 分区与接缝度量共享实现下沉 core，旧路径显式转发。"""
import unittest


class CoreSharedUVMetricsTest(unittest.TestCase):
    def test_imports_and_old_forwarding(self):
        from core import uv_part_regions as parts, uv_seam_metrics as sm, uv_obj_io
        from tools.uv import uv_part_regions as old_parts, uv_seam_metrics as old_sm
        self.assertIs(old_parts.classify_parts, parts.classify_parts)
        self.assertIs(old_sm.measure, sm.measure)
        self.assertIs(old_sm.chart_id, sm.chart_id)
        self.assertIs(sm.load_obj, uv_obj_io.contract_tri_arrays)

    def test_uv_peek_dependency_is_core(self):
        from core import uv_peek, uv_seam_metrics as sm
        self.assertIs(sm.up, uv_peek)


if __name__ == "__main__":
    unittest.main()