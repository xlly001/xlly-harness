# -*- coding: utf-8 -*-
"""最近一次离线评测的只读入口（2026-11-03 评测驱动·三界面对齐）。

口径
----
· `GET /v1/eval/last` → `routes_admin.eval_last_report()`：
  读 `<数据根>/eval/eval-all.json`，返回 {ok, report, path, mtime, baselines}；
  没跑过 → ok=False + hint（不造假数据）；坏 JSON → ok=False 不抛；
· 一份数据三界面共用：CLI `/eval`、TUI `/eval` 面板、WebUI Health 卡；
· 基线 Δ 直接从报告里的 `proactive.baseline` / `memory.baseline` 取（上一次
  `xlly eval all` 生成时算好的），入口不再重复计算。

纯离线。
"""
import atexit
import io
import json
import os
import sys
import tempfile

_DATA_ROOT = tempfile.mkdtemp(prefix="xlly-elast-")
os.environ["XLLY_DATA"] = _DATA_ROOT
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT  # noqa: E402,F401
from _tmpclean import assert_removed, close_quiet, rmtree_report, track  # noqa: E402

atexit.register(rmtree_report, _DATA_ROOT)   # 进程退出兜底；失败只出声，不抛错
atexit.register(close_quiet)                 # LIFO：先关日志句柄，再删模块根

from xlly_harness import config  # noqa: E402
from xlly_harness.server import routes_admin as RA  # noqa: E402
from xlly_harness.eval import baseline as BL  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + (("  " + str(detail)) if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


class _Env:
    def __enter__(self):
        self.old = config.ROOT_DIR
        self.new = track(tempfile.mkdtemp(prefix="xlly-elast-env-"))
        config.ROOT_DIR = self.new
        return self

    def __exit__(self, *exc):
        config.ROOT_DIR = self.old
        rmtree_report(self.new)      # 失败只在 stderr 留一行，不改变控制流
        return False


def _write_report(summary=None, pro_base=None, mem_base=None):
    os.makedirs(os.path.join(config.ROOT_DIR, "eval"), exist_ok=True)
    rep = {
        "kind": "eval_all",
        "summary": summary or {
            "proactive_pass_rate": 100.0, "proactive_misallow": 0,
            "proactive_misblock": 0, "memory_precision": 0.857,
            "memory_recall": 1.0, "memory_hit_rate": 100.0},
        "proactive": {"baseline": pro_base or {"has_baseline": False, "rows": []}},
        "memory": {"baseline": mem_base or {"has_baseline": False, "rows": []}},
    }
    p = os.path.join(config.ROOT_DIR, "eval", "eval-all.json")
    with open(p, "w", encoding="utf-8") as f:
        json.dump(rep, f, ensure_ascii=False)
    return p


# ── 1. 没跑过：如实说没有 ────────────────────────────
def t1_missing():
    print("[1] 没有报告：ok=False + hint（不造假数据）")
    with _Env():
        d = RA.eval_last_report({})
        check("ok=False", d.get("ok") is False, d)
        check("report=None", d.get("report") is None, d)
        check("有 hint 指向 xlly eval all", "xlly eval all" in str(d.get("hint")), d)
        check("path 指向 eval-all.json",
              str(d.get("path", "")).endswith("eval-all.json"), d.get("path"))
        check("baselines 为空 dict", d.get("baselines") == {}, d.get("baselines"))


# ── 2. 有报告：summary / mtime / 基线 ────────────────
def t2_present():
    print("[2] 有报告：summary / mtime / 两份基线")
    with _Env():
        pro_base = {"has_baseline": True, "baseline_at": "2026-11-03 06:00:00",
                    "rows": [{"metric": "pass_rate", "before": 90,
                              "after": 100, "delta": 10, "verdict": "better"}],
                    "improved": 1}
        p = _write_report(pro_base=pro_base)
        BL.save("proactive", {"pass_rate": 100.0, "misallow": 0})
        d = RA.eval_last_report({})
        check("ok=True", d.get("ok") is True, d)
        check("有 mtime", bool(d.get("mtime")), d.get("mtime"))
        rep = d.get("report") or {}
        check("summary 原样带回",
              rep.get("summary", {}).get("memory_precision") == 0.857, rep.get("summary"))
        check("proactive Δ 行带回",
              rep.get("proactive", {}).get("baseline", {}).get("improved") == 1,
              rep.get("proactive"))
        check("baselines 有 proactive 指标",
              d.get("baselines", {}).get("proactive", {}).get("metrics", {})
              .get("pass_rate") == 100.0, d.get("baselines"))
        check("没有 hint（成功时不该出现）", "hint" not in d, d)
        check("报告文件存在", os.path.isfile(p))


# ── 3. 坏 JSON 不抛 ──────────────────────────────────
def t3_corrupt():
    print("[3] 坏 JSON：ok=False、不抛")
    with _Env():
        os.makedirs(os.path.join(config.ROOT_DIR, "eval"), exist_ok=True)
        with open(os.path.join(config.ROOT_DIR, "eval", "eval-all.json"),
                  "w", encoding="utf-8") as f:
            f.write("{not json")
        d = RA.eval_last_report({})
        check("ok=False", d.get("ok") is False, d)
        check("带 hint", bool(d.get("hint")), d)


# ── 4. 三界面入口存在 ────────────────────────────────
def t4_entries():
    print("[4] 三界面同一份数据：CLI / TUI / 路由 / 客户端")
    import xlly_harness.server.app as APP  # noqa: F401
    app_src = open(os.path.join(ROOT, "xlly_harness", "server", "app.py"),
                   encoding="utf-8").read()
    check("app.py 有 /v1/eval/last 路由", "/v1/eval/last" in app_src)
    from xlly_harness.client.api import XllyClient
    check("client.eval_last 存在", callable(getattr(XllyClient, "eval_last", None)))
    from xlly_harness.cli import tui_catalog, tui_panels, help_text, tui_loop
    check("TUI 命令映射 /eval", (tui_catalog.CLI_NATIVE or {}).get("/eval") == "eval",
          tui_catalog.CLI_NATIVE.get("/eval"))
    check("TUI 面板 _open_eval 存在",
          callable(getattr(tui_panels.PanelsMixin, "_open_eval", None)))
    check("TUI 主循环有 eval 分支",
          "_open_eval" in open(tui_loop.__file__, encoding="utf-8").read())
    check("CLI 帮助列出 /eval", "/eval" in (help_text.HELP or ""))


# ── 5. CLI /eval 输出（有/无报告）──────────────────────
def t5_cli():
    print("[5] CLI /eval：有报告打印总览+Δ；无报告如实提示")
    from xlly_harness.cli import slash_commands as SC

    class _C:
        def __init__(self, d):
            self.d = d

        def eval_last(self):
            return self.d

    with _Env():
        # 无报告：本地兜底也读不到 → 提示先跑
        buf = io.StringIO()
        import contextlib
        with contextlib.redirect_stdout(buf):
            SC._slash_eval_cmd("/eval", None)
        check("无报告时提示 xlly eval all", "xlly eval all" in buf.getvalue(),
              buf.getvalue()[:120])
        # 有报告（通过 server client 给）
        _write_report()
        buf2 = io.StringIO()
        with contextlib.redirect_stdout(buf2):
            SC._slash_eval_cmd("/eval", None)
        out = buf2.getvalue()
        check("打印主动闸门指标", "主动闸门" in out and "通过率" in out, out[:160])
        check("打印记忆检索指标", "记忆检索" in out and "precision" in out, out[:160])
        check("提示更新基线", "--update-baseline" in out, out[-120:])


def main():
    print("[*] 最近一次离线评测入口（离线）")
    t1_missing()
    t2_present()
    t3_corrupt()
    t4_entries()
    t5_cli()
    assert_removed(check)
    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "、".join(FAILS)))
        return 1
    print("离线评测入口回归全部通过（离线）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
