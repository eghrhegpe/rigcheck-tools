# -*- coding: utf-8 -*-
"""test_viewer_thumb — 资产卡缩略图的取件判据（docs/1110 遗留：硬拼 URL → 每卡一个 404）

钉住四件事：
1. shots 目录里 `<stem>_grid.png` 已退役，不再作为缩略图；
2. 只有 `<stem>_front.png` 时退而用它；
3. shots 里只剩 facing.json、渲图落在 `visual_proof/` 时能找到；
4. 一张都没有 → 返回空串（前端出占位），**绝不编造 URL**。
"""
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
from tools.viewer import viewer_serve as V

FAIL, N = [], [0]


def ok(name, cond, extra=""):
    N[0] += 1
    if not cond:
        FAIL.append("%s%s" % (name, ("：" + str(extra)) if extra else ""))


def touch(p):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    open(p, "wb").close()


with tempfile.TemporaryDirectory() as td:
    rep = os.path.join(td, "reports")
    # A：shots 内只有已退役的 grid
    touch(os.path.join(rep, "shots_alpha_anim", "alpha_anim_grid.png"))
    # B：shots 内只有 front
    touch(os.path.join(rep, "shots_beta_anim", "beta_anim_front.png"))
    # C：shots 内只有 facing.json，grid 在 visual_proof
    touch(os.path.join(rep, "shots_gamma_anim", "gamma_anim_facing.json"))
    touch(os.path.join(rep, "visual_proof", "gray_制服", "gamma_anim_grid.png"))
    # D：啥都没有
    touch(os.path.join(rep, "shots_delta_anim", "delta_anim_facing.json"))
    dirs = ["shots_alpha_anim", "shots_beta_anim", "shots_gamma_anim", "shots_delta_anim"]

    ok("shots 内退役 grid 不出图", V._asset_thumb("系列-alpha", "alpha_tripo", dirs, rep) == "")
    ok("退到 front", V._asset_thumb("系列-beta", "beta_tripo", dirs, rep)
       == "/_rigcheck/reports/shots_beta_anim/beta_anim_front.png")
    ok("visual_proof 兜底", V._asset_thumb("系列-gamma", "gamma_tripo", dirs, rep)
       == "/_rigcheck/reports/visual_proof/gray_制服/gamma_anim_grid.png")
    ok("都没有 → 空串", V._asset_thumb("系列-delta", "delta_tripo", dirs, rep) == "")
    ok("中文目录按尾段匹配", V._asset_thumb("千恋万花-beta", "系列-beta", dirs, rep)
       == "/_rigcheck/reports/shots_beta_anim/beta_anim_front.png")
    ok("未知资产 → 空串", V._asset_thumb("不存在-zzz", "zzz", dirs, rep) == "")

def skip_or_fail(msg):
    """缺真仓料时允许跳过，但不能把前面已失败的单元断言一起吞成绿。"""
    if FAIL:
        print("%d/%d" % (N[0] - len(FAIL), N[0]))
        for f in FAIL:
            print("FAIL", f)
        raise SystemExit(1)
    print("跳过（不算通过）：" + msg)
    print("0/0")
    raise SystemExit(0)


# 真仓：至少有一件能出图，且给出来的 URL 在盘上真有文件
# 但「真仓」= shots_* 这批渲染件（料不进库，docs/219）：CI / 别人 clone 里没有。
# 没有就跳过这条，且整体自报「跳过（不算通过）」——绿是假的，红是误伤。
_real_shots = __import__("glob").glob(os.path.join(V.REPORTS, "shots_*"))
if not _real_shots:
    skip_or_fail("本机没有 reports/shots_*（料不进库）")
real = V._asset_thumb("千恋万花-常陆茉子", "matsuri_tripo",
                      [os.path.basename(x) for x in __import__("glob").glob(os.path.join(V.REPORTS, "shots_*"))])
if not real:
    # shots_* 在、但这件资产的渲图不在（clone 里常见）：判「thumb 坏了」是误伤。
    skip_or_fail("真仓没有茉子渲图（料不进库）")
ok("真仓茉子能出图", real.startswith("/_rigcheck/reports/"), real)
if real:
    fp = os.path.join(V.ROOT, real.lstrip("/").replace("/_rigcheck/", "_rigcheck/", 1))
    ok("真仓 URL 落盘存在", os.path.isfile(fp), fp)

print("%d/%d" % (N[0] - len(FAIL), N[0]))
for f in FAIL:
    print("FAIL", f)
sys.exit(1 if FAIL else 0)
