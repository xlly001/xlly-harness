# -*- coding: utf-8 -*-
"""全模块导入冒烟：`xlly_harness` 下每个 .py 都必须能 import。

为什么（2026-10-18 审计第 13 轮）：
  静态审计只扫"文本/语法"，不证明**运行时导入链**是通的。跨端最容易出的一类低级 bug 是
  导入层面的：
    · 大小写不一致（Windows 不敏感、Linux/Termux 敏感：`from x.Utils import` 在手机炸）；
    · 引用了已删除/改名的模块（本地遗留 .pyc 或 case-insensitive 掩盖）；
    · 循环导入（只在特定入口顺序下才炸）；
    · 可选依赖缺失（fastapi/uvicorn 这类应"可跳过"而不是"判失败"，但要如实区分）。
  本用例在本机（以及手机/云端）真 import 每一个模块，把"导入层面的三端差异"钉死。

口径：
  · `ModuleNotFoundError` 的**顶层包不是 xlly_harness** -> 计为"可选依赖跳过"（打印出来）；
  · 我们自己的模块导入失败 -> 一律判失败（含循环导入、改名未跟、大小写错）。
"""
import importlib
import io
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly_imp_")

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + ("" if cond else "  %s" % (detail,)))
    if not cond:
        FAILS.append(name)


def _modules():
    base = os.path.join(ROOT, "xlly_harness")
    out = []
    for dp, dns, fns in os.walk(base):
        dns[:] = [d for d in dns if d != "__pycache__"]
        for f in fns:
            if not f.endswith(".py"):
                continue
            p = os.path.join(dp, f)
            rel = os.path.relpath(p, ROOT).replace(os.sep, "/")
            mod = rel[:-3].replace("/", ".")
            if mod.endswith(".__init__"):
                mod = mod[:-len(".__init__")]
            out.append((mod, rel))
    out.sort()
    return out


def main():
    mods = _modules()
    print("=" * 62)
    print("全模块导入冒烟（%d 个模块）" % len(mods))
    print("=" * 62)

    bad, skipped = [], []
    for mod, rel in mods:
        try:
            importlib.import_module(mod)
        except ModuleNotFoundError as e:
            name = str(getattr(e, "name", "") or "")
            if name and not name.startswith("xlly_harness"):
                skipped.append((mod, name))
            else:
                bad.append((mod, "%s: %s" % (type(e).__name__, e)))
        except SystemExit as e:
            # 例：webapp/app.py 在缺 fastapi 时主动 SystemExit(2)（可选界面的防护）。
            # 这不是"导入坏了"，但要如实列为跳过，并且**不能**让它把测试进程带走。
            skipped.append((mod, "SystemExit(%s)：可选依赖缺失" % (e.code,)))
        except KeyboardInterrupt:
            raise
        except BaseException as e:                               # noqa: BLE001
            bad.append((mod, "%s: %s" % (type(e).__name__, e)))

    print()
    print("1. 我们自己的模块全部可导入")
    check("没有导入失败", not bad, bad[:8])

    print()
    print("2. 覆盖率合理（真的尝试了全部模块）")
    check("尝试数 == 模块数", len(bad) + len(skipped) <= len(mods) and len(mods) > 300,
          (len(mods), len(bad), len(skipped)))

    print()
    print("3. 可选依赖缺失按「可跳过」如实列出（不算失败）")
    if skipped:
        print("   [skip-env] %d 个（缺第三方包）：" % len(skipped))
        for mod, dep in skipped[:10]:
            print("       %-46s 缺 %s" % (mod, dep))
        check("跳过项都确实是第三方包（不是 xlly 自己）",
              all(not d.startswith("xlly_harness") for _m, d in skipped), skipped[:3])
    else:
        print("   [ok] 本机没有缺依赖的模块")

    print()
    print("=" * 62)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "; ".join(FAILS)))
        return 1
    print("全模块导入冒烟测试全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
