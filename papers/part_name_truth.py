"""件名可信度 + 交付卫生（只读）：名字里的侧别，和几何对得上吗；交付 blend 里有没有非资产杂物。

为什么要：G7 只认 `hair_long*`、拟议的「允许骨族」表也按件名分区 —— 全都假设件名可信。
2026-12-07 实测两件事：

1. **侧别约定先校准**：本线资产 `L = +x`（`DEF-upper_arm.L` head x=+0.063、`.R` = −0.067）。
   不校准直接按 x>0 判「另一侧」会把 146 件全报成错（第一版就这么翻车了，已改）。
2. **交付 blend 里有残留**：芦花拆件版 132 个 `WGT-RIG-Metarig_*`（6–32 顶点、无修改器、
   无顶点组），是权重转移用的代理物体，没清。

用法：blender -b <blend> -P part_name_truth.py -- [--share 0.10] [--top 10]
"""
import bpy, sys
import numpy as np

argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []


def g(n, d):
    return argv[argv.index(n) + 1] if n in argv else d


SHARE = float(g("--share", "0.10"))
TOPN = int(g("--top", "10"))

arm = max([o for o in bpy.data.objects if o.type == "ARMATURE"],
          key=lambda x: sum(len(m.data.vertices) for m in bpy.data.objects
                            if m.type == "MESH" and any(mm.type == "ARMATURE" and mm.object is x
                                                        for mm in m.modifiers)))

# 侧别校准：用左右同名骨在 x 上的差定符号，不靠猜
lx = 1.0
if "DEF-upper_arm.L" in arm.data.bones:
    lx = 1.0 if (arm.matrix_world @ arm.data.bones["DEF-upper_arm.L"].head_local).x > 0 else -1.0


def side_of(n):
    for p, s in ((".L", "L"), ("_L_", "L"), (".R", "R"), ("_R_", "R")):
        if p in n:
            return s
    return None


rows, junk = [], []
for o in bpy.data.objects:
    if o.type != "MESH":
        continue
    n = len(o.data.vertices)
    if not any(m.type == "ARMATURE" for m in o.modifiers):
        junk.append((o.name, n))
        continue
    ps = side_of(o.name)
    if ps is None or n == 0:
        continue
    a = np.empty(n * 3, dtype=np.float32)
    o.data.vertices.foreach_get("co", a)
    mw = np.array(o.matrix_world, dtype=np.float32)
    W = a.reshape(n, 3) @ mw[:3, :3].T + mw[:3, 3]
    X = W[:, 0] * lx                       # 归一到「L 为正」
    wrong = np.sum(X < 0) if ps == "L" else np.sum(X > 0)
    rows.append((o.name, ps, n, 100.0 * wrong / n, X.min(), X.max()))

rows.sort(key=lambda r: -r[3])
print("[name] 侧别约定 L=%+dx（按 DEF-upper_arm.L 校准）｜带侧名蒙皮件 %d" % (lx, len(rows)))
for nm, ps, n, pct, x0, x1 in rows[:TOPN]:
    if pct < SHARE * 100:
        continue
    print("  %-18s 名=%s 顶点 %5d｜另一侧 %5.1f%%｜x[%+.3f,%+.3f]" % (nm, ps, n, pct, x0, x1))
bad = sum(1 for r in rows if r[3] >= SHARE * 100)
print("[name] 另一侧 ≥%.0f%% 的件：%d / %d" % (SHARE * 100, bad, len(rows)))
print("[name] 非蒙皮网格对象（残留/杂物）：%d 个，合计 %d 顶点%s"
      % (len(junk), sum(j[1] for j in junk),
         "" if not junk else "｜最大 " + max(junk, key=lambda j: j[1])[0]))
