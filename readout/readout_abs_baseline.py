"""读数「仓内绝对路径」判据的**证据类豁免**（2026-12-11，`docs/2026-12-11-defect_census.md` §十六）。

规则 13 判的是「JSON 值里存了本机绝对路径 → 换机即废」。但读数里有两类**不是引用**的绝对路径：

  ① **日志原文**：工具把 Blender 的报错整句落盘（`Cannot read file "…"`）。路径是**证据**，
     改掉等于篡改日志——下次排查时无法确认它当时找的是哪个文件。
  ② **台账叙述**：审阅发现在 `claim` 正文里引用了触发路径。这是人写的文字，不是可解析字段。

两类都**真实存在且不可相对化**，所以给一份显式名单 + 理由，而不是把判据放松成「只在值开头匹配」
——实测那样做会放过 `rel` 字段里 `"../.work/x"` 之外的整串形态（2026-12-11 踩过，见 §十六）。

判据：**名单外新增即红**；名单内条目若已不存在（文件删了/路径改了）打印「该删条目」，
与 `readout_fp_baseline` 同口径。
"""

import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引

# 键 = `rigcheck_util.repo_rel()` 形态（含 `_rigcheck/` 前缀）
FROZEN = {
    "_rigcheck/reports/anim_check.json":
        "Blender 报错原文整句落盘（Cannot read file \"…\"）：路径是**证据**，"
        "相对化即篡改日志；该文件只用于回溯那次失败，不被任何代码解析"
}
