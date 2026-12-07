"""生成「已清理」的 46 件样本（回归用）：对 flow_t 的 01_parts 跑入口清理后另存。
不落 git（放 .work/fixtures/），可随时重建：
    blender -b x.blend --python-exit-code 1 -P _rigcheck/tests/make_clean_fixture.py -- <in.blend> <out.blend>
"""
import sys, os, bpy
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
src, dst = argv[0], argv[1]
bpy.ops.wm.open_mainfile(filepath=src)
import part_split
b, a = 0, 0
for ob in [o for o in bpy.data.objects if o.type == "MESH"]:
    x, y = part_split.clean_degenerate(ob)
    b += x; a += y
print("FIXTURE_CLEAN %d -> %d  objects=%d" % (b, a, len([o for o in bpy.data.objects if o.type == "MESH"])))
os.makedirs(os.path.dirname(dst), exist_ok=True)
bpy.ops.wm.save_as_mainfile(filepath=dst)
print("FIXTURE_SAVED", dst)
