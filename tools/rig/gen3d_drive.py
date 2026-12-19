# -*- coding: utf-8 -*-
"""通用 3D 生成驱动：本地参考图 -> WorkBuddy 内置 3D 接口（混元）。

为什么要有这个脚本：`--image-base64` 走命令行会超长（docs/004 实测），
官方 CLI 收不下本地图的 base64，只能在进程内改 sys.argv 再 runpy 跑官方脚本。
小春那次的一次性脚本在 `.work/genref_2026-11-28/run_gen3d.py`，这里做成通用版。

用法（token 走环境变量，不进命令行、不进日志）：
    WB_TOKEN=ck_t_xxx python _rigcheck/gen3d_drive.py \
        --ref "千恋万花-蕾娜/和服/参考图/views/蕾娜-T姿态.png" \
        --model 3.0 --face-count 60000 --pbr --out-json reports/gen/leina.json

输出：官方脚本的 JSON 打到 --out-json（默认 stdout）。
拿到 job_id 后若 POLL_TIMEOUT，用同脚本的 --status 只查原 job，不重新提交。
"""
# architecture: 工具下沉到 tools/rig 后，把工具仓根放回 sys.path 供根级公共层 import。
import os as _arch_os, sys as _arch_sys
_ARCH_ROOT = _arch_os.path.dirname(_arch_os.path.dirname(_arch_os.path.dirname(_arch_os.path.abspath(__file__))))
if _ARCH_ROOT not in _arch_sys.path:
    _arch_sys.path.insert(0, _ARCH_ROOT)
from pathlib import Path
import argparse
import base64
import json
import os
import runpy
import sys

SKILL = (
    r"C:\Users\zhujieling11\AppData\Local\Programs\WorkBuddy\resources"
    r"\app.asar.unpacked\resources\plugins\workbuddy-builtin\skills"
    r"\buddy-multimodal-generation\scripts\buddy-multimodal-generation.py"
)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ref", help="本地参考图路径（单角色单视角，别喂三视图拼图）")
    ap.add_argument("--ref-url", default=None,
                    help="公网可下载的参考图 URL（多视图模式必须用这个，本地图进不去，docs/004）")
    ap.add_argument("--multi-view", default=None,
                    help='多视图 JSON，例 \'[{"ViewType":"right","ViewImageUrl":"https://..."}]\'；'
                         "ViewType 白名单 back/left/right/top/bottom/left_front/right_front（没有 front）")
    ap.add_argument("--prompt", default=None,
                    help="文字提示（可选）。服务端 Prompt 与 MultiViewImages 互斥，"
                         "但 Prompt + 单图是否接受未实测——报错不扣额度，可直接试")
    ap.add_argument("--status", help="只查这个 job_id，不提交新任务")
    ap.add_argument("--model", default="3.0", choices=["3.0", "3.1"])
    ap.add_argument("--type", default="Normal",
                    choices=["Normal", "LowPoly", "Geometry", "Sketch"])
    ap.add_argument("--polygon-type", default=None,
                    choices=["triangle", "quadrilateral"])
    ap.add_argument("--face-count", default="60000")
    ap.add_argument("--pbr", action="store_true")
    ap.add_argument("--max-poll-time", default="600")
    ap.add_argument("--out-json", default=None)
    args = ap.parse_args()

    token = os.environ.get("WB_TOKEN", "").strip()
    if not token:
        print("WB_TOKEN 环境变量为空：先取凭据再跑，别写进脚本历史", file=sys.stderr)
        sys.exit(2)

    argv = [SKILL]
    if args.status:
        argv += ["status", args.status, "--type", "3d"]
    else:
        if not args.ref and not args.ref_url:
            print("需要 --ref / --ref-url（或 --status 查已有任务）", file=sys.stderr)
            sys.exit(2)
        argv += ["3d"]
        if args.prompt:
            argv.append(args.prompt)          # positional 必须在选项前
        if args.ref_url:
            argv += ["--image-url", args.ref_url]
        else:
            if not os.path.isfile(args.ref):
                print(f"参考图不存在：{args.ref}", file=sys.stderr)
                sys.exit(2)
            b64 = base64.b64encode(Path(args.ref).read_bytes()).decode()
            argv += ["--image-base64", b64]
        if args.multi_view:
            argv += ["--multi-view", args.multi_view]
        argv += ["--model", args.model,
                 "--generate-type", args.type,
                 "--face-count", args.face_count,
                 "--max-poll-time", args.max_poll_time]
        if args.pbr:
            argv.append("--enable-pbr")
        if args.polygon_type:
            argv += ["--polygon-type", args.polygon_type]
    argv += ["--token", token]

    sys.argv = argv
    if args.out_json:
        os.makedirs(os.path.dirname(os.path.abspath(args.out_json)), exist_ok=True)
        real_stdout = sys.stdout
        with open(args.out_json, "w", encoding="utf-8") as fh:
            sys.stdout = fh
            try:
                runpy.run_path(SKILL, run_name="__main__")
            finally:
                sys.stdout = real_stdout
        with open(args.out_json, encoding="utf-8") as fh:
            print(fh.read())
    else:
        runpy.run_path(SKILL, run_name="__main__")


if __name__ == "__main__":
    main()
