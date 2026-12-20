# 重构辅助工具（tier A）

> 下一批重构目标、候选盘点与进入条件见 `ROADMAP.md`。
> 同文件长函数拆阶段（tier B）的只读测绘与抽函数草案：`infrastructure/inventory/split_plan.py`（`scan` / `extract`）。

UV 结构治理按三档拆分，本目录只自动化**第一档（tier A）**：

1. **tier A（可机械）**：顶层纯函数下沉到 `core/`，原模块保留同名重导出。
2. **tier B（人工）**：同文件拆阶段 helper / 状态类 / 上下文对象，需判断阶段边界与状态生命周期。
3. **tier C（人工）**：公共入口参数收口与旧位置参数兼容层清理，需同步迁移调用方与测试。

## 1. 纯函数下沉：`extract_core.py`

默认 dry-run，不写文件；加 `--write` 后才原子落盘。

```bash
# 预览
python3 infrastructure/refactor/extract_core.py \
  --source tools/uv/uv_foo.py --dest core/uv_foo_geom.py \
  --symbols foo _bar

# 执行
python3 infrastructure/refactor/extract_core.py \
  --source tools/uv/uv_foo.py --dest core/uv_foo_geom.py \
  --symbols foo _bar --write
```

工具会做：

- 只接受 `core/` 下的 `.py` 目标，拒绝源/目标同文件、重名符号、非顶层函数；
- 自动收集被搬函数实际用到的顶层 import，按 alias 复制到目标模块；目标已有相同 import 时复用，来源冲突时拒绝；
- 源文件删除函数并插入 `from core.<mod> import ...` 重导出（含 `# noqa: E402` 时保留）；
- 拒绝未一起搬走的模块级常量/helper、`tools.*` 反向依赖、`global` 赋值以及 `globals()/eval()/exec()` 等动态作用域调用；
- 目标模块已存在时追加函数，但拒绝覆盖同名绑定。

工具不覆盖：状态类拆分、参数收口、兼容层清理、调用方语义改写。

## 2. 旧/新等价快照：`snapshot_compare.py`

统一快照脚本接口：`python3 <snapshot.py> <repo_root> <out.pkl>`，脚本把纯 Python 结构写入 pickle。

```bash
# 先为旧版建立只读 worktree
git worktree add --detach /tmp/anim_old HEAD

# 跑旧/新对比
python3 infrastructure/refactor/snapshot_compare.py \
  --old-root /tmp/anim_old --new-root . --script /tmp/uv_foo_snapshot.py
```

最小快照模板：

```python
import pickle
import sys

root, out = sys.argv[1], sys.argv[2]
sys.path.insert(0, root)

from tools.uv import uv_foo as M  # noqa: E402

def plain(x):
    if hasattr(x, "tolist"):
        return x.tolist()
    if isinstance(x, dict):
        return {str(k): plain(v) for k, v in sorted(x.items(), key=lambda kv: str(kv[0]))}
    if isinstance(x, (list, tuple)):
        return [plain(v) for v in x]
    return x

def cap(fn):
    try:
        return ["ok", plain(fn())]
    except Exception as exc:  # noqa: BLE001
        return ["err", type(exc).__name__, str(exc)]

cases = {
    "default": lambda: M.foo(1, 2),
    # 覆盖默认/边界/空输入/错误路径
}
with open(out, "wb") as fh:
    pickle.dump({k: cap(fn) for k, fn in cases.items()}, fh)
```

对比输出 `EQUAL` 退出码 0；任一键/值/长度/类型不同输出 `DIFF` 并退出 1。

## 3. 一轮收口顺序

1. `git fetch` + `rebase` 远端并行提交。
2. 建立旧版 worktree，先写并跑通快照脚本。
3. `extract_core.py` dry-run -> `--write`。
4. 跑 `uv_arch_audit.py --write-baseline` 收紧基线，同步 `tools/uv/STANDARD.md` 统计行与治理台账。
5. 复跑旧/新快照、相关脚本测试、全量 UV pytest、`toollint.py --since HEAD~1`。
6. 普通快进推送 GitHub `master` 与本地 `origin/master`。
