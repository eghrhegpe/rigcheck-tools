"""生成「已清理」的 46 件样本（回归用）：对 flow_t 的 01_parts 跑入口清理后另存。
不落 git（放 .work/fixtures/），可随时重建：
    blender -b x.blend --python-exit-code 1 -P _rigcheck/tests/make_clean_fixture.py -- <in.blend> <out.blend>
"""
import sys, os, json, hashlib, bpy
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
src, dst = argv[0], argv[1]
bpy.ops.wm.open_mainfile(filepath=src)
from tools.part import part_split
b, a = 0, 0
for ob in [o for o in bpy.data.objects if o.type == "MESH"]:
    x, y = part_split.clean_degenerate(ob)
    b += x; a += y
print("FIXTURE_CLEAN %d -> %d  objects=%d" % (b, a, len([o for o in bpy.data.objects if o.type == "MESH"])))
os.makedirs(os.path.dirname(dst), exist_ok=True)
bpy.ops.wm.save_as_mainfile(filepath=dst)
def geom_digest():
    """与 blend 字节无关的确定性摘要：按名排序的件 + 顶点坐标 + 面索引。

    确定性前提（跨版本复核时先看这两条，再判回归）：
      1) 坐标按 6 位小数舍入；浮点舍入行为假定在当前 Blender 版本/硬件内一致；
      2) 排序键=件名，假定件名不受上游改名影响。
    跨大版本升级后若摘要变化：先核舍入/排序是否合法漂移，再判定「派生过程不确定」。
    """
    h = hashlib.sha256()
    for ob in sorted([o for o in bpy.data.objects if o.type == "MESH"], key=lambda o: o.name):
        me = ob.data
        h.update(("O:%s|V:%d|F:%d;" % (ob.name, len(me.vertices), len(me.polygons))).encode())
        for v in me.vertices:
            h.update(b"%.6f,%.6f,%.6f;" % (v.co.x, v.co.y, v.co.z))
        for p in me.polygons:
            h.update((",".join(str(i) for i in p.vertices) + "|").encode())
    return h.hexdigest()

sha = lambda f: hashlib.sha256(open(f, "rb").read()).hexdigest()
manifest = {"src": src, "src_sha256": sha(src), "out": dst, "out_sha256": sha(dst),
            "geom_sha256": geom_digest(),
            "cleaned_before": b, "cleaned_after": a,
            "objects": len([o for o in bpy.data.objects if o.type == "MESH"])}
json.dump(manifest, open(dst + ".manifest.json", "w"), ensure_ascii=False, indent=1)
print("FIXTURE_SHA", manifest["src_sha256"][:16], manifest["out_sha256"][:16])
print("FIXTURE_SAVED", dst)
