# pose_localization_v1 — 姿态证据到 3D 子网格的定位契约

定位记录外层（`pose_evidence.localization[i]`）继续保留现有字段：
`{part, class, p999, bone, deg, spike_rate}`，其中 `part` 是报告面的部件标识（当前为网格件名）。
新增 **可选** 字段 `target`。旧证据没有 `target` 时 Viewer 必须显示「无网格级定位（未知）」，
禁止前端用 `part == 网格名` 之类的规则自行猜测顶点范围。

## target 字段

| 字段 | 类型 | 必填 | 含义 |
|---|---|---|---|
| `schema` | string | 是 | 固定 `"pose_localization_v1"` |
| `mesh_id` | string | 是 | Blender 网格对象名，必须存在于同资产 `defect.json` 的 `meshes[].name` |
| `mesh_part` | string | 否 | `core.mesh_scope.MeshScope` 分类（body/hair/clothing/accessory/other…）；给出时须与 MeshScope 的 `parts[].meshes` 归属一致 |
| `mesh_source_hash` | string | 是 | 产生该映射的 `MeshScope.source_hash`，用于确认网格范围与部件归属来自同一次扫描 |
| `space` | string | 是 | 固定 `"gltf_yup_world"`，与 `defect.json.space` 一致 |
| `vertex_offset` / `vertex_count` | int | 是 | 等于 `defect.json.meshes[mesh_id]` 的 `offset` / `count`，用于自校验 |
| `vertex_ids` | int[] | 是 | 非空、去重、非负；`defect.json.positions` 的**全局**顶点下标，全部落在本 mesh 区间内 |
| `face_ids` | int[] | 是 | 去重、非负；`defect.json.triangles` 每 3 个下标一组的**全局**三角面号；三角的三个顶点必须都在本 mesh 区间内 |
| `bone` / `pose_deg` | string / number | 是 | 产生这些顶点的骨骼与角度（度），须与外层定位记录同义 |
| `class` | string | 否 | 形变类别 `skin|hair|cloth` |

## 生成端职责

形变检测端在选定最坏姿态（最坏 `bone` × 角度）后，对该姿态下 `mesh_id` 内的顶点逐个量测形变读数，
将超阈值或贡献 p99.9 的顶点全局下标写入 `vertex_ids`，取其所在三角面写入 `face_ids`；
同时写入本次 `defect_export` 的 `meshes[]` 区间和 `MeshScope.source_hash`。
不得由 Viewer 端从 `part` 名称反推范围。

## Viewer 使用规则

1. 只有 `target` 通过 `core.pose_localization.validate_target()` 时，才显示「定位到子网格」并高亮；
2. 校验失败显示明确原因（`target_invalid:<reason>`），不得降级成近似高亮；
3. 无 `target` 显示「无网格级定位（未知）」，但外层文本定位（骨骼/角度/姿态切换）仍可用；
4. 高亮的 `vertex_ids` / `face_ids` 必须与当前 defect 数据同资产、同 `source_hash`。

## 校验

```python
from core.pose_localization import validate_target
issues = validate_target(target, defect=defect_doc, mesh_scope=mesh_scope_dict)
```
