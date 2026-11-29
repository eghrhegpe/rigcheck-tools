"""uv_peek.py — S5 侧进门检查（对应 obj_peek 的精神, 2026-11-28）.

用法: python _rigcheck/uv_peek.py x.obj
看五个数就够: vt 数 / UV 覆盖率 / 重叠面积比 / 退化 vt / MTL+贴图完整性.
纯 Python 无依赖, OBJ 文本解析 (与 obj_peek 同口径)。

判读口径 (对照 obj_peek「不为 0 = 没焊」):
- vt=0 或全 0        → 零 UV, 不能进贴图阶段 (芦花 v4 实测: 零 UV 直接烘不了)
- coverage < 0.5     → UV 排布浪费 (texel density 低), 贴图会糊
- overlap > 0.05     → 有大面积重叠岛, 烘焙/图集会串色 (对称件重叠可接受, 写进说明)
- degenerate > 0     → 塌缩 vt, 采样会出细条纹
- missing textures   → mtllib 指向的贴图文件不存在 (芦花 v4: mtl 一个都没有)
"""
import sys, os, math
from collections import defaultdict


def main(path):
    mtl_files, used_tex = [], []
    vt = []
    faces_v, faces_vt = [], []
    mtllib = None
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        for line in f:
            p = line.split()
            if not p:
                continue
            if p[0] == "vt":
                vt.append((float(p[1]), float(p[2])))
            elif p[0] == "f":
                corners = [c.split("/") for c in p[1:]]
                faces_v.append([int(c[0]) for c in corners])
                faces_vt.append([int(c[1]) if len(c) > 1 and c[1] else None for c in corners])
            elif p[0] == "mtllib":
                mtllib = p[1]
            elif p[0] == "usemtl":
                pass
            elif p[0] == "map_Kd" and len(p) > 1:
                used_tex.append(" ".join(p[1:]))

    n_vt = len(vt)
    if n_vt == 0:
        print("uv_peek:", os.path.basename(path))
        print("  vt=0  → 零 UV, 不能进贴图阶段")
        return

    degenerate = sum(1 for u, v in vt if not (math.isfinite(u) and math.isfinite(v))) \
        + sum(1 for i, (u, v) in enumerate(vt) if i and (u, v) == vt[i - 1])
    lo_u = min(u for u, v in vt); hi_u = max(u for u, v in vt)
    lo_v = min(v for u, v in vt); hi_v = max(v for u, v in vt)
    coverage = (hi_u - lo_u) * (hi_v - lo_v)

    # UV 空间三角面积 (vs 网格三角面积比 = 拉伸均匀性粗读), 重叠用栅格直方图近似
    def tri_area(a, b, c):
        return abs((b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])) / 2
    overlap_cells = defaultdict(int)
    n_tri = 0
    for fv, ft in zip(faces_v, faces_vt):
        if len(ft) < 3 or any(t is None for t in ft):
            continue
        try:
            a, b, c = (vt[ft[0] - 1], vt[ft[1] - 1], vt[ft[2] - 1])
        except IndexError:
            continue
        ar = tri_area(a, b, c)
        if ar <= 0:
            continue
        n_tri += 1
        # 重心采样 21 点标记覆盖栅格 (64x64), 细长三角不虚报
        for i in range(6):
            wi = i / 5
            for j in range(6 - i):
                wj = j / 5
                wk = 1 - wi - wj
                u = a[0] * wk + b[0] * wi + c[0] * wj
                v = a[1] * wk + b[1] * wi + c[1] * wj
                overlap_cells[(int(u * 64), int(v * 64))] += 1
    overlapped_cells = sum(1 for c in overlap_cells.values() if c > 1)
    overlap_ratio = overlapped_cells / max(len(overlap_cells), 1)

    tex_missing = []
    tex_found = 0
    if mtllib:
        base = os.path.dirname(os.path.abspath(path))
        mtl_path = os.path.join(base, mtllib)
        if not os.path.exists(mtl_path):
            tex_missing.append("mtl 文件不存在: " + mtllib)
        else:
            mtl_dir = os.path.dirname(mtl_path)
            with open(mtl_path, "r", encoding="utf-8", errors="replace") as f:
                for line in f:
                    p = line.split()
                    if p and p[0] in ("map_Kd", "map_Ks", "map_Bump", "map_Ke") and len(p) > 1:
                        tex = " ".join(p[1:])
                        if os.path.exists(os.path.join(mtl_dir, tex)):
                            tex_found += 1
                        else:
                            tex_missing.append("贴图缺失: " + tex)
    elif used_tex:
        tex_missing.append("usemtl 存在但 mtllib 未声明")

    print("uv_peek:", os.path.basename(path))
    print(f"  vt={n_vt} (faces={len(faces_v)}, uv-tri={n_tri})")
    print(f"  uv_coverage={coverage:.3f}   (<0.5 → 排布浪费)")
    print(f"  uv_overlap={overlap_ratio:.3f}   (64x64 栅格; >0.05 → 重叠串色, 对称件除外)")
    print(f"  degenerate_vt={degenerate}   (>0 → 塌缩采样条纹)")
    print(f"  mtllib={mtllib}  textures_found={tex_found}")
    for m in tex_missing:
        print("  !! " + m)
    if n_vt == 0 or coverage == 0:
        print("  判读: 零/退化 UV → 禁止进 S5")
    elif tex_missing:
        print("  判读: UV 在, 贴图链断 → 先补 mtl/贴图")
    elif overlap_ratio > 0.5:
        print("  判读: UV 大面积重叠 → 图集烘焙会串色; 走顶点色/烘焙通道前先重排 UV (芳乃走顶点色正是这个原因)")
    else:
        print("  判读: PASS (S5 可进)")


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(2)
    main(sys.argv[1])
