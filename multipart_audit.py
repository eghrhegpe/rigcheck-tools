# AI生成
"""multipart_audit.py — 原生多部件 GLB 的「逐件 UV/贴图 + L0 结构」聚合探针（2026-12-04）.

用法:
    python _rigcheck/multipart_audit.py x.glb|x.obj [--json 读数.json]
    python _rigcheck/run.py multipart x.glb|x.obj [--out 读数.json]

背景：S3.6 的 partmap 预测的是「白模能拆成几件」，服务对象是整模白模；Tripo 生成端
`Generate in Parts` 出来的 `tripo_part_N` 是**既成事实**，每件自带 UV + 贴图，预测体系
在它的定义域外（docs/119/139/701）。本工具不预测拆分，只回答既成部件的两个可机器判问题：

1. **L0 能不能被引擎加载**：glTF 结构自洽（版本/chunk/accessor 越界/索引越界/材质贴图
   引用/场景节点引用）。不是 Khronos 全量 validator 的替代品——只做「引用闭合 + 边界」
   这一层，shader / extension / KHR 语义不查。
2. **逐件贴图资产是否好用**：每件有没有 UV、几岛、用的什么材质、baseColor 尺寸、
   是不是 2 的幂、外链没外链、小到 32² 的件有几件。draw call 按 primitive 数出。

**为什么直接读 GLB 不转 OBJ**：OBJ 只存几何 + UV，`glb_to_obj.py` 还显式
`export_materials=False`（docs/750）——103 件各自的材料/贴图/PBR 槽正好是本工具要判的对象，
转一道 OBJ 等于先把证据扔了。GLB 侧容器与 accessor 已收敛在 `glbchunk`（R9-F5/R16-F7），
贴图尺寸复用的 `glb_uv_peek.image_size`，PBR 槽位复用的 `glb_texture_peek.PBR_SLOTS`，这里不重写。

**别混的三件事**（沿用 glb_uv_peek 三问）：
- 岛数 200 闸只管「能不能本地采样取色」，不评价逐件贴图好坏；逐件的岛数只是事实读数；
- 本工具出的是**结构/成本**判词，观感密度（会糊岛/px·m）仍归 `glb_uv_peek`；
- `verdict_code` 不是 S3 闸门，不写进 asset.json，不自动改交付状态。

退出码：0 = L0 结构无 ERROR（即便成本判词是 DRAWCALL_BAD）；1 = L0 有 ERROR；2 = 用法错误。

REV 变更史：
- 2026-12-04a 首版：L0 引用闭合 + 逐件 UV/贴图读数。
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import struct  # noqa: E402

import glbchunk  # noqa: E402  容器/accessor 唯一实现
import rigcheck_util  # noqa: E402
from glb_uv_peek import image_size  # noqa: E402  JPEG SOF / PNG IHDR 唯一实现
from glb_texture_peek import PBR_SLOTS, _slot_at  # noqa: E402  PBR 槽位唯一清单
from uv_peek import uv_island_labels  # noqa: E402  OBJ 岛数口径唯一实现

rigcheck_util.ensure_utf8_stdio()

REV = "2026-12-04a"
TINY_TEX_SIDE = 128  # docs/701：莲 103 件中 55 件 32²、88 件 ≤128² —— 逐件像素预算红线
FLAG_ORDER = ("L0_ERROR", "EXTERNAL_TEX", "MISSING_TEX_FILE", "NON_POT", "DRAWCALL_BAD",
              "DRAWCALL_WARN", "TINY_TEX", "NO_UV", "NO_TEX")

# OBJ/MTL 的贴图键 → 语义槽（与 glTF 槽名不同，别混；map_Ns 是 specular 不是 normal）
OBJ_SLOTS = {"map_Kd": "baseColor", "map_Bump": "normal", "map_Ns": "specular",
             "map_Pr": "roughness", "map_Pm": "metallic", "map_refl": "reflection",
             "map_d": "alpha"}


def _issue(severity: str, code: str, where: str, msg: str) -> dict:
    return {"severity": severity, "code": code, "where": where, "msg": msg}


def _valid_idx(value, count: int) -> bool:
    return isinstance(value, int) and 0 <= value < count


def _rows(js: dict, binb: bytes, idx) -> list:
    """accessor → 行列表；坏文件读不出来就给空表（L0 issue 已在 check_structure 里报）。"""
    if not _valid_idx(idx, len(js.get("accessors", []))):
        return []
    try:
        return glbchunk.read_accessor(js, binb, idx) or []
    except (KeyError, IndexError, TypeError, ValueError, struct.error):
        return []


def check_structure(js: dict, binb: bytes) -> list:
    """L0 引用闭合检查（不查 KHR 扩展语义）。问题按 (severity, code, where) 稳定排序。"""
    issues = []
    add = issues.append
    asset = js.get("asset") or {}
    if str(asset.get("version") or "") != "2.0":
        add(_issue("ERROR", "ASSET_VERSION", "asset.version",
                   f"期望 2.0，实际 {asset.get('version')!r}"))

    bvs = js.get("bufferViews", [])
    accs = js.get("accessors", [])
    meshes = js.get("meshes", [])
    nodes = js.get("nodes", [])
    mats = js.get("materials", [])
    texs = js.get("textures", [])
    imgs = js.get("images", [])

    for i, bv in enumerate(bvs):
        off, ln = bv.get("byteOffset", 0), bv.get("byteLength", 0)
        if not isinstance(off, int) or not isinstance(ln, int) or off < 0 or ln <= 0:
            add(_issue("ERROR", "BUFFERVIEW_RANGE", f"bufferViews[{i}]", f"非法 offset/length: {off}/{ln}"))
        elif off + ln > len(binb):
            add(_issue("ERROR", "BUFFERVIEW_OOR", f"bufferViews[{i}]",
                       f"offset+length={off + ln} 超出 BIN 长度 {len(binb)}"))

    for i, a in enumerate(accs):
        w = f"accessors[{i}]"
        ct, ty, cnt = a.get("componentType"), a.get("type"), a.get("count", 0)
        if ct not in glbchunk.COMPONENT_FORMAT or ty not in glbchunk.NUM_COMPONENTS:
            add(_issue("ERROR", "ACCESSOR_FORMAT", w, f"非法 componentType/type: {ct}/{ty}"))
            continue
        if not isinstance(cnt, int) or cnt <= 0:
            add(_issue("ERROR", "ACCESSOR_COUNT", w, f"非法 count: {cnt}"))
            continue
        if "sparse" in a:
            add(_issue("WARN", "SPARSE_ACCESSOR", w, "sparse accessor 本探针读不到，逐件读数会缺该属性"))
        if "bufferView" not in a:
            add(_issue("ERROR", "ACCESSOR_NO_BUFFER", w, "缺 bufferView（非 sparse）"))
            continue
        bi = a["bufferView"]
        if not _valid_idx(bi, len(bvs)):
            add(_issue("ERROR", "ACCESSOR_VIEW_OOR", w, f"bufferView={bi} 越界"))
            continue
        bv = bvs[bi]
        csize = glbchunk.COMPONENT_FORMAT[ct][1]
        ncomp = glbchunk.NUM_COMPONENTS[ty]
        stride = bv.get("byteStride") or csize * ncomp
        need = bv.get("byteOffset", 0) + a.get("byteOffset", 0) + stride * (cnt - 1) + csize * ncomp
        if need > bv.get("byteOffset", 0) + bv.get("byteLength", 0):
            add(_issue("ERROR", "ACCESSOR_OOR", w,
                       f"count={cnt} stride={stride} 超 bufferView {bv.get('byteLength')} 字节"))

    # primitive 引用：POSITION / 其它 attribute / indices / material，mode 4 下索引必须是三角形
    for mi, mesh in enumerate(meshes):
        prs = mesh.get("primitives", [])
        if not prs:
            add(_issue("ERROR", "MESH_EMPTY", f"meshes[{mi}]", "无 primitive"))
        for pi, pr in enumerate(prs):
            w = f"meshes[{mi}].primitives[{pi}]"
            mode = pr.get("mode", 4)
            if mode != 4:
                add(_issue("WARN", "NON_TRI_MODE", w, f"mode={mode} 非 TRIANGLES，逐件三角数按 0 计"))
            attrs = pr.get("attributes", {})
            if "POSITION" not in attrs:
                add(_issue("ERROR", "NO_POSITION", w, "缺 POSITION attribute"))
            for name, ai in attrs.items():
                if not _valid_idx(ai, len(accs)):
                    add(_issue("ERROR", "ATTRIBUTE_OOR", w + "." + name, f"accessor={ai} 越界"))
            ii = pr.get("indices")
            if ii is not None:
                if not _valid_idx(ii, len(accs)):
                    add(_issue("ERROR", "INDICES_OOR", w, f"accessor={ii} 越界"))
                else:
                    ia = accs[ii]
                    if ia.get("type") != "SCALAR":
                        add(_issue("ERROR", "INDICES_TYPE", w, f"indices 类型 {ia.get('type')} 非 SCALAR"))
                    elif mode == 4 and ia.get("count", 0) % 3:
                        add(_issue("ERROR", "INDICES_NOT_TRI", w, f"indices count={ia['count']} 非 3 的倍数"))
                    elif "sparse" not in ia and "POSITION" in attrs and _valid_idx(attrs["POSITION"], len(accs)):
                        rows = _rows(js, binb, ii)
                        nv = accs[attrs["POSITION"]].get("count", 0)
                        if rows and max(r[0] for r in rows) >= nv:
                            add(_issue("ERROR", "INDEX_GE_VERTS", w, "索引最大值 ≥ POSITION 顶点数"))
            mat = pr.get("material")
            if mat is not None and not _valid_idx(mat, len(mats)):
                add(_issue("ERROR", "MATERIAL_OOR", w, f"material={mat} 越界"))

    for ni, nd in enumerate(nodes):
        if "mesh" in nd and not _valid_idx(nd["mesh"], len(meshes)):
            add(_issue("ERROR", "NODE_MESH_OOR", f"nodes[{ni}]", f"mesh={nd['mesh']} 越界"))
        if "skin" in nd and not _valid_idx(nd["skin"], len(js.get("skins", []))):
            add(_issue("ERROR", "NODE_SKIN_OOR", f"nodes[{ni}]", f"skin={nd['skin']} 越界"))
        for ci in nd.get("children", []):
            if not _valid_idx(ci, len(nodes)):
                add(_issue("ERROR", "NODE_CHILD_OOR", f"nodes[{ni}]", f"children={ci} 越界"))

    for ti, t in enumerate(texs):
        if "source" not in t or not _valid_idx(t["source"], len(imgs)):
            add(_issue("ERROR", "TEXTURE_SOURCE_OOR", f"textures[{ti}]", f"source={t.get('source')} 越界"))
        if "sampler" in t and not _valid_idx(t["sampler"], len(js.get("samplers", []))):
            add(_issue("ERROR", "TEXTURE_SAMPLER_OOR", f"textures[{ti}]", "sampler 越界"))
    for ii, im in enumerate(imgs):
        if "bufferView" in im:
            if not _valid_idx(im["bufferView"], len(bvs)):
                add(_issue("ERROR", "IMAGE_VIEW_OOR", f"images[{ii}]", "bufferView 越界"))
        elif not im.get("uri"):
            add(_issue("ERROR", "IMAGE_NO_SOURCE", f"images[{ii}]", "既无 bufferView 也无 uri"))
        else:
            add(_issue("WARN", "EXTERNAL_IMAGE", f"images[{ii}]", "外链贴图不在 GLB 内，尺寸读不到"))
    for mi, m in enumerate(mats):
        # 循环变量别叫 path：check_structure 没有同名参数，但 probe_multipart/probe_obj 有，
        # 统一改名防「同名遮蔽输入路径」（2026-12-04 summary.file 被写成槽路径的根因）。
        for slot, slot_path, _desc in PBR_SLOTS:
            ref = _slot_at(m, slot_path)
            if ref is not None and not _valid_idx(ref.get("index"), len(texs)):
                add(_issue("ERROR", "MATERIAL_TEX_OOR", f"materials[{mi}].{slot}",
                           f"texture index={ref.get('index')} 越界"))
    for si, sc in enumerate(js.get("scenes", [])):
        for ni in sc.get("nodes", []):
            if not _valid_idx(ni, len(nodes)):
                add(_issue("ERROR", "SCENE_NODE_OOR", f"scenes[{si}]", f"node={ni} 越界"))

    order = {"ERROR": 0, "WARN": 1}
    return sorted(issues, key=lambda x: (order[x["severity"]], x["code"], x["where"]))


def _world_key(wm, p):
    if wm is None:
        return (round(p[0], 5), round(p[1], 5), round(p[2], 5))
    return (round(wm[0] * p[0] + wm[1] * p[1] + wm[2] * p[2] + wm[3], 5),
            round(wm[4] * p[0] + wm[5] * p[1] + wm[6] * p[2] + wm[7], 5),
            round(wm[8] * p[0] + wm[9] * p[1] + wm[10] * p[2] + wm[11], 5))


def _uv_islands(wm, pos, uv, tris) -> int:
    """逐 primitive 的 UV 岛数：角点键=(世界位置, UV)，面邻接并查集（与 glb_uv_peek 同口径）。

    glb_uv_peek 把这段逻辑嵌在 main 里（还与密度/uvmap 耦合），这里只取「岛数」这一读数，
    不复制密度计算；口径保持一致：round(..., 5) + 世界矩阵。
    """
    parent = {}

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a, b):
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[ra] = rb

    def corner(k):
        key = (_world_key(wm, (pos[3 * k], pos[3 * k + 1], pos[3 * k + 2])),
               (round(uv[2 * k], 5), round(uv[2 * k + 1], 5)))
        i = corner.index_of.setdefault(key, len(corner.index_of))
        parent.setdefault(i, i)
        return i

    corner.index_of = {}
    for a, b, c in tris:
        if max(a, b, c) * 2 + 1 >= len(uv) or max(a, b, c) * 3 + 2 >= len(pos):
            continue
        ia, ib, ic = corner(a), corner(b), corner(c)
        union(ia, ib)
        union(ia, ic)
    return len({find(i) for i in parent})


def probe_multipart(path: str) -> dict:
    """不打印、不写盘，产出逐件 + L0 聚合读数（供 CLI / run.py / 测试共用）。"""
    out = {"rev": REV, "file": rigcheck_util.repo_rel(str(path))}
    try:
        js, binb, file_len = glbchunk.parse_strict(str(path))
    except (OSError, ValueError) as e:
        iss = [_issue("ERROR", "GLB_HEADER", "header", str(e))]
        out.update({"bytes": 0, "l0": {"ok": False, "n_errors": 1, "n_warnings": 0, "issues": iss},
                    "parts": [], "summary": {}, "codes": ["L0_ERROR"], "verdict_code": "L0_ERROR"})
        return out

    issues = check_structure(js, binb)
    out["bytes"] = file_len
    out["l0"] = {
        "ok": not any(i["severity"] == "ERROR" for i in issues),
        "n_errors": sum(i["severity"] == "ERROR" for i in issues),
        "n_warnings": sum(i["severity"] == "WARN" for i in issues),
        "issues": issues,
    }

    # 贴图尺寸缓存：复用 glb_uv_peek.image_size，不重复解 PNG/JPEG 头
    tex_info = []   # texture index -> {w,h,pot,external,image}
    img_blob = {}
    for im in js.get("images", []):
        bi = im.get("bufferView")
        if bi is None:
            img_blob[id(im)] = None
        else:
            bv = js["bufferViews"][bi]
            off = bv.get("byteOffset", 0)
            img_blob[id(im)] = binb[off:off + bv.get("byteLength", 0)]
    for t in js.get("textures", []):
        im = js.get("images", [])[t["source"]] if _valid_idx(t.get("source"), len(js.get("images", []))) else None
        blob = img_blob.get(id(im)) if im is not None else None
        w, h = image_size(blob) if blob is not None else (0, 0)
        tex_info.append({"w": w, "h": h,
                         "pot": (w > 0 and h > 0 and (w & (w - 1)) == 0 and (h & (h - 1)) == 0) or None,
                         "external": blob is None})

    wms = glbchunk.node_world_matrices(js)
    mesh_node = {}
    for ni, nd in enumerate(js.get("nodes", [])):
        if "mesh" in nd:
            mesh_node.setdefault(nd["mesh"], ni)
    mats = js.get("materials", [])

    parts = []
    for ni, nd in enumerate(js.get("nodes", [])):
        if "mesh" not in nd or not _valid_idx(nd["mesh"], len(js.get("meshes", []))):
            continue
        mi = nd["mesh"]
        wm = wms.get(ni)
        for pi, pr in enumerate(js.get("meshes", [])[mi].get("primitives", [])):
            mode = pr.get("mode", 4)
            attrs = pr.get("attributes", {})
            pos_rows = _rows(js, binb, attrs.get("POSITION"))
            pos = [x for row in pos_rows for x in row]
            ti = pr.get("indices")
            if _valid_idx(ti, len(js.get("accessors", []))) and "sparse" not in js["accessors"][ti]:
                idx_rows = _rows(js, binb, ti)
            else:
                idx_rows = []
            idx = [r[0] for r in idx_rows]
            if mode == 4:
                tris = [(idx[k], idx[k + 1], idx[k + 2]) for k in range(0, len(idx) - 2, 3)] if idx else [
                    (k, k + 1, k + 2) for k in range(0, len(pos) // 3 - 2, 3)]
            else:
                tris = []
            uv_layers = sorted(k for k in attrs if k.startswith("TEXCOORD_"))
            uv = [x for row in _rows(js, binb, attrs.get("TEXCOORD_0")) for x in row]
            islands = _uv_islands(wm, pos, uv, tris) if uv and pos and tris else 0

            mat_i = pr.get("material")
            mat = mats[mat_i] if _valid_idx(mat_i, len(mats)) else {}
            slots = {}
            used_tex = set()
            for slot, slot_path, _desc in PBR_SLOTS:
                ref = _slot_at(mat, slot_path)
                if ref is None:
                    continue
                tix = ref.get("index")
                info = tex_info[tix] if _valid_idx(tix, len(tex_info)) else {"w": 0, "h": 0, "pot": None, "external": True}
                slots[slot] = {"w": info["w"], "h": info["h"], "pot": info["pot"], "external": info["external"]}
                if _valid_idx(tix, len(tex_info)):
                    used_tex.add(tix)
            base = slots.get("baseColor")
            flags = []
            if "TEXCOORD_0" not in attrs:
                flags.append("NO_UV")
            if not base:
                flags.append("NO_TEX")
            if any(s["external"] for s in slots.values()):
                flags.append("EXTERNAL_TEX")
            if any(s["pot"] is False for s in slots.values()):
                flags.append("NON_POT")
            if base and base["external"] is False and max(base["w"], base["h"]) <= TINY_TEX_SIDE:
                flags.append("TINY_TEX")
            parts.append({
                "part": len(parts), "name": nd.get("name") or js["meshes"][mi].get("name", f"mesh{mi}"),
                "node": ni, "mesh": mi, "primitive": pi,
                "verts": len(pos) // 3, "tris": len(tris), "uv_layers": uv_layers,
                "islands": islands, "material": mat_i,
                "material_name": mat.get("name", ""), "slots": slots,
                "texels": sum(tex_info[t]["w"] * tex_info[t]["h"] for t in used_tex
                              if not tex_info[t]["external"]), "flags": flags,
            })

    mats_used = sorted({p["material"] for p in parts if p["material"] is not None})
    sizes = sorted({(p["w"], p["h"]) for s in parts for p in s["slots"].values()
                    if not p["external"] and p["w"] > 0})
    total_texels = sum(w * h for w, h in sizes)
    summary = {
        # rev/file 冗余进 summary：读侧（viewer_serve._multipart_for）只取 summary 组装
        # 前端块，不必为拿版本信息去读顶层——读数独立可溯源（docs/738 判据版本随读数固化同款）。
        "rev": REV, "file": rigcheck_util.repo_rel(str(path)),
        "n_parts": len(parts),
        "n_materials_used": len(mats_used),
        "n_primitives": len(parts),
        "n_drawcalls": len(parts),
        "n_uv_parts": sum("NO_UV" not in p["flags"] for p in parts),
        "n_tex_parts": sum("NO_TEX" not in p["flags"] for p in parts),
        "n_islands": sum(p["islands"] for p in parts),
        "n_verts": sum(p["verts"] for p in parts),
        "n_tris": sum(p["tris"] for p in parts),
        "n_tiny_tex": sum("TINY_TEX" in p["flags"] for p in parts),
        "n_non_pot": sum("NON_POT" in p["flags"] for p in parts),
        "n_external_tex": sum("EXTERNAL_TEX" in p["flags"] for p in parts),
        "unique_tex_sizes": [{"w": w, "h": h} for w, h in sizes],
        "total_texels": total_texels,
        "vram_mb": round(total_texels * 4 / 1024 / 1024, 1),
    }
    codes = []
    if not out["l0"]["ok"]:
        codes.append("L0_ERROR")
    if summary["n_external_tex"]:
        codes.append("EXTERNAL_TEX")
    if summary["n_non_pot"]:
        codes.append("NON_POT")
    if summary["n_drawcalls"] > rigcheck_util.UV_DRAWCALL_BAD:
        codes.append("DRAWCALL_BAD")
    elif summary["n_drawcalls"] > rigcheck_util.UV_DRAWCALL_WARN:
        codes.append("DRAWCALL_WARN")
    if summary["n_tiny_tex"]:
        codes.append("TINY_TEX")
    if any("NO_UV" in p["flags"] for p in parts):
        codes.append("NO_UV")
    if any("NO_TEX" in p["flags"] for p in parts):
        codes.append("NO_TEX")
    out.update({"parts": parts, "summary": summary, "codes": codes,
                "verdict_code": next((c for c in FLAG_ORDER if c in codes), "PASS")})
    return out


def probe_obj(path: str) -> dict:
    """OBJ/MTL 侧同款逐件读数（原生拆件常见形态：103 个 `o` + 1 张图集）。

    L0 在 OBJ 上换成「索引范围 + mtllib/贴图文件闭合」；逐件岛数复用 `uv_peek.uv_island_labels`
    （OBJ 岛数单源），不另写并查集。MTL 的 `map_Ns` 是 specular、`map_Bump` 才是 normal，别按 glTF 槽猜。
    """
    out = {"rev": REV, "file": rigcheck_util.repo_rel(str(path)), "format": "obj"}
    issues = []
    add = issues.append
    d = os.path.dirname(os.path.abspath(path))
    mtllib = None
    vt = []
    n_v = 0
    objects = []
    cur = None
    cur_mat = None

    def norm(i, n):
        return i if i > 0 else n + i + 1

    with open(path, "r", encoding="utf-8", errors="replace") as f:
        for line in f:
            p = line.split()
            if not p:
                continue
            key = p[0]
            if key == "v":
                n_v += 1
            elif key == "vt":
                if len(p) >= 3:
                    vt.append((float(p[1]), float(p[2])))
            elif key == "mtllib":
                mtllib = p[1] if len(p) > 1 else None
            elif key == "usemtl":
                cur_mat = " ".join(p[1:])
            elif key == "o":
                cur = {"name": " ".join(p[1:]) or f"object{len(objects)}",
                       "faces_v": [], "faces_vt": [], "mats": set()}
                objects.append(cur)
            elif key == "f":
                if cur is None:
                    cur = {"name": "(unnamed)", "faces_v": [], "faces_vt": [], "mats": set()}
                    objects.append(cur)
                fv, fvt = [], []
                for token in p[1:]:
                    c = token.split("/")
                    try:
                        iv = norm(int(c[0]), n_v)
                    except (ValueError, IndexError):
                        continue
                    if not 1 <= iv <= n_v:
                        add(_issue("ERROR", "FACE_V_OOR", cur["name"], f"面索引 v={c[0]} 越界"))
                        continue
                    fv.append(iv)
                    it = None
                    if len(c) > 1 and c[1]:
                        try:
                            it = norm(int(c[1]), len(vt))
                        except ValueError:
                            it = None
                        if it is not None and not 1 <= it <= len(vt):
                            add(_issue("ERROR", "FACE_VT_OOR", cur["name"], f"面索引 vt={c[1]} 越界"))
                            it = None
                    fvt.append(it)
                if len(fv) >= 3:
                    cur["faces_v"].append(fv)
                    cur["faces_vt"].append(fvt)
                    if cur_mat:
                        cur["mats"].add(cur_mat)

    # MTL → 贴图文件；键是 OBJ/MTL 语义，不是 glTF 的 PBR 槽
    mat_tex = {}
    used_imgs = set()
    if mtllib:
        mp = os.path.join(d, mtllib.replace("\\", os.sep))
        if not os.path.isfile(mp):
            add(_issue("ERROR", "MTL_MISSING", "mtllib", f"找不到 {mtllib}"))
        else:
            mname = None
            with open(mp, "r", encoding="utf-8", errors="replace") as f:
                for line in f:
                    p = line.split()
                    if not p:
                        continue
                    if p[0] == "newmtl":
                        mname = " ".join(p[1:])
                        mat_tex[mname] = {}
                    elif p[0] in OBJ_SLOTS and mname is not None:
                        toks = p[1:]
                        while toks and toks[0].startswith("-"):
                            toks = toks[2:]          # 跳选项与其参数（如 -bm 1.0）
                        if toks:
                            mat_tex[mname][OBJ_SLOTS[p[0]]] = toks[0]
    else:
        add(_issue("WARN", "NO_MTL", "obj", "无 mtllib，逐件贴图槽不可判"))
    if not vt:
        add(_issue("WARN", "NO_UV", "obj", "vt=0，逐件 UV 不可判"))
    if not objects:
        add(_issue("ERROR", "NO_OBJECT", "obj", "OBJ 无有效面"))

    tex_meta = {}   # filename -> {w,h,pot,ok}
    for names in mat_tex.values():
        for slot, fn in names.items():
            if fn in tex_meta:
                continue
            fp = os.path.join(d, fn.replace("\\", os.sep))
            if not os.path.isfile(fp):
                tex_meta[fn] = {"w": 0, "h": 0, "pot": None, "ok": False}
                add(_issue("ERROR", "TEXTURE_MISSING", f"mtl.{slot}", f"找不到贴图 {fn}"))
            else:
                with open(fp, "rb") as fh:
                    w, h = image_size(fh.read())
                tex_meta[fn] = {"w": w, "h": h,
                                "pot": (w > 0 and h > 0 and (w & (w - 1)) == 0 and (h & (h - 1)) == 0) or None,
                                "ok": True}
                used_imgs.add(fn)
    order = {"ERROR": 0, "WARN": 1}
    issues.sort(key=lambda x: (order[x["severity"]], x["code"], x["where"]))
    out["l0"] = {"ok": not any(i["severity"] == "ERROR" for i in issues),
                 "n_errors": sum(i["severity"] == "ERROR" for i in issues),
                 "n_warnings": sum(i["severity"] == "WARN" for i in issues),
                 "issues": issues}

    parts = []
    for obj in objects:
        fv, fvt = obj["faces_v"], obj["faces_vt"]
        islands = uv_island_labels(fv, fvt, vt, n_v)[1] if vt and fv else 0
        mats = sorted(obj["mats"])
        slots = {}
        part_files = set()
        for mn in mats:
            for slot, fn in mat_tex.get(mn, {}).items():
                meta = tex_meta[fn]
                part_files.add(fn)
                slots[slot] = {"w": meta["w"], "h": meta["h"], "pot": meta["pot"], "file": fn, "ok": meta["ok"]}
        flags = []
        used_v = {v for face in fv for v in face}
        if not any(i is not None for face in fvt for i in face):
            flags.append("NO_UV")
        if "baseColor" not in slots:
            flags.append("NO_TEX")
        if any(not s["ok"] for s in slots.values()):
            flags.append("MISSING_TEX_FILE")
        if any(s["pot"] is False for s in slots.values()):
            flags.append("NON_POT")
        base = slots.get("baseColor")
        if base and base["ok"] and max(base["w"], base["h"]) <= TINY_TEX_SIDE:
            flags.append("TINY_TEX")
        parts.append({
            "part": len(parts), "name": obj["name"], "node": None, "mesh": None, "primitive": None,
            "verts": len(used_v), "tris": sum(len(face) - 2 for face in fv),
            "uv_layers": ["TEXCOORD_0"] if any(i is not None for face in fvt for i in face) else [],
            "islands": islands, "material": ",".join(mats) or None, "material_name": ",".join(mats),
            "slots": slots, "texels": sum(tex_meta[fn]["w"] * tex_meta[fn]["h"] for fn in part_files
                                           if tex_meta[fn]["ok"]),
            "flags": flags,
        })

    sizes = sorted({(tex_meta[fn]["w"], tex_meta[fn]["h"]) for fn in used_imgs})
    total_texels = sum(w * h for w, h in sizes)
    summary = {
        "rev": REV, "file": rigcheck_util.repo_rel(str(path)),   # 同 GLB 路：summary 自带版本溯源
        "n_parts": len(parts),
        "n_materials_used": len({m for p in parts for m in p["material_name"].split(",") if m}),
        "n_primitives": len(parts),
        "n_drawcalls": sum(max(1, len(p["material_name"].split(","))) if p["material_name"] else 1
                           for p in parts),
        "n_uv_parts": sum("NO_UV" not in p["flags"] for p in parts),
        "n_tex_parts": sum("NO_TEX" not in p["flags"] for p in parts),
        "n_islands": sum(p["islands"] for p in parts),
        "n_verts": sum(p["verts"] for p in parts),
        "n_tris": sum(p["tris"] for p in parts),
        "n_tiny_tex": sum("TINY_TEX" in p["flags"] for p in parts),
        "n_non_pot": sum("NON_POT" in p["flags"] for p in parts),
        "n_external_tex": sum("MISSING_TEX_FILE" in p["flags"] for p in parts),
        "unique_tex_sizes": [{"w": w, "h": h} for w, h in sizes],
        "total_texels": total_texels,
        "vram_mb": round(total_texels * 4 / 1024 / 1024, 1),
    }
    codes = []
    if not out["l0"]["ok"]:
        codes.append("L0_ERROR")
    if summary["n_external_tex"]:
        codes.append("MISSING_TEX_FILE")
    if summary["n_non_pot"]:
        codes.append("NON_POT")
    if summary["n_drawcalls"] > rigcheck_util.UV_DRAWCALL_BAD:
        codes.append("DRAWCALL_BAD")
    elif summary["n_drawcalls"] > rigcheck_util.UV_DRAWCALL_WARN:
        codes.append("DRAWCALL_WARN")
    if summary["n_tiny_tex"]:
        codes.append("TINY_TEX")
    if any("NO_UV" in p["flags"] for p in parts):
        codes.append("NO_UV")
    if any("NO_TEX" in p["flags"] for p in parts):
        codes.append("NO_TEX")
    out.update({"parts": parts, "summary": summary, "codes": codes,
                "verdict_code": next((c for c in FLAG_ORDER if c in codes), "PASS")})
    return out


def main(argv=None) -> int:
    args = sys.argv[1:] if argv is None else list(argv)
    if len(args) not in (1, 3) or args[0] in ("-h", "--help"):
        print("用法: multipart_audit.py x.glb|x.obj [--json 读数.json]", file=sys.stderr)
        return 2
    path = Path(args[0])
    json_out = Path(args[2]) if len(args) == 3 and args[1] == "--json" else None
    if len(args) == 3 and json_out is None:
        print("用法: multipart_audit.py x.glb|x.obj [--json 读数.json]", file=sys.stderr)
        return 2
    if not path.is_file():
        print(f"用法错误：找不到 {path}", file=sys.stderr)
        return 2
    if path.suffix.lower() not in (".glb", ".obj"):
        print(f"用法错误：只读 .glb / .obj，收到 {path.name}", file=sys.stderr)
        return 2
    r = probe_obj(str(path)) if path.suffix.lower() == ".obj" else probe_multipart(str(path))
    if json_out:
        json_out.parent.mkdir(parents=True, exist_ok=True)
        rigcheck_util.write_json(json_out, r)
        s = r["summary"]
        print(f"== 多部件逐件审计 {r['file']} (rev {REV}) ==")
        print(f"  L0: {'OK' if r['l0']['ok'] else 'ERROR'}  errors={r['l0']['n_errors']} warnings={r['l0']['n_warnings']}")
        if s:
            print(f"  parts={s['n_parts']}  drawcalls={s['n_drawcalls']}  材质={s['n_materials_used']}"
                  f"  有UV={s['n_uv_parts']}  有贴图={s['n_tex_parts']}")
            ext_label = "缺贴图件" if r.get("format") == "obj" else "外链"
            print(f"  UV岛合计={s['n_islands']}  小贴图≤{TINY_TEX_SIDE}²={s['n_tiny_tex']}"
                  f"  非POT={s['n_non_pot']}  {ext_label}={s['n_external_tex']}  显存≈{s['vram_mb']}MB")
        print(f"  判词: {r['verdict_code']}  码: {r['codes']}")
        print(f"  → 读数 {json_out}")
    else:
        print(json.dumps(r, ensure_ascii=False, indent=2))
    return 1 if not r["l0"]["ok"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
