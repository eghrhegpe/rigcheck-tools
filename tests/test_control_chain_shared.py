# -*- coding: utf-8 -*-
"""core.control_chain 控制链共享实现（纯 Python 测）。"""
from __future__ import annotations
import sys
from pathlib import Path
from types import SimpleNamespace
HERE = Path(__file__).resolve().parent.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))


def test_copy_transforms_chain():
    from core.control_chain import copy_transforms_chain
    def c(typ, subtarget=""):
        return SimpleNamespace(type=typ, subtarget=subtarget)
    bones = {
        "DEF-spine": [c("COPY_ROTATION", "x"), c("COPY_TRANSFORMS", "tweak-spine"), c("COPY_TRANSFORMS", "ignored")],
        "tweak-spine": [c("COPY_TRANSFORMS", "MCH-spine")],
        "MCH-spine": [c("COPY_TRANSFORMS", "DEF-spine")],  # 成环
        "solo": [],
    }
    arm = SimpleNamespace(pose=SimpleNamespace(bones={n: SimpleNamespace(constraints=cs) for n, cs in bones.items()}))
    assert copy_transforms_chain(arm, "DEF-spine") == ["tweak-spine", "MCH-spine"]
    assert copy_transforms_chain(arm, "DEF-spine", depth=1) == ["tweak-spine"]
    assert copy_transforms_chain(arm, "missing") == []
    assert copy_transforms_chain(arm, "solo") == []


CASES = [("Copy Transforms 上溯/去环", test_copy_transforms_chain)]
if __name__ == "__main__":
    bad = 0
    for name, fn in CASES:
        try: fn(); print("  OK " + name)
        except Exception as e: print("  FAIL %s: %s: %s" % (name, type(e).__name__, e)); bad += 1
    print("control_chain 共享 %d 项%s" % (len(CASES), "全过" if not bad else "有 %d 项不过" % bad))
    sys.exit(1 if bad else 0)
