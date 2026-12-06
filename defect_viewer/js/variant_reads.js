// defect_viewer 变体页「只读渲染」四函数外提（拆分第九批，2026-12-05）——从 app.js 原样外提，行为零改动。
// 准入线（docs/169）：不直接读 app.js 顶层可变状态。curAsset 经 createVariantReads(ctx) getter 读；
// $/setVariantTab 定义晚于工厂创建点，走箭头延迟求值（152 那族 TDZ）。纯表 import configs，
// 缓存走 cache.js，纯工具走 util.js。FRESH_MARK/MX_BANDS/partPriority 随迁（只此模块用或纯派生）。
// 留驻判据：选版编排（partmap/卡片/3D 联动）、变体勾选态 _vSel、bandLabel（uv.js 共用）
// 都「与状态同呼吸」，不进模块。
import { esc, stemOf } from './util.js';
import { cachedJson } from './cache.js';
import { BAND5, BAND_EDGES, FLAG_NAME, flagCodeOf, partActionOf, PART_ACTION_LABELS, partActionWeight } from './configs.js';

// 名次新鲜度标注（docs/720）：unpinned = 存量读数无源件指纹，既不叫「新鲜」也不叫「陈旧」。
const FRESH_MARK = { stale: '旧件读数', missing: '源件丢失', unpinned: '无指纹', rev_skew: '旧判据读数' };

// 五档区间直接由 BAND_EDGES + BAND5 推出来：这张表与 part_peek.band_label、obj_three 的逐件带索引同口径，
// 手抄第四份迟早漂移（原来就是四个 [lo,hi,名] 字面量）。
const MX_BANDS = BAND5.map((n, i) => [BAND_EDGES[i], BAND_EDGES[i + 1], n]);

// 排序分 = 处置权重 × 件规模（只用于显示排序，不算质量分）。与 app.js 同名声明同源（configs.js 纯函数），
// 两份逐字一致；app.js 原件留驻供 794/1745/1750/1752/1835 等变体区块外调用点。
const partPriority = p => partActionWeight(partActionOf(p)) * Math.max(1, p?.verts || 1);

export function createVariantReads(ctx) {
  const { $, curAsset, setVariantTab } = ctx;

  function renderVariantSelection(pm, names) {
    const title = $('variantSelectionTitle'), chart = $('variantSelectionChart');
    if (!title || !chart) return;
    const sel = pm?.selection;
    if (!sel?.variants?.length && pm?.selection_error) {
      // 读数在盘上但坏了 ≠ 没跑过（docs/1040）：拆前两者同形，界面还劝人重跑覆盖坏件。
      title.textContent = '📊 同批选版线索';
      chart.innerHTML = `<div class="irep" data-testid="vw-selection-broken">⚠ ${esc(pm.selection_error)}——不是「没跑选版」，修好或删掉重跑，别当成无读数</div>`;
      return;
    }
    if (!sel?.variants?.length) {
      title.textContent = '📊 同批选版线索';
      chart.innerHTML = `<div class="irep">无选版读数——先跑 <code>python _rigcheck\\variant_scan.py --asset "${esc(pm?.asset || '')}"</code></div>`;
      return;
    }
    const vs = sel.variants.filter(v => names.includes(v.name)).sort((a, b) => a.rank - b.rank);
    if (!vs.length) {
      title.textContent = '📊 同批选版线索';
      chart.innerHTML = '<div class="irep">当前生成源无逐件读数，切到有变体的生成源再看。</div>';
      return;
    }
    const base = vs.find(v => v.is_baseline) || vs[0];
    const note = base.registered_baseline
      ? (base.pointer_matches
          ? '✓ 与 asset.json 已登记基准版一致'
          : `⚠ 已登记基准版 ${esc(base.registered_baseline)}，与读数候选分叉——未改指针（docs/717）`)
      : '尚无 asset.json 基准版指针';
    title.innerHTML = `📊 同批选版线索<span class="sel-note">${esc(sel.level || 'topology')} · 同批互比 · #名次=基准版候选序（非单项排名） · 展示映射非判据 · ⏳=读数新鲜度存疑、✱=同批内读数全等的派生件（docs/720）</span>`;
    const metricRows = (sel.metrics || []).map(m => {
      const max = Math.max(1, ...vs.map(v => Number(v.metrics?.[m.key] || 0)));
      const rows = vs.map(v => {
        const val = Number(v.metrics?.[m.key] || 0);
        const pct = Math.max(0, Math.min(100, val / max * 100)).toFixed(1);
        return `<div class="sel-row${v.is_baseline ? ' top' : ''}" data-testid="vw-variant-selection-row"
            data-name="${esc(v.name)}" title="${esc(v.name)}：${esc(m.label)} ${val}（越低越好，同批互比）${v.freshness_note ? ' · ' + esc(v.freshness_note) : ''}">
            <span class="sel-name">#${v.rank}${v.rank_trusted ? '·可信#' + v.rank_trusted : ''} ${esc(stemOf(v.name))}${v.freshness && v.freshness !== 'fresh' ? ' ⏳' + (FRESH_MARK[v.freshness] || v.freshness) : ''}${v.dup_n > 1 ? ' ✱同读数×' + v.dup_n : ''}</span>
            <span class="sel-track" aria-hidden="true"><i class="sel-bar" style="width:${pct}%"></i></span>
            <span class="sel-val">${val.toLocaleString()}</span></div>`;
      }).join('');
      return `<div class="sel-metric"><div class="sel-lbl">${esc(m.label)}（越低越好 · 条长按本批最大值归一，仅展示）</div>${rows}</div>`;
    }).join('');
    const warns = (sel.warn || []).map(w => `⏳ ${esc(w)}`).join('<br>');
    // uv_islands 旁挂列（720 §三② 归口 / 评审 B4-#5：首版透出了却零呈现）。只读数不排序——
    // 同源内比较有判别力，跨源是不同量纲（混元逐面布线 vs Tripo 一致布线），脚注写明。
    // rev3 起 OBJ 读数优先焊后口径（uv_islands_basis=welded）；行内标出口径，别把
    // 「焊后 562」与旧读数的「原始 2,257」并排当同口径（茉子私服选版错误的形态）。
    const uvRows = vs.filter(v => v.uv_islands != null);
    const uvBasisTag = (v) => v.uv_islands_basis === 'welded' ? '（焊后）'
      : v.uv_islands_basis === 'raw' ? '（原始）' : '';
    const uvBlock = uvRows.length ? `<div class="sel-metric"><div class="sel-lbl">UV 岛数（OBJ 优先焊后口径；只随读数展示，不参与排序；判别力=同源内，跨源是不同量纲）</div>${
      uvRows.map(v => `<div class="sel-row${v.is_baseline ? ' top' : ''}" data-name="${esc(v.name)}">
        <span class="sel-name">#${v.rank} ${esc(stemOf(v.name))}${v.uv_freshness && v.uv_freshness !== 'fresh' ? ' ⏳' + (FRESH_MARK[v.uv_freshness] || v.uv_freshness) : ''}</span>
        <span class="sel-val">${Number(v.uv_islands).toLocaleString()}${uvBasisTag(v)}${v.uv_freshness === 'unpinned' ? '（无指纹）' : ''}</span></div>`).join('')}</div>` : '';
    chart.innerHTML = `<div class="sel-baseline${base.registered_baseline && !base.pointer_matches ? ' warn' : ''}">
        🧭 候选基准版：<b>${esc(stemOf(base.name))}</b> · ${esc(base.basis || '按落盘排序')}<br>${note}${warns ? '<br>' + warns : ''}</div>
      ${metricRows}${uvBlock}
      <div class="sel-foot">${esc(sel.caveat || '')}<br>
        可复核：<code>python _rigcheck\\variant_select.py --asset "${esc(sel.asset || '')}"</code>
        · 重算逐件：<code>python _rigcheck\\variant_scan.py --asset "${esc(sel.asset || '')}" --force</code></div>`;
  }

  async function renderVariantDiff(pm, dbox) {
    const vs = (pm.variants || []).filter(v => v.registered && v.json);
    if (!vs.length) { dbox.innerHTML = ''; return; }
    const loaded = await Promise.all(vs.map(async v => {
      const j = await cachedJson('partjson', v.json, v.json);
      return { v, j };
    }));
    const head = loaded.map(({ v }) => `<th title="${esc(v.name)}">${esc(stemOf(v.name))}</th>`).join('');
    const rows = MX_BANDS.map(([lo, hi, band]) => {
      const cells = loaded.map(({ v, j }) => {
        if (!j?.parts) return `<td class="mx-cell na" title="parts.json 不可用">—</td>`;
        const ps = j.parts.filter(p => p.y_band >= lo && p.y_band < hi);
        if (!ps.length) return `<td class="mx-cell na" title="该部位带无件">·</td>`;
        const sus = ps.filter(p => p.suspect);
        const ratio = sus.length / ps.length;
        const cls = ratio === 0 ? 'ok' : ratio >= .5 ? 'bad' : 'warn';
        // R28-F1：格内标签走 configs.js 的主类别（最需处置项），与 3D 判据分色/处置列同源。
        // 旧版取 suspect 首 token：「非流形 碎97%」在矩阵写非流形、处置列写回生成端补面，
        // 存量实测 363/2381 件（15.2%）分叉——同一份 part_peek 读数页内左右脑互博。
        const tags = [...new Set(sus.map(p => FLAG_NAME[flagCodeOf(p.suspect)]))].slice(0, 3).join(' / ');
        const tip = `${stemOf(v.name)} @${band}：可疑 ${sus.length}/${ps.length}${tags ? ' ｜ ' + tags : ''}（判据 part_peek，标签=主类别，本页只画不判）`;
        return `<td class="mx-cell ${cls}" title="${esc(tip)}"><b>${sus.length}/${ps.length}</b><small>${esc(tags || '健康')}</small></td>`;
      }).join('');
      return `<tr><th>${band}</th>${cells}</tr>`;
    }).join('');
    // 现成 Δ 降级为折叠区：全部列出，不要求勾选；指标只呈现不判优
    const diffs = await Promise.all((pm.diffs || []).slice(0, 6).map(async d => {
      const dd = await cachedJson('partjson', d.file, d.file);
      if (!dd) return `<div class="irep">⚠ Δ JSON 打不开：${esc(d.file)}</div>`;
      const trs = (dd.metrics || []).map(m =>
        `<tr><td>${esc(m.label)}</td><td>${m.a ?? '—'}</td><td>${m.b ?? '—'}</td>
         <td style="color:${m.worse ? '#ff8c42' : 'var(--dim)'}">${m.delta > 0 ? '+' : ''}${m.delta ?? ''}</td></tr>`).join('');
      return `<details><summary style="cursor:pointer;font-size:11px;color:var(--muted)">${esc(stemOf(d.a))} ↔ ${esc(stemOf(d.b))}
          ${dd.same_topology ? '<span class="bg" style="color:#7bd88f">同拓扑</span>' : ''}
          ${dd.axes_swapped ? '<span class="bg warn">⚠ 轴互换嫌疑</span>' : ''}</summary>
        <table class="pt"><tr><th>指标</th><th>A</th><th>B</th><th>Δ(B−A)</th></tr>${trs}</table>
        <div style="color:var(--dim);font-size:10px">Δ 仅呈现；判优看 docs/119 §五（设计级比件清单，拓扑级比焊接健康）。</div></details>`;
    }));
    const adviceHtml = await renderRedrawCandidates(pm, vs.map(v => v.name)) + await renderVariantAdvice(pm, vs.map(v => v.name), null);
    dbox.innerHTML = `<div style="font-size:13px;color:#fff;margin-bottom:6px">🧭 全版体检矩阵
        <span style="color:var(--dim);font-size:10px;font-weight:400">行=部位带 · 列=变体 · 格=可疑件占比（part_peek 现成读数，不新算）</span></div>
      <div class="mx-scroll"><table class="mx"><thead><tr><th>部位</th>${head}</tr></thead><tbody>${rows}</tbody></table></div>
      <div class="mx-legend"><span class="mx-cell ok">✓ 0</span> 全部健康
        <span class="mx-cell warn">△ &lt;50%</span> 局部可疑
        <span class="mx-cell bad">▲ ≥50%</span> 过半可疑
        <span class="mx-cell na">—</span> 无读数/无件</div>
      <div style="margin-top:10px">${adviceHtml}</div>
      <details style="margin-top:8px"><summary style="cursor:pointer;font-size:11px;color:var(--muted)">版间 objdiff Δ（${diffs.length} 组现成读数，折叠）</summary>
        ${diffs.join('') || '<div style="color:var(--dim);font-size:10px">无现成 Δ 读数。</div>'}</details>`;
    // 「下一步建议」只留每版一句结论 + 这个入口；逐件清单由分件预期 tab 的正经表格承接。
    const toParts = $('btnAdviceToParts');
    if (toParts) toParts.onclick = () => setVariantTab('parts');
  }

  /* 局部重绘候选（人工确认的候选，不是自动判据）：JSON 只登记「从哪版哪块来 / 图在哪 / 框在哪」，
     这里只负责把框按数据画在正视图上。没有 JSON 就静默不出卡片——不拿拓扑数字冒充设计级建议。 */
  async function renderRedrawCandidates(pm, picks) {
    const dir = ctx.curAsset()?.dir;
    if (!dir) return '';
    const diag = msg => `<div data-testid="vw-redraw-diag" style="border:1px dashed #7a5a3a;background:#2a2420;color:#ffb347;border-radius:8px;padding:8px;font-size:11px;margin-bottom:8px">局部重绘候选：${esc(msg)}</div>`;
    let cj = null;
    try {
      const url = '/api/auxjson?dir=' + encodeURIComponent(dir) + '&name=' + encodeURIComponent('局部重绘候选.json');
      cj = await cachedJson('redraw', dir, url);
    } catch (e) { return diag('候选 JSON 读取失败：' + String(e)); }
    if (!cj || !Array.isArray(cj.candidates)) return diag('候选 JSON 结构不符（缺 candidates 数组）');
    // pm.asset 是资产根目录（如「千恋万花-朝武芳乃」），服装名只在变体路径里——
    // 只看 pm.asset 会把全部候选滤掉（2026-12-01 实测踩过），所以把当前变体路径并进范围。
    const scope = [pm.asset || '', ...(picks || [])].join(' ');
    const list = cj.candidates.filter(c => !c.outfit || scope.includes(c.outfit));
    if (!list.length) return diag(`JSON 有 ${cj.candidates.length} 条候选，但当前范围未命中（当前变体：${esc(String(picks?.[0] || '无'))}）`);
    const assetUrl = p => '/' + String(p).split('/').map(encodeURIComponent).join('/');
    const cards = [];
    for (const c of list) {
      const [iw, ih] = c.render_size || [800, 1000];
      const panels = ['baseline', 'source'].map(role => {
        const src = c.renders?.[role];
        if (!src) return '';
        const boxes = (c.boxes || []).filter(b => b.panel === role).map(b =>
          `<div title="${esc(b.label || '')}" style="position:absolute;left:${(b.x / iw * 100).toFixed(2)}%;top:${(b.y / ih * 100).toFixed(2)}%;width:${(b.w / iw * 100).toFixed(2)}%;height:${(b.h / ih * 100).toFixed(2)}%;border:3px solid ${esc(b.color || '#ff5d5d')};box-shadow:0 0 0 1px rgba(0,0,0,.65);border-radius:3px"></div>`).join('');
        const cap = role === 'baseline'
          ? `基准版 ${esc(c.baseline || '')} · 红框 = 这里缺`
          : `来源版 ${esc(c.source || '')} · 绿框 = 能搬这块`;
        return `<div style="flex:1;min-width:0;position:relative">
          <img src="${assetUrl(src)}" alt="${cap}" style="width:100%;display:block;border-radius:6px">
          ${boxes}
          <div style="font-size:11px;color:var(--dim);margin-top:4px">${cap}</div>
        </div>`;
      }).join('');
      cards.push(`<div class="redraw-card" data-testid="vw-redraw-candidate" style="border:1px solid #49495a;background:#23232d;border-radius:10px;padding:10px;margin-bottom:8px">
        <div style="font-size:13px;color:#fff;font-weight:600">局部重绘候选（人工确认 · 不是自动判据）</div>
        <div style="font-size:12px;color:#e8e8ee;margin:4px 0"><b>${esc(c.title || '')}</b> · ${esc(c.baseline || '')} ← ${esc(c.source || '')}</div>
        <div style="font-size:12px;color:var(--dim);margin-bottom:6px">${esc(c.plain || '')}</div>
        <div style="display:flex;gap:8px;align-items:flex-start">${panels}</div>
        ${(c.steps || []).length ? `<div style="font-size:11px;color:var(--dim);margin-top:6px">${c.steps.map((s, i) => `${i + 1}. ${esc(s)}`).join('<br>')}</div>` : ''}
        ${c.hint_image ? `<div style="margin-top:6px"><a href="${assetUrl(c.hint_image)}" target="_blank" rel="noopener" style="font-size:11px;color:#7ec8e3">打开完整标注图 ↗</a></div>` : ''}
      </div>`);
    }
    // 概览页常驻入口条：候选卡片在「数据表」tab，萌新不该靠猜 tab 才找到（162 的教训）。
    const banner = $('vRedrawBanner');
    if (banner) {
      banner.innerHTML = cards.length
        ? `<div data-testid="vw-redraw-entry" style="display:flex;align-items:center;gap:10px;border:1px solid #6b5a34;background:#2c2618;color:#ffd166;border-radius:8px;padding:7px 10px;font-size:12px;margin-bottom:8px">
             <span>本资产有 ${list.length} 条局部重绘候选（带图，人工确认）→ 想知道「哪里该局部重试」，点这里</span>
             <button id="btnRedrawGo" type="button" style="margin-left:auto;background:#3a3320;color:#ffd166;border:1px solid #6b5a34;border-radius:5px;padding:3px 9px;cursor:pointer">去数据表看 ↗</button>
           </div>`
        : '';
      const go = $('btnRedrawGo');
      if (go) go.onclick = () => setVariantTab('data');
    }
    return cards.join('');
  }

  async function renderVariantAdvice(pm, picks, dd) {
    const dir = pm.asset;
    // _vSel 存的是完整相对路径（v.name），这里统一成 stem 再对 variants（键也是 stem）
    const stems = picks.map(stemOf);
    const per = [];
    for (const name of stems) {
      const v = (pm.variants || []).find(x => stemOf(x.name) === name);
      if (!v?.json) { per.push({ name, error: '未登记' }); continue; }
      const full = await cachedJson('partjson', v.json, v.json);
      if (!full) { per.push({ name, error: 'parts.json 打不开' }); continue; }
      per.push({ name, full });
    }
    const items = [];
    for (const p of per) {
      if (p.error) { items.push(`<div class="irep">⚠ ${esc(p.name)}：${p.error}</div>`); continue; }
      const sus = (p.full.parts || []).map((pt, i) => ({ pt, i, act: partActionOf(pt) }))
        .filter(({ pt }) => pt.suspect)
        .sort((a, b) => partPriority(b.pt) - partPriority(a.pt) || b.pt.verts - a.pt.verts);
      if (sus.length) {
        const counts = {};
        for (const { act } of sus) counts[act.label] = (counts[act.label] || 0) + 1;
        const countText = PART_ACTION_LABELS
          .filter(k => counts[k]).map(k => `${k} ${counts[k]}`).join(' · ');
        const regenLabel = PART_ACTION_LABELS[0];   // 处置序第一位 = 回生成端（rank 最高），别在此写死标签
        const regen = counts[regenLabel] || 0;
        // 数据表只给「每版一句结论」。逐件清单（件号/规模/带/判据/处置）在「分件预期」tab 已经是正经表格，
        // 这里再铺 8 行圆点文字 = 同一份 part_peek 读数的劣质副本，且把矩阵挤成阅读障碍（用户 2026-12-01 反馈）。
        items.push(`<div style="margin-bottom:6px"><b style="color:#ffb347">${esc(p.name)}</b>
          可疑 ${sus.length}/${p.full.parts.length} 件：${countText}<br>
          ${regen ? `<b>「${esc(regenLabel)}」判据命中 ${regen} 件</b>——判据候选，不等于必须重生成；先看 3D/渲染是否真缺件。`
                  : `<b>没有命中${esc(regenLabel)}的件</b>（负体积/非流形本地修，薄壳属正常）。`}</div>`);
      } else {
        items.push(`<div style="margin-bottom:6px"><b style="color:#7bd88f">${esc(p.name)}</b>：无可疑件（拓扑健康）。
          下一步按形态分流：单网格零 UV 走 S3.5a 网页展 UV（Save 后导出），拆分件直接 S3.5b 贴图（119/s3.5-uv）。</div>`);
      }
    }
    if (per.some(p => p.full?.parts?.some(pt => pt.suspect))) {
      items.push(`<div style="color:var(--dim);font-size:11px;margin:2px 0 6px">
        逐件处置清单（件号 / 顶点 / 拓扑 / 判据 / 处置）已按「处置×规模」排序，在「分件预期」tab 的完整表格里；件号与 3D 点选同号。</div>
        <button type="button" id="btnAdviceToParts" class="chipbtn" style="background:#2b3948;color:#9fc0e8;
          border:1px solid #3a4656;border-radius:5px;padding:4px 10px;cursor:pointer;font-size:11px">📋 去分件预期看逐件处置清单 ↗</button>`);
    }
    // 跨版比较（有 Δ 读数时）：件数差 = 设计级变体嫌疑；worse 指标 = 拓扑级判优线索
    if (dd) {
      const [va, vb] = per.map(p => p.full).filter(Boolean);
      if (va && vb && va.parts && vb.parts && va.parts.length !== vb.parts.length) {
        items.push(`<div class="guide" style="margin-top:4px">⚖ 件数 ${va.parts.length} vs ${vb.parts.length}：
          <b>设计级变体</b>（119 §五：缺件只在多变体对比里现形）——逐件页并排看件清单，确认是省件还是缺件。</div>`);
      }
      const worse = (dd.metrics || []).filter(m => m.worse);
      if (worse.length) {
        items.push(`<div style="color:var(--dim); font-size:11px; margin-top:4px">⚖ 拓扑级：${worse.map(m => esc(m.label) + ' ' + (m.delta > 0 ? '+' : '') + m.delta).join('、')}
          → ${dd.same_topology ? '同拓扑下比焊接健康，恶化侧优先淘汰' : '拓扑不同，别逐行硬比，看件清单趋势'}</div>`);
      }
      // 件级差值：bbox 质心近邻对齐（阈值 = 模型包围盒对角 8%；Tripo 各版顶点序不齐，
      // 逐顶点位移是噪声 → 只比件级 hole_ratio 增量，这是可靠粒度）
      if (va && vb && va.parts && vb.parts) {
        const [pa, pb] = [va, vb].map(r => {
          const bb = r.parts.map(p => p.bbox);
          const lo = [0, 2, 4].map(k => Math.min(...bb.map(b => b[k])));
          const hi = [1, 3, 5].map(k => Math.max(...bb.map(b => b[k])));
          return { parts: r.parts, diag: Math.hypot(hi[0] - lo[0], hi[1] - lo[1], hi[2] - lo[2]) };
        });
        const cen = p => [(p.bbox[0] + p.bbox[1]) / 2, (p.bbox[2] + p.bbox[3]) / 2, (p.bbox[4] + p.bbox[5]) / 2];
        const matched = [];
        const usedB = new Set();
        for (const x of pa.parts) {
          const cx = cen(x);
          // best 在 forEach 回调里赋值，TS 的收窄看不到闭包写 ⇒ 不标 JSDoc 会把它当纯 null，
          // 下面 pb.parts[best] 报 TS2538（doctor/viewer_types 红的就是这条）。
          /** @type {number|null} */
          let best = null;
          let bd = Infinity;
          pb.parts.forEach((y, j) => {
            if (usedB.has(j)) return;
            const cy = cen(y);
            const d = Math.hypot(cx[0] - cy[0], cx[1] - cy[1], cx[2] - cy[2]);
            if (d < bd) { bd = d; best = j; }
          });
          if (best !== null && bd <= pa.diag * 0.08) { usedB.add(best); matched.push([x, pb.parts[best]]); }
          else matched.push([x, null]);
        }
        const drows = matched.map(([x, y], i) => {
          if (!y) return `<tr><td>#${i}</td><td>${x.verts.toLocaleString()}</td><td>—</td><td colspan="2" style="color:#ffb347">B 侧无对齐件（疑似缺件/改造）</td></tr>`;
          const dh = +(y.hole_ratio - x.hole_ratio).toFixed(2);
          const bad = dh > 0.1;
          return `<tr><td>#${i}</td><td>${x.verts.toLocaleString()}</td><td>${y.verts.toLocaleString()}</td>
            <td style="color:${bad ? '#ff8c42' : 'var(--dim)'}">${dh > 0 ? '+' : ''}${dh}</td>
            <td>${esc([x.suspect, y.suspect, (x.vol_na || y.vol_na) ? '体积不适用' : ''].filter(Boolean).join(' ').trim() || '✓')}</td></tr>`;
        }).join('');
        const unB = pb.parts.length - usedB.size;
        items.push(`<details style="margin-top:4px"><summary style="cursor:pointer; font-size:12px">件级Δ（A→B 质心对齐，hole_ratio 增量）</summary>
          <table class="pt" style="margin-top:4px"><tr><th>件</th><th>A顶点</th><th>B顶点</th><th>Δ碎裂</th><th>标记</th></tr>${drows}</table>
          ${unB ? `<div style="color:#ffb347; font-size:11px">B 多出 ${unB} 件未对齐（新增件）</div>` : ''}
          <div style="color:var(--dim); font-size:10px; margin-top:2px">逐顶点位移不做：各版顶点序不对齐，比了是噪声（docs/152）。</div></details>`);
      }
    }
    items.push(`<div style="color:var(--dim); font-size:11px; margin-top:6px; border-top:1px solid var(--line); padding-top:4px">
      💡 进入绑骨前：贴图由生成端/S3.5b 提供；单网格零 UV 走 S3.5a 网页展 UV（Save 后导出），拆分件直接贴图（602/730）；贴图要单图集 + 三角面（docs/116）。
      本面板只组装探针现成读数，判据全文见 docs/119。</div>`);
    return `<div style="color:#fff; font-size:13px; margin-bottom:4px">🧭 下一步建议（119 口径）</div>${items.join('')}`;
  }

  return { renderVariantSelection, renderVariantDiff, renderRedrawCandidates, renderVariantAdvice };
}