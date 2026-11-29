# AI生成
"""glb_uv_peek.py — GLB 侧 UV/贴图检查（uv_peek 的 GLB 分身, 2026-11-29）.

用法: python _rigcheck/glb_uv_peek.py x.glb
背景: 四边面智能UV路线与三角面拆件路线的最终交付件都是 GLB，uv_peek 只吃 OBJ 文本；
两条路线做差异化对比时需要同一口径的读数。指标与判读阈值沿用 uv_peek，另加：
- uv_islands: UV 连通岛数（>200 → 不做岛选/反投, AGENTS 岛数闸门）
- texel 密度: px/m 中位数 + p10/p90（离散度大 = 拉伸不均, 贴图糊/过密并存）
- textures: 张数 × 尺寸 → 总 texel（显存/加载成本, 103 张 vs 4 张的直观读数）

纯 Python 无依赖 (json + struct 直读 GLB), 与 uv_peek 判读口径一致。
"""
import sys, os, json, struct, math

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import glbchunk  # noqa: E402  （容器解析唯一实现，R9-F5）
import rigcheck_util  # noqa: E402  （sys.path 已含本目录：UTF-8 stdio 兜底）

rigcheck_util.ensure_utf8_stdio()


def load_glb(path):
    """容器解析已收敛到 glbchunk（R9-F5）。保持原来的 SystemExit 失败语义。"""
    try:
        return glbchunk.load(path)
    except (OSError, ValueError) as e:
        raise SystemExit(f"不是 GLB: {path}（{e}）")


_COMP = {5120: "b", 5121: "B", 5123: "H", 5125: "I", 5126: "f"}
_NCOMP = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4}


def acc(js, binb, i):
    a = js["accessors"][i]
    bv = js["bufferViews"][a["bufferView"]]
    arr = array_type(a["componentType"])
    start = bv.get("byteOffset", 0) + a.get("byteOffset", 0)
    n = _NCOMP[a["type"]]
    arr.frombytes(binb[start:start + a["count"] * n * arr.itemsize])
    return arr


def array_type(ct):
    import array
    return array.array(_COMP[ct])


def main(path, json_out=None):
    js, binb = load_glb(path)
    imgs = []
    for im in js.get("images", []):
        # 尺寸从 texture 的 mimeType 拿不到, 用 name 里的提示或默认 1024;
        # 真尺寸需解 PNG/JPG 头——值得做, texel 密度要用
        imgs.append(im)

    # 解贴图真尺寸: GLB images 是 bufferView 里的 PNG/JPG, 抠头
    tex_sizes = {}
    for ti, t in enumerate(js.get("textures", [])):
        src = t.get("source")
        if src is None:
            continue
        im = js["images"][src]
        bv = js["bufferViews"][im.get("bufferView", 0)]
        start = bv.get("byteOffset", 0)
        blob = binb[start:start + bv.get("byteLength", 0)]
        w, h = None, None
        if blob[:8] == b"\x89PNG\r\n\x1a\n":
            w, h = struct.unpack_from(">II", blob, 16)
        elif blob[:3] == b"\xff\xd8\xff":
            # JPEG: 扫 SOF0/2
            i = 2
            while i < len(blob) - 9:
                if blob[i] != 0xFF:
                    i += 1
                    continue
                m = blob[i + 1]
                if m in (0xC0, 0xC1, 0xC2):
                    h, w = struct.unpack_from(">HH", blob, i + 7)
                    break
                seg = struct.unpack_from(">H", blob, i + 2)[0]
                i += max(seg, 2)  # seg<2 的畸形流也要前进, 否则死循环
        tex_sizes[ti] = (w or 0, h or 0)

    # 材质 → 贴图尺寸映射 (用 baseColorTexture 当代表)
    mat_tex = {}
    for mi, m in enumerate(js.get("materials", [])):
        pbr = m.get("pbrMetallicRoughness", {})
        bt = pbr.get("baseColorTexture")
        mat_tex[mi] = tex_sizes.get(bt.get("index"), (0, 0)) if bt else (0, 0)

    # 岛定义: uv 顶点 = (位置, UV坐标) 都相同; 三角形三个角点相连 → 面邻接的并查集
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

    uv_area_sum = 0.0
    dens = []  # px/m
    n_tri = 0
    n_vt = 0
    degenerate = 0
    used_mats = set()
    uvid = {}          # (poskey, uvkey) -> uv 顶点序号
    tris_uvids = []    # 每三角形 3 个 uvid (面邻接连通性用)
    tri_px_area = {}   # uvid -> 该三角形贴图像素面积 (岛级密度用)
    tri_world = {}     # uvid -> 该三角形世界面积
    tri_center = {}    # uvid -> 三角形世界重心 (定位会糊岛用)

    # 节点世界矩阵 (拆件 mesh 各带变换, 同世界位置才算同位置)
    def node_mat(node):
        import math as _m
        m = node.get("matrix")
        if m:
            return [m[0], m[4], m[8], m[12], m[1], m[5], m[9], m[13], m[2], m[6], m[10], m[14], m[3], m[7], m[11], m[15]]
        s = node.get("scale", [1, 1, 1])
        r = node.get("rotation", [0, 0, 0, 1])
        t = node.get("translation", [0, 0, 0])
        q = r
        R = [
            1 - 2 * (q[1] ** 2 + q[2] ** 2), 2 * (q[0] * q[1] - q[2] * q[3]), 2 * (q[0] * q[2] + q[1] * q[3]),
            2 * (q[0] * q[1] + q[2] * q[3]), 1 - 2 * (q[0] ** 2 + q[2] ** 2), 2 * (q[1] * q[2] - q[0] * q[3]),
            2 * (q[0] * q[2] - q[1] * q[3]), 2 * (q[1] * q[2] + q[0] * q[3]), 1 - 2 * (q[0] ** 2 + q[1] ** 2),
        ]
        return [R[0] * s[0], R[1] * s[1], R[2] * s[2], t[0],
                R[3] * s[0], R[4] * s[1], R[5] * s[2], t[1],
                R[6] * s[0], R[7] * s[1], R[8] * s[2], t[2],
                0, 0, 0, 1]

    def mat_mul(a, b):
        return [sum(a[i * 4 + k] * b[k * 4 + j] for k in range(4)) for i in range(4) for j in range(4)]

    world_mats = {}

    def collect(ni, pm):
        nd = js["nodes"][ni]
        wm = mat_mul(pm, node_mat(nd))
        world_mats[ni] = wm
        for c in nd.get("children", []):
            collect(c, wm)

    scenes = js.get("scenes", [{"nodes": [js.get("scene", 0)]}])
    for sc in scenes:
        for r in sc.get("nodes", []):
            collect(r, [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1])

    def xform(wm, p):
        return (wm[0] * p[0] + wm[1] * p[1] + wm[2] * p[2] + wm[3],
                wm[4] * p[0] + wm[5] * p[1] + wm[6] * p[2] + wm[7],
                wm[8] * p[0] + wm[9] * p[1] + wm[10] * p[2] + wm[11])

    mesh_nodes = {nd["mesh"]: ni for ni, nd in enumerate(js.get("nodes", [])) if "mesh" in nd}
    for mesh_idx, p in enumerate(js.get("meshes", [])):
        for pr in p.get("primitives", []):
            attrs = pr.get("attributes", {})
            if "TEXCOORD_0" not in attrs or "POSITION" not in attrs:
                continue
            uv = acc(js, binb, attrs["TEXCOORD_0"])
            pos = acc(js, binb, attrs["POSITION"])
            wm = world_mats.get(mesh_nodes.get(mesh_idx, -1))
            n = len(uv) // 2
            n_vt += n
            used_mats.add(pr.get("material", -1))
            wmm = world_mats.get(mesh_nodes.get(mesh_idx, -1))
            idx = pr.get("indices")
            tri = []
            tris = []
            if idx is not None:
                ia = acc(js, binb, idx)
                tris = [(ia[k], ia[k + 1], ia[k + 2]) for k in range(0, len(ia), 3)]
            else:
                tris = [(k, k + 1, k + 2) for k in range(0, n, 3)]
            tw, th = mat_tex.get(pr.get("material", -1), (0, 0))
            # 角点 → uv 顶点 id (位置+UV 相同 = 同一 uv 顶点); 变换后世界位置参与
            def uvv(k):
                p = (pos[3 * k], pos[3 * k + 1], pos[3 * k + 2])
                if wmm:
                    p = xform(wmm, p)
                key = ((round(p[0], 5), round(p[1], 5), round(p[2], 5)),
                       (round(uv[2 * k], 5), round(uv[2 * k + 1], 5)))
                i = uvid.setdefault(key, len(uvid))
                parent.setdefault(i, i)
                return i
            for a, b, c in tris:
                u0, v0 = uv[2 * a], uv[2 * a + 1]
                u1, v1 = uv[2 * b], uv[2 * b + 1]
                u2, v2 = uv[2 * c], uv[2 * c + 1]
                # UV 空间面积
                uva = abs((u1 - u0) * (v2 - v0) - (u2 - v0) * (v1 - v0)) / 2
                # 3D 空间面积
                p0 = (pos[3 * a], pos[3 * a + 1], pos[3 * a + 2])
                p1 = (pos[3 * b], pos[3 * b + 1], pos[3 * b + 2])
                p2 = (pos[3 * c], pos[3 * c + 1], pos[3 * c + 2])
                e1 = (p1[0] - p0[0], p1[1] - p0[1], p1[2] - p0[2])
                e2 = (p2[0] - p0[0], p2[1] - p0[1], p2[2] - p0[2])
                cx = e1[1] * e2[2] - e1[2] * e2[1]
                cy = e1[2] * e2[0] - e1[0] * e2[2]
                cz = e1[0] * e2[1] - e1[1] * e2[0]
                p3a = math.sqrt(cx * cx + cy * cy + cz * cz) / 2
                if uva > 0 and p3a > 1e-12 and tw and th:
                    dens.append(math.sqrt(uva * tw * th / p3a))
                    tri_px_area[uvv(a)] = tri_px_area.get(uvv(a), 0.0) + uva * tw * th
                    tri_world[uvv(a)] = tri_world.get(uvv(a), 0.0) + p3a
                    ctr = ((p0[0] + p1[0] + p2[0]) / 3, (p0[1] + p1[1] + p2[1]) / 3, (p0[2] + p1[2] + p2[2]) / 3)
                    if wmm:
                        ctr = xform(wmm, ctr)
                    tri_center[uvv(a)] = ctr
                uv_area_sum += uva
                if uva <= 0:
                    degenerate += 1
                n_tri += 1
                # 三角形把三个 uv 顶点连成一体 (面邻接连通性)
                ia, ib, ic = uvv(a), uvv(b), uvv(c)
                union(ia, ib)
                union(ib, ic)
                union(ia, ic)

    islands = sum(1 for k in parent if find(k) == k)

    # 岛级密度: 把 uvid 名下的像素/世界面积按岛根归组, 找「会糊」的低密度岛
    isl_px, isl_world, isl_ctr, isl_sz = {}, {}, {}, {}
    for u, px in tri_px_area.items():
        r = find(u)
        isl_px[r] = isl_px.get(r, 0.0) + px
        isl_world[r] = isl_world.get(r, 0.0) + tri_world.get(u, 0.0)
        c = tri_center.get(u)
        if c:
            x0, y0, z0 = isl_ctr.get(r, (0.0, 0.0, 0.0))
            isl_ctr[r] = (x0 + c[0] * px, y0 + c[1] * px, z0 + c[2] * px)  # 面积加权累加
            isl_sz[r] = isl_sz.get(r, 0.0) + px
    isl_rows = []
    for r, px in isl_px.items():
        w = isl_world.get(r, 0.0)
        if w > 1e-9:
            tot = isl_sz.get(r, 1.0)
            c = isl_ctr.get(r, (0, 0, 0))
            # 像素面积加权重心 (旧版跑动平均偏向末三角形, x/z 精度不可信)
            isl_rows.append((math.sqrt(px / w), (c[0] / tot, c[1] / tot, c[2] / tot)))
    isl_dens = sorted(d for d, _ in isl_rows)  # px/m (面积开根)

    dens.sort()

    def pct(p):
        return dens[min(int(len(dens) * p), len(dens) - 1)] if dens else 0

    total_texels = sum(w * h for w, h in tex_sizes.values())
    tex_desc = "×".join("%dx%d" % (w, h) for w, h in sorted(set(tex_sizes.values()))) if tex_sizes else "无"

    print("glb_uv_peek:", os.path.basename(path))
    print(f"  vt={n_vt} (uv-tri={n_tri})")
    print(f"  uv_islands={islands}   (>200 → 禁岛选/反投, AGENTS 岛数闸门)")
    if dens:
        print(f"  texel_density px/m: median={pct(0.5):.0f}  p10={pct(0.1):.0f}  p90={pct(0.9):.0f}"
              f"  (p90/p10={pct(0.9) / max(pct(0.1), 1):.1f}x → >3x = 拉伸不均)")
    else:
        print("  texel_density: 无贴图可算")
    if isl_dens:
        n = len(isl_dens)
        iden = lambda p: isl_dens[min(int(n * p), n - 1)]
        print(f"  岛级密度 ({n} 带贴图岛): median={iden(0.5):.0f}  p10={iden(0.1):.0f}  p90={iden(0.9):.0f}  worst={isl_dens[0]:.0f}")
        print(f"    密度分档: <500px/m({sum(1 for d in isl_dens if d < 500)}岛 会糊)  "
              f"500-2000({sum(1 for d in isl_dens if 500 <= d < 2000)})  "
              f">2000({sum(1 for d in isl_dens if d >= 2000)})")
        worst5 = sorted(isl_rows)[:5]
        for d, c in worst5:
            print(f"    会糊岛: {d:.0f} px/m @ 世界坐标 ≈({c[0]:+.2f}, {c[1]:+.2f}, {c[2]:+.2f}) m")
    print(f"  uv_area_sum={uv_area_sum:.2f}  degenerate_tri={degenerate}")
    print(f"  materials={len(used_mats)}  textures={len(tex_sizes)} ({tex_desc})"
          f"  total_texels={total_texels / 1e6:.1f}M")
    print(f"  images={len(imgs)}")
    # 材质数分档：每材质一张 baseColor → N 材质 ≈ N draw call。单图集才是引擎友好形态。
    nm = len(used_mats)
    if nm > 50:
        mat_note = f"⚠️ {nm} 材质 ≈ {nm} draw call → 严重碎片化, 引擎侧吃力 (单图集目标)"
    elif nm > 20:
        mat_note = f"⚠️ {nm} 材质 ≈ {nm} draw call → 偏高, 考虑合图集"
    elif nm > 1:
        mat_note = f"{nm} 材质 = {nm} draw call, 可接受"
    else:
        mat_note = "单材质 ✓"
    print(f"  材质数分档: {mat_note}")

    if n_vt == 0:
        verdict = "零 UV → 禁止进贴图阶段 (uv_peek 同口径)"
    elif islands > rigcheck_util.UV_ISLAND_GATE:
        verdict = "岛数超标 → 只可结构型平涂, 禁采样型取色 (602 实测)"
    elif dens and pct(0.9) / max(pct(0.1), 1) > 3:
        verdict = "PASS 但 texel 密度离散大 → 局部会糊/过密, 交付可, 反投不可"
    else:
        verdict = "PASS"
    print(f"  判读: {verdict}")

    # 142/E1c：--json 落盘（字段名=本脚本变量名，viewer F6 贴图UV页只读此 JSON 不现算）。
    # stdout 输出与判读口径一字不动，JSON 是同一批数的镜像。
    if json_out:
        def _p(p):
            return round(pct(p), 1) if dens else None
        rep = {
            "file": os.path.basename(path),
            "vt": n_vt, "uv_tri": n_tri, "uv_islands": islands,
            "texel_density_px_per_m": {"median": _p(0.5), "p10": _p(0.1), "p90": _p(0.9),
                                       "spread_x": round(pct(0.9) / max(pct(0.1), 1), 1) if dens else None},
            "island_density": ({"n": len(isl_dens), "worst": round(isl_dens[0], 1) if isl_dens else None,
                                "blurred_lt500": sum(1 for d_ in isl_dens if d_ < 500)}
                               if isl_dens else None),
            "worst_islands_world": [{"px_per_m": round(d_, 1),
                                     "center_xyz_m": [round(c, 3) for c in ctr]}
                                    for d_, ctr in sorted(isl_rows)[:5]],
            "uv_area_sum": round(uv_area_sum, 4), "degenerate_tri": degenerate,
            "materials": len(used_mats), "textures": len(tex_sizes),
            "tex_desc": tex_desc, "total_texels": total_texels, "images": len(imgs),
            "mat_note": mat_note, "verdict": verdict,
        }
        os.makedirs(os.path.dirname(os.path.abspath(json_out)), exist_ok=True)
        with open(json_out, "w", encoding="utf-8") as f:
            json.dump(rep, f, ensure_ascii=False, indent=1)
        print(f"json → {json_out}")


if __name__ == "__main__":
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
        sys.exit(1)
    main(args[0], json_out=jout)
