# -*- coding: utf-8 -*-
"""gen3d_fetch.py — 把 gen3d_drive.py 的 JSON 结果落成规范命名的资产件。

    python _rigcheck\\gen3d_fetch.py --json reports/gen/x_v1.json \
        --out "某资产/obj原始模型（混元3d-3.0）" --name "某角色-混元v1"

做四件事（命名规范见 docs/124）：
  1. 下载 OBJ zip / GLB / 预览图（结果 URL 带签名，过期即失效，趁早下）
  2. 解包：obj / mtl / 4 张 PBR 贴图（贴图保持接口原名，改了 mtl 就断链）
  3. 重命名：obj、mtl 加角色前缀，并同步 obj 首行 mtllib
  4. 打印下一步要跑的体检命令（按实际落下的件：OBJ / GLB 各自对应）

只做「落件」，不做体检、不改 asset.json——体检结论要人看着读数写回说明.md。
"""
from pathlib import Path
import sys
import argparse
import io
import json
import os
import re
import zipfile

import requests
import os as _os, sys as _sys  # noqa: E402
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))
from rigcheck_util import read_json  # noqa: E402


def fetch(json_path, out_dir, name):
    data = read_json(json_path)
    raw = data.get("raw_result", data)
    files = raw.get("ResultFile3Ds") or []
    if not files:
        print(f"结果里没有 ResultFile3Ds：{json_path}（job 未完成或字段变了）", file=sys.stderr)
        raise SystemExit(2)   # rc=1 会被 run.py 当"软失败"放过（R19-F4）
    os.makedirs(out_dir, exist_ok=True)

    obj_name, mtl_name, glb_name, preview_done = None, None, None, False
    for f in files:
        typ, url = f.get("Type"), f.get("Url")
        resp = requests.get(url, timeout=300)
        resp.raise_for_status()

        if typ == "OBJ":
            z = zipfile.ZipFile(io.BytesIO(resp.content))
            for info in z.infolist():
                base = os.path.basename(info.filename)
                if not base:
                    continue
                blob = z.read(info)
                if base.lower().endswith(".obj"):
                    obj_name = f"{name}.obj"
                    with open(os.path.join(out_dir, obj_name), "wb") as _wf_out:
                        _wf_out.write(blob)
                elif base.lower().endswith(".mtl"):
                    mtl_name = f"{name}.mtl"
                    with open(os.path.join(out_dir, mtl_name), "wb") as _wf_out:
                        _wf_out.write(blob)
                else:
                    # 贴图保持接口原名：mtl 里写死了 texture_pbr_*，改名即断链
                    with open(os.path.join(out_dir, base), "wb") as _wf_out:
                        _wf_out.write(blob)
        elif typ == "GLB":
            glb_name = f"{name}.glb"
            with open(os.path.join(out_dir, glb_name), "wb") as _wf_out:
                _wf_out.write(resp.content)

        pu = f.get("PreviewImageUrl")
        if pu and not preview_done:
            r = requests.get(pu, timeout=120)
            if r.ok:
                with open(os.path.join(out_dir, f"{name}_预览.png"), "wb") as _wf_out:
                    _wf_out.write(r.content)
                preview_done = True

    # 同步 obj 首行 mtllib，否则 Blender/工具读不到材质
    if obj_name and mtl_name:
        p = os.path.join(out_dir, obj_name)
        lines = Path(p).read_text(encoding="utf-8", errors="ignore").split("\n")
        for i, ln in enumerate(lines[:10]):
            if ln.startswith("mtllib"):
                lines[i] = f"mtllib {mtl_name}"
                break
        with open(p, "w", encoding="utf-8", newline="\n") as _wf_out:
            _wf_out.write("\n".join(lines))
    elif obj_name:
        print("⚠ 包里只有 obj 没有 mtl，材质信息缺失")

    print(f"落件完成 → {out_dir}")
    for f in sorted(os.listdir(out_dir)):
        print(f"   {f}  {os.path.getsize(os.path.join(out_dir, f)):,} B")
    # R38-F77：GLB-only 包（生成端明确支持的形态）里 obj_name=None，
    # 原样 join 会 TypeError 崩在「落件完成」之后 —— 文件已下载却报失败，
    # 且体检指引只打一半。按实际落下的件出命令。
    print("\n下一步体检（有件就都要跑）：")
    if obj_name:
        print(f'   python _rigcheck\\diagnostics/probes/obj_peek.py "{os.path.join(out_dir, obj_name)}"')
        print(f'   python _rigcheck\\run.py rigfit "{os.path.join(out_dir, obj_name)}"')
    else:
        print("   （包内无 OBJ，跳过 obj_peek / rigfit）")
    if glb_name:
        print(f'   python _rigcheck\\glb_uv_peek.py "{os.path.join(out_dir, glb_name)}"')


if __name__ == "__main__":
    import os as _os, sys as _sys
    _sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))   # -I 会把脚本目录一并摘掉
    from rigcheck_util import ensure_utf8_stdio as _u8; _u8()   # GBK 控制台/管道下 print ✓⚠→ 会抛 UnicodeEncodeError（docs/143 修复 #6）
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--name", required=True)
    a = ap.parse_args()
    fetch(a.json, a.out, a.name)
