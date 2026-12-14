#!/usr/bin/env python3
"""xlly eval 基准：给 agent 的工程健康度打分。

为什么要它
----------
改代码之前和之后，需要一个数字来判断「是变好了还是变坏了」。
没有 eval，所有优化都只能靠感觉，也没有回归防线。

两层设计
--------
  静态层（默认，免费，秒级）  ：对代码库做结构性断言，不调模型。
  动态层（--live，有成本）    ：真实跑一批任务，断言输出与工具调用。

用法
----
    python3 tests/eval/run_eval.py             # 静态层
    python3 tests/eval/run_eval.py --live      # 追加真实任务（会调模型、产生费用）
    python3 tests/eval/run_eval.py --save      # 把本次分数存进历史
    python3 tests/eval/run_eval.py --trend     # 只看历史趋势
"""
import argparse
import datetime
import glob
import importlib
import json
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

HISTORY = os.path.expanduser("~/.xlly_harness/eval_history.jsonl")

CHECKS = []


def check(name):
    def deco(fn):
        CHECKS.append((name, fn))
        return fn
    return deco


def _run(cmd, timeout=120):
    return subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True,
                          timeout=timeout, shell=isinstance(cmd, str))


# ── 静态层 ──────────────────────────────────────────────────────────
@check("语法编译全过")
def c_compile():
    r = _run([sys.executable, "-m", "compileall", "-q", "xlly_harness"], timeout=180)
    if r.returncode == 0:
        return True, ""
    tail = (r.stdout or r.stderr or "").strip().splitlines()[-3:]
    return False, " / ".join(tail)


@check("核心模块可导入")
def c_import():
    mods = [
        "xlly_harness.agent.loop", "xlly_harness.tools.registry",
        "xlly_harness.memory.episodic", "xlly_harness.memory.rag",
        "xlly_harness.storage.jobs", "xlly_harness.safety.sentinel",
        "xlly_harness.safety.permission", "xlly_harness.trace.recorder",
        "xlly_harness.skills", "xlly_harness.growth.auto_learn",
    ]
    bad = []
    for m in mods:
        try:
            importlib.import_module(m)
        except Exception as e:
            bad.append("%s: %s" % (m, e))
    return not bad, " / ".join(bad)[:220]


@check("工具注册数 >= 200")
def c_tool_count():
    # [D5.2] 去 shell 依赖：原实现 `grep -rn '@tool(' | wc -l` 依赖 POSIX 工具链，
    # Windows 上没有 grep/wc 直接判 0 分。改 ast 静态扫描（x_tools/tools.py 里
    # 每有一个 `@tool(` 装饰器计一次，含多行写法），与 no_new_deps_test 同源。
    n = 0
    import ast as _ast
    for root, _dirs, files in os.walk(os.path.join(ROOT, "xlly_harness")):
        for fn in files:
            if not fn.endswith(".py"):
                continue
            p = os.path.join(root, fn)
            try:
                src = open(p, "r", encoding="utf-8", errors="replace").read()
                tree = _ast.parse(src)
            except Exception:
                continue
            for node in _ast.walk(tree):
                if isinstance(node, _ast.Call):
                    f = node.func
                    if isinstance(f, _ast.Attribute):
                        if f.attr == "tool" or (
                            isinstance(f.value, _ast.Name)
                            and f.value.id in ("tool", "register")
                            and f.attr == "tool"):
                            n += 1
                    elif isinstance(f, _ast.Name) and f.id == "tool":
                        # @tool("name", ...) 装饰器 / tool(...) 直调：
                        # func 是 Name 不是 Attribute，此前漏掉导致统计为 0
                        n += 1
    return n >= 200, "实际 %d" % n


@check("pyproject 入口点全部可解析")
def c_entrypoints():
    try:
        txt = open(os.path.join(ROOT, "pyproject.toml"), encoding="utf-8").read()
    except OSError as e:
        return False, str(e)
    insec = False
    bad = []
    for line in txt.splitlines():
        s = line.strip()
        if s.startswith("["):
            insec = s.startswith("[project.scripts]")
            continue
        if not insec or not s or s.startswith("#") or "=" not in s:
            continue
        target = s.split("=", 1)[1].strip().strip('"').strip("'")
        if ":" not in target:
            continue
        mod, attr = target.split(":", 1)
        try:
            m = importlib.import_module(mod)
            if not hasattr(m, attr):
                bad.append("%s 缺 %s" % (mod, attr))
        except Exception as e:
            bad.append("%s: %s" % (mod, e))
    return not bad, " / ".join(bad)[:220]


@check("关键子系统目录齐全")
def c_subsystems():
    need = [
        "agent", "tools", "server", "cli", "safety", "memory", "skills",
        "growth", "trace", "storage", "boot", "events", "scheduler",
        "workflow", "llm", "persona", "web", "mcp",
    ]
    missing = [d for d in need
               if not os.path.isdir(os.path.join(ROOT, "xlly_harness", d))]
    return not missing, "缺: %s" % ",".join(missing)


@check("安全模块齐全")
def c_safety():
    need = ["permission.py", "sentinel.py", "classifier.py", "guard.py"]
    missing = [f for f in need
               if not os.path.exists(os.path.join(ROOT, "xlly_harness", "safety", f))]
    return not missing, "缺: %s" % ",".join(missing)


@check("测试文件数 >= 15")
def c_tests():
    files = glob.glob(os.path.join(ROOT, "tests", "**", "*_test.py"), recursive=True)
    files += glob.glob(os.path.join(ROOT, "tests", "*test*.py"))
    n = len(set(files))
    return n >= 15, "实际 %d" % n


@check("测试入口存在且可执行")
def c_runner():
    p = os.path.join(ROOT, "run_tests.sh")
    return os.path.exists(p), "" if os.path.exists(p) else "run_tests.sh 不存在"


@check("渲染块审计通过")
def c_block_audit():
    p = os.path.join(ROOT, "tests", "block_audit.py")
    if not os.path.exists(p):
        return False, "block_audit.py 不存在"
    r = _run([sys.executable, p], timeout=120)
    return r.returncode == 0, ((r.stdout or r.stderr or "").strip().splitlines() or [""])[-1]


@check("无未加 try 的裸 except")
def c_bare_except():
    # [D5.2] 去 shell 依赖：原实现 `grep -rnE '^[[:space:]]*except[[:space:]]*:' | wc -l`
    # Windows 上不可用。改 ast：找 ExceptionHandler 的 type 为 None 的（真裸 except）。
    # `except Exception:` 不算裸（有类型），与项目"宽泛 except 只减不增"的棘轮口径一致。
    n = 0
    import ast as _ast
    for root, _dirs, files in os.walk(os.path.join(ROOT, "xlly_harness")):
        for fn in files:
            if not fn.endswith(".py"):
                continue
            p = os.path.join(root, fn)
            try:
                src = open(p, "r", encoding="utf-8", errors="replace").read()
                tree = _ast.parse(src)
            except Exception:
                continue
            for node in _ast.walk(tree):
                if isinstance(node, _ast.ExceptHandler) and node.type is None:
                    n += 1
    return n == 0, "真裸 except %d 处" % n


@check("git 仓库健康（有提交）")
def c_git():
    r = _run("git rev-list --count HEAD")
    try:
        n = int((r.stdout or "0").strip())
    except ValueError:
        n = 0
    return n > 0, "%d 次提交" % n


# ── 动态层（可选）────────────────────────────────────────────────────
LIVE_TASKS = [
    {"id": "hello", "prompt": "只回复两个字：收到",
     "expect": lambda out: bool(out and out.strip())},
    {"id": "time", "prompt": "现在几点？只回时间",
     "expect": lambda out: bool(out and out.strip())},
]


def run_live():
    """真实调用模型跑任务。失败不抛异常，只记为 0 分。"""
    results = []
    try:
        from xlly_harness.llm import client as llm
    except Exception as e:
        return results + [{"id": "live_import", "ok": False, "note": str(e)[:120]}]
    for t in LIVE_TASKS:
        try:
            out = ""
            fn = getattr(llm, "simple_chat", None) or getattr(llm, "chat", None)
            if fn is None:
                results.append({"id": t["id"], "ok": False, "note": "无可用调用入口"})
                continue
            try:
                out = fn(t["prompt"])
            except TypeError:
                out = fn([{"role": "user", "content": t["prompt"]}])
            if isinstance(out, dict):
                out = out.get("content") or ""
            ok = t["expect"](str(out))
            results.append({"id": t["id"], "ok": ok, "note": str(out)[:80]})
        except Exception as e:
            results.append({"id": t["id"], "ok": False, "note": str(e)[:120]})
    return results


def score_history(row):
    try:
        with open(HISTORY, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")
        return True
    except OSError:
        return False


def show_trend():
    if not os.path.exists(HISTORY):
        print("还没有历史记录（用 --save 存一次就有了）")
        return
    rows = []
    for line in open(HISTORY, encoding="utf-8"):
        line = line.strip()
        if not line:
            continue
        try:
            rows.append(json.loads(line))
        except ValueError:
            pass
    print("=== eval 历史趋势 ===")
    for r in rows[-20:]:
        bar = "#" * int(r.get("score", 0) / 5)
        print("  %-19s  %5.1f%%  %s" % (r.get("ts", "")[:19], r.get("score", 0), bar))
    if len(rows) >= 2:
        d = rows[-1].get("score", 0) - rows[-2].get("score", 0)
        print("  相比上次: %+.1f%%" % d)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--live", action="store_true", help="追加真实模型任务（有成本）")
    ap.add_argument("--save", action="store_true", help="把分数存进历史")
    ap.add_argument("--trend", action="store_true", help="只打印历史趋势")
    ap.add_argument("--json", action="store_true", help="以 JSON 输出结果")
    args = ap.parse_args()

    if args.trend:
        show_trend()
        return 0

    passed, detail = 0, []
    for name, fn in CHECKS:
        try:
            ok, note = fn()
        except Exception as e:
            ok, note = False, "检查自身异常: %s" % e
        passed += 1 if ok else 0
        detail.append({"name": name, "ok": bool(ok), "note": note})
        print("  %s %-24s %s" % ("[ok]  " if ok else "[!!]  ", name, note))

    live = run_live() if args.live else []
    total = len(CHECKS) + len(live)
    passed += sum(1 for r in live if r.get("ok"))
    for r in live:
        print("  %s %-24s %s" % ("[ok]  " if r.get("ok") else "[!!]  ",
                                 "live/" + r["id"], r.get("note", "")))

    score = round(100.0 * passed / max(total, 1), 1)
    print()
    print("  总分 %.1f%%  (%d/%d)" % (score, passed, total))

    row = {"ts": datetime.datetime.now().isoformat(), "score": score,
           "passed": passed, "total": total,
           "checks": detail, "live": live}
    if args.save:
        print("  已存档:", HISTORY if score_history(row) else "写入失败")
    if args.json:
        print(json.dumps(row, ensure_ascii=False))
    return 0 if score >= 90 else 1


if __name__ == "__main__":
    sys.exit(main())
