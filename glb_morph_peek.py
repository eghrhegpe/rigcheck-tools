"""GLB 形态键（morph target）探针：卡片件有没有按约定带 target、默认权重是否为 0。

**为什么要有这个**（2026-12-05）：小春 obj-8K 重绑的面部形态键全靠后加的 5 张卡片，
导出链上任何一处改名/丢 target 都会静默退化成"点了没反应"。结构闸门（glb_gate）只看
skin/joint/权重，管不到 morph，所以单列一个探针：读 GLB 的 JSON chunk 就够，不开 Blender。

判读口径：
- `MORPH_MISSING`      预期带 morph 的件没有 `primitives[].targets`
- `MORPH_NAME_MISMATCH` `extras.targetNames` 与预期键名集合不同（顺序不敏感）
- `MORPH_COUNT_BAD`     target 数量与 targetNames 长度不一致
- `MORPH_ACCESSOR_BAD`  target 的 POSITION accessor 顶点数与基础几何不一致（引擎会静默丢弃）
- `MORPH_WEIGHT_NONZERO` 默认 weights 非 0（出厂就摆出表情）
- `MORPH_DUP_NAME`      两个件同名（导出后同名件在引擎里会互相覆盖）

不预期带 morph 的件多了 target 只算提示（`MORPH_EXTRA`，level=WARN），不算 FAIL：
卡片以后可能再补键，探针不该拦。

跑法：
    python _rigcheck/glb_morph_peek.py <x.glb> --expect "eyelid_L=blink;mouth_inner=open,smile"
    python _rigcheck/run.py morph <x.glb> --expect "..."
退出码：0 通过（含只有 WARN）、1 有 FAIL、2 用法错误/文件坏了。
"""
from __future__ import annotations

import json
import struct
import sys
from pathlib import Path

REV = 1


class GlbError(Exception):
    pass


def read_glb_json(path: str | Path) -> dict:
    d = Path(path).read_bytes()
    if len(d) < 20 or d[:4] != b"glTF":
        raise GlbError(f"不是 GLB（magic={d[:4]!r}）")
    ver = struct.unpack("<I", d[4:8])[0]
    if ver != 2:
        raise GlbError(f"只支持 glTF 2.0，实际版本 {ver}")
    off = 12
    while off + 8 <= len(d):
        clen, ctype = struct.unpack("<II", d[off:off + 8])
        if ctype == 0x4E4F534A:                       # 'JSON'
            return json.loads(d[off + 8: off + 8 + clen])
        off += 8 + clen
    raise GlbError("GLB 里没有 JSON chunk")


def parse_expect(spec: str) -> dict[str, list[str]]:
    """'eyelid_L=blink;mouth_inner=open,smile' → {'eyelid_L': ['blink'], 'mouth_inner': ['open','smile']}"""
    out: dict[str, list[str]] = {}
    for chunk in (spec or "").split(";"):
        chunk = chunk.strip()
        if not chunk:
            continue
        if "=" not in chunk:
            raise ValueError(f"expect 项缺少 '='：{chunk!r}")
        name, keys = chunk.split("=", 1)
        ks = [k.strip() for k in keys.split(",") if k.strip()]
        if not name.strip() or not ks:
            raise ValueError(f"expect 项不完整：{chunk!r}")
        out[name.strip()] = ks
    return out


def probe_morphs(path: str | Path, expect: dict[str, list[str]]) -> dict:
    j = read_glb_json(path)
    accessors = j.get("accessors", [])
    meshes = j.get("meshes", [])
    findings: list[dict] = []
    rows: list[dict] = []

    def add(code, level, mesh, msg):
        findings.append({"code": code, "level": level, "mesh": mesh, "msg": msg})

    seen_names: dict[str, int] = {}
    for m in meshes:
        name = m.get("name", "")
        seen_names[name] = seen_names.get(name, 0) + 1
        prims = m.get("primitives", [])
        has_targets = any(p.get("targets") for p in prims)
        names = (m.get("extras") or {}).get("targetNames") or []
        # 每件的 target 数 / 顶点一致性
        for pi, p in enumerate(prims):
            targets = p.get("targets") or []
            base_pos = (p.get("attributes") or {}).get("POSITION")
            base_n = None
            if base_pos is not None:
                if base_pos >= len(accessors):
                    add("MORPH_ACCESSOR_BAD", "FAIL", name, f"基础 accessor 越界 {base_pos}")
                else:
                    base_n = accessors[base_pos].get("count")
            for ti, t in enumerate(targets):
                pos = t.get("POSITION")
                if pos is None:
                    add("MORPH_ACCESSOR_BAD", "FAIL", name,
                        f"prim{pi} target{ti} 没有 POSITION（稀疏写法不支持）")
                    continue
                if pos >= len(accessors):
                    add("MORPH_ACCESSOR_BAD", "FAIL", name,
                        f"prim{pi} target{ti} accessor 越界 {pos}")
                    continue
                a = accessors[pos]
                if a.get("type") != "VEC3" or base_n is not None and a.get("count") != base_n:
                    add("MORPH_ACCESSOR_BAD", "FAIL", name,
                        f"prim{pi} target{ti} accessor count={a.get('count')} != 基础 {base_n}")
            if targets and names and len(targets) != len(names):
                add("MORPH_COUNT_BAD", "FAIL", name,
                    f"primitives 数 {len(targets)} != targetNames 数 {len(names)}")
        weights = m.get("weights") or []
        if weights and any(abs(float(w)) > 1e-6 for w in weights):
            add("MORPH_WEIGHT_NONZERO", "FAIL", name, f"默认 weights 非 0：{weights}")
        rows.append({"name": name, "prims": len(prims), "targets": len(names), "keys": names})

    for n, c in seen_names.items():
        if c > 1:
            add("MORPH_DUP_NAME", "FAIL", n, f"{c} 个 mesh 同名")

    by_name = {r["name"]: r for r in rows}
    for name, keys in expect.items():
        r = by_name.get(name)
        if r is None:
            add("MORPH_MISSING", "FAIL", name, "找不到这个 mesh")
            continue
        if not r["targets"]:
            add("MORPH_MISSING", "FAIL", name, "没有 morph target")
            continue
        if sorted(r["keys"]) != sorted(keys):
            add("MORPH_NAME_MISMATCH", "FAIL", name,
                f"键名 {r['keys']} != 预期 {keys}")

    for r in rows:
        if r["targets"] and r["name"] not in expect:
            add("MORPH_EXTRA", "WARN", r["name"], f"不在预期清单但带键 {r['keys']}")

    fails = [f for f in findings if f["level"] == "FAIL"]
    return {"file": str(path), "rev": REV, "meshes": len(meshes),
            "rows": rows, "findings": findings,
            "verdict": "FAIL" if fails else "PASS"}


def main(argv=None) -> int:
    import argparse
    ap = argparse.ArgumentParser(description="GLB 形态键探针")
    ap.add_argument("path")
    ap.add_argument("--expect", default="", help="name=key1,key2;name2=key")
    ap.add_argument("--out", default="")
    ap.add_argument("--quiet", action="store_true")
    a = ap.parse_args(argv)
    p = Path(a.path)
    if not p.exists() or p.suffix.lower() != ".glb":
        print(f"用法错误：需要存在的 .glb，收到 {p}", file=sys.stderr)
        return 2
    try:
        expect = parse_expect(a.expect)
        r = probe_morphs(p, expect)
    except (GlbError, ValueError) as e:
        print(f"用法错误：{e}", file=sys.stderr)
        return 2
    if a.out:
        Path(a.out).parent.mkdir(parents=True, exist_ok=True)
        Path(a.out).write_text(json.dumps(r, ensure_ascii=False, indent=1), encoding="utf-8")
    if not a.quiet:
        print(f"== 形态键探针 {p.name} (rev {REV}) ==")
        for row in r["rows"]:
            if row["targets"]:
                print(f"  {row['name']:<14} prims={row['prims']:<3} keys={row['keys']}")
        for f in r["findings"]:
            print(f"  {f['level']:<4} {f['code']:<22} {f['mesh']}: {f['msg']}")
        print(f"  判读 {r['verdict']}（FAIL {len([f for f in r['findings'] if f['level']=='FAIL'])} / "
              f"WARN {len([f for f in r['findings'] if f['level']=='WARN'])}）")
    return 1 if r["verdict"] == "FAIL" else 0


if __name__ == "__main__":
    import os as _os
    sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))   # -I 会把脚本目录一并摘掉
    from rigcheck_util import ensure_utf8_stdio as _u8; _u8()   # docs/143 修复 #6：GBK 控制台 print ✓⚠→ 会抛
    sys.exit(main())
