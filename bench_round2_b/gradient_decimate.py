"""面数梯度：Blender Decimate collapse 生成 10k / 20k 低模（5k 复用已有 t5000）。

口径与 full/scripts/run_decimate_full.py 一致：COLLAPSE，ratio=target/n0，
导出不带 normal/uv/material 的 OBJ。
用法：blender -b --python gradient_decimate.py
"""
import bpy, json, os, time
import sys as _sys
_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in _sys.path:
    _sys.path.insert(0, _ROOT)
if os.path.dirname(os.path.abspath(__file__)) not in _sys.path:
    _sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common  # noqa: E402
from proc_io import write_json  # noqa: E402

REMESH = '/tmp/bench_full/remesh'
ASSETS = '/tmp/bench_full/assets'
OUT_JSON = os.path.join(common.ROOT, 'round2', 'B', 'data', 'gradient_decimate.json')
TARGETS = [10000, 20000]
# 最差资产 + S032 对照
AIDS = ['S104', 'S096', 'S131', 'S107', 'S108', 'S109', 'S032']

rec = []
if os.path.exists(OUT_JSON):
    rec = json.load(open(OUT_JSON))
done = {(x['asset'], x['target']) for x in rec}

for aid in AIDS:
    for target in TARGETS:
        if (aid, target) in done:
            continue
        out = os.path.join(REMESH, f'{aid}__dec_welded_t{target}.obj')
        t0 = time.time()
        bpy.ops.wm.read_factory_settings(use_empty=True)
        bpy.ops.wm.obj_import(filepath=os.path.join(ASSETS, aid + '_welded.obj'))
        ob = [o for o in bpy.context.scene.objects if o.type == 'MESH'][0]
        n0 = len(ob.data.polygons)
        mod = ob.modifiers.new('dec', 'DECIMATE')
        mod.decimate_type = 'COLLAPSE'
        mod.ratio = min(1.0, target / max(1, n0))
        bpy.context.view_layer.objects.active = ob
        bpy.ops.object.modifier_apply(modifier=mod.name)
        bpy.ops.wm.obj_export(filepath=out, export_selected_objects=True,
                              export_normals=False, export_uv=False, export_materials=False)
        rec.append(dict(asset=aid, target=target, in_faces=n0, out_faces=len(ob.data.polygons),
                        wall=round(time.time() - t0, 2), obj=out))
        print('DEC', aid, target, len(ob.data.polygons), flush=True)
        write_json(OUT_JSON, rec, indent=1)
print('gradient decimate done', len(rec))
