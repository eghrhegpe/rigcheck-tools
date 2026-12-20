"""OBJ 读取、焊接映射与网格坐标转换。NumPy 仅在需要数组运算时加载。"""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass, field
import os
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory


MESH_SNAPSHOT_VERSION = 1


@contextmanager
def mesh_source_snapshot(path):
    # Read the original once; give all path-only parsers a private stable copy.
    def stamp(stream):
        st = os.fstat(stream.fileno())
        return st.st_size, st.st_mtime_ns, st.st_ctime_ns

    source = Path(path)
    with TemporaryDirectory(prefix="rigcheck-mesh-") as folder:
        copy = Path(folder) / source.name
        with source.open("rb") as src, copy.open("xb") as dst:
            before = stamp(src)
            shutil.copyfileobj(src, dst, length=1 << 20)
            if stamp(src) != before or dst.tell() != before[0]:
                raise OSError("读取网格时文件有变化，无法确认完整来源")
        yield copy


WELD_TOL_DIGITS = 4            # 0.1mm 网格量化：round(coord, 4)（米制下即 0.1mm）


@dataclass(frozen=True)
class ObjFaceState:
    """OBJ 逐面生效的原始指令行：对象 / 分组 / 材质 / 平滑组。"""
    o: str | None = None
    g: str | None = None
    usemtl: str | None = None
    s: str | None = None

    @property
    def is_empty(self) -> bool:
        return self.o is None and self.g is None and self.usemtl is None and self.s is None


@dataclass(frozen=True)
class ObjMetadata:
    """OBJ 非几何元数据：mtllib 行与逐面状态。"""
    mtllibs: tuple[str, ...] = ()
    face_states: tuple[ObjFaceState, ...] = ()

    def __post_init__(self):
        object.__setattr__(self, "mtllibs", tuple(self.mtllibs))
        states = tuple(self.face_states)
        for st in states:
            if not isinstance(st, ObjFaceState):
                raise TypeError("face_states 项必须为 ObjFaceState")
        object.__setattr__(self, "face_states", states)

    @property
    def has_content(self) -> bool:
        return bool(self.mtllibs or any(not st.is_empty for st in self.face_states))


@dataclass(frozen=True)
class ObjAttributes:
    """只改 UV 时可完整带回的 OBJ 属性值对象。

    - normals 为空时 face_normals 必须为空；否则 face_normals 与面一一对应，
      每项为逐面角 0-based vn 索引（None=该角无法线），且每面必须全有或全无。
    - metadata.face_states 若非空，面数必须与 face_normals 一致。
    """
    normals: tuple[tuple[float, float, float], ...] = ()
    face_normals: tuple[tuple[int | None, ...], ...] = ()
    metadata: ObjMetadata = field(default_factory=ObjMetadata)

    def __post_init__(self):
        normals = tuple(tuple(float(x) for x in row) for row in self.normals)
        if normals and not self.face_normals:
            raise ValueError("normals 与 face_normals 必须同时提供或同时省略")
        rows = []
        for fi, row in enumerate(self.face_normals):
            clean = []
            for x in row:
                if x is None:
                    clean.append(None)
                    continue
                if isinstance(x, bool):
                    raise ValueError("面角法线索引必须为非负整数或 None: face %d" % fi)
                try:
                    ix = int(x)
                except (TypeError, ValueError):
                    raise ValueError("面角法线索引必须为非负整数或 None: face %d" % fi)
                if ix != x or ix < 0:
                    raise ValueError("面角法线索引必须为非负整数或 None: face %d" % fi)
                clean.append(ix)
            present = [x is not None for x in clean]
            if any(present) and not all(present):
                raise ValueError("每面法线必须全有或全无: face %d" % fi)
            rows.append(tuple(clean))
        face_normals = tuple(rows)
        if not normals and face_normals:
            raise ValueError("normals 与 face_normals 必须同时提供或同时省略")
        if normals and face_normals:
            n_normals = len(normals)
            for fi, row in enumerate(face_normals):
                if any(x is not None and x >= n_normals for x in row):
                    raise ValueError("面角法线索引越界: face %d" % fi)
        if not isinstance(self.metadata, ObjMetadata):
            raise TypeError("metadata 必须为 ObjMetadata")
        if (face_normals and self.metadata.face_states
                and len(face_normals) != len(self.metadata.face_states)):
            raise ValueError("face_normals 与 metadata.face_states 面数不一致")
        object.__setattr__(self, "normals", normals)
        object.__setattr__(self, "face_normals", face_normals)

    @property
    def has_normals(self) -> bool:
        return bool(self.normals)

    @property
    def has_metadata(self) -> bool:
        return self.metadata.has_content

    @property
    def is_empty(self) -> bool:
        return not self.has_normals and not self.has_metadata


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

    返回 (verts, vts, vns, faces)；with_meta=True 时追加 ObjMetadata：
      - verts=[(x,y,z)...]、vts=[(u,v)...]、vns=[(nx,ny,nz)...] 按出现顺序；
      - faces=[(vi, ti, ni)]，三组索引均为 **0-based**，缺 vt/vn 的槽位为 None；
        负索引在读到该 f 行时按当前元素数归一（OBJ 语义）；
      - meta.mtllibs 为原始 mtllib 行；meta.face_states 与 faces 一一对应。
    """
    return _load_obj_vtn(path, with_meta=with_meta)


class ObjUVIndexError(ValueError):
    """A geometry or UV corner index cannot be resolved in projection mode."""

    def __init__(self, path, line, kind, token):
        self.path = str(path)
        self.line = line
        self.kind = kind
        self.token = token
        super().__init__(f"{path}:{line}: {kind} index {token!r} is invalid")


class _ProjectionIndices:
    def __init__(self, path):
        self.path = path
        self.forward = []

    def parse(self, token, kind, count, line):
        try:
            index = int(token)
        except ValueError:
            raise ObjUVIndexError(self.path, line, kind, token) from None
        if index == 0 or index < -count:
            raise ObjUVIndexError(self.path, line, kind, token)
        if index > count:
            self.forward.append((line, kind, token, index))
        return index - 1 if index > 0 else count + index

    def validate_forward(self, nv, nvt):
        for line, kind, token, index in self.forward:
            if index > (nv if kind == "v" else nvt):
                raise ObjUVIndexError(self.path, line, kind, token)


def _load_obj_vtn(path, with_meta=False, *, projection=False, uv_only=False):
    indices = _ProjectionIndices(path) if projection else None
    read_normals = not (projection or uv_only)
    verts, vts, vns, faces = [], [], [], []
    mtllibs = []
    face_states = [] if with_meta else None
    state_o = state_g = state_usemtl = state_s = None
    with open(path, "r", encoding="utf-8", errors="ignore") as f:
        for line_no, line in enumerate(f, 1):
            if not uv_only and line.startswith("v "):
                p = line.split()
                verts.append((float(p[1]), float(p[2]), float(p[3])))
            elif line.startswith("vt "):
                p = line.split()
                vts.append((float(p[1]), float(p[2])))
            elif read_normals and line.startswith("vn "):
                p = line.split()
                vns.append((float(p[1]), float(p[2]), float(p[3])))
            elif line.startswith("f "):
                nv_now, nvt_now, nvn_now = len(verts), len(vts), len(vns)
                vi, ti, ni = [], [], []
                for tok in line.split()[1:]:
                    parts = tok.split("/")
                    if not uv_only:
                        if indices is None:
                            v = int(parts[0])
                            vi.append(v - 1 if v > 0 else nv_now + v)
                        else:
                            vi.append(indices.parse(parts[0], "v", nv_now, line_no))
                    if len(parts) > 1 and parts[1]:
                        if indices is None:
                            t = int(parts[1])
                            ti.append(t - 1 if t > 0 else nvt_now + t)
                        else:
                            ti.append(indices.parse(parts[1], "vt", nvt_now, line_no))
                    else:
                        ti.append(None)
                    if read_normals and len(parts) > 2 and parts[2]:
                        n = int(parts[2])
                        ni.append(n - 1 if n > 0 else nvn_now + n)
                    elif not uv_only:
                        ni.append(None)
                faces.append((vi, ti, ni))
                if with_meta:
                    face_states.append(ObjFaceState(state_o, state_g, state_usemtl, state_s))
            elif with_meta:
                s = line.strip()
                if not s:
                    continue
                kw = s.split(None, 1)[0]
                if kw == "mtllib":
                    mtllibs.append(s)
                elif kw == "o":
                    state_o = s
                elif kw == "g":
                    state_g = s
                elif kw == "usemtl":
                    state_usemtl = s
                elif kw == "s":
                    state_s = s
    if indices is not None:
        indices.validate_forward(len(verts), len(vts))
    if with_meta:
        meta = ObjMetadata(tuple(mtllibs), tuple(face_states))
        return verts, vts, vns, faces, meta
    return verts, vts, vns, faces


def load_obj_vt_polygons(path):
    """Read UV-only polygons without interpreting vertex or normal data.

    Indices are 0-based; omitted vt corners are ignored as in the atlas matcher.
    Keep polygon order and resolve relative UV indices against the face line.
    """
    _, vts, _, faces = _load_obj_vtn(path, uv_only=True)
    polygons = []
    for _, ft, _ in faces:
        polygon = [i for i in ft if i is not None]
        if len(polygon) >= 3:
            polygons.append(polygon)
    return vts, polygons


def load_obj_vt(path):
    """读 OBJ 的 v / vt / f 三类行，返回 (verts, vts, faces)。

    verts=[(x,y,z)...]（0-based 列表，按出现顺序）；vts=[(u,v)...]；
    faces=[(vi, ti)]，vi/ti 均为 **1-based 正索引**（负索引在读该行时按当前元素数归一，见
    R38-F45；事后再归一已拿不到当时的 nv/nvt），ti 缺 vt 的位置为 None。
    统一委托 load_obj_vtn，保持历史 1-based 契约不变。
    """
    return _load_obj_vt(path)


def _load_obj_vt(path, *, projection=False):
    verts, vts, _vns, faces0 = _load_obj_vtn(path, projection=projection)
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


def _is_cyclic_rotation(a, b):
    """a/b 顶点序列是否仅循环旋转（允许 UV 修复旋转面角起点，拒绝绕向翻转）。"""
    if len(a) != len(b) or sorted(a) != sorted(b):
        return False
    if not a:
        return True
    doubled = list(a) + list(a)
    n = len(a)
    return any(doubled[k:k + n] == list(b) for k in range(n))


def align_obj_attributes(src_path, V_src, F_src, V_out, F_out):
    """按面角把源 OBJ 属性对齐到输出；无法安全对应时返回 None。

    前置条件：几何逐点不变、面数不变、逐面顶点序列仅循环旋转（拒绝绕向翻转）。
    满足时返回不可变 ObjAttributes：源法线每面须全有或全无（同面重复顶点法线冲突即拒绝），
    源元数据按面序携带；某类属性不可靠时该类丢弃，两类都无可信属性则返回 None。
    """
    import numpy as np

    _verts, _vts, vns, faces0, meta = load_obj_vtn(src_path, with_meta=True)
    if len(faces0) != len(F_src) or len(F_out) != len(F_src):
        return None
    V_src = np.asarray(V_src, float); V_out = np.asarray(V_out, float)
    if V_src.shape != V_out.shape or not np.allclose(V_src, V_out, atol=1e-9):
        return None
    pairs = []
    for fi in range(len(F_out)):
        fsv = [int(v) for v in F_src[fi]]
        fov = [int(v) for v in F_out[fi]]
        if not _is_cyclic_rotation(fsv, fov):
            return None
        pairs.append((fsv, fov, faces0[fi][2]))

    normals = ()
    face_normals = ()
    if vns:
        normals_ok = True
        any_valid = False
        rows = []
        for fsv, fov, src_row in pairs:
            present = [n is not None for n in src_row]
            if any(present) and not all(present):
                normals_ok = False
                break
            if not any(present):
                rows.append(tuple([None] * len(fov)))
                continue
            mp = {}
            for v, n in zip(fsv, src_row):
                n = int(n)
                if v in mp and mp[v] != n:
                    normals_ok = False
                    break
                mp[v] = n
            if not normals_ok:
                break
            row = tuple(mp.get(v) for v in fov)
            if any(n is None for n in row):
                normals_ok = False
                break
            any_valid = True
            rows.append(row)
        if normals_ok and any_valid:
            normals = tuple(tuple(float(x) for x in vn) for vn in vns)
            face_normals = tuple(rows)

    attrs = ObjAttributes(
        normals=normals,
        face_normals=face_normals,
        metadata=meta if meta.has_content else ObjMetadata(),
    )
    return None if attrs.is_empty else attrs


def align_obj_normals(src_path, V_src, F_src, V_out, F_out):
    """兼容入口：只返回旧格式 (VN ndarray, FN list[-1/索引])，实现委托 align_obj_attributes。"""
    import numpy as np

    attrs = align_obj_attributes(src_path, V_src, F_src, V_out, F_out)
    if attrs is None or not attrs.has_normals:
        return None, None
    fn = [[(-1 if n is None else int(n)) for n in row] for row in attrs.face_normals]
    return np.asarray(attrs.normals, float), fn


def load_obj_uv_tri(path, *, projection=False):
    """读 OBJ 的 v / vt / f 并扇形三角化，返回 (verts, vts, faces)。

    唯一三角化 UV 解析入口：verts=[(x,y,z)...]、vts=[(u,v)...]、faces=[(vs, ts)]；
    vs / ts 均为 **1-based 正索引**，无 vt 的角在 ts 中为 None。负索引在读取该 f 行时
    按当时的 v/vt 数归一（见 load_obj_vt / R38-F45），多边形按 (v0, vk, vk+1) 展开，
    少于 3 角的 f 行跳过。
    projection=True 用于 UV 投影：不读法线，严格校验 v/vt 索引，仍允许合法正向引用。
    """
    verts, vts, faces = _load_obj_vt(path, projection=projection)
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

