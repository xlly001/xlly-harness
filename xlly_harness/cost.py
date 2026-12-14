
import os
import json
from datetime import date, datetime, timezone
from . import config
# [2026-10-15] **模块级**引一次 `_qnote`：本轮给 `_load`/`_save` 的兜底路径加了
# 审计，若沿用"函数内局部 import"的旧写法，会让整个函数把该名视为局部变量
# （reflector.py 已经因此炸过 NameError，见 HANDOFF §16）。
from .quiet import note as _qnote

COST_FILE = os.path.join(config.ROOT_DIR, "cost.json")

PRICES = {
    "gpt-4o-mini":       {"in": 0.15,  "out": 0.60},
    "gpt-4o":            {"in": 2.50,  "out": 10.00},
    "gpt-4-turbo":       {"in": 10.00, "out": 30.00},
    "claude-3-5-sonnet": {"in": 3.00,  "out": 15.00},
    "claude-3-haiku":    {"in": 0.25,  "out": 1.25},
    "deepseek-chat":     {"in": 0.14,  "out": 0.28},
    "ollama":            {"in": 0.0,   "out": 0.0},
}

# [2026-09-29 v2] DeepSeek 官方定价（USD / 1M tokens，官网定价页抓取）。
# 结构：{hit, miss, out} 各为 (低谷价, 高峰价)；高峰 = UTC 01:00-04:00
# 与 06:00-10:00（周一至周五），其余时段/周末为低谷（中国法定节假日
# 未做识别，按周末近似）。旧版按 deepseek-chat 未命中价估算，未含缓存
# 折扣，导致本地金额严重虚高（约 5 倍），此表修正。
# [2026-10-01 v3] 用 DeepSeek 官方导出的用量 ZIP 逐小时核对过。
# deepseek-flash 实际单价（CNY / 1M tokens，**不分峰谷**）：
#   cache hit 0.02  |  cache miss 1.0  |  output 4.0
# 折算 USD（按 7.1）：0.00282 / 0.1408 / 0.5634
# 旧表（v2）带了峰谷价，且高峰档明显偏高（out 高峰 1.2 USD ≈ 8.5 CNY，
# 是实际 4 CNY 的两倍多）。实测全天金额被算高约 10%（$4.74 vs 官方 $4.28）。
# 现改为单一定价，峰谷两档填同值，保留结构以免改动 _price_for。
DEEPSEEK_PRICING = {
    "deepseek-flash":   {"hit": (0.00282, 0.00282),
                         "miss": (0.1408, 0.1408),
                         "out": (0.5634, 0.5634)},
    "deepseek-v4-pro":  {"hit": (0.022, 0.044), "miss": (0.66, 1.32),
                         "out": (1.98, 3.96)},
}


def _is_peak(when=None):
    """高峰时段判断：UTC 周一至周五 01:00-04:00 与 06:00-10:00。"""
    now = when or datetime.now(timezone.utc)
    if now.weekday() >= 5:
        return False
    h = now.hour
    return (1 <= h < 4) or (6 <= h < 10)


def _load():
    if not os.path.exists(COST_FILE):
        return {"date": str(date.today()), "total_usd": 0.0, "calls": 0,
                "by_model": {}}
    try:
        with open(COST_FILE, "r", encoding="utf-8") as f:
            d = json.load(f)
        if d.get("date") != str(date.today()):
            d.setdefault("history", []).append({
                "date": d.get("date"),
                "total_usd": d.get("total_usd"),
                "calls": d.get("calls"),
            })
            d.update({"date": str(date.today()), "total_usd": 0.0,
                      "calls": 0, "by_model": {}})
        return d
    except Exception as _e:
        # [2026-10-15 修·实跑发现] 原来是**静默回零账本**：cost.json 写坏/半截时，
        # 日预算闸读到的 total_usd=0 —— 当天花过的钱当没花，预算被重新放开。
        # 现在先把坏文件改名留档（与 token_stats / tasks / reflector 同口径），
        # 再返回空账本，并留一条审计：现场至少还在盘上，可人工核对。
        try:
            import time as _t
            if os.path.exists(COST_FILE):
                os.replace(COST_FILE,
                           COST_FILE + ".corrupt-" + _t.strftime("%Y%m%d%H%M%S"))
        except Exception as _e2:
            _qnote(_e2, "cost:load-corrupt-rename")
        _qnote(_e, "cost:load-corrupt")
        return {"date": str(date.today()), "total_usd": 0.0, "calls": 0,
                "by_model": {}}


def _save(d):
    """落盘成本账本：**原子写**（tmp + fsync + replace），失败如实返回。

    [2026-10-15 修·实跑发现] 原来是 `open(COST_FILE, "w")` 就地截断重写：
    U 盘掉电即半截 JSON，而 `_load` 把损坏静默当零账本 → 日预算闸的凭据归零。
    这个文件是**预算闸的唯一凭据**，和 lessons/token_stats 同级，必须原子写。
    """
    try:
        from .utils.io import save_json
        ok, why = save_json(COST_FILE, d, backup=False)
        if not ok:
            _qnote(RuntimeError("成本账本落盘失败：%s" % why), "cost:save")
        return ok
    except Exception as _e:
        _qnote(_e, "cost:44")
        return False


def _price_for(model, peak=None):
    """返回 {"hit","miss","out"}（USD/1M）。支持 DeepSeek 缓存折扣与峰谷价。"""
    m = (model or "").lower()
    for key, tab in DEEPSEEK_PRICING.items():
        if key in m:
            idx = 1 if (_is_peak() if peak is None else peak) else 0
            return {"hit": tab["hit"][idx], "miss": tab["miss"][idx],
                    "out": tab["out"][idx]}
    for key, p in PRICES.items():
        if key in m:
            return {"hit": p["in"], "miss": p["in"], "out": p["out"]}
    # 同厂近似回退：其他 deepseek 型号按 flash 档估算，避免成本恒为 0。
    # 实际金额以官方账单为准。
    if "deepseek" in m:
        tab = DEEPSEEK_PRICING["deepseek-flash"]
        idx = 1 if (_is_peak() if peak is None else peak) else 0
        return {"hit": tab["hit"][idx], "miss": tab["miss"][idx],
                "out": tab["out"][idx]}
    return {"hit": 0.0, "miss": 0.0, "out": 0.0}


def track(model, prompt_tokens, completion_tokens, cache_hit=0, cache_miss=0):
    """按官方口径计价：缓存命中/未命中输入分开计，支持峰谷价。"""
    p = _price_for(model)
    hit = max(0, int(cache_hit or 0))
    miss = max(0, int(cache_miss or 0))
    if hit == 0 and miss == 0:
        miss = max(0, int(prompt_tokens or 0))  # 无缓存信息：按全部未命中（保守）
    elif miss == 0 and hit > 0:
        miss = max(0, int(prompt_tokens or 0) - hit)
    cost = (hit * p["hit"] + miss * p["miss"]
            + (completion_tokens or 0) * p["out"]) / 1000000
    d = _load()
    d["total_usd"] = round(d.get("total_usd", 0.0) + cost, 6)
    d["calls"] = d.get("calls", 0) + 1
    bm = d.setdefault("by_model", {})
    bm[model] = round(bm.get(model, 0.0) + cost, 6)
    _save(d)
    return cost


def today():
    return _load()


def period_totals():
    """返回 (今日, 本月, 本年) 的美元花费累计。

    cost.json 每次跨天会把前一天写入 history，因此：
      今日 = 当前 total_usd
      本月/本年 = 今日 + history 中落在本月/本年的记录之和。
    """
    d = _load()
    t = float(d.get("total_usd", 0.0) or 0.0)
    m = t
    y = t
    today = date.today()
    for h in (d.get("history", []) or []):
        try:
            dd = date.fromisoformat(str(h.get("date")))
        except Exception:
            continue
        v = float(h.get("total_usd", 0.0) or 0.0)
        if dd.year == today.year:
            y += v
            if dd.month == today.month:
                m += v
    return t, m, y


def budget_limits(cfg=None):
    """取 (日, 月, 年) 预算（美元）。

    [2026-10-02 新增] 原来只有 daily_usd，月/年没有预算概念，
    于是状态栏里月/年只能算「占最大值」——而年花费总是最大，
    就永远显示 100%，看起来像个固定值。这里给月/年也定预算：
    没显式配就按「日预算 x 30 / x 365」推算，量级合理且可解释。
    """
    b = {}
    try:
        if isinstance(cfg, dict):
            b = cfg.get("budget", {}) or {}
    except Exception:
        b = {}
    if not b:
        try:
            from .. import config as _c
            b = getattr(_c, "BUDGET", {}) or {}
        except Exception:
            b = {}
    try:
        d = float(b.get("daily_usd", 1.0) or 1.0)
    except Exception:
        d = 1.0
    try:
        m = float(b.get("monthly_usd", 0) or 0) or d * 30.0
    except Exception:
        m = d * 30.0
    try:
        y = float(b.get("yearly_usd", 0) or 0) or d * 365.0
    except Exception:
        y = d * 365.0
    return d, m, y


def usage_percent(cfg=None):
    """返回 (余%, 日%, 月%, 年%)：各自除以自己的基准。

    [2026-10-02 修] 上一版把「余额」的百分比去掉了，理由是「余额没有预算
    上限」。用户反馈「为什么就剩几个了」——四个数字本来就是一组，少一个
    看着就残缺。现在给余额一个可解释的基准：

        余 = 余额 / (余额 + 本年已花)

    含义是「手头的总资金里，还有多少没花掉」。这不是编的：余额和花费
    都是真实数字，比例也就真实。注意币种——余额一般是人民币、花费记录
    是美元，这里按 7.2 折算成同一口径再算。
    """
    try:
        _t, _m, _y = period_totals()
    except Exception:
        _t = _m = _y = 0.0
    _dl, _ml, _yl = budget_limits(cfg)

    def _pct(v, lim):
        try:
            if not lim or lim <= 0:
                return None
            return max(0, min(999, int(round(float(v) / float(lim) * 100))))
        except Exception:
            return None

    # 余额那一项：拿不到余额就返回 None（不编数字）
    _pct_bal = None
    try:
        from .. import balance as _b
        # [2026-10-16 修] 额度条渲染不联网（同 turn_render）：缓存/上次真值 + 后台刷新
        _br = _b.query_balance(timeout=2, allow_network=False)
        if _br.get("available"):
            _bal = float(_br["balance"])
            _cur = str(_br.get("currency") or "CNY").upper()
            _spent = float(_y) * (1.0 if _cur == "USD" else 7.2)
            _total = _bal + _spent
            if _total > 0:
                _pct_bal = max(0, min(999, int(round(_bal / _total * 100))))
    except Exception:
        _pct_bal = None

    return _pct_bal, _pct(_t, _dl), _pct(_m, _ml), _pct(_y, _yl)


def check_budget(cfg):
    d = _load()
    total = d.get("total_usd", 0.0)
    limit = cfg.get("budget", {}).get("daily_usd", 1.0)
    warn = cfg.get("budget", {}).get("warn_at", 0.8)
    if limit <= 0:
        return False, total, 0, False
    return total >= limit, total, limit, total >= limit * warn


def budget_status(cfg=None):
    """只读预算快照（今日/本月/今年 花费、上限、百分比、warn/over）。

    [2026-11-03] 给 `/v1/status.runtime.budget`、`budget_status` 工具与
    TUI/WebUI 用；**不联网查余额**（那会拖慢状态页），余额另走 balance 模块。
    """
    try:
        t, m, y = period_totals()
    except Exception as _e:
        _qnote(_e, "cost.budget_status/period")
        t = m = y = 0.0
    try:
        dl, ml, yl = budget_limits(cfg)
    except Exception:                                        # noqa: BLE001
        dl, ml, yl = 0.0, 0.0, 0.0

    def _pct(v, lim):
        try:
            if not lim or float(lim) <= 0:
                return None
            return round(min(999.0, float(v) / float(lim) * 100.0), 1)
        except Exception:                                    # noqa: BLE001
            return None

    return {
        "spent_today": round(t, 4),
        "spent_month": round(m, 4),
        "spent_year": round(y, 4),
        "daily_limit": round(float(dl or 0), 2),
        "monthly_limit": round(float(ml or 0), 2),
        "yearly_limit": round(float(yl or 0), 2),
        "today_pct": _pct(t, dl),
        "month_pct": _pct(m, ml),
        "year_pct": _pct(y, yl),
        "warn": bool(dl and float(dl) > 0 and t >= float(dl) * 0.8),
        "over": bool(dl and float(dl) > 0 and t >= float(dl)),
    }


def budget_guard(label: str = "模式引擎"):
    """启动 /goal /team 这类可能长跑的引擎前的预算硬检查。

    [2026-10-09 新增] 独立评审指出：`data/config.toml` 的 `[budget] daily_usd`
    默认 0.0 → `check_budget` 直接返回"不限制"，而模式引擎又完全不记账，
    于是"不达目标不停"配合无人值守就是真实账单风险。
    返回 (ok, message)：ok=False 时调用方**不要启动**；ok=True 且 message 非空时
    调用方应把提示打给用户（例如"未设日预算"）。
    """
    try:
        from . import config_loader
        cfg = config_loader.load()
    except Exception as _e:
        return True, ""
    try:
        over, total, limit, _warn = check_budget(cfg)
    except Exception:
        return True, ""
    if limit and limit > 0 and over:
        return False, ("[预算熔断] 今日已花 $%.4f，超过 daily_usd=$%.2f，"
                       "%s 未启动。要放行请调高 data/config.toml 的 "
                       "budget.daily_usd，或等次日重置。" % (total, limit, label))
    if not limit or limit <= 0:
        return True, ("[预算提示] 未设日预算（data/config.toml 里 "
                      "budget.daily_usd=0 表示无上限）；%s 这类长任务建议设一个上限。"
                      % label)
    return True, ""


def pricing_status(model):
    """当前模型到底会不会计费（决定美元预算闸是不是"纸面闸"）。

    [2026-11-09 新增·可观测] 用户指出：模型不在单价表内时 `_price_for` 返回
    全 0，`cost.track` 累计的金额恒为 0，于是 `daily_usd` 这道闸**永远不触发**
    —— 纸面上有、实际不生效。这里把判定口径显式返回，界面/测试不再靠猜。

    返回 ``{model, tier, priced, hit, miss, out}``：
      · ``exact``   精确命中 `PRICES` 或 `DEEPSEEK_PRICING`；
      · ``approx``  仅按同厂（deepseek）近似，单价取 deepseek-flash 档；
      · ``free``    精确命中但单价全 0（例如 ollama 本地模型）；
      · ``unknown`` 完全不在表内 → 金额恒 0，美元闸不生效。
    """
    m = str(model or "").strip().lower()
    p = _price_for(m)
    tier = "unknown"
    for key in DEEPSEEK_PRICING:
        if key in m:
            tier = "exact"
            break
    if tier == "unknown":
        for key in PRICES:
            if key in m:
                tier = "exact"
                break
    if tier == "unknown" and "deepseek" in m:
        tier = "approx"
    if tier != "unknown" and not (p["hit"] or p["miss"] or p["out"]):
        tier = "free"
    return {"model": str(model or ""), "tier": tier,
            "priced": tier in ("exact", "approx"),
            "hit": p["hit"], "miss": p["miss"], "out": p["out"]}


def daily_gate(cfg=None):
    """返回 ``(limit, spent)``：``limit <= 0`` 表示未设日预算。

    与 `check_budget` **同一口径**（不经过 `budget_limits` 的 1.0 回退，
    那个回退只用于百分比基准）。这样"提示里说的闸"和"实际判的闸"不会两张皮。
    """
    try:
        if cfg is None:
            from . import config_loader
            cfg = config_loader.load()
    except Exception:                                            # noqa: BLE001
        cfg = {}
    try:
        _over, total, limit, _warn = check_budget(cfg or {})
        return float(limit or 0.0), float(total or 0.0)
    except Exception:                                            # noqa: BLE001
        return 0.0, 0.0


def autonomy_budget_notice(model=None, cfg=None):
    """自主动作开跑前的一句话：模型有没有单价、美元预算闸到底生不生效。

    [2026-11-09 新增·可观测] **只做提示，不改任何默认值**：`daily_usd=0`
    仍然表示不限额（与 `check_budget` 一致），但会把"未设预算"明确说出来，
    并说明模型不在单价表内时美元闸拦不住 —— 避免用户以为有闸。

    返回 ``{text, pricing, daily_limit, daily_spent, usd_gate_active}``；
    文案全部走 i18n（zh/en），取不到配置时返回空 dict（调用方不显示即可，
    不编造读数）。
    """
    try:
        from .i18n import t as _t
        from . import config as _cfg
        _model = str(model if model is not None
                     else getattr(_cfg, "MODEL", "") or "")
        ps = pricing_status(_model)
        limit, spent = daily_gate(cfg)
        if ps["tier"] == "unknown":
            head = _t("goal.budget.price.unknown", model=_model or "?")
        elif ps["tier"] == "free":
            head = _t("goal.budget.price.free", model=_model or "?")
        elif ps["tier"] == "approx":
            head = _t("goal.budget.price.approx", model=_model or "?")
        else:
            head = _t("goal.budget.price.exact", model=_model or "?",
                      miss=ps["miss"], out=ps["out"])
        if limit > 0:
            tail = _t("goal.budget.limit.set", limit=limit, spent=spent)
        else:
            tail = _t("goal.budget.limit.unset")
        return {"text": head + " " + tail, "pricing": ps,
                "daily_limit": round(limit, 2),
                "daily_spent": round(spent, 4),
                "usd_gate_active": bool(limit > 0 and ps["priced"])}
    except Exception as _e:                                      # noqa: BLE001
        _qnote(_e, "cost:budget_notice")
        return {}
