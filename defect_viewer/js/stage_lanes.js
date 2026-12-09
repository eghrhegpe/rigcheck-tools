/* 阶段双车道（ADR-007 / docs/003）：生成侧 G0–G4 走 files.stage_gen，
   绑定/阶段台账走 files.stage（新号 U1–U5，旧件仍可能是 S4–S6）。
   纯函数，不碰 DOM；单测 stage_lanes.test.mjs 锁住「不再压成单条 S0–S6」。 */

export function stageLanes(asset) {
  if (!asset) return { gen: '—', led: '—' };
  const gen = asset.stage_gen ? String(asset.stage_gen) : '—';
  const led = asset.stage_ledger ? String(asset.stage_ledger)
    : (asset.pointer != null ? `S${asset.pointer}` : '—');
  return { gen, led };
}

/* 一行标题：有哪条车道就拼哪条；都没有时返回空串（不硬造 S0）。 */
export function stageLabel(asset) {
  const { gen, led } = stageLanes(asset);
  return [gen, led].filter(v => v && v !== '—').join(' · ');
}

/* 新号 U 车道的页门控：U1 绑前 / U2 绑骨绑权 / U3 局部动作 / U4 全身动作 / U5 表情。
   返回该页需要的最低 U 号；uv 是生成侧页，不按 U 车道关。 */
export const U_PAGE_MIN = { variant: 1, defect: 2, anim: 3 };

export function uStageNum(stage) {
  const m = /^U([1-5])(?:\D|$)/i.exec(String(stage || '').trim());
  return m ? Number(m[1]) : null;
}

/* null = 不是 U 台账（旧 S 件），调用方回退到 pointer 旧门；true/false = U 车道判定。 */
export function pageUnlockedByU(page, stage) {
  const u = uStageNum(stage);
  if (u == null) return null;
  const min = U_PAGE_MIN[page];
  if (min == null) return null;
  return u >= min;
}