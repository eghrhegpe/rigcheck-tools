"""挂件链建骨：从参照取 rest，建成**可蒙皮的分段刚性链**（2026-12-10 四十四轮）

用法: ... -- <our.blend> <out.blend> <ref.pmx> --chain G06_L:G07_L:G08_L:G09_L:G10_L:Torpedo_L_04:Torpedo_L_05:Torpedo_L_06
              [--chain (右侧同理)] [--root-map 上半身2=DEF-spine.002] [--bind-part Torpedo] [--expect-seg 146]

口径（第四十四轮实测改的）：
  · 原件 876 个挂架顶点反查 d=0.00mm，骨名分布 **6 根 × 146 顶点整**（`Torpedo_L/R_04..06`），
    也就是作者把挂件切成 6 段、每段一根骨、每段 1.0 刚性——不是软体。
  · 所以「零权重语义骨」这一版**不够**：spring 挂在零权重骨上摆，几何一点不动，等于没做物理。
    正确落法是 16 根骨全建、其中 6 根分段骨吃这 876 顶点的**刚性分段**（按最近骨段，不碰其它件）。
  · 单骨吃整件（`DEF-pelvis.SIDE`）在抬臂/抬腿两个静态姿态下已经把偏差清成 0，所以分段**不改形变**，
    改的是 spring 有没有东西可摆；这条要一起在文档里说清，别让人以为分段是修形变。

父链：参照里 `G06` 的父是 `G05`（那串我们还没建），按 `--root-map` 落到我们已有的最近祖先
（默认 `DEF-spine.002`）。其余骨严格按 `--chain` 顺序父连子，不改参照 rest 的长短。
零权重保护：建骨全程不碰任何顶点组，除非显式 `--bind-part`。
"""
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import sys, os

import bpy
from mathutils import Vector


def _ref_rest(pmx, names):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    import addon_utils
    addon_utils.enable("mmd_tools", default_set=False, persistent=True)
    bpy.ops.mmd_tools.import_model(filepath=pmx, scale=0.08,
                                   types={'MESH', 'ARMATURE', 'MORPHS'}, clean_model=True)
    arm = [o for o in bpy.data.objects if o.type == 'ARMATURE'][0]
    out = {}
    for n in names:
        b = arm.data.bones.get(n)
        if b is None:
            raise SystemExit("CHAIN-MISSING 参照里没有骨 %s" % n)
        out[n] = (Vector(b.head_local), Vector(b.tail_local),
                  b.parent.name if b.parent else "")
    return out


def main(argv):
    src, out, pmx = argv[0], argv[1], argv[2]
    chains, root_map, bind_part, expect, parent_auto = [], {}, "", 0, False
    i = 3
    while i < len(argv):
        if argv[i] == "--chain":
            chains.append(argv[i + 1].split(":"))
            i += 2
        elif argv[i] == "--root-map":
            k, v = argv[i + 1].split("=")
            root_map[k] = v
            i += 2
        elif argv[i] == "--parent-auto":
            parent_auto = True
            i += 1
        elif argv[i] == "--bind-part":
            bind_part = argv[i + 1]
            i += 2
        elif argv[i] == "--expect-seg":
            expect = int(argv[i + 1])
            i += 2
        else:
            i += 1
    if not chains:
        raise SystemExit("用法错误：至少给一条 --chain")
    names = [n for c in chains for n in c]
    REF = _ref_rest(pmx, names)

    bpy.ops.wm.open_mainfile(filepath=src)
    arm = [o for o in bpy.data.objects if o.type == 'ARMATURE'][0]
    bpy.context.view_layer.objects.active = arm
    bpy.ops.object.mode_set(mode='EDIT')
    eb = arm.data.edit_bones
    made = []
    for chain in chains:
        prev = None
        for n in chain:
            h, t, ref_parent = REF[n]
            b = eb.get(n) or eb.new(n)
            b.head, b.tail = h, t
            if parent_auto:
                # 参照的父是谁就挂谁；参照父没建（如 G01 的父 `上半身`）才落 root-map。
                # 旧版按 `--chain` 顺序父连子，遇到 G03→{G04, G05} 这种**分叉**会挂错，四十八轮改。
                if ref_parent in eb:
                    b.parent = eb[ref_parent]
                elif ref_parent in root_map and root_map[ref_parent] in eb:
                    b.parent = eb[root_map[ref_parent]]
                else:
                    raise SystemExit("CHAIN-ROOT %s 的参照父 %r 未建且未给 --root-map" % (n, ref_parent))
                b.use_connect = False
            elif prev is not None:
                b.parent = eb[prev]
                b.use_connect = False
            else:
                pname = root_map.get(ref_parent, root_map.get("", ""))
                if pname and pname in eb:
                    b.parent = eb[pname]
                else:
                    raise SystemExit("CHAIN-ROOT 未指定 %s 的落点（--root-map %s=DEF-...）" % (n, ref_parent))
            b.use_deform = True
            prev = n
            if n not in made:
                made.append(n)
    bpy.ops.object.mode_set(mode='OBJECT')
    print("CHAIN made=%d %s" % (len(made), made))

    if bind_part:
        ob = bpy.data.objects.get(bind_part)
        if ob is None:
            raise SystemExit("CHAIN-PART 没有件 %s" % bind_part)
        segs = [(n, REF[n][0], REF[n][1]) for n in made if n.startswith("Torpedo")]

        def _seg_d(p, h, t):
            v = t - h
            if v.length < 1e-9:
                return (p - h).length
            u = max(0.0, min(1.0, (p - h).dot(v) / v.length_squared))
            return (p - (h + v * u)).length

        for g in list(ob.vertex_groups):
            if g.name in made:
                ob.vertex_groups.remove(g)
        groups = {n: ob.vertex_groups.new(name=n) for n, _h, _t in segs}
        counts = {n: 0 for n, _h, _t in segs}
        mats = [v.groups[:] for v in ob.data.vertices]
        for vi, v in enumerate(ob.data.vertices):
            p = ob.matrix_world @ v.co
            best = min(segs, key=lambda s: _seg_d(p, s[1], s[2]))
            for g in ob.vertex_groups:
                if g.name in made and g.index < len(ob.vertex_groups):
                    pass
            groups[best[0]].add([vi], 1.0, 'REPLACE')
            counts[best[0]] += 1
        # 清掉这些顶点上除分段骨以外的旧权重
        keep = set(made)
        for vi in range(len(ob.data.vertices)):
            for g in list(ob.data.vertices[vi].groups):
                name = ob.vertex_groups[g.group].name
                if name not in keep and g.weight > 0:
                    ob.vertex_groups[name].remove([vi])
        print("CHAIN seg counts=%s" % sorted(counts.items(), key=lambda kv: kv[1]))
        if expect:
            bad = [kv for kv in counts.items() if abs(kv[1] - expect) > max(2, expect * 0.02)]
            if bad:
                raise SystemExit("CHAIN-SEG 分段数与参照不符 %s（参照每段 146）" % bad)

    bpy.ops.wm.save_as_mainfile(filepath=out)
    print("CHAIN saved", out)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else sys.argv[1:]))
