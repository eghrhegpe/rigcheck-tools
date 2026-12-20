"""Checks for merge candidate connectivity and rejection."""
from contextlib import ExitStack
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.uv import uv_cut_relocation as cut
from tools.uv import uv_island_coarsen as tool


class CoarsenTests(unittest.TestCase):
    def test_joint_release_returns_connected_fold_chain(self):
        faces = np.array([[0, 1, 2], [1, 0, 3]])
        old = np.array([[[0., 0.], [1., 0.], [0., 1.]],
                        [[1.2, 0.], [0.2, 0.], [0., 1.]]])
        mesh, edges, corners = cut.network(faces, old, {(0, 1)})
        self.assertTrue(cut.gaps(old, corners)[0])
        # A closed slit cannot donate credit for a release on its own.
        ctx = cut.CutPathContext(faces, old, mesh, corners,
                                 np.ones(len(edges)), np.ones(len(edges), bool))
        got = list(cut.joint_release(ctx, np.ones(len(edges), bool),
                                     min_depth=1, max_depth=2))
        self.assertEqual(got, [])

    def test_uv_island_count_matches_chart_contract(self):
        faces = np.array([[0, 1, 2], [1, 0, 3]])
        layout = np.array([[[0., 0.], [1., 0.], [0., 1.]],
                           [[1., 0.], [0., 0.], [0., 1.]]])
        edges = np.array([[0, 1]])
        self.assertEqual(tool.uv_island_count(layout, faces, edges, [[0, 1]]), 1)
        split = layout.copy()
        split[1, :, 0] += 2.
        self.assertEqual(tool.uv_island_count(split, faces, edges, [[0, 1]]), 2)

    def test_natural_crease_mask_respects_fold_boundary(self):
        faces = np.array([[0, 1, 2], [1, 0, 3]])
        corners = np.array([[[0, 4], [1, 3]]])
        for angle, expected in ((39., False), (41., True)):
            rad = np.deg2rad(angle)
            v = np.array([[0., 0., 0.], [1., 0., 0.], [0., 1., 0.],
                          [0., -np.cos(rad), np.sin(rad)]])
            with self.subTest(angle=angle):
                np.testing.assert_array_equal(tool._natural_crease_mask(v, faces, corners), [expected])

    def test_unknown_exchange_prescreen_reason_is_not_invalid(self):
        row = dict(charts=[dict(skip='future policy',region='other',tests=[],options=0)])
        screen = tool._body_exchange_summary(row,1,1,0)['chart_screen']
        self.assertEqual(screen['other_prescreen_skip'],1)
        self.assertEqual(screen['invalid_rest_or_mixed_hair'],0)

    def test_joint_release_outside_scope_is_not_invalid_geometry(self):
        v = np.array([[0.,0,0],[1.,0,0],[1.,1,0],[0.,1,0],[-1.,0,0]])
        f = np.array([[0,1,2],[0,2,3],[0,3,4]])
        original = v[f,:2].copy()
        original[1,1,0] += .01
        edges, adjacent = tool.panels.metrics.build_edges(f)
        for region in ('sleeve', 'other'):
            with self.subTest(region=region):
                layout = original.copy()
                row = tool.body_exchange(tool.BodyExchangeContext(
                    v, f, layout, np.zeros(3, int), np.ones(3),
                    edges, adjacent, {}, np.repeat(region, 3), 2., .05, 2,
                    garment=True, release=True, budget_summary=True))
                self.assertEqual(row['charts'][0]['skip'],'outside joint release regions')
                summary = row['budget_summary']
                screen = summary['chart_screen']
                self.assertEqual(screen['invalid_rest_or_mixed_hair'],0)
                self.assertEqual(screen['outside_joint_release_regions'],1)
                self.assertEqual(screen['total'],sum(v for k,v in screen.items() if k!='total'))
                self.assertEqual((summary['queued'],summary['attempted'],summary['untried_budget']),(0,0,0))
                np.testing.assert_array_equal(layout,original)

    def test_body_exchange_chart_screen_separates_early_stages(self):
        v = np.array([[0.,0,0],[1.,0,0],[1.,1,0],[0.,1,0],[-1.,0,0]])
        f = np.array([[0,1,2],[0,2,3],[0,3,4]])
        old = v[f,:2].copy()
        edges, adjacent = tool.panels.metrics.build_edges(f)
        parts, _ = tool.panels.adjacency(v,f)
        gap = old.copy()
        gap[1,1,0] += .01
        invalid = gap.copy()
        invalid[0,[1,2]] = invalid[0,[2,1]]
        cases = (
            (old,[0,1,2], dict(total=3,too_small=3,no_paid_internal_gap=0,
                                invalid_rest_or_mixed_hair=0,with_gap_no_candidate=0,with_candidates=0)),
            (old,[0,0,0], dict(total=1,too_small=0,no_paid_internal_gap=1,
                                invalid_rest_or_mixed_hair=0,with_gap_no_candidate=0,with_candidates=0)),
            (gap,[0,0,0], dict(total=1,too_small=0,no_paid_internal_gap=0,
                                invalid_rest_or_mixed_hair=0,with_gap_no_candidate=1,with_candidates=0)),
            (invalid,[0,0,0], dict(total=1,too_small=0,no_paid_internal_gap=0,
                                    invalid_rest_or_mixed_hair=1,with_gap_no_candidate=0,with_candidates=0)),
        )
        for layout, labels, screen in cases:
            for garment in (False, True):
                with self.subTest(screen=screen, garment=garment):
                    plain, diagnostic = layout.copy(), layout.copy()
                    args = (np.array(labels),np.ones(3),edges,adjacent,{},parts,2.,.05,2,garment)
                    legacy = tool.body_exchange(tool.BodyExchangeContext(v, f, plain, *args))
                    row = tool.body_exchange(tool.BodyExchangeContext(
                        v, f, diagnostic, *args, budget_summary=True))
                    summary = row.pop('budget_summary')
                    self.assertEqual(row,legacy)
                    self.assertEqual(summary['chart_screen'],screen)
                    self.assertEqual(summary['untried_budget'],0)
                    self.assertEqual(summary['queued'],0)
                    np.testing.assert_array_equal(plain,layout)
                    np.testing.assert_array_equal(diagnostic,layout)

    def test_body_exchange_trial_budget_and_stable_measured_gain(self):
        labels = np.repeat([7, 1, 9], 3)
        f = np.vstack([np.array([[0, 1, 2], [0, 2, 3], [0, 3, 4]]) + 6*j for j in range(3)])
        v = np.array([[0., 0, 0], [10, 0, 0], [0, 10, 0], [8, 10, 0],
                      [-1, 1, 0], [-2, 1, 0]]*3)
        v[13, 0] = 11.
        edges = np.arange(18).reshape(9, 2)
        corners = np.array([[[0, 1], [2, 3]], [[4, 5], [6, 7]], [[0, 8], [2, 3]]])
        old = np.tile([[[0., 0], [1, 0], [0, 1]]], (9, 1, 1))
        before, after0, after1 = [np.array(x, dtype=bool) for x in ((1, 1, 0), (0, 1, 1), (1, 0, 1))]

        def network(faces, _uv, _paid):
            j = int(faces[0, 0]) // 2
            return np.arange(9).reshape(3, 3), edges[j:j+3], corners

        def propose(ctx, _depth, _budget, *_args, **_kwargs):
            faces, mesh = ctx.faces, ctx.mesh
            for kind, links in enumerate((((1, 0), (3, 2)), ((5, 4), (7, 6)))):
                top = mesh.copy() + int(faces[0, 0])*2
                for child, parent in links:
                    top.ravel()[child] = top.ravel()[parent]
                yield 999, top, kind  # The queue must instead rank measured gain.

        for budget in (3, 4):
            layout, attempts = old.copy(), []

            def weld(top, uv, *_args, **_kwargs):
                ident = (int(top[0, 0]//12), int(top.ravel()[1] != top.ravel()[0]))
                attempts.append(ident)
                if ident == (2, 0):
                    raise ValueError("intentional")
                return uv.copy()

            with ExitStack() as mocks:
                for obj, name, fn in (
                    (cut, "network", network), (cut, "crease_paths", propose),
                    (cut, "weld_turn_floor", lambda *_: np.zeros(3)),
                    (tool, "detail_regions", lambda *_: {}),
                    (tool, "local_weld", weld), (tool, "sleeve_fit", lambda _o, t, _w: t),
                    (tool.panels, "rejection_reason", lambda *_: None),
                    (tool, "stretch_ok", lambda *_: True), (tool, "winding_ok", lambda *_: True),
                ):
                    mocks.enter_context(patch.object(obj, name, side_effect=fn))
                mocks.enter_context(patch.object(cut, "gaps", side_effect=[before]*3 + [after0, after0, after1]))
                row = tool.body_exchange(tool.BodyExchangeContext(
                    v, f, layout, labels, np.ones(9), edges, [[0, 1]]*9,
                    {}, np.repeat(["lower_body", "other", "skirt"], 3), 2., .1, budget,
                    budget_summary=True))
            self.assertEqual(attempts, [(2, 0), (1, 0), (0, 0), (2, 1)][:budget])
            self.assertEqual((row["trials"], row["accepted"], row["options"]), (budget, budget-1, 6))
            self.assertEqual([p["first_face"] for p in row["picks"]], [3, 0, 6][:budget-1])
            self.assertEqual(row["rejected"], {"intentional": 1})
            summary = row['budget_summary']
            self.assertEqual(summary['chart_screen'],
                             dict(total=3,too_small=0,no_paid_internal_gap=0,
                                  invalid_rest_or_mixed_hair=0,with_gap_no_candidate=0,with_candidates=3))
            self.assertEqual(summary["budget"], budget)
            self.assertEqual(summary["by_region"], {
                "skirt": dict(queued=2, attempted=budget-2, accepted=budget-3,
                                   rejected=1, untried_after_win=0, untried_budget=4-budget),
                "other": dict(queued=2, attempted=1, accepted=1, rejected=0,
                              untried_after_win=1, untried_budget=0),
                "lower_body": dict(queued=2, attempted=1, accepted=1, rejected=0,
                              untried_after_win=1, untried_budget=0),
            })
            self.assertEqual(summary["attempted"], budget)
            self.assertEqual(summary["queued"], 6)
            self.assertEqual(summary["untried_budget"], 4-budget)
            self.assertEqual(summary["untried_after_win"], 2)
            self.assertNotIn("by_region", row)
            self.assertFalse(np.array_equal(layout[:6], old[:6]))
            if budget == 3:
                np.testing.assert_array_equal(layout[6:], old[6:])

    def test_garment_rest_axes_and_cross_stripes(self):
        f = np.array([[0,1,2]])
        uv = np.array([[[0.,0.],[1.,0.],[0.,1.]]])
        for part,plane,axis in [('sleeve',[2,1],0),('skirt',[2,1],1),
                                ('footwear',[0,2],0),('lower_body',[2,1],1)]:
            v = np.zeros((3,3))
            v[:,plane] = uv[0]
            g = tool.garment_axes(v,f,np.array([part]),uv)
            self.assertAlmostEqual(abs(g[0,0,axis]),1)
            if part=='lower_body':
                self.assertAlmostEqual(abs(g[0,1,0]),1)
                self.assertGreater(tool.garment_turn(uv,uv@[[1.,.2],[0.,1.]],g),5)
            self.assertLess(tool.garment_turn(uv,uv*2+3,g),1e-9)

    def test_garment_fallback_and_shear(self):
        uv = np.array([[[0.,0.],[1.,0.],[0.,1.]]])
        v = np.array([[0.,0.,0.],[1.,0.,0.],[0.,0.,1.]])
        axes = tool.garment_axes(v,np.array([[0,1,2]]),np.array(['skirt']),uv)
        np.testing.assert_allclose(tool.direction_cones(uv,guard=axes),tool.direction_cones(uv))
        self.assertGreater(tool.garment_turn(uv,uv@[[1.,.2],[0.,1.]],axes),5)

    def test_forward_cluster_separates_opposite_samples(self):
        cut = tool.plan.cut
        p = np.array([[0.,0.,0.],[1.,0.,0.],[0.,1.,0.],[1.,1.,0.]])
        q = np.array([[0,1,2],[1,3,2]])
        tri = p[q,:2]
        with patch.object(cut.hair, 'angles', return_value=(np.arange(2), np.array([0.,np.pi]), np.ones(2))):
            for guard, count in ((None,1), (np.array([True,False]),1), (np.ones(2,bool),2)):
                labels, _ = cut.cluster(p,q,tri,{},.1,forward=guard)
                self.assertEqual(len(set(labels)),count)
            with self.assertRaisesRegex(ValueError,'common forward'):
                cut.align(p,q,tri,np.zeros(2,int),{},forward=np.ones(2,bool))

    def test_forward_rotation_wrap_and_weight_imbalance(self):
        cut = tool.plan.cut
        for degrees in ([179,-179], [0,170]):
            samples = np.arange(2), np.deg2rad(degrees), np.array([100.,1.])
            with patch.object(cut.hair,'angles',return_value=samples):
                _, stats = cut.align(None,[0,1],np.zeros((2,3,2)),np.zeros(2,int),{},forward=np.ones(2,bool))
                self.assertEqual(stats['rev90'],0.)

    def test_face_frame_upright(self):
        points = np.array([[[0., 0., 0.], [0., 0., -1.], [0., 1., 0.]]])
        tri = np.array([[[0., 0.], [0., 1.], [-1., 0.]]])
        aligned, before, after = tool.face_frame(points, tri, np.array([True]))
        self.assertAlmostEqual(before, 90.)
        self.assertAlmostEqual(after, 0.)
        np.testing.assert_allclose(aligned, points[:, :, [2, 1]]*[-1., 1.], atol=1e-12)
        with self.assertRaises(ValueError):
            tool.face_frame(points, tri, np.array([False]))

    def test_relax_extreme_compression(self):
        tex = np.array([[0., 0.], [1., 0.], [0., 1.], [0., -.05], [1., 1.]])
        corners = np.array([[0,1,2], [1,0,3], [1,4,2]])
        result = tool.relax_extremes(tex, corners, np.ones(3))
        self.assertGreater(np.linalg.det(result[:, 1:]-result[:, :1]).min(), 1/6)
        np.testing.assert_array_equal(result[0, 0], result[1, 1])

    def test_root_turn_checks_each_sample_and_wraps(self):
        def check(a, b):
            return tool.root_turn_ok(np.deg2rad(a), np.deg2rad(b))
        self.assertTrue(check([179, 20], [-179, 10]))
        self.assertFalse(check([89, 100], [91, 86]))
        self.assertFalse(check([50], [30]))
        self.assertFalse(check([10], []))

    def test_paid_slits_rank_by_length_and_skip_free_edges(self):
        v = np.array([[0., 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0]])
        v = np.vstack((v, 2*v))
        f = np.array([[0, 1, 2], [0, 2, 3], [4, 5, 6], [4, 6, 7]])
        old = v[f, :2].copy()
        old[1::2, 1, 0] -= .01
        opts = list(tool.paid_slits(v, f, old, {(0, 2), (4, 6)}))
        np.testing.assert_allclose([g for g, _ in opts], np.sqrt(2)*np.array([2, 1]))
        self.assertEqual(opts[0][1][2, 2], opts[0][1][3, 1])
        self.assertNotEqual(opts[0][1][0, 2], opts[0][1][1, 1])
        self.assertFalse(list(tool.paid_slits(v, f, old, set())))
        old[1, 1, 0] = .99999
        self.assertFalse(list(tool.paid_slits(v, f, old, {(0, 2)})))

    def test_multi_arap_rejects_texture_turn(self):
        v = np.array([[0., 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0], [-1, 0, 0]])
        f = np.array([[0, 1, 2], [0, 2, 3], [0, 3, 4]])
        old = v[f, :2].copy()
        old[1, 1, 0] -= .01
        trial = old.copy()
        with patch.object(tool, 'sleeve_fit', return_value=None):
            row = tool.multi_arap(v, f, trial, np.zeros(3, int), np.ones(3),
                                  *tool.panels.metrics.build_edges(f), {},
                                  limit=2, delta=.05, steps=2)
        self.assertEqual(row['rejected']['direction'], 1)
        np.testing.assert_array_equal(trial, old)

    def test_normalize_multi_arap_params_and_call_modes(self):
        base = tool.normalize_multi_arap_params()
        self.assertEqual(base['relocate'], 0)
        self.assertEqual(base['depth'], 0)
        self.assertIsNone(base['init'])
        self.assertIsNone(base['candidate_id'])
        cfg = tool.normalize_multi_arap_params({'steps': 2}, limit=2., delta=.05, relocate=1)
        self.assertEqual((cfg['steps'], cfg['limit'], cfg['delta'], cfg['relocate']), (2, 2., .05, 1))
        with self.assertRaises(ValueError):
            tool.normalize_multi_arap_params({'not_a_param': 1})
        with self.assertRaises(TypeError):
            tool.normalize_multi_arap_params(not_a_param=1)
        v = np.array([[0., 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0], [-1, 0, 0]])
        f = np.array([[0, 1, 2], [0, 2, 3], [0, 3, 4]])
        old = v[f, :2].copy()
        old[1, 1, 0] -= .01
        edges, adjacent = tool.panels.metrics.build_edges(f)
        labels = np.zeros(3, int); weights = np.ones(3)
        with patch.object(tool, 'sleeve_fit', return_value=None):
            t2 = old.copy(); t3 = old.copy()
            r2 = tool.multi_arap(v, f, t2, labels, weights, edges, adjacent, {},
                                 params={'limit': 2, 'delta': .05, 'steps': 2})
            r3 = tool.multi_arap(v, f, t3, labels, weights, edges, adjacent, {},
                                 limit=2, delta=.05, steps=2)
            with self.assertRaises(TypeError):
                tool.multi_arap(v, f, t3, labels, weights, edges, adjacent, {})
            with self.assertRaises(TypeError):
                tool.multi_arap(v, f, t3, labels, weights, edges, adjacent, {}, 2, .05, 2)
        self.assertEqual(r2, r3)
        np.testing.assert_array_equal(t2, t3)

    def test_normalize_local_weld_params_and_call_modes(self):
        base = tool.normalize_local_weld_params()
        self.assertEqual((base['rings'], base['arap'], base['safe']), (8, False, False))
        self.assertIsNone(base['growth_uv'])
        self.assertIsNone(base['guard'])
        cfg = tool.normalize_local_weld_params({'rings': 2}, arap=True, safe=True)
        self.assertEqual((cfg['rings'], cfg['arap'], cfg['safe']), (2, True, True))
        with self.assertRaises(ValueError):
            tool.normalize_local_weld_params({'not_a_param': 1})
        with self.assertRaises(TypeError):
            tool.normalize_local_weld_params(not_a_param=1)
        mesh = np.array([[0, 1, 2], [0, 2, 3], [4, 5, 6]])
        old = np.array([[[0., 0], [1, 0], [1, 1]],
                        [[0., 0], [.9, 1], [0, 1]],
                        [[3., 0], [4, 0], [3, 1]]])
        t1 = tool.local_weld(mesh, old, rings=1, arap=True)
        t2 = tool.local_weld(mesh, old, params={'rings': 1, 'arap': True})
        t3 = tool.local_weld(mesh, old, rings=1, arap=True)
        np.testing.assert_array_equal(t1, t2)
        np.testing.assert_array_equal(t1, t3)
        with self.assertRaises(TypeError):
            tool.local_weld(mesh, old, 1, rings=2)
        with self.assertRaises(TypeError):
            tool.local_weld(mesh, old, 1, params={'rings': 2})
        with self.assertRaises(TypeError):
            tool.local_weld(mesh, old, 1, True)
        with self.assertRaises(TypeError):
            tool.local_weld(mesh, old, *([0] * 15))

    def test_arap_rotation_excludes_reflections(self):
        turn = np.array([[0., -1], [1, 0]])
        rotations = tool.nearest_rotation(np.array([turn*3, np.diag([1., -2]), np.zeros((2, 2))]))
        np.testing.assert_allclose(rotations[0], turn, atol=1e-12)
        np.testing.assert_allclose(np.linalg.det(rotations), 1.)
        np.testing.assert_allclose(rotations[2], np.eye(2))

    def test_arap_weld_preserves_rest_and_fixed_region(self):
        mesh = np.array([[0, 1, 2], [0, 2, 3], [4, 5, 6]])
        old = np.array([[[0., 0], [1, 0], [1, 1]],
                        [[0., 0], [.9, 1], [0, 1]],
                        [[3., 0], [4, 0], [3, 1]]])
        saved = old.copy()
        trial = tool.local_weld(mesh, old, rings=1, arap=True)
        np.testing.assert_array_equal(old, saved)
        np.testing.assert_array_equal(trial[2], old[2])
        np.testing.assert_array_equal(trial[0, 2], trial[1, 1])
        self.assertTrue(tool.panels.acceptable(np.ones(3), trial, 2))

    def test_local_weld_preserves_distant_corners_and_input(self):
        faces = np.array([[0, 1, 2], [0, 2, 3], [4, 5, 6]])
        old = np.array([[[0., 0], [1, 0], [1, 1]],
                        [[0., 0], [.9, 1], [0, 1]],
                        [[3., 0], [4, 0], [3, 1]]])
        saved = old.copy()
        self.assertEqual(list(map(len, tool.slit_candidates(faces, old, paths_only=True))), [1])
        trial = tool.local_weld(faces, old, rings=1)
        np.testing.assert_array_equal(old, saved)
        np.testing.assert_array_equal(old[2], trial[2])
        np.testing.assert_array_equal(trial[0, 2], trial[1, 1])
        self.assertTrue(tool.panels.acceptable(np.ones(3), trial, 2))

    def test_local_weld_skips_protected_chart(self):
        faces = np.array([[0, 1, 2], [0, 2, 3]])
        layout = np.array([[[0., 0], [1, 0], [1, 1]], [[0., 0], [.9, 1], [0, 1]]])
        saved = layout.copy()
        row = tool.shorten_longest(None, faces, layout, np.zeros(2, int),
                                   np.array([True, False]), np.ones(2), 2, None)
        self.assertEqual(row['accepted'], 0)
        np.testing.assert_array_equal(saved, layout)

    def test_skirt_partial_weld_stays_on_connected_border(self):
        rows = [(5, (0, 1)), (4, (5, 6)), (3, (2, 3)), (2, (1, 2))]
        full, *partial = tool.skirt_bridges(rows)
        self.assertEqual(full, {0, 1, 2, 3, 5, 6})
        self.assertEqual(partial[:3], [{0, 1, 2, 3}, {0, 1, 2}, {0, 1}])
        self.assertTrue(all(s <= {0, 1, 2, 3} or s == {5, 6} for s in partial))

    def test_shoe_shells_require_two_sides_and_ignore_small_trim(self):
        v = np.array([[0., 0, -2], [2, 0, -2], [0, 1, -1],
                      [0, 0, 2], [2, 0, 2], [0, 1, 1],
                      [0, 0, 1], [.1, 0, 1], [0, .1, 1], [0, 10, 0]])
        f = np.arange(9).reshape(3, 3)
        adj = tool.panels.metrics.build_edges(f)[1]
        np.testing.assert_array_equal(tool.shoe_shells(v, f, np.arange(3), adj), [0, 1])
        with self.assertRaises(ValueError):
            tool.shoe_shells(v, f, np.array([0, 2]), adj)
        v[7, 0] = 2
        with self.assertRaises(ValueError):
            tool.shoe_shells(v, f, np.arange(3), adj)

    def test_fold_pairing_is_opt_in_and_rejects_opposite_normals(self):
        v = np.array([[0., 0, 0], [1, 0, 0], [0, 1, 0], [0, .5, .866], [0, 0, 1]])
        f = np.array([[0, 1, 2], [1, 0, 3], [0, 1, 4]])
        uv = np.array([[[0., 0], [1, 0], [0, 1]], [[1., 0], [0, 0], [0, -1]],
                       [[0., 0], [1, 0], [0, 1]]])
        edges, adj = tool.panels.metrics.build_edges(f)
        def pair(**opts):
            return tool.pair_details(v, f, uv.copy(), np.arange(3), edges, adj,
                                     {'footwear': [0, 1]}, 2., **opts)
        self.assertEqual(pair(), {})
        self.assertEqual(pair(min_dot=-np.sqrt(.5)), {'footwear': 1})
        v[3] = [0, 1, 0]
        self.assertEqual(pair(min_dot=-np.sqrt(.5)), {})

    def test_palm_cut_is_scale_independent(self):
        p = np.array([[0., 0., 0.], [1., 0., 0.], [0., .1, 2.], [0., -.1, 2.]])
        q = np.array([[0, 1, 2], [1, 0, 3]])
        for scale in (.001, 1., 1000.):
            self.assertEqual(tool.palm_cuts(p * scale, q, .5), {(0, 1)})
            self.assertFalse(tool.palm_cuts(p * scale, q, 5.))

    def test_palm_keeps_coplanar_faces(self):
        p = np.array([[0., 0., 0.], [1., 0., 0.], [0., 0., 2.], [0., 0., -2.]])
        self.assertFalse(tool.palm_cuts(p, np.array([[0, 1, 2], [1, 0, 3]]), 1.))

    def test_crown_fans_keep_geometry_and_separate_ambiguous_edges(self):
        for faces, count in (([[0, 1, 2]], 3),
                             ([[0, 1, 2], [1, 0, 3]], 4),
                             ([[0, 1, 2], [1, 0, 3], [0, 1, 4]], 9),
                             ([[0, 1, 2], [0, 3, 4]], 6)):
            f = np.asarray(faces)
            used, mesh = tool.manifold_fans(f)
            np.testing.assert_array_equal(used[mesh], f)
            self.assertEqual(len(used), count)

    def test_crown_borders_include_internal_slits(self):
        faces = np.array([[0, 1, 2], [1, 0, 3]])
        edges, adj = tool.panels.metrics.build_edges(faces)
        tri = np.array([[0., 0.], [1., 0.], [0., 1.], [0., -1.]])[faces]
        def cuts(labels):
            return list(tool.cap_borders(faces, edges, adj, tri, labels))
        self.assertEqual(cuts([0, 0]), [])
        self.assertEqual(cuts([0, 1]), [(0, 1)])
        tri[1, 0, 0] += .1
        self.assertEqual(cuts([0, 0]), [(0, 1)])

    def test_cap_prefers_closing_visible_smooth_transverse_seams(self):
        x, y, z = np.eye(3)
        score = tool.cap_priority
        for edge, flow in ((x, y), (y, z), (z, x)):
            self.assertGreater(score(edge, 1, flow, True), score(edge, 1, flow, False))
            self.assertGreater(score(edge, 1, flow, False), score(edge, 0, flow, False))
            self.assertGreater(score(edge, 0, flow, False), score(edge, 0, -edge, False))
            self.assertEqual(score(edge, 1, edge, False), score(edge, 1, -edge, False))
            self.assertTrue(np.isfinite(score(edge, 1, 0*flow, False)))

    def test_cap_rotation_respects_reversal_budget(self):
        radians = np.deg2rad([10., 15., 145.])
        weights = np.array([4., 2., 1.])
        angle = tool.cap_rotation(radians, weights, dict(rev90=0., rev120=0.))
        stats = tool.plan.cut.hair.stats(radians + angle, weights)
        self.assertEqual(stats['rev90'], 0.)
        self.assertEqual(stats['rev120'], 0.)
        self.assertAlmostEqual(tool.cap_rotation(np.zeros(3), weights,
                                                dict(rev90=0., rev120=0.)), 0.)

    def test_torso_rejects_disk_and_zero_area_only(self):
        self.assertEqual(list(tool.torso_paths(np.eye(3), [[0, 1, 2]])), [])
        layout = np.ones((1, 3, 2))
        with self.assertRaisesRegex(ValueError, 'no usable torso'):
            tool.unwrap_torso(None, None, np.array([0]), layout, np.zeros(1), None, None, 2)
        np.testing.assert_array_equal(layout, 1)

    def test_leg_paths_reject_disk_and_empty_region(self):
        self.assertEqual(list(tool.leg_paths(np.eye(3), [[0, 1, 2]])), [])
        with self.assertRaisesRegex(ValueError, 'no lower body'):
            tool.unwrap_legs(None, None, [], None, None, None, None, 2)

    def test_leg_paths_reject_disconnected_shells(self):
        with self.assertRaisesRegex(ValueError, 'connected'):
            tool.unwrap_legs(np.zeros((6, 3)), np.arange(6).reshape(2, 3),
                             [0, 1], None, None, None, None, 2)

    def test_stretch_delta_separate_source_scales(self):
        tri = np.array([[0., 0], [1, 0], [0, 1]])
        old = np.stack([tri, 3 * tri])
        args = np.ones(2), old
        labels = np.array([0, 1])
        self.assertFalse(tool.stretch_ok(*args, old, labels, .05))
        self.assertTrue(tool.stretch_ok(*args, np.stack([tri, tri]), labels, 0.))

    def test_local_slit_bias_and_continuity(self):
        mesh = np.array([[0, 1, 2], [0, 2, 3], [0, 3, 1]])
        old = np.array([[[0., 0], [1, 0], [0, 1]], [[0, 0], [0, 1], [-1, 0]],
                        [[0, 0], [-1, 0], [0, -1]]])
        saved = old.copy()
        trial = next(tool.relax_slit(mesh, old, .9))
        self.assertTrue(tool.panels.continuous(mesh, trial))
        np.testing.assert_allclose(trial[0, 1], [.1, -.9])
        np.testing.assert_array_equal(saved, old)

    def test_slit_closes_only_matching_fan(self):
        faces = np.array([[0, 1, 2], [0, 2, 3], [0, 3, 1], [1, 4, 5]])
        uv = np.array([[[0., 0], [1, 0], [0, 1]], [[0, 0], [0, 1], [-1, 0]],
                       [[0, 0], [-1, 0], [0, -1]], [[2, 2], [3, 2], [2, 3]]])
        (vertices, mesh, depth), = tool.slit_candidates(faces, uv)
        np.testing.assert_array_equal(vertices[mesh], faces)
        self.assertEqual(depth, 1)
        self.assertEqual(mesh[0, 1], mesh[2, 2])
        self.assertNotEqual(mesh[0, 1], mesh[3, 0])
        uv[2, 2] = uv[0, 1]
        self.assertFalse(list(tool.slit_candidates(faces, uv)))

    def test_no_tip_across_open_boundary(self):
        faces = np.array([[0, 1, 2], [1, 0, 3]])
        uv = np.arange(12.).reshape(2, 3, 2)
        self.assertFalse(list(tool.slit_candidates(faces, uv)))

    def test_nonmanifold_matching(self):
        v = np.array([[0., 0, 0], [1, 0, 0], [0, 1, 0], [0, -1, 0],
                      [0, 0, 1], [0, 0, -1]])
        f = np.array([[0, 1, 2], [1, 0, 3], [0, 1, 4], [1, 0, 5]])
        original = f.copy()
        uv = np.array([[[0., 0], [1, 0], [0, 1]], [[1., 0], [0, 0], [0, -1]]] * 2)
        uv += np.arange(4)[:, None, None] * 3
        labels = np.arange(4)
        edges, adj = tool.panels.metrics.build_edges(f)

        def run(groups):
            return tool.pair_details(v, f, uv, labels, edges, adj, groups, 2.)

        self.assertEqual(run({'a': [0, 2], 'b': [1, 3]}), {})
        self.assertEqual(run({'a': [0, 2]}), {})
        self.assertEqual(run({'a': np.arange(4)}), {'a': 2})
        self.assertEqual(run({'a': np.arange(4)}), {})
        np.testing.assert_array_equal(labels, [0, 0, 2, 2])
        np.testing.assert_array_equal(original, f)
        np.testing.assert_array_equal(uv[0, :2], uv[1, 1::-1])
        np.testing.assert_array_equal(uv[2, :2], uv[3, 1::-1])
        # Even when all regions are excluded on a second pass, the packing
        # mesh must keep both joins and must not weld the two sheets together.
        with patch.object(tool.panels, 'adjacency', return_value=(np.full(4, 'other'), [])), \
                patch.object(tool.plan, 'discover', return_value={}), \
                patch.object(tool, 'detail_regions', return_value={}), \
                patch.object(tool.plan.cut, 'pack') as pack:
            tool.merge(v, f, np.arange(12).reshape(4, 3), uv.reshape(-1, 2),
                       None, None, 0, 2., pair_nonmanifold=True)
        mesh = pack.call_args.args[1]
        np.testing.assert_array_equal(mesh[0, :2], mesh[1, 1::-1])
        np.testing.assert_array_equal(mesh[2, :2], mesh[3, 1::-1])
        self.assertFalse(set(mesh[0]) & set(mesh[2]))

    def test_normalize_merge_params_defaults_overrides_and_unknown(self):
        base = tool.normalize_merge_params()
        self.assertEqual(base['scope'], 'body')
        self.assertEqual(base['group_size'], 2)
        self.assertEqual(base['multi'], 0)
        self.assertIs(base['pair_nonmanifold'], False)
        self.assertIs(base['body_exchange_summary'], False)
        cfg = tool.normalize_merge_params({'scope': 'cap', 'multi': 2}, scope='hair', delta=.05)
        self.assertEqual(cfg['scope'], 'hair')
        self.assertEqual(cfg['multi'], 2)
        self.assertEqual(cfg['delta'], .05)
        with self.assertRaises(ValueError):
            tool.normalize_merge_params({'not_a_param': 1})
        with self.assertRaises(TypeError):
            tool.normalize_merge_params(not_a_param=1)

    def test_edge_fit_keeps_shape(self):
        original = self.t[:2].copy()
        trial = tool.edge_fit(self.f[:2], original, 1, [1, 2])
        np.testing.assert_array_equal(trial[0, 1:], trial[1, [1, 0]])
        self.assertAlmostEqual(tool.area(trial), tool.area(original))
        self.assertTrue(tool.panels.acceptable(np.ones(2), trial, 2.))
        np.testing.assert_array_equal(original, self.t[:2])
        original[1] *= 2
        self.assertIsNone(tool.edge_fit(self.f[:2], original, 1, [1, 2]))
        self.assertIsNone(tool.edge_fit(self.f[:2], original, 1, [0, 2]))

    def test_detail_exclusions(self):
        v = np.array([[0., 0, 0], [1, .05, 0], [0, .1, 1], [1, 1, 1]])
        f = np.array([[0, 1, 2], [0, 2, 3]])
        parts = np.array(['other', 'other'])
        r = tool.detail_regions(v, f, [], parts, np.array([False, False]))
        np.testing.assert_array_equal(r['footwear'], [0])
        self.assertFalse(tool.detail_regions(v, f, [], parts, np.array([True, False])))

    def test_regions_exclude_mixed_and_crossing(self):
        labels = np.array([0, 1, 2, 3, 3, 4])
        regions = {'cap': [0, 1, 3], 'tail': [2, 5]}
        links = [(0, 1, 1.), (0, 2, 1.), (1, 3, 1.), (2, 5, 1.)]
        kept, owner = tool.region_links(labels, links, regions)
        self.assertEqual(kept, [links[0], links[3]])
        self.assertEqual(owner[3], -1)

    def test_sleeve_rotation_and_mismatch(self):
        rotated = self.t @ np.array([[0., 1.], [-1., 0.]])
        np.testing.assert_allclose(tool.sleeve_fit(self.t, rotated, np.ones(4)), self.t, atol=1e-12)
        rotated[0] *= -1
        self.assertIsNone(tool.sleeve_fit(self.t, rotated, np.ones(4)))

    def test_align_with_nonlocal_face_ids(self):
        v = np.array([[0., 0, 0], [1, 0, 0], [0, 1, 0], [1, 1, 0]])
        aligned, stats = tool.direction_fit(v, self.f[:2], [1], self.t[1:2], {1: np.array([1., 0, 0])})
        self.assertAlmostEqual(stats['error_deg'], 0.)
        self.assertAlmostEqual(tool.area(aligned), 1.)

    def test_connected_groups(self):
        options = {(i, i+1): [(1., (0, 1))] for i in range(9)}
        for size in (3, 4, 5):
            groups = list(tool.groups(options, size, set()))
            self.assertEqual(len(groups), 10 // size)
            self.assertEqual(len(set().union(*groups)), size * len(groups))
            for g in groups:
                self.assertEqual(g, tuple(range(g[0], g[0]+size)))
            self.assertNotIn(groups[0], list(tool.groups(options, size, {groups[0]})))

    def test_no_cross_component(self):
        options = {(0, 1): [(2., (0, 1))], (2, 3): [(3., (2, 3))]}
        self.assertFalse(list(tool.groups(options, 3, set())))

    def test_small_first(self):
        options = {(i, i+1): [(10.-i, (0, 1))] for i in range(3)}
        members = [range(40), range(1), range(2), range(3)]
        self.assertEqual(list(tool.groups(options, 3, set())), [(0, 1, 2)])
        self.assertEqual(list(tool.groups(options, 3, set(), members)), [(1, 2, 3)])

    def setUp(self):
        self.f = np.array([[0, 1, 2], [2, 1, 3], [2, 3, 4], [4, 3, 5]])
        self.t = np.array([[0., 0], [1, 0], [0, 1], [1, 1], [0, 2], [1, 2]])[self.f]
        self.t[[1, 3]] += 3

    def test_bridge(self):
        v, f = tool.joined_mesh(self.f, self.t, [0, 2], [1, 3], [1, 2])
        np.testing.assert_array_equal(v[f], self.f[[0, 2, 1, 3]])
        self.assertEqual(len(v), 8)

    def test_full(self):
        v, f = tool.joined_mesh(self.f, self.t, [0, 2], [1, 3])
        self.assertEqual(len(v), 6)

    def test_reject_fold(self):
        self.t[1] = self.t[0]
        self.assertFalse(tool.panels.acceptable(np.ones(2), self.t[:2], 2.))

    def test_keep_area(self):
        self.assertAlmostEqual(tool.area(self.t), 4.)
        self.assertAlmostEqual(tool.area(self.t * 2), 16.)

    def test_move_slit_to_short_radius(self):
        v = np.array([[0., 0, 0], [2, 0, 0], [0, .2, 0], [-2, 0, 0], [0, -1, 0]])
        f = np.array([[0, 1, 2], [0, 2, 3], [0, 3, 4], [0, 4, 1]])
        layout = v[f, :2].copy()
        layout[2:] += 5
        vertices, joined = next(tool.recuts(v, f, layout, [{0, 1, 3}], weld=True))
        self.assertEqual(len(vertices), 5)
        np.testing.assert_array_equal(vertices[joined], f)
        variants = list(tool.recuts(v, f, layout, [(0, 1)]))
        self.assertTrue(variants)
        for vertices, mesh in variants:
            np.testing.assert_array_equal(vertices[mesh], f)
        self.assertTrue(any(mesh[0, 2] != mesh[1, 1] and mesh[0, 1] == mesh[3, 2]
                            for _, mesh in variants))

    def test_no_improvement_or_disconnected(self):
        v = np.column_stack((np.arange(6), np.zeros((6, 2))))
        for ids in ([0, 1], [0, 3]):
            f = self.f[ids]
            self.assertFalse(list(tool.recuts(v, f, v[f, :2], [(1, 2)])))

    def test_same_edge_winding_hidden_by_slit(self):
        v = np.array([[0., 0, 0], [1, 0, 0], [0, 1, 0], [1, 1, 0]])
        self.assertTrue(tool.winding_ok(v, self.f[:2], self.t[:2]))
        reversed_face = np.array([[0, 1, 2], [1, 2, 3]])
        self.assertFalse(tool.winding_ok(v, reversed_face, self.t[:2]))

    def test_cap_scope_regions_accepts_standalone_patch(self):
        ids = np.array([1, 2, 3])
        self.assertEqual(list(tool.cap_scope_regions({'cap': ids}, 9)['cap']), [1, 2, 3])
        np.testing.assert_array_equal(tool.cap_scope_regions({}, 4)['cap'], np.arange(4))
        with self.assertRaisesRegex(ValueError, 'strand-seed'):
            tool.cap_scope_regions({'tail': ids}, 9)

    def test_area_check_ignores_zero_area_faces(self):
        tri = np.array([[[0., 0.], [1., 0.], [0., 1.]],
                        [[3., 0.], [4., 0.], [3., 1.]],
                        [[6., 0.], [7., 0.], [6., 1.]]])          # each UV det = 1
        self.assertFalse(tool.panels.acceptable(np.array([0., 1., 1.]), tri, 2.))   # the bug
        self.assertTrue(tool.area_check(np.array([0., 1., 1.]), tri, 2.))
        self.assertFalse(tool.area_check(np.array([0., 1., 16.]), tri, 2.))  # negative control: real stretch
        self.assertFalse(tool.area_check(np.zeros(3), tri, 2.))              # nothing measurable

    def test_no_candidate_keeps_ledger(self):
        rows = [dict(fraction=0.08, reject='direction')]
        error = tool.NoCandidate('crown', rows)
        self.assertIsInstance(error, ValueError)      # old catch sites still match
        self.assertTrue(str(error).startswith('no valid crown candidate: '))
        self.assertIs(error.rows, rows)

    def test_cli_validation_and_no_candidate_report(self):
        from contextlib import redirect_stderr, redirect_stdout
        import io
        import json
        import tempfile
        parser = tool._build_parser()
        args = parser.parse_args(['in.obj', 'out.obj', '--report', 'rep.json',
                                  '--rounds', '0', '--scope', 'details'])
        self.assertIsNone(tool._validate_args(parser, args))
        self.assertEqual(args.scope, 'details')
        for argv in (['prog', 'in.obj', 'out.obj', '--report', 'rep.json', '--elastic-cap'],
                     ['prog', 'in.obj', 'out.obj', '--report', 'rep.json', '--arap'],
                     ['prog', 'in.obj', 'out.obj', '--report', 'rep.json',
                      '--path-init', 'progressive']):
            with self.subTest(argv=argv), patch.object(sys, 'argv', argv), \
                    redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as raised:
                tool.main()
            self.assertEqual(raised.exception.code, 2)
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            source = root / 'in.obj'
            source.write_text('v 0 0 0\nv 1 0 0\nv 0 1 0\nvt 0 0\nvt 1 0\nvt 0 1\nf 1/1 2/2 3/3\n', encoding='utf-8')
            output, report = root / 'out.obj', root / 'rep.json'
            rows = [dict(fraction=0.08, reject='direction')]
            argv = ['prog', str(source), str(output), '--report', str(report),
                    '--rounds', '0', '--scope', 'details']
            stdout = io.StringIO()
            with patch.object(sys, 'argv', argv), \
                    patch.object(tool, '_run_merge', side_effect=tool.NoCandidate('details', rows)), \
                    redirect_stdout(stdout):
                code = tool.main()
            self.assertEqual(code, 1)
            self.assertIn('NO_CANDIDATE details', stdout.getvalue())
            ledger = json.loads(report.read_text(encoding='utf-8'))
            self.assertTrue(ledger['failed'])
            self.assertEqual(ledger['candidates'], rows)
            self.assertFalse(output.exists())


if __name__ == '__main__':
    unittest.main()
