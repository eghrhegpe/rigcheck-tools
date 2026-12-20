# anim/ 动画验证与生成族标准

## 定位
`anim/` 负责动画动作/姿态片段、步态与 idle 生成、NLA/播放/蒙皮属性检查、动画缺陷采集与渲染验证。主要规则入口为 `anim_check.py`，配套 `anim_limits.py`、`anim_playback.py`、`anim_verdict.py`、`anim_freq.py` 等。

## 边界
- 动画族不拥有网格拓扑/绑定求解实现；需要几何或权重计算时调用 `core/`、`parts/`、`tools/` 的共享能力。
- 新增动画契约先加到动作/限制/播放规则模块并由 `anim_check.py` 或测试接线，不要只留孤立脚本。
- 动画回归夹具/缺陷协议统一走 `anim_defect_protocol.py` / `anim_defect_fixture.py`，避免在单测里另写一套判定。

## 验证
```bash
python3 -m pytest -q tests/test_anim_action_contract.py tests/test_anim_limits.py tests/test_anim_check_hair.py
python3 infrastructure/inventory/architecture_census.py check
```
