"""头部分件：把 head 拆成「脸/头壳」与「发」，并清掉混进来的外件（腕端复制片）。

为什么要按贴图分类而不是按几何：这个件的头发与头皮在发际线处焊成一个壳（主壳 F8292），
几何上没有分界可切；但基色贴图里发色与肤色是两类颜色，按面采样就能分开。

流程：
  1. 按面连通块拆壳 → 到其它对象表面 p50 距离 < `--foreign-mm` 的壳判为「外件」（腕端复制片），单独成对象，不删；
  2. 主壳逐面取 UV 质心 → 采基色贴图 → Otsu 二值（暗=发、亮=肤）→ 邻接多数平滑 → 连通块取主块；
  3. 输出：face（皮肤/头壳）、hair（发）、foreign_*（外件），并报三者的面数/包围盒/面积。

用法：
  blender -b head_hc_real2.blend --python head_split.py -- --probe
  blender -b head_hc_real2.blend --python head_split.py -- --out new.blend --report r.json
"""
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import bpy
import json
import os
import sys
import argparse
import numpy as np
import bmesh

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

FOREIGN_MM = 5.0     # 到其它对象表面 p50 < 5 mm → 判为外件复制片
OTSU_BINS = 128


def otsu(v):
    """一维 Otsu：返回使类间方差最大的阈值。"""
    v = np.asarray(v, dtype=float)
    hist, edges = np.histogram(v, bins=OTSU_BINS)
    centers = (edges[:-1] + edges[1:]) / 2
    w = hist.astype(float)
    tot = w.sum()
    if tot == 0:
        return float(np.median(v))
    p = w / tot
    omega = np.cumsum(p)
    mu = np.cumsum(p * centers)
    mu_t = mu[-1]
    denom = omega * (1 - omega)
    denom[denom == 0] = 1e-9
    sigma_b = (mu_t * omega - mu) ** 2 / denom
    return float(centers[int(np.argmax(sigma_b))])


def face_shells(me):
    """按面连通块分壳，返回 [[face_index,...], ...]（按面数降序）。"""
    bm = bmesh.new()
    bm.from_mesh(me)
    bm.faces.ensure_lookup_table()
    seen, shells = set(), []
    for f in bm.faces:
        if f.index in seen:
            continue
        stack, comp = [f], []
        seen.add(f.index)
        while stack:
            g = stack.pop()
            comp.append(g.index)
            for e in g.edges:
                for h in e.link_faces:
                    if h.index not in seen:
                        seen.add(h.index)
                        stack.append(h)
        shells.append(comp)
    bm.free()
    shells.sort(key=len, reverse=True)
    return shells


def shell_points(me, mw, faces):
    vi = set()
    for fi in faces:
        vi.update(me.polygons[fi].vertices)
    return np.array([(mw @ me.vertices[i].co)[:] for i in sorted(vi)])


def nearest_other(obj, P):
    """P 到场景里其它网格对象表面的最近距离中位数（mm）与最近的对象名。"""
    from mathutils import kdtree
    best = (None, 1e9)
    for ob in bpy.data.objects:
        if ob is None or ob.type != "MESH" or ob.name == obj.name or len(ob.data.polygons) == 0:
            continue
        Q = np.array([(ob.matrix_world @ v.co)[:] for v in ob.data.vertices])
        if len(Q) == 0:
            continue
        kd = kdtree.KDTree(len(Q))
        for i, q in enumerate(Q):
            kd.insert(q, i)
        kd.balance()
        d = np.median([kd.find(tuple(p))[2] for p in P]) * 1000.0
        if d < best[1]:
            best = (ob.name, d)
    return best


def load_image(obj):
    """取对象材质上的基色贴图（找不到就返回 None）。"""
    for m in obj.data.materials:
        if m is None or not m.use_nodes:
            continue
        for n in m.node_tree.nodes:
            if n.type == "TEX_IMAGE" and n.image is not None:
                return n.image
    return None


def image_array(img):
    w, h = img.size
    buf = np.empty(w * h * 4, dtype=np.float32)
    img.pixels.foreach_get(buf)
    return buf.reshape(h, w, 4)[::-1, :, :3]   # 翻成「行=从上到下」，丢掉 alpha


def sample_faces(me, uvname, arr, faces):
    """逐面多点采样（质心 + 各角到质心的中点）→ (亮度, RGB)。

    单点采样会踩岛边 padding：烘焙时岛外会被邻近岛的颜色填充，质心正好落在边上的面
    就读到别人的颜色（第一版头发上出现米色斑就是这个）。多点取**逐通道中位数**。
    """
    h, w, _ = arr.shape
    uvl = me.uv_layers[uvname].data
    L = np.full(len(faces), np.nan)
    RGB = np.zeros((len(faces), 3))
    for k, fi in enumerate(faces):
        poly = me.polygons[fi]
        uvs = [tuple(uvl[li].uv) for li in poly.loop_indices]
        cu = sum(u for u, _ in uvs) / len(uvs)
        cv = sum(v for _, v in uvs) / len(uvs)
        pts = [(cu, cv)] + [((cu + u) / 2, (cv + v) / 2) for u, v in uvs]
        cols = []
        for u, v in pts:
            if not (0.0 <= u <= 1.0 and 0.0 <= v <= 1.0):
                continue
            px = min(w - 1, max(0, int(u * w)))
            py = min(h - 1, max(0, int((1.0 - v) * h)))
            cols.append(arr[py, px])
        if not cols:
            continue
        med = np.median(np.array(cols), axis=0)
        RGB[k] = med
        L[k] = 0.299 * med[0] + 0.587 * med[1] + 0.114 * med[2]
    return L, RGB


def smooth_labels(me, faces, lab, iters=2):
    """按面邻接多数平滑分类，压掉贴图杂色造成的孤立噪点。"""
    idx = {fi: k for k, fi in enumerate(faces)}
    nbr = {fi: [] for fi in faces}
    for fi in faces:
        for e in me.polygons[fi].edge_keys:
            pass
    # edge_keys 不含相邻面，改用顶点→面表
    v2f = {}
    for fi in faces:
        for vi in me.polygons[fi].vertices:
            v2f.setdefault(vi, []).append(fi)
    for fi in faces:
        s = set()
        for vi in me.polygons[fi].vertices:
            for g in v2f.get(vi, []):
                if g != fi:
                    s.add(g)
        nbr[fi] = list(s)
    for _ in range(iters):
        new = lab.copy()
        for k, fi in enumerate(faces):
            if lab[k] < 0:
                continue
            ns = [lab[idx[g]] for g in nbr[fi] if g in idx and lab[idx[g]] >= 0]
            if ns and sum(ns) * 2 > len(ns) and lab[k] == 0:
                new[k] = 1
            elif ns and sum(ns) * 2 < len(ns) and lab[k] == 1:
                new[k] = 0
        lab = new
    return lab


def render_views(face_o, hair_o, junk_o, outdir):
    """Workbench 按材质上色，正/侧两视各渲染一张（无光照依赖，颜色即分类）。"""
    os.makedirs(outdir, exist_ok=True)
    sc = bpy.context.scene
    sc.render.engine = "BLENDER_WORKBENCH"
    sh = sc.display.shading
    sh.light = "FLAT"
    sh.color_type = "MATERIAL"
    sh.show_shadows = False
    sc.render.resolution_x, sc.render.resolution_y = 700, 900
    sc.render.film_transparent = False
    sc.world = sc.world or bpy.data.worlds.new("W")
    cam_data = bpy.data.cameras.new("C")
    cam = bpy.data.objects.new("C", cam_data)
    sc.collection.objects.link(cam)
    sc.camera = cam
    cam_data.type = "ORTHO"
    cam_data.ortho_scale = 0.42
    target = [0.0, 0.0, 1.03]
    for name, loc in (("front", (0, -1.0, 1.03)), ("side", (1.0, 0, 1.03))):
        cam.location = loc
        d = [target[i] - loc[i] for i in range(3)]
        cam.rotation_euler = (1.5708, 0, 0) if name == "front" else (1.5708, 0, 1.5708)
        sc.render.filepath = os.path.join(outdir, f"head_split_{name}.png")
        bpy.ops.render.render(write_still=True)


def face_patch(me, mw, faces, deg_list):
    """从正中最前的面出发，沿「二面角 < 阈值」的边区域生长，扫几个阈值看面积/platform。

    焊死的头壳上，发际线通常是一道折痕（发壳叠在头皮上），所以折角阈值能把脸切出来；
    阈值取到「面积开始暴涨」之前的那档就是脸。
    """
    import math
    idx = {fi: k for k, fi in enumerate(faces)}
    cen = {fi: np.array(me.polygons[fi].center[:]) for fi in faces}
    nrm = {fi: np.array(me.polygons[fi].normal[:]) for fi in faces}
    # 相邻面 + 二面角
    v2f = {}
    for fi in faces:
        for vi in me.polygons[fi].vertices:
            v2f.setdefault(vi, []).append(fi)
    adj = {fi: [] for fi in faces}
    for fi in faces:
        for vi in me.polygons[fi].vertices:
            for g in v2f.get(vi, []):
                if g == fi or g not in idx:
                    continue
                c = float(np.clip(np.dot(nrm[fi], nrm[g]), -1, 1))
                adj[fi].append((g, math.degrees(math.acos(c))))
    # 种子：z 在头高中段、y 最小（最靠前）
    zs = [cen[f][2] for f in faces]
    z0, z1 = min(zs), max(zs)
    band = [f for f in faces if z0 + 0.45 * (z1 - z0) < cen[f][2] < z0 + 0.62 * (z1 - z0)]
    seed = min(band, key=lambda f: cen[f][1])
    out, sets = {}, {}
    for deg in deg_list:
        seen = {seed}
        stack = [seed]
        while stack:
            f = stack.pop()
            for g, a in adj[f]:
                if g not in seen and a < deg:
                    seen.add(g)
                    stack.append(g)
        P = np.array([mw @ me.vertices[vi].co for fi in seen for vi in me.polygons[fi].vertices])
        sets[deg] = seen
        out[deg] = {"n_f": len(seen),
                    "w_mm": round(float(np.ptp(P[:, 0])) * 1000, 1),
                    "d_mm": round(float(np.ptp(P[:, 1])) * 1000, 1),
                    "z_mm": [round(float(P[:, 2].min()) * 1000, 1), round(float(P[:, 2].max()) * 1000, 1)]}
    return out, sets, seed


def copy_faces_geom(ob, faces, name):
    """把若干面复制成独立对象（只搬几何，不搬权重——用来留证，不参与形变）。"""
    me, mw = ob.data, ob.matrix_world
    vs = sorted({v for fi in faces for v in me.polygons[fi].vertices})
    vmap = {v: i for i, v in enumerate(vs)}
    nm = bpy.data.meshes.new(name)
    nm.from_pydata([(mw @ me.vertices[v].co)[:] for v in vs], [],
                   [[vmap[v] for v in me.polygons[fi].vertices] for fi in faces])
    nm.update()
    no = bpy.data.objects.new(name, nm)
    bpy.context.scene.collection.objects.link(no)
    if me.materials:
        for m in me.materials[:1]:
            nm.materials.append(m)
    return no


def drop_faces(ob, faces):
    """从本体上删掉这些面及其孤立顶点。走 bmesh 是为了让 deform 层（顶点组权重）跟着留下。"""
    import bmesh
    me = ob.data
    bm = bmesh.new()
    bm.from_mesh(me)
    bm.faces.ensure_lookup_table()
    bm.verts.ensure_lookup_table()
    dead = [bm.faces[i] for i in sorted(faces) if i < len(bm.faces)]
    bmesh.ops.delete(bm, geom=dead, context="FACES")
    loose = [v for v in bm.verts if not v.link_faces]
    if loose:
        bmesh.ops.delete(bm, geom=loose, context="VERTS")
    bm.to_mesh(me)
    bm.free()
    me.update()
    return len(me.polygons), len(me.vertices)


def main():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    ap = argparse.ArgumentParser()
    ap.add_argument("--obj", default="head")
    ap.add_argument("--foreign-mm", type=float, default=FOREIGN_MM)
    ap.add_argument("--tex", default=None, help="指定基色贴图（UV 与贴图必须同源：hc UV 要配 hc 烘焙图）")
    ap.add_argument("--probe", action="store_true")
    ap.add_argument("--face-split", default=None,
                    help="按折角区域生长直接分脸/发（度）；给了它就不再看贴图色")
    ap.add_argument("--face-patch", default=None,
                    help="按折角区域生长提取「可见脸」：给角度阈值（度，可逗号多项做扫参），从正中最前的一片种子长")
    ap.add_argument("--apply-foreign", action="store_true",
                    help="把外件从本体上摘下来：几何先另存成 <obj>_off_<最近件>，再从本体删面（权重跟着 bmesh 一起保留在剩余面上）")
    ap.add_argument("--out", default=None)
    ap.add_argument("--render", default=None, help="渲染目录（Workbench 按材质上色，front/side 各一张）")
    ap.add_argument("--report", default=None)
    a = ap.parse_args(argv)

    o = bpy.data.objects[a.obj]
    me = o.data
    mw = o.matrix_world
    shells = face_shells(me)

    info = {"obj": a.obj, "n_faces": len(me.polygons), "n_shells": len(shells), "shells": []}
    foreign, main = [], shells[0]
    for sh in shells:
        P = shell_points(me, mw, sh)
        name, d50 = nearest_other(o, P)
        bb = {"z": [round(float(P[:, 2].min()) * 1000, 1), round(float(P[:, 2].max()) * 1000, 1)],
              "wid": round(float(np.ptp(P[:, 0])) * 1000, 1)}
        rec = {"n_f": len(sh), "nearest": name, "d_p50_mm": round(d50, 2), **bb}
        if sh is not main and d50 < a.foreign_mm:
            rec["role"] = "foreign"
            foreign.append(sh)
        elif sh is main:
            rec["role"] = "main"
        else:
            rec["role"] = "loose"
        info["shells"].append(rec)

    if a.apply_foreign and foreign:
        info["applied"] = []
        for k, sh in enumerate(foreign):
            rec = next(r for r in info["shells"] if r["n_f"] == len(sh) and r["role"] == "foreign"
                       and "applied" not in r)
            nm = "%s_off_%s" % (a.obj, rec["nearest"])
            copy_faces_geom(o, sh, nm)
            rec["applied"] = nm
            info["applied"].append({"name": nm, "n_f": len(sh)})
            print(f"SPLIT 摘出 {nm} 面={len(sh)}（原壳到 {rec['nearest']} p50={rec['d_p50_mm']}mm）")
        nf, nv = drop_faces(o, {fi for sh in foreign for fi in sh})
        print(f"SPLIT 本体余 面={nf} 顶点={nv}")
        info["after"] = {"n_faces": nf, "n_verts": nv}
        P = np.array([mw @ v.co for v in me.vertices])
        info["after"]["z_mm"] = [round(float(P[:, 2].min()) * 1000, 1), round(float(P[:, 2].max()) * 1000, 1)]
        info["after"]["w_mm"] = round(float(np.ptp(P[:, 0])) * 1000, 1)
        print("SPLIT 本体 bbox 宽=%.1fmm z=%.1f–%.1f" % (info["after"]["w_mm"],
                                                        *info["after"]["z_mm"]))
        # 面索引已重排：后续一切按「整件即主壳」重来，不再做色分类
        main = list(range(len(me.polygons)))
        foreign = []
        shells = face_shells(me)
        a.tex = None
        applied = True

    if a.face_patch:
        degs = [float(x) for x in a.face_patch.split(",") if x.strip()]
        res, _, seed = face_patch(me, mw, main, degs)
        info["face_patch"] = res
        for deg, r in res.items():
            print(f"SPLIT 脸patch 阈值{deg:>5.1f}° 面={r['n_f']:<5d} 宽={r['w_mm']}mm "
                  f"深={r['d_mm']}mm z={r['z_mm']}")
        print("SPLIT 种子面 z=%.0fmm y=%.0fmm" % (me.polygons[seed].center[2] * 1000,
                                                  me.polygons[seed].center[1] * 1000))

    lab = None
    applied = locals().get("applied", False)
    if applied:
        img = None
    if a.face_split:
        deg = float(a.face_split)
        res, sets, _ = face_patch(me, mw, main, [deg])
        S = sets[deg]
        lab = np.array([1 if fi in S else 0 for fi in main])
        thr = None
        info["rule"] = f"折角区域生长 {deg:g}°"
        info["face_patch"] = res
        print(f"SPLIT 规则 折角区域生长 {deg:g}° → 脸面={len(S)} 非脸={len(main)-len(S)}")
        img = None
    else:
        img = None if applied else (bpy.data.images.load(a.tex) if a.tex else load_image(o))
    if lab is None and img is None:
        print("SPLIT 无基色贴图，无法按色分类；只做拆壳")
        lab = np.zeros(len(main), dtype=int)
        lab = np.zeros(len(main), dtype=int)
        thr = None
    elif lab is None:
        arr = image_array(img)
        L, RGB = sample_faces(me, me.uv_layers[0].name, arr, main)
        ok = ~np.isnan(L) & (L > 0.02)          # 图集里有大量未用黑块，L≈0 不能算「暗发」
        # 判别用色相符号而不是亮度：这套贴图里发是冷色（B>R）、脸是暖色（R>B），
        # 亮度二分会把发丝高光判成皮肤（第一版就栽在这，正视图上满头米色斑）。
        bias = RGB[:, 2] - RGB[:, 0]
        lab = np.full(len(main), -1, dtype=int)
        lab[ok & (bias < -0.02)] = 1            # R>B → 皮肤
        lab[ok & (bias > 0.02)] = 0             # B>R → 发
        thr = float(np.median(bias[ok])) if ok.any() else 0.0
        if ok.mean() > 0.5:
            lab = smooth_labels(me, main, lab, iters=4)
            lab[lab < 0] = 0                # 仍不明 → 归发（发占多数，且发在外层）
        # 质量指标：与邻面多数不一致的面占比（越低越干净）
        idxm = {fi: k for k, fi in enumerate(main)}
        v2f = {}
        for fi in main:
            for vi in me.polygons[fi].vertices:
                v2f.setdefault(vi, []).append(fi)
        flips = 0
        for k, fi in enumerate(main):
            ns = [lab[idxm[g]] for vi in me.polygons[fi].vertices
                  for g in v2f.get(vi, []) if g != fi and g in idxm]
            if ns and (sum(ns) * 2 > len(ns)) != (lab[k] == 1):
                flips += 1
        info["flip_rate"] = round(flips / max(1, len(main)), 4)
        info["texture"] = {"image": img.name, "uv": me.uv_layers[0].name,
                           "rule": "B-R 符号(发冷/肤暖)", "bias_median": round(thr, 4),
                           "sampled": int(ok.sum()),
                           "skin_faces": int((lab == 1).sum()), "hair_faces": int((lab == 0).sum()),
                           "unsampled": int((lab < 0).sum())}

    def bbox_of(face_idx):
        P = shell_points(me, mw, face_idx)
        if len(P) == 0:
            return {}
        return {"w_mm": round(float(np.ptp(P[:, 0])) * 1000, 1),
                "d_mm": round(float(np.ptp(P[:, 1])) * 1000, 1),
                "z": [round(float(P[:, 2].min()) * 1000, 1), round(float(P[:, 2].max()) * 1000, 1)]}

    if not a.probe:
        skin = [fi for k, fi in enumerate(main) if lab[k] == 1]
        hair = [fi for k, fi in enumerate(main) if lab[k] != 1]
        info["skin"] = {"n_f": len(skin), **bbox_of(skin)}
        info["hair"] = {"n_f": len(hair), **bbox_of(hair)}

    for r in info["shells"]:
        print(f"SPLIT 壳 F{r['n_f']:<5d} 最近={r['nearest']} p50={r['d_p50_mm']}mm "
              f"宽={r['wid']}mm z={r['z'][0]}–{r['z'][1]} → {r['role']}")
    if "texture" in info:
        t = info["texture"]
        print(f"SPLIT 贴图 {t['image']} bias中位={t.get('bias_median')} 采样={t['sampled']} "
              f"肤={t['skin_faces']} 发={t['hair_faces']} 未采到={t['unsampled']} "
              f"翻面率={info.get('flip_rate')}")
    if "skin" in info:
        print(f"SPLIT 皮肤 面={info['skin']['n_f']} 宽={info['skin']['w_mm']}mm "
              f"深={info['skin']['d_mm']}mm z={info['skin']['z']}")
        print(f"SPLIT 头发 面={info['hair']['n_f']} 宽={info['hair']['w_mm']}mm "
              f"深={info['hair']['d_mm']}mm z={info['hair']['z']}")

    if a.out and "skin" not in info:
        os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
        bpy.ops.wm.save_as_mainfile(filepath=os.path.abspath(a.out))
        print("SPLIT OUT", a.out)

    if a.out and "skin" in info:
        skin = [fi for k, fi in enumerate(main) if lab[k] == 1]
        hair = [fi for k, fi in enumerate(main) if lab[k] != 1]
        keep_skin = set(skin)
        keep_hair = set(hair)
        keep_foreign = set(fi for sh in foreign for fi in sh)

        def dup_with(o, keep, name, color):
            bpy.ops.object.select_all(action="DESELECT")
            o.select_set(True)
            bpy.context.view_layer.objects.active = o
            bpy.ops.object.duplicate()
            new = bpy.context.view_layer.objects.active
            new.name = name
            me2 = new.data
            bm = bmesh.new()
            bm.from_mesh(me2)
            bm.faces.ensure_lookup_table()
            kill = [bm.faces[i] for i in range(len(bm.faces)) if i not in keep]
            if kill:
                bmesh.ops.delete(bm, geom=kill, context="FACES")
            loose = [v for v in bm.verts if not v.link_faces]   # 'FACES' 不删孤立点，包围盒会被残留顶点撑开
            if loose:
                bmesh.ops.delete(bm, geom=loose, context="VERTS")
            bm.to_mesh(me2)
            bm.free()
            me2.update()
            mat = bpy.data.materials.get(name + "_M") or bpy.data.materials.new(name + "_M")
            mat.diffuse_color = color
            me2.materials.clear()
            me2.materials.append(mat)
            for poly in me2.polygons:
                poly.material_index = 0
            return new

        face_o = dup_with(o, keep_skin, "head_face", (0.85, 0.62, 0.52, 1))
        hair_o = dup_with(o, keep_hair, "hair", (0.35, 0.22, 0.55, 1))
        junk_o = dup_with(o, keep_foreign, "foreign_wrist_copy", (0.9, 0.85, 0.2, 1))
        o.hide_viewport = True
        o.hide_render = True

        def sz(ob):
            m = ob.matrix_world
            P = np.array([(m @ v.co)[:] for v in ob.data.vertices])
            if len(P) == 0:
                return {}
            return {"n_f": len(ob.data.polygons),
                    "w_mm": round(float(np.ptp(P[:, 0])) * 1000, 1),
                    "d_mm": round(float(np.ptp(P[:, 1])) * 1000, 1),
                    "z_mm": [round(float(P[:, 2].min()) * 1000, 1), round(float(P[:, 2].max()) * 1000, 1)]}

        info["split"] = {n: sz(g) for n, g in (("head_face", face_o), ("hair", hair_o), ("foreign", junk_o))}
        for k, v in info["split"].items():
            print(f"SPLIT 产物 {k:<12} 面={v['n_f']:<5d} 宽={v['w_mm']}mm 深={v['d_mm']}mm z={v['z_mm']}")

        os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
        bpy.ops.wm.save_as_mainfile(filepath=os.path.abspath(a.out))
        print("SPLIT OUT", a.out)

        if a.render:
            render_views(face_o, hair_o, junk_o, a.render)
            print("SPLIT RENDER", a.render)

    if a.report:
        os.makedirs(os.path.dirname(os.path.abspath(a.report)), exist_ok=True)
        with open(a.report, "w", encoding="utf-8") as f:
            json.dump(info, f, ensure_ascii=False, indent=1)
        print("SPLIT REPORT", a.report)


if __name__ == "__main__":
    main()
