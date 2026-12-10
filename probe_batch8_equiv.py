# -*- coding: utf-8 -*-
"""probe_batch8_equiv.py — 第八批五组收口的对账（需 Blender）。

1. `_co`（bind_audit / pose_sweep）→ `core.eval.vert_array32`：**float32 直接比**（dtype 也要一致）。
2. `sample`（papers/part_sweep / response_probe）→ `core.eval.sample_world`：真件逐元素比。
3. `dilate`（voxel_bind_lite / lite2）→ `core.topo.dilate_mask`：随机掩码逐元素比。
4. `save`（test_shot_base / track）→ `testkit.save_png`：两版各写一张 PNG，比**文件字节**。
5. `selftest`（glb_uv_overlap_peek 直接复用 uv_overlap）→ 跑 `--selftest`，与 HEAD 版输出比。

`_co` 特意不比 float64：这两处下游阈值按 float32 标定过，换精度等于换阈值。
"""
import hashlib
import random
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
ROOT = Path("/tmp/rebuild6/base3.glb")


def _ref_co(ob):
    import bpy
    import numpy as np
    dg = bpy.context.evaluated_depsgraph_get()
    ev = ob.evaluated_get(dg)
    me = ev.to_mesh()
    a = np.empty(len(me.vertices) * 3, dtype=np.float32)
    me.vertices.foreach_get("co", a)
    ev.to_mesh_clear()
    return a.reshape(-1, 3)


def _ref_sample(ob):
    import bpy
    import numpy as np
    dg = bpy.context.evaluated_depsgraph_get()
    ev = ob.evaluated_get(dg)
    mw = ev.matrix_world
    n = len(ev.data.vertices)
    return np.array([[*(mw @ ev.data.vertices[i].co)] for i in range(0, n, max(1, n // 120))])


def check_mesh():
    import bpy
    import numpy as np
    from core.eval import vert_array32, sample_world
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=str(ROOT))
    applied = [o for o in bpy.data.objects if o.type == "MESH"]
    worst_co, n_co, worst_s, n_s = 0.0, 0, 0.0, 0
    dtype_bad = 0
    for ob in applied:
        a, b = _ref_co(ob), vert_array32(ob)
        if a.dtype != b.dtype or a.shape != b.shape:
            dtype_bad += 1
            print("  FAIL %s dtype %s/%s shape %s/%s" % (ob.name, a.dtype, b.dtype, a.shape, b.shape))
            continue
        worst_co = max(worst_co, float(np.abs(a - b).max()) if a.size else 0.0)
        n_co += len(a)
        s0, s1 = _ref_sample(ob), sample_world(ob)
        if s0.shape != s1.shape:
            print("  FAIL %s sample 形状 %s ≠ %s" % (ob.name, s0.shape, s1.shape))
            return False
        worst_s = max(worst_s, float(np.abs(s0 - s1).max()) if s0.size else 0.0)
        n_s += len(s0)
    print("CO32 %d 顶点 dtype/形状错 %d maxΔ=%.1e  %s" % (n_co, dtype_bad, worst_co, "PASS" if worst_co == 0 and not dtype_bad else "FAIL"))
    print("SAMPLE %d 采样点 maxΔ=%.1e  %s" % (n_s, worst_s, "PASS" if worst_s == 0 else "FAIL"))
    return worst_co == 0 and not dtype_bad and worst_s == 0


def check_dilate():
    import numpy as np
    from core.topo import dilate_mask

    def ref(mask):
        out = mask.copy()
        out[1:, :, :] |= mask[:-1, :, :]
        out[:-1, :, :] |= mask[1:, :, :]
        out[:, 1:, :] |= mask[:, :-1, :]
        out[:, :-1, :] |= mask[:, 1:, :]
        out[:, :, 1:] |= mask[:, :, :-1]
        out[:, :, :-1] |= mask[:, :, 1:]
        return out

    random.seed(8)
    bad, cells = 0, 0
    for shape in ((4, 5, 6), (9, 3, 3), (1, 1, 7)):
        for _ in range(30):
            m = np.random.rand(*shape) < random.choice((0.02, 0.2, 0.6))
            a, b = ref(m), dilate_mask(m)
            bad += int((a != b).sum())
            cells += m.size
            # 全零掩码必须仍是全零（膨胀不能无中生有）
            if not m.any() and b.any():
                bad += 1
    print("DILATE %d 格 不符=%d  %s" % (cells, bad, "PASS" if bad == 0 else "FAIL"))
    return bad == 0


SAVE_SCRIPT = r"""
import hashlib, sys, tempfile
from pathlib import Path
import numpy as np
from PIL import Image
sys.path.insert(0, sys.argv[1])
from testkit import save_png
bad = 0
with tempfile.TemporaryDirectory() as td:
    d = Path(td)
    for block, dx in ((True, 0), (True, 3), (False, 0)):
        ref_p, new_p = d / "ref.png", d / "new.png"
        a = np.zeros((20, 20, 4), np.uint8); a[..., 3] = 255
        if block:
            a[6:12, 6 + dx:12 + dx, :3] = 255
        Image.fromarray(a, "RGBA").save(ref_p)
        save_png(new_p, block=block, dx=dx)
        h0 = hashlib.md5(ref_p.read_bytes()).hexdigest()
        h1 = hashlib.md5(new_p.read_bytes()).hexdigest()
        if h0 != h1:
            bad += 1
            print("  FAIL block=%s dx=%d %s != %s" % (block, dx, h0[:8], h1[:8]))
print("SAVE_PNG 3 组字节 md5 不符=%d  %s" % (bad, "PASS" if bad == 0 else "FAIL"))
"""


def check_save():
    """PIL 只有系统 python 有（Blender 自带 python 没装），所以这一段用子进程跑。"""
    p = subprocess.run(["python3", "-c", SAVE_SCRIPT, str(HERE)], capture_output=True, text=True)
    print(p.stdout.strip() or p.stderr.strip()[-400:])
    return p.returncode == 0 and "PASS" in p.stdout


def _unused_check_save():
    import numpy as np
    with tempfile.TemporaryDirectory() as td:
        d = Path(td)
        bad = 0
        for block, dx in ((True, 0), (True, 3), (False, 0)):
            ref_p, new_p = d / "ref.png", d / "new.png"
            a = np.zeros((20, 20, 4), np.uint8)
            a[..., 3] = 255
            if block:
                a[6:12, 6 + dx:12 + dx, :3] = 255
            Image.fromarray(a, "RGBA").save(ref_p)
            save_png(new_p, block=block, dx=dx)
            h0 = hashlib.md5(ref_p.read_bytes()).hexdigest()
            h1 = hashlib.md5(new_p.read_bytes()).hexdigest()
            if h0 != h1:
                bad += 1
                print("  FAIL block=%s dx=%d %s ≠ %s" % (block, dx, h0[:8], h1[:8]))
        print("SAVE_PNG 3 组字节 md5 不符=%d  %s" % (bad, "PASS" if bad == 0 else "FAIL"))
        return bad == 0


def check_selftest():
    """peek 的 selftest 现在来自 uv_overlap：与 HEAD 版输出逐行比。"""
    head = subprocess.run(["git", "show", "HEAD:glb_uv_overlap_peek.py"], cwd=str(HERE),
                          capture_output=True, text=True, check=True).stdout
    tmp = HERE / "_abh_peek.py"
    tmp.write_text(head, encoding="utf-8")
    try:
        a = subprocess.run([sys.executable, str(tmp), "--selftest"], cwd=str(HERE),
                           capture_output=True, text=True).stdout
    finally:
        tmp.unlink(missing_ok=True)
    b = subprocess.run([sys.executable, str(HERE / "glb_uv_overlap_peek.py"), "--selftest"],
                       cwd=str(HERE), capture_output=True, text=True).stdout
    ok = a == b and "PASS" in b
    print("SELFTEST 输出逐行相同=%s（%d 行）  %s" % (a == b, len(b.splitlines()), "PASS" if ok else "FAIL"))
    if not ok:
        for i, (x, y) in enumerate(zip(a.splitlines(), b.splitlines())):
            if x != y:
                print("  首个差异 %d: %r ≠ %r" % (i + 1, x, y))
                break
    return ok


def main():
    ok = check_dilate()
    ok = check_save() and ok
    ok = check_selftest() and ok
    ok = check_mesh() and ok
    print("\nVERDICT", "PASS" if ok else "FAIL")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
