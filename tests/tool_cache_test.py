# -*- coding: utf-8 -*-
"""回合内只读工具结果复用（2026-11-03）的离线回归。

口径
----
· 只缓存白名单只读工具（read_file/list_dir/search_files/web_fetch）；
· 同回合、同参数的第二次调用直接复用，结果附「[缓存]」说明；
· 任何非白名单工具执行 → 整个缓存失效（有副作用就可能改文件）；
· 回合切换 → 缓存清空；XLLY_TOOL_CACHE=0 关闭；错误结果不缓存。

纯离线：临时注册两个测试工具，不碰真实文件/网络。
"""
import os
import sys
import types

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT  # noqa: E402,F401

from xlly_harness.safety import classifier as _CLS  # noqa: E402
from xlly_harness.state import STATE  # noqa: E402
from xlly_harness.tools import load_builtin  # noqa: E402
from xlly_harness.tools import registry as R  # noqa: E402
from xlly_harness.tools import result_cache as C  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + (("  " + str(detail)) if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


class _Env:
    #: 探针工具的风险登记。[2026-11-13 P0-3] 2026-11-09 H9 起「未登记 = 最高风险
    #: （critical）→ 无交互通道一律拒绝」，于是本地探针在 `R.execute` 里直接被权限
    #: 闸门拦下，缓存复用根本没机会发生（表现为 t2–t4 全红）。这是**安全默认生效**
    #: 的证据，不是产品缺陷：改测试、给探针补显式登记，绝不放宽产品判据。
    _PROBE_RISK = {
        "_cache_probe": ("safe", "测试探针：只读，仅内存计数"),
        "_side_probe": ("safe", "测试探针：副作用仅内存计数"),
        "_err_probe": ("safe", "测试探针：恒返回错误"),
    }

    def __enter__(self):
        self.old_turn = {k: STATE.get(k) for k in ("turn_id", "turn")}
        STATE["turn_id"] = "turn-cache-1"
        STATE.pop("turn", None)
        self.old_env = os.environ.get("XLLY_TOOL_CACHE")
        os.environ.pop("XLLY_TOOL_CACHE", None)
        self.old_wl = C.WHITELIST
        C.WHITELIST = frozenset(set(C.WHITELIST) | {"_cache_probe", "_err_probe"})
        self.old_risk = {name: _CLS.TOOL_RISK.get(name)
                         for name in self._PROBE_RISK}
        _CLS.TOOL_RISK.update(self._PROBE_RISK)
        C.reset()
        return self

    def __exit__(self, *exc):
        for name, old in self.old_risk.items():
            if old is None:
                _CLS.TOOL_RISK.pop(name, None)
            else:
                _CLS.TOOL_RISK[name] = old
        C.WHITELIST = self.old_wl
        C.reset()
        for k, v in self.old_turn.items():
            if v is None:
                STATE.pop(k, None)
            else:
                STATE[k] = v
        if self.old_env is None:
            os.environ.pop("XLLY_TOOL_CACHE", None)
        else:
            os.environ["XLLY_TOOL_CACHE"] = self.old_env
        return False


_CALLS = {"probe": 0, "side": 0, "err": 0}


def _register():
    @R.tool("_cache_probe", "测试用：只读结果计数。", {"p": {"type": "string"}}, [])
    def _probe(p=""):
        _CALLS["probe"] += 1
        return "value-%s" % p

    @R.tool("_side_probe", "测试用：副作用工具。", {}, [])
    def _side():
        _CALLS["side"] += 1
        return "side-ok"

    @R.tool("_err_probe", "测试用：恒返回错误。", {}, [])
    def _err():
        _CALLS["err"] += 1
        return "[错误] 永远失败"


# ── 1. 白名单判定 ───────────────────────────────────────
def t1_whitelist():
    print("[1] 白名单：只读工具才可缓存")
    check("read_file 可缓存", C.is_cacheable("read_file"))
    check("list_dir 可缓存", C.is_cacheable("list_dir"))
    check("web_fetch 可缓存", C.is_cacheable("web_fetch"))
    check("run_shell 不可缓存", not C.is_cacheable("run_shell"))
    check("write_file 不可缓存", not C.is_cacheable("write_file"))


# ── 2. 命中复用 ─────────────────────────────────────────
def t2_hit():
    print("[2] 同回合同参数：第二次复用，不重复执行")
    _CALLS["probe"] = 0
    with _Env():
        load_builtin()
        _register()
        a = R.execute("_cache_probe", {"p": "x"})
        b = R.execute("_cache_probe", {"p": "x"})
        check("只执行一次", _CALLS["probe"] == 1, _CALLS["probe"])
        check("第一次是原结果", a == "value-x", a)
        check("第二次带 [缓存] 说明", "[缓存]" in b and "value-x" in b, b)
        different = R.execute("_cache_probe", {"p": "y"})
        check("参数不同不复用", _CALLS["probe"] == 2 and "[缓存]" not in different,
              (_CALLS["probe"], different))


# ── 3. 副作用工具清空缓存 ───────────────────────────────
def t3_invalidate():
    print("[3] 非白名单工具执行 -> 缓存失效")
    _CALLS["probe"] = 0
    with _Env():
        load_builtin()
        _register()
        R.execute("_cache_probe", {"p": "z"})
        R.execute("_cache_probe", {"p": "z"})
        check("复用后只执行一次", _CALLS["probe"] == 1)
        R.execute("_side_probe", {})
        check("副作用工具后缓存清空", C.stats()["entries"] == 0, C.stats())
        R.execute("_cache_probe", {"p": "z"})
        check("清空后重新执行", _CALLS["probe"] == 2, _CALLS["probe"])


# ── 4. 回合切换 / 关闭 / 错误不缓存 ─────────────────────
def t4_misc():
    print("[4] 回合切换清空；关闭开关不缓存；错误结果不缓存")
    _CALLS["probe"] = 0
    with _Env():
        load_builtin()
        _register()
        R.execute("_cache_probe", {"p": "q"})
        R.execute("_cache_probe", {"p": "q"})
        check("同回合复用", _CALLS["probe"] == 1)
        STATE["turn_id"] = "turn-cache-2"
        R.execute("_cache_probe", {"p": "q"})
        check("换回合后不再命中", _CALLS["probe"] == 2, _CALLS["probe"])

    with _Env():
        os.environ["XLLY_TOOL_CACHE"] = "0"
        load_builtin()
        _register()
        _CALLS["probe"] = 0
        R.execute("_cache_probe", {"p": "off"})
        out = R.execute("_cache_probe", {"p": "off"})
        check("关闭后每次都执行", _CALLS["probe"] == 2, _CALLS["probe"])
        check("关闭后没有 [缓存]", "[缓存]" not in out, out)

    with _Env():
        load_builtin()
        _register()
        _CALLS["err"] = 0
        R.execute("_err_probe", {})
        R.execute("_err_probe", {})
        check("错误结果不缓存", _CALLS["err"] == 2, _CALLS["err"])


def main():
    print("[*] 回合内只读结果复用（离线）")
    t1_whitelist()
    t2_hit()
    t3_invalidate()
    t4_misc()
    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "、".join(FAILS)))
        return 1
    print("工具结果缓存测试全部通过（离线）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
