# AI生成
"""units_contract.py — 单位/身高契约（L0，唯一实现在 core；tools/gate/units_contract.py 仅转发）：把"绝对米制阈值"换成"身高比例"，并在跑之前先自检

为什么要有：`_rigcheck` 里 61 处 `z < 0.545` 这类比较，全部焊在莲这一件的绝对高度上
（身高约 0.82m）。换一件 1 单位高、厘米制或 Y-up 的 GLB，工具不会报错，会静默算错——
和外部对照仓 hello-3dneko 的 1.6542m 常量是同一类债。

用法：
    blender -b --factory-startup -P tools/gate/units_contract.py -- audit <blend> [expect=0.82]
    python3 tools/gate/units_contract.py -- math          # 纯算式自检，不需要 blender

给别的工具用：
    from tools.gate.units_contract import Landmarks
    L = Landmarks.from_scene()          # 量一次
    z = L.z(0.66)                       # 0.66 身高处 → 绝对 z
"""
import os as _boot_os, sys as _boot_sys  # noqa: E402  path bootstrap
_boot_ROOT = _boot_os.path.dirname(_boot_os.path.dirname(_boot_os.path.abspath(__file__)))
if _boot_ROOT not in _boot_sys.path:
    _boot_sys.path.insert(0, _boot_ROOT)
from paths_hash import TOOL_REPO_ROOT  # noqa: E402
# path bootstrap: repo root + script dir (moved into tools/gate)
import os as _rc_os, sys as _rc_sys  # noqa: E402
_rc_ROOT = str(TOOL_REPO_ROOT)
for _rc_p in (_rc_os.path.dirname(_rc_os.path.abspath(__file__)),):
    if _rc_p not in _rc_sys.path:
        _rc_sys.path.insert(0, _rc_p)
import json
import sys

VER = 1

# 腰口切面：0.545m @ 身高 0.8177 → 身高比例 0.6677。
# 这个 0.545 在 6 个文件里各写了一遍（cloth_sim / poke_split / render_poke /
# skirt_clearance_probe / skirt_follow_measure / skirt_ray_pen），改一处漏五处。
# 实测最近顶点距该切面 7.7mm，折算误差 0.02mm 改不动任何归属。
# frac 的原点在脚底 sole（-0.0010），不是在 0：0.545 = -0.0010 + frac*0.8177 → 0.66772。
# 若按 0.545/0.8177 算成 0.6665，切面掉到 0.54396（差 1.0mm）——实测才暴露。
SOLE_REF, HEIGHT_REF = -0.0010, 0.8177
WAIST_FRAC = 0.66772


def waist_z():
    """当前场景的腰口 z（绝对值）。跨件工具一律调这个，不要再写字面量。"""
    return Landmarks.from_scene().z(WAIST_FRAC)


def frac_to_abs(frac, sole, top):
    return sole + float(frac) * (top - sole)


def abs_to_frac(z, sole, top):
    h = top - sole
    if h <= 1e-9:
        raise ValueError("身高为 0，无法归一化")
    return (float(z) - sole) / h


def check_height(height, expect=None, tol=0.20, hard=(0.5, 2.5)):
    """返回 (ok, code, msg)。hard 区间外直接判死——1 单位 GLB / 厘米制会落进来。"""
    if not (hard[0] <= height <= hard[1]):
        return False, "UNIT_OUT_OF_RANGE", "身高 %.4f 不在 [%.2f, %.2f]，疑似单位错（1 单位 / 厘米制）" % (
            height, hard[0], hard[1])
    if expect and abs(height - expect) / expect > tol:
        return False, "HEIGHT_DRIFT", "身高 %.4f 与预期 %.4f 差 %.0f%%，阈值是按旧身高定的" % (
            height, expect, abs(height - expect) / expect * 100)
    return True, "OK", "身高 %.4f 在契约内" % height


class Landmarks:
    """以脚底=0、头顶=1 的比例坐标系描述资产；所有跨件工具都应该走这里取 z。"""

    def __init__(self, sole, top, bones=None):
        self.sole, self.top = float(sole), float(top)
        self.bones = bones or {}

    @property
    def height(self):
        return self.top - self.sole

    def z(self, frac):
        return frac_to_abs(frac, self.sole, self.top)

    def frac(self, z):
        return abs_to_frac(z, self.sole, self.top)

    def frac_of_bone(self, name):
        if name not in self.bones:
            return None
        return self.frac(self.bones[name])

    def table(self):
        rows = [("sole", 0.0, self.sole), ("crown", 1.0, self.top)]
        for n, z in sorted(self.bones.items()):
            rows.append((n, self.frac(z), z))
        return rows

    @classmethod
    def from_scene(cls, head_bone="Head", sole_bones=("L_ToeBase", "R_ToeBase", "L_Foot", "R_Foot")):
        """优先用骨性锚点（Head 与脚趾/脚），不要用网格包围盒：
        实测交付件 bbox 量出 -1.0..+1.0（有杂物/代理体把盒子撑满），会给出 2.0m 的假身高。"""
        import bpy
        from mathutils import Vector
        bones, bad = {}, []
        for o in bpy.context.scene.objects:
            if o.type == "ARMATURE":
                mw = o.matrix_world
                for b in o.data.bones:
                    bones[b.name] = (mw @ b.head_local).z
        zs = []
        for o in bpy.context.scene.objects:
            if o.type != "MESH" or o.hide_viewport:
                continue
            bb = [(o.matrix_world @ Vector(c[:])).z for c in o.bound_box]
            if max(bb) - min(bb) > 1.6 or min(bb) < -0.5:
                bad.append((o.name, round(min(bb), 3), round(max(bb), 3)))
                continue
            zs.extend(bb)
        if head_bone in bones and any(b in bones for b in sole_bones):
            top = bones[head_bone]
            sole = min(bones[b] for b in sole_bones if b in bones)
        elif zs:
            top, sole = max(zs), min(zs)
        else:
            raise RuntimeError("既没有可用的 Head/脚骨，也没有干净网格")
        L = cls(sole, top, bones)
        L.bad_objects = bad
        L.mesh_span = (min(zs), max(zs)) if zs else None
        return L


def audit(blend, expect=None):
    import bpy
    bpy.ops.wm.open_mainfile(filepath=blend)
    L = Landmarks.from_scene()
    ok, code, msg = check_height(L.height, expect)
    print("HEIGHT %.4f  (Head-脚锚点: sole %.4f / top %.4f)  %s %s" % (L.height, L.sole, L.top, code, msg))
    if getattr(L, "mesh_span", None):
        print("  参考：干净网格 z=[%.3f, %.3f]；被剔除的撑盒对象 %s" % (
            L.mesh_span[0], L.mesh_span[1], getattr(L, "bad_objects", [])[:6]))
    for n, f, z in L.table():
        print("  %-14s frac=%.3f  z=%.4f" % (n, f, z))
    print("JSON", json.dumps({"height": round(L.height, 4), "ok": ok, "code": code,
                              "landmarks": {n: round(f, 4) for n, f, _z in L.table()}}, ensure_ascii=False))
    return 0 if ok else 2


def repo_py_paths(root=None):
    """全仓规范脚本路径（含族/分层目录），sweep 不再依赖 cwd 的根级 glob。"""
    from pathlib import Path
    base = Path(root or _rc_ROOT)
    try:
        import registry
        return registry.script_paths(base)
    except Exception:  # noqa: BLE001
        return sorted(base.glob("*.py"))


def sweep(paths, height, top=25, sole=None):
    """扫源码里 `z </> 0.xxx` 这类绝对高度比较，按文件给出现状与折算比例，只报不改。"""
    import re
    from pathlib import Path
    pat = re.compile(r"\bz\s*([<>]=?)\s*(0\.\d+)")
    rows = []
    for p in sorted(paths):
        p = Path(p)
        if p.suffix != ".py":
            continue
        hits = []
        for i, line in enumerate(p.read_text(encoding="utf-8", errors="ignore").splitlines(), 1):
            for m in pat.finditer(line):
                hits.append((i, m.group(0), float(m.group(2))))
        if hits:
            rows.append((p.name, len(hits), hits))
    rows.sort(key=lambda r: -r[1])
    print("绝对高度比较 %d 处 / %d 个文件（身高基准 %.4f）" % (
        sum(r[1] for r in rows), len(rows), height))
    for name, n, hits in rows[:top]:
        fr = sorted({round((h[2] - (SOLE_REF if sole is None and abs(height - HEIGHT_REF) < 5e-3 else (sole or 0.0))) / height, 4) for h in hits})
        print("  %-28s %2d 处  frac≈%s" % (name, n, fr[:6]))
    return rows


def _math_selftest():
    L = Landmarks(0.0, 0.82)
    assert abs(L.z(0.5) - 0.41) < 1e-9
    assert abs(L.frac(0.545) - 0.6646) < 1e-3
    assert check_height(1.0)[1] == "OK"
    assert check_height(82.0)[1] == "UNIT_OUT_OF_RANGE"
    assert check_height(0.01)[1] == "UNIT_OUT_OF_RANGE"
    assert check_height(0.9, expect=0.82)[1] == "OK"
    assert check_height(1.2, expect=0.82)[1] == "HEIGHT_DRIFT"
    print("MATH OK")


if __name__ == "__main__":
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else sys.argv[1:]
    if not argv or argv[0].startswith("math"):
        _math_selftest()
    elif argv[0] == "sweep":
        h = 0.8177
        for a in argv[1:]:
            if a.startswith("height="):
                h = float(a.split("=")[1])
        sweep(repo_py_paths(), h)
    elif argv[0] == "audit":
        exp = None
        for a in argv[1:]:
            if a.startswith("expect="):
                exp = float(a.split("=")[1])
        sys.exit(audit(argv[1], exp))
    else:
        print(__doc__)
