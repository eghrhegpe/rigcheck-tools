# -*- coding: utf-8 -*-
"""test_gen_ptr_stale.py — 智能网格白模 → 同服装贴图生成最终源（2026-12-06）"""
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from infrastructure.registry import status_scan as ss  # noqa: E402

FAIL = []


def eq(name, a, b):
    if a != b:
        FAIL.append(f"{name}: {a!r} != {b!r}")


with tempfile.TemporaryDirectory() as td:
    root = Path(td)
    gen = root / "私服" / "生成源（tripo3d-p2）"
    smart = gen / "智能网格" / "v4"
    smart.mkdir(parents=True)
    white = smart / "朝武芳乃-私服-v4.obj"
    white.write_text("v 0 0 0\n", encoding="utf-8")

    # 同版最终件：obj 优先，旧「居家服」4Kpbr 不能命中
    tex = gen / "贴图生成（2Kpbr）"
    tex.mkdir()
    final_obj = tex / "朝武芳乃-私服-v4_2K.obj"
    final_obj.write_text("v 0 0 0\n", encoding="utf-8")
    (tex / "朝武芳乃-私服-v4_2K.glb").write_bytes(b"glTF")
    other = gen / "贴图生成（4Kpbr）"
    other.mkdir()
    (other / "朝武芳乃-居家服-v4_4K.obj").write_text("v 0 0 0\n", encoding="utf-8")

    eq("智能网格 → 同版最终 OBJ", ss.final_texture_source(white), final_obj)
    eq("非智能网格不再猜源", ss.final_texture_source(final_obj), None)

    # 没有同前缀候选：不拿异服装顶
    lonely = gen / "贴图生成（4K）"
    lonely.mkdir()
    (lonely / "朝武芳乃-制服-v4_4K.obj").write_text("v 0 0 0\n", encoding="utf-8")
    (tex / "朝武芳乃-私服-v4_2K.obj").unlink()
    (tex / "朝武芳乃-私服-v4_2K.glb").unlink()
    eq("无同服装候选 → None", ss.final_texture_source(white), None)

src = (Path(__file__).resolve().parent.parent / "infrastructure/registry/status_scan.py").read_text(encoding="utf-8")
for name in ("final_texture_source", "GEN_PTR_STALE"):
    if name not in src:
        FAIL.append(f"源码缺 {name}")
vs = (Path(__file__).resolve().parent.parent / "variant" / "variant_select.py").read_text(encoding="utf-8")
if 'gen = f.get("gen_obj") or f.get("gen_fbx")' not in vs:
    FAIL.append("variant_select 未把 gen_obj 放在 gen_fbx 前")

if FAIL:
    print(f"FAIL {len(FAIL)}")
    for f in FAIL:
        print("  ×", f)
    sys.exit(1)
print("PASS 5 项")
