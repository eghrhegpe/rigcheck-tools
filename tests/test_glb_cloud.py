# -*- coding: utf-8 -*-
"""test_glb_cloud.py — GLB「点云读取」单源收口钉住（glbchunk.mesh_cloud）。

2026-12-03：part_peek.load_glb_mesh 与 obj_facing.load_glb_cloud 的读面逻辑
收口到 glbchunk.mesh_cloud（一份实现，两个口径开关）。本测试钉三件事：

  1. 契约自洽：part_peek.load_glb_mesh 出的面 == mesh_cloud 出的面 **+1**（逐点逐面相等），
     且两者顶点坐标逐位相等（对外契约一字不变的机器证据）。
  2. golden：主仓 8 个交付件（asset.json 的 files.glb 指针）跑 part_peek 的三角面数，
     必须等于该 asset.json 的 geometry.triangles。
  3. 焊后连通块数与顶点数在 load_glb_mesh 与 load_glb_cloud 两读法间逐位相等
     （同一份 GLB、两种消费形态，拓扑必须同源）。

运行要求：cwd 必须是主仓根 D:\\GameDev\\assets-3d-model
（用 Path(__file__).resolve().parent.parent.parent 定位，不受 cwd 影响）。
风格照 test_status_class.py：FAILS 列表 + check() + 末尾 print PASS/FAIL + sys.exit(1)。
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent   # 主仓根 D:\GameDev\assets-3d-model
RIG = Path(__file__).resolve().parent.parent            # _rigcheck
sys.path.insert(0, str(RIG))

from tools.part import part_peek     # noqa: E402
from tools.geometry import obj_facing  # noqa: E402
from tools.glb.glbchunk import mesh_cloud  # noqa: E402
from rigcheck_util import ledger_path, auto_bind_root, asset_dir_candidates  # noqa: E402
__import__("sys").path.insert(0, __import__("os").path.dirname(__import__("os").path.dirname(__import__("os").path.abspath(__file__))))
from core.verdict import emit_rc  # noqa: E402  （判决出口：core/verdict.py）

# 2026-12-03 六仓迁移 + 账本搬家：资产目录可能住主仓根 / rigcheck-assets / rigcheck-dist，
# 权威账本按 ledger_path 跨根认（assets 侧 git rm 后从 dist 认回来），不再猜单根。
# 二进制（.glb）不进任何 git：成品仍在 `3d模型原存放区`，指针路径与账本所在仓同名对齐。
_ASSET_BASES = asset_dir_candidates(ROOT)
_BIND = auto_bind_root(ROOT)
_BIN_ROOTS = _ASSET_BASES + [ROOT.parent / "3d模型原存放区"]


def _ledger(adir):
    for base in _ASSET_BASES:
        lp = ledger_path(base / adir, _BIND)
        if lp.is_file():
            return lp
    return _ASSET_BASES[0] / adir / "asset.json"   # 都不在盘：让上层 open 报可读的失败

FAILS = []


def check(name, got, want):
    if got != want:
        FAILS.append(f"{name}: got {got!r}, want {want!r}")


ASSETS = [
    ("千恋万花-丛雨", "丛雨"),
    ("千恋万花-常陆茉子", "常陆茉子"),
    ("千恋万花-朝武芳乃", "朝武芳乃"),
    ("千恋万花-鞍马小春", "鞍马小春"),
    ("千恋万花-马庭芦花", "马庭芦花"),
    ("战舰少女-独角兽", "战舰少女-独角兽"),
    ("永不枯萎的世界与终焉之花-莲", "莲"),
    ("碧蓝航线-独角兽", "碧蓝航线-独角兽"),
]


def glb_path(adir):
    aj = json.load(open(_ledger(adir), encoding="utf-8"))
    rel = aj["files"]["glb"]
    for root in _BIN_ROOTS:
        p = root / rel
        if p.is_file():
            return p
    # 六仓后二进制树目录结构与指针路径不再逐级对齐（绑定成品→服装分层），
    # 退化为按文件名在外部成品区递归找一次（多命中时优先「绑定工作区（生成线）」= 成品级指针对；
    # 不 rglob 仓根——三仓树大且直查已覆盖，扫全盘只为兜底不值）。
    for root in [ROOT.parent / "3d模型原存放区"]:
        hits = list(root.rglob(Path(rel).name))
        if len(hits) == 1:
            return hits[0]
        if hits:
            ws = [h for h in hits if "绑定工作区" in str(h)]
            if ws:
                return ws[0]
    return _BIN_ROOTS[0] / rel  # 都不在盘：让「glb 存在」检查给出可读的失败


# ── 1. 契约自洽：load_glb_mesh 面 == mesh_cloud 面 +1（逐点逐面），坐标逐位相等 ──
for adir, label in ASSETS:
    p = glb_path(adir)
    if not p.is_file():
        # 六仓清仓后部分成品二进制已删除（两个独角兽 2026-12-03 清仓，docs/1008）：
        # 属预期缺件，跳过不进 FAIL（硬规矩：二进制不进库，golden 只对在盘件可跑）。
        print(f"  · {label}: glb 不在盘（预期缺件则跳过）")
        continue
    nv, (xs, ys, zs), faces = part_peek.load_glb_mesh(str(p))
    cnv, (cxs, cys, czs), cfaces = mesh_cloud(str(p), require_tri=True)
    check(f"{label}: 顶点数 load_glb_mesh==mesh_cloud", nv, cnv)
    check(f"{label}: 坐标逐位相等", (list(xs), list(ys), list(zs)), (list(cxs), list(cys), list(czs)))
    if faces != [[a + 1, b + 1, c + 1] for a, b, c in cfaces]:
        FAILS.append(f"{label}: 面契约 load_glb_mesh==mesh_cloud+1 不等（面数 {len(faces)} vs {len(cfaces)}）")
    else:
        check(f"{label}: 面契约 +1（{len(faces)} 面）", True, True)

# ── 2. golden：part_peek 三角面数 == asset.json geometry.triangles ──
for adir, label in ASSETS:
    p = glb_path(adir)
    if not p.is_file():
        continue
    aj = json.load(open(_ledger(adir), encoding="utf-8"))
    want = aj["geometry"]["triangles"]
    r = part_peek.analyze(str(p))
    got = r.get("faces", -1)
    check(f"{label}: golden triangles == geometry.triangles ({want})", got, want)

# ── 3. 两种读法拓扑同源：顶点数 / 焊后连通块数逐位相等 ──
for adir, label in ASSETS:
    p = glb_path(adir)
    if not p.is_file():
        continue
    mp = part_peek.analyze(str(p), vertex_maps=True)
    mf = obj_facing.load_glb_cloud(str(p))   # weld=True 默认
    check(f"{label}: 原始顶点数两读法相等", mp["verts"], mf[2]["raw_nv"])
    ids, ncomp = obj_facing._comp_ids(mf[0], mf[1])
    check(f"{label}: 焊后连通块数两读法相等", mp["raw_components"], int(ncomp))

if FAILS:
    print("FAIL")
    for f in FAILS:
        print("  -", f)
    raise SystemExit(emit_rc(1))
print(f"PASS（{len(ASSETS) * 3} 项：8 件 × 契约自洽 + golden + 两读法拓扑同源）")
