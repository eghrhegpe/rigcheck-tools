# 族目录包（2026-12-12 分层）：shot_* 移入，命名自证由 registry.family_dirs 校验。
# 2026-12-13：包遮蔽根 shot.py（745 行 CLI），`import shot as _S` 拿到空包 →
# run.py cmd_shots / deliver_shots / batch_shots_backfill 的 record_hit 全静默失效。
# 根模块改名 tools/viewer/shot_root.py 再整套导出，保持 `import shot as _S; _S.record_hit` 语义。
from tools.viewer.shot_root import *  # noqa: F401,F403
from tools.viewer.shot_root import build_parser, record_hit, render_token  # noqa: F401
from tools.viewer.shot_root import HERE, ROOT, CURRENT_EPOCH, EPOCH_NOTE, SPECS, ENGINE, _spec_outdir  # noqa: F401  契约测试用
