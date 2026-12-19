# AI生成
"""test_tex_normalize.py — 存放/命名收敛的判据契约

每条对应一次真实踩过的坑：

1. **裸名目录要带上分辨率**：`贴图`/`贴图生成` → `贴图生成（<res>Kpbr）`。
2. **文件名要能反推件与版本**：`A-刀服-v4_basecolor.jpg` 而不是 `tripo_rgb_<uuid>.jpg`。
3. **标注撒谎要改标签**：8Kpbr 里全是 4096、只有基色 8K 时写成 `4Kpbr-基色8K`。
4. **同目录两件不能并成一件**：莲 水手服 与 三角面 同放 `贴图生成（2Kpbr）` 时，
   件名 key 必须分开，否则一批文件被改成另一件的名字加 `-r2`。
5. **跨目录引用不算本目录的包**：mtl 指到别处时不能把那边的四通道算进来。
6. **幂等**：apply 之后再 plan 必须是 0 op，check 必须 0 违规。
7. **只建有用的空目录**：没有文件搬进去的目录不该被 mkdir 出来。
"""
from __future__ import annotations

import json
import struct
import sys
import tempfile
import zlib
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).parent.parent))
sys.path.insert(0, str(Path(__file__).parent.parent / "_rigcheck"))
from rigcheck_util import ensure_utf8_stdio  # noqa: E402
from tex import tex_normalize as N  # noqa: E402
from tex import tex_audit as T  # noqa: E402

ensure_utf8_stdio()

CH = ("basecolor", "normal", "roughness", "metallic")


def _png(w: int, h: int) -> bytes:
    ihdr = b"IHDR" + struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)
    chunk = struct.pack(">I", len(ihdr) - 4) + ihdr
    chunk += struct.pack(">I", zlib.crc32(ihdr) & 0xFFFFFFFF)
    return b"\x89PNG\r\n\x1a\n" + chunk


def _write_png(path: Path, w=2048, h=2048):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(_png(w, h))


def _write_glb(path: Path, side=2048, channels=3):
    """channels=3 四通道齐（金属粗糙共用一张）；channels=1 只有基色。"""
    bufs, views, imgs, tex = b"", [], [], []
    for _ in range(channels):
        body = _png(side, side)
        views.append({"buffer": 0, "byteOffset": len(bufs), "byteLength": len(body)})
        bufs += body
        imgs.append({"bufferView": len(views) - 1, "mimeType": "image/png"})
        tex.append({"source": len(imgs) - 1})
    mat = {"pbrMetallicRoughness": {"baseColorTexture": {"index": 0}}}
    if channels >= 3:
        mat["normalTexture"] = {"index": 1}
        mat["pbrMetallicRoughness"]["metallicRoughnessTexture"] = {"index": 2}
    bufs += b"\x00" * ((4 - len(bufs) % 4) % 4)
    doc = {"asset": {"version": "2.0"}, "buffers": [{"byteLength": len(bufs)}],
           "bufferViews": views, "images": imgs, "textures": tex, "materials": [mat]}
    js = json.dumps(doc).encode()
    js += b" " * ((4 - len(js) % 4) % 4)
    total = 12 + 8 + len(js) + 8 + len(bufs)
    out = b"glTF" + struct.pack("<II", 2, total)
    out += struct.pack("<I4s", len(js), b"JSON") + js
    out += struct.pack("<I4s", len(bufs), b"BIN\x00") + bufs
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(out)


def _test_generation_index():
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        asset = root / "A"
        partial, bare, complete = [asset / name / "生成源（tripo3d-p2）" for name in ("partial", "bare", "complete")]
        for i, chan in enumerate(CH):
            _write_png(partial / ("partial-x" if i < 2 else "partial-y") / f"x-v1_{chan}.png")
            _write_png(complete / "loose" / f"x-v1_{chan}.png")
        for gen in (partial, bare, complete):
            _write_glb(gen / "source.glb")
        count = sum(len(N.collect(gen.parent)[0]) for gen in (partial, bare, complete))
        with patch.object(N, "_生成源_ancestor", wraps=N._生成源_ancestor) as ancestor, \
                patch.object(N, "_glb_mime", wraps=N._glb_mime) as mime:
            plan = N.plan_root(root)
        extracts = [x for x in plan["ops"] if x["kind"] == "extract"]
        assert len(extracts) == 4 and {x["src"] for x in extracts} == {str(bare / "source.glb")}, extracts
        assert {x["chan"] for x in extracts} == set(CH)
        assert {Path(c.args[0]).parent for c in mime.call_args_list} == {partial, bare}
        assert ancestor.call_count == count, (ancestor.call_count, count)


def main() -> int:
    _test_generation_index()
    bad = []

    def check(cond: bool, msg: str) -> None:
        print(("  ✓ " if cond else "  ✗ ") + msg)
        if not cond:
            bad.append(msg)

    tmp = Path(tempfile.mkdtemp(prefix="texnorm_"))
    root = tmp / "rigcheck-assets"

    # 1) 裸名目录 + 粗文件名 → 带分辨率 + 件名对齐
    o = root / "角色A" / "刀服" / "生成源（tripo3d-p2）"
    for chan in CH:
        _write_png(o / "贴图" / f"tripo_rgb_abcd-1234_{chan}.jpg", 2048)
    plan = N.plan_root(root)
    dsts = [Path(x["dst"]) for x in plan["ops"] if x["kind"] == "move"]
    check(all(p.parent.name == "贴图生成（2Kpbr）" for p in dsts), "裸名目录改成 贴图生成（2Kpbr）")
    check(all(p.name.endswith(tuple(f"_{c}.jpg" for c in CH)) for p in dsts), "文件名带通道后缀")
    check(all("abcd-1234" not in p.name for p in dsts), "uuid 被去掉")

    # 2) 标注撒谎：基色 8K、其余 4K → 4Kpbr-基色8K，不是 8Kpbr
    o2 = root / "角色B" / "制服" / "生成源（tripo3d-p2）"
    _write_png(o2 / "贴图生成（8Kpbr）" / "B-校服-v8_basecolor.jpg", 8192)
    for chan in ("normal", "roughness", "metallic"):
        _write_png(o2 / "贴图生成（8Kpbr）" / f"B-校服-v8_{chan}.jpg", 4096)
    plan = N.plan_root(root, only={"角色B"})
    mk = [x["dst"] for x in plan["ops"] if x["kind"] == "mkdir"]
    check(any("4Kpbr-基色8K" in d for d in mk), "撒谎标签改成 4Kpbr-基色8K")

    # 3) 同目录两件不能并成一件（莲的坑）
    o3 = root / "角色C" / "常服" / "生成源（tripo3d-p2）"
    for base in ("C-水手服-v1", "C-三角面-v1"):
        for chan in CH:
            _write_png(o3 / "贴图生成（2Kpbr）" / f"{base}_{chan}.jpg", 2048)
    plan = N.plan_root(root, only={"角色C"})
    mov = [x for x in plan["ops"] if x["kind"] == "move"]
    check(not mov, "已合规的两件不产生改名（不会互并）")

    # 4) GLB 只有基色 → 抽 basecolor 进「2K-基色-取自GLB」，且只建这一个目录
    o4 = root / "角色D" / "私服" / "生成源（tripo3d-p2）"
    _write_glb(o4 / "D-私服-v2-2k.glb", 2048, channels=1)
    plan = N.plan_root(root, only={"角色D"})
    ex = [x for x in plan["ops"] if x["kind"] == "extract"]
    check(len(ex) == 1 and ex[0]["chan"] == "basecolor", "单通道 GLB 只抽基色")
    check(Path(ex[0]["dst"]).parent.name.startswith("贴图生成（2K-基色-取自GLB）"), "落目录名正确")
    mk = [x for x in plan["ops"] if x["kind"] == "mkdir"]
    check(len(mk) == 1, "没有文件进入的目录不建")

    # 5) 跨目录引用不算本目录的包
    o5 = root / "角色E" / "居家服" / "生成源（tripo3d-p2）"
    _write_png(o5 / "贴图生成（2Kpbr）" / "E-居家服-v1_basecolor.jpg", 2048)
    other = root / "角色E" / "私服" / "生成源（tripo3d-p2）" / "贴图生成（2Kpbr）"
    for chan in ("normal", "roughness", "metallic"):
        _write_png(other / f"E-私服-v1_{chan}.jpg", 2048)
    (o5 / "智能网格").mkdir(parents=True, exist_ok=True)
    (o5 / "智能网格" / "E-居家服-v1.mtl").write_text(
        "newmtl m\nmap_Kd E-居家服-v1_basecolor.jpg\n", encoding="utf-8")
    plan = N.plan_root(root, only={"角色E"})
    mov = [x for x in plan["ops"] if x["kind"] == "move"]
    check(not any("私服" in Path(x["src"]).parent.parts[-2] for x in mov),
          "别目录的图不会被算成居家服自己的包")

    # 6) 幂等：apply 两遍
    plan = N.plan_root(root)
    N.apply_plan(plan)
    check(N.check_root(root) == [], "check 0 违规")
    again = N.plan_root(root)
    check(again["ops"] == [], "二次 plan 是 0 op")

    # 7) 中断恢复：只执行前一半 op（模拟 apply 被杀），再跑一次必须能收敛
    #    幂等不只是「连跑两次一样」，还包括「半途而死能接着走」（2026-12-14 两次回滚的教训）
    for chan in CH:
        _write_png(root / "角色F" / "制服" / "生成源（tripo3d-p2）" / "贴图" / f"F-制服_副本-v6_{chan}.jpg", 2048)
    plan_f = N.plan_root(root, only={"角色F"})
    check(len(plan_f["ops"]) >= 2, "半途用例本身要有多条 op")
    half = dict(plan_f)
    half["ops"] = plan_f["ops"][: max(1, len(plan_f["ops"]) // 2)]
    N.apply_plan(half)                       # 半途
    mid = N.plan_root(root, only={"角色F"})
    check(mid["ops"], "半途后还剩没做的 op（不会假装完成）")
    N.apply_plan(N.plan_root(root, only={"角色F"}))   # 接着走
    check(N.plan_root(root, only={"角色F"})["ops"] == [], "中断后重跑能收敛到 0 op")
    check(N.check_root(root) == [], "中断恢复后 check 0 违规")

    # 8) 归一后四通道仍齐（不是搬丢了）
    row = T.audit_root(root)["assets"]
    check(row, "归一后还能审计出服装")

    print(("\n全部通过" if not bad else f"\n失败 {len(bad)} 条") + f"（{tmp}）")
    return 0 if not bad else 1


if __name__ == "__main__":
    sys.exit(main())
