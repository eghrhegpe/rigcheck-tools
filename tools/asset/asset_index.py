#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
asset_index.py — 资产素材索引 / 槽位审计 / 分件图专属检查 / 重复几何检测

按库内 g0-reference 的「参考图 六件分区」建索引，不自造角色分类：
  slot ∈ {选稿池, 权威源立绘, 三视图输入源, 整件三视图, 分件图, 补充参考,
          智能网格, 贴图生成, 其他}

分件图走专属逻辑（它与其他槽位不同：有子结构、有视角覆盖要求、要能绑到具体件）：
  - 结构：分件图/<部件>/<视角>.<ext>
  - 覆盖：头 = front/left/right/back；身体 = front/side/back
  - 绑定：文件名带 hNN 才算 linked，否则报 unlinked
  - 视角名与 三视图输入源 同构，局部重绘可按视角直接取

产出：
  index.csv        每个素材一行（slot / part / view / 件号 / 指纹 / 是否被引用）
  fragments.csv    分件图专属检查（覆盖度 + 件号绑定）
  duplicates.csv   同几何多存组（顶点逐点比对，容差 1mm）
  rename_map.csv   槽位内规范化建议（默认 dry-run）
  README.md        可读版

用法：
  python3 _rigcheck/asset_index.py --asset <服装目录> --out <报告目录>
  python3 _rigcheck/asset_index.py --asset <服装目录> --out <报告目录> \
      --referenced "a.obj,b.obj" --apply
"""

import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
from paths_hash import file_digest, bytes_digest  # noqa: E402
import argparse, csv, os, re
from collections import defaultdict

IMG_EXT = (".png", ".jpg", ".jpeg", ".webp")
MESH_EXT = (".obj",)

PART_KEYS = [("整件", "整件"), ("头", "头"), ("上", "上装"), ("下", "下装"), ("身", "身体")]

VIEW_EN = {"正面": "front", "左侧面": "left", "右侧面": "right", "左侧": "left",
           "右侧": "right", "侧面": "side", "背面": "back", "Tpose": "tpose",
           "tpose": "tpose", "三视": "sheet", "立绘": "sheet", "?": "unk"}
VIEW_KEYS = ["左侧面", "右侧面", "左侧", "右侧", "正面", "侧面", "背面", "三视", "Tpose", "tpose"]

# 分件图专用：各部件应有的视角
FRAG_EXPECT = {"头": ["front", "left", "right", "back"],
               "身体": ["front", "side", "back"]}


def rel(p, root):
    return os.path.relpath(p, root).replace(os.sep, "/")


def slot_of(path_rel):
    seg = path_rel.split("/")
    if seg[0] == "参考图" and len(seg) > 1:
        return seg[1]
    if seg[0].startswith("生成源"):
        return "贴图生成" if "贴图生成" in path_rel else "智能网格"
    return "其他"


def part_of(name, path_rel=""):
    seg = path_rel.split("/")
    if len(seg) >= 3 and seg[1] == "分件图":
        return seg[2]  # 分件图/<部件>/
    if "选稿池" in path_rel or "无头" in name:
        return "身体"
    if "立绘" in path_rel:
        return "整件"
    if "整件三视图" in path_rel or "三视图输入源" in path_rel:
        return "整件"
    n = name.replace("无头", "")
    for k, v in PART_KEYS:
        if k in n:
            return v
    return "?"


def view_of(name, path_rel=""):
    if "立绘" in path_rel:
        return "立绘", "sheet"
    stem = os.path.splitext(name)[0]
    if stem in VIEW_EN.values():
        return stem, stem
    for k in VIEW_KEYS:
        if k in name:
            return k, VIEW_EN[k]
    return "?", "unk"


def part_no(name):
    m = re.search(r"(h\d{2,3})", name, re.I)
    if m:
        return m.group(1).lower()
    m = re.search(r"(头|上|下|身)(\d+)", name)
    return f"h{int(m.group(2)):02d}" if m else ""


def take_no(name):
    m = re.search(r"-v(\d+)", name)
    return int(m.group(1)) if m else ""


def is_dup(name):
    return "副本" in name


def verts_of(p):
    out = []
    with open(p, "rb") as fh:
        for line in fh:
            if line.startswith(b"v "):
                s = line.split()
                out.append((float(s[1]), float(s[2]), float(s[3])))
    return out


def max_delta_mm(A, B):
    n = min(len(A), len(B))
    if n == 0:
        return 999.0
    try:
        import numpy as np
        a = np.asarray(A[:n]); b = np.asarray(B[:n])
        return float(np.abs(a - b).max()) * 1000.0
    except Exception:
        m = 0.0
        for i in range(n):
            m = max(m, max(abs(A[i][k] - B[i][k]) for k in range(3)))
        return m * 1000.0


def obj_stats(p):
    v = f = 0
    digest = []
    with open(p, "rb") as fh:
        for line in fh:
            if line.startswith(b"v "):
                v += 1
                cols = line.split()[1:4]
                if len(cols) != 3:
                    continue
                try:
                    x, y, z = (float(c) for c in cols)
                except ValueError:      # OBJ 里混进非数字（注释/坏行）：跳该行，不静默吞别的异常
                    continue
                digest.append(f"{x:.3f},{y:.3f},{z:.3f}".encode())
            elif line.startswith(b"f "):
                f += 1
    geo = bytes_digest(b"\n".join(digest), "md5", short=12)
    md5 = file_digest(p, "md5", short=10)
    return v, f, geo, md5


def img_size(p):
    try:
        from PIL import Image
        with Image.open(p) as im:
            return im.size
    except Exception:
        return (0, 0)


def standard_target(path_rel, part, view_en, ext):
    """槽位内规范化；None = 保持原样"""
    if "/分件图/" in path_rel and part in FRAG_EXPECT:
        return f"参考图/分件图/{part}/{view_en}{ext}"
    if "选稿池" in path_rel and part == "身体":
        return f"参考图/分件图/身体/{view_en}{ext}"
    return None


def fragment_audit(rows):
    """分件图专属：按 <部件>/<批次>/ 聚合，检查视角覆盖与件/批次绑定"""
    groups = defaultdict(list)
    for r in rows:
        if r["slot"] == "分件图" and r["kind"] == "img":
            seg = r["rel"].split("/")  # 参考图/分件图/<部件>/[sNN]/<file>
            part = seg[2]
            batch = seg[3] if len(seg) >= 5 and re.fullmatch(r"s\d+", seg[3]) else "s01(隐式)"
            groups[(part, batch)].append(r)
    out = []
    parts = list(FRAG_EXPECT.keys()) + sorted({p for p, _ in groups if p not in FRAG_EXPECT})
    for part in parts:
        exp = FRAG_EXPECT.get(part, [])
        batches = [b for (p, b) in groups if p == part] or ["s01(隐式)"]
        for batch in sorted(batches):
            rs = groups.get((part, batch), [])
            have_all = [r["view_en"] for r in rs]
            have = [v for v in exp if v in have_all] + [v for v in have_all if v not in exp]
            missing = [e for e in exp if e not in have_all]
            unlinked = [r["file"] for r in rs if not r["part_no"]]
            out.append(dict(part=part, batch=batch, expect=",".join(exp) or "-",
                            have=",".join(have) or "-", missing=",".join(missing) or "-",
                            uncovered=f"{len(exp) - len(missing)}/{len(exp)}" if exp else "-",
                            unlinked=len(unlinked), total=len(rs),
                            unlinked_files=",".join(unlinked)))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--asset", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--referenced", default="")
    ap.add_argument("--apply", action="store_true")
    a = ap.parse_args()

    asset_dir = os.path.abspath(a.asset)
    out_dir = os.path.abspath(a.out)
    os.makedirs(out_dir, exist_ok=True)
    referenced = {s.strip() for s in a.referenced.split(",") if s.strip()}

    rows = []
    for dp, dn, fn in os.walk(asset_dir):
        for f in sorted(fn):
            p = os.path.join(dp, f)
            r = rel(p, asset_dir)
            low = f.lower()
            if low.endswith(IMG_EXT):
                w, h = img_size(p)
                rows.append(dict(kind="img", file=f, rel=r, w=w, h=h, v="", faces="",
                                 md5="", geo="", size_kb=os.path.getsize(p) // 1024))
            elif low.endswith(MESH_EXT):
                v, fc, geo, md5 = obj_stats(p)
                rows.append(dict(kind="mesh", file=f, rel=r, w="", h="", v=v, faces=fc,
                                 md5=md5, geo=geo, size_kb=os.path.getsize(p) // 1024))

    for row in rows:
        row["slot"] = slot_of(row["rel"])
        row["part"] = part_of(row["file"], row["rel"])
        vzh, ven = view_of(row["file"], row["rel"])
        row["view"], row["view_en"] = vzh, ven
        row["part_no"] = part_no(row["file"])
        row["take_no"] = take_no(row["file"])
        row["dup_mark"] = "Y" if is_dup(row["file"]) else "N"
        row["referenced"] = "Y" if row["file"] in referenced else "N"

    # ---- 同几何检测 ----
    groups = defaultdict(list)
    for row in rows:
        if row["kind"] == "mesh":
            groups[(row["v"], row["faces"])].append(row)
    dup_rows, dup_of = [], {}
    for key, g in groups.items():
        if len(g) < 2:
            continue
        g = sorted(g, key=lambda x: (x["referenced"] != "Y", -x["size_kb"]))
        keeper = g[0]
        A = verts_of(os.path.join(asset_dir, keeper["rel"]))
        for other in g[1:]:
            B = verts_of(os.path.join(asset_dir, other["rel"]))
            dm = max_delta_mm(A, B)
            dup_of[other["rel"]] = keeper["rel"]
            dup_rows.append(dict(geo=keeper["geo"], faces=key[1], keeper=keeper["rel"],
                                 duplicate=other["rel"], keeper_kb=keeper["size_kb"],
                                 dup_kb=other["size_kb"],
                                 same_verts="Y" if dm <= 1.0 else "N",
                                 max_delta_mm=round(dm, 3),
                                 keeper_referenced=keeper["referenced"]))

    # ---- 槽位内规范化 ----
    rename, seen = [], set()
    for row in rows:
        if row["kind"] != "img":
            continue
        ext = os.path.splitext(row["file"])[1].lower()
        tgt = standard_target(row["rel"], row["part"], row["view_en"], ext)
        if not tgt or tgt == row["rel"]:
            continue
        if tgt in seen:
            tgt = tgt.replace(ext, f"-{row['take_no'] or 0}{ext}")
        seen.add(tgt)
        rename.append(dict(old_rel=row["rel"], new_rel=tgt, action="move",
                           reason=f"槽位内规范化 part={row['part']} view={row['view_en']}"))
    kinds = {r["rel"]: r["kind"] for r in rows}
    for k, v in dup_of.items():
        if kinds.get(k) != "img":
            continue
        rename.append(dict(old_rel=k, new_rel=f"_dup/{os.path.basename(k)}",
                           action="archive_dup", reason=f"同几何重复，保留 {v}"))

    # ---- 报告 ----
    fields = ["kind", "slot", "rel", "file", "part", "part_no", "take_no", "view", "view_en",
              "w", "h", "v", "faces", "md5", "geo", "size_kb", "dup_mark", "referenced"]
    with open(os.path.join(out_dir, "index.csv"), "w", newline="", encoding="utf-8-sig") as fh:
        w = csv.DictWriter(fh, fieldnames=fields)
        w.writeheader()
        for r in sorted(rows, key=lambda x: (x["slot"], x["rel"])):
            w.writerow({k: r.get(k, "") for k in fields})

    frag = fragment_audit(rows)
    with open(os.path.join(out_dir, "fragments.csv"), "w", newline="", encoding="utf-8-sig") as fh:
        w = csv.DictWriter(fh, fieldnames=["part", "batch", "expect", "have", "missing",
                                           "uncovered", "unlinked", "total", "unlinked_files"])
        w.writeheader(); w.writerows(frag)

    with open(os.path.join(out_dir, "duplicates.csv"), "w", newline="", encoding="utf-8-sig") as fh:
        w = csv.DictWriter(fh, fieldnames=["geo", "faces", "keeper", "duplicate", "keeper_kb",
                                           "dup_kb", "same_verts", "max_delta_mm", "keeper_referenced"])
        w.writeheader(); w.writerows(dup_rows)

    with open(os.path.join(out_dir, "rename_map.csv"), "w", newline="", encoding="utf-8-sig") as fh:
        w = csv.DictWriter(fh, fieldnames=["old_rel", "new_rel", "action", "reason"])
        w.writeheader(); w.writerows(rename)

    slot_count = defaultdict(int)
    for r in rows:
        slot_count[r["slot"]] += 1
    md = [f"# {os.path.basename(asset_dir)} · 素材索引\n",
          f"- 资产目录：`{asset_dir}`",
          f"- 素材总数：{len(rows)}（图 {sum(1 for r in rows if r['kind']=='img')} / "
          f"网格 {sum(1 for r in rows if r['kind']=='mesh')}）",
          "- 槽位分布：" + "，".join(f"{k} {v}" for k, v in slot_count.items()) + "\n",
          "## 槽位（g0-reference 六件分区）\n",
          "| 槽位 | 放什么 |\n|---|---|",
          "| `选稿池/` | 资产级候选立绘（不进服装层） |",
          "| `权威源立绘/` | 同套选定的立绘（1 张或多张，多图供 T-pose 参考输入），非空 |",
          "| `三视图输入源/` | 生成端唯一入口：front/left/right/back/tpose 单张 |",
          "| `整件三视图/` | 历史遗留拼图册（不新建、不反向拼回；单图齐全时由 `run.py sheetsunset` 提醒删） |",
          "| `分件图/` | 拆头/身体的局部图，专属逻辑见下节 |",
          "| `补充参考/` | 手办图、设定集页、其它角度 |",
          "\n## 分件图专属检查\n",
          "专属规则：\n",
          "1. 结构 `分件图/<部件>/s<批次>/<视角>`；无 `sNN` 层则视为隐式单批 `s01`，多批会互相覆盖。\n",
          "2. 覆盖：头 4 视（front/left/right/back），身体 3 视（front/side/back），缺哪张报 MISSING。\n",
          "3. 绑定：`sNN` 绑的是**一次生成会话**（一次上传 → 产出 N 个候选件），不是单个 obj；"
          "候选件在 index.csv 用 `take_no`(vN) 登记。文件名带 `hNN` 才是直接绑件。\n",
          "4. 视角名与 `三视图输入源/` 同构，局部重绘按视角直接取。\n",
          "| 部件 | 批次 | 期望 | 实有 | 缺失 | 覆盖 | 未绑件号 | 文件 |",
          "|---|---|---|---|---|---|---|---|"]
    for f in frag:
        md.append(f"| {f['part']} | {f['batch']} | {f['expect']} | {f['have']} | {f['missing']} | "
                  f"{f['uncovered']} | {f['unlinked']}/{f['total']} | {f['unlinked_files'] or '-'} |")
    md.append("\n## 同几何重复\n")
    if dup_rows:
        md.append("| 保留 | 重复 | 面数 | 大小(保留/重复) | 最大Δ(mm) | 判定 |")
        md.append("|---|---|---|---|---|---|")
        for d in dup_rows:
            md.append(f"| `{d['keeper']}` | `{d['duplicate']}` | {d['faces']} | "
                      f"{d['keeper_kb']}KB / {d['dup_kb']}KB | {d['max_delta_mm']} | "
                      f"{'同网格' if d['same_verts']=='Y' else '疑似不同'} |")
    else:
        md.append("（无）")
    md.append("\n## 槽位内规范化建议\n")
    if rename:
        md.append("| 旧 | 新 | 动作 |\n|---|---|---|")
        for r in rename:
            md.append(f"| `{r['old_rel']}` | `{r['new_rel']}` | {r['action']} |")
    else:
        md.append("（已就位，无待迁移项）")
    md.append("\n## 不动的东西\n")
    md.append("- `生成源/智能网格/*.obj`、`贴图生成/*.jpg`：被 `build*.py`、卡、贴图参数按文件名写死，"
              "改名会炸，只在 index.csv 登记指纹。\n- 原图不删除；重复件移 `_dup/`。")
    with open(os.path.join(out_dir, "README.md"), "w", encoding="utf-8") as _wf_out:
        _wf_out.write("\n".join(md) + "\n")

    print(f"[index] {len(rows)} 素材（图 {sum(1 for r in rows if r['kind']=='img')} / "
          f"网格 {sum(1 for r in rows if r['kind']=='mesh')}）")
    print("[slot ] " + "  ".join(f"{k}={v}" for k, v in slot_count.items()))
    for f in frag:
        print(f"[frag ] {f['part']}/{f['batch']}: 覆盖 {f['uncovered']}  缺 {f['missing']}  "
              f"未绑件号 {f['unlinked']}/{f['total']}")
    print(f"[dup  ] {len(dup_rows)} 组")
    print(f"[ren  ] {len(rename)} 条建议")
    print(f"[out  ] {out_dir}")

    if not a.apply:
        print("[mode ] dry-run：未移动任何文件")
        return

    log = []
    for r in rename:
        src = os.path.join(asset_dir, r["old_rel"])
        dst = os.path.join(asset_dir, r["new_rel"])
        if not os.path.exists(src):
            log.append((r["old_rel"], r["new_rel"], "skip-missing")); continue
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        os.rename(src, dst)
        log.append((r["old_rel"], r["new_rel"], "ok"))
    with open(os.path.join(out_dir, "apply_log.csv"), "w", newline="", encoding="utf-8-sig") as fh:
        w = csv.writer(fh); w.writerow(["old", "new", "status"]); w.writerows(log)
    ref_root = os.path.join(asset_dir, "参考图")
    for dp, dn, fn in os.walk(ref_root, topdown=False):
        if os.path.abspath(dp) == os.path.abspath(ref_root):
            continue
        if not os.listdir(dp):
            os.rmdir(dp)
    print(f"[apply] {sum(1 for x in log if x[2]=='ok')} 条已执行，日志 apply_log.csv")


if __name__ == "__main__":
    main()
