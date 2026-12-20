// OBJ → 与 inspect() 相同的模型结构：单 part、无蒙皮、faces 展开为三角。
// OBJ 面号是 1-based 且可为负（相对当前顶点表尾）；n-gon 扇形三角化。
import {maxBytes} from './inspect.mjs';

function check(ok, code = 'format') { if (!ok) throw Error(code); }

export function inspectObjText(text) {
  check(text.length <= maxBytes, 'size');
  const positions = [], corners = [];
  let seen = 0;
  for (const raw of text.split('\n')) {
    const line = raw.trim();
    if (!line || line.startsWith('#')) continue;
    if (line.startsWith('v ')) {
      const f = line.split(/\s+/);
      const x = +f[1], y = +f[2], z = +f[3];
      check(Number.isFinite(x) && Number.isFinite(y) && Number.isFinite(z));
      positions.push(x, y, z);
      seen = positions.length / 3;
    } else if (line.startsWith('f ')) {
      const idx = line.split(/\s+/).slice(1).map(tok => {
        const n = parseInt(tok, 10);
        check(Number.isInteger(n) && n !== 0, 'format');
        return n > 0 ? n - 1 : seen + n;
      });
      check(idx.length >= 3, 'format');
      for (let i = 1; i + 1 < idx.length; i++) corners.push(idx[0], idx[i], idx[i + 1]);
    }
  }
  check(positions.length >= 9 && corners.length >= 3, 'format');
  const count = positions.length / 3;
  check(!corners.some(i => i < 0 || i >= count), 'format');
  const position = Float32Array.from(positions);
  const indices = Uint32Array.from(corners);
  const parts = [{mesh:0, position, indices, base:0}];
  return {parts, nodes:[{}], vertices:count, tri:indices.length / 3, joints:0,
    findings:[], weighted:0, shares:[], multiple:false, unindexed:false};
}
