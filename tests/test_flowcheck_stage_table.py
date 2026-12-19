# -*- coding: utf-8 -*-
"""STAGE_CHECKS（flowcheck 检查表）的约束测试。

check_stage 从 16 处手写 out.append 收敛成「检查表 + 上下文 + 执行循环」后，
用纯函数断言锁住：表顺序即输出顺序、每个检查项都有可调用 builder、
GLB 侧分支（主骨承载/贴图/动作）仍按 S2→S3→S4 输出。
"""
from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from tools.gate import flowcheck  # noqa: E402


def _obj_st(**kw):
    st = {'components': 1, 'components_raw': 2, 'verts': 1000, 'weld_verts': 1000,
          'uv_coverage': 0.95, 'uv_islands': 12, 'uv_island_err': None}
    st.update(kw)
    return st


def test_table_shape():
    ids = [cid for _st, cid, _fn in flowcheck.STAGE_CHECKS]
    files = [fn for _st, _cid, fn in flowcheck.STAGE_CHECKS]
    stages = [st for st, _cid, _fn in flowcheck.STAGE_CHECKS]
    assert len(ids) == len(set(ids)) == 10, ids
    assert all(callable(fn) for fn in files)
    assert ids[:2] == ['s0_components', 's1_frag_ratio']
    assert ids[-1] == 's2_glb_absent'
    # 阶段标签单源：表里的阶段必须都属于 pipeline_spec.FLOWCHECK_STAGES
    from infrastructure.registry.pipeline_spec import FLOWCHECK_STAGES
    assert set(stages) <= set(FLOWCHECK_STAGES), stages
    assert stages == ['S0/S1', 'S1', 'S3', 'S3', 'S2', 'S2', 'S2', 'S3', 'S4', 'S2']


def test_obj_only_order():
    rows = flowcheck.check_stage(_obj_st(), None, s3_target='obj')
    assert [r[0] for r in rows] == ['S0/S1', 'S1', 'S3', 'S3', 'S2'], rows
    assert rows[1][3] is True, rows[1]
    assert rows[2][1].startswith('UV 覆盖率') and rows[3][1].startswith('UV 岛数')
    # 无 UV 时：覆盖率亮红仍排第一，岛数 SKIP 紧随其后
    rows = flowcheck.check_stage(_obj_st(uv_coverage=0.0, uv_islands=0), None, s3_target='obj')
    assert [r[0] for r in rows] == ['S0/S1', 'S1', 'S3', 'S3', 'S2']
    assert rows[2][3] is False and rows[3][3] is None


def test_glb_rows_via_table():
    """用假探针喂全量 GLB 读数，验证 S2→S2→S2→S3→S4 都从表里长出来。"""
    with tempfile.TemporaryDirectory() as td:
        gp = os.path.join(td, 'x.glb')
        open(gp, 'wb').write(b'glTF')
        gj = {'joints': 5, 'anatomy': {'flags': ['TWIST_FED_a']},
              'materials': 2, 'images': 0,
              'anim_keys': [{'name': 'idle', 'max_keys': 2}]}
        real = flowcheck._glb_gate_probe
        flowcheck._glb_gate_probe = lambda path: (0, gj, 5)
        try:
            rows = flowcheck.check_stage(None, gp, s3_target='glb')
        finally:
            flowcheck._glb_gate_probe = real
    assert [(r[0], r[3]) for r in rows] == [
        ('S2', True),   # joints
        ('S2', False),  # 主骨承载坏 flag
        ('S3', False),  # 有材质零贴图
        ('S4', False),  # 常量动作
    ], rows


def test_gate_crash_still_emits_readout_rows():
    """gate rc=2 时先亮红，后续 joints/anatomy 仍按旧行为输出（不静默漏项）。"""
    with tempfile.TemporaryDirectory() as td:
        gp = os.path.join(td, 'x.glb')
        open(gp, 'wb').write(b'glTF')
        real = flowcheck._glb_gate_probe
        flowcheck._glb_gate_probe = lambda path: (2, {}, None)
        try:
            rows = flowcheck.check_stage(None, gp, s3_target='glb')
        finally:
            flowcheck._glb_gate_probe = real
    assert [r[1] for r in rows][:3] == [
        'GLB 闸门运行失败', 'GLB joints > 0（有骨架）', '主骨承载（未读到 anatomy）'], rows
    assert rows[0][3] is False and rows[1][3] is False and rows[2][3] is True


CASES = [("检查表形状", test_table_shape),
         ("纯 OBJ 顺序与自洽", test_obj_only_order),
         ("GLB 侧走表输出", test_glb_rows_via_table),
         ("gate 崩溃仍出行", test_gate_crash_still_emits_readout_rows)]

if __name__ == "__main__":
    bad = 0
    for name, fn in CASES:
        try:
            fn()
            print("  OK " + name)
        except Exception as e:
            print("  FAIL %s: %s: %s" % (name, type(e).__name__, e))
            bad += 1
    print("检查表 %d 项%s" % (len(CASES), "全过" if not bad else "有 %d 项不过" % bad))
    sys.exit(1 if bad else 0)