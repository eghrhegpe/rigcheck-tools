#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""part_select_apply.py — 把 `_PART` 角色选择落成源 blend 的顶点组（不拆件）。

用法：
  blender -b --factory-startup -P _rigcheck/part/part_select_apply.py -- \\
      <源.blend> <源.partmap.json> --role cloth_skirt,shoe \\
      [--part 7,24] [--mesh NAME] [--attr part] [--prefix PSEL_] \\
      [--out 输出.blend] [--json 报告.json]

做什么（非破坏）：
  - 按 partmap 的角色/原始 ID 解析选中 part（与 `part_map.py select` 共用解析）；
  - 在源 blend 的 `part` POINT 属性上逐顶点筛出选中集（不依赖 GLB 顶点序，
    不受 glTF 导出时 UV/法线缝拆点影响）；
  - 在网格上写顶点组：`<prefix>ALL` = 选中并集，另按请求角色各建
    `<prefix><role>`（先清掉同前缀旧组，可重复执行）；
  - 默认另存 `<源>.partsel.blend`，不覆盖源件（源 sha 与 partmap 绑定不变）；
  - 校验源 blend 的 part ID 集必须等于 partmap 的 `declared_ids`（全量网格时），
    未知角色/未声明 ID/空选择都直接失败，不静默产出空组。

退出码：0 PASS / 1 FAIL / 2 参数或文件读取错误。
"""
import argparse
import hashlib
import json
import os as _os
import sys as _sys

# 族目录引导（与 part_audit 同款）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))

import bpy  # noqa: E402
import numpy as np  # noqa: E402
from part import part_map as pm  # noqa: E402
from rigcheck_util import write_json  # noqa: E402



def _sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def parse_args(argv=None):
    p = argparse.ArgumentParser(description="把 partmap 选择写成 blend 顶点组（不拆件）")
    p.add_argument("blend", help="源 blend 路径")
    p.add_argument("partmap", help="partmap.json 路径")
    p.add_argument("--role", default=None, help="逗号分隔角色名")
    p.add_argument("--part", default=None, help="逗号分隔原始 part ID")
    p.add_argument("--mesh", action="append", default=[], help="只处理指定网格对象（可多次）")
    p.add_argument("--attr", default="part", help="源 blend 上的 POINT 整型属性名（默认 part）")
    p.add_argument("--prefix", default="PSEL_", help="顶点组前缀（默认 PSEL_）")
    p.add_argument("--out", default=None, help="输出 blend；缺省 <源>.partsel.blend")
    p.add_argument("--json", default=None, help="写出机读报告")
    if argv is None:
        argv = _sys.argv[_sys.argv.index("--") + 1:] if "--" in _sys.argv else []
    return p.parse_args(argv)


def _finish(args, report, rc):
    if args.json:
        write_json(args.json, report, indent=2)
    codes = report.get("codes") or []
    head = "PART_SELECT_APPLY %s  meshes=%d verts=%d selected=%d groups=%d%s" % (
        report.get("verdict"), len(report.get("meshes") or []),
        report.get("total_vertices", 0), report.get("total_selected_vertices", 0),
        report.get("total_groups", 0),
        ("  out=" + report["out"]) if report.get("out") else "")
    print(head)
    for c in codes:
        print("  [%s] %s" % (c["code"], c["msg"]))
    return rc


def _fail(args, codes, **extra):
    report = {"verdict": "FAIL", "codes": codes}
    report.update(extra)
    return _finish(args, report, 1)


def main(argv=None):
    args = parse_args(argv)
    if args.role is None and args.part is None:
        return _fail(args, [{"code": "ARG_BAD", "msg": "必须给 --role 或 --part 之一"}])
    roles = [x.strip() for x in args.role.split(",") if x.strip()] if args.role is not None else None
    parts = None
    if args.part is not None:
        try:
            parts = [int(x.strip()) for x in args.part.split(",") if x.strip()]
        except ValueError:
            return _fail(args, [{"code": "ARG_BAD", "msg": "--part 必须是逗号分隔整数"}])
    try:
        with open(args.partmap, encoding="utf-8") as fh:
            map_doc = json.load(fh)
    except (OSError, ValueError) as e:
        return _fail(args, [{"code": "MAP_UNREADABLE", "msg": str(e)}])

    sel = pm.resolve_selection(map_doc, roles=roles, parts=parts)
    if sel["verdict"] != "PASS":
        return _fail(args, sel["codes"])
    codes = []
    if sel["unknown_roles"]:
        codes.append({"code": "ROLE_UNKNOWN",
                      "msg": "未知角色: %s" % sel["unknown_roles"]})
    if sel["unknown_parts"]:
        codes.append({"code": "PART_REQUEST_UNKNOWN",
                      "msg": "请求了未声明 part ID: %s" % sel["unknown_parts"]})
    if not sel["selected_parts"]:
        codes.append({"code": "SELECT_EMPTY", "msg": "选择解析为空"})
    if codes:
        return _fail(args, codes, requested={"roles": sel["roles"], "parts": sel["parts"]})

    declared = set(pm.parse_map(map_doc)["declared_set"])
    selected_set = set(sel["selected_parts"])
    src = _os.path.abspath(args.blend)
    if not _os.path.isfile(src):
        return _fail(args, [{"code": "BLEND_UNREADABLE", "msg": "源 blend 不存在: %s" % src}],
                     requested={"roles": sel["roles"], "parts": sel["parts"]})
    want_blend_sha = map_doc.get("source_blend_sha256")
    cur_blend_sha = _sha256_file(src)
    if want_blend_sha is not None and not isinstance(want_blend_sha, str):
        return _fail(args, [{"code": "MAP_SHAPE_BAD",
                             "msg": "source_blend_sha256 必须是字符串"}])
    if want_blend_sha:
        if want_blend_sha.lower() != cur_blend_sha:
            return _fail(args, [{"code": "BLEND_SHA_MISMATCH",
                                 "msg": "映射表绑定 blend=%s，当前文件=%s（源 blend 已改动，"
                                        "先复核 part 分区并升级映射表）"
                                        % (want_blend_sha[:12], cur_blend_sha[:12])}],
                         requested={"roles": sel["roles"], "parts": sel["parts"]})
        source_sha_match = True
    else:
        source_sha_match = None
    bpy.ops.wm.open_mainfile(filepath=src)

    meshes = [o for o in bpy.data.objects if o.type == "MESH"]
    want = set(args.mesh or [])
    if want:
        names = {o.name for o in meshes}
        miss = sorted(want - names)
        if miss:
            return _fail(args, [{"code": "MESH_NOT_FOUND", "msg": "找不到网格: %s" % miss}])
        meshes = [o for o in meshes if o.name in want]

    prefix = args.prefix
    observed = set()
    processed = []
    skipped = []
    total_v = total_sel = total_groups = 0
    for ob in meshes:
        me = ob.data
        attr = me.attributes.get(args.attr)
        if attr is None and args.attr == "part":
            attr = me.attributes.get("_PART")
        if attr is None:
            if args.mesh:
                return _fail(args, [{"code": "BLEND_PART_ATTR_MISSING",
                                     "msg": "%s 无 `%s` 属性" % (ob.name, args.attr)}])
            skipped.append(ob.name)
            continue
        n = len(me.vertices)
        if attr.domain != "POINT":
            return _fail(args, [{"code": "PART_ATTR_BAD",
                                 "msg": "%s.%s domain=%s，期望 POINT" % (ob.name, attr.name, attr.domain)}])
        if len(attr.data) != n:
            return _fail(args, [{"code": "PART_COUNT_MISMATCH",
                                 "msg": "%s.%s count=%d != 顶点数 %d"
                                        % (ob.name, attr.name, len(attr.data), n)}])
        arr = np.zeros(n, dtype=np.int64)
        try:
            attr.data.foreach_get("value", arr)
        except Exception as e:  # noqa: BLE001
            return _fail(args, [{"code": "PART_ATTR_BAD", "msg": "%s 读取失败: %s" % (ob.name, e)}])
        vals = [int(x) for x in arr.tolist()]
        ids = set(vals)
        bad_ids = sorted(ids - declared)
        if bad_ids:
            return _fail(args, [{"code": "BLEND_PART_IDS_MISMATCH",
                                 "msg": "%s 出现映射表未声明的 part ID: %s" % (ob.name, bad_ids[:20])}])
        observed |= ids

        # 清同前缀旧组，保证可重复执行不叠组
        for vg in list(ob.vertex_groups):
            if vg.name.startswith(prefix):
                ob.vertex_groups.remove(vg)
        all_idx = [i for i, v in enumerate(vals) if v in selected_set]
        gmap = {}
        vg = ob.vertex_groups.new(name=prefix + "ALL")
        vg.add(all_idx, 1.0, "REPLACE")
        gmap[vg.name] = len(all_idx)
        if roles is not None:
            role_map = sel["role_map"]
            for r in sorted(set(sel["roles"])):
                rp = {pid for pid, rr in role_map.items() if rr == r}
                idx = [i for i, v in enumerate(vals) if v in rp]
                vg = ob.vertex_groups.new(name=prefix + r)
                vg.add(idx, 1.0, "REPLACE")
                gmap[vg.name] = len(idx)
        all_set = set(all_idx)
        faces_all = faces_any = 0
        for poly in me.polygons:
            hit = sum(1 for vi in poly.vertices if vi in all_set)
            if hit == len(poly.vertices):
                faces_all += 1
            if hit:
                faces_any += 1
        processed.append({
            "name": ob.name, "vertices": n, "selected_vertices": len(all_idx),
            "part_ids": len(ids), "selected_faces": faces_all,
            "touched_faces": faces_any, "groups": gmap,
        })
        total_v += n
        total_sel += len(all_idx)
        total_groups += len(gmap)

    if not processed:
        return _fail(args, [{"code": "NO_PART_MESH",
                             "msg": "没有网格带 `%s` 属性（已跳过 %s）" % (args.attr, skipped)}])
    if not want and observed != declared:
        only_blend = sorted(observed - declared)
        only_map = sorted(declared - observed)
        return _fail(args, [{"code": "BLEND_PART_IDS_MISMATCH",
                             "msg": "源 blend part ID 集 != 映射表 declared_ids（blend 多 %s / 少 %s）"
                                    % (only_blend[:20], only_map[:20])}])

    if args.out:
        out_abs = _os.path.abspath(args.out)
    else:
        root, ext = _os.path.splitext(src)
        out_abs = root + ".partsel" + (ext or ".blend")
    if _os.path.realpath(out_abs) == _os.path.realpath(src):
        return _fail(args, [{"code": "OUT_IS_SOURCE",
                             "msg": "--out 不能等于源 blend（非破坏另存；源 sha 绑着 partmap）"}])
    parent = _os.path.dirname(out_abs)
    if parent and not _os.path.isdir(parent):
        return _fail(args, [{"code": "OUT_DIR_MISSING", "msg": "输出目录不存在: %s" % parent}])
    bpy.ops.wm.save_as_mainfile(filepath=out_abs, check_existing=False)
    if not _os.path.isfile(out_abs):
        return _fail(args, [{"code": "SAVE_FAILED", "msg": "未写出: %s" % out_abs}])

    report = {
        "verdict": "PASS", "codes": [],
        "src": src, "out": out_abs, "map": _os.path.abspath(args.partmap),
        "map_rev": map_doc.get("map_rev"), "attr": args.attr, "prefix": prefix,
        "source_blend_sha256": cur_blend_sha,
        "source_sha_match": source_sha_match,
        "requested": {"roles": sel["roles"], "parts": sel["parts"]},
        "selected_parts": sel["selected_parts"],
        "blend_part_ids": len(observed),
        "meshes": processed, "skipped_meshes": skipped,
        "total_vertices": total_v, "total_selected_vertices": total_sel,
        "total_groups": total_groups,
    }
    return _finish(args, report, 0)


if __name__ == "__main__":
    raise SystemExit(main())
