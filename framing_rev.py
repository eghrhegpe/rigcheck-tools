"""取景版本单源（2026-12-08）。

`shot_turnaround` 是正交相机，正交框 = 最大跨度 × ORTHO_MARGIN(1.15)，所以主体画高 ≈ 86.9%。
改 margin、改正交/透视、改画布比例，都会让 clayqa 的剪影读数不可比——所以这些读数必须带 rev。
渲染端与读数端都从这里取，别各写一个字面量（同 s3gate 阈值单源的道理）。
"""
FRAMING_REV = "v1-ortho-1.15"
ORTHO_MARGIN = 1.15
