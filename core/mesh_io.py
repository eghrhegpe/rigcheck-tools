"""OBJ 读取、焊接映射与网格坐标转换。NumPy 仅在需要数组运算时加载。"""
from __future__ import annotations

WELD_TOL_DIGITS = 4            # 0.1mm 网格量化：round(coord, 4)（米制下即 0.1mm）


def weld_key(x: float, y: float, z: float) -> tuple[int, int, int]:
    """焊接量化键（唯一实现）。改 WELD_TOL_DIGITS 只改这里，别在调用方各写 round()。"""
    return (round(x, WELD_TOL_DIGITS), round(y, WELD_TOL_DIGITS), round(z, WELD_TOL_DIGITS))


def uf_find(parent: list, a: int) -> int:
    """委托 `core.topo.uf_find`（并查集唯一实现在那边）。"""
    from core.topo import uf_find as f
    return f(parent, a)


def uf_union(parent: list, a: int, b: int) -> None:
    """委托 `core.topo.uf_union`。"""
    from core.topo import uf_union as f
    f(parent, a, b)


def components_from_faces(faces, capacity: int):
    """面共享顶点 → 连通块分组。并查集表按 capacity 开（调用方传 nv+1，覆盖 remap 值域与
    未被面引用的孤立顶点）。返回 (parent, {root: 顶点集合})；调用方用 uf_find(parent, v) 取根。"""
    parent = list(range(capacity))
    for idx in faces:
        for v in idx:
            uf_union(parent, idx[0], v)
    groups: dict[int, set] = {}
    for idx in faces:
        for v in idx:
            groups.setdefault(uf_find(parent, v), set()).add(v)
    return parent, groups


def load_obj_faces(path, with_meta=False):
    """读 OBJ 的 v/f 两类行，返回 (nv, (xs, ys, zs), faces)；顶点 1-based。

    with_meta=True 时多返回 (nvt, nvn, mtllib)，来自同一遍文本扫描；供 mesh_topology
    建拓扑时顺手取 vt/vn/mtllib，避免为三个计数再开一次文件（2026-12-06）。

    焊 0.1mm 映射（round4 量化 + qmap/remap）也在这里：weld_remap[i] = i 或更小的代表序号。
    R16-F6：obj_peek.peek 与 part_peek.load_obj 两份逐字实现（含焊接映射）收敛到此；
    uv_peek 不走这里——它读 vt 坐标本体与 v/vt 双索引，字段不同不算同一段逻辑。
    """
    nv = 0
    nvt = nvn = 0
    mtllib = None
    xs, ys, zs = [], [], []
    faces = []
    with open(path, "r", encoding="utf-8", errors="ignore") as f:
        for line in f:
            if line.startswith("v "):
                nv += 1
                p = line.split()
                xs.append(float(p[1]))
                ys.append(float(p[2]))
                zs.append(float(p[3]))
            elif line.startswith("f "):
                # R38-F45：OBJ 负索引是「相对当前顶点数」的引用（-1 = 最后写入的 v），
                # 原样透传会得到 ≤0 的下标 → 下游按 v-1 取坐标直接 IndexError 或读错件。
                # 出现即归一成 1-based 正索引（nv 即当前已读顶点数）。
                idx = []
                for t in line.split()[1:]:
                    v = int(t.split("/")[0])
                    idx.append(v if v > 0 else nv + v + 1)
                faces.append(idx)
            elif with_meta:
                if line.startswith("vt "):
                    nvt += 1
                elif line.startswith("vn "):
                    nvn += 1
                elif line.startswith("mtllib"):
                    mtllib = line.split(None, 1)[1].strip() if " " in line else ""
    remap, count = _weld_index(xs, ys, zs)
    if with_meta:
        return nv, (xs, ys, zs), faces, remap, count, (nvt, nvn, mtllib)
    return nv, (xs, ys, zs), faces, remap, count


def load_obj_vtn(path, with_meta=False):
    """单遍读 OBJ 的 v / vt / vn / f（及可选元数据），避免三套解析器边界漂移。

    返回 (verts, vts, vns, faces)；with_meta=True 时追加 meta：
      - verts=[(x,y,z)...]、vts=[(u,v)...]、vns=[(nx,ny,nz)...] 按出现顺序；
      - faces=[(vi, ti, ni)]，三组索引均为 **0-based**，缺 vt/vn 的槽位为 None；
        负索引在读到该 f 行时按当前元素数归一（OBJ 语义）。
      - meta={"mtllibs": [原始 mtllib 行...], "face_states": [(o,g,usemtl,s)...]}，
        face_states 与 faces 一一对应，每项为该面生效的四类原始指令行，未声明为 None。
    """
    verts, vts, vns, faces = [], [], [], []
    mtllibs = []
    face_states = [] if with_meta else None
    state = [None, None, None, None]  # o / g / usemtl / s
    with open(path, "r", encoding="utf-8", errors="ignore") as f:
        for line in f:
            if line.startswith("v "):
                p = line.split()
                verts.append((float(p[1]), float(p[2]), float(p[3])))
            elif line.startswith("vt "):
                p = line.split()
                vts.append((float(p[1]), float(p[2])))
            elif line.startswith("vn "):
                p = line.split()
                vns.append((float(p[1]), float(p[2]), float(p[3])))
            elif line.startswith("f "):
                nv_now, nvt_now, nvn_now = len(verts), len(vts), len(vns)
                vi, ti, ni = [], [], []
                for tok in line.split()[1:]:
                    parts = tok.split("/")
                    v = int(parts[0])
                    vi.append(v - 1 if v > 0 else nv_now + v)
                    if len(parts) > 1 and parts[1]:
                        t = int(parts[1])
                        ti.append(t - 1 if t > 0 else nvt_now + t)
                    else:
                        ti.append(None)
                    if len(parts) > 2 and parts[2]:
                        n = int(parts[2])
                        ni.append(n - 1 if n > 0 else nvn_now + n)
                    else:
                        ni.append(None)
                faces.append((vi, ti, ni))
                if with_meta:
                    face_states.append(tuple(state))
            elif with_meta:
                s = line.strip()
                if not s:
                    continue
                kw = s.split(None, 1)[0]
                if kw == "mtllib":
                    mtllibs.append(s)
                elif kw == "o":
                    state[0] = s
                elif kw == "g":
                    state[1] = s
                elif kw == "usemtl":
                    state[2] = s
                elif kw == "s":
                    state[3] = s
    if with_meta:
        return verts, vts, vns, faces, {"mtllibs": mtllibs, "face_states": face_states}
    return verts, vts, vns, faces


def load_obj_vt(path):
    """读 OBJ 的 v / vt / f 三类行，返回 (verts, vts, faces)。

    verts=[(x,y,z)...]（0-based 列表，按出现顺序）；vts=[(u,v)...]；
    faces=[(vi, ti)]，vi/ti 均为 **1-based 正索引**（负索引在读该行时按当前元素数归一，见
    R38-F45；事后再归一已拿不到当时的 nv/nvt），ti 缺 vt 的位置为 None。
    统一委托 load_obj_vtn，保持历史 1-based 契约不变。
    """
    verts, vts, _vns, faces0 = load_obj_vtn(path)
    faces = [([vi + 1 for vi in fv], [ti + 1 if ti is not None else None for ti in ft])
             for fv, ft, _fn in faces0]
    return verts, vts, faces


def load_obj_vn(path):
    """读 OBJ 的 vn 与逐面角法线索引（0-based；缺法线为 None）。

    与 load_obj_vt 的 faces 一一对应（同为每条 f 行一项），供只改 UV 的写出链路
    保留源顶点法线；统一委托 load_obj_vtn。
    """
    _verts, _vts, vns, faces0 = load_obj_vtn(path)
    return vns, [list(fn) for _fv, _ft, fn in faces0]


def load_obj_uv_tri(path):
    """读 OBJ 的 v / vt / f 并扇形三角化，返回 (verts, vts, faces)。

    唯一三角化 UV 解析入口：verts=[(x,y,z)...]、vts=[(u,v)...]、faces=[(vs, ts)]；
    vs / ts 均为 **1-based 正索引**，无 vt 的角在 ts 中为 None。负索引在读取该 f 行时
    按当时的 v/vt 数归一（见 load_obj_vt / R38-F45），多边形按 (v0, vk, vk+1) 展开，
    少于 3 角的 f 行跳过。
    """
    verts, vts, faces = load_obj_vt(path)
    tris = []
    for fv, ft in faces:
        if len(fv) < 3:
            continue
        if len(fv) == 3:
            tris.append((fv, ft))
            continue
        for k in range(1, len(fv) - 1):
            tris.append(([fv[0], fv[k], fv[k + 1]], [ft[0], ft[k], ft[k + 1]]))
    return verts, vts, tris


def components(nv: int, edges):
    """顶点连通块 id（并查集）。返回 (ids: int32 数组, 块数)。

    碎块诊断用：生成 OBJ 未焊时这个数就是 obj_peek 的连通块数。
    2026-11-29 锐评 R9-F3：defect_export 与 anim_defect_export 曾逐字复制 22 行，收敛到这里。
    2026-12-14：本体改委托 `core.topo.components`（并查集唯一实现）；**id 编号口径必须
    自己重映射**——`core.topo` 按壳体积降序编号，本函数历史口径是「逐顶点 find，首次出现
    即编号」= 按壳内最小顶点下标升序。直接返回会让所有 ids 整片变（读数、JSON 都变）。
    """
    import numpy as np

    from core.topo import components as _topo_components

    if nv <= 0:
        return np.empty(0, dtype=np.int32), 0
    labels, sizes = _topo_components(nv, edges)
    first = np.full(len(sizes), nv, dtype=np.int64)
    np.minimum.at(first, labels.astype(np.int64), np.arange(nv, dtype=np.int64))
    order = np.argsort(first, kind="stable")
    remap = np.empty(len(sizes), dtype=np.int32)
    remap[order] = np.arange(len(sizes), dtype=np.int32)
    return remap[labels], int(len(sizes))


def to_gltf(w):
    """Blender Z-up 世界坐标 → glTF 口径：(x, y, z) → (x, z, -y)。

    读数与 viewer 都按 Y-up 存，凡写进 defect JSON 的位置数组一律走这里（别手抄一遍置换）。
    """
    return w[:, [0, 2, 1]] * [1.0, 1.0, -1.0]


def stitch(rest, tris=None):
    """逐件静息快照 → 全局索引空间（顶点/边/三角拼接 + Z-up→Y-up）。

    `rest` = `{name: (co Nx3, edges Mx2)}`（riglib.sample_world 的输出）。
    返回 names/voff/eoff/nv/ne/pos/edges/owner/height；给了 `tris` 就再带拼接好的全局三角。
    坐标一律转成 glTF 口径：引擎和 defect_viewer 读的都是 Y-up。
    2026-12-01：defect_export 与 anim_defect_export 此前各写一遍同款 20 行。
    """
    import numpy as np

    names = list(rest.keys())
    voff, eoff = {}, {}
    nv = ne = 0
    for n in names:
        w, ev = rest[n]
        voff[n] = nv
        nv += len(w)
        eoff[n] = ne
        ne += len(ev)
    owner = np.empty(nv, dtype=np.int64)
    pos = np.empty((nv, 3))
    edges_g = np.empty((ne, 2), dtype=np.int64)
    lo = np.array([1e9] * 3)
    hi = np.array([-1e9] * 3)
    for k, n in enumerate(names):
        w, ev = rest[n]
        owner[voff[n]:voff[n] + len(w)] = k
        pos[voff[n]:voff[n] + len(w)] = to_gltf(w)
        edges_g[eoff[n]:eoff[n] + len(ev)] = ev + voff[n]
        lo = np.minimum(lo, w.min(axis=0))
        hi = np.maximum(hi, w.max(axis=0))
    out = {
        "names": names, "voff": voff, "eoff": eoff, "nv": nv, "ne": ne,
        "pos": pos, "edges": edges_g, "owner": owner,
        "height": float(hi[2] - lo[2]),   # Blender 场景 Z 向上，身高取 Z 跨度
    }
    if tris is not None:
        g = [t + voff[n] for n, t in ((n, tris.get(n)) for n in names) if t is not None]
        out["tris"] = np.concatenate(g) if g else np.empty((0, 3), dtype=np.int64)
    return out

def weld_remap(xs, ys, zs):
    """焊接模拟的量化重映射：0.1mm 网格量化坐标 → {1-based 顶点号: 合并后代表顶点号}。

    R17-F5（R16-F6 的正确收敛物）：obj_peek 与 part_peek 的 qmap/remap 段逐字重复；
    `components()` 是边列表并查集，与「按量化键合并重复坐标」不是一件事，别混用。
    两消费方拿到 remap 后各自重建面拓扑（消费形态不同，不强并）。
    量化键单源 weld_key（2026-12-02 P2 收口，round(x,4) 不再逐处硬写）。
    """
    return _weld_index(xs, ys, zs)[0]


def _weld_index(xs, ys, zs):
    return weld_vertices(zip(xs, ys, zs), one_based=True)


def weld_vertices(vertices, *, one_based):
    """Map every vertex to its first quantized match, preserving input numbering."""
    representatives = {}
    if one_based:
        remap = {i: representatives.setdefault(weld_key(*coords), i)
                 for i, coords in enumerate(vertices, 1)}
    else:
        remap = [representatives.setdefault(weld_key(*coords), i)
                 for i, coords in enumerate(vertices)]
    return remap, len(representatives)


def load_probe_obj(path, zup=True):
    """Blender 探针的正索引 OBJ 输入，输出零起始面号，可选 Y-up 转 Z-up。"""
    vs, fs = [], []
    with open(path, "r", encoding="utf-8", errors="ignore") as f:
        for line in f:
            if line.startswith("v "):
                p = line.split()
                vs.append((float(p[1]), float(p[2]), float(p[3])))
            elif line.startswith("f "):
                fs.append([int(t.split("/")[0]) - 1 for t in line.split()[1:]])
    if zup:                                # OBJ 是 Y-up，转到 Z-up 才立得正
        vs = [(x, -z, y) for (x, y, z) in vs]
    return vs, fs


def load_obj_tri(path):
    """读 OBJ 的 v/f 行并三角化：→ (V float64 (N,3), F int64 (M,3))。

    收敛 `dojo_render.load_obj` 与 `xatlas_pack` 的逐字解析：一个面扇三角化，
    索引按 OBJ 1-based 转 0-based；v 忽略第 4 维 w，f 只取 `/` 前顶点号。
    """
    import numpy as np
    vs, fs = [], []
    with open(path, encoding="utf-8", errors="ignore") as fh:
        for line in fh:
            if line.startswith("v "):
                vs.append([float(x) for x in line.split()[1:4]])
            elif line.startswith("f "):
                idx = [int(t.split("/")[0]) - 1 for t in line.split()[1:]]
                for k in range(1, len(idx) - 1):
                    fs.append([idx[0], idx[k], idx[k + 1]])
    return np.asarray(vs, float), np.asarray(fs, np.int64)


def load_glb_largest_geometry(path):
    """用 trimesh 读 GLB，返回面数最多的 geometry（三处脚本共用同一选件口径）。"""
    import trimesh
    scene = trimesh.load(path, process=False)
    return max(list(scene.geometry.values()), key=lambda x: len(x.faces))

