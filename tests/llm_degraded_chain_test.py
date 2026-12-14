# -*- coding: utf-8 -*-
"""可靠性可解释（2026-11-03）回归：provider 链校验 + 降级提示。

口径
----
· `providers/chain.validate_chain(cfg)`（离线、只读）：
  未配置 chain -> ok 且 enabled False；有效项 <2 或有问题项 -> ok False 且
  issues 说清是哪一项、为什么；>=2 有效项且无问题 -> ok True；
· `boot/health._check_provider_chain`：把校验结果写进 `xlly doctor` 的 checks；
· TUI `_runtime_badge`：llm.degraded 为真时显示「降级」（卡步优先）；
· WebUI 全局面板由 web-alignment 契约测试覆盖。
"""
import os
import sys
import tempfile
from types import SimpleNamespace

os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly-chainv-")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT  # noqa: E402,F401

from xlly_harness.providers.chain import validate_chain  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + (("  " + str(detail)) if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


OPENAI_OK = {"base_url": "https://api.openai.com/v1", "api_key": "k1"}
DS = {"deepseek": {"base_url": "https://api.deepseek.com", "api_key": "k2"}}


def _cfg(chain, **extra):
    cfg = {"providers": {"chain": chain}}
    cfg["openai"] = dict(OPENAI_OK)
    cfg["providers"].update(extra)
    return cfg


# ── 1. 未配置 / 单 provider ──────────────────────────
def t1_disabled():
    print("[1] 未配置 chain：ok 且 enabled=False（不误报）")
    v = validate_chain({})
    check("ok True", v["ok"] is True, v)
    check("enabled False", v["enabled"] is False, v)
    check("无 issues", not v["issues"], v)
    v2 = validate_chain({"providers": {"chain": []}})
    check("空数组同样不误报", v2["ok"] is True and not v2["issues"], v2)
    v3 = validate_chain(_cfg(["openai"]))
    check("单个有效项 -> 不 ok（等价直连）",
          v3["ok"] is False and v3["enabled"] is True
          and v3["specs"] == 1, v3)
    check("单 provider 有解释性 hint", bool(v3["hint"]), v3)


# ── 2. 有效多 provider ───────────────────────────────
def t2_valid():
    print("[2] 两个有效 provider：ok + 顺序稳定")
    v = validate_chain(_cfg(["openai", "deepseek"], **DS))
    check("ok True", v["ok"] is True, v)
    check("specs=2", v["specs"] == 2, v)
    check("names 按配置顺序", v["names"] == ["openai", "deepseek"], v["names"])
    check("无 issues", not v["issues"], v["issues"])
    check("hint 为空", v["hint"] == "", v)


# ── 3. 问题项如实报出 ────────────────────────────────
def t3_issues():
    print("[3] 未知名 / 缺字段 / 重复项：issues 说清是哪一项")
    v = validate_chain(_cfg(["openai", "deepseek"]))
    check("未知 deepseek 被抓", v["ok"] is False
          and any("deepseek" in x for x in v["issues"]), v["issues"])
    check("有效项仍计入", v["specs"] == 1, v)
    v2 = validate_chain(_cfg(["openai", "broken"],
                             broken={"base_url": "", "api_key": ""}))
    check("凭据表缺字段被抓",
          any("broken" in x and "base_url" in x for x in v2["issues"]),
          v2["issues"])
    v3 = validate_chain({
        "providers": {"chain": ["openai", "ollama"]},
        "openai": dict(OPENAI_OK), "ollama": {},
    })
    check("ollama 缺 base_url 被抓",
          any("ollama" in x and "base_url" in x for x in v3["issues"]),
          v3["issues"])
    v4 = validate_chain(_cfg(["openai", "openai"]))
    check("重复项被提示",
          any("重复" in x for x in v4["issues"]), v4["issues"])
    v5 = validate_chain({"providers": {"chain": "openai"}})
    check("chain 非数组 -> 明确报错",
          v5["ok"] is False and any("数组" in x for x in v5["issues"]), v5)


# ── 4. doctor 自检接入 ───────────────────────────────
def t4_health():
    print("[4] boot/health：provider 链项出现在自检报告里")
    from xlly_harness.boot import health
    orig = health.config_loader_safe_load
    try:
        health.config_loader_safe_load = lambda: _cfg(["openai", "deepseek"],
                                                      **DS)
        rep = health.Report()
        health._check_provider_chain(rep)
        c = rep.checks[-1]
        check("出现 provider 链项", c["name"] == "provider 链", c)
        check("有效链 -> ok", c["ok"] is True, c)
        check("detail 列名字", "openai → deepseek" in c["detail"], c["detail"])

        health.config_loader_safe_load = lambda: _cfg(["openai", "nope"])
        rep2 = health.Report()
        health._check_provider_chain(rep2)
        c2 = rep2.checks[-1]
        check("坏链 -> 不 ok", c2["ok"] is False, c2)
        check("detail 带问题项", "nope" in c2["detail"], c2["detail"])
        check("给出修法建议", bool(c2["suggestion"]), c2)
    finally:
        health.config_loader_safe_load = orig


# ── 5. TUI 降级徽标 ─────────────────────────────────
def t5_badge():
    print("[5] TUI footer 徽标：degraded -> 降级；卡步优先")
    from xlly_harness.cli import tui_footer_view as F
    st = SimpleNamespace(runtime={"llm": {"degraded": True},
                                  "turns": {"waiting": 3}})
    check("降级优先于排队", F._runtime_badge(st) == "降级",
          F._runtime_badge(st))
    st2 = SimpleNamespace(runtime={"llm": {"degraded": True},
                                   "watchdog": {"state": "stalled"}})
    check("卡步优先于降级", F._runtime_badge(st2) == "卡步",
          F._runtime_badge(st2))
    st3 = SimpleNamespace(runtime={"llm": {"degraded": False},
                                   "turns": {"waiting": 2}})
    check("未降级仍显示排队", F._runtime_badge(st3) == "等 2",
          F._runtime_badge(st3))
    st4 = SimpleNamespace(runtime={"llm": {"degraded": False}})
    check("一切正常返回空串", F._runtime_badge(st4) == "")


def main():
    print("[*] 可靠性可解释（离线）")
    t1_disabled()
    t2_valid()
    t3_issues()
    t4_health()
    t5_badge()
    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "、".join(FAILS)))
        return 1
    print("可靠性可解释测试全部通过（离线）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
