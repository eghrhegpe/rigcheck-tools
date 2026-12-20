"""Checks for the cross-model crown witness: slit preconditions, weld anatomy, ledger."""
from pathlib import Path
import sys
import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.uv import uv_crown_audit as tool


def band():
    """Two columns of quads on a 3x3 grid, Y up, so the crown field is measurable."""
    vertices = np.array([[i, j, 0.0] for i in range(3) for j in range(3)])
    at = lambda i, j: i * 3 + j
    faces = []
    for i in range(2):
        for j in range(2):
            faces.append([at(i, j), at(i + 1, j), at(i + 1, j + 1)])
            faces.append([at(i, j), at(i + 1, j + 1), at(i, j + 1)])
    return vertices, np.array(faces)


def pair(rotated=180.0, offset=2.0):
    """Adjacent crown charts whose UV frames differ by `rotated` degrees."""
    vertices, faces = band()
    labels = np.array([0, 0, 0, 0, 1, 1, 1, 1])
    layout = vertices[faces, :2].astype(float).copy()
    right = np.flatnonzero(labels == 1)
    centre = layout[right].mean(axis=1, keepdims=True)
    theta = np.deg2rad(rotated)
    spin = np.array([[np.cos(theta), -np.sin(theta)], [np.sin(theta), np.cos(theta)]])
    layout[right] = (layout[right] - centre) @ spin.T + centre + (offset, 0.0)
    return vertices, faces, layout, labels


class StructureTests(unittest.TestCase):
    def test_welded_layout_has_no_relocation_precondition(self):
        vertices, faces = band()
        read = tool.structure(vertices, faces, vertices[faces, :2].astype(float),
                              np.zeros(len(faces), int), np.arange(len(faces)))
        self.assertEqual(read, dict(cap_faces=8, cap_charts=1, slit_charts=0,
                                    slit_paths=0, slit_mm=0.0))

    def test_slit_chain_is_counted_once_with_its_real_length(self):
        vertices, faces = band()
        layout = vertices[faces, :2].astype(float).copy()
        for face in (4, 5):
            layout[face] += (.5, 0.)
            for corner in range(3):
                if faces[face, corner] == 3:
                    layout[face, corner] -= (.5, 0.)
        read = tool.structure(vertices, faces, layout, np.zeros(len(faces), int), np.arange(len(faces)))
        self.assertEqual((read['cap_charts'], read['slit_charts'], read['slit_paths']), (1, 1, 1))
        self.assertAlmostEqual(read['slit_mm'], 1000.0)

    def test_only_crown_faces_are_measured(self):
        vertices, faces = band()
        layout = vertices[faces, :2].astype(float).copy()
        layout[4:] += (.5, 0.)
        labels = np.array([0, 0, 0, 0, 1, 1, 1, 1])
        read = tool.structure(vertices, faces, layout, labels, np.arange(4))
        self.assertEqual((read['cap_faces'], read['cap_charts']), (4, 1))
        self.assertEqual((read['slit_charts'], read['slit_paths'], read['slit_mm']), (0, 0, 0.0))


class AnatomyTests(unittest.TestCase):
    def test_aligned_pair_passes_the_direction_guard(self):
        vertices, faces, layout, labels = pair(rotated=0.0)
        read = tool.weld_anatomy(vertices, faces, layout, labels, np.arange(len(faces)))
        self.assertEqual((read['pairs'], read['blocked']), (1, 0))
        self.assertLess(read['rows'][0]['max_turn_deg'], 15.0)
        self.assertFalse(read['rows'][0]['peak_reversed'])

    def test_fresh_turn_is_blocked_without_any_history(self):
        vertices, faces, layout, labels = pair(rotated=90.0)
        read = tool.weld_anatomy(vertices, faces, layout, labels, np.arange(len(faces)))
        row = read['rows'][0]
        self.assertTrue(row['blocked'])
        self.assertFalse(row['peak_reversed'])
        self.assertEqual((row['reversed_before'], row['new_reverse']), (0, 0))
        self.assertGreater(row['max_turn_deg'], 15.0)

    def test_reversal_correction_is_blocked_and_flagged(self):
        vertices, faces, layout, labels = pair(rotated=180.0)
        read = tool.weld_anatomy(vertices, faces, layout, labels, np.arange(len(faces)))
        row = read['rows'][0]
        self.assertTrue(row['blocked'])
        self.assertTrue(row['peak_reversed'])
        self.assertEqual(row['reversed_before'], 4)
        self.assertEqual(row['new_reverse'], 0)
        self.assertLess(row['error_after_deg'], row['error_before_deg'])
        self.assertLess(row['rev90_after'], row['rev90_before'])
        self.assertEqual((read['blocked'], read['blocked_reversed'], read['reversed_faces']), (1, 1, 4))
        self.assertAlmostEqual(read['median_turn_deg'], row['max_turn_deg'])

    def test_shared_seam_length_uses_the_common_edge(self):
        vertices, faces, layout, labels = pair()
        read = tool.weld_anatomy(vertices, faces, layout, labels, np.arange(len(faces)))
        self.assertEqual(read['rows'][0]['shared'], 2)
        self.assertAlmostEqual(read['rows'][0]['shared_mm'], 2000.0)

    def test_limit_caps_the_pair_count(self):
        vertices, faces = band()
        layout = vertices[faces, :2].astype(float).copy()
        layout[4:] += (.5, 0.)
        labels = np.array([0, 0, 0, 0, 1, 1, 1, 1])
        self.assertEqual(tool.weld_anatomy(vertices, faces, layout, labels,
                                           np.arange(len(faces)), limit=0)['pairs'], 0)

    def test_unknown_option_rejected(self):
        vertices, faces, layout, labels = pair()
        with self.assertRaises(TypeError):
            tool.weld_anatomy(vertices, faces, layout, labels, np.arange(len(faces)), bogus_option=1)



class LedgerTests(unittest.TestCase):
    def report(self):
        trial = dict(candidate=7, max_turn_deg=171.25, direction_pass=False, peak_reversed=True,
                     peak_face=37711, peak_before_deg=-131.98, reversed_before=17)
        other = dict(candidate=9, max_turn_deg=22.0, direction_pass=True)
        return dict(source='flex65.obj', after=dict(charts=377, seam_per_sqrt_area=14.1,
                                                    dist_p95=1.5, dist_p99=1.9),
                    history=[dict(trials=120, accepted=0, rejected=dict(geometry=100, direction=13),
                                  safe_steps=dict(attempts=105, geometry_pass=40),
                                  geometry_detail=dict(area_ratio=70, overlap=15),
                                  tail_trials=[trial, other],
                                  cone=dict(tests=[dict(reason='turn'), dict(reason='turn'),
                                                   dict(reason='overlap')])),
                             dict(trials=30, accepted=2, rejected=dict(geometry=28),
                                  safe_steps=dict(attempts=5, geometry_pass=1))])

    def test_rescue_chain_is_summed(self):
        read = tool.ledger(self.report())
        self.assertEqual(read['charts'], 377)
        self.assertEqual((read['rounds'], read['trials'], read['accepted']), (2, 150, 2))
        self.assertEqual(read['rejected'], dict(geometry=128, direction=13))
        self.assertEqual(read['safe_steps'], dict(attempts=110, geometry_pass=41))
        self.assertEqual(read['geometry_detail'], dict(area_ratio=70, overlap=15))
        self.assertEqual(read['cone'], dict(turn=2, overlap=1))

    def test_direction_anatomy_keeps_the_blocked_trials(self):
        read = tool.ledger(self.report())
        self.assertEqual(read['tail'], dict(trials=2, geometry_pass=2, direction_pass=1,
                                           blocked_reversed=1))
        self.assertEqual(read['direction_anatomy']['peak_face'], [37711])
        self.assertEqual(read['direction_anatomy']['peak_before_deg'], [-132.0])
        self.assertEqual(read['direction_anatomy']['reversed_before'], [17])
        self.assertAlmostEqual(read['direction_anatomy']['median_turn_deg'], 171.25)

    def test_empty_report_is_a_zero_ledger(self):
        read = tool.ledger({})
        self.assertEqual((read['rounds'], read['trials'], read['accepted']), (0, 0, 0))
        self.assertEqual((read['tail'], read['cone'], read['direction_anatomy']), ({}, {}, {}))


class CliTests(unittest.TestCase):
    def test_needs_at_least_one_input(self):
        with self.assertRaises(SystemExit):
            tool.main([])

    def test_rejects_missing_input_and_live_destination(self):
        with tempfile.TemporaryDirectory() as room:
            target = Path(room) / 'audit.json'
            target.write_text('{}', encoding='utf8')
            for argv in (['--obj', str(Path(room) / 'absent.obj')],
                         ['--report', str(target), '--json', str(target)]):
                with self.assertRaises(SystemExit):
                    tool.main(argv)

    def test_report_only_run_writes_json_and_passes(self):
        with tempfile.TemporaryDirectory() as room:
            report = Path(room) / 'seed99.json'
            report.write_text(json.dumps(LedgerTests().report()), encoding='utf8')
            target = Path(room) / 'nested' / 'audit.json'
            with redirect_stdout(io.StringIO()) as out:
                self.assertEqual(tool.main(['--report', str(report), '--json', str(target)]), 0)
            text = out.getvalue()
            self.assertIn('LEDGER', text)
            self.assertIn('AUDIT OK', text)
            self.assertEqual(json.loads(target.read_text(encoding='utf8'))['ledger'][0]['charts'], 377)

    def test_uv_less_atlas_is_a_row_not_a_crash(self):
        with tempfile.TemporaryDirectory() as room:
            blank = Path(room) / 'blank.obj'
            blank.write_text('v 0 0 0\nv 1 0 0\nv 1 1 0\nf 1 2 3\n', encoding='utf8')
            with redirect_stdout(io.StringIO()) as out:
                self.assertEqual(tool.main(['--obj', str(blank), '--anatomy', str(blank)]), 0)
            text = out.getvalue()
            self.assertEqual(text.count('no UV layer'), 2)
            self.assertIn('AUDIT OK', text)

    def test_read_splits_labels_and_crown(self):
        with tempfile.TemporaryDirectory() as room:
            target = Path(room) / 'grid.obj'
            vertices, faces = band()
            lines = [f'v {x:.6f} {y:.6f} {z:.6f}' for x, y, z in vertices]
            lines += [f'vt {u:.6f} {v:.6f}' for u, v in vertices[:, :2].reshape(-1, 2)]
            lines += ['f ' + ' '.join(f'{i + 1}/{i + 1}' for i in face) for face in faces]
            target.write_text('\n'.join(lines) + '\n', encoding='utf8')
            read_vertices, read_faces, layout, labels, cap = tool.read(target)
            np.testing.assert_allclose(read_vertices, vertices)
            np.testing.assert_array_equal(read_faces, faces)
            np.testing.assert_allclose(layout, vertices[faces, :2])
            self.assertEqual(len(labels), len(faces))
            self.assertEqual(cap.dtype.kind, 'i')


if __name__ == '__main__':
    unittest.main()
