# pose_localization_v1 — 姿态证据到 3D 子网格的定位契约

定位记录外层（`pose_evidence.localization[i]`）继续保留现有字段：
`{part, class, p999, bone, deg, spike_rate}`（新导出附可选 `deg_z`，二轴姿态时用于与 defect.poses[].z 唯一匹配），其中 `part` 是报告面的部件标识（当前为网格件名）。
新增 **可选** 字段 `target`。旧证据没有 `target` 时 Viewer 必须显示「无网格级定位（未知）」，
禁止前端用 `part == 网格名` 之类的规则自行猜测顶点范围。

## target 字段

| 字段 | 类型 | 必填 | 含义 |
|---|---|---|---|
| `schema` | string | 是 | 固定 `"pose_localization_v1"` |
| `mesh_id` | string | 是 | Blender 网格对象名，必须存在于同资产 `defect.json` 的 `meshes[].name` |
| `mesh_part` | string | 否 | `core.mesh_scope.MeshScope` 分类（body/hair/clothing/accessory/other…）；给出时须与 MeshScope 的 `parts[].meshes` 归属一致 |
| `mesh_source_hash` | string | 是 | **单个网格**的来源摘要 `MeshScope.mesh_source_hashes[mesh_id]`；用于确认该网格身份与范围来自同一次扫描 |
| `mesh_scope_source_hash` | string | 否（新导出必填） | **整个角色**的 `MeshScope.source_hash` 聚合摘要；与单网格摘要分开核对，任一方不一致都拒绝 EXACT |
| `face_order_hash` | string | 否（新导出必填） | 最终三角序列顺序摘要（逐三角记录 (a,b,c)，与 `fetch_tris` 本地三角号同序），防止 polygon 重排后 `face_ids` 指向错误面 |
| `space` | string | 是 | 固定 `"gltf_yup_world"`，与 `defect.json.space` 一致 |
| `vertex_offset` / `vertex_count` | int | 是 | 等于 `defect.json.meshes[mesh_id]` 的 `offset` / `count`，用于自校验 |
| `vertex_ids` | int[] | 是 | 非空、去重、非负；`defect.json.positions` 的**全局**顶点下标，全部落在本 mesh 区间内 |
| `face_ids` | int[] | 是 | 去重、非负；`defect.json.triangles` 每 3 个下标一组的**全局**三角面号；三角的三个顶点必须都在本 mesh 区间内 |
| `bone` / `pose_deg` / `pose_z` | string / number / number | 是 / 是 / 否 | 产生这些顶点的骨骼与 X 角度（以及可选 Z 角度，度），须与外层定位记录同义；二轴同骨同号姿态靠 `deg_z`/`pose_z` 区分 |
| `class` | string | 否 | 形变类别 `skin|hair|cloth` |

## 生成端职责

形变检测端在选定最坏姿态（最坏 `bone` × 角度）后，记录该件 p99.9 最坏边的本地顶点号
（`worst_edge`）与相邻三角号（`worst_faces`）；导出时按 `mesh_order`（网格名排序，与
`defect_export` 同一规范顺序）累加 offset，映射为全局 `vertex_ids` / `face_ids`。
`mesh_source_hash` 写入单网格摘要 `mesh_source_hashes[mesh_id]`，
`mesh_scope_source_hash` 写入整体 `MeshScope.source_hash`，`face_order_hash` 写入
`face_order_hashes[mesh_id]`（最终三角序列，而非排序后的无序拓扑）。
不得由 Viewer 端从 `part` 名称反推范围；缺少本地边或摘要时导出端不写 `target`。

## Viewer 使用规则

1. 只有 `target` 通过 `core.pose_localization.validate_target()` 时，才显示「定位到子网格」并高亮；
2. 校验失败显示明确原因（`target_invalid:<reason>`），不得降级成近似高亮；
3. 无 `target` 显示「无网格级定位（未知）」，但外层文本定位（骨骼/角度/姿态切换）仍可用；
4. 高亮的 `vertex_ids` / `face_ids` 必须与当前 defect 数据同资产；新 defect 带
   `mesh_source_hashes` 时，`mesh_source_hash` 只与单网格摘要比较，`mesh_scope_source_hash`
   再与 `mesh_scope_source_hash` 聚合摘要比较；有 `mesh_face_order_hashes` 时还须
   `face_order_hash` 与最终三角序摘要一致（缺失/不符分别返回 `face_order_hash_missing` /
   `face_order_mismatch`，defect 缺该表时返回 `face_order_hash_unavailable`）；
   输入顺序变化必须显示为 `UNAVAILABLE` 而不是「最近似面」。旧 defect 无逐网格摘要时才回退 scope 比较。

## 校验

```python
from core.pose_localization import validate_target
issues = validate_target(target, defect=defect_doc, mesh_scope=mesh_scope_dict)
```
