"""R40-F1：0 条姿态跑完不能印 PASS。
莲的 GLB 带 3 个 action + NLA，probe 摆哪根骨都被动画覆写 → poses_run=0，
旧行为印 `VERDICT PASS 0/0` 并 exit 0，是最典型的假绿。"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent.parent))
from run import deform_needs_glb  # noqa: E402

def case(name, pd, want):
    got, why = deform_needs_glb(pd)
    assert got is want, f"{name}: 期望 {want} 实得 {got}（{why}）"
    print(f"PASS {name}: {got} {why}")

case("poses_run=0 必须重跑 GLB", {"poses_run": 0, "poses_blocked": 0}, True)
case("正常跑完不必重跑", {"poses_run": 192, "poses_blocked": 0}, False)
case("全 blocked 仍需重跑", {"poses_run": 0, "poses_blocked": 192}, True)
case("非骨架修改器仍需重跑", {"poses_run": 192, "non_exported_modifiers": ["SUBSURF"]}, True)
print("ALL PASS test_probe_blocked")
