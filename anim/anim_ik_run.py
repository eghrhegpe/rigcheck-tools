# -*- coding: utf-8 -*-
"""anim_ik_run.py — IK 跑步态入口（驱动步态共享内核 anim_ik_gait.run_gait('run')）。

输出 walk/run 分离：run 报告固定 run_ik.json / RUN_READ，不再覆盖 walk_ik.json。
"""
import os as _os, sys as _sys   # noqa: E402
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
from anim_ik_gait import run_gait
from core.verdict import emit_rc

if __name__ == "__main__":
    raise SystemExit(emit_rc(run_gait("run")))
