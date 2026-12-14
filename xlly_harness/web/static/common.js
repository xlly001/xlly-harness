// [2026-09-28 fix] token 鉴权前端适配：
// 页面通过 ?token=xxx 进入时存入 localStorage 并从地址栏抹除；
// 之后所有 API 请求自动携带 X-XLLY-Token 头；EventSource 用 window._TOKQ。
(function () {
  try {
    const qs = new URLSearchParams(location.search);
    const t = qs.get('token');
    if (t) {
      localStorage.setItem('xlly_token', t);
      qs.delete('token');
      const rest = qs.toString();
      history.replaceState(null, '',
        location.pathname + (rest ? '?' + rest : '') + location.hash);
    }
  } catch (e) { /* 隐私模式等场景忽略 */ }
})();
window._XLLY_TOKEN = () => {
  try { return localStorage.getItem('xlly_token') || ''; } catch (e) { return ''; }
};
window._TOKQ = window._XLLY_TOKEN()
  ? '?token=' + encodeURIComponent(window._XLLY_TOKEN()) : '';

window.API = {
  async get(path) {
    const r = await fetch(path, {
      headers: {'X-XLLY-Token': window._XLLY_TOKEN()},
    });
    if (!r.ok) throw new Error(await r.text());
    return r.json();
  },
  async post(path, body) {
    const r = await fetch(path, {
      method: 'POST',
      headers: {'Content-Type': 'application/json',
                'X-XLLY-Token': window._XLLY_TOKEN()},
      body: JSON.stringify(body || {}),
    });
    if (!r.ok) throw new Error(await r.text());
    return r.json();
  },
};
window.fmtTime = (iso) => {
  if (!iso) return '?';
  return iso.slice(11, 19);
};
window.escHtml = (s) => String(s).replace(/[&<>"']/g, c => ({
  '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
}[c]));
if ('serviceWorker' in navigator) {
  navigator.serviceWorker.register('/sw.js').catch(() => {});
}
