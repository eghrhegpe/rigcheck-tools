# -*- coding: utf-8 -*-
"""core 纯像素/判词/几何共享原语回归：旧路径转发且行为一致。"""
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core import clip_util, image_metrics, pixlib, saliency, schema_constants, verdict_map
from tools.animation import clip_util as clip_compat
from tools.gate import image_metrics as metrics_compat
from tools.gate import verdict_map as verdict_compat
from tools.geometry import saliency as saliency_compat
from tools.part import pixlib as pix_compat
from tools.viewer import schema_constants as schema_compat


def main():
    assert clip_util.clip_verdict is clip_compat.clip_verdict
    assert image_metrics.load_mask is metrics_compat.load_mask
    assert pixlib.bbox is pix_compat.bbox
    assert saliency.field is saliency_compat.field
    assert schema_constants.SHOT_MANIFEST_SCHEMA == schema_compat.SHOT_MANIFEST_SCHEMA
    assert verdict_map.from_gate is verdict_compat.from_gate

    a = np.zeros((8, 8), bool); a[2:5, 2:6] = True
    assert pixlib.bbox(a) == [2, 2, 5, 4]
    assert pixlib.iou_fg(a, np.zeros_like(a)) is None
    assert len(pixlib.components(a)["components"]) == 1

    lab = image_metrics.rgb_to_lab(np.array([[255, 255, 255], [0, 0, 0]], dtype=float))
    assert lab.shape == (2, 3)
    assert image_metrics.deltae2000(lab[:1], lab[:1])[0] < 1e-6

    v = np.array([[0, 0, 0], [1, 0, 0], [2, 0, 0]], dtype=float)
    e = np.array([[0, 1], [1, 2]])
    d, _ = saliency.field(v, e, [0])
    assert np.allclose(d, [0, 1, 2])

    assert schema_constants.VIEW_EVIDENCE_SCHEMA == "view_evidence/v2"
    assert verdict_map.from_gate(0) == "pass"
    assert verdict_map.from_gate(1) == "fail"
    rows = [{"part": "a", "move_mm": 0.0, "bone_mm": 0.0}, {"part": "b", "move_mm": 0.0, "bone_mm": 0.0}]
    assert clip_util.clip_verdict(rows)[0] == "SKIP"
    assert clip_util.clip_verdict([{"part": "a", "move_mm": 57.0, "bone_mm": 300.0}])[0] == "FAIL"
    print("core shared imaging/verdict OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())