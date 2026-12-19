"""局部重绘候选 JSON 的只读体检（docs/119 §五.3 登记规范的机器校验）。

用法：
  python _rigcheck/redraw_candidates.py --asset 千恋万花-朝武芳乃
  python _rigcheck/redraw_candidates.py --json 千恋万花-朝武芳乃/局部重绘候选.json

只校验：schema / 必填字段 / 引用文件存在 / 框坐标在渲染图内。
不做任何判定——候选是人工确认的，工具不替人决定「该不该重绘」。
"""

from proc_io import read_json  # noqa: E402
import argparse
import os
import sys
__import__("sys").path.insert(0, __import__("os").path.dirname(__import__("os").path.dirname(__import__("os").path.dirname(__import__("os").path.abspath(__file__)))))
from core.verdict import emit_rc  # noqa: E402  （判决出口：core/verdict.py）

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))


def check(path):
    errors, notes = [], []
    try:
        data = read_json(path)
    except Exception as e:
        return [f"JSON 读不开：{e}"], notes
    if data.get("schema") != "redraw-candidates/v1":
        errors.append(f"schema 应为 redraw-candidates/v1，实为 {data.get('schema')!r}")
    cands = data.get("candidates")
    if not isinstance(cands, list) or not cands:
        errors.append("candidates 必须是非空数组")
        return errors, notes
    for i, c in enumerate(cands):
        tag = f"候选[{i}] {c.get('id', '?')}"
        for key in ("id", "outfit", "baseline", "source", "title", "plain"):
            if not c.get(key):
                errors.append(f"{tag} 缺必填字段 {key}")
        size = c.get("render_size") or []
        if len(size) != 2 or not all(isinstance(x, int) and x > 0 for x in size):
            errors.append(f"{tag} render_size 应为 [w,h] 正整数")
            size = [800, 1000]
        for role, rel in (c.get("renders") or {}).items():
            if role not in ("baseline", "source"):
                notes.append(f"{tag} 未识别的渲染角色 {role}")
            if not os.path.isfile(os.path.join(ROOT, rel)):
                errors.append(f"{tag} 渲染图不存在：{rel}")
        for rel_key in ("hint_image",):
            rel = c.get(rel_key)
            if rel and not os.path.isfile(os.path.join(ROOT, rel)):
                errors.append(f"{tag} {rel_key} 不存在：{rel}")
        boxes = c.get("boxes") or []
        if not boxes:
            errors.append(f"{tag} 没有 boxes，GUI 将无框可画")
        for j, b in enumerate(boxes):
            missing = [k for k in ("panel", "x", "y", "w", "h") if k not in b]
            if missing:
                errors.append(f"{tag} box[{j}] 缺 {missing}")
                continue
            if b["panel"] not in ("baseline", "source"):
                errors.append(f"{tag} box[{j}] panel 应为 baseline/source")
            if b["x"] < 0 or b["y"] < 0 or b["w"] <= 0 or b["h"] <= 0 or b["x"] + b["w"] > size[0] or b["y"] + b["h"] > size[1]:
                errors.append(f"{tag} box[{j}] 超出 {size[0]}x{size[1]} 渲染图范围")
        notes.append(f"{tag}: {c.get('outfit')} {c.get('baseline')} ← {c.get('source')}，{len(boxes)} 框，{len(c.get('steps') or [])} 步说明")
    return errors, notes


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--asset", help="资产目录名（相对仓库根）")
    ap.add_argument("--json", help="JSON 绝对路径或相对仓库根路径")
    a = ap.parse_args()
    if a.json:
        path = a.json if os.path.isabs(a.json) else os.path.join(ROOT, a.json)
    elif a.asset:
        path = os.path.join(ROOT, a.asset, "局部重绘候选.json")
    else:
        ap.error("需要 --asset 或 --json")
    errors, notes = check(path)
    for n in notes:
        print("  " + n)
    if errors:
        for e in errors:
            print("FAIL " + e)
        return 1
    print(f"OK {os.path.relpath(path, ROOT)} — {len(notes)} 条候选均可复核")
    return 0


if __name__ == "__main__":
    raise SystemExit(emit_rc(main()))
