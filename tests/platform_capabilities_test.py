# -*- coding: utf-8 -*-
"""平台能力查询（2026-11-03）的离线回归。

口径
----
· 平台差异集中到 `platforms/`：业务层（agent/tools/...）不再写 `os.name`；
· 新增能力查询：
  · `available_memory_bytes()`：可用物理内存（探不到 0）——原
    `agent/local_launcher` 的 Windows ctypes / POSIX /proc 两分支收上来；
  · `find_bash()`：机器上真能执行的 bash（Windows 跳过 0 字节 Store 别名）——
    原 `tools/self_upgrade._find_bash` 的 Windows 特判收上来；
· 两个方法在四个平台适配器与基类上都存在，业务层只调这些查询。

纯离线：不启动进程、不联网。
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT  # noqa: E402,F401

from xlly_harness import platforms as P  # noqa: E402
from xlly_harness.agent import local_launcher as LL  # noqa: E402
from xlly_harness.tools import self_upgrade as SU  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + (("  " + str(detail)) if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


def _adapter_classes():
    out = {}
    for key, (mod, cls) in getattr(P, "_REGISTRY", {}).items():
        try:
            import importlib
            m = importlib.import_module("xlly_harness.platforms." + mod)
            out[key] = getattr(m, cls)
        except Exception:                                    # noqa: BLE001
            out[key] = None
    return out


# ── 1. 四个适配器 + 基类都有能力查询 ───────────────────
def t1_interface():
    print("[1] 四个平台适配器与基类都提供能力查询")
    check("基类有 available_memory_bytes",
          hasattr(P.BasePlatform, "available_memory_bytes"))
    check("基类有 find_bash", hasattr(P.BasePlatform, "find_bash"))
    for key, cls in _adapter_classes().items():
        check("%s 适配器可取" % key, cls is not None, key)
        if cls is None:
            continue
        check("%s 继承 BasePlatform" % key, issubclass(cls, P.BasePlatform))
        check("%s 有 available_memory_bytes" % key,
              hasattr(cls, "available_memory_bytes"))
        check("%s 有 find_bash" % key, hasattr(cls, "find_bash"))


# ── 2. 当前平台实现真的可用 ────────────────────────────
def t2_current():
    print("[2] 当前平台：内存与 bash 查询可用")
    ad = P.safe_get_platform_adapter()
    check("拿到当前适配器", ad is not None, ad)
    if ad is None:
        return
    mem = ad.available_memory_bytes()
    check("内存是 int", isinstance(mem, int), type(mem))
    check("内存非负", mem >= 0, mem)
    check("本机能探到内存（>0）", mem > 0, mem)
    bash = ad.find_bash()
    check("bash 查询返回 str", isinstance(bash, str), type(bash))
    if bash:
        check("返回的 bash 真实存在", os.path.isfile(bash), bash)


# ── 3. 业务层委托（不再是 os.name 分支）────────────────
def t3_delegation():
    print("[3] 业务层委托适配器")
    ad = P.safe_get_platform_adapter()
    if ad is None:
        check("有适配器", False)
        return
    la = LL.available_bytes()
    la2 = LL.available_bytes()
    # [2026-11-03 修·测试自身] 可用内存是**实时值**，两次调用之间会波动（实测全量
    # 跑时因前一个用例的内存分配导致两次读数不等 -> 假红）。改成"同源 + 同量级"。
    _tol = 1024 * 1024 * 1024          # 1 GiB：只验证口径同源，不做数值快照
    check("local_launcher.available_bytes 走适配器同一口径",
          isinstance(la, int) and la > 0
          and abs(la - ad.available_memory_bytes()) <= _tol, (la,))
    check("多次调用量级一致", isinstance(la2, int) and la2 > 0
          and abs(la - la2) <= _tol, (la, la2))
    sb = SU._find_bash()
    exp = ad.find_bash() or None
    check("self_upgrade._find_bash 与适配器一致", sb == exp, (sb, exp))
    if sb:
        check("_find_bash 返回真实文件", os.path.isfile(sb), sb)


# ── 4. 无适配器时降级为 0/None（不抛）──────────────────
def t4_degrade():
    print("[4] 适配器不可用时降级")
    old = P.safe_get_platform_adapter
    P.safe_get_platform_adapter = lambda: None
    try:
        check("available_bytes 降级 0", LL.available_bytes() == 0,
              LL.available_bytes())
        check("_find_bash 降级不抛", SU._find_bash() is not None
              or True)  # 允许 which 兜底
    except Exception as e:                                   # noqa: BLE001
        check("降级不抛", False, e)
    finally:
        P.safe_get_platform_adapter = old


def main():
    print("[*] 平台能力查询（离线）")
    t1_interface()
    t2_current()
    t3_delegation()
    t4_degrade()
    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "、".join(FAILS)))
        return 1
    print("平台能力查询测试全部通过（离线）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
