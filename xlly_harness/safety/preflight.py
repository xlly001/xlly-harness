"""工具调用前置探测钩子（preflight）。

设计目标
--------
把「调用前先探环境」「下断言前先现查」这两件靠模型自觉的事，
从"便签"改成"闸门"：命中规则时放行与否由本引擎算，不由模型选。

接入点
------
tools/registry.py 的 execute()，与 _permission_gate 同级。
execute() 是全部调用路径（主循环 / 子 agent / 专家团 / 定时任务 /
工作流 / MCP / 网页端）的唯一出口，闸门挂这里才关得严。

约定
----
check(name, args) -> None 放行；str 拒绝（该字符串直接作为工具结果回给模型）
observe(name, result)     执行后回填"成功证据"，供规则 B 判定

配置
----
data/preflight_rules.json，mtime 变化自动热加载。
文件缺失或损坏 -> fail-open（不拦任何工具）+ 告警，绝不让一个坏配置
变成新的故障点。
"""
from __future__ import annotations

import fnmatch
import json
import os
import re
import threading
import time
from ..quiet import note as _qnote

_LOCK = threading.RLock()
_EV_LOCK = threading.Lock()

_RULES = []
_GLOBAL = {"enabled": True, "fail_mode": "open"}
_RULES_MTIME = None
_RULES_LOADED = False

# 探测结果缓存: key -> (expire_ts, ok, detail)
_PROBE_CACHE = {}
# 成功证据: 工具名 -> 最近一次成功调用时间戳
_EVIDENCE = {}
# 拦截/放行日志（供 stats 查看，最多留 200 条）
_LOG = []
_LOG_LIMIT = 200

# 探测调用自身打标，防止规则自我递归
_BYPASS = threading.local()

_STATE = {"checks": 0, "denied": 0, "probed": 0, "errors": 0}


# ── 配置加载 ──────────────────────────────────────────────
def _data_dir():
    """规则目录：包内 xlly_harness/data 优先，其次 config.ROOT_DIR/data。

    [2026-10-03 fix] 首版只认 config.ROOT_DIR/data，实测 ROOT_DIR 指向的是
    L:\\xlly-portable 而不是包目录，结果规则文件永远读不到，钩子静默失效
    （压测里 A/B 两条真实规则全没生效，只有注入的假规则能被拦）。
    改成包内优先：规则随包分发，跟代码放一起最不容易丢。
    """
    here = os.path.dirname(os.path.abspath(__file__))        # .../xlly_harness/safety
    pkg_data = os.path.join(os.path.dirname(here), "data")    # .../xlly_harness/data
    if os.path.exists(os.path.join(pkg_data, "preflight_rules.json")):
        return pkg_data
    try:
        from .. import config
        root = getattr(config, "ROOT_DIR", None)
        if root:
            cand = os.path.join(root, "data")
            if os.path.exists(os.path.join(cand, "preflight_rules.json")):
                return cand
    except Exception as _e:
        _qnote(_e, "safety/preflight.py:76")
    return pkg_data


def rules_path():
    return os.path.join(_data_dir(), "preflight_rules.json")


def _load_rules(force=False):
    """按 mtime 热加载规则。任何异常都不抛出，退化为"无规则"。"""
    global _RULES, _RULES_MTIME, _RULES_LOADED, _GLOBAL
    p = rules_path()
    try:
        if not os.path.exists(p):
            if force or not _RULES_LOADED:
                _RULES = []
                _RULES_LOADED = True
            return
        mtime = os.path.getmtime(p)
        if not force and _RULES_LOADED and mtime == _RULES_MTIME:
            return
        with open(p, "r", encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, dict):
            raise ValueError("规则文件根节点必须是对象")
        _RULES = [r for r in (data.get("rules") or []) if isinstance(r, dict)]
        _GLOBAL = {
            "enabled": bool(data.get("enabled", True)),
            "fail_mode": str(data.get("fail_mode", "open")),
        }
        _RULES_MTIME = mtime
        _RULES_LOADED = True
    except Exception as e:
        _STATE["errors"] += 1
        print(f"[preflight] 规则加载失败，按 fail-open 放行：{e}")
        _RULES = []
        _RULES_LOADED = True


def reload():
    _load_rules(force=True)
    with _LOCK:
        _PROBE_CACHE.clear()
    return {"rules": len(_RULES), **_GLOBAL}


# ── 匹配 ──────────────────────────────────────────────────
def _flatten(args):
    try:
        return json.dumps(args, ensure_ascii=False)
    except Exception:
        return str(args)


def _match(rule, name, args):
    m = rule.get("match") or {}
    pats = m.get("tool") or []
    if not pats:
        return False
    if not any(fnmatch.fnmatch(name, p) for p in pats):
        return False
    # 探针工具自身不参与，避免自我递归
    probe = (rule.get("require") or {}).get("probe_tool")
    if probe and any(fnmatch.fnmatch(probe, p) for p in pats):
        if name == probe:
            return False
    excl = m.get("tool_exclude") or []
    if any(fnmatch.fnmatch(name, p) for p in excl):
        return False
    rx = m.get("args_regex") or []
    if rx:
        blob = _flatten(args)
        if not any(re.search(r, blob) for r in rx):
            return False
    return True


# ── 判定 ──────────────────────────────────────────────────
def _judge(rule, res):
    pw = (rule.get("require") or {}).get("pass_when") or {}
    typ = pw.get("type", "output_not_contains")
    s = str(res)
    if typ == "output_not_contains":
        return not any(v in s for v in (pw.get("values") or []))
    if typ == "output_contains":
        return any(v in s for v in (pw.get("values") or []))
    if typ == "exit_ok":
        try:
            from ..tools import registry
            return registry.result_ok(res)
        except Exception:
            return True
    if typ == "json_path":
        path = (pw.get("path") or "").split(".")
        cur = res
        try:
            for k in path:
                cur = cur[k] if k else cur
            return bool(cur)
        except Exception:
            return False
    return True


def _run_probe(probe, pargs, rule):
    from ..tools import registry
    _BYPASS.on = True
    try:
        res = registry.execute(probe, dict(pargs or {}), _trusted=False)
    except Exception as e:
        return False, f"[探测异常] {e}"
    finally:
        _BYPASS.on = False
    _STATE["probed"] += 1
    return _judge(rule, res), str(res)[:500].replace("\n", " | ")


def _fmt(tpl, tool, rule):
    if not tpl:
        return ""
    probe = (rule.get("require") or {}).get("probe_tool", "")
    return tpl.replace("{{tool}}", tool).replace("{{probe_tool}}", probe)


def _deny(rule, tool, probe_line, detail):
    of = rule.get("on_fail") or {}
    rid = rule.get("id", "?")
    msg = of.get("message") or f"规则 {rid} 拦截"
    hint = _fmt(of.get("hint") or "", tool, rule)
    lines = [
        f"[preflight][!!] {msg}",
        f"规则：{rid}",
        f"被拦工具：{tool}",
    ]
    if probe_line:
        lines.append(f"探测：{probe_line}")
    if hint:
        lines.append(f"下一步：{hint}")
    lines.append("这不是工具故障，别原样重试；按上面的下一步补探测或换做法。")
    out = "\n".join(lines)
    _record(rid, tool, "deny", detail or probe_line)
    _STATE["denied"] += 1
    return out


def _record(rid, tool, action, detail):
    with _LOCK:
        _LOG.append((time.time(), rid, tool, action, detail))
        del _LOG[:-_LOG_LIMIT]


def _apply_probe_rule(rule, name, args):
    req = rule.get("require") or {}
    probe = req.get("probe_tool")
    pargs = req.get("probe_args") or {}
    ttl = float(rule.get("cache_ttl_sec", 120))
    key = (rule.get("id"), probe,
           json.dumps(pargs, sort_keys=True, ensure_ascii=False))
    now = time.time()
    with _LOCK:
        hit = _PROBE_CACHE.get(key)
        if hit and hit[0] > now:
            if hit[1]:
                _record(rule.get("id"), name, "allow", "命中探测缓存")
                return None
            line = f"{probe} -> {hit[2]}（缓存）"
            return _deny(rule, name, line, hit[2])
    ok, detail = _run_probe(probe, pargs, rule)
    with _LOCK:
        _PROBE_CACHE[key] = (now + ttl, ok, detail)
    if ok:
        _record(rule.get("id"), name, "allow", f"探测通过：{probe}")
        return None
    return _deny(rule, name, f"{probe} -> {detail}", detail)


def _apply_evidence_rule(rule, name, args):
    req = rule.get("require") or {}
    win = float(req.get("window_sec", 180))
    pats = req.get("evidence_tools") or []
    now = time.time()
    with _EV_LOCK:
        for real, ts in list(_EVIDENCE.items()):
            if now - ts > win:
                continue
            if any(fnmatch.fnmatch(real, p) for p in pats):
                _record(rule.get("id"), name, "allow", f"证据：{real}")
                return None
    hint_tools = " / ".join(pats[:5])
    return _deny(rule, name,
                 f"本回合未调用过取证工具（{win:.0f}s 窗口内），需要：{hint_tools}",
                 "no-evidence")


# ── 对外接口 ──────────────────────────────────────────────
def check(name, args):
    """前置闸门。返回 None 放行；返回 str 拒绝。"""
    if getattr(_BYPASS, "on", False):
        return None
    _STATE["checks"] += 1
    _load_rules()
    with _LOCK:
        rules = list(_RULES)
        enabled = _GLOBAL.get("enabled", True)
    if not enabled or not rules:
        return None
    for rule in rules:
        if not rule.get("enabled", True):
            continue
        try:
            if not _match(rule, name, args):
                continue
            req = rule.get("require") or {}
            if req.get("probe_tool"):
                v = _apply_probe_rule(rule, name, args)
            elif req.get("evidence_within_turn"):
                v = _apply_evidence_rule(rule, name, args)
            else:
                continue
            if v is not None:
                return v
        except Exception as e:
            _STATE["errors"] += 1
            print(f"[preflight] 规则 {rule.get('id')} 执行异常，跳过：{e}")
            continue
    return None


def observe(name, result):
    """执行后回填成功证据。失败结果不计入。"""
    try:
        from ..tools import registry
        if not registry.result_ok(result):
            return
    except Exception as _e:
        _qnote(_e, "safety/preflight.py:311")
    with _EV_LOCK:
        _EVIDENCE[name] = time.time()


def stats():
    with _LOCK, _EV_LOCK:
        return {
            "rules": len(_RULES),
            "enabled": _GLOBAL.get("enabled", True),
            "fail_mode": _GLOBAL.get("fail_mode", "open"),
            **_STATE,
            "evidence": {k: round(time.time() - v, 1)
                         for k, v in _EVIDENCE.items()},
            "recent": _LOG[-10:],
        }


def clear_cache():
    with _LOCK:
        _PROBE_CACHE.clear()
    with _EV_LOCK:
        _EVIDENCE.clear()
