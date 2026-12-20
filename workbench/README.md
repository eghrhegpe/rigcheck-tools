# RigCheck 资产工作台

只读静态入口。复用项目查看器配色，只做 G1 结论、版本对比、证据和 UV 前置，不启动 Blender、不写回报告、不替换现有 Viewer 或 Playground。

## 复刻

在工具仓根目录运行，另准备已克隆的 `rigcheck-data`：

```sh
python -m unittest discover -s tests -p test_workbench_build.py
python -m infrastructure.reports.workbench_build --reports /path/to/rigcheck-data --revision 6d9b2175701675eefacedc4f7b9b30dc5ac5ce09 --out /tmp/rigcheck-site/rigcheck-tools/workbench
python -m http.server --bind 127.0.0.1 --directory /tmp/rigcheck-site 8765
```

打开 `http://127.0.0.1:8765/rigcheck-tools/workbench/`。部署时只上传生成的 `workbench/` 内容，不上传仓库根、Python 工作区、原始模型或账仓。无需服务端 Node；可部署在 GitHub Pages 子路径，但本批不启用 Pages、不改任何 CI 配置。

构建使用账仓指定 **Git 提交树**中 `gate/*/*_g1gate.json`，不是当前工作树的未提交文件；报告和模型版本不匹配、重复记录时停止。案例链接内部使用同一语义版本，这不是指向旧 Viewer 里某个面。无经核对的预览显示占位；可通过可选的同源渲染清单 `--preview` 提供预览 WebP，其模型 SHA256 必须匹配报告的原始指纹前缀。初次交付站点包含四个已核对的静态预览，重新构建时无此清单仍可验收所有报告。

该数据仅包含 G1；UV 页没有 G2 验收判词，也不会执行实验。

## GitHub Pages（手动）

1. 在 Actions → Workbench Pages 运行工作流，保持 deploy 关闭。下载并检查 rigcheck-workbench-preview：只有根入口和 workbench 的静态文件。
2. 若确认需要公开站点，在仓库 Settings → Pages → Source 选择 GitHub Actions。
3. 在 master 上再次手动运行并勾 deploy；从实际部署回执打开 workbench/。普通 push 不发布，非 master 不部署。

工作台构建抽取本地 Viewer 的颜色、焦点和圆角变量（theme.css），不复用固定布局。
三个页面共用 `defect_viewer/js/evidence_semantics.mjs`；Viewer 原有同源与面序校验不变。
工作台保留正式阻断分项的原码、说明和执行状态，未执行的结构阻断不当作实测缺陷。
不认识的分项仍可读原报告，但不会因此开放 3D 高亮；Playground 的本地试算也不产生 G1 判词。
预览不可用不改变判词。可用 node --test workbench/semantics.test.mjs 验证展示映射，Node 不是网页运行依赖。

构建输出目录必须为空，避免把上次留下的文件一起打包；需要重建时选一个新目录。

## 跨端证据链接

仅有同源面序证明、且确实执行过的 G1 深穿分项会显示「在 Viewer 核对」。它只传资产、完整登记相对路径和证据内容标识，不传面号。Viewer 必须在本机台账找到相同分项，再核对实际模型和舞台面序；任何不符都不换版，也不高亮。既有历史报告仍可读。

地址包含完整登记路径。非默认生成源也可以直达，Viewer 在核验证据后才切换服装与生成源。来源有歧义或模型找不到时只读原报告，不回退到同名件。

复现正例：对已登记的 OBJ 重新运行 `run.py g1gate`，将同一份 JSON 既纳入用于构建快照的报告提交，又通过现有 manifest 的 `--g1gate` 路径写入本机台账。在 Viewer 所在设备启动 `run.py serve`（默认 8123），再从工作台对应分项进入。负例：保留同一模型，改用证据内容不同的报告，或让链接指向另一登记路径；两种情况都不得打开替代模型。

```sh
python -m unittest discover -s tests -p test_workbench_build.py
python -m unittest discover -s tests -p test_viewer_g1_evidence.py
node --test workbench/semantics.test.mjs
```

Viewer 的舞台缓存按已登记的完整模型路径和扩展名区分。旧 CLI 报告保留；首次打开各模型会重建 Viewer 缓存，不迁移旧缓存。可用上面的 `test_viewer_g1_evidence.py` 重放同名 OBJ/GLB、嵌套路径和热读期间缓存被替换的三类回归。

`toollint/three-cache-fresh` 只读检查已有舞台的部件报告指纹：只改时间戳不报错，改内容、删除报告或缓存损坏会给出具体原因。没有 Viewer 缓存不是失败；源模型指纹及面序仍由 Viewer 使用时另行校验。

精确来源回归：`node --test defect_viewer/js/g1_route.test.mjs`。浏览器对照可登记两个生成源的同名 GLB；用非默认源生成 G1 报告，确认从工作台打开时选中该来源，修改链接指向另一件后拒绝加载。

同一条回归也覆盖：离开 3D 后，即便旧响应正文仍到达，也不改写舞台数据或地址；回到白模页时会发起新的同版核验。

有同版定位凭证时，证据卡将「在 Viewer 核对」放在首屏；静态页只显示「待核验」，不会请求本机或宣称核验完成。Viewer 同版核验后显示定位动作，技术读数可在左栏展开。两个状态不改写正式报告判词。

深穿卡片区分三种读数：报告读数沿用原报告的判词文字（含「至少确认」等限定），样本条数来自报告保留的记录，定位面数来自 Viewer 核验并去重的面号。缺数不补 0，不从样本反算报告总数。
