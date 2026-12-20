"""glb_probe.py — 量「交付物」而不是「工程」：把 GLB 导回 Blender，用纯 FK 骨架跑探针

    blender -b --python _rigcheck/glb_probe.py -- --glb x.glb --out r.json [--probe deform|anim] [--poses] [--deg 45]

`--probe deform`（默认）跑 probe_deform（单骨/复合姿态形变）；
`--probe anim` 跑 anim_probe（自带动作逐帧形变），参数原样透传（--step / --height-pct）。

R15-F4（2026-11-30 架构锐评）：原 `anim_probe_glb.py`（anim 版的 GLB 包装器）与 `glb_probe.py`
（deform 版）是**两套同构的「导 GLB→runpy 探针」实现**，且 anim_probe_glb 无人接线（孤儿）。
这里合并成一个通用包装器：`--probe` 选目标探针，两个探针共用「导 GLB 进空场景」这段。
`anim_probe_glb.py` 已删除，其能力等价于 `glb_probe --probe anim`。

为什么需要这条 GLB 路径（不是重复 .blend 探针）：
  .blend 里量的是带修改器、带控制骨、带约束的工程文件；引擎拿到的是 GLB：
  - 修改器栈不导出（CORRECTIVE_SMOOTH 直接消失）
  - 每顶点 >4 骨被裁剪并重归一化（export_influence_nb=4，.blend 留 heat 弥散权重）
  - 控制骨 → DEF 骨的 COPY_TRANSFORMS 被烘焙成 FK
  莲实测（2026-11-27，150k 面 / 同一份权重）：.blend 68/126 失败最坏 43.9mm；
  GLB 80/144 失败最坏 92.7mm（交付数字差 2 倍）。AGENTS 硬规矩：交付数字只认 GLB。

报告格式与被包装探针完全一致，`blend` 字段记的是 GLB 路径。
"""

import os as _rjo, sys as _rjs
_rjs.path.insert(0, _rjo.path.dirname(_rjo.path.dirname(_rjo.path.dirname(_rjo.path.abspath(__file__)))))
from proc_io import read_json  # noqa: E402
import sys
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
from pathlib import Path
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
from paths_hash import TOOL_REPO_ROOT  # noqa: E402
import runpy
import json

HERE = str(TOOL_REPO_ROOT)   # _rigcheck 根（本文件在 glb/ 族目录里，旧写法少剥了一层 → 拼出 glb/anim_probe.py）
# --probe → 被包装的探针脚本（默认 deform，与历史行为一致）
PROBES = {"deform": "bind/bind_probe_deform.py", "anim": "anim_probe.py"}
# 读数指纹（toollint 规则 16，docs/720）：GLB 口径探针的最小契约 = src_sha* + *rev*。
# 被包装探针在 .blend 路径下 blend 字段有值、GLB 路径下为空（bpy.data.filepath 空），
# 所以由包装器统一补：源件指纹认 --glb，判据版本随本文件。改判据 = GLB_PROBE_REV+1。
GLB_PROBE_REV = 3   # 3 = 跳过 VRMC_springBone 的关节骨（物理驱动，不归 LBS 闸门）；2 = 不覆盖内层 tool_rev

sys.path.insert(0, HERE)
from rigcheck_util import argv_after_ddash, sha256_of  # noqa: E402
import registry  # noqa: E402  （分层后脚本路径唯一入口：anim_probe 已迁入 anim/ 族，不许拼 HERE）
import riglib  # noqa: E402  （导入收口：工厂重置+按扩展名分发唯一实现，2026-12-02）
from proc_io import write_json  # noqa: E402


def spring_joint_names(glb):
    """从 GLB JSON 里取 VRMC_springBone 的 joint 节点名（无扩展则空表）。"""
    try:
        with open(glb, "rb") as f:
            head = f.read(20)
            jlen = int.from_bytes(head[12:16], "little")
            doc = json.loads(f.read(jlen))
    except (OSError, ValueError, IndexError):
        return []
    sb = (doc.get("extensions") or {}).get("VRMC_springBone") or {}
    nodes = doc.get("nodes") or []
    out = []
    for sp in sb.get("springs") or []:
        for j in sp.get("joints") or []:
            i = j.get("node")
            if isinstance(i, int) and 0 <= i < len(nodes):
                nm = nodes[i].get("name")
                if nm:
                    out.append(nm)
    return out


def main():
    a = argv_after_ddash()
    if "--glb" not in a or "--out" not in a:
        print("usage: blender -b --python glb_probe.py -- --glb x.glb --out r.json "
              "[--probe deform|anim] [--poses] [--deg 45]")
        return 2
    glb = a[a.index("--glb") + 1]
    out = a[a.index("--out") + 1]
    probe = a[a.index("--probe") + 1] if "--probe" in a else "deform"
    if probe not in PROBES:
        print(f"未知 --probe {probe!r}；只支持 {sorted(PROBES)}")
        return 2
    # 透传给被包装探针：剔除本包装器自己的参数（--glb/--out/--probe）
    passthrough, i = [], 0
    while i < len(a):
        if a[i] in ("--glb", "--out", "--probe"):
            i += 2
            continue
        passthrough.append(a[i])
        i += 1

    meshes, armatures, _ = riglib.import_model(glb)
    n_mesh, n_arm = len(meshes), len(armatures)
    print(f"IMPORTED {glb}")
    print(f"SCENE meshes={n_mesh} armatures={n_arm}")
    if not n_arm:
        print("NO_ARMATURE_IN_GLB — 结构闸门应该先 BLOCK，这里不重复判")
        return 2

    # VRM spring 链的骨由物理驱动（VRMC_springBone），不归 LBS 形变闸门管：
    # 摆它只会量到扇区接缝剪切，把整件读数打成假红。注入后的骨名从扩展里读。
    spring_names = spring_joint_names(glb)
    if spring_names and "--skip-bones" not in a:
        passthrough += ["--skip-bones", ",".join(spring_names)]
        print(f"SPRING_BONES {len(spring_names)} 根不参与形变闸门（{spring_names[0]} …）")
    target = PROBES[probe]
    target_path = registry.script_file(Path(HERE), target)
    sys.argv = [target, "--", "--out", out] + passthrough
    # 内层脚本以 `sys.exit(main())` 收尾 → SystemExit 会直接穿破包装器，
    # 指纹补写必须在它之前完成（runpy 里抛出的 exit code 带出来）。
    try:
        runpy.run_path(str(target_path), run_name="__main__")
        inner_rc = 0
    except SystemExit as e:
        inner_rc = e.code if isinstance(e.code, int) else (0 if e.code is None else 1)
    # 读数指纹补写（规则 16）：内层探针不知道 --glb 是哪份（它只见 --out），包装器知道。
    # 内层探针在 .blend 直跑时 blend 字段有真值、这里为空串——一并回填，读数可溯源。
    try:
        d = read_json(out)
        d["src_sha256"] = sha256_of(glb, short=16)
        # 判据版本跟着**判它的那个探针**走：内层已写（probe_deform.PROBE_DEFORM_REV /
        # anim_probe.ANIM_PROBE_REV）就保留，包装器版本只补缺。原实现无条件覆盖 ⇒ 改 anim
        # 判据时旧 anim 读数仍按包装器版本"看起来新鲜"，连 deform 一起 bump 又让没变的
        # 形变读数集体标旧（R38-F15）。
        d.setdefault("tool_rev", GLB_PROBE_REV)
        # 读数出处（R38-F6）：包装器就是「量交付件」的那条路，内层探针写的是 blend，
        # 这里必须改写成 glb——否则 asset.json 固化后读者分不清这份 over_total/peak_mm
        # 量的是工程还是引擎里的几何（F6 的病根就是全链路分不清）。
        d["measured_from"] = "glb"
        if not d.get("blend"):
            d["blend"] = glb
        write_json(out, d, indent=1)
        print(f"FINGERPRINT src_sha256={d['src_sha256']} tool_rev={d['tool_rev']}")
    except (OSError, ValueError) as e:
        print(f"WARN 指纹补写失败（探针读数本身不受影响）：{e}", file=sys.stderr)
    return inner_rc


if __name__ == "__main__":
    from rigcheck_util import ensure_utf8_stdio; ensure_utf8_stdio()   # GBK 控制台下 ✓⚠→ 抛 UnicodeEncodeError（docs/143 修复 #6）
    sys.exit(main())
