"""toollint 规则 18–22 的存量冻结名单（R38 审计，`docs/739`；机制照 `reports_root_baseline`）。

**口径 = 按文件计数的「只减不增」**，不是逐行白名单：
  · 行号会随无关编辑漂移，逐行名单一漂就误报「新增」；计数口径容忍代码移动，
    只拦「同一文件里这类写法又变多了」；
  · 值 = 该文件**允许保留**的存量条数。实际 > 允许 ⇒ 红（新增）；实际 < 允许 ⇒
    打一行「可下调」提示，顺手改小，别让名单长期虚高。

**为什么 dead_fallback 的 26 处不直接改掉**：`.get(k, {}).get(x)` 链只有在
「键值确实可能是 None」时才崩，而 AST 里没有类型信息——已确认会崩的两处
（R38-F72：CDP 的 `ev()` 页面未就绪返回 None）已修（variant_redesign_check /
parts_tab_check 不在名单里）。其余按「潜伏」冻结：触碰对应文件时顺手改成
`.get(k) or {}`，然后从本表下调。

其余五条规则的存量已清零 ⇒ 不在本表出现 = 纯回归闸门。
"""
from __future__ import annotations

STOCK = {
    # 规则 19b：`.get(k, {}).get(x)`（值为 None 时 AttributeError）
    "dead-fallback": {
        "cdp_harness.py": 1,
        "flowcheck.py": 1,
        "home_shot.py": 1,
        "manifest.py": 1,
        "status_scan.py": 1,
        "test_deliver_rc.py": 5,
        "v3d_check.py": 4,
        "vmode_check.py": 12,
    },
}
