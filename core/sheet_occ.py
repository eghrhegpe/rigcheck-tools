# -*- coding: utf-8 -*-
"""协作表的「主键寻址 + 列级 CAS」写入（2026-12-13，替代按行号盲写）

要解决的问题（本轮三次真实事故）：
    实时协作表在「我读表 → 我写表」的窗口里被别人插行/删行，按物理行号写就会写到错的地方：
    · 覆盖了 #6 drop 门整天
    · 把表头「依赖/阻塞」写成「需用户点头」
    · #10 被挤掉、#8 与 #11 各出现一次重复
    「整表重写 + 事后读回」能消掉行偏移，但它仍是无条件的最后写入胜出（Lost Update），
    读回只能事后发现冲突，拦不住覆盖。

本模块的两条纪律：
    1) **主键寻址**：编辑按 ID（A 列内容，如 "7"）定位，物理行号每次从当前表现算；
    2) **列级 CAS**：写入前提交「读表时这一行的列哈希」，落盘前再读一次现算哈希，
       不等 → 整笔拒写并点名冲突行（不是覆盖后靠人眼兜底）。
       哈希按**将要写的列**算：别人改了 B 列不该挡我改 E 列；别人改了同一格必须挡。

局限（写在这里，避免被当成强保证）：
    · 飞书 Sheets 的写接口不支持服务端条件写（没有 ETag 语义），CAS 是客户端比对，
      读→写之间仍有毫秒级窗口；它把「静默覆盖」降为「极小概率覆盖」，不是消灭。
    · 冲突处理策略是「整笔拒写」，不做自动重放——重放要在人看清冲突行之后再决定。
"""
from __future__ import annotations
import os as _rjo, sys as _rjs
_rjs.path.insert(0, _rjo.path.dirname(_rjo.path.dirname(_rjo.path.abspath(__file__))))
from proc_io import read_json  # noqa: E402

import hashlib
import json
from pathlib import Path

CELL_SEP = "\x1f"


def row_hash(values) -> str:
    """按「将要写的那几列」的取值算哈希（列内用 \x1f 分隔，避免 "1,2" 与 "12" 撞）。"""
    picks = [str(v) for v in values]
    payload = CELL_SEP.join(picks)
    return hashlib.sha1(payload.encode("utf-8")).hexdigest()[:12]


def col_indexes(cols):
    """["A","C"] → [0,2]。列名必须显式给，别再拿「前 N 列」当默认（那正是按行号盲写的同款懒惰）。"""
    return [ord(str(c).strip().upper()) - 65 for c in cols]


def _pick(row, cols):
    return [str(row[i]) if i < len(row) else "" for i in col_indexes(cols)]


def index_by_id(rows, id_col: int = 0):
    """→ {id: (row_index_1based, values)}；空 ID 行跳过，重复 ID 记为冲突。"""
    idx, dup = {}, []
    for i, row in enumerate(rows, start=1):
        if not row or not str(row[id_col]).strip():
            continue
        rid = str(row[id_col]).strip()
        if rid in idx:
            dup.append(rid)
            continue
        idx[rid] = (i, row)
    return idx, dup


def plan(rows, edits, expect: dict, id_col: int = 0):
    """算写入计划，不落盘。

    edits:  [{"id": "11", "cols": ["A".."F"], "values": [...6 个]}]
    expect: {"11": "<读表时该行列哈希>"} —— 缺该项视为「没读过就写」，直接冲突
    → {"ok", "conflicts": [{"id","why"}], "targets": {id: row_index}, "hashes": {id: old_hash}}
    """
    idx, dup = index_by_id(rows, id_col)
    conflicts = []
    if dup:
        conflicts.append({"id": ",".join(dup), "why": "表里有重复主键，无法定位"})
    targets, hashes = {}, {}
    for e in edits:
        rid = str(e["id"]).strip()
        if rid not in idx:
            conflicts.append({"id": rid, "why": "主键不存在（被删或被改号）"})
            continue
        row_i, row = idx[rid]
        cur = _pick(row, e["cols"])
        h = row_hash(cur)
        want = expect.get(rid)
        if want is None:
            conflicts.append({"id": rid, "why": "没带期望哈希（读表之后才能写）"})
            continue
        if h != want:
            conflicts.append({"id": rid, "why": f"该行已被他人改动（现 {h} ≠ 读时 {want}）"})
            continue
        targets[rid] = row_i
        hashes[rid] = h
    return {"ok": not conflicts, "conflicts": conflicts, "targets": targets, "hashes": hashes}


def apply_expect(reader, writer, edits, expect: dict, id_col: int = 0):
    rows = reader()
    p = plan(rows, edits, expect, id_col=id_col)
    if not p["ok"]:
        return {"ok": False, "conflicts": p["conflicts"], "written": [], "verify": []}
    for e in edits:
        rid = str(e["id"]).strip()
        writer(p["targets"][rid], e["values"], e["cols"])
    after = reader()
    idx_after, _ = index_by_id(after, id_col)
    verify = []
    for e in edits:
        rid = str(e["id"]).strip()
        if rid not in idx_after:
            verify.append({"id": rid, "why": "写后主键消失"})
            continue
        _, row = idx_after[rid]
        got = _pick(row, e["cols"])
        if row_hash(got) != row_hash(e["values"]):
            verify.append({"id": rid, "why": "写后内容与预期不一致"})
    return {"ok": not verify, "conflicts": [], "written": sorted(p["targets"]),
            "verify": verify}


def readme_snapshot(rows, ids, cols_per_row: dict, id_col: int = 0) -> dict:
    """给调用方算「读时哈希表」：{id: hash}。写入前把这东西带上，就是 CAS 的票据。"""
    idx, _ = index_by_id(rows, id_col)
    out = {}
    for rid in ids:
        if rid not in idx:
            continue
        _, row = idx[rid]
        out[rid] = row_hash(_pick(row, cols_per_row[rid]))
    return out


# ── lark-cli 适配器：读表 / 按主键写单行 ──────────────────────────────────────


def read_rows(url, sheet, rng="A1:F40"):
    """用 lark-cli 的 csv-get 读整块，按 CSV 解析（引号/逗号按标准 CSV 处理）。"""
    import csv
    import io
    import subprocess
    out = subprocess.run(["lark-cli", "sheets", "+csv-get", "--url", url,
                          "--sheet-name", sheet, "--range", rng],
                         capture_output=True, text=True, check=True).stdout
    payload = json.loads(out)["data"]["csv"]
    return list(csv.reader(io.StringIO(payload)))


def write_row(url, sheet, row_idx, values, cols):
    """按主键定位到的物理行写指定列（列名 → 该行 A1 区间）。"""
    import subprocess
    first, last = cols[0], cols[-1]
    rng = f"{first}{row_idx}:{last}{row_idx}"
    cells = [[{"value": v} for v in values]]
    payload = [{"sheet_name": sheet, "range": rng, "cells": cells}]
    subprocess.run(["lark-cli", "sheets", "+cells-set", "--url", url,
                    "--writes", "-"], input=json.dumps(payload, ensure_ascii=False),
                   text=True, check=True, capture_output=True)


def cli(argv=None):
    """用法：
      python3 core/sheet_occ.py --url <URL> --sheet 待办清单 --snapshot --ids 7,11 --cols EF
      python3 core/sheet_occ.py --url <URL> --sheet 待办清单 --apply edits.json
    edits.json: {"expect": {"7": "<哈希>"}, "edits": [{"id":"7","cols":["E"],"values":["…"]}]}
    """
    import argparse
    ap = argparse.ArgumentParser(prog="sheet_occ", description="协作表主键寻址 + 列级 CAS 写入")
    ap.add_argument("--url", required=True)
    ap.add_argument("--sheet", required=True)
    ap.add_argument("--range", default="A1:F40")
    ap.add_argument("--snapshot", action="store_true")
    ap.add_argument("--ids", default="", help="snapshot 用的主键，逗号分隔")
    ap.add_argument("--cols", default="ABCDEF", help="snapshot 的列宽（票据必须与写入列一致）")
    ap.add_argument("--apply", default=None, help="edits.json 路径")
    a = ap.parse_args(argv)

    if a.snapshot:
        rows = read_rows(a.url, a.sheet, a.range)
        ids = [x.strip() for x in a.ids.split(",") if x.strip()]
        tickets = readme_snapshot(rows, ids, {i: list(a.cols) for i in ids})
        print(json.dumps({"tickets": tickets}, ensure_ascii=False, indent=1))
        return 0

    if a.apply:
        spec = read_json(Path(a.apply))
        res = apply_expect(lambda: read_rows(a.url, a.sheet, a.range),
                           lambda i, v, c: write_row(a.url, a.sheet, i, v, c),
                           spec["edits"], spec.get("expect") or {})
        print(json.dumps(res, ensure_ascii=False, indent=1))
        return 0 if res["ok"] else 2
    print("需要 --snapshot 或 --apply", file=__import__("sys").stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(cli())
