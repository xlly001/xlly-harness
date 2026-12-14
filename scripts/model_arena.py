#!/usr/bin/env python3
"""模型测评台：并发问多个模型，并排比回答、延迟、用量。

用法：
    python3 scripts/model_arena.py            # 默认 8930 端口
    python3 scripts/model_arena.py --port 8940
然后浏览器打开 http://127.0.0.1:<port>/

设计取舍：
  · 只用 stdlib（http.server + urllib + tomllib），不引 flask —— Termux 上少一个
    装不上的依赖，就少一次「跑不起来」。
  · API key 只在后端读取、只用于出站请求，**绝不回传到前端页面**。
  · 每个模型独立线程、独立超时：一个厂商挂了不影响其他几个出结果。
  · 成本不硬编码单价（各家随时调价），只给 token 用量与 token/秒，
    真要算钱用 xlly 的 token_viz。
"""
import argparse
import concurrent.futures as cf
import json
import logging
import os
import ssl
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

try:
    import tomllib
except ImportError:                                    # pragma: no cover
    tomllib = None

log = logging.getLogger("model_arena")

HOME = os.path.expanduser("~")
CONF_PATH = os.path.join(HOME, ".xlly_harness", "config.toml")
SEC_PATH = os.path.join(HOME, ".xlly_harness", "secrets.toml")

# 读不到 xlly catalog 时的兜底清单
FALLBACK_MODELS = {
    "deepseek": ["deepseek-flash", "deepseek-v4-pro"],
}

_CTX = ssl.create_default_context()
_CTX.check_hostname = False
_CTX.verify_mode = ssl.CERT_NONE


# ── 配置读取 ────────────────────────────────────────────────


def _toml(path):
    if not (tomllib and os.path.isfile(path)):
        return {}
    try:
        with open(path, "rb") as f:
            return tomllib.load(f)
    except Exception as e:
        log.warning("读 %s 失败：%s", path, e)
        return {}


def _models_of(provider):
    """优先问 xlly 的模型目录，拿不到就用兜底。"""
    try:
        import sys
        sys.path.insert(0, os.path.dirname(os.path.dirname(
            os.path.abspath(__file__))))
        from xlly_harness import models_catalog as mc
        got = [e.id if hasattr(e, "id") else str(e)
               for e in (mc.builtin_models(provider) or [])]
        if got:
            return got
    except Exception as e:
        log.info("读 xlly 模型目录失败（用兜底清单）：%s", str(e)[:80])
    return FALLBACK_MODELS.get(provider, [])


def load_targets():
    """汇总「有 key 且知道 base_url」的厂商模型，key 只留在后端。"""
    cfg, sec = _toml(CONF_PATH), _toml(SEC_PATH)
    providers = cfg.get("providers") or {}
    sec_providers = (sec.get("providers") or {})
    default_key = ((sec.get("openai") or {}).get("api_key") or "").strip()
    default_base = ((cfg.get("openai") or {}).get("base_url") or "").strip()

    targets = []
    for name, p in providers.items():
        base = (p.get("base_url") or default_base or "").strip()
        if not base:
            continue
        own = ((sec_providers.get(name) or {}).get("api_key") or "").strip()
        if not own:
            # 没有自己的 key：只有端点就是默认那个（同一家）才允许复用默认 key，
            # 否则会把 A 家的 key 发到 B 家的接口上，必然 401。
            if base.rstrip("/") != (default_base or "").rstrip("/"):
                log.info("跳过 %s：没配 api_key 且端点不同，不能复用默认 key", name)
                continue
            own = default_key
        if not (own and base):
            continue
        for mid in _models_of(name):
            targets.append({"provider": name, "label": name,
                            "base_url": base, "model": mid})
    return targets


def _key_for(provider):
    """出站请求时才现取 key。"""
    cfg, sec = _toml(CONF_PATH), _toml(SEC_PATH)
    k = ((sec.get("providers") or {}).get(provider) or {}).get("api_key") or ""
    return (k or "").strip() or \
        ((sec.get("openai") or {}).get("api_key") or "").strip()


# ── 调模型 ──────────────────────────────────────────────────


def call_model(provider, base_url, model, prompt, max_tokens=1024,
               temperature=0.7, timeout=120, system=""):
    """问一个模型。返回统一结构，失败也返回结构（带 error）。"""
    key = _key_for(provider)
    if not key:
        return {"model": model, "provider": provider, "ok": False,
                "error": "该厂商没配 api_key"}

    msgs = []
    if system:
        msgs.append({"role": "system", "content": system})
    msgs.append({"role": "user", "content": prompt})

    body = json.dumps({
        "model": model,
        "messages": msgs,
        "max_tokens": int(max_tokens),
        "temperature": float(temperature),
        "stream": False,
    }).encode("utf-8")

    req = urllib.request.Request(
        base_url.rstrip("/") + "/chat/completions", data=body,
        headers={"Authorization": "Bearer " + key,
                 "Content-Type": "application/json"})

    t0 = time.time()
    try:
        with urllib.request.urlopen(req, timeout=timeout, context=_CTX) as r:
            raw = json.loads(r.read().decode("utf-8", "ignore"))
    except urllib.error.HTTPError as e:
        detail = ""
        try:
            detail = e.read().decode("utf-8", "ignore")[:300]
        except Exception:
            pass
        return {"model": model, "provider": provider, "ok": False,
                "ms": int((time.time() - t0) * 1000),
                "error": "HTTP %s %s" % (e.code, detail)}
    except Exception as e:
        return {"model": model, "provider": provider, "ok": False,
                "ms": int((time.time() - t0) * 1000),
                "error": "%s: %s" % (type(e).__name__, str(e)[:160])}

    ms = int((time.time() - t0) * 1000)
    try:
        content = (raw.get("choices") or [{}])[0].get("message", {}).get("content") or ""
    except Exception:
        content = ""
    usage = raw.get("usage") or {}
    comp = int(usage.get("completion_tokens") or 0)
    tps = round(comp / (ms / 1000.0), 1) if ms > 0 and comp else 0
    return {
        "model": model, "provider": provider, "ok": True,
        "content": content, "ms": ms,
        "prompt_tokens": int(usage.get("prompt_tokens") or 0),
        "completion_tokens": comp,
        "total_tokens": int(usage.get("total_tokens") or 0),
        "tps": tps,
        "finish": (raw.get("choices") or [{}])[0].get("finish_reason") or "",
    }


def run_batch(req_body):
    """按请求跑一批模型，返回结果列表（顺序与传入一致）。"""
    prompt = str(req_body.get("prompt") or "").strip()
    if not prompt:
        return {"ok": False, "error": "prompt 不能为空"}
    picked = req_body.get("targets") or []
    if not picked:
        return {"ok": False, "error": "至少要选一个模型"}

    max_tokens = int(req_body.get("max_tokens") or 1024)
    temperature = float(req_body.get("temperature") or 0.7)
    timeout = int(req_body.get("timeout") or 120)
    system = str(req_body.get("system") or "")
    workers = max(1, min(int(req_body.get("concurrency") or 4), 8))

    jobs = []
    for t in picked:
        jobs.append((str(t.get("provider") or ""), str(t.get("base_url") or ""),
                     str(t.get("model") or "")))

    results = [None] * len(jobs)
    t0 = time.time()
    with cf.ThreadPoolExecutor(max_workers=workers) as pool:
        futs = {}
        for i, (prov, base, mid) in enumerate(jobs):
            futs[pool.submit(call_model, prov, base, mid, prompt,
                             max_tokens, temperature, timeout, system)] = i
        for fut in cf.as_completed(futs):
            i = futs[fut]
            try:
                results[i] = fut.result()
            except Exception as e:
                results[i] = {"model": jobs[i][2], "provider": jobs[i][0],
                              "ok": False, "error": "%s: %s"
                              % (type(e).__name__, e)}
    return {"ok": True, "elapsed_ms": int((time.time() - t0) * 1000),
            "results": results}


# ── 页面 ────────────────────────────────────────────────────

PAGE = r"""<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>模型测评台</title>
<style>
:root{color-scheme:dark}
*{box-sizing:border-box}
body{margin:0;padding:14px 12px 60px;background:#0b1220;color:#e6edf6;
 font:15px/1.6 -apple-system,'PingFang SC','Microsoft YaHei',sans-serif}
h1{font-size:19px;margin:0 0 2px}
.sub{color:#7d8ba1;font-size:12px;margin-bottom:14px}
label{display:block;font-size:13px;color:#9fb0c7;margin:12px 0 4px}
textarea,input,select{width:100%;background:#131c2e;color:#e6edf6;
 border:1px solid #22304a;border-radius:10px;padding:10px;font-size:14px;
 font-family:inherit}
textarea{min-height:96px;resize:vertical}
.row{display:flex;gap:8px;flex-wrap:wrap}
.row>div{flex:1;min-width:96px}
button{background:#1d6fe0;color:#fff;border:0;border-radius:10px;
 padding:11px 16px;font-size:15px;font-weight:600;margin-top:14px;width:100%}
button:disabled{background:#2a3a55;color:#7d8ba1}
button.ghost{background:#16233a;color:#9fb0c7;font-weight:500}
.models{display:grid;grid-template-columns:1fr 1fr;gap:6px;margin-top:6px}
.chip{display:flex;align-items:center;gap:6px;background:#131c2e;
 border:1px solid #22304a;border-radius:9px;padding:8px 10px;font-size:13px}
.chip input{width:auto;margin:0}
.card{background:#131c2e;border:1px solid #1f2b42;border-radius:12px;
 padding:12px;margin-top:12px}
.card h3{margin:0 0 6px;font-size:15px;display:flex;justify-content:space-between;
 align-items:center;gap:8px}
.tag{font-size:11px;padding:2px 7px;border-radius:999px;font-weight:600}
.ok{background:#14361f;color:#5ddc8a}
.bad{background:#3a1a1a;color:#ff8a8a}
.metrics{display:flex;gap:10px;flex-wrap:wrap;color:#8fa3bd;font-size:12px;
 margin-bottom:8px}
.body{white-space:pre-wrap;word-break:break-word;font-size:14px;
 max-height:340px;overflow:auto;background:#0e1626;border-radius:9px;
 padding:10px;border:1px solid #1b2740}
.stars{margin-top:8px;font-size:20px;letter-spacing:3px;color:#3d4d66;
 cursor:pointer;user-select:none}
.stars b{color:#ffc857}
.note{width:100%;margin-top:6px;font-size:13px}
.hint{color:#7d8ba1;font-size:12px;margin-top:10px}
.warn{background:#2a1f14;border:1px solid #4a3418;color:#e0b884;
 padding:10px 12px;border-radius:10px;font-size:13px;margin-top:12px}
</style></head><body>
<h1>模型测评台</h1>
<div class="sub">并发跑同一道题，比回答、比延迟、比用量。key 不出后端。</div>

<label>提示词</label>
<textarea id="prompt">用三句话解释什么是稀疏矩阵，并给一个实际用途。</textarea>

<label>系统提示（可选）</label>
<input id="system" placeholder="留空则不加 system 消息">

<div class="row">
  <div><label>max_tokens</label><input id="maxTokens" type="number" value="1024"></div>
  <div><label>temperature</label><input id="temp" type="number" step="0.1" value="0.7"></div>
  <div><label>超时（秒）</label><input id="timeout" type="number" value="120"></div>
  <div><label>并发</label><input id="conc" type="number" value="4"></div>
</div>

<label>参赛模型</label>
<div class="models" id="models">加载中…</div>

<button id="go">开始测评</button>
<button id="export" class="ghost">导出 JSON 报告</button>
<div class="hint" id="status"></div>
<div id="out"></div>

<script>
let TARGETS = [], RESULTS = [];
const $ = (id) => document.getElementById(id);

function esc(s){ const d=document.createElement('div'); d.textContent=s==null?'':s; return d.innerHTML; }

async function loadModels(){
  const r = await fetch('/api/models'); const j = await r.json();
  TARGETS = j.targets || [];
  const box = $('models');
  if(!TARGETS.length){ box.innerHTML = '<div class="hint">没有可用的模型（config/secrets 里要先配好 api_key）</div>'; return; }
  box.innerHTML = TARGETS.map((t,i)=>`
    <label class="chip"><input type="checkbox" ${i<3?'checked':''} data-i="${i}">
    ${esc(t.model)}<span style="color:#5b6a80;font-size:11px">${esc(t.provider)}</span></label>`).join('');
}

function stars(n, i){
  return `<div class="stars" data-card="${i}">` +
    [1,2,3,4,5].map(v=> v<=n ? '<b>★</b>' : '★').join('') + '</div>';
}

function card(r, i){
  const head = `<h3><span>${esc(r.model)} <span style="color:#5b6a80;font-size:12px">${esc(r.provider||'')}</span></span>
    <span class="tag ${r.ok?'ok':'bad'}">${r.ok?'OK':'失败'}</span></h3>`;
  if(!r.ok) return `<div class="card">${head}<div class="body">${esc(r.error)}</div></div>`;
  const m = `<div class="metrics"><span>延迟 ${r.ms} ms</span>
    <span>输入 ${r.prompt_tokens}</span><span>输出 ${r.completion_tokens}</span>
    <span>合计 ${r.total_tokens} tok</span><span>${r.tps} tok/s</span>
    <span>${esc(r.finish||'')}</span></div>`;
  return `<div class="card">${head}${m}
    <div class="body">${esc(r.content)}</div>
    ${stars(0,i)}
    <input class="note" placeholder="备注（可选）" data-note="${i}"></div>`;
}

async function go(){
  const picked = [...document.querySelectorAll('#models input:checked')]
    .map(c => TARGETS[+c.dataset.i]).filter(Boolean);
  if(!picked.length){ $('status').textContent = '至少选一个模型。'; return; }
  $('go').disabled = true; $('status').textContent = `正在跑 ${picked.length} 个模型…`;
  $('out').innerHTML = '';
  try{
    const r = await fetch('/api/run', {method:'POST',
      headers:{'Content-Type':'application/json'},
      body: JSON.stringify({
        prompt: $('prompt').value, system: $('system').value,
        targets: picked,
        max_tokens: +$('maxTokens').value, temperature: +$('temp').value,
        timeout: +$('timeout').value, concurrency: +$('conc').value })});
    const j = await r.json();
    if(!j.ok){ $('status').textContent = '出错：' + (j.error||'未知'); return; }
    RESULTS = j.results || [];
    $('out').innerHTML = RESULTS.map(card).join('');
    $('status').textContent = `全部返回，总耗时 ${j.elapsed_ms} ms`;
    bindStars();
  }catch(e){ $('status').textContent = '请求失败：' + e; }
  finally{ $('go').disabled = false; }
}

function bindStars(){
  document.querySelectorAll('.stars').forEach(el=>{
    el.onclick = (ev)=>{
      const rect = el.getBoundingClientRect();
      const v = Math.min(5, Math.max(1, Math.ceil((ev.clientX-rect.left)/(rect.width/5))));
      const i = +el.dataset.card;
      RESULTS[i].score = v;
      const html = [1,2,3,4,5].map(x=> x<=v ? '<b>★</b>' : '★').join('');
      el.innerHTML = html;
    };
  });
  document.querySelectorAll('.note').forEach(el=>{
    el.oninput = ()=>{ RESULTS[+el.dataset.note].note = el.value; };
  });
}

function exportJSON(){
  if(!RESULTS.length){ $('status').textContent = '先跑一轮再导出。'; return; }
  const payload = {prompt: $('prompt').value, system: $('system').value,
    max_tokens: +$('maxTokens').value, temperature: +$('temp').value,
    generated: new Date().toISOString(), results: RESULTS};
  const blob = new Blob([JSON.stringify(payload, null, 2)], {type:'application/json'});
  const a = document.createElement('a');
  a.href = URL.createObjectURL(blob);
  a.download = 'model-arena-' + Date.now() + '.json';
  a.click();
}

$('go').onclick = go;
$('export').onclick = exportJSON;
loadModels();
</script></body></html>
"""


# ── HTTP 服务 ───────────────────────────────────────────────


class Handler(BaseHTTPRequestHandler):
    server_version = "ModelArena/1.0"

    def log_message(self, fmt, *args):
        log.info("%s - %s", self.address_string(), fmt % args)

    def _send(self, code, body, ctype="application/json; charset=utf-8"):
        if isinstance(body, (dict, list)):
            body = json.dumps(body, ensure_ascii=False)
        data = body.encode("utf-8") if isinstance(body, str) else body
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path in ("/", "/index.html"):
            self._send(200, PAGE, "text/html; charset=utf-8")
        elif self.path.startswith("/api/models"):
            self._send(200, {"ok": True, "targets": load_targets()})
        else:
            self._send(404, {"ok": False, "error": "not found"})

    def do_POST(self):
        if not self.path.startswith("/api/run"):
            self._send(404, {"ok": False, "error": "not found"})
            return
        try:
            n = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(n).decode("utf-8") or "{}")
        except Exception as e:
            self._send(400, {"ok": False, "error": "请求体解析失败：%s" % e})
            return
        try:
            self._send(200, run_batch(body))
        except Exception as e:
            log.exception("run_batch 炸了")
            self._send(500, {"ok": False, "error": "%s: %s"
                             % (type(e).__name__, e)})


def main():
    logging.basicConfig(level=logging.INFO,
                        format="%(asctime)s %(levelname)s %(message)s",
                        datefmt="%H:%M:%S")
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8930)
    ap.add_argument("--host", default="127.0.0.1")
    args = ap.parse_args()

    targets = load_targets()
    log.info("可用模型 %d 个：%s", len(targets),
             "、".join(t["model"] for t in targets) or "（无，先配 api_key）")
    srv = ThreadingHTTPServer((args.host, args.port), Handler)
    log.info("模型测评台已启动：http://%s:%d/", args.host, args.port)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        log.info("收到中断，收工")
    finally:
        srv.server_close()


if __name__ == "__main__":
    raise SystemExit(main())
