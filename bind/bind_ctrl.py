# -*- coding: utf-8 -*-
"""bind_ctrl.py — 受控绑定：同一骨架 + 同一权重算法 + 同一探针，只换网格（CLI）

    blender -b -P _rigcheck/bind/bind_ctrl.py -- --src <已绑定骨架.blend> --cand <候选.fbx|glb|obj> \
        --out <输出.blend> [--tag T] [--weights heat|transfer] [--json <报告.json>]

为什么存在：局部重试/换代的收益只能用「只换网格」的对照来量；heat 在多壳件上会
静默局部失败（整条左腿 wmax 0.14 这种事），所以这里强制输出 bone_coverage + 判词，
不给匿名读数。weights=transfer 时从 --src 的源网格迁移，两件必须同一件装配才有意义。
"""
import json
import os
import sys

import bpy

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from proc_io import write_json  # noqa: E402
from bind import bind_lab as bindlab  # noqa: E402
from rigcheck_util import parse_kv_argv  # noqa: E402

o = parse_kv_argv()
SRC, CAND, OUT = o["src"], o["cand"], o["out"]
TAG = o.get("tag", os.path.basename(CAND).rsplit(".", 1)[0])
METHOD = o.get("weights", "heat")
REPORT = o.get("json")

arm, src_mesh, rig_name = bindlab.load_skeleton(SRC)
mesh, weld = bindlab.import_candidate(CAND)
norm = bindlab.normalize_to(mesh, src_mesh if src_mesh else arm)

if METHOD == "transfer":
    if src_mesh is None:
        print("transfer 需要 --src 里带已绑定源网格", file=sys.stderr)
        raise SystemExit(2)   # rc=1 会被 run.py 当"软失败"放过（R19-F4）
    how = bindlab.bind_transfer(mesh, arm, src_mesh)
    if src_mesh.name in bpy.data.objects:
        bpy.data.objects.remove(src_mesh, do_unlink=True)
else:
    if src_mesh is not None:
        bpy.data.objects.remove(src_mesh, do_unlink=True)
    how = bindlab.bind_heat(mesh, arm)

trim = bindlab.normalize_weights(mesh, limit=4)
cov = bindlab.bone_coverage(mesh, arm)
verdict = bindlab.gate(cov)

rep = dict(tag=TAG, cand=CAND, src=SRC, rig=rig_name, rig_bones=len(arm.data.bones),
           weld=weld, norm=norm, bind=how, trim=trim, coverage=cov, gate=verdict, out=OUT)
bpy.ops.wm.save_as_mainfile(filepath=OUT)
if REPORT:
    write_json(REPORT, rep, indent=1)
print("CTRLBIND " + json.dumps({k: v for k, v in rep.items() if k != "coverage"}, ensure_ascii=False))
print("COVERAGE " + json.dumps({k: cov[k] for k in ("verts", "unweighted", "unweighted_pct", "bones",
                                                    "empty_bones", "thin_bones", "weak_bones")},
                               ensure_ascii=False))
