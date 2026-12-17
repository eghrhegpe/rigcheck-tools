# -*- coding: utf-8 -*-
"""core.poke_studio 棚拍场景共享实现（假 bpy 纯 Python 测）。"""
from __future__ import annotations

import sys
import types
from pathlib import Path
from types import SimpleNamespace

HERE = Path(__file__).resolve().parent.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))


class _Constraint(dict):
    def __setattr__(self, k, v): self[k] = v


class _Obj:
    def __init__(self, name, data):
        self.name, self.data = name, data
        self.location = None
        self.constraints = self
        self.items = []
    def new(self, typ):
        c = _Constraint(type=typ); self.items.append(c); return c


def test_setup_poke_studio():
    bg_input = SimpleNamespace(default_value=None)
    world = SimpleNamespace(use_nodes=False,
                            node_tree=SimpleNamespace(nodes={"Background": SimpleNamespace(inputs=[bg_input])}))
    light_d = SimpleNamespace(energy=0, size=0)
    cam_d = SimpleNamespace(type=None, ortho_scale=None)
    linked = []
    sc = SimpleNamespace(
        render=SimpleNamespace(engine=None, resolution_x=0, resolution_y=0),
        collection=SimpleNamespace(objects=SimpleNamespace(link=lambda o: linked.append(o))),
        world=None, camera=None)
    fake_bpy = types.ModuleType("bpy")
    fake_bpy.data = SimpleNamespace(
        worlds=SimpleNamespace(new=lambda name: world),
        lights=SimpleNamespace(new=lambda name, typ: light_d),
        cameras=SimpleNamespace(new=lambda name: cam_d),
        objects=SimpleNamespace(new=lambda name, data: _Obj(name, data)))
    old = sys.modules.get("bpy")
    sys.modules["bpy"] = fake_bpy
    try:
        from core.poke_studio import setup_poke_studio
        cam = setup_poke_studio(sc, ortho=0.34, bg=(0.05, 0.05, 0.06, 1), resolution=(560, 620))
        assert sc.render.engine == "BLENDER_EEVEE"
        assert sc.world is world and bg_input.default_value == (0.05, 0.05, 0.06, 1)
        assert light_d.energy == 140 and light_d.size == 2.0
        assert cam_d.type == "ORTHO" and cam_d.ortho_scale == 0.34
        assert sc.camera is cam and cam.name == "c" and cam.location == (0, -1.2, 0.475)
        assert (sc.render.resolution_x, sc.render.resolution_y) == (560, 620)
        assert len(linked) == 4  # light, focus empty, camera, camera target
        assert all(c.items[0]["track_axis"] == "TRACK_NEGATIVE_Z" for c in linked if c.items)
        # 自定义机位/分辨率参数（render_matrix 用）
        cam2 = setup_poke_studio(sc, ortho=0.62, bg=(0.02, 0.03, 0.04, 1), resolution=(420, 470),
                                 light_location=(1, 2, 3), camera_location=(4, 5, 6),
                                 target_location=(7, 8, 9))
        assert cam2 is linked[6] and cam_d.ortho_scale == 0.62
        assert linked[4].location == (1, 2, 3) and linked[6].location == (4, 5, 6)
        assert linked[7].location == (7, 8, 9)
        assert bg_input.default_value == (0.02, 0.03, 0.04, 1)
        assert (sc.render.resolution_x, sc.render.resolution_y) == (420, 470)
    finally:
        if old is None: sys.modules.pop("bpy", None)
        else: sys.modules["bpy"] = old


CASES = [("棚拍背景/灯光/相机/分辨率", test_setup_poke_studio)]

if __name__ == "__main__":
    bad = 0
    for name, fn in CASES:
        try:
            fn()
            print("  OK " + name)
        except Exception as e:
            print("  FAIL %s: %s: %s" % (name, type(e).__name__, e))
            bad += 1
    print("poke_studio 共享 %d 项%s" % (len(CASES), "全过" if not bad else "有 %d 项不过" % bad))
    sys.exit(1 if bad else 0)
