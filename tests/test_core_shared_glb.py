# -*- coding: utf-8 -*-
"""架构治理：GLB UV/贴图探针共享实现下沉 core，旧路径显式转发。"""
import unittest


class CoreSharedGLBTest(unittest.TestCase):
    def test_imports_and_old_forwarding(self):
        from core import glb_uv_peek as core_uv, glb_texture_peek as core_tex
        from tools.glb import glb_uv_peek as old_uv, glb_texture_peek as old_tex
        self.assertIs(old_uv.image_size, core_uv.image_size)
        self.assertIs(old_uv.main, core_uv.main)
        self.assertIs(old_tex.probe_texture, core_tex.probe_texture)
        self.assertIs(old_tex.main, core_tex.main)
        self.assertEqual(old_uv.REV, core_uv.REV)
        self.assertIs(core_tex.image_size, core_uv.image_size)


if __name__ == "__main__":
    unittest.main()