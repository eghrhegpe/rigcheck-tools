/* WebGL 上下文丢失：Three 能恢复，但页面要告诉用户“3D 暂时挂了，不是整页坏了”。 */
const CSS = `
.gl-context-note { position:absolute; inset:0; z-index:50; display:flex; align-items:center;
  justify-content:center; padding:16px; background:rgba(8,12,18,.92); color:#e8eef7;
  font:12px/1.55 system-ui,-apple-system,"Segoe UI",sans-serif; text-align:center; }
.gl-context-note[hidden] { display:none; }
.gl-context-card { max-width:430px; border:1px solid #5b3b2a; border-radius:8px;
  padding:14px 16px; background:#141a22; box-shadow:0 8px 30px #0008; }
.gl-context-card b { display:block; color:#ffb38a; font-size:13px; margin-bottom:4px; }
.gl-context-card p { margin:0 0 10px; color:#aeb9c8; }
.gl-context-actions { display:flex; gap:8px; justify-content:center; flex-wrap:wrap; }
.gl-context-card button { font:inherit; font-size:11px; padding:4px 10px; border-radius:5px;
  border:1px solid #3b5266; background:#1b2a38; color:#cfe1f0; cursor:pointer; }
.gl-context-card button:hover { border-color:#6f9bb3; color:#fff; }
.gl-context-card button[hidden] { display:none; }
.gl-context-card button:disabled { opacity:.45; cursor:wait; }
`;

function injectCss(doc) {
  if (doc.getElementById?.('gl-context-note-style')) return;
  const s = doc.createElement('style');
  s.id = 'gl-context-note-style';
  s.textContent = CSS;
  (doc.head || doc.documentElement).appendChild(s);
}

/** 给一个已创建的 WebGLRenderer 挂丢失/恢复提示；返回 dispose。 */
export function watchWebGLContext(canvas, renderer, host = canvas?.parentElement) {
  if (!canvas || !renderer || !host) return { dispose() {}, isLost: () => false };
  const doc = canvas.ownerDocument || globalThis.document;
  if (!doc) return { dispose() {}, isLost: () => false };
  injectCss(doc);

  const el = doc.createElement('div');
  el.className = 'gl-context-note';
  el.hidden = true;
  el.setAttribute('role', 'alert');
  const card = doc.createElement('div');
  card.className = 'gl-context-card';
  const title = doc.createElement('b');
  const detail = doc.createElement('p');
  const actions = doc.createElement('div');
  actions.className = 'gl-context-actions';
  const retry = doc.createElement('button');
  retry.type = 'button';
  retry.textContent = '重试恢复';
  const reload = doc.createElement('button');
  reload.type = 'button';
  reload.textContent = '重新加载页面';
  actions.append(retry, reload);
  card.append(title, detail, actions);
  el.appendChild(card);
  if (doc.defaultView?.getComputedStyle?.(host).position === 'static') host.style.position = 'relative';
  host.appendChild(el);

  // Three 的 extensions 缓存在 context 丢失后可能拿不到 lose_context；先在丢失前
  // 抓住扩展对象，重试按钮才能真的 restoreContext()。
  let loseExt = null;
  try {
    const gl = renderer.getContext?.();
    loseExt = gl?.getExtension?.('WEBGL_lose_context') || null;
  } catch (_) { /* 只做提示，拿不到扩展不影响自动恢复 */ }
  const canRestore = !!loseExt?.restoreContext || typeof renderer.forceContextRestore === 'function';

  let lost = false, timeout = 0, hideTimer = 0;
  const clearTimers = () => { clearTimeout(timeout); clearTimeout(hideTimer); timeout = hideTimer = 0; };
  const show = (t, d, canRetry) => {
    title.textContent = t;
    detail.textContent = d;
    retry.hidden = !canRetry || !canRestore;
    reload.hidden = false;
    el.hidden = false;
  };
  const hide = () => { el.hidden = true; };

  const onLost = ev => {
    try { ev.preventDefault(); } catch (_) { /* 某些测试事件没有 preventDefault */ }
    lost = true;
    clearTimers();
    show('3D 上下文丢失', '浏览器或驱动收回了 WebGL，正在等待自动恢复…', true);
    timeout = setTimeout(() => {
      if (lost) detail.textContent = '等待恢复超时。可以点“重试恢复”，或重新加载页面。';
    }, 8000);
  };
  const onRestored = () => {
    lost = false;
    clearTimers();
    show('3D 已恢复', '渲染器已重新连接，正在继续绘制。', false);
    hideTimer = setTimeout(hide, 1600);
  };
  retry.addEventListener('click', () => {
    if (!canRestore) return;
    retry.disabled = true;
    try {
      if (loseExt?.restoreContext) loseExt.restoreContext();
      else renderer.forceContextRestore();
    } catch (_) {}
    setTimeout(() => { retry.disabled = false; }, 1200);
  });
  reload.addEventListener('click', () => {
    const w = doc.defaultView || globalThis;
    try { w.location.reload(); } catch (_) {}
  });
  canvas.addEventListener('webglcontextlost', onLost, false);
  canvas.addEventListener('webglcontextrestored', onRestored, false);
  return {
    dispose() {
      clearTimers();
      canvas.removeEventListener('webglcontextlost', onLost, false);
      canvas.removeEventListener('webglcontextrestored', onRestored, false);
      el.remove();
    },
    isLost: () => lost,
  };
}
