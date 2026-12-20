# -*- coding: utf-8 -*-
"""core 共享原语回归：criteria / limits / blender_path 下沉后保持兼容。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core import blender_path, criteria, limits
from infrastructure.registry import blender_path as bp_compat
from infrastructure.registry import criteria as criteria_compat
from infrastructure.registry import limits as limits_compat

ROOT = Path(__file__).resolve().parent.parent


def main():
    # 1) 旧路径只做转发，函数对象保持一致
    assert bp_compat.try_find is blender_path.try_find
    assert bp_compat.blender_argv is blender_path.blender_argv
    assert criteria_compat.load is criteria.load
    assert limits_compat.limit is limits.limit

    # 2) criteria 的相对名称加载与仓库根定位正确
    crit = criteria.load("glb_gate")
    assert crit.name == "glb_gate"
    assert (ROOT / "criteria" / "glb_gate.json").is_file()
    assert limits.DIR == ROOT / "criteria"

    # 3) limits 直接读 criteria 文件（不硬编码数字）
    assert limits.limit("glb_gate", "influences") == 4
    assert limits.over("glb_gate", "influences", 5)
    assert not limits.over("glb_gate", "influences", 4)
    assert limits.state("hand_accept", "coverage_min", 0.9) == "PASS"

    # 4) blender_argv 纯 Python 构造契约不变
    argv = blender_path.blender_argv("blender", "x.py", "a", exit_code="1")
    assert argv == ["blender", "-b", "--python-exit-code", "1", "-P", "x.py", "--", "a"], argv

    print("core registry sinks OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())