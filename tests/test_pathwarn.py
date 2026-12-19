# -*- coding: utf-8 -*-
"""test_pathwarn — 路径预警口径（docs/1110 补记三）

钉住五件事：
1. refs 路径要在**三个资产根**里任一命中才算对；全没命中才报 ref_missing；
2. URL / `_rigcheck/` / 绝对路径不参与检查（不是资产内相对路径）；
3. 缩略图顺序 shots contact → shots front → visual_proof 旧兜底；
4. **多个候选目录不猜**：照样出图，但必须报 thumb_ambiguous 并列出候选；
5. collect 把 md_dangling 拍平成逐条（`doc.misses[]`），by_kind 数得上。
"""
import glob
import json
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
from tools.asset import pathwarn as P

FAIL, N = [], [0]


def ok(name, cond, extra=""):
    N[0] += 1
    if not cond:
        FAIL.append("%s%s" % (name, ("：" + str(extra)) if extra else ""))


def touch(p):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    open(p, "wb").close()


with tempfile.TemporaryDirectory() as td:
    root = td
    base0, base1 = os.path.join(root, "a"), os.path.join(root, "b")
    rep = os.path.join(root, "_rigcheck", "reports")
    os.makedirs(rep)

    # ① refs：一件在两个根里分别命中/缺失
    touch(os.path.join(base0, "系列-alpha", "制服", "front.png"))
    touch(os.path.join(base1, "系列-alpha", "私服", "front.png"))
    refs = {"character_art": "制服/front.png",
            "outfits": {"私服": {"views": {"front": "私服/front.png"}},
                        "缺": {"views": {"front": "缺/front.png"}}},
            "url": "https://example.com/x.png",
            "abs": "_rigcheck/reports/x.png"}
    w = P.check_refs("系列-alpha", refs, (base0, base1))
    ok("两个根都算命中", len([x for x in w if "缺" not in x["path"]]) == 0, w)
    ok("全缺才报一条", len(w) == 1 and w[0]["path"] == "缺/front.png", w)
    ok("URL/仓库绝对口径跳过", all(x["path"] not in ("https://example.com/x.png", "_rigcheck/reports/x.png") for x in w))
    ok("where 带层级", w and w[0]["where"] == "refs.outfits.缺.views.front", w and w[0]["where"])

    # ② 缩略图：四视图 contact 优先，grid/front 退为 fallback
    touch(os.path.join(rep, "shots_epsilon_anim", "contact_sheet.png"))
    touch(os.path.join(rep, "shots_epsilon_anim", "epsilon_anim_grid.png"))
    r0 = P.resolve_thumb("系列-epsilon", "epsilon_tripo", ["shots_epsilon_anim"], rep)
    ok("shots contact 优先", r0["url"].endswith("contact_sheet.png"), r0["url"])

    # ③ 缩略图：无 contact 时 front 优先，shots 内 grid 已退役
    touch(os.path.join(rep, "shots_alpha_anim", "alpha_anim_grid.png"))
    touch(os.path.join(rep, "shots_alpha_anim", "alpha_anim_front.png"))
    r = P.resolve_thumb("系列-alpha", "alpha_tripo", ["shots_alpha_anim"], rep)
    ok("shots grid 退役，front 优先", r["url"].endswith("alpha_anim_front.png"), r["url"])
    ok("单候选不报歧义", r["warn"] is None, r["warn"])

    # ③ 只有 front
    touch(os.path.join(rep, "shots_beta_anim", "beta_anim_front.png"))
    ok("退到 front", P.resolve_thumb("系列-beta", "beta_tripo", ["shots_beta_anim"], rep)["url"]
       .endswith("beta_anim_front.png"))

    # ④ visual_proof 兜底
    touch(os.path.join(rep, "shots_gamma_anim", "gamma_anim_facing.json"))
    touch(os.path.join(rep, "visual_proof", "gray_制服", "gamma_anim_grid.png"))
    ok("visual_proof 兜底", "visual_proof" in P.resolve_thumb("系列-gamma", "gamma_tripo", ["shots_gamma_anim"], rep)["url"])

    # ⑤ 多候选：出图但报歧义
    touch(os.path.join(rep, "shots_alpha_anim2", "alpha_anim2_grid.png"))
    r2 = P.resolve_thumb("系列-alpha", "alpha_tripo", ["shots_alpha_anim", "shots_alpha_anim2"], rep)
    ok("多候选仍出图", bool(r2["url"]), r2["url"])
    ok("多候选必须报歧义", r2["warn"] and r2["warn"]["kind"] == "thumb_ambiguous", r2["warn"])
    ok("歧义列全候选", r2["warn"]["candidates"] == ["shots_alpha_anim", "shots_alpha_anim2"], r2["warn"])

    # ⑥ 无候选
    r3 = P.resolve_thumb("系列-delta", "zzz", ["shots_alpha_anim"], rep)
    ok("无候选 → 空串不报", r3["url"] == "" and r3["warn"] is None, r3)

    # ⑦ collect：md_dangling 拍平
    st = {"assets": [{"dir": "系列-alpha", "asset_id": "alpha_tripo", "refs": refs}],
          "md_dangling": [{"md": "docs/1.md", "misses": [{"ref": "a.png", "kind": "dir_missing"},
                                                          {"ref": "b.png", "kind": "file_missing"}], "n": 2}]}
    d = P.collect(st, rep, (base0, base1), ["shots_alpha_anim"])
    ok("md 拍平成两条", d["by_kind"].get("md_dangling") == 2, d["by_kind"])
    ok("总数相加", d["count"] == 1 + 2, d["count"])
    ok("count_for_asset 只算本件", P.count_for_asset(st["assets"][0], (base0, base1), ["shots_alpha_anim"], rep) == 1)

print("%d/%d" % (N[0] - len(FAIL), N[0]))
for f in FAIL:
    print("FAIL", f)
sys.exit(1 if FAIL else 0)
