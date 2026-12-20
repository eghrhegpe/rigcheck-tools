// 判词白话表：把 glb_gate / rig_anatomy 的 code 翻成「出了什么事 + 下一步去哪做什么」。
// 只做词条映射，不猜数据：码不在表里就返回 null，由调用方退回原始 msg（宁可不翻，不可译错）。
//
// 口径来源：tools/glb/glb_gate.py 的 add(level, code, msg) 与 tools/rig/rig_anatomy.py 的族判词。
// 词条只写「人话 + 动作」，数字留在 msg 里（8 个顶点、47.5% 这类读数不能被翻译吃掉）。

export const FINDING_TEXT = {
  // ── 结构：读不了 / 没蒙皮 ──
  PARSE: {
    what: '文件本身读不了：GLB 容器或 JSON 块坏了',
    act: '回导出端重新导出一次，别在这件上修',
  },
  RIG_NO_SKIN: {
    what: '没有蒙皮：引擎里只会当静态模型摆着',
    act: '导出时勾上 skin，或先完成绑骨再出库',
  },
  RIG_NO_WEIGHTS: {
    what: '有骨架但顶点没有权重：模型不会跟着骨动',
    act: '重做蒙皮（热权重 / 手动刷）后再导出',
  },
  RIG_NO_JOINTS: {
    what: 'skin 节点里没有 joints：骨骼绑定关系没写进文件',
    act: '检查导出器的 skin 设置，确认骨架被一起导出',
  },
  RIG_EMPTY_SKIN: {
    what: 'skin 存在但骨列表为空：等于没绑',
    act: '同上：重绑或换导出路径，别手改二进制',
  },
  JOINT_INDEX_OOR: {
    what: '顶点引用了不存在的骨（索引越界）',
    act: '权重里混进了已删/重命名骨，清空无效顶点组后重绑',
  },
  UNWEIGHTED_VERTS: {
    what: '有顶点完全没被骨骼影响：抬骨时这些点会钉在原地',
    act: '在 Blender 里按顶点选中它们，逐个赋权重或整片热权重补',
  },
  WEIGHT_SUM: {
    what: '顶点权重和不是 1：形变会整体缩小或拉偏',
    act: '导出前权重归一化（Normalize All），再跑一次体检',
  },

  // ── 预算 / 引擎限制 ──
  TRI_BUDGET: {
    what: '三角面数超出目标平台档位',
    act: '先减面（合并小件、删内部面），或换更宽的档位重新核',
  },
  VERT_BUDGET: {
    what: '顶点数超出目标平台档位',
    act: '合并重复顶点 / 减面；顶点数常和面数一起降',
  },
  JOINT_PALETTE: {
    what: '骨数超出引擎的调色板上限：超出的骨不会生效',
    act: '合并末梢骨（手指、发丝链）或换档；绑定前先跑 rigfit 看面骨比',
  },
  JOINTS_1: {
    what: '整套骨架只有 1 根骨：等于刚体，弯不了',
    act: '至少补齐主链（root→hip→spine→limb），再谈权重',
  },
  MAX_INFLUENCES: {
    what: '单个顶点受影响的骨数超过引擎上限',
    act: '限制每顶点 4 骨并归一化（Limit Total + Normalize All）',
  },
  MULTI_SKIN_ANATOMY: {
    what: '多个 skin 混在一起，解剖判词对不上主链',
    act: '统一成一个 skin 再导出；分件才拆 skin',
  },
  WEIGHTS_SPARSE_SKIPPED: {
    what: '权重太稀，判定被跳过：这件等于没验',
    act: '补权重后重跑；别把「跳过」当通过',
  },

  // ── 动画 / 交付形态 ──
  ANIM_CONSTANT: {
    what: '动画全程不动（常量帧）：动作没导出或只剩一帧',
    act: '检查动作是否只在 NLA/约束里、导出时是否勾了动画',
  },
  SPLIT_NOT_ACCEPTED: {
    what: '分件形态没走分件验收：可能被判成整件',
    act: '按 split 规则合件，或补齐分件验收读数',
  },
  SPLIT_HISTORICAL: {
    what: '历史分件记录，只作参考',
    act: '不需要处理；查当前判词',
  },
  NO_ANIM: {
    what: '没有动画数据：动作段是空的',
    act: '静态资产可忽略；要动就得导出动作',
  },
  STATIC_ONLY: {
    what: '只有静态网格（无骨无动画）',
    act: '道具类正常；角色请先绑骨',
  },
  ASSET_NOT_DELIVERED: {
    what: '这件还没走交付流程',
    act: '跑 run.py deliver 出库后再体检',
  },

  // ── 解剖（rig_anatomy）──
  EMPTY_CHAIN: {
    what: '整族骨 0 权重：这条链在引擎里不会动',
    act: '补权重；不用的链就删掉，别留在骨架里',
  },
  TWIST_FED: {
    what: '扭转骨吃到了不该吃的权重',
    act: '检查 twist 骨的分配，把扭转只留给相邻段',
  },
  TOO_DOMINANT: {
    what: '单根骨吃掉近半权重：弯曲时整片跟着一起拖',
    act: '平滑权重或重算热权重，让相邻骨分担',
  },
};

/** code → {what, act}；未知码返回 null（调用方保留原 msg，不硬翻）。 */
export function findingHuman(code) {
  const k = String(code || '').trim();
  return Object.prototype.hasOwnProperty.call(FINDING_TEXT, k) ? FINDING_TEXT[k] : null;
}

/** 渲染用：有三段（人话 / 动作 / 原始读数）就返回，没有就返回 null。 */
export function findingParts(code, msg) {
  const h = findingHuman(code);
  if (!h) return null;
  return { what: h.what, act: h.act, raw: String(msg || '') };
}
