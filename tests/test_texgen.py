# -*- coding: utf-8 -*-
"""test_texgen.py — 贴图生成统筹族（texgen_plan / texgen_brief / texgen_check）。

覆盖:
- 路线选择：可用 UV / 零 UV / UV 岛 >200 / 缺参考图 / 已有完整贴图 / AI 程序化 vs 贴图 / 本地生成端；
- 规划器输入读数复用 uv_peek（OBJ）、glb_texture_peek（GLB）；
- 任务书含四阶段（阶段 0 先分析等确认）、7.5 成、2K、不改拓扑/UV 红线、借鉴来的工具契约/视角覆盖/三维度；
- 验收闸：GLB/OBJ 的 pass / fail / conditional pass 与末行 RESULT；--before 结构不变比对。
"""
from __future__ import annotations

import json
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))

from texgen import texgen_brief, texgen_check, texgen_plan, texgen_routes  # noqa: E402

PLAN = HERE / "texgen" / "texgen_plan.py"
BRIEF = HERE / "texgen" / "texgen_brief.py"
CHECK = HERE / "texgen" / "texgen_check.py"


def _png_header(w: int, h: int) -> bytes:
    return (b"\x89PNG\r\n\x1a\n" + b"\x00\x00\x00\x0dIHDR"
            + struct.pack(">II", w, h) + b"\x08\x02\x00\x00\x00")


def _write_obj(path: Path, n_quads: int, uv: bool = True, spread: bool = True) -> None:
    lines = ["o test"]
    vi = ti = 1
    for i in range(n_quads):
        x = i * 2.0
        lines += [f"v {x} 0 0", f"v {x + 1} 0 0", f"v {x + 1} 1 0", f"v {x} 1 0"]
        a, b, c, d = vi, vi + 1, vi + 2, vi + 3
        vi += 4
        if uv:
            if spread:
                u0, v0 = (i % 25) * 0.04, (i // 25) * 0.04
                s = 0.03
            else:
                u0 = v0 = 0.0
                s = 1.0
            lines += [f"vt {u0} {v0}", f"vt {u0 + s} {v0}", f"vt {u0 + s} {v0 + s}", f"vt {u0} {v0 + s}"]
            t0, t1, t2, t3 = ti, ti + 1, ti + 2, ti + 3
            ti += 4
            lines += [f"f {a}/{t0} {b}/{t1} {c}/{t2}", f"f {a}/{t0} {c}/{t2} {d}/{t3}"]
        else:
            lines += [f"f {a} {b} {c}", f"f {a} {c} {d}"]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _write_glb(path: Path, side: int = 2048, with_base: bool = True, with_normal: bool = False) -> None:
    """最小 GLB：只带内嵌 PNG 头（尺寸可读）+ material 槽位，不含网格。"""
    buf = _png_header(side, side)
    if len(buf) % 4:
        buf += b"\x00" * (4 - len(buf) % 4)
    images, textures = [{"bufferView": 0, "mimeType": "image/png"}], [{"source": 0}]
    pbr = {}
    mat = {"name": "m0"}
    if with_base:
        pbr["baseColorTexture"] = {"index": 0}
    if with_normal:
        images.append({"bufferView": 0, "mimeType": "image/png"})
        textures.append({"source": 1})
        mat["normalTexture"] = {"index": 1}
    mat["pbrMetallicRoughness"] = pbr
    doc = {
        "asset": {"version": "2.0"},
        "buffers": [{"byteLength": len(buf)}],
        "bufferViews": [{"buffer": 0, "byteOffset": 0, "byteLength": len(buf)}],
        "images": images, "textures": textures, "materials": [mat],
    }
    js = json.dumps(doc).encode()
    js += b" " * ((4 - len(js) % 4) % 4)
    total = 12 + 8 + len(js) + 8 + len(buf)
    out = b"glTF" + struct.pack("<II", 2, total)
    out += struct.pack("<I4s", len(js), b"JSON") + js
    out += struct.pack("<I4s", len(buf), b"BIN\x00") + buf
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(out)


def _write_textured_obj(folder: Path, side: int = 2048, base: bool = True, n_quads: int = 1) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    if base:
        (folder / "tex_basecolor.png").write_bytes(_png_header(side, side))
    (folder / "m.mtl").write_text("newmtl m\n" + ("map_Kd tex_basecolor.png\n" if base else ""), encoding="utf-8")
    obj = folder / "m.obj"
    _write_obj(obj, n_quads, uv=True, spread=False)
    obj.write_text("mtllib m.mtl\nusemtl m\n" + obj.read_text(encoding="utf-8"), encoding="utf-8")
    return obj


class TestRoutes(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory(prefix="texgen_test_")
        self.tmp = Path(self.td.name)
        self.ref = self.tmp / "ref.png"
        self.ref.write_bytes(_png_header(64, 64))
        self.ok_obj = self.tmp / "ok.obj"
        _write_obj(self.ok_obj, 1, uv=True, spread=False)
        self.zero_obj = self.tmp / "zero.obj"
        _write_obj(self.zero_obj, 1, uv=False)
        self.many_obj = self.tmp / "many.obj"
        _write_obj(self.many_obj, 210, uv=True, spread=True)

    def tearDown(self):
        self.td.cleanup()

    def test_usable_uv_routes(self):
        p = texgen_plan.build_plan(self.ok_obj, [self.ref], route="auto")
        self.assertEqual(p["route"], "A_TRIPO_PBR")
        self.assertEqual(p["blocking"], [])
        p2 = texgen_plan.build_plan(self.ok_obj, [self.ref], route="ai")
        self.assertEqual(p2["route"], "E_AI_TEXTURE")
        self.assertEqual(p2["blocking"], [])
        p3 = texgen_plan.build_plan(self.ok_obj, [self.ref], route="ai", deliver="procedural")
        self.assertEqual(p3["route"], "E_AI_PROCEDURAL")
        self.assertEqual(p3["deliver"], "procedural")
        p4 = texgen_plan.build_plan(self.ok_obj, [self.ref], route="local-paint")
        self.assertEqual(p4["route"], "A_LOCAL_PAINT")
        self.assertEqual(p4["blocking"], [])
        p5 = texgen_plan.build_plan(self.ok_obj, [], route="local-paint")
        self.assertIn("references", {g["id"] for g in p5["blocking"]})
        self.assertTrue(any(a["route"] == "A_LOCAL_PAINT" for a in p["alternatives"]))

    def test_zero_uv_routes(self):
        p = texgen_plan.build_plan(self.zero_obj, [self.ref], route="auto")
        self.assertEqual(p["route"], "D_ZERO_UV_BAKE")
        self.assertFalse(p["inspect"]["has_uv"])
        p2 = texgen_plan.build_plan(self.zero_obj, [self.ref], route="ai")
        self.assertEqual(p2["route"], "E_AI_TEXTURE")
        self.assertIn("uv_present", {g["id"] for g in p2["blocking"]})
        p3 = texgen_plan.build_plan(self.zero_obj, [self.ref], route="ai", deliver="procedural")
        self.assertEqual(p3["route"], "E_AI_PROCEDURAL")

    def test_many_islands_gate(self):
        p = texgen_plan.build_plan(self.many_obj, [self.ref], route="auto")
        self.assertEqual(p["route"], "A_TRIPO_PBR")
        self.assertGreater(p["inspect"]["uv_islands_welded"], 200)
        gates = {g["id"]: g for g in p["gates"]}
        self.assertFalse(gates["uv_islands"]["ok"])
        p2 = texgen_plan.build_plan(self.many_obj, [self.ref], route="project")
        self.assertEqual(p2["route"], "B_PROJECT_BAKE")
        self.assertIn("uv_islands", {g["id"] for g in p2["blocking"]})
        p3 = texgen_plan.build_plan(self.many_obj, [self.ref], route="ai")
        self.assertIn("uv_islands", {g["id"] for g in p3["blocking"]})

    def test_dense_uv_exact_overlap_not_sampled_false_positive(self):
        # 16×16 紧密铺满但互不重叠的小方格（512 三角）：旧 64×64 采样会读成 >0.9 重叠，
        # 精确 SAT 面积重叠应为 0；门禁必须采用精确读数，否则整库密集 UV 会被误判。
        p = self.tmp / "dense_grid.obj"
        lines = ["o grid"]
        vi = ti = 1
        n = 16
        for r in range(n):
            for c in range(n):
                x0, y0 = c / n, r / n
                x1, y1 = x0 + 0.85 / n, y0 + 0.85 / n
                base = float(r * n + c)
                lines += [f"v {base} 0 0", f"v {base + 1} 0 0", f"v {base + 1} 1 0", f"v {base} 1 0"]
                lines += [f"vt {x0} {y0}", f"vt {x1} {y0}", f"vt {x1} {y1}", f"vt {x0} {y1}"]
                lines += [f"f {vi}/{ti} {vi + 1}/{ti + 1} {vi + 2}/{ti + 2}",
                          f"f {vi}/{ti} {vi + 2}/{ti + 2} {vi + 3}/{ti + 3}"]
                vi += 4
                ti += 4
        p.write_text("\n".join(lines) + "\n", encoding="utf-8")
        plan = texgen_plan.build_plan(p, [self.ref], route="ai")
        ins = plan["inspect"]
        gates = {g["id"]: g for g in plan["gates"]}
        self.assertGreater(ins["uv_overlap_sampled"], 0.5)
        self.assertLess(ins["uv_overlap"], 0.01)
        self.assertTrue(gates["uv_overlap"]["ok"])
        self.assertIn("uv_injectivity", ins["uv_overlap_method"])

    def test_missing_refs_needs_input(self):
        p = texgen_plan.build_plan(self.ok_obj, [], route="auto")
        self.assertEqual(p["route"], "NEEDS_INPUT")
        self.assertIn("references", {g["id"] for g in p["blocking"]})
        p2 = texgen_plan.build_plan(self.ok_obj, [], route="ai")
        self.assertIn("references", {g["id"] for g in p2["blocking"]})

    def test_existing_complete_texture_patch(self):
        feat = {
            "references": [str(self.ref)], "has_uv": True, "vt": 4,
            "uv_islands_welded": 3, "uv_overlap": 0.1,
            "texture_present": True, "texture_complete": True, "texture_images": 4,
        }
        d = texgen_routes.choose_route(feat, route="auto")
        self.assertEqual(d["route"], "PATCH_EXISTING")
        self.assertEqual(d["blocking"], [])

    def test_bad_inputs(self):
        with self.assertRaises(ValueError):
            texgen_routes.normalize_route("nope")
        with self.assertRaises(ValueError):
            texgen_routes.choose_route({"references": [], "has_uv": False}, target=0.2)
        with self.assertRaises(FileNotFoundError):
            texgen_plan.build_plan(self.tmp / "missing.obj", [self.ref])


    def test_atlas_groups_connected_to_plan(self):
        # 双材质 OBJ：面按 usemtl 分到 2 个 Atlas Group，预算 DP 接入 plan，渲染出组清单
        obj = self.tmp / "two_mat.obj"
        lines = ["o two_mat"]
        for i in range(2):
            x = i * 3.0
            lines += [f"v {x} 0 0", f"v {x + 1} 0 0", f"v {x + 1} 1 0", f"v {x} 1 0"]
            u0 = 0.05 + i * 0.5
            lines += [f"vt {u0} 0.05", f"vt {u0 + 0.3} 0.05", f"vt {u0 + 0.3} 0.35", f"vt {u0} 0.35"]
            a, b, c, d = 4 * i + 1, 4 * i + 2, 4 * i + 3, 4 * i + 4
            t = 4 * i + 1
            lines.append("usemtl " + ("face" if i == 0 else "hair"))
            lines += [f"f {a}/{t} {b}/{t + 1} {c}/{t + 2}", f"f {a}/{t} {c}/{t + 2} {d}/{t + 3}"]
        obj.write_text("\n".join(lines) + "\n", encoding="utf-8")
        p = texgen_plan.build_plan(obj, [self.ref], route="ai", res=1024, atlas_budget_res=1024)
        ap = p["atlas"]
        self.assertTrue(ap["available"], ap)
        self.assertEqual(ap["source"]["grouping"], "material")
        self.assertEqual(ap["texture_count"], 2)
        self.assertEqual(sum(g["face_count"] for g in ap["groups"]), 4)
        self.assertEqual({g["kind"] for g in ap["groups"]}, {"face", "hair"})
        self.assertEqual({g["uv_route"] for g in ap["groups"]}, {"preserve_uv", "direction_field"})
        self.assertLessEqual(ap["used_texels"], ap["budget_texels"])
        self.assertIn("Atlas Group 规划", texgen_plan.render_plan(p))
        self.assertTrue(any("texgen_atlas_pipeline.py" in c for c in p["next_commands"]))
        p2 = texgen_plan.build_plan(obj, [self.ref], route="ai", atlas=False)
        self.assertNotIn("atlas", p2)
        pz = texgen_plan.build_plan(self.zero_obj, [self.ref], route="ai")
        self.assertFalse(pz["atlas"]["available"])
        print("OK atlas_groups_connected_to_plan")

    def test_render_plan_has_key_sections(self):
        p = texgen_plan.build_plan(self.ok_obj, [self.ref], route="ai")
        text = texgen_plan.render_plan(p)
        for key in ("贴图生成统筹", "路线: E_AI_TEXTURE", "门禁:", "产出:", "验收:", "下一步命令:", "7.5 成",
                    "观感三维度", "参考图对齐", "几何-贴图一致", "局部质量", "6 标准视图"):
            self.assertIn(key, text)

    def test_brief_four_stages(self):
        p = texgen_plan.build_plan(self.ok_obj, [self.ref], route="ai", target=0.75)
        text = texgen_brief.render_brief(p)
        for key in ("阶段 0", "等确认", "阶段 1", "阶段 2", "阶段 3",
                    "7.5 成", "2048", "不改网格拓扑", "UV 冻结", "不得修改任何颜色",
                    "贴图技术导演", "工具与安全契约", "视角覆盖表", "推断区",
                    "可见性", "护栏", "只重烘不重生成", "参考图对齐", "几何-贴图一致", "局部质量",
                    "--before"):
            self.assertIn(key, text)
        text2 = texgen_brief.render_brief(
            texgen_plan.build_plan(self.ok_obj, [self.ref], route="ai", deliver="procedural"))
        self.assertIn("烘成 UV 贴图", text2)

    def test_plan_json_from_file_brief(self):
        p = texgen_plan.build_plan(self.ok_obj, [self.ref], route="ai")
        jp = self.tmp / "plan.json"
        jp.write_text(json.dumps(p, ensure_ascii=False), encoding="utf-8")
        plan = texgen_brief.build_brief(plan_path=jp)
        self.assertEqual(plan["route"], "E_AI_TEXTURE")
        self.assertIn("贴图生成任务书", texgen_brief.render_brief(plan))


class TestAutoRoute(unittest.TestCase):
    """质量驱动自动路线最小闭环：保留 / 最小修复 / 拒绝回滚 / 原子写。"""

    def setUp(self):
        self.td = tempfile.TemporaryDirectory(prefix="texgen_auto_")
        self.tmp = Path(self.td.name)
        self.ref = self.tmp / "ref.png"
        self.ref.write_bytes(_png_header(8, 8))

    def tearDown(self):
        self.td.cleanup()

    def _mesh(self, name, V, VT, F, FT):
        from tools.uv import uv_legalize as LG
        p = self.tmp / name
        LG.write_uv_obj(p, np.asarray(V, float), np.asarray(VT, float),
                        np.asarray(F, dtype=object), np.asarray(FT, dtype=object))
        return p

    def _clean(self):
        V = [[0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0]]
        VT = [[0.05, 0.05], [0.95, 0.05], [0.95, 0.95], [0.05, 0.95]]
        F = [[0, 1, 2, 3]]; FT = [[0, 1, 2, 3]]
        return self._mesh("clean.obj", V, VT, F, FT)

    def _degenerate(self):
        V = [[0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0]]
        VT = [[0, 0], [0, 0], [0, 0], [0, 0]]
        F = [[0, 1, 2, 3]]; FT = [[0, 1, 2, 3]]
        return self._mesh("deg.obj", V, VT, F, FT)

    def _unresolved_overlap(self):
        V = [[0, 0, 0], [1, 0, 0], [0, 1, 0],
             [5, 0.2, 0.1], [6.1, 0.1, 0.2], [5.2, 1.3, 0.4]]
        VT = [[0.0, 0.0], [0.5, 0.0], [0.0, 0.5],
              [0.1, 0.1], [0.6, 0.1], [0.1, 0.6]]
        F = [[0, 1, 2], [3, 4, 5]]; FT = [[0, 1, 2], [3, 4, 5]]
        return self._mesh("ov.obj", V, VT, F, FT)

    def test_retains_clean_without_writing(self):
        obj = self._clean()
        out = self.tmp / "should_not_exist.obj"
        dec = texgen_plan.decide_auto_route(obj, out_path=out, res=512)
        self.assertEqual(dec["status"], "retained")
        self.assertEqual(dec["selected_route"], "retain")
        self.assertTrue(dec["accepted"])
        self.assertFalse(dec["applied"])
        self.assertEqual(dec["output"], str(obj.resolve()))
        self.assertEqual(dec["attempts"], [])
        self.assertEqual(dec["budget"]["stop_reason"], "retain_authorized")
        self.assertFalse(out.exists())
        self.assertEqual(dec["quality_before"]["verdict"], "PASS")
        self.assertTrue(dec["unmeasured"])

    def test_candidate_write_failure_keeps_previous_output(self):
        from tools.uv import uv_legalize

        out = self.tmp / "existing.obj"
        original = b"previous candidate"
        out.write_bytes(original)

        def fail_writer(tmp, *_mesh):
            staged = Path(tmp)
            self.assertEqual(staged.parent, out.parent.resolve())
            self.assertTrue(staged.name.startswith(".auto_route_"))
            self.assertEqual(staged.suffix, ".obj")
            staged.write_bytes(b"partial OBJ")
            self.assertEqual(out.read_bytes(), original)
            raise OSError("candidate writer failed")

        with patch.object(uv_legalize, "write_uv_obj", side_effect=fail_writer):
            with self.assertRaisesRegex(OSError, "candidate writer failed"):
                texgen_plan._write_candidate_atomic(out, None, None, None, None)
        self.assertEqual(out.read_bytes(), original)
        self.assertEqual(list(self.tmp.glob(".auto_route_*.obj")), [])

    def test_accepts_minimal_repair_and_writes_atomically(self):
        obj = self._degenerate()
        before_bytes = obj.read_bytes()
        out = self.tmp / "deg_fixed.obj"
        dec = texgen_plan.decide_auto_route(obj, out_path=out, res=512)
        self.assertEqual(dec["status"], "accepted", dec)
        self.assertEqual(dec["selected_route"], "minimal_repair")
        self.assertTrue(dec["accepted"] and dec["applied"])
        self.assertTrue(out.is_file())
        self.assertEqual(obj.read_bytes(), before_bytes, "输入件必须保持原样")
        self.assertEqual(dec["quality_before"]["verdict"], "FAIL")
        self.assertEqual(dec["quality_after"]["verdict"], "PASS")
        self.assertEqual(dec["quality_before"]["facts"]["zero_area"], 2)
        self.assertEqual(dec["quality_after"]["facts"]["zero_area"], 0)
        cc = dec["change_cost"]
        self.assertGreaterEqual(cc["vt_added"], 1)
        self.assertGreaterEqual(cc["affected_faces"], 1)
        self.assertTrue(cc["geometry_unchanged"])
        self.assertEqual(dec["attempts"][0]["route"], "minimal_repair")
        self.assertTrue(dec["attempts"][0]["accepted"])
        from tools.uv import uv_semantic_core as core
        V2, VT2, F2, FT2 = core.load_obj(str(out))
        self.assertEqual(len(V2), 4)
        self.assertGreater(len(VT2), 4)

    def test_auto_route_preserves_vertex_normals(self):
        """UV 修复只改 UV，不得静默丢掉源 OBJ 的 vn；白模渲染依赖显式顶点法线。"""
        obj = self.tmp / "vn_deg.obj"
        obj.write_text("\n".join([
            "o vn_deg",
            "v 0 0 0", "v 1 0 0", "v 1 1 0", "v 0 1 0",
            "vt 0 0", "vt 0 0", "vt 0 0", "vt 0 0",
            "vn 0 0 1", "vn 0 1 0", "vn 0 0 -1", "vn 1 0 0",
            "f 1/1/1 2/2/2 3/3/3 4/4/4",
        ]) + "\n", encoding="utf-8")
        orig_vn = np.array([[0, 0, 1], [0, 1, 0], [0, 0, -1], [1, 0, 0]], float)
        out = self.tmp / "vn_fixed.obj"
        dec = texgen_plan.decide_auto_route(obj, out_path=out, res=512)
        self.assertEqual(dec["status"], "accepted", dec)
        lines = out.read_text(encoding="utf-8").splitlines()
        vns = [l.split()[1:4] for l in lines if l.startswith("vn ")]
        self.assertEqual(len(vns), 4, "必须保留 4 条 vn")
        vns = np.asarray(vns, float)
        face = next(l for l in lines if l.startswith("f ")).split()[1:]
        self.assertEqual(len(face), 4)
        for tok in face:
            parts = tok.split("/")
            self.assertEqual(len(parts), 3, tok)
            vi, ni = int(parts[0]), int(parts[2])
            self.assertTrue(np.allclose(vns[ni - 1], orig_vn[vi - 1], atol=1e-6),
                            (tok, vns[ni - 1], orig_vn[vi - 1]))

    def test_rejects_unresolved_and_rolls_back(self):
        obj = self._unresolved_overlap()
        out = self.tmp / "ov_out.obj"
        out.write_text("PREEXISTING\n", encoding="utf-8")
        before_bytes = obj.read_bytes()
        dec = texgen_plan.decide_auto_route(obj, out_path=out, res=512)
        self.assertEqual(dec["status"], "rejected", dec)
        self.assertEqual(dec["selected_route"], "needs_rebuild_or_manual")
        self.assertFalse(dec["accepted"] or dec["applied"])
        self.assertEqual(dec["output"], str(obj.resolve()))
        self.assertEqual(out.read_text(encoding="utf-8"), "PREEXISTING\n", "拒绝候选不能覆盖已有输出")
        self.assertEqual(obj.read_bytes(), before_bytes)
        self.assertTrue(dec["attempts"])
        self.assertTrue(all(not a.get("accepted") for a in dec["attempts"] if not a.get("skipped")))
        self.assertEqual(dec["budget"]["stop_reason"], "budget_exhausted_no_acceptable_candidate")
        self.assertIn("unknown_overlap", dec["attempts"][0]["quality_after"]["hard_fail_kinds"])

    def test_refuses_in_place_output(self):
        obj = self._degenerate()
        with self.assertRaises(ValueError):
            texgen_plan.decide_auto_route(obj, out_path=obj, res=512)

    def test_unsupported_non_obj(self):
        g = self.tmp / "a.glb"
        _write_glb(g)
        dec = texgen_plan.decide_auto_route(g)
        self.assertFalse(dec["supported"])
        self.assertEqual(dec["status"], "unsupported")
        self.assertFalse(dec["accepted"])

    def test_cli_and_render_section(self):
        obj = self._degenerate()
        out = self.tmp / "cli_out.obj"
        jp = self.tmp / "plan.json"
        r = subprocess.run(
            [sys.executable, "-X", "utf8", str(PLAN), str(obj), "--ref", str(self.ref),
             "--no-atlas", "--res", "512", "--auto-route", "--auto-out", str(out),
             "--json", str(jp)],
            capture_output=True, text=True, encoding="utf-8", errors="replace")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("质量路线决策（auto）", r.stdout)
        self.assertIn("未测量（不等于通过）", r.stdout)
        plan = json.loads(jp.read_text(encoding="utf-8"))
        ar = plan["auto_route"]
        self.assertEqual(ar["status"], "accepted")
        self.assertTrue(out.is_file())
        self.assertTrue(any(str(out.resolve()) in c for c in plan["next_commands"]),
                        "接受后的下一步命令必须指向候选产物")
        piped = texgen_plan.render_plan(
            texgen_plan.build_plan(obj, [self.ref], res=512, atlas=False,
                                   auto_route=True, auto_out=self.tmp / "render_out.obj"))
        self.assertIn("路线=minimal_repair", piped)
        self.assertIn("未测量（不等于通过）", piped)


class TestCheck(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory(prefix="texgen_check_")
        self.tmp = Path(self.td.name)

    def tearDown(self):
        self.td.cleanup()

    def test_glb_basecolor_pass(self):
        g = self.tmp / "a.glb"
        _write_glb(g, side=2048)
        rep = texgen_check.check(g, "basecolor", 2048)
        self.assertEqual(texgen_check.decide(rep), "pass")

    def test_glb_pbr_fail_and_res_warn(self):
        g = self.tmp / "a.glb"
        _write_glb(g, side=1024)
        rep = texgen_check.check(g, "pbr", 2048)
        self.assertEqual(texgen_check.decide(rep), "fail")
        codes = {i["code"] for i in rep["issues"]}
        self.assertIn("PBR_INCOMPLETE", codes)
        self.assertIn("RES_MISMATCH", codes)

    def test_glb_no_image_fail(self):
        g = self.tmp / "empty.glb"
        _write_glb(g, side=2048, with_base=False)
        rep = texgen_check.check(g, "basecolor", 2048)
        self.assertEqual(texgen_check.decide(rep), "fail")
        self.assertIn("NO_BASECOLOR", {i["code"] for i in rep["issues"]})

    def test_obj_pass_warn_fail(self):
        ok = _write_textured_obj(self.tmp / "ok", side=2048)
        self.assertEqual(texgen_check.decide(texgen_check.check(ok, "basecolor", 2048)), "pass")
        small = _write_textured_obj(self.tmp / "small", side=1024)
        self.assertEqual(texgen_check.decide(texgen_check.check(small, "basecolor", 2048)), "conditional pass")
        nobase = _write_textured_obj(self.tmp / "nobase", side=2048, base=False)
        self.assertEqual(texgen_check.decide(texgen_check.check(nobase, "basecolor", 2048)), "fail")

    def test_before_same_structure_pass(self):
        before = _write_textured_obj(self.tmp / "before", side=2048, base=False)
        after = _write_textured_obj(self.tmp / "after", side=2048, base=True)
        rep = texgen_check.check(after, "basecolor", 2048, before=before)
        self.assertEqual(texgen_check.decide(rep), "pass", rep["issues"])
        self.assertTrue(rep["before"]["checked"])
        self.assertNotIn("GEOMETRY_CHANGED", {i["code"] for i in rep["issues"]})

    def test_before_geometry_changed_fail(self):
        before = _write_textured_obj(self.tmp / "before", side=2048, base=True)
        after = _write_textured_obj(self.tmp / "after", side=2048, base=True, n_quads=2)
        rep = texgen_check.check(after, "basecolor", 2048, before=before)
        self.assertEqual(texgen_check.decide(rep), "fail")
        codes = {i["code"] for i in rep["issues"]}
        self.assertIn("GEOMETRY_CHANGED", codes)
        self.assertIn("UV_CHANGED", codes)


class TestCli(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory(prefix="texgen_cli_")
        self.tmp = Path(self.td.name)
        self.ref = self.tmp / "ref.png"
        self.ref.write_bytes(_png_header(64, 64))
        self.obj = self.tmp / "ok.obj"
        _write_obj(self.obj, 1, uv=True, spread=False)

    def tearDown(self):
        self.td.cleanup()

    def _run(self, script, *args):
        return subprocess.run([sys.executable, "-X", "utf8", str(script), *args],
                              capture_output=True, text=True, encoding="utf-8", errors="replace")

    def test_plan_cli_json(self):
        out = self.tmp / "plan.json"
        r = self._run(PLAN, str(self.obj), "--ref", str(self.ref), "--route", "ai", "--json", str(out))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("贴图生成统筹", r.stdout)
        plan = json.loads(out.read_text(encoding="utf-8"))
        self.assertEqual(plan["route"], "E_AI_TEXTURE")
        self.assertEqual(plan["target_fidelity"], 0.75)

    def test_brief_cli_out(self):
        out = self.tmp / "brief.md"
        r = self._run(BRIEF, str(self.obj), "--ref", str(self.ref), "--route", "ai", "--out", str(out))
        self.assertEqual(r.returncode, 0, r.stderr)
        text = out.read_text(encoding="utf-8")
        self.assertIn("阶段 0", text)
        self.assertIn("7.5 成", text)

    def test_check_cli_result_line(self):
        g = self.tmp / "a.glb"
        _write_glb(g, side=2048)
        r = self._run(CHECK, str(g), "--expect", "basecolor", "--res", "2048")
        self.assertEqual(r.returncode, 0, r.stderr)
        last = [x for x in r.stdout.strip().splitlines() if x.strip()][-1]
        self.assertTrue(last.startswith("RESULT "), last)
        self.assertEqual(json.loads(last[len("RESULT "):])["verdict"], "pass")
        r2 = self._run(CHECK, str(g), "--expect", "pbr")
        self.assertEqual(r2.returncode, 1, r2.stderr)
        last2 = [x for x in r2.stdout.strip().splitlines() if x.strip()][-1]
        self.assertEqual(json.loads(last2[len("RESULT "):])["verdict"], "fail")


if __name__ == "__main__":
    unittest.main()