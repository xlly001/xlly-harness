# -*- coding: utf-8 -*-
"""回合进行中的「有动态」反馈（2026-10-25 用户："批准后很长的无动态状态"）。

原来状态行只有 `思考中 325s` —— 秒数一直在涨，但看不出模型到底有没有在输出，
用户以为卡死了。现在状态行同时显示：
  · 已收到多少推理/正文字符（涨 = 模型在干活）
  · 最近一次事件距今多少秒（长时间不动 = 真卡住/等首字）

本测试钉住状态行文案与事件计数，不依赖终端、不联网。
"""
import os
import sys
import tempfile
import time

_TMP = tempfile.mkdtemp(prefix="xlly-progress-")
os.environ["XLLY_DATA"] = _TMP
os.environ.setdefault("XLLY_UI", "plain")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from xlly_harness.cli import tui_app as V          # noqa: E402
from xlly_harness.cli import tui_loop as L         # noqa: E402
from xlly_harness.cli import tui_state as TS       # noqa: E402
from tui_app_test import FakeTerm                  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + ("  " + str(detail) if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


def _plain(lines):
    return " ".join(V.U.plain(x) for x in lines)


def _app():
    return L.App(client=None, term=FakeTerm([], (100, 30)))


def test_streaming_line_shows_progress():
    app = _app()
    st = app.st
    check("不在回合中时这行是空的", V._streaming_line(st, 100) == [])

    st.streaming = True
    st.stream_t0 = V._now() - 20
    st.turn_reasoning_chars = 1234
    st.last_event_ts = time.time() - 12
    line = _plain(V._streaming_line(st, 100))
    check("显示思考耗时", "思考中" in line, line)
    check("显示已收推理字数", "推理 1.2K 字" in line, line)
    check("显示多久没新内容", "已 12s 无新内容" in line, line)

    # 正文阶段
    st.msgs = [V.Msg("assistant", "x")]
    st.turn_content_chars = 9876
    st.last_event_ts = time.time() - 1
    line = _plain(V._streaming_line(st, 100))
    check("正文阶段标「还在输出」", "还在输出" in line, line)
    check("正文阶段显示正文字数", "正文 9.9K 字" in line, line)
    check("刚有更新时显示新鲜度", "前有更新" in line, line)

    # 还没收到任何字符（等首字）
    st.msgs = []
    st.turn_reasoning_chars = 0
    st.turn_content_chars = 0
    st.last_event_ts = 0.0
    st.stream_t0 = V._now() - 15
    line = _plain(V._streaming_line(st, 100))
    check("等首字时明确说在等", "等模型首个响应" in line, line)


def test_apply_event_counts_chars():
    app = _app()
    st = app.st
    st.streaming = True
    app.apply_event("reasoning", {"text": "想" * 100})
    app.apply_event("reasoning", {"text": "考" * 100})
    app.apply_event("content", {"text": "答" * 50})
    check("推理字数累计", st.turn_reasoning_chars == 200,
          st.turn_reasoning_chars)
    check("正文字数累计", st.turn_content_chars == 50, st.turn_content_chars)
    check("最近活动时间被更新", st.last_event_ts > 0, st.last_event_ts)


def test_phase_from_steps_tools_and_arch():
    """阶段：第 N 步 / 执行工具 X / 架构第 2/3 段 —— 都要显示在状态行。"""
    app = _app()
    st = app.st
    st.streaming = True
    st.stream_t0 = V._now() - 30
    st.last_event_ts = time.time() - 2

    app.apply_event("step", {"n": 3})
    check("步号进入阶段", st.phase == "第 3 步", st.phase)
    line = _plain(V._streaming_line(st, 100))
    check("状态行显示步号", "第 3 步" in line, line)

    app.apply_event("tool_call", {"name": "self_edit_file", "args": {}})
    check("工具执行进入阶段", "self_edit_file" in st.phase, st.phase)
    line = _plain(V._streaming_line(st, 100))
    check("状态行显示正在执行的工具", "self_edit_file" in line, line)

    app.apply_event("tool_result", {"name": "self_edit_file"})
    check("工具返回后阶段清空", st.phase == "", st.phase)

    app.apply_event("arch_step", {"text": "第 2/3 段：port —— 平台分支"})
    check("架构段进入阶段", "第 2/3 段" in st.phase, st.phase)
    line = _plain(V._streaming_line(st, 100))
    check("状态行显示架构段", "第 2/3 段" in line, line)


def test_tool_runtime_shows_in_status():
    """长命令运行期间要显示「工具已运行 Ns」，不能只剩思考中。"""
    app = _app()
    st = app.st
    st.streaming = True
    st.stream_t0 = V._now() - 480
    st.last_event_ts = time.time() - 470
    app.apply_event("tool_call", {"name": "run_shell", "args": {}})
    check("工具开始时刻被记录", st.tool_t0 > 0, st.tool_t0)
    st.tool_t0 = V._now() - 42          # 模拟已跑 42 秒
    line = _plain(V._streaming_line(st, 120))
    check("状态行标出正在跑的工具", "run_shell" in line, line)
    check("状态行标出工具已运行时长", "工具已运行 42s" in line, line)
    app.apply_event("tool_result", {"name": "run_shell"})
    check("工具结束后清掉计时", st.tool_t0 == 0.0, st.tool_t0)


def test_streaming_line_shows_tok_per_sec():
    """[2026-11-04 用户「在状态行后面加上每秒多少 token」]

    字数后面要有「≈N tok/s」：数值 = 已收推理/正文的 token 估算（CJK 1 字≈1
    token、其余 4 字符≈1 token）÷ 最近 4s 滑窗跨度。此刻没在生成（工具执行 /
    等你回答 / 卡住）时必须**消失**，不能一直挂着早已不成立的旧速率。
    """
    check("CJK 1 字≈1 token", TS.est_gen_tokens("你好") == 2.0,
          TS.est_gen_tokens("你好"))
    check("ASCII 4 字≈1 token", TS.est_gen_tokens("abcd") == 1.0,
          TS.est_gen_tokens("abcd"))

    app = _app()
    st = app.st
    st.streaming = True
    st.stream_t0 = V._now() - 30
    line = _plain(V._streaming_line(st, 160))
    check("还没收到 token 时不显示速率", "tok/s" not in line, line)

    # 3 秒内收到 240 token → ≈80 tok/s
    t0 = 1000.0
    for i in range(6):
        TS.note_gen_tokens(st, 40.0, now=t0 + i * 0.5)
    check("累计本回合 token", abs(st.turn_tokens - 240.0) < 1e-6, st.turn_tokens)
    tps = TS.gen_tps(st, now=t0 + 3.0)
    check("滑窗速率 ≈80 tok/s", 75 <= tps <= 85, tps)
    check("停 1.2s 仍在生成阈值内", TS.gen_tps(st, now=t0 + 3.7) > 0,
          TS.gen_tps(st, now=t0 + 3.7))
    check("停 3s 后不再显示旧速率", TS.gen_tps(st, now=t0 + 5.6) == 0.0,
          TS.gen_tps(st, now=t0 + 5.6))

    # 真实事件路径：流式推理/正文都要计入，并出现在状态行字数后面
    app2 = _app()
    st2 = app2.st
    st2.streaming = True
    st2.stream_t0 = V._now() - 5
    app2.apply_event("reasoning", {"text": "想" * 400})
    app2.apply_event("content", {"text": "答" * 100})
    check("推理+正文都计入生成量", abs(st2.turn_tokens - 500.0) < 1e-6,
          st2.turn_tokens)
    line = _plain(V._streaming_line(st2, 160))
    check("状态行显示 tok/s", "tok/s" in line, line)
    check("字数仍在", ("推理 400 字" in line) and ("正文 100 字" in line), line)
    # [2026-11-04] 用户要求加在「文字后面」：排在既有的新鲜度信息之后（行尾）
    check("tok/s 排在行尾", line.rstrip().endswith("tok/s"), line)
    check("tok/s 在新鲜度后面", line.index("前有更新") < line.index("tok/s"), line)


def test_wide_screen_uses_space():
    """宽屏不再死钉 160 列：200/240/300 列都要明显铺开。"""
    check("160 列仍用满", V.content_width(160) == 160, V.content_width(160))
    for c in (200, 240, 300):
        w = V.content_width(c)
        check("%d 列正文 ≥ 90%% 宽度" % c, w >= int(c * 0.9), w)


def main():
    for fn in (test_streaming_line_shows_progress,
               test_apply_event_counts_chars,
               test_phase_from_steps_tools_and_arch,
               test_tool_runtime_shows_in_status,
               test_streaming_line_shows_tok_per_sec,
               test_wide_screen_uses_space):
        print("\n[%s]" % fn.__name__)
        fn()
    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "；".join(FAILS)))
        return 1
    print("回合进度反馈（字数/静默时长）测试全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
