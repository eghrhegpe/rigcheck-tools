# infrastructure/docs/ 文档生成与文档门禁标准

## 定位
`infrastructure/docs/` 负责文档生成、索引/规模/重复检查、claim 台账与范围、入口/阶段文档校验。规则入口为 `docs_lint.py`、`entry_check.py`；生成器为 `docgen.py`、`stage_docs.py`。

## 边界
- 文档族只读写文档与 claim 台账，不修改产品代码来让文档通过；发现文档漂移应修生成源或文档本身。
- 文档入口必须可无副作用运行；`docgen.py` 的增量输出与索引契约由测试保护。
- 新增文档规则必须接入 `docs_lint.py`/`entry_check.py` 或对应测试，不新增孤立 lint 脚本。

## 验证
```bash
python3 -m pytest -q tests/test_adr_table.py tests/test_doc_scale.py tests/test_docgen_incremental.py tests/test_claim_scope.py
python3 infrastructure/inventory/architecture_census.py check
```
