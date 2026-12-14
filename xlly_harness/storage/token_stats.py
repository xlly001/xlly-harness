"""Token 统计：累计总消耗、输入、输出、缓存命中。

[2026-09-29] 记账中央化到 llm/client.py 后，本文件会被多个进程
（server / daemon / MCP）并发写入，因此补充两级并发保护：
- threading.Lock：进程内串行；
- fcntl.flock：跨进程互斥（无 fcntl 的平台自动跳过）。
写盘改为「临时文件 + os.replace」原子替换，避免写一半被中断损坏账本。
"""
import os
import json
import threading
from datetime import datetime
from .. import config
import sys
from ..quiet import note as _qnote

try:
    import fcntl as _fcntl
except Exception:
    _fcntl = None

_FILE = os.path.join(config.ROOT_DIR, "token_stats.json")
_lock = threading.Lock()


def _zero():
    return {
        "prompt": 0,
        "completion": 0,
        "total": 0,
        "cache_hit": 0,
        "cache_miss": 0,
        "calls": 0,
        "cost_usd": 0.0,
    }


def _load():
    if not os.path.exists(_FILE):
        return {"total": _zero(), "by_session": {},
                "by_model": {}, "updated": None}
    try:
        with open(_FILE, "r", encoding="utf-8") as f:
            d = json.load(f)
        d.setdefault("total", _zero())
        d.setdefault("by_session", {})
        d.setdefault("by_model", {})
        d.setdefault("by_day", {})
        d.setdefault("updated", None)
        return d
    except Exception as _e_load:
        # [2026-10-14 修·审计发现] 原来静默回空账本（无留档）：用量/花费归零，
        # 熔断闸会因此重新放开当日预算。同目录 tasks.py 已改为改名留档，这里对齐。
        try:
            import time as _t
            if os.path.exists(_FILE):
                os.replace(_FILE, _FILE + ".corrupt-" + _t.strftime("%Y%m%d%H%M%S"))
        except Exception:
            pass
        _qnote(_e_load, "storage/token_stats:load")
        return {"total": _zero(), "by_session": {},
                "by_model": {}, "by_day": {}, "updated": None}


def _save(d):
    """原子写：先写临时文件再 os.replace，防止并发写坏账本。

    [2026-10-13 修·审计发现] 原来只有 tmp + replace、**缺 fsync**，而且异常被吞掉
    （写失败只留一条 quiet 审计）。后果比别处更贵：这份账本记的是 **token 用量与花费**，
    正是熔断闸与成本统计的依据 —— 掉电后 rename 可能先于数据落盘，留下"文件在、
    内容空"，**用量直接归零**（下一次调用就会把当日预算重新放开）。
    补 flush + fsync，与全仓原子写助手统一口径。
    """
    tmp = _FILE + f".tmp.{os.getpid()}"
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(d, f, ensure_ascii=False, indent=2)
            f.flush()
            try:
                os.fsync(f.fileno())
            except Exception as _e_fsync:                        # noqa: BLE001
                # 顶部已有 `from ..quiet import note as _qnote`，**不要**在函数内再
                # import 一次：那会让整个函数体把 _qnote 视为局部名，本函数后面
                # 那个 except 分支里的引用会变成 UnboundLocalError（今天踩过两次）。
                _qnote(_e_fsync, "storage/token_stats:save:fsync")
        os.replace(tmp, _FILE)
    except Exception as _e:
        _qnote(_e, "storage/token_stats:save")
        # 别在数据目录里留半截 tmp（原来失败时会留）
        try:
            if os.path.exists(tmp):
                os.unlink(tmp)
        except OSError:
            pass


class _file_lock:
    """跨进程文件锁（fcntl 可用时生效，否则退化为仅进程内锁）。"""

    def __init__(self):
        self._fh = None

    def __enter__(self):
        if _fcntl is None:
            return self
        try:
            self._fh = open(_FILE + ".lock", "a+")
            _fcntl.flock(self._fh, _fcntl.LOCK_EX)
        except Exception:
            self._fh = None
        return self

    def __exit__(self, *exc):
        if self._fh is not None:
            try:
                _fcntl.flock(self._fh, _fcntl.LOCK_UN)
                self._fh.close()
            except Exception:
                _qnote(sys.exc_info()[1], "storage/token_stats:87")
                pass
            self._fh = None
        return False


def _add_to(bucket, p, c, hit, miss, cost):
    bucket["prompt"] = bucket.get("prompt", 0) + p
    bucket["completion"] = bucket.get("completion", 0) + c
    bucket["total"] = bucket.get("total", 0) + p + c
    bucket["cache_hit"] = bucket.get("cache_hit", 0) + hit
    bucket["cache_miss"] = bucket.get("cache_miss", 0) + miss
    bucket["calls"] = bucket.get("calls", 0) + 1
    bucket["cost_usd"] = round(bucket.get("cost_usd", 0.0) + cost, 6)


def add(prompt, completion, cache_hit=0, cache_miss=0,
        model="?", session="default", cost_usd=0.0, meta=None):
    with _lock, _file_lock():
        d = _load()
        _add_to(d["total"], prompt, completion, cache_hit, cache_miss, cost_usd)
        sb = d["by_session"].setdefault(session, _zero())
        _add_to(sb, prompt, completion, cache_hit, cache_miss, cost_usd)
        mb = d["by_model"].setdefault(model, _zero())
        _add_to(mb, prompt, completion, cache_hit, cache_miss, cost_usd)
        # [2026-09-28] 按日累计：输出框要显示「今日 / 月 / 年」token，
        # 原来的 total/by_session 没有时间维度，无法拆出这三个口径。
        day = datetime.now().strftime("%Y-%m-%d")
        bk = d.setdefault("by_day", {}).setdefault(
            day, {"prompt": 0, "completion": 0, "total": 0})
        bk["prompt"] = bk.get("prompt", 0) + int(prompt)
        bk["completion"] = bk.get("completion", 0) + int(completion)
        bk["total"] = bk.get("total", 0) + int(prompt) + int(completion)
        # [2026-09-30] 滚动窗口：最近 N 次调用的 cache 命中/未命中。
        # 为什么需要：total 是累计值，历史会把新改善永远淹没——实测
        # 修好前缀稳定性以后，新增段命中率 97.76%，但总量口径仍是 90.2%，
        # 于是自检里的"缓存复用"永远报红，成了假阴性。
        # 窗口只做有界追加（N=200 个二元组），不会膨胀。
        win = d.setdefault("recent", [])
        win.append([int(cache_hit), int(cache_miss)])
        if len(win) > RECENT_WINDOW:
            del win[:-RECENT_WINDOW]
        # [2026-10-18 §87] 与 recent **一一对应**的元信息（前缀指纹/工具集/模型）。
        # 为什么需要：命中率低只知道"低了"，不知道**哪一块**在变。这里只存 10 位
        # 短哈希（system 文本 / 工具 schema / 工具名集合），不存正文、不额外花钱，
        # 由 scripts/xlly_prefix_diff.py 比对相邻调用归因。
        # 没有 meta 的调用也补一个空 dict，保证下标和 recent 对齐。
        mw = d.setdefault("recent_meta", [])
        mw.append(dict(meta) if meta else {})
        if len(mw) > RECENT_WINDOW:
            del mw[:-RECENT_WINDOW]
        d["updated"] = datetime.now().isoformat()
        _save(d)


RECENT_WINDOW = 200


def recent_cache_rate(window=None):
    """最近 N 次调用的 (命中率%, 全价重读 token/次, 样本数)。

    没有窗口数据时返回 (None, None, 0)，调用方自行回落。
    """
    d = _load()
    win = d.get("recent") or []
    if window:
        win = win[-int(window):]
    n = len(win)
    if not n:
        return None, None, 0
    hit = sum(int(x[0]) for x in win)
    miss = sum(int(x[1]) for x in win)
    total = hit + miss
    rate = (hit / total * 100.0) if total else 0.0
    return rate, miss / n, n


def daily_totals():
    """返回 (今日, 本月, 本年) 的 token 总量（prompt + completion）。

    数据来自 by_day 分日累计；老版本登记文件没有该字段时按 0 处理。
    [2026-09-29] 增设 carry（历史结转）：by_day 启用之前的用量没有
    日期归属，全部计入月/年（它们均产生于当前统计期）。这样月/年
    口径与全局累计自洽，不会再出现「会话比年还大」。
    """
    d = _load()
    by_day = d.get("by_day", {}) or {}
    today = datetime.now().date()
    t = m = y = 0
    for ds, b in by_day.items():
        try:
            dd = datetime.strptime(str(ds), "%Y-%m-%d").date()
        except Exception:
            continue
        v = int((b or {}).get("total", 0) or 0)
        if dd == today:
            t = v
        if dd.year == today.year:
            y += v
            if dd.month == today.month:
                m += v
    carry = d.get("carry") or {}
    cv = int(carry.get("total", 0) or 0)
    if cv > 0:
        if carry.get("to_year") == today.year:
            y += cv
            if carry.get("to_month") == today.strftime("%Y-%m"):
                m += cv
    return t, m, y


def backfill_carry():
    """把「全局累计 - 分日合计」的差额记为历史结转（幂等）。

    返回 (差额, 本次是否写入)。差额 <= 0 或与已有结转一致时不写。
    """
    with _lock:
        d = _load()
        by_day = d.get("by_day", {}) or {}
        day_sum = sum(int((v or {}).get("total", 0) or 0)
                      for v in by_day.values())
        total = int((d.get("total") or {}).get("total", 0) or 0)
        diff = total - day_sum
        if diff <= 0:
            return diff, False
        old = d.get("carry") or {}
        if int(old.get("total", 0) or 0) == diff:
            return diff, False
        now = datetime.now()
        d["carry"] = {
            "total": diff,
            "to_month": now.strftime("%Y-%m"),
            "to_year": now.year,
            "note": "按日统计（by_day）启用前的历史累计，无日期归属",
            "created": now.isoformat(),
        }
        _save(d)
        return diff, True


def get(session=None):
    d = _load()
    if session:
        return d["by_session"].get(session, _zero())
    return d


def reset(session=None):
    with _lock:
        if session:
            d = _load()
            d["by_session"][session] = _zero()
            _save(d)
        else:
            _save({"total": _zero(), "by_session": {},
                   "by_model": {}, "updated": None})


def fnum(n):
    n = int(n)
    if n >= 1000000:
        return f"{n/1000000:.2f}M"
    if n >= 1000:
        return f"{n/1000:.1f}k"
    return str(n)


def fmt(b, show_cost=True):
    """格式化成一个 bucket 的摘要。"""
    p = b.get("prompt", 0)
    c = b.get("completion", 0)
    t = b.get("total", 0)
    h = b.get("cache_hit", 0)
    calls = b.get("calls", 0)
    cost = b.get("cost_usd", 0.0)
    rate = (h / p * 100) if p else 0
    parts = [
        f"{fnum(t)} tok",
        f"in {fnum(p)}",
        f"out {fnum(c)}",
    ]
    if p:
        parts.append(f"缓存 {rate:.0f}%")
    if calls:
        parts.append(f"{calls} 次")
    if show_cost and cost > 0:
        parts.append(f"${cost:.4f}")
    return " · ".join(parts)
