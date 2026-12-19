# 摘自 rigcheck-binding/千恋万花-常陆茉子/绑定过程石山/uv_conncomp_20261202/fix_obj_yup.py（绑定区清空，2026-12-10 抽入工具仓）
"""tools/rig/fix_obj_yup.py — 把 Blender 导出的 OBJ（Z-up，height 在 ±Z）转成仓库约定的 Y-up OBJ。
映射: new = (x, -z, y) —— 绕 X 轴 +90°，X(深度) 不动、Y←高度(取正)、Z←宽度。

用法: python -I tools/rig/fix_obj_yup.py in.obj out.obj
"""
# path bootstrap: repo root + script dir (moved into tools/rig)
import os as _rc_os, sys as _rc_sys  # noqa: E402
_rc_ROOT = _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__))))
for _rc_p in (_rc_ROOT, _rc_os.path.dirname(_rc_os.path.abspath(__file__))):
    if _rc_p not in _rc_sys.path:
        _rc_sys.path.insert(0, _rc_p)
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from rigcheck_util import ensure_utf8_stdio


def yup_lines(lines):
    """逐行转换 OBJ 文本：只改 v/vn，其余原样保留。"""
    out = []
    for line in lines:
        if line.startswith("v ") or line.startswith("vn "):
            p = line.split()
            x, y, z = float(p[1]), float(p[2]), float(p[3])
            out.append("%s %.6f %.6f %.6f\n" % (p[0], x, -z, y))
        else:
            out.append(line)
    return out


def convert(src, dst):
    with open(src, encoding="utf-8", errors="ignore") as f:
        out = yup_lines(f.readlines())
    with open(dst, "w", encoding="utf-8") as f:
        f.write("".join(out))


def main(argv=None):
    ensure_utf8_stdio()
    args = sys.argv[1:] if argv is None else list(argv)
    src, dst = args[0], args[1]
    convert(src, dst)
    print("→", dst)


if __name__ == "__main__":
    main()
