"""策略注册表（T5）：12 个架构的单一事实源。

对应 `docs/handoff/next_arch_handoff.md` T5：

  · 名字从 `arch/base.REGISTRY` 生成，**不手抄第二份名单**；
  · 每个策略登记 `build / verifier / verification / cost_class / latency_class`；
  · `peers.py` 是对端 helper，不是策略；第 12 个是 `xlly.py`；
  · **只登记，不改路由行为**：`route()` 只供未来调度使用，`run_agent` 默认仍是 react；
  · `validate_catalog()` 是硬校验：缺策略、缺 build、code 策略缺 verifier 都报问题。
"""
from __future__ import annotations

from . import base as _base

#: 每个策略的元数据。名字不在这里抄；这里只写“怎么建、怎么验、成本/延迟档”。
_META = {
    "react": dict(verification="none", verifier=None,
                  cost_class="low", latency_class="medium"),
    "plan_execute": dict(verification="none", verifier=None,
                         cost_class="medium", latency_class="high"),
    "reflexion": dict(verification="none", verifier=None,
                      cost_class="high", latency_class="high"),
    "debate": dict(verification="model", verifier=None,
                   cost_class="high", latency_class="high"),
    "union": dict(verification="model", verifier=None,
                  cost_class="high", latency_class="high"),
    "probe": dict(verification="code", verifier=None,
                  cost_class="medium", latency_class="high"),
    "port": dict(verification="none", verifier=None,
                 cost_class="medium", latency_class="medium"),
    "frugal": dict(verification="none", verifier=None,
                   cost_class="low", latency_class="low"),
    "cascade": dict(verification="code", verifier=None,
                    cost_class="high", latency_class="high"),
    "tournament": dict(verification="code", verifier=None,
                       cost_class="high", latency_class="very_high"),
    "xlly": dict(verification="none", verifier=None,
                 cost_class="medium", latency_class="medium"),
    "fleet": dict(verification="model", verifier=None,
                  cost_class="high", latency_class="very_high"),
}


def _code_verifier():
    """cascade/tournament 的校验入口：复用现有 arch/verifiers。"""
    from . import verifiers as _V
    return _V


def _build_catalog() -> dict:
    names = _base.register_defaults()
    out = {}
    for n in names:
        meta = dict(_META.get(n) or {
            "verification": "none", "verifier": None,
            "cost_class": "medium", "latency_class": "medium",
        })
        if meta.get("verification") == "code":
            meta["verifier"] = _code_verifier
        out[n] = {
            "name": n,
            "build": (lambda name=n: _base.get_arch(name)),
            **meta,
        }
    return out


#: 运行时策略目录；名字来自 REGISTRY，字段来自 _META。
STRATEGIES = _build_catalog()


def names() -> list:
    return list(STRATEGIES.keys())


def describe(name: str) -> dict:
    return dict(STRATEGIES.get(str(name or "").strip().lower()) or {})


def validate_catalog(catalog: dict = None) -> list:
    """返回问题列表；空列表表示合规。"""
    c = catalog if isinstance(catalog, dict) else STRATEGIES
    problems = []
    if len(c) != 12:
        problems.append("策略数量不是 12：%d" % len(c))
    if "peers" in c:
        problems.append("peers 是对端 helper，不是策略")
    if "xlly" not in c:
        problems.append("缺少 xlly 策略")
    for n, e in c.items():
        if not isinstance(e, dict):
            problems.append("%s 条目不是对象" % n)
            continue
        if not callable(e.get("build")):
            problems.append("%s 缺 build" % n)
        v = str(e.get("verification") or "")
        if v not in ("code", "model", "none"):
            problems.append("%s verification 非法：%r" % (n, v))
        if v == "code" and not callable(e.get("verifier")):
            problems.append("%s 是 code 策略但缺 verifier" % n)
    for n in ("cascade", "tournament"):
        e = c.get(n) or {}
        if str(e.get("verification") or "") != "code":
            problems.append("%s 必须是 code 策略" % n)
    return problems


def _routable(name: str) -> bool:
    """硬校验：没有 build 的策略、code 策略却没有 verifier 的，一律不许路由到。"""
    e = STRATEGIES.get(str(name or "")) or {}
    if not callable(e.get("build")):
        return False
    if str(e.get("verification") or "") == "code" and \
            not callable(e.get("verifier")):
        return False
    return True


def route(task_features: dict = None) -> str:
    """按特征给一个**建议**策略名；不接线、不改默认 react。

    硬规则：命中策略若缺 verifier（应配而漏配），退回 react，绝不带病路由。
    """
    f = task_features if isinstance(task_features, dict) else {}
    name = "react"
    if f.get("peers"):
        name = "fleet"
    elif str(f.get("risk") or "").lower() in ("high", "critical", "高", "高危"):
        name = "cascade"
    else:
        try:
            if int(f.get("candidates") or 0) > 1:
                name = "tournament"
        except Exception:                                        # noqa: BLE001
            pass
        if name == "react":
            if str(f.get("budget") or "").lower() in ("tight", "low", "紧"):
                name = "frugal"
            elif f.get("platforms"):
                name = "port"
    if name != "react" and not _routable(name):
        return "react"
    return name
