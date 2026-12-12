"""把裙链 3 节改 N 节：重建骨骼 + 按弧长重叠分配权重 + 保留 spring 对象（collider uuid 引用不重建）。

用法：
  blender -b <in.blend> --factory-startup -P skirt_chain5.py -- <out.blend> [N]

为什么不是"重建 8 条 spring"：spring 的 collider group 引用按 uuid 在加载时解析，
重建 spring 对象会丢引用（两趟 uuid 才能回填）；这里只清空 joints 再按新骨重填，
spring 对象本身不动，引用与 center 原样保留。
"""
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import bpy
import addon_utils
import re
import sys

addon_utils.enable("bl_ext.user_default.vrm", default_set=True, persistent=True)

argv = sys.argv[sys.argv.index("--") + 1:]
OUT = argv[0]
N = int(argv[1]) if len(argv) > 1 else 5

arm = next(o for o in bpy.data.objects if o.type == "ARMATURE")
old = {}
pat = re.compile(r"^SKIRT-(\d)-(\d)$")
for b in arm.data.bones:
    m = pat.match(b.name)
    if m:
        old.setdefault(int(m.group(1)), {})[int(m.group(2))] = b

chains = sorted(old)
NC = {c: len(old[c]) for c in chains}
assert chains and len(set(NC.values())) == 1, "裙链节数不一致: %s" % NC
NCOLD = NC[chains[0]]

# 世界系折线（骨骼矩阵已是世界系，arm 在原点）
path = {}
for c in chains:
    pts = [arm.matrix_world @ old[c][0].head_local]
    for k in range(NCOLD):
        pts.append(arm.matrix_world @ old[c][k].tail_local)
    path[c] = pts


def arc(pts):
    s = [0.0]
    for a, b in zip(pts, pts[1:]):
        s.append(s[-1] + (b - a).length)
    return s


def lerp(a, b, t):
    return a.lerp(b, t)


def point_at(pts, s, s_all, d):
    for i in range(len(s) - 1):
        if s[i] <= d <= s[i + 1] or i == len(s) - 2:
            span = s[i + 1] - s[i]
            t = 0.0 if span <= 1e-9 else (d - s[i]) / span
            return lerp(pts[i], pts[i + 1], max(0.0, min(1.0, t)))
    return pts[-1]


# ---------- 权重：旧骨区间 → 新骨区间 按重叠比例分配 ----------
mapped = {}  # (chain, newidx) -> 权重总量统计
for ob in [o for o in bpy.data.objects if o.type == "MESH"]:
    idx_by_name = {g.name: g.index for g in ob.vertex_groups}
    old_cols = {}
    for c in chains:
        for k in range(NCOLD):
            n = "SKIRT-%d-%d" % (c, k)
            if n in idx_by_name:
                old_cols[(c, k)] = idx_by_name[n]
    if not old_cols:
        continue
    new_names = ["SKIRT5-%d-%d" % (c, k) for c in chains for k in range(N)]
    new_gi = {n: (ob.vertex_groups.get(n) or ob.vertex_groups.new(name=n)).index for n in new_names}
    for v in ob.data.vertices:
        touches = [(g.group, g.weight) for g in v.groups if any(g.group == gi for gi in old_cols.values())]
        if not touches:
            continue
        add = {}
        for gi, w in touches:
            ck = next(k for k, val in old_cols.items() if val == gi)
            c, k = ck
            s = arc(path[c])
            total = s[-1]
            lo, hi = s[k], s[k + 1]
            seg = total / N
            for j in range(N):
                a, b = j * seg, (j + 1) * seg
                ov = min(hi, b) - max(lo, a)
                if ov > 1e-9:
                    add[(c, j)] = add.get((c, j), 0.0) + w * ov / (hi - lo)
        ssum = sum(add.values())
        if ssum <= 0:
            continue
        for (c, j), w in add.items():
            if w / ssum > 1e-4:
                ob.vertex_groups[new_gi["SKIRT5-%d-%d" % (c, j)]].add([v.index], w / ssum, "REPLACE")
                mapped[(c, j)] = mapped.get((c, j), 0) + 1

# ---------- 建新骨 → 删旧骨 → 改名 ----------
bpy.context.view_layer.objects.active = arm
bpy.ops.object.mode_set(mode="EDIT")
eb = arm.data.edit_bones
for c in chains:
    pts, s = path[c], arc(path[c])
    total = s[-1]
    for j in range(N):
        b = eb.new("SKIRT5-%d-%d" % (c, j))
        b.head = point_at(pts, s, s, total * j / N)
        b.tail = point_at(pts, s, s, total * (j + 1) / N)
        b.roll = 0.0
        b.use_deform = True
        # roll 跟随所覆盖旧骨的 Z 轴（全 0 会让相邻骨的局部旋转出现 180° 翻，弹簧会漂）
        mid = total * (j + 0.5) / N
        k = min(NCOLD - 1, max(0, sum(1 for _s in s[1:NCOLD] if mid > _s)))
        zb = (arm.matrix_world @ old[c][k].matrix_local).to_3x3().col[2]
        b.align_roll(zb)
    eb["SKIRT5-%d-0" % c].parent = eb["SKIRT-ROOT"]
for c in chains:
    for j in range(1, N):
        eb["SKIRT5-%d-%d" % (c, j)].parent = eb["SKIRT5-%d-%d" % (c, j - 1)]
        eb["SKIRT5-%d-%d" % (c, j)].use_connect = True
for b in [x for x in eb if pat.match(x.name)]:
    eb.remove(b)
for c in chains:
    for j in range(N):
        eb["SKIRT5-%d-%d" % (c, j)].name = "SKIRT-%d-%d" % (c, j)
bpy.ops.object.mode_set(mode="OBJECT")

# 旧顶点组清掉（名字已与骨同名，先删旧再改名）
for ob in [o for o in bpy.data.objects if o.type == "MESH"]:
    for c in chains:
        for k in range(NCOLD):
            g = ob.vertex_groups.get("SKIRT-%d-%d" % (c, k))
            if g is not None:
                ob.vertex_groups.remove(g)
    for c in chains:
        for j in range(N):
            g = ob.vertex_groups.get("SKIRT5-%d-%d" % (c, j))
            if g is not None:
                g.name = "SKIRT-%d-%d" % (c, j)

# ---------- spring：清 joints 重填（保留 spring 对象与 collider 引用） ----------
sb = arm.data.vrm_addon_extension.spring_bone1
for s in [x for x in sb.springs if x.name.startswith("SKIRT_")]:
    c = int(s.name.split("_")[1])
    proto = s.joints[0]
    keep = (proto.stiffness, proto.drag_force, proto.gravity_power, proto.hit_radius)
    s.joints.clear()
    for j in range(N):
        jt = s.joints.add()
        jt.node.bone_name = "SKIRT-%d-%d" % (c, j)
        jt.stiffness, jt.drag_force, jt.gravity_power, jt.hit_radius = keep
    print("CHAIN %s joints=%d" % (s.name, len(s.joints)))

print("BONES skirt=%d" % len([b for b in arm.data.bones if b.name.startswith("SKIRT-")]))
print("TOUCH parts=%s" % {o.name: sum(1 for c in chains for j in range(N) if (c, j) in mapped) for o in bpy.data.objects if o.type == "MESH"})
bpy.ops.wm.save_as_mainfile(filepath=OUT)
print("DONE %s N=%d" % (OUT, N))
