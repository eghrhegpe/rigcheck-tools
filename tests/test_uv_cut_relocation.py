"""Connectivity and search guards for the independent UV experiment."""
import sys
from pathlib import Path
import unittest
from unittest.mock import patch

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.uv import uv_cut_relocation as cut


class CutTests(unittest.TestCase):
    def test_exchange_two_edges_for_fold(self):
        f = np.array([[0,1,2],[0,2,3],[0,3,4],[0,4,1]])
        v = np.array([[0.,0.,0.],[1.,0.,0.],[0.,1.,0.],[-1.,0.,1.],[0.,-1.,0.]])
        uv = v[f,:2].copy()
        uv[0,2,0] += .01
        uv[2,1,0] += .01
        paid = {(0,k) for k in range(1,5)}
        options = cut.crease_exchange(v,f,uv,paid,np.arange(4),{})
        self.assertTrue(options)
        for net,top,info in options:
            self.assertGreater(net,0)
            self.assertEqual(info['close'],[[0,2],[0,3]])
            self.assertEqual(info['open'],[[0,4]])
            self.assertGreater(min(info['folds']),40)
        v[:,2] = 0
        self.assertFalse(cut.crease_exchange(v,f,uv,paid,np.arange(4),{}))

    def test_exchange_final_guard(self):
        uv = np.array([[[0.,0.],[1.,0.],[1.,1.]],[[0.,0.],[1.,1.],[0.,1.]]])
        guard = (np.arange(2),np.arange(2),8)
        self.assertTrue(cut.c.exchange_valid(uv,uv,guard,{}))
        for trial in (uv*.5,uv*[10.,.1],uv*[-1.,1.]):
            self.assertFalse(cut.c.exchange_valid(uv,trial,guard,{}))

    def test_sigma_protects_uniform_collapse_and_shear(self):
        jac = np.array([np.eye(2)*.04,[[2.,.1],[0.,.25]],np.eye(2)])
        cost,grad = cut.c.sigma_penalty(jac,.5)
        self.assertGreater(cost,.4)
        np.testing.assert_allclose(grad[2],0)
        for i in np.ndindex(jac.shape):
            delta = np.zeros_like(jac)
            delta[i] = 1e-6
            diff = cut.c.sigma_penalty(jac+delta,.5)[0]-cut.c.sigma_penalty(jac-delta,.5)[0]
            self.assertAlmostEqual(diff/4e-6,grad[i],places=6)

    def test_sigma_rotation_independent(self):
        r = np.array([[0.,-1.],[1.,0.]])
        for scale in (.25,.5,1.):
            self.assertAlmostEqual(cut.c.sigma_penalty((r*scale)[None],.5)[0],
                                   2*max(0,.5-scale)**2)

    def test_joint_order(self):
        mesh = np.arange(9).reshape(3,3)
        pairs = [(1,3),(4,6),(3,7)]
        a = cut.join(mesh,pairs)
        b = cut.join(mesh,pairs[::-1])
        self.assertTrue(np.array_equal(a[:,None,:,None]==a[None,:,None,:],
                                       b[:,None,:,None]==b[None,:,None,:]))
        self.assertEqual(len(np.unique(a)),6)

    def test_open_boundary_fan(self):
        mesh = np.array([[0,1,2],[0,2,3],[0,3,4],[0,4,1]])
        q = cut.release(mesh,(0,2))
        self.assertEqual(len(set(q[:,0])),1)
        self.assertNotEqual(q[0,2],q[1,1])
        self.assertEqual(q[1,2],q[2,1])

    def test_closed_tetrahedron_no_one_edge_slit(self):
        mesh = np.array([[0,1,2],[0,2,3],[0,3,1],[1,3,2]])
        self.assertTrue(np.array_equal(mesh,cut.release(mesh,(0,1))))

    def test_nonmanifold_free_edge_excluded(self):
        f = np.array([[0,1,2],[1,0,3],[0,1,4]])
        self.assertEqual(cut.network(f,np.zeros((3,3,2)),{(0,1)})[1],[])

    def test_pareto_tradeoff(self):
        def row(x,y):
            return dict(gap_mm=x,visible_mm=y,p95=1,p99=1,turn_deg=0)
        self.assertEqual(cut.pareto([row(1,2),row(2,1),row(2,2)]),[0,1])


    def test_direction_cone_gradient_and_margin(self):
        ref = np.array([[[0.,0.],[2.,0.],[.4,1.]]])
        cones = cut.c.direction_cones(ref)
        def penalty(x):
            return cut.c.cone_penalty(x, cones)
        self.assertEqual(penalty(np.eye(2)[None])[0],0.)
        jac = np.array([[[.95,.35],[-.3,1.05]]])
        cost, grad = penalty(jac)
        self.assertGreater(cost,0.)
        step = np.array([[[.2,.3],[-.5,.1]]])
        actual = (penalty(jac+1e-6*step)[0]-penalty(jac-1e-6*step)[0])/2e-6
        self.assertAlmostEqual(actual,2*np.sum(grad*step),places=6)

    def test_strand_seed_does_not_cross_nonmanifold(self):
        faces = np.array([[0,1,2],[1,0,3],[0,1,4],[2,1,5]])
        self.assertEqual(cut.c.strand_faces(faces,0).tolist(),[0,3])
        with self.assertRaises(ValueError):
            cut.c.strand_faces(faces,-1)

    def test_growth_uv_moves_only_active_component(self):
        mesh = np.arange(6).reshape(2,3)
        old = np.array([[[0.,0.],[1.,0.],[0.,1.]],[[2.,2.],[3.,2.],[2.,3.]]])
        new = cut.c.local_weld(mesh, old, rings=1, arap=True, growth_uv=np.array([[1.,.12],[0.,0.]]))
        np.testing.assert_array_equal(new[1],old[1])
        self.assertLess(np.dot([1.,.12],new[0,1:,1]-new[0,0,1]),0)


    def test_turn_bound_uses_short_arc_and_half_angle(self):
        corners = np.array([[[0,3],[1,4]]])
        for left,right,expected in [(179,-179,1),(0,10,5),(0,11,5.5),(90,-90,90)]:
            old = np.zeros((2,3,2))
            a = np.deg2rad([left,right])
            old[:,1] = np.column_stack((np.cos(a),np.sin(a)))
            self.assertAlmostEqual(cut.weld_turn_floor(old,corners)[0],expected)

    def test_straighten_forward_without_splitting(self):
        old = np.array([[[0.,0.],[1.,0.],[0.,1.]],[[1.,0.],[1.,1.],[0.,1.]]])
        mesh = np.array([[0,1,2],[1,3,2]])
        flow = np.tile([.6,-.8], (2,1))
        np.testing.assert_array_equal(cut.c.local_weld(mesh, old, rings=1, arap=True, growth_uv=flow), old)
        new = cut.c.local_weld(mesh, old, rings=1, arap=True, growth_uv=flow, straighten=.6)
        np.testing.assert_array_equal(new[0,[1,2]],new[1,[0,2]])
        self.assertLess(abs(flow[0] @ (new[0,1:,0]-new[0,0,0])),.6)
        self.assertTrue(np.all(np.linalg.det(new[:,1:]-new[:,:1])>0))

    def test_crown_no_paid_edges(self):
        v = np.eye(3)
        f = np.array([[0,1,2]])
        self.assertEqual(list(cut.c.crown_moves(v,f,v[f][:,:,:2],set(),1)),[])

    def test_connected_crease_release_requires_net_gain(self):
        grid = np.array([(x,y) for y in range(5) for x in range(5)],float)
        faces = np.array([tri for i in range(20) if i%5 != 4
                          for tri in ((i,i+1,i+6),(i,i+6,i+5))])
        old = grid[faces]
        right = old[:,:,0].mean(1) > 2
        old[right[:,None] & np.isin(faces,[2,7]),0] += .1
        paid = {tuple(sorted(e)) for e in cut.m.build_edges(faces)[0]}
        mesh, edges, corners = cut.network(faces,old,paid)
        crease = np.array([e in ((1,6),(6,11)) for e in edges])
        def solve(mask, cost):
            lengths = np.where(crease,cost,2.)
            ctx = cut.CutPathContext(faces, old, mesh, corners, lengths, mask)
            return list(cut.crease_paths(ctx, 3, 8))
        with patch.object(cut, "split_edges", wraps=cut.split_edges) as scans:
            rows = solve(crease,1.)
        self.assertEqual(scans.call_count, 4, "each joined base needs only one full split scan")
        self.assertEqual(len(rows),1)
        gain, top, count = rows[0]
        self.assertEqual((gain,count),(2.,2))
        ends = top.ravel()[corners]
        np.testing.assert_array_equal((ends[:,:,0]!=ends[:,:,1]).any(1),crease)
        self.assertFalse(solve(crease,2.))
        self.assertFalse(solve(crease & (np.arange(len(edges))!=edges.index((1,6))),1.))

        ctx = cut.CutPathContext(faces, old, mesh, corners,
                                 np.where(crease, 1., 2.), crease)
        self.assertFalse(list(cut.crease_paths(ctx, 2, 8, min_depth=1,
                                               screen=lambda closed: False)))
        self.assertTrue(any(count == 1 for _, _, count in
                            cut.crease_paths(ctx, 2, 8, min_depth=1,
                                             screen=lambda closed: True)))

    def test_turn_cone_limits_straightening_both_sides(self):
        mesh = np.arange(3).reshape(1,3)
        old = np.array([[[0.,0.],[1.,0.],[0.,1.]]])
        for sign in (-1,1):
            flow = np.array([[sign*.8,-.6]])
            for bounded in (False,True):
                uv = cut.c.local_weld(mesh, old, rings=1, arap=True, growth_uv=flow, straighten=2.,
                                      turn_flow=flow if bounded else None)
                vec = flow[0] @ (uv[0,1:]-uv[0,0])
                cosine = flow[0] @ vec/np.linalg.norm(vec)
                self.assertEqual(cosine > np.cos(np.deg2rad(15)),bounded)

    def test_path_seeds_preserve_corner_mapping_and_area(self):
        v = np.array([[0,0,0],[1,0,0],[1,1,0],[0,1,0],[.4,.5,.1]],float)
        f = np.array([[0,1,4],[1,2,4],[2,3,4],[3,0,4]])
        perm = np.array([2,0,4,1,3])
        old = v[f,:2]*.05 + [.41,.17]
        for mode in ('rigid','tutte','slim'):
            seed = cut.c.path_initial(v,f,perm[f],old,mode)
            uv = seed[perm[f]]
            self.assertTrue(np.all(np.linalg.det(uv[:,1:]-uv[:,:1])>0))
            self.assertAlmostEqual(cut.c.area(uv),cut.c.area(old),places=9)
            shifted = cut.c.path_initial(v,f,perm[f],old+3,mode)
            np.testing.assert_allclose(shifted,seed+3,atol=1e-9)

    def test_disk_seed_rejects_disconnected_triangles(self):
        v = np.array([[0,0,0],[1,0,0],[0,1,0],[2,0,0],[3,0,0],[2,1,0]],float)
        f = np.arange(6).reshape(2,3)
        for mode in ('tutte','slim'):
            with self.assertRaises(ValueError):
                cut.c.path_initial(v,f,f,v[f,:2],mode)

    def test_geometry_rejection_accounting(self):
        panels = cut.c.panels
        tri = np.array([[0.,0.],[1.,0.],[0.,1.]])
        for other, expected in ((tri+2,None),(tri,'overlap'),(tri[::-1],'orientation_or_zero_area'),
                                (tri*.1+2,'area_ratio'),(tri*np.nan,'nonfinite')):
            pair = np.stack((tri,other))
            self.assertEqual(panels.rejection_reason(np.ones(2),pair,2.),expected)
            self.assertEqual(panels.acceptable(np.ones(2),pair,2.),expected is None)

    def test_positive_step(self):
        e = np.eye(2)[None]
        for delta, expected in ((-2*e,.45), (e,1.), (np.diag([-2.,0.])[None],.45),
                                (np.diag([-4.,-2.])[None],.225)):
            self.assertAlmostEqual(cut.c.positive_step(e,delta),expected)
        with self.assertRaises(ValueError):
            cut.c.positive_step(e[:,::-1], e)

    def test_safe_weld(self):
        mesh = np.array([[0,1,2],[0,2,3]])
        old = np.array([[0.,0.],[1.,0.],[1.,1.],[0.,1.]])[mesh]
        broken = old.copy()
        broken[1,2] = [.6,.4]
        seed = cut.c.untangle_seed(mesh, old, broken)
        self.assertTrue(np.all(np.linalg.det(seed[mesh[:,1:]]-seed[mesh[:,:1]]) > 0))
        trial = cut.c.local_weld(mesh, old, arap=True, seed=seed, safe=True)
        self.assertTrue(cut.c.panels.acceptable(np.ones(2),trial,2.))
        np.testing.assert_array_equal(trial[0,[0,2]],trial[1,:2])
        weighted = cut.c.local_weld(mesh, old, arap=True, seed=seed, safe=True,
                                    world_area=np.array([1., 2.]))
        signed = np.linalg.det(weighted[:,1:]-weighted[:,:1])
        self.assertGreater(signed.min(), 0.)
        self.assertGreater(signed[1]/signed[0], 1.5)
        with self.assertRaises(ValueError):
            cut.c.local_weld(mesh, old, arap=True, seed=seed[:,::-1], safe=True)

    def test_tail_gradient_and_ranks(self):
        z = np.linspace(.001, 1., 101)
        z[::2] *= -1
        bounds = np.array([1.3, 1.5])
        _, g = cut.c.tail_penalty(z, bounds)
        self.assertEqual(g[-1], 0.)
        self.assertEqual(g[0], 0.)
        for i in (55, 95, 96, 99, 100):
            step = np.zeros_like(z)
            step[i] = 1e-7
            diff = cut.c.tail_penalty(z+step, bounds)[0]-cut.c.tail_penalty(z-step, bounds)[0]
            self.assertAlmostEqual(diff/2e-7, 2*g[i], places=6)

    def test_tail_matches_chart_gate(self):
        tri = np.array([[0.,0.],[1.,0.],[0.,1.]])
        old = np.tile(tri,(101,1,1))
        w = np.ones(len(old))
        labels = np.zeros(len(old),int)
        for n in (1,2,6):
            candidate = old.copy()
            candidate[:n,1,0] *= .5
            p = cut.c.chart_percentiles(w, candidate*3)
            self.assertEqual(cut.c.stretch_ok(w,old,candidate,labels,.05), np.all(p <= 1.05))
            np.testing.assert_allclose(p, [2 if n>=6 else 1, 2 if n>=2 else 1])

    def test_tail_rotation_limits_each_sample(self):
        initial = np.deg2rad([40., 20.])
        current = np.deg2rad([40., 10.])
        w = np.array([10., 1.])
        base = dict(rev90=0., rev120=0.)
        free = cut.c.cap_rotation(current,w,base)
        constrained = cut.c.cap_rotation(current,w,base,initial)
        self.assertFalse(cut.c.root_turn_ok(initial,current+free))
        self.assertTrue(cut.c.root_turn_ok(initial,current+constrained))
        self.assertLess(constrained, 0.)
        with self.assertRaises(ValueError):
            cut.c.cap_rotation(current,w,base,initial[:1])

    def test_cone_step(self):
        slack = np.array([.2,.1])
        self.assertAlmostEqual(cut.c.cone_step(slack,np.array([-1.,2.])),.19)
        self.assertEqual(cut.c.cone_step(slack,slack),1.)
        with self.assertRaises(ValueError):
            cut.c.cone_step(-slack,slack)

    def test_cone_weld(self):
        mesh = np.array([[0,1,2],[0,2,3]])
        old = np.array([[0.,0.],[1.,0.],[1.,1.],[0.,1.]])[mesh]
        old[1] += [.04,.03]
        flow = np.array([[0.,-1.],[0.,-1.]])
        trial = cut.c.local_weld(mesh,old,arap=True,growth_uv=flow,turn_flow=flow,
                                 safe=True,hard_cone=True)
        jac = np.linalg.inv(old[:,1:]-old[:,:1]) @ (trial[:,1:]-trial[:,:1])
        self.assertTrue(np.all(np.linalg.det(jac)>0))
        self.assertTrue(np.all(abs(jac[:,1,0]) < np.tan(np.deg2rad(14.5))*jac[:,1,1]))
        np.testing.assert_array_equal(trial[0,[0,2]],trial[1,:2])

    def test_fold_release_budget(self):
        f = np.array([[0,1,2],[1,0,3]])
        v = np.array([[0.,0.,0.],[1.,0.,0.],[0.,1.,0.],[0.,0.,1.]])
        old = np.array([[0.,0.],[1.,0.],[0.,1.],[0.,-1.]])[f]
        for gain, count in ((.9,1),(1.1,2)):
            result = list(cut.c.cone_releases(v,f,old,f,{(0,1)},0,gain,{}))
            self.assertEqual(len(result),count)
            self.assertTrue(all(net>0 for _,net,_ in result))

    def test_linear_cone_feasibility(self):
        f = np.array([[0,1,2],[0,1,2]])
        old = np.array([[[0.,0.],[1.,0.],[0.,1.]]]*2)
        axis = np.array([[0.,-1.],[0.,-1.]])
        self.assertEqual(cut.c.cone_linear_status(f,old,axis,axis),0)
        old[1] *= -1
        self.assertEqual(cut.c.cone_linear_status(f,old,axis,axis),2)

    def test_swap_uses_corner_to_vertex_map(self):
        f = np.array([[0,1,2],[0,2,3],[0,3,1]])
        v = np.array([[0.,0.,1.],[1.,0.,0.],[0.,1.,0.],[-1.,-1.,0.]])
        old = v[f,:2]
        top = f.copy()
        top[2,1] = 4
        moves = list(cut.c.cone_releases(v,f,old,top,{(0,1),(0,2),(0,3)},2,.1,{}))
        swaps = [extra for _,_,extra in moves if isinstance(extra,dict)]
        self.assertTrue(swaps)
        self.assertTrue(all(item['close']==[0,3] for item in swaps))

    def test_progressive_gap(self):
        top = np.array([[0,1,2],[0,2,3]])
        old = np.array([[0.,0.],[1.,0.],[1.,1.],[0.,1.]])[top]
        old[1] += [.05,.1]
        axis = np.array([[0.,-1.],[0.,-1.]])
        log = {}
        seed = cut.c.progressive_weld(top,old,axis,axis,log)
        self.assertIsNotNone(seed,log)
        self.assertGreaterEqual(len(log['path']),4)
        self.assertTrue(all(p['min_area2']>0 and p['max_turn']<15 for p in log['path']))
        self.assertAlmostEqual(log['path'][-1]['progress'],1.)

    def test_progressive_weld_options_and_call_modes(self):
        base = cut.c.normalize_progressive_weld_params()
        self.assertEqual((base['steps'], base['area_floor'], base['tangent']), (12, 0., 0.))
        self.assertFalse(base['independent'])
        self.assertIsNone(base['patch'])
        cfg = cut.c.normalize_progressive_weld_params({'steps': 64}, area_floor=.001,
                                                       independent=True)
        self.assertEqual((cfg['steps'], cfg['area_floor'], cfg['independent']), (64, .001, True))
        with self.assertRaises(ValueError):
            cut.c.normalize_progressive_weld_params({'not_a_param': 1})
        with self.assertRaises(TypeError):
            cut.c.normalize_progressive_weld_params(not_a_param=1)
        top = np.array([[0,1,2],[0,2,3]])
        old = np.array([[0.,0.],[1.,0.],[1.,1.],[0.,1.]])[top]
        old[1] += [.05,.1]
        axis = np.array([[0.,-1.],[0.,-1.]])
        logs = [{}, {}, {}]
        s1 = cut.c.progressive_weld(top, old, axis, axis, logs[0], steps=64, area_floor=.001)
        s2 = cut.c.progressive_weld(top, old, axis, axis, logs[1],
                                    params={'steps': 64, 'area_floor': .001})
        s3 = cut.c.progressive_weld(top, old, axis, axis, logs[2], steps=64, area_floor=.001)
        self.assertIsNotNone(s1)
        np.testing.assert_array_equal(s1, s2)
        np.testing.assert_array_equal(s1, s3)
        self.assertEqual(logs[0], logs[1])
        self.assertEqual(logs[0], logs[2])
        for bad_call in (lambda: cut.c.progressive_weld(top, old, axis, axis, {}, 64, .001),
                         lambda: cut.c.progressive_weld(top, old, axis, axis, {}, 64, steps=64),
                         lambda: cut.c.progressive_weld(top, old, axis, axis, {}, 64, params={'steps': 64})):
            with self.assertRaises(TypeError):
                bad_call()
        with self.assertRaises(ValueError):
            cut.c.progressive_weld(top, old, axis, axis, {}, area_floor=-.2)

    def test_progressive_incompatible_tangents(self):
        top = np.array([[0,1,2],[0,1,2]])
        old = np.array([[[0.,0.],[1.,0.],[0.,1.]]]*2)
        old[1] *= -1
        axis = np.array([[0.,-1.],[0.,-1.]])
        log = {}
        self.assertIsNone(cut.c.progressive_weld(top,old,axis,axis,log))
        self.assertTrue(all(p['progress']<1 and p['max_turn']<15 for p in log['path']))

    def test_area_floor_first_contact(self):
        eye = np.eye(2)[None]
        self.assertAlmostEqual(cut.c.positive_step(eye,-2*eye,.25),.225)
        with self.assertRaises(ValueError):
            cut.c.positive_step(eye,eye,1.)

    def test_patch_continuation(self):
        top = np.array([[0,1,2],[0,2,3],[0,3,4]])
        uv = np.array([[0.,0.],[1.,0.],[1.,1.],[0.,1.],[-1.,1.]])[top]
        axis = np.tile([0.,-1.],(3,1))
        for scale in (.1,1.,10.):
            old = uv.copy()
            old[2] += [.1,.05]
            log = {}
            seed = cut.c.progressive_weld(top,old*scale,axis,axis,log,area_floor=.001,
                independent=True,patch=(np.arange(2),np.arange(3),.5,8))
            self.assertIsNotNone(seed,log)
            self.assertTrue(all(x['ring_area']>=.5 and x['pair_condition']<=8 and
                x['gradient_jump']<=.08000001 and x['max_turn']<14.5 for x in log['path']))
            self.assertAlmostEqual(log['path'][-1]['worst_gap'],0.)
        log = {}
        self.assertIsNone(cut.c.patch_weld(top,uv,axis,axis,log,np.arange(3),
                                           np.dstack((uv,np.zeros((3,3))))))
        self.assertEqual(log['stop'],'no closure')

    def test_sliding_weld_bounds(self):
        top = np.array([[0,1,2],[0,2,3]])
        uv = np.array([[0.,0.],[1.,0.],[1.,1.],[0.,1.]])[top]
        axis = np.array([[0.,-1.],[0.,-1.]])
        for scale in (.01,1.,5.):
            old = uv.copy()
            old[1] += [.05,.1]
            log = {}
            seed = cut.c.sliding_weld(top,old*scale,axis,axis,log,np.array([31,42]))
            self.assertIsNotNone(seed,log)
            path = log['runs'][0]['path']
            self.assertTrue(all(x['min_ratio']>=.16 and x['max_turn']<14.5 and
                                x['weakest_face'] in (31,42) for x in path))
            self.assertAlmostEqual(path[-1]['worst_gap'],0.)
            self.assertTrue(all(x['worst_gap']<=1-x['progress']+1e-6 for x in path))
        with self.assertRaises(ValueError):
            cut.c.progressive_weld(top,old,axis,axis,{},area_floor=-.2)
