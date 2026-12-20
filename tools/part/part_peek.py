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

import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import rigcheck_util  # noqa: E402  （显式入 path 兼容 -I 隔离模式：UTF-8 stdio 兜底）
from rigcheck_util import repo_rel, weld_remap  # noqa: E402  （焊接量化映射唯一实现，R17-F5）
from rigcheck_util import (uf_find, uf_union, WELD_TOL_DIGITS, S3_ZERO_VOL_EPS,  # noqa: E402
                           S3_HOLE_RATIO, S3_NM_RATIO, S3_SPLIT_VERTS,
                           S3_SEV_NM_EDGES, S3_SEV_NM_VERTS, S3_SEV_FLIP,
                           S3_SEV_NEGVOL_SMALL, S3_SEV_STRUCT_NM, S3_SEV_STRUCT_NMV,
                           SHEET_THICK_EPS)  # 并查集/S3 判据单源（2026-12-02 收口）
from mesh import mesh_topology as mt    # noqa: E402  （薄片厚度：与原点无关的那一套）
from rigcheck_util import pad as _pad  # noqa: E402  （显示宽度补空格唯一实现）
from rigcheck_util import BAND_EDGES, BAND_NAMES  # noqa: E402  （身高带判据单源，docs/211）
from proc_io import write_json  # noqa: E402

rigcheck_util.ensure_utf8_stdio()

# 读数口径版本：改件切分/suspect 判据必须 +1。docs/720。
TOOL_REV = 2   # 2：sheet 改「最小主轴厚度」，旧读数被标过期

# 哪一版把指标的「含义」换了（不只是修 bug/调阈值）：跨过它的旧读数不是"旧"，是不可比。
# 每条指标从哪一版起是现在这个含义（第 5 项 since）：改含义才动它，纯修 bug 别动。
# 这一列是换义表的唯一来源——SEMANTIC_REVS 由它派生，测试钉住两边不许各写一份。
# 键 / 全名 / 表头短名 / 格式 / 判向 / since——表头短名与逐件表同源，改名只改这里
_METRICS = [
    ("verts", "顶点", "顶点", ",d", 0, 1),
    ("faces", "面", "面", ",d", 0, 1),
    ("boundary_edges", "边界边", "边界", ",d", +1, 1),
    ("nonmanifold_edges", "非流形边", "非流形", ",d", +1, 1),
    ("flip_edges", "绕向冲突", "绕向", ",d", +1, 1),
    ("sheet", "薄壳", "薄壳", "d", +1, 2),
    ("neg_vol", "负体积", "负体积", "d", +1, 1),
]

# 逐件表列序：指标列取 _METRICS 的表头短名，件号/高度带/部位/标记是表外列
_COLS = [("件", 5), ("verts", 9), ("faces", 8), ("boundary_edges", 7),
         ("nonmanifold_edges", 8), ("flip_edges", 7), ("带", 6), ("部位", 7), ("标记", 0)]
_HEAD = {m[0]: m[2] for m in _METRICS}

# 换义的人话说明，键必须是指标表里出现过的 since 值（测试钉住）
_CHANGE_TEXT = {2: "薄片判据换成厚度（sheet 列不可与 r1 并排比，docs/1058）"}

SEMANTIC_REVS = {r: t for r, t in _CHANGE_TEXT.items() if any(m[5] == r for m in _METRICS)}


def changed_metrics(old_rev: int, cur_rev: int | None = None) -> list:
    """(old_rev, cur_rev] 之间换过含义的指标键，按当前顺序。"""
    hi = TOOL_REV if cur_rev is None else cur_rev
    return [m[0] for m in _METRICS if old_rev < m[5] <= hi]


def semantic_gap(old_rev: int) -> list:
    """(old_rev, 现役] 之间发生过的换义，按版本升序，带受影响列名。"""
    out = []
    for r in sorted(SEMANTIC_REVS):
        if old_rev < r <= TOOL_REV:
            keys = [m[0] for m in _METRICS if m[5] == r]
            out.append(f"r{r} {SEMANTIC_REVS[r]}；影响 {', '.join(keys)}")
    return out



def load_obj(path):
    """读 v/f，返回 (顶点坐标列表, 面索引列表)。顶点 1-based 与 OBJ 一致。

    2026-12-02 收口（P0 并内核）：解析逐字转发 rigcheck_util.load_obj_faces（唯一实现），
    与 obj_peek/obj_facing/uv_peek 同一 token 化路径；本文件不再维护第二份 v/f 循环。
    """
    nv, coords, faces, _remap, _weld_nv = rigcheck_util.load_obj_faces(path)
    return nv, coords, faces


def load_glb_mesh(path):
    """读 .glb 三角网格，返回与 load_obj 同契约的 (nv, (xs,ys,zs), faces)。

    纯 stdlib：容器/accessor/node 世界矩阵复用 glbchunk（GLB 解析唯一实现，R9-F5）。
    只收 mode=4 (TRIANGLES)；生成端白模实测全是纯三角面（AGENTS 格式三腿）。
    多 mesh/多 primitive 按世界矩阵拼成一份云（拆件 GLB 各件带独立变换，必须对齐）。
    sparse POSITION 跳过该 primitive（glb_gate 同口径，不静默给错数）。

    2026-12-03 收口：读面逻辑单源到 glbchunk.mesh_cloud（require_tri=True，与旧行为
    逐位一致——旧实现显式检查 mode != 4 跳过）。mesh_cloud 出 **0-based** 面，
    这里 +1 转成 load_obj 的 1-based 契约 ⇒ 对外契约一字不变（tools/part/obj_three.py 依赖 1-based）。
    """
    from core.glbchunk import mesh_cloud as _mesh_cloud
    if path.lower().endswith(".gltf") and not path.lower().endswith(".glb"):
        raise ValueError("纯 Python 只读 .glb（.gltf + 外部 .bin 请用 Blender）")
    nv, (xs, ys, zs), faces = _mesh_cloud(path, require_tri=True)
    faces = [[a + 1, b + 1, c + 1] for a, b, c in faces]
    return nv, (xs, ys, zs), faces


_FBX_HINT = ("FBX 是 Kaydara 二进制，按 OBJ 文本读会 errors=ignore 静默吐垃圾。"
             "先用 Blender 转焊后 OBJ："
             "blender -b --factory-startup -P _rigcheck\\tools/part/fbx_to_obj.py -- <in.fbx> <out.obj>，"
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
        # 本顶点的入射边 → 首张面；同边后续面直接与首面 union。
        # 只需要连通性，不必把每条边的面都收成 list（2026-12-06：旧写法建 list 再遍历
        # fl[1:]，在 2.7 万顶点件上多出近一倍字典/列表开销）。
        e2f = {}
        par = {fi: fi for fi in fis}
        for fi in fis:
            idx = face_list[fi]
            n = len(idx)
            pos = idx.index(v)
            a, b = idx[(pos - 1) % n], idx[(pos + 1) % n]
            for ek in ((a, v) if a < v else (v, a), (b, v) if b < v else (v, b)):
                prev = e2f.get(ek)
                if prev is None:
                    e2f[ek] = fi
                else:
                    uf_union(par, prev, fi)
        if len({uf_find(par, x) for x in fis}) > 1:
            bad += 1
    return bad


def severity_of(p, purpose="character"):
    """逐件分级：ERR / WARN / INFO / OK（单一事实源，闸门与渲染都读这里）。

    suspect 是历史读数（比例法，保留不断老账），severity 才是处置级：
      ERR  面数=0 / 闭合件负体积 / 打印用途下的边界边与非流形
      WARN 碎(multi 且洞>0.5) / 非流形绝对条数≥5 且 nm_verts≥3 / 翻转边≥8
      INFO 非流形 1~4 条（接缝）/ 薄壳 / 开放薄面 / 闭合高亏格
    用途：character|prop 默认豁免开放薄面的边界；print 按水密判。
    """
    closed = (p.get("boundary_loops") or 0) == 0
    nm = p.get("nonmanifold_edges") or 0
    nmv = p.get("nm_verts") or 0
    flip = p.get("flip_edges") or 0
    topo = p.get("topo") or ""
    warn = []
    if p.get("neg_vol"):
        v = abs(p.get("volume") or 0.0)
        if v < S3_SEV_NEGVOL_SMALL:
            warn.append(f"负体积{v:.0e}（极小件，疑镜像翻面→翻法线可修）")
        else:
            return "ERR", f"负体积（闭合件体积<0，{v:.4f}）"
    if purpose == "print":
        bad = []
        if (p.get("boundary_edges") or 0) > 0:
            bad.append(f"边界边{p['boundary_edges']}条（打印不水密）")
        if nm >= 1:
            bad.append(f"非流形{nm}条（打印）")
        if bad:
            return "ERR", " ".join(bad)
    if "碎" in (p.get("suspect") or ""):
        warn.append("碎件（multi 且洞占比>50%）")
    if nm >= S3_SEV_NM_EDGES and nmv >= S3_SEV_NM_VERTS:
        warn.append(f"非流形{nm}条/顶点{nmv}")
    if flip >= S3_SEV_FLIP:
        warn.append(f"翻转{flip}条")
    if warn:
        return "WARN", " ".join(warn)
    info = []
    if nm >= 1:
        info.append(f"非流形{nm}条（接缝读数）")
    if p.get("sheet"):
        info.append("薄壳")
    if topo in ("disc", "annulus", "tube") and not p.get("suspect"):
        info.append("开放薄面")
    if topo == "closed_messy":
        info.append("闭合高亏格")
    if info:
        return "INFO", " ".join(info)
    return "OK", ""


def severity_tag_of(p, severity):
    """WARN 细分（不降级）：STRUCTURAL=高密度结构破损，TOPOLOGY=少量脏边/可翻面修。

    v1-R3 的连衣裙单件 `nm=33/nm_verts=30`、v4 躯干 `nm=254` 这类走 STRUCTURAL；
    1~19 条、或极小件负体积（疑镜像翻面）走 TOPOLOGY。闸门对两者一视同仁，只作告警分级。
    """
    if severity != "WARN":
        return ""
    nm = p.get("nonmanifold_edges") or 0
    nmv = p.get("nm_verts") or 0
    if "碎" in (p.get("suspect") or ""):
        return "STRUCTURAL"
    # 大件上 10 条以上也算结构破损：4,107 顶躯干 14 条，绑骨/权重同样会炸
    if nm >= S3_SEV_STRUCT_NM:
        return "STRUCTURAL"
    if nm >= 10 and (p.get("verts") or 0) >= 3000:
        return "STRUCTURAL"
    return "TOPOLOGY"


def analyze(path, vertex_maps=False, topo=None, with_bowtie=True, purpose="character", *, mesh=None):
    """焊 0.1mm 后按连通块逐件体检。返回部件列表（按顶点数降序）+ 全模型汇总。

    vertex_maps=True 时额外返回三份**逐原始顶点**数组，供 tools/part/obj_three.py 纯 Python 出
    three.js 几何（连通件分色 = components 每件一个下标，与 parts[] 同序）：
      vertex_comp[v] = 该原始顶点所属件在 parts 里的下标（0..len(parts)-1）
      coords         = [(x,y,z) ...] 原始 OBJ 顶点序（1-based → 这里 0-based 列表）
    mesh 可传 load_mesh() 的结果，避免调用方已读取几何时再解析。
    默认 False：parts.json 输出与体积完全不变（新增键只在开关下挂上）。
    with_bowtie=False：不跑逐顶点蝴蝶结读数（nm_verts 置 None）。g1gate 不消费该字段，
    只为省掉 0.3s；单独跑 part_peek 仍默认 True，输出不变。
    purpose="print" 时按水密口径判级（边界边/非流形一律 ERROR）；默认 character/prop
    把开放薄面（disc/annulus/tube）的边界当合法结构。分级见 severity_of()。
    """
    identity = topo is not None and topo.weld_nv == topo.nv
    if topo is not None:
        nv = topo.nv
        faces = topo.faces
        remap = topo.remap
        wf = topo.wf
        coords = topo.coords
        if not identity:
            xs = [c[0] for c in coords]
            ys = [c[1] for c in coords]
            zs = [c[2] for c in coords]
    else:
        nv, (xs, ys, zs), faces = load_mesh(path) if mesh is None else mesh
        coords = list(zip(xs, ys, zs))
        # 焊接映射：0.1mm 网格量化（公共版 weld_remap，R17-F5——与 obj_peek 同源同口径）
        remap = weld_remap(xs, ys, zs)
        wf = [[remap[v] for v in idx] for idx in faces]
    if nv == 0:
        return {"file": repo_rel(path), "error": "零顶点"}

    # 零容差壳：坐标**完全相同**的原始顶点先并（UV 缝只是复制顶点，同一坐标 = 同一块壳），
    # 再按面共享顶点串连通块。它与焊后件数的差 = 0.1mm 焊接把几块不同的壳并成了一件
    # （拆件摆太近）。存量实测 99.8% 的蝴蝶结是同一块壳对自己折（docs/712 §落地四）。
    # 焊后无重合顶点时，零容差壳不可能再合并任何东西：face_shell 直接取焊后连通块根，
    # 省掉整轮坐标键字典 + 面-壳表（丛雨 26,710 顶点这类件实测约 0.1s）。
    if identity:
        face_shell = [0] + [uf_find(topo.wparent, idx[0]) for idx in faces]
    else:
        crep = {}
        for _v, _c in enumerate(zip(xs, ys, zs), 1):
            crep.setdefault(_c, _v)
        fp = list(range(len(faces) + 1))
        shell_faces = defaultdict(list)
        for _fi, _idx in enumerate(faces, 1):
            for _v in _idx:
                shell_faces[crep[(xs[_v - 1], ys[_v - 1], zs[_v - 1])]].append(_fi)
        for _fis in shell_faces.values():
            for _fi in _fis[1:]:
                uf_union(fp, _fis[0], _fi)
        face_shell = [0] + [uf_find(fp, i) for i in range(1, len(faces) + 1)]
    comp_shells = defaultdict(set)

    # 并查集：面内顶点互连（uf_find/uf_union 单源，rigcheck_util）
    if topo is not None:
        parent, edge_use, flip_set = topo.wparent, topo.wedge, topo.flip_set
    else:
        parent = list(range(nv + 1))
        edge_use = defaultdict(int)
        edge_dir = defaultdict(list)
        for idx in wf:
            base = idx[0]
            for k in range(len(idx)):
                a, b = idx[k], idx[(k + 1) % len(idx)]
                ek = (a, b) if a < b else (b, a)
                edge_use[ek] += 1
                edge_dir[ek].append(1 if a < b else -1)
                uf_union(parent, base, b)
        flip_set = {ek for ek, d in edge_dir.items() if len(d) == 2 and d[0] == d[1]}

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
    vol = topo.weld_vol if topo is not None else defaultdict(float)
    for _fi, idx in enumerate(wf, 1):
        root = uf_find(parent, idx[0])
        comp_faces[root] += 1
        comp_shells[root].add(face_shell[_fi])
        comp_verts[root].update(idx)
        if with_bowtie:
            comp_flist[root].append(tuple(idx))
        for k in range(len(idx)):
            a, b = idx[k], idx[(k + 1) % len(idx)]
            ek = (a, b) if a < b else (b, a)
            comp_edges[root].add(ek)
            if edge_use[ek] == 1:
                # 边界边只被一张面用到，逐面累加不会重复；保留原样。
                comp_bnd[root] += 1
                comp_bedge[root].add(ek)
        if topo is None:
            p = [coords[i - 1] for i in idx]
            for k in range(1, len(p) - 1):
                a, b, c = p[0], p[k], p[k + 1]
                vol[root] += (
                    a[0] * (b[1] * c[2] - b[2] * c[1])
                    - a[1] * (b[0] * c[2] - b[2] * c[0])
                    + a[2] * (b[0] * c[1] - b[1] * c[0])
                ) / 6.0

    # R38-F50：非流形边与绕向冲突边必须**按边去重**（每条边只计一次），
    # 不能挂在逐面循环里 —— 一条边被 2/3 张邻接面各见一次，旧写法报 2~3 倍，
    # 与 obj_peek 的全局去重口径分叉（同一网格两脚本给出不同拓扑结论）。
    # 在并查集与 comp_edges 都建好之后，按件遍历边集合，查全局 edge_use/edge_dir。
    for root, es in comp_edges.items():
        for ek in es:
            if edge_use[ek] > 2:
                comp_nm[root] += 1
            if ek in flip_set:
                comp_flip[root] += 1

    # 边界环数 b：件内边界边按顶点连通分块，块数 = 独立破口/开口数（docs/710）。
    # 一条长破口 b=1；蜂窝/多洞 b≫1；碎成多件在 part_peek 里本来就是多个件，b 会摊到各件上。
    loops = {}
    for r, es in comp_bedge.items():
        par = {}
        for a, b in es:
            par.setdefault(a, a)
            par.setdefault(b, b)
        for a, b in es:
            uf_union(par, a, b)
        loops[r] = len({uf_find(par, x) for x in par})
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
            "sheet": 1 if mt.thin_m(coords, verts) < SHEET_THICK_EPS else 0,
            "thickness_m": round(mt.thin_m(coords, verts), 6),
            "sheet_vol0": 1 if abs(v) < S3_ZERO_VOL_EPS else 0,
            # 体积由散度定理沿面累加：开壳件的「体积」取决于怎么补洞，符号无定义。
            # 存量 637 个负体积件里 632 个（99.2%）是开壳/薄壳（docs/709 §五），
            # 所以负体积只在闭合件（无边界边、非零体积）上认，否则记 vol_na =「判据不适用」。
            "neg_vol": 1 if (v < 0 and comp_bnd[root] == 0) else 0,
            "vol_na": 1 if (comp_bnd[root] > 0 or abs(v) < S3_ZERO_VOL_EPS) else 0,
            # 拓扑读数（docs/710，先读数不判）：b = 边界环数、chi = V−E+F。
            # b=1 且环长大 = 一条破口；b≥2 = 多个独立开口。闭合件 b=0、χ=2(1−g)。
            "boundary_loops": loops[root],
            "chi": chi,
            # 非流形顶点（蝴蝶结）：χ 与 2 的偏差主要来自它（docs/712 §落地二）。只读数。
            "nm_verts": _bowtie_verts(comp_flist[root]) if with_bowtie else None,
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
        if hole_ratio > S3_HOLE_RATIO and topo == "multi":
            if p["verts"] >= S3_SPLIT_VERTS:
                flags.append(f"碎{hole_ratio:.0%}")
            else:
                flags.append(f"开壳{hole_ratio:.0%}")
        if nm_ratio > S3_NM_RATIO:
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

    # 分级（单一事实源）：suspect 保留作历史读数，severity 供闸门/渲染/表共用。
    for p in parts:
        p["severity"], p["severity_reason"] = severity_of(p, purpose)
        p["severity_tag"] = severity_tag_of(p, p["severity"])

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
        out["vertex_comp"] = [root_idx.get(uf_find(parent, remap.get(v + 1, v + 1)), -1) for v in range(nv)]
        out["coords"] = [[round(c[0], 5), round(c[1], 5), round(c[2], 5)] for c in coords]
    return out


def band_label(b):
    """高度带 → 人体部位猜测（Y-up，0=脚 1=头顶）。粗分，仅供定位参考。
    阈值不再是本文件私产：与查看器共享 rigcheck_util.BAND_EDGES/BAND_NAMES（docs/211）。"""
    for i in range(len(BAND_NAMES) - 1, -1, -1):
        if b >= BAND_EDGES[i]:
            return BAND_NAMES[i]
    return BAND_NAMES[0]


def _cell(part: dict, key: str) -> str:
    """指标列的单元格文本：格式取自 _METRICS，别再在渲染处手写。"""
    fmt = next(m[3] for m in _METRICS if m[0] == key)
    return f"{part[key]:{fmt}}"


def print_report(r):
    if "error" in r:
        print(f"{os.path.basename(r['file'])}: {r['error']}")
        return
    print(f"\n== {os.path.basename(r['file'])} ==")
    print(f"  v={r['verts']:,} f={r['faces']:,}  焊 0.1mm 后件数={r['raw_components']}  "
          f"(原始输入块数=补丁, 这里是焊后真结构)")
    print("  " + "".join(_pad(_HEAD.get(k, k), w) for k, w in _COLS))
    for i, p in enumerate(r["parts"]):
        cells = {"件": f"#{i}", "带": f"{p['y_band']:.2f}", "部位": band_label(p["y_band"]),
                 "标记": p["suspect"] or ("体积不适用" if p.get("vol_na") else "")}
        print("  " + "".join(_pad(cells.get(k) if k in cells else _cell(p, k), w)
                             for k, w in _COLS))
    suspects = [(i, p) for i, p in enumerate(r["parts"]) if p["suspect"]]
    voina = [p for p in r["parts"] if p.get("vol_na")]
    print(f"  可疑件 {len(suspects)}/{len(r['parts'])}（碎裂/非流形/薄壳/负体积，按比例判）→ "
          f"候选：送回生成端局部重建，别整件重跑")
    sev = {}
    for p in r["parts"]:
        s = p.get("severity", "OK")
        sev[s] = sev.get(s, 0) + 1
    print(f"  分级 ERR {sev.get('ERR', 0)} / WARN {sev.get('WARN', 0)} / "
          f"INFO {sev.get('INFO', 0)} / OK {sev.get('OK', 0)}"
          f"（闸门只拦 ERR；WARN 需显式采纳，INFO 只读数）")
    for i, p in enumerate(r["parts"]):
        if p.get("severity") in ("ERR", "WARN"):
            _tag = f"·{p['severity_tag']}" if p.get("severity_tag") else ""
            print(f"    [{p['severity']}{_tag}] #{i} {p['verts']:,}顶 y≈{p['y_band']:.2f}"
                  f"({band_label(p['y_band'])}) {p.get('severity_reason', '')}"
                  f"{'  «' + p['suspect'] + '»' if p['suspect'] else ''}")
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
    purpose = "character"
    if "--purpose" in argv:
        i = argv.index("--purpose")
        purpose = argv[i + 1]
        if purpose not in ("character", "prop", "print"):
            print(f"[part_peek] --purpose 只认 character|prop|print，收到 {purpose}", file=sys.stderr)
            raise SystemExit(2)
        argv = [a for j, a in enumerate(argv) if j not in (i, i + 1)]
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
            ra, rb = analyze(compare[0], purpose=purpose), analyze(compare[1], purpose=purpose)
        except (ValueError, OSError) as e:
            print(f"[part_peek] 读取失败：{e}", file=sys.stderr)
            raise SystemExit(2)
        print_report(ra); print_report(rb)
        print_compare(ra, rb)
        results = [ra, rb]
    else:
        if not argv:
            print(__doc__); return 1
        try:
            results = [analyze(p, purpose=purpose) for p in argv]
        except (ValueError, OSError) as e:
            print(f"[part_peek] 读取失败：{e}", file=sys.stderr)
            raise SystemExit(2)
        for r in results:
            print_report(r)

    if out:
        os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
        write_json(out, results, indent=1)
        print(f"\njson → {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
