"""ARP（Auto-Rig Pro）对照实验：把 ARP 生成的整套人形骨架套到已交付的同一份网格上。

为什么要这么比：100-AUTORIG_TRIALS.md 已经证明 Rigify 版在这份 1.43 m 单壳网格上比自建 24 骨差，
但那次比较的两个版本网格不同（Rigify 版是另一份分件）。这次固定变量：

  同一份网格（莲 3 个 mesh，75k 顶点） + 同一个闸门（glb_probe.py，量 GLB） + 只换骨架/权重来源

三角关系：
  自建 24 骨（交付） / Rigify 31 DEF（已有） / ARP 人形（本脚本）

用法：
  blender -b "莲-50k-最终绑定.blend" --python _rigcheck/arp_trial.py -- \
      --out-blend legacy/lian_graft/_arp_lian.blend --out-glb legacy/lian_graft/_arp_lian.glb [--no-fingers]

参数：
  --no-fingers  把手指参考骨连同 *_ref 链一起删掉（拟物手角色更贴近自建 24 骨的预算）；
                默认保留并按手掌坐标系刚体重映射，等价于「用户直接点 Match to Rig」拿到的东西。

注意（踩过的坑）：
  * 不要在脚本里 read_factory_settings：会把 addon 一起卸掉，bpy.ops.arp.* 当场消失。
  * append_arp 会在成功创建骨架之后仍抛 RuntimeError（custom shape / prefs 缺项），
    所以按「对象是否存在」判断成功，不按返回值。
"""
import sys
import traceback

import bpy
import addon_utils
from mathutils import Matrix, Vector

import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from core.cli import payload as _argv  # noqa: E402

# 自建 24 骨 → ARP 参考骨的对应关系。ARP 的 spine 是两段（spine_01/02），我们的是
# Hips/Spine/Chest 三段，所以按「关节位置」对齐而不是按名字：Hips 底 → Spine 顶喂 spine_01。
CORE = {
    "root_ref.x":        ("Root", "head", "Root", "tail"),
    "spine_01_ref.x":    ("Hips", "head", "Spine", "tail"),
    "spine_02_ref.x":    ("Spine", "tail", "Chest", "tail"),
    "neck_ref.x":        ("Chest", "tail", "Neck", "tail"),
    "head_ref.x":        ("Neck", "tail", "Head", "tail"),
}
for s, S in ((".l", "L"), (".r", "R")):
    CORE.update({
        f"shoulder_ref{s}": (f"Shoulder.{S}", "head", f"UpperArm.{S}", "head"),
        f"arm_ref{s}":      (f"UpperArm.{S}", "head", f"ForeArm.{S}", "head"),
        f"forearm_ref{s}":  (f"ForeArm.{S}", "head", f"Hand.{S}", "head"),
        f"hand_ref{s}":     (f"Hand.{S}", "head", f"Hand.{S}", "tail"),
        f"thigh_ref{s}":    (f"Thigh.{S}", "head", f"Shin.{S}", "head"),
        f"leg_ref{s}":      (f"Shin.{S}", "head", f"Foot.{S}", "head"),
        f"foot_ref{s}":     (f"Foot.{S}", "head", f"Toe.{S}", "head"),
        f"toes_ref{s}":     (f"Toe.{S}", "head", f"Toe.{S}", "tail"),
    })

FINGER_PREFIX = ("pinky", "ring", "middle", "index", "thumb")


def log(msg):
    print(f"ARP|{msg}")


def capture_rig(arm):
    d = {}
    for b in arm.data.bones:
        d[b.name] = {
            "head": b.head_local.copy(),
            "tail": b.tail_local.copy(),
            "parent": b.parent.name if b.parent else None,
        }
    return d


def strip_old_rig(arm, meshes):
    """删掉旧骨架/修改器/顶点组：让 ARP 从零算权重，别混进我们的结果。"""
    for ob in meshes:
        for m in list(ob.modifiers):
            if m.type in {"ARMATURE", "CORRECTIVE_SMOOTH"}:
                ob.modifiers.remove(m)
        ob.vertex_groups.clear()
        # 只解除父子关系，必须保留世界矩阵：莲的三个 mesh 里 Head 是 0.46x、Top 是 0.8x，
        # 直接写 Identity 会把头放大 2.17 倍、上身放大 1.25 倍（首次跑就踩了，
        # 量出来 height 1.238 m 而不是 1.431 m，闸门线跟着变小，整组数字作废）。
        mw = ob.matrix_world.copy()
        ob.parent = None
        ob.matrix_world = mw
    bpy.data.objects.remove(arm, do_unlink=True)
    log(f"stripped_old_rig meshes={len(meshes)}")


def ref_matrix(hand_head, hand_tail, preset_head, preset_tail):
    """手掌局部坐标系 → 目标手掌局部坐标系 的相似变换。

    手指参考骨没有对应源骨（角色是拟物手），直接把预设的排布刚体映射进我们的手掌：
    轴向对齐 + 按手长等比缩放。这样手指至少落在网格里，不会留在 1.8 m 人形的原位。
    """
    src = preset_tail - preset_head
    dst = hand_tail - hand_head
    if src.length < 1e-9 or dst.length < 1e-9:
        return None
    scale = dst.length / src.length
    # 用一个稳定副轴建正交基：绕手轴滚动的自由度对手指排布影响小，取 Z 作参考轴即可。
    def frame(axis):
        x = axis.normalized()
        aux = Vector((0.0, 0.0, 1.0))
        if abs(x.dot(aux)) > 0.95:
            aux = Vector((0.0, 1.0, 0.0))
        y = (aux - x * aux.dot(x)).normalized()
        z = x.cross(y)
        m = Matrix((x, y, z)).transposed().to_4x4()
        return m
    Rs, Rd = frame(src), frame(dst)
    T = Matrix.Translation(dst_head := hand_head) @ Rd @ Matrix.Scale(scale, 4) @ Rs.transposed() @ Matrix.Translation(-preset_head)
    return T


def fit_refs(rig, old, keep_fingers=True):
    bpy.context.view_layer.objects.active = rig
    for ob in bpy.context.selected_objects:
        ob.select_set(False)
    rig.select_set(True)
    bpy.ops.object.mode_set(mode="EDIT")
    eb = rig.data.edit_bones

    covered = set()
    for ref_name, (src, a, src2, b) in CORE.items():
        rb = eb.get(ref_name)
        if rb is None:
            log(f"MISSING_REF {ref_name}")
            continue
        head = old[src][a].copy()
        tail = old[src2][b].copy()
        if (tail - head).length < 1e-5:          # 零长骨会让 ARP 生成失败
            tail = head + Vector((0.0, 0.0, 0.01))
        rb.head, rb.tail = head, tail
        covered.add(ref_name)

    # 脚掌滚动用的辅助参考骨：按 foot/toes 的比例插值，别留在预设原位（z≈0 但 x≈±0.24）
    for s in (".l", ".r"):
        foot = eb.get(f"foot_ref{s}")
        toes = eb.get(f"toes_ref{s}")
        if not foot or not toes:
            continue
        d = toes.head - foot.head
        for name, t in ((f"foot_bank_01_ref{s}", 0.35), (f"foot_bank_02_ref{s}", 0.7), (f"foot_heel_ref{s}", 0.0)):
            b = eb.get(name)
            if b:
                p = foot.head + d * t + Vector((0.0, 0.0, -0.055))
                b.head = p
                b.tail = p + Vector((0.0, 0.03, 0.0))
                covered.add(name)

    # 手指
    removed_fingers = 0
    for s, S in ((".l", "L"), (".r", "R")):
        hand_ref = eb.get(f"hand_ref{s}")
        if not hand_ref:
            continue
        preset_head = Vector(old.get("_preset_hand_head" + s, (0, 0, 0)))
        preset_tail = Vector(old.get("_preset_hand_tail" + s, (0, 0, 0)))
        T = ref_matrix(hand_ref.head.copy(), hand_ref.tail.copy(), preset_head, preset_tail)
        fingers = [b for b in eb if b.name.endswith(f"_ref{s}") and b.name.split("1")[0].startswith(FINGER_PREFIX)]
        if not keep_fingers:
            for b in fingers:
                eb.remove(b)
                removed_fingers += 1
            continue
        if T is None:
            continue
        for b in fingers:
            b.head = T @ b.head
            b.tail = T @ b.tail
        covered.update(b.name for b in fingers)

    bpy.ops.object.mode_set(mode="OBJECT")
    log(f"fit_refs covered={len(covered)} removed_fingers={removed_fingers}")
    return removed_fingers


def dump_structure(rig, tag):
    bones = rig.data.bones
    deform = [b for b in bones if b.use_deform]
    cons = {}
    for pb in rig.pose.bones:
        for c in pb.constraints:
            cons[c.type] = cons.get(c.type, 0) + 1
    log(f"{tag} bones={len(bones)} deform={len(deform)} constraints={cons}")
    log(f"{tag} deform_names={[b.name for b in deform]}")


def weight_hist(meshes):
    hist = {}
    zero = 0
    for ob in meshes:
        for v in ob.data.vertices:
            n = len([g for g in v.groups if g.weight > 1e-5])
            hist[n] = hist.get(n, 0) + 1
            if n == 0:
                zero += 1
    log(f"weights influences={dict(sorted(hist.items()))} zero={zero}")


def ops_ready():
    """bpy.ops.<ns> 的 hasattr 不可靠（懒命名空间恒真），必须 get_rna_type() 才算真注册。"""
    try:
        bpy.ops.arp.match_to_rig.get_rna_type()
        return True
    except Exception:
        return False


def enable_arp():
    """ARP 的 register 链会在「受限上下文」里读 bpy.context.active_object，偶尔第一次 import 就炸。

    实测同一条命令两次跑，一次成功一次 `_RestrictContext has no attribute active_object`，
    所以这里最多试三次，并以「算子是否真的可达」为成功判据，不看 addon_utils 的返回值。
    """
    if ops_ready():
        log("arp already enabled")
        return True
    # `-b` 下偶发 "No module named 'auto_rig_pro'"：addons 目录不在 sys.path 里。
    # 优先用项目 sandbox 里那份（见 arp_headless_patch.py 的说明），再退到用户脚本目录。
    import os
    cands = []
    _env = os.environ.get("ARP_ADDON_DIR")
    if _env:
        cands.append(_env)
    cands.append(os.path.join(bpy.utils.user_resource("SCRIPTS"), "addons"))
    cands += [os.path.join(p, "addons") for p in bpy.utils.script_paths()]
    for c in cands:
        if os.path.isdir(c) and c not in sys.path:
            sys.path.insert(0, c)
            log(f"sys.path += {c}")
    for i in range(3):
        try:
            addon_utils.enable("auto_rig_pro", default_set=True)
        except Exception as e:
            log(f"enable attempt{i + 1} raised {type(e).__name__}")
        if ops_ready():
            log("arp enabled")
            return True
        bpy.context.view_layer.update()
    log("FATAL arp not enabled")
    return False


def main():
    argv = _argv()
    out_blend = argv[argv.index("--out-blend") + 1] if "--out-blend" in argv else ""
    out_glb = argv[argv.index("--out-glb") + 1] if "--out-glb" in argv else ""
    keep_fingers = "--no-fingers" not in argv

    if "--blend" in argv:                        # 在脚本里开文件，保证 enable 时上下文是正常的
        bpy.ops.wm.open_mainfile(filepath=argv[argv.index("--blend") + 1])
    if not enable_arp():
        return

    arms = [o for o in bpy.data.objects if o.type == "ARMATURE"]
    meshes = [o for o in bpy.data.objects if o.type == "MESH" and len(o.data.vertices) > 1000]
    old_arm = arms[0]
    old = capture_rig(old_arm)
    # 预设手掌坐标（append 之前记下来，用来给手指做刚体映射）
    strip_old_rig(old_arm, meshes)

    try:
        bpy.ops.arp.append_arp(rig_preset="human")
    except Exception as e:                       # 创建成功后仍可能抛，按对象判断
        log(f"append_arp_raised {type(e).__name__} (继续，看对象是否已创建)")
    rig = bpy.data.objects.get("rig")
    if rig is None:
        log("FATAL no rig object")
        return

    # 记录预设手掌位置（用于手指映射）
    bpy.context.view_layer.objects.active = rig
    bpy.ops.object.mode_set(mode="EDIT")
    for s in (".l", ".r"):
        b = rig.data.edit_bones.get(f"hand_ref{s}")
        if b:
            old["_preset_hand_head" + s] = tuple(b.head)
            old["_preset_hand_tail" + s] = tuple(b.tail)
    bpy.ops.object.mode_set(mode="OBJECT")

    fit_refs(rig, old, keep_fingers=keep_fingers)

    bpy.context.view_layer.objects.active = rig
    try:
        bpy.ops.arp.match_to_rig()
        log("match_to_rig OK")
    except Exception:
        log("match_to_rig FAILED")
        traceback.print_exc()
        return

    dump_structure(rig, "after_match")

    if "--dry" in argv:                          # 只验骨架生成，不绑权重（先跑通 API 再上重活）
        if out_blend:
            bpy.ops.wm.save_as_mainfile(filepath=bpy.path.abspath(out_blend))
        log("dry_run_stop")
        return

    # 绑定：ARP 要求先选网格、最后选骨架为 active
    # 这里不用 bpy.ops.object.select_all：match_to_rig 结束后可能停在 POSE 模式，
    # 该算子的 poll 会拒绝（"context is incorrect"），直接改选择集更稳。
    if bpy.context.object and bpy.context.object.mode != "OBJECT":
        bpy.ops.object.mode_set(mode="OBJECT")
    for ob in bpy.data.objects:
        ob.select_set(False)
    for ob in meshes:
        ob.select_set(True)
    rig.select_set(True)
    bpy.context.view_layer.objects.active = rig
    t = None
    try:
        bpy.ops.arp.bind_to_rig("EXEC_DEFAULT")
        log("bind_to_rig OK")
    except Exception:
        log("bind_to_rig FAILED")
        traceback.print_exc()

    for ob in meshes:
        mods = [(m.type, getattr(m, "object", None) and m.object.name) for m in ob.modifiers]
        log(f"mesh {ob.name} verts={len(ob.data.vertices)} vgroups={len(ob.vertex_groups)} mods={mods}")
    weight_hist(meshes)
    dump_structure(rig, "final")

    if out_blend:
        bpy.ops.wm.save_as_mainfile(filepath=bpy.path.abspath(out_blend))
        log(f"saved {out_blend}")
    if out_glb:
        bpy.ops.export_scene.gltf(filepath=bpy.path.abspath(out_glb), export_format="GLB")
        log(f"exported {out_glb}")


if __name__ == "__main__":
    main()
