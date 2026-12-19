"""挂件链建骨：从参照取 rest，建成**可蒙皮的分段刚性链**（2026-12-10 四十四轮）

用法: ... -- <our.blend> <out.blend> <ref.pmx> --chain G06_L:G07_L:G08_L:G09_L:G10_L:Torpedo_L_04:Torpedo_L_05:Torpedo_L_06
              [--chain (右侧同理)] [--root-map 上半身2=DEF-spine.002] [--bind-part Torpedo]
              [--bind-bones G06_L,...] [--expect-seg 146] [--replace] [--sequential-parent]

口径（第四十四轮实测改的）：
  · 原件 876 个挂架顶点反查 d=0.00mm，骨名分布 **6 根 × 146 顶点整**（`Torpedo_L/R_04..06`），
    也就是作者把挂件切成 6 段、每段一根骨、每段 1.0 刚性——不是软体。
  · 所以「零权重语义骨」这一版**不够**：spring 挂在零权重骨上摆，几何一点不动，等于没做物理。
    正确落法是 16 根骨全建、其中 6 根分段骨吃这 876 顶点的**刚性分段**（按最近骨段，不碰其它件）。
  · 单骨吃整件（`DEF-pelvis.SIDE`）在抬臂/抬腿两个静态姿态下已经把偏差清成 0，所以分段**不改形变**，
    改的是 spring 有没有东西可摆；这条要一起在文档里说清，别让人以为分段是修形变。

父链：参照里 `G06` 的父是 `G05`（那串我们还没建），按 `--root-map` 落到我们已有的最近祖先
（默认 `DEF-spine.002`）。其余骨**默认按参照父表自动挂**（--parent-auto 已是默认，锐评整改 P1：
旧版默认按 --chain 顺序父连子，四十八轮已记录的 G03→{G04,G05} 分叉挂错仍会触发）；
要退回顺序串联请显式 `--sequential-parent`。建骨分**两阶段**（先全部建骨、再统一挂父），
不依赖 --chain 的输入顺序，参照父骨排在后文也能挂上。
零权重保护：建骨全程不碰任何顶点组，除非显式 `--bind-part`。

锐评整改（2026-12-19）P0：
  - 绑定清理只删**形变骨顶点组**（armature 里的 use_deform 骨同名组），不再无差别清掉遮罩/布料固定组等非蒙皮组；
  - 分段骨选择不再写死 `startswith("Torpedo")`：用 `--bind-bones` 显式指定，缺省 = 全部本次新建的骨；
  - 坐标空间显式转换：参照骨 rest 先在参照骨架世界空间取点，再转到目标骨架局部空间（含 roll 朝向）；
  - 目标骨架已有同名骨默认拒绝改写（`--replace` 才覆盖），输出路径与输入相同直接拒绝；
  - 绑定后校验：每顶点对分段骨权重和 == 1、且归属确为最近骨段；清理无用残留代码；
  - 点-骨段距离统一走 chain_common.point_seg_dist（转发 core.geom.seg_dist，不再自带 _seg_d）。
"""
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import sys, os  # noqa: E402

import bpy  # noqa: E402
import numpy as np  # noqa: E402
from mathutils import Vector  # noqa: E402
from chain import chain_common as CC  # noqa: E402


def _ref_rest(pmx, names):
    """读参照 PMX：返回 {骨名: (head_world, tail_world, zaxis_world, 参照父名)}。"""
    bpy.ops.wm.read_factory_settings(use_empty=True)
    import addon_utils
    addon_utils.enable("mmd_tools", default_set=False, persistent=True)
    bpy.ops.mmd_tools.import_model(filepath=pmx, scale=0.08,
                                   types={'MESH', 'ARMATURE', 'MORPHS'}, clean_model=True)
    arm = [o for o in bpy.data.objects if o.type == 'ARMATURE'][0]
    M = arm.matrix_world.copy()
    R3 = M.to_3x3()
    out = {}
    for n in names:
        b = arm.data.bones.get(n)
        if b is None:
            raise SystemExit("CHAIN-MISSING 参照里没有骨 %s" % n)
        out[n] = (M @ Vector(b.head_local), M @ Vector(b.tail_local),
                  (R3 @ Vector(b.z_axis)).normalized(), b.parent.name if b.parent else "")
    return out


def create_chain_bones(arm, REF, chains, root_map, parent_auto=True, replace=False):
    """两阶段建骨：阶段 1 只建骨（坐标从参照世界空间转到目标骨架局部空间），阶段 2 统一挂父。"""
    inv = arm.matrix_world.inverted()
    inv3 = inv.to_3x3()
    bpy.context.view_layer.objects.active = arm
    bpy.ops.object.mode_set(mode='EDIT')
    eb = arm.data.edit_bones
    made, ref_parent_of = [], {}
    for chain in chains:
        for n in chain:
            h_w, t_w, rz_w, ref_parent = REF[n]
            if eb.get(n) is not None and not replace:
                raise SystemExit("CHAIN-EXISTS 目标骨架已有骨 %s（确认要改写请加 --replace）" % n)
            b = eb.get(n) or eb.new(n)
            b.head = inv @ h_w
            b.tail = inv @ t_w
            b.align_roll(inv3 @ rz_w)
            b.use_deform = True
            ref_parent_of[n] = ref_parent
            if n not in made:
                made.append(n)
    for chain in chains:
        prev = None
        for n in chain:
            b = eb[n]
            ref_parent = ref_parent_of[n]
            if parent_auto:
                if ref_parent in eb:
                    b.parent = eb[ref_parent]
                elif ref_parent in root_map and root_map[ref_parent] in eb:
                    b.parent = eb[root_map[ref_parent]]
                else:
                    raise SystemExit("CHAIN-ROOT %s 的参照父 %r 未建且未给 --root-map" % (n, ref_parent))
            elif prev is not None:
                b.parent = eb[prev]
            else:
                pname = root_map.get(ref_parent, root_map.get("", ""))
                if pname and pname in eb:
                    b.parent = eb[pname]
                else:
                    raise SystemExit("CHAIN-ROOT 未指定 %s 的落点（--root-map %s=DEF-...）" % (n, ref_parent))
            b.use_connect = False
            prev = n
    bpy.ops.object.mode_set(mode='OBJECT')
    return made


def bind_part(ob, arm, made, REF, bind_names, expect=0):
    """刚性分段绑定：最近骨段 1.0；只清理形变骨旧权重（非蒙皮顶点组不碰）；写后回读校验。

    性能：最近段计算/顶点组写入/旧权重清理全部向量化或按组批量，避免大网格逐顶点 bpy 调用。"""
    unknown = [n for n in bind_names if n not in REF or n not in made]
    if unknown:
        raise SystemExit("CHAIN-BIND 绑定骨不在本次 --chain 新建骨里：%s" % ",".join(unknown))
    if not bind_names:
        raise SystemExit("CHAIN-BIND 没有可用的分段骨（--bind-bones 为空且本次未建骨）")
    seen_bind, dup = set(), set()
    for n in bind_names:
        if n in seen_bind:
            dup.add(n)
        seen_bind.add(n)
    if dup:
        raise SystemExit("CHAIN-BIND 绑定骨重复：%s" % ",".join(sorted(dup)))
    inv = np.array(arm.matrix_world.inverted(), dtype=np.float64)
    def _local(p):
        return inv[:3, :3] @ np.asarray(p, dtype=np.float64) + inv[:3, 3]
    segs = [(n, _local(REF[n][0]), _local(REF[n][1])) for n in bind_names]
    for g in list(ob.vertex_groups):
        if g.name in made:
            ob.vertex_groups.remove(g)
    groups = {n: ob.vertex_groups.new(name=n) for n, _h, _t in segs}
    deform_arm = {b.name for b in arm.data.bones if b.use_deform}
    P = CC.mesh_coords_in_space(ob, arm)            # 骨架局部空间，与 segs 同一空间
    nv = len(P)
    best = (np.argmin(np.stack([CC.seg_project(P, h, t)[0] for _n, h, t in segs], axis=1), axis=1)
            if nv else np.zeros(0, dtype=int))
    seg_names = [s[0] for s in segs]
    cnt = np.bincount(best, minlength=len(segs)) if nv else np.zeros(len(segs), dtype=int)
    counts = {n: int(cnt[k]) for k, n in enumerate(seg_names)}
    for k, n in enumerate(seg_names):
        if counts[n]:
            groups[n].add(np.nonzero(best == k)[0].tolist(), 1.0, 'REPLACE')
    # 权重矩阵一次读全（只读形变组 + 本次绑定组），清理与回读校验都走 numpy，避免逐顶点 bpy 调用
    from core.weight import weight_matrix
    gi_map = {g.name: g.index for g in ob.vertex_groups
              if g.name in deform_arm or g.name in groups}
    keep = set(made)
    _order, W = weight_matrix(ob.data, gi_map)
    col = {n: j for j, n in enumerate(_order)}
    for n, j in col.items():
        if n in keep or n not in deform_arm:
            continue
        idx = np.nonzero(W[:, j] > 0)[0]
        if len(idx):
            vg = ob.vertex_groups.get(n)
            if vg is not None:
                vg.remove(idx.tolist())
    print("CHAIN seg counts=%s" % sorted(counts.items(), key=lambda kv: kv[1]))
    _order, W = weight_matrix(ob.data, gi_map)       # 清理后回读实际落盘状态再验
    col = {n: j for j, n in enumerate(_order)}
    segW = W[:, [col[n] for n in seg_names]]
    bad_w = np.nonzero(np.abs(segW.sum(axis=1) - 1.0) > 1e-4)[0]
    other_cols = [j for n, j in col.items() if n in deform_arm and n not in groups]
    bad_left = (np.nonzero(np.any(W[:, other_cols] > 0, axis=1))[0]
                if other_cols else np.zeros(0, dtype=int))
    nz = (segW > 0).sum(axis=1)
    owner = np.argmax(segW, axis=1)
    bad_near = np.nonzero((nz != 1) | (owner != best))[0]
    if len(bad_w) or len(bad_left) or len(bad_near):
        raise SystemExit("CHAIN-BIND-VERIFY 绑定回读校验失败：权重和异常 %d 顶点 / 残留形变权重 %d / 归属非最近 %d"
                         % (len(bad_w), len(bad_left), len(bad_near)))
    if expect:
        bad = [kv for kv in counts.items() if abs(kv[1] - expect) > max(2, expect * 0.02)]
        if bad:
            raise SystemExit("CHAIN-SEG 分段数与参照不符 %s（参照每段 146）" % bad)
    return counts


def main(argv):
    src, out, pmx = argv[0], argv[1], argv[2]
    chains, root_map = [], {}
    bind_part_name, bind_bones, expect, parent_auto, replace = "", [], 0, True, False
    i = 3
    while i < len(argv):
        a = argv[i]
        if a == "--chain":
            chains.append(argv[i + 1].split(":")); i += 2
        elif a == "--root-map":
            k, v = argv[i + 1].split("=", 1)
            root_map[k] = v; i += 2
        elif a == "--parent-auto":
            parent_auto = True; i += 1
        elif a == "--sequential-parent":
            parent_auto = False; i += 1
        elif a == "--bind-part":
            bind_part_name = argv[i + 1]; i += 2
        elif a == "--bind-bones":
            bind_bones = [x for x in argv[i + 1].split(",") if x]; i += 2
        elif a == "--expect-seg":
            expect = int(argv[i + 1]); i += 2
        elif a == "--replace":
            replace = True; i += 1
        else:
            i += 1
    if not chains:
        raise SystemExit("用法错误：至少给一条 --chain")
    if os.path.realpath(src) == os.path.realpath(out):
        raise SystemExit("CHAIN-OVERWRITE 拒绝覆盖输入资产：%s（另给 out.blend）" % out)
    names = [n for c in chains for n in c]
    REF = _ref_rest(pmx, names)

    bpy.ops.wm.open_mainfile(filepath=src)
    arm = [o for o in bpy.data.objects if o.type == 'ARMATURE'][0]
    made = create_chain_bones(arm, REF, chains, root_map, parent_auto=parent_auto, replace=replace)
    print("CHAIN made=%d %s parent_auto=%s" % (len(made), made, parent_auto))

    if bind_part_name:
        ob = bpy.data.objects.get(bind_part_name)
        if ob is None:
            raise SystemExit("CHAIN-PART 没有件 %s" % bind_part_name)
        bind_names = bind_bones or made
        bind_part(ob, arm, made, REF, bind_names, expect=expect)

    bpy.ops.wm.save_as_mainfile(filepath=out)
    print("CHAIN saved", out)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []))