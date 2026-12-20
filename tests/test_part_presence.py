# AI生成
"""P-01…P-03：asset 级 layer 存在性（absent 必须可审）"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
sys.path.insert(0, str(Path(__file__).parent.parent / "tools" / "part"))

import part_presence as PP  # noqa: E402


def test_p01_absent_requires_evidence():
    """P-01 absent 无证据 → 拒；补了证据 → 通过。"""
    rec = PP.blank("x")
    rec["layer_presence"]["footwear"] = "absent"
    assert any("footwear=absent" in e for e in PP.validate(rec))
    rec["evidence"]["footwear"] = ["完整脚部视图"]
    assert PP.validate(rec) == []


def test_p02_only_three_values():
    """P-02 值域闭表：别的词不许混进来（不静默转 unknown）。"""
    rec = PP.blank("x")
    rec["layer_presence"]["hair"] = "probably"
    assert any("hair" in e for e in PP.validate(rec))


def test_p03_five_assets_written():
    """P-03 五套：丛雨 footwear=absent 且带证据；战舰 unknown 不硬判。"""
    for name in ("蕾娜", "芳乃", "百可花", "丛雨", "战舰"):
        rec = PP.build(name)
        assert PP.validate(rec) == [], name
    assert PP.build("丛雨")["layer_presence"]["footwear"] == "absent"
    assert PP.build("丛雨")["evidence"]["footwear"]
    assert PP.build("战舰")["layer_presence"]["footwear"] == "unknown"
