# -*- coding: utf-8 -*-
"""test_part_roles.py — 角色推断的回归（纯函数，无 bpy）

夹具来自真实资产的特征导出（part_features.py），不是手捏数：
  card1/card2 = 巫女服 H3.5；koharu = 小春整族重建后；c2/matsuri/unicorn = 历史单壳件。
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from tools.part import part_roles as pr
__import__("sys").path.insert(0, __import__("os").path.dirname(__import__("os").path.dirname(__import__("os").path.abspath(__file__))))
from core.verdict import emit_rc  # noqa: E402  （判决出口：core/verdict.py）

BONES = [
    "DEF-spine", "DEF-spine.001", "DEF-spine.002", "DEF-spine.003", "DEF-spine.004",
    "DEF-spine.005", "DEF-spine.006",
    "DEF-pelvis.L", "DEF-pelvis.R", "DEF-thigh.L", "DEF-thigh.R",
    "DEF-shin.L", "DEF-shin.R", "DEF-foot.L", "DEF-foot.R", "DEF-toe.L", "DEF-toe.R",
    "DEF-breast.L", "DEF-breast.R", "DEF-shoulder.L", "DEF-shoulder.R",
    "DEF-upper_arm.L", "DEF-upper_arm.R", "DEF-forearm.L", "DEF-forearm.R",
    "DEF-hand.L", "DEF-hand.R", "DEF-palm.01.L", "DEF-palm.01.R",
    "DEF-thumb.03.L", "DEF-f_pinky.03.L",
]

FIX = {
    "card1:arm_L": {"name": "arm_L", "verts": 5622, "bbox": [-0.4429, -0.0474, -0.0801, 0.0551, 0.0012, 0.4081], "zspan": 0.4068, "zhalf": 0.2034, "xspan": 0.3954, "crosses_mid": False, "side": "R", "top_bones": [["DEF-spine.004", 0.31], ["DEF-spine.003", 0.296], ["DEF-shoulder.L", 0.267], ["DEF-upper_arm.L", 0.128]], "height": 1.0},
    "card1:cloth_long": {"name": "cloth_long", "verts": 15591, "bbox": [-0.3304, 0.3299, -0.1238, 0.125, -0.5, 0.2632], "zspan": 0.7632, "zhalf": 0.3816, "xspan": 0.6603, "crosses_mid": True, "side": "L", "top_bones": [["SKIRT-0-1", 0.106], ["SKIRT-4-1", 0.098], ["SKIRT-0-2", 0.075], ["SKIRT-1-2", 0.071], ["SKIRT-7-1", 0.07]], "height": 1.0},
    "card1:cloth_top": {"name": "cloth_top", "verts": 10724, "bbox": [-0.1467, 0.1461, -0.0671, 0.1112, -0.015, 0.4249], "zspan": 0.4398, "zhalf": 0.2199, "xspan": 0.2928, "crosses_mid": True, "side": "R", "top_bones": [["DEF-spine.005", 0.223], ["DEF-spine.002", 0.182], ["DEF-spine.003", 0.172], ["DEF-spine.004", 0.159], ["DEF-breast.L", 0.125]], "height": 1.0},
    "card1:head": {"name": "head", "verts": 7942, "bbox": [-0.1193, 0.1219, -0.046, 0.1112, 0.3407, 0.5], "zspan": 0.1593, "zhalf": 0.0797, "xspan": 0.2412, "crosses_mid": True, "side": "R", "top_bones": [["DEF-spine.006", 0.714], ["DEF-spine.005", 0.216], ["DEF-spine.004", 0.07]], "height": 1.0},
    "koharu:obi_bow_01": {"name": "obi_bow_01", "verts": 1088, "bbox": [-0.0378, 0.0139, -0.0891, -0.0715, 0.6323, 0.7021], "zspan": 0.0699, "zhalf": 0.0349, "xspan": 0.0518, "crosses_mid": True, "side": "R", "top_bones": [["DEF-spine.002", 0.788], ["DEF-spine.001", 0.163], ["DEF-pelvis.R", 0.026], ["DEF-pelvis.L", 0.023]], "height": 0.9995},
    "koharu:body": {"name": "body", "verts": 3994, "bbox": [-0.1003, 0.1052, -0.0652, 0.0598, 0.0, 0.6924], "zspan": 0.6927, "zhalf": 0.3464, "xspan": 0.2057, "crosses_mid": True, "side": "L", "top_bones": [["DEF-foot.L", 0.129], ["DEF-foot.R", 0.121], ["DEF-toe.L", 0.092], ["DEF-toe.R", 0.076], ["DEF-spine.001", 0.073]], "height": 0.9995},
    "koharu:kimono_01": {"name": "kimono_01", "verts": 2555, "bbox": [-0.177, 0.1814, -0.0676, 0.0549, 0.6685, 0.8184], "zspan": 0.15, "zhalf": 0.075, "xspan": 0.3586, "crosses_mid": True, "side": "R", "top_bones": [["DEF-spine.004", 0.331], ["DEF-spine.005", 0.309], ["DEF-spine.003", 0.266], ["DEF-spine.002", 0.093], ["DEF-spine.001", 0.0]], "height": 0.9995},
    "koharu:kimono_02": {"name": "kimono_02", "verts": 1633, "bbox": [-0.0701, 0.0671, -0.0862, 0.0491, 0.623, 0.7241], "zspan": 0.1011, "zhalf": 0.0506, "xspan": 0.1373, "crosses_mid": True, "side": "R", "top_bones": [["DEF-spine.003", 0.567], ["DEF-spine.002", 0.257], ["DEF-spine.004", 0.133], ["DEF-spine.005", 0.033], ["DEF-spine.001", 0.011]], "height": 0.9995},
    "koharu:kimono_03": {"name": "kimono_03", "verts": 1555, "bbox": [-0.1487, 0.1492, -0.1208, 0.1135, 0.4536, 0.6743], "zspan": 0.2208, "zhalf": 0.1104, "xspan": 0.298, "crosses_mid": True, "side": "R", "top_bones": [["DEF-spine.002", 0.362], ["DEF-spine.001", 0.186], ["DEF-pelvis.R", 0.153], ["DEF-pelvis.L", 0.143], ["DEF-spine", 0.09]], "height": 0.9995},
    "koharu:obi_band": {"name": "obi_band", "verts": 401, "bbox": [-0.0564, 0.0535, -0.0779, 0.0266, 0.6675, 0.6792], "zspan": 0.0117, "zhalf": 0.0059, "xspan": 0.1099, "crosses_mid": True, "side": "R", "top_bones": [["DEF-spine.002", 0.92], ["DEF-spine.001", 0.063], ["DEF-pelvis.R", 0.009], ["DEF-pelvis.L", 0.008]], "height": 0.9995},
    "koharu:hair_tail_L": {"name": "hair_tail_L", "verts": 387, "bbox": [0.0725, 0.134, 0.0339, 0.1208, 0.5854, 0.9526], "zspan": 0.3674, "zhalf": 0.1837, "xspan": 0.0616, "crosses_mid": False, "side": "L", "top_bones": [["DEF-spine.006", 1.0]], "height": 0.9995},
    "koharu:shoe_L_01": {"name": "shoe_L_01", "verts": 229, "bbox": [0.0471, 0.0647, -0.0515, -0.0339, 0.0244, 0.041], "zspan": 0.0166, "zhalf": 0.0083, "xspan": 0.0176, "crosses_mid": False, "side": "L", "top_bones": [["DEF-foot.L", 0.629], ["DEF-toe.L", 0.362], ["DEF-shin.L.001", 0.008], ["DEF-shin.L", 0.0]], "height": 0.9995},
    "koharu:sleeve_trim_L_01": {"name": "sleeve_trim_L_01", "verts": 376, "bbox": [0.0657, 0.1008, -0.0198, 0.0388, 0.7305, 0.7681], "zspan": 0.0376, "zhalf": 0.0188, "xspan": 0.0352, "crosses_mid": False, "side": "L", "top_bones": [["DEF-spine.004", 0.349], ["DEF-spine.003", 0.326], ["DEF-spine.005", 0.26], ["DEF-spine.002", 0.064]], "height": 0.9995},
    "koharu:sleeve_trim_L_04": {"name": "sleeve_trim_L_04", "verts": 88, "bbox": [0.0959, 0.1028, -0.0188, -0.0129, 0.7656, 0.7725], "zspan": 0.0068, "zhalf": 0.0034, "xspan": 0.0068, "crosses_mid": False, "side": "L", "top_bones": [["DEF-spine.004", 1.0]], "height": 0.9995},
    "c2:Body": {"name": "Body", "verts": 27764, "bbox": [-0.3723, 0.3723, -0.1501, 0.1501, -0.0, 0.9995], "zspan": 0.9821, "zhalf": 0.4911, "xspan": 0.7317, "crosses_mid": True, "side": "R", "top_bones": [["DEF-spine.006", 0.237], ["DEF-spine.005", 0.055], ["DEF-foot.L", 0.053], ["DEF-breast.L", 0.051], ["DEF-foot.R", 0.051]], "height": 1.0177},
    "matsuri:Matsuri_Body": {"name": "Matsuri_Body", "verts": 26745, "bbox": [-0.3049, 0.3049, -0.1204, 0.1204, -0.0, 0.9995], "zspan": 1.0, "zhalf": 0.5, "xspan": 0.6102, "crosses_mid": True, "side": "L", "top_bones": [["DEF-spine.006", 0.072], ["DEF-spine.001", 0.062], ["DEF-foot.L", 0.036], ["DEF-foot.R", 0.034], ["DEF-breast.L", 0.034]], "height": 0.9995},
    "unicorn:cloth_top": {"name": "cloth_top", "verts": 3111, "bbox": [-0.2671, 0.2671, -0.0422, 0.1062, 0.5312, 0.9844], "zspan": 0.4463, "zhalf": 0.2231, "xspan": 0.5261, "crosses_mid": True, "side": "R", "top_bones": [["DEF-upper_arm.L", 0.223], ["DEF-upper_arm.R", 0.196], ["DEF-breast.R", 0.168], ["DEF-breast.L", 0.136], ["DEF-shoulder.L", 0.064]], "height": 1.0153},
    "unicorn:lid_L": {"name": "lid_L", "verts": 35, "bbox": [0.0028, 0.0403, 0.0475, 0.0729, 0.8849, 0.9064], "zspan": 0.0212, "zhalf": 0.0106, "xspan": 0.0369, "crosses_mid": False, "side": "L", "top_bones": [["DEF-spine.006", 1.0]], "height": 1.0153}
}

OK, BAD = 0, []


def check(name, cond, detail=""):
    global OK
    if cond:
        OK += 1
    else:
        BAD.append((name, detail))


def role(key):
    return pr.propose(FIX[key])["role"]


# 1) 角色
check("cloth_top → cloth_upper", role("card1:cloth_top") == "cloth_upper", role("card1:cloth_top"))
check("cloth_long → cloth_skirt", role("card1:cloth_long") == "cloth_skirt", role("card1:cloth_long"))
check("arm_L → skin_arm", role("card1:arm_L") == "skin_arm", role("card1:arm_L"))
check("head → skin_head", role("card1:head") == "skin_head", role("card1:head"))
check("koharu body → skin_shell", role("koharu:body") == "skin_shell", role("koharu:body"))
check("kimono_01 → cloth_coat（含短袖）", role("koharu:kimono_01") == "cloth_coat", role("koharu:kimono_01"))
check("kimono_03 → cloth_skirt", role("koharu:kimono_03") == "cloth_skirt", role("koharu:kimono_03"))
check("obi_bow_01 → accessory_waist", role("koharu:obi_bow_01") == "accessory_waist", role("koharu:obi_bow_01"))
check("hair_tail_L → hair", role("koharu:hair_tail_L") == "hair", role("koharu:hair_tail_L"))
check("sleeve_trim → accessory_sleeve", role("koharu:sleeve_trim_L_01") == "accessory_sleeve")
check("shoe_L_01 → shoe", role("koharu:shoe_L_01") == "shoe", role("koharu:shoe_L_01"))
check("Body(c2) → skin_shell", role("c2:Body") == "skin_shell", role("c2:Body"))
check("Matsuri_Body → skin_shell", role("matsuri:Matsuri_Body") == "skin_shell")
check("lid_L → skin_head", role("unicorn:lid_L") == "skin_head", role("unicorn:lid_L"))

# 2) 闸门分类：skin/hair/cloth 三档必须由角色唯一决定
check("skin_shell → skin", pr.klass_for("skin_shell") == "skin")
check("hair → hair", pr.klass_for("hair") == "hair")
check("cloth_coat → cloth", pr.klass_for("cloth_coat") == "cloth")
check("unknown → cloth（与旧名表兜底一致，按类取阈值要有定义）",
      pr.klass_for("unknown") == "cloth")
check("control → control（控点单独成桶，不稀释 cloth 桶）",
      pr.klass_for("control") == "control")

# 3) 角色 → 骨集合（族表达式，不按件名写死）
z = pr.zone_for("cloth_upper", "L", BONES)
check("上衣含肩/上臂/脊柱/胯", {"DEF-shoulder.L", "DEF-upper_arm.L", "DEF-spine.003", "DEF-pelvis.L"} <= z, sorted(z))
check("上衣不含大腿/小腿", not (z & {"DEF-thigh.L", "DEF-shin.L"}), sorted(z))
zc = pr.zone_for("cloth_coat", "L", BONES)
check("连体衣含大腿", {"DEF-thigh.L", "DEF-thigh.R"} <= zc)
zk = pr.zone_for("cloth_skirt", "L", BONES)
check("裙含双腿、不含臂", {"DEF-thigh.L", "DEF-thigh.R"} <= zk and not (zk & {"DEF-upper_arm.L"}))
zo = pr.zone_for("accessory_waist", "L", BONES)
check("腰饰只吃 spine/001/002 + 胯", zo == {"DEF-spine.001", "DEF-spine.002", "DEF-pelvis.L", "DEF-pelvis.R"}, sorted(zo))
zh = pr.zone_for("hair", "L", BONES)
check("无发链骨时头发只吃头骨", zh == {"DEF-spine.006"}, sorted(zh))
zh2 = pr.zone_for("hair", "L", BONES + ["DEF-hair_long_L_01"])
check("有发链骨时吃自己那条链", "DEF-hair_long_L_01" in zh2)
zs = pr.zone_for("shoe", "L", BONES)
check("鞋只吃本侧脚/趾/小腿", {"DEF-foot.L", "DEF-toe.L"} <= zs and "DEF-foot.R" not in zs, sorted(zs))
za = pr.zone_for("skin_arm", "L", BONES)
check("手件只吃本侧臂链（.L.001 不串到 R）", {"DEF-upper_arm.L", "DEF-hand.L"} <= za
      and not (za & {"DEF-forearm.R", "DEF-foot.L"}), sorted(za))
zb = pr.zone_for("skin_shell", "L", BONES)
check("整身皮肤 = 全骨架", zb == set(BONES))
check("control/unknown → None（宁可不判，不许兜底）",
      pr.zone_for("control", "L", BONES) is None and pr.zone_for("unknown", "L", BONES) is None)

# 4) 冲突要显式记录（几何与名称矛盾时降置信，而不是静默选一边）
p = pr.propose(FIX["koharu:kimono_03"])
check("kimono_03 的判定会给出理由", bool(p["why"]))

# 5) 文档同步闸：part-roles.md 的角色表必须与机器真源一致（真源在代码，文档不许各抄一份）
import re  # noqa: E402
from tools.part import part_map as pm  # noqa: E402

DOC = (Path(__file__).resolve().parents[2] / ".agents" / "skills" / "3d-asset-pipeline"
       / "references" / "part-roles.md")
if not DOC.exists():
    print("SKIP 文档同步闸（part-roles.md 不在本检出内）")
else:
    text = DOC.read_text(encoding="utf-8")
    sec = text.split("## 角色表", 1)[1].split("\n## ", 1)[0]
    doc_roles = re.findall(r"^\|\s*`([a-z_]+)`\s*\|", sec, re.M)
    code_roles = set(pr._ROLE_FAMILIES)
    check("文档角色表 = 机器真源集合", set(doc_roles) == code_roles,
          "文档缺 %s / 多 %s" % (sorted(code_roles - set(doc_roles)),
                                sorted(set(doc_roles) - code_roles)))
    check("文档角色表无重复行", len(doc_roles) == len(set(doc_roles)), str(doc_roles))
    check("part_map.ALLOWED_ROLES 与真源一致", set(pm.ALLOWED_ROLES) == code_roles,
          str(sorted(set(pm.ALLOWED_ROLES) ^ code_roles)))
    check("文档声明的角色数量与实际一致", ("（%d 个）" % len(code_roles)) in text,
          "实际 %d 个" % len(code_roles))
    # 负控：文档删掉任意一行后这条闸必须判红（证明它不是恒真）
    probe = text.replace("| `shoe` | 鞋 |", "", 1)
    probe_sec = probe.split("## 角色表", 1)[1].split("\n## ", 1)[0]
    probe_roles = set(re.findall(r"^\|\s*`([a-z_]+)`\s*\|", probe_sec, re.M))
    check("负控：文档删一行即判红", probe_roles != code_roles and "shoe" in code_roles,
          str(sorted(code_roles ^ probe_roles)))
    # 骨族列也要与代码一致（逐 role 取最后一列，按「、」与空格切词）
    rows = {}
    for line in sec.splitlines():
        m = re.match(r"^\|\s*`([a-z_]+)`\s*\|(.*)\|\s*$", line)
        if m:
            cells = [c.strip() for c in line.strip().strip("|").split("|")]
            rows[m.group(1)] = cells[-1]
    bone_bad = []
    for role_name, tags in pr._ROLE_FAMILIES.items():
        if not tags:
            continue
        cell = rows.get(role_name, "")
        toks = set(re.split(r"[、,\s]+", cell))
        missing = [t for t in tags if t not in toks]
        if missing:
            bone_bad.append("%s 缺 %s" % (role_name, missing))
    check("文档骨族列 = 代码骨族集合", not bone_bad, "；".join(bone_bad))
    # zone 表：判据 token 必须与代码逐字一致（抄错一个数即判红）
    zsec = text.split("## 几何 zone 圈定", 1)[1].split("\n## ", 1)[0]
    zrows = {}
    for line in zsec.splitlines():
        m = re.match(r"^\|\s*`([a-z_]+)`\s*\|(.*)\|\s*$", line)
        if m:
            zrows[m.group(1)] = m.group(2)
    zbad = []
    for zn in pr._ZONE_PRIORITY:
        cell = zrows.get(zn, "")
        for tok in pr.zone_tokens(zn):
            if tok not in cell:
                zbad.append("%s 缺 %s" % (zn, tok))
    check("文档 zone 表 = 代码 zone 判据", not zbad, "；".join(zbad))
    check("文档 zone 表没有多余 zone 行",
          set(zrows) == set(pr._ZONE_PRIORITY),
          str(sorted(set(zrows) ^ set(pr._ZONE_PRIORITY))))
    # 负控：改错一个 zone token 即判红
    probe2 = text.replace("`z=(0.45,0.60)`", "`z=(0.46,0.60)`", 1)
    zsec2 = probe2.split("## 几何 zone 圈定", 1)[1].split("\n## ", 1)[0]
    miss2 = [t for t in pr.zone_tokens("skirt")
             if t not in probe2.split("## 几何 zone 圈定", 1)[1].split("\n## ", 1)[0]]
    check("负控：zone token 写错即判红", bool(miss2), str(miss2))
    # 硬边表：token 与代码逐字一致
    ssec = text.split("### 硬边表", 1)[1].split("\n### ", 1)[0]
    srows = {}
    for line in ssec.splitlines():
        m = re.match(r"^\|\s*`([a-z_]+)`\s*\|(.*)\|\s*$", line)
        if m:
            srows[m.group(1)] = m.group(2)
    sbad = []
    for seam in pr._SEAM_RULES:
        cell = srows.get(seam, "")
        for tok in pr.seam_tokens(seam):
            if tok not in cell:
                sbad.append("%s 缺 %s" % (seam, tok))
    check("文档硬边表 = 代码硬边规则", not sbad, "；".join(sbad))
    check("文档硬边表没有多余缝行", set(srows) == set(pr._SEAM_RULES),
          str(sorted(set(srows) ^ set(pr._SEAM_RULES))))
    probe3 = text.replace("`mode=keep`", "`mode=cut`", 1)
    ssec3 = probe3.split("### 硬边表", 1)[1].split("\n### ", 1)[0]
    miss3 = [t for t in pr.seam_tokens("head_body")
             if t not in ssec3.split("| `head_body` |")[1].split("\n")[0]]
    check("负控：硬边 mode 写错即判红", bool(miss3), str(miss3))

# 6) zone 判定器：真实件特征上的落区（koharu 一组覆盖全身，可直接归一）
KH = {k: v for k, v in FIX.items() if k.startswith("koharu:")}
zs = pr.zones_for(KH.values())
check("koharu 发尾 → hair_long", zs["hair_tail_L"] == "hair_long", zs["hair_tail_L"])
check("koharu 鞋 → foot", zs["shoe_L_01"] == "foot", zs["shoe_L_01"])
check("koharu 袴下摆 → skirt", zs["kimono_03"] == "skirt", zs["kimono_03"])
check("koharu 上衣 → cloth_top", zs["kimono_01"] == "cloth_top", zs["kimono_01"])
check("koharu 身体壳判不出（不硬套 zone）", zs["body"] == "", zs["body"])
check("koharu 袖口 → cloth_top（归属标记）", zs["sleeve_trim_L_01"] == "cloth_top",
      zs["sleeve_trim_L_01"])
check("unicorn 眼皮碎片 → eye", pr.zone_of(FIX["unicorn:lid_L"]) == "eye",
      pr.zone_of(FIX["unicorn:lid_L"]))
check("整身壳不判成 arm（zspan 护栏）",
      pr.zone_of(FIX["c2:Body"]) != "arm", pr.zone_of(FIX["c2:Body"]))
# 负控：整身壳若去掉 zspan 护栏就会误判成 arm
_saved = dict(pr._ZONE_RULES["arm"])
pr._ZONE_RULES["arm"].pop("zspan_max", None)
_bad_arm = pr.zone_of(FIX["c2:Body"])
pr._ZONE_RULES["arm"].update(_saved)
check("负控：去掉 arm 的 zspan 护栏即误判", _bad_arm == "arm", _bad_arm)

# 7) 硬边规则：命中判定（cut 与 keep 分开）
PARTS = [
    {"name": "body", "role": "skin_shell"},
    {"name": "head", "role": "skin_head"},
    {"name": "hair_long_R_01", "role": "hair"},
    {"name": "cloth_top_03", "role": "cloth_upper"},
    {"name": "arm_L_01", "role": "skin_arm"},
    {"name": "leg_L_01", "role": "skin_leg"},
    {"name": "shoe_L_01", "role": "shoe"},
    {"name": "eye_L", "role": "skin_head", "zone": "eye", "side": "L"},
    {"name": "eye_R", "role": "skin_head", "zone": "eye", "side": "R"},
]
seams = pr.required_seams(PARTS)
cut = [s["seam"] for s in seams if s["mode"] == "cut"]
keep = [s["seam"] for s in seams if s["mode"] == "keep"]
check("命中的硬边含头↔发", "head_hair" in cut, str(cut))
check("命中的硬边含左右眼成对", "eye_pair" in cut, str(cut))
check("命中的硬边含身↔衣与脚↔鞋",
      "body_cloth" in cut and "leg_shoe" in cut, str(cut))
check("头身默认保持同件（keep 不是 cut）", keep == ["head_body"], str(keep))
check("cut 排在 keep 前面", seams[0]["mode"] == "cut", str(seams[:1]))
# 负控：拿掉头发件后，头↔发这条缝不再命中
cut2 = [s["seam"] for s in pr.required_seams([p for p in PARTS if p["role"] != "hair"])
        if s["mode"] == "cut"]
check("负控：拿掉发件即少一条硬边", "head_hair" not in cut2 and "body_cloth" in cut2, str(cut2))
# 负控：只有一只眼时不判成对
cut3 = [s["seam"] for s in pr.required_seams([p for p in PARTS if p["name"] != "eye_R"])
        if s["mode"] == "cut"]
check("负控：单眼不成对", "eye_pair" not in cut3, str(cut3))

# 8) 命名建议：zone 前缀 + 侧 + 序号
names = pr.suggest_names(list(KH.values()))
check("建议名：发尾 → hair_long_L_01",
      names.get("hair_tail_L", "").startswith("hair_long_L"), names.get("hair_tail_L"))
check("建议名：鞋 → foot_L_01",
      names.get("shoe_L_01", "").startswith("foot_L"), names.get("shoe_L_01"))
check("建议名：身体壳判不出 → 不给建议名", "body" not in names, str(names.get("body")))

# 9) 拆分侧 stem 与 role 同源：weight_rebind 的白名单 key 都能解析到合法 role
try:
    from tools.weight import weight_rebind as wr  # noqa: E402
    stems = sorted(wr._ZONE_BONES)
    bad_stem = [s for s in stems if pr.name_hint(s) not in pr._ROLE_FAMILIES]
    check("拆分侧 stem 全部映射到合法 role", not bad_stem, str(bad_stem))
    check("拆分侧 stem 至少 10 个", len(stems) >= 10, str(stems))
except Exception as exc:  # pragma: no cover - 环境缺依赖时只记跳过
    print("SKIP 拆分侧 stem 校验（%s）" % exc)

# 10) 件名 stem 规范表：与前缀提示表一致（两套视角必须说同一件事）
drift = []
for stem, role in pr._STEM_TO_ROLE.items():
    if stem == "other":
        continue
    hinted = pr.name_hint(stem + "_01")
    if hinted != role:
        drift.append("%s：前缀提示 %s，规范表 %s" % (stem, hinted, role))
check("stem 规范表 = 前缀提示表", not drift, "；".join(drift))
check("stem 规范表的 role 全是合法 role",
      all(r in pr._ROLE_FAMILIES for r in pr._STEM_TO_ROLE.values() if r),
      str([r for r in pr._STEM_TO_ROLE.values() if r and r not in pr._ROLE_FAMILIES]))

# 11) 拆分侧静态漂移扫描：part_split.py 发出的 stem 必须都在规范表里
import ast  # noqa: E402

SPLIT = Path(__file__).resolve().parent.parent / "tools" / "part" / "part_split.py"
tree = ast.parse(SPLIT.read_text(encoding="utf-8"))
emitted = set()
for node in ast.walk(tree):
    if isinstance(node, ast.Assign) and any(
            isinstance(t, ast.Name) and t.id == "_ZONE" for t in node.targets):
        for elt in getattr(node.value, "elts", []):
            if isinstance(elt, ast.Tuple) and len(elt.elts) == 2:
                if isinstance(elt.elts[1], ast.Constant):
                    emitted.add(elt.elts[1].value)
    if isinstance(node, ast.FunctionDef) and node.name in ("n_of", "geo_zone"):
        for sub in ast.walk(node):
            if isinstance(sub, ast.Return) and isinstance(sub.value, ast.Constant):
                emitted.add(sub.value.value)
unknown_stems = sorted(s for s in emitted if s not in pr._STEM_TO_ROLE)
check("拆分侧发出的 stem 全在规范表", not unknown_stems, str(unknown_stems))
check("拆分侧至少扫到 8 个 stem", len(emitted) >= 8, str(sorted(emitted)))

# 12) 命名合规闸：check_names
good = ["hair_long_R_01", "cloth_top_03", "foot_L_01", "eye_L", "cloth_long_02", "body_01"]
check("合规件名表零问题", pr.check_names(good) == [], str(pr.check_names(good)))
bad_names = ["hair_long_R_01", "mystery_01", "arm_l_02"]
bad_problems = pr.check_names(bad_names)
check("陌生 stem 被点名", any("mystery" in p for p in bad_problems), str(bad_problems))
check("小写侧别被点名", any("大写" in p for p in bad_problems), str(bad_problems))
check("stem 解析：hair_long_R_01 → hair_long",
      pr.stem_of("hair_long_R_01") == "hair_long", pr.stem_of("hair_long_R_01"))
check("stem 解析：cloth_top_03 → cloth_top",
      pr.stem_of("cloth_top_03") == "cloth_top", pr.stem_of("cloth_top_03"))

# 13) 文档 stem 表 = 代码 stem 规范表
stem_sec = text.split("### 件名 stem 规范表", 1)[1].split("\n### ", 1)[0]
doc_stems = {}
for line in stem_sec.splitlines():
    m = re.match(r"^\|\s*`([a-z_]+)`\s*\|\s*`?([^|`]*)`?\s*\|", line)
    if m:
        doc_stems[m.group(1)] = "" if m.group(2).strip() == "判不出" else m.group(2).strip()
sb = []
for stem, role in pr._STEM_TO_ROLE.items():
    if stem not in doc_stems:
        sb.append("文档缺 stem %s" % stem)
    elif doc_stems[stem] != role:
        sb.append("%s：文档 %s，代码 %s" % (stem, doc_stems[stem], role))
check("文档 stem 表 = 代码 stem 规范表", not sb, "；".join(sb))
check("文档 stem 表没有多余行", set(doc_stems) == set(pr._STEM_TO_ROLE),
      str(sorted(set(doc_stems) ^ set(pr._STEM_TO_ROLE))))

# 14) 词表下沉后的一致性：core/part_vocab 与 part_roles、part_map、partclass 对得上
from core import part_vocab as vocab  # noqa: E402
from core import partclass as pc  # noqa: E402

check("词表 role 集合 = 骨族表键集", set(vocab.ROLES) == set(pr._ROLE_FAMILIES),
      str(sorted(set(vocab.ROLES) ^ set(pr._ROLE_FAMILIES))))
check("part_map.ALLOWED_ROLES = 词表 role 集合",
      set(pm.ALLOWED_ROLES) == set(vocab.ROLES),
      str(sorted(set(pm.ALLOWED_ROLES) ^ set(vocab.ROLES))))
check("class 表的 role 全在词表内",
      all(r in vocab.ROLES for r in vocab.ROLE_CLASS),
      str([r for r in vocab.ROLE_CLASS if r not in vocab.ROLES]))
check("role 集合 = 骨族表键集（双写检查）", set(vocab.ROLES) == set(vocab.ROLE_CLASS),
      str(sorted(set(vocab.ROLES) ^ set(vocab.ROLE_CLASS))))
# 每个 role 的 class 都能从 klass_for 走到
check("klass_for 与 class 表一致",
      all(pr.klass_for(r) == vocab.ROLE_CLASS[r] for r in vocab.ROLES),
      str([r for r in vocab.ROLES if pr.klass_for(r) != vocab.ROLE_CLASS[r]]))

# 15) 闸门分类：规范词表优先，旧名表覆盖层兜底
check("分类：hair_long_R_01 → hair", pc.classify("hair_long_R_01") == "hair")
check("分类：body_01 → skin", pc.classify("body_01") == "skin")
check("分类：cloth_top_03 → cloth", pc.classify("cloth_top_03") == "cloth")
check("分类：hip_01 → skin（旧名表会当 cloth）",
      pc.classify("hip_01") == "skin" and pc.classify_legacy("hip_01") == "cloth")
check("分类：hair_01 → hair（旧名表会当 cloth）",
      pc.classify("hair_01") == "hair" and pc.classify_legacy("hair_01") == "cloth")
check("覆盖层：face_L_01 → skin", pc.classify("face_L_01") == "skin")
check("覆盖层：lash_L_02 → skin", pc.classify("lash_L_02") == "skin")
check("覆盖层：WGT-RIG-HEAD → control", pc.classify("WGT-RIG-HEAD") == "control")
check("覆盖层：不可名件落 cloth", pc.classify("mystery_01") == "cloth")
# 规范 stem 上的新旧口径差异 = 已知修正集，多一处少一处都判红（漂移检测）
KNOWN_FIXES = {
    "hair_01": ("hair", "cloth"),      # 旧名表没有裸 hair 前缀 → 当成 cloth
    "hip_01": ("skin", "cloth"),       # 旧名表没有 hip → 胯部当布料
    "neck_body_01": ("skin", "cloth"),  # 同上
}
drift_names = [s + "_01" for s in vocab.STEM_TO_ROLE if s != "other"]
got = {d["name"]: (d["new"], d["old"]) for d in pc.diff(drift_names)}
check("规范 stem 的口径差异 = 已知修正集", got == KNOWN_FIXES,
      "多 %s / 少 %s" % (sorted(set(got) - set(KNOWN_FIXES)),
                        sorted(set(KNOWN_FIXES) - set(got))))
check("已知修正集的方向对（新＝规范表，旧＝旧名表兜底）",
      all(v[0] == pc.classify_role(vocab.role_of_stem(vocab.stem_of(k))) for k, v in got.items()),
      str(got))

# 16) 文档 class 表 = 代码 class 表
csec = text.split("### role → 形变桶", 1)[1].split("\n### ", 1)[0]
doc_class = {}
for line in csec.splitlines():
    if not line.startswith("|"):
        continue
    cells = [c.strip() for c in line.strip().strip("|").split("|")]
    if len(cells) < 2:
        continue
    roles = re.findall(r"`([a-z_]+)`", cells[0])
    mcls = re.search(r"`([a-z]+)`", cells[1])
    if roles and mcls:
        for r in roles:
            doc_class[r] = mcls.group(1)
cbad = []
for role, cls in vocab.ROLE_CLASS.items():
    if doc_class.get(role) != cls:
        cbad.append("%s：文档 %s，代码 %s" % (role, doc_class.get(role), cls))
check("文档 class 表 = 代码 class 表", not cbad, "；".join(cbad))
check("文档 class 表没有多余行", set(doc_class) == set(vocab.ROLE_CLASS),
      str(sorted(set(doc_class) ^ set(vocab.ROLE_CLASS))))

# 17) 闸门分类两套口径：按名（默认） vs 按几何 role
all_names = [f["name"] for f in FIX.values()]
feat_by_name = {f["name"]: f for f in FIX.values()}
by_name_map = pr.classify_parts(all_names, feat_by_name, use_roles=False)
check("默认口径 = 按名分类（与 core.partclass 一致）",
      all(by_name_map[n] == pc.classify(n) for n in all_names))

by_role_map = pr.classify_parts(all_names, feat_by_name, use_roles=True)
diff = pr.classify_diff(all_names, feat_by_name)
diff_by_name = {d["name"]: d for d in diff}
check("差异清单只列两套口径不同的件",
      set(diff_by_name) == {n for n in all_names if by_name_map[n] != by_role_map[n]},
      str(sorted(set(diff_by_name) ^ {n for n in all_names if by_name_map[n] != by_role_map[n]})))
check("差异行给出 role/conf 与两个桶",
      all({"name", "role", "conf", "by_name", "by_role"} <= set(d) for d in diff))
check("带资产前缀的整身壳两套口径一致（按名已规范化成 skin）",
      by_role_map.get("Matsuri_Body") == "skin" and by_name_map.get("Matsuri_Body") == "skin",
      "role=%s 按名=%s" % (by_role_map.get("Matsuri_Body"), by_name_map.get("Matsuri_Body")))
check("词表规范化后，差异清单里只剩碎片名（lid_L）",
      set(diff_by_name) == {"lid_L"}, str(sorted(diff_by_name)))
check("判不出的件回落按名分类（不静默改成别的桶）",
      all(by_role_map[n] == by_name_map[n]
          for n in all_names
          if (pr.role_of_feature(feat_by_name[n]).get("conf") not in pr.ROLE_TRUSTED_CONF
              or pr.role_of_feature(feat_by_name[n]).get("role") == "unknown")))

# 18) 资产名前缀的 stem 规范化（按名这条路本身判对）
check("前缀整身壳 → body",
      vocab.stem_of("Fangnai_Sym_Body") == "body" and vocab.stem_of("Matsuri_Body") == "body"
      and vocab.stem_of("congyu_body") == "body")
check("前缀在报告里看得见（丢了哪段）",
      vocab.asset_prefix_of("Fangnai_Sym_Body") == "fangnai_sym"
      and vocab.asset_prefix_of("body") == "")
check("规范名不受前缀规范化影响",
      vocab.stem_of("hair_long_R_01") == "hair_long" and vocab.stem_of("cloth_top_03") == "cloth_top")
check("认不出的名字保留整串（小写化），交旧名表兜底",
      vocab.stem_of("lid_L") == "lid" and vocab.stem_of("WGT-RIG-Metarig_spine_fk")
      == "wgt-rig-metarig_spine_fk")
check("带前缀的件名按名就落 skin 桶",
      pc.classify("Fangnai_Sym_Body") == "skin" and pc.classify("Matsuri_Body") == "skin")
check("带前缀的件名通过命名闸（stem 在规范表内）",
      pr.check_names(["Fangnai_Sym_Body", "Matsuri_Body"]) == [],
      str(pr.check_names(["Fangnai_Sym_Body", "Matsuri_Body"])))
check("语义拼接件不被前缀规范化拆开（body_hair 仍算 skin）",
      vocab.stem_of("Body_hair") == "body_hair" and pc.classify("Body_hair") == "skin",
      "stem=%s class=%s" % (vocab.stem_of("Body_hair"), pc.classify("Body_hair")))

if BAD:
    print("FAIL %d 项：" % len(BAD))
    for n, d in BAD:
        print("  -", n, d)
    sys.exit(1)
print("OK %d 项（角色推断 / 分类 / 族表达式白名单）" % OK)

# 成功路径也出结论：上面没退出就走这条（rc 语义不变，只多一行 RESULT）
raise SystemExit(emit_rc(0))
