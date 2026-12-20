"""Connectivity and search guards for the independent UV experiment."""
import sys
from pathlib import Path
import unittest

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from uv import uv_cut_relocation as cut


class CutTests(unittest.TestCase):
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
        new = cut.c.local_weld(mesh,old,1,True,growth_uv=np.array([[1.,.12],[0.,0.]]))
        np.testing.assert_array_equal(new[1],old[1])
        self.assertLess(np.dot([1.,.12],new[0,1:,1]-new[0,0,1]),0)


    def test_turn_bound_uses_short_arc_and_half_angle(self):
        corners = np.array([[[0,3],[1,4]]])
        for left,right,expected in [(179,-179,1),(0,10,5),(0,11,5.5),(90,-90,90)]:
            old = np.zeros((2,3,2))
            a = np.deg2rad([left,right])
            old[:,1] = np.column_stack((np.cos(a),np.sin(a)))
            self.assertAlmostEqual(cut.weld_turn_floor(old,corners)[0],expected)
