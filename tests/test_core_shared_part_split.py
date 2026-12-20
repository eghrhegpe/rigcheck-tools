# -*- coding: utf-8 -*-
"""part_split 下沉 core 后的单源约束与共享常量一致性。"""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from core import limb_geom, part_split, rig_profile  # noqa: E402
from split import split_gate  # noqa: E402
from tools.part import part_split as legacy_ps  # noqa: E402
from tools.rig import rig_geo  # noqa: E402


def test_part_split_single_implementation_and_legacy_cli_forwarder():
    assert Path(part_split.__file__).resolve() == (HERE / "core" / "part_split.py").resolve()
    assert part_split.main is legacy_ps.main
    assert part_split.zone_of is legacy_ps.zone_of
    src = (HERE / "tools" / "part" / "part_split.py").read_text(encoding="utf-8")
    assert "唯一实现在 core/part_split.py" in src
    assert "def zone_of(" not in src


def test_rig_profile_and_split_gate_share_vert_share_limit():
    assert rig_profile.MAX_VERT_SHARE == 0.45
    assert split_gate.MAX_VERT_SHARE == rig_profile.MAX_VERT_SHARE


def test_hand_level_single_implementation_and_rig_geo_forwarder():
    assert rig_geo.hand_level is limb_geom.hand_level
    assert rig_geo.WRIST_ABOVE_BAND == limb_geom.WRIST_ABOVE_BAND
    src = (HERE / "tools" / "rig" / "rig_geo.py").read_text(encoding="utf-8")
    assert "def hand_level(" not in src
    assert "from core.limb_geom import WRIST_ABOVE_BAND, hand_level, wrist_from_band" in src
