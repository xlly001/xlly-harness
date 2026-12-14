# -*- coding: utf-8 -*-
"""启动体检工具：importtime 解析、仓库定位、多次采样统计。

[2026-10-11 新增] 钉死的东西：
  1. importtime 行有**两个 `|`**，按第一个切会解析错（我踩过）——用真实格式做用例；
  2. 仓库定位要能从任意位置往上找（脚本被放到别处也能用）；
  3. **多次采样**必须如实报 min/中位/max：同一台手机两次测量差 3 倍（热节流），
     只报"最好成绩"或只跑一次都会得出错误结论；
  4. 轻量：本套件不真跑冷启动（那是 bench 自己的事），只测纯函数。

运行：python tests/startup_bench_test.py
"""
import importlib.util
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _testpath  # noqa: E402
ROOT = _testpath.ROOT
assert os.path.isdir(os.path.join(ROOT, "xlly_harness")), "仓库根定位失败"

SCRIPT = os.path.join(ROOT, "scripts", "xlly_startup_bench.py")
assert os.path.isfile(SCRIPT), "找不到 scripts/xlly_startup_bench.py"
spec = importlib.util.spec_from_file_location("xlly_startup_bench_mod", SCRIPT)
B = importlib.util.module_from_spec(spec)
spec.loader.exec_module(B)

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name + ("  " + str(detail) if detail else ""))
    if not cond:
        FAILS.append(name)


def t1_parse():
    print("\n[T1] importtime 解析：两个 | 的真实格式")
    text = (
        "import time:        10 |         10 |   os\n"
        "import time:       123 |       1234 |   xlly_harness.config\n"
        "import time:        45 |        679 |   json\n"
        "some unrelated log line\n"
        "import time:       abc |        679 |   broken\n"
    )
    self_us, cum_us = B.parse_importtime(text)
    check("解析出 3 个模块", len(self_us) == 3, self_us)
    check("自身耗时取第一个数", self_us.get("xlly_harness.config") == 123, self_us)
    check("累计耗时取第二个数", cum_us.get("xlly_harness.config") == 1234, cum_us)
    check("无关行与坏行被跳过", "some unrelated log line" not in self_us
          and "broken" not in self_us, self_us)
    empty = B.parse_importtime(None)
    check("空输入安全", empty == ({}, {}), empty)


def t2_find_repo():
    print("\n[T2] 仓库定位：从任意位置往上找")
    check("从脚本自身位置找到仓库", B.find_repo() == os.path.abspath(ROOT),
          (B.find_repo(), ROOT))
    sub = os.path.join(ROOT, "scripts")
    check("从子目录也找到", B.find_repo(sub) == os.path.abspath(ROOT), B.find_repo(sub))
    tmp = os.path.abspath(os.sep)
    check("找不到时给个目录而不是抛", isinstance(B.find_repo(tmp), str))
    os.environ["XLLY_REPO"] = ROOT
    try:
        check("环境变量优先", B.find_repo(tmp) == ROOT, B.find_repo(tmp))
    finally:
        os.environ.pop("XLLY_REPO", None)


def t3_stats():
    print("\n[T3] 采样统计：min/中位/max 都要有（别只报最好成绩）")
    st = B._stats([0.9, 0.5, 0.7])
    check("min", st["min"] == 0.5, st)
    check("中位", st["median"] == 0.7, st)
    check("max", st["max"] == 0.9, st)
    check("样本保留", st["samples"] == [0.5, 0.7, 0.9], st)
    st2 = B._stats([1.0, 2.0])
    check("偶数个样本取中间两数均值", st2["median"] == 1.5, st2)
    check("空样本不炸", B._stats([]) == {}, B._stats([]))


def t4_cases_shape():
    print("\n[T4] 入口清单：与文档/规则里写的名字一致")
    labels = [x[0] for x in B.CASES]
    for must in ("import agent.loop", "import cli.repl", "import server.app",
                 "ensure_loaded()"):
        check("入口含：%s" % must, must in labels, labels)
    check("每条都是 argv 列表", all(isinstance(c, list) and c for _l, c in B.CASES))


def t5_lazy_imports():
    """启动链上不该再出现这几个重模块（把重导入挪进函数后，别又被搬回顶层）。

    [2026-10-11] 机制级护栏：手机端 `import uuid` 10~18ms、`sqlite3` 2~4ms，
    而它们原本都在 `import agent.loop` 的启动链上（本机也同样付这份钱）。
    墙上时间会被热节流搅乱（同一台手机三次差 3 倍），所以这里断言**机制**：
    干净的进程里 import agent.loop 之后，这些模块不应出现在 sys.modules。
    """
    print("\n[T5] 启动链上不该有 uuid / sqlite3（机制级护栏）")
    import subprocess
    code = ("import sys, xlly_harness.agent.loop\n"
            "print('uuid' in sys.modules, 'sqlite3' in sys.modules)")
    p = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True,
                       text=True, encoding="utf-8", errors="replace")
    out = (p.stdout or "").strip()
    check("子进程跑得通", p.returncode == 0, (p.returncode, (p.stderr or "")[-120:]))
    check("启动链上没有 uuid/sqlite3", out == "False False", out)
    # 顺序敏感：先 import agent.loop 再查；若哪天有人把导入搬回顶层，这里立刻红
    code2 = ("import sys, xlly_harness.trace.recorder, xlly_harness.memory.user_model.store\n"
             "print('ok')")
    p2 = subprocess.run([sys.executable, "-c", code2], cwd=ROOT, capture_output=True,
                        text=True, encoding="utf-8", errors="replace")
    check("两个模块本身仍可正常导入", p2.returncode == 0 and "ok" in (p2.stdout or ""),
          (p2.returncode, (p2.stderr or "")[-120:]))


if __name__ == "__main__":
    t1_parse()
    t2_find_repo()
    t3_stats()
    t4_cases_shape()
    t5_lazy_imports()
    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "；".join(FAILS)))
        sys.exit(1)
    print("启动体检工具测试全部通过")
    sys.exit(0)