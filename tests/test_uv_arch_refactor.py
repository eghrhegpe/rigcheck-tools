# -*- coding: utf-8 -*-
"""架构治理回归：exact_legal 单源、Blender 组打包 CLI 统一、legalize pipeline 配置对象。"""
import ast
import contextlib
import io
import os
import sys
import unittest

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
if REPO not in sys.path:
    sys.path.insert(0, REPO)

import proc_io
from tools.uv import uv_injectivity as inj
from tools.uv import uv_legalize as LG
from tools.uv import uv_merge_engine as ME
from tools.uv import uv_incremental_weld as W


class UVArchRefactor(unittest.TestCase):
    def test_exact_legal_is_l0_single_source_without_legalize_cycle(self):
        assert LG.exact_legal is inj.exact_legal
        for r, expected in [
            ({}, True),
            ({'flipped_faces': 1}, False),
            ({'canonical_flipped_faces': 1}, False),
            ({'degenerate_triangles': 1}, False),
            ({'overlap_pairs': 1}, False),
            ({'whole_island_mirrored': True}, False),
            ({'canonical_whole_island_mirrored': True}, False),
        ]:
            assert inj.exact_legal(r) is expected
        # merge engine 只依赖 L0 判定，不应再 import 编排层 uv_legalize
        with open(os.path.join(REPO, 'core', 'uv_merge_engine.py'), encoding='utf-8') as fh:
            src = fh.read()
        assert 'uv_legalize' not in src

    def test_parse_group_pack_args_matches_legacy_defaults_and_validation(self):
        a = proc_io.parse_group_pack_args(
            ['blender', '--', '--dir', '/in', '--outdir', '/out'], modes=('pack', 'scale'))
        assert (a.dir, a.outdir, a.margin, a.mode, a.rotate) == ('/in', '/out', 0.002, 'pack', True)

        b = proc_io.parse_group_pack_args(
            ['--dir', 'a', '--outdir', 'b', '--margin', '0.01', '--mode', 'weld',
             '--rotate', 'false'], modes=('pack', 'weld'))
        assert b.margin == 0.01 and b.mode == 'weld' and b.rotate is False

        invalid = [
            (['--dir', 'a'], ('pack',), 'required'),
            (['--dir', 'a', '--outdir', 'b', '--mode', 'other'], ('pack', 'weld'), 'invalid choice'),
        ]
        for argv, modes, diagnostic in invalid:
            stderr = io.StringIO()
            with self.subTest(argv=argv), contextlib.redirect_stderr(stderr):
                with self.assertRaises(SystemExit) as raised:
                    proc_io.parse_group_pack_args(argv, modes=modes)
                self.assertEqual(raised.exception.code, 2)
                self.assertIn(diagnostic, stderr.getvalue())

    def test_pack_group_scripts_no_longer_hand_roll_argv_loop(self):
        for name in ('uv_pack_groups.py', 'uv_weld_pack.py'):
            with open(os.path.join(REPO, 'tools', 'uv', name), encoding='utf-8') as fh:
                src = fh.read()
            tree = ast.parse(src)
            while_loops = [n for n in ast.walk(tree) if isinstance(n, ast.While)]
            assert not while_loops, name
            assert 'parse_group_pack_args' in src, name

    def test_legalize_pipeline_params_mapping_equivalent_to_legacy_kwargs(self):
        V = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0],
                      [0, -1, 0], [2, 0, 0], [3, 0, 0], [4, 0, 0]], float)
        F = np.array([[0, 1, 2], [0, 1, 3]], dtype=object)
        VT = np.array([[0, 0], [1, 0], [0, 1], [0, 0], [1, 0], [0.5, 0.8]], float)
        FT = np.array([[0, 1, 2], [0, 1, 3]], dtype=object)
        ref_F = np.array([[0, 1, 2], [4, 5, 6]], dtype=object)
        kw = dict(ref_V=V, ref_F=ref_F, padding=1, resolution=256, brute_force=False,
                  fill_grid_res=256, fill_pad_px=1, tri_half=0.02, tri_h=0.04)
        a = LG.legalize_atlas_pipeline(V, VT, F, FT, **kw)
        cfg = LG.normalize_legalize_atlas_params(kw)
        b = LG.legalize_atlas_pipeline(V, VT, F, FT, cfg)
        for key in ('V', 'VT'):
            assert np.array_equal(np.asarray(a[key]), np.asarray(b[key]))
        assert [list(map(int, r)) for r in a['F']] == [list(map(int, r)) for r in b['F']]
        assert [list(map(int, r)) for r in a['FT']] == [list(map(int, r)) for r in b['FT']]
        assert a['log']['final_audit'] == b['log']['final_audit']
        assert a['log']['legalize'] == b['log']['legalize']
        assert a['log']['fill'] == b['log']['fill']

    def test_legalize_pipeline_params_validation_and_overrides(self):
        base = LG.normalize_legalize_atlas_params({'resolution': 256, 'padding': 1})
        cfg = LG.normalize_legalize_atlas_params(base, resolution=128, include_pairs=False)
        assert cfg['resolution'] == 128 and cfg['padding'] == 1 and cfg['include_pairs'] is False
        assert base['resolution'] == 256
        with self.assertRaisesRegex(ValueError, 'unknown'):
            LG.normalize_legalize_atlas_params({'shake_it_up': True})
        with self.assertRaisesRegex(TypeError, 'unknown'):
            LG.normalize_legalize_atlas_params(shake_it_up=True)
        with self.assertRaises(ValueError):
            LG.normalize_legalize_atlas_params(object())

    def test_seam_weld_options_object_equivalent_to_legacy_kwargs(self):
        V = np.array([[0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0],
                      [2, 0, 0], [2, 1, 0]], float)
        F = [[0, 1, 2, 3], [1, 4, 5, 2]]
        FT = [[0, 1, 2, 3], [4, 5, 6, 7]]
        VT = np.array([[0, 0], [1, 0], [1, 1], [0, 1],
                       [1.5, 0], [2.5, 0], [2.5, 1], [1.5, 1]], float)
        pairs = W.resolve_corner_pairs(F, FT, [(1, 2)])
        a = W.incremental_seam_weld(V, VT, F, FT, pairs, rings=1, max_rings=4)
        opts = W.normalize_seam_weld_options(
            W.SeamWeldOptions(rings=1), max_rings=4)
        b = W.incremental_seam_weld(V, VT, F, FT, pairs, options=opts)
        assert a['status'] == b['status'] == 'WELDED'
        assert np.array_equal(a['VT'], b['VT'])
        assert a['FT'] == b['FT']
        assert a['report'] == b['report']
        control = W.incremental_seam_weld(V, VT, F, FT, [], options={'rings': 2})
        assert control['status'] == 'LEGAL_UNCHANGED'
        with self.assertRaisesRegex(ValueError, 'unknown'):
            W.normalize_seam_weld_options(no_such_option=1)
        with self.assertRaisesRegex(ValueError, 'non-negative'):
            W.normalize_seam_weld_options(preserve=-1)
        with self.assertRaisesRegex(ValueError, 'at least 1'):
            W.normalize_seam_weld_options(max_alpha_steps=0)
        with self.assertRaises(TypeError):
            W.normalize_seam_weld_options(object())


if __name__ == '__main__':
    unittest.main()
