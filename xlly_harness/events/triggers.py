"""事件触发：两级过滤 + 冷却/优先级（Super-agent 对齐 P1a）。

过滤分两级（Super-agent 的 Fast Path / Slow Path）：
  · **一级（本模块）**：程序层快路径 —— 按规则的 `on` 建索引，只取可能命中的
    候选规则，再逐条 `match()`；同一事件不再「遍历全部规则」。
  · **二级（慢路径，P1b）**：模型语义判定，默认关，不在这里实现。

触发语义（缺省与旧版逐字一致）：
  · 顺序：`priority` 降序，同优先级保持规则原始顺序；
  · 去抖：规则可写 `cooldown`（秒，默认 0 = 不去抖）；
  · 规则列表走 `store.cached_list()`（文件没变就不重复读盘）。
"""
import os
import re
import time

from .bus import bus


def _get_path(d, path):
    cur = d
    for part in path.split("."):
        if isinstance(cur, dict) and part in cur:
            cur = cur[part]
        else:
            return None
    return cur


def _check_condition(value, cond):
    if not isinstance(cond, dict):
        return value == cond
    for op, target in cond.items():
        if op == "lt" and not (value is not None and value < target):
            return False
        if op == "le" and not (value is not None and value <= target):
            return False
        if op == "gt" and not (value is not None and value > target):
            return False
        if op == "ge" and not (value is not None and value >= target):
            return False
        if op == "eq" and value != target:
            return False
        if op == "ne" and value == target:
            return False
        if op == "contains":
            if not isinstance(value, str) or str(target) not in value:
                return False
        if op == "regex":
            if not isinstance(value, str) or not re.search(str(target), value):
                return False
    return True


def match(rule, event):
    on = rule.get("on", "*")
    if on != "*" and on != event.kind:
        if not (on.endswith(".*") and event.kind.startswith(on[:-2] + ".")):
            return False
    when = rule.get("when") or {}
    for path, cond in when.items():
        value = _get_path(event.data, path)
        if not _check_condition(value, cond):
            return False
    return True


def format_template(text, event):
    """展开规则参数里的 `{...}`：`{kind}` = 事件类型，`{a.b}` = event.data 路径。

    [2026-11-03 主动渠道] 以前只认 `{data 路径}`；而默认文案与大量规则用的是
    `{kind}`（如 notify 的 content 默认 "{kind}"），结果原样输出花括号。这里补上
    `{kind}`（也支持 `{source}`），其余行为不变：取不到就保留原文。
    """
    def repl(m):
        key = m.group(1)
        if key == "kind":
            return str(getattr(event, "kind", ""))
        if key == "source":
            return str(getattr(event, "source", ""))
        val = _get_path(event.data, key)
        return str(val) if val is not None else m.group(0)
    return re.sub(r"\{([\w.]+)\}", repl, text or "")


# ── 一级过滤：按 on 建索引 ─────────────────────────────────

def build_index(rules):
    """按 `on` 建候选索引，返回位置（不存规则引用，规则刷新后仍安全）。

    exact: kind -> [pos]；prefix: [(前缀, pos)]（`x.*`）；wild: [pos]（`*`）。
    """
    exact, prefix, wild = {}, [], []
    for pos, rule in enumerate(rules or []):
        if not isinstance(rule, dict):
            continue
        on = str(rule.get("on") or "*")
        if on == "*":
            wild.append(pos)
        elif on.endswith(".*"):
            prefix.append((on[:-2] + ".", pos))
        else:
            exact.setdefault(on, []).append(pos)
    return {"exact": exact, "prefix": prefix, "wild": wild,
            "n": len(rules or [])}


def candidates(index, kind):
    """本事件的**候选规则位置**（顺序 = 规则原始顺序）。

    只保证「可能是候选」：最终是否触发仍由 `match()` 判定，所以这里只快不筛错。
    """
    got = list(index["wild"])
    got.extend(index["exact"].get(kind, ()))
    for pfx, pos in index["prefix"]:
        if str(kind).startswith(pfx):
            got.append(pos)
    got.sort()
    return got


def _priority(rule):
    try:
        return int(rule.get("priority") or 0)
    except (TypeError, ValueError):
        return 0


def fire_order(rules):
    """同一事件的触发顺序：priority 降序，同优先级保持原顺序（稳定排序）。"""
    return sorted(rules, key=lambda r: -_priority(r))


def cooldown_of(rule):
    """规则的去抖窗口（秒）。兼容 `cooldown` / `cooldown_seconds`；默认 0。"""
    for key in ("cooldown", "cooldown_seconds"):
        try:
            v = float(rule.get(key) or 0)
        except (TypeError, ValueError):
            v = 0.0
        if v > 0:
            return v
    return 0.0


# ── 二级过滤（语义慢路径）接线 ─────────────────────────────

def _semantic_on():
    try:
        from . import semantic
        return semantic.enabled()
    except Exception:                                        # noqa: BLE001
        return False


def _semantic_decide(rule, event):
    try:
        from . import semantic
        return semantic.decide(rule, event)
    except Exception as e:                                   # noqa: BLE001
        # 语义层故障不能变成新故障点：退化到一级结果（放行）
        return {"allow": True, "why": "语义层异常，退化到一级结果：%s" % e,
                "cached": False, "called": False, "degraded": "error"}


# ── 主动闸门接线（P4-A）────────────────────────────────────
# 规则显式写 `proactive: true` 且总开关打开时，触发前再过一层「该不该主动」
# 的评分 + 礼仪闸（静默期/每日上限/最小间隔/去重）；通过后记账。
# 默认关；闸门异常一律退化放行（它是**额外克制**，不能吞掉用户的事件）。

def _event_proactive_on():
    raw = os.environ.get("XLLY_EVENT_PROACTIVE")
    if raw is not None and str(raw).strip() != "":
        return str(raw).strip().lower() in ("1", "true", "yes", "on")
    try:
        from .. import config
        v = getattr(config, "EVENT_PROACTIVE_ENABLED", False)
        if isinstance(v, bool):
            return v
        return str(v).strip().lower() in ("1", "true", "yes", "on")
    except Exception:                                        # noqa: BLE001
        return False


def _proactive_text(rule, event):
    return "%s %s" % (rule.get("name") or rule.get("id") or "",
                      str(getattr(event, "data", ""))[:200])


def _proactive_decide(rule, event):
    try:
        from ..agents import proactive as P
        return P.decide({"kind": str(getattr(event, "kind", "")),
                         "text": _proactive_text(rule, event)})
    except Exception as e:                                   # noqa: BLE001
        return {"act": True, "reason": "主动闸门异常，退化放行：%s" % e}


def _proactive_record(rule, event):
    try:
        from ..agents import proactive as P
        P.record({"kind": str(getattr(event, "kind", "")),
                  "text": _proactive_text(rule, event)})
    except Exception:                                        # noqa: BLE001
        pass


# ── 引擎 ──────────────────────────────────────────────────

class TriggerEngine:
    def __init__(self, store):
        self.store = store
        self._stop = False
        self._thread = None
        self._last = {}           # rule id -> 上次触发时间（去抖用）
        self._index = None
        self._index_key = None
        self.semantic_calls = 0   # 二级过滤实际调过模型的次数
        self.semantic_skips = 0   # 被二级过滤拦下的次数
        self.proactive_skips = 0  # 被主动闸门拦下的次数
        self.proactive_acts = 0   # 通过主动闸门并记账的次数
        self.fired_total = 0      # 累计触发条数

    # 规则列表：优先用 store 的短缓存（热路径不重复读盘）
    def _rules(self):
        fn = getattr(self.store, "cached_list", None)
        if callable(fn):
            try:
                return fn()
            except Exception:                               # noqa: BLE001
                pass
        return self.store.list_all()

    def _candidates(self, rules, event):
        # 索引只依赖 (id, on)：规则内容（when/enabled/priority）改了不影响索引，
        # 只有增删规则或改 on 才重建。索引里存位置，规则对象每次都取最新的。
        key = tuple((str(r.get("id") or ""), str(r.get("on") or "*"))
                    for r in rules if isinstance(r, dict))
        if key != self._index_key:
            self._index = build_index(rules)
            self._index_key = key
        positions = candidates(self._index, event.kind)
        return [rules[p] for p in positions if isinstance(rules[p], dict)]

    def handle(self, event):
        """处理一条事件，返回实际触发条数。异常只影响单条规则。"""
        fired = 0
        rules = self._rules()
        hit = [r for r in self._candidates(rules, event) if r.get("enabled", True)]
        for rule in fire_order(hit):
            try:
                if not match(rule, event):
                    continue
                cd = cooldown_of(rule)
                rid = rule.get("id")
                if cd > 0 and rid and (time.time() - self._last.get(rid, 0.0)) < cd:
                    continue
                # 二级过滤：规则显式写 semantic 且总开关打开时才参与；
                # 模型不可用/预算耗尽/异常 → 退化到一级结果（放行）。
                if rule.get("semantic") and _semantic_on():
                    d = _semantic_decide(rule, event)
                    if d.get("called"):
                        self.semantic_calls += 1
                    if not d.get("allow"):
                        self.semantic_skips += 1
                        from .. import logger
                        logger.log("TRIGGER semantic skip %s: %s"
                                   % (rule.get("id"), d.get("why")))
                        continue
                # 主动闸门：只在规则写 proactive 时参与；异常退化放行。
                _pro = bool(rule.get("proactive")) and _event_proactive_on()
                if _pro:
                    pd = _proactive_decide(rule, event)
                    # [2026-11-03 主动观测] 逐次判定审计：放行/拦下都记一条，
                    # 这样 stats 能回答「太哑/太吵」而不是只看已投递的 outbox。
                    try:
                        from . import decisions as _dec
                        _dec.record(
                            kind=str(getattr(event, "kind", "")),
                            act=bool(pd.get("act")),
                            reason=str(pd.get("reason") or ""),
                            score=pd.get("score"),
                            rule=str(rule.get("id") or ""),
                            sig_kind=str(rule.get("on") or ""))
                    except Exception:                        # noqa: BLE001
                        pass
                    if not pd.get("act"):
                        self.proactive_skips += 1
                        from .. import logger
                        logger.log("TRIGGER proactive skip %s: %s"
                                   % (rule.get("id"), pd.get("reason")))
                        continue
                self._fire(rule, event)
                if _pro:
                    _proactive_record(rule, event)
                    self.proactive_acts += 1
                if rid:
                    self._last[rid] = time.time()
                self.fired_total += 1
                fired += 1
            except Exception as e:                           # noqa: BLE001
                from .. import logger
                logger.log(f"trigger {rule.get('id')} error: {e}")
        return fired

    def stats(self):
        """引擎运行态（诊断用）：触发计数 + 二级过滤计数 + 规则/索引规模。"""
        try:
            n_rules = len(self._rules())
        except Exception:                                    # noqa: BLE001
            n_rules = -1
        return {"fired": self.fired_total,
                "semantic_calls": self.semantic_calls,
                "semantic_skips": self.semantic_skips,
                "proactive_skips": self.proactive_skips,
                "proactive_acts": self.proactive_acts,
                "rules": n_rules,
                "index_cached": self._index is not None}

    def _loop(self):
        q = bus().subscribe("*")
        while not self._stop:
            try:
                event = q.get(timeout=2)
            except Exception:                                # noqa: BLE001
                continue
            self.handle(event)

    def start(self):
        import threading
        self._stop = False
        self._thread = threading.Thread(target=self._loop,
                                        daemon=True, name="trigger-engine")
        self._thread.start()

    def stop(self):
        self._stop = True

    def _fire(self, rule, event):
        from .. import logger
        from .actions import run_action
        logger.log(f"TRIGGER fire {rule.get('id')} on {event.kind}")
        run_action(rule, event)
