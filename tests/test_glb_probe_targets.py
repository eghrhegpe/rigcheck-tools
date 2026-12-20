# -*- coding: utf-8 -*-
"""test_glb_probe_targets.py — glb_probe 的 --probe 目标必须能在分层后的目录里找到

2026-12-17 实测：`glb_probe.py` 仍用 `HERE + "/" + target` 拼路径，而 `anim_probe.py`
已随 anim 族迁入 `anim/` → `deliver` 5/5 动作步 FileNotFoundError（rc=2，不固化台账）。
本测试钉住：每个 PROBES 目标都走 `registry.script_file` 解析且文件真实存在。
"""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import registry  # noqa: E402
from tools.glb import glb_probe  # noqa: E402


def test_probe_targets_exist_after_family_move():
    assert Path(glb_probe.HERE).resolve() == HERE, f"glb_probe.HERE={glb_probe.HERE} 不是 _rigcheck 根（旧写法少剥一层）"
    for probe, name in glb_probe.PROBES.items():
        p = registry.script_file(HERE, name)
        assert p.exists(), f"PROBES[{probe!r}]={name} → {p} 不存在（分层后要经 registry.script_file 解析）"


def test_glb_probe_uses_registry_not_here_concat():
    src = (HERE / "glb" / "glb_probe.py").read_text(encoding="utf-8")
    assert 'HERE + "/" + target' not in src, "又回到拼 HERE 的老路——anim_probe 在 anim/ 族里，会再次 FileNotFoundError"
    assert "registry.script_file" in src