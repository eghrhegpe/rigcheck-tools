# _rigcheck —— 只放工具与数据

**说明手册已迁到 `docs/001-RIGCHECK.md`**（2026-11-28）。为什么要迁：经验写在 `_rigcheck/reports/*.md` 里没人会去翻，
同一条结论被两路各自重验了一遍；现在**所有 `*.md` 一律进 `docs/`**，这里只留脚本和数据。

| 你想要的 | 去哪 |
|---|---|
| 怎么跑闸门、判据口径、五条检测、基线、坑 | `docs/001-RIGCHECK.md` |
| 每条结论的原始读数（`*_gate.json` / `*_seam_slip.json` / `*_obj_peek.json`） | 本目录 `reports/` |
| 目检渲染（`*.png`） | 本目录 `reports/`（含 `reports/honami/`、`reports/luhua/`、`reports/ds/`） |
| 项目级标准与决策记录 | `../docs/` |
| 入口宪法（死路表 / 预算 / 目录约定） | `../AGENTS.md` |

一条命令出结果（cwd 在资产根目录）：

```powershell
python _rigcheck\run.py deliver --asset ch_x --blend x.blend --glb x.glb --out 资产目录\asset.json
python _rigcheck\run.py budget .          # 入场预算
python _rigcheck\run.py gate .            # 整棵树结构闸门
```

新写文档请直接写进 `../docs/`，不要在本目录留 `*.md`（本文件是唯一的例外，因为它必须对得上目录名）。
