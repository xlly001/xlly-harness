'use strict';
/* XLLY · Apple-style Frontend */
const $ = (id) => document.getElementById(id);

const STATE = {
  session: 'default',
  turnId: null,
  agentTextEl: null,
  agentText: '',
  replyBlock: null,
  toolCards: {},
  attachments: [],
  config: {},
  presets: [],
  connected: true,   // 后端连接状态（由 healthCheck 维护）
  modes: [],         // [2026-10-04] 选中的模式前缀（plan/team/goal），可多选
};

// ── [2026-10-04 新增] 三模式开关 ───────────────────────────────
// 背景：三模式 /plan /team /goal 在 modes/ 里早已实现，前缀还支持叠加
// （/plan /team /goal "任务"）。但前端一直没入口，用户只能手打前缀。
// 这里只负责收集点选状态，真正的拼接在 sendMessage 里做。
function renderModes() {
  document.querySelectorAll('.mode-chip').forEach((b) => {
    b.classList.toggle('on', STATE.modes.indexOf(b.dataset.mode) >= 0);
  });
}

function toggleMode(m) {
  const i = STATE.modes.indexOf(m);
  if (i >= 0) STATE.modes.splice(i, 1);
  else STATE.modes.push(m);
  renderModes();
}

function bindModeChips() {
  document.querySelectorAll('.mode-chip').forEach((b) => {
    b.addEventListener('click', () => toggleMode(b.dataset.mode));
  });
  renderModes();
}

function scrollBottom() {
  const m = $('messages');
  if (m) m.scrollTop = m.scrollHeight;
}
function clearEmpty() {
  const e = document.querySelector('.empty-state');
  if (e) e.remove();
}
function showEmpty() {
  $('messages').innerHTML =
    '<div class="empty-state">' +
    '<div class="empty-logo">XLLY</div>' +
    '<div class="empty-hint">开始一段对话</div></div>';
}
function esc(s) {
  return String(s).replace(/[&<>"']/g, c => ({
    '&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'
  }[c]));
}
function fmtElapsed(sec) {
  return sec < 10 ? sec.toFixed(1) + 's' : Math.round(sec) + 's';
}
// [2026-09-28 fix] 后端重启有约 1~3 秒空窗，期间 fetch 直接 reject
// （TypeError: Failed to fetch / net::ERR_CONNECTION_REFUSED）。
// 之前一次失败就把「网络错误」甩给用户；现在对这类连接层错误
// 自动退避重试，空窗过去请求即成功。HTTP 错误（4xx/5xx）不重试，
// 因为那是服务在场但拒绝，重试没意义还可能重复提交。
async function fetchRetry(path, opts, retries = 4, delay = 600) {
  let lastErr;
  for (let i = 0; i <= retries; i++) {
    try {
      return await fetch(path, opts);
    } catch (e) {
      lastErr = e;                 // 只有网络层失败才会走到这
      if (i < retries) await new Promise(r => setTimeout(r, delay * (i + 1)));
    }
  }
  throw lastErr;
}
async function apiGet(path) {
  const r = await fetchRetry(path, {
    headers: {'X-XLLY-Token': window._XLLY_TOKEN ? window._XLLY_TOKEN() : ''},
  });
  if (!r.ok) throw new Error(await r.text());
  return r.json();
}
async function apiPost(path, body) {
  const r = await fetchRetry(path, {
    method: 'POST',
    headers: {'Content-Type': 'application/json',
              'X-XLLY-Token': window._XLLY_TOKEN ? window._XLLY_TOKEN() : ''},
    body: JSON.stringify(body || {}),
  });
  if (!r.ok) {
    let msg = await r.text();
    try { msg = JSON.parse(msg).error || msg; } catch (e) {}
    throw new Error(msg);
  }
  return r.json();
}

function addUserMessage(text, images) {
  clearEmpty();
  const el = document.createElement('div');
  el.className = 'msg user';
  let imgs = '';
  if (images && images.length) {
    imgs = '<div class="msg-images">' +
      images.map(u => '<img src="' + u + '" onclick="window.open(this.src)">').join('') +
      '</div>';
  }
  el.innerHTML = '<div class="bubble">' + imgs + '<div class="content"></div></div>';
  el.querySelector('.content').textContent = text || '';
  $('messages').appendChild(el);
  scrollBottom();
}

function getReplyBlock() {
  if (!STATE.replyBlock) {
    clearEmpty();
    const wrap = document.createElement('div');
    wrap.className = 'msg agent';
    wrap.innerHTML = '<div class="reply-block"></div>';
    $('messages').appendChild(wrap);
    STATE.replyBlock = wrap.querySelector('.reply-block');
  }
  return STATE.replyBlock;
}

function addStatusLine(text) {
  const el = document.createElement('div');
  el.className = 'status-line';
  el.innerHTML = '<span class="spinner"></span><span class="txt"></span>';
  el.querySelector('.txt').textContent = text || '';
  getReplyBlock().appendChild(el);
  scrollBottom();
  return el;
}
function removeAllStatus() {
  document.querySelectorAll('.status-line').forEach(e => e.remove());
}
function addUsageLine(u) {
  const el = document.createElement('div');
  el.className = 'status-line usage';
  el.textContent = 'tok ' + (u.total || 0) +
    ' · in ' + (u.prompt || 0) + ' · out ' + (u.completion || 0) +
    ' · cache ' + (u.cache_hit || 0) + '/' + (u.cache_miss || 0);
  getReplyBlock().appendChild(el);
  scrollBottom();
}
function addNoteLine(text, kind) {
  const el = document.createElement('div');
  el.className = 'status-line' + (kind ? ' ' + kind : '');
  el.innerHTML = '<span class="status-icon">·</span><span class="txt"></span>';
  el.querySelector('.txt').textContent = text || '';
  getReplyBlock().appendChild(el);
  scrollBottom();
}
function addErrorLine(text) {
  addNoteLine('✗ ' + text, 'error');
}
function addStepDivider(n) {
  const el = document.createElement('div');
  el.className = 'step-divider';
  el.textContent = '步骤 ' + n;
  getReplyBlock().appendChild(el);
  scrollBottom();
}

function addToolCard(id, name, args) {
  const card = document.createElement('div');
  card.className = 'card';
  card.id = 'tool-' + id;
  const argsStr = JSON.stringify(args || {}, null, 2);
  card.innerHTML =
    '<div class="card-head">' +
      '<span class="dot running"></span>' +
      '<span class="card-title">' + esc(name) + '</span>' +
      '<span class="card-meta"></span>' +
      '<span class="card-chev">›</span>' +
    '</div>' +
    '<div class="card-body">' +
      '<div class="section-tag">参数</div>' +
      '<pre class="args"></pre>' +
      '<div class="result-block" style="display:none">' +
        '<div class="section-tag" style="margin-top:8px">结果</div>' +
        '<pre class="result"></pre>' +
      '</div>' +
    '</div>';
  card.querySelector('pre.args').textContent = argsStr;
  card.querySelector('.card-head').onclick = () => card.classList.toggle('expanded');
  getReplyBlock().appendChild(card);
  scrollBottom();
  const start = Date.now();
  STATE.toolCards[id] = { el: card, start: start };
  const tick = setInterval(() => {
    if (!STATE.toolCards[id]) return clearInterval(tick);
    const m = card.querySelector('.card-meta');
    if (m) m.textContent = fmtElapsed((Date.now() - start) / 1000);
  }, 200);
}
function finishToolCard(id, preview, err) {
  const info = STATE.toolCards[id];
  if (!info) return;
  const card = info.el;
  const dot = card.querySelector('.dot');
  if (dot) dot.className = 'dot ' + (err ? 'error' : 'done');
  const m = card.querySelector('.card-meta');
  if (m) m.textContent = fmtElapsed((Date.now() - info.start) / 1000);
  const rb = card.querySelector('.result-block');
  rb.style.display = 'block';
  card.querySelector('pre.result').textContent = preview || '(无输出)';
  delete STATE.toolCards[id];
  scrollBottom();
}

function addPlanCard(title, steps) {
  const card = document.createElement('div');
  card.className = 'card plan';
  let html = '';
  for (const s of (steps || [])) {
    const action = esc(s.action || '');
    const why = s.why ? '<span class="step-why">' + esc(s.why) + '</span>' : '';
    const tool = s.tool ? '<span class="step-tool">' + esc(s.tool) + '</span>' : '';
    html += '<li><div class="step-content">' + action + tool + why + '</div></li>';
  }
  card.innerHTML =
    '<div class="card-head">' +
      '<span class="card-title">' + esc(title || '计划') + '</span>' +
    '</div>' +
    '<div class="card-body"><ol class="plan-steps">' + html + '</ol></div>';
  getReplyBlock().appendChild(card);
  scrollBottom();
}

function addRichBlocks(blocks) {
  if (!Array.isArray(blocks)) return;
  const block = getReplyBlock();
  for (const b of blocks) {
    const t = b.type || 'text';
    if (t === 'list' || t === 'numbered') {
      const tag = (t === 'numbered') ? 'ol' : 'ul';
      const wrap = document.createElement(tag);
      wrap.className = 'rich-list';
      let html = '';
      (b.items || []).forEach((i, idx) => {
        const prefix = (t === 'numbered') ? (idx + 1) + '. ' : '';
        html += '<li>' + prefix + esc(i) + '</li>';
      });
      wrap.innerHTML = html;
      block.appendChild(wrap);
      continue;
    }
    const el = document.createElement('div');
    el.className = 'rich-block';
    if (t === 'title' || t === 'subtitle') {
      el.className = 'rich-title';
      if (t === 'subtitle') el.style.fontSize = '13.5px';
      el.textContent = b.text || '';
    } else if (t === 'text') {
      el.className = 'rich-text';
      el.textContent = b.text || '';
    } else if (t === 'success' || t === 'warn' || t === 'error') {
      const icon = { success: '✓', warn: '!', error: '✗' }[t];
      el.className = 'rich-badge ' + t;
      el.textContent = icon + '  ' + (b.text || '');
    } else if (t === 'note' || t === 'quote') {
      el.className = 'rich-note';
      el.textContent = b.text || '';
    } else if (t === 'code') {
      el.className = 'rich-code';
      el.textContent = b.text || '';
    } else if (t === 'hr') {
      el.className = 'rich-hr';
    } else if (t === 'kv') {
      const pairs = b.pairs || {};
      let html = '';
      for (const k in pairs) {
        html += '<span class="k">' + esc(k) + '</span>' +
                '<span class="v">' + esc(pairs[k]) + '</span>';
      }
      el.className = 'rich-kv';
      el.innerHTML = html;
    } else if (t === 'spacer') {
      el.style.height = '6px';
    } else {
      el.className = 'rich-text';
      el.textContent = b.text || '';
    }
    block.appendChild(el);
  }
  scrollBottom();
}

function handleEvent(event, data) {
  switch (event) {
    case 'step':
      removeAllStatus();
      addStepDivider(data.n);
      STATE.agentTextEl = null;
      STATE.agentText = '';
      break;
    case 'thinking':
      removeAllStatus();
      addStatusLine(data.text || '思考中...');
      break;
    case 'thinking_done':
    case 'reasoning':
      removeAllStatus();
      break;
    case 'content':
      removeAllStatus();
      if (!STATE.agentTextEl) {
        STATE.agentTextEl = document.createElement('div');
        STATE.agentTextEl.className = 'content rich-text';
        getReplyBlock().appendChild(STATE.agentTextEl);
      }
      STATE.agentText += data.text || '';
      STATE.agentTextEl.textContent = STATE.agentText;
      scrollBottom();
      break;
    case 'tool_call':
      removeAllStatus();
      STATE.agentTextEl = null;
      STATE.agentText = '';
      if (data.name === 'styled_output') {
        addRichBlocks((data.args || {}).blocks || []);
      } else if (data.name === 'emit_plan') {
        const a = data.args || {};
        addPlanCard(a.title || '计划', a.steps || []);
      } else {
        addToolCard(data.id, data.name, data.args);
      }
      break;
    case 'tool_result':
      finishToolCard(data.id, data.preview,
        (data.preview || '').startsWith('[错误]') ||
        (data.preview || '').startsWith('[!!]'));
      break;
    case 'usage': addUsageLine(data); break;
    case 'note': addNoteLine(data.text); break;
    case 'error': removeAllStatus(); addErrorLine(data.error); break;
    case 'budget':
      addNoteLine('预算 ' + (data.level === 'over' ? '超支' : '警告') +
                  ' · $' + (data.spent || 0).toFixed(4) + ' / $' + data.limit,
                  data.level === 'over' ? 'error' : 'warn');
      break;
    case 'steer': addNoteLine('>> ' + data.text, 'warn'); break;
    case 'ask_user': removeAllStatus(); addAskCard(data); break;
    case 'compact': addNoteLine('上下文已压缩'); break;
    case 'final':
      removeAllStatus();
      if (STATE.agentTextEl && STATE.agentText) {
        STATE.agentTextEl.innerHTML = window.renderMarkdown
          ? window.renderMarkdown(STATE.agentText)
          : esc(STATE.agentText);
      } else if (!STATE.agentTextEl && data.content) {
        const el = document.createElement('div');
        el.className = 'content rich-text';
        el.innerHTML = window.renderMarkdown
          ? window.renderMarkdown(data.content)
          : esc(data.content);
        getReplyBlock().appendChild(el);
      }
      STATE.agentTextEl = null;
      STATE.agentText = '';
      STATE.replyBlock = null;
      break;
    case 'end':
      removeAllStatus();
      // [2026-10-01 fix] agent 内部也会发 end（不带 turn_id），那只是
      // agent 层收尾，不能据此停掉轮询——否则 routes_chat 的 final
      // 还没到，轮询就先断了，回复会丢。只有带 turn_id 的终局 end 才清。
      if ((data || {}).turn_id) STATE.turnId = null;
      $('send').disabled = false;
      hideStop();
      STATE.replyBlock = null;
      break;
  }
}


/* ── ask_user 提问卡片 ──────────────────────────────
   agent 提问时在消息流里插一张卡：选项可点、也能自由输入，带倒计时。
   提交走 /v1/chat/answer，后端 resolve_choice 能同时认「选项原文」和「序号」。 */
function addAskCard(data) {
  const d = data || {};
  const opts = Array.isArray(d.options) ? d.options : [];
  const allow = d.allow_input !== false;
  const secs = parseInt(d.timeout, 10) || 180;

  const card = document.createElement('div');
  card.className = 'ask-card';

  const q = document.createElement('div');
  q.className = 'ask-q';
  q.textContent = d.question || '（XLLY 想确认一件事）';
  card.appendChild(q);

  let done = false;

  if (opts.length) {
    const box = document.createElement('div');
    box.className = 'ask-opts';
    opts.forEach((o, i) => {
      const b = document.createElement('button');
      b.className = 'ask-opt';
      const num = document.createElement('span');
      num.className = 'num';
      num.textContent = (i + 1) + '.';
      b.appendChild(num);
      b.appendChild(document.createTextNode(' ' + String(o)));
      b.onclick = () => finish(String(o));
      box.appendChild(b);
    });
    card.appendChild(box);
  }

  let inputEl = null;
  if (allow || !opts.length) {
    const row = document.createElement('div');
    row.className = 'ask-input-row';
    inputEl = document.createElement('input');
    inputEl.placeholder = opts.length ? '或自己打字回答…' : '输入回答…';
    inputEl.addEventListener('keydown', (e) => {
      if (e.key === 'Enter') { e.preventDefault(); finish(inputEl.value); }
    });
    const btn = document.createElement('button');
    btn.textContent = '回答';
    btn.onclick = () => finish(inputEl.value);
    row.appendChild(inputEl);
    row.appendChild(btn);
    card.appendChild(row);
  }

  const foot = document.createElement('div');
  foot.className = 'ask-foot';
  const tip = document.createElement('span');
  tip.textContent = '等待你的回答';
  const clock = document.createElement('span');
  foot.appendChild(tip);
  foot.appendChild(clock);
  card.appendChild(foot);

  const chosen = document.createElement('div');
  chosen.className = 'ask-chosen';
  card.appendChild(chosen);

  let left = secs;
  let timer = null;
  const tick = () => {
    if (done) return;
    clock.textContent = left > 0 ? left + 's 后按默认继续' : '已超时，agent 自行继续';
    left -= 1;
    if (left < -1) clearInterval(timer);
  };
  tick();
  timer = setInterval(tick, 1000);

  async function finish(text) {
    if (done) return;
    const t = String(text || '').trim();
    if (!t) return;
    done = true;
    clearInterval(timer);
    card.classList.add('done');
    card.querySelectorAll('button').forEach((b) => { b.disabled = true; });
    if (inputEl) inputEl.disabled = true;
    tip.textContent = '已提交';
    clock.textContent = '';
    chosen.textContent = '已回答：' + t;
    scrollBottom();
    try {
      const r = await apiPost('/v1/chat/answer', {
        text: t, turn_id: d.turn_id || STATE.turnId || '',
      });
      if (r && r.error) chosen.textContent = '提交失败：' + r.error;
    } catch (e) {
      chosen.textContent = '提交失败：' + (e.message || e);
    }
  }

  const m = $('messages');
  if (m) { m.appendChild(card); scrollBottom(); }
  if (inputEl) { try { inputEl.focus({ preventScroll: true }); } catch (_) {} }
  return card;
}

/* 刷新页面后把还没答的问题找回来（后端留着 pending 状态）*/
async function resumePendingAsk() {
  try {
    const d = await apiGet('/v1/chat/ask');
    if (d && d.pending && d.pending.question) addAskCard(d.pending);
  } catch (e) { /* 没有提问或后端没起，忽略 */ }
}

/* 停止当前回合 */
function showStop() {
  const b = $('stop');
  if (b) b.style.display = 'flex';
}
function hideStop() {
  const b = $('stop');
  if (b) b.style.display = 'none';
}
async function interruptTurn() {
  if (!STATE.turnId) return;
  try {
    await apiPost('/v1/chat/interrupt', { turn_id: STATE.turnId });
    addNoteLine('已请求停止', 'warn');
  } catch (e) {
    addErrorLine('停止失败：' + (e.message || e));
  }
}

async function loadSessions() {
  const d = await apiGet('/v1/sessions');
  STATE.session = d.current || 'default';
  const el = $('sessions');
  el.innerHTML = '';
  for (const raw of d.sessions || []) {
    // /v1/sessions 返回的是 [{name, msgs}] 对象；老结构是纯字符串，两种都认。
    const s = (typeof raw === 'string') ? raw : ((raw && raw.name) || '');
    if (!s) continue;
    const title = (typeof raw === 'string') ? s : ((raw && (raw.title || raw.name)) || s);
    const msgs = (raw && typeof raw === 'object') ? raw.msgs : null;
    const item = document.createElement('div');
    item.className = 'session-item' + (s === STATE.session ? ' active' : '');
    item.innerHTML = '<span>' + esc(title) +
      (msgs === null ? '' :
        ' <span style="opacity:.5;font-size:11px">' + esc(msgs) + '条</span>') +
      '</span><span class="ren" title="重命名">改</span>' +
      '<span class="del" title="删除">×</span>';
    item.onclick = async (e) => {
      if (e.target.classList.contains('ren')) {
        e.stopPropagation();
        const nn = prompt('重命名会话：', s);
        if (!nn || nn.trim() === '' || nn === s) return;
        const r = await apiPost('/v1/sessions/rename', { old: s, new: nn.trim() });
        if (!r || r.ok === false || r.error) {
          addErrorLine('重命名失败：' +
            ((r && (r.error || r.detail)) || '会话不存在或重名'));
          return;
        }
        if (s === STATE.session) {
          STATE.session = nn.trim();
          $('chat-title').textContent = nn.trim();
        }
        loadSessions();
        return;
      }
      if (e.target.classList.contains('del')) {
        e.stopPropagation();
        if (!confirm('删除会话 ' + s + '？')) return;
        await apiPost('/v1/sessions/delete', {name: s});
        loadSessions();
        return;
      }
      if (s === STATE.session) return;
      // [2026-10-01 C方案] 本页有回合在跑时不许切走：切走会让「人在这屋、
      // 回合在那屋」，历史与输出错位，正是串会话的来源之一。
      if (STATE.turnId) {
        addNoteLine('当前回合还在运行，等它结束再切会话', 'warn');
        return;
      }
      const r = await apiPost('/v1/sessions/switch', {name: s});
      if (!r || r.ok === false || r.error) {
        addErrorLine('切换失败：' +
          ((r && (r.error || r.detail)) || '会话不存在或重名'));
        return;
      }
      // 以服务端返回为准，不在前端自造真相
      STATE.session = r.session || s;
      $('chat-title').textContent = STATE.session;
      loadSessions();
      loadHistory();
    };
    el.appendChild(item);
  }
  $('chat-title').textContent = STATE.session;
}

/* [2026-10-01 C方案·统一会话真相] 页面加载时接回活跃回合。
   之前前端从不查 /v1/turns/active：刷新后若后端还在跑一轮，页面既不显示
   也不接回，用户再发一条就变成「同一会话里两个回合并行写历史」，看起来
   就是串会话。这里做三件事：
   1) 以服务端 current 为准重新对齐会话（消除前端本地漂移）；
   2) 若有活跃回合，把界面切到该回合所属会话并接回轮询；
   3) 本页已有回合在跑就不重复挂（避免自我抢占）。 */
async function mountActiveTurn() {
  if (STATE.turnId) return false;          // 本页已有回合在跑，不动
  let active = [];
  try {
    const d = await apiGet('/v1/turns/active');
    active = (d && d.turns) || [];
  } catch (e) { return false; }
  if (!active.length) return false;

  const t = active[0];
  // 服务端是唯一真相：以它给的会话为准
  await loadSessions();
  if (t.session && t.session !== STATE.session) {
    try { await apiPost('/v1/sessions/switch', {name: t.session}); } catch (_) {}
    try { await loadSessions(); } catch (_) {}
  }
  await loadHistory();
  addNoteLine('已接回正在进行的回合（' + (t.session || '') + '）');
  STATE.turnId = t.id;
  $('send').disabled = true;
  showStop();
  try {
    await connectTurn(t.id);
  } finally {
    STATE.turnId = null;
    $('send').disabled = false;
  }
  try { await loadHistory(); } catch (_) {}
  return true;
}

async function loadHistory() {
  const d = await apiGet('/v1/sessions/' + STATE.session + '/history');
  $('messages').innerHTML = '';
  const msgs = (d.messages || []).filter(m => m.role !== 'system');
  if (!msgs.length) { showEmpty(); return; }
  for (const m of msgs) {
    if (m.role === 'user') {
      let text = m.content, images = [];
      if (Array.isArray(text)) {
        images = text.filter(b => b.type === 'image_url').map(b => b.image_url.url);
        text = text.filter(b => b.type === 'text').map(b => b.text).join('');
      }
      addUserMessage(text, images);
    } else if (m.role === 'assistant' && m.content) {
      const wrap = document.createElement('div');
      wrap.className = 'msg agent';
      wrap.innerHTML = '<div class="reply-block"></div>';
      $('messages').appendChild(wrap);
      const content = document.createElement('div');
      content.className = 'content rich-text';
      content.innerHTML = window.renderMarkdown
        ? window.renderMarkdown(m.content)
        : esc(m.content);
      wrap.querySelector('.reply-block').appendChild(content);
    }
  }
}

async function newSession() {
  const name = prompt('新会话名：', 'chat-' + Date.now().toString(36));
  if (!name) return;
  await apiPost('/v1/sessions/create', {name});
  STATE.session = name;
  loadSessions();
  $('messages').innerHTML = '';
  showEmpty();
}

async function sendMessage() {
  const input = $('input');
  const text = input.value.trim();
  const images = STATE.attachments.map(a => a.dataUrl);
  if (!text && !images.length) return;

  // [2026-10-04] 拼上模式前缀（/plan /team /goal）。
  // 显示和发送用同一份内容，避免「看到的」和「发出去的」不一致。
  const prefix = STATE.modes.length
    ? STATE.modes.map((m) => '/' + m).join(' ') + ' '
    : '';
  const payload = prefix + text;

  addUserMessage(payload, images);
  input.value = '';
  input.style.height = 'auto';
  STATE.attachments = [];
  renderAttachments();
  $('send').disabled = true;
  showStop();

  STATE.replyBlock = null;
  STATE.agentTextEl = null;
  STATE.agentText = '';
  addStatusLine('连接中...');

  try {
    const r = await apiPost('/v1/chat', {
      text: payload,
      session: STATE.session,
      images: images.map(u => ({data_url: u})),
    });
    if (r.error) {
      removeAllStatus(); addErrorLine(r.error);
      $('send').disabled = false; return;
    }
    STATE.turnId = r.turn_id;
    try {
      await connectTurn(r.turn_id);
    } finally {
      // [2026-09-28 fix] 无论正常结束、轮询失败还是提前返回，都必须解锁输入框。
      // 否则后端重启后前端收不到 end 事件，send 按钮会永久 disabled，界面无法输入。
      STATE.turnId = null;
      $('send').disabled = false;
    }
  } catch (e) {
    removeAllStatus(); addErrorLine(e.message || String(e));
    $('send').disabled = false;
  }
}

function connectTurn(turnId) {
  let since = 0, lastEvt = Date.now(), warned = false;
  return new Promise((resolve) => {
    const tick = async () => {
      if (!STATE.turnId) return resolve();
      if (!warned && Date.now() - lastEvt > 6000) {
        addNoteLine('等待中...'); warned = true;
      }
      try {
        const d = await apiGet('/v1/chat/poll/' + turnId + '?since=' + since);
        // [2026-09-28 fix] 后端重启后旧 turn 已不存在：poll 会返回
        // {error, done:true}（HTTP 200，不抛异常）。此时不能静默结束，
        // 要重新挂载会话并明确提示，否则对话会莫名停在半截。
        if (d.error && !((d.events || []).length)) {
          addErrorLine('连接已断开（后端可能已重启），正在重新挂载会话…');
          try { await loadSessions(); await loadHistory(); } catch (_) {}
          addNoteLine('会话已重新挂载，可以继续输入');
          return resolve();
        }
        if ((d.events || []).length > 0) {
          lastEvt = Date.now(); warned = false;
          for (const ev of d.events) handleEvent(ev.event, ev.data);
        }
        since = d.seq || since;
        if (d.done) return resolve();
      } catch (e) {
        // [2026-09-28 fix] 后端重启/断线时轮询会失败。提示用户，自动重新同步
        // 会话（挂载新后端上的历史），并交给外层 finally 解锁输入框。
        addErrorLine('连接中断（后端可能已重启），正在重新挂载会话…');
        try { await loadSessions(); await loadHistory(); } catch (_) {}
        addNoteLine('会话已重新挂载，可以继续输入');
        return resolve();
      }
      setTimeout(tick, 180);
    };
    tick();
  });
}

function renderAttachments() {
  const el = $('attachments');
  el.innerHTML = '';
  STATE.attachments.forEach((a, i) => {
    const div = document.createElement('div');
    div.className = 'attachment-item';
    div.innerHTML = '<img src="' + a.dataUrl + '"><button class="remove">×</button>';
    div.querySelector('.remove').onclick = () => {
      STATE.attachments.splice(i, 1);
      renderAttachments();
      updateSendBtn();
    };
    el.appendChild(div);
  });
}
function handleFileSelect(files) {
  for (const f of files) {
    if (!f.type.startsWith('image/')) continue;
    if (f.size > 8 * 1024 * 1024) { alert('图片超过 8MB'); continue; }
    const reader = new FileReader();
    reader.onload = (e) => {
      STATE.attachments.push({name: f.name, dataUrl: e.target.result});
      renderAttachments(); updateSendBtn();
    };
    reader.readAsDataURL(f);
  }
}
function updateSendBtn() {
  const hasText = $('input').value.trim().length > 0;
  const hasImg = STATE.attachments.length > 0;
  $('send').disabled = !(hasText || hasImg);
}

async function loadSettings() {
  try {
    const [sys, cfg, presets, tools] = await Promise.all([
      apiGet('/v1/web/system'),
      apiGet('/v1/web/config'),
      apiGet('/v1/web/presets'),
      apiGet('/v1/web/tools/status'),
    ]);
    STATE.config = cfg;
    STATE.presets = presets.presets || [];
    $('stat-model').textContent = sys.model || '-';
    $('stat-preset').textContent = sys.preset || '-';
    $('stat-tools').textContent = sys.tools_active + '/' + sys.tools_total;
    $('chat-subtitle').textContent = sys.model + ' · ' + (sys.provider_label || sys.provider);
    $('s-provider').textContent = cfg.provider || '-';
    $('s-model').value = (cfg.openai || {}).model || '';
    $('s-vision').value = (cfg.openai || {}).vision_model || '';
    $('s-base-url').value = (cfg.openai || {}).base_url || '';
    const mp = cfg.model_params || {};
    $('p-temp').value = mp.temperature || 0.3;
    $('p-max-tokens').value = mp.max_tokens || 4096;
    $('p-top-p').value = mp.top_p || 1.0;
    $('p-ctx').value = mp.max_context_chars || 60000;
    $('p-steps').value = (cfg.agent || {}).max_steps || 60;
    const pEl = $('preset-list');
    pEl.innerHTML = '';
    for (const p of STATE.presets) {
      const btn = document.createElement('button');
      btn.className = 'preset-btn' + (p.name === sys.preset ? ' active' : '');
      btn.innerHTML = '<span class="preset-label">' + esc(p.label) + '</span>' +
        '<span class="preset-desc">' + esc(p.desc) + '</span>';
      btn.onclick = async () => {
        try { await apiPost('/v1/web/presets/apply', {name: p.name}); loadSettings(); }
        catch (e) { alert('失败：' + e.message); }
      };
      pEl.appendChild(btn);
    }
    $('s-tools-active').textContent = tools.active + ' / ' + tools.count;
    const tEl = $('tools-list');
    tEl.innerHTML = '';
    for (const t of tools.tools) {
      const div = document.createElement('div');
      let cls = 'tool-item';
      if (t.core) cls += ' core';
      if (t.unlocked) cls += ' unlocked';
      if (t.active) cls += ' active';
      div.className = cls;
      div.innerHTML = '<span class="dot"></span><span>' + esc(t.name) + '</span>';
      tEl.appendChild(div);
    }
  } catch (e) { console.warn(e); }
}

async function saveConfig() {
  const updates = {
    'openai.model': $('s-model').value.trim(),
    'openai.vision_model': $('s-vision').value.trim(),
    'openai.base_url': $('s-base-url').value.trim(),
    'model_params.temperature': $('p-temp').value,
    'model_params.max_tokens': $('p-max-tokens').value,
    'model_params.top_p': $('p-top-p').value,
    'model_params.max_context_chars': $('p-ctx').value,
    'agent.max_steps': $('p-steps').value,
  };
  try { await apiPost('/v1/web/config/set', {updates}); loadSettings(); }
  catch (e) { alert('保存失败：' + e.message); }
}

function initTheme() {
  const saved = localStorage.getItem('xlly-theme') || 'auto';
  document.documentElement.setAttribute('data-theme', saved);
}
function cycleTheme() {
  const cur = localStorage.getItem('xlly-theme') || 'auto';
  const next = cur === 'auto' ? 'light' : (cur === 'light' ? 'dark' : 'auto');
  localStorage.setItem('xlly-theme', next);
  document.documentElement.setAttribute('data-theme', next);
}

async function refreshStatus() {
  try {
    const d = await apiGet('/v1/status');
    document.title = 'XLLY · ' + (d.model || '');
  } catch (e) {}
}

// ── 断线自动重连（后端重启后无需手动刷新页面）──────────────
// [2026-09-28] 之前只有"发消息后的轮询"会检测断线；页面空闲时若后端重启，
// 前端毫不知情，用户一操作就报网络错误、且不会自动恢复。
// 现在加一个独立的健康探测循环：一旦探测到"断开 -> 恢复"，自动重挂载会话。
function showOfflineBanner(text) {
  const el = $('offline-banner');
  if (!el) return;
  if (text) $('offline-text').textContent = text;
  el.style.display = 'flex';
}
function hideOfflineBanner() {
  const el = $('offline-banner');
  if (el) el.style.display = 'none';
}

async function healthCheck() {
  let ok = false;
  try {
    const r = await fetch('/health', {cache: 'no-store'});
    ok = r.ok;
  } catch (e) {
    ok = false;
  }

  if (!ok) {
    if (STATE.connected) {
      STATE.connected = false;
      showOfflineBanner('后端连接已断开，正在自动重连…');
    }
    return;
  }

  // 服务已恢复
  if (!STATE.connected) {
    STATE.connected = true;
    showOfflineBanner('连接已恢复，正在重新挂载会话…');
    // 只在空闲时重挂载，避免打断正在进行的对话
    if (!STATE.turnId) {
      try { await loadSessions(); await loadHistory(); } catch (_) {}
    }
    setTimeout(hideOfflineBanner, 1200);
  }
}

function startHealthWatch() {
  healthCheck();
  setInterval(healthCheck, 5000);
}

function bindEvents() {
  $('send').onclick = sendMessage;
  $('stop').onclick = interruptTurn;
  $('input').addEventListener('input', () => {
    $('input').style.height = 'auto';
    $('input').style.height = Math.min($('input').scrollHeight, 160) + 'px';
    updateSendBtn();
  });
  $('input').addEventListener('keydown', (e) => {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault();
      if (!$('send').disabled) sendMessage();
    }
  });
  $('attach-btn').onclick = () => $('file-input').click();
  $('file-input').onchange = (e) => {
    handleFileSelect(e.target.files);
    e.target.value = '';
  };
  $('new-chat').onclick = newSession;
  $('sidebar-toggle').onclick = () => {
    $('sidebar').classList.add('open');
    $('sidebar-scrim').classList.add('show');
  };
  $('sidebar-close').onclick = () => {
    $('sidebar').classList.remove('open');
    $('sidebar-scrim').classList.remove('show');
  };
  $('sidebar-scrim').onclick = () => {
    $('sidebar').classList.remove('open');
    $('sidebar-scrim').classList.remove('show');
  };
  $('theme-toggle').onclick = cycleTheme;
  $('settings-toggle').onclick = () => {
    $('settings-panel').classList.add('open');
    $('settings-scrim').classList.add('show');
    loadSettings();
  };
  $('settings-close').onclick = () => {
    $('settings-panel').classList.remove('open');
    $('settings-scrim').classList.remove('show');
  };
  $('settings-scrim').onclick = () => {
    $('settings-panel').classList.remove('open');
    $('settings-scrim').classList.remove('show');
  };
  $('unlock-all-btn').onclick = async () => {
    await apiPost('/v1/web/tools/unlock_all', {});
    loadSettings();
  };
  $('lock-all-btn').onclick = async () => {
    await apiPost('/v1/web/tools/lock_all', {});
    loadSettings();
  };
  $('config-save-btn').onclick = saveConfig;
  $('config-reload-btn').onclick = async () => {
    await apiPost('/v1/web/config/reload', {});
    loadSettings();
  };
}

(async function init() {
  initTheme();
  bindEvents();
  bindModeChips();   // [2026-10-04] 绑定三模式开关（Plan/Team/Goal），漏了这行按钮就是死的
  resumePendingAsk();
  // [2026-09-28] 首次加载失败不阻断：进入离线态，交给 healthCheck 自动重连。
  try {
    await loadSessions();
    await loadHistory();
    await mountActiveTurn();   // [2026-10-01 C方案] 刷新后接回活跃回合
  } catch (e) {
    STATE.connected = false;
    showOfflineBanner('无法连接后端，正在自动重连…');
  }
  try { await refreshStatus(); } catch (e) {}
  setInterval(refreshStatus, 30000);
  startHealthWatch();   // [2026-09-28] 断线自动重连
})();
