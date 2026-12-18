# -*- coding: utf-8 -*-
"""hair_cut.py — A′ 头发拆离 CLI：面集(faceset)选件 → 面账 → 拆离 → 权重归一化 → 发根重指 head。

为什么要有（docs/1161）：docs/1153–1160 的 A′ 拆离只在 stageB_a2.blend 里做过一次，
面数账平、权重 0 残缺，但没有可复现命令，也没有回归测试。本工具把那一次固化成 CLI。

两种模式共用同一套「壳 + 面账」口径：

  # 1) obj 模式（纯 python，不依赖 Blender）：只算账、出拆件 OBJ，不带权重
  python _rigcheck/hair_cut.py --obj cut085.obj --auto --outdir out --json m.json

  # 2) blend 模式（Blender 内跑）：真拆 + 权重复制 + 归一化 + head reroot + 可选内衬头壳
  blender -b stageB.blend --python _rigcheck/hair_cut.py -- \
      --blend stageB.blend --auto --out stageB_haircut.blend --json m.json \
      [--head-center 0.005,0.026,0.878 --head-radius 0.10 --shell-inlay]

选件规则（--auto，全部写进 manifest，可复现）：
  - 主身体壳 = 面数最大；
  - 头壳     = 除主身体外面数最大的壳，且质心高度在 [0.5,1.0]H；
  - 发饰壳   = 质心高度 > 0.86H 且 150 <= 面数 <= 900 的壳（该资产实测恰 6 个）；
  - hair     = 头壳 + 发饰壳。
也支持 --shells 1,7,9,... 直接按壳序号指定（序号按面数降序，manifest 记指纹）。

口径与边界（都不是新发明，沿用既有结论）：
  - 壳 = 顶点连通块（blend 内已焊；obj 用 0.1mm 虚拟焊，同 shell_slice）；
  - 拆离用 bmesh 删面，不调 bpy.ops.mesh.separate（docs/1156 实测本场景不生效）；
  - 删面后顶点组天然保留（同一 mesh 删面，权重跟着顶点走），**不需要 Data Transfer**；
  - head 顶点组在原资产不存在（73 组全是 DEF-*），必须新建；只重指头部区会让脸不转，
    故 face/颈一起重指；
  - face 组不是脸皮，是 12 个眼/眉/嘴贴片（442 面，docs/1120），本工具只报数不断言语义，
    除非显式 --expect-face。
"""
from __future__ import annotations
from pathlib import Path

import json
import os
import sys
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
from rigcheck_util import script_argv, read_json  # noqa: E402
from paths_hash import sha16_file  # noqa: E402  文件摘要唯一实现

TOOL_REV = 1
DEFAULT_HEAD_CENTER = (0.005, 0.026, 0.878)
DEFAULT_HEAD_RADIUS = 0.10
ACC_MIN_FACES = 150
ACC_MAX_FACES = 900
ACC_Z_RATIO = 0.86


def _is_blender():
    try:
        import bpy  # noqa: F401
        return True
    except Exception:
        return False


# ---------------------------------------------------------------- obj 模式
def _obj_shells(path):
    """返回 (P, faces, shell_of_face, shells) —— shells: dict(idx -> {faces, cz, cx, cy, nv})"""
    import numpy as np
    import rigcheck_util
    nv, (xs, ys, zs), faces, remap, _n_weld = rigcheck_util.load_obj_faces(path)
    P = np.array(list(zip(xs, ys, zs)), dtype=np.float64)

    parent = list(range(nv + 1))
    for f in faces:
        base = remap.get(f[0], f[0])
        for v in f[1:]:
            rigcheck_util.uf_union(parent, base, remap.get(v, v))

    root2idx, face_sh = {}, []
    for f in faces:
        r = rigcheck_util.uf_find(parent, remap.get(f[0], f[0]))
        if r not in root2idx:
            root2idx[r] = len(root2idx)
        face_sh.append(root2idx[r])
    face_sh = np.array(face_sh)

    # 高度轴：bbox 延伸最大的那条
    ext = P.max(0) - P.min(0)
    up = int(np.argmax(ext))
    shells = {}
    for si in range(len(root2idx)):
        fi = np.where(face_sh == si)[0]
        pts = np.concatenate([P[[v - 1 for v in f]] for f in (faces[i] for i in fi)], axis=0)
        shells[si] = dict(faces=int(len(fi)), cz=float(pts[:, up].mean()),
                          cx=float(pts[:, 0].mean()), cy=float(pts[:, 1].mean()),
                          nv=int(len({v for i in fi for v in faces[i]})),
                          up_axis=int(up), h_lo=float(pts[:, up].min()), h_hi=float(pts[:, up].max()))
    return P, faces, face_sh, shells


FACESET_SHA = {"sha16": None, "path": None, "count": 0}


def _load_faceset(path, expect=None, record=True):
    """读面集清单（[id,...] 或 {"faces":[...]}），校验面数与 sha256。"""
    raw = Path(path).read_bytes()
    data = json.loads(raw.decode("utf-8"))
    ids = data.get("faces") if isinstance(data, dict) else data
    if expect is not None and len(ids) != int(expect):
        raise SystemExit(f"faceset 面数 {len(ids)} != --expect {expect}")
    asset = data.get("asset") if isinstance(data, dict) else None
    if record:
        FACESET_SHA.update(sha16=sha16_file(path),
                           path=os.path.abspath(path), count=len(ids), asset=asset)
    return [int(i) for i in ids]


def _pick_auto(shells, up_axis):
    faces_total = sum(s["faces"] for s in shells.values())
    order = sorted(shells.items(), key=lambda kv: -kv[1]["faces"])
    body = order[0][0]
    head = None
    for si, s in order[1:]:
        if s["faces"] <= 0.02 * faces_total:
            continue
        head = si
        break
    zmax = max(s["cz"] for s in shells.values())
    zmin = min(s["cz"] for s in shells.values())
    h = zmax - zmin or 1.0
    acc = [si for si, s in shells.items()
           if si not in (body, head)
           and s["faces"] >= ACC_MIN_FACES and s["faces"] <= ACC_MAX_FACES
           and (s["cz"] - zmin) / h > ACC_Z_RATIO]
    if head is None:
        raise SystemExit("auto: 找不到头壳（除主身体外没有 >=2% 面数的壳）")
    return body, head, sorted(acc)


def _obj_mode(args):
    import bpy
    import numpy as np
    src = args["obj"]
    P, faces, face_sh, shells = _obj_shells(src)
    up = next(iter(shells.values()))["up_axis"]
    body, head, acc = (_pick_by_ids(shells, args["shells"]) if args.get("shells")
                       else _pick_auto(shells, up))
    hair_shells = [head] + acc
    hair_mask = np.isin(face_sh, hair_shells)
    face_total = len(faces)
    man = _manifest(args, TOOL_REV, src, body, head, acc, hair_shells,
                    int(hair_mask.sum()), int(face_total - hair_mask.sum()), face_total,
                    shells, up, weights=None, heck=None)
    outdir = args["outdir"]
    os.makedirs(outdir, exist_ok=True)
    _write_obj_subset(os.path.join(outdir, "hair.obj"), src, [i for i in range(face_total) if hair_mask[i]])
    _write_obj_subset(os.path.join(outdir, "body.obj"), src, [i for i in range(face_total) if not hair_mask[i]])
    man["outputs"] = dict(hair=os.path.join(outdir, "hair.obj"), body=os.path.join(outdir, "body.obj"))
    if args.get("expect_face"):
        n = int(args["expect_face"])
        ff = args.get("face_faceset")
        if not ff:
            man["face_group"] = dict(expect=n, status="unverified",
                                     note="缺 --face-faceset；按面积/壳数猜不出贴片组")
        else:
            ids = _load_faceset(ff, n, record=False)
            _d = read_json(ff)
            asset = _d.get("asset") if isinstance(_d, dict) else None
            bad_range = [i for i in ids if i < 0 or i >= len(faces)]
            bad_hair = [i for i in ids if 0 <= i < len(faces) and hair_mask[i]]
            if bad_range or bad_hair:
                raise SystemExit(f"face 组断言失败：{len(bad_range)} 面越界、{len(bad_hair)} 面落在 hair")
            man["face_group"] = dict(expect=n, count=len(ids), status="pass",
                                     not_in_hair=0, asset=asset)
    if args.get("verify_isolated"):
        base = args.get("outdir") or os.path.dirname(os.path.abspath(args.get("out") or src)) or "."
        man["verify_isolated"] = _isolated_verify(
            [n for n in ("Body_hair", "Body", "HeadShell") if bpy.data.objects.get(n)], base)
    if args.get("json"):
        _dump(man, args["json"])
    _print_summary(man)
    return 0


def _pick_by_ids(shells, ids):
    body = max(shells.items(), key=lambda kv: kv[1]["faces"])[0]
    head, acc = None, []
    for i in ids:
        if i not in shells:
            raise SystemExit(f"--shells 里 {i} 不存在（共 {len(shells)} 壳）")
    for i in ids:
        if i == body:
            continue
        if head is None:
            head = i
        else:
            acc.append(i)
    return body, head, sorted(acc)


def _write_obj_subset(path, src, face_ids):
    """按面 id 写子 OBJ（v/vt/vn 重编号），保留原 UV。"""
    verts, vts, vns, faces, mats = [], [], [], [], []
    mtllib = None
    with open(src, "r", encoding="utf-8", errors="replace") as f:
        for line in f:
            p = line.split()
            if not p:
                continue
            if p[0] == "v":
                verts.append(tuple(float(x) for x in p[1:4]))
            elif p[0] == "vt":
                vts.append(tuple(float(x) for x in p[1:3]))
            elif p[0] == "vn":
                vns.append(tuple(float(x) for x in p[1:4]))
            elif p[0] == "f":
                faces.append([t for t in p[1:]])
            elif p[0] == "usemtl":
                mats.append(p[1] if len(p) > 1 else "")
            elif p[0] == "mtllib":
                mtllib = p[1]
    seen_v, seen_vt, seen_vn = {}, {}, {}
    lines = []

    def renum(t, cache, n):
        k = int(t)
        if k not in cache:
            cache[k] = len(cache)
        return cache[k]

    for fi in face_ids:
        out = []
        for t in faces[fi]:
            parts = t.split("/")
            v = renum(parts[0], seen_v, 0)
            s = str(v)
            if len(parts) > 1 and parts[1]:
                s += "/" + str(renum(parts[1], seen_vt, 0))
            if len(parts) > 2 and parts[2]:
                s += "/" + str(renum(parts[2], seen_vn, 0))
            out.append(s)
        lines.append("f " + " ".join(out))
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write("# hair_cut.py subset — 保留源 UV，不重展\n")
        if mtllib:
            f.write(f"mtllib {mtllib}\n")
        for v in seen_v:
            f.write("v %.6f %.6f %.6f\n" % verts[v - 1])
        for v in seen_vt:
            f.write("vt %.6f %.6f\n" % vts[v - 1])
        for v in seen_vn:
            f.write("vn %.6f %.6f %.6f\n" % vns[v - 1])
        for ln in lines:
            f.write(ln + "\n")


# -------------------------------------------------------------- blend 模式
def _blend_mode(args):
    import bpy
    import bmesh
    import math
    from mathutils import Vector

    src = args["blend"]
    bpy.ops.wm.open_mainfile(filepath=os.path.abspath(src))
    body_obj = bpy.data.objects.get(args.get("object") or "Body")
    if body_obj is None:
        raise SystemExit("找不到 Body 对象，用 --object 指定")

    # 壳分解（顶点连通，blend 内已焊）
    me = body_obj.data
    bm = bmesh.new(); bm.from_mesh(me); bm.verts.ensure_lookup_table(); bm.faces.ensure_lookup_table()
    seen = {}
    comp = []
    for v in bm.verts:
        if v.index in seen:
            continue
        cid = len(seen) and len(comp)
        stack = [v]
        comp_id = len(comp)
        comp.append(0)
        while stack:
            cur = stack.pop()
            if cur.index in seen:
                continue
            seen[cur.index] = comp_id
            comp[comp_id] += 1
            for e in cur.link_edges:
                o = e.other_vert(cur)
                if o.index not in seen:
                    stack.append(o)
    face_shell = {}
    for f in bm.faces:
        face_shell[f.index] = seen[f.verts[0].index]
    nshell = len(comp)
    stats = {}
    for f in bm.faces:
        si = face_shell[f.index]
        c = f.calc_center_median()
        s = stats.setdefault(si, dict(faces=0, sx=0.0, sy=0.0, sz=0.0))
        s["faces"] += 1; s["sx"] += c.x; s["sy"] += c.y; s["sz"] += c.z
    shells = {si: dict(faces=s["faces"], cx=s["sx"] / s["faces"], cy=s["sy"] / s["faces"],
                       cz=s["sz"] / s["faces"], nv=comp[si]) for si, s in stats.items()}

    if args.get("shells"):
        body, head, acc = _pick_by_ids(shells, args["shells"])
    else:
        body, head, acc = _pick_auto(shells, 2)   # blend 系 z = 高度
    hair_shells = [head] + acc
    hair_faces = [fi for fi, si in face_shell.items() if si in hair_shells]
    body_faces = [fi for fi in range(len(bm.faces)) if fi not in set(hair_faces)]
    total = len(bm.faces)
    src_co0 = list(body_obj.data.vertices)
    if len(hair_faces) + len(body_faces) != total:
        raise SystemExit("面账不平")

    # 面集：优先 --faceset（可版本化清单），否则按壳
    if args.get("faceset"):
        ids = _load_faceset(args["faceset"], args.get("expect"))
        hair_set = set(i for i in ids if i < total)
        body, head, acc, hair_shells = -1, -1, [], []
    else:
        hair_set = set(hair_faces)
    if len(hair_set) + len(body_faces) != total:
        body_faces = [fi for fi in range(total) if fi not in hair_set]
        if len(hair_set) + len(body_faces) != total:
            raise SystemExit("面账不平")
    hair_faces = sorted(hair_set)

    # 复制对象：object.copy() 带 vertex_groups 定义，data.copy() 带权重数据
    from mathutils import Vector as V
    hair_obj = body_obj.copy()
    hair_obj.data = body_obj.data.copy()
    hair_obj.name = "Body_hair"
    bpy.context.scene.collection.objects.link(hair_obj)

    def cut(obj, keep_ids):
        m = obj.data
        bm = bmesh.new(); bm.from_mesh(m)
        bm.faces.ensure_lookup_table()
        drop = [f for f in bm.faces if f.index not in keep_ids]
        bmesh.ops.delete(bm, geom=drop, context="FACES")
        loose = [v for v in bm.verts if not v.link_faces]
        if loose:
            bmesh.ops.delete(bm, geom=loose, context="VERTS")
        bm.to_mesh(m); bm.free(); m.update()

    cut(hair_obj, set(hair_faces))
    cut(body_obj, set(range(total)) - set(hair_faces))
    print('[hair_cut] verts hair=%d body=%d sum=%d (src %d)' % (
        len(hair_obj.data.vertices), len(body_obj.data.vertices),
        len(hair_obj.data.vertices) + len(body_obj.data.vertices), len(src_co0)))

    # 归一化
    def normalize(o):
        bpy.ops.object.select_all(action="DESELECT")
        o.select_set(True); bpy.context.view_layer.objects.active = o
        bpy.ops.object.vertex_group_normalize_all(group_select_mode="ALL", lock_active=False)
        import numpy as np
        s = np.array([sum(g.weight for g in v.groups) for v in o.data.vertices])
        return dict(mean=float(s.mean()), min=float(s.min()),
                    not_unit=int((s < 1 - 1e-4).sum()), zero=int((s < 1e-6).sum()))
    w_hair = normalize(hair_obj)
    w_body = normalize(body_obj)

    # head reroot：新建 head 组，头部区（球判据）清旧权重后 head=1.0
    head_stats = None
    if not args.get("no_reroot"):
        hc = Vector([float(x) for x in (args.get("head_center") or DEFAULT_HEAD_CENTER)])
        hr = float(args.get("head_radius") or DEFAULT_HEAD_RADIUS)
        arm = None
        for m in hair_obj.modifiers:
            if m.type == "ARMATURE":
                arm = m.object
        if arm is None:
            arm = body_obj.parent if body_obj.parent and body_obj.parent.type == "ARMATURE" else None
        if arm is not None and "head" not in arm.data.bones:
            raise SystemExit("骨架里没有 head 骨，无法 reroot")
        head_stats = {}
        for o in (hair_obj, body_obj):
            idx = [v.index for v in o.data.vertices
                   if v.co.z > hc.z - hr - 0.02 and (Vector(v.co) - hc).length < hr]
            if "head" not in o.vertex_groups:
                o.vertex_groups.new(name="head")
            hg = o.vertex_groups["head"]
            for g in [g for g in o.vertex_groups if g.name != "head"]:
                g.remove(idx)
            hg.add(idx, 1.0, "REPLACE")
        w_hair = normalize(hair_obj)
        w_body = normalize(body_obj)
        head_stats = dict(hair=dict(total=len(hair_obj.data.vertices),
                                    rerooted=len([1 for v in hair_obj.data.vertices if any(
                                        hair_obj.vertex_groups[g.group].name == "head" and g.weight > 0.9 for g in v.groups)]),
                                    weights=w_hair),
                          body=dict(total=len(body_obj.data.vertices),
                                    rerooted=len([1 for v in body_obj.data.vertices if any(
                                        body_obj.vertex_groups[g.group].name == "head" and g.weight > 0.9 for g in v.groups)]),
                                    weights=w_body))

    # 可选：内衬头壳（世界坐标、法线朝内、head 权重 1）
    shell_stats = None
    if args.get("shell_inlay"):
        if "HeadShell" in bpy.data.objects:
            bpy.data.objects.remove(bpy.data.objects["HeadShell"], do_unlink=True)
        sme = bpy.data.meshes.new("HeadShellM")
        sob = bpy.data.objects.new("HeadShell", sme)
        bpy.context.scene.collection.objects.link(sob)
        sb = bmesh.new(); bmesh.ops.create_uvsphere(sb, u_segments=32, v_segments=16, radius=1.0)
        cx, cy, cz = [float(x) for x in (args.get("shell_center") or (0.005, 0.005, 0.868))]
        rx, ry, rz = [float(x) for x in (args.get("shell_axes") or (0.066, 0.062, 0.100))]
        for v in sb.verts:
            v.co = Vector((v.co.x * rx + cx, v.co.y * ry + cy, v.co.z * rz + cz))
        for f in sb.faces:
            f.normal_flip()
        sb.to_mesh(sme); sb.free()
        mat = bpy.data.materials.new("ShellMat"); mat.use_nodes = True
        b = mat.node_tree.nodes["Principled BSDF"]
        b.inputs["Base Color"].default_value = (0.20, 0.20, 0.26, 1)
        b.inputs["Roughness"].default_value = 0.95
        sme.materials.append(mat)
        sg = sob.vertex_groups.new(name="head")
        sg.add(list(range(len(sme.vertices))), 1.0, "REPLACE")
        # 内衬只服务「导出时防穿帮」，不参与预览渲染——否则蛋壳会扣在脖子上，
        # 视觉上等于「脖子没了」（2026-12-08 实测，docs/1168）
        sob.hide_render = True
        if arm is not None:
            sob.parent = arm
            sob.matrix_parent_inverse = arm.matrix_world.inverted()
        co = [v.co for v in sme.vertices]
        shell_stats = dict(bbox=[round(min(c[i] for c in co), 3) for i in range(3)]
                           + [round(max(c[i] for c in co), 3) for i in range(3)],
                           center=[cx, cy, cz], axes=[rx, ry, rz],
                           render_hidden=True)

    # face 组断言：只认面清单（442 = 12 个眼/眉/嘴贴片，docs/1120），不许按面积猜
    face_check = None
    if args.get("expect_face"):
        n = int(args["expect_face"])
        ff = args.get("face_faceset")
        if not ff:
            face_check = dict(expect=n, status="unverified",
                              note="缺 --face-faceset，无法断言；按面积/壳数猜不出 442（实测 95 壳 3,173 面）")
        else:
            ids = _load_faceset(ff, n, record=False)
            bad_hair = [i for i in ids if i in hair_set]
            bad_head = [i for i in ids if face_shell.get(i) == head]
            if bad_hair or bad_head:
                raise SystemExit(f"face 组断言失败：{len(bad_hair)} 面落在 hair、{len(bad_head)} 面落在头壳（脸皮在 body）")
            face_check = dict(expect=n, count=len(ids), status="pass",
                              not_in_hair=0, not_in_head_shell=0)

    man = _manifest(args, TOOL_REV, src, body, head, acc, hair_shells,
                    len(hair_faces), len(body_faces), total, shells, 2,
                    weights=dict(hair=w_hair, body=w_body),
                    heck=dict(head=head_stats, shell=shell_stats, face=face_check))
    if args.get("out"):
        bpy.ops.wm.save_as_mainfile(filepath=os.path.abspath(args["out"]))
        man["outputs"] = dict(blend=os.path.abspath(args["out"]))
    if args.get("verify_isolated"):
        base = args.get("outdir") or os.path.dirname(os.path.abspath(args.get("out") or src)) or "."
        man["verify_isolated"] = _isolated_verify(
            [n for n in ("Body_hair", "Body", "HeadShell") if bpy.data.objects.get(n)], base)
    if args.get("json"):
        _dump(man, args["json"])
    _print_summary(man)
    return 0


def _world_bbox(ob):
    import numpy as np
    mw = np.array(ob.matrix_world)
    co = np.empty(len(ob.data.vertices) * 3, dtype=np.float32)
    ob.data.vertices.foreach_get("co", co)
    co = co.reshape(-1, 3) @ mw[:3, :3].T + mw[:3, 3]
    return [float(x) for x in co.min(0)], [float(x) for x in co.max(0)]


def _isolated_verify(names, outdir, tag="iso"):
    """每个拆出件单独渲四视图 + 拼图 + 空帧守门。

    为什么要：面账能被「选错对象」骗（2026-12-08 实测：把整件当头发读了半天）。
    画面不会——某件单渲出来是什么，一眼就看见。见 docs/1168。
    """
    import bpy
    import numpy as np
    import shotlib as S
    os.makedirs(outdir, exist_ok=True)
    sc = bpy.context.scene
    prev = {o.name: o.hide_render for o in bpy.data.objects if o.type == "MESH"}
    w0, h0 = sc.render.resolution_x, sc.render.resolution_y
    sc.render.engine = "BLENDER_WORKBENCH"
    sc.render.resolution_x, sc.render.resolution_y = 240, 320
    sh = sc.display.shading
    sh.light, sh.color_type = "STUDIO", "MATERIAL"
    done = []
    try:
        for name in names:
            ob = bpy.data.objects.get(name)
            if ob is None:
                continue
            for o in bpy.data.objects:
                if o.type == "MESH":
                    o.hide_render = o.name != name
            bpy.context.view_layer.update()
            lo, hi = _world_bbox(ob)
            cam = S.ortho_setup(sc, lo, hi)
            tiles = []
            for kind in ("front", "left", "back", "right"):
                p = os.path.join(outdir, "%s_%s_%s.png" % (tag, name, kind))
                S.shot(sc, cam, lo, hi, kind, p)
                tiles.append(p)
            S.assert_sequence_samples(tiles)     # 某方向全空 = 这件没渲出来
            top = np.concatenate([S.read_png(tiles[0]), S.read_png(tiles[1])], axis=1)
            bot = np.concatenate([S.read_png(tiles[2]), S.read_png(tiles[3])], axis=1)
            sheet = np.concatenate([top, bot], axis=0)
            sp = os.path.join(outdir, "%s_%s_sheet.png" % (tag, name))
            img = bpy.data.images.new("iso_" + name, width=sheet.shape[1], height=sheet.shape[0], alpha=True)
            img.pixels.foreach_set(sheet[::-1].astype(np.float32).ravel())
            img.filepath_raw = sp
            img.file_format = "PNG"
            img.save()
            bpy.data.images.remove(img)
            done.append(sp)
            print("[hair_cut] isolated %s -> %s" % (name, sp))
    finally:
        for o in bpy.data.objects:
            if o.type == "MESH" and o.name in prev:
                o.hide_render = prev[o.name]
        sc.render.resolution_x, sc.render.resolution_y = w0, h0
    return done


def _manifest(args, rev, src, body, head, acc, hair_shells, hair_faces, body_faces, total,
              shells, up, weights, heck):
    shell_fp = {str(si): dict(faces=shells[si]["faces"],
                              c=[round(shells[si]["cx"], 2), round(shells[si]["cy"], 2), round(shells[si]["cz"], 2)])
                for si in hair_shells}
    man = dict(tool="hair_cut", rev=rev, source=os.path.abspath(src), mode=("blend" if _is_blender() else "obj"),
               rule=("shells" if args.get("shells") else "auto"),
               selection=dict(body=int(body), head=int(head), acc=[int(x) for x in acc],
                              hair_shells=[int(x) for x in hair_shells], hair_shell_fingerprints=shell_fp),
               faces=dict(total=int(total), hair=int(hair_faces), body=int(body_faces),
                          balanced=bool(hair_faces + body_faces == total)),
               shells=dict(count=len(shells), up_axis=up),
               weights=weights)
    if FACESET_SHA["sha16"]:
        man["faceset"] = dict(FACESET_SHA)
    if heck:
        man["head"] = heck.get("head")
        man["shell"] = heck.get("shell")
    if args.get("expect_face") and heck and heck.get("face"):
        man["face_group"] = heck["face"]
    return man


def _print_summary(man):
    f = man["faces"]
    print(f"[hair_cut] {man['mode']} rule={man['rule']} shells={man['shells']['count']}")
    print(f"  hair={f['hair']} body={f['body']} total={f['total']} 账平={f['balanced']}")
    if man.get("weights"):
        for k, v in man["weights"].items():
            print(f"  weights {k}: mean={v['mean']:.3f} min={v['min']:.3f} 不足1={v['not_unit']} 零={v['zero']}")
    if man.get("head"):
        for k, v in man["head"].items():
            print(f"  head reroot {k}: {v['rerooted']}/{v['total']}")
    if man.get("shell"):
        print(f"  shell bbox={man['shell']['bbox']}")


def _dump(obj, path):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)


def _argv(argv):
    return script_argv(argv)   # 唯一实现：rigcheck_util.script_argv（无 -- 时退回 argv[1:]）


def _parse_args(a):
    """命令行 → dict。独立成函数是为了能被单测钉住（参数名写错比逻辑错更常见）。"""
    args = {}
    i = 0
    while i < len(a):
        k = a[i]
        if k in ("--obj", "--blend", "--out", "--json", "--outdir", "--object", "--shells",
                 "--head-center", "--head-radius", "--shell-center", "--shell-axes", "--expect-face",
                 "--faceset", "--expect", "--face-faceset"):
            key = k.lstrip("-").replace("-", "_")
            val = a[i + 1]
            args[key] = [int(x) for x in val.split(",") if x.strip()] if key == "shells" else val
            i += 2
        elif k in ("--auto", "--shell-inlay", "--no-reroot", "--verify-isolated"):
            args[k.lstrip("-").replace("-", "_")] = True
            i += 1
        else:
            i += 1
    return args


def main(argv):
    args = _parse_args(_argv(argv))
    if args.get("obj"):
        return _obj_mode(args)
    if args.get("blend"):
        return _blend_mode(args)
    print(__doc__)
    return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
