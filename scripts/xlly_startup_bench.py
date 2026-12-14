#!/usr/bin/env python3
# -*- coding: utf-8 -*-
r"""启动/导入体检：量"换设备后第一秒"的成本（两端同一份脚本，零模型花费）。

用户口径：**XLLY 是跨设备快速使用 agent** —— 手机（Termux、慢 CPU、慢存储）
上启动到底慢多少、慢在哪，应该有一条命令能回答，而不是靠感觉。

    python scripts/xlly_startup_bench.py                 # 本机
    python scripts/xlly_startup_bench.py --top 16 --repeat 3
    # 手机：同一份脚本（仓库内）直接跑，或由 U盘 侧 adb 调用

测量口径：
  · 冷启动：每个入口单起一个进程计时，重复 N 次取**最好**成绩（排除偶发抖动）；
  · importtime：`python -X importtime` 的 stderr，按"自身耗时/累计"聚合，找出真正贵的模块；
  · 只测量、不改任何东西。
"""
import argparse
import os
import subprocess
import sys
import time

CASES = [
    ("import agent.loop", ["-c", "import xlly_harness.agent.loop"]),
    ("import cli.repl", ["-c", "import xlly_harness.cli.repl"]),
    ("import server.app", ["-c", "import xlly_harness.server.app"]),
    ("ensure_loaded()", ["-c", "from xlly_harness.tools import ensure_loaded; ensure_loaded()"]),
]


def find_repo(start: str = "") -> str:
    """往上找带 xlly_harness/ 的目录（脚本放哪、从哪跑都能定位）。"""
    env = os.environ.get("XLLY_REPO") or ""
    if env and os.path.isdir(os.path.join(env, "xlly_harness")):
        return env
    cur = os.path.abspath(start or os.path.dirname(os.path.abspath(__file__)))
    for _ in range(8):
        if os.path.isdir(os.path.join(cur, "xlly_harness")):
            return cur
        parent = os.path.dirname(cur)
        if parent == cur:
            break
        cur = parent
    return os.getcwd()


def parse_importtime(text: str):
    """把 importtime 输出解析成 (自身耗时表, 累计耗时表)，单位微秒。

    行格式：`import time:  <self> | <cumulative> | <name>`
    （有两个 `|`，按第一个切会解析错 —— 踩过。）
    """
    self_us, cum_us = {}, {}
    for line in str(text or "").splitlines():
        parts = [x.strip() for x in line.split("|")]
        if len(parts) != 3:
            continue
        head, cum, name = parts
        nums = [x for x in head.replace("import time:", "").split() if x.isdigit()]
        if not nums or not cum.isdigit():
            continue
        self_us[name] = int(nums[-1])
        cum_us[name] = int(cum)
    return self_us, cum_us


def _stats(samples):
    """min / 中位 / max（毫秒）。只报一个数会骗人 —— 实测同一台手机两次差 3 倍。"""
    xs = sorted(float(x) for x in samples if x is not None)
    if not xs:
        return {}
    mid = xs[len(xs) // 2] if len(xs) % 2 else (xs[len(xs) // 2 - 1] + xs[len(xs) // 2]) / 2.0
    return {"min": round(xs[0], 2), "median": round(mid, 2), "max": round(xs[-1], 2),
            "samples": [round(x, 2) for x in xs]}


def bench(repo: str, repeat: int = 3):
    """跑每个入口 repeat 次，返回样本统计（不要只取最好成绩）。"""
    out = {}
    for label, cmd in CASES:
        secs, rc, last_err = [], 0, ""
        for _ in range(max(1, repeat)):
            t0 = time.time()
            p = subprocess.run([sys.executable] + cmd, cwd=repo, capture_output=True,
                               text=True, encoding="utf-8", errors="replace")
            secs.append(time.time() - t0)
            rc = p.returncode
            last_err = ((p.stderr or "").strip().splitlines() or [""])[-1]
        st = _stats(secs)
        st.update({"rc": rc, "err": last_err[:80],
                   "seconds": st.get("min")})     # 兼容旧字段：seconds = 最快
        out[label] = st
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(add_help=True)
    ap.add_argument("--top", type=int, default=14, help="列前几个最贵模块")
    ap.add_argument("--repeat", type=int, default=3,
                    help="每项重复次数（默认 3；会报 min/中位/max，别只看最快）")
    ap.add_argument("--repo", default="", help="仓库目录（默认自动找）")
    ap.add_argument("--json", action="store_true", help="输出 JSON")
    ap.add_argument("--entry", default="ensure_loaded()",
                    help="用 importtime 剖析哪个入口（默认 ensure_loaded()）")
    args = ap.parse_args(argv)

    repo = args.repo or find_repo()
    res = bench(repo, args.repeat)
    prof_cmd = next((c for lbl, c in CASES if lbl == args.entry), CASES[3][1])
    p = subprocess.run([sys.executable, "-X", "importtime"] + prof_cmd, cwd=repo,
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    self_us, cum_us = parse_importtime(p.stderr)
    xlly = sorted([(m, u) for m, u in cum_us.items() if m.startswith("xlly_harness")],
                  key=lambda kv: -kv[1])[:8]
    report = {"platform": sys.platform, "python": sys.version.split()[0], "repo": repo,
              "entry": args.entry, "entries": res,
              "top_self": sorted(self_us.items(), key=lambda kv: -kv[1])[:args.top],
              "xlly_cumulative": xlly,
              "module_count": len(self_us),
              "self_total_ms": round(sum(self_us.values()) / 1000.0, 1)}
    if args.json:
        import json
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0

    print("平台 %s ｜ python %s" % (report["platform"], report["python"]))
    print("仓库 %s" % repo)
    print("== 冷启动（每项 %d 次：最快/中位/最慢）==" % max(1, args.repeat))
    for label, _ in CASES:
        r = res.get(label) or {}
        flag = "" if r.get("rc") == 0 else "  [rc=%s] %s" % (r.get("rc"), r.get("err"))
        print("  %-18s %5.2f / %5.2f / %5.2f s%s"
              % (label, r.get("min") or 0, r.get("median") or 0, r.get("max") or 0, flag))
    print("  说明：单次数字会骗人（实测同一台手机两次差 3 倍，疑似热节流/缓存）；"
          "看中位数。")
    print("== 导入热点（%s，共 %d 个模块 / 自身合计 %.0f ms）=="
          % (args.entry, report["module_count"], report["self_total_ms"]))
    print("  自身耗时最贵：")
    for mod, us in report["top_self"]:
        print("    %8.1f ms  %s%s" % (us / 1000.0, mod[:52],
                                     " ←xlly" if mod.startswith("xlly_harness") else ""))
    if xlly:
        print("  xlly_harness 累计最贵：")
        for mod, us in xlly:
            print("    %8.1f ms  %s" % (us / 1000.0, mod))
    return 0


if __name__ == "__main__":
    sys.exit(main())