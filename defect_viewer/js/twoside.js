// 双面法线打光（产品显示口径，ADR-009 §二十.48）。
// DoubleSide 让背面可见，但背面仍按原法线打光 → 薄壳翻面处成片纯黑，与真缺陷同为「暗块」。
// 这里按 gl_FrontFacing 翻转片段法线，等价于两面都当正面照。
export const TWOSIDE_TAG = '// twoside-normal: 背面按翻转法线打光（ADR-009 §二十.48）';
const ANCHOR = '#include <normal_fragment_begin>';
export const TWOSIDE_GLSL = 'normal *= ( gl_FrontFacing ? 1.0 : -1.0 );';

/** 把翻转语句插到 normal_fragment_begin 之后；没有锚点就原样返回（不假装成功）。 */
export function injectTwoSidedNormal(src, on = true) {
  if (!on) return src;
  if (typeof src !== 'string' || !src.includes(ANCHOR) || src.includes(TWOSIDE_TAG)) return src;
  return src.replace(ANCHOR, ANCHOR + '\n\t' + TWOSIDE_GLSL + '  ' + TWOSIDE_TAG);
}
