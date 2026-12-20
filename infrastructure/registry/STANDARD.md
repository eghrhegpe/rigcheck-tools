# infrastructure/registry/ 台账、注册表与运行规格标准

## 定位
`infrastructure/registry/` 维护工具注册与运行元数据：`registry.py`/`tool_registry.py`、`cli_parser.py`、`subcommands.py`、`ledger_appended.py`、`pipeline_spec.py`、`spec.py`、`slots.py`、`limits.py`、`props`（provenance/status/refgraph/archive/criteria/input_provenance/code_index）。

## 边界
- 本目录是声明与注册单一来源：脚本归属、CLI 参数、流水线规格、状态与证据角色在此登记；其他目录不得复制一份注册表。
- `TOOLS` 台账条目必须指向真实文件并带 runner/entry；修改后运行 `script_inventory.py --write-catalog` 刷新目录。
- 本目录不实现几何/绑定算法，只做数据模型、解析与索引。

## 验证
```bash
python3 -m pytest -q tests/test_tool_registry.py tests/test_archive.py tests/test_binding_root.py
python3 toollint.py --tier fast
```
