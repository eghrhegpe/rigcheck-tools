"""part_peek.py — 生成件焊后逐件体检（part = 焊 0.1mm 后的连通块，对应 Blender「P 键 By Loose Parts」）

    python _rigcheck\\part_peek.py x.obj|x.glb [y.obj ...] [--json out.json] [--compare a.obj b.obj]

    GLB 支持（2026-12-01，docs/704）：纯 stdlib 读 POSITION+indices（含 node 世界矩阵），
    与 OBJ 同口径焊 0.1mm 拆件——纯 GLB 生成源（Tripo 智能网格）终于能进变体页体检。

为什么单写一个：obj_peek/rigfit 只给**全模型聚合数**（总连通块/总边界边），聚合数看不见
「头部件是一块带空洞的壳 + 一块齿轮状虹膜」这种件级问题。本脚本焊 0.1mm 后按连通块拆件，
逐件读拓扑健康 + 可疑件标记，回答三件事（docs/119「件→骨指定绑定」与 603 缺件台账的判据）：
  1. 件清单：几件、各多大、边界框在哪（y 高度带定位头/胸/腿）
  2. 每件健康：边界边(开洞)/非流形/绕向/薄壳/负体积——异常件单独拎出
  3. 可疑件：空腔(开洞大)/齿轮(非流形密集)/薄壳(零体积) → 值得送回生成端局部重建的候选

只读，不判好坏；判定（能不能绑）回 rigfit。纯 Python，与 obj_peek 同口径（焊 0.1mm 模拟内建）。
"""
import json
import os
import sys
from collections import defaultdict

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import rigcheck_util  # noqa: E402  （显式入 path 兼容 -I 隔离模式：UTF-8 stdio 兜底）
from rigcheck_util import repo_rel, weld_remap  # noqa: E402  （焊接量化映射唯一实现，R17-F5）
from rigcheck_util import pad as _pad  # noqa: E402  （显示宽度补空格唯一实现）
from rigcheck_util import BAND_EDGES, BAND_NAMES  # noqa: E402  （身高带判据单源，docs/211）

rigcheck_util.ensure_utf8_stdio()

# 读数口径版本：改件切分/suspect 判据必须 +1（同 glb_uv_peek 的 REVISION、overlay 的 tool_version 口径）。
# 存量为 0 = 无指纹时代，消费方只能判「不可追溯」，不能判「新鲜」。docs/720。
TOOL_REV = 1

# 逐件指标的展示名 + 判向（+1 变大恶化 / -1 变大改善 / 0 中性）
_METRICS = [
    ("verts", "顶点", ",d", 0),
    ("faces", "面", ",d", 0),
    ("boundary_edges", "边界边", ",d", +1),
    ("nonmanifold_edges", "非流形边", ",d", +1),
    ("flip_edges", "绕向冲突", ",d", +1),
    ("sheet", "薄壳", "d", +1),
    ("neg_vol", "负体积", "d", +1),
]


def load_obj(path):
    """读 v/f，返回 (顶点坐标列表, 面索引列表)。顶点 1-based 与 OBJ 一致。"""
    nv = 0
    xs, ys, zs = [], [], []
    faces = []
    with open(path, "r", encoding="utf-8", errors="ignore") as f:
        for line in f:
            if line.startswith("v "):
                nv += 1
                p = line.split()
                xs.append(float(p[1])); ys.append(float(p[2])); zs.append(float(p[3]))
            elif line.startswith("f "):
                faces.append([int(t.split("/")[0]) for t in line.split()[1:]])
    return nv, (xs, ys, zs), faces


def load_glb_mesh(path):
    """读 .glb 三角网格，返回与 load_obj 同契约的 (nv, (xs,ys,zs), faces)。

    纯 stdlib：容器/accessor/node 世界矩阵复用 glbchunk（GLB 解析唯一实现，R9-F5）。
    只收 mode=4 (TRIANGLES)；生成端白模实测全是纯三角面（AGENTS 格式三腿）。
    多 mesh/多 primitive 按世界矩阵拼成一份云（拆件 GLB 各件带独立变换，必须对齐）。
    sparse POSITION 跳过该 primitive（glb_gate 同口径，不静默给错数）。
    """
    from glbchunk import load as _glb_load, read_accessor as _read_accessor, \
        node_world_matrices as _node_world_matrices
    if path.lower().endswith(".gltf") and not path.lower().endswith(".glb"):
        raise ValueError("纯 Python 只读 .glb（.gltf + 外部 .bin 请用 Blender）")
    js, binc = _glb_load(path)
    mats = _node_world_matrices(js)
    mesh_node = {}
    for ni, nd in enumerate(js.get("nodes", [])):
        if "mesh" in nd:
            mesh_node.setdefault(nd["mesh"], ni)
    identity = [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1]
    xs, ys, zs, faces = [], [], [], []
    off = 0
    for mi, mesh in enumerate(js.get("meshes", [])):
        wm = mats.get(mesh_node.get(mi), identity)
        for pr in mesh.get("primitives", []):
            if pr.get("mode", 4) != 4 or "POSITION" not in pr.get("attributes", {}):
                continue
            pos = _read_accessor(js, binc, pr["attributes"]["POSITION"])
            if pos is None:
                continue
            for (x, y, z) in pos:
                xs.append(wm[0] * x + wm[1] * y + wm[2] * z + wm[3])
                ys.append(wm[4] * x + wm[5] * y + wm[6] * z + wm[7])
                zs.append(wm[8] * x + wm[9] * y + wm[10] * z + wm[11])
            n0 = len(pos)
            ia = pr.get("indices")
            if ia is not None:
                rows = _read_accessor(js, binc, ia)
                if rows is None:
                    off += n0
                    continue
                flat = [r[0] for r in rows]
                for k in range(0, len(flat) - 2, 3):
                    faces.append([off + flat[k] + 1, off + flat[k + 1] + 1, off + flat[k + 2] + 1])
            else:
                for k in range(0, n0 - 2, 3):
                    faces.append([off + k + 1, off + k + 2, off + k + 3])
            off += n0
    if not xs:
        raise ValueError("GLB 里没有可读的 POSITION 三角面")
    return len(xs), (xs, ys, zs), faces


_FBX_HINT = ("FBX 是 Kaydara 二进制，按 OBJ 文本读会 errors=ignore 静默吐垃圾。"
             "先用 Blender 转焊后 OBJ："
             "blender -b --factory-startup -P _rigcheck\\fbx_to_obj.py -- <in.fbx> <out.obj>，"
             "再体检生成的 OBJ（docs/714 §五；genintake 入库会自动做这一步）。")


def load_mesh(path):
    """按扩展名分派 OBJ / GLB 读取；返回契约统一（顶点 1-based 面索引）。

    FBX 显式报错闸门（docs/714 §五）：绝不按 OBJ 文本静默误读二进制。
    """
    ext = os.path.splitext(path)[1].lower()
    if ext == ".fbx":
        raise ValueError(f"[part_peek] {path} 是 FBX，不能进 OBJ/GLB 体检链。{_FBX_HINT}")
    if ext == ".glb":
        return load_glb_mesh(path)
    return load_obj(path)


def _bowtie_verts(face_list):
    """件内「非流形顶点」（蝴蝶结/两个面扇只在一点相接）计数。

    文献口径：非流形顶点 = 该顶点的邻接面按「共享本顶点的边」连通后不止一块。
    与非流形边（一脚多面）是两个独立缺陷——`nm_ratio` 只看边，看不见它；
    χ 比 2 大多少往往就等于它的个数（2026-12-01 实测 2/3 件精确相等，docs/712 §落地二）。
    只作读数，不进 suspect。
    """
    v2f = defaultdict(list)
    for fi, idx in enumerate(face_list):
        for v in idx:
            v2f[v].append(fi)
    bad = 0
    for v, fis in v2f.items():
        if len(fis) < 2:
            continue
        # 本顶点的入射边 → 面；共享同一条边即同一面扇
        e2f = defaultdict(list)
        for fi in fis:
            idx = face_list[fi]
            n = len(idx)
            pos = idx.index(v)
            a, b = idx[(pos - 1) % n], idx[(pos + 1) % n]
            e2f[(a, v) if a < v else (v, a)].append(fi)
            e2f[(b, v) if b < v else (v, b)].append(fi)
        par = {fi: fi for fi in fis}
        def _f(x):
            while par[x] != x:
                par[x] = par[par[x]]
                x = par[x]
            return x
        for fl in e2f.values():
            r0 = _f(fl[0])
            for fi in fl[1:]:
                r = _f(fi)
                if r != r0:
                    par[r] = r0
        if len({_f(x) for x in fis}) > 1:
            bad += 1
    return bad


def analyze(path, vertex_maps=False):
    """焊 0.1mm 后按连通块逐件体检。返回部件列表（按顶点数降序）+ 全模型汇总。

    vertex_maps=True 时额外返回三份**逐原始顶点**数组，供 obj_three.py 纯 Python 出
    three.js 几何（连通件分色 = components 每件一个下标，与 parts[] 同序）：
      vertex_comp[v] = 该原始顶点所属件在 parts 里的下标（0..len(parts)-1）
      coords         = [(x,y,z) ...] 原始 OBJ 顶点序（1-based → 这里 0-based 列表）
    默认 False：parts.json 输出与体积完全不变（新增键只在开关下挂上）。
    """
    nv, (xs, ys, zs), faces = load_mesh(path)
    if nv == 0:
        return {"file": repo_rel(path), "error": "零顶点"}

    # 焊接映射：0.1mm 网格量化（公共版 weld_remap，R17-F5——与 obj_peek 同源同口径）
    remap = weld_remap(xs, ys, zs)

    wf = [[remap[v] for v in idx] for idx in faces]

    # 零容差壳：坐标**完全相同**的原始顶点先并（UV 缝只是复制顶点，同一坐标 = 同一块壳），
    # 再按面共享顶点串连通块。它与焊后件数的差 = 0.1mm 焊接把几块不同的壳并成了一件
    # （拆件摆太近）。存量实测 99.8% 的蝴蝶结是同一块壳对自己折（docs/712 §落地四）。
    crep = {}
    for _v, _c in enumerate(zip(xs, ys, zs), 1):
        crep.setdefault(_c, _v)
    fp = list(range(len(faces) + 1))

    def ffind(a):
        while fp[a] != a:
            fp[a] = fp[fp[a]]
            a = fp[a]
        return a

    def funion(a, b):
        ra, rb = ffind(a), ffind(b)
        if ra != rb:
            fp[rb] = ra

    shell_faces = defaultdict(list)
    for _fi, _idx in enumerate(faces, 1):
        for _v in _idx:
            shell_faces[crep[(xs[_v - 1], ys[_v - 1], zs[_v - 1])]].append(_fi)
    for _fis in shell_faces.values():
        _r0 = ffind(_fis[0])
        for _fi in _fis[1:]:
            _r = ffind(_fi)
            if _r != _r0:
                fp[_r] = _r0
    face_shell = [0] + [ffind(i) for i in range(1, len(faces) + 1)]
    comp_shells = defaultdict(set)

    # 并查集：面内顶点互连
    parent = list(range(nv + 1))

    def find(a):
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    def union(a, b):
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra

    edge_use = defaultdict(int)
    edge_dir = defaultdict(list)
    for idx in wf:
        base = idx[0]
        for k in range(len(idx)):
            a, b = idx[k], idx[(k + 1) % len(idx)]
            ek = (a, b) if a < b else (b, a)
            edge_use[ek] += 1
            edge_dir[ek].append(1 if a < b else -1)
            union(base, b)

    # 每块累积：顶点/面/边界/非流形/绕向/体积
    comp_verts = defaultdict(set)
    comp_faces = defaultdict(int)
    comp_bnd = defaultdict(int)
    comp_nm = defaultdict(int)
    comp_flip = defaultdict(int)
    # 拓扑读数（docs/710）：件内唯一边集合（算 χ = V−E+F）与边界边集合（数边界环 b）。
    # 只作读数、不进 suspect —— 阈值待存量分布出来再定。
    comp_edges = defaultdict(set)
    comp_bedge = defaultdict(set)
    comp_flist = defaultdict(list)   # 件内面索引元组（算非流形顶点用，docs/712 §落地二）
    vol = defaultdict(float)
    coords = list(zip(xs, ys, zs))
    for _fi, idx in enumerate(wf, 1):
        root = find(idx[0])
        comp_faces[root] += 1
        comp_shells[root].add(face_shell[_fi])
        comp_verts[root].update(idx)
        comp_flist[root].append(tuple(idx))
        for k in range(len(idx)):
            a, b = idx[k], idx[(k + 1) % len(idx)]
            ek = (a, b) if a < b else (b, a)
            comp_edges[root].add(ek)
            if edge_use[ek] == 1:
                comp_bnd[root] += 1
                comp_bedge[root].add(ek)
            elif edge_use[ek] > 2:
                comp_nm[root] += 1
            d = edge_dir[ek]
            if len(d) == 2 and d[0] == d[1]:
                comp_flip[root] += 1
        p = [coords[i - 1] for i in idx]
        for k in range(1, len(p) - 1):
            a, b, c = p[0], p[k], p[k + 1]
            vol[root] += (
                a[0] * (b[1] * c[2] - b[2] * c[1])
                - a[1] * (b[0] * c[2] - b[2] * c[0])
                + a[2] * (b[0] * c[1] - b[1] * c[0])
            ) / 6.0

    # 边界环数 b：件内边界边按顶点连通分块，块数 = 独立破口/开口数（docs/710）。
    # 一条长破口 b=1；蜂窝/多洞 b≫1；碎成多件在 part_peek 里本来就是多个件，b 会摊到各件上。
    loops = {}
    for r, es in comp_bedge.items():
        par = {}
        for a, b in es:
            par.setdefault(a, a)
            par.setdefault(b, b)
        def _f(x):
            while par[x] != x:
                par[x] = par[par[x]]
                x = par[x]
            return x
        for a, b in es:
            ra, rb = _f(a), _f(b)
            if ra != rb:
                par[rb] = ra
        loops[r] = len({_f(x) for x in par})
    for r in comp_verts:
        loops.setdefault(r, 0)

    parts = []
    for root, verts in comp_verts.items():
        n = len(verts)
        vx = [coords[v - 1][0] for v in verts]
        vy = [coords[v - 1][1] for v in verts]
        vz = [coords[v - 1][2] for v in verts]
        v = vol.get(root, 0.0)
        n_edges = len(comp_edges[root])
        chi = n - n_edges + comp_faces[root]
        parts.append({
            "root": root,
            "verts": n,
            "faces": comp_faces[root],
            "boundary_edges": comp_bnd[root],
            "nonmanifold_edges": comp_nm[root],
            "flip_edges": comp_flip[root],
            "sheet": 1 if abs(v) < 1e-8 else 0,
            # 体积由散度定理沿面累加：开壳件的「体积」取决于怎么补洞，符号无定义。
            # 存量 637 个负体积件里 632 个（99.2%）是开壳/薄壳（docs/709 §五），
            # 所以负体积只在闭合件（无边界边、非零体积）上认，否则记 vol_na =「判据不适用」。
            "neg_vol": 1 if (v < 0 and comp_bnd[root] == 0) else 0,
            "vol_na": 1 if (comp_bnd[root] > 0 or abs(v) < 1e-8) else 0,
            # 拓扑读数（docs/710，先读数不判）：b = 边界环数、chi = V−E+F。
            # b=1 且环长大 = 一条破口；b≥2 = 多个独立开口。闭合件 b=0、χ=2(1−g)。
            "boundary_loops": loops[root],
            "chi": chi,
            # 非流形顶点（蝴蝶结）：χ 与 2 的偏差主要来自它（docs/712 §落地二）。只读数。
            "nm_verts": _bowtie_verts(comp_flist[root]),
            # 本件由几块零容差壳焊成：>1 = 0.1mm 焊接把不同的壳粘到了一起（拆件摆太近）。
            # 蝴蝶结 99.8% 是同壳自折，抓跨件粘连要认这个数（docs/712 §落地四）。只读数。
            "shells": len(comp_shells[root]),
            "volume": round(v, 6),
            # 件包围盒（Y-up 假设与 obj_peek 一致；只用于高度带定位，不当身高）
            "bbox": [round(min(vx), 3), round(max(vx), 3),
                     round(min(vy), 3), round(max(vy), 3),
                     round(min(vz), 3), round(max(vz), 3)],
        })
    parts.sort(key=lambda p: -p["verts"])

    # 可疑件标记：按比例不看绝对数（开壳件天然有边界边，绝对阈值会全误报）。
    # 总边数 ≈ 边界边 + 2×内边；开洞占比 = 边界边 / (边界边+非流形+内边估算)。
    #
    # 2026-12-01 起按 b/χ 分拓扑类型（docs/712 抽查：b=1 的「碎95%」视觉全是
    # 头饰薄片/丝带/裙摆，边界是裁边不是破口）。口径：
    #   disc    b=1 χ≥1  一片（开放薄面）
    #   annulus b=1 χ≤0  环带/丝带
    #   tube    b=2 χ=0  筒（裙摆/袖筒）
    #   multi   其余开口  多开口，才可能是真缺陷
    #   closed  b=0 χ=2  闭合；closed_messy b=0 但 χ≠2（高亏格）
    # 前三种一律归「薄壳」（正常开放薄面，处置=正常薄壳，不送补面）；
    # 只有 multi 才走 hole_ratio 判碎/开壳。χ 与 b 不自洽（2−b−χ 为奇，非流形边合并所致）
    # 记 topo_odd=1，不改判据只作读数。
    for p in parts:
        v = p["verts"]
        # 估算件内边总数：面数×3（四边面 ≈ 同边数）兜底，取与边界+非流形的较大者
        est_edges = max(p["boundary_edges"] + p["nonmanifold_edges"] + 1, p["faces"])
        hole_ratio = p["boundary_edges"] / est_edges
        nm_ratio = p["nonmanifold_edges"] / max(v, 1)
        b, chi = p["boundary_loops"], p["chi"]
        if b == 0:
            topo = "closed" if chi == 2 else "closed_messy"
        elif b == 1:
            topo = "disc" if chi >= 1 else "annulus"
        elif b == 2 and chi == 0:
            topo = "tube"
        else:
            topo = "multi"
        p["topo"] = topo
        p["topo_odd"] = 1 if (2 - b - chi) % 2 else 0
        flags = []
        if p["sheet"]:
            # 零体积片（sheet=1）：真正的「无厚度面」，保留旧标签供历史读数对照。
            flags.append("薄壳")
        # 开放薄面（disc/annulus/tube）**不拼 suspect**：docs/712 抽查四例（头饰片/丝带/
        # 花瓣/波浪裙摆）都是正常开放面，边界是裁边不是破口。它们只写 topo 字段，
        # 由前端「拓扑」列显示——不算可疑件、不进「回生成端补面」。
        if p["neg_vol"]:
            # 已带闭合前提（见上方 vol_na 注释）；开壳件不会走到这里。
            flags.append("负体积")
        if hole_ratio > 0.5 and topo == "multi":
            if p["verts"] >= 30:
                flags.append(f"碎{hole_ratio:.0%}")
            else:
                flags.append(f"开壳{hole_ratio:.0%}")
        if nm_ratio > 0.02:
            flags.append(f"非流形{nm_ratio:.0%}")
        p["hole_ratio"] = round(hole_ratio, 2)
        p["nm_ratio"] = round(nm_ratio, 3)
        p["suspect"] = " ".join(flags) if flags else ""

    # 高度带定位：up 轴按包围盒最长轴动态取（默认 Y；仅当其它轴显著更长 >1.15× 才改判，
    # 避免 T-pose 臂展≈身高时把 X 误当身高轴）。与 obj_facing.up_frame 同思路，避免
    # part_peek 写死 Y 而 obj_facing 动态判 up → Z-up 件高度带全错、两套判据打架。
    axes_ext = []
    for ax in range(3):
        vals = [coords[v - 1][ax] for v in range(1, nv + 1)]
        axes_ext.append((max(vals) - min(vals), min(vals)))
    up = 1
    cand = max(range(3), key=lambda a: axes_ext[a][0])
    if cand != 1 and axes_ext[cand][0] > axes_ext[1][0] * 1.15:
        up = cand
    upmin, h = axes_ext[up][1], (axes_ext[up][0] or 1.0)
    for p in parts:
        cy = (p["bbox"][2 * up] + p["bbox"][2 * up + 1]) / 2   # bbox = x0,x1,y0,y1,z0,z1
        p["y_band"] = round((cy - upmin) / h, 2)

    _sh = [p["shells"] for p in parts]
    out = {
        "file": repo_rel(path),
        # 源件指纹（docs/720）：选版排序据此判「读数读的是不是盘上这一份」。
        # 没有它，源件被替换后旧读数会静默参与排名（variant_select 只能读到盘上有什么算什么）。
        "src_sha": rigcheck_util.sha256_of(path, short=16),
        "tool_rev": TOOL_REV,
        "mb": round(os.path.getsize(path) / 1048576, 2),
        "verts": nv, "faces": len(faces),
        "raw_components": len(comp_verts),
        # 零容差壳口径（docs/712 §落地四）：shell_merges = 被 0.1mm 焊接粘到同一件的不同壳数。
        # 存量 26 份源件里只有拆件版命中（35 处 / 涉 16 件），素体全为 0；按浮点原值比坐标，当上界读。
        "shells": len(set(face_shell[1:])),
        "shell_merges": sum(max(0, s - 1) for s in _sh),
        "shell_merged_parts": sum(1 for s in _sh if s > 1),
        "up_axis": "XYZ"[up],
        "parts": parts,
    }
    if vertex_maps:
        # 并查集跑在**焊接代表号**上（wf = remap[v]），原始顶点 v+1 属于
        # find(remap[v+1]) 那块；焊接消掉的重复坐标 remap 已指回代表，故覆盖全部 v。
        root_idx = {p["root"]: i for i, p in enumerate(parts)}
        out["vertex_comp"] = [root_idx.get(find(remap.get(v + 1, v + 1)), -1) for v in range(nv)]
        out["coords"] = [[round(c[0], 5), round(c[1], 5), round(c[2], 5)] for c in coords]
    return out


def band_label(b):
    """高度带 → 人体部位猜测（Y-up，0=脚 1=头顶）。粗分，仅供定位参考。
    阈值不再是本文件私产：与查看器共享 rigcheck_util.BAND_EDGES/BAND_NAMES（docs/211）。"""
    for i in range(len(BAND_NAMES) - 1, -1, -1):
        if b >= BAND_EDGES[i]:
            return BAND_NAMES[i]
    return BAND_NAMES[0]


def print_report(r):
    if "error" in r:
        print(f"{os.path.basename(r['file'])}: {r['error']}")
        return
    print(f"\n== {os.path.basename(r['file'])} ==")
    print(f"  v={r['verts']:,} f={r['faces']:,}  焊 0.1mm 后件数={r['raw_components']}  "
          f"(原始输入块数=补丁, 这里是焊后真结构)")
    hdr = _pad("件", 5) + _pad("顶点", 9) + _pad("面", 8) + _pad("边界", 7) + \
          _pad("非流形", 8) + _pad("绕向", 7) + _pad("带", 6) + _pad("部位", 7) + "标记"
    print("  " + hdr)
    for i, p in enumerate(r["parts"]):
        print("  " + _pad(f"#{i}", 5) + _pad(f"{p['verts']:,}", 9) + _pad(f"{p['faces']:,}", 8) +
              _pad(str(p["boundary_edges"]), 7) + _pad(str(p["nonmanifold_edges"]), 8) +
              _pad(str(p["flip_edges"]), 7) + _pad(f"{p['y_band']:.2f}", 6) +
              _pad(band_label(p["y_band"]), 7) +
              (p["suspect"] or ("体积不适用" if p.get("vol_na") else "")))
    suspects = [(i, p) for i, p in enumerate(r["parts"]) if p["suspect"]]
    voina = [p for p in r["parts"] if p.get("vol_na")]
    print(f"  可疑件 {len(suspects)}/{len(r['parts'])}（碎裂/非流形/薄壳/负体积，按比例判）→ "
          f"候选：送回生成端局部重建，别整件重跑")
    if voina:
        print(f"  体积判据不适用 {len(voina)} 件（开壳/薄壳：体积符号无定义，不算负体积也不算健康）")
    print(f"  零容差壳 {r.get('shells', 0)} 块 vs 焊后件 {len(r['parts'])} 件 —— "
          f"被 0.1mm 焊并的壳 {r.get('shell_merges', 0)} 处 / 涉 {r.get('shell_merged_parts', 0)} 件"
          f"（>0 = 不同件被粘成一件，多出于拆件摆太近，docs/712 §落地四）")
    for i, p in suspects[:8]:
        print(f"    #{i} {p['verts']:,}顶 y≈{p['y_band']:.2f}({band_label(p['y_band'])}) "
              f"洞占比{p['hole_ratio']:.0%} 非流形{p['nm_ratio']:.1%} {p['suspect']}")


def print_compare(ra, rb):
    """两版部件清单对比：按件排序对齐，看件数/大小/异常差异。粗对齐（排序位次），不是语义匹配。"""
    print(f"\n== 部件清单对比 {os.path.basename(ra['file'])} → {os.path.basename(rb['file'])} ==")
    print(f"  焊后件数 {ra['raw_components']} → {rb['raw_components']}")
    print("  ⚠️ 逐行按件大小排序对齐，不是语义匹配——remesh 后件边界会漂，同一行可能是不同部件。")
    print("     看整列趋势（哪版可疑件集中在哪部位），别逐行当同一件对比。")
    na, nb = ra["parts"], rb["parts"]
    n = max(len(na), len(nb))
    print("  " + _pad("#", 4) + _pad("A顶点", 9) + _pad("A异常", 12) +
          _pad("B顶点", 9) + _pad("B异常", 12) + "Δ顶点")
    for i in range(n):
        pa = na[i] if i < len(na) else None
        pb = nb[i] if i < len(nb) else None
        va = f"{pa['verts']:,}" if pa else "—"
        vb = f"{pb['verts']:,}" if pb else "—"
        sa = pa["suspect"] if pa and pa["suspect"] else "-"
        sb = pb["suspect"] if pb and pb["suspect"] else "-"
        delta = f"{pb['verts'] - pa['verts']:+,}" if pa and pb else ""
        print("  " + _pad(f"#{i}", 4) + _pad(va, 9) + _pad(sa[:11], 12) +
              _pad(vb, 9) + _pad(sb[:11], 12) + delta)


def main():
    argv = sys.argv[1:]
    out = None
    if "--json" in argv:
        out = argv[argv.index("--json") + 1]
        argv = [a for a in argv if a != out and a != "--json"]
    compare = None
    if "--compare" in argv:
        i = argv.index("--compare")
        compare = argv[i + 1:i + 3]
        argv = argv[:i]

    if compare:
        try:
            ra, rb = analyze(compare[0]), analyze(compare[1])
        except (ValueError, OSError) as e:
            raise SystemExit(f"[part_peek] 读取失败：{e}")
        print_report(ra); print_report(rb)
        print_compare(ra, rb)
        results = [ra, rb]
    else:
        if not argv:
            print(__doc__); return 1
        try:
            results = [analyze(p) for p in argv]
        except (ValueError, OSError) as e:
            raise SystemExit(f"[part_peek] 读取失败：{e}")
        for r in results:
            print_report(r)

    if out:
        os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
        with open(out, "w", encoding="utf-8") as f:
            json.dump(results, f, ensure_ascii=False, indent=1)
        print(f"\njson → {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
