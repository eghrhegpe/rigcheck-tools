"""uv_peek.py — S5 侧进门检查（对应 obj_peek 的精神, 2026-11-28）.

用法: python _rigcheck/uv_peek.py x.obj
看六个数就够: vt 数 / UV 覆盖率 / 重叠面积比 / 退化 vt / MTL+贴图完整性 / UV 岛数.
纯 Python 无依赖, OBJ 文本解析 (与 obj_peek 同口径)。

判读口径 (对照 obj_peek「不为 0 = 没焊」):
- vt=0 或全 0        → 零 UV, 不能进贴图阶段 (芦花 v4 实测: 零 UV 直接烘不了)
- coverage < 0.5     → UV 排布浪费 (texel density 低), 贴图会糊
- overlap > 0.05     → 有大面积重叠岛, 烘焙/图集会串色 (对称件重叠可接受, 写进说明)
- degenerate > 0     → 塌缩 vt, 采样会出细条纹
- missing textures   → mtllib 指向的贴图文件不存在 (芦花 v4: mtl 一个都没有)
"""
import sys, os, math, json
from collections import defaultdict

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import rigcheck_util  # noqa: E402  （load_obj_faces 焊接映射唯一实现，R16-F6；sha256_of 源件指纹）

# 判据版本（docs/720 freshness 口径，与 part_peek.TOOL_REV 同型单源）：
# 改判据/加字段时 +1，variant_select 靠它判「读数口径是不是现行的」——
# 2026-12-02 教训：ae1cd85 加焊接感知前落盘的旧读数因 variant_scan 的 mtime 门控永不重算，
# 与新口径读数混在 reports/uv/ 里消费端分辨不了（评审 B4-#1/#2）。
UV_TOOL_REV = 2


def uv_island_count(faces_v, faces_vt, vt, n_v):
    """UV 岛数：UV 空间的连通块（纯 Python，OBJ 文本直读）。

    口径：loop 邻接合并——
    ①同面相邻角合并；②**同一网格顶点上 UV 坐标相同**的角合并（跨面共享同一
    (顶点, round(uv,4)) 即同岛；坐标不同 = 缝，分成两岛）。
    与 flowcheck（Blender 侧 round(uv,4) 坐标键）/ glb_uv_peek（round(uv,5)+世界坐标）
    的坐标判等口径对齐，不再按 vt 索引判等——否则「同坐标、异 vt 索引」的重复 vt
    会多分岛，AGENTS 的岛数闸门（>200）就会在缝多的资产上误判一档。
    负索引（OBJ 相对索引，-1=末顶点）先按元素数归一再判等，避免 -1 与 +N 同实体被分到两岛。
    2026-11-29 R10-F6 补上数岛；R11-F1 归一负索引并改坐标键。
    """
    n_vt = len(vt)

    def norm(idx, n):
        # OBJ 正索引 1-based；负索引相对当前元素总数（-1 = 最后一个）
        return idx - 1 if idx > 0 else n + idx

    parent = []

    def find(a):
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    def union(a, b):
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[ra] = rb

    face_loops = []
    loops = []
    for fv, ft in zip(faces_v, faces_vt):
        if len(ft) < 3 or any(t is None for t in ft):
            continue
        ids = []
        for vi, ti in zip(fv, ft):
            v0 = norm(vi, n_v)
            t0 = norm(ti, n_vt)
            coord = (round(vt[t0][0], 4), round(vt[t0][1], 4)) if 0 <= t0 < n_vt else None
            idx = len(parent)
            parent.append(idx)
            loops.append((v0, coord))
            ids.append(idx)
        face_loops.append(ids)
    for ids in face_loops:
        for i in range(len(ids)):
            union(ids[i], ids[(i + 1) % len(ids)])
    corner_key = {}
    for idx, key in enumerate(loops):
        if key in corner_key:
            union(corner_key[key], idx)
        else:
            corner_key[key] = idx
    return len({find(i) for i in range(len(parent))}) if parent else 0


def weld_shell_count(faces_v, remap):
    """焊后 3D 连通壳数：0.1mm 重映射 + 按共享顶点并查集（721 壳/岛对照口径）。

    与 uv_island_count 的 UV 岛数对照：
    - 壳数 ≈ 岛数        → 一壳一岛（干净拆件）
    - 岛数 >> 壳数（未焊）→ 岛数含焊接碎片，先焊再重跑 uv_peek 再判
    - 壳数 >> 1 且脸碎   → 生成端碎壳脸（v3 实测 1,568 壳），本地贴图修补不可根除
    """
    parent = list(range(len(remap) + 1))

    def find(a):
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    for idx in faces_v:
        base = remap.get(idx[0], idx[0])
        for vi in idx[1:]:
            b = remap.get(vi, vi)
            ra, rb = find(base), find(b)
            if ra != rb:
                parent[rb] = ra
    used = {remap[vi] for f in faces_v for vi in f if vi in remap}
    return len({find(v) for v in used}) if used else 0


def parse_uv(path):
    """OBJ 文本直读 UV 拓扑（147 B5：flowcheck 的 Blender 数岛包装改吃本实现）。

    返回 (faces_v, faces_vt, vt, v_count, mtllib, used_tex)。
    """
    mtl_files, used_tex = [], []
    vt = []
    v_count = 0
    faces_v, faces_vt = [], []
    mtllib = None
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        for line in f:
            p = line.split()
            if not p:
                continue
            if p[0] == "vt":
                vt.append((float(p[1]), float(p[2])))
            elif p[0] == "v":
                v_count += 1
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
    return faces_v, faces_vt, vt, v_count, mtllib, used_tex


def main(path, json_out=None):
    faces_v, faces_vt, vt, v_count, mtllib, used_tex = parse_uv(path)

    n_vt = len(vt)
    if n_vt == 0:
        print("uv_peek:", os.path.basename(path))
        print("  vt=0  → 零 UV, 不能进贴图阶段")
        # 白模的正常形态也要落 JSON（viewer F2 要读「vt=0 = 白模 ✓」中性判定，不是缺数）
        if json_out:
            _write_json(json_out, {"file": os.path.basename(path), "vt": 0,
                                   "verdict": "零 UV → 不能进贴图阶段 (白模正常形态, 贴图等生成端)"})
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
    islands = uv_island_count(faces_v, faces_vt, vt, v_count)

    # 721 壳/岛对照 + 焊接感知：岛数可能被「同坐标重复顶点碎片」虚高（v1su 实测 1,408 岛 → 焊后 26 壳）。
    nv3, _, faces3d, remap, weld_nv = rigcheck_util.load_obj_faces(path)
    weld_shells = weld_shell_count(faces3d, remap)
    dup_verts = nv3 - weld_nv
    dup_vert_pct = round(100.0 * dup_verts / max(1, nv3), 1)
    # 岛数闸门只在「壳数与岛数同量级」时可信；未焊件重合顶点占比高时岛数虚高。
    # 评审 B4-#3（2026-12-02）：只看 dup>=20% 会漏掉**逐面布线**的未焊件——混元 v1
    # 1913 岛 vs 焊后 2 壳（956×）但重合顶点 0.0%（它不是同坐标碎片，是每面自成一岛），
    # 旧闸门不告警 → 消费端按 721 口径读 weld_shells=2 恰好读成「完美焊件」。补岛/壳比通道。
    island_inflated = weld_shells < islands // 2 and (
        dup_vert_pct >= 20.0 or islands / max(1, weld_shells) >= 10)

    tex_missing = []
    tex_found = 0
    seen = set()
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
                    if p and p[0] in ("map_Kd", "map_Ks", "map_Bump", "map_Ke", "map_Pr", "map_Pm") and len(p) > 1:
                        # 文件名 = 末 token；MTL 选项参数（-bm 强度 / -s 缩放…）在中间，
                        # 旧写法 join(p[1:]) 会把参数拼进文件名 → 假报「贴图缺失」（4Kpbr 件复现）
                        tex = p[-1]
                        if tex in seen:
                            continue
                        seen.add(tex)
                        if os.path.exists(os.path.join(mtl_dir, tex)):
                            tex_found += 1
                        else:
                            tex_missing.append("贴图缺失: " + tex)
    elif used_tex:
        tex_missing.append("usemtl 存在但 mtllib 未声明")

    print("uv_peek:", os.path.basename(path))
    print(f"  vt={n_vt} (faces={len(faces_v)}, uv-tri={n_tri})")
    print(f"  uv_bbox_area={coverage:.3f}   (<0.5 → 排布浪费)")
    print(f"  uv_overlap={overlap_ratio:.3f}   (64x64 栅格; >0.05 → 重叠串色, 对称件除外)")
    print(f"  degenerate_vt={degenerate}   (>0 → 塌缩采样条纹)")
    print(f"  uv_islands={islands}   (>200 → 禁岛选拆件/采样型取色, AGENTS 岛数闸门)")
    print(f"  weld_shells={weld_shells}  dup_vert={dup_vert_pct}%   "
          f"(721 壳/岛对照: 壳≈岛=干净拆件; 壳<<岛=未焊件岛数虚高)")
    print(f"  mtllib={mtllib}  textures_found={tex_found}")
    for m in tex_missing:
        print("  !! " + m)
    if n_vt == 0 or coverage == 0:
        verdict = "零/退化 UV → 禁止进 S5"
    elif tex_missing:
        verdict = "UV 在, 贴图链断 → 先补 mtl/贴图"
    elif island_inflated:
        verdict = (f"未焊件：岛数含焊接碎片（{islands} 岛 vs 焊后 {weld_shells} 壳, 重合顶点 {dup_vert_pct}%）"
                   f"→ 先 obj_peek 焊接、焊后重跑本工具再判岛数闸门")
    elif overlap_ratio > 0.5:
        verdict = ("UV 大面积重叠 → 图集烘焙会串色; 走顶点色/烘焙通道前先重排 UV "
                   "(芳乃走顶点色正是这个原因)")
    else:
        verdict = "PASS (S5 可进)"
    print(f"  判读: {verdict}")

    # 142/E1c：--json 落盘（字段名=本脚本变量名，viewer 只读此 JSON 不现算；stdout 口径不动）
    if json_out:
        _write_json(json_out, {
            "file": os.path.basename(path), "vt": n_vt,
            # 源件指纹 + 判据版本（docs/720 freshness 口径）：没有它们，判据升级后旧读数
            # 因 mtime 门控永不重算、且与 GLB 读数（无 weld 概念）缺键难辨——评审 B4-#1。
            "src_sha": rigcheck_util.sha256_of(path, short=16),
            "tool_rev": UV_TOOL_REV,
            "faces": len(faces_v), "uv_tri": n_tri,
            # 147 B5: bbox 面积改名 uv_bbox_area；旧键 uv_coverage 留一版兼容（读侧过渡）
            "uv_bbox_area": round(coverage, 4), "uv_coverage": round(coverage, 4),
            "uv_overlap": round(overlap_ratio, 4),
            "degenerate_vt": degenerate, "uv_islands": islands,
            "weld_shells": weld_shells, "dup_vert_pct": dup_vert_pct,
            "weld_hint": island_inflated,
            "mtllib": mtllib, "textures_found": tex_found, "tex_missing": tex_missing,
            "verdict": verdict,
        })


def _write_json(out, rep):
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    with open(out, "w", encoding="utf-8") as f:
        json.dump(rep, f, ensure_ascii=False, indent=1)
    print("json → " + out)


if __name__ == "__main__":
    import os as _os, sys as _sys
    _sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))   # -I 会把脚本目录一并摘掉
    from rigcheck_util import ensure_utf8_stdio as _u8; _u8()   # GBK 控制台/管道下 print ✓⚠→ 会抛 UnicodeEncodeError（docs/143 修复 #6）
    args = [a for a in sys.argv[1:]]
    jout = None
    if "--json" in args:
        j = args.index("--json")
        if j + 1 >= len(args):
            print("--json 需要输出路径"); sys.exit(2)
        jout = args[j + 1]
        args = args[:j] + args[j + 2:]
    if not args:
        print(__doc__)
        sys.exit(2)
    main(args[0], json_out=jout)
