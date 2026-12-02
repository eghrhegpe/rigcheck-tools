// 资产 ↔ defect/animdefect 匹配的纯函数（拆分第六批，2026-12-02 评审 L6）。
// 从 app.js 原样外提，唯一语义变化：metas 从隐式模块状态改为显式入参——
// 只有这样才进得了 node 单测（match.test.mjs 锁 E1/E2-#1 structure-0.0、R27-F2 全量优先、
// R26-F2 回退序、L4 generated 次级键四条复现路径）。
// 准入标准同 util.js：不读模块顶层可变状态、无副作用；import 图只许依赖 configs.js。
import { glbStemOf, jsonStemOf } from './configs.js';

export function matchAssetDefect(a, prefix, metas) {
  // 静默降级防线：漏改调用点会传 undefined → (metas||[]) 恒空、恒返回 no-asset——
  // 把「忘传参」从假干净变成显式炸（2026-12-02 评审 L6 风险条）。
  if (!Array.isArray(metas)) throw new Error('matchAssetDefect: metas 必须是数组（调用点漏传?）');
  if (!a) return { meta: null, how: 'no-asset' };
  // 只认健康的本资产读数：m.error（后端「⚠ 数据损坏」）的不能自动跳转/一键切回进去（= load_error 红屏），
  // 全损坏时 own 落空退 how='none'，红条补跑指引正是损坏读数的恢复路径。
  const own = metas.filter(m => (m.name || '').startsWith(prefix) && m.asset === a.dir && !m.error)
    .sort((x, y) => y.mtime - x.mtime);
  const want = glbStemOf(a).toLowerCase();
  // 2026-12-01 修「来自 X、不是指针件 X」自相矛盾黄条（198）：
  // 判 exact 必须认读数内部 src 的 stem（后端 defect_meta 已透出），不是猜 json 文件名——
  // defect_fangnai_sym.json 截成 fangnai_sym，与指针 fangnai_sym_animated 永远对不上，
  // 而展示用的又是同一份内部 src，于是文案两端打出同一个名字。文件名不等于指针，
  // 但内部 src 是读数自报的权威字段（AGENTS：宁空勿错反而指这种场景要认字段）。
  const srcStem = m => (((m?.src_name || m?.src || m?.glb || m?.source || '')).split(/[\\/]/).pop() || '')
    .replace(/\.[^.]+$/, '').toLowerCase();
  const exact = want && own.filter(m => srcStem(m) === want || jsonStemOf(m.name, prefix).toLowerCase() === want);
  // 评审 E1/E2-#1（2026-12-02）：structure 模式新件恒写 seam_worst_mm: 0.0（deform 才建接缝对），
  // `!=null` 会把 0 当全量真值 → older 回退里压过旧 deform 全量件。mode 后端已透出（viewer_serve.py），补守卫。
  const seamHasFull = m => m.seam_worst_mm != null && m.mode !== 'structure';
  // 同 stem 双全量件 mtime 打平时的次级键（评审 L4）：generated（导出器自报时间，抗 mtime 失真）
  // → poses 数（覆盖更全）→ file（纯确定性兜底）。老读数无 generated 当 0，行为不比 mtime 序差。
  // 返回 <0 = x 排前（x 更优）：与外层 `y.mtime - x.mtime` 的降序语义同向。
  const newer = (x, y) => {
    const gx = Date.parse(x.generated || '') || 0, gy = Date.parse(y.generated || '') || 0;
    if (gx !== gy) return gy - gx;
    if ((x.poses || 0) !== (y.poses || 0)) return (y.poses || 0) - (x.poses || 0);
    return String(x.file || '').localeCompare(String(y.file || ''));
  };
  if (exact && exact.length) {
    // R27-F2（docs/703 §九）：「精确 stem」可能命中多个候选——旧 sample-only 件与新全量真值件
    // 同 stem（碧蓝实测：旧 defect_unicorn.json（无 seam 字段，sample-only）抢占，新
    // defect_unicorn_animated.json（seam=448.3 全量）不被选，seam_truth.full 假降级。
    // 2026-12-02 评审 E1/E2-#6 核实：注释原写的 defect_unicorn_seam.json 盘上不存在，已改名）。
    // 硬规则：**同 stem 里全量真值（带 seam_worst_mm）优先**，
    // 同为全量按 newer 链（generated → poses → file）；都无接缝字段（老读数/结构模式）才退回 mtime 序。
    const full = exact.filter(seamHasFull);
    const pick = full.length ? full.sort((x, y) => y.mtime - x.mtime || newer(x, y))[0] : exact[0];
    return { meta: pick, how: 'exact' };
  }
  if (own.length) {
    // 同资产回退也先全量后 mtime：指针 stem 对不上时（改名/换了 stem 规则），别让旧 sample-only 件
    // 靠 mtime 挡在新全量件前面（R26-F2 同源）。
    const full = own.filter(seamHasFull);
    return { meta: full.length ? full.sort((x, y) => y.mtime - x.mtime || newer(x, y))[0] : own[0], how: 'older' };
  }
  return { meta: null, how: want ? 'none' : 'no-glb' };
}
