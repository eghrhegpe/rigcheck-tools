# 摘自 rigcheck-binding/千恋万花-常陆茉子/绑定过程石山/uv_conncomp_20261202/fix_obj_yup.py（绑定区清空，2026-12-10 抽入工具仓）
"""fix_obj_yup.py — 把 Blender 导出的 OBJ（Z-up，height 在 ±Z）转成仓库约定的 Y-up OBJ。
映射: new = (x, -z, y) —— 绕 X 轴 +90°，X(深度) 不动、Y←高度(取正)、Z←宽度。

用法: python -I fix_obj_yup.py in.obj out.obj
"""
import sys

src, dst = sys.argv[1], sys.argv[2]
out = []
for line in open(src, encoding="utf-8", errors="ignore"):
    if line.startswith("v "):
        p = line.split()
        x, y, z = float(p[1]), float(p[2]), float(p[3])
        out.append("v %.6f %.6f %.6f\n" % (x, -z, y))
    elif line.startswith("vn "):
        p = line.split()
        x, y, z = float(p[1]), float(p[2]), float(p[3])
        out.append("vn %.6f %.6f %.6f\n" % (x, -z, y))
    else:
        out.append(line)
open(dst, "w", encoding="utf-8").write("".join(out))
print("→", dst)
