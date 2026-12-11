"""measure_metrics.py — 薄壳：实现在 `core.metrics`（批21 收口）。

保留这个文件名是因为仓里 19 个脚本 `import measure_metrics as mm` 或
`from measure_metrics import report`；它们不该为一次搬家改一行。
新代码直接 `from core.metrics import ...`。
"""
from core.metrics import (  # noqa: F401
    abs_pass,
    abs_stretch_mm,
    edge_lengths,
    els,
    keep_mask,
    rank_score,
    ratios,
    report,
    score,
    spike_rate,
    union_metrics,
    ABS_P999_MAX,
    MIN_EDGE,
    P999_Q,
    SPIKE_ABS_MM,
    SPIKE_RATE_MAX,
    SPIKE_RATIO,
)
