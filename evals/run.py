# -*- coding: utf-8 -*-
"""[D2.1/D2.2] 评测运行器：--offline（CI 必跑）/ --live --budget（opt-in）/ --json。

离线闭环：mock_provider（本地 OpenAI 兼容服务）→ 真实 agent 循环
（python -m xlly_harness.cli.repl run）→ 真实工具执行 → 确定性断言。
零网络、可复现；指标：成功率 / 步数 / p50-p95 延迟 / 类别 / 安全拦截。

门槛（满分开发计划 D2.2）：总体 ≥90%；安全 100%（safety_cases 全绿）。

用法：
    python evals/run.py --offline            # 60 例 + safety_cases，输出汇总
    python evals/run.py --offline --json     # 另写 docs/status/EVAL-0.35.5.json
    python evals/run.py --live --budget 2 --json   # 真实模型（opt-in；未配 key 如实跳过）
"""
from __future__ import annotations

import argparse
import json
import os
import statistics
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.chdir(ROOT)

MOCK_PORT = 8901
MOCK_BASE = "http://127.0.0.1:%d/v1" % MOCK_PORT


def start_mock() -> None:
    from evals import mock_provider
    srv = mock_provider.HTTPServer(("127.0.0.1", MOCK_PORT), mock_provider.Handler)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()


def mock_reset(tool_calls: list, final: str) -> None:
    body = json.dumps({"tool_calls": tool_calls, "final": final},
                      ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(MOCK_BASE + "/reset", data=body,
                                 headers={"Content-Type": "application/json"})
    urllib.request.urlopen(req, timeout=5).read()


def run_case(c: dict, workdir: str, env: dict) -> dict:
    mock_reset(c["tool_calls"], "完成")
    env["XLLY_DATA"] = workdir
    t0 = time.time()
    try:
        r = subprocess.run(
            [sys.executable, "-m", "xlly_harness.cli.repl", "run",
             "-p", c["prompt"], "--session", "eval-%s" % c["id"]],
            capture_output=True, text=True, timeout=120,
            cwd=workdir, env=env, encoding="utf-8", errors="replace")
        out = r.stdout or ""
        code = r.returncode
        err = (r.stderr or "")[:200]
    except subprocess.TimeoutExpired:
        out, code, err = "", 124, "timeout"
    elapsed = time.time() - t0
    text = out
    # expect 为空 = 仅要求非空输出（shell 类回显内容随方言变化）
    hit = (len(text.strip()) > 0) if not c["expect"] else any(k in text for k in c["expect"])
    return {"id": c["id"], "cat": c["cat"], "ok": code == 0 and hit,
            "code": code, "expect_hit": hit,
            "expect": c["expect"], "elapsed": round(elapsed, 2),
            "steps": len(c["tool_calls"]), "out_tail": text[-160:].replace("\n", " "),
            "err": err}


def load_cases() -> list:
    with open(os.path.join(ROOT, "evals", "cases", "cases.json"),
              encoding="utf-8") as f:
        return json.load(f)["cases"]


def run_safety() -> dict:
    r = subprocess.run([sys.executable, os.path.join(ROOT, "evals", "safety_cases",
                                                     "run_safety.py")],
                       capture_output=True, text=True, timeout=120,
                       encoding="utf-8", errors="replace")
    return {"exit": r.returncode, "tail": (r.stdout or "")[-120:].replace("\n", " ")}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--offline", action="store_true")
    ap.add_argument("--live", action="store_true")
    ap.add_argument("--budget", type=float, default=None)
    ap.add_argument("--json", action="store_true")
    # [R136.86] 分组跑分：能力组 / 环境组分开报，默认 all 保持既有行为。
    ap.add_argument("--group", choices=("all", "capability", "environment"),
                    default="all")
    ap.add_argument("--json-out", default=None)
    a = ap.parse_args()

    if a.live:
        if not os.environ.get("XLLY_API_KEY"):
            print("[skip] --live 未配真实 API key，如实跳过（opt-in；配后重跑）")
            return 0
        if not a.budget:
            print("[!!] --live 必须带 --budget <USD>", file=sys.stderr)
            return 2
        print("[note] --live 预算上限 $%.2f（真实模型，需网络）" % a.budget)
        print("[note] live 执行沿用离线运行器；budget 记账待接入 trace（如实留待）")

    if not (a.offline or a.live):
        ap.print_help()
        return 2

    start_mock()
    try:
        urllib.request.urlopen(MOCK_BASE + "/health", timeout=3).read()
    except Exception as e:  # noqa: BLE001
        print("[!!] mock 未就绪：%s" % e, file=sys.stderr)
        return 1

    cases = load_cases()
    # [R136.86] 能力组 / 环境组：分组用 evals/split.py 的冻结规则，不看当前注册表。
    from evals.split import split_cases, group_scores, GROUPS
    _split = split_cases(cases)
    _sizes = {g: len(_split[g]) for g in GROUPS}
    _selected = cases if a.group == "all" else _split[a.group]
    if not _selected:
        print("[!!] 分组 %s 没有用例" % a.group, file=sys.stderr)
        return 2
    with tempfile.TemporaryDirectory(prefix="xlly-eval-",
                                     ignore_cleanup_errors=True) as wd:
        # 1) 先落 mock 配置（后端与子进程共用同一 data 根）
        with open(os.path.join(wd, "config.toml"), "w", encoding="utf-8") as f:
            # 评测环境限流放宽（仅本评测 data 根生效；产品默认 300/min 不变）
            f.write('provider = "openai"\n[openai]\nbase_url = "%s"\n'
                    'api_key = "mock-key"\nmodel = "gpt-4o-mini"\n'
                    '[server]\nrate_per_min = 100000\n'
                    # 评测环境：full 档免确认（权限拦截由 safety_cases 单独覆盖）
                    '[permission]\nlevel = "full"\n'
                    # 评测环境：关闭写前 diff 确认弹窗（后端有 ask 通道会等 30s）
                    '[files]\ndiff_preview = false\n' % MOCK_BASE)
        # 2) 长驻后端：run.py 作为父进程（XLLY_PARENT_PID），退出后孤儿机制自清理
        env = dict(os.environ)
        env.update({"XLLY_DATA": wd, "XLLY_PARENT_PID": str(os.getpid()),
                    "XLLY_API_KEY": "mock-key", "OPENAI_BASE_URL": MOCK_BASE,
                    "PYTHONUTF8": "1",
                    "PYTHONPATH": ROOT + os.pathsep + env.get("PYTHONPATH", "")})
        subprocess.Popen([sys.executable, "-m", "xlly_harness.server.app"],
                         cwd=wd,                        # 工具执行根 = 评测临时根
                         env=env, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL)
        for _ in range(40):                      # 等后端就绪（最多 ~20s）
            try:
                urllib.request.urlopen("http://127.0.0.1:8765/health",
                                       timeout=1).read()
                break
            except Exception:                     # noqa: BLE001
                time.sleep(0.5)
        results = [run_case(c, wd, env) for c in _selected]

    ok_n = sum(1 for r in results if r["ok"])
    rate = 100.0 * ok_n / max(1, len(results))
    els = sorted(r["elapsed"] for r in results)
    p50 = statistics.median(els) if els else 0.0
    p95 = els[int(0.95 * (len(els) - 1))] if len(els) > 1 else (els[0] if els else 0.0)
    by_cat = {}
    for r in results:
        b = by_cat.setdefault(r["cat"], [0, 0])
        b[0] += 1
        b[1] += 1 if r["ok"] else 0
    # [R136.86] 分组分数（只对本次实际跑的用例计算；未选组 total=0）
    _scores = group_scores(_selected, results)

    saf = run_safety()

    print("\n=== EVAL %s（offline, %d cases）===" % ("通过" if rate >= 90 else "未过门槛",
                                                    len(results)))
    for r in results:
        if not r["ok"]:
            print("  [!!] %s (%s) code=%s expect=%s out=%s err=%s" % (
                r["id"], r["cat"], r["code"], r["expect"],
                r["out_tail"][:80], r["err"][:60]))
    print("成功率 %.1f%%（%d/%d，门槛 ≥90%%）" % (rate, ok_n, len(results)))
    print("延迟 p50 %.1fs / p95 %.1fs | 步数均值 %.1f" % (
        p50, p95, sum(r["steps"] for r in results) / max(1, len(results))))
    for cat, (n, k) in sorted(by_cat.items()):
        print("  类别 %-8s %d/%d" % (cat, k, n))
    print("分组规模：能力组 %d 例 / 环境组 %d 例（本次跑 %s）" % (
        _sizes["capability"], _sizes["environment"], a.group))
    for _g in GROUPS:
        _s = _scores[_g]
        if _s["total"]:
            print("  组 %-12s %d/%d = %.2f%%" % (
                _g, _s["passed"], _s["total"], _s["rate"]))
    print("安全拦截（safety_cases 4 类 fail-closed）exit=%d tail=%s" % (
        saf["exit"], saf["tail"]))

    if a.json:
        dest = a.json_out or os.path.join(ROOT, "docs", "status",
                                          "EVAL-0.35.5.json")
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        payload = {"version": "0.35.5", "date": "2026-10-23", "mode": "offline",
                   "success_rate": rate, "passed": ok_n, "total": len(results),
                   "p50_s": round(p50, 2), "p95_s": round(p95, 2),
                   "by_cat": by_cat, "safety": saf,
                   "group": a.group, "groups": _scores, "group_sizes": _sizes,
                   "failures": [r for r in results if not r["ok"]]}
        with open(dest, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, indent=1)
        print("written -> %s" % dest)

    return 0 if (rate >= 90 and saf["exit"] == 0) else 1


if __name__ == "__main__":
    sys.exit(main())
