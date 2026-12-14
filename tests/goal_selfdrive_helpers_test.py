# -*- coding: utf-8 -*-
"""selfdrive 段的**唯一读取口径**：语义与容错。

为什么（2026-10-20）：
  原来 `st.get("selfdrive")` 散在 5 个模块（engine / routes_mode / bundle /
  slash_commands / autopilot_tools），写法各不同（有的判 isinstance、有的 `or {}`、
  有的直接下标），缺字段或值损坏时各处的默认值也不一致 —— 这是"两链语义漂移"的温床。
  现在统一走 `goal_mode.state.selfdrive_of()` 等函数，本用例钉住它们的行为：
    1. 取段：非 dict / None / 字符串 一律当空 dict，不抛；
    2. 轮次/上限：坏值当 0，负数当 0，字符串数字能认；
    3. armed：只看真值性（达成后是 False）；
    4. next_step / verify_gap：去空白、截断、坏值当空串；
    5. **状态文件里 selfdrive 被写成字符串时**，CLI `/goal status` 与 `/v1/mode/status`
       都不许崩（以前的直接下标写法会炸）。
"""
import atexit
import json
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly_helpers_")
from _tmpclean import close_quiet, rmtree_report  # noqa: E402
atexit.register(rmtree_report, os.environ["XLLY_DATA"])
atexit.register(close_quiet)  # LIFO：先关日志/独立 SQLite，再删数据根

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + ("" if cond else "  %s" % (detail,)))
    if not cond:
        FAILS.append(name)


def main():
    from xlly_harness.goal_mode import state as S

    print("=" * 62)
    print("selfdrive 段唯一读取口径：语义 + 容错")
    print("=" * 62)

    print()
    print("1. selfdrive_of：永远返回 dict，坏值不抛")
    for bad in (None, {}, {"selfdrive": None}, {"selfdrive": "broken"},
                {"selfdrive": [1, 2]}, "not-a-dict", 123):
        try:
            got = S.selfdrive_of(bad)
            ok = isinstance(got, dict)
        except Exception as e:                                   # noqa: BLE001
            ok, got = False, e
        check("selfdrive_of(%r) -> dict" % (bad,), ok, got)
    good = {"selfdrive": {"round": 3, "armed": True}}
    check("正常值原样返回", S.selfdrive_of(good).get("round") == 3,
          S.selfdrive_of(good))

    print()
    print("2. 轮次/上限：坏值当 0、负数当 0、字符串数字能认")
    check("缺字段 -> 0", S.selfdrive_round({}) == 0)
    check("负数 -> 0", S.selfdrive_round({"selfdrive": {"round": -3}}) == 0)
    check("字符串数字 -> 7", S.selfdrive_round({"selfdrive": {"round": "7"}}) == 7)
    check("乱码 -> 0", S.selfdrive_round({"selfdrive": {"round": "x"}}) == 0)
    check("上限缺省 -> default",
          S.selfdrive_max_rounds({}, 20) == 20)
    check("上限 0 -> default", S.selfdrive_max_rounds(
        {"selfdrive": {"max_rounds": 0}}, 9) == 9)
    check("上限正常 -> 值", S.selfdrive_max_rounds(
        {"selfdrive": {"max_rounds": 5}}, 9) == 5)

    print()
    print("3. armed / resumable：只看真值性")
    check("缺字段 -> False", S.selfdrive_armed({}) is False)
    check("False -> False", S.selfdrive_armed({"selfdrive": {"armed": False}}) is False)
    check("True -> True", S.selfdrive_armed({"selfdrive": {"armed": True}}) is True)
    check("resumable 跟随 armed（真）",
          S.selfdrive_resumable({"selfdrive": {"armed": True}}) is True)
    check("resumable 跟随 armed（假）",
          S.selfdrive_resumable({"selfdrive": {"armed": False}}) is False)
    check("resumable 坏值 -> False", S.selfdrive_resumable({"selfdrive": "x"}) is False)

    print()
    print("4. next_step / verify_gap：去空白、截断、坏值当空")
    check("缺字段 -> 空", S.selfdrive_next_step({}) == "")
    check("去首尾空白", S.selfdrive_next_step(
        {"selfdrive": {"next_step": "  继续写文件  "}}) == "继续写文件")
    check("按 limit 截断", len(S.selfdrive_next_step(
        {"selfdrive": {"next_step": "x" * 500}}, limit=10)) == 10)
    check("坏类型 -> 空", S.selfdrive_next_step({"selfdrive": {"next_step": None}}) == "")
    check("gap 缺字段 -> 空", S.selfdrive_verify_gap({}) == "")
    check("gap 正常", S.selfdrive_verify_gap(
        {"selfdrive": {"verify_gap": " a.txt 不存在 "}}) == "a.txt 不存在")

    print()
    print("5. 引擎/工具/接口都走同一口径（源码层检查，防以后又各写各的）")
    def _src(rel):
        # [2026-11-10 拆分] 目标是 cli/slash_commands.py 时，扫描范围扩到
        # slash_commands.py + cli/slash/*.py 的并集；断言内容不变。
        if rel.replace("\\", "/").endswith("cli/slash_commands.py"):
            cli_dir = os.path.join(ROOT, "xlly_harness", "cli")
            parts = [open(os.path.join(cli_dir, "slash_commands.py"),
                          encoding="utf-8").read()]
            sd = os.path.join(cli_dir, "slash")
            if os.path.isdir(sd):
                for fn in sorted(os.listdir(sd)):
                    if fn.endswith(".py"):
                        parts.append(open(os.path.join(sd, fn),
                                          encoding="utf-8").read())
            return "\n".join(parts)
        with open(os.path.join(ROOT, rel), encoding="utf-8") as f:
            return f.read()
    eng = _src("xlly_harness/goal_mode/engine.py")
    check("engine._selfdrive_of 委托给统一口径", "return selfdrive_of(st)" in eng, "")
    check("engine.selfdrive_resumable 用 selfdrive_armed", "selfdrive_armed(st)" in eng, "")
    rt = _src("xlly_harness/server/routes_mode.py")
    check("routes_mode 用 selfdrive_of", "selfdrive_of(st)" in rt, "")
    bund = _src("xlly_harness/goal_mode/bundle.py")
    check("bundle 用 selfdrive_of", "selfdrive_of(st)" in bund, "")
    cli = _src("xlly_harness/cli/slash_commands.py")
    check("CLI 用 selfdrive_of", "selfdrive_of(st)" in cli, "")
    tool = _src("xlly_harness/tools/autopilot_tools.py")
    check("goal_done 工具用 selfdrive_of", "selfdrive_of(st)" in tool, "")

    print()
    print("6. 状态文件里 selfdrive 被写坏时，CLI 与接口都不许崩")
    from xlly_harness import config
    from xlly_harness.cli import slash_commands as SC
    from xlly_harness.server import routes_mode as M
    p = os.path.join(config.ROOT_DIR, "goal_state.json")
    backup = None
    if os.path.isfile(p):
        backup = open(p, "rb").read()
    try:
        bad = {"goal_id": "T-BAD-SD", "goal": "坏状态", "state": "GOAL_PAUSED",
               "selfdrive": "这不是 dict"}
        with open(p, "w", encoding="utf-8") as f:
            json.dump(bad, f, ensure_ascii=False)
        try:
            txt = SC._goal_status("T-BAD-SD")
            ok_cli = isinstance(txt, str) and len(txt) > 0
        except Exception as e:                               # noqa: BLE001
            ok_cli, txt = False, "%s: %s" % (type(e).__name__, e)
        check("CLI /goal status 不崩", ok_cli, str(txt)[:160])
        try:
            st, code = M.status()
            sd = ((st.get("goal") or {}).get("selfdrive") or {})
            ok_api = code == 200 and sd.get("round") == 0 and sd.get("armed") is False
        except Exception as e:                               # noqa: BLE001
            ok_api, sd = False, "%s: %s" % (type(e).__name__, e)
        check("接口 /v1/mode/status 不崩且给出安全默认", ok_api, sd)
    finally:
        if backup is not None:
            with open(p, "wb") as f:
                f.write(backup)
        else:
            try:
                os.unlink(p)
            except OSError:
                pass

    print()
    print("=" * 62)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "; ".join(FAILS)))
        return 1
    print("selfdrive 唯一口径测试全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
