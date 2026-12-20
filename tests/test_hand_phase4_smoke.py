# -*- coding: utf-8 -*-
"""Phase 4 四个高风险 hand 模块真实 Blender 冒烟：region / fit / dead_probe / gate。

用法：blender -b --factory-startup --python-exit-code 1 -P tests/test_hand_phase4_smoke.py
纯 Python 环境会被 testrun 识别为 needs bpy 跳过。
"""
import contextlib
import io
import json
import math
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import bpy  # noqa: E402
from mathutils import Vector  # noqa: E402

from hand import hand_closeup as hc  # noqa: E402
from hand import hand_dead_probe as hdp  # noqa: E402
from hand import hand_fit as hf  # noqa: E402
from hand import hand_gate as hg  # noqa: E402
from hand import hand_region as HR  # noqa: E402


def _reset():
    bpy.ops.wm.read_factory_settings(use_empty=True)


def _build_armature(bones):
    """bones: [(name, head, tail, parent_name_or_None)]"""
    ad = bpy.data.armatures.new("RigData")
    arm = bpy.data.objects.new("Rig", ad)
    bpy.context.collection.objects.link(arm)
    bpy.context.view_layer.objects.active = arm
    arm.select_set(True)
    bpy.ops.object.mode_set(mode="EDIT")
    eb = ad.edit_bones
    for name, head, tail, _parent in bones:
        b = eb.new(name)
        b.head = Vector(head)
        b.tail = Vector(tail)
    for name, _head, _tail, parent in bones:
        if parent:
            eb[name].parent = eb[parent]
    bpy.ops.object.mode_set(mode="OBJECT")
    return arm


def _mesh_obj(name, verts, faces=None):
    me = bpy.data.meshes.new(name + "_mesh")
    me.from_pydata(verts, [], faces or [])
    me.update()
    ob = bpy.data.objects.new(name, me)
    bpy.context.collection.objects.link(ob)
    return ob


def _bind(ob, arm):
    mod = ob.modifiers.new("Armature", "ARMATURE")
    mod.object = arm
    ob.parent = arm


def _capture(fn, *args, **kwargs):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = fn(*args, **kwargs)
    return rc, buf.getvalue()


def _ring_verts(cx=0.0, cy=0.0, z0=0.02, z1=0.10, nz=10, n=8, rad=0.01):
    out = []
    for zi in range(nz):
        z = z0 + (z1 - z0) * zi / (nz - 1)
        for j in range(n):
            a = 2 * math.pi * j / n
            out.append((cx + rad * math.cos(a), cy + rad * math.sin(a), z))
    return out


def _check_region():
    pts = [Vector(v) for v in _ring_verts()]
    head, tail = Vector((0, 0, 0)), Vector((0, 0, 0.1))
    fr = HR.palm_frame(pts, head, tail)
    assert fr is not None and fr["n"] == len(pts), fr
    assert fr["u"].dot((0, 0, 1)) > 0.9 and fr["Lpalm"] > 0.05, fr
    assert abs(fr["u"].dot(fr["v"])) < 1e-6 and abs(fr["u"].dot(fr["w"])) < 1e-6
    idx = HR.mask_indices(pts, fr)
    dg = HR.digest(idx)
    assert len(idx) == 64 and dg == "da60b3dd0d3d2500", (len(idx), dg)
    assert dg == HR.digest(list(reversed(idx)))
    fr2 = HR.palm_frame_v2(pts, head, tail - head, 0.1)
    assert fr2 is not None and fr2["version"] == "MASK-v2" and fr2["axis_src"] == "forearm"
    assert HR.digest(HR.mask_indices(pts, fr2)) == dg, "合成 golden 在 v1/v2 同点云上应一致"
    assert HR.palm_frame([Vector((0, 0, 0))], head, tail) is None, "点少返回 None"
    vals, vecs = HR._jacobi([[3.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 2.0]])
    assert abs(vals[0] - 3.0) < 1e-9 and abs(vals[1] - 2.0) < 1e-9 and abs(vals[2] - 1.0) < 1e-9
    assert abs(vecs[0].length - 1.0) < 1e-9


def _check_fit():
    _reset()
    arm = _build_armature([("DEF-hand.L", (0, 0, 0), (0, 0, 0.1), None)])
    ob = _mesh_obj("Body", [(0.01, 0, 0.05), (0.02, 0, 0.05), (0.03, 0, 0.05)])
    _bind(ob, arm)
    vg = ob.vertex_groups.new(name="DEF-hand.L")
    for i, w in enumerate((0.8, 0.3, 0.1)):
        vg.add([i], w, "REPLACE")
    b = {x.name: x for x in arm.data.bones}
    gi = {g.name: g.index for g in ob.vertex_groups}
    d, hn = hf.side_record(arm, ob, b, gi, "L")
    assert hn == "DEF-hand.L", d
    assert d["n_gt0_5"] == 1 and d["n_gt0_2"] == 2, d
    assert d["centroid"] == [15, 0, 50] and d["bone_head"] == [0, 0, 0], d
    assert d["offset_mm"] > 50, d
    d_r, hn_r = hf.side_record(arm, ob, b, gi, "R")
    assert hn_r is None and d_r == "no hand group"
    rc, out = _capture(hf.run)
    assert rc is None and '"mesh": "Body"' in out and '"R": "no hand group"' in out, out
    _reset()
    _, out = _capture(hf.run)
    assert json.loads(out.strip().split(" ", 1)[1]) == {"err": "NO_ARMATURE"}, out


def _dead_fixture(tmp, group_name, path, constraint=False):
    _reset()
    arm = _build_armature([
        ("DEF-hand.L", (0, 0, 0), (0, 0, 0.1), None),
        ("DEF-f_index.01.L", (0, 0.02, 0.02), (0, 0.02, 0.08), "DEF-hand.L"),
        ("DEF-thumb.01.L", (0.02, 0, 0.02), (0.02, 0, 0.06), "DEF-hand.L"),
    ])
    if constraint:
        arm.pose.bones["DEF-thumb.01.L"].constraints.new("COPY_LOCATION")
    ob = _mesh_obj("Body", _ring_verts())
    _bind(ob, arm)
    vg = ob.vertex_groups.new(name=group_name)
    vg.add(list(range(len(ob.data.vertices))), 1.0, "REPLACE")
    bpy.ops.wm.save_as_mainfile(filepath=path)
    return path


def _dead_control_fixture(tmp, path):
    """rigify 风格：hand_fk.L 控制 DEF-hand.L，网格权重在 DEF-hand.L。"""
    _reset()
    arm = _build_armature([
        ("hand_fk.L", (0, 0, 0), (0, 0, 0.1), None),
        ("DEF-hand.L", (0, 0, 0), (0, 0, 0.1), "hand_fk.L"),
        ("DEF-f_index.01.L", (0, 0.02, 0.02), (0, 0.02, 0.08), "DEF-hand.L"),
        ("DEF-thumb.01.L", (0.02, 0, 0.02), (0.02, 0, 0.06), "DEF-hand.L"),
    ])
    ob = _mesh_obj("Body", _ring_verts())
    _bind(ob, arm)
    vg = ob.vertex_groups.new(name="DEF-hand.L")
    vg.add(list(range(len(ob.data.vertices))), 1.0, "REPLACE")
    bpy.ops.wm.save_as_mainfile(filepath=path)
    return path


def _check_dead_probe(tmp):
    old_side = os.environ.get("SIDE")
    os.environ["SIDE"] = "L"
    try:
        p = _dead_fixture(tmp, "DEF-hand.L", os.path.join(tmp, "dead_live.blend"), constraint=True)
        rc, out = _capture(hdp.main, ["--", p])
        assert rc == 0, (rc, out)
        assert "DEAD[L/hand]" in out and "跟手(" in out and "停约束 1" in out, out
        pc = _dead_control_fixture(tmp, os.path.join(tmp, "dead_control.blend"))
        rcc, outc = _capture(hdp.main, ["--", pc])
        assert rcc == 0, (rcc, outc)
        assert "DEAD[L/hand_fk]" in outc and "骨=hand_fk.L 停约束 0" in outc and "跟手(" in outc, outc
        p2 = _dead_fixture(tmp, "DEF-spine.L", os.path.join(tmp, "dead_inert.blend"))
        rc2, out2 = _capture(hdp.main, ["--", p2])
        assert rc2 == 3 and "EXCITATION_INERT[L/hand]" in out2, (rc2, out2)
        rc3, out3 = _capture(hdp.main, [])
        assert rc3 == 2 and "SKIP 缺 blend 路径" in out3, (rc3, out3)
    finally:
        if old_side is None:
            os.environ.pop("SIDE", None)
        else:
            os.environ["SIDE"] = old_side


def _gate_fixture(path):
    _reset()
    arm = _build_armature([
        ("DEF-hand.L", (0.1, 0, 0), (0.1, 0, 0.1), None),
        ("DEF-hand.R", (-0.1, 0, 0), (-0.1, 0, 0.1), None),
    ])
    verts = []
    groups = {}
    for side, cx in (("L", 0.1), ("R", -0.1)):
        start = len(verts)
        verts.extend(_ring_verts(cx=cx))
        groups[side] = list(range(start, len(verts)))
    ob = _mesh_obj("Body", verts)
    _bind(ob, arm)
    for side, idxs in groups.items():
        vg = ob.vertex_groups.new(name="DEF-hand." + side)
        vg.add(idxs, 1.0, "REPLACE")
    bpy.ops.wm.save_as_mainfile(filepath=path)
    return path


def _write_mask(blend_path, obj):
    mp = blend_path + ".mask.json"
    with open(mp, "w", encoding="utf-8") as f:
        json.dump(obj, f)
    return mp


def _gate_unusable_fixture(path):
    _reset()
    bones = [("DEF-hand.L", (0.1, 0, 0), (0.1, 0, 0.1), None),
             ("DEF-hand.R", (-0.1, 0, 0), (-0.1, 0, 0.1), None)]
    for side, cx in (("L", 2.0), ("R", -2.0)):
        for i, finger in enumerate(("f_index", "f_middle", "f_ring", "f_pinky")):
            bones.append(("DEF-%s.01.%s" % (finger, side),
                          (cx + 0.05 * i, 0, 0), (cx + 0.05 * i, 0, 0.05), None))
    arm = _build_armature(bones)
    verts, groups = [], {}
    for side, cx in (("L", 0.1), ("R", -0.1)):
        start = len(verts)
        verts.extend(_ring_verts(cx=cx))
        groups[side] = list(range(start, len(verts)))
    ob = _mesh_obj("Body", verts)
    _bind(ob, arm)
    for side, idxs in groups.items():
        vg = ob.vertex_groups.new(name="DEF-hand." + side)
        vg.add(idxs, 1.0, "REPLACE")
    bpy.ops.wm.save_as_mainfile(filepath=path)
    return path


def _check_gate(tmp):
    p = _gate_fixture(os.path.join(tmp, "gate_ok.blend"))
    rc, out = _capture(hg.main, ["--", p])
    assert rc == 0, (rc, out)
    assert "GATE A0 ok 判红=0/2" in out, out
    assert "G1=True G2=True G3=True G5a=True G5c=True" in out, out
    assert "G5 missing_weight" not in out and "G5 no_geometry" not in out, out
    rc2, out2 = _capture(hg.main, [])
    assert rc2 == 2 and "GATE ERR" in out2, out2
    mp = _write_mask(p, {"meta": {"generator_commit": "deadbeef"}})
    rcc, outc = _capture(hg.main, ["--", p])
    assert rcc == 0 and "GATE INCOMPARABLE commit 不一致：mask=deadbeef" in outc, (rcc, outc)
    os.remove(mp)
    mp = _write_mask(p, {"L": [], "R": []})
    rcs, outs = _capture(hg.main, ["--", p])
    assert rcs == 0 and "GATE INCOMPARABLE L mask skew: json=0(" in outs, (rcs, outs)
    os.remove(mp)
    pu = _gate_unusable_fixture(os.path.join(tmp, "gate_unusable.blend"))
    rcu, outu = _capture(hg.main, ["--", pu])
    assert rcu == 3 and "GATE HAND_RIG_UNUSABLE A0 判红 8/10" in outu, (rcu, outu)



def _closeup_fixture(path):
    """T-pose 长方体网格（X=臂展 1.2，Z=身高 2.0，Y=厚度 0.2），585 顶点。"""
    _reset()
    xs = [-0.6 + 1.2 * i / 12 for i in range(13)]
    ys = [-0.1 + 0.2 * j / 2 for j in range(3)]
    zs = [2.0 * k / 14 for k in range(15)]
    verts, faces = [], []

    def vid(i, j, k):
        return (i * 3 + j) * 15 + k

    for i in range(13):
        for j in range(3):
            for k in range(15):
                verts.append((xs[i], ys[j], zs[k]))
    for i in range(12):
        for j in range(2):
            for k in range(14):
                a = vid(i, j, k)
                faces.append((a, vid(i + 1, j, k), vid(i + 1, j + 1, k), vid(i, j + 1, k)))
                faces.append((a, vid(i, j, k + 1), vid(i + 1, j, k + 1), vid(i + 1, j, k)))
                faces.append((a, vid(i + 1, j, k), vid(i + 1, j, k + 1), vid(i, j, k + 1)))
    _mesh_obj("CloseupBody", verts, faces)
    bpy.ops.wm.save_as_mainfile(filepath=path)
    return path


def _check_closeup(tmp):
    src = _closeup_fixture(os.path.join(tmp, "closeup_src.blend"))
    outdir = os.path.join(tmp, "closeup_out")
    jp = os.path.join(outdir, "manual.json")
    rc, out = _capture(hc.main, ["--", "--src", src, "--outdir", outdir, "--tag", "T",
                                 "--res", "128", "--side", "both", "--json", jp])
    assert rc == 0, (rc, out)
    with open(jp, encoding="utf-8") as f:
        man = json.load(f)
    assert man["tool"] == "hand_closeup" and man["res"] == 128 and man["tag"] == "T", man
    assert man["axes"] == {"up": 2, "arm": 0, "depth": 1, "spans": [1.2, 0.2, 2.0]}, man["axes"]
    assert man["objects"][0]["verts"] == 585, man["objects"]
    for key in ("L_back", "L_palm", "L_side", "R_back", "R_palm", "R_side", "center_L", "center_R"):
        assert key in man["views"], (key, man["views"])
    for key in ("L_back", "L_palm", "L_side", "R_back", "R_palm", "R_side"):
        fp = os.path.join(outdir, man["views"][key])
        assert os.path.isfile(fp) and os.path.getsize(fp) > 0, fp
    rc2, out2 = _capture(hc.main, ["--", "--outdir", outdir])
    assert rc2 == 2 and "HC ERR 缺 --src" in out2, (rc2, out2)


def main():
    with tempfile.TemporaryDirectory(prefix="hand_phase4_smoke_") as tmp:
        _check_region()
        _check_fit()
        _check_dead_probe(tmp)
        _check_gate(tmp)
        _check_closeup(tmp)
    print("TEST hand_phase4 smoke PASS")
    return 0


if __name__ == "__main__":
    main()