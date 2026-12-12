"""骨架/权重快照与差分断言：加骨前先钉住"只增不改、非目标件逐位不变"（2026-12-10 四十二轮）

用法:
  ... -- <blend> --dump out.json                        # Blender 里 dump
  python _rigcheck/rig_snapshot.py diff a.json b.json [--allow-add 16] [--allow-part PREFIX ...]

为什么要：加 16 根挂件骨会改变顶点组列表长度与索引，**按下标比会假绿**——权重值没变，
序列化数组却漂了。所以快照按 **(骨名 → 权重) 字典**存，差分按名字比；骨表另存 rest
（head/tail/parent），断言"只增不改"。

两个方向都锁：
  · `--allow-add N`：新增骨数必须 ≤N（默认 0），且**不许删骨、不许改 rest**；
  · `--allow-part`：权重变化只许出现在这些前缀的件上，其它件出现任何一位差异即 FAIL。
diff 退出码 0 = 符合断言，1 = 违约（打印件名/顶点数/新增骨名）。

配套：dump 结果里也存每件顶点数，改骨前后若件数变了（part_split 重跑）当场报出来，
避免"件被我拆了还说自己没动权重"。
"""
import json
import sys
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import os as _os, sys as _sys  # noqa: E402
from rigcheck_util import write_json, read_json  # noqa: E402


def dump(blend, out):
    import bpy

    bpy.ops.wm.open_mainfile(filepath=blend)
    # 多骨架资产（Koharu 有 metarig 29 骨 + refit 222 骨）取 `[0]` 会快照错骨架：
    # 按 DEF- 形变骨数取多的那根，与 glb_export 的选件口径一致。
    arms = [o for o in bpy.data.objects if o.type == 'ARMATURE']
    arm = max(arms, key=lambda a: sum(1 for b in a.data.bones if b.use_deform and b.name.startswith("DEF-")))
    bones = {}
    for b in arm.data.bones:
        bones[b.name] = {
            "head": [round(float(x), 6) for x in b.head_local],
            "tail": [round(float(x), 6) for x in b.tail_local],
            "parent": b.parent.name if b.parent else "",
        }
    parts = {}
    for ob in bpy.data.objects:
        if ob.type != 'MESH' or not len(ob.data.vertices):
            continue
        gi = {g.index: g.name for g in ob.vertex_groups}
        vs = []
        for v in ob.data.vertices:
            vs.append(sorted([gi[g.group], round(float(g.weight), 6)]
                             for g in v.groups if g.weight > 1e-4))
        parts[ob.name] = {"n": len(vs), "w": vs}
    write_json(out, {"blend": blend, "bones": bones, "parts": parts})
    print("SNAP dumped bones=%d parts=%d verts=%d -> %s" % (
        len(bones), len(parts), sum(p["n"] for p in parts.values()), out))
    return 0


def diff(a, b, allow_add=0, allow_parts=(), allow_bones=()):
    A = read_json(a)
    B = read_json(b)
    bad = False
    added = [n for n in B["bones"] if n not in A["bones"]]
    removed = [n for n in A["bones"] if n not in B["bones"]]
    changed = [n for n in A["bones"] if n in B["bones"] and A["bones"][n] != B["bones"][n]]
    print("SDIFF bones +%d -%d ~%d (allow_add=%d)" % (len(added), len(removed), len(changed), allow_add))
    # --allow-bone：登记的骨**允许**属性变化（这轮就是 6 根改父：挂成链 vs 挂成兄弟是拓扑差异，
    # 不是"改骨"式的偷懒）。名单外的骨变化照样 FAIL。
    unexpected = [n for n in changed if n not in allow_bones]
    if len(added) > allow_add or removed or unexpected:
        bad = True
        print("SDIFF bone-violation added=%s removed=%s changed=%s" % (added[:8], removed[:8], changed[:8]))
    for name in sorted(set(A["parts"]) | set(B["parts"])):
        pa, pb = A["parts"].get(name), B["parts"].get(name)
        if pa is None or pb is None:
            print("SDIFF part-appear %s" % name)
            bad = True
            continue
        if pa["n"] != pb["n"]:
            print("SDIFF part-verts %s %d -> %d" % (name, pa["n"], pb["n"]))
            bad = True
            continue
        nch = sum(1 for x, y in zip(pa["w"], pb["w"]) if x != y)
        if nch:
            allowed = any(name.startswith(p) for p in allow_parts)
            print("SDIFF weight %-20s changed=%d %s" % (name, nch, "ALLOWED" if allowed else "VIOLATION"))
            if not allowed:
                bad = True
    print("SDIFF RESULT", "FAIL" if bad else "OK")
    return 1 if bad else 0


def main(argv):
    if not argv:
        print(__doc__)
        return 2
    if argv[0] == "diff":
        o = {"allow_add": 0, "allow_parts": []}
        i = 3
        while i < len(argv):
            if argv[i] == "--allow-add":
                o["allow_add"] = int(argv[i + 1])
                i += 2
            elif argv[i] == "--allow-bone":
                o.setdefault("allow_bones", []).extend(argv[i + 1].split(","))
                i += 2
            elif argv[i] == "--allow-part":
                o["allow_parts"].append(argv[i + 1])
                i += 2
            else:
                i += 1
        return diff(argv[1], argv[2], o["allow_add"], o["allow_parts"], o.get("allow_bones", []))
    blend = argv[0]
    out = argv[argv.index("--dump") + 1]
    return dump(blend, out)


if __name__ == "__main__":
    sys.exit(main(sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else sys.argv[1:]))
