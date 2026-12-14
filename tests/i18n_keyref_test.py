#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""i18n 字面量 key 存在性门禁（原 `i18n_registry_test.py` 断言⑤ 的独立门禁）。

为什么必须独立
--------------
⑤（代码里 `t("...")` 的字面量 key 必须已注册）与 ①（中文硬编码棘轮）同处
`i18n_registry_test.py`。① 一旦被并发未提交改动顶红，整个套件退出码为 1，⑤ 的
保护**一起失效**——事实上它现在就被登记在 `run_quick.py` 的欠账表里，QUICK 根本
不跑。把 ⑤ 拆出来的理由不是「多一层保护」，而是「让已有的保护真正生效」：

  * ⑤ 的结论只取决于「代码字面量 key ⊆ 注册表」，与中文硬编码存量无关；
  * 单跑 ≈8s（1100+ 文件 AST），比整包 44s 便宜 5 倍；
  * 判据只有一条：`undefined` 为空。盲区（首参非字面量）只打印计数，另立棘轮。

与原套件的关系
--------------
**并存**，不替代。原 `i18n_registry_test.py` 的六条断言一条未改、⑤ 也未删；
本文件只把「⑤ 的判据」搬到独立入口，让它在 ① 变红时仍能发出自己的声音。
「将来是否删原套件的 ⑤」属单独决策，不在本笔范围。

扫描范围（有实测支撑，不是猜）
------------------------------
* 纳入 `xlly_harness/`：产品代码，580 处字面量引用。
* 纳入 `scripts/`：60 处引用、0 未定义，**免费**。
* 不纳入 `tests/`：3 处未定义全是负向自检夹具
  （`no.such.key` @ tui_i18n_test.py:86、`_selfcheck.tw_only/tw_en` @
  i18n_zh_simplified_test.py:184,187），纳入即首日误报。

防假绿
------
`literal_refs` 低于 `MIN_REFS` 直接判红：扫描器被改坏（返回空）时，
「undefined 为空」是必然结果，没有分母的绿等于没测。

用法
----
    python tests/i18n_keyref_test.py              # 正常运行
    python tests/i18n_keyref_test.py --verbose    # 额外打印盲区明细
    python tests/i18n_keyref_test.py --roots DIR  # 仅用于自证注入，正常运行不要带

退出码：0 = 通过；1 = 有未注册 key / 分母不足 / 证据不全。
"""
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT  # noqa: E402

if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from xlly_harness import i18n_registry as R  # noqa: E402

VERBOSE = "--verbose" in sys.argv[1:]

#: 分母下限：今天的实测值是 640（xlly_harness 580 + scripts 60）。
#: 低于它说明扫描器/根目录配置坏了，此时「0 未定义」不可信。
MIN_REFS = 600

#: 默认扫描面：产品代码 + 脚本。测试目录刻意不纳入（见模块 docstring）。
DEFAULT_ROOTS = ("xlly_harness", "scripts")

FAILS = []


def check(name, cond, detail=""):
    if cond:
        print("[ok] %s" % name)
    else:
        FAILS.append(name)
        print("[!!] %s  %s" % (name, detail))


def _roots_from_argv():
    """`--roots DIR [DIR ...]` 覆盖默认扫描面，仅供自证注入使用。

    允许一个 `--roots` 后面跟多个目录，连续的非 `-` 开头参数都算路径。
    """
    roots, take = [], False
    for arg in sys.argv[1:]:
        if arg == "--roots":
            take = True
            continue
        if arg.startswith("-"):
            take = False
            continue
        if take:
            roots.append(arg)
    return [os.path.abspath(r) for r in roots] or [
        os.path.join(ROOT, r) for r in DEFAULT_ROOTS]


def _git_evidence():
    """门禁计数必须带时点证据；取不到就判红，不静默当通过。"""
    def _run(where):
        try:
            out = subprocess.run(["git", "rev-parse", "--short", "HEAD"],
                                 cwd=where, capture_output=True, text=True,
                                 timeout=10)
            return out.stdout.strip() if out.returncode == 0 else ""
        except Exception:                                    # noqa: BLE001
            return ""
    dirty = ""
    try:
        out = subprocess.run(["git", "status", "--porcelain"], cwd=ROOT,
                             capture_output=True, text=True, timeout=20)
        dirty = len([ln for ln in out.stdout.splitlines() if ln.strip()])
    except Exception:                                        # noqa: BLE001
        dirty = None
    outer = os.path.dirname(os.path.abspath(ROOT))
    return {"root": _run(ROOT), "outer": _run(outer) if os.path.isdir(outer) else "",
            "dirty": dirty}


def main():
    roots = _roots_from_argv()
    cat = R.catalog()
    und = R.undefined_keys(roots)

    print("i18n 字面量 key 门禁 @ %s" % ROOT)
    print("扫描根：%s" % ", ".join(os.path.basename(r.rstrip("\\/")) for r in roots))
    print("注册表 %d key；字面量引用 %d 处；未定义 %d；无兜底 %d；盲区 %d"
          % (len(cat), und["literal_refs"], len(und["undefined"]),
             len(und["without_default"]), len(und["blind_spots"])))

    # 分母：扫描器坏掉/根目录配错时，「0 未定义」是假绿。
    check("分母足够（字面量引用 ≥ %d，实测 %d）"
          % (MIN_REFS, und["literal_refs"]),
          und["literal_refs"] >= MIN_REFS, "扫描面疑似失效")

    for item in und["undefined"]:
        locs = ", ".join("%s:%s" % (r["path"], r["line"])
                         for r in item["refs"][:4])
        print("    未注册 %-44s %-10s %s"
              % (item["key"],
                 "NO-DEFAULT" if not item["has_default"] else "fallback",
                 locs))
    check("代码里的字面量 key 全部已注册（缺一即红）",
          not und["undefined"],
          "%d 个未注册：%s" % (len(und["undefined"]),
                              [d["key"] for d in und["undefined"]][:6]))

    # 盲区只记账不判定：132 条里 92 条是「首参=本函数形参」的转发管道，
    # 直接按 0 断言会首日就红，且红得没有意义。棘轮另立一项。
    print("盲区（首参非字面量）：%d 处 / %d 文件（不判定，待棘轮）"
          % (len(und["blind_spots"]),
             len({b["path"] for b in und["blind_spots"]})))
    if VERBOSE:
        for spot in und["blind_spots"]:
            print("    blind %s:%s  %s"
                  % (spot["path"], spot["line"], spot["expr"]))

    ev = _git_evidence()
    print("证据：子仓 %s；外仓 %s；脏文件 %s"
          % (ev["root"] or "n/a", ev["outer"] or "n/a",
             "n/a" if ev["dirty"] is None else ev["dirty"]))
    check("证据完整（HEAD 可读、脏文件数可读）",
          bool(ev["root"]) and ev["dirty"] is not None)

    print("")
    print("结论：%s（%d 项失败）"
          % ("通过" if not FAILS else "不通过", len(FAILS)))
    return 0 if not FAILS else 1


if __name__ == "__main__":
    sys.exit(main())
